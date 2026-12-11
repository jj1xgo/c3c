#!/usr/bin/env python3
"""`--agent codex` の launcher 経路（c3c 第1段階 Task 2）の回帰試験。

実物の launcher（`c3c`）を隔離 HOME・fixture project・fake podman/compose で起動する。実 Podman・実 network・
実ユーザー設定には触れない。preflight の protocol は fake compose が fixture を返し、人間確認は専用 PTY で行う。
compose.codex-preflight.yml と codex-mcp-audit.py は実アセットを runner へコピーして使う。
"""

import fcntl
import json
import os
from pathlib import Path
import pty
import shutil
import subprocess
import sys
import tempfile
import termios
import time
import unittest

REPO = Path(__file__).resolve().parents[1]
# codex-version.txt の fixture 値（#150 から審査は Codex の版に依存しない）。
SUPPORTED = '0.156.0'
PREFLIGHT_OVERRIDE = 'compose.codex-preflight.yml'
LABEL = 'io.c3c.codex-audit-protocol'
HASH_A = 'a' * 64
HASH_B = 'b' * 64

# 実 Podman の代わり。状態ファイルで image の有無・label・preflight の応答を切り替え、全呼び出しを記録する。
PODMAN = '''#!/usr/bin/env python3
import json, os, re, sys, time
state_path = %r
root = os.path.dirname(state_path)
with open(state_path) as handle:
    state = json.load(handle)
args = sys.argv[1:]
if args[:1] == ['--remote=false']:
    args = args[1:]
try:
    stdin = os.readlink('/proc/self/fd/0')
except OSError:
    stdin = '?'
record = {'args': args, 'stdin': stdin,
          'env': {k: os.environ.get(k) for k in ('CC_AGENT', 'CC_CODEX_START_MODE', 'CC_CODEX_READ_ONLY',
                                                  'CODEX_MCP_APPROVAL_FILE', 'MCP_APPROVAL_FILE', 'CODEX_DIR',
                                                  'C3C_CODEX_PLUGINS_SOURCE', 'CC_CLAUDE_START_MODE',
                                                  'CLAUDE_PROJECT_APPROVAL_FILE', 'CC_CLAUDE_PERMISSION_MODE', 'C3C_IMAGE_REF',
                                                  'C3C_LAUNCH_IDENTITY_FILE')},
          'plugins_mountpoint': os.path.isdir(os.path.join(os.environ.get('CODEX_DIR') or '/nonexistent',
                                                           'plugins', 'cache'))}
# #281: 本起動（検査用の override の無い compose run）に渡った起動の身元情報のファイルを、その時点で読んで残す。
is_preflight = any(a.endswith('compose.codex-preflight.yml') for a in args)
if args[:1] == ['compose'] and 'run' in args and not is_preflight and os.environ.get('C3C_LAUNCH_IDENTITY_FILE'):
    identity_path = os.environ['C3C_LAUNCH_IDENTITY_FILE']
    record['identity'] = {'exists': os.path.isfile(identity_path)}
    if record['identity']['exists']:
        record['identity']['mode'] = oct(os.stat(identity_path).st_mode & 0o777)
        with open(identity_path, 'rb') as handle:
            record['identity']['content'] = handle.read().decode('utf-8', 'replace')
with open(os.path.join(root, 'calls'), 'a') as out:
    out.write(json.dumps(record) + '\\n')
def save():
    with open(state_path, 'w') as handle:
        json.dump(state, handle)
def change_during_preflight():
    # #281: 検査用コンテナの間に .c3c が変わる場面。modify は 1 行足し、restore は別の中身を書いてから元に戻す。
    if state.get('modify_on_preflight'):
        with open(state['modify_on_preflight'], 'a') as handle:
            handle.write('# changed during launch\\n')
    if state.get('restore_on_preflight'):
        with open(state['restore_on_preflight'], 'rb') as handle:
            original = handle.read()
        with open(state['restore_on_preflight'], 'wb') as handle:
            handle.write(b'# changed during launch\\n')
        with open(state['restore_on_preflight'], 'wb') as handle:
            handle.write(original)
    # swap は symlink を別の先へ張り替えてから元の先へ戻す（new は新しい symlink で、mv は元の symlink を名前の変更で戻す）。
    swap = state.get('swap_on_preflight')
    if swap:
        link, other = swap['link'], swap['other']
        original = os.readlink(link)
        if swap['how'] == 'mv':
            os.rename(link, link + '.saved')
            os.symlink(other, link)
            os.unlink(link)
            os.rename(link + '.saved', link)
        else:
            os.symlink(other, link + '.tmp')
            os.replace(link + '.tmp', link)
            os.symlink(original, link + '.tmp')
            os.replace(link + '.tmp', link)
    # rename_swap はディレクトリを、名前の変更で中身の違うディレクトリと入れ替えてから元に戻す。
    rename_swap = state.get('rename_swap_on_preflight')
    if rename_swap:
        directory, other = rename_swap['dir'], rename_swap['other']
        os.rename(directory, directory + '.saved')
        os.rename(other, directory)
        os.rename(directory, other)
        os.rename(directory + '.saved', directory)
    if state.get('touch_on_preflight'):
        open(state['touch_on_preflight'], 'w').close()
head = ' '.join(args[:2])
if head == 'images --all':
    print('[]')
elif head == 'image exists':
    sys.exit(0 if state.get('image_exists') else 1)
elif head == 'image inspect':
    if not state.get('image_exists'):
        sys.exit(125)
    fmt = args[args.index('--format') + 1] if '--format' in args else ''
    if '{{.Id}}' in fmt:
        # #278・#281: 本起動をイメージの ID に固定する inspect。format の {{...}} を 1 つずつ値に置き換えて出すので、
        # 実装が format から label を落とすと、その値も出ない。
        if state.get('pin_inspect_rc'):
            sys.exit(state['pin_inspect_rc'])
        if 'pin_output' in state:
            sys.stdout.write(state['pin_output'])
            sys.exit(0)
        def pin_value(token):
            if token == '.Id':
                return state.get('image_id', 'ab' * 32)
            if 'io.c3c.claude-permission-mode-support' in token:
                return state.get('pinned_label', state.get('permission_mode_support', '1'))
            if 'io.c3c.image-layout' in token:
                return state.get('pinned_layout', state.get('layout', '3'))
            if 'io.c3c.claude-managed-settings' in token:
                return state.get('pinned_managed', state.get('managed', '1'))
            return ''
        print(re.sub(r'[{][{](.*?)[}][}]', lambda m: pin_value(m.group(1).strip()), fmt))
    elif 'io.c3c.image-layout' in fmt:
        print(state.get('layout', '3'))
    elif 'io.c3c.claude-managed-settings' in fmt:
        print(state.get('managed', '1'))
    elif 'io.c3c.claude-permission-mode-support' in fmt:
        print(state.get('permission_mode_support', '1'))
    elif 'io.c3c.claude-project-audit-protocol' in fmt:
        print(state.get('claude_label', ''))
    elif 'io.c3c.codex-audit-protocol' in fmt:
        print(state.get('label', ''))
    elif 'ipv6-support' in fmt:
        print('1')
    elif 'io.c3c.build-epoch' in fmt:
        # #248: 既定は呼ばれた時点（新しいイメージ）。state['build_epoch'] で古さを作る。
        print(state.get('build_epoch', int(time.time())))
    else:
        print('')
elif head.startswith('ps '):
    print('[]')
elif args[:1] == ['pull']:
    sys.exit(state.get('pull_rc', 0))
elif args[:1] == ['compose']:
    verb = next((a for a in args if a in ('build', 'run')), None)
    if verb == 'build':
        state['image_exists'] = True
        state['label'] = state.get('build_label', '2')
        state['build_epoch'] = int(time.time())
        state['layout'] = state.get('build_layout', '3')
        state['managed'] = state.get('build_managed', '1')
        state['claude_label'] = state.get('build_claude_label', '1')
        save()
    elif verb == 'run' and any(a.endswith('compose.codex-preflight.yml') for a in args):
        change_during_preflight()
        spec = state.get('claude_preflight' if os.environ.get('CC_AGENT') == 'claude' else 'preflight', {})
        sys.stdout.write(spec.get('stdout', ''))
        sys.stdout.flush()
        sys.stderr.write(spec.get('stderr', 'INFO: preflight log line\\n'))
        sys.stderr.flush()
        sys.exit(spec.get('rc', 0))
elif args[:1] in (['rmi'], ['network'], ['image']):
    pass
else:
    print('想定外の podman 呼び出し: ' + repr(args), file=sys.stderr)
    sys.exit(125)
'''

