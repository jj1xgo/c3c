#!/usr/bin/env python3
"""c3c がホストで自分のために使う場所（起動台帳・ビルドの材料の置き場・checkout の固定のファイル）の名前が、symlink か
想定と違う種類のときの試験。承認の記録は tests/test_claude_project_launch.py が見る。

どの場面でも、先のファイルの中身と許可が変わらないことを shape() で見る。
"""

import itertools
import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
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

    def test_launch_does_not_write_through_a_hard_link(self):
        # 台帳が、ほかの名前と同じ実体なら、追記も許可の変更も、もう一方のファイルを変える。数を確かめられないときも書かない（#466）。
        notice = f'WARNING: 起動台帳 {self.ledger} が、ほかのファイルとハードリンクでつながっているか、'
        stages = self.stage.parent
        real = shlex.quote(shutil.which('stat'))
        for where in (self.outside / 'mine', stages / 'mine'):
            for args in ((), ('-b',)):
                with self.subTest(where=where.parent.name, args=args):
                    self.reset()
                    self.remove(stages)
                    self.put(where, 'file')
                    where.write_text('mine\n')
                    where.chmod(0o644)
                    self.remove(self.ledger)
                    self.ledger.parent.mkdir(parents=True, exist_ok=True)
                    os.link(where, self.ledger)
                    before = self.shape(where)
                    inside = where.parent == stages
                    result, out = self.run_out(*args, str(self.proj), env_extra={'GITCONFIG_FILE': str(where)} if inside else None)
                    self.assertEqual(result.returncode, int(inside), out)
                    self.assertEqual(self.shape(where), before)
                    self.assertTrue(where.samefile(self.ledger))
                    self.assertEqual(out.count(notice), 1, out)
        with self.subTest(case='already recorded'):    # 書くことが無ければ、知らせない
            self.reset()
            self.remove(stages)
            self.put(self.outside / 'mine', 'file')
            (self.outside / 'mine').write_text(f'{self.proj}\n')
            self.remove(self.ledger)
            self.ledger.parent.mkdir(parents=True, exist_ok=True)
            os.link(self.outside / 'mine', self.ledger)
            result, out = self.run_out(str(self.proj))
            self.assertEqual(result.returncode, 0, out)
            self.assertNotIn(notice, out)
        # 終わりの 4 つは、読めた印の字まで出してから失敗する形と、答えを受ける側が途中で終わる形。
        for answer in ('exit 1', 'echo 1; exit 1', 'exit 0', 'printf 1', 'echo 11', 'echo; echo 1',
                       "printf '1\\n.'; exit 1", "printf '1\\n:0'; exit 1",
                       "printf '1\\n.'; kill -KILL $PPID; exit", "printf '1\\n:0'; kill -KILL $PPID; exit"):
            with self.subTest(answer=answer):
                self.reset()
                self.put(self.ledger, 'file')
                self.ledger.write_text(f'{self.other}\n')
                before = self.shape(self.ledger)
                (self.bin / 'stat').write_text(f'#!/bin/sh\nfor last; do :; done\n[ "$last" != {shlex.quote(str(self.ledger))} ] || {{ {answer}; exit; }}\nexec {real} "$@"\n')
                (self.bin / 'stat').chmod(0o755)
                result, out = self.run_out(str(self.proj))
                (self.bin / 'stat').unlink()
                self.assertEqual(result.returncode, 0, out)
                self.assertEqual(self.shape(self.ledger), before)
                self.assertEqual(out.count(notice), 1, out)
        with self.subTest(case='a ledger of its own'):
            self.reset()
            self.put(self.ledger, 'file')
            self.ledger.write_text(f'{self.other}\n')
            result, out = self.run_out(str(self.proj))
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.ledger.read_text(), f'{self.other}\n{self.proj}\n')
            self.assertNotIn(notice, out)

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
        new = 2_000_000_000    # other-00000001 より新しい時刻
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
        for name in ('mine', 'Upper-12345678', 'a' * 41 + '-12345678', 'mine-1234567'):    # c3c の付ける形でない名前
            snapshot(self.stages / name / 'github-meta.json', new)
        before = self.shape(self.outside)

        for others in (True, False):
            if others:
                snapshot(self.stages / 'other-00000000' / 'github-meta.json', new - 300)
                expected = snapshot(self.stages / 'other-00000001' / 'github-meta.json', new - 200)
                snapshot(self.stages / 'other-00000002' / 'github-meta.json', new - 100, b'{}\n')
            else:
                for name in ('other-00000000', 'other-00000001', 'other-00000002'):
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
                    for name in ('real-dir', 'newline-name', 'snapshot.json', 'mine', 'Upper-', 'a' * 41):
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


