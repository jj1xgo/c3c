#!/usr/bin/env python3
"""設定ディレクトリの新旧選択（c3c 第2b-1段階 Task 3）の launcher 経路の回帰試験。

tests/test_c3c_launch.py の隔離 HOME・fixture project・fake podman/compose をそのまま使い、本物の `c3c` を直接と
旧名 `claude-container` の外部 symlink 経由で起動する（旧入口は削除済みで、どちらも同じ parser）。
実 Podman・実ユーザー設定・認証には触れない。

契約は、c3c 第2b-1段階で決めた次の配置表:

| `.c3c` | `.claude-container.d` | 通常起動 / check |
|---|---|---|
| なし | なし | `.c3c` を参照元として既存 fallback。directory は作らない |
| directory | なし | `.c3c` を採用 |
| 任意 | 存在（型を問わない） | ERROR（改名 第 2 段、v16 で旧名の読み取りを廃止。`mv -T` を案内） |
| file / dangling link 等 | なし | ERROR、ビルドや env 読込より前に停止 |

directory へ解決できる symlink は許容し、二重配置は `-e` だけでなく `-L` でも検出する。`--check` は対象ごとに診断を続け
何も書かず、選択に失敗した対象では env・resolver・hash を呼ばない。clean 系は設定の状態に関わらず既存対象を清掃する。
呼出名（`c3c` / 旧名 symlink `claude-container`）で探索結果を変えない。
"""

import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import unittest

from test_c3c_launch import LaunchCase, REPO, SUPPORTED

NEW = '.c3c'
LEGACY = '.claude-container.d'
# env が読まれたら必ず出る目印（legacy トークン変数は fail-closed の ERROR 文言に変数名が載る）。
ENV_PROBE = 'GH_TOKEN_FILE'
# 同梱 default: Node.js は固定版、Codex CLI は latest。
DEFAULT_NODE = '24.18.0'
DEFAULT_CODEX = 'latest'
EMPTY_SHA256 = hashlib.sha256(b'').hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode()).hexdigest()


class ConfigCase(LaunchCase):
    def setUp(self):
        super().setUp()
        self.legacy = self.proj / LEGACY
        self.new = self.proj / NEW
        self.build_context = self.runner / '.build-context'

    # --- layout helpers ---------------------------------------------------

    def use_new_layout(self):
        return self.new

    def use_legacy_layout(self):
        """旧名だけの配置（第 2 段では ERROR になる配置）。"""
        self.new.rename(self.legacy)
        self.conf = self.legacy
        return self.legacy

    def use_no_layout(self):
        for item in self.new.iterdir():
            item.unlink()
        self.new.rmdir()

    def remove_entry(self, path):
        """symlink・file・directory のどれでも、`path` という名前を消す（リンク先は消さない）。"""
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            for item in path.iterdir():
                item.unlink()
            path.rmdir()

    def clear_layout(self):
        for path in (self.new, self.legacy):
            self.remove_entry(path)

    def make_env(self, directory, extra=''):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'env').write_text(f'CODEX_DIR={self.codex_dir}\n' + extra)

    def staged_files(self, path=None):
        target = self.build_context / self.project_name(path)
        if not target.is_dir():
            return None
        result = {}
        for item in sorted(target.iterdir()):
            if item.name.startswith('github-meta'):
                continue
            result[item.name] = hashlib.sha256(item.read_bytes()).hexdigest()
        return result

    def snapshot_all(self):
        return self.snapshot(self.home), self.snapshot(self.proj), self.snapshot(self.build_context) \
            if self.build_context.exists() else None

    def run_check(self, entry, *dirs):
        if entry == 'c3c':
            return self.run_c3c('--check', *[str(d) for d in dirs])
        return self.run_legacy('--check', *[str(d) for d in dirs])

    def assert_env_not_read(self, output):
        self.assertNotIn(ENV_PROBE, output, 'select が失敗した対象で env を読んでいる')