CURL = '''#!/bin/sh
while [ "$#" -gt 0 ]; do
  if [ "$1" = --output ]; then
    printf '%s\\n' '{"web":["192.0.2.0/24"],"api":[],"git":[]}' > "$2"
    exit 0
  fi
  shift
done
exit 2
'''


def server(**fields):
    base = {'name': 'a', 'command': 'x', 'args': [], 'cwd': None, 'env_keys': [], 'env_vars': [], 'environment_id': None}
    base.update(fields)
    return base


def protocol(hash_value=HASH_A, count=None, servers=None, protocol_version=2, extra=None):
    if servers is None:
        servers = [server(name='alpha', command='python3', args=['server.py', '--flag'], cwd='/workspace',
                          env_keys=['API_KEY'], env_vars=['HOME', {'name': 'TOKEN', 'source': 'local'}])]
    doc = {'protocol_version': protocol_version, 'hash': hash_value,
           'count': len(servers) if count is None else count, 'servers': servers}
    doc.update(extra or {})
    return json.dumps(doc, ensure_ascii=False) + '\n'


# #281: 起動の身元情報の .c3c の指紋の参照のコマンド（README「起動の身元情報」と同じもの。$1 は .c3c のパス）。
# 期待値は c3c の実装を使わず、このコマンドで出す。
REFERENCE_FINGERPRINT = r'''cd "$1" && [ -z "$(find -L . -type l)" ] && { find . -type l -print0 | LC_ALL=C sort -z | xargs -0 -r -I{} sh -c 'printf "%s -> " "$1"; readlink -f -- "$1"' sh {}; find -L . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum; } | sha256sum'''
# 空の .c3c の指紋（計画者が参照のコマンドで出した値。sha256sum が空の入力に出す 1 行の sha256）。
EMPTY_C3C_FINGERPRINT = 'abcfa6a9d4df344d1781bc2560b5e4cdcae08b39ed303063535e7e1e926a304a'
IDENTITY_KEYS = ['version', 'image_id', 'project_name', 'project_config_sha256']


def reference_fingerprint(conf_dir, env):
    """参照のコマンドを試験と同じ環境（PATH）で実行し、(終了コード, 先頭の欄) を返す。"""
    result = subprocess.run(['bash', '-o', 'pipefail', '-c', REFERENCE_FINGERPRINT, 'sh', str(conf_dir)],
                            env=env, capture_output=True, text=True)
    return result.returncode, result.stdout.split(' ', 1)[0]


class LaunchCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cc-codex-launch-', dir='/tmp')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        (self.home / '.claude').mkdir(parents=True)
        (self.home / '.claude.json').write_text('{}')
        self.codex_dir = self.root / 'codex-home'
        self.codex_dir.mkdir(mode=0o700)
        self.proj = self.root / 'proj'
        self.conf = self.proj / '.c3c'
        self.conf.mkdir(parents=True)
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\n')
        (self.conf / 'codex-version.txt').write_text(SUPPORTED + '\n')
        (self.conf / 'node-version.txt').write_text('22\n')
        self.tmpdir = self.root / 'tmp'
        self.tmpdir.mkdir()
        # 実 launcher と実アセット（compose.codex-preflight.yml・codex-mcp-audit.py を含む）を runner へコピーする。
        self.runner = self.root / 'runner'
        self.runner.mkdir()
        for source in REPO.iterdir():
            if source.is_file() and not source.name.startswith('.'):
                shutil.copy2(source, self.runner / source.name)
        self.assertTrue((self.runner / PREFLIGHT_OVERRIDE).is_file(), '固定 preflight override が同梱されていない')
        self.assertTrue((self.runner / 'codex-mcp-audit.py').is_file(), '審査 helper が同梱されていない')
        self.launcher = self.runner / 'c3c'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.state_path = self.root / 'state.json'
        (self.bin / 'podman').write_text(PODMAN % str(self.state_path))
        (self.bin / 'podman').chmod(0o755)
        (self.bin / 'curl').write_text(CURL)
        (self.bin / 'curl').chmod(0o755)
        self.state = {'image_exists': True, 'label': '2', 'preflight': {'stdout': protocol()}}
        self.env = {'PATH': str(self.bin) + ':' + os.environ['PATH'], 'HOME': str(self.home),
                    'TMPDIR': str(self.tmpdir), 'PYTHONDONTWRITEBYTECODE': '1', 'LC_ALL': 'C.UTF-8'}
        self.store = self.home / '.local/state/c3c/mcp-approvals'

    def project_name(self):
        """既存 Bash のキー算出を独立した期待値として使う（tests/test_project_images.py と同じ流儀）。"""
        func = self.launcher.read_text().split('compute_project_name() {', 1)[1].split('\n}', 1)[0]
        result = subprocess.run(['bash', '-c', 'WORKING_DIR=$1\ncompute_project_name() {' + func + '\n}\n'
                                 'compute_project_name\nprintf %s "$PROJECT_NAME"', '_', str(self.proj)],
                                capture_output=True, check=True)
        return os.fsdecode(result.stdout)

    def record_path(self):
        return self.store / 'codex' / self.project_name() / 'project-config.json'

    def approve(self, hash_value=HASH_A):
        """前回のホスト承認を再現する（launcher が書く正本と同じ形）。"""
        record = self.record_path()
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({'protocol_version': 2, 'hash': hash_value}, separators=(',', ':')) + '\n')
        return record

    def run_launcher(self, *args, answer=None, tty=False, env_extra=None, cwd=None):
        """launcher を隔離環境で起動する。tty=True なら専用 PTY を制御端末にし、answer を /dev/tty へ流す。"""
        self.state_path.write_text(json.dumps(self.state))
        (self.root / 'calls').write_text('')
        env = dict(self.env, **(env_extra or {}))
        command = ['bash', str(self.launcher), *args]
        if tty:
            master, slave = pty.openpty()

            def preexec():
                os.setsid()
                fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

            proc = subprocess.Popen(command, cwd=cwd or self.root, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    preexec_fn=preexec, pass_fds=(slave,))
            os.close(slave)
            os.write(master, (answer + '\n').encode() if answer is not None else b'\x04')
            try:
                stdout, stderr = proc.communicate(timeout=90)
            finally:
                os.close(master)
            result = subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)
        else:
            result = subprocess.run(command, cwd=cwd or self.root, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, timeout=90, start_new_session=True)
        self.calls = [json.loads(line) for line in (self.root / 'calls').read_text().splitlines()]
        self.state = json.loads(self.state_path.read_text())
        return result

    def compose_calls(self, verb=None):
        calls = [c for c in self.calls if c['args'][:1] == ['compose']]
        if verb:
            calls = [c for c in calls if verb in c['args']]
        return calls

    def preflight_calls(self):
        return [c for c in self.compose_calls('run') if any(a.endswith(PREFLIGHT_OVERRIDE) for a in c['args'])]

    def main_runs(self):
        return [c for c in self.compose_calls('run') if not any(a.endswith(PREFLIGHT_OVERRIDE) for a in c['args'])]

    def assert_no_containers(self):
        self.assertEqual(self.compose_calls(), [], [c['args'] for c in self.calls])

    def snapshot(self, path):
        entries = []
        for item in sorted(path.rglob('*')):
            stat = item.lstat()
            entries.append((str(item), stat.st_mode, stat.st_size, stat.st_mtime_ns))
        return entries


