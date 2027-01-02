#!/usr/bin/env python3
"""docs/development-invariants.md の重なりの表・途中の段の表と、c3c・compose を照らす（#369）。

c3c から関数を取り出し、2 つのパスを比べる home_mount_overlap() だけを「比べた組を記録し、指定した組のときだけ重なると答える」
形に差し替えて、--check と同じ順に検査を呼ぶ。どの場所も重ならない配置なので、記録がそのまま「比べている組」になる。
途中の段の表は、guard_path_mids() が受け取った場所と、そのときの書ける場所の一覧を記録して照らし、マスごとの結果は、段を実際に
置いた配置で、比べ方を差し替えずに走らせて見る。
"""

from collections import Counter, namedtuple
from concurrent.futures import ThreadPoolExecutor
import copy
import functools
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest
from unittest import mock

from test_c3c_launch import compose_binds, compose_lines

REPO = Path(__file__).resolve().parent.parent
RO_DIRS = ('hooks', 'skills', 'plugins', 'commands', 'agents', 'workflows', 'rules', 'output-styles', 'dev-mods', '.git')
RO_FILES = ('settings.json', 'CLAUDE.md', 'statusline.sh')
CODEX_FILES = ('auth.json', 'config.toml')
VERDICTS = {'止める': {'ERROR'}, '警告': {'WARNING'}, '警告と止める': {'WARNING', 'ERROR'}, '-': set()}
# CLAUDE_CONFIG_DIR を設定した起動だけにある行と、CODEX_HOME を設定した起動だけにある行。
CONFIG_DIR_ROWS = {'original-claude', 'original-items', 'original-claude-json'}
CODEX_HOME_ROWS = {'codex-home', 'codex-home-items', 'codex-home-plugins'}
# 値を指定できる設定の場所。bare の配置では、どれも設定しない。
OPTIONAL_PLACES = {'extra-mount', 'shared-mount', 'codex-dir', 'agents-dir', 'secrets-dir', 'gitconfig-file', 'home-mount', 'home-mount-ro'}
# HOME の 2 キーのマウント先（コンテナの中のパス）どうしの比較。ホストの場所の組ではないので、表でなくこの一覧と照らす。
TARGET_PAIRS = {frozenset(pair) for pair in (
    ('home-mount-target', 'home-mount-ro-target'),
    ('home-mount-target', 'shared-alias-home'), ('home-mount-target', 'shared-alias-host'),
    ('home-mount-ro-target', 'shared-alias-home'), ('home-mount-ro-target', 'shared-alias-host'))}

BASE = '${CLAUDE_CONFIG_DIR:-~}'
# compose*.yml の bind の全部: (ファイル, source の式, 宛先の式, 読み取り専用か, 表の ID, 表に載せない理由)。最後の 2 つは
# どちらか片方だけを書く。bind を足したら、ここと、書けるか守る場所なら表に足す。
BINDS = [
    ('compose.yml', f'{BASE}/.claude.json', '/home/node/.claude.json', False, 'base-claude-json', None),
    ('compose.yml', f'{BASE}/.claude', '/home/node/.claude', False, 'base-claude', None),
    ('compose.yml', f'{BASE}/.claude.json', '/home/node/.claude/.claude.json', False, 'base-claude-json', None),
    *(('compose.yml', f'{BASE}/.claude/{name}', f'/home/node/.claude/{name}', True, 'base-items', None)
      for name in RO_DIRS + RO_FILES),
    ('compose.yml', '${CONTEXT}', '/workspace', False, 'work', None),
    ('compose.yml', '${EXTRA_MOUNT:-/dev/null}', '/data', False, 'extra-mount', None),
    ('compose.yml', '${SHARED_MOUNT:-/dev/null}', '/shared', False, 'shared-mount', None),
    ('compose.yml', '${SECRETS_DIR:-/dev/null}', '/home/node/.config/c3c/secrets', True, 'secrets-dir', None),
    ('compose.yml', '${C3C_GITCONFIG_SOURCE:-/dev/null}', '/home/node/.gitconfig', True, 'gitconfig-file', None),
    ('compose.yml', '${CODEX_DIR:-/dev/null}', '/home/node/.codex', False, 'codex-dir', None),
    ('compose.yml', '${MCP_APPROVAL_FILE:-/dev/null}', '/etc/c3c/mcp-approved-hash', True, 'state-dir', None),
    ('compose.yml', '${CLAUDE_PROJECT_APPROVAL_FILE:-/dev/null}', '/etc/c3c/claude-project-approved.json', True, 'state-dir', None),
    ('compose.yml', '${C3C_LAUNCH_IDENTITY_FILE:-/dev/null}', '/etc/c3c/launch-identity.json', True, 'state-dir', None),
    ('compose.yml', '/etc/localtime', '/etc/localtime', True, None, 'ホストの管理者が決めた配置を信頼する'),
    ('compose.agents.yml', '${AGENTS_DIR:?launcher が export する}', '/home/node/.agents', True, 'agents-dir', None),
    ('compose.home-mount.yml', '${C3C_HOME_MOUNT_SOURCE:?launcher が export する}',
     '${C3C_HOME_MOUNT_TARGET:?launcher が export する}', False, 'home-mount', None),
    ('compose.home-mount-ro.yml', '${C3C_HOME_MOUNT_RO_SOURCE:?launcher が export する}',
     '${C3C_HOME_MOUNT_RO_TARGET:?launcher が export する}', True, 'home-mount-ro', None),
    ('compose.plugins-alias.yml', f'{BASE}/.claude/plugins', '${CLAUDE_PLUGINS_HOST_PATH:?launcher が export する}', True,
     None, '基点の plugins と同じ実体の、読むだけの別名'),
    ('compose.shared-home.yml', '${SHARED_MOUNT:?launcher が export する}', '${CLAUDE_SHARED_HOME_PATH:?launcher が export する}',
     True, None, 'SHARED_MOUNT と同じ実体の、読むだけの別名'),
    ('compose.shared-host.yml', '${SHARED_MOUNT:?launcher が export する}', '${CLAUDE_SHARED_HOST_PATH:?launcher が export する}',
     True, None, 'SHARED_MOUNT と同じ実体の、読むだけの別名'),
]

# 上の source の変数と、表の ID。
SOURCE_IDS = {
    'CONTEXT': 'work', 'EXTRA_MOUNT': 'extra-mount', 'SHARED_MOUNT': 'shared-mount', 'CODEX_DIR': 'codex-dir',
    'SECRETS_DIR': 'secrets-dir', 'C3C_GITCONFIG_SOURCE': 'gitconfig-file', 'AGENTS_DIR': 'agents-dir',
    'C3C_HOME_MOUNT_SOURCE': 'home-mount', 'C3C_HOME_MOUNT_RO_SOURCE': 'home-mount-ro', 'MCP_APPROVAL_FILE': 'state-dir',
    'CLAUDE_PROJECT_APPROVAL_FILE': 'state-dir', 'C3C_LAUNCH_IDENTITY_FILE': 'state-dir'}


def source_id(source, table):
    """bind の source の式が指す、表の ID。基点の項目は、表の項目の名前に在るものだけ。変数が無いときの値は /dev/null か、
    エラー（:?）だけ（ほかの値は、表に無い場所をつなぐ）。分からなければ None。"""
    if source.startswith(f'{BASE}/'):
        name = source.removeprefix(f'{BASE}/')
        fixed = {'.claude': 'base-claude', '.claude.json': 'base-claude-json'}
        return fixed.get(name) or ('base-items' if name in [f'.claude/{item}' for item in table.items['base-items']] else None)
    match = re.fullmatch(r'\$\{(\w+)(?::-/dev/null|:\?[^}]*)?\}', source)
    return SOURCE_IDS.get(match.group(1)) if match else None


GUARDS = ('guard_gitconfig_file', 'guard_secrets_dir', 'guard_codex_dir', 'guard_extra_mount', 'guard_shared_mount',
          'guard_shared_home_alias', 'guard_agents_dir', 'guard_home_mounts', 'guard_claude_json',
          'guard_codex_dir_overlaps', 'guard_mount_source_mids', 'prepare_claude_config_ro')
