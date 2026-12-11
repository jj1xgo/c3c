#!/usr/bin/env python3
"""`c3c` 入口（c3c 第2a段階 Task 1・Task 2）の launcher 経路の回帰試験。

tests/test_codex_launch.py と同じ方式（隔離 HOME・fixture project・fake podman/compose・専用 PTY）で本物の
`c3c`（通常ファイル。旧 `claude-container` は削除済み）を起動する。実 Podman・実ユーザー設定・認証には触れない。
旧名 `claude-container` は fixture 外部の bin に置いた symlink（→ runner/c3c）としてだけ検証し、配布ツリーには
再作成しない。fixture は symlink を保ったまま runner へコピーする。

契約は計画の第4節「2a の利用者向け契約」と「記憶の形式と更新」。
"""

import fcntl
import itertools
import json
import os
from pathlib import Path
import pty
import re
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import termios
import time
import unittest

from test_codex_launch import EMPTY_C3C_FINGERPRINT, IDENTITY_KEYS, reference_fingerprint

REPO = Path(__file__).resolve().parents[1]
SUPPORTED = '0.156.0'
PREFLIGHT_OVERRIDE = 'compose.codex-preflight.yml'
HASH_A = 'a' * 64
# Claude の通常起動（既存イメージ、-b なし）で c3c が podman image exists を呼ぶ回数。変更前の c3c（8cd1b5e）で数えた値。
# 別のガードの変更で回数が変わったら、ここも数え直す（#243 の判定が呼び直していないことを見るための値）。
IMAGE_EXISTS_CALLS_CLAUDE_LAUNCH = 3

# 実 Podman の代わり。状態ファイルで image の有無・label・preflight の応答・本 run と build の終了コードを
# 切り替え、全呼び出しを記録する（旧 suite の fake に run_rc / build_rc を足したもの）。
PODMAN = '''#!/usr/bin/env python3
import json, os, re, signal, sys, time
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
          'env': {k: os.environ.get(k) for k in ('CC_AGENT', 'CC_CODEX_START_MODE', 'CC_CODEX_READ_ONLY', 'CC_CLAUDE_PERMISSION_MODE', 'C3C_IMAGE_REF',
                                                  'CODEX_MCP_APPROVAL_FILE', 'MCP_APPROVAL_FILE', 'CODEX_DIR',
                                                  'CONTEXT', 'C3C_DIR', 'ASSET_HASH', 'BASE_IMAGE', 'CODEX_CACHEBUST', 'COPILOT_CACHEBUST',
                                                  'C3C_GITCONFIG_SOURCE', 'GITCONFIG_FILE', 'C3C_LAUNCH_IDENTITY_FILE', 'TZ')}}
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
def rewrite_launcher():
    # 実行中の c3c を同じ inode のまま書き換える（セルフホストでコンテナの中から c3c を直す場面）。
    # 3 行目の前に行を足すので、bash が古い版の続きのバイト位置から読むと別の行の途中に当たる。
    target = state.get('rewrite_launcher')
    if not target:
        return
    with open(target, 'r+b') as handle:
        data = handle.read()
        cut = data.index(b'\\n', data.index(b'\\n') + 1) + 1
        handle.seek(0)
        handle.write(data[:cut] + b'# rewritten while running\\n' * 20 + data[cut:])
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
        if state.get('managed_inspect_rc'):
            sys.exit(state['managed_inspect_rc'])
        print(state.get('managed', '1'))
    elif 'io.c3c.claude-permission-mode-support' in fmt:
        if state.get('permission_mode_inspect_rc'):
            sys.exit(state['permission_mode_inspect_rc'])
        print(state.get('permission_mode_support', '1'))
    elif 'io.c3c.codex-audit-protocol' in fmt:
        print(state.get('label', ''))
    elif 'ipv6-support' in fmt:
        print('1')
    elif 'io.c3c.build-epoch' in fmt:
        # #248: 既定は呼ばれた時点（新しいイメージ）。state['build_epoch'] で古さを作る。
        print(state.get('build_epoch', int(time.time())))
    elif 'io.c3c.base-image' in fmt:
        print(state.get('base_image_label', ''))
    else:
        print('')
elif head.startswith('ps '):
    print('[]')
elif args[:1] == ['pull']:
    sys.exit(state.get('pull_rc', 0))
elif args[:1] == ['compose']:
    verb = next((a for a in args if a in ('build', 'run')), None)
    if verb == 'build':
        rewrite_launcher()
        rc = state.get('build_rc', 0)
        if rc:
            sys.exit(rc)
        state['image_exists'] = True
        state['label'] = state.get('build_label', '2')
        state['build_epoch'] = int(time.time())
        state['layout'] = state.get('build_layout', '3')
        state['managed'] = state.get('build_managed', '1')
        state['permission_mode_support'] = state.get('build_permission_mode_support', '1')
        save()
    elif verb == 'run' and any(a.endswith('compose.codex-preflight.yml') for a in args):
        spec = state.get('preflight', {})
        sys.stdout.write(spec.get('stdout', ''))
        sys.stdout.flush()
        sys.stderr.write(spec.get('stderr', 'INFO: preflight log line\\n'))
        sys.stderr.flush()
        sys.exit(spec.get('rc', 0))
    elif verb == 'run':
        rewrite_launcher()
        if state.get('swap_store_on_run'):
            # #281: 本起動の間に置き場の launch-identity を symlink に差し替える（実体は名前を変えて残す）。リンク先には
            # launcher（親の bash）の PID の名前のファイルを置き、後始末がリンクを辿って消さないかを見る。
            spec = state['swap_store_on_run']
            os.rename(spec['store'], spec['store'] + '.moved')
            os.symlink(spec['outside'], spec['store'])
            decoy = os.path.join(spec['outside'], spec['project'], 'launch.' + str(os.getppid()) + '.decoy')
            os.makedirs(os.path.dirname(decoy), exist_ok=True)
            open(decoy, 'w').close()
        if state.get('signal_parent'):
            # #281: 本起動の間に launcher（親の bash）が信号を受けた場面。
            os.kill(os.getppid(), getattr(signal, 'SIG' + state['signal_parent']))
            if state.get('run_linger'):
                # 信号の後も本起動の子が残る形。その間に launcher（親）がいなくなったら、何秒後かを書く（残れば null）。
                ppid, start, gone = os.getppid(), time.perf_counter(), None
                while time.perf_counter() - start < state['run_linger']:
                    if os.getppid() != ppid:
                        gone = round(time.perf_counter() - start, 3)
                        break
                    time.sleep(0.005)
                with open(state['linger_out'], 'w') as handle:
                    json.dump({'launcher_gone_after': gone}, handle)
        if state.get('signal_group'):
            # #281: 端末を閉じた場面。launcher のプロセスグループに信号が少しの間を空けて 2 回届く
            # （実機では対話シェルの SIGHUP と、カーネルの SIGHUP が約 0.1ms の間で届いた）。
            # sender が podman なら、偽の podman がその信号を無視して自分で送り、送り終えたら終わる（子が残る形）。
            # sender が helper なら、プロセスグループの外の helper が送り、偽の podman は 1 回目で死ぬ
            # （子が先に死に、2 回目が launcher の後始末の途中に当たりうる形）。
            spec = state['signal_group']
            sigs = [getattr(signal, 'SIG' + name) for name in spec['signals']]
            if spec['sender'] == 'helper':
                import subprocess
                subprocess.Popen([sys.executable, '-I', spec['helper'], str(os.getpgrp()), *spec['signals'],
                                  str(spec['gap'])], start_new_session=True)
                time.sleep(30)
            for sig in sigs:
                signal.signal(sig, signal.SIG_IGN)
            os.killpg(os.getpgrp(), sigs[0])
            start = time.perf_counter()
            while time.perf_counter() - start < spec['gap']:
                pass
            os.killpg(os.getpgrp(), sigs[1])
        sys.exit(state.get('run_rc', 0))
elif args[:1] in (['rmi'], ['network'], ['image']):
    pass
else:
    print('想定外の podman 呼び出し: ' + repr(args), file=sys.stderr)
    sys.exit(125)
'''

# #281: 本起動の子（偽の podman）の外から、launcher のプロセスグループに信号を間を空けて 2 回送る。
# 引数: プロセスグループの ID、1 回目と 2 回目の信号の名前、間隔（秒）。
# launcher が本起動の間に受けた信号の終了コード（README「起動の身元情報」。INT は冒頭の trap と同じ 1）。
SIGNAL_EXIT = {'HUP': 129, 'TERM': 143, 'INT': 1}