class SelectionTableTests(ConfigCase):
    """冒頭の配置表。通常起動（c3c 直接と旧名 symlink 経由）と --check の双方で同じ結果になる。"""

    def test_no_config_dir_uses_c3c_as_reference_without_creating_it(self):
        self.use_no_layout()
        self.state['image_exists'] = False
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertFalse(self.new.exists(), '.c3c を作らない')
        self.assertFalse(self.legacy.exists(), '旧名も作らない')
        self.assertNotIn('旧名', result.stderr)
        # fallback の案内は採用パス（.c3c）で出す。
        self.assertIn(f'{self.proj}/{NEW}/packages.txt', result.stderr)
        self.assertNotIn(LEGACY, result.stderr)
        for entry in ('c3c', 'legacy'):
            with self.subTest(entry=entry):
                result = self.run_check(entry, self.proj)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f'{NEW}/env なし', result.stdout)
                self.assertNotIn(LEGACY, result.stdout + result.stderr)
                self.assertFalse(self.new.exists())

    def test_new_layout_is_adopted_by_both_entries_without_warning(self):
        self.use_new_layout()
        for label, runner in (('c3c', self.run_c3c), ('legacy', self.run_legacy)):
            with self.subTest(entry=label):
                result = runner(str(self.proj))
                run = self.assert_single_run(result)
                self.assertEqual(run['env']['CODEX_DIR'], str(self.codex_dir), '.c3c/env を読んでいる')
                self.assertNotIn('旧名', result.stderr)
                self.assertNotIn(LEGACY, result.stderr)
        for entry in ('c3c', 'legacy'):
            with self.subTest(check=entry):
                result = self.run_check(entry, self.proj)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f'{NEW}/env あり', result.stdout)
                self.assertNotIn('旧名', result.stdout)
                self.assertNotIn(LEGACY, result.stdout + result.stderr)

    def test_legacy_layout_is_rejected_before_env_and_build(self):
        # 改名 第 2 段: 旧名 .claude-container.d は、.c3c の有無に関わらず存在するだけで ERROR。env を読まず、
        # ビルドへも進まない。案内は mv -T（.c3c が既にあっても中へ入れない）。
        self.make_env(self.use_legacy_layout(), f'{ENV_PROBE}=/x\n')
        for entry, runner, args in (('c3c', self.run_c3c, [str(self.proj)]),
                                    ('legacy', self.run_legacy, [str(self.proj)])):
            with self.subTest(entry=entry):
                result = runner(*args)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(LEGACY, result.stderr)
                self.assertIn('mv -T', result.stderr)
                self.assert_env_not_read(result.stdout + result.stderr)
                self.assertEqual(self.compose_calls(), [])
        result = self.run_check('c3c', self.proj)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('[FAIL]', result.stdout)
        self.assert_env_not_read(result.stdout + result.stderr)

    def test_legacy_directory_is_rejected_even_next_to_new(self):
        self.make_env(self.new)
        self.legacy.mkdir()
        result = self.run_c3c(str(self.proj))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(LEGACY, result.stderr)

    def test_both_directories_are_rejected_before_env_is_read_even_with_identical_content(self):
        self.make_env(self.new, f'{ENV_PROBE}=x\n')
        self.legacy.mkdir()
        (self.legacy / 'env').write_text((self.new / 'env').read_text())
        before = self.snapshot(self.proj)
        for label, runner, args in (('c3c', self.run_c3c, [str(self.proj)]),
                                    ('legacy-name', self.run_legacy, [str(self.proj)]),
                                    ('legacy-name -b', self.run_legacy, ['-b', str(self.proj)])):
            with self.subTest(entry=label):
                result = runner(*args)
                self.assertEqual(result.returncode, 1, label + ': ' + result.stdout + result.stderr)
                self.assertIn('ERROR', result.stderr)
                self.assertIn(NEW, result.stderr)
                self.assertIn(LEGACY, result.stderr)
                self.assert_env_not_read(result.stderr)
                self.assertEqual(self.calls, [], 'podman を呼ばない（image 確認・build・run のいずれも）')
                self.assertIsNone(self.staged_files(), 'ステージングしない')
                self.assertEqual(self.snapshot(self.proj), before, '対象リポジトリを変更しない')
        # CLI を指定しない起動（端末なし）も同じく止まり、container を起動しない。
        result = self.run_c3c(str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.calls, [])
        # 起動台帳には他のガード失敗と同じく記録される（--check の一括診断で拾うため）。
        self.assertIn(str(self.proj), (self.state_dir / 'projects').read_text())

    def test_two_links_to_the_same_directory_are_still_both_present(self):
        real = self.root / 'shared-conf'
        self.make_env(real)

        def two_symlinks():
            self.new.symlink_to(real)
            self.legacy.symlink_to(real)

        def legacy_links_into_new():
            self.make_env(self.new)
            self.legacy.symlink_to(self.new)

        def new_links_into_legacy():
            self.make_env(self.legacy)
            self.new.symlink_to(self.legacy)

        def relative_pair():
            self.new.symlink_to(Path('..') / 'shared-conf')
            self.legacy.symlink_to(Path('..') / 'shared-conf')

        for arrange in (two_symlinks, legacy_links_into_new, new_links_into_legacy, relative_pair):
            with self.subTest(case=arrange.__name__):
                self.clear_layout()
                arrange()
                result = self.run_c3c(str(self.proj))
                self.assertEqual(result.returncode, 1, arrange.__name__ + ': ' + result.stdout + result.stderr)
                self.assertIn('ERROR', result.stderr)
                self.assertEqual(self.calls, [])
                result = self.run_check('c3c', self.proj)
                self.assertEqual(result.returncode, 1, arrange.__name__ + ': ' + result.stdout + result.stderr)
                self.assertIn('→ 結果: FAIL', result.stdout)
                self.assertTrue(real.is_dir(), 'リンク先を消していない')

    def test_symlink_to_a_directory_is_accepted_only_for_the_new_name(self):
        real = self.root / 'conf-real'
        self.make_env(real)
        (real / 'codex-version.txt').write_text(SUPPORTED + '\n')
        (real / 'node-version.txt').write_text('22\n')
        with self.subTest(name=NEW):
            self.use_no_layout()
            self.new.symlink_to(real)
            run = self.assert_single_run(self.run_c3c(str(self.proj)))
            self.assertEqual(run['env']['CODEX_DIR'], str(self.codex_dir))
            result = self.run_check('legacy', self.proj)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn('旧名', result.stdout)
            self.new.unlink()
        with self.subTest(name=LEGACY):
            # 旧名は directory への symlink でも ERROR（改名 第 2 段）。リンクは動かさない。
            self.legacy.symlink_to(Path('..') / 'conf-real')
            result = self.run_c3c(str(self.proj))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(LEGACY, result.stderr)
            self.assertEqual(self.compose_calls(), [])
            self.assertTrue(self.legacy.is_symlink(), 'symlink のまま（移動しない）')

    def test_file_or_dangling_link_is_an_error_before_env_and_build(self):
        real_file = self.root / 'not-a-dir'
        real_file.write_text('x')

        def as_file(path):
            path.write_text('x')

        def as_dangling(path):
            path.symlink_to(self.root / 'nowhere')

        def as_link_to_file(path):
            path.symlink_to(real_file)

        cases = {
            '.c3c is a file': (self.new, as_file, None),
            '.c3c is a dangling link': (self.new, as_dangling, None),
            '.c3c links to a file': (self.new, as_link_to_file, None),
            'legacy is a file': (self.legacy, as_file, None),
            'legacy is a dangling link': (self.legacy, as_dangling, None),
            'legacy links to a file': (self.legacy, as_link_to_file, None),
            # 片方が正しい directory でも、もう片方が不正なら二重配置として止める（混ぜない）。
            '.c3c dir + legacy dangling': (self.legacy, as_dangling, self.new),
            'legacy dir + .c3c file': (self.new, as_file, self.legacy),
        }
        for label, (target, arrange, keep_dir) in cases.items():
            with self.subTest(case=label):
                self.clear_layout()
                if keep_dir is not None:
                    self.make_env(keep_dir, f'{ENV_PROBE}=x\n')
                arrange(target)
                before = self.snapshot(self.proj)
                self.state = {'image_exists': False}
                for entry, runner, args in (('c3c', self.run_c3c, [str(self.proj)]),
                                            ('legacy', self.run_legacy, ['-b', str(self.proj)])):
                    result = runner(*args)
                    self.assertEqual(result.returncode, 1, f'{label}/{entry}: ' + result.stdout + result.stderr)
                    self.assertIn('ERROR', result.stderr)
                    # 旧名があれば旧名を、無ければ不正な .c3c を名指しする（旧名の検出が先）。
                    named = self.legacy if os.path.lexists(self.legacy) else target
                    self.assertIn(str(named), result.stderr, '不正なパスを名指しする')
                    self.assert_env_not_read(result.stderr)
                    self.assertEqual(self.calls, [], 'build・run へ進まない')
                    self.assertIsNone(self.staged_files())
                    self.assertEqual(self.snapshot(self.proj), before)
                for entry in ('c3c', 'legacy'):
                    result = self.run_check(entry, self.proj)
                    self.assertEqual(result.returncode, 1, f'{label}/{entry} check: ' + result.stdout + result.stderr)
                    self.assertIn('→ 結果: FAIL', result.stdout)
                    self.assert_env_not_read(result.stdout + result.stderr)
                    self.assertNotIn('unexpected exit', result.stdout)
                    self.assertNotIn('unbound', result.stdout + result.stderr)
                    self.assertEqual(self.snapshot(self.proj), before)