# check_one_project() が呼ぶ、場所どうしを比べない検査。検査を足したら、上か、理由を付けてここに足す。
OTHER_GUARDS = {
    'guard_env_gh_token': '.c3c/env のトークンの検査', 'guard_legacy_vars': '旧名の変数の検査', 'guard_legacy_env_keys': '旧名のキーの検査',
    'guard_removed_codex_host_plugins': '廃止した設定の検査', 'guard_build_input_defaults': 'ビルドの入力の検査',
    'guard_env_boundary_keys': '.c3c/env のキーの検査', 'guard_base_image': 'ベースイメージの名前の検査', 'guard_ipv6': 'C3C_IPV6 の値の検査',
    'prepare_claude_json_mountpoint': '基点の .claude の中の .claude.json の型の検査',
    'guard_plugins_alias': '読むだけの別名のマウント先を決めるだけ', 'guard_asset_drift': 'イメージの中身の古さの検査',
    'guard_claude_project_image_support': 'イメージの対応の検査',
    'guard_approval_records': '承認の記録の種類の検査（場所を比べない）',
    'guard_project_name': 'プロジェクト名に改行が残らないかの検査（場所を比べない）',
    'guard_build_context_overlap': 'ビルドの材料の置き場の中を指していないかの検査（片方向。test_every_bind_is_kept_out_of_the_build_context が見る）',
    'guard_build_context_dir': 'ビルドの材料の置き場の種類の検査（場所を比べない）'}

# ビルドの材料の置き場の中を指していないかを、guard_build_context_overlap() が見る場所: 表の ID → 文に出る名前。
PLACE_LABELS = {'work': '作業ディレクトリ', 'extra-mount': 'EXTRA_MOUNT', 'shared-mount': 'SHARED_MOUNT', 'secrets-dir': 'SECRETS_DIR',
                'gitconfig-file': 'GITCONFIG_FILE', 'agents-dir': 'AGENTS_DIR', 'home-mount-ro': 'HOME_MOUNT_RO',
                'base-claude': '基点の .claude', 'base-claude-json': '基点の .claude.json'}
# つながないが、ホストで読むので見る場所。
PLACE_HOST_LABELS = {'設定ディレクトリ', '設定ファイル'}
# つなぐが、そこでは見ない場所と、その理由。
PLACE_UNCHECKED = {
    'base-items': '親の基点の .claude を見る。symlink は型の検査が止める',
    'codex-dir': 'checkout との重なりとして、重なりの表の検査が止める', 'home-mount': 'checkout との重なりとして、重なりの表の検査が止める',
    'state-dir': 'guard_own_places_apart() が、もっと前に止める'}

# 途中の段を見つけた行の、文に出る名前。行の ID → (途中の段の検査の名前の並び, CODEX_DIR と HOME の 2 キーの重なりの検査の名前,
# その検査での扱い)。重なりの検査が見ない行は None。
SECRET, GUARDED = '秘密か認証の置き場', 'c3c の守っている領域'
STEP_LABELS = {
    'work': (['作業ディレクトリ'], None, None), 'extra-mount': (['EXTRA_MOUNT'], None, None),
    'shared-mount': (['SHARED_MOUNT'], None, None),
    'codex-dir': (['CODEX_DIR'], 'CODEX_DIR', SECRET), 'home-mount': (['HOME_MOUNT'], None, None),
    'home-mount-ro': (['HOME_MOUNT_RO'], 'HOME_MOUNT_RO', GUARDED),
    'base-claude': (['基点の .claude'], 'CLAUDE_CONFIG_DIR', SECRET),
    'base-claude-json': (['基点の .claude.json'], 'CLAUDE_CONFIG_DIR', SECRET),
    'secrets-dir': (['SECRETS_DIR'], 'SECRETS_DIR', SECRET), 'agents-dir': (['AGENTS_DIR'], 'AGENTS_DIR', GUARDED),
    'gitconfig-file': (['GITCONFIG_FILE'], 'GITCONFIG_FILE', GUARDED),
    'state-dir': (['c3c の state directory'], 'c3c の state directory', GUARDED),
    'checkout': (['c3c の起動用の symlink'], None, None),
    'original-claude': (['元の ~/.claude'], '元の ~/.claude', SECRET),
    'original-items': (['元の ~/.claude'], '元の ~/.claude の 13 項目', GUARDED),
    'original-claude-json': (['元の ~/.claude.json'], '元の ~/.claude.json', SECRET),
    **{f'{place}{part}': (['ホストの Codex の設定'], label, GUARDED if part == '-plugins' else SECRET)
       for place, label in (('dot-codex', 'HOME の .codex'), ('codex-home', 'シェル環境の CODEX_HOME'))
       for part in ('', '-items', '-plugins')}}
AREA_NAMES = {'work': '作業ディレクトリ', 'extra-mount': 'EXTRA_MOUNT', 'shared-mount': 'SHARED_MOUNT', 'base-claude': '基点の .claude',
              'codex-dir': 'CODEX_DIR', 'home-mount': 'HOME_MOUNT', 'home-mount-ro': 'HOME_MOUNT_RO'}

Table = namedtuple('Table', 'cells items cols')          # {(行, 列): 判定}, {行: 項目の名前}, 列の並び
Compared = namedtuple('Compared', 'function first second')  # 比べた関数と、直す前の 2 つのパス
Result = namedtuple('Result', 'pairs targets kinds compared sources lines steps areas')

# 途中の段の表の判定。- は理由ごとに結果が違うので、分けて読む。
STEP_VERDICTS = ('止める', '警告', '-（b）', '-（e）', '-（h）')
# 重なりの表に無く、途中の段の表にだけある行。
STEP_ONLY_ROWS = {'work', 'extra-mount', 'shared-mount', 'codex-dir'}


def read_texts():
    return ((REPO / 'c3c').read_text(), (REPO / 'docs' / 'development-invariants.md').read_text(),
            {path.name: path.read_text() for path in sorted(REPO.glob('compose*.yml'))})


# --- 表 -------------------------------------------------------------------

def parse_table(document, mark='overlap-table'):
    """<!-- mark --> の直後の表を読む。読めない所は AssertionError。step-table（途中の段の表）では、- の理由も判定に残す。"""
    parts = document.split(f'<!-- {mark} -->\n')
    assert len(parts) == 2, f'表の印（<!-- {mark} -->）が、ちょうど 1 つではありません'
    rows = []
    for line in parts[1].splitlines():
        if not line.strip().startswith('|'):
            break
        rows.append([cell.strip() for cell in line.strip().strip('|').split('|')])
    assert len(rows) > 2, '印の直後に表がありません'

    def identity(cell):
        match = re.match(r'`([a-z-]+)`', cell)
        assert match, f'ID の無い見出しです: {cell}'
        return match.group(1)

    cols = [identity(cell) for cell in rows[0][1:]]
    assert len(set(cols)) == len(cols), '列の ID が重なっています'
    cells, items = {}, {}
    for row in rows[2:]:
        name = identity(row[0])
        assert len(row) == len(cols) + 1, f'{name} の行のマスの数が違います'
        assert (name, cols[0]) not in cells, f'{name} の行が 2 つあります'
        if '項目: ' in row[0]:
            items[name] = re.findall(r'`([^`]+)`', row[0].split('項目: ', 1)[1])
        for col, cell in zip(cols, row[1:]):
            verdict = cell if mark == 'step-table' else re.sub(r'^-（[a-z]）$', '-', cell)
            assert verdict in (STEP_VERDICTS if mark == 'step-table' else VERDICTS), f'{name} と {col} のマスを読めません: {cell}'
            assert verdict != '-' or cell != '-', f'{name} と {col} のマスに理由がありません'
            cells[name, col] = verdict
    return Table(cells, items, cols)


def expected_pairs(table, layout):
    """表から、配置で比べるはずの {組: 判定}。同じ 2 つの場所の組が 2 回出て、判定が違えば AssertionError。"""
    seen, expected = {}, {}
    for (row, col), verdict in table.cells.items():
        pair = frozenset((row, col))
        assert seen.setdefault(pair, verdict) == verdict, f'{row} と {col} の組の 2 つのマスの判定が違います'
        if verdict == '-' or layout.unset & {row, col}:
            continue
        for item in table.items.get(row, [None]):
            expected[frozenset((f'{row}/{item}' if item else row, col))] = verdict
    return expected


def expected_steps(table, layout):
    """途中の段の表から、配置で調べるはずの {場所の ID（項目は 行/項目。道が 2 つある場所は番号付き）: パス}。型の検査が止める行（b）は除く。"""
    expected = {}
    for row in dict.fromkeys(row for row, _ in table.cells):
        if row in layout.unset or all(table.cells[row, col] == '-（b）' for col in table.cols):
            continue
        for item in table.items.get(row, [None]):
            name = f'{row}/{item}' if item else row
            for number, path in enumerate(layout.routes.get(name, ['配置に無い場所'])):
                expected[f'{name} の道 {number + 1}'] = str(path)
    return expected