class BuildContextOverlapTests(OwnPlacesCase):
    """つなぐ場所か、ホストで読む c3c の設定が、ビルドの材料の置き場の中を指していれば、置き場に書く前に止まる（#378）。"""

    NEEDLE = 'c3c のビルドの材料の置き場（'
    # 設定名 → 置き場の中に作るものの種類
    KEYS = {'GITCONFIG_FILE': 'file', 'SECRETS_DIR': 'dir', 'EXTRA_MOUNT': 'dir', 'SHARED_MOUNT': 'dir', 'AGENTS_DIR': 'dir'}

    def setUp(self):
        super().setUp()
        self.stages = self.stage.parent

    def reset(self):
        super().reset()
        if hasattr(self, 'stages'):
            self.remove(self.stages)

    def place(self, path, kind):
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == 'file':
            path.write_text('{}')
        else:
            self.directory(path)
            (path / 'keep').write_text('keep')
        return path

    def seen(self, path):
        """shape() と、ディレクトリの更新時刻（途中で作って消したものも、時刻に残る）。"""
        return self.shape(path), {item: item.lstat().st_mtime_ns for item in (path, *path.rglob('*')) if item.is_dir()}

    def each_operation(self, judge, target=None, env_extra=None):
        for args in (('--check',), (), ('-b',)):
            with self.subTest(args=args):
                before = self.seen(self.stages)
                result, out = self.run_out(*args, str(target or self.proj), env_extra=env_extra)
                judge(args, result, out)
                self.assertEqual(self.seen(self.stages), before)

    def assert_overlap(self, label, real, target=None, env_extra=None):
        self.assert_overlaps({label: real}, target, env_extra)

    def assert_overlaps(self, places, target=None, env_extra=None):
        """places（文に出る名前 → 実体）の順に知らせて止まる。--check は全部、起動は 1 つ目だけ。"""
        def judge(args, result, out):
            self.assertEqual(result.returncode, 1, out)
            self.assert_no_containers()
            found = [line for line in self.error_lines(out) if self.NEEDLE in line]
            wanted = list(places.items()) if args == ('--check',) else list(places.items())[:1]
            self.assertEqual(len(found), len(wanted), out)
            for line, (label, real) in zip(found, wanted):
                self.assertTrue(line.startswith(f'ERROR: {label}（'), out)
                self.assertIn(f'の実体（{real}）が、{self.NEEDLE}{self.stages}）か、その中です。', line)
            if args == ('--check',):
                self.assertIn('→ 結果: FAIL', out)

        self.each_operation(judge, target, env_extra)

    def test_settings_inside_the_place_stop(self):
        for key, kind in self.KEYS.items():
            for spelled in ('direct', 'symlink outside'):
                with self.subTest(key=key, spelled=spelled):
                    self.reset()
                    real = self.place(self.stages / 'mine', kind)
                    self.write_env(**{key: real if spelled == 'direct' else self.link(self.outside / 'link', real)})
                    self.assert_overlap(key, real)

    def test_own_stage_and_the_place_itself_stop(self):
        for name in ('packages.txt', 'copilot-version.txt', 'my.gitconfig'):
            for key in ('GITCONFIG_FILE', 'EXTRA_MOUNT'):
                with self.subTest(key=key, name=name):
                    self.reset()
                    real = self.place(self.stage / name, 'file')
                    self.write_env(**{key: real})
                    self.assert_overlap(key, real)
        # 直下のディレクトリは置き場の種類の検査も止めるが、起動では、原因の設定を先に知らせる。
        with self.subTest(case='directory'):
            self.reset()
            real = self.place(self.stage / 'mine', 'dir')
            self.write_env(EXTRA_MOUNT=real)
            self.assert_overlap('EXTRA_MOUNT', real)
        with self.subTest(case='the place itself'):
            self.reset()
            self.place(self.stages, 'dir')
            self.write_env(EXTRA_MOUNT=self.stages)
            self.assert_overlap('EXTRA_MOUNT', self.stages)

    def test_every_setting_is_reported(self):
        # 別々の設定は、同じ場所でも、片方がもう片方の中でも、それぞれ知らせる。
        outer = self.place(self.stages / 'mine', 'dir')
        inner = self.place(outer / 'inner', 'dir')
        for extra, shared in ((outer, inner), (inner, outer), (outer, outer)):
            with self.subTest(extra=extra.name, shared=shared.name):
                self.write_env(EXTRA_MOUNT=extra, SHARED_MOUNT=shared)
                self.assert_overlaps({'EXTRA_MOUNT': extra, 'SHARED_MOUNT': shared})
        with self.subTest(case='.c3c inside EXTRA_MOUNT'):
            self.write_env(EXTRA_MOUNT=outer)
            self.conf.rename(outer / 'conf')
            self.conf.symlink_to(outer / 'conf')
            self.assert_overlaps({'EXTRA_MOUNT': outer, '設定ディレクトリ': outer / 'conf'})

    def test_home_mounts_stop(self):
        # HOME の 2 キーは HOME の下しか認めないので、checkout を含む場所を HOME にする。HOME_MOUNT と CODEX_DIR は、
        # checkout との重なりとして、前からの検査が止める。
        (self.root / '.claude').mkdir()
        (self.root / '.claude.json').write_text('{}')
        home = {'HOME': str(self.root)}
        real = self.place(self.stages / 'mine', 'dir')
        for value in (real, self.link(self.root / 'ro-link', real)):
            with self.subTest(value=value.name):
                self.write_env(HOME_MOUNT_RO=value)
                self.assert_overlap('HOME_MOUNT_RO', real, env_extra=home)
        for key in ('HOME_MOUNT', 'CODEX_DIR'):
            with self.subTest(key=key):
                self.write_env(**{key: real})

                def judge(_args, result, out):
                    self.assertEqual(result.returncode, 1, out)
                    self.assert_no_containers()
                    self.assertTrue(any(key in line and 'c3c の checkout' in line for line in self.error_lines(out)), out)
                self.each_operation(judge, env_extra=home)

    EVERY_MODE = (('--check', 'proj'), ('--check',), ('--check', '--clean-missing', 'proj'), ('--check', '--clean-missing'),
                  ('proj',), ('-b', 'proj'), ('--clean', 'proj'), ('--clean',))

    def assert_stops_every_mode(self, label, real, place, watched, needle=None, modes=EVERY_MODE, **kwargs):
        """どの操作も、一時ファイルを作る前、podman を呼ぶ前に、watched を変えずに、label の 1 行で止まる。"""
        shutil.copy2(REPO / 'project-images.py', self.runner)
        if not os.path.lexists(self.state_dir):
            self.directory(self.state_dir)
        if self.state_dir.is_dir() and not os.path.lexists(self.ledger):
            self.ledger.write_text(f'{self.proj}\n{self.root}/gone\n')
        made = self.root / 'made'
        shim = self.bin / 'mktemp'
        shim.write_text(f'#!/bin/sh\necho "$@" >>{shlex.quote(str(made))} || kill -KILL 0\nexec {shlex.quote(shutil.which("mktemp"))} "$@"\n')
        shim.chmod(0o755)
        for args in modes:
            with self.subTest(label=label, args=args):
                made.write_text('')
                before = [self.seen(path) for path in watched]
                result, out = self.run_out(*(str(self.proj) if arg == 'proj' else arg for arg in args), **kwargs)
                self.assertEqual(result.returncode, 1, out)
                self.assertEqual(self.calls, [], out)
                self.assertEqual(made.read_text(), '', out)
                self.assertEqual([self.seen(path) for path in watched], before)
                (line,) = self.error_lines(out)
                self.assertTrue(line.startswith(f'ERROR: {label}（'), out)
                self.assertIn(needle or f'の実体（{real}）が、{self.NEEDLE}{place}）か、その中です。', line)
        shim.unlink()

    def test_places_c3c_writes_stop_every_mode(self):
        # state と TMPDIR が置き場の中なら、どの操作も、何かを書くか消す前に止まる。
        state = self.state_dir
        home = self.stages / 'home'
        for case in ('state is a symlink', 'state is the place', 'HOME', 'TMPDIR', 'TMPDIR symlink', 'state loop'):
            with self.subTest(case=case):
                self.reset()
                self.remove(state)
                state.parent.mkdir(parents=True, exist_ok=True)
                self.write_env()
                (self.place(self.stages / 'mine', 'dir') / 'projects').write_text(f'{self.proj}\n{self.root}/gone\n')
                for name in ('mcp-approvals', 'launch-identity', 'agent-preferences'):
                    self.place(self.stages / 'mine' / name / self.project_name() / 'deep', 'dir')
                label, real, env_extra = '記録の置き場', self.stages / 'mine', {}
                if case == 'state is a symlink':
                    state.symlink_to(real)
                elif case == 'state is the place':
                    real = self.stages
                    state.symlink_to(real)
                elif case == 'HOME':
                    self.directory(home / '.claude')
                    (home / '.claude.json').write_text('{}')
                    real, env_extra = home / '.local/state/c3c', {'HOME': str(home)}
                elif case == 'state loop':
                    state.symlink_to(state)
                else:
                    label = 'TMPDIR'
                    env_extra = {'TMPDIR': str(real if case == 'TMPDIR' else self.link(self.outside / 'tmp', real))}
                self.assert_stops_every_mode(label, real, self.stages, [self.stages], '解決できず' if case == 'state loop' else None, env_extra=env_extra)
        self.remove(state)

    def test_places_c3c_writes_stop_when_the_place_is_a_symlink(self):
        # 置き場自身が symlink でも、その先に書くか消すことになるので、先の実体と比べる。
        target = self.directory(self.outside / 'real')
        mine = self.place(target / 'mine', 'dir')
        self.link(self.stages, target)
        self.write_env()
        with self.subTest(case='TMPDIR'):
            self.assert_stops_every_mode('TMPDIR', mine, target, [target], env_extra={'TMPDIR': str(mine)})
        with self.subTest(case='state'):
            self.remove(self.state_dir)
            self.link(self.state_dir, mine)
            self.assert_stops_every_mode('記録の置き場', mine, target, [target])
            self.state_dir.unlink()

    def test_lookup_that_fails_stops_every_mode(self):
        # realpath が落ちる・止められる・答えの形が違うときは、2 つの照会（綴りの -ms と、実体の -m）の片方だけでも、置き場が
        # symlink でも、比べたことにしない。綴りは比較に使わないので、形の合う違う答えは、ここでは見ない。
        self.write_env()
        self.remove(self.state_dir)
        self.link(self.state_dir, self.place(self.outside / 'real' / 'mine', 'dir'))
        shim, real = self.bin / 'realpath', shlex.quote(shutil.which('realpath'))
        tmp = self.directory(self.outside / 'tmp')
        place = ('ビルドの材料の置き場', self.stages, self.EVERY_MODE)
        some = (('--check', '--clean-missing'), ('proj',), ('--clean',))
        both = ('exit 1', 'kill -TERM $$', 'exit 0', 'echo elsewhere; exit 0', 'printf /elsewhere; exit 0', 'echo /elsewhere; exit 0')
        for option, answer in (*(('-m*', answer) for answer in both), *(('-ms', answer) for answer in both[:-1]), *(('-m', answer) for answer in both)):
            for kind in ('symlink', 'directory'):
                self.remove(self.stages)
                if kind == 'symlink':
                    self.link(self.stages, self.outside / 'real')
                else:
                    self.place(self.stages / 'mine', 'dir')
                    self.state_dir.unlink()
                    self.link(self.state_dir, self.directory(self.outside / 'state'))
                places = ((*place[:2], place[2] if option == '-m*' else some),)    # 片方だけの照会は、操作を絞る
                for label, path, modes in places if kind == 'symlink' else (
                        *places, ('記録の置き場', self.state_dir, some), ('TMPDIR', tmp, some), ('一時ファイルの置き場', Path('/tmp'), some)):
                    with self.subTest(option=option, answer=answer, kind=kind, label=label):
                        shim.write_text(f'#!/bin/sh\nfor last; do :; done\n[ "$last" != {shlex.quote(str(path))} ] || case "$1" in {option}) {answer} ;; esac\nexec {real} "$@"\n')
                        shim.chmod(0o755)
                        self.assert_stops_every_mode(label, None, None, [self.outside, self.stages], 'のパスを解決でき', modes,
                                                     env_extra={'TMPDIR': str(tmp)})
                        shim.unlink()
            self.state_dir.unlink()
            self.link(self.state_dir, self.outside / 'real' / 'mine')
        self.state_dir.unlink()

    def test_link_that_cannot_be_read_stops_every_mode(self):
        # 途中の symlink を辿る readlink が、落ちる・止められる・答えの形が違うとき。先が . なら、空の答えと同じ所に着く。
        self.write_env()
        shim, real = self.bin / 'readlink', shlex.quote(shutil.which('readlink'))
        outside = self.directory(self.outside / 'state')
        self.remove(self.state_dir)
        for target in (outside, '.'):
            link = self.outside / 'loose' if target == '.' else self.state_dir
            self.link(link, target)
            env_extra = {'TMPDIR': str(link)} if target == '.' else {}
            for answer in ('exit 1', 'kill -TERM $$', 'exit 0', f'printf %s {shlex.quote(str(target))}; exit 0', 'echo /elsewhere; exit 0'):
                with self.subTest(target=str(target), answer=answer):
                    shim.write_text(f'#!/bin/sh\nfor last; do :; done\n[ "$last" != {shlex.quote(str(link))} ] || {{ {answer}; }}\nexec {real} "$@"\n')
                    shim.chmod(0o755)
                    self.assert_stops_every_mode('TMPDIR' if target == '.' else '記録の置き場', None, None, [self.outside], 'のパスを解決でき',
                                                 (('--check', '--clean-missing'), ('proj',), ('--clean',)), env_extra=env_extra)
                    shim.unlink()
            link.unlink()

    def test_fixed_tmp_inside_the_place_stops(self):
        # --check の /tmp/cc-project-images.XXXXXX は、TMPDIR によらず /tmp に作る。
        with tempfile.TemporaryDirectory(dir='/var/tmp') as home:
            home = Path(home).resolve()
            self.directory(home / '.claude')
            self.directory(home / 'tmp')
            (home / '.claude.json').write_text('{}')
            self.write_env()
            self.link(self.stages, Path('/tmp'))
            real = Path('/tmp').resolve()
            self.assert_stops_every_mode('一時ファイルの置き場', real, real, [home],
                                         env_extra={'HOME': str(home), 'TMPDIR': str(home / 'tmp')})
            self.stages.unlink()

    def test_tmpdir_that_cannot_be_compared_stops_every_mode(self):
        # 相対パスは、使う所ごとに起点が変わる。ほかの変数を指すもの（declare -n）は、子に渡る値が、c3c が読む値と違う。
        self.write_env()
        mine = self.place(self.stages / 'mine', 'dir')
        kept = [self.stages, self.state_dir, self.outside]
        for value, cwd in (('.', mine), ('.', self.outside), ('~/tmp', self.outside), (' ', self.outside)):
            with self.subTest(case='relative', value=value, cwd=cwd.name):
                self.assert_stops_every_mode('TMPDIR', None, None, kept, f'ERROR: TMPDIR（{value}）が相対パスです', env_extra={'TMPDIR': value}, cwd=cwd)
        startup, ran = self.root / 'startup', self.root / 'ran'
        outside = shlex.quote(str(self.outside))
        for target in ('scratch', 'nowhere', f'places[$(touch {shlex.quote(str(ran))})0]'):    # nowhere は値の無い変数。添字の式は評価しない
            with self.subTest(case='nameref', target=target.split('[')[0]):
                startup.write_text(f"scratch={outside}; places=({outside}); unset nowhere\ndeclare -n TMPDIR={shlex.quote(target)}\n")
                self.assert_stops_every_mode('TMPDIR', None, None, kept, '絶対パスを入れた普通の環境変数',
                                             env_extra={'TMPDIR': str(self.outside), 'BASH_ENV': str(startup)})
                self.assertFalse(ran.exists())

    def test_places_without_a_setting_stop(self):
        with self.subTest(case='working directory'):
            real = self.place(self.stages / 'work', 'dir')
            self.directory(real / '.c3c')
            (real / '.c3c' / 'env').write_text('')
            self.assert_overlap('作業ディレクトリ', real, target=real)
            self.directory(real / 'base' / '.claude')
            (real / 'base' / '.claude.json').write_text('{}')
            self.assert_overlaps({'作業ディレクトリ': real, '基点の .claude': real / 'base/.claude', '基点の .claude.json': real / 'base/.claude.json'},
                                 target=real, env_extra={'CLAUDE_CONFIG_DIR': str(real / 'base')})
        with self.subTest(case='working directory by symlink'):
            self.assert_overlap('作業ディレクトリ', real, target=self.link(self.outside / 'work', real))
        with self.subTest(case='base directory'):
            self.reset()
            self.write_env()
            base = self.stages / 'base'
            self.place(base / '.claude', 'dir')
            self.place(base / '.claude.json', 'file')
            self.assert_overlaps({'基点の .claude': base / '.claude', '基点の .claude.json': base / '.claude.json'},
                                 env_extra={'CLAUDE_CONFIG_DIR': str(base)})
        with self.subTest(case='.c3c'):
            self.reset()
            kept = self.root / 'kept-conf'
            self.conf.rename(kept)
            real = self.place(self.stages / 'conf', 'dir')
            self.conf.symlink_to(real)
            self.assert_overlap('設定ディレクトリ', real)
            self.conf.unlink()
            kept.rename(self.conf)
        with self.subTest(case='.c3c/env'):
            self.reset()
            real = self.place(self.stages / 'env', 'file')
            real.write_text('')
            self.link(self.conf / 'env', real)
            self.assert_overlap('設定ファイル', real)
            (self.conf / 'env').unlink()
        # 先がまだ無くても、ビルドが先を作ると、次の起動で設定として読まれる。
        for made in (True, False):
            with self.subTest(case='.c3c/env to a missing file', made=made):
                self.reset()
                if made:
                    self.directory(self.stage)
                self.link(self.conf / 'env', self.stage / 'packages.txt')
                self.assert_overlap('設定ファイル', self.stage / 'packages.txt')
                (self.conf / 'env').unlink()
        with self.subTest(case='.c3c/env loop'):
            self.reset()
            self.link(self.conf / 'env', self.conf / 'env')

            def judge(_args, result, out):
                self.assertEqual(result.returncode, 1, out)
                self.assert_no_containers()
                self.assertTrue(any(line.startswith('ERROR: 設定ファイル（') and '調べられません' in line for line in self.error_lines(out)), out)
            self.each_operation(judge)
            (self.conf / 'env').unlink()
        for name, kind in (('.claude', 'dir'), ('.claude.json', 'file')):
            for base, env_extra in ((self.home, None), (self.cfg, {'CLAUDE_CONFIG_DIR': str(self.cfg)})):
                with self.subTest(case=name, base=base.name):
                    self.reset()
                    self.write_env()
                    real = self.place(self.stages / 'claude', kind)
                    self.link(base / name, real)
                    self.assert_overlap(f'基点の {name}', real, env_extra=env_extra)

    def test_setting_stopped_by_its_own_check_is_not_repeated(self):
        for key, kind in (('SECRETS_DIR', 'file'), ('GITCONFIG_FILE', 'dir')):
            self.reset()
            self.write_env(**{key: self.place(self.stages / 'mine', kind)})
            for args in (('--check',), ('-b',)):
                with self.subTest(key=key, args=args):
                    result, out = self.run_out(*args, str(self.proj))
                    self.assertEqual(result.returncode, 1, out)
                    self.assertTrue(any(key in line for line in self.error_lines(out)), out)
                    self.assertNotIn(self.NEEDLE, out)

    def test_unresolvable_base_stops(self):
        self.write_env()
        self.link(self.home / '.claude', self.home / '.claude')
        for args in (('--check',), (), ('-b',)):
            with self.subTest(args=args):
                result, out = self.run_out(*args, str(self.proj))
                self.assertEqual(result.returncode, 1, out)
                self.assert_no_containers()
                if args == ('--check',):
                    self.assertTrue(any(line.startswith('ERROR: 基点の .claude（') and '置き場の中を指していないかを調べられません' in line
                                        for line in self.error_lines(out)), out)

    def test_around_the_place_passes(self):
        def judge(_args, result, out):
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.error_lines(out), [])

        beside = self.directory(self.runner / '.build-context-x')
        for key, value in (('EXTRA_MOUNT', self.runner), ('EXTRA_MOUNT', beside), ('SECRETS_DIR', beside)):
            with self.subTest(key=key, value=value.name):
                self.reset()
                self.write_env(**{key: value})
                result, out = self.run_out('-b', str(self.proj))
                judge((), result, out)
                result, out = self.run_out('--check', str(self.proj))
                judge((), result, out)
        with self.subTest(case='places c3c writes'):
            self.reset()
            self.remove(self.state_dir)
            self.link(self.state_dir, self.directory(beside / 'state'))
            startup, made, shim = self.root / 'startup', self.root / 'made', self.bin / 'mktemp'
            shim.write_text(f'#!/bin/sh\nprintf "%s\\n" "${{TMPDIR-unset}} $*" >>{shlex.quote(str(made))} || kill -KILL 0\nexec {shlex.quote(shutil.which("mktemp"))} "$@"\n')
            shim.chmod(0o755)
            for args in (('-b', str(self.proj)), (str(self.proj),), ('--check', str(self.proj)), ('--clean', str(self.proj)), ('--clean',)):
                for tmp in (self.directory(beside / 'tmp'), ''):
                    result, out = self.run_out(*args, env_extra={'TMPDIR': str(tmp)}, cwd=self.root)
                    judge((), result, out)
                # 指定が無いか、指す先の無い名前参照なら、止めない。export が外れているか配列なら、子には渡らない。ほかの属性なら、値のまま渡る。
                for line, seen in (('unset TMPDIR', 'unset'), ('unset TMPDIR; declare -n TMPDIR', 'unset'), ('export -n TMPDIR', 'unset'),
                                   ('declare -a TMPDIR', 'unset'), ('declare -ru TMPDIR', str(beside / 'tmp'))):
                    with self.subTest(args=args[0], line=line):
                        startup.write_text(line + '\n')
                        made.write_text('')
                        result, out = self.run_out(*args, env_extra={'TMPDIR': str(beside / 'tmp'), 'BASH_ENV': str(startup)}, cwd=self.root)
                        judge((), result, out)
                        calls = made.read_text().splitlines()
                        self.assertTrue(calls or args[0] == '--clean', out)
                        for call in calls:
                            self.assertTrue(call.startswith(f'{seen} '), call)
            self.state_dir.unlink()
            shim.unlink()
        with self.subTest(case='c3c itself is the project'):
            self.reset()
            for args in (('-b',), (), ('--check',)):
                result, out = self.run_out(*args, str(self.runner))
                judge(args, result, out)

    def test_symlinked_place_is_not_compared(self):
        target = self.directory(self.outside / 'real')
        self.link(self.stages, target)
        self.write_env(EXTRA_MOUNT=target)
        for args in ((), ('-b',), ('--check',)):
            result, out = self.run_out(*args, str(self.proj))
            self.assertEqual(result.returncode, 1, out)
            self.assertIn(f'ERROR: {PLACE}（{self.stages}）が symlink か', out)
            self.assertNotIn(self.NEEDLE, out)
        self.stages.unlink()
        self.link(self.stages, self.stages)
        self.write_env()
        self.assert_stops_every_mode('ビルドの材料の置き場', None, None, [self.state_dir], 'のパスを解決できません')
        self.assertTrue(self.stages.is_symlink())

    def test_host_runs_the_validator_of_the_checkout(self):
        # 置き場の写しを、ビルドの間に書き換えても、ホストでは走らない。写しを置くのは cp なので、その後に差し替える。
        marker, log = self.outside / 'ran', self.outside / 'log'
        validator = self.runner / 'validate-build-input.sh'
        head, body = validator.read_text().split('\n', 1)
        validator.write_text(f'{head}\necho "$0 $1 $2" >>{log}\n{body}')
        shim = self.bin / 'cp'
        shim.write_text('#!/bin/sh\n' f'{shlex.quote(shutil.which("cp"))} "$@" || exit\n'
                        'for last; do :; done\n'
                        f'case "$last" in */.build-context/*/validate-build-input.sh) echo "touch {marker}" >"$last" ;; esac\n')
        shim.chmod(0o755)
        for meta in ('fetched', 'previous', 'other project'):
            with self.subTest(meta=meta):
                self.reset()
                seen = self.stage / 'github-meta.json'
                if meta != 'fetched':
                    result, out = self.run_out('-b', str(self.proj))
                    self.assertEqual(result.returncode, 0, out)
                    if meta == 'other project':
                        seen = self.stages / 'other-12345678' / 'github-meta.json'
                        self.stage.rename(seen.parent)
                    curl = self.bin / 'curl'
                    kept = curl.read_bytes()
                    curl.write_text('#!/bin/sh\nexit 7\n')
                log.write_text('')
                result, out = self.run_out('-b', str(self.proj))
                if meta != 'fetched':
                    curl.write_bytes(kept)
                self.assertEqual(result.returncode, 0, out)
                self.assertEqual((self.stage / 'validate-build-input.sh').read_text(), f'touch {marker}\n')
                self.assertFalse(marker.exists())
                (line,) = [line for line in log.read_text().splitlines() if ' github-meta ' in line]
                if meta == 'fetched':
                    self.assertRegex(line, rf'^{re.escape(str(validator))} github-meta {re.escape(str(self.stage))}/github-meta\.\w{{6}}$')
                else:
                    self.assertEqual(line, f'{validator} github-meta {seen}')

    def test_build_does_not_write_through_hard_links(self):
        # 置き場のファイルが、外の利用者のファイルと同じ実体でも、外の中身は変わらない。
        result, out = self.run_out('-b', str(self.proj))
        self.assertEqual(result.returncode, 0, out)
        names = sorted(path.name for path in self.stage.iterdir())
        staged = {name: ((self.stage / name).read_bytes(), (self.stage / name).stat().st_mode) for name in names}
        with self.subTest(case='the file of the checkout'):    # 写し元と写し先が同じ実体（設定の既定のファイルなら、前からの検査が止める）
            self.reset()
            self.directory(self.stage)
            sources = [self.runner / name for name in names if name.endswith(('.sh', '.py'))]
            self.assertEqual(len(sources), 10)
            before = [self.shape(path) for path in sources]
            for path in sources:
                os.link(path, self.stage / path.name)
            result, out = self.run_out('-b', str(self.proj))
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual([self.shape(path) for path in sources], before)
            for path in sources:
                self.assertFalse(path.samefile(self.stage / path.name), path.name)
                self.assertEqual((self.stage / path.name).read_bytes(), staged[path.name][0], path.name)
        curl = self.bin / 'curl'
        for meta in ('fetched', 'other project'):
            with self.subTest(meta=meta):
                self.reset()
                if meta == 'other project':
                    self.directory(self.stages / 'other-12345678')
                    (self.stages / 'other-12345678' / 'github-meta.json').write_bytes(staged['github-meta.json'][0])
                    curl.write_text('#!/bin/sh\nexit 7\n')
                self.directory(self.stage)
                for name in names:
                    self.remove(self.outside / name)
                    (self.outside / name).write_text('mine')
                    os.link(self.outside / name, self.stage / name)
                before = self.shape(self.outside)
                result, out = self.run_out('-b', str(self.proj))
                self.assertEqual(result.returncode, 0, out)
                self.assertEqual(self.shape(self.outside), before)
                for name in names:
                    self.assertEqual((self.stage / name).read_bytes(), staged[name][0], name)
                    if name != 'github-meta.json':    # 許可は、取得した一時ファイルと、再利用した写しで違う
                        self.assertEqual((self.stage / name).stat().st_mode, staged[name][1], name)