class ParserTests(LaunchCase):
    def test_invalid_agent_options_exit_2_without_touching_podman(self):
        cases = {
            'missing value': ['--agent'],
            'missing value before option': ['--agent', '--check'],
            'unknown value': ['--agent', 'gemini'],
            'empty value': ['--agent', ''],
            'empty equals value': ['--agent='],
            'repeated': ['--agent', 'codex', '--agent', 'codex'],
            'repeated mixed': ['--agent=claude', '--agent', 'codex'],
            'read-only with claude': ['--agent', 'claude', '--read-only'],
            'read-only default': ['--read-only'],
            'repeated read-only': ['--agent', 'codex', '--read-only', '--read-only'],
            'clean with agent': ['--agent', 'codex', '--clean'],
            'clean project with agent': ['--clean', '--agent', 'codex'],
            'clean-missing with agent': ['--check', '--clean-missing', '--agent', 'codex'],
        }
        before = self.snapshot(self.home)
        for label, args in cases.items():
            with self.subTest(case=label):
                result = self.run_launcher(*args, str(self.proj))
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertEqual(self.calls, [])
                self.assertEqual(self.snapshot(self.home), before)

    def test_help_documents_agent_and_read_only(self):
        result = self.run_launcher('--help')
        self.assertEqual(result.returncode, 0)
        self.assertIn('--agent', result.stdout)
        self.assertIn('--read-only', result.stdout)


class ExplicitClaudeTests(LaunchCase):
    def test_explicit_claude_forms_keep_existing_argv_and_never_preflight(self):
        # 無指定は記憶か初回選択（tests/test_c3c_launch.py）。ここは Claude 固定の 3 表記を検証する。
        for args in (['claude'], ['--agent', 'claude'], ['--agent=claude']):
            with self.subTest(args=args):
                result = self.run_launcher(*args, str(self.proj))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.preflight_calls(), [])
                (run,) = self.main_runs()
                self.assertEqual(run['args'][-3:], ['run', '--rm', 'claude-auth-workspace'])
                self.assertNotIn('-T', run['args'])
                self.assertEqual(run['env']['CC_AGENT'], 'claude')
                self.assertIsNone(run['env']['CODEX_MCP_APPROVAL_FILE'] or None)
                self.assertFalse(any(a.endswith(PREFLIGHT_OVERRIDE) for a in run['args']))
                self.assertEqual(len(self.compose_calls()), 1)

    def test_env_file_and_shell_cannot_select_agent_or_replace_ledger(self):
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nCC_AGENT=codex\nCC_CODEX_START_MODE=preflight\n'
                                       f'CC_CODEX_READ_ONLY=1\nCODEX_MCP_APPROVAL_FILE=/etc/passwd\n'
                                       f'MCP_APPROVAL_STORE={self.root}/evil\n')
        result = self.run_launcher('claude', str(self.proj), env_extra={'CC_AGENT': 'codex', 'CC_CODEX_READ_ONLY': '1',
                                                                        'CODEX_MCP_APPROVAL_FILE': '/etc/passwd'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.preflight_calls(), [])
        (run,) = self.main_runs()
        self.assertEqual(run['env']['CC_AGENT'], 'claude')
        self.assertIn(run['env']['CC_CODEX_READ_ONLY'], (None, '0'))
        self.assertIn(run['env']['CODEX_MCP_APPROVAL_FILE'], (None, ''))
        for key in ('CC_AGENT', 'CC_CODEX_START_MODE', 'CC_CODEX_READ_ONLY', 'CODEX_MCP_APPROVAL_FILE', 'MCP_APPROVAL_STORE'):
            self.assertIn(f'キー {key} は c3c が解釈しない', result.stdout + result.stderr)


class CodexStaticGuardTests(LaunchCase):
    def test_codex_requires_codex_dir(self):
        (self.conf / 'env').write_text('')
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('CODEX_DIR', result.stderr)
        self.assert_no_containers()
        check = self.run_launcher('--check', '--agent', 'codex', str(self.proj))
        self.assertNotEqual(check.returncode, 0)
        self.assertIn('CODEX_DIR', check.stdout)
        self.assert_no_containers()

    def test_codex_version_file_is_diagnosed_statically(self):
        self.approve()
        # missing は同梱 default に倒れて起動できる。#150 から固定版・latest はどれも版を理由に止めない。
        # 空ファイルだけが明示 opt-out で止まる。
        for label, content, ok in (('missing', None, True), ('empty', '\n', False), ('other pin', '0.157.0\n', True),
                                   ('old pin', '0.155.1\n', True), ('future pin', '9.9.9\n', True),
                                   ('latest', 'latest\n', True), ('bundled', SUPPORTED + '\n', True),
                                   ('bad format', 'foo\n', False), ('short pin', '0.156\n', False)):
            with self.subTest(case=label):
                path = self.conf / 'codex-version.txt'
                if content is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_text(content)
                result = self.run_launcher('--agent', 'codex', str(self.proj))
                if ok:
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(len(self.main_runs()), 1)
                    self.assertNotIn('対応版', result.stderr)
                    self.assertNotIn('WARNING: ' + str(path), result.stderr)
                    if content is not None:
                        check = self.run_launcher('--check', '--agent', 'codex', str(self.proj))
                        self.assertIn(f'[OK]   Codex 版指定: {content.strip()}（採用元: project）', check.stdout)
                    if label == 'missing':
                        self.assertIn('Codex 版: latest（採用元: 同梱 default）', result.stderr)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('codex-version.txt', result.stderr)
                    self.assert_no_containers()

    def test_codex_does_not_fall_back_to_claude_on_failure(self):
        (self.conf / 'env').write_text('')
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.main_runs(), [])