def expected_lines(row, col, verdict, path, step, area, codex_home):
    """段 step を書ける場所 col（実体 area）の中に置いたときに出る行の、始まりの並び。path は、段を通る道のパス。codex_home は
    CODEX_HOME の値。"""
    if verdict == '-（b）':
        return [f'ERROR: {path} が symlink です']
    if verdict.startswith('-'):
        return []
    labels, other, treated = STEP_LABELS[row]
    # 診断の種類は、どの検査が出す行でも表の判定から決める（ここで ERROR と決めると、表が違っても気づけない）。
    kind = {'止める': 'ERROR', '警告': 'WARNING'}[verdict]
    # 先に走る guard_home_mounts() が止めた HOME の 2 キーは、書ける場所の一覧に入らない。
    if col in ('home-mount', 'home-mount-ro') and other:
        return [f'{kind}: {AREA_NAMES[col]}={area} の中に、{treated}（{other}）へ向かう解決の途中の段（{step}。']
    # ホストの Codex の設定への段は、guard_codex_dir() が止める。検査を通らない CODEX_DIR は、書ける場所の一覧に入らない。
    if col == 'codex-dir' and labels == ['ホストの Codex の設定']:
        shown = other if row.startswith('dot-codex') else f'CODEX_HOME={codex_home}'
        return [f'{kind}: CODEX_DIR={area} の中に、ホストの Codex の設定（{shown} の {path}）へ向かう解決の途中の段（{step}。']
    place = 'つなぐ先そのもの' if row == col != 'base-claude' else AREA_NAMES[col]
    lines = [f'{kind}: {label} へ向かう解決の途中の段（{step}）が {place}（{area}）の中にあります' for label in labels]
    # --check と同じく次の検査へ進むので、CODEX_DIR の重なりの検査と、途中の段の検査の両方が知らせる。
    if col == 'codex-dir' and other and row not in ('codex-dir', 'home-mount-ro'):
        lines.insert(0, f'{kind}: CODEX_DIR={area} が {other} へ向かう解決の途中の段（{step}）を含みます')
    return lines


# --- 配置 -----------------------------------------------------------------

class Layout:
    """どの場所も重ならない配置。利用者が値を指定する場所は、どれも symlink の綴りで渡す（綴りと実体が違う）。

    kind が full なら全部の設定（元の 13 項目は ~/.claude の外への symlink）、plain なら CLAUDE_CONFIG_DIR と CODEX_HOME を
    使わない。bare は、値を指定できる設定を 1 つも使わない。
    """

    def __init__(self, root, kind):
        self.root, self.full = root, kind == 'full'
        # この配置で設定していない場所の ID。
        self.unset = {'full': set(), 'plain': CONFIG_DIR_ROWS | CODEX_HOME_ROWS,
                      'bare': CONFIG_DIR_ROWS | CODEX_HOME_ROWS | OPTIONAL_PLACES}[kind]
        full = self.full
        self.home = self.directory(root / 'home')
        self.home_link = self.link(root / 'home-link', self.home)
        self.paths = {}   # ID → (綴り, 実体)
        outer = lambda name: (root / 'links' / name, self.directory(root / 'real' / name))
        inner = lambda name: (self.home_link / 'links' / name, self.directory(self.home / 'real' / name))
        for key, (spelled, real) in {
                'work': outer('work'), 'extra-mount': outer('extra'), 'codex-dir': outer('codex-dir'),
                'agents-dir': outer('agents'), 'secrets-dir': outer('secrets'), 'checkout': outer('checkout'),
                'shared-mount': inner('shared'), 'home-mount': inner('hm'), 'home-mount-ro': inner('hmro')}.items():
            if key not in self.unset:
                self.link(spelled, real)
                self.paths[key] = (spelled, real)
        if 'gitconfig-file' not in self.unset:
            gitconfig = self.file(root / 'real' / 'gitconfig')
            self.paths['gitconfig-file'] = (self.link(root / 'links' / 'gitconfig', gitconfig), gitconfig)
        self.file(self.paths['checkout'][1] / 'empty.gitconfig')
        self.in_home('state-dir', '.local/state/c3c')
        self.codex('dot-codex', self.home_link / '.codex', self.home / '.codex')
        if full:
            spelled, real = outer('cfg')
            self.link(spelled, real)
            codex_link, codex_home = outer('codex-home')
            self.link(codex_link, codex_home)
            self.codex('codex-home', codex_link, codex_home)
            self.in_home('original-claude', '.claude')
            self.in_home('original-claude-json', '.claude.json', file=True)
            for name in RO_DIRS + RO_FILES:
                target = root / 'original' / name
                (self.file if name in RO_FILES else self.directory)(target)
                self.link(self.home / '.claude' / name, target)
                self.paths[f'original-items/{name}'] = (self.home_link / '.claude' / name, target)
        else:
            spelled, real = self.home_link, self.home
        self.paths['base-claude'] = (spelled / '.claude', self.directory(real / '.claude'))
        self.paths['base-claude-json'] = (spelled / '.claude.json', self.file(real / '.claude.json'))
        for name in RO_DIRS + RO_FILES:
            target = real / '.claude' / name
            (self.file if name in RO_FILES else self.directory)(target)
            self.paths[f'base-items/{name}'] = (spelled / '.claude' / name, target)
        self.settings = {'HOME': self.home_link, **{
            key: self.paths[name][0] for key, name in {
                'GITCONFIG_FILE': 'gitconfig-file', 'SECRETS_DIR': 'secrets-dir', 'CODEX_DIR': 'codex-dir',
                'EXTRA_MOUNT': 'extra-mount', 'SHARED_MOUNT': 'shared-mount', 'AGENTS_DIR': 'agents-dir',
                'HOME_MOUNT': 'home-mount', 'HOME_MOUNT_RO': 'home-mount-ro', 'WORKING_DIR': 'work', 'RUN_DIR': 'checkout',
                'CC_STATE_DIR': 'state-dir'}.items() if name not in self.unset}}
        if full:
            self.settings.update(CLAUDE_CONFIG_DIR=spelled, CODEX_HOME=codex_link)
        self.targets = {}
        if kind != 'bare':
            self.settings['SHARED_MOUNT_HOME_ALIAS'] = '1'
            self.targets = {'/home/node/links/hm': 'home-mount-target', '/home/node/links/hmro': 'home-mount-ro-target',
                            '/home/node/links/shared': 'shared-alias-home', str(self.paths['shared-mount'][0]): 'shared-alias-host'}
        self.ids = {}
        for key, both in self.paths.items():
            for path in map(str, both):
                assert self.ids.setdefault(path, key) == key, f'{path} が 2 つの場所を指しています'
        # 途中の段を調べる道: 表の ID（項目は 行/項目）→ パスの並び。CLAUDE_CONFIG_DIR の基点は 2 回に分けて解決するので、
        # 基点までの道と、基点の実体からの .claude を、別の道として数える。
        self.routes = {key: [spelled] for key, (spelled, _) in self.paths.items()}
        if full:
            self.routes.update({key: [real] for key, (_, real) in self.paths.items() if key.startswith('base-')})
            self.routes['base-claude'].insert(0, spelled)
        # c3c の checkout へ向かう道は、c3c を呼んだパス（起動用の symlink）。
        launcher = self.link(root / 'links' / 'c3c', self.file(self.paths['checkout'][1] / 'c3c'))
        self.settings['LAUNCHER_ROUTE'] = launcher
        self.routes['checkout'] = [launcher]

    @staticmethod
    def directory(path):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        return path

    @staticmethod
    def file(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('')
        path.chmod(0o600)
        return path

    @staticmethod
    def link(path, target):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)
        return path

    def put_step(self, path, col):
        """場所へ向かう道 path（routes のパス）を、書ける場所 col の中の symlink を通る形に替え、(その段, col の実体) を返す。

        path に実体があれば、外へ移す（移した先が col そのものなら、段はその中に置く。どちらも循環しない）。"""
        if path.is_symlink():
            target = Path(os.readlink(path))
            path.unlink()
        else:
            target = self.root / 'moved' / path.name
            target.parent.mkdir()
            path.rename(target)
        area = self.paths[col][1]
        if area == path:
            area = target
        step = self.link(area / 'step', target)
        self.link(path, step)
        return step, area

    def in_home(self, key, name, file=False):
        real = (self.file if file else self.directory)(self.home / name)
        self.paths[key] = (self.home_link / name, real)

    def codex(self, key, spelled, real):
        self.paths[key] = (spelled, self.directory(real))
        for name in CODEX_FILES:
            self.paths[f'{key}-items/{name}'] = (spelled / name, self.file(real / name))
        self.paths[f'{key}-plugins'] = (spelled / 'plugins/cache', self.directory(real / 'plugins/cache'))


# --- c3c の検査を走らせる ---------------------------------------------------