class CheckAndCleanContractTests(ConfigCase):
    def test_check_reports_fail_for_one_target_and_continues_with_the_next_without_writing(self):
        # proj: 二重配置（env に probe）。other: 新配置で正常。
        self.make_env(self.new, f'{ENV_PROBE}=x\n')
        self.legacy.mkdir()
        other = self.root / 'other'
        self.make_env(other / NEW)
        for name in ('packages.txt', 'requirements.txt', 'allowed-domains.txt'):
            (other / NEW / name).write_text('')
        # 起動台帳に両方を載せ、引数なし --check でも同じ経路を通す。
        ledger = self.state_dir / 'projects'
        ledger.parent.mkdir(parents=True, mode=0o700)
        ledger.write_text(f'{self.proj}\n{other}\n')
        self.build_context.mkdir(exist_ok=True)
        (self.build_context / 'stale').mkdir()
        before = self.snapshot(self.home), self.snapshot(self.proj), self.snapshot(other), self.snapshot(self.build_context)
        for label, args in (('explicit', [str(self.proj), str(other)]), ('ledger', [])):
            for entry in ('c3c', 'legacy'):
                with self.subTest(case=label, entry=entry):
                    runner = self.run_c3c if entry == 'c3c' else self.run_legacy
                    result = runner('--check', *args)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    out = result.stdout
                    proj_part = out.split(f'=== {self.proj} ===', 1)[1].split(f'=== {other} ===', 1)[0]
                    other_part = out.split(f'=== {other} ===', 1)[1]
                    self.assertIn('ERROR', proj_part)
                    self.assertIn('→ 結果: FAIL', proj_part)
                    self.assert_env_not_read(proj_part)
                    self.assertNotIn('MCP監査ゲート', proj_part, 'select 失敗後の診断へ進まない')
                    # other は fixture の都合（~/.claude の placeholder 未作成・fake image のラベル無し）で WARN。
                    self.assertRegex(other_part, r'→ 結果: (PASS|WARN)')
                    self.assertIn('MCP監査ゲート', other_part, '次の対象は最後まで診断する')
                    self.assertRegex(out, r'PASS: \d+   WARN: \d+   FAIL: 1\n')
                    self.assertIn(f'  - {self.proj}\n', out)
                    self.assertNotIn('unexpected exit', out)
                    self.assertNotIn('unbound', out + result.stderr)
                    self.assertEqual((self.snapshot(self.home), self.snapshot(self.proj), self.snapshot(other),
                                      self.snapshot(self.build_context)), before, '何も書かない')

    def test_clean_removes_existing_targets_regardless_of_config_state(self):
        # まず正常に起動してイメージ・build-context・台帳を作る。承認記録は Claude の MCP 承認記録を置く。
        self.state['image_exists'] = False
        self.assert_single_run(self.run_c3c(str(self.proj)))
        name = self.project_name()
        self.assertIsNotNone(self.staged_files())
        self.assertIn(str(self.proj), (self.state_dir / 'projects').read_text())
        record = self.store / name
        for label, arrange in (('double placement', lambda: (self.make_env(self.new), self.legacy.mkdir(exist_ok=True))),
                               ('.c3c is a file', lambda: self.new.write_text('x'))):
            with self.subTest(case=label):
                self.remove_entry(self.new)
                arrange()
                # 清掃対象を再度用意する（前の subTest が消しているため）。
                (self.build_context / name).mkdir(parents=True, exist_ok=True)
                (self.build_context / name / 'packages.txt').write_text('')
                record.parent.mkdir(parents=True, exist_ok=True)
                record.write_text('{}')
                (self.state_dir / 'projects').write_text(f'{self.proj}\n{self.root}/keep\n')
                self.state['image_exists'] = True
                # 設定が不正でも通常起動は止まる…
                result = self.run_c3c(str(self.proj))
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                # …が、清掃は既存契約どおり進む（c3c 直接と旧名 symlink 経由の両方）。
                for entry, runner in (('c3c', self.run_c3c), ('legacy', self.run_legacy)):
                    result = runner('--clean', str(self.proj))
                    self.assertEqual(result.returncode, 0, f'{label}/{entry}: ' + result.stdout + result.stderr)
                    self.assertIn(f'イメージを削除します: localhost/{name}', result.stdout)
                    self.assertTrue(any(c['args'][:2] == ['rmi', f'localhost/{name}_claude-auth-workspace'] for c in self.calls))
                    self.assertFalse((self.build_context / name).exists())
                    self.assertFalse(record.exists())
                    self.assertEqual((self.state_dir / 'projects').read_text(), f'{self.root}/keep\n')
                    self.assertNotIn('ERROR', result.stderr)
                    (self.build_context / name).mkdir(parents=True, exist_ok=True)
                    record.write_text('{}')
                    (self.state_dir / 'projects').write_text(f'{self.proj}\n{self.root}/keep\n')
        # --clean（全件）も設定状態に依存しない。
        result = self.run_c3c('--clean')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_env_cannot_move_the_config_directory_after_selection(self):
        self.use_new_layout()
        evil = self.root / 'evil'
        self.make_env(evil)
        (self.new / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nPROJECT_CONF_DIR={evil}\nPROJECT_CONF_NAME=evil\n')
        (evil / 'base-image.txt').write_text('debian:evil\n')
        result = self.run_c3c(str(self.proj))
        run = self.assert_single_run(result)
        self.assertEqual(run['env']['CODEX_DIR'], str(self.codex_dir))
        # compose に渡る値は完全名（base_image_pull_ref()。#248）。
        self.assertEqual(run['env']['BASE_IMAGE'], 'docker.io/library/debian:stable', 'evil 側の base-image.txt は読まれない')
        self.assertIn('PROJECT_CONF_DIR', result.stderr, '許可リスト外として WARNING')


class ResolverConsistencyTests(ConfigCase):
    """入力のステージングと asset hash、env は build context に混入しない、.env は遮断。"""

    def fill_inputs(self, directory):
        (directory / 'packages.txt').write_text('htop\n')
        (directory / 'requirements.txt').write_text('requests\n')
        (directory / 'allowed-domains.txt').write_text('example.org\n')
        (directory / 'allowed-ports.txt').write_text('443\n')
        (directory / 'base-image.txt').write_text('debian:testing\n')

    def run_and_capture(self, *args):
        self.state = {'image_exists': False}
        result = self.run_c3c(*args)
        run = self.assert_single_run(result)
        self.assertEqual(run['env']['CODEX_DIR'], str(self.codex_dir), '採用した配置の env を読んでいる')
        return run, self.staged_files()

    def test_inputs_are_staged_and_env_file_is_not_interpolated(self):
        self.fill_inputs(self.new)
        (self.proj / '.env').write_text('CODEX_DIR=/evil\nC3C_NO_FIREWALL=1\n')
        run, staged = self.run_and_capture(str(self.proj))
        self.assertIsNotNone(staged)
        self.assertEqual(staged and hashlib.sha256(b'htop\n').hexdigest(), staged['packages.txt'])
        self.assertNotIn('env', staged, 'ランタイム設定を焼き込まない')
        self.assertRegex(run['env']['ASSET_HASH'], r'^[0-9a-f]{64}$')
        # compose に渡る値は完全名（base_image_pull_ref()。#248）。
        self.assertEqual(run['env']['BASE_IMAGE'], 'docker.io/library/debian:testing')
        # .env は補間に使わせない（--env-file /dev/null）。
        args = run['args']
        self.assertIn('--env-file', args)
        self.assertEqual(args[args.index('--env-file') + 1], '/dev/null')
        self.assertEqual(run['env']['CODEX_DIR'], str(self.codex_dir))
        # 入力を変えれば hash は変わる（比較が空の一致でないことの確認）。
        (self.new / 'packages.txt').write_text('htop\nvim\n')
        changed_run, changed_staged = self.run_and_capture(str(self.proj))
        self.assertNotEqual(changed_run['env']['ASSET_HASH'], run['env']['ASSET_HASH'])
        self.assertNotEqual(changed_staged['packages.txt'], staged['packages.txt'])

    def test_fixed_boundary_assets_cannot_be_overridden_from_the_new_layout(self):
        self.use_new_layout()
        baseline_run, baseline_staged = self.run_and_capture(str(self.proj))
        for name in ('entrypoint.sh', 'init-firewall.sh', 'git-askpass.sh', 'validate-build-input.sh',
                     'Dockerfile.claude', 'claude-project-audit.py', 'codex-launcher.sh', 'install-apt-sources.sh', 'check-boundary-files.sh', 'ipv6-firewall.py', 'firewall-refresh.py',
                     'compose.ipv6.yml', 'compose.preflight.yml', 'compose.image-pin.yml', 'compose.home-mount.yml', 'compose.home-mount-ro.yml'):
            (self.new / name).write_text('#!/bin/sh\nexit 99\n')
        run, staged = self.run_and_capture(str(self.proj))
        self.assertEqual(staged, baseline_staged, 'project 側の同名ファイルはステージされない')
        self.assertEqual(run['env']['ASSET_HASH'], baseline_run['env']['ASSET_HASH'])
        for name in ('entrypoint.sh', 'validate-build-input.sh'):
            self.assertEqual(staged[name], hashlib.sha256((self.runner / name).read_bytes()).hexdigest())


class LinkedInputTests(ConfigCase):
    """ビルドの入力が symlink なら、先を見ずに止める。`.c3c` 自体がディレクトリへの symlink の形は使える。"""

    BODY = 'only-in-the-target.example\n'

    def setUp(self):
        super().setUp()
        self.target = self.home / 'target.txt'
        self.target.write_text(self.BODY)
        self.target.chmod(0o600)
        self.empty_targets = {'dangling': self.root / 'nowhere', 'dev-null': Path('/dev/null'), 'directory': self.home}

    def input_names(self):
        """プロジェクト側に置ける入力の名前（resolve_asset_source() の、$PROJECT_CONF_DIR を見る分岐から取る）。"""
        body = self.launcher.read_text().split('\nresolve_asset_source() {', 1)[1].split('\n}\n', 1)[0]
        branches = re.findall(r'^    ([a-z0-9. |-]+)\)\n(.*?);;', body, re.M | re.S)
        names = [name for pattern, code in branches if 'PROJECT_CONF_DIR' in code for name in pattern.split(' | ')]
        self.assertEqual(len(names), 8, names)
        return names

    def staged_bytes(self):
        """材料の置き場の中身。symlink は先を読まず、symlink と分かる値にする。"""
        return {str(p.relative_to(self.build_context)): b'(symlink)' if p.is_symlink() else p.read_bytes()
                for p in self.build_context.rglob('*') if p.is_symlink() or p.is_file()}

    def assert_target_not_shown(self, result):
        self.assertNotIn(self.BODY.strip(), result.stdout + result.stderr, '先の中身を出さない')
        self.assertNotIn(str(self.target), result.stdout + result.stderr, '先のパスを出さない')

    def assert_link_stops(self, path, *args, built=True):
        before = self.snapshot(self.proj)
        self.state = {'image_exists': built}
        result = self.run_c3c(*args, str(self.proj))
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertIn(f'ERROR: ビルドの設定ファイルが symlink です（{path}）', output)
        self.assert_env_not_read(output)
        self.assert_target_not_shown(result)
        self.assertEqual(self.compose_calls(), [], 'ビルドにも起動にも進まない')
        self.assertIsNone(self.staged_files(), '材料の置き場に何も写さない')
        self.assertEqual(self.snapshot(self.proj), before)
        return result

    def test_linked_input_stops_whatever_the_target_is(self):
        self.make_env(self.new, f'{ENV_PROBE}=x\n')
        empty = self.home / 'empty.txt'
        empty.touch()
        targets = {'file': self.target, 'empty': empty, 'inside': Path('env'), **self.empty_targets}
        for name in self.input_names():
            path = self.new / name
            for kind, target in targets.items():
                with self.subTest(name=name, target=kind):
                    self.remove_entry(path)
                    path.symlink_to(target)
                    self.assert_link_stops(path)
            self.remove_entry(path)

    def test_linked_input_stops_build_and_check(self):
        self.make_env(self.new, f'{ENV_PROBE}=x\n')
        for name in self.input_names():
            path = self.new / name
            self.remove_entry(path)
            path.symlink_to(self.target)
            with self.subTest(name=name, mode='image missing'):
                self.assert_link_stops(path, built=False)
            with self.subTest(name=name, mode='-b'):
                self.assert_link_stops(path, '-b')
            with self.subTest(name=name, mode='--check'):
                self.assertIn('→ 結果: FAIL', self.assert_link_stops(path, '--check').stdout)
            self.remove_entry(path)

    def test_all_linked_inputs_are_listed_and_check_goes_on_to_the_next_target(self):
        names = self.input_names()
        for name in names:
            self.remove_entry(self.new / name)
            (self.new / name).symlink_to(self.target)
        other = self.root / 'other'
        self.make_env(other / NEW)
        ledger = self.state_dir / 'projects'
        ledger.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        ledger.write_text(f'{self.proj}\n{other}\n')
        for label, dirs in (('explicit', (self.proj, other)), ('ledger', ())):
            with self.subTest(case=label):
                result = self.run_check('c3c', *dirs)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                proj_part, other_part = result.stdout.split(f'=== {other} ===', 1)
                self.assertIn(f'（{"、".join(str(self.new / name) for name in names)}）', proj_part)
                self.assertIn('→ 結果: FAIL', proj_part)
                self.assert_target_not_shown(result)
                self.assertRegex(other_part, r'→ 結果: (PASS|WARN)')

    def test_linked_conf_dir_is_used_but_its_linked_input_stops(self):
        real = self.root / 'shared-conf'
        self.make_env(real)
        (real / 'packages.txt').write_text('htop\n')
        self.use_no_layout()
        self.new.symlink_to(real)
        self.state = {'image_exists': False}
        self.assert_single_run(self.run_c3c(str(self.proj)))
        self.assertEqual(self.staged_files()['packages.txt'], sha256_text('htop\n'))
        (real / 'requirements.txt').symlink_to(self.target)
        result = self.run_c3c('-b', str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f'（{self.new}/requirements.txt）', result.stderr)

    def test_other_links_in_the_conf_dir_do_not_stop(self):
        (self.new / 'notes.txt').symlink_to(self.target)
        (self.new / 'tools').mkdir()
        (self.new / 'tools' / 'packages.txt').symlink_to(self.target)
        self.state = {'image_exists': False}
        self.assert_single_run(self.run_c3c(str(self.proj)))

    def test_linked_input_stops_before_the_conf_dir_is_read(self):
        # 設定ディレクトリの指紋の計算は、その中へ移って find を走らせる。
        fake, seen = self.root / 'fake-find', self.root / 'find-dirs'
        fake.mkdir()
        (fake / 'find').write_text(f'#!/bin/sh\npwd -P >> "$FIND_DIRS"\nexec {shlex.quote(shutil.which("find"))} "$@"\n')
        (fake / 'find').chmod(0o755)
        path = self.new / 'packages.txt'
        for linked in (False, True):
            with self.subTest(linked=linked):
                self.remove_entry(path)
                path.symlink_to(self.target) if linked else path.write_text('')
                seen.write_text('')
                self.state = {'image_exists': True}
                result = self.run_c3c(str(self.proj), env_extra={'PATH': f'{fake}:{self.env["PATH"]}', 'FIND_DIRS': str(seen)})
                self.assertEqual(result.returncode, int(linked), result.stdout + result.stderr)
                self.assertEqual(str(self.new.resolve()) in seen.read_text().splitlines(), not linked)

    def write_inputs(self):
        """材料へ写す 7 つの入力を、空でない通常のファイルとして置き、名前と中身を返す。"""
        bodies = {name: b'# in the project\n' for name in self.input_names() if name != 'base-image.txt'}
        bodies.update({'node-version.txt': b'22.14.0\n', 'codex-version.txt': b'0.150.0\n', 'allowed-ports.txt': b'443\n'})
        self.assertEqual(len(bodies), 7, bodies)
        for name, body in bodies.items():
            (self.new / name).write_bytes(body)
        return bodies

    def run_with_swap(self, path, target, *, selected=False):
        """検査の後に入力 path を target への symlink に替えて -b で起動し、材料の置き場の中身も返す。

        替えるのは、材料の置き場を作るとき（写し元を選ぶ前）か、selected なら、写す命令が写し元を開く直前。
        """
        fake = self.root / f'fake-{selected}'
        fake.mkdir(exist_ok=True)
        swap = 'ln -sfn "$SWAP_TO" "$SWAP"'
        commands = {'dd': f'case " $* " in *" if=$SWAP "*) {swap} ;; esac', 'cp': f'[ "$1" != "$SWAP" ] || {swap}'} \
            if selected else {'mkdir': f'case "$*" in *.build-context/*) {swap} ;; esac'}
        for command, line in commands.items():
            (fake / command).write_text(f'#!/bin/sh\n{line}\nexec {shlex.quote(shutil.which(command))} "$@"\n')
            (fake / command).chmod(0o755)
        body = path.read_bytes()
        self.state = {'image_exists': False}
        try:
            result = self.run_c3c('-b', str(self.proj), env_extra={
                'PATH': f'{fake}:{self.env["PATH"]}', 'SWAP': str(path), 'SWAP_TO': str(target)})
            self.assertTrue(path.is_symlink(), '差し替えが起きている')
            self.assert_target_not_shown(result)
            return result, self.staged_bytes()
        finally:
            self.remove_entry(path)
            path.write_bytes(body)

    def assert_not_staged(self, result, path):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f'ERROR: {path} をビルドの材料へ写せません', result.stderr)
        self.assertEqual(self.compose_calls(), [], 'ビルドに進まない')

    def test_input_replaced_with_a_link_after_the_check_is_not_copied(self):
        names = self.write_inputs()
        self.state = {'image_exists': False}
        self.assert_single_run(self.run_c3c(str(self.proj)))
        before = self.staged_bytes()
        cases = [(name, 'file', self.target, False) for name in names]
        # 中身の無い先でも、写し元を選んだ後なら止める（同梱の既定値があるものと、無いものを 1 つずつ見る）。
        cases += [(name, kind, target, True) for name in ('node-version.txt', 'allowed-ports.txt')
                  for kind, target in {'file': self.target, **self.empty_targets}.items()]
        for name, kind, target, selected in cases:
            path = self.new / name
            with self.subTest(name=name, target=kind, selected=selected):
                result, staged = self.run_with_swap(path, target, selected=selected)
                self.assert_not_staged(result, path)
                key = f'{self.project_name()}/{name}'
                self.assertNotIn(key, staged, '写せなかった入力の宛先は、前の写しも残らない')
                self.assertLessEqual(staged.keys(), before.keys())
        self.state = {'image_exists': False}
        self.assert_single_run(self.run_c3c(str(self.proj)))

    def test_link_to_no_file_before_the_source_is_selected_is_treated_as_missing(self):
        # 写す中身が無いので止めない（同梱の既定値があるものと、無いものを 1 つずつ見る）。
        self.write_inputs()
        for name, expected in (('node-version.txt', (self.runner / 'node-version.txt').read_bytes()),
                               ('allowed-ports.txt', b'')):
            for kind, target in self.empty_targets.items():
                with self.subTest(name=name, target=kind):
                    result, staged = self.run_with_swap(self.new / name, target)
                    self.assert_single_run(result)
                    self.assertEqual(staged[f'{self.project_name()}/{name}'], expected)

    def test_staged_name_taken_before_copying_stops(self):
        # 古い写しを消した後、写す命令が宛先を作る前に、宛先の名前を別のものにする（写す 2 か所を 1 つずつ見る）。
        # 開かずに止まり、つながった先のファイルも入力も変えない。
        bodies = self.write_inputs()
        forms = {'hard link to the input': 'ln "$FROM" "$TO"', 'link to another file': 'ln -s "$OTHER" "$TO"',
                 'link to nothing': 'ln -s "$OTHER.none" "$TO"', 'directory': 'mkdir "$TO"', 'file': 'echo other > "$TO"'}
        fake = self.root / 'fake-taken'
        fake.mkdir()
        for name in ('packages.txt', 'node-version.txt'):
            staged = self.build_context / self.project_name() / name
            for form, command in forms.items():
                with self.subTest(name=name, form=form):
                    shutil.rmtree(self.build_context, ignore_errors=True)
                    (self.new / name).write_bytes(bodies[name])
                    self.target.write_text(self.BODY)
                    Path(f'{self.target}.none').unlink(missing_ok=True)
                    (fake / 'dd').write_text(f'#!/bin/sh\ncase " $* " in *" if=$FROM "*) {command} ;; esac\n'
                                             f'exec {shlex.quote(shutil.which("dd"))} "$@"\n')
                    (fake / 'dd').chmod(0o755)
                    self.state = {'image_exists': False}
                    self.assert_not_staged(self.run_c3c('-b', str(self.proj), env_extra={
                        'PATH': f'{fake}:{self.env["PATH"]}', 'FROM': str(self.new / name), 'TO': str(staged),
                        'OTHER': str(self.target)}), self.new / name)
                    self.assertTrue(os.path.lexists(staged), '宛先の差し替えが起きている')
                    if form == 'file':
                        self.assertEqual(staged.read_text(), 'other\n')
                    self.assertEqual((self.new / name).read_bytes(), bodies[name])
                    self.assertEqual(self.target.read_text(), self.BODY)
                    self.assertFalse(Path(f'{self.target}.none').exists())
                    if staged.is_dir():
                        self.assertEqual(list(staged.iterdir()), [])

    def test_staged_name_taken_before_the_empty_file_is_made_stops(self):
        # 無い任意の入力の、古い写しを消した直後に、宛先の名前を別のものにする。開かずに止まり、中身も、つながった先も変えない。
        forms = {'file': 'echo other > "$TO"', 'link to another file': 'ln -s "$OTHER" "$TO"',
                 'link to nothing': 'ln -s "$OTHER.none" "$TO"', 'directory': 'mkdir "$TO"'}
        fake, real = self.root / 'fake-taken-empty', shlex.quote(shutil.which('rm'))
        fake.mkdir()
        for name in ('allowed-ports.txt', 'apt-sources.txt'):
            staged = self.build_context / self.project_name() / name
            for form, command in forms.items():
                with self.subTest(name=name, form=form):
                    shutil.rmtree(self.build_context, ignore_errors=True)
                    self.target.write_text(self.BODY)
                    Path(f'{self.target}.none').unlink(missing_ok=True)
                    (fake / 'rm').write_text(f'#!/bin/sh\n{real} "$@" || exit\ncase " $* " in *" $TO "*) {command} ;; esac\n')
                    (fake / 'rm').chmod(0o755)
                    self.state = {'image_exists': False}
                    result = self.run_c3c('-b', str(self.proj), env_extra={
                        'PATH': f'{fake}:{self.env["PATH"]}', 'TO': str(staged), 'OTHER': str(self.target)})
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn(f'ERROR: {staged} に空のファイルを作れません', result.stderr)
                    self.assertEqual(self.compose_calls(), [], 'ビルドに進まない')
                    self.assertTrue(os.path.lexists(staged), '宛先の差し替えが起きている')
                    if form == 'file':
                        self.assertEqual(staged.read_text(), 'other\n')
                    self.assertEqual(self.target.read_text(), self.BODY)
                    self.assertFalse(Path(f'{self.target}.none').exists())
                    if staged.is_dir():
                        self.assertEqual(list(staged.iterdir()), [])

    def test_staged_inputs_are_new_files_with_the_umask_mode(self):
        # 元の許可にも、前の写しの許可と中身にもよらない。
        bodies = self.write_inputs()
        staged = self.build_context / self.project_name()
        (self.root / 'umask').write_text('')
        mode = (self.root / 'umask').stat().st_mode
        source_mode, old_mode = [m for m in (0o600, 0o640, 0o644) if m != mode & 0o777][:2]
        for old in (False, True):
            with self.subTest(old_copies=old):
                for name in bodies:
                    (self.new / name).chmod(source_mode)
                    if old:
                        (staged / name).write_text('old\n' * 100)
                        (staged / name).chmod(old_mode)
                self.state = {'image_exists': False}
                self.assert_single_run(self.run_c3c('-b', str(self.proj)))
                self.assertEqual({name: (staged / name).read_bytes() for name in bodies}, bodies)
                self.assertEqual({(staged / name).stat().st_mode for name in bodies}, {mode})

    def test_removed_optional_input_is_staged_empty_whatever_the_old_copy_mode_is(self):
        (self.root / 'umask').write_text('')
        mode = (self.root / 'umask').stat().st_mode
        staged = self.build_context / self.project_name()
        for name in ('allowed-ports.txt', 'apt-sources.txt'):
            with self.subTest(name=name):
                shutil.rmtree(self.build_context, ignore_errors=True)
                self.write_inputs()
                self.state = {'image_exists': False}
                self.assert_single_run(self.run_c3c('-b', str(self.proj)))
                (self.new / name).unlink()
                (staged / name).chmod(0o444)
                self.state = {'image_exists': False}
                self.assert_single_run(self.run_c3c('-b', str(self.proj)))
                self.assertEqual((staged / name).read_bytes(), b'')
                self.assertEqual((staged / name).stat().st_mode, mode)

    def test_input_that_is_the_staged_file_itself_is_not_emptied(self):
        staged = self.build_context / self.project_name()
        staged.mkdir(parents=True)
        for name, body in self.write_inputs().items():
            with self.subTest(name=name):
                self.remove_entry(staged / name)
                (staged / name).hardlink_to(self.new / name)
                self.state = {'image_exists': False}
                try:
                    self.assert_not_staged(self.run_c3c('-b', str(self.proj)), self.new / name)
                    self.assertEqual((self.new / name).read_bytes(), body)
                    self.assertTrue((staged / name).exists() and (staged / name).samefile(self.new / name), '消す前に止まる')
                finally:
                    self.remove_entry(staged / name)
                    (self.new / name).write_bytes(body)
        with self.subTest(case='.c3c is the staging directory'):
            for item in self.new.iterdir():
                item.replace(staged / item.name)
            self.new.rmdir()
            self.new.symlink_to(staged)
            before = self.staged_bytes()
            self.state = {'image_exists': False}
            result = self.run_c3c('-b', str(self.proj))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(f'ERROR: 設定ディレクトリ（{self.new}）の実体（{staged}）が、c3c のビルドの材料の置き場', result.stderr)
            after = self.staged_bytes()
            self.assertEqual({key: after[key] for key in before}, before)


