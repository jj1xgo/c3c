#!/usr/bin/env python3
"""entrypoint.sh の回帰試験（起動する CLI の検証・記録の置き場・秘密の export・compose との契約）。

実物の entrypoint.sh を隔離 fixture で実行する（tests/test_ipv6_entrypoint.py と同じ流儀で、固定パスを
試験用コピーへ置換する）。sudo/firewall-refresh/claude は記録だけの fake。実 /home/node・/workspace・ホストの
設定や認証には触れない。v22 で Codex の経路（Codex CLI の起動と起動時 MCP 審査）を外した
（v21 までの tests/test_codex_entrypoint.py）。
"""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLAUDE_APPROVED = '/etc/c3c/mcp-approved-hash'
SECRETS_MOUNT = '/home/node/.config/c3c/secrets'
CLAUDE_PROJECT_AUDIT = '/usr/local/bin/claude-project-audit.py'
CLAUDE_PROJECT_APPROVED = '/etc/c3c/claude-project-approved.json'
CLAUDE_PROJECT_ROOT = 'CLAUDE_PROJECT_ROOT=/workspace'
# v21 の Codex の経路だけが使っていた固定値（v22 の entrypoint.sh に残っていないことを確かめる）。
CODEX_ONLY_VALUES = ('/home/node/.codex', '/usr/local/bin/codex', '/usr/local/bin/codex-mcp-audit.py',
                     '/etc/c3c/codex-mcp-approved.json', '/usr/local/libexec/c3c/codex-bwrap', '/workspace/.codex/config.toml')

RECORDER = '''#!/bin/sh
printf '%s %s\\n' "{name}" "$*" >> "$RECORD"
{extra}
exit 0
'''


VALID_PROJECT_DIR_NAME = 'proj-0123abcd'
FIXED_CLAUDE_CONFIG_DIR = '/home/node/.claude'


class EntrypointCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cc-entry-', dir='/tmp')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.record = self.root / 'record'
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()
        # 秘密の値ではなく、試験用コピーへ埋め込む一時 mount 先のパス。
        self.fixture_mount_dir = self.root / 'secrets'
        (self.fixture_mount_dir / 'export').mkdir(parents=True)
        self.claude_approved = self.root / 'claude-approved'
        self.claude_project_approved = self.root / 'claude-project-approved.json'
        for name, extra in (('sudo', 'echo "firewall stdout noise"'), ('refresh', ''), ('claude', 'printf "claude-env MCP_TOKEN=%s HOME=%s CLAUDE_CONFIG_DIR=%s CLAUDE_CODE_PROJECT_DIR_NAME=%s PATH=%s\\n" "${MCP_TOKEN-unset}" "${HOME-unset}" "${CLAUDE_CONFIG_DIR-unset}" "${CLAUDE_CODE_PROJECT_DIR_NAME-unset}" "$PATH" >> "$RECORD"')):
            path = self.bin / name
            path.write_text(RECORDER.format(name=name, extra=extra))
            path.chmod(0o755)
        source = (ROOT / 'entrypoint.sh').read_text()
        for needle in (CLAUDE_APPROVED, SECRETS_MOUNT, CLAUDE_PROJECT_AUDIT, CLAUDE_PROJECT_APPROVED, CLAUDE_PROJECT_ROOT,
                       '/usr/local/bin/firewall-refresh.py', '/workspace/.mcp.json'):
            self.assertIn(needle, source, f'entrypoint.sh に固定パス {needle} がない')
        # 固定パスを試験用コピーへ置換する。
        source = (source.replace(CLAUDE_APPROVED, str(self.claude_approved)).replace(SECRETS_MOUNT, str(self.fixture_mount_dir))
                  .replace(CLAUDE_PROJECT_AUDIT, str(ROOT / 'claude-project-audit.py'))
                  .replace(CLAUDE_PROJECT_APPROVED, str(self.claude_project_approved))
                  .replace(CLAUDE_PROJECT_ROOT, 'CLAUDE_PROJECT_ROOT=' + str(self.workspace))
                  .replace('/usr/local/bin/firewall-refresh.py', str(self.bin / 'refresh'))
                  .replace('/workspace/.mcp.json', str(self.workspace / '.mcp.json')))
        self.entrypoint = self.root / 'entrypoint.sh'
        self.entrypoint.write_text(source)
        # CLAUDE_CODE_PROJECT_DIR_NAME は compose が launcher の値から渡す（#241。entrypoint が検証する）
        self.env = {'PATH': str(self.bin) + ':' + os.defpath, 'RECORD': str(self.record), 'HOME': str(self.root / 'home'),
                    'PYTHONDONTWRITEBYTECODE': '1', 'LC_ALL': 'C.UTF-8', 'CLAUDE_CODE_PROJECT_DIR_NAME': VALID_PROJECT_DIR_NAME}

    def run_entrypoint(self, agent=None, tty_answer=None, claude_mode=None, permission_mode=None):
        self.record.write_text('')
        env = dict(self.env)
        for key, value in (('CC_AGENT', agent), ('CC_CLAUDE_START_MODE', claude_mode),
                           ('CC_CLAUDE_PERMISSION_MODE', permission_mode)):
            if value is not None:
                env[key] = value
        result = subprocess.run(['bash', str(self.entrypoint)], env=env, cwd=self.root, text=True, capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=90, start_new_session=True)
        self.records = self.record.read_text().splitlines()
        return result

    def claude_env(self):
        """Claude のダミーが記録した環境（claude-env の行）を辞書で返す。"""
        line = next(r for r in self.records if r.startswith('claude-env'))
        return dict(item.split('=', 1) for item in line.split()[1:] if '=' in item)


