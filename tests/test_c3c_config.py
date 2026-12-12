#!/usr/bin/env python3
"""設定ディレクトリの新旧選択（c3c 第2b-1段階 Task 3）の launcher 経路の回帰試験。

tests/test_c3c_launch.py の隔離 HOME・fixture project・fake podman/compose をそのまま使い、本物の `c3c` を直接と
旧名 `claude-container` の外部 symlink 経由で起動する（旧入口は削除済みで、どちらも同じ parser）。
実 Podman・実ユーザー設定・認証には触れない。

契約は計画の第5節「2b-1: 設定名だけの移行」の配置表:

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
    """計画第5節の配置表。通常起動（c3c 直接と旧名 symlink 経由）と --check の双方で同じ結果になる。"""

    def test_no_config_dir_uses_c3c_as_reference_without_creating_it(self):
        self.use_no_layout()
        self.state['image_exists'] = False
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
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
        self.approve_codex()
        for label, runner, args in (('c3c', self.run_c3c, ['codex', str(self.proj)]),
                                    ('legacy', self.run_legacy, ['--agent', 'codex', str(self.proj)])):
            with self.subTest(entry=label):
                result = runner(*args)
                run = self.assert_single_run(result, 'codex')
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
        for entry, runner, args in (('c3c', self.run_c3c, ['claude', str(self.proj)]),
                                    ('legacy', self.run_legacy, ['claude', str(self.proj)])):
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
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(LEGACY, result.stderr)

    def test_both_directories_are_rejected_before_env_is_read_even_with_identical_content(self):
        self.make_env(self.new, f'{ENV_PROBE}=x\n')
        self.legacy.mkdir()
        (self.legacy / 'env').write_text((self.new / 'env').read_text())
        before = self.snapshot(self.proj)
        for label, runner, args in (('c3c', self.run_c3c, ['claude', str(self.proj)]),
                                    ('c3c codex', self.run_c3c, ['codex', str(self.proj)]),
                                    ('legacy-name', self.run_legacy, ['claude', str(self.proj)]),
                                    ('legacy-name -b', self.run_legacy, ['claude', '-b', str(self.proj)])):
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
                result = self.run_c3c('claude', str(self.proj))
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
        self.approve_codex()
        with self.subTest(name=NEW):
            self.use_no_layout()
            self.new.symlink_to(real)
            run = self.assert_single_run(self.run_c3c('codex', str(self.proj)), 'codex')
            self.assertEqual(run['env']['CODEX_DIR'], str(self.codex_dir))
            result = self.run_check('legacy', self.proj)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn('旧名', result.stdout)
            self.new.unlink()
        with self.subTest(name=LEGACY):
            # 旧名は directory への symlink でも ERROR（改名 第 2 段）。リンクは動かさない。
            self.legacy.symlink_to(Path('..') / 'conf-real')
            result = self.run_c3c('codex', str(self.proj))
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
                self.state = {'image_exists': False, 'preflight': {}}
                for entry, runner, args in (('c3c', self.run_c3c, ['claude', str(self.proj)]),
                                            ('legacy', self.run_legacy, ['claude', '-b', str(self.proj)])):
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
        # まず正常に起動してイメージ・build-context・台帳・承認記録を作る。
        self.approve_codex()
        self.state['image_exists'] = False
        self.assert_single_run(self.run_c3c('claude', str(self.proj)), 'claude')
        name = self.project_name()
        self.assertIsNotNone(self.staged_files())
        self.assertIn(str(self.proj), (self.state_dir / 'projects').read_text())
        record = self.store / 'codex' / name
        self.assertTrue(record.is_dir())
        for label, arrange in (('double placement', lambda: (self.make_env(self.new), self.legacy.mkdir(exist_ok=True))),
                               ('.c3c is a file', lambda: self.new.write_text('x'))):
            with self.subTest(case=label):
                self.remove_entry(self.new)
                arrange()
                # 清掃対象を再度用意する（前の subTest が消しているため）。
                (self.build_context / name).mkdir(parents=True, exist_ok=True)
                (self.build_context / name / 'packages.txt').write_text('')
                record.mkdir(parents=True, exist_ok=True)
                (record / 'project-config.json').write_text('{}')
                (self.state_dir / 'projects').write_text(f'{self.proj}\n{self.root}/keep\n')
                self.state['image_exists'] = True
                # 設定が不正でも通常起動は止まる…
                result = self.run_c3c('claude', str(self.proj))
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
                    record.mkdir(parents=True, exist_ok=True)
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
        self.approve_codex()
        result = self.run_c3c('codex', str(self.proj))
        run = self.assert_single_run(result, 'codex')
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
        self.state = {'image_exists': False, 'label': '2', 'preflight': {}}
        result = self.run_c3c(*args)
        run = self.assert_single_run(result, 'claude')
        self.assertEqual(run['env']['CODEX_DIR'], str(self.codex_dir), '採用した配置の env を読んでいる')
        return run, self.staged_files()

    def test_inputs_are_staged_and_env_file_is_not_interpolated(self):
        self.fill_inputs(self.new)
        (self.proj / '.env').write_text('CODEX_DIR=/evil\nC3C_NO_FIREWALL=1\n')
        run, staged = self.run_and_capture('claude', str(self.proj))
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
        changed_run, changed_staged = self.run_and_capture('claude', str(self.proj))
        self.assertNotEqual(changed_run['env']['ASSET_HASH'], run['env']['ASSET_HASH'])
        self.assertNotEqual(changed_staged['packages.txt'], staged['packages.txt'])

    def test_fixed_boundary_assets_cannot_be_overridden_from_the_new_layout(self):
        self.use_new_layout()
        baseline_run, baseline_staged = self.run_and_capture('claude', str(self.proj))
        for name in ('entrypoint.sh', 'init-firewall.sh', 'git-askpass.sh', 'validate-build-input.sh',
                     'Dockerfile.claude', 'codex-mcp-audit.py', 'claude-project-audit.py', 'codex-launcher.sh', 'install-apt-sources.sh', 'check-boundary-files.sh', 'ipv6-firewall.py', 'firewall-refresh.py',
                     'compose.ipv6.yml', 'compose.codex-preflight.yml', 'compose.image-pin.yml', 'compose.home-mount.yml', 'compose.home-mount-ro.yml'):
            (self.new / name).write_text('#!/bin/sh\nexit 99\n')
        run, staged = self.run_and_capture('claude', str(self.proj))
        self.assertEqual(staged, baseline_staged, 'project 側の同名ファイルはステージされない')
        self.assertEqual(run['env']['ASSET_HASH'], baseline_run['env']['ASSET_HASH'])
        for name in ('entrypoint.sh', 'validate-build-input.sh'):
            self.assertEqual(staged[name], hashlib.sha256((self.runner / name).read_bytes()).hexdigest())


class AptSourcesInputTests(ConfigCase):
    """外部の APT 取得元の宣言 apt-sources.txt（#273）と、それを使う 2 本の固定スクリプトの配線。"""

    LINE = ('mozilla https://packages.mozilla.org/apt/repo-signing-key.gpg 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 '
            'https://packages.mozilla.org/apt mozilla main\n')

    def launch(self):
        self.state = {'image_exists': False, 'label': '2', 'preflight': {}}
        result = self.run_c3c('claude', str(self.proj))
        run = self.assert_single_run(result, 'claude')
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

    def test_codex_guard_names_the_adopted_env_path(self):
        (self.new / 'env').write_text('')
        result = self.run_c3c('codex', str(self.proj))
        self.assertEqual(result.returncode, 1)
        self.assertIn(f'{self.proj}/{NEW}/env', result.stderr)
        self.assertNotIn(LEGACY, result.stderr)
        # 空ファイルは明示 opt-out（欠落は同梱 default に倒れるので、案内先の検証は空ファイルで行う）。
        (self.new / 'codex-version.txt').write_text('')
        (self.new / 'env').write_text(f'CODEX_DIR={self.codex_dir}\n')
        result = self.run_c3c('codex', str(self.proj))
        self.assertEqual(result.returncode, 1)
        self.assertIn(f'{self.proj}/{NEW}/codex-version.txt', result.stderr)

    def test_base_image_guidance_and_missing_fallback_name_the_adopted_directory(self):
        self.use_new_layout()
        (self.new / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nBASE_IMAGE=debian:testing\n')
        (self.new / 'base-image.txt').write_text('ubuntu:latest\n')
        result = self.run_c3c('claude', str(self.proj))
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
    missing と同一視して Codex を勝手に導入しない（計画 §8-5）。新旧 directory それぞれで absent/default・
    project pin・project empty の 3 通りを通常起動（staging・hash・採用元の表示）と `--check` で検証する。
    `allowed-ports.txt`・`base-image.txt` の missing 契約は変えない。
    """

    PIN_NODE = '22.14.0'

    def layouts(self):
        """設定ディレクトリ（.c3c）を返す（改名 第 2 段で旧名の配置は ERROR になったので 1 通り）。"""
        yield 'new', self.new

    def launch_claude(self, *extra):
        self.state = {'image_exists': False, 'label': '2', 'preflight': {}}
        result = self.run_c3c('claude', *extra, str(self.proj))
        run = self.assert_single_run(result, 'claude')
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
        # #150 から起動時審査は Codex の版に依存しない（launcher・helper に対応版の定数を持たない）。
        self.assertNotIn('CODEX_SUPPORTED_VERSION', (REPO / 'c3c').read_text())
        self.assertNotIn('SUPPORTED_VERSION', (REPO / 'codex-mcp-audit.py').read_text())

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
        """計画 §8-5: 空の project 設定を missing と同一視して Codex を勝手に導入しない。"""
        self.approve_codex()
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
                # Codex を起動しようとすると opt-out を理由に止まり、container を起動しない。
                for entry, runner, args in (('c3c', self.run_c3c, ['codex', str(self.proj)]),
                                            ('legacy', self.run_legacy, ['--agent', 'codex', str(self.proj)])):
                    self.state = {'image_exists': True, 'label': '2', 'preflight': {}}
                    result = runner(*args)
                    self.assertEqual(result.returncode, 1, f'{entry}: ' + result.stdout + result.stderr)
                    self.assertIn(f'{conf}/codex-version.txt', result.stderr)
                    self.assertIn('opt-out', result.stderr)
                    self.assertIn('latest', result.stderr, '使うなら固定版か latest を案内する')
                    self.assert_no_containers()
                check = self.run_c3c('codex', '--check', str(self.proj))
                self.assertEqual(check.returncode, 1, check.stdout + check.stderr)
                self.assertIn('→ 結果: FAIL', check.stdout)
                self.assertIn('opt-out', check.stdout)
                # Claude の check は opt-out を表示するだけで FAIL にしない。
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
        self.state = {'image_exists': False, 'label': '2', 'preflight': {}}
        result = self.run_c3c('claude', str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(message, result.stderr.splitlines())
        self.assert_no_containers()
        self.assertEqual(self.compose_calls('build'), [])
        if check_rebuild:
            self.state = {'image_exists': False, 'label': '2', 'preflight': {}}
            rebuild = self.run_c3c('claude', '-b', str(self.proj))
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
                self.assert_single_run(result, 'claude')
                self.assertIn(self.IGNORED_KEY, result.stderr)
                self.assertNotIn(self.REMOVED, result.stderr)
        self.write_env('')
        for value in ('', '0'):
            with self.subTest(where='shell', value=value):
                result = self.run_c3c(str(self.proj), env_extra={'CODEX_HOST_PLUGINS': value})
                self.assert_single_run(result, 'claude')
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
        run = self.assert_single_run(result, 'claude')
        self.assertFalse(any(a.endswith('compose.codex-plugins.yml') for a in run['args']), run['args'])

if __name__ == '__main__':
    unittest.main()