class CleanBuildContextTests(OwnPlacesCase):
    """--clean は、置き場から c3c が置く名前のものだけを消し、ほかは残して場所を知らせる（#378）。"""

    KEPT = 'c3c が置いたものではないものが在るので、残しました: {}（中を確かめ、要らなければ取り除いてください）'
    FAILED = '消せないものが在るか、消えたことを確かめられません: {}（残っていれば、権限を確かめてから、もう一度 --clean を走らせてください。手で取り除くなら、先に中を確かめ、自分のファイルが在れば置き場の外へ移してください）'
    GONE = '見つからないのでスキップします。'
    DONE = '削除しました。'
    # 今は置かないが、前の版が置いた名前と、途中で止まったときの一時ファイル。
    LEFTOVERS = ('codex-mcp-audit.py', 'copilot-bwrap-shim.sh', 'copilot-launcher.sh', 'copilot-settings.json',
                 'copilot-version.txt', 'github-meta.aB3xYz')

    def setUp(self):
        super().setUp()
        self.stages = self.stage.parent
        self.other = self.stages / 'other-12345678'

    def reset(self):
        super().reset()
        if hasattr(self, 'stages'):
            self.remove(self.stages)

    def clean(self, *args, **env_extra):
        result, out = self.run_out('--clean', *map(str, args), env_extra={'LC_ALL': 'C.UTF-8', **env_extra})
        self.assertEqual(result.returncode, 0, out)
        self.assertNotRegex(result.stderr, '削除|消せない|残しました|見つからない')    # 清掃の知らせは、標準出力にだけ出す
        self.assertIn(['image', 'prune', '-f'], self.podman_args())    # 終わりまで進んだ
        if args:    # 親の置き場の結果は出ない
            self.assertNotIn(f' {self.stages}（', out)
            self.assertNotIn(f' {self.stages}\n', out)
        return result.stdout

    def assert_said(self, text, place, out):
        """place の清掃の知らせが、text の 1 行だけ（ほかの結果の文が一緒に出ていない）。"""
        parts = out.split(f'を削除します: {place}\n')
        self.assertEqual(len(parts), 2, out)
        lines = parts[1].split('を削除します: ')[0].split('\n')[:-1]    # 終わりは、次の見出しの頭
        self.assertEqual(lines, [text.format(place)], out)

    def test_everything_c3c_stages_is_removed(self):
        for args in ((self.proj,), ()):
            with self.subTest(targets=len(args)):
                self.reset()
                result, out = self.run_out('-b', str(self.proj))
                self.assertEqual(result.returncode, 0, out)
                self.assertGreater(len(list(self.stage.iterdir())), 10)
                for name in self.LEFTOVERS:
                    (self.stage / name).write_text('')
                if not args:
                    shutil.copytree(self.stage, self.other)
                out = self.clean(*args)
                self.assertFalse(self.stage.exists(), out)
                self.assertEqual(self.stages.exists(), bool(args), out)
                for place in (self.stage,) if args else (self.stage, self.other, self.stages):
                    self.assert_said(self.DONE, place, out)

    def locale_env(self, name):
        """ロケール name を作って使う環境。作れなければ None。"""
        place = self.root / 'locales'
        place.mkdir(exist_ok=True)
        if not shutil.which('localedef'):
            return None
        subprocess.run(['localedef', '-i', name, '-f', 'UTF-8', str(place / f'{name}.UTF-8')], capture_output=True)
        return {'LOCPATH': str(place), 'LC_ALL': f'{name}.UTF-8'} if (place / f'{name}.UTF-8').is_dir() else None

    def test_names_do_not_depend_on_the_locale(self):
        # [a-z] のような範囲は、ロケールで当たる字が変わる（tr_TR では i が外れ、en_US では é が入る。#469）。
        turkish, english = self.locale_env('tr_TR'), self.locale_env('en_US')
        if not turkish or not english:
            self.skipTest('ロケールを作れない')
        every = self.stages / 'abcdefghijklmnopqrstuvwxyz0123456789_--12345678'
        for env in (turkish, english):
            with self.subTest(case='clean', locale=env['LC_ALL']):
                self.reset()
                for place in (every, self.stages / 'é-12345678'):
                    self.directory(place)
                    (place / 'packages.txt').write_text('')
                out = self.clean(**env)
                self.assertEqual([path.name for path in self.stages.iterdir()], ['é-12345678'], out)
                self.assert_said(self.DONE, every, out)
                self.assert_said(self.KEPT, self.stages, out)
        result, out = self.run_out('-b', str(self.proj))
        self.assertEqual(result.returncode, 0, out)
        meta = (self.stage / 'github-meta.json').read_bytes()
        (self.bin / 'curl').write_text('#!/bin/sh\nexit 7\n')
        for env, name, code in ((turkish, 'i-12345678', 0), (english, 'é-12345678', 1)):
            with self.subTest(case='snapshot', locale=env['LC_ALL']):
                self.reset()
                self.directory(self.stages / name)
                (self.stages / name / 'github-meta.json').write_bytes(meta)
                result, out = self.run_out('-b', str(self.proj), env_extra=env)
                self.assertEqual(result.returncode, code, out)
                self.assertEqual((self.stage / 'github-meta.json').exists(), code == 0)

    def test_name_with_a_newline_stops_before_staging(self):
        # 名前の途中か初めの改行が、作ったプロジェクト名に残る形。引数なしの --clean が見分けられない置き場を作らない（#467）。
        for name in ('alpha\nbeta', '\nalpha'):
            self.check_name_with_a_newline(name)

    def check_name_with_a_newline(self, name):
        target = self.proj.parent / name
        target.mkdir()
        place = self.stages / f'{name}-{self.project_name(target)[-8:]}'
        self.assertEqual(self.project_name(target), place.name)
        for args in ((), ('-b',), ('--check',)):
            with self.subTest(name=name, args=args):
                self.reset()
                result, out = self.run_out(*args, str(target))
                self.assertEqual(result.returncode, 1, out)
                self.assertEqual(out.count('ERROR: 対象のディレクトリの名前に、終わり以外の改行が在るので、起動できません'), 1, out)
                self.assertFalse(self.stages.exists())
                self.assert_no_containers()
        with self.subTest(name=name, args='--clean'):    # 前の版が置いた材料は、消せるまま
            self.directory(place)
            (place / 'packages.txt').write_text('')
            result, out = self.run_out('--clean', str(target))
            self.assertEqual(result.returncode, 0, out)
            self.assertFalse(place.exists())

    def unknown(self, base):
        """c3c が置かないものを base に置く。"""
        base.mkdir(parents=True, exist_ok=True)
        (base / 'my.gitconfig').write_text('mine')
        (base / 'github-meta.aB3xYz1').write_text('mine')
        (base / 'github-meta.あいうえおか').write_text('mine')
        (base / 'Packages.txt').write_text('mine')
        (base / 'mine').mkdir()
        (base / 'mine' / 'packages.txt').write_text('mine')
        (base / 'entrypoint.sh').mkdir()
        (base / 'entrypoint.sh' / 'keep').write_text('mine')
        (base / 'link').symlink_to(self.outside)
        (base / 'new\nline').write_text('mine')

    def test_unknown_entries_are_kept_and_reported(self):
        for args in ((self.proj,), ()):
            with self.subTest(targets=len(args)):
                self.reset()
                (self.outside / 'keep').write_text('keep')
                self.unknown(self.stage)
                kept = [entry for entry in self.shape(self.stage) if entry[0] != '.']
                (self.stage / 'packages.txt').write_text('')
                (self.stage / 'requirements.txt').symlink_to(self.outside / 'keep')
                (self.stage / 'node-version.txt').symlink_to(self.outside)
                before = self.shape(self.outside)
                out = self.clean(*args)
                self.assertEqual([entry for entry in self.shape(self.stage) if entry[0] != '.'], kept)
                self.assertEqual(self.shape(self.outside), before)
                self.assert_said(self.KEPT, self.stage, out)
                if not args:
                    self.assert_said(self.KEPT, self.stages, out)
                self.assertNotIn('消せないもの', out)

    def test_clean_all_keeps_what_is_not_a_project(self):
        names = ('mine', 'Upper-12345678', 'x-1234567', 'x-123456789', 'x-1234567g', '-12345678', 'a' * 41 + '-12345678', 'x-12345678\n')
        for name in names:
            self.directory(self.stages / name)
            (self.stages / name / 'packages.txt').write_text('mine')
        (self.stages / 'file-12345678').write_text('mine')
        before = self.shape(self.stages)
        self.directory(self.other)
        (self.other / 'packages.txt').write_text('')
        (self.stages / 'link-12345678').symlink_to(self.outside)
        (self.outside / 'packages.txt').write_text('keep')
        out = self.clean()
        self.assertEqual([e for e in self.shape(self.stages) if e[0] != '.'], [e for e in before if e[0] != '.'])
        self.assertEqual((self.outside / 'packages.txt').read_text(), 'keep')
        self.assert_said(self.KEPT, self.stages, out)

    def test_clean_all_removes_only_the_symlink_of_the_place(self):
        target = self.put(self.stages, 'link', real='dir')
        self.directory(target / self.stage.name)
        (target / self.stage.name / 'packages.txt').write_text('keep')
        before = self.shape(self.outside)
        out = self.clean()
        self.assertFalse(os.path.lexists(self.stages))
        self.assert_said(self.DONE, self.stages, out)
        self.assertEqual(self.shape(self.outside), before)

    def test_failure_is_reported_apart_from_unknown_entries(self):
        if os.geteuid() == 0:
            self.skipTest('root は許可によらず消せる')
        for args in ((self.proj,), ()):
            for name in ('packages.txt', 'github-meta.aB3xYz', None):
                with self.subTest(targets=len(args), name=name):
                    self.reset()
                    self.directory(self.stage)
                    if name:
                        (self.stage / name).write_text('')
                    locked = self.stage if name else self.stages
                    locked.chmod(0o500)
                    try:
                        out = self.clean(*args)
                    finally:
                        locked.chmod(0o700)
                    self.assertTrue(self.stage.exists())
                    self.assert_said(self.FAILED, self.stage, out)

    def test_readonly_names_do_not_move_the_removal(self):
        # 起動の前に同じ名前が読み取り専用だと、値を受け取れない。その名前の指す別の場所を消さない。
        elsewhere = self.directory(self.outside / 'other-12345678')
        (elsewhere / 'packages.txt').write_text('keep')
        before = self.shape(self.outside)
        startup = self.root / 'startup'
        for name in ('path', 'project', 'name', 'rc', 'out'):
            startup.write_text(f'readonly {name}={elsewhere}\n')
            for args in ((self.proj,), ()):
                with self.subTest(name=name, targets=len(args)):
                    self.remove(self.stages)
                    self.directory(self.stage)
                    (self.stage / 'packages.txt').write_text('')
                    _result, out = self.run_out('--clean', *map(str, args), env_extra={'BASH_ENV': str(startup)})
                    self.assertEqual(self.shape(self.outside), before, out)
                    if name == 'path':    # c3c が使う場所の検査が、先に止める
                        self.assertIn('ERROR: c3c が使う場所がビルドの材料の置き場の中に無いかを調べられません', out)
                    elif name != 'project':    # project が要るのは、ここへ来る前の所
                        self.assertIn('ビルドの材料の置き場を消せないので、スキップします', out)

    def test_unsearchable_place_is_not_reported_as_missing(self):
        # 入る権限が無いと、中のものは在っても「無い」に見える。
        if os.geteuid() == 0:
            self.skipTest('root は許可によらず読める')
        for args in ((self.proj,), ()):
            for locked in (self.stages, self.stage):
                for mode in (0o000, 0o400, 0o600, *((0o300,) if locked == self.stages else ())):    # 0300 は、入れるが、中の一覧を読めない
                    with self.subTest(targets=len(args), locked=locked.name, mode=oct(mode)):
                        self.reset()
                        self.directory(self.stage)
                        (self.stage / 'packages.txt').write_text('')
                        locked.chmod(mode)
                        try:
                            out = self.clean(*args)
                        finally:
                            locked.chmod(0o700)
                        self.assertTrue((self.stage / 'packages.txt').exists())
                        self.assert_said(self.FAILED, self.stage if args else locked, out)

    def test_listing_that_fails_removes_nothing(self):
        # 一覧の find が、何も出さずに、または全部を出した後に失敗するか止められたら、1 つも消さず、知らないものが在るとも言わない。
        real = shlex.quote(shutil.which('find'))
        for option in ('-regextype', '-quit'):
            for shown, end in itertools.product((False, True, 'x.'), ('exit 1', 'kill -TERM $$')):
                with self.subTest(option=option, shown=shown, end=end):
                    self.reset()
                    for place in (self.stage, self.other):
                        self.directory(place)
                        (place / ('packages.txt' if option == '-regextype' else 'mine')).write_text('')
                    before = self.shape(self.stages)
                    (self.bin / 'find').write_text(f'#!/bin/sh\ncase " $* " in *" {option} "*) {"printf x." if shown == "x." else real + ' "$@"' + ("" if shown else " >/dev/null")}; {end} ;; esac\n'
                                                   f'exec {real} "$@"\n')
                    (self.bin / 'find').chmod(0o755)
                    out = self.clean()
                    (self.bin / 'find').unlink()
                    self.assertEqual(self.shape(self.stages), before)
                    self.assert_said(self.FAILED, self.stages, out)

        for answer in ('printf x.; exit 1', "printf 'x\\n'; exit 0", 'exit 0', 'printf x0; kill -KILL $PPID; exit'):    # プロジェクトは消えて、親の置き場にだけ残るとき
            with self.subTest(case='the place itself', answer=answer):
                self.reset()
                self.directory(self.stage)
                (self.stage / 'packages.txt').write_text('')
                (self.stages / 'mine').write_text('')
                (self.bin / 'find').write_text(f'#!/bin/sh\ncase " $* " in *" -quit "*) {answer} ;; esac\nexec {real} "$@"\n')
                (self.bin / 'find').chmod(0o755)
                out = self.clean()
                (self.bin / 'find').unlink()
                self.assertEqual([path.name for path in self.stages.iterdir()], ['mine'])
                self.assert_said(self.FAILED, self.stages, out)

    def test_place_that_is_gone_is_not_reported_as_kept(self):
        # rmdir が、消した後に失敗で終わる。
        real = shlex.quote(shutil.which('rmdir'))
        (self.bin / 'rmdir').write_text(f'#!/bin/sh\n{real} "$@"\nexit 1\n')
        (self.bin / 'rmdir').chmod(0o755)
        for args, place in (((self.proj,), self.stage), ((), self.stage), ((), self.stages)):
            with self.subTest(targets=len(args), place=place.name):
                self.reset()
                self.directory(place)
                out = self.clean(*args)
                self.assertFalse(place.exists())
                self.assertEqual(self.stages.exists(), place == self.stage)    # 中が消えたと言い切れなければ、親は消しに行かない
                if not args:
                    self.assert_said(self.FAILED, self.stages, out)
                self.assert_said(self.FAILED, place, out)

    def test_place_of_another_kind_is_kept(self):
        # 置き場の名前に、ディレクトリでも symlink でもないものが在る。通常のファイルは、知らないものと知らせる。
        for args, place in (((self.proj,), self.stage), ((), self.stage), ((), self.stages)):
            for kind, shown in (('file', self.KEPT), ('empty', self.KEPT), ('fifo', self.FAILED)):
                with self.subTest(targets=len(args), place=place.name, kind=kind):
                    self.reset()
                    place.parent.mkdir(exist_ok=True)
                    os.mkfifo(place) if kind == 'fifo' else place.write_text('mine' if kind == 'file' else '')
                    out = self.clean(*args)
                    self.assertTrue(os.path.lexists(place))
                    self.assert_said(shown, place, out)

    def test_place_that_cannot_be_looked_up_is_not_reported_as_removed(self):
        # rmdir が、消さずに失敗し、その時に親へ入れなくなる。
        if os.geteuid() == 0:
            self.skipTest('root は許可によらず読める')
        for args in ((self.proj,), ()):
            with self.subTest(targets=len(args)):
                self.reset()
                self.directory(self.stage)
                (self.bin / 'rmdir').write_text(f'#!/bin/sh\nchmod 000 {shlex.quote(str(self.stages))}\nexit 1\n')
                (self.bin / 'rmdir').chmod(0o755)
                try:
                    out = self.clean(*args)
                finally:
                    self.stages.chmod(0o700)
                (self.bin / 'rmdir').unlink()
                self.assertTrue(self.stage.exists())
                self.assert_said(self.FAILED, self.stage, out)

    def test_listing_with_another_shape_removes_nothing(self):
        real = shlex.quote(shutil.which('find'))
        elsewhere = self.outside / 'other-12345678'
        for extra in (str(elsewhere), '../../outside/other-12345678', 'mine', 'mine/other-12345678', '', 'other-12345678 mine-12345678', '*-12345678', None):
            for first in (True, False) if extra is not None else (False,):    # None は、終わりの改行が無い答え
                with self.subTest(extra=extra, first=first):
                    self.reset()
                    for place in (self.stage, elsewhere, self.stages / 'mine', self.stages / 'mine' / 'other-12345678'):
                        self.directory(place)
                        (place / 'packages.txt').write_text('')
                    before = self.shape(self.stages), self.shape(self.outside)
                    shown = f"printf '%s\\n' {shlex.quote(extra or '')}{'' if first or not extra else '; echo other-12345678'}"
                    if extra is None:
                        shown = 'printf other-12345678'
                    (self.bin / 'find').write_text(f'#!/bin/sh\ncase " $* " in *" -regextype "*) {shown if first else ":"}; {real} "$@"; {":" if first else shown}; exit 0 ;; esac\n'
                                                   f'exec {real} "$@"\n')
                    (self.bin / 'find').chmod(0o755)
                    out = self.clean()
                    (self.bin / 'find').unlink()
                    self.assertEqual((self.shape(self.stages), self.shape(self.outside)), before)
                    self.assert_said(self.FAILED, self.stages, out)

    def test_word_splitting_does_not_change_the_names(self):
        # 字を区切る設定（IFS）が、起動の前に変わっていても、確かめた名前を 1 つずつ渡す。
        startup = self.root / 'startup'
        for value in ("''", '-', '1'):
            with self.subTest(value=value):
                startup.write_text(f'IFS={value}\n')
                for place in (self.stage, self.other):
                    self.directory(place)
                    (place / 'packages.txt').write_text('')
                out = self.clean(BASH_ENV=str(startup))
                self.assertFalse(self.stages.exists(), out)
                for place in (self.stage, self.other, self.stages):
                    self.assert_said(self.DONE, place, out)

    def shim_find(self, cases):
        """find を、cases（sh の case の枝。$* は前後に空白が付く）に合うときだけ、別の答えにする。"""
        (self.bin / 'find').write_text(f'#!/bin/sh\nreal={shlex.quote(shutil.which("find"))}\ncase " $* " in {cases} esac\nexec "$real" "$@"\n')
        (self.bin / 'find').chmod(0o755)

    # 引数なしの一覧を名前の逆順にする（proj- を other- より先に見る）。
    REVERSED = '*" -regextype "*) "$real" "$@" | sort -r; exit ;;'

    def kind_of(self, path, answer):
        """path の種類の照会（place_kind()）だけを、answer にする枝。"""
        return f"""*{shlex.quote(f" {path.parent}/. ")}*{shlex.quote(f" -name {path.name} -printf %y ")}*) {answer} ;;"""

    def test_lookup_that_fails_is_not_reported_as_missing(self):
        # 置き場か、その親の種類の照会が、失敗する・止められる・違う形で答えると、何も消さず、無いとも消えたとも言わない。
        answers = ('exit 1', 'exit 127', 'kill -TERM $$', 'exit 0', 'printf .; exit 1', 'printf .d; exit 1', 'printf .; kill -TERM $$', 'printf d; exit 0',
                   'printf .dd; exit 0', 'printf .D; exit 0', "printf '.\\n'; exit 0", "printf '.d\\n'; exit 0", 'printf . >&2; exit 0', 'printf .d >&2; exit 0',
                   'printf .d:0; kill -KILL $PPID; exit', 'printf .:0; kill -KILL $PPID; exit',    # 答えを受ける側だけが、途中で終わる
                   'printf .l; exit 0')    # 形は合うが、実物はリンクでない
        for args, asked, place in (((self.proj,), self.stage, self.stage), ((self.proj,), self.stages, self.stage), ((), self.stage, self.stage), ((), self.stages, self.stages)):
            for answer in answers:
                with self.subTest(targets=len(args), asked=asked.name, answer=answer):
                    self.reset()
                    for path in (self.stage, self.other):
                        self.directory(path)
                        (path / 'packages.txt').write_text('')
                    before = self.shape(self.stage), self.shape(self.other)
                    self.shim_find(self.kind_of(asked, answer) + self.REVERSED)
                    out = self.clean(*args)
                    (self.bin / 'find').unlink()
                    self.assertEqual(self.shape(self.stage), before[0])
                    self.assert_said(self.FAILED, place, out)
                    if not args and asked == self.stage:    # 1 つだけ確かめられないとき、ほかのプロジェクトは清掃する
                        self.assertFalse(self.other.exists(), out)
                        self.assert_said(self.DONE, self.other, out)
                        self.assert_said(self.FAILED, self.stages, out)
                    else:
                        self.assertEqual(self.shape(self.other), before[1])

        # 引数なしで、親の照会が 1 回だけ失敗する。初めの 1 回なら何も始めず、プロジェクトごとの 1 回なら、そのプロジェクトだけを飛ばす。
        # 回数を書けないか、1〜9 の 1 字として読めなければ、c3c ごと止めて、この試験を落とす（器具の失敗を、0 回と読まないため）。
        count, listed, failed = self.root / 'count', self.root / 'listed', self.root / 'failed'
        for nth in (1, 2):
            with self.subTest(case='fails once', nth=nth):
                self.reset()
                for path in (self.stage, self.other):
                    self.directory(path)
                    (path / 'packages.txt').write_text('')
                count.write_text('')
                listed.write_text('')
                failed.write_text('')
                self.shim_find(self.kind_of(self.stages, f'echo >>{shlex.quote(str(count))} && n=$(wc -l <{shlex.quote(str(count))}) || kill -KILL 0; case "$n" in [1-9]) ;; *) kill -KILL 0 ;; esac; [ "$n" != {nth} ] || {{ echo "$n" >>{shlex.quote(str(failed))} || kill -KILL 0; exit 1; }}')
                               + f'*" -regextype "*) echo >>{shlex.quote(str(listed))} || kill -KILL 0; "$real" "$@" | sort -r; exit ;;')
                out = self.clean()
                (self.bin / 'find').unlink()
                self.assertTrue((self.stage / 'packages.txt').exists())
                self.assertEqual(self.other.exists(), nth == 1)
                self.assertEqual(failed.read_text(), f'{nth}\n')    # 狙った回に、器具が失敗させた
                self.assertEqual(listed.read_text().count('\n'), nth - 1)    # 初めの照会が失敗したら、一覧も始めない
                if nth == 2:
                    self.assert_said(self.FAILED, self.stage, out)
                    self.assert_said(self.DONE, self.other, out)
                self.assert_said(self.FAILED, self.stages, out)

        # 形は合うが、リンクかどうかが実物と違う答えで、利用者のファイルも、リンクの先のものも消さない。
        for args, place in (((self.proj,), self.stage), ((), self.stage), ((), self.stages)):
            for kind, answer in (('file', '.l'), ('link', '.d')):
                with self.subTest(case='another kind', targets=len(args), place=place.name, kind=kind):
                    self.reset()
                    place.parent.mkdir(exist_ok=True)
                    if kind == 'file':
                        place.write_text('mine')
                    else:
                        (self.put(place, 'link', real='dir') / 'packages.txt').write_text('mine')
                    before = self.shape(place.parent), self.shape(self.outside)
                    self.shim_find(self.kind_of(place, f'printf {answer}; exit 0'))
                    out = self.clean(*args)
                    (self.bin / 'find').unlink()
                    self.assertEqual((self.shape(place.parent), self.shape(self.outside)), before)
                    self.assert_said(self.FAILED, place, out)

        # c3c と同じ名前のディレクトリだと確かめられなければ、知らないものが在るとは言わない。
        for args in ((self.proj,), ()):
            with self.subTest(case='a directory with a staged name', targets=len(args)):
                self.reset()
                self.directory(self.stage / 'packages.txt')
                self.shim_find(self.kind_of(self.stage / 'packages.txt', 'printf .d; exit 1'))
                out = self.clean(*args)
                (self.bin / 'find').unlink()
                self.assertTrue((self.stage / 'packages.txt').is_dir())
                self.assert_said(self.FAILED, self.stage, out)

    def test_stat_that_fails_another_way_stops_the_checks_before_launch(self):
        # 起動の前の検査（承認の記録の置き場と、ビルドの材料の置き場の 2 段）が使う names_visible()。先が無いときと同じ終わりの
        # 文でも、終了コードが 1 でないか、ほかの失敗の文も出ていれば、中を確かめたことにしない。
        store = self.state_dir / 'mcp-approvals' / 'claude-project'
        self.directory(self.stage)
        self.directory(store)
        real = shlex.quote(shutil.which('stat'))
        gone = "echo 'stat: No such file or directory' >&2"
        for place in (store, self.stages, self.stage):
            for answer in (f'{gone}; exit 127', f"echo 'stat: Input/output error' >&2; {gone}; exit 1", f'{gone}; echo >&2; exit 1', f'echo >&2; {gone}; exit 1',
                           "echo 'stat: No such file or directory'; exit 1", "printf 'stat: No such file or directory' >&2; exit 1",
                           "printf 'stat: error:0' >&2; kill -KILL $PPID; exit"):    # 終わりの 1 つは、答えを受ける側だけが、途中で終わる
                for args in (('--check',), (), ('-b',)):
                    with self.subTest(place=place.name, answer=answer, args=args):
                        (self.bin / 'stat').write_text(f'#!/bin/sh\nfor last; do :; done\n[ "$last" != {shlex.quote(str(place))}/. ] || {{ {answer}; }}\nexec {real} "$@"\n')
                        (self.bin / 'stat').chmod(0o755)
                        result, out = self.run_out(*args, str(self.proj), env_extra={'LC_ALL': 'C.UTF-8'})
                        (self.bin / 'stat').unlink()
                        self.assertEqual(result.returncode, 1, out)
                        self.assert_no_containers()
                        self.assertIn(f'（{place}）の中を確かめられません', out)

        # 捨て先（/dev/null）を開けず、stat が動かないとき。本物は変えられないので、関数の中のパスだけを、開けない所に替えた c3c で見る。
        launcher = self.runner / 'c3c'
        text = launcher.read_text()
        start = text.index('\nnames_visible() {\n')
        end = text.index('\n}\n', start)
        body = text[start:end]
        self.assertEqual(body.count('>/dev/null'), 1)
        launcher.write_text(text[:start] + body.replace('>/dev/null', f'>{self.outside}/nowhere/x') + text[end:])
        result, out = self.run_out('--check', str(self.proj), env_extra={'LC_ALL': 'C.UTF-8'})
        launcher.write_text(text)
        self.assertEqual(result.returncode, 1, out)
        for place in (store, self.stages, self.stage):
            self.assertIn(f'（{place}）の中を確かめられません', out)

    def test_names_visible_reads_only_the_answers_it_knows(self):
        # 起動の試験では、呼び出し元が先に戻って届かない形を、関数だけを取り出して見る。
        text = (self.runner / 'c3c').read_text()
        start = text.index('\nnames_visible() {\n') + 1
        body = text[start:text.index('\n}\n', start) + 3]
        place = self.outside / 'place'
        self.directory(place / 'ok')
        (place / 'file').write_text('')
        (place / 'loop').symlink_to('loop')
        (place / 'dangling').symlink_to('nowhere')
        self.directory(place / 'locked' / 'in')
        (place / 'locked').chmod(0)

        def asked(name, function=body, before=''):
            return subprocess.run(['bash', '-c', f'{before}\n{function}names_visible "$1"', '-', str(place / name)], env={**self.env, 'LC_ALL': 'C.UTF-8'},
                                  capture_output=True, text=True, timeout=60).returncode
        try:
            have = subprocess.run(['locale', '-a'], capture_output=True, text=True).stdout.split()
            for before in ('', *(f'export LC_ALL={name}; readonly LC_ALL' for name in ('ja_JP.utf8',) if name in have)):
                for name, code in (('ok', 0), ('missing', 0), ('missing/below', 0), ('dangling/below', 0), ('file/below', 0), ('loop', 0), *((('locked/in', 1),) if os.geteuid() else ())):
                    with self.subTest(before=before, name=name):
                        self.assertEqual(asked(name, before=before), code)
            for change in (('3>&1', '3>&9'), ('2>&3', '2>&9')):    # 出力先を付け替えられず、stat が動かない（9 は開いていない）
                with self.subTest(change=change):
                    self.assertEqual(body.count(change[0]), 1)
                    self.assertEqual(asked('ok', body.replace(*change)), 1)
            (self.bin / 'stat').write_text("#!/bin/sh\nprintf 'a warning\\nanother\\n' >&2\n")    # 成功なら、標準エラーの文は見ない
            (self.bin / 'stat').chmod(0o755)
            self.assertEqual(asked('ok'), 0)
            (self.bin / 'stat').unlink()
        finally:
            (place / 'locked').chmod(0o700)

    def test_names_at_the_edges(self):
        kept = ('github-meta.aB3xY', 'github-meta.aB3xY.', 'github-meta.aB3xY\n', 'github-meta.')
        places = [self.stages / name for name in ('a-12345678', 'a' * 40 + '-12345678', '_--12345678', self.stage.name)]
        for args in ((self.proj,), ()):
            with self.subTest(targets=len(args)):
                self.reset()
                for place in places:
                    self.directory(place)
                for name in kept:
                    (self.stage / name).write_text('mine')
                (self.stage / 'packages.txt').symlink_to(self.outside / 'nowhere')
                (self.stage / 'github-meta.aB3xYz').symlink_to(self.outside / 'nowhere')
                for _ in range(2):    # もう一度走らせても同じ
                    out = self.clean(*args)
                    self.assertEqual(sorted(path.name for path in self.stage.iterdir()), sorted(kept))
                    self.assert_said(self.KEPT, self.stage, out)
                    self.assertEqual([place.exists() for place in places], [bool(args)] * 3 + [True])

    def test_failure_wins_over_unknown_entries(self):
        if os.geteuid() == 0:
            self.skipTest('root は許可によらず消せる')
        for args in ((self.proj,), ()):
            with self.subTest(targets=len(args)):
                self.reset()
                for place in (self.stage, self.other):
                    self.directory(place)
                    (place / 'packages.txt').write_text('')
                (self.stage / 'mine').write_text('mine')
                self.shim_find(self.REVERSED)
                self.stage.chmod(0o500)
                try:
                    out = self.clean(*args)
                finally:
                    self.stage.chmod(0o700)
                self.assert_said(self.FAILED, self.stage, out)
                self.assertEqual(self.other.exists(), bool(args))
                if not args:
                    self.assert_said(self.DONE, self.other, out)
                    self.assert_said(self.FAILED, self.stages, out)

    def test_link_that_cannot_be_removed_is_reported(self):
        if os.geteuid() == 0:
            self.skipTest('root は許可によらず消せる')
        for link, args in ((self.stage, (self.proj,)), (self.stage, ()), (self.stages, ())):
            with self.subTest(link=link.name, targets=len(args)):
                self.reset()
                self.put(link, 'link', real='dir')
                link.parent.chmod(0o500)
                try:
                    out = self.clean(*args)
                finally:
                    link.parent.chmod(0o700)
                self.assertTrue(link.is_symlink())
                self.assert_said('symlink を消せないので、スキップします: {}', link, out)

    def test_readonly_locale_does_not_stop_the_removal(self):
        startup = self.root / 'startup'
        have = subprocess.run(['locale', '-a'], capture_output=True, text=True).stdout.split()
        for locale in ('C.UTF-8', *(name for name in ('ja_JP.utf8',) if name in have)):
            for args in ((str(self.proj),), ()):
                with self.subTest(locale=locale, targets=len(args)):
                    startup.write_text(f'export LC_ALL={locale}\nreadonly LC_ALL\n')
                    self.directory(self.stage)
                    (self.stage / 'github-meta.aB3xYz').write_text('')
                    out = self.clean(*args, BASH_ENV=str(startup))
                    self.assertFalse(self.stage.exists())
                    self.assert_said(self.DONE, self.stage, out)

    def test_readonly_locale_does_not_hide_a_missing_place(self):
        if 'ja_JP.utf8' not in subprocess.run(['locale', '-a'], capture_output=True, text=True).stdout.split():
            self.skipTest('ja_JP.utf8 が無い')
        startup = self.root / 'startup'
        startup.write_text('export LC_ALL=ja_JP.utf8\nreadonly LC_ALL\n')
        for mode in (None, 0o000):
            with self.subTest(mode=mode):
                if mode is not None:
                    if os.geteuid() == 0:
                        self.skipTest('root は許可によらず読める')
                    self.directory(self.stages).chmod(mode)
                out = self.clean(self.proj, BASH_ENV=str(startup))
                if mode is not None:
                    self.stages.chmod(0o700)
                self.assert_said(self.GONE if mode is None else self.FAILED, self.stage, out)

    def test_unreadable_place_is_reported_as_failure(self):
        if os.geteuid() == 0:
            self.skipTest('root は許可によらず読める')
        for args, locked in (((self.proj,), self.stage), ((), self.stages)):
            with self.subTest(targets=len(args)):
                self.reset()
                self.directory(self.stage)
                (self.stage / 'mine').write_text('mine')
                locked.chmod(0o300)
                try:
                    out = self.clean(*args)
                finally:
                    locked.chmod(0o700)
                self.assertEqual((self.stage / 'mine').read_text(), 'mine')
                self.assert_said(self.FAILED, locked, out)

    def test_missing_place_is_skipped(self):
        for args in ((self.proj,), ()):
            with self.subTest(targets=len(args)):
                out = self.clean(*args)
                self.assert_said(self.GONE, self.stage if args else self.stages, out)
                self.directory(self.stages)    # 在るが空
                out = self.clean(*args)
                self.assertEqual(self.stages.exists(), bool(args), out)
                self.assert_said(self.GONE if args else self.DONE, self.stage if args else self.stages, out)
                self.reset()
        with self.subTest(case='the parent is a file'):
            self.stages.write_text('mine')
            out = self.clean(self.proj)
            self.assertEqual(self.stages.read_text(), 'mine')
            self.assert_said(self.GONE, self.stage, out)


if __name__ == '__main__':
    unittest.main()
