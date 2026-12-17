"""test-build.sh のランチャーの試験の仮の置き場の正規化・判定・入口の守りの試験（#288）。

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


class TmpRootFunctionsTests(unittest.TestCase):
    def setUp(self):
        self.functions = extract_functions(
            self, 'launcher_physical_dir', 'launcher_tmp_in_fixed_mount')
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


# run_launcher_tests が呼ぶもののうち、走ったかを見分けたいものだけを差し替える。
# ほかの run_* は定義しない（呼ばれても command not found になるだけ）。
STUBS = r'''
log() { printf '%s\n' "$*" >>"$LOG_OUT"; }
check() { printf 'check\n' >>"$CALLS"; }
run_config_ro_launcher_tests() { printf 'first\n' >>"$CALLS"; }
'''


class TmpRootGuardWiringTests(unittest.TestCase):
    def setUp(self):
        self.functions = extract_functions(
            self, 'run_launcher_tests', 'launcher_tmp_root_guard',
            'launcher_tmp_in_fixed_mount', 'launcher_physical_dir', 'finish_by_result')
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        work = Path(work.name)
        self.log_out = work / 'log'
        self.calls = work / 'calls'
        self.tmp = work / 't'
        self.tmp.mkdir()

    def run_tests_entry(self, override='', tmpdir=None):
        env = dict(os.environ, TMPDIR=str(tmpdir or self.tmp),
                   LOG_OUT=str(self.log_out), CALLS=str(self.calls))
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
        for text in ('[FAIL]', '/workspace/tmp.x', 'TMPDIR=/tmp', '結果: PASS=0  FAIL=1'):
            self.assertIn(text, log)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_unmakeable_tmp_stops(self):
        result = self.run_tests_entry(tmpdir=self.tmp / 'missing')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read(self.calls), '')
        log = self.read(self.log_out)
        self.assertIn('仮の置き場を作れません', log)
        self.assertIn('FAIL=1', log)

    def test_normal_tmp_runs_tests(self):
        result = self.run_tests_entry()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read(self.calls).splitlines()[0], 'first')
        self.assertEqual(list(self.tmp.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