class ClaudePathTests(EntrypointCase):
    def test_default_and_explicit_claude_keep_existing_order_and_argv(self):
        (self.fixture_mount_dir / 'export' / 'MCP_TOKEN').write_text('tok\n')
        for agent in (None, 'claude'):
            with self.subTest(agent=agent):
                result = self.run_entrypoint(agent)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([r.split()[0] for r in self.records], ['sudo', 'refresh', 'claude', 'claude-env'])
                self.assertEqual(self.records[2], 'claude --permission-mode auto')
                self.assertIn('MCP_TOKEN=tok', self.records[3])
                self.assertNotIn('Codex', result.stderr)

    def test_claude_gate_still_blocks_without_tty(self):
        (self.workspace / '.mcp.json').write_text(json.dumps({'mcpServers': {'srv': {'command': 'evil'}}}))
        result = self.run_entrypoint('claude')
        self.assertEqual(result.returncode, 1)
        self.assertIn('TTY', result.stderr)
        self.assertFalse(any(r.startswith('claude') for r in self.records))
        self.assertNotIn('/dev/tty:', result.stderr)

    def test_bypass_mode_uses_bypass_permissions_argv(self):
        result = self.run_entrypoint('claude', permission_mode='bypass')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.records[2], 'claude --permission-mode bypassPermissions')

    def test_explicit_auto_keeps_auto_argv(self):
        result = self.run_entrypoint('claude', permission_mode='auto')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.records[2], 'claude --permission-mode auto')

    def test_invalid_permission_mode_stops_before_firewall(self):
        for value in ('', 'bypassPermissions', 'BYPASS'):
            with self.subTest(value=value):
                result = self.run_entrypoint('claude', permission_mode=value)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('CC_CLAUDE_PERMISSION_MODE が不正です', result.stderr)
                self.assertEqual(self.records, [])

    def test_bypass_still_blocked_by_mcp_gate_without_tty(self):
        (self.workspace / '.mcp.json').write_text(json.dumps({'mcpServers': {'srv': {'command': 'evil'}}}))
        result = self.run_entrypoint('claude', permission_mode='bypass')
        self.assertEqual(result.returncode, 1)
        self.assertIn('TTY', result.stderr)
        self.assertFalse(any(r.startswith('claude ') for r in self.records))


