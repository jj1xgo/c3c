"""test-build.sh の check() が unittest の skip を端末に出すことの試験（#323）。

test-build.sh から check() の定義だけを取り出し、本物の unittest の出力で走らせる。
ParallelToolTests は、試験を分けて同時に走らせる道具 run-unittest-parallel.py を走らせる（#384）。
"""

import fcntl
import importlib.util
import json
import os
import py_compile
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import textwrap
import time
import unittest
from pathlib import Path

TEST_BUILD = Path(__file__).resolve().parents[1] / 'test-build.sh'
PARALLEL_TOOL = Path(__file__).resolve().parent / 'run-unittest-parallel.py'

SAMPLE = r'''
import unittest

class Plain(unittest.TestCase):
    def test_ok(self):
        pass

    def test_plain_skip(self):
        self.skipTest('reason-plain')

    def test_doc_skip(self):
        """docstring line."""
        self.skipTest('reason-doc')

    def test_sub_skip(self):
        with self.subTest(i=1):
            self.skipTest('reason-sub')

class ClassLevel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raise unittest.SkipTest('reason-class')

    def test_never(self):
        pass
'''

UNREADABLE_LINE = '    skip: unittest の集計の行を読めない（skip の有無は全文のログで見る）'


def count_line(expected, found):
    return f'    skip: unittest の集計では {expected} 件の skip、拾えたのは {found} 件（全文はログ）'


def ignore_sigchld():
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)


