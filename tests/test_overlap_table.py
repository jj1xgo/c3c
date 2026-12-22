#!/usr/bin/env python3
"""docs/development-invariants.md の重なりの表と、c3c・compose を照らす（#369）。

c3c から関数を取り出し、2 つのパスを比べる home_mount_overlap() だけを「比べた組を記録し、指定した組のときだけ重なると答える」
形に差し替えて、--check と同じ順に検査を呼ぶ。どの場所も重ならない配置なので、記録がそのまま「比べている組」になる。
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
          'guard_codex_dir_overlaps', 'prepare_claude_config_ro')

Table = namedtuple('Table', 'cells items cols')          # {(行, 列): 判定}, {行: 項目の名前}, 列の並び
Compared = namedtuple('Compared', 'function first second')  # 比べた関数と、直す前の 2 つのパス
Result = namedtuple('Result', 'pairs targets kinds compared sources lines')


def read_texts():
    return ((REPO / 'c3c').read_text(), (REPO / 'docs' / 'development-invariants.md').read_text(),
            {path.name: path.read_text() for path in sorted(REPO.glob('compose*.yml'))})


# --- 表 -------------------------------------------------------------------

def parse_table(document):
    """<!-- overlap-table --> の直後の表を読む。読めない所は AssertionError。"""
    parts = document.split('<!-- overlap-table -->\n')
    assert len(parts) == 2, '重なりの表の印（<!-- overlap-table -->）が、ちょうど 1 つではありません'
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
            verdict = re.sub(r'^-（[a-z]）$', '-', cell)
            assert verdict in VERDICTS, f'{name} と {col} のマスを読めません: {cell}'
            assert verdict != '-' or cell != '-', f'{name} と {col} のマスに理由がありません'
            cells[name, col] = verdict
    return Table(cells, items, cols)


def expected_pairs(table, layout):
    """表から、配置で比べるはずの {組: 判定}。同じ 2 つの場所の組が 2 回出て、判定が違えば AssertionError。"""
    skipped = set() if layout.full else CONFIG_DIR_ROWS | CODEX_HOME_ROWS
    seen, expected = {}, {}
    for (row, col), verdict in table.cells.items():
        pair = frozenset((row, col))
        assert seen.setdefault(pair, verdict) == verdict, f'{row} と {col} の組の 2 つのマスの判定が違います'
        if verdict == '-' or row in skipped:
            continue
        for item in table.items.get(row, [None]):
            expected[frozenset((f'{row}/{item}' if item else row, col))] = verdict
    return expected


# --- 配置 -----------------------------------------------------------------

class Layout:
    """どの場所も重ならない配置。利用者が値を指定する場所は、どれも symlink の綴りで渡す（綴りと実体が違う）。

    full なら全部の設定（元の 13 項目は ~/.claude の外への symlink）、そうでなければ CLAUDE_CONFIG_DIR と CODEX_HOME を使わない。
    """

    def __init__(self, root, full):
        self.full = full
        self.home = self.directory(root / 'home')
        self.home_link = self.link(root / 'home-link', self.home)
        self.paths = {}   # ID → (綴り, 実体)
        outer = lambda name: (root / 'links' / name, self.directory(root / 'real' / name))
        inner = lambda name: (self.home_link / 'links' / name, self.directory(self.home / 'real' / name))
        for key, (spelled, real) in {
                'work': outer('work'), 'extra-mount': outer('extra'), 'codex-dir': outer('codex-dir'),
                'agents-dir': outer('agents'), 'secrets-dir': outer('secrets'), 'checkout': outer('checkout'),
                'shared-mount': inner('shared'), 'home-mount': inner('hm'), 'home-mount-ro': inner('hmro')}.items():
            self.link(spelled, real)
            self.paths[key] = (spelled, real)
        gitconfig = self.file(root / 'real' / 'gitconfig')
        self.paths['gitconfig-file'] = (self.link(root / 'links' / 'gitconfig', gitconfig), gitconfig)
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
        self.settings = {'HOME': self.home_link, 'SHARED_MOUNT_HOME_ALIAS': '1', **{
            key: self.paths[name][0] for key, name in {
                'GITCONFIG_FILE': 'gitconfig-file', 'SECRETS_DIR': 'secrets-dir', 'CODEX_DIR': 'codex-dir',
                'EXTRA_MOUNT': 'extra-mount', 'SHARED_MOUNT': 'shared-mount', 'AGENTS_DIR': 'agents-dir',
                'HOME_MOUNT': 'home-mount', 'HOME_MOUNT_RO': 'home-mount-ro', 'WORKING_DIR': 'work', 'RUN_DIR': 'checkout',
                'CC_STATE_DIR': 'state-dir'}.items()}}
        if full:
            self.settings.update(CLAUDE_CONFIG_DIR=spelled, CODEX_HOME=codex_link)
        self.targets = {'/home/node/links/hm': 'home-mount-target', '/home/node/links/hmro': 'home-mount-ro-target',
                        '/home/node/links/shared': 'shared-alias-home', str(self.paths['shared-mount'][0]): 'shared-alias-host'}
        self.ids = {}
        for key, both in self.paths.items():
            for path in map(str, both):
                assert self.ids.setdefault(path, key) == key, f'{path} が 2 つの場所を指しています'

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
RUNNER = r'''
CHECK_MODE=1 CHECK_HAS_ERROR=0 CHECK_HAS_WARN=0 ENV_FILE=""
CLAUDE_CONFIG_BASE_REAL="" CLAUDE_CONFIG_BASE_HOST="" CLAUDE_CONFIG_HOST_BASE=""
COMPOSE_OVERRIDE_ARGS=()
home_mount_overlap() {
  printf 'pair\0%s\0%s\0%s\0' "${FUNCNAME[1]}" "$1" "$2" >> "$TABLE_RECORD"
  [[ "$1" != /home/node/* && "$2" != /home/node/* ]] || return 1
  [[ ( "$TABLE_HIT_A" == *"|$1|"* && "$TABLE_HIT_B" == *"|$2|"* ) || ( "$TABLE_HIT_A" == *"|$2|"* && "$TABLE_HIT_B" == *"|$1|"* ) ]]
}
for guard in $TABLE_GUARDS; do "$guard" || true; done
for key in "${RW_MOUNT_SOURCE_KEYS[@]}"; do
  _li_sources=()
  launch_identity_rw_sources "$key"
  for path in "${_li_sources[@]}"; do printf 'source\0%s\0%s\0\0' "$key" "$path" >> "$TABLE_RECORD"; done
done
'''


def run_guards(c3c_text, layout, hit=(), prelude=''):
    """検査を --check と同じ順に走らせる。hit は、重なると答える 2 つの場所の ID。prelude は、検査の前に読ませる bash の文。"""
    with tempfile.TemporaryDirectory(prefix='cc-overlap-') as temp:
        script, record = Path(temp) / 'run.sh', Path(temp) / 'record'
        script.write_text('set -euo pipefail\n' + extract(c3c_text) + '\n' + prelude + RUNNER)
        record.write_text('')
        sides = [''.join(f'|{path}' for path in layout.paths[name]) + '|' for name in hit] or ['', '']
        env = {'PATH': os.environ['PATH'], 'LC_ALL': 'C.UTF-8', 'TABLE_RECORD': str(record), 'TABLE_GUARDS': ' '.join(GUARDS),
               'TABLE_HIT_A': sides[0], 'TABLE_HIT_B': sides[1], **{key: str(value) for key, value in layout.settings.items()}}
        done = subprocess.run(['bash', str(script)], env=env, cwd=temp, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=60)
        fields = record.read_text().split('\0')[:-1]
    assert done.returncode == 0, f'検査が rc {done.returncode} で止まりました:\n{done.stderr}'
    pairs, targets, compared, sources = set(), set(), [], {}
    for kind, name, first, second in zip(*[iter(fields)] * 4):
        if kind == 'source':
            sources.setdefault(name, set()).add(first)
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
    return Result(pairs, targets, {line.split(':', 1)[0] for line in lines}, compared, sources, lines)


class OverlapTableTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='cc-overlap-layout-', dir='/tmp')
        cls.addClassCleanup(temp.cleanup)
        cls.layouts = {name: Layout(Path(temp.name) / name, full) for name, full in (('full', True), ('plain', False))}
        # 直した写しを渡す試験が、同じ検査を何度も走らせないように覚える。
        cls.quiet = staticmethod(functools.lru_cache(maxsize=None)(
            lambda c3c_text, name: run_guards(c3c_text, cls.layouts[name])))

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
                for found, expected in ((result.pairs, set(expected_pairs(table, layout))), (result.targets, TARGET_PAIRS)):
                    self.assertEqual({'比べていない組': self.shown(expected - found), '表に無い組': self.shown(found - expected)},
                                     {'比べていない組': [], '表に無い組': []})

    def check_forms(self, c3c_text, table):
        for name, layout in self.layouts.items():
            compared = {frozenset((c.first, c.second)) for c in self.quiet(c3c_text, name).compared
                        if c.function not in ('warn_rw_overlaps', 'warn_item_overlaps')}
            for (row, col), verdict in table.cells.items():
                if verdict not in ('止める', '警告と止める') or col not in ('home-mount', 'home-mount-ro', 'codex-dir'):
                    continue
                if not layout.full and row in CONFIG_DIR_ROWS | CODEX_HOME_ROWS:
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
                values = {'CONTEXT': layout.settings['WORKING_DIR'], 'EXTRA_MOUNT': layout.paths['extra-mount'][1],
                          'SHARED_MOUNT': layout.paths['shared-mount'][1], 'CODEX_DIR': layout.paths['codex-dir'][1],
                          'C3C_HOME_MOUNT_SOURCE': layout.paths['home-mount'][1],
                          'CLAUDE_CONFIG_DIR': layout.paths['base-claude'][1].parent if layout.full else layout.home_link}
                wanted = {re.sub(r'\$\{(\w+)[^}]*\}', lambda match: str(values[match.group(1)]), source)
                          for text in composes.values() for source, _, read_only in compose_binds(text) if not read_only}
                self.assertEqual(set().union(*result.sources.values()), wanted)

    def shown(self, pairs):
        return sorted(' + '.join(sorted(pair)) for pair in pairs)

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
                           **{key: layout.settings[key] for key in ('WORKING_DIR', 'RUN_DIR', 'CC_STATE_DIR', 'GITCONFIG_FILE')}}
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

    def assert_noticed(self, reason, check, *args):
        """check の失敗の全部が reason を含むことを確かめる（写しが壊れて走らないだけの失敗を、気づいたと数えない）。

        subTest の中の失敗も拾うよう、別の結果に集める。"""
        case = type(self)('test_layouts_are_quiet')
        case.run_check = lambda: check(case, *args)
        case._testMethodName = 'run_check'
        result = unittest.TestResult()
        case.run(result)
        self.assertEqual(result.skipped, [])
        self.assertEqual(result.errors, [])
        self.assertTrue(result.failures, '変えても落ちません')
        for _, trace in result.failures:
            self.assertIn(reason, trace)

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

    def replaced(self, text, old, new):
        self.assertEqual(text.count(old), 1, f'書き換える所がちょうど 1 つではありません: {old}')
        return text.replace(old, new)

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


if __name__ == '__main__':
    unittest.main()