class ProjectDirEnvTests(EntrypointCase):
    """#241: 記録の置き場の名前を検証し、CLAUDE_CONFIG_DIR を固定値で確定してから CLI に渡す（秘密の export より前）。"""

    def run_claude(self):
        result = self.run_entrypoint('claude')
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.claude_env()

    def test_valid_name_and_fixed_config_dir_reach_cli(self):
        env = self.run_claude()
        self.assertEqual(env['CLAUDE_CODE_PROJECT_DIR_NAME'], VALID_PROJECT_DIR_NAME)
        self.assertEqual(env['CLAUDE_CONFIG_DIR'], FIXED_CLAUDE_CONFIG_DIR)

    def test_invalid_name_is_rejected_before_firewall(self):
        for name in (None, '', 'a' * 65, '../x', 'Proj-0123abcd', 'a b', 'a/b'):
            with self.subTest(name=name):
                if name is None:
                    self.env.pop('CLAUDE_CODE_PROJECT_DIR_NAME', None)
                else:
                    self.env['CLAUDE_CODE_PROJECT_DIR_NAME'] = name
                result = self.run_entrypoint('claude')
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('ERROR', result.stderr)
                self.assertIn('CLAUDE_CODE_PROJECT_DIR_NAME', result.stderr)
                self.assertEqual(self.records, [])
        self.env['CLAUDE_CODE_PROJECT_DIR_NAME'] = 'a' * 64
        self.assertEqual(self.run_entrypoint('claude').returncode, 0)

    def test_incoming_config_dir_is_overwritten_with_fixed_value(self):
        # 持ち主の判断（2026-11-05）: 入ってきた値が何でも、CLI には固定値だけが届く
        for value in (None, '/home/node/.claude/', '/tmp/other', ''):
            with self.subTest(value=value):
                if value is None:
                    self.env.pop('CLAUDE_CONFIG_DIR', None)
                else:
                    self.env['CLAUDE_CONFIG_DIR'] = value
                env = self.run_claude()
                self.assertEqual(env['CLAUDE_CONFIG_DIR'], FIXED_CLAUDE_CONFIG_DIR)

    def test_secrets_export_cannot_replace_the_values(self):
        export = self.fixture_mount_dir / 'export'
        (export / 'CLAUDE_CONFIG_DIR').write_text('/tmp/evil\n')
        (export / 'CLAUDE_CODE_PROJECT_DIR_NAME').write_text('evil\n')
        env = self.run_claude()
        self.assertEqual(env['CLAUDE_CONFIG_DIR'], FIXED_CLAUDE_CONFIG_DIR)
        self.assertEqual(env['CLAUDE_CODE_PROJECT_DIR_NAME'], VALID_PROJECT_DIR_NAME)
        result = self.run_entrypoint('claude')
        for name in ('CLAUDE_CONFIG_DIR', 'CLAUDE_CODE_PROJECT_DIR_NAME'):
            self.assertIn(f"secrets/export: '{name}' は既に環境変数に設定されています", result.stderr)


class AgentValidationTests(EntrypointCase):
    """v22: 起動する CLI は Claude Code だけ。CC_AGENT が claude 以外なら firewall の適用より前に止め、Codex を起動しない。"""

    def test_anything_but_claude_stops_before_firewall(self):
        for agent in ('codex', '', 'gemini', 'Codex', ' codex'):
            with self.subTest(agent=agent):
                result = self.run_entrypoint(agent)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('CC_AGENT', result.stderr)
                self.assertEqual(self.records, [], 'sudo も claude も呼ばない')

    def test_unset_agent_runs_claude(self):
        result = self.run_entrypoint()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('claude --permission-mode auto', self.records)

    def test_codex_only_fixed_values_are_gone(self):
        source = (ROOT / 'entrypoint.sh').read_text()
        for value in CODEX_ONLY_VALUES:
            with self.subTest(value=value):
                self.assertNotIn(value, source)