class CheckSkipLinesTests(unittest.TestCase):
    def setUp(self):
        match = re.search(r'^check\(\) \{\n.*?^\}\n', TEST_BUILD.read_text(encoding='utf-8'), re.M | re.S)
        if match is None:
            self.fail('test-build.sh に check() の定義が無い')
        self.check_function = match.group(0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_check_command(self, *command, extra_env=None):
        log = self.tmp / 'log'
        counts = self.tmp / 'counts'
        script = (
            'set -u; LOG_FILE=$1; counts=$2; shift 2; PASS=0; FAIL=0\n'
            + self.check_function
            + 'check "sample" "$@"\nprintf \'%s %s\' "$PASS" "$FAIL" >"$counts"\n'
        )
        env = {key: value for key, value in os.environ.items()
               if key not in ('PYTHON_COLORS', 'FORCE_COLOR', 'NO_COLOR')}
        env.update(extra_env or {})
        result = subprocess.run(
            ['bash', '-c', script, 'bash', str(log), str(counts), *command],
            capture_output=True, encoding='utf-8', env=env, check=True,
        )
        passed, failed = counts.read_text(encoding='utf-8').split()
        return result.stdout, log.read_text(encoding='utf-8'), int(passed), int(failed)

    def run_check(self, module_source, extra_env=None):
        (self.tmp / 'test_sample.py').write_text(module_source, encoding='utf-8')
        return self.run_check_command(
            'env', 'PYTHONDONTWRITEBYTECODE=1', 'python3', '-m', 'unittest', 'discover',
            '-s', str(self.tmp), '-p', 'test_sample.py', '-v', extra_env=extra_env,
        )

    def run_fake_unittest(self, text):
        """`python3 -m unittest` が、与えた text をそのまま標準エラー出力に書いて終わる形にして check() を走らせる。

        標準ライブラリの unittest を、PYTHONPATH の同名のパッケージで隠す。check() に渡る出力を試験が決めるので、
        Python の版で色が出るかどうか（3.14 から）に頼らない。"""
        fake = self.tmp / 'fake'
        (fake / 'unittest').mkdir(parents=True)
        (fake / 'unittest' / '__init__.py').write_text('', encoding='utf-8')
        (fake / 'unittest' / '__main__.py').write_text(
            f'import sys\nsys.stderr.write({text!r})\n', encoding='utf-8')
        return self.run_check_command(
            'env', f'PYTHONPATH={fake}', 'python3', '-m', 'unittest', 'discover')

    def only_line(self, lines, text):
        found = [line for line in lines if text in line]
        self.assertEqual(len(found), 1, f'{text!r} を含む行: {found}\n出力: {lines}')
        return found[0]

    def test_skip_lines_go_to_stdout_and_log(self):
        stdout, log, passed, failed = self.run_check(SAMPLE)
        lines = stdout.splitlines()
        verdict = lines.index(self.only_line(lines, '[PASS]'))
        for reason in ('reason-plain', 'reason-sub', 'reason-class', 'reason-doc'):
            line = self.only_line(lines, reason)
            self.assertTrue(line.startswith('    skip: '), line)
            self.assertGreater(lines.index(line), verdict)
            self.assertIn(line, log.splitlines())
        self.assertNotIn('test_ok', stdout)
        self.assertNotIn('unittest の集計', stdout)
        self.assertRegex(log, r'(?m)^test_ok \(.*\) \.\.\. ok$')
        self.assertEqual((passed, failed), (1, 0))

    def test_docstring_skip_shows_test_name(self):
        lines = self.run_check(SAMPLE)[0].splitlines()
        index = lines.index(self.only_line(lines, 'reason-doc'))
        self.assertTrue(lines[index - 1].startswith('    skip: test_doc_skip ('), lines)

    def test_docstring_subtest_skip_shows_test_name(self):
        source = r'''
import unittest

class Doc(unittest.TestCase):
    def test_doc(self):
        """docstring line."""
        with self.subTest(i=1, s='a b'):
            self.skipTest('reason-docsub')
'''
        stdout = self.run_check(source)[0]
        lines = stdout.splitlines()
        index = lines.index(self.only_line(lines, 'reason-docsub'))
        self.assertTrue(lines[index - 1].startswith('    skip: test_doc ('), lines)
        self.assertIn("(i=1, s='a b')", lines[index - 1])
        self.assertNotIn('unittest の集計', stdout)

    def test_reason_containing_quote_is_shown(self):
        # unittest は理由を repr で出すので、' を含む理由は "…" になる。
        source = r'''
import unittest

class Plain(unittest.TestCase):
    def test_quote(self):
        self.skipTest("cannot open '/x'")
'''
        stdout = self.run_check(source)[0]
        line = self.only_line(stdout.splitlines(), 'cannot open')
        self.assertTrue(line.startswith('    skip: test_quote ('), line)
        self.assertNotIn('unittest の集計', stdout)

    def test_skip_lines_after_fail(self):
        source = SAMPLE.replace(
            '    def test_ok(self):\n',
            "    def test_fail(self):\n        self.fail('x')\n\n    def test_ok(self):\n",
        )
        stdout, _, passed, failed = self.run_check(source)
        lines = stdout.splitlines()
        verdict = lines.index(self.only_line(lines, '[FAIL]'))
        self.assertGreater(lines.index(self.only_line(lines, 'reason-plain')), verdict)
        self.assertEqual((passed, failed), (0, 1))

    def test_unmatched_skip_is_counted(self):
        source = r'''
import sys
import unittest

class Plain(unittest.TestCase):
    def test_noisy(self):
        print('noise', file=sys.stderr)
        self.skipTest('reason-noisy')

    def test_plain_skip(self):
        self.skipTest('reason-plain')
'''
        lines = self.run_check(source)[0].splitlines()
        self.assertEqual(lines.count(count_line(2, 1)), 1, lines)
        self.only_line(lines, 'reason-plain')

    def test_fake_skip_text_is_not_taken(self):
        source = r'''
import sys
import unittest

class Plain(unittest.TestCase):
    def test_noisy(self):
        print("ignored ... skipped 'fake'", file=sys.stderr)
        self.skipTest('reason-real')

    def test_chatty(self):
        print("message ... skipped 'cache'", file=sys.stderr)
'''
        stdout = self.run_check(source)[0]
        self.assertNotIn('fake', stdout)
        self.assertNotIn('cache', stdout)
        self.assertEqual(stdout.splitlines().count(count_line(1, 0)), 1, stdout)

    def test_colored_output_is_read(self):
        stdout = self.run_check(SAMPLE, extra_env={'PYTHON_COLORS': '1'})[0]
        lines = stdout.splitlines()
        self.only_line(lines, 'reason-plain')
        self.only_line(lines, 'reason-doc')
        for line in lines:
            if line.startswith('    skip: '):
                self.assertNotIn('\x1b', line)
        self.assertNotIn('unittest の集計', stdout)

    def test_colored_output_is_read_independent_of_python(self):
        # SGR で色を付けた結果の行と集計の行を、Python の版によらず check() に渡す（#332 の 2）。
        text = ("\x1b[33mtest_c (m.C)\x1b[0m ... \x1b[33mskipped 'reason-color'\x1b[0m\n\n"
                "\x1b[32mOK\x1b[0m (skipped=1)\n")
        stdout = self.run_fake_unittest(text)[0]
        lines = stdout.splitlines()
        skip_lines = [line for line in lines if line.startswith('    skip: ')]
        self.assertEqual(skip_lines, ["    skip: test_c (m.C) ... skipped 'reason-color'"], lines)
        self.assertNotIn('\x1b', stdout)
        self.assertNotIn('unittest の集計', stdout)

    def test_last_summary_line_is_used(self):
        # 集計の行が複数あるときは最後のものを使う（#332 の 6）。最初の `skipped=3` を使うと件数が合わない行が出る。
        text = "OK (skipped=3)\ntest_c (m.C) ... skipped 'r'\nOK (skipped=1)\n"
        stdout = self.run_fake_unittest(text)[0]
        lines = stdout.splitlines()
        self.assertNotIn('unittest の集計', stdout)
        self.assertEqual([line for line in lines if line.startswith('    skip: ')],
                         ["    skip: test_c (m.C) ... skipped 'r'"], lines)

    def test_non_unittest_output_adds_nothing(self):
        stdout = self.run_check_command('printf', "a (b.c) ... skipped 'x'\\n")[0]
        lines = stdout.splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('[PASS]', lines[0])

    def test_no_skip_adds_nothing(self):
        source = r'''
import unittest

class Plain(unittest.TestCase):
    def test_ok(self):
        pass
'''
        lines = self.run_check(source)[0].splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('[PASS]', lines[0])

    def test_unreadable_summary_is_reported(self):
        source = r'''
import os
import unittest

class Plain(unittest.TestCase):
    def test_a_skip(self):
        self.skipTest('reason-a')

    def test_b_exit(self):
        os._exit(0)
'''
        lines = self.run_check(source)[0].splitlines()
        self.only_line(lines, '[PASS]')
        self.assertEqual(lines[-1], UNREADABLE_LINE, lines)

    def unittest_calls(self):
        """test-build.sh の unittest を走らせる check の呼び出しを、`\\` で継いだ行もつないで語に分けて返す。"""
        text = re.sub(r'\\\n[ \t]*', ' ', TEST_BUILD.read_text(encoding='utf-8'))
        calls = []
        for line in text.splitlines():
            if not re.match(r'\s*check "', line) or 'unittest' not in line:
                continue
            words = shlex.split(line, comments=True)
            for index in range(1, len(words)):
                if words[index - 1] == '-m' and words[index] == 'unittest':
                    calls.append(words[index + 1:])
                    break
        return calls

    def test_every_unittest_call_is_verbose(self):
        calls = self.unittest_calls()
        self.assertGreaterEqual(len(calls), 18)
        for rest in calls:
            self.assertIn('-v', rest, rest)
        patterns = {rest[rest.index('-p') + 1] for rest in calls if '-p' in rest}
        self.assertIn('test_test_build_check.py', patterns)
        self.assertEqual(self.parallel_calls(), [
            ['test_launch_preflight'], ['test_claude_project_launch'],
            ['test_c3c_launch'], ['test_overlap_table'], ['test_own_places'], ['test_c3c_config'],
            ['test_runtime_cleanup']])

    def parallel_calls(self):
        """run-unittest-parallel.py を呼ぶ check の行の、道具の後の引数を順に返す。"""
        text = re.sub(r'\\\n[ \t]*', ' ', TEST_BUILD.read_text(encoding='utf-8'))
        calls = []
        for line in text.splitlines():
            if not re.match(r'\s*check "', line) or PARALLEL_TOOL.name not in line:
                continue
            words = shlex.split(line, comments=True)
            for index, word in enumerate(words):
                if word.endswith('/' + PARALLEL_TOOL.name):
                    calls.append(words[index + 1:])
                    break
        return calls

    def run_parallel_check(self, source):
        (self.tmp / 'test_sample.py').write_text(source, encoding='utf-8')
        tool = self.tmp / PARALLEL_TOOL.name
        shutil.copy(PARALLEL_TOOL, tool)
        return self.run_check_command(
            'env', 'PYTHONDONTWRITEBYTECODE=1', 'TEST_JOBS=2', 'python3', str(tool), 'test_sample')

    def test_parallel_tool_skips_go_to_stdout(self):
        source = 'import os\n' + SAMPLE[:SAMPLE.index('class ClassLevel')].replace(
            "        self.skipTest('reason-plain')",
            "        os.write(2, b'note')\n        self.skipTest('reason-plain')")
        stdout, log, passed, failed = self.run_parallel_check(source)
        lines = stdout.splitlines()
        self.assertIn('note', log)
        self.assertIn('test_plain_skip', self.only_line(lines, 'reason-plain'))
        for reason in ('reason-plain', 'reason-doc', 'reason-sub'):
            self.assertTrue(self.only_line(lines, reason).startswith('    skip: '), lines)
        self.assertNotIn('unittest の集計', stdout)
        self.assertEqual((passed, failed), (1, 0))

    def test_parallel_tool_failure_counts_as_fail(self):
        failing = SAMPLE[:SAMPLE.index('class ClassLevel')].replace(
            '    def test_ok(self):\n',
            "    def test_fail(self):\n        self.fail('x')\n\n    def test_ok(self):\n",
        )
        for name, source in (('failure', failing), ('exit', 'import os\nos._exit(0)\n' + SAMPLE)):
            with self.subTest(name=name):
                _, full, passed, failed = self.run_parallel_check(source)
                self.assertEqual((passed, failed), (0, 1))
                if name == 'failure':
                    self.assertIn('FAIL: test_fail', full)
                    self.assertRegex(full, r'(?m)^FAILED \(failures=1, skipped=3\)$')


# 道具の中の関数を差し替える子プロセスの前置き。道具の写しを "tool" として読み、差し替えの後で入口を呼ぶ。
PATCH_HEAD = r'''
import importlib.util, os, signal, subprocess, sys
TOOL = sys.argv[1]
spec = importlib.util.spec_from_file_location('tool', TOOL)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
HERE = os.path.dirname(TOOL)

def record_pids(path=os.path.join(HERE, 'pids')):
    real = subprocess.Popen
    calls = []

    def popen(command, **options):
        child = real(command, **options)
        calls.append(command)
        with open(path, 'a') as stream:
            stream.write('%d\n' % child.pid)
        return child

    subprocess.Popen = popen
    return calls
'''

# 標準エラー出力を詰まらせる差し替え（write のたびに 65536 バイトを書き切るまで os.write を続ける）。
BIG_STDERR = r'''
class Big:
    def write(self, text):
        data = b'x' * 65536
        while data:
            data = data[os.write(2, data):]
        return len(text)

    def flush(self):
        pass

sys.stderr = Big()
'''


def reset_signals():
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT, signal.SIGTERM})