def extract(c3c_text):
    """関数の定義の全部と、検査が読む配列の定義。"""
    found = re.findall(r'^[a-z_]+\(\) [{(]\n.*?^[})]$', c3c_text, re.M | re.S)
    assert len(found) == len(re.findall(r'^[a-z_]+\(\)', c3c_text, re.M)), 'c3c の関数の一部を取り出せません'
    for name in ('CLAUDE_CONFIG_RO_DIRS=', 'CLAUDE_CONFIG_RO_FILES=', 'RW_MOUNT_SOURCE_KEYS=', 'declare -A GUARD_PASSED='):
        match = re.findall(rf'^{re.escape(name)}\([^)]*\)$', c3c_text, re.M)
        assert len(match) == 1, f'c3c の {name} の定義を取り出せません'
        found += match
    return '\n'.join(found)


# 記録は 1 件を「種類・関数・パス・パス」の NUL 区切りで足す。マウント先の組は、hit でも重なると答えない。
FAKE_OVERLAP = r'''
home_mount_overlap() {
  printf 'pair\0%s\0%s\0%s\0' "${FUNCNAME[1]}" "$1" "$2" >> "$TABLE_RECORD"
  [[ "$1" != /home/node/* && "$2" != /home/node/* ]] || return 1
  [[ ( "$TABLE_HIT_A" == *"|$1|"* && "$TABLE_HIT_B" == *"|$2|"* ) || ( "$TABLE_HIT_A" == *"|$2|"* && "$TABLE_HIT_B" == *"|$1|"* ) ]]
}
'''
# guard_path_mids() は、受け取った値と、そのときの書ける場所の一覧を記録してから、本物を呼ぶ。
RUNNER = r'''
CHECK_MODE=1 CHECK_HAS_ERROR=0 CHECK_HAS_WARN=0 ENV_FILE=""
CLAUDE_CONFIG_BASE_REAL="" CLAUDE_CONFIG_BASE_HOST="" CLAUDE_CONFIG_HOST_BASE=""
COMPOSE_OVERRIDE_ARGS=()
WORKING_DIR_ROUTE=$(cd_route "$WORKING_DIR")
WORKING_DIR_ROUTE=${WORKING_DIR_ROUTE%$'\n.'}
eval "real_$(declare -f guard_path_mids)"
guard_path_mids() {
  local table_path
  for table_path in "${@:5}"; do printf 'step\0%s\0%s\0\0' "$1" "$table_path" >> "$TABLE_RECORD"; done
  for table_path in "${rw_areas[@]}" "${rw_warn_areas[@]}"; do printf 'area\0%s\0%s\0\0' "$1" "${table_path#*|}" >> "$TABLE_RECORD"; done
  real_guard_path_mids "$@"
}
for guard in $TABLE_GUARDS; do "$guard" || true; done
printf 'flags\0\0%s\0%s\0' "$CHECK_HAS_ERROR" "$CHECK_HAS_WARN" >> "$TABLE_RECORD"
for key in "${RW_MOUNT_SOURCE_KEYS[@]}"; do
  _li_sources=()
  launch_identity_rw_sources "$key"
  for path in "${_li_sources[@]}"; do printf 'source\0%s\0%s\0\0' "$key" "$path" >> "$TABLE_RECORD"; done
done
'''


def run_guards(c3c_text, layout, hit=(), prelude='', real=False):
    """検査を --check と同じ順に走らせる。hit は、重なると答える 2 つの場所の ID。prelude は、検査の前に読ませる bash の文。
    real なら、比べ方を差し替えない（比べた組は記録しない）。"""
    with tempfile.TemporaryDirectory(prefix='cc-overlap-') as temp:
        script, record = Path(temp) / 'run.sh', Path(temp) / 'record'
        script.write_text('set -euo pipefail\n' + extract(c3c_text) + '\n' + prelude + ('' if real else FAKE_OVERLAP) + RUNNER)
        record.write_text('')
        sides = [''.join(f'|{path}' for path in layout.paths[name]) + '|' for name in hit] or ['', '']
        env = {'PATH': os.environ['PATH'], 'LC_ALL': 'C.UTF-8', 'TABLE_RECORD': str(record), 'TABLE_GUARDS': ' '.join(GUARDS),
               'TABLE_HIT_A': sides[0], 'TABLE_HIT_B': sides[1], **{key: str(value) for key, value in layout.settings.items()}}
        done = subprocess.run(['bash', str(script)], env=env, cwd=temp, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=60)
        fields = record.read_text().split('\0')[:-1]
    assert done.returncode == 0, f'検査が rc {done.returncode} で止まりました:\n{done.stderr}'
    pairs, targets, compared, sources, steps, areas, flags = set(), set(), [], {}, set(), {}, None
    for kind, name, first, second in zip(*[iter(fields)] * 4):
        if kind == 'source':
            sources.setdefault(name, set()).add(first)
            continue
        if kind == 'step':
            steps.add(first)
            continue
        if kind == 'flags':
            flags = (first, second)
            continue
        if kind == 'area':
            areas.setdefault(name, set()).add(first)
            continue
        is_target = first.startswith('/home/node/') or second.startswith('/home/node/')
        ids = layout.targets if is_target else layout.ids
        unknown = [path for path in (first, second) if path not in ids]
        assert not unknown, f'{name} が、知らないパスを比べました: {unknown}'
        (targets if is_target else pairs).add(frozenset((ids[first], ids[second])))
        compared.append(Compared(name, first, second))
    lines = done.stderr.splitlines()
    strange = [line for line in lines if not line.startswith(('ERROR:', 'WARNING:'))]
    assert not strange, f'想定外の標準エラー出力: {strange}'
    shown = tuple('1' if any(line.startswith(f'{kind}:') for line in lines) else '0' for kind in ('ERROR', 'WARNING'))
    assert flags == shown, f'出た行と、--check の集計の印（ERROR・WARNING）が違います: {flags} と {shown}'
    return Result(pairs, targets, {line.split(':', 1)[0] for line in lines}, compared, sources, lines, steps, areas)


class TableCase(unittest.TestCase):
    """2 つの表の試験に共通の配置と補助。試験は持たない。"""

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='cc-overlap-layout-', dir='/tmp')
        cls.addClassCleanup(temp.cleanup)
        cls.layouts = {name: Layout(Path(temp.name) / name, name) for name in ('full', 'plain', 'bare')}
        # 直した写しを渡す試験が、同じ検査を何度も走らせないように覚える。
        cls.quiet = staticmethod(functools.lru_cache(maxsize=None)(
            lambda c3c_text, name: run_guards(c3c_text, cls.layouts[name])))

    def assert_noticed(self, reason, check, *args):
        """check の失敗の全部が reason を含むことを確かめる（写しが壊れて走らないだけの失敗を、気づいたと数えない）。

        subTest の中の失敗も拾うよう、別の結果に集める。"""
        case = type(self)(self._testMethodName)
        case.run_check = lambda: check(case, *args)
        case._testMethodName = 'run_check'
        result = unittest.TestResult()
        case.run(result)
        self.assertEqual(result.skipped, [])
        self.assertEqual(result.errors, [])
        self.assertTrue(result.failures, '変えても落ちません')
        for _, trace in result.failures:
            self.assertIn(reason, trace)

    def replaced(self, text, old, new):
        self.assertEqual(text.count(old), 1, f'書き換える所がちょうど 1 つではありません: {old}')
        return text.replace(old, new)

    def shown(self, pairs):
        return sorted(' + '.join(sorted(pair)) for pair in pairs)


