"""test-build.sh のランチャーの試験の仮の置き場の正規化・判定・入口の守りの試験（#288 と、その PR 後レビュー）。

test-build.sh から関数の定義だけを取り出し、bash で走らせる。
"""

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

TEST_BUILD = Path(__file__).resolve().parents[1] / 'test-build.sh'


def extract_functions(testcase, *names):
    source = TEST_BUILD.read_text(encoding='utf-8')
    found = []
    for name in names:
        match = re.search(rf'^{name}\(\) \{{\n.*?^\}}\n', source, re.M | re.S)
        if match is None:
            testcase.fail(f'test-build.sh に {name}() の定義が無い')
        found.append(match.group(0))
    return ''.join(found)


def one_slash(path):
    return '/' + path.lstrip('/')


def launcher_body_lines():
    """run_launcher_tests の本体を、行末の `\\` と改行を取り除いた論理行にして返す（前後の空白と空行は除く）。"""
    source = TEST_BUILD.read_text(encoding='utf-8')
    body = re.search(r'^run_launcher_tests\(\) \{\n(.*?)^\}\n', source, re.M | re.S).group(1)
    body = re.sub(r'\\\n[ \t]*', ' ', body)
    return [line.strip() for line in body.splitlines() if line.strip()]


def launcher_calls():
    """run_launcher_tests の本体が、守りの後に呼ぶ試験の並び（run_* の名前と check）。"""
    calls = []
    for line in launcher_body_lines():
        if re.fullmatch(r'run_\w+', line):
            calls.append(line)
        elif line.startswith('check '):
            calls.append('check')
    return calls


def unknown_launcher_lines():
    """run_launcher_tests の本体のうち、launcher_calls() が拾わず、log と入口の守りでもない行（#332 の 9）。

    引数付き・条件付きの run_*、`&&` でつないだ呼び出しなどを足すと、launcher_calls() は黙って落とす。
    ここに残るので、配線の試験が落ちて、拾い方か期待を人が直す。"""
    known = re.compile(r'run_\w+|(?:check|log|launcher_tmp_root_guard)( .*)?', re.S)
    return [line for line in launcher_body_lines() if not known.fullmatch(line)]


# run_launcher_tests の run_* の独立の期待。run_launcher_tests に run_* を足したら、ここにも足す。
LAUNCHER_RUNS = (
    'run_config_ro_launcher_tests',
    'run_claude_json_launcher_tests',
    'run_project_dir_launcher_tests',
    'run_plugins_alias_launcher_tests',
    'run_instruction_mount_launcher_tests',
    'run_home_mount_launcher_tests',
    'run_ipv6_launcher_tests',
    'run_base_image_launcher_tests',
    'run_codex_dir_launcher_tests',
    'run_env_file_launcher_tests',
    'run_env_exclusion_launcher_tests',
    'run_clean_ledger_launcher_tests',
    'run_missing_directory_launcher_tests',
    'run_ledger_newline_launcher_tests',
    'run_resolve_newline_launcher_tests',
    'run_allowed_ports_tests',
)