def block_signals():
    reset_signals()
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})


def load_tool():
    spec = importlib.util.spec_from_file_location('parallel_tool', PARALLEL_TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def small_pipe():
    read_end, write_end = os.pipe()
    size = fcntl.fcntl(write_end, fcntl.F_SETPIPE_SZ, 4096)
    assert size < 65536, size
    return read_end, write_end


def wait_readable_bytes(read_end, seconds=30):
    """FIONREAD が 0 でなくなるまで待つ。65536 バイトの 1 回の書き込みは、この小さいパイプでは終わりえない。"""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if int.from_bytes(fcntl.ioctl(read_end, termios.FIONREAD, b'\0' * 4), sys.byteorder):
            return
        time.sleep(0.01)
    raise AssertionError('書き込みで待つ状態にならない')


def wait_until(predicate, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError('条件がそろわない')


class ParallelToolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.dir = self.tmp / 'work'
        self.dir.mkdir()
        self.scratch = self.tmp / 'scratch'
        self.scratch.mkdir()
        self.tool = self.dir / 'run-unittest-parallel.py'
        if PARALLEL_TOOL.exists():
            shutil.copy(PARALLEL_TOOL, self.tool)

    def write_module(self, source, name='test_sample.py', directory=None):
        directory = directory or self.dir
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_text(
            'import os\nimport unittest\nDIR = os.path.dirname(__file__)\n' + textwrap.dedent(source),
            encoding='utf-8')

    def env(self, jobs='3', **extra):
        env = {key: value for key, value in os.environ.items()
               if key not in ('PYTHON_COLORS', 'FORCE_COLOR', 'NO_COLOR', 'TEST_JOBS', 'PYTHONPATH')}
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        env['TMPDIR'] = str(self.scratch)
        if jobs is not None:
            env['TEST_JOBS'] = jobs
        env.update(extra)
        return env

    def run_tool(self, *args, jobs='3', preexec=None, **extra):
        args = args or ('test_sample',)
        result = subprocess.run(
            [sys.executable, '-B', str(self.tool), *args], env=self.env(jobs, **extra),
            capture_output=True, timeout=60, preexec_fn=preexec)
        return (result.returncode, result.stdout.decode('utf-8', 'replace'),
                result.stderr.decode('utf-8', 'replace'))

    def start(self, patch, jobs='3', preexec=reset_signals, **options):
        options.setdefault('stdout', subprocess.DEVNULL)
        options.setdefault('stderr', subprocess.DEVNULL)
        script = PATCH_HEAD + textwrap.dedent(patch) + "\nsys.exit(tool.main(['test_sample']))\n"
        process = subprocess.Popen(
            [sys.executable, '-B', '-c', script, str(self.tool)], env=self.env(jobs),
            preexec_fn=preexec, **options)

        def stop():
            if process.poll() is None:
                process.kill()
                process.wait()

        self.addCleanup(stop)
        return process

    def pids(self, name='pids'):
        path = self.dir / name
        return [int(line) for line in path.read_text().split()] if path.exists() else []

    def assert_gone(self, pids):
        for pid in pids:
            with self.assertRaises(ProcessLookupError, msg=str(pid)):
                os.kill(pid, 0)

    def assert_scratch_empty(self):
        self.assertEqual(os.listdir(self.scratch), [])

    def last_line(self, out):
        return out.rstrip('\n').splitlines()[-1]

    def files(self, prefix):
        return sorted(path.name for path in self.dir.glob(prefix + '*'))

    def test_all_tests_run_once(self):
        self.write_module('\n'.join(
            ['class C(unittest.TestCase):']
            + [f'    def test_{i}(self):\n        open(os.path.join(DIR, "ran-{i}"), "x").close()'
               for i in range(7)]) + '\n')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.files('ran-')), 7)
        self.assertEqual(self.last_line(out), 'OK')
        self.assertIn('Ran 7 tests', out)

    def test_runs_in_parallel(self):
        self.write_module(r'''
            import time
            def meet(name):
                open(os.path.join(DIR, 'meet-' + name), 'w').close()
                deadline = time.monotonic() + 20
                while len([f for f in os.listdir(DIR) if f.startswith('meet-')]) < 3:
                    assert time.monotonic() < deadline
                    time.sleep(0.05)
            class C(unittest.TestCase):
                def test_a(self): meet('a')
                def test_b(self): meet('b')
                def test_c(self): meet('c')
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 0, out)

    def test_job_counts(self):
        self.write_module('\n'.join(
            ['class C(unittest.TestCase):'] + [f'    def test_{i}(self): pass' for i in range(10)]) + '\n')
        default = min(8, len(os.sched_getaffinity(0)), 10)
        for jobs, expected in (('1', 1), ('2', 2), ('50', 10), ('', default), (None, default)):
            with self.subTest(jobs=jobs):
                rc, out, _ = self.run_tool(jobs=jobs)
                self.assertEqual(rc, 0, out)
                self.assertIn(f'（{expected} プロセス）', out)

    def test_invalid_jobs_stop(self):
        self.write_module("open(os.path.join(DIR, 'imported'), 'w').close()\n"
                          'class C(unittest.TestCase):\n    def test_a(self): pass\n')
        for jobs in ('0', '-1', 'abc', ' ', ' 2', '01', '1.5', '10000'):
            with self.subTest(jobs=jobs):
                rc, out, err = self.run_tool(jobs=jobs)
                self.assertEqual(rc, 2, out + err)
                self.assertIn('TEST_JOBS', err)
                self.assertFalse((self.dir / 'imported').exists())

    def test_unordered_ids_match(self):
        self.write_module(r'''
            class C(unittest.TestCase):
                def test_a(self): pass
                def test_b(self): pass
                def test_c(self): pass
            def load_tests(loader, tests, pattern):
                return unittest.TestSuite(list(loader.loadTestsFromTestCase(C))[::-1])
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 0, out)

    def test_failure_is_reported(self):
        self.write_module('\n'.join(
            ['class C(unittest.TestCase):'] + [f'    def test_{i}(self): pass' for i in range(5)]
            + ["    def test_boom(self): self.fail('boom')"]) + '\n')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.last_line(out), 'FAILED (failures=1)')
        self.assertIn('boom', out)

    def test_error_in_each_worker_fails(self):
        for bad in (0, 1, 2):
            with self.subTest(bad=bad):
                body = ['class C(unittest.TestCase):']
                for i in range(3):
                    body.append(f'    def test_{i}(self):\n        ' +
                                ("raise RuntimeError('broken')" if i == bad else 'pass'))
                self.write_module('\n'.join(body) + '\n')
                rc, out, _ = self.run_tool()
                self.assertEqual(rc, 1, out)
                self.assertEqual(self.last_line(out), 'FAILED (errors=1)')
                self.assertIn('broken', out)

    def test_unexpected_success_fails(self):
        self.write_module(r'''
            class C(unittest.TestCase):
                @unittest.expectedFailure
                def test_a(self): pass
                def test_b(self): pass
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn('unexpected successes=1', self.last_line(out))

    def test_skips_are_summed(self):
        self.write_module(r'''
            class C(unittest.TestCase):
                def test_a(self): self.skipTest('r1')
                def test_b(self): self.skipTest('r2')
                def test_c(self):
                    with self.subTest(i=1):
                        self.skipTest('r3')
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.last_line(out), 'OK (skipped=3)')
        self.assertIn('r1', out)
        self.assertIn('r2', out)

    def test_mixed_results_are_all_shown(self):
        self.write_module(r'''
            class C(unittest.TestCase):
                def test_a(self): pass
                def test_b(self): self.skipTest('r1')
                def test_c(self): self.fail('boom')
                def test_d(self): os._exit(0)
            ''')
        rc, out, _ = self.run_tool(jobs='4')
        self.assertEqual(rc, 1, out)
        for text in ('Ran 3 tests', 'r1', 'boom', '結果不明'):
            self.assertIn(text, out)
        self.assertEqual(self.last_line(out), 'FAILED (failures=1, errors=1, skipped=1)')

    def test_killed_worker_fails(self):
        self.write_module(r'''
            import signal
            class C(unittest.TestCase):
                def test_a(self): os.kill(os.getpid(), signal.SIGKILL)
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn('結果不明', out)

    def test_nonzero_exit_after_success_fails(self):
        self.write_module(r'''
            import atexit
            class C(unittest.TestCase):
                def test_a(self): atexit.register(os._exit, 3)
            ''')
        for preexec in (None, ignore_sigchld):
            with self.subTest(preexec=preexec):
                rc, out, _ = self.run_tool(preexec=preexec)
                self.assertEqual(rc, 1, out)
                self.assertRegex(out, r'ERROR: プロセス .*終了コード 3')

    def test_custom_suite_fails(self):
        head = r'''
class C(unittest.TestCase):
    def test_a(self): pass
class Guard(unittest.TestSuite):
    def run(self, result, debug=False):
        raise OSError('prepare failed')
def load_tests(loader, tests, pattern):
    suite = Guard(loader.loadTestsFromTestCase(C))
'''
        for tail in ('    return suite\n', '    return unittest.TestSuite([suite])\n'):
            with self.subTest(tail=tail):
                self.write_module(head + tail)
                rc, out, _ = self.run_tool()
                self.assertEqual(rc, 1, out)
                self.assertIn('Guard', out)
                self.assertEqual(self.last_line(out), 'FAILED (errors=1)')

    def test_patched_suite_fails(self):
        head = r'''
class C(unittest.TestCase):
    def test_a(self): pass
def load_tests(loader, tests, pattern):
    def guard(result, debug=False):
        raise OSError('prepare failed')
    tests.run = guard
'''
        for tail in ('    return tests\n', '    return unittest.TestSuite([tests])\n'):
            with self.subTest(tail=tail):
                self.write_module(head + tail)
                rc, out, _ = self.run_tool()
                self.assertEqual(rc, 1, out)
                self.assertIn('TestSuite（run を足している）', out)
                self.assertEqual(self.last_line(out), 'FAILED (errors=1)')

    def test_exit_while_loading_fails(self):
        for source in (
                'os._exit(0)\n',
                'raise SystemExit(0)\n',
                "raise unittest.SkipTest('whole')\n",
                'def load_tests(loader, tests, pattern):\n    os._exit(0)\n'):
            with self.subTest(source=source):
                self.write_module(source + 'class C(unittest.TestCase):\n    def test_a(self): pass\n')
                rc, out, _ = self.run_tool()
                self.assertEqual(rc, 1, out)
                self.assertEqual(self.last_line(out), 'FAILED (errors=1)')

    def test_import_error_fails(self):
        self.write_module('import no_such_module_x\n')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn('no_such_module_x', out)

    def test_module_must_be_next_to_tool(self):
        source = ("open(os.path.join(DIR, 'imported'), 'w').close()\n"
                  'class C(unittest.TestCase):\n    def test_a(self): pass\n')
        other = self.tmp / 'other'
        self.write_module(source, directory=other)
        for case in ('pythonpath', 'symlink'):
            with self.subTest(case=case):
                extra = {}
                if case == 'pythonpath':
                    extra['PYTHONPATH'] = str(other)
                else:
                    (self.dir / 'test_sample.py').symlink_to(other / 'test_sample.py')
                rc, out, err = self.run_tool(**extra)
                self.assertEqual(rc, 2, out + err)
                self.assertIn('通常のファイル', err)
                self.assertFalse((other / 'imported').exists())
                self.assertFalse((self.dir / 'imported').exists())

    def test_only_the_named_file_runs(self):
        stray = ("open(os.path.join(DIR, 'stray'), 'w').close()\n"
                 'class S(unittest.TestCase):\n    def test_s(self): pass\n')
        self.write_module(stray, name='__init__.py', directory=self.dir / 'other')
        self.write_module('', name='__init__.py', directory=self.dir / 'sub')
        self.write_module(stray, directory=self.dir / 'sub')
        for count, rc_expected, text in ((2, 0, 'Ran 2 tests'), (0, 1, '0 件')):
            with self.subTest(count=count):
                self.write_module('\n'.join(
                    ['class C(unittest.TestCase):', '    pass']
                    + [f'    def test_{i}(self): pass' for i in range(count)]) + '\n')
                rc, out, _ = self.run_tool()
                self.assertEqual(rc, rc_expected, out)
                self.assertIn(text, out)
                self.assertEqual(list(self.dir.rglob('stray')), [])

    def test_cached_bytecode_is_not_used(self):
        self.write_module('class C(unittest.TestCase):\n    def test_source(self): pass\n')
        other = self.tmp / 'compiled.py'
        other.write_text(
            'import unittest\nclass C(unittest.TestCase):\n    def test_cache(self): pass\n',
            encoding='utf-8')
        py_compile.compile(
            str(other), cfile=importlib.util.cache_from_source(str(self.dir / 'test_sample.py')),
            doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 0, out)
        self.assertIn('test_source', out)
        self.assertNotIn('test_cache', out)

    def test_foreign_tests_fail(self):
        self.write_module('class O(unittest.TestCase):\n    def test_o(self): pass\n', name='test_other.py')
        self.write_module(r'''
            import test_other
            def load_tests(loader, tests, pattern):
                return loader.loadTestsFromModule(test_other)
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn('test_other.O.test_o', out)

    def test_bad_arguments_stop(self):
        self.write_module('class C(unittest.TestCase):\n    def test_a(self): pass\n')
        for args in ((), ('test_sample', 'x'), ('sample',), ('test_sample.Case',), ('test_sample.py',),
                     ('test_samp*',), ('../test_sample',), ('',)):
            with self.subTest(args=args):
                result = subprocess.run(
                    [sys.executable, '-B', str(self.tool), *args], env=self.env(),
                    capture_output=True, timeout=60)
                self.assertEqual(result.returncode, 2, result)
                self.assertIn('使い方', result.stderr.decode('utf-8', 'replace'))

    def test_no_tests_fails(self):
        self.write_module('')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn('0 件', out)

    def test_different_discovery_fails(self):
        self.write_module(r'''
            open(os.path.join(DIR, 'loads'), 'a').write('x')
            class C(unittest.TestCase):
                def test_a(self): pass
            class D(unittest.TestCase):
                def test_b(self): pass
            def load_tests(loader, tests, pattern):
                suite = unittest.TestSuite(loader.loadTestsFromTestCase(C))
                if os.path.getsize(os.path.join(DIR, 'loads')) > 1:
                    suite.addTests(loader.loadTestsFromTestCase(D))
                return suite
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn('ERROR: プロセス', out)

    def test_class_skips(self):
        self.write_module(r'''
            class C(unittest.TestCase):
                @classmethod
                def setUpClass(cls):
                    raise unittest.SkipTest('r')
                def test_a(self): pass
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn('test_sample.C.test_a', out)
        self.write_module(r'''
            @unittest.skip('r')
            class C(unittest.TestCase):
                def test_a(self): pass
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.last_line(out), 'OK (skipped=1)')

    def test_result_check_rejects_bad_shapes(self):
        tool = load_tool()
        assigned = ['m.C.test_a']
        good = {'ran': assigned, 'skipped': 0, 'failures': 0, 'errors': 0,
                'expectedFailures': 0, 'unexpectedSuccesses': 0}
        path = self.tmp / 'result.json'

        def reasons(data, returncode=0, text=None):
            path.write_text(json.dumps(data) if text is None else text, encoding='utf-8')
            return tool.check_result(str(path), returncode, assigned)[1]

        self.assertEqual(reasons(good), [])
        bad = {key: {k: v for k, v in good.items() if k != key} for key in good}
        bad.update({
            'negative': dict(good, skipped=-1), 'bool': dict(good, failures=True),
            'string': dict(good, errors='0'), 'ran-not-strings': dict(good, ran=[1]),
            'both-expected': dict(good, expectedFailures=1, unexpectedSuccesses=1),
            'ran-missing': dict(good, ran=[]), 'ran-extra': dict(good, ran=assigned + ['m.C.test_b']),
            'ran-duplicate': dict(good, ran=assigned * 2),
        })
        for name, data in bad.items():
            with self.subTest(name=name):
                self.assertNotEqual(reasons(data), [])
        with self.subTest(name='returncode'):
            self.assertNotEqual(reasons(good, returncode=1), [])
        for name, text in (('truncated', json.dumps(good)[:20]), ('empty', ''), ('not-object', '[]')):
            with self.subTest(name=name):
                path.write_text(text, encoding='utf-8')
                data, why = tool.check_result(str(path), 0, assigned)
                self.assertIsNone(data)
                self.assertIn('有効な結果が得られ', ' '.join(why))
        with self.subTest(name='missing-file'):
            path.unlink()
            data, why = tool.check_result(str(path), 3, assigned)
            self.assertIsNone(data)
            self.assertIn('終了コード 3', ' '.join(why))

    def test_output_without_newline(self):
        self.write_module(r'''
            class C(unittest.TestCase):
                def test_a(self):
                    os.write(2, b'note')
                    self.skipTest('r1')
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 0, out)
        self.assertIn('note', out)
        self.assertRegex(out, r"(?m)^test_a \(.*\) \.\.\. skipped 'r1'$")

    def test_warnings_are_shown_like_unittest(self):
        self.write_module(r'''
            import warnings
            class C(unittest.TestCase):
                def test_a(self):
                    warnings.warn('marker-deprecated', DeprecationWarning)
            ''')
        for options, shown in (('', True), ('ignore', False)):
            with self.subTest(options=options):
                rc, out, _ = self.run_tool(PYTHONWARNINGS=options)
                self.assertEqual(rc, 0, out)
                self.assertEqual('marker-deprecated' in out, shown, out)

    def test_non_utf8_output_passes_through(self):
        self.write_module(r'''
            import sys
            class C(unittest.TestCase):
                def test_a(self):
                    sys.stdout.buffer.write(b'\xff\xfe\n')
            ''')
        result = subprocess.run([sys.executable, '-B', str(self.tool), 'test_sample'], env=self.env(),
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result)
        self.assertIn(b'\xff\xfe', result.stdout)

    def test_stop_kills_stubborn_workers(self):
        body = [textwrap.dedent(r'''
            import signal, time
            def stubborn():
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
                signal.signal(signal.SIGINT, signal.SIG_IGN)
                with open(os.path.join(DIR, 'pid-%d' % os.getpid()), 'w') as stream:
                    stream.write(str(os.getpid()))
                time.sleep(60)
            class C(unittest.TestCase):
            ''')]
        body += [f'    def test_{i}(self): stubborn()\n' for i in range(3)]
        self.write_module(''.join(body))
        for number in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(number=number):
                for path in self.dir.glob('pid-*'):
                    path.unlink()
                process = self.start('')
                wait_until(lambda: len(self.files('pid-')) == 3
                           and all((self.dir / name).read_text() for name in self.files('pid-')))
                pids = [int((self.dir / name).read_text()) for name in self.files('pid-')]
                process.send_signal(number)
                self.assertEqual(process.wait(timeout=10), 128 + number)
                self.assert_gone(pids)
                self.assert_scratch_empty()

    def test_stop_while_output_is_blocked(self):
        self.write_module(r'''
            import sys
            class C(unittest.TestCase):
                def test_a(self):
                    sys.stdout.write('y' * 1000000)
            ''')
        read_end, write_end = small_pipe()
        self.addCleanup(os.close, read_end)
        process = self.start(r'''
            SHOW = os.path.join(HERE, 'writes')
            WRAP = (
                "import importlib.util, os, sys\n"
                "spec = importlib.util.spec_from_file_location('tool', sys.argv[1])\n"
                "tool = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(tool)\n"
                "real = os.write\n"
                "def write(fd, data):\n"
                "    if fd == 1:\n"
                "        with open(sys.argv[3], 'a') as stream:\n"
                "            stream.write('%d\\n' % len(data))\n"
                "    return real(fd, data)\n"
                "os.write = write\n"
                "tool.main(['--show', sys.argv[2]])\n")
            real = subprocess.Popen

            def popen(command, **options):
                if '--show' in command:
                    command = [sys.executable, '-c', WRAP, TOOL, command[-1], SHOW]
                child = real(command, **options)
                with open(os.path.join(HERE, 'pids'), 'a') as stream:
                    stream.write('%d\n' % child.pid)
                return child

            subprocess.Popen = popen
            ''', stdout=write_end)
        os.close(write_end)
        wait_readable_bytes(read_end)
        self.assertEqual((self.dir / 'writes').read_text().split()[0], '65536')
        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(timeout=10), 143)
        self.assert_gone(self.pids())
        self.assert_scratch_empty()

    def test_stop_while_parent_error_is_blocked(self):
        self.write_module('class C(unittest.TestCase):\n    def test_a(self): pass\n')
        for number in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(number=number):
                read_end, write_end = small_pipe()
                self.addCleanup(os.close, read_end)
                process = self.start(BIG_STDERR + textwrap.dedent(r'''
                    def mkdtemp(*args, **kwargs):
                        raise OSError('no space')
                    tool.tempfile.mkdtemp = mkdtemp
                    '''), stderr=write_end)
                os.close(write_end)
                wait_readable_bytes(read_end)
                process.send_signal(number)
                self.assertEqual(process.wait(timeout=10), -number)

    def test_stop_while_usage_error_is_blocked(self):
        self.write_module('class C(unittest.TestCase):\n    def test_a(self): pass\n')
        for number in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(number=number):
                read_end, write_end = small_pipe()
                self.addCleanup(os.close, read_end)
                process = self.start(BIG_STDERR, jobs='0', preexec=block_signals, stderr=write_end)
                os.close(write_end)
                wait_readable_bytes(read_end)
                process.send_signal(number)
                self.assertEqual(process.wait(timeout=10), -number)

    def test_closed_output_fails(self):
        self.write_module('class C(unittest.TestCase):\n    def test_a(self): pass\n')
        for case, preexec in (('stderr-read', None), ('stderr-full', None),
                              ('stderr-read', ignore_sigchld)):
            with self.subTest(case=case, preexec=preexec):
                read_end, write_end = os.pipe()
                os.close(read_end)
                options = {'stdout': write_end}
                if case == 'stderr-read':
                    options['stderr'] = subprocess.PIPE
                else:
                    err_read, err_write = small_pipe()
                    self.addCleanup(os.close, err_read)
                    os.set_blocking(err_write, False)
                    try:
                        while True:
                            os.write(err_write, b'x' * 4096)
                    except BlockingIOError:
                        pass
                    os.set_blocking(err_write, True)
                    options['stderr'] = err_write
                process = subprocess.Popen(
                    [sys.executable, '-B', str(self.tool), 'test_sample'], env=self.env(),
                    preexec_fn=preexec, **options)
                self.addCleanup(process.kill)
                os.close(write_end)
                if case == 'stderr-full':
                    os.close(err_write)
                    self.assertEqual(process.wait(timeout=10), 1)
                else:
                    _, err = process.communicate(timeout=10)
                    self.assertEqual((process.returncode, err), (1, b''))
                self.assert_scratch_empty()

    def test_worker_dies_before_writing(self):
        self.write_module(r'''
            open(os.path.join(DIR, 'loads'), 'a').write('x')
            if os.path.getsize(os.path.join(DIR, 'loads')) > 1:
                try:
                    open(os.path.join(DIR, 'mark'), 'x').close()
                except FileExistsError:
                    pass
                else:
                    os._exit(0)
            class C(unittest.TestCase):
                def test_0(self): self.skipTest('r0')
                def test_1(self): self.skipTest('r1')
                def test_2(self): self.skipTest('r2')
            ''')
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn('結果不明', out)
        self.assertEqual(sum(f"skipped 'r{i}'" in out for i in range(3)), 2, out)
        self.assertIn('Ran 2 tests', out)
        self.assertEqual(self.last_line(out), 'FAILED (errors=1, skipped=2)')

    def test_unreadable_file_does_not_hide_the_rest(self):
        rest = self.dir / 'rest'
        rest.write_bytes(b'rest\n')
        first = self.dir / 'first'
        order = self.dir / 'order.json'
        order.write_text(json.dumps([['file', str(first)], ['file', str(rest)], ['text', 'OK']]))
        for case in ('missing', 'breaks'):
            with self.subTest(case=case):
                patch = ''
                if case == 'breaks':
                    patch = textwrap.dedent(r'''
                        import builtins
                        class Broken:
                            def __init__(self):
                                self.count = 0
                            def read(self, size):
                                self.count += 1
                                if self.count == 1:
                                    return b'note'
                                raise OSError('broken')
                            def __enter__(self):
                                return self
                            def __exit__(self, *exc):
                                return False
                        def fake(path, *args, **kwargs):
                            if str(path).endswith('/first'):
                                return Broken()
                            return builtins.open(path, *args, **kwargs)
                        tool.open = fake
                        ''')
                script = PATCH_HEAD + patch + '\nsys.exit(tool.show_items(sys.argv[2]))\n'
                result = subprocess.run(
                    [sys.executable, '-B', '-c', script, str(self.tool), str(order)],
                    env=self.env(), capture_output=True, timeout=30)
                out = result.stdout.decode('utf-8', 'replace')
                self.assertEqual(result.returncode, 1, out + result.stderr.decode())
                lines = out.splitlines()
                error = next(i for i, line in enumerate(lines) if line.startswith('ERROR: 表示できません'))
                self.assertLess(error, lines.index('rest'))
                self.assertLess(lines.index('rest'), lines.index('OK'))
                if case == 'breaks':
                    self.assertIn('note', lines[:error])

    def test_stop_between_discovery_and_workers(self):
        self.write_module('class C(unittest.TestCase):\n    def test_a(self): pass\n')
        process = self.start(r'''
            calls = record_pids()
            real = tool.read_ids

            def read_ids(path):
                result = real(path)
                os.kill(os.getpid(), signal.SIGTERM)
                with open(os.path.join(HERE, 'called'), 'w') as stream:
                    stream.write('%d' % len(calls))
                return result

            tool.read_ids = read_ids
            ''')
        self.assertEqual(process.wait(timeout=30), 143)
        self.assertEqual((self.dir / 'called').read_text(), '1')
        self.assertEqual(len(self.pids()), 1)
        self.assert_scratch_empty()

    def test_stop_during_spawn(self):
        self.write_module('class C(unittest.TestCase):\n    def test_a(self): pass\n'
                          '    def test_b(self): pass\n')
        for when in ('discover', 'second-worker'):
            with self.subTest(when=when):
                (self.dir / 'pids').unlink(missing_ok=True)
                process = self.start(f'WHEN = {when!r}\n' + textwrap.dedent(r'''
                    record_pids()
                    real = subprocess.Popen
                    workers = []

                    def popen(command, **options):
                        child = real(command, **options)
                        if '--run' in command:
                            workers.append(child)
                        if (WHEN == 'discover' and '--discover' in command) or (
                                WHEN == 'second-worker' and len(workers) == 2 and '--run' in command):
                            os.kill(os.getpid(), signal.SIGTERM)
                        return child

                    subprocess.Popen = popen
                    '''))
                self.assertEqual(process.wait(timeout=30), 143)
                self.assert_gone(self.pids())
                self.assert_scratch_empty()

    def test_stop_during_cleanup(self):
        self.write_module('class C(unittest.TestCase):\n    def test_a(self): pass\n'
                          '    def test_b(self): pass\n')
        cases = {
            'success-then-term': r'''
                real = tool.shutil.rmtree
                def rmtree(path, *args, **kwargs):
                    os.kill(os.getpid(), signal.SIGTERM)
                    real(path, *args, **kwargs)
                tool.shutil.rmtree = rmtree
                ''',
            'int-then-term': r'''
                real = tool.shutil.rmtree
                def rmtree(path, *args, **kwargs):
                    os.kill(os.getpid(), signal.SIGTERM)
                    real(path, *args, **kwargs)
                tool.shutil.rmtree = rmtree
                real_popen = subprocess.Popen
                def popen(command, **options):
                    child = real_popen(command, **options)
                    if '--show' in command:
                        os.kill(os.getpid(), signal.SIGINT)
                    return child
                subprocess.Popen = popen
                ''',
            'term-then-oserror': r'''
                def rmtree(path, *args, **kwargs):
                    os.kill(os.getpid(), signal.SIGTERM)
                    raise OSError('cannot remove')
                tool.shutil.rmtree = rmtree
                ''',
        }
        for name, expected in (('success-then-term', 143), ('int-then-term', 130), ('term-then-oserror', 143)):
            with self.subTest(name=name):
                for left in self.scratch.iterdir():
                    shutil.rmtree(left)
                process = self.start(cases[name])
                self.assertEqual(process.wait(timeout=30), expected)
                if name != 'term-then-oserror':
                    self.assert_scratch_empty()

    def test_stop_while_making_tmpdir(self):
        self.write_module('class C(unittest.TestCase):\n    def test_a(self): pass\n')
        process = self.start(r'''
            record_pids()
            real = tool.tempfile.mkdtemp

            def mkdtemp(*args, **kwargs):
                path = real(*args, **kwargs)
                os.kill(os.getpid(), signal.SIGTERM)
                return path

            tool.tempfile.mkdtemp = mkdtemp
            ''')
        self.assertEqual(process.wait(timeout=30), 143)
        self.assertEqual(self.pids(), [])
        self.assert_scratch_empty()

    def test_two_signals_at_once(self):
        self.write_module('class C(unittest.TestCase):\n    def test_a(self): pass\n'
                          '    def test_b(self): pass\n')
        process = self.start(r'''
            record_pids()
            real = subprocess.Popen
            workers = []

            def popen(command, **options):
                child = real(command, **options)
                if '--run' in command:
                    workers.append(child)
                    if len(workers) == 2:
                        os.kill(os.getpid(), signal.SIGTERM)
                        os.kill(os.getpid(), signal.SIGINT)
                return child

            subprocess.Popen = popen
            ''')
        self.assertIn(process.wait(timeout=30), (130, 143))
        self.assert_gone(self.pids())
        self.assert_scratch_empty()

    def test_workers_do_not_inherit_blocked_signals(self):
        self.write_module(r'''
            import signal

            def check():
                blocked = signal.pthread_sigmask(signal.SIG_BLOCK, [])
                assert signal.SIGINT not in blocked and signal.SIGTERM not in blocked, blocked

            check()

            class C(unittest.TestCase):
                def test_a(self): check()
            ''')
        rc, out, err = self.run_tool(preexec=reset_signals)
        self.assertEqual(rc, 0, out + err)

    def test_ignored_signal_stays_ignored(self):
        self.write_module(r'''
            import time
            class C(unittest.TestCase):
                def test_a(self):
                    open(os.path.join(DIR, 'started'), 'w').close()
                    deadline = time.monotonic() + 20
                    while not os.path.exists(os.path.join(DIR, 'sent')):
                        assert time.monotonic() < deadline
                        time.sleep(0.02)
            ''')

        def ignore_term():
            reset_signals()
            signal.signal(signal.SIGTERM, signal.SIG_IGN)

        process = self.start('', preexec=ignore_term)
        wait_until(lambda: (self.dir / 'started').exists())
        process.send_signal(signal.SIGTERM)
        (self.dir / 'sent').write_text('')
        self.assertEqual(process.wait(timeout=30), 0)

    def test_spawn_failure_stops_started_workers(self):
        self.write_module(r'''
            import time
            class C(unittest.TestCase):
                def test_a(self): time.sleep(60)
                def test_b(self): time.sleep(60)
            ''')
        process = self.start(r'''
            record_pids()
            real = subprocess.Popen
            workers = []

            def popen(command, **options):
                if '--run' in command:
                    if workers:
                        raise OSError('cannot start')
                    workers.append(None)
                return real(command, **options)

            subprocess.Popen = popen
            ''')
        self.assertNotEqual(process.wait(timeout=30), 0)
        self.assertEqual(len(self.pids()), 2)
        self.assert_gone(self.pids())
        self.assert_scratch_empty()

    def test_leftover_grandchild_does_not_hang(self):
        # 孫は alive がある間だけ待つ。一時ディレクトリが消えると自分で終わるので、記録した PID に
        # 信号を送らない（PID が別のプロセスに渡っていても止めない）。通知が届かなくても 120 秒で終わる
        (self.dir / 'alive').touch()
        self.write_module(r'''
            import subprocess
            class C(unittest.TestCase):
                def test_a(self):
                    subprocess.Popen(['sh', '-c',
                                      'n=0; while [ -e "$1" ] && [ $n -lt 1200 ]; do sleep 0.1; n=$((n+1)); done',
                                      'sh', os.path.join(DIR, 'alive')])
            ''')
        started = time.monotonic()
        rc, out, _ = self.run_tool()
        self.assertEqual(rc, 0, out)
        self.assertLess(time.monotonic() - started, 15)


if __name__ == '__main__':
    unittest.main()
