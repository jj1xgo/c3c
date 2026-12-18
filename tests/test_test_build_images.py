"""test-build.sh のテスト用イメージの名前・印・--clean の対象の試験（#346）。

--clean は、一時の checkout に写した test-build.sh を、ダミーの podman だけが見える PATH で入口から走らせる。
ほかは、関数の定義だけを取り出して bash で走らせる。実物の podman には届かせない。
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from test_test_build_tmp_root import TEST_BUILD, extract_functions

MARK = 'io.c3c.test-checkout'
MARK_PATH = 'io.c3c.test-checkout-path'
OTHER = 'f' * 64

# 状態は $FAKE_STATE の JSON、呼び出しは $FAKE_CALLS に 1 行 1 JSON。知らない形は rc 99 で落とす。
FAKE_PODMAN = '#!' + sys.executable + r'''
import json, os, sys
args = sys.argv[1:]
with open(os.environ['FAKE_CALLS'], 'a') as calls:
    calls.write(json.dumps(args) + '\n')
path = os.environ['FAKE_STATE']
with open(path) as f:
    state = json.load(f)
images, busy, fail = state['images'], state.get('busy', []), state.get('fail', [])

def save():
    with open(path, 'w') as f:
        json.dump(state, f)

def die(rc, text):
    sys.stderr.write(text + '\n')
    sys.exit(rc)

def find(ref):
    if ref.startswith('sha256:'):
        ref = ref[7:]
    if ref in images:
        return ref, None
    last = ref.rsplit('/', 1)[-1]
    tag = ref if ':' in last else ref + ':latest'
    for image, data in images.items():
        if tag in data['tags']:
            return image, tag
    return None, None

if args[:2] == ['image', 'exists'] and len(args) == 3:
    if 'exists' in fail:
        die(125, 'Error: exists failed')
    sys.exit(0 if find(args[2])[0] else 1)
if args == ['images', '-q', '--no-trunc', '--filter', 'label=io.c3c.test-checkout']:
    if 'images' in fail:
        die(125, 'Error: images failed')
    for image, data in images.items():
        if 'io.c3c.test-checkout' in data['labels']:
            for _ in data['tags'] or ['']:
                print('sha256:' + image)
    for image in state.get('gone_after_list', []):
        del images[image]
    save()
    sys.exit(0)
if args[:3] == ['image', 'inspect', '--format'] and len(args) == 5:
    if 'inspect' in fail:
        die(125, 'Error: inspect failed')
    image, _ = find(args[4])
    if image is None:
        die(125, 'Error: no such image')
    if args[3] == '{{range .RepoTags}}{{println .}}{{end}}':
        tags = images[image]['tags']
        print('\n'.join(tags + ['']))
        if image in state.get('gone_after_tags', []):
            del images[image]
            save()
        move = state.get('move_after_tags')
        if move and move['tag'] in tags:
            tags.remove(move['tag'])
            images[move['to']]['tags'].append(move['tag'])
            save()
        sys.exit(0)
    for key in ('io.c3c.test-checkout', 'io.c3c.test-checkout-path'):
        if args[3] == '{{index .Labels "%s"}}' % key:
            print(images[image]['labels'].get(key, ''))
            sys.exit(0)
if args[:1] == ['rmi'] and len(args) == 2 and not args[1].startswith('-'):
    image, tag = find(args[1])
    if image is None:
        die(1, 'Error: image not known')
    if args[1] in busy:
        die(2, 'Error: image is in use by a container')
    tags = images[image]['tags']
    if tag is None and len(tags) > 1:
        die(125, 'Error: image is referenced in multiple repositories')
    if tag is not None:
        tags.remove(tag)
    if tag is None or not tags:
        del images[image]
    save()
    sys.exit(0)
die(99, 'unexpected podman call: %r' % (args,))
'''


def sha256(text):
    return hashlib.sha256(os.fsencode(str(text))).hexdigest()


def clean_env(**values):
    """外側の TEST_*・TMPDIR と、bash の挙動を変えるもの（export された関数、BASH_ENV など）を受け継がない環境。"""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('TEST_', 'BASH_FUNC_'))
           and key not in ('BASH_ENV', 'ENV', 'BASHOPTS', 'SHELLOPTS', 'TMPDIR')}
    env.update({key: str(value) for key, value in values.items()})
    return env


def extract_array(testcase, name):
    match = re.search(rf'^{name}=\(.*?\)\n', TEST_BUILD.read_text(encoding='utf-8'), re.M | re.S)
    if match is None:
        testcase.fail(f'test-build.sh に配列 {name} の定義が無い')
    return match.group(0)


class FakePodmanCase(unittest.TestCase):
    """ダミーの podman の置き場・状態・呼び出しの記録。bash は必ず run_bash() から走らせる。"""

    def setUp(self):
        work = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(work.cleanup)
        self.work = Path(os.path.realpath(work.name))
        self.bin = self.work / 'bin'
        self.bin.mkdir()
        self.write_command('podman', FAKE_PODMAN)
        self.state = self.work / 'state.json'
        self.calls_file = self.work / 'calls'
        self.calls_file.touch()
        self.set_state({})

    def write_command(self, name, text):
        path = self.bin / name
        path.write_text(text, encoding='utf-8')
        path.chmod(0o755)

    def set_state(self, images, **extra):
        self.state.write_text(json.dumps(dict(images=images, **extra)), encoding='utf-8')

    def images(self):
        return json.loads(self.state.read_text(encoding='utf-8'))['images']

    def calls(self):
        return [json.loads(line) for line in self.calls_file.read_text(encoding='utf-8').splitlines()]

    def run_bash(self, *argv, cwd=None, **extra):
        env = clean_env(FAKE_STATE=self.state, FAKE_CALLS=self.calls_file)
        env['PATH'] = f'{self.bin}:{env["PATH"]}'
        env.update({key: str(value) for key, value in extra.items()})
        # 実物の podman に届かせない（--clean は消すので、走らせる前に毎回見る）
        self.assertEqual(shutil.which('podman', path=env['PATH']), str(self.bin / 'podman'))
        return subprocess.run(['bash', *map(str, argv)], cwd=cwd, env=env,
                              capture_output=True, text=True, check=False)

    def make_checkout(self, name):
        checkout = self.work / name
        checkout.mkdir(parents=True)
        shutil.copy(TEST_BUILD, checkout / 'test-build.sh')
        return checkout

    def run_clean(self, checkout, cwd=None, **extra):
        return self.run_bash(f'{checkout}/test-build.sh', '--clean', cwd=cwd, **extra)


def image(tags=(), mark=None, path=None):
    labels = {}
    if mark is not None:
        labels[MARK] = mark
    if path is not None:
        labels[MARK_PATH] = str(path)
    return {'tags': list(tags), 'labels': labels}


def made_by(checkout, *tags):
    return image(tags, sha256(checkout), checkout)


def default_name(checkout):
    return f'localhost/claude-test-{sha256(checkout)[:16]}'


class ImageNameTests(FakePodmanCase):
    def shown_name(self, script, cwd=None, **extra):
        result = self.run_bash(script, '--clean', cwd=cwd, **extra)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        names = re.findall(r'^テストイメージを削除します: (.*)$', result.stdout, re.M)
        self.assertEqual(len(names), 1, result.stdout)
        return names[0]

    def test_names_differ_between_checkouts(self):
        a, b = self.make_checkout('a'), self.make_checkout('b')
        self.assertEqual(self.shown_name(a / 'test-build.sh'), default_name(a))
        self.assertEqual(self.shown_name(b / 'test-build.sh'), default_name(b))
        self.assertNotEqual(default_name(a), default_name(b))

    def test_name_is_same_through_symlink(self):
        a = self.make_checkout('a')
        (self.work / 'link').symlink_to(a)
        self.assertEqual(self.shown_name(self.work / 'link' / 'test-build.sh'), default_name(a))

    def test_name_follows_symlink_to_the_script(self):
        # 本体への symlink は、置いた側でなく、実体の checkout の名前になる（直接・相対・多段。名前の末尾の改行も）
        a, b = self.make_checkout('a'), self.make_checkout('b')
        (b / 'test-build.sh').unlink()
        (b / 'test-build.sh').symlink_to(a / 'test-build.sh')
        (b / 'relative').symlink_to('../a/test-build.sh')
        (b / 'hop').symlink_to('next\n')
        (b / 'next\n').symlink_to('../a/test-build.sh')
        (b / 'next').symlink_to('../c/test-build.sh')
        self.make_checkout('c')
        for script, cwd in ((b / 'test-build.sh', None), ('b/relative', self.work), ('relative', b),
                            (b / 'hop', None), ('hop', b)):
            with self.subTest(script=script):
                self.assertEqual(self.shown_name(script, cwd=cwd), default_name(a))

    def test_unresolvable_script_stops(self):
        a = self.make_checkout('a')
        piped = self.run_bash('-c', 'cat "$1" | bash /dev/stdin --clean', '_', a / 'test-build.sh', cwd=a)
        results = [piped]
        for body in ('exit 1', 'exit 0', 'printf a/test-build.sh', 'printf /nonexistent/test-build.sh',
                     f'printf {a}/test-build.sh; exit 1'):
            self.write_command('readlink', f'#!/bin/sh\n{body}\n')
            results.append(self.run_clean(a, cwd=self.work))
        for result in results:
            with self.subTest(args=result.args):
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn('ERROR:', result.stderr)
        self.assertEqual(self.calls(), [])

    def test_name_does_not_depend_on_spelling(self):
        # 先頭の //、相対の綴り、ディレクトリなし、CDPATH の設定で名前が変わらない
        a = self.make_checkout('a')
        for script, cwd, extra in ((f'/{a}/test-build.sh', None, {}),
                                   ('a/test-build.sh', self.work, {'CDPATH': self.work}),
                                   ('./test-build.sh', a, {}),
                                   ('test-build.sh', a, {})):
            with self.subTest(script=script):
                self.assertEqual(self.shown_name(script, cwd=cwd, **extra), default_name(a))

    def test_parent_directory_named_dash(self):
        # cd -- - は OLDPWD へ移る。別の checkout の名前と印で消さないこと
        dash, other = self.make_checkout('-'), self.make_checkout('other')
        result = self.run_bash('--', '-/test-build.sh', '--clean', cwd=self.work, OLDPWD=other)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'テストイメージを削除します: {default_name(dash)}\n', result.stdout)

    def test_test_image_overrides_name(self):
        a = self.make_checkout('a')
        self.assertEqual(self.shown_name(a / 'test-build.sh', TEST_IMAGE='localhost/x:a'), 'localhost/x:a')

    def test_hash_failure_stops(self):
        a = self.make_checkout('a')
        for body in ('exit 1', 'exit 0', 'echo zz; exit 0'):
            self.write_command('sha256sum', f'#!/bin/sh\ncat >/dev/null\n{body}\n')
            for extra in ({}, {'TEST_IMAGE': 'localhost/x:a'}):
                with self.subTest(body=body, extra=extra):
                    result = self.run_clean(a, **extra)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn('ERROR:', result.stderr)
                    self.assertEqual(self.calls(), [])

    def test_newline_in_checkout_path_stops(self):
        a = self.make_checkout('a')
        (self.work / 'a\n').mkdir()
        os.link(a / 'test-build.sh', self.work / 'a\n' / 'test-build.sh')
        self.make_checkout('a\nb')
        for name in ('a\n', 'a\nb'):
            with self.subTest(name=name):
                result = self.run_clean(self.work / name)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn('ERROR:', result.stderr)
                self.assertEqual(self.calls(), [])

    def test_known_short_collisions_are_split(self):
        function = extract_functions(self, 'test_full_hash')
        hashes = []
        for path in ('/tmp/c3c-81692', '/tmp/c3c-85950'):
            result = self.run_bash('-c', f'{function}test_full_hash "$1"', '_', path)
            self.assertEqual((result.returncode, result.stdout), (0, sha256(path) + '\n'), result.stderr)
            hashes.append(result.stdout)
        self.assertEqual(hashes[0][:8], hashes[1][:8])
        self.assertNotEqual(hashes[0][:16], hashes[1][:16])


class BuiltNameTests(FakePodmanCase):
    """test-build.sh の先頭（名前と印を決める所）を一時の checkout で走らせ、決まった値を見る。"""

    def names(self, checkout, **extra):
        source = TEST_BUILD.read_text(encoding='utf-8')
        head = source[:source.index('\nLOG_DIR=')]
        script = checkout / 'head.sh'
        script.write_text(head + '\nprintf \'%s\\n\' "$IMAGE" "${#TEST_BUILD_LABEL[@]}" "${TEST_BUILD_LABEL[@]}"'
                          '\nfor suffix in "${TEST_IMAGE_SUFFIXES[@]}"; do printf \'%s\\n\' "${LATER_IMAGE}-${suffix}"; done\n',
                          encoding='utf-8')
        result = self.run_bash(script, **extra)
        self.assertEqual((result.returncode, result.stderr), (0, ''), result.stdout)
        lines = result.stdout.splitlines()
        count = int(lines[1])
        return lines[0], lines[2:2 + count], lines[2 + count:]

    def test_later_names_do_not_meet_names_of_other_checkouts(self):
        # 片方の後半の名前が、もう片方が TEST_IMAGE で指定した名前と重なると、相手のイメージを消す（#356）
        a, b = self.make_checkout('a'), self.make_checkout('b')
        body, _, later = self.names(a, TEST_IMAGE='localhost/x:a')
        self.assertEqual(body, 'localhost/x:a')
        self.assertEqual(len(set(later)), 11)
        self.assertIn(f'localhost/x:a-{sha256(a)[:16]}-neg1', later)
        prefix = f'localhost/x:a-{sha256(a)[:16]}-'
        for name in ['localhost/x:a'] + ['localhost/x:a-' + name.removeprefix(prefix) for name in later]:
            with self.subTest(name=name):
                other, _, other_later = self.names(b, TEST_IMAGE=name)
                self.assertEqual(set(later) & {other, *other_later}, set())
                self.assertNotIn(body, other_later)

    def test_default_later_names_differ_between_checkouts(self):
        a, b = self.make_checkout('a'), self.make_checkout('b')
        (body_a, _, later_a), (body_b, _, later_b) = self.names(a), self.names(b)
        self.assertEqual((body_a, body_b), (default_name(a), default_name(b)))
        self.assertEqual({body_a, *later_a} & {body_b, *later_b}, set())

    def test_label_is_the_mark_that_clean_reads(self):
        a = self.make_checkout('a b=c$x 日本')
        _, label, _ = self.names(a)
        self.assertEqual(label, ['--label', f'{MARK}={sha256(a)}', '--label', f'{MARK_PATH}={a}'])


class FakeIsolationTests(FakePodmanCase):
    def test_outer_bash_functions_do_not_reach_the_child(self):
        # 外側で export された podman 関数や BASH_ENV があると、子の bash はダミーより先にそれを使う
        startup = self.work / 'startup'
        startup.write_text('podman() { echo outer; }\n', encoding='utf-8')
        outer = {'BASH_FUNC_podman%%': '() { echo outer; }', 'BASH_ENV': str(startup), 'ENV': str(startup)}
        with unittest.mock.patch.dict(os.environ, outer):
            result = self.run_bash('-c', 'type -t podman; type -P podman')
        self.assertEqual(result.stdout, f'file\n{self.bin}/podman\n', result.stderr)


class GuardTests(FakePodmanCase):
    OWN = 'a' * 64
    NAME = 'localhost/claude-test-0123456789abcdef'

    def guard(self, mode, name=NAME, **extra):
        script = (extract_functions(self, 'image_mark', 'guard_test_image')
                  + extract_array(self, 'TEST_IMAGE_SUFFIXES')
                  + f'CHECKOUT_HASH={self.OWN}; IMAGE="$2"; LATER_IMAGE="$2-{self.OWN[:16]}"; guard_test_image "$1"')
        return self.run_bash('-c', script, '_', mode, name, **extra)

    def assert_refused(self, result, name):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('ERROR:', result.stderr)
        self.assertIn(name, result.stderr)

    def test_build_refuses_other_checkout(self):
        self.set_state({'1': image([self.NAME + ':latest', 'localhost/x:a'], OTHER)})
        for mode in ('full', 'build'):
            self.assert_refused(self.guard(mode), self.NAME)
            self.assert_refused(self.guard(mode, 'localhost/x:a', TEST_IMAGE='localhost/x:a'), 'localhost/x:a')

    def test_build_refuses_derived_name_of_other_checkout(self):
        name = f'{self.NAME}-{self.OWN[:16]}-neg1'
        self.set_state({'1': image([name + ':latest'], OTHER)})
        self.assert_refused(self.guard('full'), name)
        for mode in ('build', 'use'):  # 本体だけをビルドする段と、読むだけの段は、後半の名前を使わない
            self.assertEqual(self.guard(mode).returncode, 0)

    def test_build_refuses_unmarked_derived_names(self):
        # 後半の段はこの名前を上書きして消す。印の無いものは、誰が作ったか分からない（#353）
        listed = re.search(r'\((.*)\)', extract_array(self, 'TEST_IMAGE_SUFFIXES'), re.S).group(1).split()
        self.assertEqual(len(listed), 11)
        for suffix in listed:
            with self.subTest(suffix=suffix):
                name = f'localhost/x:a-{self.OWN[:16]}-{suffix}'
                self.set_state({'1': image([name])})
                result = self.guard('full', 'localhost/x:a', TEST_IMAGE='localhost/x:a')
                self.assert_refused(result, name)
                self.assertIn(f'podman rmi {name}', result.stderr)
                self.assertEqual(list(self.images()), ['1'])
                for mode in ('build', 'use'):
                    self.assertEqual(self.guard(mode, 'localhost/x:a', TEST_IMAGE='localhost/x:a').returncode, 0)
        self.set_state({'1': image([f'localhost/x:a-{self.OWN[:16]}-neg1'], self.OWN)})
        self.assertEqual(self.guard('full', 'localhost/x:a', TEST_IMAGE='localhost/x:a').returncode, 0)

    def test_use_refuses_default_name_of_other_checkout(self):
        self.set_state({'1': image([self.NAME + ':latest'], OTHER)})
        self.assert_refused(self.guard('use'), self.NAME)

    def test_use_allows_named_image_of_other_checkout(self):
        self.set_state({'1': image(['localhost/x:a'], OTHER)})
        result = self.guard('use', 'localhost/x:a', TEST_IMAGE='localhost/x:a')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_own_unmarked_and_missing_are_allowed(self):
        for images in ({'1': image([self.NAME + ':latest'], self.OWN)},
                       {'1': image([self.NAME + ':latest'])}, {}):
            self.set_state(images)
            for mode in ('full', 'build', 'use'):
                with self.subTest(images=images, mode=mode):
                    result = self.guard(mode)
                    self.assertEqual((result.returncode, result.stderr), (0, ''))

    def test_query_failure_stops(self):
        for fail in ('exists', 'inspect'):
            self.set_state({'1': image([self.NAME + ':latest'], self.OWN)}, fail=[fail])
            for mode in ('full', 'build', 'use'):
                with self.subTest(fail=fail, mode=mode):
                    self.assert_refused(self.guard(mode), self.NAME)

    def test_modes_look_only_at_names_they_write(self):
        # 入口から走らせる。守りを通ると静的チェックへ進む（その先は、ダミーの curl で止まる）
        checkout = self.make_checkout('checkout')
        self.write_command('curl', '#!/bin/sh\nexit 22\n')
        later = f'localhost/x:a-{sha256(checkout)[:16]}-neg1'
        for images, argv, passes in (({'1': image([later])}, ['--build-only'], True),
                                     ({'1': image([later])}, [], False),
                                     ({'1': image(['localhost/x:a'], OTHER)}, ['--build-only'], False)):
            with self.subTest(images=images, argv=argv):
                self.set_state(images)
                result = self.run_bash(checkout / 'test-build.sh', *argv, TEST_IMAGE='localhost/x:a')
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual('## 静的チェック' in result.stdout, passes, result.stdout)
                self.assertEqual('テストイメージの名前を使えない' in result.stdout, not passes)
                self.assertEqual(self.images(), images)

    def test_guard_is_wired(self):
        source = TEST_BUILD.read_text(encoding='utf-8')
        build = re.search(r'^if ! guard_output=\$\(guard_test_image "\$guard_mode" 2>&1\); then\n(.*?)^fi\n',
                          source, re.M | re.S)
        self.assertIsNotNone(build)
        self.assertLess(build.end(), source.index('log "## 静的チェック"'))
        self.assertLess(build.end(), source.index('log "## ビルド"'))
        self.assertRegex(build.group(1), r'check ".*" false\n\s*finish_by_result\n')
        body = extract_functions(self, 'run_config_ro_tests')
        use = re.search(r'^  if ! guard_output=\$\(guard_test_image use 2>&1\); then\n(.*?)^  fi\n',
                        body, re.M | re.S)
        self.assertIsNotNone(use)
        self.assertLess(use.end(), body.index('podman tag'))
        self.assertRegex(use.group(1), r'check ".*" false\n(.*\n)*\s*return\n')


class CleanTests(FakePodmanCase):
    def setUp(self):
        super().setUp()
        self.a = self.make_checkout('a')
        self.b = self.make_checkout('b')
        self.name = default_name(self.a)

    def assert_rc(self, result, rc):
        self.assertEqual(result.returncode, rc, result.stdout + result.stderr)

    def test_clean_removes_only_own(self):
        others = {
            '5': made_by(self.b, default_name(self.b) + ':latest'),
            '6': image(['localhost/claude-test:latest']),
            '7': image(),
        }
        self.set_state({
            '1': made_by(self.a, self.name + ':latest'),
            '2': made_by(self.a, self.name + '-neg1:latest'),
            '3': made_by(self.a),
            '4': made_by(self.a, 'localhost/p:latest', 'localhost/q:1'),
            **others,
        })
        result = self.run_clean(self.a)
        self.assert_rc(result, 0)
        self.assertEqual(self.images(), others)
        self.assertNotIn('イメージがない', result.stdout)
        for call in self.calls():
            self.assertFalse({'prune', '-f', '--force'} & set(call), call)

    def test_clean_through_symlink_to_the_script_keeps_the_link_side(self):
        (self.b / 'test-build.sh').unlink()
        (self.b / 'test-build.sh').symlink_to(self.a / 'test-build.sh')
        others = {'2': made_by(self.b, default_name(self.b) + ':latest'), '3': made_by(self.b)}
        self.set_state({'1': made_by(self.a, self.name + ':latest'), **others})
        self.assert_rc(self.run_clean(self.b), 0)
        self.assertEqual(self.images(), others)

    def test_clean_odd_paths(self):
        names = ('a b=c$x 日本', 'a b=c$x 日本2', 'A b=c$x 日本')
        checkouts = [self.make_checkout(name) for name in names]
        self.set_state({str(i): made_by(c, f'localhost/i{i}:latest') for i, c in enumerate(checkouts)})
        result = self.run_clean(checkouts[0], BASHOPTS='nocasematch')
        self.assert_rc(result, 0)
        self.assertEqual(sorted(self.images()), ['1', '2'])
        self.assertNotIn('podman rmi', result.stdout)

    def test_clean_shows_orphans_without_removing(self):
        gone = self.work / 'gone $x'
        images = {
            '1' * 64: made_by(gone, 'localhost/claude-test-deadbeef:latest', 'localhost/x:y'),
            '2' * 64: made_by(gone),
        }
        self.set_state(images)
        result = self.run_clean(self.a)
        self.assert_rc(result, 0)
        self.assertEqual(self.images(), images)
        lines = [line.strip() for line in result.stdout.splitlines()]
        self.assertEqual(lines.count(str(gone).replace(' ', '\\ ').replace('$', '\\$')), 2, result.stdout)
        self.assertIn('podman rmi localhost/claude-test-deadbeef:latest localhost/x:y', lines)
        self.assertIn('podman rmi ' + '2' * 12, lines)

    def test_clean_reports_hash_failure_of_orphan(self):
        self.set_state({'1' * 64: made_by(self.work / 'gone', 'localhost/x:y')})
        count = self.work / 'hash-count'
        self.write_command('sha256sum', '#!/bin/bash\nprintf x >>"$COUNT"\n'
                           '[ "$(wc -c <"$COUNT")" -le 1 ] || { cat >/dev/null; exit 1; }\n'
                           f'exec {shutil.which("sha256sum")} "$@"\n')
        result = self.run_clean(self.a, COUNT=count)
        self.assert_rc(result, 1)
        self.assertIn('ERROR:', result.stderr)
        self.assertNotIn('イメージがない', result.stdout)

    def test_clean_does_not_show_others(self):
        images = {
            '1' * 64: made_by(self.b, 'localhost/live:latest'),
            '2' * 64: image(['localhost/liar:latest'], OTHER, self.work / 'gone'),
            '3' * 64: image(['localhost/nopath:latest'], OTHER),
        }
        self.set_state(images)
        result = self.run_clean(self.a)
        self.assert_rc(result, 0)
        self.assertEqual(self.images(), images)
        for text in ('localhost/live', 'localhost/liar', 'localhost/nopath', 'podman rmi', str(self.b)):
            self.assertNotIn(text, result.stdout + result.stderr)

    def test_clean_by_test_image_removes_unlabeled(self):
        self.set_state({'1': image(['localhost/claude-test:latest'])})
        self.assert_rc(self.run_clean(self.a, TEST_IMAGE='localhost/claude-test'), 0)
        self.assertEqual(self.images(), {})

    def test_clean_refuses_named_image_of_other_checkout(self):
        images = {'1': made_by(self.b, 'localhost/x:a')}
        self.set_state(images)
        result = self.run_clean(self.a, TEST_IMAGE='localhost/x:a')
        self.assert_rc(result, 1)
        self.assertIn('ERROR:', result.stderr)
        self.assertIn('localhost/x:a', result.stderr)
        self.assertEqual(self.images(), images)

    def test_clean_rechecks_mark_before_rmi(self):
        tag = self.name + '-neg1:latest'
        self.set_state({'1': made_by(self.a, tag), '2': made_by(self.b)},
                       move_after_tags={'tag': tag, 'to': '2'})
        result = self.run_clean(self.a)
        self.assert_rc(result, 1)
        self.assertEqual(self.images()['2']['tags'], [tag])
        self.assertIn('ERROR:', result.stderr)

    def test_clean_reports_rmi_failure(self):
        busy = self.name + '-neg1:latest'
        self.set_state({'1': made_by(self.a, self.name + ':latest'), '2': made_by(self.a, busy),
                        '3': made_by(self.a)}, busy=[busy])
        result = self.run_clean(self.a)
        self.assert_rc(result, 1)
        self.assertIn('image is in use', result.stderr)
        self.assertEqual(sorted(self.images()), ['2'])
        self.assertNotIn('イメージがない', result.stdout)

    def test_clean_named_unlabeled_busy(self):
        self.set_state({'1': image(['localhost/claude-test:latest'])}, busy=['localhost/claude-test'])
        result = self.run_clean(self.a, TEST_IMAGE='localhost/claude-test')
        self.assert_rc(result, 1)
        self.assertIn('image is in use', result.stderr)
        self.assertNotIn('イメージがない', result.stdout)

    def test_clean_skips_images_removed_meanwhile(self):
        # 一覧を取った後に、並走する別の checkout が自分のイメージを消しても、失敗にしない
        for when in ('gone_after_list', 'gone_after_tags'):
            with self.subTest(when=when):
                self.set_state({'1': made_by(self.b, 'localhost/live:latest'),
                                '2': made_by(self.a, self.name + '-x:latest')}, **{when: ['1']})
                result = self.run_clean(self.a)
                self.assert_rc(result, 0)
                self.assertEqual(self.images(), {})
                self.assertNotIn('ERROR:', result.stderr)

    def assert_query_failure(self, fail):
        images = {'1': made_by(self.a, self.name + ':latest'), '2': made_by(self.a)}
        self.set_state(images, fail=[fail])
        result = self.run_clean(self.a)
        self.assert_rc(result, 1)
        self.assertIn('ERROR:', result.stderr)
        self.assertNotIn('イメージがない', result.stdout)
        return images

    def test_clean_reports_list_failure(self):
        self.assert_query_failure('images')

    def test_clean_reports_exists_failure(self):
        self.assert_query_failure('exists')

    def test_clean_reports_inspect_failure(self):
        self.assertEqual(self.assert_query_failure('inspect'), self.images())
        # 今の名前のものが無く、一覧のものだけが読めないとき。まだあるのに「無くなった」と飛ばさない
        self.set_state({'1': made_by(self.a)}, fail=['inspect'])
        result = self.run_clean(self.a)
        self.assert_rc(result, 1)
        self.assertIn('ERROR:', result.stderr)
        self.assertEqual(list(self.images()), ['1'])

    def test_clean_with_nothing(self):
        result = self.run_clean(self.a)
        self.assert_rc(result, 0)
        self.assertIn('イメージがない', result.stdout)
        self.assertEqual(result.stderr, '')


def code_lines():
    """test-build.sh の、`\\` の継続をつなぎ、コメントだけの行を除いた行。"""
    source = re.sub(r'\\\n[ \t]*', '', TEST_BUILD.read_text(encoding='utf-8'))
    return [line for line in source.splitlines() if not line.lstrip().startswith('#')]


class StaticNameTests(unittest.TestCase):
    def test_no_fixed_image_names(self):
        fixed = [line for line in code_lines() if 'localhost/claude-test' in line]
        self.assertEqual(fixed, ['IMAGE="${TEST_IMAGE:-localhost/claude-test-${CHECKOUT_HASH:0:16}}"'])
        suffixes = []
        for line in code_lines():
            assigned = re.fullmatch(r'(\w+)_IMAGE=(.*)', line)
            if assigned:
                if assigned.group(1) == 'LATER':
                    self.assertEqual(assigned.group(2), '"${IMAGE}-${CHECKOUT_HASH:0:16}"')
                    continue
                derived = re.fullmatch(r'"\$\{LATER_IMAGE\}-([a-z0-9-]+)"', assigned.group(2))
                self.assertIsNotNone(derived, line)
                suffixes.append(derived.group(1))
        self.assertEqual(len(suffixes), 11)
        self.assertEqual(len(set(suffixes)), 11)
        listed = re.search(r'\((.*)\)', extract_array(self, 'TEST_IMAGE_SUFFIXES'), re.S).group(1).split()
        self.assertEqual(sorted(listed), sorted(suffixes))

    def test_every_build_has_the_label(self):
        # check の説明の引用（"podman build … の形）は呼び出しに数えない
        builds = [rest for line in code_lines() for rest in re.findall(r'(?<!")\bpodman build\b(.*)', line)]
        self.assertEqual(len(builds), 13)
        for rest in builds:
            self.assertTrue(rest.startswith(' "${TEST_BUILD_LABEL[@]}" '), rest)

    def test_no_host_wide_prune_or_forced_rmi(self):
        for line in code_lines():
            for text in ('podman image prune', 'podman rmi -f', 'podman rmi --force'):
                self.assertNotIn(text, line)


# run_config_ro_tests 用の podman。引数を $FAKE_CALLS に残す。`image exists` は $DEST_MARK があれば宛先だけ rc 0。
CONFIG_RO_PODMAN = r'''#!/bin/bash
printf '%s\n' "$*" >>"$FAKE_CALLS"
case "$1 ${2:-}" in
  "image exists")
    [[ "$3" == *_claude-auth-workspace:latest ]] || exit 1
    exit "${DEST_EXISTS_RC:-1}" ;;
  "image inspect") [[ -z "${DEST_INSPECT_RC:-}" ]] || exit "$DEST_INSPECT_RC"; printf '%s\n' "${DEST_MARK:-}"; exit 0 ;;
  tag\ *) exit "${TAG_RC:-1}" ;;
  compose\ *) printf 'CLAUDE_CONFIG_DIR=%s\n' "$CLAUDE_CONFIG_DIR" >>"$COMPOSE_ENV"; exit 0 ;;
  rmi\ *) exit 0 ;;
esac
exit 99
'''


class ConfigRoCase(FakePodmanCase):
    """run_config_ro_tests を取り出して走らせる形。log と check は記録するだけで、check は中身を走らせない。"""

    OWN = 'a' * 64

    def setUp(self):
        super().setUp()
        self.write_command('podman', CONFIG_RO_PODMAN)
        self.checks = self.work / 'checks'
        self.check_args = self.work / 'check-args'
        self.compose_env = self.work / 'compose-env'
        self.log_out = self.work / 'log'
        self.tmp = self.work / 't'
        self.tmp.mkdir()

    def run_tests(self, own=OWN, image_name='localhost/x:a', override='', **extra):
        for path in (self.checks, self.check_args, self.compose_env, self.log_out, self.calls_file):
            path.write_text('', encoding='utf-8')
        script = (extract_functions(self, 'run_config_ro_tests', 'test_full_hash', 'guard_test_image', 'image_mark',
                                    'launcher_tmp_root_guard', 'launcher_physical_dir', 'launcher_tmp_safe_chars',
                                    'launcher_tmp_display', 'launcher_tmp_in_fixed_mount')
                  + extract_array(self, 'TEST_IMAGE_SUFFIXES')
                  + 'log() { printf \'%s\\n\' "$*" >>"$LOG_OUT"; }\n'
                  'check() { printf \'%s|%s\\n\' "$1" "$2" >>"$CHECKS"; printf \'%s\\n\' "$*" >>"$CHECK_ARGS"; }\n'
                  'CONFIG_RO_DIRS=(d); CONFIG_RO_FILES=(f)\n'
                  f'{override}\n'
                  'SCRIPT_DIR="$1"; CHECKOUT_HASH="$2"; IMAGE="$3"; PASS=0; FAIL=0; run_config_ro_tests; echo "FAIL=$FAIL"')
        extra = dict({'TMPDIR': self.tmp}, **extra)
        return self.run_bash('-c', script, '_', TEST_BUILD.parent, own, image_name,
                             LOG_OUT=self.log_out, CHECKS=self.checks, CHECK_ARGS=self.check_args,
                             COMPOSE_ENV=self.compose_env, **extra)

    def podman_calls(self):
        """照会（image exists / inspect）を除いた呼び出し。"""
        return [line for line in self.calls_file.read_text(encoding='utf-8').splitlines()
                if not line.startswith(('image exists ', 'image inspect '))]

    def failed_checks(self):
        lines = self.checks.read_text(encoding='utf-8').splitlines()
        self.assertTrue(all(line.endswith('|false') for line in lines), lines)
        return lines


class ConfigRoProjectTests(ConfigRoCase):
    def destination(self):
        calls = self.podman_calls()
        self.assertEqual(len(calls), 1, calls)
        verb, _, target = calls[0].split(' ')
        self.assertEqual(verb, 'tag')
        return target

    def expected(self, own, name):
        return f'localhost/claude-test-config-ro-{sha256(f"{own}:{name}")[:16]}_claude-auth-workspace:latest'

    def test_default_project_follows_checkout_and_image(self):
        for own, name in ((self.OWN, 'localhost/x:a'), ('b' * 64, 'localhost/x:a'), (self.OWN, 'localhost/x:b')):
            with self.subTest(own=own[:1], name=name):
                result = self.run_tests(own, name)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.destination(), self.expected(own, name))

    def test_refuses_occupied_destination(self):
        destination = self.expected(self.OWN, 'localhost/x:a')
        for extra in ({'DEST_MARK': OTHER}, {'DEST_MARK': ''}, {'DEST_INSPECT_RC': 125}):
            with self.subTest(extra=extra):
                self.run_tests(DEST_EXISTS_RC=0, **extra)
                self.assertEqual(self.podman_calls(), [])
                self.assertEqual(len(self.failed_checks()), 1)
                self.assertIn(f'podman rmi {destination}', self.log_out.read_text(encoding='utf-8'))
                self.assertEqual(list(self.tmp.iterdir()), [])
        with self.subTest('照会の失敗'):
            self.run_tests(DEST_EXISTS_RC=125)
            self.assertEqual(self.podman_calls(), [])
            self.assertEqual(len(self.failed_checks()), 1)
            self.assertEqual(list(self.tmp.iterdir()), [])
        with self.subTest('自分の印'):
            self.run_tests(DEST_EXISTS_RC=0, DEST_MARK=self.OWN)
            self.assertEqual(self.destination(), destination)

    def test_project_override(self):
        self.run_tests(TEST_COMPOSE_PROJECT='p1')
        self.assertEqual(self.destination(), 'localhost/p1_claude-auth-workspace:latest')

    def test_hash_failure_is_a_fail(self):
        self.run_tests(override='test_full_hash() { return 1; }')
        self.assertEqual(self.podman_calls(), [])
        self.assertEqual(len(self.failed_checks()), 1)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_refused_image_leaves_nothing(self):
        self.run_tests(override='guard_test_image() { return 1; }')
        self.assertEqual(self.podman_calls(), [])
        self.assertEqual(len(self.failed_checks()), 1)
        self.assertEqual(list(self.tmp.iterdir()), [])


class ConfigRoTmpTests(ConfigRoCase):
    """設定の保護の試験の仮の置き場（#337）。"""

    def test_unsafe_tmpdir_does_not_start_podman(self):
        target = self.tmp / 'x:y'
        target.mkdir()
        (self.tmp / 'link').symlink_to(target)
        result = self.run_tests(TMPDIR=self.tmp / 'link')
        self.assertEqual(self.calls_file.read_text(encoding='utf-8'), '')
        self.assertEqual(result.stdout, 'FAIL=1\n', result.stderr)
        log = self.log_out.read_text(encoding='utf-8')
        for text in ('[FAIL]', 'TMPDIR=/tmp', '設定の保護の試験'):
            self.assertIn(text, log)
        self.assertNotIn('ランチャー', log)
        self.assertEqual(list(target.iterdir()), [])

    def test_symlink_name_with_colon_is_resolved(self):
        (self.tmp / 'safe').mkdir()
        (self.tmp / 'p:q').symlink_to('safe')
        self.run_tests(TMPDIR=self.tmp / 'p:q', TAG_RC=0)
        used = self.compose_env.read_text(encoding='utf-8')
        self.assertIn(f'CLAUDE_CONFIG_DIR={self.tmp}/safe/', used)
        self.assertNotIn('p:q', used + self.check_args.read_text(encoding='utf-8'))
        self.assertIn(f'C3C_HOME_MOUNT_RO_SOURCE={self.tmp}/safe/', self.check_args.read_text(encoding='utf-8'))
        self.assertEqual(list((self.tmp / 'safe').iterdir()), [])

    def test_tag_failure_leaves_nothing(self):
        self.run_tests(TAG_RC=1)
        self.assertEqual(len(self.podman_calls()), 1)
        self.assertEqual(len(self.failed_checks()), 1)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_second_or_third_tmp_failure_leaves_nothing(self):
        # 1 回目は入口の守りが使う
        for nth in (2, 3, 4):
            with self.subTest(nth=nth):
                count = self.work / f'count{nth}'
                self.run_tests(TAG_RC=0, COUNT=count, NTH=nth, override=(
                    'mktemp() { printf x >>"$COUNT"; [ "$(wc -c <"$COUNT")" -ne "$NTH" ] || return 1; command mktemp "$@"; }'))
                self.assertEqual(len(count.read_text()), nth)
                self.assertEqual(self.calls_file.read_text(encoding='utf-8'), '')
                self.assertEqual(len(self.failed_checks()), 1)
                self.assertEqual(list(self.tmp.iterdir()), [])

    def test_tmpdir_changed_after_the_guard(self):
        # 入口の守りは試しに作ったものを見るだけなので、実際に使う 3 つも 1 つずつ見る
        for nth in (2, 3, 4):
            with self.subTest(nth=nth):
                work = self.work / f'switch{nth}'
                (work / 'safe').mkdir(parents=True)
                (work / 'x:y').mkdir()
                (work / 'link').symlink_to('safe')
                count = self.work / f'switch-count{nth}'
                self.run_tests(TMPDIR=work / 'link', TAG_RC=0, COUNT=count, NTH=nth, LINK=work / 'link', override=(
                    'mktemp() { printf x >>"$COUNT"; [ "$(wc -c <"$COUNT")" -ne "$NTH" ] || ln -sfn x:y "$LINK"; '
                    'command mktemp "$@"; }'))
                self.assertEqual(self.calls_file.read_text(encoding='utf-8'), '')
                self.assertEqual(len(self.failed_checks()), 1)
                self.assertEqual(list((work / 'safe').iterdir()) + list((work / 'x:y').iterdir()), [])

    def test_used_tmp_in_fixed_mount_is_refused(self):
        # 固定のマウント先の判定も、入口（1 回目）だけでなく、実際に使う 3 つに当てる
        for nth in (2, 3, 4):
            with self.subTest(nth=nth):
                count = self.work / f'fixed-count{nth}'
                self.run_tests(TAG_RC=0, COUNT=count, NTH=nth, override=(
                    'launcher_tmp_in_fixed_mount() { printf x >>"$COUNT"; [ "$(wc -c <"$COUNT")" -eq "$NTH" ]; }'))
                self.assertEqual(len(count.read_text()), nth)
                self.assertEqual(self.calls_file.read_text(encoding='utf-8'), '')
                self.assertEqual(len(self.failed_checks()), 1)
                self.assertEqual(list(self.tmp.iterdir()), [])

    def test_mode_stops_when_used_tmp_is_unsafe(self):
        # 入口の守りの後に置き場が変わったとき、--config-ro-only は podman もランチャー側の試験も始めない
        checkout = self.make_checkout('checkout')
        self.write_command('mktemp', '#!/bin/bash\nprintf x >>"$COUNT"\n'
                           '[ "$(wc -c <"$COUNT")" -ne "$NTH" ] || ln -sfn x:y "$LINK"\n'
                           f'exec {shutil.which("mktemp")} "$@"\n')
        for nth in (2, 3, 4):
            with self.subTest(nth=nth):
                work = self.work / f'mode{nth}'
                (work / 'safe').mkdir(parents=True)
                (work / 'x:y').mkdir()
                (work / 'link').symlink_to('safe')
                result = self.run_bash(checkout / 'test-build.sh', '--config-ro-only', TMPDIR=work / 'link',
                                       COUNT=self.work / f'mode-count{nth}', NTH=nth, LINK=work / 'link')
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn('結果: PASS=0  FAIL=1\n', result.stdout)
                self.assertNotIn('launcher_sandbox_init', result.stdout)
                self.assertEqual(self.calls_file.read_text(encoding='utf-8'), '')
                self.assertEqual(list((work / 'safe').iterdir()) + list((work / 'x:y').iterdir()), [])

    def test_mode_stops_after_the_guard(self):
        # --config-ro-only の入口から走らせ、続くランチャー側の試験も始めないこと
        checkout = self.make_checkout('checkout')
        target = self.tmp / 'x:y'
        target.mkdir()
        (self.tmp / 'link').symlink_to(target)
        result = self.run_bash(checkout / 'test-build.sh', '--config-ro-only', TMPDIR=self.tmp / 'link')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('結果: PASS=0  FAIL=1\n', result.stdout)
        self.assertNotIn('launcher_sandbox_init', result.stdout)
        self.assertEqual(self.calls_file.read_text(encoding='utf-8'), '')