class ImageLabelTests(LaunchCase):
    def test_four_build_combinations_inspect_label_before_any_container_run(self):
        self.approve()
        for exists, build, expect_builds in ((False, False, 1), (False, True, 1), (True, False, 0), (True, True, 1)):
            with self.subTest(exists=exists, build=build):
                self.state = {'image_exists': exists, 'label': '2', 'build_label': '2', 'preflight': {'stdout': protocol()}}
                args = (['-b'] if build else []) + ['--agent', 'codex', str(self.proj)]
                result = self.run_launcher(*args)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(len(self.compose_calls('build')), expect_builds)
                self.assertEqual(len(self.preflight_calls()), 1)
                self.assertEqual(len(self.main_runs()), 1)
                # #281: 本起動を固定する ID の inspect（{{.Id}}）は label の照合でなく、Codex の検査用コンテナの後に
                # 走るので、label の inspect と分けて数える。
                order = [('build' if 'build' in c['args']
                          else 'pin' if c['args'][:2] == ['image', 'inspect'] and '{{.Id}}' in c['args']
                          else 'inspect' if c['args'][:2] == ['image', 'inspect']
                          else 'run' if 'run' in c['args'] else 'other') for c in self.calls]
                self.assertLess(max(i for i, o in enumerate(order) if o == 'inspect'),
                                min(i for i, o in enumerate(order) if o == 'run'))
                if expect_builds:
                    self.assertLess(order.index('build'), max(i for i, o in enumerate(order) if o == 'inspect'))

    def test_absent_image_pulls_base_once_and_builds_once(self):
        # #248: Codex の経路でも、イメージが無いときは compose の build の前にベースを 1 回だけ取り直す。
        self.approve()
        self.state = {'image_exists': False, 'label': '2', 'build_label': '2', 'preflight': {'stdout': protocol()}}
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        pulls = [c for c in self.calls if c['args'][:1] == ['pull']]
        self.assertEqual([c['args'] for c in pulls], [['pull', 'docker.io/library/debian:stable']])
        self.assertEqual(len(self.compose_calls('build')), 1)
        self.assertEqual(len(self.main_runs()), 1)

    def test_missing_or_unknown_label_blocks_preflight_and_run(self):
        for label in ('', '1', 'yes'):
            with self.subTest(label=label):
                self.state = {'image_exists': True, 'label': label, 'preflight': {'stdout': protocol()}}
                result = self.run_launcher('--agent', 'codex', str(self.proj))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('-b', result.stderr)
                self.assert_no_containers()

    def test_build_that_yields_unsupported_label_is_not_run(self):
        self.state = {'image_exists': False, 'build_label': '', 'preflight': {'stdout': protocol()}}
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(self.compose_calls('build')), 1)
        self.assertEqual(self.compose_calls('run'), [])

    def test_claude_path_ignores_codex_label(self):
        self.state = {'image_exists': True, 'label': '', 'preflight': {'stdout': protocol()}}
        result = self.run_launcher('claude', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.main_runs()), 1)


class PreflightTests(LaunchCase):
    def test_preflight_is_non_tty_with_fixed_mode_and_devnull_stdin(self):
        self.approve()
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (pre,) = self.preflight_calls()
        self.assertIn('-T', pre['args'])
        self.assertEqual(pre['stdin'], '/dev/null')
        self.assertEqual(pre['env']['CC_AGENT'], 'codex')
        self.assertEqual(pre['env']['CC_CODEX_START_MODE'], 'preflight')
        self.assertEqual(pre['env']['CC_CODEX_READ_ONLY'], '0')
        self.assertEqual(pre['env']['CODEX_DIR'], str(self.codex_dir))
        self.assertIn('--env-file', pre['args'])
        (run,) = self.main_runs()
        self.assertEqual(run['env']['CC_CODEX_START_MODE'], 'run')
        self.assertEqual(run['env']['CC_AGENT'], 'codex')
        self.assertLess(self.calls.index(pre), self.calls.index(run))
        # override は compose.yml の後ろに積む（同じ service の上書き）。
        idx = [i for i, a in enumerate(pre['args']) if a == '-f']
        self.assertTrue(pre['args'][idx[0] + 1].endswith('compose.yml'))
        self.assertTrue(any(pre['args'][i + 1].endswith(PREFLIGHT_OVERRIDE) for i in idx[1:]))
        # #281: 本起動はビルドの後に読んだイメージの ID に固定する。Codex の検査用コンテナは固定の前に走るので名前で起動する。
        self.assertFalse(any(x.endswith('compose.image-pin.yml') for x in pre['args']), pre['args'])
        self.assertEqual(pre['env']['C3C_IMAGE_REF'], '')
        self.assertEqual(sum(x.endswith('compose.image-pin.yml') for x in run['args']), 1, run['args'])
        self.assertEqual(run['env']['C3C_IMAGE_REF'], 'ab' * 32)

    def test_read_only_flag_reaches_preflight_and_run(self):
        self.approve()
        result = self.run_launcher('--agent', 'codex', '--read-only', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (pre,) = self.preflight_calls()
        (run,) = self.main_runs()
        self.assertEqual(pre['env']['CC_CODEX_READ_ONLY'], '1')
        self.assertEqual(run['env']['CC_CODEX_READ_ONLY'], '1')

    def test_preflight_failure_or_malformed_protocol_blocks_run_and_writes_nothing(self):
        valid = protocol()
        cases = {
            'nonzero': {'stdout': valid, 'rc': 3},
            'empty': {'stdout': ''},
            'prefix log': {'stdout': 'INFO: leaked log\n' + valid},
            'two documents': {'stdout': valid + valid},
            'list': {'stdout': '[]\n'},
            'protocol 1': {'stdout': protocol(protocol_version=1)},
            'codex_version present': {'stdout': protocol(extra={'codex_version': SUPPORTED})},
            'short hash': {'stdout': protocol(hash_value='a' * 63)},
            'uppercase hash': {'stdout': protocol(hash_value='A' * 64)},
            'count mismatch': {'stdout': protocol(count=2)},
            'count negative': {'stdout': protocol(count=-1, servers=[])},
            'missing servers': {'stdout': json.dumps({'protocol_version': 2, 'hash': HASH_A, 'count': 0}) + '\n'},
            'extra key': {'stdout': protocol(servers=[], extra={'raw': 'x'})},
            'server missing field': {'stdout': protocol(servers=[{'name': 'a', 'command': 'x'}])},
            'server env values': {'stdout': protocol(servers=[server(env_keys=['K'], env={'K': 'v'})])},
            'server without environment_id': {'stdout': protocol(servers=[{k: v for k, v in server().items() if k != 'environment_id'}])},
            'environment_id int': {'stdout': protocol(servers=[server(environment_id=1)])},
            'unknown env_vars source': {'stdout': protocol(servers=[server(env_vars=[{'name': 'K', 'source': 'cloud'}])])},
            'env_vars source int': {'stdout': protocol(servers=[server(env_vars=[{'name': 'K', 'source': 1}])])},
            'env_vars unknown key': {'stdout': protocol(servers=[server(env_vars=[{'name': 'K', 'default': 'x'}])])},
            'bool protocol': {'stdout': protocol(protocol_version=True)},
        }
        for label, spec in cases.items():
            with self.subTest(case=label):
                self.state = {'image_exists': True, 'label': '2', 'preflight': spec}
                result = self.run_launcher('--agent', 'codex', str(self.proj))
                self.assertNotEqual(result.returncode, 0, label)
                self.assertEqual(len(self.preflight_calls()), 1)
                self.assertEqual(self.main_runs(), [])
                self.assertFalse(self.store.exists())
                self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_preflight_temp_files_are_owner_only_even_under_permissive_umask(self):
        # launcher が呼ぶ python3 を薄い wrapper で包み、検証後に protocol/summary の実モードを記録する
        # （一時 dir は直後に削除されるため、外から観測できる唯一の時点）。umask 022 で起動する。
        modes = self.root / 'modes'
        (self.bin / 'python3').write_text(f'''#!/bin/bash
"{sys.executable}" "$@"
rc=$?
if [[ "${{1:-}}" == -I && "${{2:-}}" == - && "${{4:-}}" == */summary ]]; then
  stat -c '%n %a' "$3" "$4" >> "{modes}" 2>&1 || echo "stat failed" >> "{modes}"
  stat -c '%n %a' "$(dirname "$4")" >> "{modes}" 2>&1
fi
exit $rc
''')
        (self.bin / 'python3').chmod(0o755)
        self.approve()
        self.state_path.write_text(json.dumps(self.state))
        (self.root / 'calls').write_text('')
        result = subprocess.run(['bash', str(self.launcher), '--agent', 'codex', str(self.proj)], cwd=self.root,
                                env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90,
                                start_new_session=True, preexec_fn=lambda: os.umask(0o022))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        recorded = modes.read_text().splitlines()
        self.assertEqual(len(recorded), 3, recorded)
        self.assertTrue(recorded[0].endswith('/protocol 600'), recorded)
        self.assertTrue(recorded[1].endswith('/summary 600'), recorded)
        self.assertTrue(recorded[2].endswith(' 700'), recorded)
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_preflight_stderr_is_not_treated_as_protocol(self):
        self.approve()
        self.state['preflight'] = {'stdout': protocol(), 'stderr': '{"protocol_version":1}\nWARNING: firewall\n'}
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.main_runs()), 1)


