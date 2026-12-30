#!/usr/bin/env python3
"""c3c がホストで自分のために使う場所（起動台帳・ビルドの材料の置き場・checkout の固定のファイル）の名前が、symlink か
想定と違う種類のときの試験。承認の記録は tests/test_claude_project_launch.py が見る。

どの場面でも、先のファイルの中身と許可が変わらないことを shape() で見る。
"""

import os
import re
import shlex
import shutil
import stat
import subprocess
import unittest
from pathlib import Path

from test_c3c_launch import REPO, RwLaunchCase

NOTICE = '起動台帳 {} が symlink か、通常ファイルではありません。'
OWN_FAIL = 'c3c が自分で使う場所: FAIL'
NEWLINE_NOTICE = '対象のパスに改行が含まれるため'
ODD_KINDS = ('link', 'dangling', 'dir', 'fifo')


class OwnPlacesCase(RwLaunchCase):
    """場所を違う種類のものに替える補助と、変わっていないことを見る補助。試験は持たない。"""

    def setUp(self):
        super().setUp()
        self.ledger = self.state_dir / 'projects'
        self.stage = self.runner / '.build-context' / self.project_name()

    def remove(self, path):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif os.path.lexists(path):
            path.unlink()

    def put(self, path, kind, real='file'):
        """path を kind のものに替える。link なら、outside に作った先（real が file なら空のファイル、dir なら空の
        ディレクトリ）のパスを返す。ほかは None。"""
        self.remove(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == 'link':
            target = self.outside / 'target'
            self.remove(target)
            if real == 'dir':
                target.mkdir()
            else:
                target.write_text('')
            path.symlink_to(target)
            return target
        if kind == 'dangling':
            path.symlink_to(self.outside / 'nowhere')
        elif kind == 'dir':
            path.mkdir()
        elif kind == 'file':
            path.write_text('')
        elif kind == 'fifo':
            os.mkfifo(path)
        else:
            raise ValueError(kind)
        return None

    def shape(self, path):
        """path 自身と下の全部の、(相対パス, 種類, 許可, 中身)。symlink は辿らず、指す先の綴りを中身とする。"""
        entries = []

        def add(item):
            if not os.path.lexists(item):
                return
            mode = os.lstat(item).st_mode
            if stat.S_ISLNK(mode):
                body = os.readlink(item)
            elif stat.S_ISREG(mode):
                body = item.read_bytes()
            else:
                body = None
            entries.append((os.path.relpath(item, path), stat.S_IFMT(mode), stat.S_IMODE(mode), body))
            if stat.S_ISDIR(mode):
                for child in sorted(item.iterdir()):
                    add(child)

        add(path)
        return entries

    def run_out(self, *args, **kwargs):
        result = self.run_c3c(*args, **kwargs)
        return result, result.stdout + result.stderr

    def podman_args(self):
        return [call['args'] for call in self.calls]


class LedgerTests(OwnPlacesCase):
    """起動台帳が symlink か通常ファイルでなければ、読まず、書かず、許可も変えず、操作ごとに決まった形で知らせる。"""

    def setUp(self):
        super().setUp()
        self.other = self.root / 'other'
        self.other.mkdir()

    def odd_ledger(self, kind, *lines):
        """台帳を kind にする。link の先には lines（無ければ self.proj と self.other）を許可 644 で置く。"""
        target = self.put(self.ledger, kind)
        if target is not None:
            target.write_text(''.join(f'{line}\n' for line in (lines or (self.proj, self.other))))
            target.chmod(0o644)

    def places(self):
        return self.shape(self.ledger), self.shape(self.outside)

    def test_launch_warns_and_continues(self):
        for kind in ODD_KINDS:
            for args in ((), ('-b',)):
                with self.subTest(kind=kind, args=args):
                    self.reset()
                    self.odd_ledger(kind)
                    before = self.places()
                    result, out = self.run_out(*args, str(self.proj))
                    self.assertEqual(result.returncode, 0, out)
                    self.assertEqual(len(self.main_runs()), 1)
                    self.assertIn('WARNING: ' + NOTICE.format(self.ledger), out)
                    self.assertEqual(self.places(), before)

    def assert_reported_once(self, out):
        self.assertEqual(out.count(NOTICE.format(self.ledger)), 1, out)
        self.assertEqual([line for line in out.splitlines() if line.startswith('[FAIL]')],
                         [line for line in out.splitlines() if line.startswith('[FAIL] 起動台帳 ')], out)
        self.assertNotIn('Python 3 または project-images.py がないため', out)
        self.assertIn(OWN_FAIL, out)
        self.assertEqual([args for args in self.podman_args() if args[:1] == ['rmi']], [])

    def each_check(self, target_sets, judge):
        """--check と --check --clean-missing を、台帳の 4 つの形と、runner に project-images.py が在る形・無い形で走らせ、
        形ごとの subTest の中で judge(対象, 結果, 出力) を呼ぶ。"""
        helper = self.runner / 'project-images.py'
        kept = helper.read_bytes()
        for present in (True, False):
            if present:
                helper.write_bytes(kept)
            else:
                helper.unlink()
            for kind in ODD_KINDS:
                for option in ((), ('--clean-missing',)):
                    for targets in target_sets:
                        with self.subTest(helper=present, kind=kind, option=option, targets=len(targets)):
                            self.reset()
                            self.odd_ledger(kind)
                            before = self.places()
                            result, out = self.run_out('--check', *option, *map(str, targets))
                            judge(targets, result, out)
                            self.assertEqual(self.places(), before)

    def test_check_with_directory_fails_but_diagnoses(self):
        def judge(targets, result, out):
            self.assertEqual(result.returncode, 1, out)
            self.assertIn('[FAIL] ' + NOTICE.format(self.ledger), out)
            for target in targets:
                self.assertIn(f'=== {target} ===', out)
            # 台帳を使わない、対象ごとの診断は、イメージの行も含めて続く
            self.assertEqual(out.count('[OK]   イメージ既ビルド: '), len(targets), out)
            self.assertIn('台帳と照らすイメージの一括の診断・清掃をしません', out)
            self.assertNotIn('→ 結果: FAIL', out)
            self.assert_reported_once(out)

        self.each_check(((self.proj,), (self.proj, self.other)), judge)

    def test_check_all_does_not_read(self):
        def judge(_targets, result, out):
            self.assertEqual(result.returncode, 1, out)
            self.assertIn('検査対象: 0 プロジェクト', out)
            self.assertNotIn('起動台帳が空です', out)
            self.assert_reported_once(out)

        self.each_check(((),), judge)

    def make_stage(self):
        self.stage.mkdir(parents=True, exist_ok=True)
        (self.stage / 'entrypoint.sh').write_text('')

    def test_clean_keeps_lines_and_cleans_the_rest(self):
        for kind in ODD_KINDS:
            with self.subTest(kind=kind):
                self.reset()
                self.odd_ledger(kind)
                self.make_stage()
                before = self.places()
                result, out = self.run_out('--clean', str(self.proj))
                self.assertEqual(result.returncode, 0, out)
                self.assertIn('WARNING: ' + NOTICE.format(self.ledger), out)
                self.assertFalse(self.stage.exists())
                self.assertIn(['image', 'prune', '-f'], self.podman_args())    # 終わりまで進んだ
                self.assertEqual(self.places(), before)

    def test_clean_with_closed_stderr_reaches_the_end(self):
        for kind in ODD_KINDS:
            with self.subTest(kind=kind):
                self.reset()
                self.odd_ledger(kind)
                self.make_stage()
                before = self.places()
                result = self.run_c3c('--clean', str(self.proj), command_prefix=('bash', '-c', 'exec bash "$0" "$@" 2>&-'))
                self.assertEqual(self.places(), before)
                self.assertEqual(result.returncode, 0)
                self.assertFalse(self.stage.exists())
                self.assertIn(['image', 'prune', '-f'], self.podman_args())

    def test_clean_of_missing_directory_stops(self):
        gone = self.root / 'gone'
        for kind in ODD_KINDS:
            with self.subTest(kind=kind):
                self.reset()
                self.odd_ledger(kind, gone, self.other)
                before = self.places()
                result, out = self.run_out('--clean', str(gone))
                self.assertEqual(result.returncode, 1, out)
                self.assertIn('WARNING: ' + NOTICE.format(self.ledger), out)
                self.assertIn('起動台帳で対象を確認できません', out)
                self.assertEqual(self.places(), before)

    def test_newline_directory_does_not_touch_ledger(self):
        target = self.root / 'new\nline'
        (target / '.c3c').mkdir(parents=True)
        for kind in (*ODD_KINDS, None):
            for mode, args in (('launch', ()), ('check', ('--check',)), ('clean', ('--clean',))):
                with self.subTest(kind=kind, mode=mode):
                    self.reset()
                    if kind is not None:
                        self.odd_ledger(kind)
                    before = self.places()
                    result, out = self.run_out(*args, str(target))
                    if mode == 'check':
                        self.assertEqual('[FAIL] ' + NOTICE.format(self.ledger) in out, kind is not None, out)
                        if kind is not None:
                            self.assertEqual(result.returncode, 1, out)
                    else:
                        self.assertNotIn(NOTICE.format(self.ledger), out)
                        # 台帳が無ければ、--clean には飛ばすものが無い
                        self.assertEqual(out.count(NEWLINE_NOTICE), 0 if mode == 'clean' and kind is None else 1, out)
                    if mode == 'clean':
                        self.assertEqual(result.returncode, 0, out)
                    self.assertEqual(self.places(), before)

    def test_symlinked_state_directory_still_works(self):
        real_state = self.directory(self.outside / 'state')
        self.link(self.state_dir, real_state)
        result, out = self.run_out(str(self.proj))
        self.assertEqual(result.returncode, 0, out)
        self.assertNotIn('起動台帳', out)
        self.assertEqual((real_state / 'projects').read_text(), f'{self.proj}\n')


PLACE = 'ビルドの材料の置き場'
SKIP_SNAPSHOT = '{}/github-meta.json は、symlink を通るので使いません'


class BuildContextTests(OwnPlacesCase):
    """ビルドの材料の置き場（.build-context、その下のプロジェクトの分、その直下）に symlink か通常ファイルでないものが在れば
    止め、ほかのプロジェクトのスナップショットは symlink を通るものを使わない。"""

    def setUp(self):
        super().setUp()
        self.stages = self.stage.parent

    def reset(self):
        super().reset()
        if hasattr(self, 'stages'):
            self.remove(self.stages)

    def each_operation(self, judge):
        """起動・-b・--check のそれぞれで、outside の中が変わらないことを見て、judge(操作, 結果, 出力) を呼ぶ。"""
        for args in ((), ('-b',), ('--check',)):
            with self.subTest(args=args):
                before = self.shape(self.outside)
                result, out = self.run_out(*args, str(self.proj))
                judge(args, result, out)
                self.assertEqual(self.shape(self.outside), before)

    def judge_stop(self, needle, fail):
        def judge(args, result, out):
            self.assertEqual(result.returncode, 1, out)
            self.assert_no_containers()
            self.assertTrue(any(needle in line for line in self.error_lines(out)), out)
            if args == ('--check',):
                self.assertIn(fail, out)
        return judge

    def test_symlinked_place_stops_before_writing(self):
        for name, path, fail in (('root', self.stages, OWN_FAIL), ('project', self.stage, '→ 結果: FAIL')):
            for kind in ('link', 'dangling', 'file'):
                with self.subTest(place=name, kind=kind):
                    self.reset()
                    target = self.put(path, kind, real='dir')
                    if target is not None:
                        (target / 'keep').write_text('keep')
                    self.each_operation(self.judge_stop(f'{PLACE}（{path}）が symlink か、ディレクトリではありません。', fail))
        for child in ('entrypoint.sh', '.hidden', 'a\nb'):
            for kind in ('link', 'dangling', 'dir', 'fifo'):
                with self.subTest(child=child, kind=kind):
                    self.reset()
                    self.put(self.stage / child, kind)
                    first = str(self.stage / child).split('\n')[0]
                    self.each_operation(self.judge_stop(f'{PLACE}の中の {first}', '→ 結果: FAIL'))

    def test_check_reports_symlinked_root_once(self):
        for targets in ((str(self.proj),), ()):
            with self.subTest(targets=len(targets)):
                self.reset()
                target = self.put(self.stages, 'link', real='dir')
                (target / self.stage.name / 'sub').mkdir(parents=True)
                before = self.shape(self.outside)
                result, out = self.run_out('--check', *targets)
                self.assertEqual(result.returncode, 1, out)
                self.assertEqual(out.count(f'ERROR: {PLACE}（'), 1, out)
                self.assertNotIn(f'{PLACE}の中の', out)
                self.assertIn(OWN_FAIL, out)
                self.assertEqual(self.shape(self.outside), before)

    def test_unreadable_place_stops(self):
        judge = self.judge_stop('の中を確かめられません', '→ 結果: FAIL')
        with self.subTest(case='mode 300'):
            if os.geteuid() == 0:
                self.skipTest('root は許可によらず読める')
            self.stage.mkdir(parents=True)
            self.stage.chmod(0o300)
            try:
                self.each_operation(judge)
            finally:
                self.stage.chmod(0o700)
        with self.subTest(case='another find'):
            self.reset()
            self.stage.mkdir(parents=True)
            shim = self.bin / 'find'
            shim.write_text('#!/bin/sh\nfor a in "$@"; do [ "$a" = -ignore_readdir_race ] && exit 1; done\n'
                            f'exec {shlex.quote(shutil.which("find"))} "$@"\n')
            shim.chmod(0o755)
            self.each_operation(judge)

    def test_place_without_search_permission_stops(self):
        # 入れないディレクトリの中の名前は、-L も -e も偽になる。「まだ無い」と読まずに止める。
        if os.geteuid() == 0:
            self.skipTest('root は許可によらず入れる')
        for name, path, fail in (('root', self.stages, OWN_FAIL), ('project', self.stage, '→ 結果: FAIL')):
            for exists in ((False, True) if name == 'root' else (True,)):
                with self.subTest(place=name, exists=exists):
                    self.reset()
                    (self.stage if exists else self.stages).mkdir(parents=True)
                    path.chmod(0o600)

                    def judge(args, result, out):
                        self.judge_stop(f'{PLACE}（{path}）の中を確かめられません', fail)(args, result, out)
                        self.assertEqual(out.count('の中を確かめられません'), 1, out)
                    try:
                        self.each_operation(judge)
                    finally:
                        path.chmod(0o700)

    def test_ordinary_place_passes(self):
        def judge(_args, result, out):
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.error_lines(out), [])

        result, out = self.run_out('-b', str(self.proj))
        self.assertEqual(result.returncode, 0, out)
        with self.subTest(case='as built'):
            self.each_operation(judge)
        with self.subTest(case='unrelated files'):
            (self.stage / 'note.txt').write_text('note')
            (self.stage / 'entrypoint.sh').write_text('other')
            self.each_operation(judge)
            # -b は同じ名前のファイルを checkout の中身で上書きし、ほかの名前には触れない
            self.assertEqual((self.stage / 'note.txt').read_text(), 'note')
            self.assertEqual((self.stage / 'entrypoint.sh').read_bytes(), (self.runner / 'entrypoint.sh').read_bytes())

    def test_clean_skips_symlinked_parent(self):
        target = self.put(self.stages, 'link', real='dir')
        (target / self.stage.name).mkdir()
        (target / self.stage.name / 'keep').write_text('keep')
        before = self.shape(self.outside)
        result, out = self.run_out('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, out)
        self.assertIn(f'置き場（{self.stages}）が symlink なので、辿らずにスキップします。', out)
        self.assertEqual(self.shape(self.outside), before)

    def test_clean_removes_only_the_symlink_of_the_project(self):
        target = self.put(self.stage, 'link', real='dir')
        (target / 'keep').write_text('keep')
        before = self.shape(self.outside)
        result, out = self.run_out('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, out)
        self.assertFalse(os.path.lexists(self.stage))
        self.assertEqual(self.shape(self.outside), before)

    def test_symlinked_snapshot_of_other_project_is_skipped(self):
        result, out = self.run_out('-b', str(self.proj))
        self.assertEqual(result.returncode, 0, out)
        valid = (self.stage / 'github-meta.json').read_bytes()
        count = 0

        def snapshot(path, when, body=None):
            """検証に通る、ほかと違う中身（末尾の改行の数が違う）を path に置き、中身を返す。"""
            nonlocal count
            count += 1
            body = valid + b'\n' * count if body is None else body
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            os.utime(path, (when, when))
            return body

        self.reset()
        (self.bin / 'curl').write_text('#!/bin/sh\nexit 22\n')
        new = 2_000_000_000    # other-1 より新しい時刻
        (self.stages / 'file-link').mkdir(parents=True)
        snapshot(self.outside / 'file.json', new)
        (self.stages / 'file-link' / 'github-meta.json').symlink_to(self.outside / 'file.json')
        (self.stages / 'file-dangling').mkdir()
        (self.stages / 'file-dangling' / 'github-meta.json').symlink_to(self.outside / 'nowhere')
        snapshot(self.outside / 'dir' / 'github-meta.json', new)
        (self.stages / 'dir-link').symlink_to(self.outside / 'dir')
        (self.stages / 'dir-dangling').symlink_to(self.outside / 'nowhere')
        (self.stages / 'control-\x1bname').symlink_to(self.outside / 'dir')    # 制御文字は ? に替えて出す
        snapshot(self.outside / 'snapshots' / 'snapshot.json', new)
        snapshot(self.proj / 'snapshot.json', new)
        (self.stages / 'dir-target').mkdir()
        (self.stages / 'dir-target' / 'github-meta.json').symlink_to(self.outside / 'snapshots')
        snapshot(self.stages / 'real-dir' / 'github-meta.json' / 'snapshot.json', new)
        snapshot(self.stages / 'newline-name\nx' / 'github-meta.json', new)
        before = self.shape(self.outside)

        for others in (True, False):
            if others:
                snapshot(self.stages / 'other-0' / 'github-meta.json', new - 300)
                expected = snapshot(self.stages / 'other-1' / 'github-meta.json', new - 200)
                snapshot(self.stages / 'other-2' / 'github-meta.json', new - 100, b'{}\n')
            else:
                for name in ('other-0', 'other-1', 'other-2'):
                    shutil.rmtree(self.stages / name)
            for style in (None, 'shell-always', 'c'):
                with self.subTest(others=others, style=style):
                    self.remove(self.stage)
                    result, out = self.run_out('-b', str(self.proj), env_extra={} if style is None else {'QUOTING_STYLE': style})
                    own = self.stage / 'github-meta.json'
                    if others:
                        self.assertEqual(result.returncode, 0, out)
                        self.assertEqual(own.read_bytes(), expected)
                    else:
                        self.assertEqual(result.returncode, 1, out)
                        self.assertFalse(os.path.lexists(own))
                    for name in ('file-link', 'file-dangling', 'dir-link', 'dir-dangling', 'dir-target', 'control-?name'):
                        self.assertIn(SKIP_SNAPSHOT.format(self.stages / name), out)
                    for name in ('real-dir', 'newline-name', 'snapshot.json'):
                        self.assertNotIn(name, out)
                    self.assertEqual(self.shape(self.outside), before)

    def test_snapshots_keep_ls_order(self):
        # 新しい順。同じ時刻なら、親の名前でなく、ファイルのパスの順（ls -t と同じ）。C では '-' が '/' より前なので、2 つの順が逆になる
        result, out = self.run_out('-b', str(self.proj))
        self.assertEqual(result.returncode, 0, out)
        valid = (self.stage / 'github-meta.json').read_bytes()
        (self.bin / 'curl').write_text('#!/bin/sh\nexit 22\n')
        short, long = 'demo-12345678', 'demo-12345678-fedcba98'
        for age, first in ((0, long), (100, short)):    # long が、short と同じ時刻か、short より古い
            with self.subTest(age=age):
                self.reset()
                bodies = {}
                for count, (name, when) in enumerate(((short, 2_000_000_000), (long, 2_000_000_000 - age)), 1):
                    path = self.stages / name / 'github-meta.json'
                    path.parent.mkdir(parents=True)
                    bodies[path] = valid + b'\n' * count
                    path.write_bytes(bodies[path])
                    os.utime(path, (when, when))
                listed = subprocess.run(['ls', '-t', *map(str, bodies)], env={**os.environ, 'LC_ALL': 'C'},
                                        capture_output=True, text=True, check=True).stdout.splitlines()
                self.assertEqual(Path(listed[0]).parent.name, first)
                result, out = self.run_out('-b', str(self.proj), env_extra={'LC_ALL': 'C'})
                self.assertEqual(result.returncode, 0, out)
                self.assertEqual((self.stage / 'github-meta.json').read_bytes(), bodies[Path(listed[0])])


GUARD_BODY = re.compile(r'^guard_checkout_files\(\) \{\n.*?^\}\n', re.M | re.S)


def read_sources():
    """(c3c の本文, compose*.yml の本文をつないだもの)。"""
    return (REPO / 'c3c').read_text(), ''.join(path.read_text() for path in sorted(REPO.glob('compose*.yml')))


def listed_names(c3c_text):
    """guard_checkout_files() が見る名前の並び。"""
    body = ''.join(GUARD_BODY.findall(c3c_text))
    found = re.search(r'\bfor name in (.*?); do\n', body, re.S)
    return found.group(1).replace('\\\n', ' ').split() if found else []


def used_names(c3c_text, compose_text):
    """c3c と compose*.yml が使う、checkout 直下の固定のファイルの名前。guard_checkout_files() の一覧は見ない。

    empty.gitconfig は guard_gitconfig_file() が種類を見るので除く。"""
    text = re.sub(r'^[ \t]*#.*\n', '', GUARD_BODY.sub('', c3c_text), flags=re.M)
    names = set(re.findall(r'\$\{?RUN_DIR\}?"?/([A-Za-z0-9][\w.-]*)', text))
    arms = re.search(r'^resolve_asset_source\(\) \{\n.*?^  case "\$name" in\n(.*?)^  esac\n', text, re.M | re.S).group(1)
    elsewhere = set()
    for pattern, body in re.findall(r'^    ([^\n]*?)\)\n(.*?)^      ;;\n', arms, re.M | re.S):
        (names if '"$RUN_DIR/$name"' in body else elsewhere).update(re.findall(r'[\w.-]+', pattern))
    targets = re.search(r'^ASSET_HASH_TARGETS=\(\n(.*?)^\)\n', text, re.M | re.S).group(1).split()
    names.update(name for name in targets if name not in elsewhere)
    names.update(re.findall(r'\$\{C3C_DIR\}/([\w.-]+)', compose_text))
    return names - {'empty.gitconfig'}


class CheckoutFileTests(OwnPlacesCase):
    """checkout の固定のファイルが symlink なら、使う前に止める。"""

    NEEDLE = '固定のファイルが symlink です'

    def test_list_covers_every_name_used(self):
        c3c_text, compose_text = read_sources()
        self.assertEqual(sorted(listed_names(c3c_text)), sorted(used_names(c3c_text, compose_text)))

    def test_used_names_sees_each_route(self):
        c3c_text, compose_text = read_sources()
        self.assertNotIn('new.x', used_names(c3c_text, compose_text))
        for case, old, new in (('RUN_DIR', None, 'cat "$RUN_DIR/new.x"\n'),
                               ('resolve_asset_source', '    entrypoint.sh | init-firewall.sh |', '    new.x | entrypoint.sh | init-firewall.sh |'),
                               ('ASSET_HASH_TARGETS', 'ASSET_HASH_TARGETS=(\n', 'ASSET_HASH_TARGETS=(\n  new.x\n')):
            with self.subTest(case=case):
                if old is None:
                    changed = c3c_text + new
                else:
                    self.assertEqual(c3c_text.count(old), 1)
                    changed = c3c_text.replace(old, new)
                self.assertIn('new.x', used_names(changed, compose_text))
        with self.subTest(case='compose'):
            self.assertIn('new.x', used_names(c3c_text, compose_text + '      dockerfile: ${C3C_DIR}/new.x\n'))
        with self.subTest(case='the list itself'):
            changed = c3c_text + 'guard_checkout_files() {\n  [[ ! -L "$RUN_DIR/only-listed.x" ]]\n}\n'
            self.assertNotIn('only-listed.x', used_names(changed, compose_text))

    def test_symlinked_file_stops_before_use(self):
        (self.proj / '.claude').mkdir()
        (self.proj / '.claude' / 'settings.json').write_text('{"hooks": {}}')
        marker = self.root / 'marker'
        proj = str(self.proj)
        for name in ('compose.yml', 'Dockerfile.claude', 'packages.txt', 'project-images.py', 'claude-project-audit.py'):
            path = self.runner / name
            body = path.read_bytes()
            for kind in ('link', 'dangling'):
                target = self.put(path, kind)
                if target is not None:
                    target.write_bytes(f'open({str(marker)!r}, "w").close()\n'.encode() if name.endswith('.py') else body)
                before = self.shape(self.outside)
                for args in ((proj,), ('-b', proj), ('--check',), ('--check', proj), ('--check', '--clean-missing')):
                    with self.subTest(name=name, kind=kind, args=[arg for arg in args if arg != proj], targets=args.count(proj)):
                        result, out = self.run_out(*args)
                        self.assertEqual(result.returncode, 1, out)
                        self.assertTrue(any(self.NEEDLE in line and str(path) in line for line in self.error_lines(out)), out)
                        self.assertEqual(self.calls, [])
                        self.assertFalse(marker.exists())
                        self.assertNotIn('=== ', out)
                        self.assertEqual(self.shape(self.outside), before)
                marker.unlink(missing_ok=True)
            self.remove(path)
            path.write_bytes(body)

    def test_all_symlinked_files_are_named_at_once(self):
        paths = [self.runner / name for name in sorted(used_names(*read_sources()))]
        self.assertEqual(len(paths), 27)
        for path in paths:
            self.put(path, 'dangling')
        result, out = self.run_out('--check')
        self.assertEqual(result.returncode, 1, out)
        lines = [line for line in self.error_lines(out) if '固定のファイル' in line]
        self.assertEqual(len(lines), 1, out)
        named = re.search(r'（(.*?)）', lines[0]).group(1).split('、')
        self.assertEqual(sorted(named), sorted(map(str, paths)))

    def test_clean_ignores_symlinked_file(self):
        for name in ('compose.yml', 'project-images.py'):
            self.put(self.runner / name, 'dangling')
        for args in ((str(self.proj),), ()):
            with self.subTest(targets=len(args)):
                result, out = self.run_out('--clean', *args)
                self.assertEqual(result.returncode, 0, out)
                self.assertNotIn(self.NEEDLE, out)


if __name__ == '__main__':
    unittest.main()