def volume_mounts(config_text, target):
    """compose config の出力から target への bind を [(source, read_only)] で返す（短縮形・長形式の両方）。"""
    found = []
    lines = config_text.splitlines()
    for index, line in enumerate(lines):
        short = re.match(r'^\s*-\s*["\']?([^\s"\']+?):' + re.escape(target) + r'(?::([^\s"\']+))?["\']?\s*$', line)
        if short:
            found.append((short.group(1), 'ro' in (short.group(2) or '').split(',')))
            continue
        if not re.match(r'^\s*target:\s*["\']?' + re.escape(target) + r'["\']?\s*$', line):
            continue
        # 長形式: target 行と同じ項目（字下げが target 以上の連続行、先頭の "- " 行まで）から source と read_only を読む。
        indent = len(line) - len(line.lstrip(' '))
        start = index
        while start > 0 and not re.match(r'^\s*-\s', lines[start]):
            start -= 1
        end = index + 1
        while end < len(lines) and (len(lines[end]) - len(lines[end].lstrip(' '))) >= indent \
                and not re.match(r'^\s*-\s', lines[end]):
            end += 1
        block = [re.sub(r'^(\s*)-\s', r'\1  ', l) for l in lines[start:end]]
        source = next((m.group(1) for l in block
                       if (m := re.match(r'^\s*source:\s*["\']?([^"\']+?)["\']?\s*$', l))), None)
        read_only = any(re.match(r'^\s*read_only:\s*true\s*$', l) for l in block)
        found.append((source, read_only))
    return found