class TmpRootFunctionsTests(unittest.TestCase):
    def setUp(self):
        self.functions = extract_functions(
            self, 'launcher_physical_dir', 'launcher_tmp_in_fixed_mount',
            'launcher_tmp_safe_chars', 'launcher_tmp_display')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.real = one_slash(os.path.realpath(tmp.name))

    def run_function(self, name, arg, cwd=None, extra_env=None):
        env = dict(os.environ)
        env.pop('CDPATH', None)
        env.update(extra_env or {})
        return subprocess.run(
            ['bash', '-c', f'{self.functions}{name} "$1"', '_', arg],
            cwd=cwd, env=env, capture_output=True, text=True, check=False)

    def test_fixed_mounts_match(self):
        for path in ('/workspace', '/data', '/shared', '/home/node',
                     '/workspace/tmp/x', '/data/a', '/shared/b/c', '/home/node/tmp'):
            with self.subTest(path=path):
                self.assertEqual(self.run_function('launcher_tmp_in_fixed_mount', path).returncode, 0)

    def test_other_paths_do_not_match(self):
        for path in ('/workspace2', '/data-x', '/sharedx', '/home/node2', '/home',
                     '/home/nodeX/a', '/tmp/tmp.abc', '/'):
            with self.subTest(path=path):
                self.assertEqual(self.run_function('launcher_tmp_in_fixed_mount', path).returncode, 1)

    def test_physical_dir_resolves_symlink(self):
        (self.tmp / 'real').mkdir()
        (self.tmp / 'link').symlink_to('real')
        result = self.run_function('launcher_physical_dir', str(self.tmp / 'link'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f'{self.real}/real\n')

    def test_physical_dir_collapses_leading_slashes(self):
        result = self.run_function('launcher_physical_dir', '//' + self.real.lstrip('/'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f'{self.real}\n')

    def test_physical_dir_collapses_inner_double_slash(self):
        (self.tmp / 'sub').mkdir()
        result = self.run_function('launcher_physical_dir', f'{self.real}//sub')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f'{self.real}/sub\n')

    def test_physical_dir_ignores_cdpath(self):
        (self.tmp / 'sub').mkdir()
        result = self.run_function(
            'launcher_physical_dir', 'sub', cwd=self.tmp, extra_env={'CDPATH': '.'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f'{self.real}/sub\n')

    def test_physical_dir_fails_for_missing(self):
        result = self.run_function('launcher_physical_dir', str(self.tmp / 'missing'))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')

    def test_physical_dir_fails_for_empty(self):
        result = self.run_function('launcher_physical_dir', '')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')

    def test_safe_chars_accept(self):
        for path in ('/tmp/tmp.AbC-1_2', '/a/b+c@d%e,f~g', '/'):
            with self.subTest(path=path):
                self.assertEqual(self.run_function('launcher_tmp_safe_chars', path).returncode, 0)

    def test_safe_chars_reject(self):
        for locale in ('C', 'C.UTF-8'):
            for path in ('', '/tmp/a b', '/tmp/a:b', '/tmp/$x', "/tmp/a'b", '/tmp/a"b', '/tmp/a\\b',
                         '/tmp/a`b', '/tmp/a\nb', '/tmp/a\tb', '/tmp/\u00e9', '/tmp/\udcff',
                         '/tmp/a*b', '/tmp/a[b', '/tmp/a=b'):  # = は env が代入とみなす
                with self.subTest(locale=locale, path=path):
                    result = self.run_function(
                        'launcher_tmp_safe_chars', path, extra_env={'LC_ALL': locale})
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr, '')  # ロケールが無くて C に落ちたときの警告も拾う

    def test_safe_chars_ignore_nocasematch(self):
        env = {'LC_ALL': 'C.UTF-8', 'BASHOPTS': 'nocasematch'}
        for path, rc in (('/tmp/\u212a', 1), ('/tmp/\u0130', 1), ('/tmp/k', 0), ('/tmp/K', 0)):
            with self.subTest(path=path):
                self.assertEqual(
                    self.run_function('launcher_tmp_safe_chars', path, extra_env=env).returncode, rc)

    def test_display_replaces_unsafe_chars(self):
        env = {'LC_ALL': 'C.UTF-8', 'BASHOPTS': 'nocasematch'}
        for path, shown in (('/a/b+c@d%e,f~g', '/a/b+c@d%e,f~g'),
                            ('/tmp/a=b', '/tmp/a?b'),
                            ('/tmp/a\nb:c\\d', '/tmp/a?b?c?d'),
                            ('/tmp/\u00e9', '/tmp/??'),
                            ('/tmp/\u212a', '/tmp/???')):
            with self.subTest(path=path):
                result = self.run_function('launcher_tmp_display', path, extra_env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, shown + '\n')


# log は記録へ書き、run_launcher_tests が呼ぶ試験（run_* と check）は、呼ばれた名前を記録する形に差し替える。
STUBS = r'''
log() { printf '%s\n' "$*" >>"$LOG_OUT"; }
check() { printf 'check\n' >>"$CALLS"; }
''' + ''.join(f"{name}() {{ printf '%s\\n' {name} >>\"$CALLS\"; }}\n"
             for name in sorted(set(launcher_calls()) - {'check'}))


class TmpRootGuardWiringTests(unittest.TestCase):
    def setUp(self):
        self.functions = extract_functions(
            self, 'run_launcher_tests', 'launcher_tmp_root_guard',
            'launcher_tmp_in_fixed_mount', 'launcher_physical_dir', 'finish_by_result',
            'launcher_tmp_safe_chars', 'launcher_tmp_display', 'log')
        self.real_log = extract_functions(self, 'log')
        work = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(work.cleanup)
        work = Path(work.name)
        self.log_out = work / 'log'
        self.calls = work / 'calls'
        self.tmp = work / 't'
        self.tmp.mkdir()

    def run_tests_entry(self, override='', tmpdir=None, extra_env=None):
        env = dict(os.environ, TMPDIR=str(tmpdir or self.tmp),
                   LOG_OUT=str(self.log_out), CALLS=str(self.calls))
        env.update(extra_env or {})
        script = (f'{self.functions}{STUBS}{override}\n'
                  'PASS=0; FAIL=0; run_launcher_tests; finish_by_result')
        return subprocess.run(['bash', '-c', script], env=env,
                              capture_output=True, text=True, check=False)

    def read(self, path):
        return path.read_text(encoding='utf-8') if path.exists() else ''

    def test_fixed_mount_stops_before_any_test(self):
        result = self.run_tests_entry(
            override="launcher_physical_dir() { printf '/workspace/tmp.x\\n'; }")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read(self.calls), '')
        log = self.read(self.log_out)
        for text in ('[FAIL]', '/workspace/tmp.x', 'TMPDIR=/tmp', '結果: PASS=0  FAIL=1\n'):
            self.assertIn(text, log)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_unsafe_chars_stop_before_any_test(self):
        target = self.tmp / 'c3c:x'
        target.mkdir()
        link = self.tmp / 'link'
        link.symlink_to(target)
        result = self.run_tests_entry(tmpdir=link)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read(self.calls), '')
        log = self.read(self.log_out)
        for text in ('[FAIL]', '試験が扱えない文字', 'c3c?x', 'TMPDIR=/tmp', '結果: PASS=0  FAIL=1\n'):
            self.assertIn(text, log)
        self.assertEqual(list(target.iterdir()), [])

    def test_unsafe_message_is_one_line_with_real_log(self):
        # 実物の log（echo）で、xpg_echo のときも理由の行が 1 行に収まる（Sol I2・Astra I3）
        target = self.tmp / 'a\nb\\nc'
        target.mkdir()
        link = self.tmp / 'link'
        link.symlink_to(target)
        result = self.run_tests_entry(tmpdir=link, override=self.real_log,
                                      extra_env={'BASHOPTS': 'xpg_echo', 'LOG_FILE': str(self.log_out)})
        self.assertEqual(result.returncode, 1, result.stderr)
        fail_lines = [line for line in self.read(self.log_out).splitlines() if '[FAIL]' in line]
        self.assertEqual(len(fail_lines), 1, fail_lines)
        self.assertIn('試験が扱えない文字', fail_lines[0])
        self.assertIn('TMPDIR=/tmp', fail_lines[0])

    def test_probe_removal_failure_stops(self):
        # 試し作りが残ったことを、結果に出して止まる（#377）
        result = self.run_tests_entry(override='rmdir() { command rmdir "$@"; return 1; }')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read(self.calls), '')
        log = self.read(self.log_out)
        for text in ('[FAIL]', '試し作りを消せません', f'{self.tmp}/', '結果: PASS=0  FAIL=1\n'):
            self.assertIn(text, log)

    def test_unmakeable_tmp_stops(self):
        result = self.run_tests_entry(tmpdir=self.tmp / 'missing')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read(self.calls), '')
        log = self.read(self.log_out)
        self.assertIn('仮の置き場を作れません', log)
        self.assertIn('結果: PASS=0  FAIL=1\n', log)

    def test_unsafe_chars_checked_before_fixed_mount(self):
        # 固定のマウント先の配下で扱えない文字もあるパスは、文字の文で止める（固定のマウント先の文は生のパスを出すため）
        result = self.run_tests_entry(
            override="launcher_physical_dir() { printf '/workspace/a:b\\n'; }")
        self.assertEqual(result.returncode, 1, result.stderr)
        log = self.read(self.log_out)
        self.assertIn('試験が扱えない文字', log)
        self.assertIn('/workspace/a?b', log)
        self.assertNotIn('固定のマウント先', log)

    def test_unmakeable_message_is_one_line_with_real_log(self):
        result = self.run_tests_entry(tmpdir=self.tmp / 'a\nb\\cz', override=self.real_log,
                                      extra_env={'BASHOPTS': 'xpg_echo', 'LOG_FILE': str(self.log_out)})
        self.assertEqual(result.returncode, 1, result.stderr)
        fail_lines = [line for line in self.read(self.log_out).splitlines() if '[FAIL]' in line]
        self.assertEqual(len(fail_lines), 1, fail_lines)
        for text in ('仮の置き場を作れません', 'a?b?cz', 'ランチャーの段の試験は走らせません。'):
            self.assertIn(text, fail_lines[0])

    def test_unset_tmpdir_is_shown_as_unset(self):
        result = self.run_tests_entry(
            override='unset TMPDIR; launcher_physical_dir() { return 1; }')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('TMPDIR=未設定', self.read(self.log_out))

    def test_unnormalizable_tmp_stops(self):
        result = self.run_tests_entry(override='launcher_physical_dir() { return 1; }')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read(self.calls), '')
        log = self.read(self.log_out)
        self.assertIn('仮の置き場を作れません', log)
        self.assertIn('結果: PASS=0  FAIL=1\n', log)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_launcher_body_has_only_known_line_forms(self):
        self.assertEqual(unknown_launcher_lines(), [])

    def test_normal_tmp_runs_tests(self):
        result = self.run_tests_entry()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.read(self.calls).splitlines()
        self.assertEqual(calls, launcher_calls())
        self.assertEqual(tuple(c for c in calls if c != 'check'), LAUNCHER_RUNS)
        self.assertEqual(list(self.tmp.iterdir()), [])