SIGNAL_HELPER = '''import os, signal, sys, time
pgid, first, second, gap = int(sys.argv[1]), sys.argv[2], sys.argv[3], float(sys.argv[4])
time.sleep(0.1)
os.killpg(pgid, getattr(signal, 'SIG' + first))
start = time.perf_counter()
while time.perf_counter() - start < gap:
    pass
try:
    os.killpg(pgid, getattr(signal, 'SIG' + second))
except ProcessLookupError:
    pass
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


def protocol(hash_value=HASH_A, servers=None):
    if servers is None:
        servers = [{'name': 'alpha', 'command': 'python3', 'args': ['server.py'], 'cwd': '/workspace',
                    'env_keys': [], 'env_vars': [], 'environment_id': None}]
    doc = {'protocol_version': 2, 'hash': hash_value, 'count': len(servers), 'servers': servers}
    return json.dumps(doc, ensure_ascii=False) + '\n'


def copy_tree_keeping_symlinks(source_dir, dest_dir):
    for source in source_dir.iterdir():
        if source.name.startswith('.'):
            continue
        dest = dest_dir / source.name
        if source.is_symlink():
            os.symlink(os.readlink(source), dest)
        elif source.is_file():
            shutil.copy2(source, dest)


class LaunchCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cc-c3c-launch-', dir='/tmp')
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
        self.runner = self.root / 'runner'
        self.runner.mkdir()
        copy_tree_keeping_symlinks(REPO, self.runner)
        self.launcher = self.runner / 'c3c'
        self.c3c = self.launcher
        # 旧名の外部 symlink（配布ツリーの外）。旧 alias・PATH が残る利用側の呼び出しを表す。
        self.legacy_link = self.root / 'legacy-bin' / 'claude-container'
        self.legacy_link.parent.mkdir()
        self.legacy_link.symlink_to(Path('..') / 'runner' / 'c3c')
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
        self.state_dir = self.home / '.local/state/c3c'
        self.pref_dir = self.state_dir / 'agent-preferences'
        self.store = self.state_dir / 'mcp-approvals'

    # --- fixture helpers -------------------------------------------------

    def project_name(self, path=None):
        func = self.launcher.read_text().split('compute_project_name() {', 1)[1].split('\n}', 1)[0]
        result = subprocess.run(['bash', '-c', 'WORKING_DIR=$1\ncompute_project_name() {' + func + '\n}\n'
                                 'compute_project_name\nprintf %s "$PROJECT_NAME"', '_', str(path or self.proj)],
                                capture_output=True, check=True)
        return os.fsdecode(result.stdout)

    def approve_codex(self, hash_value=HASH_A):
        record = self.store / 'codex' / self.project_name() / 'project-config.json'
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({'protocol_version': 2, 'hash': hash_value}, separators=(',', ':')) + '\n')
        return record

    def pref_key(self, path=None):
        result = subprocess.run([sys.executable, '-I', str(self.runner / 'agent-preference.py'), 'key', str(path or self.proj)],
                                capture_output=True, text=True, check=True)
        return result.stdout.strip()

    def pref_file(self, path=None):
        return self.pref_dir / (self.pref_key(path) + '.json')

    def set_pref(self, agent, path=None, raw=None):
        target = self.pref_file(path)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        target.write_text(raw if raw is not None else json.dumps({'schema': 1, 'agent': agent}, separators=(',', ':')) + '\n')
        return target

    def saved_agent(self, path=None):
        target = self.pref_file(path)
        if not target.exists():
            return None
        return json.loads(target.read_text())['agent']

    def snapshot(self, path):
        entries = []
        for item in sorted(path.rglob('*')):
            st = item.lstat()
            body = item.read_bytes() if item.is_file() and not item.is_symlink() else b''
            entries.append((str(item), st.st_mode, st.st_size, body))
        return entries

    # --- launcher invocation ---------------------------------------------

    def run_entry(self, entry, *args, answer=None, tty=False, env_extra=None, cwd=None, interrupt=False,
                  command_prefix=('bash',)):
        """entry（c3c、または c3c を指す symlink の path）を隔離環境で起動する。

        tty=True なら専用 PTY を制御端末にする。answer は /dev/tty へ流す 1 行、None は EOF（Ctrl-D）。
        interrupt=True は Ctrl-C（SIGINT）を送る。ハングはタイムアウト（60 秒）で失敗にする。
        """
        self.state_path.write_text(json.dumps(self.state))
        (self.root / 'calls').write_text('')
        env = dict(self.env, **(env_extra or {}))
        command = [*command_prefix, str(entry), *args]
        if tty:
            master, slave = pty.openpty()

            def preexec():
                os.setsid()
                fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

            proc = subprocess.Popen(command, cwd=cwd or self.root, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    preexec_fn=preexec, pass_fds=(slave,))
            os.close(slave)
            early_stderr = ''
            if interrupt:
                # プロンプト（番号 [1/2]）が stderr に出て read に入ってから Ctrl-C を届ける
                # （起動前に送ると先頭の trap 'exit 1' INT に当たり、130 の検証にならない）。
                deadline = time.monotonic() + 30
                err_fd = proc.stderr.fileno()
                while '[1/2]' not in early_stderr:
                    remaining = deadline - time.monotonic()
                    self.assertGreater(remaining, 0, 'プロンプトが出ない: ' + early_stderr)
                    ready, _, _ = select.select([err_fd], [], [], remaining)
                    if ready:
                        chunk = os.read(err_fd, 4096)
                        if not chunk:
                            break
                        early_stderr += chunk.decode('utf-8', 'replace')
                os.write(master, b'\x03')
            elif answer is None:
                os.write(master, b'\x04')
            else:
                os.write(master, (answer + '\n').encode())
            try:
                stdout, stderr = proc.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise
            finally:
                os.close(master)
            result = subprocess.CompletedProcess(command, proc.returncode, stdout, early_stderr + stderr)
        else:
            result = subprocess.run(command, cwd=cwd or self.root, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, timeout=60, start_new_session=True)
        self.calls = [json.loads(line) for line in (self.root / 'calls').read_text().splitlines()]
        self.state = json.loads(self.state_path.read_text())
        return result

    def run_c3c(self, *args, **kwargs):
        return self.run_entry(self.c3c, *args, **kwargs)

    def run_legacy(self, *args, **kwargs):
        # 旧名の外部 symlink から新入口を実行する（cwd は link の親の兄弟にしない）。
        kwargs.setdefault('cwd', self.root)
        return self.run_entry(self.legacy_link, *args, **kwargs)

    def compose_calls(self, verb=None):
        calls = [c for c in self.calls if c['args'][:1] == ['compose']]
        if verb:
            calls = [c for c in calls if verb in c['args']]
        return calls

    def preflight_calls(self):
        return [c for c in self.compose_calls('run') if any(a.endswith(PREFLIGHT_OVERRIDE) for a in c['args'])]

    def main_runs(self):
        return [c for c in self.compose_calls('run') if not any(a.endswith(PREFLIGHT_OVERRIDE) for a in c['args'])]

    def pin_args(self, call):
        return [a for a in call['args'] if a.endswith('compose.image-pin.yml')]

    def pin_inspects(self):
        return [(i, c) for i, c in enumerate(self.calls)
                if c['args'][:2] == ['image', 'inspect'] and '{{.Id}}' in ' '.join(c['args'])]

    def assert_no_containers(self):
        self.assertEqual(self.compose_calls(), [], [c['args'] for c in self.calls])

    def assert_single_run(self, result, agent, context=None):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertEqual(run['env']['CC_AGENT'], agent)
        self.assertEqual(run['env']['CONTEXT'], str(context or self.proj))
        return run


class EntryResolutionTests(LaunchCase):
    """c3c を symlink インストールから呼んでも新 parser と正しいアセット基点になる（計画 §8-1）。"""

    def assert_run_dir(self, result, entry_is_c3c=True):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'RUN DIR: {self.runner}', result.stdout)
        (run,) = self.main_runs()
        self.assertEqual(run['env']['C3C_DIR'], str(self.runner))
        self.assertIn(str(self.runner / 'compose.yml'), run['args'])
        self.assertEqual(run['env']['CC_AGENT'], 'claude')

    def test_c3c_is_the_only_executable_launcher(self):
        self.assertTrue((REPO / 'c3c').is_file())
        self.assertFalse((REPO / 'c3c').is_symlink())
        self.assertTrue(os.access(REPO / 'c3c', os.X_OK))
        self.assertFalse(os.path.lexists(REPO / 'claude-container'))

    def test_absolute_symlink_from_another_directory(self):
        link = self.root / 'abs-bin' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(self.c3c)
        self.assert_run_dir(self.run_entry(link, 'claude', str(self.proj), cwd=self.home))

    def test_relative_symlink_from_another_directory(self):
        link = self.root / 'rel-bin' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'runner' / 'c3c')
        # cwd は link の親の兄弟にしない（相対リンクを cwd 基準で解いた偶然の一致を防ぐ）。
        self.assert_run_dir(self.run_entry(link, 'claude', str(self.proj), cwd=self.root))

    def test_two_hop_symlink(self):
        first = self.root / 'hop1' / 'c3c'
        first.parent.mkdir()
        first.symlink_to(Path('..') / 'runner' / 'c3c')
        second = self.root / 'hop2' / 'c3c'
        second.parent.mkdir()
        second.symlink_to(Path('..') / 'hop1' / 'c3c')
        self.assert_run_dir(self.run_entry(second, 'claude', str(self.proj), cwd=self.root))

    def test_invocation_via_path_without_bash_prefix(self):
        link = self.root / 'path-bin' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'runner' / 'c3c')
        env_extra = {'PATH': str(link.parent) + ':' + self.env['PATH']}
        result = self.run_entry('c3c', 'claude', str(self.proj), cwd=self.root, env_extra=env_extra, command_prefix=())
        self.assert_run_dir(result)

    def test_bash_dot_slash_in_runner_directory(self):
        result = self.run_entry('./c3c', 'claude', str(self.proj), cwd=self.runner)
        self.assert_run_dir(result)

    def test_dangling_symlink_is_an_explicit_error(self):
        link = self.root / 'dangling' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'nowhere' / 'c3c')
        result = self.run_entry(link, 'claude', str(self.proj), cwd=self.home)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls, [])

    def test_legacy_name_via_relative_symlink_uses_the_c3c_contract(self):
        # 旧名の外部 symlink でも新 parser・選択記憶・同じアセット基点を使う（旧 parser は復活させない）。
        result = self.run_legacy('claude', str(self.proj))
        self.assert_run_dir(result)
        self.assertNotIn('前回の選択', result.stderr)
        self.approve_codex()
        pref = self.set_pref('codex')
        result = self.run_legacy(str(self.proj))
        self.assert_single_run(result, 'codex')
        self.assertIn('前回の選択', result.stderr)
        self.assertIn(f'RUN DIR: {self.runner}', result.stdout)
        self.assertEqual(self.saved_agent(), 'codex')
        result = self.run_legacy('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(self.saved_agent(), 'claude')
        self.assertTrue(pref.is_file())


class ParserTests(LaunchCase):
    def test_subcommands_select_the_agent_without_prompt_or_memory(self):
        self.approve_codex()
        before = self.snapshot(self.home)
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(self.preflight_calls(), [])
        result = self.run_c3c('codex', str(self.proj))
        self.assert_single_run(result, 'codex')
        self.assertEqual(len(self.preflight_calls()), 1)
        self.assertNotIn('[1/2]', result.stderr)
        # 記憶は正常終了後に書く（別テストで検証）。ここでは書込前後で HOME 以下の他項目が変わらないことだけ見る。
        self.assertNotEqual(self.snapshot(self.home), before)

    def test_agent_option_is_accepted_and_duplicates_are_exit_2(self):
        self.approve_codex()
        for args in (['--agent', 'codex'], ['--agent=codex']):
            with self.subTest(args=args):
                self.assert_single_run(self.run_c3c(*args, str(self.proj)), 'codex')
        cases = {
            'same value twice': ['codex', '--agent', 'codex', str(self.proj)],
            'subcommand then option': ['claude', '--agent=codex', str(self.proj)],
            'option then subcommand': ['--agent', 'codex', 'claude', str(self.proj)],
            'option twice': ['--agent', 'codex', '--agent', 'codex', str(self.proj)],
            'missing value': ['--agent', str(self.proj)],
            'unknown value': ['--agent', 'gemini', str(self.proj)],
        }
        for label, args in cases.items():
            with self.subTest(case=label):
                result = self.run_c3c(*args)
                self.assertEqual(result.returncode, 2, label + ': ' + result.stdout + result.stderr)
                self.assertEqual(self.calls, [])

    def test_unknown_options_and_extra_directories_are_exit_2(self):
        other = self.root / 'other'
        other.mkdir()
        cases = {
            'unknown long': ['--foo', str(self.proj)],
            'unknown short': ['-x', str(self.proj)],
            'lone dash': ['-', str(self.proj)],
            'two dirs': [str(self.proj), str(other)],
            'two dirs after subcommand': ['claude', str(self.proj), str(other)],
            'two dirs after --': ['claude', '--', str(self.proj), str(other)],
            'clean two dirs': ['--clean', str(self.proj), str(other)],
            'read-only twice': ['codex', '--read-only', '--read-only', str(self.proj)],
        }
        before = self.snapshot(self.home)
        for label, args in cases.items():
            with self.subTest(case=label):
                result = self.run_c3c(*args)
                self.assertEqual(result.returncode, 2, label + ': ' + result.stdout + result.stderr)
                self.assertEqual(self.calls, [])
                self.assertEqual(self.snapshot(self.home), before)

    def test_legacy_name_uses_the_strict_c3c_parser(self):
        # 旧名の外部 symlink でも旧 parser（未知オプションを位置引数として扱う）は復活しない。
        other = self.root / 'other'
        other.mkdir()
        before = self.snapshot(self.home)
        for label, args in (('unknown option', ['--foo', str(self.proj)]),
                            ('two dirs', [str(self.proj), str(other)]),
                            ('duplicate agent', ['claude', '--agent', 'claude', str(self.proj)]),
                            ('no memory no tty', [str(self.proj)])):
            with self.subTest(case=label):
                result = self.run_legacy(*args)
                self.assertEqual(result.returncode, 2, label + ': ' + result.stdout + result.stderr)
                self.assertEqual(self.calls, [])
                self.assertEqual(self.snapshot(self.home), before)
        # 引数なしは c3c と同じく `.`（cwd）を対象にする。
        self.assert_single_run(self.run_legacy('claude', cwd=self.proj), 'claude')

    def test_directory_defaults_to_cwd_only_for_normal_launch(self):
        self.assert_single_run(self.run_c3c('claude', cwd=self.proj), 'claude')
        # 記憶を置き、無指定でも cwd を対象にする。
        self.set_pref('claude')
        self.assert_single_run(self.run_c3c(cwd=self.proj), 'claude')
        # --check は引数なしを `.` に置き換えず、台帳全件の診断になる（cwd の home は診断せず、台帳の proj を診断する）。
        result = self.run_c3c('--check', cwd=self.home)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'=== {self.proj} ===', result.stdout)
        self.assertNotIn(f'=== {self.home} ===', result.stdout)
        # --clean は引数なしを全プロジェクト清掃にする（`.` ではない）。
        result = self.run_c3c('--clean', cwd=self.proj)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(f'イメージを削除します: localhost/{self.project_name()}', result.stdout)

    def test_directory_named_like_a_subcommand_needs_dot_slash_or_double_dash(self):
        codex_dir = self.proj / 'codex'
        codex_dir.mkdir()
        self.set_pref('claude')
        self.set_pref('claude', path=codex_dir)
        self.assert_single_run(self.run_c3c('./codex', cwd=self.proj), 'claude', context=codex_dir)
        self.assert_single_run(self.run_c3c('--', 'codex', cwd=self.proj), 'claude', context=codex_dir)
        self.assert_single_run(self.run_c3c('claude', '--', 'codex', cwd=self.proj), 'claude', context=codex_dir)
        # 先頭の裸の codex は cwd に同名ディレクトリがあってもサブコマンド。
        self.approve_codex()
        self.assert_single_run(self.run_c3c('codex', cwd=self.proj), 'codex', context=self.proj)
        # 2 つ目の位置引数はサブコマンドにならない（dir 2 件で exit 2）。
        result = self.run_c3c(str(self.proj), 'codex')
        self.assertEqual(result.returncode, 2)

    def test_directory_with_spaces(self):
        spaced = self.root / 'my project dir'
        spaced.mkdir()
        self.assert_single_run(self.run_c3c('claude', str(spaced)), 'claude', context=spaced)

    def test_read_only_requires_final_agent_codex(self):
        self.approve_codex()
        self.assertEqual(self.run_c3c('codex', '--read-only', str(self.proj)).returncode, 0)
        (run,) = self.main_runs()
        self.assertEqual(run['env']['CC_CODEX_READ_ONLY'], '1')
        self.pref_file().unlink()
        for label, args, kwargs in (
                ('explicit claude', ['claude', '--read-only', str(self.proj)], {}),
                ('option claude', ['--agent', 'claude', '--read-only', str(self.proj)], {}),
                ('check default claude', ['--check', '--read-only', str(self.proj)], {}),
                ('prompt chooses claude', ['--read-only', str(self.proj)], {'tty': True, 'answer': '1'})):
            with self.subTest(case=label):
                result = self.run_c3c(*args, **kwargs)
                self.assertEqual(result.returncode, 2, label + ': ' + result.stdout + result.stderr)
                self.assertEqual(self.main_runs(), [])
        self.set_pref('claude')
        result = self.run_c3c('--read-only', str(self.proj))
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.set_pref('codex')
        result = self.run_c3c('--read-only', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertEqual(run['env']['CC_CODEX_READ_ONLY'], '1')
        self.assertIn('前回の選択: codex', result.stderr)

    def test_clean_rejects_agent_and_never_prompts(self):
        for args in (['claude', '--clean', str(self.proj)], ['--agent', 'codex', '--clean', str(self.proj)],
                     ['codex', '--check', '--clean-missing', str(self.proj)]):
            with self.subTest(args=args):
                result = self.run_c3c(*args)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertEqual(self.calls, [])
        result = self.run_c3c('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('[1/2]', result.stderr)

    def test_help_shows_c3c_syntax_per_entry_name(self):
        result = self.run_c3c('--help')
        self.assertEqual(result.returncode, 0)
        self.assertIn('c3c', result.stdout.splitlines()[0])
        self.assertIn('claude', result.stdout)
        self.assertIn('codex', result.stdout)
        self.assertIn('削除済み', result.stdout)
        self.assertNotIn('廃止予定', result.stdout)
        legacy = self.run_legacy('--help')
        self.assertEqual(legacy.returncode, 0)
        self.assertEqual(legacy.stdout, result.stdout)


class CheckMigrationInfoTests(LaunchCase):
    """--check の入口移行案内と、対象0件・複数件・FAIL 併存・欠落清掃の契約（旧入口の WARN は削除済み）。"""

    INFO = '入口移行: 旧入口は削除済み。外部スクリプト・alias・PATH の呼び出しは c3c claude / c3c codex へ移行してください'

    def test_check_reports_migration_info_without_mutating_projects_or_home(self):
        self.conf.rename(self.proj / '.c3c')
        for directory in (self.proj / '.c3c', self.home / '.c3c'):
            directory.mkdir(exist_ok=True)
            for name in ('packages.txt', 'requirements.txt', 'allowed-domains.txt'):
                (directory / name).write_text('')
        for name in ('hooks', 'skills', 'plugins', 'commands', 'agents', 'workflows', 'rules', 'output-styles', 'dev-mods', '.git'):
            (self.home / '.claude' / name).mkdir()
        for name in ('settings.json', 'CLAUDE.md', 'statusline.sh'):
            (self.home / '.claude' / name).write_text('')
        # .claude.json の重ねマウント先（#241。無いと --check が WARN にする）
        (self.home / '.claude' / '.claude.json').write_text('')
        self.state['image_exists'] = False
        self.set_pref('codex')
        self.approve_codex()
        (self.state_dir / 'projects').write_text(str(self.proj) + '\n')
        before = self.snapshot(self.home), self.snapshot(self.proj)
        for entry in (self.legacy_link, self.c3c):
            with self.subTest(entry=entry.name):
                result = self.run_entry(entry, '--check', str(self.proj), str(self.home))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(self.INFO, result.stdout)
                self.assertNotIn('WARNING: 旧入口', result.stdout + result.stderr)
                # HOME を対象にした2件目には既存の rw マウント警告が残る。
                self.assertIn('PASS: 1   WARN: 1   FAIL: 0', result.stdout)
                self.assert_no_containers()
                self.assertEqual((self.snapshot(self.home), self.snapshot(self.proj)), before)

    def test_empty_ledger_check_reports_zero_targets_without_creating_state(self):
        before = self.snapshot(self.home)
        result = self.run_legacy('--check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(self.INFO, result.stdout)
        self.assertNotIn('WARNING: 旧入口', result.stdout + result.stderr)
        self.assertIn('検査対象: 0 プロジェクト', result.stdout)
        self.assertEqual(self.snapshot(self.home), before)
        self.assert_no_containers()

    def test_check_failure_is_not_hidden_and_next_project_is_still_checked(self):
        result = self.run_legacy('--check', str(self.root / 'missing'), str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        # 2件目（旧名設定 directory の WARN）は 1件目の FAIL に隠れず診断される。
        self.assertIn('PASS: 0   WARN: 1   FAIL: 1', result.stdout)
        self.assertIn('→ 結果: WARN', result.stdout.split(f'=== {self.proj} ===', 1)[1])
        self.assertNotIn('WARNING: 旧入口', result.stdout + result.stderr)
        self.assert_no_containers()

    def test_clean_missing_with_all_targets_filtered_reports_zero_without_warning(self):
        missing = self.root / 'missing'
        self.set_pref('codex')
        (self.state_dir / 'projects').write_text(str(missing) + '\n')
        before = self.snapshot(self.home), self.snapshot(self.proj)
        for entry in (self.legacy_link, self.c3c):
            for args in ((), (str(missing),)):
                with self.subTest(entry=entry.name, explicit=bool(args)):
                    result = self.run_entry(entry, '--check', '--clean-missing', *args)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn('検査対象: 0 プロジェクト', result.stdout)
                    self.assertIn(self.INFO, result.stdout)
                    self.assertNotIn('WARNING: 旧入口', result.stdout + result.stderr)
                    self.assert_no_containers()
                    self.assertEqual((self.snapshot(self.home), self.snapshot(self.proj)), before)


class SelectionTests(LaunchCase):
    def test_first_launch_prompts_on_tty_and_answer_selects_claude(self):
        result = self.run_c3c(str(self.proj), tty=True, answer='1')
        self.assert_single_run(result, 'claude')
        self.assertIn('Claude', result.stderr)
        self.assertIn('Codex', result.stderr)
        self.assertEqual(self.saved_agent(), 'claude')

    def test_answer_2_selects_codex(self):
        self.approve_codex()
        result = self.run_c3c(str(self.proj), tty=True, answer='2')
        self.assert_single_run(result, 'codex')
        self.assertEqual(len(self.preflight_calls()), 1)
        self.assertEqual(self.saved_agent(), 'codex')

    def test_invalid_answer_or_eof_is_exit_2_without_retry(self):
        for label, answer in (('three', '3'), ('word', 'codex'), ('empty', ''), ('eof', None), ('two numbers', '1 2'),
                              ('zero', '0'), ('twelve', '12')):
            with self.subTest(case=label):
                result = self.run_c3c(str(self.proj), tty=True, answer=answer)
                self.assertEqual(result.returncode, 2, label + ': ' + result.stdout + result.stderr)
                self.assert_no_containers()
                self.assertFalse(self.pref_dir.exists())
                self.assertEqual(result.stderr.count('Codex'), 1, '再プロンプトしない')

    def test_surrounding_whitespace_in_answer_is_tolerated(self):
        result = self.run_c3c(str(self.proj), tty=True, answer=' 1 ')
        self.assert_single_run(result, 'claude')

    def test_sigint_during_prompt_is_exit_130(self):
        result = self.run_c3c(str(self.proj), tty=True, interrupt=True)
        self.assertEqual(result.returncode, 130, result.stdout + result.stderr)
        self.assert_no_containers()
        self.assertFalse(self.pref_dir.exists())

    def test_no_tty_is_exit_2_with_explicit_examples_and_no_stdin_read(self):
        stdin_file = self.root / 'stdin.txt'
        stdin_file.write_text('1\n')
        self.state_path.write_text(json.dumps(self.state))
        (self.root / 'calls').write_text('')
        with open(stdin_file) as handle:
            result = subprocess.run(['bash', str(self.c3c), str(self.proj)], cwd=self.root, env=self.env, stdin=handle,
                                    capture_output=True, text=True, timeout=60, start_new_session=True)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('c3c claude', result.stderr)
        self.assertIn('c3c codex', result.stderr)
        self.assertEqual((self.root / 'calls').read_text(), '')
        self.assertFalse(self.pref_dir.exists())

    def test_saved_choice_is_used_and_announced(self):
        self.approve_codex()
        self.set_pref('codex')
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result, 'codex')
        self.assertIn('INFO: 前回の選択: codex', result.stderr)
        self.set_pref('claude')
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertIn('INFO: 前回の選択: claude', result.stderr)

    def test_explicit_agent_wins_over_saved_choice_and_is_saved_after_success(self):
        self.approve_codex()
        self.set_pref('claude')
        result = self.run_c3c('codex', str(self.proj))
        self.assert_single_run(result, 'codex')
        self.assertNotIn('前回の選択', result.stderr)
        self.assertEqual(self.saved_agent(), 'codex')

    def test_corrupt_saved_choice_warns_and_prompts(self):
        for raw in ('{"schema":1,"agent":"gemini"}\n', 'garbage', '{"schema":true,"agent":"codex"}'):
            with self.subTest(raw=raw[:16]):
                self.set_pref(None, raw=raw)
                result = self.run_c3c(str(self.proj), tty=True, answer='1')
                self.assert_single_run(result, 'claude')
                self.assertIn('WARNING', result.stderr)
                self.assertEqual(self.saved_agent(), 'claude')
                # 明示 CLI は不正記憶を採用せず、そのまま起動して上書きする。
                self.set_pref(None, raw=raw)
                self.approve_codex()
                result = self.run_c3c('codex', str(self.proj))
                self.assert_single_run(result, 'codex')
                self.assertEqual(self.saved_agent(), 'codex')

    def test_saved_codex_that_fails_its_guard_shows_reselect_command(self):
        self.set_pref('codex')
        (self.conf / 'env').write_text('')
        result = self.run_c3c(str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('CODEX_DIR', result.stderr)
        self.assertIn(f'c3c claude {self.proj}', result.stderr)
        self.assert_no_containers()
        self.assertEqual(self.saved_agent(), 'codex', '失敗では上書きしない')
        # 明示指定なら再選択の案内は不要。
        result = self.run_c3c('codex', str(self.proj))
        self.assertEqual(result.returncode, 1)
        self.assertNotIn('c3c claude', result.stderr)


# python3 不在の環境。fake podman も python なので、jq で同じ形式の記録を書く bash 版に差し替える。
BASH_PODMAN = '''#!/bin/bash
root=%r
if [[ "${1:-}" == --remote=false ]]; then shift; fi
args_json=$(printf '%%s\\0' "$@" | jq -Rsc 'split("\\u0000")[:-1]')
jq -cn --argjson args "$args_json" --arg agent "${CC_AGENT-}" --arg ctx "${CONTEXT-}" --arg ccd "${C3C_DIR-}" \\
  '{args: $args, stdin: "?", env: {CC_AGENT: $agent, CONTEXT: $ctx, C3C_DIR: $ccd}}' >> "$root/calls"