class ApprovalTests(LaunchCase):
    def test_each_server_and_approval_question_have_separate_lines(self):
        first = json.loads(protocol())['servers'][0]
        second = dict(first, name='beta', command='node', args=['other.js'], environment_id='remote-1')
        self.state['preflight'] = {'stdout': protocol(servers=[first, second])}
        result = self.run_launcher('--agent', 'codex', str(self.proj), tty=True, answer='n')
        self.assertEqual(result.returncode, 1)
        lines = result.stderr.splitlines()
        shown = [s for s in lines if s.startswith('  - ')]
        self.assertEqual(len(shown), 2)
        self.assertIn('environment: remote-1', shown[1])
        self.assertNotIn('environment:', shown[0])
        self.assertTrue(any('.codex/config.toml' in s for s in lines))
        self.assertTrue(any(s.startswith('これらの MCP') for s in lines))
        self.assertEqual(self.main_runs(), [])

    def expected_record(self, hash_value):
        return json.dumps({'protocol_version': 2, 'hash': hash_value}, separators=(',', ':')) + '\n'

    def test_first_run_prompts_on_tty_and_records_approval(self):
        result = self.run_launcher('--agent', 'codex', str(self.proj), tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('alpha', result.stderr)
        self.assertIn('python3 server.py --flag', result.stderr)
        self.assertNotIn('API_KEY=', result.stderr)
        record = self.record_path()
        self.assertTrue(record.is_file())
        self.assertEqual(json.loads(record.read_text()), {'protocol_version': 2, 'hash': HASH_A})
        self.assertEqual(record.name, 'project-config.json')
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.assertEqual(record.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(record.parent.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o700)
        self.assertEqual([p.name for p in record.parent.iterdir()], [record.name])
        (run,) = self.main_runs()
        self.assertEqual(run['env']['CODEX_MCP_APPROVAL_FILE'], str(record))
        self.assertIn(run['env']['MCP_APPROVAL_FILE'], (None, ''))
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_same_hash_skips_prompt_without_tty(self):
        first = self.run_launcher('--agent', 'codex', str(self.proj), tty=True, answer='y')
        self.assertEqual(first.returncode, 0, first.stderr)
        record = self.record_path()
        before = record.read_bytes(), record.stat().st_mtime_ns
        second = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(len(self.main_runs()), 1)
        self.assertNotIn('[y/N]', second.stderr)
        self.assertEqual((record.read_bytes(), record.stat().st_mtime_ns), before)

    def test_changed_hash_prompts_again_and_rejection_keeps_old_record(self):
        first = self.run_launcher('--agent', 'codex', str(self.proj), tty=True, answer='y')
        self.assertEqual(first.returncode, 0, first.stderr)
        record = self.record_path()
        old = record.read_bytes()
        self.state['preflight'] = {'stdout': protocol(hash_value=HASH_B)}
        rejected = self.run_launcher('--agent', 'codex', str(self.proj), tty=True, answer='n')
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn('[y/N]', rejected.stderr)
        self.assertIn('前回', rejected.stderr)
        self.assertEqual(self.main_runs(), [])
        self.assertEqual(record.read_bytes(), old)
        accepted = self.run_launcher('--agent', 'codex', str(self.proj), tty=True, answer='yes')
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(json.loads(record.read_text())['hash'], HASH_B)
        self.assertEqual(len(self.main_runs()), 1)

    def test_no_tty_or_eof_never_launches_codex(self):
        for label, kwargs in (('no tty', {}), ('eof', {'tty': True, 'answer': None})):
            with self.subTest(case=label):
                result = self.run_launcher('--agent', 'codex', str(self.proj), **kwargs)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.main_runs(), [])
                self.assertFalse(self.record_path().exists())
                self.assertNotIn('コンテナ内', result.stderr)
                self.assertNotIn('/dev/tty:', result.stderr)

    def test_zero_servers_is_approved_without_prompt_and_still_verified(self):
        empty_hash = 'e' * 64
        self.state['preflight'] = {'stdout': protocol(hash_value=empty_hash, servers=[])}
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('[y/N]', result.stderr)
        record = self.record_path()
        self.assertEqual(json.loads(record.read_text())['hash'], empty_hash)
        (run,) = self.main_runs()
        self.assertEqual(run['env']['CODEX_MCP_APPROVAL_FILE'], str(record))
        # 空定義から定義ありへ変わると改めて確認する。
        self.state['preflight'] = {'stdout': protocol()}
        changed = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertNotEqual(changed.returncode, 0)
        self.assertEqual(self.main_runs(), [])

    def test_corrupt_or_foreign_record_requires_reconfirmation(self):
        record = self.record_path()
        record.parent.mkdir(parents=True)
        for content in ('', HASH_A + '\n', '{"protocol_version":1,"codex_version":"0.156.0","hash":"%s"}\n' % HASH_A,
                        '{"protocol_version":2,"codex_version":"0.156.0","hash":"%s"}\n' % HASH_A,
                        json.dumps({'protocol_version': 2, 'hash': HASH_B})):
            with self.subTest(content=content[:20]):
                record.write_text(content)
                result = self.run_launcher('--agent', 'codex', str(self.proj))
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.main_runs(), [])

    def test_prompt_strips_control_characters_from_display(self):
        servers = [server(name='al\x1bpha', command='py\x07thon3', args=['s\x08.py'], cwd='/work\x08space',
                          env_keys=['K\x1bEY'], env_vars=['H\x07OME', {'name': 'T\x00OK', 'source': 'local'}])]
        self.state['preflight'] = {'stdout': protocol(servers=servers)}
        result = self.run_launcher('--agent', 'codex', str(self.proj), tty=True, answer='n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('alpha: python3 s.py', result.stderr)
        self.assertIn('TOK[local]', result.stderr)
        for char in ('\x1b', '\x07', '\x08', '\x00'):
            self.assertNotIn(char, result.stderr)

    def test_old_versioned_record_is_ignored_and_clean_removes_it(self):
        old = self.store / 'codex' / self.project_name() / '0.156.0.json'
        old.parent.mkdir(parents=True)
        old.write_text('{"protocol_version":1,"codex_version":"0.156.0","hash":"%s"}\n' % HASH_A)
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertNotEqual(result.returncode, 0, '旧記録では承認済みにならない')
        self.assertIn('[y/N]', result.stderr)
        self.assertEqual(self.main_runs(), [])
        clean = self.run_launcher('--clean', str(self.proj))
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertFalse(old.parent.exists())

    def test_claude_gate_is_not_used_for_codex(self):
        (self.proj / '.mcp.json').write_text(json.dumps({'mcpServers': {'claude-only': {'command': 'evil'}}}))
        self.state['preflight'] = {'stdout': protocol(hash_value='e' * 64, servers=[])}
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('claude-only', result.stderr)
        (run,) = self.main_runs()
        self.assertIn(run['env']['MCP_APPROVAL_FILE'], (None, ''))
        self.assertFalse((self.store / self.project_name()).exists())


class CheckAndCleanTests(LaunchCase):
    def test_check_codex_is_static_and_reports_not_run(self):
        record = self.record_path()
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps({'protocol_version': 2, 'hash': HASH_A}) + '\n')
        before_proj, before_home = self.snapshot(self.proj), self.snapshot(self.home)
        result = self.run_launcher('--check', '--agent', 'codex', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_no_containers()
        self.assertEqual(self.snapshot(self.proj), before_proj)
        self.assertEqual(self.snapshot(self.home), before_home)
        self.assertIn('not run', result.stdout)
        self.assertNotIn('承認済み', result.stdout)
        self.assertIn(LABEL, result.stdout)

    def test_check_codex_reports_old_image_and_missing_record(self):
        self.state = {'image_exists': True, 'label': ''}
        result = self.run_launcher('--check', '--agent', 'codex', str(self.proj))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('結果: FAIL', result.stdout)
        self.assertIn(LABEL + '=なし', result.stdout)
        self.assertIn('-b', result.stdout)
        self.assert_no_containers()
        self.state = {'image_exists': False}
        result = self.run_launcher('--check', '--agent', 'codex', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('明示', result.stdout)
        self.assert_no_containers()

    def test_check_record_format_is_validated_as_one_strict_json_document(self):
        record = self.record_path()
        record.parent.mkdir(parents=True)
        valid = json.dumps({'protocol_version': 2, 'hash': HASH_A}, separators=(',', ':')) + '\n'
        bad = {
            'garbage before': 'garbage\n' + valid,
            'garbage after': valid + 'garbage\n',
            'two documents': valid + valid,
            'duplicate key': '{"protocol_version":2,"hash":"%s","hash":"%s"}\n' % ('0' * 64, HASH_A),
            'protocol 1': valid.replace('"protocol_version":2,', '"protocol_version":1,'),
            'old shape': '{"protocol_version":2,"codex_version":"0.156.0","hash":"%s"}\n' % HASH_A,
            'protocol 2.0': valid.replace('"protocol_version":2,', '"protocol_version":2.0,'),
            'protocol true': valid.replace('"protocol_version":2,', '"protocol_version":true,'),
            'uppercase hash': valid.replace(HASH_A, HASH_A.upper()),
            'short hash': valid.replace(HASH_A, HASH_A[:-1]),
            'extra key': valid.replace('}\n', ',"servers":[]}\n'),
            'missing key': '{"protocol_version":2}\n',
            'nan': valid.replace('"protocol_version":2,', '"protocol_version":NaN,'),
        }
        for label, content in bad.items():
            with self.subTest(case=label):
                record.write_text(content)
                result = self.run_launcher('--check', '--agent', 'codex', str(self.proj))
                self.assertNotIn('形式 OK', result.stdout, label)
                self.assertIn('形式が不正', result.stdout, label)
                self.assertIn('結果: WARN', result.stdout, label)
                self.assert_no_containers()
        record.write_text(valid)
        result = self.run_launcher('--check', '--agent', 'codex', str(self.proj))
        self.assertIn('形式 OK', result.stdout)
        self.assertNotIn('形式が不正', result.stdout)
        # 空白の違いは JSON として同じ文書なので静的診断では OK（通常起動は完全一致で再確認する）。
        record.write_text(json.dumps({'protocol_version': 2, 'hash': HASH_A}, indent=1))
        result = self.run_launcher('--check', '--agent', 'codex', str(self.proj))
        self.assertIn('形式 OK', result.stdout)

    def claude_gate_hash(self):
        jq = shutil.which('jq')
        if jq is None:
            self.skipTest('jq がないため Claude ゲートの承認記録を再現できない')
        canonical = subprocess.run([jq, '-S', '-c', '[(.mcpServers // {}) | to_entries[] | select(.value.command != null)]',
                                    str(self.proj / '.mcp.json')], capture_output=True, text=True, check=True).stdout
        return __import__('hashlib').sha256(canonical.encode()).hexdigest()

    def test_check_codex_does_not_mix_claude_gate_diagnostics(self):
        (self.proj / '.mcp.json').write_text(json.dumps({'mcpServers': {'claude-only': {'command': 'evil', 'args': ['x']}}}))
        self.store.mkdir(parents=True)
        claude_record = self.store / self.project_name()
        claude_record.write_text(self.claude_gate_hash())
        for state, claude_text in (('approved', 'stdio 型サーバー承認済み'), ('pending', '未承認/変更あり'), ('parsefail', '解析に失敗')):
            with self.subTest(state=state):
                if state == 'pending':
                    claude_record.unlink()
                elif state == 'parsefail':
                    (self.proj / '.mcp.json').write_text('{broken')
                claude = self.run_launcher('--check', str(self.proj))
                self.assertIn(claude_text, claude.stdout, state)
                self.assertNotIn(LABEL, claude.stdout)
                codex = self.run_launcher('--check', '--agent', 'codex', str(self.proj))
                self.assertEqual(codex.returncode, 0, codex.stdout + codex.stderr)
                self.assertNotIn('MCP監査ゲート', codex.stdout, state)
                self.assertNotIn(claude_text, codex.stdout, state)
                self.assertNotIn('claude-only', codex.stdout, state)
                self.assertIn('.mcp.json', codex.stdout, state)
                self.assert_no_containers()

    def test_check_default_claude_output_has_no_codex_diagnostics(self):
        result = self.run_launcher('--check', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(LABEL, result.stdout)
        self.assertNotIn('not run', result.stdout)

    def test_clean_project_removes_both_agents_all_versions_and_keeps_others(self):
        name = self.project_name()
        mine = self.store / 'codex' / name
        mine.mkdir(parents=True)
        (mine / '0.156.0.json').write_text('{}')
        (mine / '0.150.0.json').write_text('{}')
        (self.store / name).write_text(HASH_A)
        other = self.store / 'codex' / 'other-project-12345678'
        other.mkdir(parents=True)
        (other / '0.156.0.json').write_text('{}')
        (self.store / 'other-project-12345678').write_text(HASH_B)
        result = self.run_launcher('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(mine.exists())
        self.assertFalse((self.store / name).exists())
        self.assertTrue((other / '0.156.0.json').exists())
        self.assertTrue((self.store / 'other-project-12345678').exists())

    def test_clean_all_removes_store(self):
        mine = self.store / 'codex' / self.project_name()
        mine.mkdir(parents=True)
        (mine / '0.156.0.json').write_text('{}')
        result = self.run_launcher('--clean')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.store.exists())


class HostPluginsTests(LaunchCase):
    def test_host_plugins_override_reaches_build_preflight_and_run_after_mountpoint(self):
        (self.home / '.codex/plugins/cache/mk/p/1.0').mkdir(parents=True)
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nCODEX_HOST_PLUGINS=1\n')
        self.approve()
        self.state['image_exists'] = False
        result = self.run_launcher('--agent', 'codex', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        source = str((self.home / '.codex/plugins/cache').resolve())
        builds, pres, runs = self.compose_calls('build'), self.preflight_calls(), self.main_runs()
        self.assertEqual((len(builds), len(pres), len(runs)), (1, 1, 1))
        for call in (*builds, *pres, *runs):
            self.assertTrue(any(a.endswith('compose.codex-plugins.yml') for a in call['args']), call['args'])
            self.assertEqual(call['env']['C3C_CODEX_PLUGINS_SOURCE'], source)
        for call in (*pres, *runs):
            self.assertTrue(call['plugins_mountpoint'], 'preflight / 本起動の時点でマウント先が無い')

    def test_without_opt_in_codex_path_has_no_override(self):
        self.approve()
        result = self.run_launcher('--agent', 'codex', str(self.proj),
                                   env_extra={'C3C_CODEX_PLUGINS_SOURCE': '/tmp/injected'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for call in self.compose_calls():
            self.assertFalse(any(a.endswith('compose.codex-plugins.yml') for a in call['args']), call['args'])
            self.assertIsNone(call['env']['C3C_CODEX_PLUGINS_SOURCE'])
            self.assertFalse(call['plugins_mountpoint'])

    def test_duplicate_leading_slashes_in_home_cannot_hide_source_overlap(self):
        source = self.home / '.codex/plugins/cache'
        source.mkdir(parents=True)
        (self.conf / 'env').write_text(f'CODEX_DIR={source.parent}\nCODEX_HOST_PLUGINS=1\n')
        for mode in ('claude', '--check'):
            with self.subTest(mode=mode):
                result = self.run_launcher(mode, str(self.proj), env_extra={'HOME': '/' + str(self.home)})
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('重なり', result.stdout + result.stderr)
                self.assert_no_containers()

    def test_duplicate_leading_slashes_in_home_export_canonical_source(self):
        source = self.home / '.codex/plugins/cache'
        source.mkdir(parents=True)
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nCODEX_HOST_PLUGINS=1\n')
        result = self.run_launcher('claude', str(self.proj), env_extra={'HOME': '/' + str(self.home)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.compose_calls())
        for call in self.compose_calls():
            self.assertEqual(call['env']['C3C_CODEX_PLUGINS_SOURCE'], str(source))

    def test_duplicate_leading_slashes_in_other_rw_mount_still_warn(self):
        (self.home / '.codex/plugins/cache').mkdir(parents=True)
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nCODEX_HOST_PLUGINS=1\n')
        for mode in ('claude', '--check'):
            with self.subTest(mode=mode):
                result = self.run_launcher(mode, str(self.proj),
                                           env_extra={'EXTRA_MOUNT': '/' + str(self.home)})
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('WARNING: CODEX_HOST_PLUGINS の source', result.stdout + result.stderr)


class LaunchIdentityPreflightTests(LaunchCase):
    """#281: 起動の身元情報は本起動だけに渡し、起動の途中で .c3c が変わったら指紋を null にする。"""

    def launch_codex(self):
        self.approve()
        return self.run_launcher('--agent', 'codex', str(self.proj))

    def main_identity(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertTrue(run['env']['C3C_LAUNCH_IDENTITY_FILE'], result.stderr)
        self.assertTrue(run['identity']['exists'], run)
        return json.loads(run['identity']['content'])

    def test_preflights_get_no_identity(self):
        # 検査用コンテナに渡らないことだけを見る（本起動に渡ることは、ほかの試験が見る）。
        result = self.launch_codex()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (pre,) = self.preflight_calls()
        self.assertFalse(pre['env']['C3C_LAUNCH_IDENTITY_FILE'], pre)
        # ゲートありの Claude の検査用コンテナ（対象 0 件の protocol は記録なしで通る）。
        (self.proj / '.claude').mkdir()
        (self.proj / '.claude' / 'settings.json').write_text('{"hooks": {}}')
        gate = json.dumps({'protocol_version': 1, 'hash': HASH_A, 'count': 0, 'lines': []}) + '\n'
        self.state.update({'claude_label': '1', 'claude_preflight': {'stdout': gate}})
        result = self.run_launcher('--agent', 'claude', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (pre,) = self.preflight_calls()
        self.assertEqual(pre['env']['CC_AGENT'], 'claude')
        self.assertFalse(pre['env']['C3C_LAUNCH_IDENTITY_FILE'], pre)

    def test_identity_fingerprint_null_when_c3c_changes_during_launch(self):
        (self.conf / 'packages.txt').write_text('htop\n')
        self.state['modify_on_preflight'] = str(self.conf / 'packages.txt')
        result = self.launch_codex()
        doc = self.main_identity(result)
        self.assertIsNone(doc['project_config_sha256'])
        self.assertEqual(doc['image_id'], 'ab' * 32)
        self.assertIn('WARNING: .c3c が起動の途中で変わりました', result.stderr)

    def test_identity_fingerprint_null_when_c3c_changed_and_restored(self):
        # .c3c/env は Codex の起動に要る CODEX_DIR を残し、TZ=UTC の 1 行を足す。刻みを越えるため 0.1 秒待つ。
        env_file = self.conf / 'env'
        env_file.write_text(env_file.read_text() + 'TZ=UTC\n')
        time.sleep(0.1)
        before = reference_fingerprint(self.conf, self.env)
        self.assertEqual(before[0], 0)
        self.state['restore_on_preflight'] = str(env_file)
        result = self.launch_codex()
        self.assertEqual(reference_fingerprint(self.conf, self.env), before)
        doc = self.main_identity(result)
        self.assertIsNone(doc['project_config_sha256'])
        self.assertIn('WARNING: .c3c が起動の途中で変わりました', result.stderr)

    def link_conf(self):
        """.c3c をプロジェクトの中の conf-a への symlink にし、中身の違う conf-b を並べる（conf-b の env は TZ を足す）。"""
        real, other = self.proj / 'conf-a', self.proj / 'conf-b'
        shutil.move(str(self.conf), str(real))
        self.conf.symlink_to('conf-a')
        shutil.copytree(real, other)
        (other / 'env').write_text((real / 'env').read_text() + 'TZ=UTC\n')
        return real, other

    def assert_swap_detected(self, swap, target=None):
        for how in ('new', 'mv'):
            with self.subTest(how=how):
                before = reference_fingerprint(target or self.conf, self.env)
                self.assertEqual(before[0], 0)
                self.state['swap_on_preflight'] = dict(swap, how=how)
                result = self.launch_codex()
                self.assertEqual(reference_fingerprint(target or self.conf, self.env), before)
                doc = self.main_identity(result)
                self.assertIsNone(doc['project_config_sha256'])
                self.assertIn('WARNING: .c3c が起動の途中で変わりました', result.stderr)

    def test_identity_fingerprint_null_when_c3c_link_swapped_and_restored(self):
        # .c3c 自体が symlink のとき、起動の途中で張り替えて戻すと、中の項目は変わらなくても指紋を null にする。
        _, other = self.link_conf()
        self.assert_swap_detected({'link': str(self.conf), 'other': other.name})

    def test_identity_fingerprint_null_when_intermediate_link_swapped_and_restored(self):
        # 2 段の symlink（.c3c -> hop -> ../proj/conf-a）の途中の段を張り替えて戻しても見分ける。
        _, other = self.link_conf()
        self.conf.unlink()
        self.conf.symlink_to('hop')
        (self.proj / 'hop').symlink_to('../proj/conf-a')
        self.assert_swap_detected({'link': str(self.proj / 'hop'), 'other': '../proj/' + other.name})

    def test_identity_fingerprint_null_when_project_link_swapped_and_restored(self):
        # プロジェクトを symlink のパスで起動したとき（WORKING_DIR は pwd -L）、そのパスの途中の symlink を張り替えて戻す。
        shutil.copytree(self.proj, self.root / 'proj2', symlinks=True)
        env2 = self.root / 'proj2' / '.c3c' / 'env'
        env2.write_text(env2.read_text() + 'TZ=UTC\n')
        link = self.root / 'plink'
        link.symlink_to('proj')
        self.proj = link  # 承認記録と launcher の引数を、symlink のパスのプロジェクト名にする
        self.assert_swap_detected({'link': str(link), 'other': 'proj2'}, target=link / '.c3c')

    def link_env(self):
        """.c3c/env を、プロジェクト直下の hop を通した env-a への symlink にし（.c3c/env -> ../hop、hop -> env-a）、
        TZ を足した env-b を並べる。"""
        real, other = self.proj / 'env-a', self.proj / 'env-b'
        shutil.move(str(self.conf / 'env'), str(real))
        other.write_text(real.read_text() + 'TZ=UTC\n')
        (self.proj / 'hop').symlink_to('env-a')
        (self.conf / 'env').symlink_to('../hop')

    def test_identity_fingerprint_null_when_link_beyond_c3c_swapped_and_restored(self):
        # .c3c の中の symlink の先の途中の段（.c3c の外の hop）を張り替えて戻しても見分ける（PR 後レビューの Codex I1）。
        self.link_env()
        self.assert_swap_detected({'link': str(self.proj / 'hop'), 'other': 'env-b'})

    def test_identity_fingerprint_null_when_dir_beyond_c3c_swapped_and_restored(self):
        # .c3c/env -> ../conf/env の conf を、名前の変更で中身の違うディレクトリと入れ替えて戻しても見分ける。
        conf, other = self.proj / 'conf', self.proj / 'conf-b'
        conf.mkdir()
        other.mkdir()
        shutil.move(str(self.conf / 'env'), str(conf / 'env'))
        (other / 'env').write_text((conf / 'env').read_text() + 'TZ=UTC\n')
        (self.conf / 'env').symlink_to('../conf/env')
        before = reference_fingerprint(self.conf, self.env)
        self.assertEqual(before[0], 0)
        self.state['rename_swap_on_preflight'] = {'dir': str(conf), 'other': str(other)}
        result = self.launch_codex()
        self.assertEqual(reference_fingerprint(self.conf, self.env), before)
        doc = self.main_identity(result)
        self.assertIsNone(doc['project_config_sha256'])
        self.assertIn('WARNING: .c3c が起動の途中で変わりました', result.stderr)

    def test_identity_fingerprint_null_when_link_inside_linked_dir_swapped_and_restored(self):
        # symlink にしたディレクトリの中の symlink（.c3c/extra -> ../shared、shared/data -> ../hop2、hop2 -> data-a）の先の段を
        # 張り替えて戻しても見分ける（.c3c の直下に無い symlink も、辿って届くものは数える）。
        shared = self.proj / 'shared'
        shared.mkdir()
        (self.proj / 'data-a').write_text('a\n')
        (self.proj / 'data-b').write_text('b\n')
        (self.proj / 'hop2').symlink_to('data-a')
        (shared / 'data').symlink_to('../hop2')
        (self.conf / 'extra').symlink_to('../shared')
        self.assert_swap_detected({'link': str(self.proj / 'hop2'), 'other': 'data-b'})

    def test_identity_fingerprint_kept_when_project_root_gets_new_file_with_env_link(self):
        # .c3c の中の symlink の先がプロジェクト直下を通っても、プロジェクト直下にファイルができただけなら指紋を出す
        # （プロジェクトのディレクトリは道筋で ctime を数えない）。
        self.link_env()
        expected = reference_fingerprint(self.conf, self.env)
        self.assertEqual(expected[0], 0)
        self.state['touch_on_preflight'] = str(self.proj / 'new-file')
        result = self.launch_codex()
        doc = self.main_identity(result)
        self.assertEqual(doc['project_config_sha256'], expected[1])
        self.assertNotIn('起動の途中で変わりました', result.stderr)

    def test_identity_fingerprint_kept_when_project_root_gets_new_file(self):
        # プロジェクト直下に起動の途中でファイルができても（プロジェクトのディレクトリの ctime が進む）、.c3c が同じなら
        # 指紋を出す。.c3c が実体のときと symlink のときの両方で見る。
        for linked in (False, True):
            with self.subTest(linked=linked):
                if linked:
                    self.link_conf()
                expected = reference_fingerprint(self.conf, self.env)
                self.assertEqual(expected[0], 0)
                self.state['touch_on_preflight'] = str(self.proj / f'new-file-{linked}')
                result = self.launch_codex()
                doc = self.main_identity(result)
                self.assertEqual(doc['project_config_sha256'], expected[1])
                self.assertNotIn('起動の途中で変わりました', result.stderr)


if __name__ == '__main__':
    unittest.main()