class RunnerIsolationTests(FakePodmanCase):
    """ランチャーの試験が、checkout の .build-context/ でなく使い捨ての写しを使う（#351）。"""

    FUNCTIONS = ('launcher_sandbox_init', 'launcher_sandbox_cleanup', 'copy_launcher_runner', 'launcher_physical_dir',
                 'launcher_tmp_safe_chars', 'launcher_tmp_display', 'finish_by_result')

    def setUp(self):
        super().setUp()
        self.checkout = self.work / 'checkout'
        self.checkout.mkdir()
        listed = re.search(r'\((.*)\)', extract_array(self, 'LAUNCHER_RUNNER_FILES'), re.S).group(1).split()
        for name in listed:
            shutil.copy(TEST_BUILD.parent / name, self.checkout)
        self.tmp = self.work / 't'
        self.tmp.mkdir()

    def run_caller(self):
        script = (extract_functions(self, *self.FUNCTIONS) + extract_array(self, 'LAUNCHER_RUNNER_FILES') + r"""
log() { printf '%s\n' "$*"; }
caller() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR"
  launcher_sandbox_init
  [[ "$SCRIPT_DIR" == "$root/runner" ]] && echo in-runner
  [[ -x "$SCRIPT_DIR/c3c" ]] && echo executable
  mkdir -p "$CHECKOUT/.build-context/other-12345678"
  echo seed >"$CHECKOUT/.build-context/other-12345678/seed"
  launcher_sandbox_cleanup
  [[ ! -e "$root" ]] && echo removed
}
PASS=0; FAIL=0; SCRIPT_DIR=$CHECKOUT
caller
[[ "$SCRIPT_DIR" == "$CHECKOUT" ]] && echo restored
""")
        return self.run_bash('-c', script, CHECKOUT=self.checkout, TMPDIR=self.tmp)

    def test_checkout_build_context_is_untouched(self):
        (self.checkout / '.build-context').mkdir()
        result = self.run_caller()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        seed = self.checkout / '.build-context' / 'other-12345678' / 'seed'
        self.assertTrue(seed.exists(), '別のプロジェクトのビルドコンテキストが消えた')
        self.assertEqual(result.stdout.split(), ['in-runner', 'executable', 'removed', 'restored'])

    def test_copy_failure_stops(self):
        (self.checkout / 'compose.yml').unlink()
        result = self.run_caller()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('[FAIL] launcher_sandbox_init', result.stdout)
        self.assertIn('結果: PASS=0  FAIL=1\n', result.stdout)
        self.assertNotIn('in-runner', result.stdout)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_every_sandbox_caller_localizes_script_dir(self):
        source = TEST_BUILD.read_text(encoding='utf-8')
        callers = []
        for name, body in re.findall(r'^(\w+)\(\) \{\n(.*?)^\}\n', source, re.M | re.S):
            lines = [line.strip() for line in body.splitlines()]
            if 'launcher_sandbox_init' not in lines:
                continue
            callers.append(name)
            before = lines[:lines.index('launcher_sandbox_init')]
            self.assertTrue(any(line.startswith('local ') and 'SCRIPT_DIR="$SCRIPT_DIR"' in line for line in before), name)
        self.assertEqual(len(callers), 15, callers)
        self.assertEqual(source.count('\n  launcher_sandbox_init\n'), 15)
        for text in ('before_ctx', 'NEW_BUILD_CONTEXT'):
            self.assertNotIn(text, source)


if __name__ == '__main__':
    unittest.main()