class AptSourcesInputTests(ConfigCase):
    """外部の APT 取得元の宣言 apt-sources.txt（#273）と、それを使う 2 本の固定スクリプトの配線。"""

    LINE = ('mozilla https://packages.mozilla.org/apt/repo-signing-key.gpg 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 '
            'https://packages.mozilla.org/apt mozilla main\n')

    def launch(self):
        self.state = {'image_exists': False}
        result = self.run_c3c(str(self.proj))
        run = self.assert_single_run(result)
        return result, run, self.staged_files()

    def test_missing_file_is_staged_empty_without_warning(self):
        (self.new / 'apt-sources.txt').unlink(missing_ok=True)
        result, _, staged = self.launch()
        self.assertEqual(staged['apt-sources.txt'], EMPTY_SHA256)
        self.assertNotIn('apt-sources', result.stderr)
        check = self.run_check('c3c', self.proj)
        self.assertNotIn('apt-sources', check.stdout + check.stderr)

    def test_project_file_is_staged_and_hashed(self):
        (self.new / 'apt-sources.txt').write_text(self.LINE)
        _, run, staged = self.launch()
        self.assertEqual(staged['apt-sources.txt'], sha256_text(self.LINE))
        (self.new / 'apt-sources.txt').write_text(self.LINE.replace('mozilla main', 'mozilla main contrib'))
        _, changed_run, _ = self.launch()
        self.assertNotEqual(changed_run['env']['ASSET_HASH'], run['env']['ASSET_HASH'])

    def test_check_diagnoses_content_only_when_present(self):
        (self.new / 'apt-sources.txt').write_text(self.LINE)
        check = self.run_check('c3c', self.proj)
        self.assertIn('[OK]   apt-sources.txt: 内容診断 OK', check.stdout)
        (self.new / 'apt-sources.txt').write_text(self.LINE.replace('https://packages.mozilla.org/apt ', 'http://packages.mozilla.org/apt '))
        check = self.run_check('c3c', self.proj)
        self.assertIn('[WARN] apt-sources.txt に仕様外の行があります', check.stdout)

    def test_fixed_scripts_are_staged_and_hashed(self):
        _, run, staged = self.launch()
        for name in ('install-apt-sources.sh', 'check-boundary-files.sh'):
            with self.subTest(name=name):
                self.assertEqual(staged[name], hashlib.sha256((self.runner / name).read_bytes()).hexdigest())
                original = (self.runner / name).read_bytes()
                (self.runner / name).write_bytes(original + b'# changed\n')
                _, changed_run, _ = self.launch()
                (self.runner / name).write_bytes(original)
                self.assertNotEqual(changed_run['env']['ASSET_HASH'], run['env']['ASSET_HASH'])

    def test_fixed_scripts_cannot_be_overridden_from_the_project(self):
        _, run, staged = self.launch()
        for name in ('install-apt-sources.sh', 'check-boundary-files.sh'):
            (self.new / name).write_text('#!/bin/sh\nexit 99\n')
        _, run2, staged2 = self.launch()
        self.assertEqual(staged2, staged)
        self.assertEqual(run2['env']['ASSET_HASH'], run['env']['ASSET_HASH'])