class OverlapTableTests(TableCase):
    # --- 照らす検査（直した写しでも走らせる） ---------------------------------

    def check_binds(self, composes):
        try:
            found = Counter((name, *bind) for name, text in composes.items() for bind in compose_binds(text))
        except ValueError as error:
            self.fail(f'compose の bind を読めません: {error}')
        # ほかのサービスに書いた bind は、起動するコンテナには付かない。
        for name, text in composes.items():
            headings = [line for line in compose_lines(text) if re.match(r'(?:  )?[^ ]', line)]
            self.assertEqual(headings, ['services:', '  claude-auth-workspace:'],
                             f'{name} のサービスが claude-auth-workspace だけではありません')
        self.assertEqual(found, Counter(bind[:4] for bind in BINDS), 'compose の bind と、この試験の一覧が違います')

    def check_bind_ids(self, table):
        rows = {row for row, _ in table.cells}
        for row in ('base-items', 'original-items'):
            self.assertEqual(sorted(table.items[row]), sorted(RO_DIRS + RO_FILES), '13 項目が、表と試験の一覧で違います')
        for name, source, target, read_only, identity, reason in BINDS:
            with self.subTest(file=name, source=source, target=target):
                self.assertNotEqual(identity is None, reason is None, '表の ID か、載せない理由のどちらか片方だけを書く')
                if identity:
                    self.assertIn(identity, rows | set(table.cols))
                    self.assertEqual(source_id(source, table), identity, 'source と表の ID が合いません')
                if not read_only:
                    self.assertIn(identity, table.cols, '書ける bind は表の列に要ります')

    def check_compared(self, c3c_text, table):
        for name, layout in self.layouts.items():
            with self.subTest(layout=name):
                result = self.quiet(c3c_text, name)
                for found, expected in ((result.pairs, set(expected_pairs(table, layout))), (result.targets, TARGET_PAIRS if layout.targets else set())):
                    self.assertEqual({'比べていない組': self.shown(expected - found), '表に無い組': self.shown(found - expected)},
                                     {'比べていない組': [], '表に無い組': []})

    def check_forms(self, c3c_text, table):
        for name, layout in self.layouts.items():
            compared = {frozenset((c.first, c.second)) for c in self.quiet(c3c_text, name).compared
                        if c.function not in ('warn_rw_overlaps', 'warn_item_overlaps')}
            for (row, col), verdict in table.cells.items():
                if verdict not in ('止める', '警告と止める') or col not in ('home-mount', 'home-mount-ro', 'codex-dir'):
                    continue
                if layout.unset & {row, col}:
                    continue
                mine = layout.paths[col][1:] if col == 'codex-dir' else layout.paths[col]
                for item in table.items.get(row, [None]):
                    other = layout.paths[f'{row}/{item}' if item else row]
                    wanted = {frozenset((str(a), str(b))) for a in mine for b in other}
                    with self.subTest(layout=name, row=row, item=item, col=col):
                        self.assertEqual(wanted - compared, set(), '綴りか実体の比較が足りません')

    def check_warned_forms(self, c3c_text):
        for name, layout in self.layouts.items():
            warned = [c for c in self.quiet(c3c_text, name).compared if c.function in ('warn_rw_overlaps', 'warn_item_overlaps')]
            self.assertTrue(warned)
            reals = {str(real) for _, real in layout.paths.values()}
            with self.subTest(layout=name):
                self.assertEqual({path for c in warned for path in (c.first, c.second)} - reals, set(), '警告が実体でないパスを比べました')

    def check_results(self, c3c_text, table, only=None):
        """1 組ずつ重なると答えさせ、出た種類を表と比べる。only は、見る組を絞る ID の集合。"""
        jobs = [(name, pair, verdict) for name, layout in self.layouts.items()
                for pair, verdict in expected_pairs(table, layout).items() if only is None or pair == only]
        self.assertTrue(jobs)
        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            results = list(pool.map(lambda job: run_guards(c3c_text, self.layouts[job[0]], tuple(job[1])), jobs))
        for (name, pair, verdict), result in zip(jobs, results):
            with self.subTest(layout=name, pair=sorted(pair)):
                self.assertEqual(result.kinds, VERDICTS[verdict], result.lines)

    def check_identity_sources(self, c3c_text, composes):
        for name, layout in self.layouts.items():
            with self.subTest(layout=name):
                result = self.quiet(c3c_text, name)
                values = {'CONTEXT': layout.settings['WORKING_DIR'],
                          'CLAUDE_CONFIG_DIR': layout.paths['base-claude'][1].parent if layout.full else layout.home_link,
                          **{key: None if name in layout.unset else layout.paths[name][1] for key, name in {
                              'EXTRA_MOUNT': 'extra-mount', 'SHARED_MOUNT': 'shared-mount', 'CODEX_DIR': 'codex-dir',
                              'C3C_HOME_MOUNT_SOURCE': 'home-mount'}.items()}}
                keys = [(re.search(r'\$\{(\w+)', source).group(1), source)
                        for text in composes.values() for source, _, read_only in compose_binds(text) if not read_only]
                wanted = {re.sub(r'\$\{\w+[^}]*\}', str(values[key]), source) for key, source in keys if values[key]}
                self.assertEqual(set().union(*result.sources.values()), wanted)

    # --- 今の版 -------------------------------------------------------------

    def test_layouts_are_quiet(self):
        c3c_text, _, _ = read_texts()
        for name, layout in self.layouts.items():
            with self.subTest(layout=name):
                host = {str(path) for both in layout.paths.values() for path in both}
                self.assertEqual(host & {path for path in layout.targets if path.startswith('/home/node/')}, set())
                self.assertFalse([path for path in host if path.startswith('/home/node/')])
                self.assertEqual(self.quiet(c3c_text, name).lines, [])

    def test_binds_are_registered(self):
        self.check_binds(read_texts()[2])

    def test_every_bind_is_kept_out_of_the_build_context(self):
        body = re.search(r'^guard_build_context_overlap\(\) \{\n(.*?)^\}$', read_texts()[0], re.M | re.S).group(1)
        labels = re.findall(r'"([^"|]+)\|\w+"', re.search(r'^  for item in (.*?); do$', body, re.M | re.S).group(1))
        self.assertEqual(sorted(labels), sorted({*PLACE_LABELS.values(), *PLACE_HOST_LABELS}))
        self.assertEqual({identity for *_, identity, _ in BINDS if identity}, PLACE_LABELS.keys() | PLACE_UNCHECKED.keys())
        self.assertEqual(PLACE_LABELS.keys() & PLACE_UNCHECKED.keys(), set())

    def test_bind_ids_are_in_table(self):
        self.check_bind_ids(parse_table(read_texts()[1]))

    def test_compared_pairs_match_table(self):
        c3c_text, document, _ = read_texts()
        self.check_compared(c3c_text, parse_table(document))

    def test_stop_compares_spelled_and_real(self):
        c3c_text, document, _ = read_texts()
        self.check_forms(c3c_text, parse_table(document))

    def test_warning_compares_real(self):
        self.check_warned_forms(read_texts()[0])

    def test_unresolvable_place_warns_once(self):
        # 型の検査の後に解決できなくなった場所。いくつもの比較で使っても、知らせるのは 1 行で、残りは比べる。
        layout = self.layouts['full']
        path = layout.paths['base-claude-json'][1]
        result = run_guards(read_texts()[0], layout, prelude='''
realpath() {
  if [[ " ${FUNCNAME[*]} " == *" warn_claude_config_overlaps "* && "${!#}" == %s ]]; then return 1; fi
  command realpath "$@"
}
''' % shlex.quote(str(path)))
        self.assertEqual(result.lines, [
            f'WARNING: 基点の .claude.json（{path}）を解決できず（symlink のループなど）、書ける場所と重なるかを比べられません。'])
        self.assertIn(frozenset(('original-items/hooks', 'base-claude')), result.pairs)

    def test_same_unresolvable_path_warns_once(self):
        # 基点と元の場所が同じなら、同じパスを 2 つの表示名で扱う。知らせるのは、先に比べた名前の 1 行だけ。
        layout = copy.copy(self.layouts['plain'])
        layout.settings = {'HOME': layout.home, 'CLAUDE_CONFIG_DIR': layout.home,
                           **{key: layout.settings[key] for key in ('WORKING_DIR', 'RUN_DIR', 'LAUNCHER_ROUTE', 'CC_STATE_DIR', 'GITCONFIG_FILE')}}
        for name, slashes in (('.claude.json', '/'), ('.claude/hooks', '/'), ('.claude.json', '//'), ('.claude/hooks', '//')):
            with self.subTest(name=name, slashes=slashes):
                path = layout.home / name
                layout.settings = {**layout.settings, 'HOME': slashes + str(layout.home).lstrip('/')}
                result = run_guards(read_texts()[0], layout, prelude='''
realpath() {
  if [[ " ${FUNCNAME[*]} " == *" warn_claude_config_overlaps "* && ( "${!#}" == %s || "${!#}" == /%s ) ]]; then return 1; fi
  command realpath "$@"
}
''' % ((shlex.quote(str(path)),) * 2))
                self.assertEqual(result.lines, [
                    f'WARNING: 基点の {name}（{path}）を解決できず（symlink のループなど）、書ける場所と重なるかを比べられません。'])

    def test_unreadable_position_of_base_stops(self):
        # 基点の .claude に入れても、その位置が求まらなければ止める。
        layout = self.layouts['full']
        spelled, real = layout.paths['base-claude']
        result = run_guards(read_texts()[0], layout, prelude='''
pwd() {
  if [[ "$PWD" == %s || "$PWD" == %s ]]; then return 1; fi
  builtin pwd "$@"
}
''' % (shlex.quote(str(spelled)), shlex.quote(str(real))))
        self.assertEqual(len(result.lines), 1, result.lines)
        self.assertRegex(result.lines[0], r'^ERROR: .*/\.claude に入れません')

    def test_result_of_each_pair_matches_table(self):
        c3c_text, document, _ = read_texts()
        self.check_results(c3c_text, parse_table(document))

    def test_identity_sources_match_binds(self):
        c3c_text, _, composes = read_texts()
        self.check_identity_sources(c3c_text, composes)

    # --- 変えたら落ちること -------------------------------------------------

    def test_table_changes_are_noticed(self):
        c3c_text, document, _ = read_texts()
        table = parse_table(document)
        cls = type(self)

        def without(drop):
            return Table({key: value for key, value in table.cells.items() if not drop(*key)}, table.items,
                         [col for col in table.cols if not drop(None, col)])

        with self.subTest(change='row'):
            self.assert_noticed('agents-dir + ', cls.check_compared, c3c_text, without(lambda row, col: row == 'agents-dir'))
        with self.subTest(change='column'):
            changed = without(lambda row, col: col == 'extra-mount')
            self.assert_noticed('extra-mount', cls.check_compared, c3c_text, changed)
            self.assert_noticed("'extra-mount' not found", cls.check_bind_ids, changed)
        with self.subTest(change='cell'):
            changed = table._replace(cells={**table.cells, ('secrets-dir', 'home-mount'): '警告'})
            self.assert_noticed("Items in the second set but not the first:\n'WARNING'", cls.check_results, c3c_text, changed, frozenset(('secrets-dir', 'home-mount')))
        with self.subTest(change='one of two cells of a pair'):
            changed = table._replace(cells={**table.cells, ('home-mount', 'base-claude'): '-'})
            self.assert_noticed('2 つのマスの判定が違います', cls.check_compared, c3c_text, changed)

    def test_compose_changes_are_noticed(self):
        _, _, composes = read_texts()
        shared = '      - ${SHARED_MOUNT:-/dev/null}:/shared\n'
        hooks = f'      - {BASE}/.claude/hooks:/home/node/.claude/hooks:ro\n'
        differ, unreadable = 'compose の bind と、この試験の一覧が違います', 'compose の bind を読めません'
        for change, old, new in (
                ('another source of a variable', shared, shared + '      - ${SHARED_MOUNT:-/dev/null}/sub:/sub\n'),
                ('another target of a source', shared, shared + '      - ${SHARED_MOUNT:-/dev/null}:/other\n'),
                ('one target less', f'      - {BASE}/.claude.json:/home/node/.claude/.claude.json\n', ''),
                ('hooks without :ro', hooks, hooks.replace(':ro\n', '\n'))):
            with self.subTest(change=change):
                self.assert_noticed(differ, type(self).check_binds,
                                    {**composes, 'compose.yml': self.replaced(composes['compose.yml'], old, new)})

        # どれも YAML としては正しく、読み取り専用の印や :ro のマウントが、効かない位置に移る書き方。
        name, line = 'compose.home-mount-ro.yml', '        read_only: true\n'
        for change, new in (('read_only in another key', '        x-note:\n          read_only: true\n'),
                            ('read_only in bind', '        bind:\n          read_only: true\n')):
            with self.subTest(change=change):
                text = self.replaced(composes[name], line, '')
                self.assert_noticed(unreadable, type(self).check_binds, {**composes, name: text.replace('        bind:\n', new, 1)
                                                                         if 'bind' in change else text + new})
        with self.subTest(change='volumes in another key'):
            name = 'compose.plugins-alias.yml'
            head, _, rest = composes[name].partition('    volumes:\n')
            text = head + '    x-note:\n      volumes:\n' + ''.join('  ' + part for part in rest.splitlines(True))
            self.assert_noticed(unreadable, type(self).check_binds, {**composes, name: text})
        with self.subTest(change='service in list'):
            text = self.replaced(composes[name], '\n  claude-auth-workspace:', '\n  - claude-auth-workspace:')
            self.assert_noticed(unreadable, type(self).check_binds, {**composes, name: text})
        with self.subTest(change='services in list'):
            _, _, rest = composes[name].partition('services:\n')
            text = 'services:\n  a:\n    tty: true\nx-note:\n- services:\n' + ''.join('  ' + part for part in rest.splitlines(True))
            self.assert_noticed(unreadable, type(self).check_binds, {**composes, name: text})

        for char in '\r\x85\u2028\u2029':
            with self.subTest(change=f'another service after {char!r}'):
                text = self.replaced(composes[name], '    volumes:\n', f'    tty: true{char}  other:\n    volumes:\n')
                self.assert_noticed(unreadable, type(self).check_binds, {**composes, name: text})
        for change, new in (('another service', '\n  other:'), ('two services', '\n  claude-auth-workspace:\n    tty: true\n  other:')):
            with self.subTest(change=change):
                text = self.replaced(composes[name], '\n  claude-auth-workspace:', new)
                self.assert_noticed('サービスが claude-auth-workspace だけではありません', type(self).check_binds, {**composes, name: text})

        # どれも YAML としては正しく、マウントが増える書き方。
        item = '\n      - /tmp/example:/example'
        for service in ('    "volumes":' + item, "    'volumes':" + item, '    volumes :' + item, '    "vol\\u0075mes":' + item,
                        '    ? volumes\n    :' + item, '    volumes: [/tmp/example:/example]', '    volumes: !override' + item,
                        '    volumes: &mounts' + item, '    <<: {volumes: [/tmp/example:/example]}',
                        '    extends: {file: other.yml, service: a}', '    extends:\n      file: other.yml\n      service: a'):
            with self.subTest(change=service):
                added = composes['compose.ipv6.yml'] + f'  other:\n{service}\n'
                self.assert_noticed(unreadable, type(self).check_binds, {**composes, 'compose.ipv6.yml': added})
        for service in ('{volumes: [/tmp/example:/example]}', '{environment: {NOTE: "build #1"}, volumes: [/tmp/example:/example]}'):
            with self.subTest(change=service):
                added = composes['compose.ipv6.yml'] + f'  other: {service}\n'
                self.assert_noticed(unreadable, type(self).check_binds, {**composes, 'compose.ipv6.yml': added})

    def test_wrong_bind_ids_are_noticed(self):
        # compose と一覧（BINDS）だけに bind を足し、表を直し忘れた形。
        table = parse_table(read_texts()[1])
        themes = ('compose.yml', f'{BASE}/.claude/themes', '/home/node/.claude/themes', True, 'base-items', None)
        for change, bind in (
                ('new item', themes),
                ('unknown source', ('compose.yml', '/srv/reference', '/home/node/reference', True, 'base-items', None)),
                ('unknown variable', ('compose.yml', '${OTHER:-/dev/null}', '/other', False, 'extra-mount', None)),
                ('another default, rw', ('compose.yml', '${EXTRA_MOUNT:-/srv/reference}', '/other', False, 'extra-mount', None)),
                ('another default, ro', ('compose.yml', '${SECRETS_DIR:-/srv/reference}', '/other', True, 'secrets-dir', None)),
                ('another default of base', ('compose.yml', '${CLAUDE_CONFIG_DIR:-/srv}/.claude', '/other', False, 'base-claude', None)),
                ('alternative value', ('compose.yml', '${EXTRA_MOUNT:+/srv/reference}', '/other', False, 'extra-mount', None)),
                ('under a known source', ('compose.yml', '${CODEX_DIR:-/dev/null}/sub', '/other', False, 'codex-dir', None)),
                ('ID of another place', ('compose.yml', '${SECRETS_DIR:-/dev/null}', '/other', True, 'state-dir', None))):
            with self.subTest(change=change), mock.patch(f'{__name__}.BINDS', [*BINDS, bind]):
                self.assert_noticed('source と表の ID が合いません', type(self).check_bind_ids, table)
        for row in ('base-items', 'original-items'):
            with self.subTest(change=f'{row} has one more item'):
                changed = table._replace(items={**table.items, row: [*table.items[row], 'themes']})
                self.assert_noticed('13 項目が、表と試験の一覧で違います', type(self).check_bind_ids, changed)

    def test_c3c_changes_are_noticed(self):
        c3c_text, document, composes = read_texts()
        table = parse_table(document)
        cls = type(self)
        spelled = '"AGENTS_DIR|${AGENTS_DIR_SPELLED:-}" \\\n              "c3c の checkout|$RUN_DIR"'
        gate = '        GITCONFIG_FILE | AGENTS_DIR) [[ -n "${GUARD_PASSED[$label]:-}" ]] || continue ;;\n'
        forms = '綴りか実体の比較が足りません'
        for change, reason, old, new, check, args in (
                ('plugins/cache is not collected', 'dot-codex-plugins + home-mount',
                 '/plugins/cache"\n    home_mount_collect', '/plugins/cache"\n    continue\n    home_mount_collect',
                 cls.check_compared, (table,)),
                ('spelled AGENTS_DIR is not collected', forms, spelled, '"c3c の checkout|$RUN_DIR"', cls.check_forms, (table,)),
                ('spelled AGENTS_DIR is not collected for CODEX_DIR', forms, gate,
                 gate + '      esac\n      case "$item" in "AGENTS_DIR|$AGENTS_DIR_SPELLED") continue ;;\n',
                 cls.check_forms, (table,)),
                ('spelled path is warned', '警告が実体でないパスを比べました', '  path="${_hm_forms[-1]}"\n}', '  path="${_hm_forms[0]}"\n}',
                 cls.check_warned_forms, ()),
                ('one more item', '知らないパスを比べました', 'CLAUDE_CONFIG_RO_DIRS=(hooks ', 'CLAUDE_CONFIG_RO_DIRS=(hooks more ',
                 cls.check_compared, (table,)),
                ('SHARED_MOUNT is not warned', 'home-mount + shared-mount',
                 'warn_rw_overlaps home "$key" "$source" 作業ディレクトリ EXTRA_MOUNT SHARED_MOUNT',
                 'warn_rw_overlaps home "$key" "$source" 作業ディレクトリ EXTRA_MOUNT', cls.check_compared, (table,)),
                ('.claude.json is not in the identity sources', '.claude.json',
                 '_li_sources=("${base%/}/.claude" "${base%/}/.claude.json")', '_li_sources=("${base%/}/.claude")',
                 cls.check_identity_sources, (composes,))):
            with self.subTest(change=change):
                self.assert_noticed(reason, check, self.replaced(c3c_text, old, new), *args)

    # --- 差し替えた関数の本物 -------------------------------------------------

    def test_overlap_function(self):
        cases = (('/a/b', '/a/b', True), ('/a', '/a/b', True), ('/a/b', '/a', True), ('/a/b', '/a/bc', False), ('/a/bc', '/a/b', False),
                 ('/', '/a', True), ('/a', '/', True), ('/a/b/', '/a/b', True), ('/a/', '/a/b/', True), ('/a/b/', '/a/bc/', False))
        script = extract(read_texts()[0]) + '''
while (( $# )); do
  if home_mount_overlap "$1" "$2"; then echo True; else echo False; fi
  shift 2
done
'''
        done = subprocess.run(['bash', '-s', '--', *(path for case in cases for path in case[:2])],
                              input=script, capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.split(), [str(expected) for _, _, expected in cases])
        self.assertEqual(done.stderr, '')