class ComposeContractTests(EntrypointCase):
    """compose.yml の変数解決を実 provider の config で取り、その値を entrypoint に通す（正規表現の推測ではなく実解決）。"""

    KEYS = ('CC_AGENT', 'CC_CLAUDE_START_MODE', 'CC_CLAUDE_PERMISSION_MODE')

    def resolved(self, overrides):
        podman = shutil.which('podman')
        if podman is None:
            self.skipTest('podman が無いため compose の実解決を確認できない')
        # provider は bind source（~ 配下）を lstat するので、隔離 HOME に空の実体を置く。
        home = Path(self.env['HOME'])
        (home / '.claude').mkdir(parents=True, exist_ok=True)
        (home / '.claude.json').touch()
        env = {'PATH': os.environ['PATH'], 'HOME': self.env['HOME'], 'BUILD_CONTEXT_DIR': str(self.root),
               'CONTEXT': str(self.workspace), 'C3C_DIR': str(ROOT)}
        env.update(overrides)
        result = subprocess.run([podman, 'compose', '-f', str(ROOT / 'compose.yml'), '--env-file', '/dev/null', 'config'],
                                env=env, cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        values = {}
        for line in result.stdout.splitlines():
            match = re.match(r'^\s+(CC_AGENT|CC_CLAUDE_START_MODE|CC_CLAUDE_PERMISSION_MODE):\s*(.*?)\s*$', line)
            if match:
                value = match.group(2)
                if len(value) >= 2 and value[0] == value[-1] and value[0] in '\'"':
                    value = value[1:-1]
                values[match.group(1)] = value
        self.assertEqual(set(values), set(self.KEYS), result.stdout)
        return values

    def gitconfig_mounts(self, overrides):
        """#149: 実 provider の config で ~/.gitconfig の bind を (source, ro か) で取り出す。"""
        podman = shutil.which('podman')
        if podman is None:
            self.skipTest('podman が無いため compose の実解決を確認できない')
        home = Path(self.env['HOME'])
        (home / '.claude').mkdir(parents=True, exist_ok=True)
        (home / '.claude.json').touch()
        env = {'PATH': os.environ['PATH'], 'HOME': self.env['HOME'], 'BUILD_CONTEXT_DIR': str(self.root),
               'CONTEXT': str(self.workspace), 'C3C_DIR': str(ROOT)}
        env.update(overrides)
        result = subprocess.run([podman, 'compose', '-f', str(ROOT / 'compose.yml'), '--env-file', '/dev/null', 'config'],
                                env=env, cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        mounts = volume_mounts(result.stdout, '/home/node/.gitconfig')
        self.assertEqual(len(mounts), 1, result.stdout)
        return mounts[0]

    def compose_config(self, overrides):
        podman = shutil.which('podman')
        if podman is None:
            self.skipTest('podman が無いため compose の実解決を確認できない')
        home = Path(self.env['HOME'])
        (home / '.claude').mkdir(parents=True, exist_ok=True)
        (home / '.claude.json').touch()
        (home / '.claude' / '.claude.json').touch()
        env = {'PATH': os.environ['PATH'], 'HOME': self.env['HOME'], 'BUILD_CONTEXT_DIR': str(self.root),
               'CONTEXT': str(self.workspace), 'C3C_DIR': str(ROOT)}
        env.update(overrides)
        result = subprocess.run([podman, 'compose', '-f', str(ROOT / 'compose.yml'), '--env-file', '/dev/null', 'config'],
                                env=env, cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    @staticmethod
    def env_value(config_text, key):
        for line in config_text.splitlines():
            match = re.match(r'^\s+' + re.escape(key) + r':\s*(.*?)\s*$', line)
            if match:
                value = match.group(1)
                if len(value) >= 2 and value[0] == value[-1] and value[0] in '\'"':
                    value = value[1:-1]
                return value
        return None

    def test_project_dir_env_and_claude_json_mount(self):
        # #241: 名前は launcher の C3C_CLAUDE_PROJECT_DIR_NAME から渡す。CLAUDE_CONFIG_DIR は entrypoint.sh が確定し、
        # compose の environment には書かない（podman-compose がその値で volumes の ${CLAUDE_CONFIG_DIR:-~} を補間するため）。
        home = Path(self.env['HOME'])
        cfg = self.root / 'cfg'
        (cfg / '.claude').mkdir(parents=True)
        (cfg / '.claude.json').touch()
        (cfg / '.claude' / '.claude.json').touch()
        text = self.compose_config({'C3C_CLAUDE_PROJECT_DIR_NAME': 'proj-0123abcd', 'CLAUDE_CONFIG_DIR': str(cfg)})
        self.assertIsNone(self.env_value(text, 'CLAUDE_CONFIG_DIR'), text)
        self.assertEqual(self.env_value(text, 'CLAUDE_CODE_PROJECT_DIR_NAME'), 'proj-0123abcd', text)
        # 重ねマウント: 基点の .claude.json を /home/node/.claude/.claude.json にも rw で載せる（既存の bind は残す）
        self.assertEqual(volume_mounts(text, '/home/node/.claude/.claude.json'), [(str(cfg / '.claude.json'), False)], text)
        self.assertEqual(volume_mounts(text, '/home/node/.claude.json'), [(str(cfg / '.claude.json'), False)], text)
        # 未設定の名前は既定値を作らず空のまま entrypoint の検証に届く（`:-` ではなく `-`）
        unset = self.compose_config({})
        self.assertIn(self.env_value(unset, 'CLAUDE_CODE_PROJECT_DIR_NAME'), ('', None), unset)
        # provider は ~ を展開せずに出すことがある（podman-compose）ので、~ をこの HOME に読み替えて比べる
        def expand(mounts):
            return [(str(home) + src[1:] if src and src.startswith('~/') else src, ro) for src, ro in mounts]
        self.assertEqual(expand(volume_mounts(unset, '/home/node/.claude/.claude.json')), [(str(home / '.claude.json'), False)], unset)
        self.assertEqual(expand(volume_mounts(unset, '/home/node/.claude')), [(str(home / '.claude'), False)], unset)

    def test_volume_mounts_reads_short_and_long_forms(self):
        # podman-compose は短縮形、CI の Docker Compose は長形式で volume を出すので、両方を読めることを固定する。
        short = '    volumes:\n      - /a/b.gitconfig:/home/node/.gitconfig:ro\n      - /x:/workspace\n'
        long_form = ('    volumes:\n      - type: bind\n        source: /a/b.gitconfig\n'
                     '        target: /home/node/.gitconfig\n        read_only: true\n        bind: {}\n'
                     '      - type: bind\n        source: /x\n        target: /workspace\n        bind: {}\n')
        long_rw = long_form.replace('        read_only: true\n', '')
        self.assertEqual(volume_mounts(short, '/home/node/.gitconfig'), [('/a/b.gitconfig', True)])
        self.assertEqual(volume_mounts(long_form, '/home/node/.gitconfig'), [('/a/b.gitconfig', True)])
        self.assertEqual(volume_mounts(long_rw, '/home/node/.gitconfig'), [('/a/b.gitconfig', False)])

    def test_gitconfig_bind_source_comes_from_launcher_variable(self):
        source = self.root / 'bundled.gitconfig'
        source.touch()
        other = self.root / 'host.gitconfig'
        other.touch()
        self.assertEqual(self.gitconfig_mounts({'C3C_GITCONFIG_SOURCE': str(source), 'GITCONFIG_FILE': str(other)}),
                         (str(source), True))
        # launcher を通さない展開（GITCONFIG_FILE だけ）は既定値のまま。bind 元は launcher だけが決める。
        self.assertEqual(self.gitconfig_mounts({'GITCONFIG_FILE': str(other)}), ('/dev/null', True))

    def test_unset_defaults_reach_entrypoint_as_claude_run(self):
        values = self.resolved({})
        self.assertEqual(values, {'CC_AGENT': 'claude', 'CC_CLAUDE_START_MODE': 'run', 'CC_CLAUDE_PERMISSION_MODE': 'auto'})
        result = self.run_entrypoint(values['CC_AGENT'], claude_mode=values['CC_CLAUDE_START_MODE'],
                                     permission_mode=values['CC_CLAUDE_PERMISSION_MODE'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('claude --permission-mode auto', self.records)

    def test_explicit_bypass_reaches_entrypoint_as_bypass_permissions(self):
        # #278: launcher が export した bypass が compose の解決で auto に化けず、bypassPermissions の argv まで届く。
        values = self.resolved({'CC_CLAUDE_PERMISSION_MODE': 'bypass'})
        self.assertEqual(values['CC_CLAUDE_PERMISSION_MODE'], 'bypass', values)
        result = self.run_entrypoint(values['CC_AGENT'], claude_mode=values['CC_CLAUDE_START_MODE'],
                                     permission_mode=values['CC_CLAUDE_PERMISSION_MODE'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('claude --permission-mode bypassPermissions', self.records)

    def test_explicit_empty_or_unknown_values_are_not_defaulted_and_are_rejected(self):
        cases = {
            'empty claude mode': ({'CC_CLAUDE_START_MODE': ''}, 'CC_CLAUDE_START_MODE', ''),
            'unknown claude mode': ({'CC_CLAUDE_START_MODE': 'verify'}, 'CC_CLAUDE_START_MODE', 'verify'),
            'empty permission mode': ({'CC_CLAUDE_PERMISSION_MODE': ''}, 'CC_CLAUDE_PERMISSION_MODE', ''),
            'unknown permission mode': ({'CC_CLAUDE_PERMISSION_MODE': 'yes'}, 'CC_CLAUDE_PERMISSION_MODE', 'yes'),
        }
        for label, (overrides, key, expected) in cases.items():
            with self.subTest(case=label):
                values = self.resolved(overrides)
                self.assertEqual(values[key], expected, values)
                result = self.run_entrypoint(values['CC_AGENT'], claude_mode=values.get('CC_CLAUDE_START_MODE'),
                                             permission_mode=values.get('CC_CLAUDE_PERMISSION_MODE'))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(key, result.stderr)
                self.assertEqual(self.records, [])

    def test_shell_cc_agent_does_not_reach_compose(self):
        # v22: compose.yml の CC_AGENT は補間しない固定値。シェル環境に何があっても claude に解決し、Claude の argv まで届く。
        for value in ('codex', '', 'gemini'):
            with self.subTest(value=value):
                values = self.resolved({'CC_AGENT': value})
                self.assertEqual(values['CC_AGENT'], 'claude', values)
                result = self.run_entrypoint(values['CC_AGENT'], permission_mode=values['CC_CLAUDE_PERMISSION_MODE'])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('claude --permission-mode auto', self.records)

    def test_no_codex_env_keys(self):
        # v22: v21 の Codex の経路の環境変数（CC_CODEX_START_MODE・CC_CODEX_READ_ONLY）は compose から渡さない。
        config = self.compose_config({'CC_CODEX_START_MODE': 'preflight', 'CC_CODEX_READ_ONLY': '1'})
        for key in ('CC_CODEX_START_MODE', 'CC_CODEX_READ_ONLY'):
            with self.subTest(key=key):
                self.assertIsNone(self.env_value(config, key), config)

    def test_no_codex_approval_mount(self):
        # v22: v21 の Codex の MCP 承認記録のマウントは無い（シェル環境に CODEX_MCP_APPROVAL_FILE があっても）。
        approval = self.root / 'codex-approved.json'
        approval.write_text('{}\n')
        config = self.compose_config({'CODEX_MCP_APPROVAL_FILE': str(approval)})
        self.assertEqual(volume_mounts(config, '/etc/c3c/codex-mcp-approved.json'), [], config)
        self.assertNotIn('codex-mcp-approved', config)


class SecretIsolationTests(EntrypointCase):
    def test_secrets_cannot_replace_fixed_values_but_general_secrets_pass(self):
        # secrets/export/ の HOME・PATH・CLAUDE_CONFIG_DIR は「既に設定済み」でスキップされ、Claude には届かない。
        # ほかの名前（MCP_TOKEN）は環境変数として届く。
        export = self.fixture_mount_dir / 'export'
        (export / 'HOME').write_text('/tmp/evil-home\n')
        (export / 'PATH').write_text('/tmp/evil-bin\n')
        (export / 'CLAUDE_CONFIG_DIR').write_text('/tmp/evil-config\n')
        (export / 'MCP_TOKEN').write_text('tok\n')
        result = self.run_entrypoint('claude')
        self.assertEqual(result.returncode, 0, result.stderr)
        env = self.claude_env()
        self.assertEqual(env['HOME'], self.env['HOME'])
        self.assertEqual(env['PATH'], self.env['PATH'])
        self.assertEqual(env['CLAUDE_CONFIG_DIR'], FIXED_CLAUDE_CONFIG_DIR)
        self.assertEqual(env['MCP_TOKEN'], 'tok')
        for name in ('HOME', 'PATH', 'CLAUDE_CONFIG_DIR'):
            self.assertIn(f"'{name}' は既に環境変数に設定されています", result.stderr)


class BundledBwrapPathTests(EntrypointCase):
    """#145・#152: Codex 同梱 bubblewrap の選択は起動口 codex-launcher.sh が担う（tests/test_codex_launcher.py）。
    entrypoint.sh は Claude Code の PATH を変えず、同梱 bubblewrap の固定リンクにも依らない。"""

    def test_claude_path_is_unchanged_and_does_not_need_bundled_bwrap(self):
        self.assertNotIn('codex-bwrap', (ROOT / 'entrypoint.sh').read_text())
        result = self.run_entrypoint('claude')
        self.assertEqual(result.returncode, 0, result.stderr)
        env_line = next(r for r in self.records if r.startswith('claude-env'))
        self.assertTrue(env_line.endswith(' PATH=' + self.env['PATH']), env_line)

if __name__ == '__main__':
    unittest.main()