class GuidanceTests(ConfigCase):
    """エラー・警告の案内先は採用パス（.c3c）を使う。"""

    def test_base_image_guidance_and_missing_fallback_name_the_adopted_directory(self):
        self.use_new_layout()
        (self.new / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nBASE_IMAGE=debian:testing\n')
        (self.new / 'base-image.txt').write_text('ubuntu:latest\n')
        result = self.run_c3c(str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f'{self.proj}/{NEW}/base-image.txt', result.stderr)
        self.assertNotIn(LEGACY, result.stderr)
        result = self.run_check('c3c', self.proj)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f'{NEW}/base-image.txt', result.stdout + result.stderr)
        self.assertIn(f'{NEW}/packages.txt', result.stdout, 'fallback 案内も採用名')
        self.assertNotIn(LEGACY, result.stdout + result.stderr)


class BuildInputDefaultTests(ConfigCase):
    """Node/Codex の既定ビルド入力（c3c 第2b-2段階 Task 4）。

    `node-version.txt`・`codex-version.txt` は project 優先→同梱 default。project の空ファイルは明示 opt-out で、
    missing と同一視して Codex を勝手に導入しない。新旧 directory それぞれで absent/default・
    project pin・project empty の 3 通りを通常起動（staging・hash・採用元の表示）と `--check` で検証する。
    `allowed-ports.txt`・`base-image.txt` の missing 契約は変えない。
    """

    PIN_NODE = '22.14.0'

    def layouts(self):
        """設定ディレクトリ（.c3c）を返す（改名 第 2 段で旧名の配置は ERROR になったので 1 通り）。"""
        yield 'new', self.new

    def launch_claude(self, *extra):
        self.state = {'image_exists': False}
        result = self.run_c3c(*extra, str(self.proj))
        run = self.assert_single_run(result)
        return result, run, self.staged_files()

    def test_rebuild_cachebust_follows_resolved_codex_version(self):
        for value in (None, SUPPORTED, ''):
            with self.subTest(version=value):
                path = self.new / 'codex-version.txt'
                if value is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_text(value + '\n')
                self.launch_claude('-b')
                builds = [call for call in self.calls
                          if call['args'][:1] == ['compose'] and 'build' in call['args']]
                self.assertEqual(len(builds), 1)
                cachebust = builds[0]['env']['CODEX_CACHEBUST']
                if value is None:
                    self.assertRegex(cachebust, r'^\d+$', '既定 latest の再ビルドはキャッシュを破棄する')
                else:
                    self.assertEqual(cachebust, 'pinned', '固定版と opt-out はキャッシュを維持する')

    def test_bundled_defaults_are_the_contract_values(self):
        self.assertEqual((REPO / 'node-version.txt').read_bytes(), (DEFAULT_NODE + '\n').encode())
        self.assertEqual((REPO / 'codex-version.txt').read_bytes(), (DEFAULT_CODEX + '\n').encode())
        # launcher は Codex の対応版の定数を持たない（#150。v22 で起動時審査そのものを外した）。
        self.assertNotIn('CODEX_SUPPORTED_VERSION', (REPO / 'c3c').read_text())

    def test_absent_files_use_bundled_defaults_in_both_layouts(self):
        hashes = {}
        for label, conf in self.layouts():
            with self.subTest(layout=label):
                (conf / 'node-version.txt').unlink(missing_ok=True)
                (conf / 'codex-version.txt').unlink(missing_ok=True)
                result, run, staged = self.launch_claude()
                self.assertEqual(staged['node-version.txt'], sha256_text(DEFAULT_NODE + '\n'))
                self.assertEqual(staged['codex-version.txt'], sha256_text(DEFAULT_CODEX + '\n'))
                self.assertRegex(result.stderr, r'INFO: Node\.js 版: ' + re.escape(DEFAULT_NODE) + r'（採用元: 同梱 default）')
                self.assertRegex(result.stderr, r'INFO: Codex 版: ' + re.escape(DEFAULT_CODEX) + r'（採用元: 同梱 default）')
                self.assertNotIn('opt-out', result.stderr)
                hashes[label] = run['env']['ASSET_HASH']
                for entry in ('c3c', 'legacy'):
                    check = self.run_check(entry, self.proj)
                    self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                    self.assertRegex(check.stdout, r'\[INFO\] Node\.js 版: ' + re.escape(DEFAULT_NODE) + r'（採用元: 同梱 default）')
                    self.assertRegex(check.stdout, r'\[INFO\] Codex 版: ' + re.escape(DEFAULT_CODEX) + r'（採用元: 同梱 default）')
                    self.assertNotIn('npm', check.stdout, 'Node default＋Codex default では npm の WARNING を出さない')

    def test_missing_config_dir_uses_bundled_defaults_without_creating_it(self):
        self.use_no_layout()
        result, _, staged = self.launch_claude()
        self.assertEqual(staged['node-version.txt'], sha256_text(DEFAULT_NODE + '\n'))
        self.assertEqual(staged['codex-version.txt'], sha256_text(DEFAULT_CODEX + '\n'))
        # allowed-ports.txt は missing 契約のまま（空ファイルを都度生成、init-firewall.sh が既定値を適用）。
        self.assertEqual(staged['allowed-ports.txt'], EMPTY_SHA256)
        self.assertFalse(self.new.exists())
        self.assertFalse(self.legacy.exists())
        self.assertIn('採用元: 同梱 default', result.stderr)

    def test_project_pin_overrides_the_default_in_both_layouts(self):
        for label, conf in self.layouts():
            with self.subTest(layout=label):
                (conf / 'node-version.txt').write_text(self.PIN_NODE + '\n')
                (conf / 'codex-version.txt').write_text(SUPPORTED + '\n')
                result, _, staged = self.launch_claude()
                self.assertEqual(staged['node-version.txt'], sha256_text(self.PIN_NODE + '\n'))
                self.assertEqual(staged['codex-version.txt'], sha256_text(SUPPORTED + '\n'))
                self.assertRegex(result.stderr, r'INFO: Node\.js 版: ' + re.escape(self.PIN_NODE) + r'（採用元: project '
                                 + re.escape(str(conf / 'node-version.txt')) + r'）')
                self.assertRegex(result.stderr, r'INFO: Codex 版: ' + re.escape(SUPPORTED) + r'（採用元: project '
                                 + re.escape(str(conf / 'codex-version.txt')) + r'）')
                self.assertNotIn('同梱 default', result.stderr)
                check = self.run_check('c3c', self.proj)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                self.assertRegex(check.stdout, r'\[INFO\] Node\.js 版: ' + re.escape(self.PIN_NODE) + r'（採用元: project ')
                self.assertRegex(check.stdout, r'\[INFO\] Codex 版: ' + re.escape(SUPPORTED) + r'（採用元: project ')
                self.assertNotIn('npm', check.stdout)

    def test_pin_equal_to_default_yields_the_same_hash_as_absent(self):
        (self.new / 'node-version.txt').write_text(DEFAULT_NODE + '\n')
        (self.new / 'codex-version.txt').write_text(DEFAULT_CODEX + '\n')
        _, pinned, pinned_staged = self.launch_claude()
        (self.new / 'node-version.txt').unlink()
        (self.new / 'codex-version.txt').unlink()
        _, absent, absent_staged = self.launch_claude()
        self.assertEqual(pinned_staged, absent_staged)
        self.assertEqual(pinned['env']['ASSET_HASH'], absent['env']['ASSET_HASH'], '内容だけをハッシュする（採用元は含めない）')
        (self.new / 'node-version.txt').write_text('')
        _, empty, empty_staged = self.launch_claude()
        self.assertNotEqual(empty['env']['ASSET_HASH'], absent['env']['ASSET_HASH'], '空 opt-out は default と別の image になる')
        self.assertEqual(empty_staged['node-version.txt'], EMPTY_SHA256)

    def test_empty_project_file_is_an_explicit_opt_out_not_missing(self):
        """空の project 設定を missing と同一視して Codex を勝手に導入しない。"""
        for label, conf in self.layouts():
            with self.subTest(layout=label):
                (conf / 'node-version.txt').write_text('')
                (conf / 'codex-version.txt').write_text('\n')
                result, _, staged = self.launch_claude()
                self.assertEqual(staged['node-version.txt'], EMPTY_SHA256, '空のまま COPY する（default で埋めない）')
                self.assertEqual(staged['codex-version.txt'], sha256_text('\n'), 'project の内容をそのまま使う')
                self.assertRegex(result.stderr, r'INFO: Node\.js 版: なし（' + re.escape(str(conf / 'node-version.txt')) + r' が空 = opt-out')
                self.assertRegex(result.stderr, r'INFO: Codex 版: なし（' + re.escape(str(conf / 'codex-version.txt')) + r' が空 = opt-out')
                self.assertNotIn('同梱 default', result.stderr)
                self.assertNotIn('npm', result.stderr, '両方 opt-out なら npm の WARNING は出ない')
                # --check は opt-out を表示するだけで FAIL にしない。
                check = self.run_check('legacy', self.proj)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                self.assertRegex(check.stdout, r'\[INFO\] Node\.js 版: なし（.* が空 = opt-out')
                self.assertRegex(check.stdout, r'\[INFO\] Codex 版: なし（.* が空 = opt-out')

    def test_node_opt_out_with_codex_enabled_warns_before_build_and_proceeds(self):
        """Node 空＋Codex 有効: base に npm があるかを断定せず WARNING。通常起動は進み、check は WARN 集計。"""
        for label, conf in self.layouts():
            for codex_source in ('default', 'pin'):
                with self.subTest(layout=label, codex=codex_source):
                    (conf / 'node-version.txt').write_text('')
                    if codex_source == 'default':
                        (conf / 'codex-version.txt').unlink(missing_ok=True)
                    else:
                        (conf / 'codex-version.txt').write_text(DEFAULT_CODEX + '\n')
                    result, _, staged = self.launch_claude('-b')
                    self.assertEqual(len(self.compose_calls('build')), 1)
                    self.assertEqual(staged['node-version.txt'], EMPTY_SHA256)
                    self.assertEqual(staged['codex-version.txt'], sha256_text(DEFAULT_CODEX + '\n'))
                    warning = [line for line in result.stderr.splitlines() if line.startswith('WARNING:') and 'npm' in line]
                    self.assertEqual(len(warning), 1, result.stderr)
                    self.assertIn(f'{conf}/node-version.txt', warning[0])
                    self.assertIn('codex-version.txt', warning[0])
                    self.assertNotIn('ERROR', result.stderr)
                    # build 前に出る: ステージング時の fallback WARNING（packages.txt 無し）より前に並ぶ。
                    lines = result.stderr.splitlines()
                    staging_index = next(i for i, line in enumerate(lines) if '同梱の空のフォールバック' in line)
                    self.assertLess(lines.index(warning[0]), staging_index)
                    for entry in ('c3c', 'legacy'):
                        check = self.run_check(entry, self.proj)
                        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                        self.assertRegex(check.stdout, r'\[WARN\] WARNING: .*node-version\.txt が空.*npm')
                        self.assertIn('→ 結果: WARN', check.stdout)
                        self.assertNotIn('→ 結果: FAIL', check.stdout)
                    (conf / 'node-version.txt').unlink()

    def test_node_pinned_with_codex_enabled_does_not_warn(self):
        (self.new / 'node-version.txt').write_text(self.PIN_NODE + '\n')
        (self.new / 'codex-version.txt').unlink()
        result, _, _ = self.launch_claude()
        self.assertNotIn('npm', result.stderr)
        self.assertRegex(result.stderr, r'INFO: Node\.js 版: ' + re.escape(self.PIN_NODE) + r'（採用元: project ')
        self.assertRegex(result.stderr, r'INFO: Codex 版: ' + re.escape(DEFAULT_CODEX) + r'（採用元: 同梱 default）')

    # --- 残った Copilot CLI の設定（v21 で opt-in を廃止） --------------------

    def leftover_copilot_message(self):
        return (f'ERROR: {self.new}/copilot-version.txt があります。c3c v21 で Copilot CLI の opt-in を廃止したので、'
                'Copilot は入りません。このファイルを消してから起動してください（SECRETS_DIR の COPILOT_PAT も'
                '不要になりました。失効は GitHub で行います）。')

    def reset_copilot_path(self):
        path = self.new / 'copilot-version.txt'
        if path.is_symlink():
            path.unlink()
        elif path.is_file():
            path.chmod(0o644)
            path.unlink()
        elif path.is_dir():
            path.rmdir()
        return path

    def unsearchable_conf_dir_message(self):
        return (f'ERROR: {self.new} の中を確かめられません（ディレクトリの探索の権限 x がありません）。c3c v21 で'
                ' Copilot CLI の opt-in を廃止したので、残った copilot-version.txt が無いことを確かめてから起動します。'
                '権限を直してから起動してください。')

    def assert_leftover_copilot_stops(self, check_rebuild=False, message=None):
        message = message or self.leftover_copilot_message()
        self.state = {'image_exists': False}
        result = self.run_c3c(str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(message, result.stderr.splitlines())
        self.assert_no_containers()
        self.assertEqual(self.compose_calls('build'), [])
        if check_rebuild:
            self.state = {'image_exists': False}
            rebuild = self.run_c3c('-b', str(self.proj))
            self.assertEqual(rebuild.returncode, 1, rebuild.stdout + rebuild.stderr)
            self.assertIn(message, rebuild.stderr.splitlines())
            self.assertEqual(self.compose_calls('build'), [])
        check = self.run_check('c3c', self.proj)
        self.assertEqual(check.returncode, 1, check.stdout + check.stderr)
        lines = check.stdout.splitlines()
        self.assertIn(message, lines, '--check は診断を stdout にまとめる')
        self.assertIn('→ 結果: FAIL', check.stdout)
        return lines, lines.index(message)

    COPILOT_BUILD_FILES = ('copilot-bwrap-shim.sh', 'copilot-launcher.sh', 'copilot-settings.json', 'copilot-version.txt')

    def test_no_copilot_build_inputs(self):
        self.reset_copilot_path()
        result, run, staged = self.launch_claude('-b')
        builds = [c for c in self.calls if c['args'][:1] == ['compose'] and 'build' in c['args']]
        self.assertEqual(len(builds), 1)
        self.assertIsNone(builds[0]['env']['COPILOT_CACHEBUST'], 'Copilot のキャッシュの破棄の値を渡さない')
        for name in self.COPILOT_BUILD_FILES:
            self.assertNotIn(name, staged)

    def test_stale_copilot_files_removed_from_build_context(self):
        # v20 以前の c3c でビルドしたプロジェクトのビルドの文脈には、Copilot のファイルが残っている。
        self.reset_copilot_path()
        target = self.build_context / self.project_name()
        target.mkdir(parents=True, exist_ok=True)
        for name in self.COPILOT_BUILD_FILES:
            (target / name).write_text('stale\n')
        self.launch_claude('-b')
        for name in self.COPILOT_BUILD_FILES:
            self.assertFalse((target / name).exists(), name)

    def test_leftover_copilot_version_fails(self):
        for value in ('1.0.103', 'latest', 'x'):
            with self.subTest(value=value):
                self.reset_copilot_path().write_text(value + '\n')
                lines, at = self.assert_leftover_copilot_stops(check_rebuild=True)
                self.assertTrue(any('packages.txt:' in line for line in lines[at + 1:]),
                                '止めた後もそのプロジェクトの後段の診断が続く')

    def test_leftover_copilot_version_non_regular_fails(self):
        empty = self.proj / 'empty-target'
        empty.write_text('')

        def directory(path):
            path.mkdir()

        def link_to_empty(path):
            path.symlink_to(empty)

        def broken_link(path):
            path.symlink_to(self.proj / 'missing-target')

        def nul_only(path):
            path.write_bytes(b'\0')

        def blank_and_nul(path):
            path.write_bytes(b' \0\n')

        def unreadable(path):
            if os.geteuid() == 0:
                self.skipTest('root は chmod 0 のファイルも読める')
            path.write_text('')
            path.chmod(0)

        for make in (directory, link_to_empty, broken_link, nul_only, blank_and_nul, unreadable):
            with self.subTest(kind=make.__name__):
                make(self.reset_copilot_path())
                try:
                    self.assert_leftover_copilot_stops()
                finally:
                    self.reset_copilot_path()

    def test_unsearchable_conf_dir_fails_leftover_check(self):
        # .c3c を探索できないと、中のファイルは -e でも -L でも「無い」に見える。黙って通さない。
        if os.geteuid() == 0:
            self.skipTest('root は探索の権限の無いディレクトリも探索できる')
        self.reset_copilot_path().write_text('1.0.103\n')
        self.new.chmod(0o600)
        try:
            self.assert_leftover_copilot_stops(message=self.unsearchable_conf_dir_message())
        finally:
            self.new.chmod(0o755)
            self.reset_copilot_path()

    def test_leftover_copilot_version_blank_is_allowed(self):
        for content in ('', ' \n\t\n'):
            with self.subTest(content=content):
                self.reset_copilot_path().write_text(content)
                result, run, staged = self.launch_claude()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse([line for line in result.stderr.splitlines()
                                  if line.startswith('ERROR:') and 'copilot-version.txt' in line], result.stderr)
                check = self.run_check('c3c', self.proj)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_no_copilot_version_is_allowed(self):
        self.reset_copilot_path()
        result, _, _ = self.launch_claude()
        self.assertNotIn('Copilot', result.stderr)
        check = self.run_check('c3c', self.proj)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertNotIn('Copilot', check.stdout + check.stderr)


class RemovedHostPluginsTests(ConfigCase):
    """v22 で外した CODEX_HOST_PLUGINS（ホストの Codex plugin の共有）が残っていれば止める（空と 0 は止めない）。"""

    REMOVED = 'ERROR: c3c v22 で CODEX_HOST_PLUGINS（ホストの Codex plugin の共有）を外しました'
    NO_HOST_PLUGINS = 'ホストの plugin は読めなくなります'
    IGNORED_KEY = 'キー CODEX_HOST_PLUGINS は c3c が解釈しないため無視します'

    def write_env(self, extra):
        (self.new / 'env').write_text(f'CODEX_DIR={self.codex_dir}\n' + extra)

    def removed_lines(self, text):
        return [line for line in text.splitlines() if self.REMOVED in line]

    def assert_stops(self, result, label=''):
        self.assertEqual(result.returncode, 1, label + ': ' + result.stdout + result.stderr)
        self.assert_no_containers()
        self.assertIn(self.REMOVED, result.stderr, label)
        self.assertIn(self.NO_HOST_PLUGINS, result.stderr, label)

    def test_env_line_stops_launch_and_build(self):
        self.write_env('CODEX_HOST_PLUGINS=1\n')
        for args in ((str(self.proj),), ('-b', str(self.proj))):
            with self.subTest(args=args):
                self.assert_stops(self.run_c3c(*args), ' '.join(args))

    def test_shell_env_stops_launch(self):
        self.assert_stops(self.run_c3c(str(self.proj), env_extra={'CODEX_HOST_PLUGINS': '1'}))

    def test_check_reports_error_and_continues(self):
        self.write_env('CODEX_HOST_PLUGINS=1\n')
        result = self.run_check('c3c', self.proj)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = result.stdout.splitlines()
        found = self.removed_lines(result.stdout)
        self.assertEqual(len(found), 1, result.stdout)
        self.assertIn(self.NO_HOST_PLUGINS, result.stdout)
        at = lines.index(found[0])
        self.assertTrue(any('IPv6 設定' in line for line in lines[at + 1:]), '後続の診断が続く: ' + result.stdout)
        self.assert_no_containers()

    def test_check_reports_shell_env_once_even_without_targets(self):
        other = self.root / 'other'
        other.mkdir()
        env = {'CODEX_HOST_PLUGINS': '1'}
        for label, args in (('empty ledger', ()), ('two targets', (str(self.proj), str(other)))):
            with self.subTest(case=label):
                result = self.run_c3c('--check', *args, env_extra=env)
                self.assertEqual(result.returncode, 1, label + ': ' + result.stdout + result.stderr)
                self.assertEqual(len(self.removed_lines(result.stdout + result.stderr)), 1, result.stdout + result.stderr)
                if not args:
                    self.assertIn('検査対象: 0 プロジェクト', result.stdout)
                self.assert_no_containers()

    def test_empty_and_zero_do_not_stop(self):
        for value in ('', '0'):
            with self.subTest(where='.c3c/env', value=value):
                self.write_env(f'CODEX_HOST_PLUGINS={value}\n')
                result = self.run_c3c(str(self.proj))
                self.assert_single_run(result)
                self.assertIn(self.IGNORED_KEY, result.stderr)
                self.assertNotIn(self.REMOVED, result.stderr)
        self.write_env('')
        for value in ('', '0'):
            with self.subTest(where='shell', value=value):
                result = self.run_c3c(str(self.proj), env_extra={'CODEX_HOST_PLUGINS': value})
                self.assert_single_run(result)
                self.assertNotIn(self.REMOVED, result.stderr)

    def test_other_values_and_duplicate_lines_stop(self):
        for extra in ('CODEX_HOST_PLUGINS=true\n', 'CODEX_HOST_PLUGINS="0"\n',
                      'CODEX_HOST_PLUGINS=0\nCODEX_HOST_PLUGINS=1\n', 'CODEX_HOST_PLUGINS=1\nCODEX_HOST_PLUGINS=0\n'):
            with self.subTest(env=extra):
                self.write_env(extra)
                self.assert_stops(self.run_c3c(str(self.proj)), extra)

    def test_clean_is_not_blocked(self):
        self.write_env('CODEX_HOST_PLUGINS=1\n')
        result = self.run_c3c('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_plugins_override_is_never_passed(self):
        result = self.run_c3c(str(self.proj))
        run = self.assert_single_run(result)
        self.assertFalse(any(a.endswith('compose.codex-plugins.yml') for a in run['args']), run['args'])

if __name__ == '__main__':
    unittest.main()