case "${1:-} ${2:-}" in
  "images --all") echo '[]' ;;
  "image exists") exit 0 ;;
  # #281: 本起動を固定する inspect（{{.Id}}）。--bypass は ID と 3 つの label を 1 行で読む。
  "image inspect") case "$*" in *{{.Id}}*io.c3c.claude-permission-mode-support*) echo "abababababababababababababababababababababababababababababababab|1|3|1" ;;
    *{{.Id}}*) echo abababababababababababababababababababababababababababababababab ;; *io.c3c.image-layout*) echo 3 ;; *io.c3c.claude-managed-settings*) echo 1 ;; *) echo '' ;; esac ;;
esac
exit 0
'''


class NoPythonMixin:
    def path_without_python(self):
        if shutil.which('jq') is None:
            self.skipTest('jq がないため python 不在の fake podman を用意できない')
        (self.bin / 'podman').write_text(BASH_PODMAN % str(self.root))
        nopy = self.root / 'nopy'
        nopy.mkdir()
        for directory in ('/usr/bin', '/bin', '/usr/local/bin'):
            if not os.path.isdir(directory):
                continue
            for name in os.listdir(directory):
                if name.startswith('python') or os.path.lexists(nopy / name):
                    continue
                (nopy / name).symlink_to(os.path.join(directory, name))
        return str(self.bin) + ':' + str(nopy)


class SelectionDegradedTests(LaunchCase, NoPythonMixin):
    def test_without_python3_explicit_agent_runs_without_memory_and_implicit_stops(self):
        env_extra = {'PATH': self.path_without_python()}
        self.set_pref('codex')
        result = self.run_c3c('claude', str(self.proj), env_extra=env_extra)
        self.assert_single_run(result, 'claude')
        self.assertIn('WARNING', result.stderr)
        self.assertEqual(self.saved_agent(), 'codex', '書込は省略')
        result = self.run_c3c(str(self.proj), env_extra=env_extra)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('c3c claude', result.stderr)
        self.assert_no_containers()

    def test_undiagnosable_git_skips_memory_for_explicit_and_stops_for_implicit(self):
        (self.proj / '.git').write_text('gitdir: /nonexistent/c3c-test/.git\n')
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertIn('WARNING', result.stderr)
        self.assertFalse(self.pref_dir.exists())
        result = self.run_c3c(str(self.proj), tty=True, answer='1')
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('c3c claude', result.stderr)
        self.assertNotIn('Codex CLI', result.stderr, '選択を尋ねない')
        self.assert_no_containers()
        self.assertFalse(self.pref_dir.exists())


class MemoryUpdateTests(LaunchCase):
    def test_memory_is_written_only_after_main_run_exits_zero(self):
        self.approve_codex()
        self.set_pref('claude')
        self.state['run_rc'] = 17
        result = self.run_c3c('codex', str(self.proj))
        self.assertEqual(result.returncode, 17, result.stdout + result.stderr)
        self.assertEqual(len(self.main_runs()), 1)
        self.assertEqual(self.saved_agent(), 'claude')
        self.state['run_rc'] = 0
        result = self.run_c3c('codex', str(self.proj))
        self.assert_single_run(result, 'codex')
        self.assertEqual(self.saved_agent(), 'codex')
        saved = self.pref_file()
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertEqual(saved.parent.stat().st_mode & 0o777, 0o700)

    def test_rewriting_launcher_during_main_run_keeps_exit_code_and_memory(self):
        # bash は読みながら実行するので、本 run の間に c3c が書き換わると、続きを新しい版の
        # 古いバイト位置から読んで壊れる（2026-11-09 に「予期しないトークン `fi'」で観測）。
        self.approve_codex()
        self.set_pref('claude')
        self.state['rewrite_launcher'] = str(self.launcher)
        result = self.run_c3c('codex', str(self.proj))
        self.assert_single_run(result, 'codex')
        self.assertNotIn('構文エラー', result.stderr)
        self.assertNotIn('syntax error', result.stderr)
        self.assertEqual(self.saved_agent(), 'codex')

    def test_rewriting_launcher_during_build_still_launches(self):
        # イメージが無いときのビルドも top-level から呼ぶので、その間の書き換えにも耐える。
        self.approve_codex()
        self.set_pref('claude')
        self.state = {'image_exists': False, 'preflight': {'stdout': protocol()},
                      'rewrite_launcher': str(self.launcher)}
        result = self.run_c3c('codex', str(self.proj))
        self.assert_single_run(result, 'codex')
        self.assertEqual(len(self.compose_calls('build')), 1)
        self.assertEqual(self.saved_agent(), 'codex')

    def test_build_preflight_and_rejected_approval_keep_old_value(self):
        self.set_pref('claude')
        with self.subTest(stage='build'):
            self.state = {'image_exists': False, 'build_rc': 3, 'preflight': {'stdout': protocol()}}
            result = self.run_c3c('codex', str(self.proj))
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(self.main_runs(), [])
            self.assertEqual(self.saved_agent(), 'claude')
        with self.subTest(stage='preflight'):
            self.state = {'image_exists': True, 'label': '2', 'preflight': {'stdout': protocol(), 'rc': 5}}
            result = self.run_c3c('codex', str(self.proj))
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(self.main_runs(), [])
            self.assertEqual(self.saved_agent(), 'claude')
        with self.subTest(stage='approval rejected'):
            self.state = {'image_exists': True, 'label': '2', 'preflight': {'stdout': protocol()}}
            result = self.run_c3c('codex', str(self.proj), tty=True, answer='n')
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(self.main_runs(), [])
            self.assertEqual(self.saved_agent(), 'claude')
        with self.subTest(stage='prompt then build failure'):
            self.pref_file().unlink()
            self.state = {'image_exists': False, 'build_rc': 3, 'preflight': {'stdout': protocol()}}
            result = self.run_c3c('-b', str(self.proj), tty=True, answer='1')
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(self.pref_file().exists())

    def test_write_failure_is_a_warning_and_keeps_exit_zero(self):
        self.pref_dir.parent.mkdir(parents=True, mode=0o700)
        self.pref_dir.write_text('not a directory')
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertIn('WARNING', result.stderr)
        self.assertEqual(self.pref_dir.read_text(), 'not a directory')

    def test_check_and_clean_never_touch_memory(self):
        self.approve_codex()
        self.set_pref('codex')
        record = self.pref_file()
        before = record.read_bytes(), record.stat().st_mtime_ns
        for label, runner, args, kwargs in (
                ('check', self.run_c3c, ['--check', str(self.proj)], {}),
                ('check codex', self.run_c3c, ['codex', '--check', str(self.proj)], {}),
                ('check all', self.run_c3c, ['--check'], {}),
                ('check clean-missing', self.run_c3c, ['--check', '--clean-missing', str(self.proj)], {}),
                ('legacy-name check', self.run_legacy, ['--check', str(self.proj)], {}),
                ('clean project', self.run_c3c, ['--clean', str(self.proj)], {}),
                ('clean all', self.run_c3c, ['--clean'], {})):
            with self.subTest(case=label):
                result = runner(*args, **kwargs)
                self.assertEqual(result.returncode, 0, label + ': ' + result.stdout + result.stderr)
                self.assertEqual((record.read_bytes(), record.stat().st_mtime_ns), before, label)
                self.assertNotIn('前回の選択', result.stderr, label)
                self.assertNotIn('前回の選択', result.stdout, label)
        # 記憶が無くても --check は対話しない（TTY があっても。旧名の symlink からでも同じ）。
        record.unlink()
        for label, runner, args in (('legacy-name check tty', self.run_legacy, ['--check', str(self.proj)]),
                                    ('check tty', self.run_c3c, ['--check', str(self.proj)])):
            with self.subTest(case=label):
                result = runner(*args, tty=True, answer=None)
                self.assertEqual(result.returncode, 0, label + ': ' + result.stdout + result.stderr)
                self.assertFalse(record.exists())
                self.assertNotIn('Codex CLI', result.stderr)

    def test_check_does_not_prompt_when_memory_is_absent_and_reports_claude_diagnostics(self):
        result = self.run_c3c('--check', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('MCP監査ゲート', result.stdout)
        self.assertNotIn('io.c3c.codex-audit-protocol', result.stdout)
        self.assertFalse(self.pref_dir.exists())
        result = self.run_c3c('codex', '--check', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('io.c3c.codex-audit-protocol', result.stdout)
        self.assertFalse(self.pref_dir.exists())

    def test_clean_keeps_preferences_while_removing_approvals_and_ledger(self):
        self.set_pref('codex')
        self.approve_codex()
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertTrue((self.state_dir / 'projects').exists())
        result = self.run_c3c('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.saved_agent(), 'claude')
        result = self.run_c3c('--clean')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.store.exists())
        self.assertFalse((self.state_dir / 'projects').exists())
        self.assertEqual(self.saved_agent(), 'claude')

    def test_project_env_cannot_move_or_disable_memory(self):
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nHOME={self.root}/evil\n'
                                       f'CC_STATE_DIR={self.root}/evil\nC3C_PREF_KEY=x\n')
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(self.saved_agent(), 'claude')
        self.assertFalse((self.root / 'evil').exists())


class GitIdentityThroughLauncherTests(LaunchCase):
    def git(self, *args, cwd):
        env = {'PATH': os.environ['PATH'], 'HOME': str(self.home), 'GIT_CONFIG_GLOBAL': '/dev/null',
               'GIT_CONFIG_NOSYSTEM': '1', 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.invalid',
               'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.invalid'}
        subprocess.run(['git', *args], cwd=str(cwd), env=env, check=True, capture_output=True, timeout=60)

    def test_linked_worktree_and_subdirectory_share_the_choice_but_another_clone_does_not(self):
        self.git('init', '-q', '-b', 'main', cwd=self.proj)
        self.git('add', '.', cwd=self.proj)
        self.git('commit', '-q', '-m', 'init', cwd=self.proj)
        linked = self.root / 'linked'
        self.git('worktree', 'add', '-q', str(linked), '-b', 'wt', cwd=self.proj)
        clone = self.root / 'clone'
        self.git('clone', '-q', str(self.proj), str(clone), cwd=self.root)
        sub = self.proj / 'sub'
        sub.mkdir()
        # linked worktree にも同じ設定を用意する（fixture の env は追跡済みなので clone/worktree にも入る）。
        self.assert_single_run(self.run_c3c('claude', str(self.proj)), 'claude')
        self.assert_single_run(self.run_c3c(str(linked)), 'claude', context=linked)
        self.assert_single_run(self.run_c3c(str(sub)), 'claude', context=sub)
        result = self.run_c3c(str(clone))
        self.assertEqual(result.returncode, 2, '別 clone は記憶なし → 非 TTY で停止: ' + result.stdout + result.stderr)
        self.assert_no_containers()
        # 別プロジェクトの記憶は別ファイル（自分の env・GIT_* の継承では他 repo へ誘導しない）。
        result = self.run_c3c(str(linked), env_extra={'GIT_DIR': str(clone / '.git'), 'GIT_WORK_TREE': str(clone)})
        self.assert_single_run(result, 'claude', context=linked)


class GitconfigSourceTests(LaunchCase):
    """#149: GITCONFIG_FILE 未設定時の ~/.gitconfig は同梱の空ファイル（:ro）。bind 元は launcher が決める。"""

    def empty(self):
        return self.runner / 'empty.gitconfig'

    def append_env(self, line):
        with (self.conf / 'env').open('a') as handle:
            handle.write(line + '\n')

    def test_repository_ships_an_empty_regular_file(self):
        path = REPO / 'empty.gitconfig'
        self.assertFalse(path.is_symlink())
        self.assertTrue(path.is_file())
        self.assertEqual(path.stat().st_size, 0)

    def test_unset_uses_the_bundled_empty_file(self):
        run = self.assert_single_run(self.run_c3c('claude', str(self.proj)), 'claude')
        self.assertEqual(run['env']['C3C_GITCONFIG_SOURCE'], str(self.empty()))
        self.assertIsNone(run['env']['GITCONFIG_FILE'])

    def test_set_uses_the_configured_file(self):
        gitconfig = self.root / 'host.gitconfig'
        gitconfig.write_text('[user]\n\tname = x\n')
        self.append_env(f'GITCONFIG_FILE={gitconfig}')
        run = self.assert_single_run(self.run_c3c('claude', str(self.proj)), 'claude')
        self.assertEqual(run['env']['C3C_GITCONFIG_SOURCE'], str(gitconfig))

    def test_host_environment_value_is_ignored(self):
        result = self.run_c3c('claude', str(self.proj), env_extra={'C3C_GITCONFIG_SOURCE': '/etc/shadow'})
        run = self.assert_single_run(result, 'claude')
        self.assertEqual(run['env']['C3C_GITCONFIG_SOURCE'], str(self.empty()))

    def test_env_file_cannot_set_the_source(self):
        self.append_env('C3C_GITCONFIG_SOURCE=/etc/shadow')
        result = self.run_c3c('claude', str(self.proj))
        run = self.assert_single_run(result, 'claude')
        self.assertEqual(run['env']['C3C_GITCONFIG_SOURCE'], str(self.empty()))
        self.assertIn('解釈しないため無視', result.stderr)

    def test_broken_fallback_stops_before_any_container(self):
        target = self.root / 'other.gitconfig'
        target.write_text('')
        for label, breaker in (('nonempty', lambda p: p.write_text('[credential]\n\thelper = store\n')),
                               ('symlink', lambda p: (p.unlink(), p.symlink_to(target))),
                               ('missing', lambda p: p.unlink()),
                               ('directory', lambda p: (p.unlink(), p.mkdir()))):
            with self.subTest(label=label):
                path = self.empty()
                if path.is_dir() and not path.is_symlink():
                    path.rmdir()
                elif path.exists() or path.is_symlink():
                    path.unlink()
                path.write_text('')
                breaker(path)
                result = self.run_c3c('claude', str(self.proj))
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('empty.gitconfig', result.stderr)
                self.assert_no_containers()

    def test_check_reports_broken_fallback(self):
        self.empty().write_text('x\n')
        result = self.run_c3c('--check', str(self.proj))
        # fixture は packages.txt 等が無く壊れていなくても WARN なので、rc≠0 だけでは判定にならない。FAIL の集計まで見る。
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('→ 結果: FAIL', result.stdout)
        self.assertIn('FAIL: 1', result.stdout)
        self.assertIn('empty.gitconfig', result.stdout + result.stderr)
        self.assertNotIn('git 設定: GITCONFIG_FILE 未設定', result.stdout)
        self.assert_no_containers()

    def test_check_reports_the_fallback(self):
        result = self.run_c3c('--check', str(self.proj))
        self.assertIn('git 設定: GITCONFIG_FILE 未設定', result.stdout)

    def test_colon_in_source_path_stops(self):
        gitconfig = self.root / 'a:b.gitconfig'
        gitconfig.write_text('')
        self.append_env(f'GITCONFIG_FILE={gitconfig}')
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('~/.gitconfig の bind 元', result.stderr)
        self.assert_no_containers()

    def test_colon_in_run_dir_stops(self):
        # GITCONFIG_FILE 未設定のまま、c3c の置き場所（RUN_DIR）にコロンを含める。
        colon_runner = self.root / 'a:b'
        colon_runner.mkdir()
        copy_tree_keeping_symlinks(REPO, colon_runner)
        result = self.run_entry(colon_runner / 'c3c', 'claude', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('~/.gitconfig の bind 元', result.stderr)
        self.assert_no_containers()

    def test_every_compose_call_gets_the_source(self):
        # 明示ビルド → Codex の preflight → 本起動の 3 種すべてに同じ bind 元が渡る。
        self.state['image_exists'] = False
        self.approve_codex()
        result = self.run_c3c('codex', '-b', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.compose_calls('build')), 1)
        self.assertEqual(len(self.preflight_calls()), 1)
        self.assertEqual(len(self.main_runs()), 1)
        for call in self.compose_calls():
            self.assertEqual(call['env']['C3C_GITCONFIG_SOURCE'], str(self.empty()), call['args'])



class LegacyStateLaunchTests(LaunchCase):
    """改名 第 2 段: 旧 state は読まない・移さない・消さない。検出して案内するだけ。"""

    def make_legacy_state(self):
        legacy = self.home / '.local/state/claude-container'
        (legacy / 'agent-preferences').mkdir(parents=True, mode=0o700)
        (legacy / 'projects').write_text(str(self.proj) + '\n')
        return legacy

    def test_normal_launch_warns_and_leaves_legacy_untouched(self):
        legacy = self.make_legacy_state()
        before = self.snapshot(legacy)
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertIn('WARNING: 旧 state', result.stderr)
        self.assertEqual(self.snapshot(legacy), before)
        self.assertIn(str(self.proj), (self.state_dir / 'projects').read_text())

    def test_launch_hint_can_be_followed_after_the_launch(self):
        # 起動が新 state を作った後でも、案内の mv -T を順に打てば旧が新の名前へ移る（入れ子にならない）。
        legacy = self.make_legacy_state()
        result = self.run_c3c('claude', str(self.proj))
        token = r'(?:\\.|[^\s\\])+'
        commands = re.findall(rf'mv -T -- {token} {token}', result.stderr)
        self.assertEqual(len(commands), 2, result.stderr)
        for command in commands:
            subprocess.run(['bash', '-c', command], check=True)
        self.assertFalse(os.path.lexists(legacy))
        self.assertEqual((self.state_dir / 'projects').read_text(), str(self.proj) + '\n')

    def test_check_without_ledger_points_to_legacy_ledger_without_reading_it(self):
        self.make_legacy_state()
        before = self.snapshot(self.home)
        result = self.run_c3c('--check')
        self.assertIn('[WARN] 旧 state', result.stdout)
        self.assertIn('旧 state に起動台帳があります', result.stdout)
        self.assertNotIn(f'=== {self.proj} ===', result.stdout)
        self.assertEqual(self.snapshot(self.home), before)

    def test_clean_all_leaves_legacy_state(self):
        legacy = self.make_legacy_state()
        (legacy / 'mcp-approvals').mkdir()
        self.state_dir.mkdir(parents=True)
        before = self.snapshot(legacy)
        result = self.run_c3c('--clean')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(legacy), before)

    def test_clean_project_leaves_legacy_state(self):
        legacy = self.make_legacy_state()
        before = self.snapshot(legacy)
        result = self.run_c3c('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(legacy), before)


class ImageLayoutGateTests(LaunchCase):
    """改名 第 2 段（#241 で 3 に上げた）: io.c3c.image-layout が 3 でない既存イメージでは compose を 1 回も呼ばずに止まる。
    v15.1 以前のイメージは承認記録と秘密を旧パスで読むため、新 compose で本起動させない。"""

    def use_old_image(self):
        self.state['image_exists'] = True
        self.state['layout'] = ''

    def test_claude_launch_rejects_old_image_before_compose(self):
        self.use_old_image()
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('io.c3c.image-layout', result.stderr)
        self.assertIn('-b', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_gate_runs_before_the_host_mcp_prompt(self):
        # ホストの .mcp.json 承認の対話より前に止める（承認に答えさせてから -b を案内しない）。
        self.use_old_image()
        (self.proj / '.mcp.json').write_text('{"mcpServers": {"s": {"command": "x"}}}\n')
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('io.c3c.image-layout', result.stderr)
        self.assertNotIn('[y/N]', result.stdout + result.stderr)

    def test_codex_launch_rejects_old_image_before_preflight(self):
        self.use_old_image()
        self.state['label'] = '2'
        self.approve_codex()
        result = self.run_c3c('codex', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.preflight_calls(), [])
        self.assertEqual(self.main_runs(), [])

    def test_rebuild_passes_the_gate(self):
        self.use_old_image()
        result = self.run_c3c('claude', '-b', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(len(self.compose_calls('build')), 1)

    def test_absent_image_is_not_checked(self):
        # 未ビルドなら run_explicit_build() が label 付きで作る（#248）。ゲートは既存イメージだけを見る。
        self.state['image_exists'] = False
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')

    def test_layout_2_image_is_rejected_with_rebuild_hint(self):
        # #241: 記録の置き場を分ける前（label 2）のイメージは古い Claude Code で名前が黙って無視されるので止める
        self.state['image_exists'] = True
        self.state['layout'] = '2'
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('今の c3c のコンテナ内の配置に対応していません', result.stderr)
        self.assertIn('必要な値 3', result.stderr)
        self.assertIn('-b で再ビルド', result.stderr)
        self.assertEqual(self.compose_calls(), [])
        check = self.run_c3c('--check', str(self.proj))
        self.assertNotEqual(check.returncode, 0)
        self.assertIn('結果: FAIL', check.stdout)
        self.assertIn('-b で再ビルド', check.stdout + check.stderr)
        rebuilt = self.run_c3c('claude', '-b', str(self.proj))
        self.assert_single_run(rebuilt, 'claude')

    def test_check_reports_fail_without_writing(self):
        self.use_old_image()
        before = self.snapshot(self.home)
        result = self.run_c3c('--check', str(self.proj))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('io.c3c.image-layout', result.stdout + result.stderr)
        self.assertIn('結果: FAIL', result.stdout)
        self.assertEqual(self.snapshot(self.home), before)



class ClaudeManagedSettingsGateTests(LaunchCase):
    """#243: Claude 経路では、/cd を止める managed settings の label（io.c3c.claude-managed-settings=1）が無い
    既存イメージで compose を 1 回も呼ばずに止まる。Codex 経路・-b・未ビルドは止めない。"""

    def use_image_without_managed_settings(self):
        self.state['image_exists'] = True
        self.state['managed'] = ''

    def image_exists_calls(self):
        return [c for c in self.calls if c['args'][:2] == ['image', 'exists']]

    def test_managed_settings_label_missing_stops_before_compose(self):
        self.use_image_without_managed_settings()
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('io.c3c.claude-managed-settings', result.stderr)
        self.assertIn('-b で再ビルドしてください（#243）', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_managed_settings_label_present_proceeds(self):
        self.state['managed'] = '1'
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')

    def test_managed_settings_build_flag_skips(self):
        self.use_image_without_managed_settings()
        result = self.run_c3c('claude', '-b', str(self.proj))
        self.assertNotIn('io.c3c.claude-managed-settings', result.stderr)
        self.assert_single_run(result, 'claude')
        self.assertEqual(len(self.compose_calls('build')), 1)

    def test_managed_settings_image_absent_skips(self):
        self.state['image_exists'] = False
        self.state['managed'] = ''
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotIn('io.c3c.claude-managed-settings', result.stderr)
        self.assert_single_run(result, 'claude')

    def test_managed_settings_codex_path_not_checked(self):
        self.use_image_without_managed_settings()
        self.approve_codex()
        result = self.run_c3c('codex', str(self.proj))
        self.assertNotIn('io.c3c.claude-managed-settings', result.stdout + result.stderr)
        self.assert_single_run(result, 'codex')

    def test_managed_settings_inspect_failure_stops(self):
        self.state['managed_inspect_rc'] = 125
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('managed settings への対応を確認できません', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_check_reports_managed_settings(self):
        self.use_image_without_managed_settings()
        result = self.run_c3c('--check', str(self.proj))
        out = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, out)
        self.assertIn('io.c3c.claude-managed-settings', out)
        self.assertIn('ERROR', out)
        self.assertIn('結果: FAIL', result.stdout)
        self.assertEqual(self.compose_calls(), [])
        self.state['managed'] = '1'
        (self.root / 'calls').unlink()
        result = self.run_c3c('--check', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('[OK]   Claude managed settings: io.c3c.claude-managed-settings=1', result.stdout)

    def test_codex_check_does_not_report_managed_settings(self):
        # README: c3c codex --check <dir> では managed settings の ERROR を出さない（Codex の診断は対象外）。
        self.use_image_without_managed_settings()
        self.approve_codex()
        result = self.run_c3c('codex', '--check', str(self.proj))
        self.assertNotIn('io.c3c.claude-managed-settings', result.stdout + result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_managed_settings_no_extra_image_exists(self):
        # 判定は guard_image_layout() が取った podman image exists の rc を使い、呼び直さない（LY-7）。
        # 回数は変更前の c3c（8cd1b5e）で数えた値。
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(len(self.image_exists_calls()), IMAGE_EXISTS_CALLS_CLAUDE_LAUNCH)



class ClaudeBypassTests(LaunchCase):
    """#278: c3c claude --bypass だけが Claude を bypass mode で起動する。Claude 専用で、記憶に残さず、旧イメージ
    （label io.c3c.claude-permission-mode-support が 1 でない）では起動前に止める。"""

    def assert_rc2(self, result, message):
        out = result.stdout + result.stderr
        self.assertEqual(result.returncode, 2, out)
        self.assertIn(message, result.stderr)
        self.assertNotIn('不明なオプション', out)

    def image_exists_calls(self):
        return [c for c in self.calls if c['args'][:2] == ['image', 'exists']]

    def test_bypass_reaches_main_run(self):
        result = self.run_c3c('claude', '--bypass', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(self.main_runs()[0]['env']['CC_CLAUDE_PERMISSION_MODE'], 'bypass')
        self.assertIn('INFO: Claude を bypass mode', result.stderr)
        (self.root / 'calls').unlink()
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(self.main_runs()[0]['env']['CC_CLAUDE_PERMISSION_MODE'], 'auto')
        self.assertNotIn('INFO: Claude を bypass mode', result.stderr)

    def test_bypass_requires_final_agent_claude(self):
        self.approve_codex()
        for args in (['codex', '--bypass', str(self.proj)], ['--agent', 'codex', '--bypass', str(self.proj)]):
            with self.subTest(args=args):
                self.assert_rc2(self.run_c3c(*args), '--bypass は Claude 専用です。')
                self.assertEqual(self.main_runs(), [])
        self.set_pref('codex')
        self.assert_rc2(self.run_c3c('--bypass', str(self.proj)), '--bypass は Claude 専用です（選ばれた CLI: codex）')
        self.assertEqual(self.main_runs(), [])
        self.pref_file().unlink()
        result = self.run_c3c('--bypass', str(self.proj), tty=True, answer='2')
        self.assert_rc2(result, '--bypass は Claude 専用です（選ばれた CLI: codex）')
        self.assertEqual(self.main_runs(), [])
        pref = self.set_pref('claude')
        before = pref.read_bytes()
        result = self.run_c3c('--bypass', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.main_runs()[0]['env']['CC_CLAUDE_PERMISSION_MODE'], 'bypass')
        self.assertEqual(pref.read_bytes(), before)
        (self.root / 'calls').unlink()
        result = self.run_c3c(str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.main_runs()[0]['env']['CC_CLAUDE_PERMISSION_MODE'], 'auto')

    def test_bypass_option_errors(self):
        self.assert_rc2(self.run_c3c('claude', '--bypass', '--bypass', str(self.proj)), '--bypass は 1 回だけ指定してください。')
        for args in (['--bypass', '--clean', str(self.proj)], ['--bypass', '--clean'],
                     ['--check', '--clean-missing', '--bypass']):
            with self.subTest(args=args):
                self.assert_rc2(self.run_c3c(*args), '--bypass は --clean / --clean-missing と併用できません。')
                self.assertEqual(self.calls, [])
        self.assert_rc2(self.run_c3c('codex', '--read-only', '--bypass', str(self.proj)), '--bypass は Claude 専用です。')

    def test_bypass_refuses_image_without_label(self):
        for label, state in (('empty', {'permission_mode_support': ''}), ('other', {'permission_mode_support': '2'}),
                             ('inspect fails', {'permission_mode_inspect_rc': 125})):
            with self.subTest(case=label):
                self.state.pop('permission_mode_support', None)
                self.state.pop('permission_mode_inspect_rc', None)
                self.state.update(state)
                if (self.root / 'calls').exists():
                    (self.root / 'calls').unlink()
                result = self.run_c3c('claude', '--bypass', str(self.proj))
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.main_runs(), [])
                if label == 'inspect fails':
                    self.assertIn('--bypass への対応を確認できません', result.stderr)
                else:
                    self.assertIn('io.c3c.claude-permission-mode-support', result.stderr)
                    self.assertIn('-b で再ビルドしてください（#278）', result.stderr)
                result = self.run_c3c('claude', str(self.proj))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.state.pop('permission_mode_inspect_rc', None)
        # -b は既存イメージ（label なし）の事前検査を飛ばし、作り直したイメージ（label あり）を固定して起動する。
        # 作り直したイメージにも label が無ければ、固定の検査（Task 6）で止まる。
        self.state['permission_mode_support'] = ''
        self.state['build_permission_mode_support'] = '1'
        result = self.run_c3c('claude', '-b', '--bypass', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.state['permission_mode_support'] = ''
        self.state['build_permission_mode_support'] = ''
        result = self.run_c3c('claude', '-b', '--bypass', str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.main_runs(), [])
        self.state['permission_mode_support'] = ''
        result = self.run_c3c('--check', '--bypass', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('結果: FAIL', result.stdout)
        self.assertIn('io.c3c.claude-permission-mode-support', result.stdout + result.stderr)
        self.state['permission_mode_support'] = '1'
        result = self.run_c3c('--check', '--bypass', str(self.proj))
        self.assertIn('[OK]   Claude bypass mode: io.c3c.claude-permission-mode-support=1', result.stdout)
        result = self.run_c3c('--check', str(self.proj))
        self.assertNotIn('Claude bypass mode', result.stdout)

    def test_bypass_launch_does_not_add_image_exists_calls(self):
        result = self.run_c3c('claude', '--bypass', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(len(self.image_exists_calls()), IMAGE_EXISTS_CALLS_CLAUDE_LAUNCH)

    def test_bypass_pins_main_run_to_checked_image_id(self):
        self.state['image_id'] = 'cd' * 32
        result = self.run_c3c('claude', '--bypass', str(self.proj))
        self.assert_single_run(result, 'claude')
        run = self.main_runs()[0]
        self.assertEqual(len(self.pin_args(run)), 1, run['args'])
        self.assertEqual(run['env']['C3C_IMAGE_REF'], 'cd' * 32)
        inspects = self.pin_inspects()
        self.assertEqual(len(inspects), 1, inspects)
        fmt = ' '.join(inspects[0][1]['args'])
        for label in ('io.c3c.claude-permission-mode-support', 'io.c3c.image-layout', 'io.c3c.claude-managed-settings'):
            self.assertIn(label, fmt)
        self.assertIn('INFO: 起動するイメージを ID ' + 'cd' * 32 + ' に固定します。', result.stderr)

    def test_bypass_refuses_when_label_read_with_id_differs(self):
        # 名前で読んだ label は合っていても、起動に使う ID と一緒に読んだ値が違えば止める（作り直しの競合）。
        good = 'ab' * 32 + '|1|3|1\n'
        cases = (
            ('permission label', {'pinned_label': ''}, '--bypass に対応していません'),
            ('layout label', {'pinned_layout': '2'}, '--bypass に対応していません'),
            ('managed label', {'pinned_managed': ''}, '--bypass に対応していません'),
            ('short id', {'image_id': 'abc'}, 'ID と label を読めません'),
            ('prefixed id', {'image_id': 'sha256:' + 'ab' * 32}, 'ID と label を読めません'),
            ('upper id', {'image_id': 'AB' * 32}, 'ID と label を読めません'),
            ('63 digits', {'image_id': 'a' * 63}, 'ID と label を読めません'),
            ('extra line', {'pin_output': good + 'x\n'}, 'ID と label を読めません'),
            ('extra field', {'pin_output': 'ab' * 32 + '|1|3|1|1\n'}, 'ID と label を読めません'),
            ('blank lines after', {'pin_output': good + '\n'}, 'ID と label を読めません'),
            ('no final newline', {'pin_output': good[:-1]}, 'ID と label を読めません'),
            ('inspect fails', {'pin_inspect_rc': 125}, '起動するイメージを固定できません'),
        )
        for label, state, message in cases:
            with self.subTest(case=label):
                for key in ('pinned_label', 'pinned_layout', 'pinned_managed', 'image_id', 'pin_output', 'pin_inspect_rc'):
                    self.state.pop(key, None)
                self.state.update(state)
                result = self.run_c3c('claude', '--bypass', str(self.proj))
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.main_runs(), [])

    def test_rebuild_bypass_pins_after_build(self):
        for label, args, state in (('-b', ('claude', '-b', '--bypass'), {}),
                                   ('unbuilt', ('claude', '--bypass'), {'image_exists': False})):
            with self.subTest(case=label):
                self.state.update(state)
                self.state['image_id'] = 'ef' * 32
                result = self.run_c3c(*args, str(self.proj))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                build = next(i for i, c in enumerate(self.calls) if c['args'][:1] == ['compose'] and 'build' in c['args'])
                self.assertLess(build, self.pin_inspects()[0][0])
                self.assertEqual(self.pin_args(self.compose_calls('build')[0]), [])
                self.assertEqual(self.main_runs()[0]['env']['C3C_IMAGE_REF'], 'ef' * 32)

    def test_help_documents_bypass(self):
        result = self.run_c3c('--help')
        self.assertEqual(result.returncode, 0)
        self.assertIn('--bypass', result.stdout)
        self.assertIn('Claude 専用', result.stdout)


class RunImagePinTests(LaunchCase):
    """#281: すべての本起動（Claude・Codex、--bypass の有無によらず）を、ビルドの後に読んだイメージの ID に固定する。
    --bypass でない起動で ID を読めなければ、止めずに名前で起動する（--bypass の固定の失敗は ClaudeBypassTests）。"""

    def test_every_main_run_pins_image_id(self):
        self.approve_codex()
        for agent in ('claude', 'codex'):
            with self.subTest(agent=agent):
                self.state['image_id'] = '9c' * 32
                result = self.run_c3c(agent, str(self.proj))
                run = self.assert_single_run(result, agent)
                self.assertEqual(len(self.pin_args(run)), 1, run['args'])
                self.assertEqual(run['env']['C3C_IMAGE_REF'], '9c' * 32)
                inspects = self.pin_inspects()
                self.assertEqual(len(inspects), 1, inspects)
                fmt_args = inspects[0][1]['args']
                self.assertEqual(fmt_args[fmt_args.index('--format') + 1], '{{.Id}}')
                self.assertIn('INFO: 起動するイメージを ID ' + '9c' * 32 + ' に固定します。', result.stderr)
                for pre in self.preflight_calls():
                    self.assertEqual(self.pin_args(pre), [], pre['args'])
                if agent == 'codex':
                    self.assertEqual(len(self.preflight_calls()), 1)

    def test_non_bypass_pin_failure_runs_by_name(self):
        cases = (
            ('inspect fails', {'pin_inspect_rc': 125}),
            ('short id', {'image_id': 'abc'}),
            ('prefixed id', {'image_id': 'sha256:' + 'ab' * 32}),
            ('upper id', {'image_id': 'AB' * 32}),
            ('two lines', {'pin_output': 'ab' * 32 + '\n' + 'cd' * 32 + '\n'}),
        )
        for label, state in cases:
            with self.subTest(case=label):
                for key in ('image_id', 'pin_output', 'pin_inspect_rc'):
                    self.state.pop(key, None)
                self.state.update(state)
                result = self.run_c3c('claude', str(self.proj))
                run = self.assert_single_run(result, 'claude')
                self.assertEqual(self.pin_args(run), [], run['args'])
                self.assertEqual(run['env']['C3C_IMAGE_REF'], '')
                self.assertIn('起動するイメージを ID に固定せず、名前で起動します', result.stderr)
        with self.subTest(case='no override file'):
            # compose.image-pin.yml が無いときは、固定の前に境界アセットのハッシュの段で止まり、名前でも起動しない
            # （pin_run_image() の「無ければ名前で起動」の道には届かない）。
            for key in ('image_id', 'pin_output', 'pin_inspect_rc'):
                self.state.pop(key, None)
            (self.runner / 'compose.image-pin.yml').unlink()
            result = self.run_c3c('claude', str(self.proj))
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.main_runs(), [])
            self.assertIn('compose.image-pin.yml', result.stderr)
            self.assertIn('境界アセットのハッシュを計算できませんでした', result.stderr)

    def test_check_does_not_pin(self):
        for args in (('--check',), ('--check', '--bypass')):
            with self.subTest(args=args):
                result = self.run_c3c(*args, str(self.proj))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.pin_inspects(), [])
                self.assertEqual(self.compose_calls('run'), [])

    def test_shell_value_cannot_choose_pinned_id(self):
        self.state['image_id'] = '12' * 32
        result = self.run_c3c('claude', str(self.proj),
                              env_extra={'C3C_IMAGE_REF': 'evil', 'RUN_IMAGE_PIN_ARGS': '-f /evil.yml'})
        run = self.assert_single_run(result, 'claude')
        self.assertEqual(len(self.pin_args(run)), 1, run['args'])
        self.assertNotIn('/evil.yml', run['args'])
        self.assertEqual(run['env']['C3C_IMAGE_REF'], '12' * 32)
        self.state['image_id'] = '34' * 32
        result = self.run_c3c('claude', '--bypass', str(self.proj), env_extra={'C3C_IMAGE_REF': 'evil'})
        self.assert_single_run(result, 'claude')
        self.assertEqual(self.main_runs()[0]['env']['C3C_IMAGE_REF'], '34' * 32)



# #281: compose*.yml の rw の bind の source に使う変数（c3c の RW_MOUNT_SOURCE_KEYS と一致させる）。
RW_MOUNT_SOURCE_KEYS = {'CLAUDE_CONFIG_DIR', 'CONTEXT', 'EXTRA_MOUNT', 'SHARED_MOUNT', 'CODEX_DIR', 'C3C_HOME_MOUNT_SOURCE'}


def compose_rw_bind_sources(text):
    """compose の volumes の中の、:ro の付かない短い書式の bind と、read_only: true の無い長い書式の bind の
    source から、${ の直後の変数名（無ければ source そのもの）を集める。コメント（行頭か空白の後の #）は落として読み、
    volumes: と同じインデントのリストも volumes の中として読む。読めない書き方は ValueError にする。"""
    found = set()
    lines = [re.sub(r'(^|\s)#.*$', '', line).rstrip() for line in text.splitlines()]
    volumes_indent = None
    i = 0
    while i < len(lines):
        line = lines[i]
        indent = len(line) - len(line.lstrip(' '))
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if volumes_indent is not None and (indent < volumes_indent
                                           or (indent == volumes_indent
                                               and not (stripped == '-' or stripped.startswith('- ')))):
            volumes_indent = None
        if stripped == 'volumes:':
            volumes_indent = indent
            i += 1
            continue
        if stripped.startswith('volumes:'):
            raise ValueError(f'volumes の書き方を読めません: {stripped}')
        if volumes_indent is None:
            i += 1
            continue
        if stripped.startswith('- type:'):
            kind = stripped[len('- type:'):].strip()
            if not re.fullmatch(r'[a-z]+', kind):
                raise ValueError(f'volumes の書き方を読めません: {stripped}')
            fields = {}
            j = i + 1
            while j < len(lines):
                inner = lines[j]
                inner_indent = len(inner) - len(inner.lstrip(' '))
                if inner.strip() and (inner_indent <= indent or inner.strip().startswith('- ')):
                    break
                if ':' in inner:
                    key, _, value = inner.strip().partition(':')
                    fields[key.strip()] = value.strip()
                j += 1
            if kind == 'bind' and fields.get('read_only') != 'true':
                source = fields.get('source', '')
                match = re.match(r'\$\{(\w+)', source)
                found.add(match.group(1) if match else source)
            i = j
            continue
        # 引用・空白を含む書き方などは読めないので、黙って落とさずに止める（突き合わせが赤にならなくなるため）。
        part = r'(?:\$\{[^}]*\}|[^:\s"\'$])+'
        match = re.match(r'- (' + part + r'):((?:' + part + r'|:)+)$', stripped)
        if not match:
            raise ValueError(f'volumes の書き方を読めません: {stripped}')
        if not re.search(r':ro$', match.group(2)):
            name = re.match(r'\$\{(\w+)', match.group(1))
            found.add(name.group(1) if name else match.group(1))
        i += 1
    return found


class LaunchIdentityTests(LaunchCase):
    """#281: 本起動のたびに起動の身元情報（イメージ ID・プロジェクト名・.c3c の指紋）を作り、本起動にだけ渡して後で消す。
    置き場がその起動の rw のマウントから届くときは渡さない。渡すかどうかで起動は止めない。"""

    def identity_dir(self, path=None):
        return self.state_dir / 'launch-identity' / self.project_name(path)

    def launch_files(self, path=None):
        directory = self.identity_dir(path)
        return sorted(p.name for p in directory.glob('launch.*')) if directory.is_dir() else []

    def reset_conf(self, *, codex=False):
        shutil.rmtree(self.conf, ignore_errors=True)
        self.conf.mkdir()
        (self.conf / 'packages.txt').write_text('htop\n')
        if codex:
            (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\n')
            (self.conf / 'codex-version.txt').write_text(SUPPORTED + '\n')
            (self.conf / 'node-version.txt').write_text('22\n')

    def main_identity(self, result):
        """本起動に渡った身元情報のパスと、記録した中身を返す。"""
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        path = run['env']['C3C_LAUNCH_IDENTITY_FILE']
        self.assertTrue(path, result.stderr)
        self.assertTrue(run.get('identity', {}).get('exists'), run)
        return run, path, json.loads(run['identity']['content'])

    def assert_withheld(self, result, key=None):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertFalse(run['env']['C3C_LAUNCH_IDENTITY_FILE'], run['env'])
        lines = [line for line in result.stderr.splitlines() if line.startswith('INFO: 起動の身元情報を渡しません（')]
        self.assertEqual(len(lines), 1, result.stderr)
        if key:
            self.assertIn(key, lines[0])
        self.assertEqual(self.launch_files(), [])

    def fake_command(self, name, script):
        fake_bin = self.root / ('fake-' + name)
        fake_bin.mkdir(exist_ok=True)
        (fake_bin / name).write_text(script)
        (fake_bin / name).chmod(0o755)
        return str(fake_bin) + ':' + self.env['PATH']

    def fake_mktemp(self, action):
        """起動の身元情報のテンプレート（launch. で始まる名前）のときだけ、本物の mktemp でファイルを作ってから action を
        行う mktemp（f は mktemp が出した名前）。"""
        real = shutil.which('mktemp')
        return self.fake_command('mktemp', '#!/bin/sh\n'
                                 'case "$*" in launch.*|*/launch.*) ;; *) exec ' + real + ' "$@" ;; esac\n'
                                 'f=$(' + real + ' "$@") || exit 1\n' + action + '\n')

    def test_main_run_gets_launch_identity(self):
        cases = (('claude', ('claude',)), ('claude -b', ('claude', '-b')), ('codex', ('codex',)))
        for label, args in cases:
            with self.subTest(case=label):
                self.reset_conf(codex=label == 'codex')
                if label == 'codex':
                    self.approve_codex()
                self.state['image_id'] = 'cd' * 32
                rc, reference = reference_fingerprint(self.conf, self.env)
                self.assertEqual(rc, 0)
                result = self.run_c3c(*args, str(self.proj))
                run, path, doc = self.main_identity(result)
                content = run['identity']['content']
                self.assertTrue(content.endswith('}\n'), content)
                self.assertEqual(content.count('\n'), 1, content)
                self.assertEqual(list(doc), IDENTITY_KEYS)
                self.assertEqual(doc['version'], 1)
                self.assertEqual(doc['image_id'], 'cd' * 32)
                project = run['args'][run['args'].index('-p') + 1]
                self.assertEqual(doc['project_name'], project)
                self.assertEqual(doc['project_config_sha256'], reference)
                self.assertEqual(run['identity']['mode'], '0o600')
                self.assertTrue(path.startswith(str(self.state_dir / 'launch-identity' / project / 'launch.')), path)
                self.assertFalse(os.path.lexists(path))
                self.assertIn('INFO: 起動の身元情報を /etc/c3c/launch-identity.json に読み取り専用で渡します', result.stderr)

    def test_identity_image_id_null_when_not_pinned(self):
        self.state['pin_inspect_rc'] = 125
        result = self.run_c3c('claude', str(self.proj))
        run, path, doc = self.main_identity(result)
        self.assertIsNone(doc['image_id'])
        self.assertEqual(doc['project_name'], self.project_name())
        self.assertRegex(doc['project_config_sha256'], r'^[0-9a-f]{64}$')

    def test_identity_fingerprint_matches_reference_with_symlinks(self):
        outside = self.root / 'outside'
        (outside / 'dir').mkdir(parents=True)
        (outside / 'file.txt').write_text('outside\n')
        (outside / 'dir' / 'inner.txt').write_text('inner\n')
        self.reset_conf()
        (self.conf / 'fp-file-link').symlink_to(outside / 'file.txt')
        (self.conf / 'fp-dir-link').symlink_to(outside / 'dir')
        (self.conf / 'fp-nested' / 'deeper').mkdir(parents=True)
        (self.conf / 'fp-nested' / 'deeper' / 'leaf.txt').write_text('leaf\n')
        (self.conf / 'fp-empty').write_text('')
        rc, reference = reference_fingerprint(self.conf, self.env)
        self.assertEqual(rc, 0)
        self.assertRegex(reference, r'^[0-9a-f]{64}$')
        result = self.run_c3c('claude', str(self.proj))
        self.assertEqual(self.main_identity(result)[2]['project_config_sha256'], reference)
        shutil.rmtree(self.conf)
        self.conf.mkdir()
        self.assertEqual(reference_fingerprint(self.conf, self.env), (0, EMPTY_C3C_FINGERPRINT))
        result = self.run_c3c('claude', str(self.proj))
        self.assertEqual(self.main_identity(result)[2]['project_config_sha256'], EMPTY_C3C_FINGERPRINT)

    def test_identity_fingerprint_null_cases(self):
        cases = ['missing', 'broken symlink']
        if os.geteuid() != 0:
            cases.append('unreadable file')
        for label in cases:
            with self.subTest(case=label):
                self.reset_conf()
                if label == 'missing':
                    shutil.rmtree(self.conf)
                elif label == 'broken symlink':
                    (self.conf / 'fp-broken').symlink_to(self.root / 'nonexistent')
                else:
                    (self.conf / 'fp-unreadable').write_text('secret\n')
                    (self.conf / 'fp-unreadable').chmod(0)
                self.assertNotEqual(reference_fingerprint(self.conf, self.env)[0], 0)
                result = self.run_c3c('claude', str(self.proj))
                run, path, doc = self.main_identity(result)
                self.assertIsNone(doc['project_config_sha256'])
                self.assertEqual(doc['project_name'], self.project_name())

    def test_identity_fingerprint_null_when_a_scan_fails(self):
        real = shutil.which('readlink')
        path = self.fake_command('readlink', '#!/bin/sh\n'
                                 'case "$(pwd -P)" in */.c3c) exit 1 ;; esac\n'
                                 'exec ' + real + ' "$@"\n')
        (self.root / 'outside.txt').write_text('outside\n')
        (self.conf / 'fp-link').symlink_to(self.root / 'outside.txt')
        rc, reference = reference_fingerprint(self.conf, dict(self.env, PATH=path))
        self.assertEqual(rc, 0)  # 参照のコマンドは symlink の一覧の段の失敗を隠す
        self.assertRegex(reference, r'^[0-9a-f]{64}$')
        result = self.run_c3c('claude', str(self.proj), env_extra={'PATH': path})
        self.assertIsNone(self.main_identity(result)[2]['project_config_sha256'])

    def test_identity_env_created_at_first_snapshot_is_read(self):
        # .c3c/env を読むかは 1 回目の snapshot の後に決める（PR 後レビューの Codex I2）。1 回目の snapshot の最初の段
        # （.c3c への道筋の最初の find）で env ができる場面: env を読まないまま env 入りの指紋を渡さない。
        self.reset_conf()  # env の無い .c3c から始める
        env_file = self.conf / 'env'
        marker = self.root / 'env-created'
        real = shutil.which('find')
        path = self.fake_command('find', '#!/bin/sh\n'
                                 'case "$*" in *"-maxdepth 0 -printf %y %i %C@"*)\n'
                                 '  if [ ! -e ' + shlex.quote(str(marker)) + ' ]; then\n'
                                 '    : > ' + shlex.quote(str(marker)) + '\n'
                                 "    printf 'TZ=Etc/GMT+7\\n' > " + shlex.quote(str(env_file)) + '\n'
                                 '  fi ;;\n'
                                 'esac\n'
                                 'exec ' + real + ' "$@"\n')
        result = self.run_c3c('claude', str(self.proj), env_extra={'PATH': path})
        self.assertTrue(marker.exists())
        run, _, doc = self.main_identity(result)
        self.assertEqual(run['env']['TZ'], 'Etc/GMT+7', result.stderr)
        self.assertEqual(reference_fingerprint(self.conf, self.env), (0, doc['project_config_sha256']))
        self.assertIn('env', [p.name for p in self.conf.iterdir()])

    def test_identity_withheld_when_reachable_from_rw_mount(self):
        local = self.home / '.local'
        extra = self.root / 'extra'

        def reset():
            if local.is_symlink():
                local.unlink()
            elif local.exists():
                shutil.rmtree(local)
            claude = self.home / '.claude'
            if claude.is_symlink():
                claude.unlink()
                claude.mkdir()
            shutil.rmtree(extra, ignore_errors=True)
            shutil.rmtree(self.proj / 'local', ignore_errors=True)
            shutil.rmtree(self.root / 'elsewhere', ignore_errors=True)
            (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\n')

        def extra_is_state():
            (local / 'state').mkdir(parents=True)
            (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nEXTRA_MOUNT={local / "state"}\n')
            return 'claude'

        def shared_is_local():
            local.mkdir()
            (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nSHARED_MOUNT={local}\n')
            return 'claude'

        def codex_dir_is_state():
            (local / 'state').mkdir(parents=True, mode=0o700)
            local.chmod(0o700)
            (local / 'state').chmod(0o700)
            (self.conf / 'env').write_text(f'CODEX_DIR={local / "state"}\n')
            self.approve_codex()
            return 'codex'

        def local_points_into_project():
            (self.proj / 'local').mkdir()
            local.symlink_to(self.proj / 'local')
            return 'claude'

        def symlink_step_inside_extra():
            # 置き場の実体は rw の外にあるが、途中の段（symlink）が EXTRA_MOUNT の中にある。
            (self.root / 'elsewhere').mkdir()
            extra.mkdir()
            (extra / 'link').symlink_to(self.root / 'elsewhere')
            local.symlink_to(extra / 'link')
            (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nEXTRA_MOUNT={extra}\n')
            return 'claude'

        def claude_dir_points_at_state():
            (local / 'state').mkdir(parents=True)
            shutil.rmtree(self.home / '.claude')
            (self.home / '.claude').symlink_to(local / 'state')
            return 'claude'

        cases = (
            ('EXTRA_MOUNT', extra_is_state),
            ('SHARED_MOUNT', shared_is_local),
            ('CODEX_DIR', codex_dir_is_state),
            ('CONTEXT', local_points_into_project),
            ('EXTRA_MOUNT', symlink_step_inside_extra),
            ('CLAUDE_CONFIG_DIR', claude_dir_points_at_state),
        )
        for key, setup in cases:
            with self.subTest(case=setup.__name__):
                reset()
                agent = setup()
                result = self.run_c3c(agent, str(self.proj))
                self.assert_withheld(result, key)

    def test_identity_withheld_when_rw_source_is_bind_alias(self):
        local = self.home / '.local'
        alias = self.root / 'alias'
        local.mkdir()
        alias.mkdir()
        if shutil.which('unshare') is None:
            self.skipTest('unshare がありません')
        probe = subprocess.run(['unshare', '--user', '--map-root-user', '--mount', 'sh', '-c', 'mount --bind "$1" "$2"',
                                'sh', str(local), str(alias)], capture_output=True, text=True)
        if probe.returncode != 0:
            self.skipTest('unshare --user --mount か mount --bind を使えません: ' + probe.stderr.strip())
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nEXTRA_MOUNT={alias}\n')
        prefix = ('unshare', '--user', '--map-root-user', '--mount', 'bash', '-c',
                  'mount --bind "$1" "$2" && shift 2 && exec bash "$@"', 'sh', str(local), str(alias))
        result = self.run_entry(self.c3c, 'claude', str(self.proj), command_prefix=prefix)
        self.assert_withheld(result, 'EXTRA_MOUNT')

    def test_identity_path_cannot_be_injected(self):
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nC3C_LAUNCH_IDENTITY_FILE=/evil\n')
        result = self.run_c3c('claude', str(self.proj))
        self.assertIn('キー C3C_LAUNCH_IDENTITY_FILE は c3c が解釈しないため無視します', result.stderr)
        run, path, doc = self.main_identity(result)
        self.assertTrue(path.startswith(str(self.identity_dir()) + '/launch.'), path)
        (self.home / '.local/state').mkdir(parents=True, exist_ok=True)
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nEXTRA_MOUNT={self.home / ".local/state"}\n')
        result = self.run_c3c('claude', str(self.proj), env_extra={'C3C_LAUNCH_IDENTITY_FILE': '/evil'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertEqual(run['env']['C3C_LAUNCH_IDENTITY_FILE'], '')

    def test_identity_leaves_other_launch_files(self):
        directory = self.identity_dir()
        directory.mkdir(parents=True)
        (directory / 'launch.other').write_text('x')
        result = self.run_c3c('claude', str(self.proj))
        run, path, doc = self.main_identity(result)
        self.assertNotEqual(path, str(directory / 'launch.other'))
        self.assertEqual((directory / 'launch.other').read_text(), 'x')
        self.assertEqual(self.launch_files(), ['launch.other'])

    def test_identity_removed_after_failed_run(self):
        self.state['run_rc'] = 3
        result = self.run_c3c('claude', str(self.proj))
        self.assertEqual(result.returncode, 3, result.stderr)
        (run,) = self.main_runs()
        self.assertTrue(run['identity']['exists'], run)
        self.assertFalse(os.path.lexists(run['env']['C3C_LAUNCH_IDENTITY_FILE']))
        self.assertEqual(self.launch_files(), [])

    def test_identity_removed_when_launcher_gets_signal(self):
        for sig in ('INT', 'TERM', 'HUP'):
            with self.subTest(signal=sig):
                self.state['signal_parent'] = sig
                result = self.run_c3c('claude', str(self.proj))
                self.assertEqual(result.returncode, SIGNAL_EXIT[sig], result.stderr)
                (run,) = self.main_runs()
                self.assertTrue(run['identity']['exists'], run)
                self.assertFalse(os.path.lexists(run['env']['C3C_LAUNCH_IDENTITY_FILE']))
                self.assertEqual(self.launch_files(), [])

    def test_identity_removed_when_launcher_gets_two_signals(self):
        # 端末を閉じると、launcher に SIGHUP が 2 回続けて届く。1 回目の後始末の途中に 2 回目が来ても残さない。
        # 残るかどうかは間隔で変わるので、いくつかの間隔でくり返す（ログアウトの TERM の後の HUP も見る）。
        # 信号の trap が無いと 0.05〜0.5ms で、後始末の先頭の無視だけだと 0.01〜0.05ms で残った（このホストで測った）。
        # 補助の試験: 赤になるかは間隔とホストの速さで変わる。後始末の途中に信号が届く場面は、結果の決まる
        # test_identity_removed_when_signal_arrives_during_cleanup が見る。
        # 本起動の子が信号の後も残る形と、1 回目で死ぬ形の両方で見る（偽の podman の signal_group）。
        helper = self.root / 'signal-helper.py'
        helper.write_text(SIGNAL_HELPER)
        for sender, signals, gap, attempt in itertools.product(
                ('podman', 'helper'), (('HUP', 'HUP'), ('TERM', 'HUP')),
                (0.00001, 0.00002, 0.00003, 0.00005, 0.0001, 0.0002, 0.0005), range(2)):
            with self.subTest(sender=sender, signals=signals, gap=gap, attempt=attempt):
                for left in self.identity_dir().glob('launch.*'):
                    left.unlink()  # 前の回に残ったものを数えない
                self.state['signal_group'] = {'sender': sender, 'signals': list(signals), 'gap': gap,
                                              'helper': str(helper)}
                result = self.run_c3c('claude', str(self.proj))
                # 2 つの信号が本起動の終わる前に揃うと、bash は番号の小さい HUP の trap を先に走らせる。
                self.assertIn(result.returncode, {SIGNAL_EXIT[s] for s in signals}, result.stderr)
                (run,) = self.main_runs()
                self.assertTrue(run['identity']['exists'], run)
                self.assertEqual(self.launch_files(), [])

    def test_launcher_waits_for_main_run_on_signal(self):
        # launcher にだけ INT・TERM・HUP が届いても、本起動のコマンドが終わるまで待ってから終わる（2026-12-11 に jj1xgo が
        # この振る舞いを選んだ）。渡す起動・渡さない起動・ファイルを作れない起動のどれでも同じにする。
        local = self.home / '.local'
        paths = {
            'published': ({}, None),
            'withheld': ({}, f'CODEX_DIR={self.codex_dir}\nEXTRA_MOUNT={local / "state"}\n'),
            'creation failed': ({'PATH': self.fake_mktemp('exit 1')}, None),
        }
        original_env = (self.conf / 'env').read_text()
        out = self.root / 'linger.json'
        for label, (env_extra, conf_env) in paths.items():
            (self.conf / 'env').write_text(conf_env or original_env)
            for sig in ('INT', 'TERM', 'HUP'):
                with self.subTest(path=label, signal=sig):
                    self.state.update({'signal_parent': sig, 'run_linger': 0.5, 'linger_out': str(out)})
                    result = self.run_c3c('claude', str(self.proj), env_extra=env_extra)
                    self.assertEqual(json.loads(out.read_text()), {'launcher_gone_after': None}, result.stderr)
                    self.assertEqual(result.returncode, SIGNAL_EXIT[sig], result.stderr)
                    self.assertEqual(len(self.main_runs()), 1)
                    self.assertEqual(self.launch_files(), [])

    def test_identity_removed_when_signal_arrives_during_cleanup(self):
        # 本起動が普通に終わった後の後始末（EXIT の trap の rm）の途中に信号が来ても、rm が死なずにファイルを消す。
        # 偽の rm は、身元情報の置き場を消すときだけ、自分のプロセスグループ（launcher を含む）に信号を送ってから本物の rm になる。
        real = shutil.which('rm')
        for sig in ('HUP', 'TERM', 'INT'):
            with self.subTest(signal=sig):
                for left in self.identity_dir().glob('launch.*'):
                    left.unlink()  # 前の回に残ったものを数えない
                path = self.fake_command('rm', '#!/bin/sh\n'
                                         'case "$*" in */launch-identity/*) kill -s ' + sig + ' 0 ;; esac\n'
                                         'exec ' + real + ' "$@"\n')
                result = self.run_c3c('claude', str(self.proj), env_extra={'PATH': path})
                (run,) = self.main_runs()
                self.assertTrue(run['identity']['exists'], run)
                self.assertEqual(self.launch_files(), [])
                self.assertEqual(result.returncode, 0, result.stderr)  # 終了コードは本 run のまま

    def test_identity_removed_when_creation_fails_midway(self):
        path = self.fake_mktemp('exit 1')
        result = self.run_c3c('claude', str(self.proj), env_extra={'PATH': path})
        self.assert_withheld(result)

    def test_identity_removed_when_signal_arrives_before_publish(self):
        for sig in ('TERM', 'INT', 'HUP'):
            with self.subTest(signal=sig):
                path = self.fake_mktemp('pid=${f##*launch.}; pid=${pid%%.*}\n'
                                        'kill -s ' + sig + ' "$pid"\nsleep 0.5\nprintf \'%s\\n\' "$f"')
                result = self.run_c3c('claude', str(self.proj), env_extra={'PATH': path})
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.main_runs(), [])
                time.sleep(1)
                self.assertTrue(self.identity_dir().is_dir())
                self.assertEqual(self.launch_files(), [])

    def test_identity_removed_when_write_fails(self):
        if os.geteuid() == 0:
            self.skipTest('root は mode 400 のファイルにも書ける')
        path = self.fake_mktemp('chmod 400 "$f"\nprintf \'%s\\n\' "$f"')
        result = self.run_c3c('claude', str(self.proj), env_extra={'PATH': path})
        self.assert_withheld(result)

    def test_identity_withheld_when_dir_cannot_be_made(self):
        self.state_dir.mkdir(parents=True)
        (self.state_dir / 'launch-identity').write_text('')
        result = self.run_c3c('claude', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertFalse(run['env']['C3C_LAUNCH_IDENTITY_FILE'], run['env'])
        self.assertIn('INFO: 起動の身元情報を渡しません（', result.stderr)

    def outside_tree(self, top):
        """top とその下の項目の（相対パス, mode）の一覧（symlink は辿らない）。"""
        return sorted((str(p.relative_to(top)), oct(p.lstat().st_mode)) for p in [top, *top.rglob('*')])

    def test_identity_store_symlink_is_not_followed(self):
        # 置き場の途中（launch-identity かプロジェクトのディレクトリ）が symlink なら、辿って作らず・chmod せず、渡さない
        # （PR 後レビューの Codex I3）。リンク先の中身と mode は変わらない。
        store = self.state_dir / 'launch-identity'
        for part in ('launch-identity', 'project'):
            with self.subTest(part=part):
                if store.is_symlink():
                    store.unlink()
                shutil.rmtree(store, ignore_errors=True)
                outside = self.root / ('outside-' + part)
                (outside / 'sub').mkdir(parents=True)
                (outside / 'keep').write_text('keep\n')
                outside.chmod(0o755)
                if part == 'launch-identity':
                    self.state_dir.mkdir(parents=True, exist_ok=True)
                    store.symlink_to(outside)
                else:
                    store.mkdir(parents=True)
                    self.identity_dir().symlink_to(outside)
                before = self.outside_tree(outside)
                result = self.run_c3c('claude', str(self.proj))
                self.assert_withheld(result, 'symlink')
                self.assertEqual(self.outside_tree(outside), before)

    def swap_target(self):
        """差し替え先の外のディレクトリ（中身と mode を後で比べる）と、その時点の一覧を返す。"""
        outside = self.root / 'outside'
        (outside / 'sub').mkdir(parents=True)
        (outside / 'keep').write_text('keep\n')
        outside.chmod(0o755)
        return outside, self.outside_tree(outside)

    def assert_withheld_outside_kept(self, result, outside, before):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertFalse(run['env']['C3C_LAUNCH_IDENTITY_FILE'], run['env'])
        self.assertIn('INFO: 起動の身元情報を渡しません（', result.stderr)
        self.assertEqual(self.outside_tree(outside), before)

    def test_identity_store_swapped_when_creation_starts_is_not_followed(self):
        # 置き場を確かめた後、作る段の始め（state ディレクトリの mkdir -p。5822f7a では置き場の mkdir -p）で launch-identity が
        # symlink に差し替わっても、作る段（launch_identity_enter()）が辿らない（launch_identity_check_dir() の判定より後）。
        store = self.state_dir / 'launch-identity'
        outside, before = self.swap_target()
        marker = self.root / 'swapped'
        q = shlex.quote
        script = ('#!/bin/sh\n'
                  'case "$*" in ' + q('-p -- ' + str(self.state_dir)) + '|' + q('-p -- ' + str(self.identity_dir())) + ')\n'
                  '  if [ ! -e ' + q(str(marker)) + ' ]; then\n'
                  '    : > ' + q(str(marker)) + '\n'
                  '    if [ -d ' + q(str(store)) + ' ]; then mv ' + q(str(store)) + ' ' + q(str(store) + '.moved') + '; fi\n'
                  '    ln -s ' + q(str(outside)) + ' ' + q(str(store)) + '\n'
                  '  fi ;;\n'
                  'esac\n'
                  'exec ' + shutil.which('mkdir') + ' "$@"\n')
        result = self.run_c3c('claude', str(self.proj), env_extra={'PATH': self.fake_command('mkdir', script)})
        self.assertTrue(marker.exists())
        self.assert_withheld_outside_kept(result, outside, before)

    def test_identity_store_swapped_after_lstat_is_not_followed(self):
        # 置き場の段を lstat で確かめた直後に symlink へ差し替えても、入った先の device と inode を照らして辿らない
        # （cd -P の PWD は文字列で解決した名前で、入った先を表さない）。
        outside, before = self.swap_target()
        marker = self.root / 'swapped'
        q = shlex.quote
        script = ('#!/bin/sh\n'
                  'out=$(' + shutil.which('stat') + ' "$@"); rc=$?\n'
                  'case "$*" in *"%F %d:%i -- ./launch-identity")\n'
                  '  if [ ! -e ' + q(str(marker)) + ' ]; then\n'
                  '    : > ' + q(str(marker)) + '\n'
                  '    mv launch-identity launch-identity.moved && ln -s ' + q(str(outside)) + ' launch-identity\n'
                  '  fi ;;\n'
                  'esac\n'
                  "printf '%s\\n' \"$out\"\n"
                  'exit $rc\n')
        result = self.run_c3c('claude', str(self.proj), env_extra={'PATH': self.fake_command('stat', script)})
        self.assertTrue(marker.exists())
        self.assert_withheld_outside_kept(result, outside, before)

    def test_identity_cleanup_does_not_follow_store_swapped_during_run(self):
        # 本起動の間に launch-identity が symlink に差し替わっても、後始末はリンクを辿って launch.<PID>.* を消さない。
        outside = self.root / 'outside'
        outside.mkdir()
        self.state['swap_store_on_run'] = {'store': str(self.state_dir / 'launch-identity'), 'outside': str(outside),
                                           'project': self.project_name()}
        result = self.run_c3c('claude', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(list((outside / self.project_name()).glob('launch.*.decoy'))), 1)
        self.assertIn('WARNING: 起動の身元情報のファイルを削除できません', result.stderr)

    def test_rw_mount_sources_are_all_checked(self):
        found = set()
        for path in sorted(REPO.glob('compose*.yml')):
            found |= compose_rw_bind_sources(path.read_text())
        self.assertEqual(found, RW_MOUNT_SOURCE_KEYS)
        match = re.search(r'^RW_MOUNT_SOURCE_KEYS=\(([^)]*)\)', (REPO / 'c3c').read_text(), re.M)
        self.assertIsNotNone(match, 'c3c に RW_MOUNT_SOURCE_KEYS がありません')
        self.assertEqual(set(match.group(1).split()), RW_MOUNT_SOURCE_KEYS)

    def test_rw_bind_parser_rejects_unknown_volume_syntax(self):
        # 読めない書き方（引用した短い書式など）の rw の bind を黙って落とすと、上の突き合わせが赤にならない。
        head = 'services:\n  a:\n    volumes:\n'
        self.assertEqual(compose_rw_bind_sources(head + '      - ${EXTRA_MOUNT:-/dev/null}:/extra\n'), {'EXTRA_MOUNT'})
        self.assertEqual(compose_rw_bind_sources(head + '      - /dev/null:/x:ro\n'), set())
        for entry in ('- "/tmp/with space:/data"', "- '${X}:/data'", '- /tmp/with space:/data', '- named'):
            with self.subTest(entry=entry):
                with self.assertRaises(ValueError):
                    compose_rw_bind_sources(head + '      ' + entry + '\n')
        # volumes: と同じインデントのリスト、行末のコメント（PR 後レビューの Codex M1）も読む。
        long_form = '      - type: bind{}\n        source: ${{CODEX_DIR}}{}\n        target: /x\n'
        readable = {
            'same indent': 'services:\n  a:\n    volumes:\n    - ${SHARED_MOUNT:-/dev/null}:/shared\n',
            'comment after type': head + long_form.format('  # rw', ''),
            'comment after source': head + long_form.format('', '  # rw'),
            'comment after volumes': 'services:\n  a:\n    volumes:  # mounts\n      - ${EXTRA_MOUNT:-/dev/null}:/extra  # rw\n',
        }
        expected = {'same indent': {'SHARED_MOUNT'}, 'comment after type': {'CODEX_DIR'},
                    'comment after source': {'CODEX_DIR'}, 'comment after volumes': {'EXTRA_MOUNT'}}
        for label, text in readable.items():
            with self.subTest(readable=label):
                self.assertEqual(compose_rw_bind_sources(text), expected[label])
        # 読めない書き方（流れの書式、引用した type）は止める。
        unreadable = {
            'flow': 'services:\n  a:\n    volumes: [${EXTRA_MOUNT}:/extra]\n',
            'quoted type': head + '      - type: "bind"\n        source: ${CODEX_DIR}\n        target: /x\n',
            # volumes: と同じインデントで、項目の - だけを 1 行に置く書き方（PR 後の確認限定巡の Codex M1）。
            'dash alone same indent': 'services:\n  a:\n    volumes:\n    -\n      type: bind\n      source: ${CODEX_DIR}\n'
                                      '      target: /x\n',
        }
        for label, text in unreadable.items():
            with self.subTest(unreadable=label):
                with self.assertRaises(ValueError):
                    compose_rw_bind_sources(text)

    def test_check_writes_no_identity(self):
        result = self.run_c3c('--check', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.state_dir / 'launch-identity').exists())

    def test_clean_removes_launch_identity_dir(self):
        mine = self.identity_dir()
        mine.mkdir(parents=True)
        (mine / 'launch.1.x').write_text('x')
        other = self.state_dir / 'launch-identity' / 'other-0123abcd'
        other.mkdir()
        (other / 'launch.1.x').write_text('y')
        result = self.run_c3c('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(mine.exists())
        self.assertEqual((other / 'launch.1.x').read_text(), 'y')

    def test_clean_does_not_follow_store_symlink(self):
        # --clean <dir> は置き場の途中の symlink を辿らない（PR 後レビューの Codex I3）。launch-identity が symlink なら
        # リンク先の <PROJECT_NAME> を消さず、プロジェクトのディレクトリが symlink ならリンクだけを消す。
        store = self.state_dir / 'launch-identity'
        for part in ('launch-identity', 'project'):
            with self.subTest(part=part):
                if store.is_symlink():
                    store.unlink()
                shutil.rmtree(store, ignore_errors=True)
                outside = self.root / ('outside-' + part)
                kept = outside / self.project_name() / 'keep'
                kept.parent.mkdir(parents=True)
                kept.write_text('keep\n')
                if part == 'launch-identity':
                    self.state_dir.mkdir(parents=True, exist_ok=True)
                    store.symlink_to(outside)
                else:
                    store.mkdir(parents=True)
                    self.identity_dir().symlink_to(outside / self.project_name())
                result = self.run_c3c('--clean', str(self.proj))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(kept.read_text(), 'keep\n')
                if part == 'project':
                    self.assertFalse(os.path.lexists(self.identity_dir()))

    def test_clean_all_removes_every_launch_identity_dir(self):
        # 引数なしの --clean は、ほかの承認記録と同じく全プロジェクト分の置き場を消す（SIGKILL で残ったファイルも回収する）。
        for name in (self.project_name(), 'other-0123abcd'):
            directory = self.state_dir / 'launch-identity' / name
            directory.mkdir(parents=True)
            (directory / 'launch.1.x').write_text('x')
        result = self.run_c3c('--clean')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.state_dir / 'launch-identity').exists())


DIGEST = '0123456789abcdef' * 4


class BaseImageRefreshTests(LaunchCase):
    """#248: -b とイメージが無いときのビルドは、compose の build の前に podman pull <完全名> でベースを取り直す。
    取り直しに失敗したら compose を呼ばずに止まる。pull と FROM（build arg の BASE_IMAGE）に同じ完全名を渡す。"""

    def pull_calls(self):
        return [c for c in self.calls if c['args'][:1] == ['pull']]

    def index_of(self, predicate):
        return next(i for i, c in enumerate(self.calls) if predicate(c))

    def test_rebuild_pulls_base_before_build(self):
        result = self.run_c3c('claude', '-b', str(self.proj))
        self.assert_single_run(result, 'claude')
        (pull,) = self.pull_calls()
        self.assertEqual(pull['args'], ['pull', 'docker.io/library/debian:stable'])
        (build,) = self.compose_calls('build')
        pull_at = self.index_of(lambda c: c['args'][:1] == ['pull'])
        build_at = self.index_of(lambda c: c['args'][:1] == ['compose'] and 'build' in c['args'])
        self.assertLess(pull_at, build_at)

    def test_pull_ref_is_fully_qualified(self):
        cases = {
            'debian:testing': 'docker.io/library/debian:testing',
            'docker.io/debian:trixie-20260701': 'docker.io/library/debian:trixie-20260701',
            f'docker.io/library/debian:stable@sha256:{DIGEST}': f'docker.io/library/debian:stable@sha256:{DIGEST}',
            f'debian:stable@sha256:{DIGEST}': f'docker.io/library/debian:stable@sha256:{DIGEST}',
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                (self.conf / 'base-image.txt').write_text(value + '\n')
                result = self.run_c3c('claude', '-b', str(self.proj))
                run = self.assert_single_run(result, 'claude')
                (pull,) = self.pull_calls()
                self.assertEqual(pull['args'], ['pull', expected])
                (build,) = self.compose_calls('build')
                self.assertEqual(build['env']['BASE_IMAGE'], expected)
                self.assertEqual(run['env']['BASE_IMAGE'], expected)

    def test_base_image_drift_compares_normalized(self):
        # #248 より前のイメージは短い名前を記録している。正規化して比べ、同じベースなら WARNING を出さない。
        self.state['base_image_label'] = 'debian:stable'
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertNotIn('ベースイメージの設定', result.stderr)
        self.state['base_image_label'] = 'docker.io/library/debian:stable'
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotIn('ベースイメージの設定', result.stderr)
        # 違うベースなら、正規化しても WARNING が出る。
        self.state['base_image_label'] = 'docker.io/library/debian:testing'
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertIn('ベースイメージの設定', result.stderr)

    def test_pull_failure_stops_before_compose(self):
        self.state['pull_rc'] = 125
        result = self.run_c3c('claude', '-b', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('docker.io/library/debian:stable をレジストリから取り直せませんでした', result.stderr)
        self.assertIn('終了コード 125', result.stderr)
        self.assertIn('イメージは作り直していません', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_build_failure_message(self):
        self.state['build_rc'] = 3
        result = self.run_c3c('claude', '-b', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('podman compose build の終了コード 3', result.stderr)
        self.assertEqual(self.main_runs(), [])

    def test_absent_image_builds_explicitly_claude(self):
        # .claude も .mcp.json も無い Claude の経路（ゲートなし）でも、compose の暗黙のビルドに頼らない。
        self.state['image_exists'] = False
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(len(self.pull_calls()), 1)
        self.assertEqual(len(self.compose_calls('build')), 1)
        build_at = self.index_of(lambda c: c['args'][:1] == ['compose'] and 'build' in c['args'])
        run_at = self.index_of(lambda c: c['args'][:1] == ['compose'] and 'run' in c['args'])
        self.assertLess(build_at, run_at)

    def test_absent_image_pull_failure_does_not_run(self):
        self.state['image_exists'] = False
        self.state['pull_rc'] = 125
        result = self.run_c3c('claude', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('をレジストリから取り直せませんでした', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_preflight_gets_the_same_full_name(self):
        # 検査用コンテナ（compose run）にも、build と本起動と同じ完全名を渡す（docs/development-invariants.md）。
        (self.conf / 'base-image.txt').write_text('debian:testing\n')
        self.approve_codex()
        result = self.run_c3c('codex', str(self.proj))
        self.assert_single_run(result, 'codex')
        (preflight,) = self.preflight_calls()
        self.assertEqual(preflight['env']['BASE_IMAGE'], 'docker.io/library/debian:testing')

    def test_existing_image_without_rebuild_does_not_pull(self):
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertEqual(self.pull_calls(), [])
        self.assertEqual(self.compose_calls('build'), [])



class ImageAgeWarningTests(LaunchCase):
    """#248: io.c3c.build-epoch から 30 日を過ぎたイメージでは、起動のときと --check で -b を案内する WARNING を出す。
    起動は止めない。label が読めない値・未来の時刻なら何も出さない（境界アセットのドリフトの WARNING が案内する）。"""

    AGE = 'にビルドされました'

    def test_old_image_warns(self):
        self.state['build_epoch'] = int(time.time()) - 31 * 86400
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertIn('は 31 日前にビルドされました', result.stderr)
        self.assertIn('-b で再ビルド', result.stderr)

    def test_boundary(self):
        now = int(time.time())
        self.state['build_epoch'] = now - 30 * 86400 + 60
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertNotIn(self.AGE, result.stderr)
        self.state['build_epoch'] = now - 30 * 86400 - 60
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertIn('は 30 日前にビルドされました', result.stderr)

    def test_fresh_image_does_not_warn(self):
        result = self.run_c3c('claude', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertNotIn(self.AGE, result.stderr)

    def test_missing_or_unknown_label_is_silent(self):
        for value in ('', 'unknown', 'abc', '09', '99999999999999999999', str(int(time.time()) + 86400)):
            with self.subTest(value=value):
                self.state['build_epoch'] = value
                result = self.run_c3c('claude', str(self.proj))
                self.assert_single_run(result, 'claude')
                self.assertNotIn(self.AGE, result.stderr)

    def test_rebuild_does_not_warn(self):
        self.state['build_epoch'] = int(time.time()) - 400 * 86400
        result = self.run_c3c('claude', '-b', str(self.proj))
        self.assert_single_run(result, 'claude')
        self.assertNotIn(self.AGE, result.stdout + result.stderr)

    def test_check_reports_old_image(self):
        self.state['build_epoch'] = int(time.time()) - 45 * 86400
        before = self.snapshot(self.root / 'proj')
        result = self.run_c3c('--check', str(self.proj))
        self.assertIn('は 45 日前にビルドされました', result.stdout + result.stderr)
        self.assertIn('→ 結果: WARN', result.stdout)
        self.assertEqual(self.compose_calls(), [])
        self.assertEqual(self.snapshot(self.root / 'proj'), before)
        self.state['build_epoch'] = int(time.time())
        result = self.run_c3c('--check', str(self.proj))
        self.assertNotIn(self.AGE, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
