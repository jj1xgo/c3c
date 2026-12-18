"""test-build.sh の check() が unittest の skip を端末に出すことの試験（#323）。

test-build.sh から check() の定義だけを取り出し、本物の unittest の出力で走らせる。
"""

import os
import re
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

TEST_BUILD = Path(__file__).resolve().parents[1] / 'test-build.sh'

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
        self.assertGreaterEqual(len(calls), 19)
        for rest in calls:
            self.assertIn('-v', rest, rest)
        patterns = {rest[rest.index('-p') + 1] for rest in calls if '-p' in rest}
        for name in ('test_c3c_launch.py', 'test_test_build_check.py'):
            self.assertIn(name, patterns)


if __name__ == '__main__':
    unittest.main()