class SandboxInitFailureTests(unittest.TestCase):
    """launcher_sandbox_init が置き場を使えないとき、作ったものを残さず FAIL を数えて全体を終える。"""

    def setUp(self):
        self.functions = extract_functions(
            self, 'launcher_sandbox_init', 'copy_launcher_runner', 'launcher_physical_dir',
            'launcher_tmp_safe_chars', 'launcher_tmp_display', 'finish_by_result', 'check')
        self.functions += re.search(
            r'^LAUNCHER_RUNNER_FILES=\(.*?\)\n', TEST_BUILD.read_text(encoding='utf-8'), re.M | re.S).group(0)
        self.real_log = extract_functions(self, 'log')
        work = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(work.cleanup)
        work = Path(work.name)
        self.log_out = work / 'log'
        self.tmp = work / 't'
        self.tmp.mkdir()

    def run_init(self, tmpdir, override='', extra_env=None):
        env = dict(os.environ, TMPDIR=str(tmpdir), LOG_OUT=str(self.log_out), LOG_FILE=str(self.log_out),
                   SCRIPT_DIR=str(TEST_BUILD.parent))
        env.update(extra_env or {})
        script = (f'{self.functions}'
                  'log() { printf \'%s\\n\' "$*" >>"$LOG_OUT"; }\n'
                  f'{override}\n'
                  'PASS=0; FAIL=0; launcher_sandbox_init; printf \'after\\n\' >>"$LOG_OUT"')
        return subprocess.run(['bash', '-c', script], env=env,
                              capture_output=True, text=True, check=False)

    def read_log(self):
        return self.log_out.read_text(encoding='utf-8') if self.log_out.exists() else ''

    def assert_stopped(self, result):
        self.assertEqual(result.returncode, 1, result.stderr)
        log = self.read_log()
        self.assertIn('[FAIL] launcher_sandbox_init', log)
        self.assertIn('結果: PASS=0  FAIL=1\n', log)
        self.assertNotIn('after', log.splitlines())

    def test_unmakeable_tmp(self):
        self.assert_stopped(self.run_init(self.tmp / 'missing'))
        self.assertIn('仮の置き場を作れません', self.read_log())

    def test_unmakeable_message_is_one_line_with_real_log(self):
        result = self.run_init(self.tmp / 'a\nb\\cz', override=self.real_log,
                               extra_env={'BASHOPTS': 'xpg_echo', 'LOG_FILE': str(self.log_out)})
        self.assertEqual(result.returncode, 1, result.stderr)
        fail_lines = [line for line in self.read_log().splitlines() if '[FAIL]' in line]
        self.assertEqual(len(fail_lines), 1, fail_lines)
        for text in ('仮の置き場を作れません', 'a?b?cz'):
            self.assertIn(text, fail_lines[0])

    def test_unset_tmpdir_is_shown_as_unset(self):
        self.assert_stopped(self.run_init(
            self.tmp, override='unset TMPDIR; launcher_physical_dir() { return 1; }'))
        self.assertIn('TMPDIR=未設定', self.read_log())

    def test_unnormalizable_tmp(self):
        self.assert_stopped(self.run_init(self.tmp, override='launcher_physical_dir() { return 1; }'))
        self.assertIn('仮の置き場を作れません', self.read_log())
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_unsafe_chars(self):
        target = self.tmp / 'c3c:x'
        target.mkdir()
        link = self.tmp / 'link'
        link.symlink_to(target)
        self.assert_stopped(self.run_init(link))
        log = self.read_log()
        for text in ('試験が扱えない文字', 'c3c?x', 'TMPDIR=/tmp'):
            self.assertIn(text, log)
        self.assertEqual(list(target.iterdir()), [])

    def test_sandbox_init_removal_failure_is_counted(self):
        # 置き場を消せなかったことも数える。始めの失敗は、今までどおり数える（#377）
        target = self.tmp / 'c3c:x'
        target.mkdir()
        link = self.tmp / 'link'
        link.symlink_to(target)
        for command, tmpdir, broken, reason in (
                ('rmdir', link, '', '試験が扱えない文字'),
                ('rm', self.tmp, 'copy_launcher_runner() { return 1; }', '試験に使う c3c の写しを作れません')):
            for rc in (0, 1):
                with self.subTest(command=command, rc=rc):
                    self.log_out.unlink(missing_ok=True)
                    result = self.run_init(tmpdir, override=(
                        f'{broken}\n{command}() {{ command {command} "$@"; return {rc}; }}'))
                    self.assertEqual(result.returncode, 1, result.stderr)
                    log = self.read_log()
                    self.assertIn(reason, log)
                    self.assertIn(f'結果: PASS=0  FAIL={1 + rc}\n', log)
                    self.assertEqual(log.count('試験の置き場を消す'), rc, log)
                    self.assertNotIn('after', log.splitlines())
                    self.assertEqual(sorted(self.tmp.iterdir()), sorted([target, link]))
                    self.assertEqual(list(target.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