class StepTableTests(TableCase):
    """途中の段の表と、c3c が調べる場所・書ける場所の一覧・マスごとの結果。"""

    # --- 照らす検査（直した写しでも走らせる） ---------------------------------

    def check_rows(self, steps, table):
        """途中の段の表の行・項目・列は、重なりの表のものと同じ（STEP_ONLY_ROWS を足し、書けるファイルの列を除く）。"""
        rows = {row for row, _ in steps.cells}
        self.assertEqual(rows, {row for row, _ in table.cells} | STEP_ONLY_ROWS, '2 つの表の行が違います')
        self.assertEqual(sorted(steps.cols), sorted(set(table.cols) - {'base-claude-json'}), '2 つの表の列が違います')
        self.assertEqual(steps.items, table.items, '2 つの表の項目が違います')
        for name, source, target, _, identity, _ in BINDS:
            if identity:
                with self.subTest(file=name, source=source, target=target):
                    self.assertIn(identity, rows, 'bind の行が、途中の段の表にありません')

    def check_steps(self, c3c_text, steps):
        """guard_path_mids() が調べた場所と、そのときの書ける場所の一覧（どちらもパスの文字列）が、表とちょうど同じ。"""
        for name, layout in self.layouts.items():
            with self.subTest(layout=name):
                result = self.quiet(c3c_text, name)
                expected = expected_steps(steps, layout)
                self.assertEqual({'調べていない場所': sorted(key for key, path in expected.items() if path not in result.steps),
                                  '表に無い場所': sorted(result.steps - set(expected.values()))},
                                 {'調べていない場所': [], '表に無い場所': []})
                # HOME_MOUNT_RO は書ける場所ではないので、この一覧に入らない（重なりの検査が見る。マスごとの結果で照らす）。
                areas = {col: str(layout.paths[col][1]) for col in steps.cols if col not in layout.unset | {'home-mount-ro'}}
                self.assertTrue(result.areas)
                for label, found in result.areas.items():
                    self.assertEqual({'一覧に無い列': sorted(col for col, path in areas.items() if path not in found),
                                      '表に無い書ける場所': sorted(found - set(areas.values()))},
                                     {'一覧に無い列': [], '表に無い書ける場所': []}, label)

    def check_cells(self, c3c_text, steps, rows=None, only=None):
        """マスごとに、段を実際に置いた配置を作り、比べ方を差し替えずに走らせる。rows は見る行、only は見る 1 マス。"""
        jobs = [(row, item, number, col, verdict) for (row, col), verdict in steps.cells.items()
                if (rows is None or row in rows) and only in (None, (row, col))
                for item in steps.items.get(row, [None])
                for number in range(len(self.layouts['full'].routes[f'{row}/{item}' if item else row]))]
        self.assertTrue(jobs)

        def run(job):
            row, item, number, col, verdict = job
            with tempfile.TemporaryDirectory(prefix='cc-step-', dir='/tmp') as temp:
                layout = Layout(Path(temp), 'full')
                path = layout.routes[f'{row}/{item}' if item else row][number]
                step, area = layout.put_step(path, col)
                starts = expected_lines(row, col, verdict, path, step, area, layout.settings['CODEX_HOME'])
                return run_guards(c3c_text, layout, real=True).lines, starts

        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            results = list(pool.map(run, jobs))
        for (row, item, number, col, verdict), (lines, starts) in zip(jobs, results):
            with self.subTest(row=row, item=item, route=number + 1, col=col, verdict=verdict):
                self.assertTrue(len(lines) == len(starts) and all(map(str.startswith, lines, starts)),
                                'マスの結果が違います\n出た行:\n' + '\n'.join(lines) + '\n求める始まり:\n' + '\n'.join(starts))

    def check_guards(self, c3c_text):
        body = re.search(r'^check_one_project\(\) \{\n(.*?)^\}$', c3c_text, re.M | re.S).group(1)
        code = '\n'.join(line for line in body.splitlines() if not line.lstrip().startswith('#'))
        called = [name for name in re.findall(r'\b(?:guard|prepare)_\w+', code) if name not in ('guard_fail', 'guard_warn')]
        self.assertEqual([name for name in called if name not in OTHER_GUARDS], list(GUARDS), 'check_one_project() の検査の並びと、GUARDS が違います')
        self.assertEqual(set(OTHER_GUARDS) - set(called), set(), 'check_one_project() が呼ばない検査です')

    def read(self):
        c3c_text, document, _ = read_texts()
        return c3c_text, parse_table(document, 'step-table'), parse_table(document)

    # --- 今の版 -------------------------------------------------------------

    def test_layouts_without_steps_are_quiet(self):
        c3c_text, _, _ = read_texts()
        for name, layout in self.layouts.items():
            with self.subTest(layout=name):
                self.assertEqual(run_guards(c3c_text, layout, real=True).lines, [])

    def test_guards_are_in_order(self):
        self.check_guards(read_texts()[0])

    def test_rows_match_overlap_table(self):
        _, steps, table = self.read()
        self.check_rows(steps, table)

    def test_examined_places_match_table(self):
        c3c_text, steps, _ = self.read()
        self.check_steps(c3c_text, steps)

    def test_result_of_base_items_matches_table(self):
        c3c_text, steps, _ = self.read()
        self.check_cells(c3c_text, steps, rows={'base-items'})

    def test_result_of_each_cell_matches_table(self):
        c3c_text, steps, _ = self.read()
        self.check_cells(c3c_text, steps, rows={row for row, _ in steps.cells} - {'base-items'})

    def test_relative_codex_home_is_counted(self):
        # 相対パスの CODEX_HOME の警告だけが出る配置。集計の印は、run_guards() が行と照らす。
        layout, c3c_text = self.layouts['bare'], read_texts()[0]
        with mock.patch.dict(layout.settings, CODEX_HOME='relative'):
            self.assertEqual(run_guards(c3c_text, layout, real=True).lines, [
                'WARNING: シェル環境の CODEX_HOME（relative）は相対パスなので、ホストの Codex が読む設定へ向かう途中の段を調べられません。'
                '絶対パスか ~/ 始まりで指定してください。'])
            warn = 'guard_warn "WARNING: $label（$path）は相対パスなので'
            changed = self.replaced(c3c_text, warn, warn.replace('guard_warn', 'print_guard_lines >&2'))
            with self.assertRaisesRegex(AssertionError, '--check の集計の印'):
                run_guards(changed, layout, real=True)

    def test_readonly_home_does_not_stop(self):
        # 起動の前（BASH_ENV など）に home が読み取り専用でも、ホストだけが読む場所の検査は止まらない。
        c3c_text = read_texts()[0]
        for name, layout in self.layouts.items():
            with self.subTest(layout=name):
                self.assertEqual(run_guards(c3c_text, layout, real=True, prelude='readonly home="$HOME"\n').lines, [])

    def test_failure_inside_new_check(self):
        # ホストだけが読む場所の解決が、そのときだけ失敗したとき。後の検査の解決が成功しても、知らせが消えない。
        layout, c3c_text = self.layouts['full'], read_texts()[0]
        home, codex_home = layout.home_link, layout.settings['CODEX_HOME']
        for path, label in ((home / '.claude', '元の ~/.claude'), (home / '.claude/hooks', '元の ~/.claude/hooks'),
                            (home / '.claude.json', '元の ~/.claude.json'), (home / '.codex', 'HOME の .codex'),
                            (codex_home, 'シェル環境の CODEX_HOME')):
            for rc in (3, 4):
                with self.subTest(path=label, rc=rc):
                    lines = run_guards(c3c_text, layout, real=True, prelude='''
eval "real_$(declare -f home_mount_forms)"
home_mount_forms() {
  if [[ "${FUNCNAME[1]}" == add_resolvable_paths && "$1" == %s ]]; then return %d; fi
  real_home_mount_forms "$@"
}
''' % (shlex.quote(str(path)), rc)).lines
                    self.assertEqual(len(lines), 1, lines)
                    if rc == 3:
                        self.assertEqual(lines[0], f'WARNING: {label}（{path}）を解決できず（symlink のループなど）、そこへ向かう途中の段が'
                                                   '書ける場所の中にあるかを調べられません。')
                    else:
                        self.assertRegex(lines[0], r'^ERROR: .*調べられません。起動を中止します。$')

    # --- 変えたら落ちること -------------------------------------------------

    def test_table_changes_are_noticed(self):
        c3c_text, steps, table = self.read()
        cls = type(self)

        def without(drop):
            return Table({key: value for key, value in steps.cells.items() if not drop(*key)}, steps.items,
                         [col for col in steps.cols if not drop(None, col)])

        with self.subTest(change='row'):
            changed = without(lambda row, col: row == 'secrets-dir')
            self.assert_noticed('表に無い場所', cls.check_steps, c3c_text, changed)
            self.assert_noticed('2 つの表の行が違います', cls.check_rows, changed, table)
        with self.subTest(change='column of HOME_MOUNT_RO'):
            self.assert_noticed('2 つの表の列が違います', cls.check_rows, without(lambda row, col: col == 'home-mount-ro'), table)
        with self.subTest(change='cell'):
            changed = steps._replace(cells={**steps.cells, ('secrets-dir', 'work'): '止める'})
            self.assert_noticed('マスの結果が違います', cls.check_cells, c3c_text, changed, None, ('secrets-dir', 'work'))
        # 途中の段の検査より先に、重なりの検査が止めるマス。
        for cell in (('dot-codex-items', 'home-mount-ro'), ('dot-codex', 'home-mount'), ('codex-home', 'codex-dir')):
            with self.subTest(change='cell of an earlier guard', cell=cell):
                self.assertEqual(steps.cells[cell], '止める')
                changed = steps._replace(cells={**steps.cells, cell: '警告'})
                self.assert_noticed('マスの結果が違います', cls.check_cells, c3c_text, changed, None, cell)
        with self.subTest(change='verdict of any cell'):
            # どのマスも、判定を書き換えると、求める行が変わる（変わらないマスは、表と実装が食い違っても気づけない）。
            same = [cell for cell, now in steps.cells.items()
                    if now != '-（b）' and len({tuple(expected_lines(*cell, verdict, '/path', '/step', '/area', '/codex-home'))
                            for verdict in ('止める', '警告', '-（b）', '-（e）')}) != 4]
            self.assertEqual(same, [], '判定を変えても、求める行が変わらないマスです')
        with self.subTest(change='row only in the overlap table'):
            changed = table._replace(cells={**table.cells, **{('new-place', col): '止める' for col in table.cols}})
            self.assert_noticed('2 つの表の行が違います', cls.check_rows, steps, changed)
        with self.subTest(change='item only in the overlap table'):
            changed = table._replace(items={**table.items, 'base-items': [*table.items['base-items'], 'themes']})
            self.assert_noticed('2 つの表の項目が違います', cls.check_rows, steps, changed)

    def test_c3c_changes_are_noticed(self):
        c3c_text, steps, table = self.read()
        cls = type(self)
        start = '  # 設定名|段を調べる綴りの変数|書き込みでつなぐ場所なら、つなぐ先の実体の変数\n'
        shared = '${GUARD_PASSED[SHARED_MOUNT]:+SHARED_MOUNT|$SHARED_MOUNT}"; do\n    [[ -n "$item" ]] || continue\n    _hm_forms=()\n'
        extra = '"${GUARD_PASSED[EXTRA_MOUNT]:+EXTRA_MOUNT|$EXTRA_MOUNT}"'
        for change, reason, old, new in (
                ('SECRETS_DIR is not examined', "['secrets-dir の道 1']", '"SECRETS_DIR|SECRETS_DIR_SPELLED|" "AGENTS_DIR', '"AGENTS_DIR'),
                ('the way to the base is not examined', "['base-claude の道 1']", '      check_paths=(${base:+"$base"} "${check_paths[@]}")\n', ''),
                ('one more place', "'表に無い場所': ['/srv/new']", start, '  guard_path_mids new "" "" "" /srv/new || rc=1\n' + start),
                ('the places only the host reads are not examined', "'dot-codex の道 1'", '  guard_host_read_mids || rc=1\n', ''),
                ('SHARED_MOUNT is not in the areas', "'一覧に無い列': ['shared-mount']", shared, shared.replace('SHARED_MOUNT|$SHARED_MOUNT', '')),
                ('AGENTS_DIR is in the areas', '/real/agents', extra, extra + ' "${GUARD_PASSED[AGENTS_DIR]:+AGENTS_DIR|$AGENTS_DIR}"'),
                ('another default of EXTRA_MOUNT', "'表に無い書ける場所': ['/srv/data']", extra, '"EXTRA_MOUNT|${EXTRA_MOUNT:-/srv/data}"'),
                ('spelled EXTRA_MOUNT is in the areas', "'一覧に無い列': ['extra-mount']", shared,
                 shared + '    if [[ "$item" == EXTRA_MOUNT* ]]; then rw_warn_areas+=("EXTRA_MOUNT|$EXTRA_MOUNT_SPELLED"); continue; fi\n')):
            with self.subTest(change=change):
                self.assert_noticed(reason, cls.check_steps, self.replaced(c3c_text, old, new), steps)
        item = '"${item#*|}/config.toml" "${item#*|}/plugins/cache"; do'
        pair = '  if [[ -n "${SECRETS_DIR:-}" ]]; then home_mount_overlap "$SECRETS_DIR" "$WORKING_DIR" || true; fi\n'
        for change, reason, old, new in (
                ('one more item of CODEX_DIR', '知らないパスを比べました', item, item.replace('; do', ' "${item#*|}/skills"; do')),
                ('one more pair', 'secrets-dir + work', start, pair + start)):
            with self.subTest(change=change):
                self.assert_noticed(reason, OverlapTableTests.check_compared, self.replaced(c3c_text, old, new), table)
        with self.subTest(change='a warning is not counted'):
            warn = 'guard_warn "WARNING: $label へ向かう解決の途中の段（$mid）が ${item%%|*}（${item#*|}）の中にあります。コンテナから書き換えると、$4。'
            changed = self.replaced(c3c_text, warn, warn.replace('guard_warn', 'print_guard_lines >&2'))
            self.assert_noticed('--check の集計の印', cls.check_cells, changed, steps, None, ('dot-codex', 'work'))
        with self.subTest(change='one more guard'):
            self.assert_noticed('検査の並びと、GUARDS が違います', cls.check_guards,
                                self.replaced(c3c_text, '  guard_mount_source_mids || true\n', '  guard_mount_source_mids || true\n  guard_new || true\n'))


if __name__ == '__main__':
    unittest.main()
