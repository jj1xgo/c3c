#!/usr/bin/env python3
"""`c3c` 入口（c3c 第2a段階 Task 1・Task 2）の launcher 経路の回帰試験。

tests/test_launch_preflight.py と同じ方式（隔離 HOME・fixture project・fake podman/compose・専用 PTY）で本物の
`c3c`（通常ファイル。旧 `claude-container` は削除済み）を起動する。実 Podman・実ユーザー設定・認証には触れない。
旧名 `claude-container` は fixture 外部の bin に置いた symlink（→ runner/c3c）としてだけ検証し、配布ツリーには
再作成しない。fixture は symlink を保ったまま runner へコピーする。

契約は c3c 第2a段階で決めた（PR #134）。v22 で CLI の選択と記憶を外した（PR #285）。
"""

from collections import Counter
import fcntl
import hashlib
import itertools
import json
import os
from pathlib import Path
import pty
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import tempfile
import termios
import time
import unicodedata
import unittest

import test_c3c_internal_names as names
from test_launch_preflight import EMPTY_C3C_FINGERPRINT, IDENTITY_KEYS, reference_fingerprint, unblock_signals

REPO = Path(__file__).resolve().parents[1]
SUPPORTED = '0.156.0'
PREFLIGHT_OVERRIDE = 'compose.preflight.yml'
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
          'env': {k: os.environ.get(k) for k in ('CC_CLAUDE_PERMISSION_MODE', 'C3C_IMAGE_REF', 'MCP_APPROVAL_FILE', 'CODEX_DIR',
                                                  'CONTEXT', 'C3C_DIR', 'ASSET_HASH', 'BASE_IMAGE', 'CODEX_CACHEBUST', 'COPILOT_CACHEBUST',
                                                  'C3C_GITCONFIG_SOURCE', 'GITCONFIG_FILE', 'C3C_LAUNCH_IDENTITY_FILE', 'MAIN_RUN_CONTAINER_NAME',
                                                  'name', 'SHELLOPTS', 'TZ', 'HISTSIZE', 'HISTFILESIZE', 'IGNOREEOF',
                                                  'C3C_TEST_PARENT_EXPORT', 'EXTRA_MOUNT', 'SHARED_MOUNT', 'SECRETS_DIR',
                                                  'AGENTS_DIR', 'CLAUDE_CONFIG_DIR', 'C3C_HOME_MOUNT_SOURCE',
                                                  'C3C_HOME_MOUNT_RO_SOURCE')},
          'env_keys': sorted(os.environ)}
# #321: 呼ばれた時点でブロックしている信号（/proc/self/status の SigBlk）。
# 読めない環境（procfs が無い・読めない）では記録を省く。0 として扱わない（信号の試験だけが「観測できなかった」として落ちる。#328）。
try:
    with open('/proc/self/status') as handle:
        for line in handle:
            if line.startswith('SigBlk:'):
                record['sigblk'] = int(line.split(':', 1)[1].strip(), 16)
except OSError:
    pass
# #281: 本起動（検査用の override の無い compose run）に渡った起動の身元情報のファイルを、その時点で読んで残す。
is_preflight = any(a.endswith('compose.preflight.yml') for a in args)
if args[:1] == ['compose'] and 'run' in args and not is_preflight and os.environ.get('C3C_LAUNCH_IDENTITY_FILE'):
    identity_path = os.environ['C3C_LAUNCH_IDENTITY_FILE']
    record['identity'] = {'exists': os.path.isfile(identity_path)}
    if record['identity']['exists']:
        record['identity']['mode'] = oct(os.stat(identity_path).st_mode & 0o777)
        with open(identity_path, 'rb') as handle:
            record['identity']['content'] = handle.read().decode('utf-8', 'replace')
if args[:1] == ['stop']:
    record['hup_ignored'] = signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
    # 本起動の run の前（名前の衝突の確かめ）に呼ばれても、記録を残してから続ける。
    record['identity_exists'] = os.path.lexists(state.get('identity_path') or '')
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
def change_source(when):
    # #358: c3c の検査の後（ビルドか検査用コンテナの間）に、つなぐ場所を変える。replacement があれば同じ場所へ mv で
    # 置き直し、other があれば元を別の名前に移して、その場所を other への symlink にする。
    spec = state.get('change_source')
    if not spec or spec['when'] != when:
        return
    if 'replacement' in spec:
        # 種類が違うと os.replace は失敗するので、先に元をどける。
        if os.path.isdir(spec['path']) or os.path.isdir(spec['replacement']):
            os.rename(spec['path'], spec['path'] + '.moved')
        os.replace(spec['replacement'], spec['path'])
    else:
        os.rename(spec['path'], spec['path'] + '.moved')
        os.symlink(spec['other'], spec['path'])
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
        if 'layout_failing_output' in state:
            sys.stdout.write(state['layout_failing_output'])
            sys.exit(125)
        print(state.get('layout', '3'))
    elif 'io.c3c.claude-managed-settings' in fmt:
        if state.get('managed_inspect_rc'):
            sys.exit(state['managed_inspect_rc'])
        print(state.get('managed', '1'))
    elif 'io.c3c.claude-permission-mode-support' in fmt:
        if state.get('permission_mode_inspect_rc'):
            sys.exit(state['permission_mode_inspect_rc'])
        print(state.get('permission_mode_support', '1'))
    elif 'io.c3c.claude-project-audit-protocol' in fmt:
        print(state.get('claude_label', ''))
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
    if '{{.ID}}' not in args:
        print('[]')
    else:
        if not state.get('ps_fault_after_run') or state.get('run_started'):
            if 'ps_rc' in state:
                sys.exit(state['ps_rc'])
            if 'ps_output' in state:
                sys.stdout.buffer.write(state['ps_output'].encode('latin-1'))
                sys.exit(0)
        pattern = args[args.index('--filter') + 1].removeprefix('name=')
        for name, cid in state.get('containers', {}).items():
            if re.search(pattern, name):
                print(cid)
elif args[:1] == ['stop']:
    if state.get('stop_sends_hup'):
        # 端末を閉じたときと同じく、launcher の前面のグループへ送る。
        os.killpg(state['launcher_pgid'], signal.SIGHUP)
        state['stop_survived'] = True
    if state.get('stop_removes') or not state.get('stop_rc'):
        state['containers'] = {k: v for k, v in state['containers'].items() if v != args[-1]}
    save()
    sys.exit(state.get('stop_rc', 0))
elif args[:1] == ['pull']:
    sys.exit(state.get('pull_rc', 0))
elif args[:1] == ['compose']:
    verb = next((a for a in args if a in ('build', 'run')), None)
    if verb == 'build':
        rewrite_launcher()
        change_source('build')
        rc = state.get('build_rc', 0)
        if rc:
            sys.exit(rc)
        state['image_exists'] = True
        state['claude_label'] = state.get('build_claude_label', '1')
        state['build_epoch'] = int(time.time())
        state['layout'] = state.get('build_layout', '3')
        state['managed'] = state.get('build_managed', '1')
        state['permission_mode_support'] = state.get('build_permission_mode_support', '1')
        save()
    elif verb == 'run' and any(a.endswith('compose.preflight.yml') for a in args):
        change_source('preflight')
        spec = state.get('claude_preflight', {})
        sys.stdout.write(spec.get('stdout', ''))
        sys.stdout.flush()
        sys.stderr.write(spec.get('stderr', 'INFO: preflight log line\\n'))
        sys.stderr.flush()
        sys.exit(spec.get('rc', 0))
    elif verb == 'run':
        state['run_started'] = True
        state['launcher_pgid'] = os.getpgrp()
        state['identity_path'] = os.environ.get('C3C_LAUNCH_IDENTITY_FILE', '')
        if state.get('left_by_run'):
            state.setdefault('containers', {})[args[args.index('--name') + 1]] = 'cd' * 32
        save()
        if state.get('run_wait_release'):
            from pathlib import Path
            release = Path(state['run_wait_release'])
            release.with_suffix('.started').touch()
            deadline = time.monotonic() + 10
            while not release.exists():
                if time.monotonic() >= deadline:
                    sys.exit(124)
                time.sleep(0.01)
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


def gate_protocol(hash_value=HASH_A):
    """Claude の project 設定ゲートの検査用コンテナが返す、対象 0 件の protocol（記録なしで通る）。"""
    return json.dumps({'protocol_version': 1, 'hash': hash_value, 'count': 0, 'lines': []}) + '\n'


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
        self.state = {'image_exists': True}
        self.env = {'PATH': str(self.bin) + ':' + os.environ['PATH'], 'HOME': str(self.home),
                    'TMPDIR': str(self.tmpdir), 'PYTHONDONTWRITEBYTECODE': '1', 'LC_ALL': 'C.UTF-8'}
        self.state_dir = self.home / '.local/state/c3c'
        self.store = self.state_dir / 'mcp-approvals'

    # --- fixture helpers -------------------------------------------------

    def project_name(self, path=None):
        func = self.launcher.read_text().split('compute_project_name() {', 1)[1].split('\n}', 1)[0]
        result = subprocess.run(['bash', '-c', 'WORKING_DIR=$1\ncompute_project_name() {' + func + '\n}\n'
                                 'compute_project_name\nprintf %s "$PROJECT_NAME"', '_', str(path or self.proj)],
                                capture_output=True, check=True)
        return os.fsdecode(result.stdout)

    def fake_od(self, command="echo ' 01 23 45 67 89 ab cd ef'"):
        od = self.bin / 'od'
        od.write_text('#!/bin/sh\n' + command + '\n')
        od.chmod(0o755)

    def use_claude_gate(self):
        """プロジェクトに .claude を置き、Claude の project 設定ゲートの検査用コンテナ（対象 0 件）を通す。"""
        claude = self.proj / '.claude'
        claude.mkdir(exist_ok=True)
        (claude / 'settings.json').write_text('{"hooks": {}}')
        self.state.update({'claude_label': '1', 'claude_preflight': {'stdout': gate_protocol()}})

    def snapshot(self, path):
        entries = []
        for item in sorted(path.rglob('*')):
            st = item.lstat()
            body = item.read_bytes() if item.is_file() and not item.is_symlink() else b''
            entries.append((str(item), st.st_mode, st.st_size, body))
        return entries

    # --- launcher invocation ---------------------------------------------

    def run_entry(self, entry, *args, answer=None, tty=False, env_extra=None, cwd=None,
                  command_prefix=('bash',)):
        """entry（c3c、または c3c を指す symlink の path）を隔離環境で起動する。

        tty=True なら専用 PTY を制御端末にする。answer は /dev/tty へ流す 1 行、None は EOF（Ctrl-D）。
        ハングはタイムアウト（60 秒）で失敗にする。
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
                unblock_signals()

            proc = subprocess.Popen(command, cwd=cwd or self.root, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    preexec_fn=preexec, pass_fds=(slave,))
            os.close(slave)
            if answer is None:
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
            result = subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)
        else:
            result = subprocess.run(command, cwd=cwd or self.root, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, timeout=60, start_new_session=True,
                                    preexec_fn=unblock_signals)
        self.calls = [json.loads(line) for line in (self.root / 'calls').read_text().splitlines()]
        self.state = json.loads(self.state_path.read_text())
        return result

    def run_c3c(self, *args, **kwargs):
        return self.run_entry(self.c3c, *args, **kwargs)

    def run_legacy(self, *args, **kwargs):
        # 旧名の外部 symlink から新入口を実行する（cwd は link の親の兄弟にしない）。
        kwargs.setdefault('cwd', self.root)
        return self.run_entry(self.legacy_link, *args, **kwargs)

    def compose_calls(self, verb=None, calls=None):
        calls = [c for c in (self.calls if calls is None else calls) if c['args'][:1] == ['compose']]
        if verb:
            calls = [c for c in calls if verb in c['args']]
        return calls

    def preflight_calls(self, calls=None):
        return [c for c in self.compose_calls('run', calls) if any(a.endswith(PREFLIGHT_OVERRIDE) for a in c['args'])]

    def main_runs(self):
        return [c for c in self.compose_calls('run') if not any(a.endswith(PREFLIGHT_OVERRIDE) for a in c['args'])]

    def pin_args(self, call):
        return [a for a in call['args'] if a.endswith('compose.image-pin.yml')]

    def pin_inspects(self):
        return [(i, c) for i, c in enumerate(self.calls)
                if c['args'][:2] == ['image', 'inspect'] and '{{.Id}}' in ' '.join(c['args'])]

    def assert_no_containers(self):
        self.assertEqual(self.compose_calls(), [], [c['args'] for c in self.calls])

    def assert_single_run(self, result, context=None):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertEqual(run['env']['CONTEXT'], str(context or self.proj))
        return run


class UnblockSignalsTests(LaunchCase):
    """#321: HUP・INT・TERM をブロックした親から起こしても、launcher の子は何もブロックしていない。"""

    def test_child_blocks_no_signals(self):
        old = signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
        self.addCleanup(signal.pthread_sigmask, signal.SIG_SETMASK, old)
        for tty in (False, True):
            with self.subTest(tty=tty):
                self.assert_single_run(self.run_c3c(str(self.proj), tty=tty))
                self.assertEqual([c.get('sigblk') for c in self.calls], [0] * len(self.calls),
                                 [c['args'] for c in self.calls])


class ClaudeJsonDiagnosticTests(LaunchCase):
    """#322: 基点の .claude.json が壊れた symlink のとき、診断はリンク先を printf %q の形で見せる。"""

    def break_claude_json(self, target):
        claude_json = self.home / '.claude.json'
        claude_json.unlink()
        claude_json.symlink_to(target)

    def test_broken_link_target_is_shown_quoted(self):
        for target, shown in (('missing-target.json', 'missing-target.json'),
                              ('missing\n', "$'missing\\n'"),
                              ('a b.json', 'a\\ b.json'),
                              ('\x1b[31mx', "$'\\E[31mx'")):
            with self.subTest(target=target):
                self.break_claude_json(target)
                result = self.run_c3c(str(self.proj))
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(f'は壊れた symlink です（リンク先 {shown} を辿れません', result.stderr)
                self.assertNotIn('\x1b', result.stderr)
                self.assert_no_containers()

    def test_unreadable_link_target_is_not_shown(self):
        # readlink が .claude.json で失敗したら、リンク先を出さずに同じ診断で止まる（ほかの readlink は本物を呼ぶ）。
        self.break_claude_json('missing-target.json')
        fake = self.root / 'fake-readlink'
        fake.mkdir()
        real = shutil.which('readlink', path=os.environ['PATH'])
        # 途中まで出力してから失敗したときも、その途中の文字を見せない（#330 の 1）。終了コード 10 は、末尾の 0 だけを
        # 見て成功と取り違えないかを確かめる。
        for label, action in (('no output', 'exit 1'),
                              ('partial output', "printf 'partial\\n.\\n'; exit 1"),
                              ('partial output, rc 10', "printf 'partial\\n'; exit 10")):
            with self.subTest(readlink=label):
                (fake / 'readlink').write_text(f'#!/bin/sh\ncase "$2" in */.claude.json) {action} ;; esac\n'
                                               f'exec {shlex.quote(real)} "$@"\n')
                (fake / 'readlink').chmod(0o755)
                result = self.run_c3c(str(self.proj), env_extra={'PATH': str(fake) + ':' + self.env['PATH']})
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn('は壊れた symlink です（リンク先を辿れません', result.stderr)
                self.assertNotIn('partial', result.stderr)
                self.assert_no_containers()


class EntryResolutionTests(LaunchCase):
    """c3c を symlink インストールから呼んでも新 parser と正しいアセット基点になる。"""

    def assert_run_dir(self, result, entry_is_c3c=True):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'RUN DIR: {self.runner}', result.stdout)
        (run,) = self.main_runs()
        self.assertEqual(run['env']['C3C_DIR'], str(self.runner))
        self.assertIn(str(self.runner / 'compose.yml'), run['args'])

    def test_c3c_is_the_only_executable_launcher(self):
        self.assertTrue((REPO / 'c3c').is_file())
        self.assertFalse((REPO / 'c3c').is_symlink())
        self.assertTrue(os.access(REPO / 'c3c', os.X_OK))
        self.assertFalse(os.path.lexists(REPO / 'claude-container'))

    def test_relative_launcher_ignores_inherited_cdpath(self):
        # 親が CDPATH を export していても、相対パスで起動した c3c の置き場所は実ファイルの親になる（#299）。
        decoy = self.root / 'decoy' / 'runner'
        decoy.mkdir(parents=True)
        self.assert_run_dir(self.run_entry('runner/c3c', str(self.proj), cwd=self.root,
                                           env_extra={'CDPATH': str(self.root / 'decoy')}))

    def test_launcher_dir_is_the_physical_parent(self):
        # c3c の置き場所は、bash が実際に開いた c3c の親（PR 前レビューの Sol I1。#299）。ディレクトリの symlink を .. で
        # 抜けるパスを論理の cd で辿らない。dirname が - になるパスで cd が OLDPWD を選ばない。
        (self.runner / 'sub').mkdir()
        (self.root / 'lnk').symlink_to(self.runner / 'sub')
        (self.root / '-').symlink_to(self.runner)
        for entry in ('lnk/../c3c', '-/c3c'):
            with self.subTest(entry=entry):
                self.assert_run_dir(self.run_entry(entry, str(self.proj), cwd=self.root, command_prefix=('bash', '--')))

    def test_dirname_failure_is_an_explicit_error(self):
        # dirname が無いか空を返すと、c3c の置き場所を決めずに明示エラーで止まる（PR 後レビューの Sol I1。#299）。
        # 空の出力に /. を付けた cd -P -- /. が成功して、RUN_DIR を / にしない。
        nodirname = self.root / 'nodirname'
        nodirname.mkdir()
        for directory in ('/usr/bin', '/bin', '/usr/local/bin'):
            if not os.path.isdir(directory):
                continue
            for name in os.listdir(directory):
                if name == 'dirname' or os.path.lexists(nodirname / name):
                    continue
                (nodirname / name).symlink_to(os.path.join(directory, name))
        empty = self.root / 'empty-dirname'
        empty.mkdir()
        (empty / 'dirname').write_text('#!/bin/sh\nexit 0\n')
        (empty / 'dirname').chmod(0o755)
        for label, path in (('無い', str(self.bin) + ':' + str(nodirname)),
                            ('空を返す', str(empty) + ':' + self.env['PATH'])):
            with self.subTest(dirname=label):
                result = self.run_entry(self.launcher, str(self.proj), env_extra={'PATH': path})
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn('起動スクリプトの実体を解決できません', result.stderr)
                self.assertNotIn('RUN DIR:', result.stdout)
                self.assertEqual(self.calls, [])

    def test_relative_link_dirname_failure_is_an_explicit_error(self):
        # #322: 相対リンクを辿るループの中で dirname が失敗するか空を返すと、明示エラーで止まる。cwd から見た同じ相対
        # パスに囮の置き場を置き、判定が無いと cwd を基点に解決して囮に進む形にする。偽の dirname はそのリンクの名前の
        # ときだけ振る舞いを変え、後ろの dirname（実ファイルの親を取るもの）には本物を呼ばせる。fail-after-output は、
        # 番兵の形の出力（.\n.）を出してから失敗するので、終了状態の判定（|| return 1）だけが止める。empty は形の判定
        # （[[ … ]]）だけが止める。
        link = self.root / 'links' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'runner' / 'c3c')
        cwd = self.root / 'work' / 'sub'
        cwd.mkdir(parents=True)
        decoy = self.root / 'work' / 'runner'
        decoy.mkdir()
        copy_tree_keeping_symlinks(REPO, decoy)
        real = shutil.which('dirname', path=os.environ['PATH'])
        for label, action in (('fail', 'exit 1'), ('empty', 'exit 0'),
                              ('fail-after-output', "printf '.\\n.\\n'; exit 1")):
            with self.subTest(dirname=label):
                fake = self.root / f'fake-dirname-{label}'
                fake.mkdir()
                (fake / 'dirname').write_text(f'#!/bin/sh\nif [ "$2" = {shlex.quote(str(link))} ]; then {action}; fi\n'
                                              f'exec {shlex.quote(real)} "$@"\n')
                (fake / 'dirname').chmod(0o755)
                result = self.run_entry(link, str(self.proj), cwd=cwd,
                                        env_extra={'PATH': str(fake) + ':' + self.env['PATH']})
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn('起動スクリプトの実体を解決できません', result.stderr)
                self.assertNotIn('RUN DIR:', result.stdout)
                self.assertEqual(self.calls, [])

    def test_launcher_dir_with_control_character_is_an_explicit_error(self):
        # c3c の置き場の実体の名前に制御文字があれば、明示エラーで止まる（#315）。置き場の末尾の改行を落として、
        # 改行の無い同名の置き場（self.runner）のファイルを使わない。改行を保った置き場は、同梱の empty.gitconfig の
        # bind の検査とビルドのキャッシュの読み方で割れるので、解決の場で止める。
        nl_runner = self.root / 'runner\n'
        nl_runner.mkdir()
        copy_tree_keeping_symlinks(REPO, nl_runner)
        result = self.run_entry(nl_runner / 'c3c', str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('c3c の置き場', result.stderr)
        self.assertIn('制御文字が含まれます', result.stderr)
        self.assertNotIn('RUN DIR:', result.stdout)
        self.assertEqual(self.calls, [])
        real = os.path.realpath(self.root)
        # c3c と同じ %q の綴りを bash に作らせる（一時ディレクトリのパスに %q がエスケープする文字があっても、期待が割れない。#340）。
        quoted = subprocess.run(['bash', '-c', 'printf %q "$1"', '_', f'{real}/runner\n'],
                                capture_output=True, text=True, check=True).stdout
        self.assertIn(f'c3c の置き場 {quoted} の実体の名前', result.stderr)
        self.assertNotIn(f'{real}/runner\n', result.stderr)

    def test_relative_symlink_in_directory_with_trailing_newline(self):
        # 相対リンクの親の名前の末尾の改行を落とさない（#315）。改行の無い lb は作らないので、落とすと解決できない。
        # 置き場の実体（self.runner）には改行が無いので止まらない。
        link = self.root / 'lb\n' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'runner' / 'c3c')
        self.assert_run_dir(self.run_entry(link, str(self.proj), cwd=self.root))

    def test_absolute_symlink_from_another_directory(self):
        link = self.root / 'abs-bin' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(self.c3c)
        self.assert_run_dir(self.run_entry(link, str(self.proj), cwd=self.home))

    def test_relative_symlink_from_another_directory(self):
        link = self.root / 'rel-bin' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'runner' / 'c3c')
        # cwd は link の親の兄弟にしない（相対リンクを cwd 基準で解いた偶然の一致を防ぐ）。
        self.assert_run_dir(self.run_entry(link, str(self.proj), cwd=self.root))

    def test_two_hop_symlink(self):
        first = self.root / 'hop1' / 'c3c'
        first.parent.mkdir()
        first.symlink_to(Path('..') / 'runner' / 'c3c')
        second = self.root / 'hop2' / 'c3c'
        second.parent.mkdir()
        second.symlink_to(Path('..') / 'hop1' / 'c3c')
        self.assert_run_dir(self.run_entry(second, str(self.proj), cwd=self.root))

    def test_invocation_via_path_without_bash_prefix(self):
        link = self.root / 'path-bin' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'runner' / 'c3c')
        env_extra = {'PATH': str(link.parent) + ':' + self.env['PATH']}
        result = self.run_entry('c3c', str(self.proj), cwd=self.root, env_extra=env_extra, command_prefix=())
        self.assert_run_dir(result)

    def test_bash_dot_slash_in_runner_directory(self):
        result = self.run_entry('./c3c', str(self.proj), cwd=self.runner)
        self.assert_run_dir(result)

    def test_dangling_symlink_is_an_explicit_error(self):
        link = self.root / 'dangling' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'nowhere' / 'c3c')
        result = self.run_entry(link, str(self.proj), cwd=self.home)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls, [])

    def test_legacy_name_via_relative_symlink_uses_the_c3c_contract(self):
        # 旧名の外部 symlink でも新 parser・同じアセット基点を使う（旧 parser は復活させない）。
        self.assert_run_dir(self.run_legacy(str(self.proj)))


class ParserTests(LaunchCase):
    def test_unknown_options_and_extra_directories_are_exit_2(self):
        other = self.root / 'other'
        other.mkdir()
        cases = {
            'unknown long': ['--foo', str(self.proj)],
            'unknown short': ['-x', str(self.proj)],
            'lone dash': ['-', str(self.proj)],
            'two dirs': [str(self.proj), str(other)],
            'two dirs after --': ['--', str(self.proj), str(other)],
            'clean two dirs': ['--clean', str(self.proj), str(other)],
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
                            ('two dirs', [str(self.proj), str(other)])):
            with self.subTest(case=label):
                result = self.run_legacy(*args)
                self.assertEqual(result.returncode, 2, label + ': ' + result.stdout + result.stderr)
                self.assertEqual(self.calls, [])
                self.assertEqual(self.snapshot(self.home), before)
        # 引数なしは c3c と同じく `.`（cwd）を対象にする。
        self.assert_single_run(self.run_legacy(cwd=self.proj))

    def test_directory_defaults_to_cwd_only_for_normal_launch(self):
        self.assert_single_run(self.run_c3c(cwd=self.proj))
        # --check は引数なしを `.` に置き換えず、台帳全件の診断になる（cwd の home は診断せず、台帳の proj を診断する）。
        result = self.run_c3c('--check', cwd=self.home)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'=== {self.proj} ===', result.stdout)
        self.assertNotIn(f'=== {self.home} ===', result.stdout)
        # --clean は引数なしを全プロジェクト清掃にする（`.` ではない）。
        result = self.run_c3c('--clean', cwd=self.proj)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(f'イメージを削除します: localhost/{self.project_name()}', result.stdout)

    def test_directory_with_spaces(self):
        spaced = self.root / 'my project dir'
        spaced.mkdir()
        self.assert_single_run(self.run_c3c(str(spaced)), context=spaced)

    def test_help_shows_c3c_syntax_per_entry_name(self):
        result = self.run_c3c('--help')
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.splitlines()[0], '使い方: c3c [オプション] [<ディレクトリ>]')
        for removed in ('--agent', '--read-only', 'サブコマンド', 'Claude 専用'):
            self.assertNotIn(removed, result.stdout)
        self.assertIn('削除済み', result.stdout)
        self.assertNotIn('廃止予定', result.stdout)
        legacy = self.run_legacy('--help')
        self.assertEqual(legacy.returncode, 0)
        self.assertEqual(legacy.stdout, result.stdout)


class RemovedSyntaxTests(LaunchCase):
    """v22 で外した CLI の選択（claude / codex のサブコマンド、--agent、--read-only）は、ほかの処理より前に案内して 2 で止める。"""

    FIRST = 'ERROR: c3c v22 で CLI の選択（claude / codex のサブコマンド、--agent、--read-only）を外しました。'
    CLAUDE_HINT = 'c3c <ディレクトリ> で Claude Code を起動します'
    CODEX_HINTS = ('Codex の対話はホストで起動してください', 'README「Codex CLI をセカンドオピニオンとして使う」')

    def assert_stopped(self, run, args, kind, **kwargs):
        before = self.snapshot(self.home), self.snapshot(self.proj)
        result = run(*args, **kwargs)
        label = repr(args)
        self.assertEqual(result.returncode, 2, label + ': ' + result.stdout + result.stderr)
        self.assertEqual(result.stdout, '', label)
        self.assertEqual(self.calls, [], label)
        self.assertEqual((self.snapshot(self.home), self.snapshot(self.proj)), before, label)
        self.assertEqual(result.stderr.splitlines()[:1], [self.FIRST], label + ': ' + result.stderr)
        if kind in ('claude', 'both'):
            self.assertIn(self.CLAUDE_HINT, result.stderr, label)
        else:
            self.assertNotIn(self.CLAUDE_HINT, result.stderr, label)
        for hint in self.CODEX_HINTS:
            if kind in ('codex', 'both'):
                self.assertIn(hint, result.stderr, label)
            else:
                self.assertNotIn(hint, result.stderr, label)
        return result

    def test_removed_forms_stop_in_every_mode(self):
        p = str(self.proj)
        forms = ((['claude', p], 'claude'), (['codex', p], 'codex'), (['--agent', 'claude', p], 'claude'),
                 (['--agent=codex', p], 'codex'), (['--read-only', p], 'codex'), ([p, '--read-only'], 'codex'))
        for args, kind in forms:
            for mode in ([], ['--check'], ['--clean']):
                with self.subTest(args=args, mode=mode):
                    self.assert_stopped(self.run_c3c, [*mode, *args], kind)

    def test_first_positional_names_the_directory_spelling(self):
        for word in ('codex', 'claude'):
            (self.proj / word).mkdir()
        for word in ('codex', 'claude'):
            with self.subTest(word=word):
                result = self.assert_stopped(self.run_c3c, [word], word, cwd=self.proj)
                self.assertIn(f'./{word} か -- {word}', result.stderr)

    def test_agent_without_or_with_unknown_value_stops(self):
        p = str(self.proj)
        for args in (['--agent'], ['--agent='], ['--agent', 'gemini', p], ['--agent', p], ['--agent', '-b', p]):
            with self.subTest(args=args):
                self.assert_stopped(self.run_c3c, args, 'both')

    def test_legacy_symlink_gets_the_same_guidance(self):
        self.assert_stopped(self.run_legacy, ['claude', str(self.proj)], 'claude')

    def test_removed_form_before_help_stops(self):
        self.assert_stopped(self.run_c3c, ['claude', '--help'], 'claude')

    def test_help_before_removed_form_shows_usage(self):
        result = self.run_c3c('--help', 'claude')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(result.stdout.startswith('使い方: c3c '), result.stdout)
        self.assertEqual(self.calls, [])

    def launched_context(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        return run['env']['CONTEXT']

    def test_same_named_directories_are_directories(self):
        for word in ('codex', 'claude'):
            (self.proj / word).mkdir()
        for args, word in ((['./codex'], 'codex'), (['--', 'codex'], 'codex'), (['--', 'claude'], 'claude')):
            with self.subTest(args=args):
                result = self.run_c3c(*args, cwd=self.proj)
                self.assertEqual(self.launched_context(result), str(self.proj / word))
                self.assertNotIn(self.FIRST, result.stderr)
        result = self.run_c3c('--check', '--', 'claude', cwd=self.proj)
        # 見出しは与えた綴りのまま、実在の確認の行は解決したパス。
        self.assertIn('=== claude ===', result.stdout.splitlines(), result.stdout + result.stderr)
        self.assertIn(f'プロジェクトディレクトリ実在: {self.proj / "claude"}', result.stdout)
        self.assertNotIn(self.FIRST, result.stdout + result.stderr)

    def test_second_positional_codex_is_a_directory(self):
        (self.root / 'codex').mkdir()
        result = self.run_c3c('--check', str(self.proj), 'codex', cwd=self.root)
        self.assertIn(f'=== {self.proj} ===', result.stdout, result.stdout + result.stderr)
        self.assertIn('=== codex ===', result.stdout.splitlines(), result.stdout + result.stderr)
        self.assertIn(f'プロジェクトディレクトリ実在: {self.root / "codex"}', result.stdout)
        self.assertNotIn(self.FIRST, result.stdout + result.stderr)
        result = self.run_c3c(str(self.proj), 'codex', cwd=self.root)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('ディレクトリは 1 つだけ', result.stderr)
        self.assertNotIn(self.FIRST, result.stdout + result.stderr)
        self.assertEqual(self.calls, [])

    def test_shell_cc_agent_does_not_change_the_launch(self):
        result = self.run_c3c(str(self.proj), env_extra={'CC_AGENT': 'codex'})
        self.assertEqual(self.launched_context(result), str(self.proj))
        self.assertEqual(self.preflight_calls(), [])
        lines = [line.strip() for line in (REPO / 'compose.yml').read_text().splitlines()
                 if line.strip().startswith('CC_AGENT:')]
        self.assertEqual(lines, ['CC_AGENT: claude'])

    def test_bypass_launches_without_a_cli_choice(self):
        result = self.run_c3c('--bypass', str(self.proj))
        self.assertEqual(self.launched_context(result), str(self.proj))
        (run,) = self.main_runs()
        self.assertEqual(run['env']['CC_CLAUDE_PERMISSION_MODE'], 'bypass')


class CheckMigrationInfoTests(LaunchCase):
    """--check の入口移行案内と、対象0件・複数件・FAIL 併存・欠落清掃の契約（旧入口の WARN は削除済み）。"""

    INFO = '[INFO] 入口: v21 までの c3c claude / c3c codex / --agent / --read-only は v22 で外しました'
    # Codex を起動していた外部の呼び出しを Claude の書き方へ直させない（v22 の c3c は Claude を起動するため）。
    CODEX_CALLS = 'Codex を起動していたもの（c3c codex …・--agent codex・--read-only）は外してください'
    # 検査だけの呼び出しは、外さずに c3c --check へ直す（README の移行の表と同じ）。
    CHECK_CALL = 'c3c codex --check <ディレクトリ> は c3c --check <ディレクトリ> に直します'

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
        (self.state_dir / 'projects').parent.mkdir(parents=True, exist_ok=True)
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
        self.assertIn(self.CODEX_CALLS, result.stdout)
        self.assertIn(self.CHECK_CALL, result.stdout)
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
        self.state_dir.mkdir(parents=True)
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

    LEFTOVER = '[INFO] v22 で使わなくなった記録が残っています'

    def leftover_lines(self, result):
        return [line for line in result.stdout.splitlines() if self.LEFTOVER in line]

    def test_check_reports_leftover_preferences_once(self):
        # v21 の CLI の選択の記憶の置き場が残っていれば、--check は引数の有無・件数によらず 1 回だけ知らせる。
        # 見るのは有無だけで、終了コードを変えない。
        other = self.root / 'other'
        other.mkdir()
        store = self.state_dir / 'agent-preferences'
        returncodes = {}
        for state in ('absent', 'directory', 'dangling symlink'):
            if state == 'directory':
                store.mkdir(parents=True, mode=0o700)
                (store / ('0' * 64 + '.json')).write_text('{"schema":1,"agent":"codex"}\n')
            elif state == 'dangling symlink':
                shutil.rmtree(store)
                store.symlink_to(self.root / 'nowhere')
            for args in ((), (str(self.proj), str(other))):
                with self.subTest(state=state, targets=len(args)):
                    result = self.run_c3c('--check', *args)
                    lines = self.leftover_lines(result)
                    if state == 'absent':
                        self.assertEqual(lines, [], result.stdout)
                    else:
                        self.assertEqual(len(lines), 1, result.stdout)
                        self.assertIn(str(store), lines[0])
                    self.assert_no_containers()
                    returncodes.setdefault(len(args), set()).add(result.returncode)
        for count, codes in returncodes.items():
            self.assertEqual(len(codes), 1, f'対象 {count} 件の終了コードが置き場の有無で変わった: {codes}')

    def test_clean_all_removes_preferences_and_project_clean_keeps_them(self):
        # v21 の CLI の選択の記憶の置き場は、--clean <dir> では残り、全消しの --clean で承認記録・台帳と一緒に消える。
        store = self.state_dir / 'agent-preferences'
        store.mkdir(parents=True, mode=0o700)
        record = store / ('0' * 64 + '.json')
        record.write_text('{"schema":1,"agent":"codex"}\n')
        # mcp-approvals は v21 の Codex の承認記録の置き場で作っておく（全消しで一緒に消えることを見る）。
        leftover = self.store / 'codex' / self.project_name() / 'project-config.json'
        leftover.parent.mkdir(parents=True)
        leftover.write_text('{"protocol_version":2,"hash":"' + HASH_A + '"}\n')
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertTrue((self.state_dir / 'projects').exists())
        result = self.run_c3c('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(record.is_file())
        result = self.run_c3c('--clean')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(os.path.lexists(store))
        self.assertFalse(self.store.exists())
        self.assertFalse((self.state_dir / 'projects').exists())

    def test_check_reports_claude_diagnostics_without_cli_choice(self):
        # --check は Claude の診断（尋ねない・v21 の記憶を読まない）。
        result = self.run_c3c('--check', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('MCP監査ゲート', result.stdout)
        self.assertNotIn('io.c3c.codex-audit-protocol', result.stdout)
        self.assertNotIn('Codex 経路', result.stdout)

    def test_check_reports_leftover_codex_approvals_once(self):
        # v21 の Codex の MCP 承認記録の置き場が残っていれば、--check は引数の有無・件数によらず 1 回だけ知らせる。
        # 見るのは有無だけで、終了コードを変えない。
        other = self.root / 'other'
        other.mkdir()
        store = self.store / 'codex'
        returncodes = {}
        for state in ('absent', 'present'):
            if state == 'present':
                record = store / self.project_name() / 'project-config.json'
                record.parent.mkdir(parents=True)
                record.write_text('{"protocol_version":2,"hash":"' + HASH_A + '"}\n')
            for args in ((), (str(self.proj), str(other))):
                with self.subTest(state=state, targets=len(args)):
                    result = self.run_c3c('--check', *args)
                    lines = self.leftover_lines(result)
                    if state == 'absent':
                        self.assertEqual(lines, [], result.stdout)
                    else:
                        self.assertEqual(len(lines), 1, result.stdout)
                        self.assertIn(str(store), lines[0])
                    self.assert_no_containers()
                    returncodes.setdefault(len(args), set()).add(result.returncode)
        for count, codes in returncodes.items():
            self.assertEqual(len(codes), 1, f'対象 {count} 件の終了コードが置き場の有無で変わった: {codes}')

    def test_project_clean_keeps_leftover_codex_approvals(self):
        # --clean <dir> は v21 の Codex の承認の置き場に触れない（全消しの --clean は mcp-approvals ごと消す）。
        record = self.store / 'codex' / self.project_name() / 'project-config.json'
        record.parent.mkdir(parents=True)
        record.write_text('{"protocol_version":2,"hash":"' + HASH_A + '"}\n')
        before = self.snapshot(self.store / 'codex')
        result = self.run_c3c('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(self.store / 'codex'), before)
        self.assertNotIn('Codex', result.stdout)
        result = self.run_c3c('--clean')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.store.exists())


# python3 不在の環境。fake podman も python なので、jq で同じ形式の記録を書く bash 版に差し替える。
BASH_PODMAN = '''#!/bin/bash
root=%r
if [[ "${1:-}" == --remote=false ]]; then shift; fi
args_json=$(printf '%%s\\0' "$@" | jq -Rsc 'split("\\u0000")[:-1]')
jq -cn --argjson args "$args_json" --arg ctx "${CONTEXT-}" --arg ccd "${C3C_DIR-}" \\
  '{args: $args, stdin: "?", env: {CONTEXT: $ctx, C3C_DIR: $ccd}}' >> "$root/calls"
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


class NoCliChoiceTests(LaunchCase, NoPythonMixin):
    """v22: CLI を指定しない c3c <dir> は、端末と記憶によらず Claude を起動する（尋ねない・記憶を読まない・書かない）。"""

    def test_bare_launch_starts_claude_without_tty_or_prompt(self):
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertNotIn('[1/2]', result.stderr)
        self.assertFalse(os.path.lexists(self.state_dir / 'agent-preferences'))

    def test_launch_without_python3_and_without_gate_targets(self):
        # 記憶のためのホストの Python 3 の前提は無くなった。project 設定ゲートの対象（.claude・.mcp.json）が無ければ
        # python3 なしで起動する。
        self.assertFalse(os.path.lexists(self.proj / '.claude'))
        self.assertFalse(os.path.lexists(self.proj / '.mcp.json'))
        result = self.run_c3c(str(self.proj), env_extra={'PATH': self.path_without_python()})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.main_runs()), 1)
        self.assertNotIn('python3', result.stderr)

    def test_stale_codex_preference_is_ignored_silently(self):
        # v21.2.0 の agent-preference.py が、Git の管理下に無いディレクトリについて読み書きしていた名前
        # （b'path\0' + 実体パスの sha256）。fixture のプロジェクトは Git の管理下に無い。
        name = hashlib.sha256(b'path\0' + os.fsencode(os.path.realpath(self.proj))).hexdigest() + '.json'
        store = self.state_dir / 'agent-preferences'
        store.mkdir(parents=True, mode=0o700)
        record = store / name
        record.write_text('{"schema":1,"agent":"codex"}\n')
        record.chmod(0o600)
        before = record.read_bytes(), record.stat().st_mtime_ns
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertEqual((record.read_bytes(), record.stat().st_mtime_ns), before)
        self.assertEqual(sorted(os.listdir(store)), [name])
        self.assertNotIn('前回の選択', result.stderr)


class LauncherRewriteTests(LaunchCase):
    """実行中の c3c を同じ inode のまま書き換えても、本起動の終了コードと起動が保たれる（本体を { } で囲む構造）。"""

    def test_rewriting_launcher_during_main_run_keeps_exit_code(self):
        # bash は読みながら実行するので、本 run の間に c3c が書き換わると、続きを新しい版の
        # 古いバイト位置から読んで壊れる（2026-11-09 に「予期しないトークン `fi'」で観測）。
        self.state['rewrite_launcher'] = str(self.launcher)
        self.state['run_rc'] = 17
        result = self.run_c3c(str(self.proj))
        self.assertEqual(result.returncode, 17, result.stdout + result.stderr)
        self.assertEqual(len(self.main_runs()), 1)
        self.assertNotIn('構文エラー', result.stderr)
        self.assertNotIn('syntax error', result.stderr)

    def test_rewriting_launcher_during_build_still_launches(self):
        # イメージが無いときのビルドも top-level から呼ぶので、その間の書き換えにも耐える。
        self.state = {'image_exists': False, 'rewrite_launcher': str(self.launcher)}
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertEqual(len(self.compose_calls('build')), 1)
        self.assertNotIn('構文エラー', result.stderr)
        self.assertNotIn('syntax error', result.stderr)

    def test_project_env_cannot_move_the_state_directory(self):
        # state directory は $HOME から算出して .c3c/env を読む前に固定する（#39）。
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nHOME={self.root}/evil\n'
                                       f'CC_STATE_DIR={self.root}/evil\n')
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertIn(str(self.proj), (self.state_dir / 'projects').read_text())
        self.assertFalse((self.root / 'evil').exists())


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
        run = self.assert_single_run(self.run_c3c(str(self.proj)))
        self.assertEqual(run['env']['C3C_GITCONFIG_SOURCE'], str(self.empty()))
        self.assertIsNone(run['env']['GITCONFIG_FILE'])

    def test_set_uses_the_configured_file(self):
        gitconfig = self.root / 'host.gitconfig'
        gitconfig.write_text('[user]\n\tname = x\n')
        self.append_env(f'GITCONFIG_FILE={gitconfig}')
        run = self.assert_single_run(self.run_c3c(str(self.proj)))
        self.assertEqual(run['env']['C3C_GITCONFIG_SOURCE'], str(gitconfig))

    def test_host_environment_value_is_ignored(self):
        result = self.run_c3c(str(self.proj), env_extra={'C3C_GITCONFIG_SOURCE': '/etc/shadow'})
        run = self.assert_single_run(result)
        self.assertEqual(run['env']['C3C_GITCONFIG_SOURCE'], str(self.empty()))

    def test_env_file_cannot_set_the_source(self):
        self.append_env('C3C_GITCONFIG_SOURCE=/etc/shadow')
        result = self.run_c3c(str(self.proj))
        run = self.assert_single_run(result)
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
                result = self.run_c3c(str(self.proj))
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
        result = self.run_c3c(str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('コロンか制御文字', result.stderr)
        self.assert_no_containers()

    def test_colon_in_run_dir_stops(self):
        # GITCONFIG_FILE 未設定のまま、c3c の置き場所（RUN_DIR）にコロンを含める。
        colon_runner = self.root / 'a:b'
        colon_runner.mkdir()
        copy_tree_keeping_symlinks(REPO, colon_runner)
        result = self.run_entry(colon_runner / 'c3c', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('~/.gitconfig の bind 元', result.stderr)
        self.assert_no_containers()

    def test_every_compose_call_gets_the_source(self):
        # 明示ビルド → Claude の project 設定ゲートの検査用コンテナ → 本起動の 3 種すべてに同じ bind 元が渡る。
        self.state['image_exists'] = False
        self.use_claude_gate()
        result = self.run_c3c('-b', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.compose_calls('build')), 1)
        self.assertEqual(len(self.preflight_calls()), 1)
        self.assertEqual(len(self.main_runs()), 1)
        for call in self.compose_calls():
            self.assertEqual(call['env']['C3C_GITCONFIG_SOURCE'], str(self.empty()), call['args'])



# つなぐ場所を書く 4 つの設定 → compose が読む変数（#358・#367・#368）。
MOUNT_RULE_KEYS = {'EXTRA_MOUNT': 'EXTRA_MOUNT', 'SHARED_MOUNT': 'SHARED_MOUNT', 'SECRETS_DIR': 'SECRETS_DIR',
                   'GITCONFIG_FILE': 'C3C_GITCONFIG_SOURCE'}
# compose のファイルに出る変数の分類（#358）。変数を足したら、利用者がつなぐ場所を指定するものは MOUNT_SETTINGS に
# （compose の変数 → 利用者が書く設定。相対と無いパスの試験が自動で走る）、ほかは OTHER_COMPOSE_NAMES に入れる。
MOUNT_SETTINGS = {'EXTRA_MOUNT': 'EXTRA_MOUNT', 'SHARED_MOUNT': 'SHARED_MOUNT', 'SECRETS_DIR': 'SECRETS_DIR',
                  'CODEX_DIR': 'CODEX_DIR', 'AGENTS_DIR': 'AGENTS_DIR', 'CLAUDE_CONFIG_DIR': 'CLAUDE_CONFIG_DIR',
                  'C3C_GITCONFIG_SOURCE': 'GITCONFIG_FILE', 'C3C_HOME_MOUNT_SOURCE': 'HOME_MOUNT',
                  'C3C_HOME_MOUNT_RO_SOURCE': 'HOME_MOUNT_RO'}
OTHER_COMPOSE_NAMES = {
    'ASSET_HASH', 'BASE_IMAGE', 'BUILD_CONTEXT_DIR', 'C3C_CLAUDE_PROJECT_DIR_NAME', 'C3C_DIR',
    'C3C_HOME_MOUNT_RO_TARGET', 'C3C_HOME_MOUNT_TARGET', 'C3C_IMAGE_REF', 'C3C_LAUNCH_IDENTITY_FILE',
    'C3C_NO_FIREWALL', 'CACHEBUST', 'CC_CLAUDE_PERMISSION_MODE', 'CC_CLAUDE_START_MODE', 'CC_PROJECT_METADATA',
    'CC_PROJECT_NAME', 'CC_PROJECT_PATH', 'CLAUDE_CODE_VERSION', 'CLAUDE_PLUGINS_HOST_PATH',
    'CLAUDE_PROJECT_APPROVAL_FILE', 'CLAUDE_SHARED_HOME_PATH', 'CLAUDE_SHARED_HOST_PATH', 'CODEX_CACHEBUST',
    'CONTEXT', 'MCP_APPROVAL_FILE', 'TZ',
    'HOME', 'VAR',  # コメントにだけ出る
}
# .c3c/env に書けるキーのうち、パスでないもの。
NOT_A_PATH = {'TZ', 'C3C_NO_FIREWALL', 'C3C_IPV6', 'SHARED_MOUNT_HOME_ALIAS'}


class MountSourceRuleTests(LaunchCase):
    """#358・#367・#368: つなぐ場所の 4 つの設定は、絶対パスか ~/ 始まりだけを認め、検査した実体をそのまま compose に渡す。

    podman-compose は渡された値を compose.yml の置き場（runner）を基準に、.. を文字の上で畳んでつなぎ、無ければ空の
    ディレクトリを作る。c3c の検査（対象プロジェクトが基準で、symlink をたどる）と読み方が違うと、検査した場所と
    別の場所が黙ってつながる。
    """

    def make(self, path, key, mode=0o700):
        """key の検査を通る対象（GITCONFIG_FILE は通常ファイル、ほかはディレクトリ）を作る。"""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if key == 'GITCONFIG_FILE':
            path.write_text('[user]\n')
        else:
            path.mkdir(mode=mode)
        if key == 'CLAUDE_CONFIG_DIR':
            (path / '.claude.json').write_text('{}')
        return path

    def write_env(self, **settings):
        settings = {'CODEX_DIR': self.codex_dir, **settings}
        lines = [f'{key}={value}' for key, value in settings.items()]
        (self.conf / 'env').write_text('\n'.join(lines) + '\n')

    def key_lines(self, text, kind, key):
        """kind（ERROR: か WARNING:）で始まり、設定の名前が語として出る行。HOME_MOUNT と HOME_MOUNT_RO を分ける。"""
        return [line for line in text.splitlines()
                if line.startswith(kind) and re.search(rf'(?<![A-Z_]){key}(?![A-Z_])', line)]

    def assert_error_line(self, text, key, expect):
        lines = self.key_lines(text, 'ERROR:', key)
        self.assertTrue(any(expect in line for line in lines), f'{key} と {expect!r} のある ERROR の行が無い:\n{text}')

    def assert_stops(self, key, value, expect, shell=False, **kwargs):
        """起動も --check も、同じ ERROR の行に設定の名前と expect を出して止まる。shell ならシェル環境だけに書く。"""
        if shell:
            self.write_env()
            kwargs['env_extra'] = dict(kwargs.get('env_extra') or {}, **{key: str(value)})
        else:
            self.write_env(**{key: value})
        result = self.run_c3c(str(self.proj), **kwargs)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_no_containers()
        self.assert_error_line(result.stderr, key, expect)
        # 起動の検査を呼び忘れても、起動の直前の確かめ直しが代わりに止める。それを検査で止まったと数えない。
        self.assertNotIn('検査の後に', result.stderr)
        result = self.run_c3c('--check', str(self.proj), **kwargs)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('→ 結果: FAIL', result.stdout)
        self.assert_error_line(result.stdout, key, expect)

    def assert_passes_check(self):
        result = self.run_c3c('--check', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('→ 結果: FAIL', result.stdout)
        return result

    def mounted(self, key, result=None, **kwargs):
        """起動して、compose の本起動に渡った値を返す。"""
        result = result or self.run_c3c(str(self.proj), **kwargs)
        return self.assert_single_run(result)['env'][MOUNT_RULE_KEYS[key]]

    def make_dotdot(self, base, key):
        """symlink の後の .. で、たどった先（phys/target）と文字で畳んだ先（target）が分かれる値を作る。"""
        (base / 'phys' / 'in').mkdir(parents=True)
        (base / 'link').symlink_to(base / 'phys' / 'in')
        real = self.make(base / 'phys' / 'target', key)
        return f'{base}/link/../target', real, base / 'target'

    def test_non_absolute_values_stop(self):
        for key in MOUNT_RULE_KEYS:
            base = self.root / f'rel-{key}'
            for place in (self.proj, self.root, self.runner):
                self.make(place / f'rel-{key}', key)
            self.assertTrue(base.exists())
            for value in (f'./rel-{key}', f'../rel-{key}', '.', '..', f'rel-{key}', '~', '~root/x'):
                with self.subTest(key=key, value=value):
                    self.assert_stops(key, value, '絶対パスか ~/ 始まり')

    def test_missing_values_stop_and_create_nothing(self):
        dangling = self.root / 'dangling'
        dangling.symlink_to(self.root / 'nowhere')
        plain = self.root / 'plain'
        plain.write_text('')
        for key in MOUNT_RULE_KEYS:
            for value in (self.root / 'missing', dangling, plain / 'x'):
                with self.subTest(key=key, value=value.name):
                    self.assert_stops(key, value, '見つかりません')
                    self.assertFalse((self.root / 'missing').exists())
                    self.assertFalse((self.root / 'nowhere').exists())
                    self.assertTrue(plain.is_file())

    def test_wrong_kind_stops(self):
        directory = self.root / 'a-dir'
        directory.mkdir(mode=0o700)
        plain = self.root / 'a-file'
        plain.write_text('')
        for key, value in (('GITCONFIG_FILE', directory), ('SECRETS_DIR', plain), ('SHARED_MOUNT', plain)):
            with self.subTest(key=key):
                self.assert_stops(key, value, '見つかりません')

    def test_extra_mount_accepts_any_existing_kind(self):
        directory = self.root / 'a-dir'
        directory.mkdir()
        plain = self.root / 'a-file'
        plain.write_text('')
        for value in (str(directory), str(plain), '/dev/null'):
            with self.subTest(value=value):
                self.write_env(EXTRA_MOUNT=value)
                self.assertEqual(self.mounted('EXTRA_MOUNT'), value)
                self.assert_passes_check()

    def test_compose_gets_the_checked_path(self):
        for key in MOUNT_RULE_KEYS:
            base = self.root / f'cp-{key}'
            target = self.make(base / 'x', key)
            self.make(self.home / f'in-home-{key}', key)
            (base / 'sym').symlink_to(target)
            dotdot, _, _ = self.make_dotdot(base, key)
            values = [str(target), f'~/in-home-{key}', str(base / 'sym'), f'{base}//x', dotdot]
            if key != 'GITCONFIG_FILE':
                values.append(f'~/in-home-{key}/')
            for value in values:
                with self.subTest(key=key, value=value.replace(str(self.root), '')):
                    self.write_env(**{key: value})
                    given = self.mounted(key)
                    written = str(self.home) + value[1:] if value.startswith('~/') else value
                    self.assertEqual(given, os.path.realpath(written))
                    # podman-compose の読み方（runner を基準に、.. を文字で畳む）でも、同じ場所のまま。
                    self.assertEqual(os.path.realpath(given), given)
                    self.assertEqual(os.path.abspath(os.path.join(self.runner, os.path.expanduser(given))), given)
                    self.assertNotRegex(given, r'[:\x00-\x1f\x7f]')

    def test_warns_when_the_previous_target_differs(self):
        for key in MOUNT_RULE_KEYS:
            for case in ('exists', 'missing', 'same'):
                base = self.root / f'warn-{key}-{case}'
                value, real, folded = self.make_dotdot(base, key)
                if case == 'exists':
                    self.make(folded, key)
                elif case == 'same':
                    folded.symlink_to(real)
                with self.subTest(key=key, case=case):
                    self.write_env(**{key: value})
                    launched = self.run_c3c(str(self.proj))
                    self.assertEqual(self.mounted(key, launched), str(real))
                    for text in (launched.stderr, self.assert_passes_check().stdout):
                        lines = self.key_lines(text, 'WARNING:', key)
                        if case == 'same':
                            self.assertEqual(lines, [])
                        else:
                            self.assertEqual(len(lines), 1, text)
                            self.assertIn(f'（{real}）', lines[0])
                            self.assertIn(f' {folded} ', lines[0])
                    if case == 'missing':
                        self.assertFalse(os.path.lexists(folded))
            with self.subTest(key=key, case='no dotdot'):
                plain_link = self.root / f'plain-link-{key}'
                plain_link.symlink_to(real)
                self.write_env(**{key: plain_link})
                launched = self.run_c3c(str(self.proj))
                self.assertEqual(self.mounted(key, launched), str(real))
                self.assertEqual(self.key_lines(launched.stderr, 'WARNING:', key), [])
                self.assertEqual(self.key_lines(self.assert_passes_check().stdout, 'WARNING:', key), [])

    def test_bad_real_name_stops(self):
        for key in MOUNT_RULE_KEYS:
            base = self.root / f'bad-{key}'
            self.make(base / 'nl', key)  # 末尾の改行を落とすと、こちらにつながる
            for label, name in (('colon', 'a:b'), ('trailing newline', 'nl\n'), ('tab', 'a\tb')):
                with self.subTest(key=key, name=label):
                    link = base / ('link-' + label.replace(' ', '-'))
                    link.symlink_to(self.make(base / name, key))
                    self.assert_stops(key, link, 'コロンか制御文字')

    def test_source_that_vanishes_with_the_resolver_stops(self):
        # /proc/self は見るプロセスごとに実体が違い、解決した realpath と一緒に消える。
        for key, value in (('EXTRA_MOUNT', '/proc/self'), ('GITCONFIG_FILE', '/proc/self/status')):
            with self.subTest(key=key):
                self.assert_stops(key, value, '解決できません')

    # --- HOME の形と ~/ の展開（#370・#371） ---------------------------------

    def make_home(self, path):
        path = Path(path)
        (path / '.claude').mkdir(parents=True)
        (path / '.claude.json').write_text('{}')
        return path

    def test_home_with_ampersand(self):
        # bash 5.2 以降の ${v/#\~\//$HOME/} は、HOME の中の & を ~/ に置き換える（#370）。
        home = self.make_home(self.root / 'h&me')
        for name, key in MOUNT_SETTINGS.items():
            with self.subTest(key=key):
                target = self.make(home / f'x-{key}', key)
                self.write_env(**{key: f'~/x-{key}'})
                result = self.run_c3c(str(self.proj), env_extra={'HOME': str(home)})
                self.assertEqual(self.assert_single_run(result)['env'][name], str(target))
                result = self.run_c3c('--check', str(self.proj), env_extra={'HOME': str(home)})
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_codex_home_with_ampersand_is_compared(self):
        home = self.make_home(self.root / 'h&me')
        (home / 'cx').mkdir(mode=0o700)
        (home / 'data' / 'cx').mkdir(parents=True, mode=0o700)
        cases = (('CODEX_DIR', {'CODEX_DIR': home / 'cx'}, '~/cx', '（シェル環境の CODEX_HOME=~/cx）を指しています'),
                 ('HOME_MOUNT', {'HOME_MOUNT': home / 'data'}, '~/data/cx', '秘密か認証の置き場（シェル環境の CODEX_HOME'))
        for key, settings, codex_home, expect in cases:
            with self.subTest(key=key):
                self.write_env(**settings)
                env = {'HOME': str(home), 'CODEX_HOME': codex_home}
                result = self.run_c3c(str(self.proj), env_extra=env)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assert_no_containers()
                self.assert_error_line(result.stderr, key, expect)
                result = self.run_c3c('--check', str(self.proj), env_extra=env)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assert_error_line(result.stdout, key, expect)

    def test_agents_dir_overlap_with_ampersand_warns(self):
        # CLAUDE_CONFIG_DIR は、AGENTS_DIR の検査の時点ではまだ ~/ の綴り。
        home = self.make_home(self.root / 'h&me')
        (home / 'cfg' / '.claude' / 'skills').mkdir(parents=True)
        (home / 'cfg' / '.claude.json').write_text('{}')
        self.write_env(CLAUDE_CONFIG_DIR='~/cfg', AGENTS_DIR='~/cfg/.claude/skills')
        result = self.run_c3c(str(self.proj), env_extra={'HOME': str(home)})
        self.assert_single_run(result)
        (line,) = self.key_lines(result.stderr, 'WARNING:', 'AGENTS_DIR')
        self.assertIn(f'{home}/cfg/.claude の範囲が重なる', line)

    def test_no_home_replacement_is_left(self):
        # ~/ の展開は expand_home_prefix() だけで行う。前の書き方が残ると、HOME の中の & を ~/ と読む。
        left = [line for line in (REPO / 'c3c').read_text().splitlines()
                if not line.lstrip().startswith('#') and re.search(r'\$\{[^}]*/#\\?~', line)]
        self.assertEqual(left, [])

    def home_stop_modes(self):
        proj = str(self.proj)
        return ([proj], ['-b', proj], ['--check', proj], ['--check'], ['--clean', proj], ['--clean'])

    def snapshot_root(self):
        """仮の場所の全部（偽の podman の記録を除く）。HOME の指す先がまだ無ければ、無いままかも分かる。"""
        fixture = (str(self.root / 'calls'), str(self.state_path))
        return [entry for entry in self.snapshot(self.root) if entry[0] not in fixture]

    def assert_home_stops(self, args, **kwargs):
        before = self.snapshot_root()
        result = self.run_c3c(*args, **kwargs)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue(result.stderr.startswith('ERROR: HOME'), result.stderr)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.snapshot_root(), before)

    def make_cleanable(self):
        """--clean が消すもの（ビルドの文脈）を置く。止まったときに残っていることを見るため。"""
        context = self.runner / '.build-context' / self.project_name()
        context.mkdir(parents=True)
        (context / 'stale.txt').write_text('stale\n')

    def test_bad_home_stops_every_mode(self):
        self.make_cleanable()
        (self.root / 'phys' / 'in').mkdir(parents=True)
        (self.root / 'link').symlink_to(self.root / 'phys' / 'in')
        self.make_home(self.root / 'phys' / 'h')  # symlink をたどった先
        (self.make_home(self.root / 'h') / 'a').mkdir()  # 文字で畳んだ先
        # bash が HOME を passwd から埋めるなら、次の形は本物の HOME を触るので走らせない。
        unset = ('env', '-u', 'HOME', 'bash')
        subprocess.run([*unset, '-c', '[[ ! -v HOME ]]'], env=self.env, cwd=self.root, check=True)
        cases = [('unset', {'command_prefix': unset})]
        cases += [(home, {'env_extra': {'HOME': home}})
                  for home in ('relh', './relh', f'{self.root}/link/../h', f'{self.root}/h/a/..')]
        for label, kwargs in cases:
            for args in self.home_stop_modes():
                with self.subTest(home=label.replace(str(self.root), ''), args=[a.replace(str(self.root), '') for a in args]):
                    self.assert_home_stops(args, **kwargs)

    def test_empty_home_stops_every_mode(self):
        # 検査が空の HOME を通すと、c3c は / の下を書き、消しに行く。検査のすぐ後の dirname を失敗させ、その前に終わらせる。
        self.make_cleanable()
        shim = self.bin / 'dirname'
        shim.write_text('#!/bin/sh\nexit 1\n')
        shim.chmod(0o755)
        # 対照: 検査を通る HOME でも、何も書かず何も消さずに終わる（守りが効いている）。効かなければ、ここで落ちて先へ進まない。
        home = self.make_home(self.root / 'h')
        for args in self.home_stop_modes():
            before = self.snapshot_root()
            result = self.run_c3c(*args, env_extra={'HOME': str(home)})
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertTrue(result.stderr.startswith('ERROR: 起動スクリプトの実体を解決できません'), result.stderr)
            self.assertEqual(self.calls, [])
            self.assertEqual(self.snapshot_root(), before)
        for args in self.home_stop_modes():
            with self.subTest(args=[a.replace(str(self.root), '') for a in args]):
                self.assert_home_stops(args, env_extra={'HOME': ''})

    def test_bad_home_leaves_help_and_usage_errors(self):
        for args, rc in ((['--help'], 0), (['--no-such-option'], 2)):
            with self.subTest(args=args):
                result = self.run_c3c(*args, env_extra={'HOME': ''})
                self.assertEqual(result.returncode, rc, result.stdout + result.stderr)
                self.assertNotIn('ERROR: HOME', result.stderr)

    def test_usual_homes_start(self):
        # 止めるのは .. だけの段。symlink、末尾の /、// 始まり、名前の一部の .. は今までどおり使える。
        real = self.make_home(self.root / 'real-home')
        (self.root / 'home-link').symlink_to(real)
        homes = (str(self.root / 'home-link'), f'{real}/', f'/{real}',
                 str(self.make_home(self.root / 'a..b')), str(self.make_home(self.root / '..x')))
        self.write_env()
        for home in homes:
            with self.subTest(home=home.replace(str(self.root), '')):
                self.assert_single_run(self.run_c3c(str(self.proj), env_extra={'HOME': home}))

    def test_empty_and_unset_are_unchanged(self):
        for key in MOUNT_RULE_KEYS:
            for label, settings in (('empty', {key: ''}), ('unset', {})):
                with self.subTest(key=key, case=label):
                    self.write_env(**settings)
                    given = self.mounted(key)
                    if key == 'GITCONFIG_FILE':
                        self.assertEqual(given, str(self.runner / 'empty.gitconfig'))
                    else:
                        self.assertIn(given, (None, ''))

    def test_shell_environment_values_follow_the_same_rule(self):
        for key in MOUNT_RULE_KEYS:
            base = self.root / f'sh-{key}'
            for place in (self.proj, self.root, self.runner):
                self.make(place / f'rel-{key}', key)
            dotdot, real, _ = self.make_dotdot(base, key)
            with self.subTest(key=key, value='rel'):
                self.assert_stops(key, f'rel-{key}', '絶対パスか ~/ 始まり', shell=True)
            with self.subTest(key=key, value='dotdot'):
                self.write_env()
                self.assertEqual(self.mounted(key, env_extra={key: dotdot}), str(real))
                result = self.run_c3c('--check', str(self.proj), env_extra={key: dotdot})
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_realpath_failure_stops(self):
        shim = self.bin / 'realpath'
        shim.write_text('#!/bin/sh\nold=\nlast=\nfor a in "$@"; do [ "$a" = -e ] && old=1; last=$a; done\n'
                        'case "$old$last" in 1*/rpfail-*) exit 1 ;; esac\n'
                        f'exec {shlex.quote(shutil.which("realpath"))} "$@"\n')
        shim.chmod(0o755)
        for key in MOUNT_RULE_KEYS:
            with self.subTest(key=key):
                self.assert_stops(key, self.make(self.root / f'rpfail-{key}', key), '解決できません')

    def test_check_reports_every_failing_setting(self):
        self.write_env(**{key: 'rel' for key in MOUNT_RULE_KEYS})
        result = self.run_c3c('--check', str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('→ 結果: FAIL', result.stdout)
        for key in MOUNT_RULE_KEYS:
            self.assert_error_line(result.stdout, key, '絶対パスか ~/ 始まり')
        result = self.run_c3c(str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_no_containers()
        (line,) = [line for line in result.stderr.splitlines() if line.startswith('ERROR:')]
        self.assertIn('GITCONFIG_FILE=rel は絶対パスか ~/ 始まり', line)

    def test_spelled_variables_are_not_inherited(self):
        # 検査の前の綴りを残す内部の変数を、起動した人のシェル環境から受け継がない。
        (self.home / 'data').mkdir()
        (self.home / 'vault').mkdir()
        self.write_env(HOME_MOUNT='~/data')
        result = self.run_c3c(str(self.proj), env_extra={'SECRETS_DIR_SPELLED': '/'})
        self.assert_single_run(result)
        self.write_env(SHARED_MOUNT_HOME_ALIAS='1')
        result = self.run_c3c(str(self.proj), env_extra={'SHARED_MOUNT_SPELLED': str(self.home / 'vault')})
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_no_containers()
        self.assert_error_line(result.stderr, 'SHARED_MOUNT_HOME_ALIAS', '存在する SHARED_MOUNT')
        self.write_env()
        result = self.run_c3c(str(self.proj), env_extra={'EXTRA_MOUNT_SPELLED': str(self.home / '.claude' / 'step')})
        self.assert_single_run(result)

    # --- 設定を足したときに、分類と試験を忘れない -----------------------------

    def test_every_compose_variable_is_classified(self):
        # YAML は読み解かず、ファイルの文字（コメントを含む）から変数の名前を全部拾う。見ないもの: 分類済みの変数を
        # 別のマウントに使い回す変更と、変数の無い固定の場所の :ro のマウント。
        found = set()
        for path in sorted(REPO.glob('compose*.yml')):
            with self.subTest(file=path.name):
                text = path.read_text()
                names = re.findall(r'\$\{?([A-Za-z_]\w*)', text)
                found |= set(names)
                self.assertEqual(text.count('$'), len(names), '拾えない書き方の $ がある')
                # 文字に無い $ や名前が YAML の読み込みで現れるのは、エスケープとタグだけ。
                self.assertNotIn('\\', text)
                self.assertNotIn('!', text)
        self.assertEqual(set(MOUNT_SETTINGS) & OTHER_COMPOSE_NAMES, set())
        self.assertEqual(found, set(MOUNT_SETTINGS) | OTHER_COMPOSE_NAMES)
        match = re.search(r'^ENV_FILE_ALLOWED_KEYS=\(\n(.*?)^\)', (REPO / 'c3c').read_text(), re.M | re.S)
        self.assertIsNotNone(match, 'c3c に ENV_FILE_ALLOWED_KEYS がありません')
        allowed = set(match.group(1).split())
        self.assertEqual(allowed, set(MOUNT_SETTINGS.values()) | NOT_A_PATH)
        self.assertLessEqual(OTHER_COMPOSE_NAMES & allowed, NOT_A_PATH)

    def test_every_mount_setting_stops_on_relative_and_missing(self):
        # 同じ実物を、絶対パスで書けば起動も --check も通り、.. の無い相対パスで書けば止まる。止まる理由は相対である
        # ことだけになる（設定を足して make() の種類を合わせ忘れると、絶対パスのほうが落ちる）。HOME_MOUNT と
        # HOME_MOUNT_RO は HOME の下しか認めないので、対象プロジェクトを HOME の下へ移し、その中に実物を置く。
        self.proj = self.proj.rename(self.home / 'proj')
        self.conf = self.proj / '.c3c'
        missing = self.home / 'missing'
        for key in sorted(set(MOUNT_SETTINGS.values())):
            target = self.make(self.proj / f'target-{key}', key)
            with self.subTest(key=key, value='absolute'):
                self.write_env(**{key: target})
                self.assert_single_run(self.run_c3c(str(self.proj)))
                self.assert_passes_check()
            with self.subTest(key=key, value='relative'):
                self.assert_stops(key, target.name, '絶対パス')
            with self.subTest(key=key, value='relative with ..'):
                self.assert_stops(key, f'../proj/{target.name}', '絶対パス')
            with self.subTest(key=key, value='missing'):
                self.assert_stops(key, missing, '')
                self.assertFalse(os.path.lexists(missing))

    # --- 検査の後、コンテナの起動までに場所が変わる ---------------------------

    def assert_changed_after_check(self, result, key):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_error_line(result.stderr, key, '検査の後に')
        self.assertEqual(self.main_runs(), [])
        # 本起動の直前で止まっても、起動の身元情報のファイルを残さない。
        store = self.state_dir / 'launch-identity'
        self.assertEqual([p for p in store.rglob('*') if not p.is_dir()], [])

    def test_source_removed_after_the_check_stops(self):
        # 前の版がビルドの文脈に残したファイルは、検査の後に c3c 自身が消す。
        stale = self.runner / '.build-context' / self.project_name() / 'copilot-version.txt'
        for key in ('EXTRA_MOUNT', 'GITCONFIG_FILE'):
            with self.subTest(key=key):
                stale.parent.mkdir(parents=True, exist_ok=True)
                stale.write_text('stale\n')
                self.write_env(**{key: stale})
                result = self.run_c3c('-b', str(self.proj))
                self.assert_changed_after_check(result, key)
                self.assertEqual(self.compose_calls('run'), [])
                self.assertFalse(stale.exists())

    def change_during(self, key, when):
        base = self.root / f'during-{key}-{when}-{time.monotonic_ns()}'
        target = self.make(base / 'target', key)
        other = self.make(base / 'other', key)
        self.state['change_source'] = {'when': when, 'path': str(target), 'other': str(other)}
        self.write_env(**{key: target})

    def test_source_replaced_during_the_build_stops(self):
        for gate in (False, True):
            if gate:
                self.use_claude_gate()
            for key in MOUNT_RULE_KEYS:
                with self.subTest(key=key, gate=gate):
                    self.change_during(key, 'build')
                    result = self.run_c3c('-b', str(self.proj))
                    self.assertEqual(len(self.compose_calls('build')), 1)
                    self.assert_changed_after_check(result, key)
                    self.assertEqual(self.compose_calls('run'), [])

    def test_source_replaced_during_the_gate_stops(self):
        self.use_claude_gate()
        for key in MOUNT_RULE_KEYS:
            with self.subTest(key=key):
                self.change_during(key, 'preflight')
                result = self.run_c3c(str(self.proj))
                self.assertEqual(len(self.preflight_calls()), 1, result.stderr)
                self.assert_changed_after_check(result, key)

    def test_kind_changed_at_the_same_place_stops(self):
        for key in MOUNT_RULE_KEYS:
            for was_file in ((False, True) if key == 'EXTRA_MOUNT' else (key == 'GITCONFIG_FILE',)):
                with self.subTest(key=key, was_file=was_file):
                    base = self.root / f'kind-{key}-{was_file}'
                    base.mkdir()
                    target, replacement = base / 'target', base / 'replacement'
                    file, directory = (target, replacement) if was_file else (replacement, target)
                    file.write_text('')
                    directory.mkdir(mode=0o700)
                    self.state['change_source'] = {'when': 'build', 'path': str(target), 'replacement': str(replacement)}
                    self.write_env(**{key: target})
                    result = self.run_c3c('-b', str(self.proj))
                    self.assertFalse(replacement.exists())
                    self.assert_changed_after_check(result, key)
                    self.assertEqual(self.compose_calls('run'), [])

    def test_special_file_changed_to_another_kind_stops(self):
        # 通常ファイルでもディレクトリでもないものどうしの入れ替わりも、種類の変化として止める。
        base = self.root / 'special'
        base.mkdir()
        target, replacement = base / 'target', base / 'replacement'
        os.mkfifo(target)
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(replacement))
        self.state['change_source'] = {'when': 'build', 'path': str(target), 'replacement': str(replacement)}
        self.write_env(EXTRA_MOUNT=target)
        result = self.run_c3c('-b', str(self.proj))
        self.assertTrue(target.is_socket())
        self.assert_changed_after_check(result, 'EXTRA_MOUNT')
        self.assertEqual(self.compose_calls('run'), [])

    def test_special_files_are_accepted(self):
        fifo = self.root / 'fifo'
        os.mkfifo(fifo)
        for value in ('/dev/null', str(fifo)):
            with self.subTest(value=value):
                self.write_env(EXTRA_MOUNT=value)
                self.assertEqual(self.mounted('EXTRA_MOUNT'), value)

    def test_gitconfig_link_moved_before_the_overlap_check_stops(self):
        # 検査した実体が HOME_MOUNT の中に在れば、重なりを比べる前に元の symlink が外へ向いても止まる。
        data = self.home / 'data'
        inside = self.make(data / 'gitconfig', 'GITCONFIG_FILE')
        outside = self.make(self.home / 'outside.gitconfig', 'GITCONFIG_FILE')
        link = self.home / 'link.gitconfig'
        link.symlink_to(inside)
        # GITCONFIG_FILE の後に検査する SECRETS_DIR の解決のときに、symlink を張り替える。
        (self.home / 'sec').mkdir(mode=0o700)
        shim = self.bin / 'realpath'
        shim.write_text('#!/bin/sh\nfor a in "$@"; do last=$a; done\n'
                        f'case "$last" in */sec) ln -sfn {shlex.quote(str(outside))} {shlex.quote(str(link))} ;; esac\n'
                        f'exec {shlex.quote(shutil.which("realpath"))} "$@"\n')
        shim.chmod(0o755)
        self.write_env(GITCONFIG_FILE=link, SECRETS_DIR='~/sec', HOME_MOUNT='~/data')
        result = self.run_c3c(str(self.proj))
        self.assertEqual(os.readlink(link), str(outside))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_no_containers()
        self.assert_error_line(result.stderr, 'GITCONFIG_FILE', 'HOME_MOUNT')

    def test_previous_target_with_newline_stays_on_one_line(self):
        base = self.root / 'oldnl'
        value, _, folded = self.make_dotdot(base, 'EXTRA_MOUNT')
        folded.symlink_to(self.make(base / 'a\nb', 'EXTRA_MOUNT'))
        self.write_env(EXTRA_MOUNT=value)
        for text in (self.run_c3c(str(self.proj)).stderr, self.assert_passes_check().stdout):
            (line,) = self.key_lines(text, 'WARNING:', 'EXTRA_MOUNT')
            self.assertIn('書き直してください', line)

    def test_spelling_with_newline_stays_on_one_line(self):
        # .c3c/env には改行を書けないので、シェル環境から渡す。
        base = self.root / 'spellnl'
        (base / 'phys' / 'in').mkdir(parents=True)
        (base / 'li\nnk').symlink_to(base / 'phys' / 'in')
        self.make(base / 'phys' / 'target', 'EXTRA_MOUNT')
        self.write_env()
        result = self.run_c3c(str(self.proj), env_extra={'EXTRA_MOUNT': f'{base}/li\nnk/../target'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (line,) = self.key_lines(result.stderr, 'WARNING:', 'EXTRA_MOUNT')
        self.assertIn('書き直してください', line)

    def outputs(self, *args, **kwargs):
        result = self.run_c3c(*args, **kwargs)
        return result.returncode, result.stdout, result.stderr

    def test_error_with_newline_stays_on_one_line(self):
        # .c3c/env には改行を書けないので、シェル環境から渡す。? を書いた値の出力と、全部が同じになる。
        def compare(key, value, expect, tail):
            for args in ([str(self.proj)], ['--check', str(self.proj)]):
                with self.subTest(key=key, value=value.replace(str(self.root), ''), args=args[:-1]):
                    broken = self.outputs(*args, env_extra={key: value})
                    shown = value.replace('\n', '?')
                    self.assertEqual(broken, self.outputs(*args, env_extra={key: shown}))
                    self.assertNotEqual(broken[0], 0)
                    lines = self.key_lines(broken[1 if args[0] == '--check' else 2], 'ERROR:', key)
                    self.assertTrue(any(shown in line and expect in line and line.endswith(tail) for line in lines),
                                    broken[1] + broken[2])

        env_file = self.conf / 'env'
        for key in (*MOUNT_SETTINGS.values(), 'CODEX_HOME'):
            env_file.write_text(f'CODEX_DIR={self.codex_dir}\n' if key == 'CODEX_HOME' else '')
            compare(key, 'rel\nname', '', '指定してください。' if key == 'AGENTS_DIR' else '起動を中止します。')
        env_file.write_text('')
        for key in MOUNT_RULE_KEYS:
            compare(key, f'{self.root}/missing\nname', '見つかりません', '起動を中止します。')

    def test_warning_with_newline_stays_on_one_line(self):
        for name in ('packages.txt', 'requirements.txt', 'allowed-domains.txt'):
            (self.conf / name).write_text('')  # 無いと、それだけで WARN になる
        # 初回だけ出る INFO（保護の 13 項目を作った知らせ）を、先に済ませる。
        self.write_env()
        self.assert_single_run(self.run_c3c(str(self.proj)))
        secrets = self.root / 'sec'
        secrets.mkdir(mode=0o700)
        (secrets / 'export').mkdir(mode=0o700)
        # 末尾の改行は、$(basename …) で受けると ? になる前に落ちる。
        for place, label in ((secrets, 'SECRETS_DIR'), (secrets / 'export', 'SECRETS_DIR/export')):
            (place / 'tail\n').write_text('')
            (place / 'tail\n').chmod(0o644)
            self.write_env(SECRETS_DIR=secrets)
            self.assertIn(f'WARNING: {label} 内の tail? のパーミッションが 644 です。chmod 600 を推奨します。',
                          self.outputs(str(self.proj))[2].splitlines())
            (place / 'tail\n').unlink()
        broken, shown = secrets / 'a\nb', secrets / 'a?b'
        broken.write_text('')
        broken.chmod(0o644)
        self.write_env(SECRETS_DIR=secrets)
        want = 'WARNING: SECRETS_DIR 内の a?b のパーミッションが 644 です。chmod 600 を推奨します。'
        launched = [self.outputs(str(self.proj))]
        broken.rename(shown)
        launched.append(self.outputs(str(self.proj)))
        # 既定の偽の podman は、ハッシュのラベルに空を返して別の WARNING を出す。イメージが無ければ見に行かない。
        self.state['image_exists'] = False
        checked = [self.outputs('--check', str(self.proj))]
        shown.rename(broken)
        checked.append(self.outputs('--check', str(self.proj)))
        for (rc, stdout, stderr), other, out in ((*launched, launched[0][2]), (*checked, checked[0][1])):
            self.assertEqual((rc, stdout, stderr), other)
            self.assertEqual(rc, 0, stdout + stderr)
            self.assertIn(want, out.splitlines())
        self.assertIn('PASS: 0   WARN: 1   FAIL: 0', checked[0][1])
        # 対照: 警告が無ければ PASS に数える（警告が --check の集計に入っている）。
        broken.chmod(0o600)
        rc, stdout, stderr = self.outputs('--check', str(self.proj))
        self.assertEqual(rc, 0, stdout + stderr)
        self.assertIn('PASS: 1   WARN: 0   FAIL: 0', stdout)

    # 1 行で出すために ? へ替える文字の全部（NUL は値に入らない）。
    LINE_MARKS = ''.join(map(chr, [*range(1, 0x20), *range(0x7f, 0xa0), 0x2028, 0x2029]))

    def assert_marks_become_question(self, env):
        """値の中の LINE_MARKS が全部 ? になり、日本語は変わらない（? を書いた値の出力と、全部が同じになる）。"""
        outputs = [self.outputs(str(self.proj), env_extra={**env, 'EXTRA_MOUNT': f'relは{marks}名'})
                   for marks in (self.LINE_MARKS, '?' * len(self.LINE_MARKS))]
        self.assertEqual(*outputs)
        self.assertEqual(outputs[0][0], 1)
        (line,) = self.key_lines(outputs[0][2], 'ERROR:', 'EXTRA_MOUNT')
        self.assertIn('relは' + '?' * len(self.LINE_MARKS) + '名', line)
        self.assertTrue(line.endswith('起動を中止します。'), line)
        return line

    def test_messages_do_not_depend_on_the_locale(self):
        # ASCII の外の制御文字（U+0085 は改行、U+009B は端末の制御の始まり）と行の区切りも、ロケールによらず ? にする。
        # POSIXLY_CORRECT があると、GNU sed は […] の中の \x80 を文字どおりに読む。
        self.write_env()
        lines = set()
        for env in ({'LC_ALL': 'C'}, {'LC_ALL': 'C.UTF-8'}, {'LC_ALL': 'C.UTF-8', 'POSIXLY_CORRECT': '1'}):
            with self.subTest(env=env):
                lines.add(self.assert_marks_become_question(env))
        self.assertEqual(len(lines), 1, lines)

    def test_messages_do_not_depend_on_a_multibyte_locale(self):
        # 整形を親のロケールで走らせると、GBK では UTF-8 の文字のバイトが隣とくっつき、? にならない文字が残る。
        # 入っていない環境が多いので、その場で作る。
        env = {'LOCPATH': str(self.root / 'locales'), 'LC_ALL': 'xx_gbk'}
        (self.root / 'locales').mkdir()
        try:
            subprocess.run(['localedef', '--no-archive', '-c', '-i', 'zh_CN', '-f', 'GBK',
                            str(self.root / 'locales' / 'xx_gbk')], capture_output=True)
            charmap = subprocess.run(['locale', 'charmap'], capture_output=True, text=True,
                                     env={**self.env, **env}).stdout.strip()
        except FileNotFoundError:
            charmap = ''
        if charmap != 'GBK':
            self.skipTest('GBK のロケールを作れない')
        self.write_env()
        self.assert_marks_become_question(env)

    def replace_display_sed(self, body):
        """PATH の sed を、表示の整形だけ body を走らせるものに替える。

        ほかの使い方（プロジェクト名、タイムゾーン、-e で呼ぶ validate-build-input.sh）は本物に渡す。整形の式や
        オプションで見分けないのは、書き方を変えても試験が空振りしないようにするため。
        """
        fake = self.bin / 'sed'
        fake.write_text('#!/bin/sh\ncase "$*" in *"[^a-z0-9_-]"*|*zoneinfo*|"-e "*) exec ' + shlex.quote(shutil.which('sed'))
                        + ' "$@" ;; esac\n' + body + '\n')
        fake.chmod(0o755)

    def warning_and_error_outputs(self):
        """警告だけの設定と止まる設定の、起動と --check の（終了コード、出力）を返す。"""
        secrets = self.root / 'sec'
        secrets.mkdir(mode=0o700, exist_ok=True)
        (secrets / 'a\nb').write_text('')
        (secrets / 'a\nb').chmod(0o644)
        # 初回だけ出る INFO（保護の 13 項目を作った知らせ）を、先に済ませる。
        self.write_env()
        self.assert_single_run(self.run_c3c(str(self.proj)))
        found = {}
        for kind, settings, env in (('WARNING', {'SECRETS_DIR': secrets}, {}),
                                    ('ERROR', {}, {'EXTRA_MOUNT': 'rel\nは名'})):
            self.write_env(**settings)
            for mode, args in (('launch', []), ('check', ['--check'])):
                rc, stdout, stderr = self.outputs(*args, str(self.proj), env_extra=env)
                found[kind, mode] = rc, stderr if mode == 'launch' else stdout
        return found

    def assert_messages_and_results(self, found):
        want = 'WARNING: SECRETS_DIR 内の a?b のパーミッションが 644 です。chmod 600 を推奨します。'
        for (kind, mode), (rc, text) in found.items():
            with self.subTest(kind=kind, mode=mode):
                self.assertEqual(rc, 0 if kind == 'WARNING' else 1, text)
                if kind == 'WARNING':
                    self.assertIn(want, text.splitlines())
                else:
                    (line,) = self.key_lines(text, 'ERROR:', 'EXTRA_MOUNT')
                    self.assertIn('rel?は名', line)
                    self.assertTrue(line.endswith('起動を中止します。'), line)
                if mode == 'check':
                    self.assertIn('→ 結果: ' + ('WARN' if kind == 'WARNING' else 'FAIL'), text)

    def test_messages_do_not_need_gnu_sed(self):
        # BusyBox などの sed には -z が無い。警告だけの所で止まらず、止まる所では理由が出る。表示も GNU sed と同じ。
        real = self.warning_and_error_outputs()
        self.assert_messages_and_results(real)
        self.replace_display_sed('case "$1" in -*z*) echo "sed: invalid option -- z" >&2; exit 1 ;; esac\n'
                                 'exec ' + shlex.quote(shutil.which('sed')) + ' "$@"')
        self.assertEqual(self.warning_and_error_outputs(), real)

    def test_messages_appear_when_the_formatting_fails(self):
        # 整形のコマンドが必ず失敗しても、警告は文を出して続き、エラーは文を出して止まる。--check の集計にも入る。
        self.replace_display_sed('echo "sed: broken" >&2; exit 4')
        found = self.warning_and_error_outputs()
        self.assert_messages_and_results(found)
        for _, text in found.values():
            self.assertNotIn('sed: broken', text)
            self.assertNotIn('内容診断ができませんでした', text)  # 対照: 検証の sed は本物のまま

    def test_warning_does_not_stop_with_readonly_locale(self):
        # 表示を整えるために、c3c のシェルの LC_ALL へ代入しない（readonly だと、警告のはずの所で止まる）。
        bash_env = self.root / 'bash-env'
        bash_env.write_text('readonly LC_ALL\n')
        secrets = self.root / 'sec'
        secrets.mkdir(mode=0o700)
        (secrets / 'f').write_text('')
        (secrets / 'f').chmod(0o644)
        self.write_env(SECRETS_DIR=secrets)
        result = self.run_c3c(str(self.proj), env_extra={'BASH_ENV': str(bash_env)})
        self.assert_single_run(result)
        self.assertIn('WARNING: SECRETS_DIR 内の f のパーミッションが 644 です。chmod 600 を推奨します。',
                      result.stderr.splitlines())

    def test_home_mount_ro_message_does_not_claim_a_swap(self):
        # 読み取り専用のマウントは、コンテナから差し替えられない（#363）。止める理由の文を分ける。
        (self.home / 'sec-real').mkdir(mode=0o700)
        (self.home / 'data' / 'pair').mkdir(parents=True)
        (self.home / 'data' / 'pair' / 'smid').symlink_to(self.home / 'sec-real')
        (self.home / 'sec4').symlink_to(self.home / 'data' / 'pair' / 'smid')
        for key, swap in (('HOME_MOUNT_RO', False), ('HOME_MOUNT', True)):
            with self.subTest(key=key):
                self.write_env(SECRETS_DIR='~/sec4', **{key: '~/data/pair'})
                result = self.run_c3c(str(self.proj))
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                (line,) = self.key_lines(result.stderr, 'ERROR:', key)
                self.assertIn('途中の段', line)
                (self.assertIn if swap else self.assertNotIn)('差し替えられる', line)

    def test_rewritten_source_at_the_same_place_is_accepted(self):
        # git config --global などは、同じ場所へ新しいファイルを mv で置き直す。場所は同じなので止めない。
        gitconfig = self.make(self.root / 'host.gitconfig', 'GITCONFIG_FILE')
        replacement = self.root / 'host.gitconfig.lock'
        replacement.write_text('[user]\n\tname = y\n')
        self.state['change_source'] = {'when': 'build', 'path': str(gitconfig), 'replacement': str(replacement)}
        self.write_env(GITCONFIG_FILE=gitconfig)
        result = self.run_c3c('-b', str(self.proj))
        self.assertEqual(self.mounted('GITCONFIG_FILE', result), str(gitconfig))
        self.assertFalse(replacement.exists())

    def test_launcher_path_with_leading_double_slash(self):
        # bash の pwd -P は先頭の // を残す。4 つとも未設定なら、同梱の空ファイルの綴りで起動を止めない。
        self.write_env()
        result = self.run_entry('/' + str(self.c3c), str(self.proj))
        self.assert_single_run(result)


class RwLaunchCase(LaunchCase):
    """書けるマウントの重なりと、途中の段の試験に共通の補助。試験は持たない。"""

    def setUp(self):
        super().setUp()
        self.cfg = self.root / 'cfg'
        self.outside = self.root / 'outside'
        self.reset()

    def reset(self):
        for path in (self.home, self.cfg, self.outside):
            shutil.rmtree(path, ignore_errors=True)
        (self.home / '.claude').mkdir(parents=True)
        (self.home / '.claude.json').write_text('{}')
        (self.cfg / '.claude').mkdir(parents=True)
        (self.cfg / '.claude.json').write_text('{}')
        self.outside.mkdir()

    def directory(self, path):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        return path

    def link(self, path, target):
        """path を target への symlink にする。先に在るもの（土台の ~/.claude など）は置き換える。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_dir() and not path.is_symlink():
            path.rmdir()
        elif os.path.lexists(path):
            path.unlink()
        path.symlink_to(target)
        return path

    def write_env(self, **settings):
        settings = {'CODEX_DIR': self.codex_dir, **settings}
        (self.conf / 'env').write_text(''.join(f'{key}={value}\n' for key, value in settings.items() if value is not None))

    def each_mode(self, settings, judge, env_extra=None, args=(), prefix=('bash',), target=None, cwd=None, entry=None):
        """--check、起動の順に走らせ、モードごとの subTest の中で judge(モード, 結果, 出力) を呼ぶ。CODEX_DIR=None は書かない。

        target は c3c に渡すディレクトリ（既定は self.proj）、cwd は c3c を呼ぶ場所、entry は c3c を呼ぶパス（既定は self.c3c）。
        """
        self.write_env(**settings)
        target = str(target or self.proj)
        for mode, argv in (('check', ('--check', *(['--'] if '--' in args else []), target)), ('launch', (*args, target))):
            with self.subTest(mode=mode):
                result = self.run_entry(entry or self.c3c, *argv, env_extra=env_extra, command_prefix=prefix, cwd=cwd)
                judge(mode, result, result.stdout + result.stderr)

    def error_lines(self, out):
        return [line for line in out.splitlines() if line.startswith('ERROR:')]

    def assert_stops(self, needle, env_extra=None, args=(), prefix=('bash',), target=None, cwd=None, **settings):
        def judge(mode, result, out):
            self.judge_stop(needle, mode, result, out)

        self.each_mode(settings, judge, env_extra, args, prefix, target, cwd)

    def judge_stop(self, needle, mode, result, out):
        self.assertEqual(result.returncode, 1, f'rc が {result.returncode}:\n{out}')
        self.assert_no_containers()
        self.assertTrue(any(needle in line for line in self.error_lines(out)), f'{needle!r} のある ERROR の行が無い:\n{out}')
        if mode == 'check':
            self.assertIn('→ 結果: FAIL', out)

    def assert_passes(self, env_extra=None, target=None, **settings):
        def judge(mode, result, out):
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.error_lines(out), [])
            if mode == 'launch':
                self.assertEqual(len(self.main_runs()), 1, out)

        self.each_mode(settings, judge, env_extra, target=target)


class RwOverlapStopTests(RwLaunchCase):
    """#369: コンテナが書けるマウントの source（CODEX_DIR・HOME_MOUNT）が、c3c の守っている場所と重なれば止まる。

    起動は compose を 1 回も呼ばずに rc 1、--check は rc 1 で「→ 結果: FAIL」。どちらも、行の表示名とパス（途中の段なら
    その段）を含む ERROR の行を出す。事例ごとに reset() で HOME と cfg を作り直す（起動が作る 13 項目と台帳を残さない）。
    """

    # --- CODEX_DIR と、守っている場所 -------------------------------------

    def test_codex_dir_on_claude_dir(self):
        claude = self.home / '.claude'
        with self.subTest(case='same'):
            self.assert_stops(f'HOME の Claude 設定（{claude}）と重なります', args=('-b',), CODEX_DIR='~/.claude')
        with self.subTest(case='inside'):
            self.reset()
            self.directory(claude / 'hooks')
            self.assert_stops(f'HOME の Claude 設定（{claude}）と重なります', CODEX_DIR='~/.claude/hooks')
        with self.subTest(case='symlink target'):
            self.reset()
            real = self.directory(self.outside / 'claude')
            self.link(claude, real)
            self.assert_stops(f'HOME の Claude 設定（{real}）と重なります', CODEX_DIR=real)
        with self.subTest(case='CLAUDE_CONFIG_DIR'):
            self.reset()
            self.assert_stops(f'CLAUDE_CONFIG_DIR（{self.cfg}/.claude）と重なります',
                              CLAUDE_CONFIG_DIR=self.cfg, CODEX_DIR=self.cfg / '.claude')

    def test_codex_dir_holds_claude_json_target(self):
        target = self.directory(self.home / 'cx') / 'cj.json'
        target.write_text('{}')
        self.link(self.home / '.claude.json', target)
        self.assert_stops(f'HOME の Claude 設定（{target}）と重なります', CODEX_DIR='~/cx')

    def test_codex_dir_holds_claude_json_mid(self):
        real = self.outside / 'real.json'
        real.write_text('{}')
        mid = self.link(self.home / 'cx' / 'mid', real)
        self.link(self.home / '.claude.json', mid)
        self.assert_stops(f'HOME の Claude 設定 へ向かう解決の途中の段（{mid}）を含みます', CODEX_DIR='~/cx')

    def test_codex_dir_on_agents_dir(self):
        agents = self.home / 'group' / 'ag'
        for value in ('~/group/ag', '~/group', '~/group/ag/child'):
            with self.subTest(CODEX_DIR=value):
                self.reset()
                self.directory(agents / 'child')
                self.assert_stops(f'AGENTS_DIR（{agents}）と重なります', AGENTS_DIR='~/group/ag', CODEX_DIR=value)

    def test_codex_dir_on_secrets_and_gitconfig(self):
        with self.subTest(case='SECRETS_DIR'):
            secrets = self.directory(self.home / 'sec')
            self.assert_stops(f'SECRETS_DIR（{secrets}）と重なります', SECRETS_DIR='~/sec', CODEX_DIR='~/sec')
        with self.subTest(case='GITCONFIG_FILE'):
            self.reset()
            gitconfig = self.directory(self.home / 'gc') / 'gitconfig'
            gitconfig.write_text('[user]\n')
            self.assert_stops(f'GITCONFIG_FILE（{gitconfig}）と重なります', GITCONFIG_FILE='~/gc/gitconfig', CODEX_DIR='~/gc')

    def test_codex_dir_on_checkout_and_state(self):
        with self.subTest(case='checkout'):
            inside = self.directory(self.runner / 'cx')
            self.assert_stops(f'c3c の checkout（{self.runner}）と重なります', CODEX_DIR=inside)
        with self.subTest(case='state directory'):
            self.reset()
            self.directory(self.home / '.local' / 'state')
            self.assert_stops(f'c3c の state directory（{self.state_dir}）と重なります', CODEX_DIR='~/.local/state')

    def test_codex_dir_mid_of_protected(self):
        self.directory(self.outside / 'ag')
        hop = self.link(self.home / 'cx' / 'hop', self.outside)
        self.link(self.home / 'lnk', hop)
        self.assert_stops(f'AGENTS_DIR へ向かう解決の途中の段（{hop}）を含みます', AGENTS_DIR='~/lnk/ag', CODEX_DIR='~/cx')

    def test_codex_dir_bind_alias_of_claude_dir(self):
        # 同じディレクトリを別のパスで見せる bind mount は、パスを比べるだけでは分からない。
        if shutil.which('unshare') is None:
            self.skipTest('unshare がありません')
        alias = self.directory(self.root / 'alias')
        for name, source, label, settings in (
                ('HOME', self.home / '.claude', 'HOME の Claude 設定', {}),
                ('CLAUDE_CONFIG_DIR', self.cfg / '.claude', 'CLAUDE_CONFIG_DIR', {'CLAUDE_CONFIG_DIR': self.cfg}),
                ('original', self.home / '.claude', '元の ~/.claude', {'CLAUDE_CONFIG_DIR': self.cfg})):
            with self.subTest(case=name):
                self.reset()
                probe = subprocess.run(['unshare', '--user', '--map-root-user', '--mount', 'sh', '-c',
                                        'mount --bind "$1" "$2"', 'sh', str(source), str(alias)],
                                       capture_output=True, text=True)
                if probe.returncode != 0:
                    self.skipTest('unshare --user --mount か mount --bind を使えません: ' + probe.stderr.strip())
                prefix = ('unshare', '--user', '--map-root-user', '--mount', 'bash', '-c',
                          'mount --bind "$1" "$2" && shift 2 && exec bash "$@"', 'sh', str(source), str(alias))
                self.assert_stops(f'{label}（{source}）と同じ実体です', prefix=prefix, CODEX_DIR=alias, **settings)

    # --- CLAUDE_CONFIG_DIR を別の場所にしたときの、元の ~/.claude ----------------

    def test_original_claude_dir_with_config_dir(self):
        claude = self.home / '.claude'
        with self.subTest(case='CODEX_DIR'):
            self.assert_stops(f'元の ~/.claude（{claude}）と重なります', CLAUDE_CONFIG_DIR=self.cfg, CODEX_DIR='~/.claude')
        for key in ('HOME_MOUNT', 'HOME_MOUNT_RO'):
            with self.subTest(case=key):
                self.reset()
                real = self.directory(self.home / 'dotf' / 'claude')
                self.link(claude, real)
                self.assert_stops(f'{key}={self.home}/dotf が秘密か認証の置き場（元の ~/.claude: {real}）と重なります',
                                  CLAUDE_CONFIG_DIR=self.cfg, **{key: '~/dotf'})
        for key, shown in (('CODEX_DIR', '元の ~/.claude.json（{}）と重なります'),
                           ('HOME_MOUNT', '秘密か認証の置き場（元の ~/.claude.json: {}）と重なります'),
                           ('HOME_MOUNT_RO', '秘密か認証の置き場（元の ~/.claude.json: {}）と重なります')):
            with self.subTest(case='.claude.json', key=key):
                self.reset()
                target = self.directory(self.home / 'dotf') / 'cj.json'
                target.write_text('{}')
                self.link(self.home / '.claude.json', target)
                self.assert_stops(shown.format(target), CLAUDE_CONFIG_DIR=self.cfg, **{key: '~/dotf'})

    def test_original_ro_items_with_config_dir(self):
        def fixture():
            self.reset()
            target = self.directory(self.home / 'dotf') / 'settings.json'
            target.write_text('{}')
            self.link(self.home / '.claude' / 'settings.json', target)
            return target

        for key, shown in (('HOME_MOUNT', 'c3c の守っている領域（元の ~/.claude の 13 項目: {}）と重なります'),
                           ('CODEX_DIR', '元の ~/.claude の 13 項目（{}）と重なります')):
            with self.subTest(key=key):
                self.assert_stops(shown.format(fixture()), CLAUDE_CONFIG_DIR=self.cfg, **{key: '~/dotf'})
        with self.subTest(key='HOME_MOUNT_RO'):
            fixture()
            self.assert_passes(CLAUDE_CONFIG_DIR=self.cfg, HOME_MOUNT_RO='~/dotf')

    def test_unresolvable_original_ro_item(self):
        # 比べる相手を解決できなければ、比べる起動だけを止める。
        item = self.home / '.claude' / 'settings.json'
        shown = f'元の ~/.claude の 13 項目（{item}）のパスを解決できません（symlink のループなど）。'
        for case, settings, tail in (
                ('HOME_MOUNT_RO', {'CODEX_DIR': None, 'HOME_MOUNT_RO': '~/safe'}, None),
                ('HOME_MOUNT', {'CODEX_DIR': None, 'HOME_MOUNT': '~/safe'}, 'HOME_MOUNT・HOME_MOUNT_RO と重なるか'),
                ('CODEX_DIR', {}, 'CODEX_DIR と重なるか')):
            with self.subTest(case=case):
                self.reset()
                self.directory(self.home / 'safe')
                self.link(item, item)
                if tail is None:
                    self.assert_passes(CLAUDE_CONFIG_DIR=self.cfg, **settings)
                else:
                    self.assert_stops(shown + tail, CLAUDE_CONFIG_DIR=self.cfg, **settings)

    # --- HOME_MOUNT・HOME_MOUNT_RO へ向かう途中の段 ----------------------------

    def test_home_mount_mid_in_writable_dir(self):
        link = self.home / 'link'
        for key in ('HOME_MOUNT', 'HOME_MOUNT_RO'):
            def stops(step, inside, **settings):
                self.assert_stops(f'ERROR: {key} へ向かう解決の途中の段（{step}）が {inside}の中にあります', **{key: '~/link'}, **settings)

            def fixture(*steps):
                """~/link から steps を順に通って ~/safe に着く道を作る。"""
                target = self.directory(self.home / 'safe')
                for step in reversed(steps):
                    target = self.link(step, target)
                self.link(link, target)

            cx = self.home / 'cx'
            with self.subTest(key=key, case='CODEX_DIR'):
                self.reset()
                fixture(cx / 'step')
                stops(cx / 'step', f'CODEX_DIR（{cx}）', CODEX_DIR='~/cx')
            with self.subTest(key=key, case='~/.claude'):
                self.reset()
                fixture(self.home / '.claude' / 'step')
                stops(self.home / '.claude' / 'step', f'基点の .claude（{self.home}/.claude）', CODEX_DIR=None)
            with self.subTest(key=key, case='CLAUDE_CONFIG_DIR'):
                self.reset()
                fixture(self.cfg / '.claude' / 'step')
                stops(self.cfg / '.claude' / 'step', f'基点の .claude（{self.cfg}/.claude）', CLAUDE_CONFIG_DIR=self.cfg)
            with self.subTest(key=key, case='~/.claude is a symlink'):
                self.reset()
                real = self.directory(self.outside / 'claude')
                self.link(self.home / '.claude', real)
                fixture(real / 'step')
                stops(real / 'step', f'基点の .claude（{real}）')
            with self.subTest(key=key, case='first of two steps'):
                self.reset()
                fixture(cx / 'first', self.home / 'other' / 'last')
                stops(cx / 'first', f'CODEX_DIR（{cx}）', CODEX_DIR='~/cx')
            with self.subTest(key=key, case='last of two steps'):
                self.reset()
                fixture(self.home / 'other' / 'first', cx / 'last')
                stops(cx / 'last', f'CODEX_DIR（{cx}）', CODEX_DIR='~/cx')
            with self.subTest(key=key, case='all steps outside'):
                self.reset()
                self.directory(cx)
                fixture(self.home / 'other' / 'first', self.home / 'other' / 'last')
                self.assert_passes(CODEX_DIR='~/cx', **{key: '~/link'})

    def test_home_mount_mid_stop_keeps_rw_overlap_warning(self):
        safe = self.directory(self.home / 'safe')
        self.link(self.home / 'link', self.link(self.home / '.claude' / 'step', safe))
        for key in ('HOME_MOUNT', 'HOME_MOUNT_RO'):
            def judge(mode, result, out):
                self.assertEqual(result.returncode, 1, out)
                self.assertTrue(any('へ向かう解決の途中の段' in line for line in self.error_lines(out)), out)
                self.assertIn(f'WARNING: {key}={safe} と {safe} の範囲が重なるため、別の rw マウント経由でも書けます。', out)

            with self.subTest(key=key):
                self.each_mode({key: '~/link', 'EXTRA_MOUNT': safe}, judge)

    # --- 検査に落ちた設定と、起動の前から在る同じ名前の変数 ------------------------

    def test_failed_setting_is_not_compared(self):
        # 設定そのものの検査が落ちたら、その診断だけを出し、重なりの ERROR を重ねない。
        def secrets():
            self.directory(self.home / 'cx' / 'noexport')

        def nothing():
            self.directory(self.home / 'cx')

        for key, value, fixture, shown in (
                ('SECRETS_DIR', '~/cx', secrets, 'noexport が見つかりました'),
                ('GITCONFIG_FILE', '~/cx/gitconfig', nothing, 'GITCONFIG_FILE='),
                ('AGENTS_DIR', '~/cx/ag', nothing, 'AGENTS_DIR='),
                ('EXTRA_MOUNT', 'rel', nothing, 'EXTRA_MOUNT=rel'),
                ('SHARED_MOUNT', 'rel', nothing, 'SHARED_MOUNT=rel')):
            def judge(mode, result, out):
                self.assertEqual(result.returncode, 1, out)
                self.assert_no_containers()
                self.assertTrue(any(shown in line for line in self.error_lines(out)), out)
                self.assertNotIn('ERROR: CODEX_DIR=', out)
                self.assertNotIn('途中の段', out)

            with self.subTest(key=key):
                self.reset()
                fixture()
                self.each_mode({key: value, 'CODEX_DIR': '~/cx'}, judge)

    def test_inherited_variable_of_same_name(self):
        startup = self.root / 'startup.sh'
        for declared in ('declare -a GUARD_PASSED=(old)', 'declare -n GUARD_PASSED=HOME', 'declare -n GUARD_PASSED=inherited',
                         'declare -A GUARD_PASSED=([SECRETS_DIR]=1)'):
            startup.write_text(declared + '\n')
            with self.subTest(declared=declared, case='separate'):
                self.assert_passes(env_extra={'BASH_ENV': str(startup)})
            with self.subTest(declared=declared, case='overlap'):
                self.assert_stops('HOME の Claude 設定', env_extra={'BASH_ENV': str(startup)}, CODEX_DIR='~/.claude')
        # 名前参照の参照先は、値も export も残り、c3c の子に届く。
        startup.write_text('export C3C_TEST_PARENT_EXPORT=kept\ndeclare -n GUARD_PASSED=C3C_TEST_PARENT_EXPORT\n')

        def judge(mode, result, out):
            self.assertEqual(result.returncode, 0, out)
            if mode == 'launch':
                self.assertEqual(self.main_runs()[0]['env']['C3C_TEST_PARENT_EXPORT'], 'kept')

        with self.subTest(case='referenced variable is kept'):
            self.each_mode({}, judge, env_extra={'BASH_ENV': str(startup)})

    # --- 止めない組と、今までどおりの文 ---------------------------------------

    def test_separate_dirs_still_launch(self):
        for name in ('.claude-codex', '.codex-container'):
            with self.subTest(CODEX_DIR=name):
                self.reset()
                self.directory(self.home / name)
                self.assert_passes(CODEX_DIR=f'~/{name}')
        with self.subTest(case='CLAUDE_CONFIG_DIR is HOME'):
            self.reset()
            self.assert_passes(CLAUDE_CONFIG_DIR=self.home)
        with self.subTest(case='default'):
            self.reset()
            self.assert_passes()

    def test_first_launch_without_claude_dir(self):
        claude = self.home / '.claude'
        claude.rmdir()
        self.directory(self.home / '.codex-container')

        def judge(mode, result, out):
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.error_lines(out), [])
            self.assertEqual(claude.is_dir(), mode == 'launch')

        self.each_mode({'CODEX_DIR': '~/.codex-container'}, judge)

    def test_home_mount_messages_are_kept(self):
        with self.subTest(case='CODEX_DIR spelling'):
            self.directory(self.home / 'codexreal')
            self.link(self.home / 'lnk' / 'codex', self.home / 'codexreal')
            self.assert_stops(f'HOME_MOUNT={self.home}/lnk が秘密か認証の置き場（CODEX_DIR: {self.home}/lnk/codex）と重なります',
                              HOME_MOUNT='~/lnk', CODEX_DIR='~/lnk/codex')
        with self.subTest(case='relative CODEX_HOME'):
            self.reset()
            self.directory(self.home / 'data' / 'guard')
            self.assert_stops('ERROR: HOME_MOUNT か HOME_MOUNT_RO を使うときは、シェル環境の CODEX_HOME（rcx）を絶対パスか ~/ 始まりで',
                              env_extra={'CODEX_HOME': 'rcx'}, CODEX_DIR=None, HOME_MOUNT_RO='~/data/guard')

    def test_broken_claude_settings_keep_their_own_error(self):
        # 基点か .claude.json が壊れているときは、その診断だけを出す（CODEX_DIR と比べられない、とは言わない）。
        claude_json = self.home / '.claude.json'
        real = shlex.quote(shutil.which('readlink', path=os.environ['PATH']))
        fake = self.root / 'fake-readlink'
        fake.mkdir()
        (fake / 'readlink').write_text('#!/bin/sh\nfor last; do :; done\ncase "$last" in */.claude.json) exit 1 ;; esac\n'
                                       f'exec {real} "$@"\n')
        (fake / 'readlink').chmod(0o755)

        def unreadable():
            self.link(claude_json, 'missing.json')
            return {}, {'PATH': str(fake) + ':' + self.env['PATH']}, 'は壊れた symlink です（リンク先を辿れません'

        def dangling():
            self.link(claude_json, 'missing.json')
            return {}, None, 'は壊れた symlink です（リンク先 missing.json を辿れません'

        def is_directory():
            claude_json.unlink()
            claude_json.mkdir()
            return {}, None, '.claude.json がディレクトリです'

        def relative_base():
            return {'CLAUDE_CONFIG_DIR': 'cfg'}, None, 'CLAUDE_CONFIG_DIR=cfg は絶対パス（または ~/ 始まり）で'

        def missing_base():
            return {'CLAUDE_CONFIG_DIR': self.root / 'none'}, None, f'CLAUDE_CONFIG_DIR={self.root}/none が見つかりません'

        def home_alias():
            # 基点の .claude.json と元の .claude.json が同じファイルになる。
            self.link(self.outside / 'homelink', self.home)
            self.link(claude_json, claude_json)
            return {'CLAUDE_CONFIG_DIR': self.outside / 'homelink'}, None, 'は壊れた symlink です'

        for setup in (unreadable, dangling, is_directory, relative_base, missing_base, home_alias):
            with self.subTest(case=setup.__name__):
                self.reset()
                settings, env_extra, expected = setup()

                def judge(mode, result, out):
                    self.assertEqual(result.returncode, 1, out)
                    self.assert_no_containers()
                    lines = self.error_lines(out)
                    self.assertTrue(any(expected in line for line in lines), out)
                    self.assertEqual([line for line in lines if line.startswith('ERROR: CODEX_DIR=')
                                      or 'CODEX_DIR と重なるかを比べられない' in line], [])
                    if setup is home_alias:
                        self.assertEqual(len(lines), 1, out)

                self.each_mode(settings, judge, env_extra)


# つなぐ場所: (表示名, その場所へ向かう途中の段があると、守っている場所の検査とは別に止まる書ける場所)。
# 'self' は、つなぐ先そのもの（書き込みでつなぐ場所だけ）。
STEP_STOPS = {
    'CODEX_DIR': ('CODEX_DIR', ('.claude', 'self')),
    'SECRETS_DIR': ('SECRETS_DIR', ('.claude',)),
    'AGENTS_DIR': ('AGENTS_DIR', ('.claude',)),
    'GITCONFIG_FILE': ('GITCONFIG_FILE', ('.claude',)),
    'EXTRA_MOUNT': ('EXTRA_MOUNT', ('.claude', 'CODEX_DIR', 'HOME_MOUNT', 'self')),
    'SHARED_MOUNT': ('SHARED_MOUNT', ('.claude', 'CODEX_DIR', 'HOME_MOUNT', 'self')),
    'WORK': ('作業ディレクトリ', ('.claude', 'CODEX_DIR', 'HOME_MOUNT', 'self')),
    'HOME_MOUNT': ('HOME_MOUNT', ('self',)),
    'CLAUDE_CONFIG_DIR': ('基点の .claude', ('.claude',)),
    '~/.claude': ('基点の .claude', ('self',)),
    'STATE': ('c3c の state directory', ('.claude',)),
}


class RwOverlapWarnTests(RwLaunchCase):
    """#369: コンテナの書ける場所が、ホストの Claude の設定・AGENTS_DIR・HOME の 2 キーと重なれば、止めずに警告する。

    重なりの WARNING の行（途中の段の警告は含めない）の全部を、起動と --check の両方で期待と比べる。
    """

    def setUp(self):
        super().setUp()
        self.claude = self.home / '.claude'
        self.claude_json = self.home / '.claude.json'

    # --- 警告の文 -----------------------------------------------------------

    def base_line(self, other, real=None):
        return (f'WARNING: {other} が {real or self.claude} を含む（または含まれる）ため、別の rw マウント経由で書けます。'
                '~/.claude 設定の読み取り専用保護はこの経路には効きません。')

    def agents_line(self, agents, other):
        return f'WARNING: AGENTS_DIR={agents} と {other} の範囲が重なるため、別の rw マウント経由で書けます。'

    def home_line(self, key, source, other):
        return f'WARNING: {key}={source} と {other} の範囲が重なるため、別の rw マウント経由でも書けます。'

    def base_json_line(self, other, real):
        return f'WARNING: {other} が 基点の .claude.json（{real}）と重なるため、別の rw マウント経由で書けます。'

    def original_line(self, other, label, real):
        return (f'WARNING: {other} が {label}（{real}）と重なるため、コンテナから書けます。'
                'ホストの Claude Code が読む設定です。')

    def json_in_line(self, real, label, where):
        return (f'WARNING: 基点の .claude.json の実体（{real}）が {label}（{where}）と重なるため、'
                'そのファイルをコンテナから書けます。')

    def unresolved_line(self, label, path):
        return (f'WARNING: {label}（{path}）を解決できず（symlink のループなど）、'
                '書ける場所と重なるかを比べられません。')

    # --- 判定 ---------------------------------------------------------------

    def overlap_lines(self, out):
        return Counter(line for line in out.splitlines() if line.startswith('WARNING:') and '途中の段' not in line
                       and re.search(r'重なるため|を含む（または含まれる）|比べられません', line))

    def assert_warns(self, *lines, env_extra=None, status=True, **settings):
        def judge(mode, result, out):
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.error_lines(out), [])
            self.assertEqual(self.overlap_lines(out), Counter(lines), out)
            if mode == 'launch':
                self.assertEqual(len(self.main_runs()), 1, out)
            elif status:
                self.assertIn('→ 結果: WARN', out)

        self.each_mode({'CODEX_DIR': None, **settings}, judge, env_extra)

    def assert_warns_then_stops(self, needle, *lines, **settings):
        """警告が出た後に、needle を含む ERROR で止まる。"""
        def judge(mode, result, out):
            self.judge_stop(needle, mode, result, out)
            self.assertEqual(self.overlap_lines(out), Counter(lines), out)
            shown = out.splitlines()
            stop = next(i for i, line in enumerate(shown) if line.startswith('ERROR:') and needle in line)
            for line in lines:
                self.assertLess(shown.index(line), stop, out)

        self.each_mode({'CODEX_DIR': None, **settings}, judge)

    def file(self, path, text='{}'):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    # --- 足りなかった組 -----------------------------------------------------

    def test_file_mount_warns(self):
        with self.subTest(case='settings.json'):
            target = self.file(self.claude / 'settings.json')
            self.assert_warns(self.base_line(target), EXTRA_MOUNT=target)
        with self.subTest(case='hooks'):
            self.reset()
            target = self.file(self.claude / 'hooks' / 'a.sh')
            self.assert_warns(self.base_line(target), EXTRA_MOUNT=target)
        with self.subTest(case='AGENTS_DIR'):
            self.reset()
            target = self.file(self.home / 'ag' / 'a.md')
            self.assert_warns(self.agents_line(self.home / 'ag', target), AGENTS_DIR='~/ag', EXTRA_MOUNT=target)
        for key in ('HOME_MOUNT', 'HOME_MOUNT_RO'):
            with self.subTest(case=key):
                self.reset()
                target = self.file(self.home / 'data' / 'a.txt')
                self.assert_warns(self.home_line(key, self.home / 'data', target), EXTRA_MOUNT=target, **{key: '~/data'})

    def test_double_slash_warns(self):
        with self.subTest(case='HOME'):
            target = self.directory(self.claude / 'hooks')
            self.assert_warns(self.base_line(target), env_extra={'HOME': f'/{self.home}'}, EXTRA_MOUNT=target)
        with self.subTest(case='CLAUDE_CONFIG_DIR'):
            self.reset()
            target = self.directory(self.cfg / '.claude' / 'hooks')
            self.assert_warns(self.base_line(target, self.cfg / '.claude'), CLAUDE_CONFIG_DIR=f'/{self.cfg}', EXTRA_MOUNT=target)
        with self.subTest(case='AGENTS_DIR'):
            self.reset()
            target = self.directory(self.home / 'ag' / 'child')
            self.assert_warns(self.agents_line(self.home / 'ag', target), AGENTS_DIR=f'/{self.home}/ag', EXTRA_MOUNT=target)

    def test_double_slash_agents_dir_warns(self):
        with self.subTest(case='base'):
            skills = self.directory(self.claude / 'skills')
            self.assert_warns(self.agents_line(skills, self.claude), AGENTS_DIR=f'/{skills}')
        with self.subTest(case='CODEX_DIR'):
            self.reset()
            agents = self.directory(self.home / 'ag')
            self.assert_warns_then_stops(f'AGENTS_DIR（{agents}）と重なります', self.agents_line(agents, agents),
                                         AGENTS_DIR=f'/{agents}', CODEX_DIR=agents)

    def test_original_claude_dir_warns(self):
        with self.subTest(case='EXTRA_MOUNT'):
            hooks = self.directory(self.claude / 'hooks')
            self.assert_warns(self.original_line(hooks, '元の ~/.claude', self.claude),
                              CLAUDE_CONFIG_DIR=self.cfg, EXTRA_MOUNT='~/.claude/hooks')
        with self.subTest(case='SHARED_MOUNT'):
            self.reset()
            self.assert_warns(self.original_line(self.claude, '元の ~/.claude', self.claude),
                              CLAUDE_CONFIG_DIR=self.cfg, SHARED_MOUNT='~/.claude')
        with self.subTest(case='work'):
            self.reset()
            real = self.directory(self.proj / 'dot')
            self.link(self.claude, real)
            self.assert_warns(self.original_line(self.proj, '元の ~/.claude', real), CLAUDE_CONFIG_DIR=self.cfg)

    def test_original_items_warn_once_per_place(self):
        a, b = self.directory(self.home / 'a'), self.directory(self.home / 'b')
        self.link(self.claude / 'settings.json', self.file(a / 's.json'))
        self.link(self.claude / 'CLAUDE.md', self.file(a / 'c.md', ''))
        self.link(self.claude / 'statusline.sh', self.file(b / 'st.sh', ''))
        self.link(self.claude / 'hooks', self.directory(b / 'hk'))
        self.assert_warns(self.original_line(a, '元の ~/.claude/settings.json', a / 's.json'),
                          self.original_line(b, '元の ~/.claude/hooks', b / 'hk'),
                          CLAUDE_CONFIG_DIR=self.cfg, EXTRA_MOUNT='~/a', SHARED_MOUNT='~/b')

    def test_original_claude_json_warns(self):
        with self.subTest(case='base .claude'):
            target = self.file(self.cfg / '.claude' / 'runtime.json')
            self.link(self.claude_json, target)
            self.assert_warns(self.original_line(self.cfg / '.claude', '元の ~/.claude.json', target), CLAUDE_CONFIG_DIR=self.cfg)
        with self.subTest(case='SHARED_MOUNT'):
            self.reset()
            target = self.file(self.home / 'dotf' / 'cj.json')
            self.link(self.claude_json, target)
            self.assert_warns(self.original_line(self.home / 'dotf', '元の ~/.claude.json', target),
                              CLAUDE_CONFIG_DIR=self.cfg, SHARED_MOUNT='~/dotf')

    def test_missing_claude_dir_warns(self):
        self.claude.rmdir()

        def judge(mode, result, out):
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.error_lines(out), [])
            self.assertEqual(self.overlap_lines(out), Counter((
                self.base_line(self.home), self.base_json_line(self.home, self.claude_json))), out)
            if mode == 'check':
                self.assertIn('→ 結果: WARN', out)
                self.assertFalse(os.path.lexists(self.claude), '--check が ~/.claude を作りました')
            else:
                self.assertEqual(len(self.main_runs()), 1, out)

        self.each_mode({'CODEX_DIR': None, 'EXTRA_MOUNT': self.home}, judge)

    def test_claude_json_inside_mount_warns(self):
        for key in ('EXTRA_MOUNT', 'SHARED_MOUNT'):
            with self.subTest(case=key):
                self.reset()
                target = self.file(self.home / 'dotf' / 'cj.json')
                self.link(self.claude_json, target)
                self.assert_warns(self.base_json_line(self.home / 'dotf', target), **{key: '~/dotf'})
        with self.subTest(case='work'):
            self.reset()
            target = self.file(self.proj / 'cj.json')
            self.link(self.claude_json, target)
            self.assert_warns(self.base_json_line(self.proj, target))

    def test_claude_json_in_other_place_warns(self):
        with self.subTest(case='base item'):
            target = self.file(self.claude / 'settings.json')
            self.link(self.claude_json, target)
            self.assert_warns(self.json_in_line(target, '基点の .claude/settings.json', target))
        with self.subTest(case='AGENTS_DIR'):
            self.reset()
            target = self.file(self.home / 'ag' / 'cj.json')
            self.link(self.claude_json, target)
            self.assert_warns(self.json_in_line(target, 'AGENTS_DIR', self.home / 'ag'), AGENTS_DIR='~/ag')
        with self.subTest(case='original .claude'):
            self.reset()
            target = self.file(self.claude / 'other.json')
            self.link(self.cfg / '.claude.json', target)
            self.assert_warns(self.json_in_line(target, '元の ~/.claude', self.claude), CLAUDE_CONFIG_DIR=self.cfg)
        with self.subTest(case='original item'):
            self.reset()
            target = self.file(self.home / 'a' / 's.json')
            self.link(self.claude / 'settings.json', target)
            self.link(self.cfg / '.claude.json', target)
            self.assert_warns(self.json_in_line(target, '元の ~/.claude/settings.json', target), CLAUDE_CONFIG_DIR=self.cfg)
        with self.subTest(case='two original items'):
            # 2 つの項目が当たっても、警告は最初の項目の 1 行だけ。
            self.link(self.claude / 'CLAUDE.md', target)
            self.assert_warns(self.json_in_line(target, '元の ~/.claude/settings.json', target), CLAUDE_CONFIG_DIR=self.cfg)

    def test_config_dir_overlapping_original_warns(self):
        base = self.cfg / '.claude'
        with self.subTest(case='inside original'):
            self.link(base, self.directory(self.claude / 'hooks' / 'sub'))
            self.assert_warns(self.original_line(base, '元の ~/.claude', self.claude), CLAUDE_CONFIG_DIR=self.cfg)
        with self.subTest(case='original item inside'):
            self.reset()
            target = self.file(base / 'other.md', '')
            self.link(self.claude / 'CLAUDE.md', target)
            self.assert_warns(self.original_line(base, '元の ~/.claude/CLAUDE.md', target), CLAUDE_CONFIG_DIR=self.cfg)

    def test_unresolvable_original_item_warns(self):
        settings = self.claude / 'settings.json'
        for name in ('settings.json', 'CLAUDE.md'):
            self.link(self.claude / name, self.claude / name)
        hooks = self.directory(self.claude / 'hooks')
        lines = (self.unresolved_line('元の ~/.claude/settings.json', settings),
                 self.original_line(hooks, '元の ~/.claude', self.claude))
        self.assert_warns(*lines, CLAUDE_CONFIG_DIR=self.cfg, EXTRA_MOUNT='~/.claude/hooks')

        def judge(mode, result, out):
            self.judge_stop(f'元の ~/.claude の 13 項目（{settings}）のパスを解決できません', mode, result, out)
            self.assertEqual(self.overlap_lines(out), Counter(lines if mode == 'check' else ()), out)

        with self.subTest(case='HOME_MOUNT'):
            self.directory(self.home / 'data')
            self.each_mode({'CODEX_DIR': None, 'CLAUDE_CONFIG_DIR': self.cfg, 'EXTRA_MOUNT': '~/.claude/hooks',
                            'HOME_MOUNT': '~/data'}, judge)

    def test_agents_dir_with_missing_base_warns(self):
        (self.cfg / '.claude').rmdir()
        self.assert_warns(self.agents_line(self.cfg, self.cfg / '.claude'),
                          self.json_in_line(self.cfg / '.claude.json', 'AGENTS_DIR', self.cfg),
                          CLAUDE_CONFIG_DIR=self.cfg, AGENTS_DIR=self.cfg)

    def test_unenterable_base_is_left_to_the_stop(self):
        if os.geteuid() == 0:
            self.skipTest('root は権限の無いディレクトリにも入れます')
        self.claude.chmod(0o600)
        self.addCleanup(self.claude.chmod, 0o700)

        def judge(mode, result, out):
            needle = f'{self.claude} に入れません' if mode == 'check' else f'{self.claude}/hooks を作成できません'
            self.judge_stop(needle, mode, result, out)
            self.assertEqual(len(self.error_lines(out)), 1, out)
            self.assertEqual(self.overlap_lines(out), Counter((self.base_json_line(self.home, self.claude_json),)), out)

        self.each_mode({'CODEX_DIR': None, 'EXTRA_MOUNT': self.home}, judge)

    def test_failed_setting_is_not_compared(self):
        # 検査に落ちた値（相対パス）を、プロジェクトを基準に比べて警告しない。
        self.link(self.proj / 'rel', self.directory(self.claude / 'hooks'))
        self.write_env(CODEX_DIR=None, EXTRA_MOUNT='rel')
        result = self.run_c3c('--check', str(self.proj), cwd=self.proj)
        out = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, out)
        self.assertEqual(len(self.error_lines(out)), 1, out)
        self.assertIn('EXTRA_MOUNT=rel', self.error_lines(out)[0])
        self.assertEqual(self.overlap_lines(out), Counter(), out)

    # --- 変わらない組 -------------------------------------------------------

    def test_neighbours_are_silent(self):
        with self.subTest(case='same prefix'):
            self.directory(self.home / '.claude2')
            self.assert_warns(status=False, EXTRA_MOUNT='~/.claude2')
        with self.subTest(case='HOME is a symlink'):
            self.reset()
            home = self.link(self.root / 'home-link', self.home)
            project = self.directory(self.home / 'work')
            shutil.copytree(self.conf, project / '.c3c')
            (project / '.c3c' / 'env').write_text('')
            for argv in (('--check', str(home / 'work')), (str(home / 'work'),)):
                result = self.run_c3c(*argv, env_extra={'HOME': str(home)})
                out = result.stdout + result.stderr
                self.assertEqual(result.returncode, 0, out)
                self.assertEqual(self.overlap_lines(out), Counter(), out)
        with self.subTest(case='no ~/.claude'):
            self.reset()
            self.claude.rmdir()
            self.assert_warns(status=False, EXTRA_MOUNT=self.outside)
            self.assertTrue((self.claude / 'hooks').is_dir())
        with self.subTest(case='base is a symlink to the original'):
            self.reset()
            self.link(self.cfg / '.claude', self.claude)
            self.assert_warns(status=False, CLAUDE_CONFIG_DIR=self.cfg)

    def test_same_base_warns_once(self):
        hooks = self.directory(self.claude / 'hooks')
        self.assert_warns(self.base_line(hooks), CLAUDE_CONFIG_DIR=self.home, EXTRA_MOUNT='~/.claude/hooks')

    def test_two_places_warn_separately(self):
        hooks, skills = self.directory(self.claude / 'hooks'), self.directory(self.claude / 'skills')
        self.assert_warns(self.base_line(hooks), self.base_line(skills), EXTRA_MOUNT=hooks, SHARED_MOUNT=skills)

    def test_each_shared_place_warns(self):
        with self.subTest(case='work'):
            real = self.directory(self.proj / 'dot')
            self.link(self.claude, real)
            self.assert_warns(self.base_line(self.proj, real))
        data = self.home / 'data'
        for key in ('AGENTS_DIR', 'HOME_MOUNT', 'HOME_MOUNT_RO'):
            with self.subTest(case=key):
                self.reset()
                child = self.directory(data / 'child')
                line = self.agents_line(data, child) if key == 'AGENTS_DIR' else self.home_line(key, data, child)
                self.assert_warns(line, SHARED_MOUNT=child, **{key: '~/data'})
        with self.subTest(case='AGENTS_DIR in base'):
            self.reset()
            skills = self.directory(self.claude / 'skills')
            self.assert_warns(self.agents_line(skills, self.claude), AGENTS_DIR=skills)

    def test_agents_dir_and_codex_dir_warn_then_stop(self):
        codex = self.directory(self.home / 'ag' / 'codex')
        self.assert_warns_then_stops(f'AGENTS_DIR（{self.home}/ag）と重なります', self.agents_line(self.home / 'ag', codex),
                                     AGENTS_DIR='~/ag', CODEX_DIR=codex)

    def test_warnings_continue_after_a_stop(self):
        hooks = self.directory(self.claude / 'hooks')
        self.write_env(CODEX_DIR='~/.claude', EXTRA_MOUNT='~/.claude/hooks')
        result = self.run_c3c('--check', str(self.proj))
        out = result.stdout + result.stderr
        self.judge_stop(f'HOME の Claude 設定（{self.claude}）と重なります', 'check', result, out)
        self.assertEqual(self.overlap_lines(out), Counter((self.base_line(hooks),)), out)


class MountSourceStepTests(RwLaunchCase):
    """#369: つなぐ場所へ向かう途中の段（symlink か .. で出るディレクトリ）が、コンテナの書ける場所の中にあれば知らせる。

    基点の .claude・CODEX_DIR・HOME_MOUNT・つなぐ先そのものの中なら止まる。作業ディレクトリ・EXTRA_MOUNT・SHARED_MOUNT の
    中なら WARNING を出して進む。段が書ける場所の外にあるだけなら、何も出さない。
    """

    def reset(self):
        super().reset()
        for path in (self.proj / 'step', self.proj / 'data'):
            if path.is_symlink():
                path.unlink()
            elif path.exists():
                path.rmdir()

    def route(self, key, *steps, name=''):
        """つなぐ場所 key へ、steps（symlink を置くパス）を順に通って実体に着く道を作り、(設定, 渡すディレクトリ, 実体) を返す。

        name は、1 回の起動で複数の道を使うときに、入口と実体を分ける。
        """
        entry, real = self.home / f'link{name}', self.home / f'real{name}'
        settings, target = {}, None
        if key == 'WORK':
            real, target = self.proj, entry
        else:
            self.directory(real)
        end = real
        if key == 'GITCONFIG_FILE':
            end = real / 'gitconfig'
            end.write_text('[user]\n')
        elif key == 'CLAUDE_CONFIG_DIR':
            self.directory(real / '.claude')
            (real / '.claude.json').write_text('{}')
        elif key == '~/.claude':
            entry = self.home / '.claude'
        elif key == '~/.claude.json':
            entry, end = self.home / '.claude.json', real / 'claude.json'
            end.write_text('{}')
        elif key == 'STATE':
            entry = self.state_dir
        if key in ('CODEX_DIR', 'SECRETS_DIR', 'AGENTS_DIR', 'GITCONFIG_FILE', 'EXTRA_MOUNT', 'SHARED_MOUNT',
                   'HOME_MOUNT', 'HOME_MOUNT_RO', 'CLAUDE_CONFIG_DIR'):
            settings[key] = f'~/link{name}'
        for step in reversed(steps):
            end = self.link(step, end)
        self.link(entry, end)
        return settings, target, real

    def place(self, where, key=None):
        """書ける場所 where を作り、(文に出る名前, 実体, 設定) を返す。key は、そこを通る道のつなぐ場所。"""
        if where == 'self':
            real = self.proj if key == 'WORK' else self.home / 'real'
            return '基点の .claude' if key == '~/.claude' else 'つなぐ先そのもの', self.directory(real), {}
        if where == '.claude':
            base = self.home / 'real' if key == 'CLAUDE_CONFIG_DIR' else self.home
            return '基点の .claude', self.directory(base / '.claude'), {}
        if where == 'WORK':
            return '作業ディレクトリ', self.proj, {}
        name = {'CODEX_DIR': 'cx', 'HOME_MOUNT': 'data', 'EXTRA_MOUNT': 'ex', 'SHARED_MOUNT': 'sh'}[where]
        return where, self.directory(self.home / name), {where: f'~/{name}'}

    def step_text(self, kind, label, step, area, area_real):
        return f'{kind}: {label} へ向かう解決の途中の段（{step}）が {area}（{area_real}）の中にあります'

    def judge_stop(self, needle, mode, result, out):
        # 途中の段の ERROR は、つなぐ場所ごとに 1 行だけ。同じ場所の WARNING は出さない。
        super().judge_stop(needle, mode, result, out)
        head, found, _ = needle.partition(' へ向かう解決の途中の段')
        if found:
            label = head.partition(': ')[2]
            for kind, count in (('ERROR', 1), ('WARNING', 0)):
                lines = [line for line in out.splitlines() if line.startswith(f'{kind}: {label}{found}')]
                self.assertEqual(len(lines), count, out)

    def assert_warns(self, needles, env_extra=None, target=None, cwd=None, **settings):
        def judge(mode, result, out):
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.error_lines(out), [])
            lines = [line for line in out.splitlines() if line.startswith('WARNING:') and '途中の段' in line]
            for needle in needles:
                self.assertEqual(len([line for line in lines if line.startswith(needle)]), 1, f'{needle!r} の行が 1 つでない:\n{out}')
            self.assertEqual(len(lines), len(needles), out)
            if mode == 'launch':
                self.assertEqual(len(self.main_runs()), 1, out)
            else:
                self.assertIn('→ 結果: WARN', out)

        self.each_mode(settings, judge, env_extra, target=target, cwd=cwd)

    # ホストだけが読む場所（つながない場所）へ向かう段の行。表示名 → コンテナから書き換えると起きること。
    HOST_EFFECTS = {
        '元の ~/.claude': 'ホストの Claude Code が読む設定を変えられます',
        '元の ~/.claude.json': 'ホストの Claude Code が読む設定を変えられます',
        'ホストの Codex の設定': 'ホストの Codex が読む設定を変えられます',
        'c3c の起動用の symlink': '次に c3c として走るファイルを変えられます'}

    def host_line(self, kind, label, step, area, area_real):
        end = '起動を中止します。' if kind == 'ERROR' else '途中の symlink をその外に置いてください。'
        return f'{self.step_text(kind, label, step, area, area_real)}。コンテナから書き換えると、{self.HOST_EFFECTS[label]}。{end}'

    def unknown_line(self, label, path):
        return (f'WARNING: {label}（{path}）を解決できず（symlink のループなど）、そこへ向かう途中の段が書ける場所の中にあるかを'
                '調べられません。')

    def assert_host_lines(self, expected, env_extra=None, entry=None, prefix=('bash',), cwd=None, target=None, **settings):
        """ERROR の行の全部と、途中の段・比べられない場所の WARNING の行の全部が、expected とこの順でちょうど同じ。

        expected は行の並びか、モードごとに違えば {モード: 行の並び}。ERROR があれば rc 1 でコンテナ 0、なければ rc 0。
        「…」で終わる行は、始まりだけを比べる。"""
        def judge(mode, result, out):
            wanted = expected[mode] if isinstance(expected, dict) else expected
            lines = [line for line in out.splitlines() if line.startswith('ERROR:')
                     or line.startswith('WARNING:') and ('途中の段' in line or '比べられません' in line)]
            shown = [line[:len(want) - 1] + '…' if want.endswith('…') else line for line, want in zip(lines, wanted)]
            self.assertEqual(shown + lines[len(shown):], wanted, out)
            stops = any(line.startswith('ERROR:') for line in wanted)
            self.assertEqual(result.returncode, 1 if stops else 0, out)
            if stops:
                self.assert_no_containers()
            elif mode == 'launch':
                self.assertEqual(len(self.main_runs()), 1, out)

        self.each_mode({'CODEX_DIR': None, **settings}, judge, env_extra, prefix=prefix, target=target, cwd=cwd, entry=entry)

    def assert_silent(self, env_extra=None, target=None, cwd=None, args=(), **settings):
        def judge(mode, result, out):
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.error_lines(out), [])
            self.assertNotIn('途中の段', out)
            if mode == 'launch':
                self.assertEqual(len(self.main_runs()), 1, out)

        self.each_mode(settings, judge, env_extra, args, target=target, cwd=cwd)

    # --- 書ける場所ごとの扱い -------------------------------------------------

    def test_step_in_writable_place_stops(self):
        for key, (label, places) in STEP_STOPS.items():
            for where in places:
                with self.subTest(key=key, where=where):
                    self.reset()
                    area, area_real, extra = self.place(where, key)
                    step = area_real / 'step'
                    settings, target, _ = self.route(key, step)
                    self.assert_stops(self.step_text('ERROR', label, step, area, area_real), target=target,
                                      **{'CODEX_DIR': None, **extra, **settings})

    def test_step_in_shared_places_warns(self):
        labels = {key: label for key, (label, _) in STEP_STOPS.items()}
        labels.update({'HOME_MOUNT_RO': 'HOME_MOUNT_RO', '~/.claude.json': '基点の .claude.json'})
        for key, label in labels.items():
            with self.subTest(key=key):
                self.reset()
                places = [where for where in ('WORK', 'EXTRA_MOUNT', 'SHARED_MOUNT') if where != key]
                if key == '~/.claude.json':
                    places.append('.claude')
                settings, steps, needles = {'CODEX_DIR': None}, [], []
                for where in places:
                    area, area_real, extra = self.place(where, key)
                    steps.append(area_real / 'step')
                    settings.update(extra)
                    needles.append(self.step_text('WARNING', label, steps[-1], area, area_real))
                own, target, _ = self.route(key, *steps)
                self.assert_warns(needles, target=target, **{**settings, **own})

    def test_steps_outside_writable_places_pass(self):
        def fixture():
            self.reset()
            settings = {}
            target = self.home / 'linkwork'
            # つながないが、ホストの Codex が読む場所。
            for entry in (self.home / '.codex', self.home / 'linkhome'):
                real = self.directory(self.outside / f'real{entry.name}')
                self.link(entry, self.link(self.home / 'other' / f'to{entry.name}', real))
            for name, key in (('codex', 'CODEX_DIR'), ('secrets', 'SECRETS_DIR'), ('agents', 'AGENTS_DIR'),
                              ('git', 'GITCONFIG_FILE'), ('extra', 'EXTRA_MOUNT'), ('shared', 'SHARED_MOUNT'),
                              ('rw', 'HOME_MOUNT'), ('ro', 'HOME_MOUNT_RO'), ('claude', '~/.claude'),
                              ('json', '~/.claude.json'), ('work', 'WORK'), ('state', 'STATE')):
                settings.update(self.route(key, self.home / 'other' / name, name=name)[0])
            return settings, target

        with self.subTest(case='HOME is a directory'):
            settings, target = fixture()
            self.assert_silent(env_extra={'CODEX_HOME': f'{self.home}/linkhome'}, target=target, **settings)
        with self.subTest(case='HOME is a symlink'):
            settings, target = fixture()
            home = self.link(self.outside / 'homelink', self.home)
            self.assert_silent(env_extra={'HOME': str(home), 'CODEX_HOME': '~/linkhome'}, target=target, **settings)

    # --- 段の見つけ方 ---------------------------------------------------------

    def test_dotdot_step_stops(self):
        claude = self.home / '.claude'
        real = self.home / 'real'
        for case, value, step, area, area_real in (
                ('through symlink', '~/link', claude / 'sub', '基点の .claude', claude),
                ('in the value', '~/.claude/../real', claude, '基点の .claude', claude),
                ('end of the value', '~/real/sub/..', real / 'sub', 'つなぐ先そのもの', real)):
            with self.subTest(case=case):
                self.reset()
                self.directory(claude / 'sub')
                self.directory(real / 'sub')
                self.link(self.home / 'link', f'{claude}/sub/../../real')
                self.assert_stops(self.step_text('ERROR', 'EXTRA_MOUNT', step, area, area_real), EXTRA_MOUNT=value)

    def test_config_dir_is_followed_as_c3c_does(self):
        # c3c は CLAUDE_CONFIG_DIR を論理的な cd で解決する（symlink の後の .. は、綴りの上で畳む）。
        for where in ('.claude', 'CODEX_DIR'):
            with self.subTest(where=where):
                self.reset()
                self.link(self.home / 'a', self.directory(self.outside / 'x'))
                self.directory(self.outside / 'link')
                area, area_real, extra = self.place(where, 'CLAUDE_CONFIG_DIR')
                step = area_real / 'step'
                self.route('CLAUDE_CONFIG_DIR', step)
                self.assert_stops(self.step_text('ERROR', '基点の .claude', step, area, area_real),
                                  **{'CODEX_DIR': None, **extra, 'CLAUDE_CONFIG_DIR': f'{self.home}/a/../link'})

    def test_replaced_directory_is_noticed(self):
        other = self.outside / 'other'
        for key, path, where in (('SECRETS_DIR', self.home / '.claude' / 'sec', '.claude'),
                                 ('EXTRA_MOUNT', self.proj / 'data', 'WORK')):
            with self.subTest(key=key):
                self.reset()
                self.directory(other)
                self.directory(path)
                self.assert_silent(**{key: path})
                self.link(path, other)
                area, area_real, _ = self.place(where)
                if where == 'WORK':
                    self.assert_warns([self.step_text('WARNING', key, path, area, area_real)], **{key: path})
                else:
                    self.assert_stops(self.step_text('ERROR', key, path, area, area_real), **{key: path})

    def test_config_dir_step_before_claude_dir_exists(self):
        real = self.directory(self.home / 'real')
        (real / '.claude.json').write_text('{}')
        area, area_real, extra = self.place('EXTRA_MOUNT')
        step = self.link(area_real / 'step', real)
        self.link(self.home / 'link', step)
        self.assert_warns([self.step_text('WARNING', '基点の .claude', step, area, area_real)],
                          CODEX_DIR=None, CLAUDE_CONFIG_DIR='~/link', **extra)

    def test_config_dir_that_only_the_kernel_can_follow(self):
        # .. を綴りの上で畳んだ先が無ければ、cd は綴りのまま入り直す（.. は symlink をたどった先から上がる）。
        base = self.directory(self.outside / 'in' / 'base')
        self.directory(base / '.claude')
        (base / '.claude.json').write_text('{}')
        area, area_real, extra = self.place('EXTRA_MOUNT')
        step = self.link(area_real / 'step', self.directory(self.outside / 'in' / 'sub'))
        self.link(self.home / 'link', step)
        self.assert_warns([self.step_text('WARNING', '基点の .claude', step, area, area_real)],
                          CODEX_DIR=None, CLAUDE_CONFIG_DIR=f'{self.home}/link/../base', **extra)

    def test_config_dir_and_claude_dir_are_resolved_separately(self):
        # それぞれは symlink の上限（40 段）の中で、合わせると超える。
        base = self.directory(self.outside / 'base')
        (base / '.claude.json').write_text('{}')
        end = self.directory(self.outside / 'claude')
        for number in range(19):
            end = self.link(self.outside / f'c{number}', end)
        self.link(base / '.claude', end)
        end = base
        for number in range(21):
            end = self.link(self.outside / f'b{number}', end)
        self.directory(self.home / 'data')
        for settings in ({'CODEX_DIR': None}, {}, {'CODEX_DIR': None, 'HOME_MOUNT': '~/data'}):
            with self.subTest(settings=settings):
                self.assert_passes(CLAUDE_CONFIG_DIR=end, **settings)

    def test_long_config_dir_is_still_compared(self):
        # 基点までと .claude からを分けて解決しても、綴り・途中の段・実体のどれも、比べる相手に残る。
        for where in ('spelling', 'step to base', 'step to .claude', 'end'):
            for key in ('CODEX_DIR', 'HOME_MOUNT'):
                with self.subTest(where=where, key=key):
                    self.reset()
                    mount = self.directory(self.home / 'mount')
                    base = self.directory(self.outside / 'base')
                    (base / '.claude.json').write_text('{}')
                    end = self.directory(mount / 'claude' if where == 'end' else self.outside / 'claude')
                    for number in range(19):
                        end = self.link((mount if where == 'step to .claude' and number == 9 else self.outside) / f'c{number}', end)
                    self.link(base / '.claude', end)
                    end = base
                    for number in range(21):
                        end = self.link((mount if where == 'step to base' and number == 9 else self.outside) / f'b{number}', end)
                    if where == 'spelling':
                        end = self.link(mount / 'cfg', end)

                    def judge(mode, result, out):
                        self.assertEqual(result.returncode, 1, out)
                        self.assert_no_containers()
                        lines = [line for line in self.error_lines(out) if line.startswith(f'ERROR: {key}={mount} ')]
                        self.assertTrue(any('CLAUDE_CONFIG_DIR' in line for line in lines), out)
                        if where == 'spelling':
                            self.assertTrue(any(f'{mount}/cfg/.claude）' in line for line in lines), out)
                        self.assertNotIn('解決できません', out)

                    self.each_mode({'CODEX_DIR': None, key: '~/mount', 'CLAUDE_CONFIG_DIR': end}, judge)

    def test_project_path_that_only_the_kernel_can_follow(self):
        # .. を綴りの上で畳んだ先（~/proj）が無いので、cd は綴りのまま入り直す（.. は symlink をたどった先から上がる）。
        for where in ('.claude', 'EXTRA_MOUNT'):
            for path, cwd in ((f'{self.home}/link/../proj', None), ('link/../proj', self.home)):
                with self.subTest(where=where, path=path):
                    self.reset()
                    self.directory(self.outside / 'proj' / '.c3c')
                    for name in ('codex-version.txt', 'node-version.txt'):
                        shutil.copy(self.conf / name, self.outside / 'proj' / '.c3c')
                    area, area_real, extra = self.place(where)
                    step = self.link(area_real / 'step', self.directory(self.outside / 'sub'))
                    self.link(self.home / 'link', step)
                    (self.outside / 'proj' / '.c3c' / 'env').write_text(
                        ''.join(f'{key}={value}\n' for key, value in extra.items()))
                    if where == '.claude':
                        self.assert_stops(self.step_text('ERROR', '作業ディレクトリ', step, area, area_real), target=path, cwd=cwd)
                    else:
                        self.assert_warns([self.step_text('WARNING', '作業ディレクトリ', step, area, area_real)],
                                          target=path, cwd=cwd)

    def test_project_path_found_by_cdpath(self):
        # CDPATH で見つかる相対パスも、通った道を調べる。通った道が 1 つに決まらなければ、調べずに進まない。
        first, second, here = self.home / 'first', self.home / 'second', self.home / 'here'
        step = self.home / '.claude' / 'step'
        # CDPATH の候補、渡すパス、呼ぶ場所。OLDPWD は first/link/..（候補の ~- が指す）。どれも、cd は first/link（途中の段は step）を通って outside/proj に着く。
        unknown = {
            'one candidate': (f'{first}', 'link/../proj', None),
            'next candidate, another directory': (f'{first}:{second}', 'link/../proj', None),
            'next candidate, same directory': (f'{first}:{self.outside}', 'link/../proj', None),
            'same directory from here': (f'{first}', 'link/../proj', here),
            'candidate with ..': (f'{first}/link/..:{second}', 'proj', None),
            'candidate expanded by cd': (f'~-:{second}', 'proj', None),
        }

        def prepare():
            self.reset()
            for proj in (self.outside / 'proj', second / 'proj'):
                self.directory(proj / '.c3c')
                for name in ('codex-version.txt', 'node-version.txt'):
                    shutil.copy(self.conf / name, proj / '.c3c')
            for path in (second / 'link', self.outside / 'link', here):
                self.directory(path)
            self.link(first / 'link', self.link(step, self.directory(self.outside / 'sub')))
            self.link(first / 'in', self.outside)
            self.link(here / 'link', self.directory(self.outside / 'other'))

        for case, (cdpath, target, cwd) in unknown.items():
            with self.subTest(case=case):
                prepare()
                self.assert_stops(f'ERROR: 作業ディレクトリ（{self.outside}/proj）へ向かう途中の symlink を調べられません（CDPATH を',
                                  env_extra={'CDPATH': cdpath, 'OLDPWD': f'{first}/link/..'}, target=target, cwd=cwd)
        prepare()
        env = {'CDPATH': str(first)}
        with self.subTest(case='found without ..'):
            self.assert_silent(env_extra=env, target='in/proj')
        with self.subTest(case='not found in CDPATH'):
            self.assert_silent(env_extra=env, target='proj', cwd=self.outside)
        with self.subTest(case='CDPATH is not used', target='-'):
            self.assert_silent(env_extra={'CDPATH': f'{second}/..', 'OLDPWD': str(self.outside / 'proj')}, args=('--',), target='-')
        with self.subTest(case='CDPATH is not used', target='-', step=True):
            self.assert_stops(self.step_text('ERROR', '作業ディレクトリ', step, '基点の .claude', self.home / '.claude'),
                              env_extra={'OLDPWD': f'{first}/link/../proj'}, args=('--',), target='-')
        # 起動の前から OLDPWD が空だと、cd - は、bash 5.3 では CDPATH の候補そのもの（無ければ今のディレクトリ）に入り、
        # 5.2 では今のディレクトリに留まる。どちらの版でも同じ場所に着くように、候補の着く先から呼ぶ。
        startup = self.root / 'startup.sh'
        startup.write_text("OLDPWD=''\n")
        with self.subTest(case='empty OLDPWD'):
            self.assert_silent(env_extra={'BASH_ENV': str(startup)}, args=('--',), target='-', cwd=self.outside / 'proj')
        with self.subTest(case='empty OLDPWD, candidate with ..'):
            self.assert_stops(f'ERROR: 作業ディレクトリ（{self.outside}/proj）へ向かう途中の symlink を調べられません（CDPATH を',
                              env_extra={'BASH_ENV': str(startup), 'CDPATH': f'{first}/link/../proj'}, args=('--',), target='-',
                              cwd=self.outside / 'proj')
        self.link(self.home / 'link', step)
        for target in (f'{self.home}/link/../proj', './link/../proj'):
            with self.subTest(case='CDPATH is not used', target=target):
                self.assert_stops(self.step_text('ERROR', '作業ディレクトリ', step, '基点の .claude', self.home / '.claude'),
                                  env_extra=env, target=target, cwd=self.home)

    def test_clean_missing_checks_the_given_path(self):
        # --clean-missing を足しても、渡されたパスのまま調べる（着いた先の絶対パスに替えると、通った道が分からなくなる）。
        self.reset()
        step = self.link(self.home / '.claude' / 'step', self.directory(self.outside / 'sub'))
        self.link(self.home / 'link', step)
        proj = self.outside / 'proj'
        self.directory(proj / '.c3c')
        for name in ('codex-version.txt', 'node-version.txt'):
            shutil.copy(self.conf / name, proj / '.c3c')
        through = f'{self.home}/link/../proj'
        found = self.step_text('ERROR', '作業ディレクトリ', step, '基点の .claude', self.home / '.claude')
        unknown = f'ERROR: 作業ディレクトリ（{proj}）へ向かう途中の symlink を調べられません（CDPATH を'
        cdpath = {'CDPATH': f'{self.home}/../outside'}
        missing = str(self.root / 'missing')
        # 渡すパス、環境、出るべき ERROR の行の数（文ごと）、対象の数、FAIL の数
        for case, args, env, lines, targets, fails in (
                ('step', [through], None, {found: 1}, 1, 1),
                ('CDPATH', ['proj'], cdpath, {unknown: 1}, 1, 1),
                ('same place, two paths', [str(proj), through], None, {found: 1}, 2, 1),
                ('same place, two paths, reversed', [through, str(proj)], None, {found: 1}, 2, 1),
                ('with a missing path', [missing, through], None, {found: 1}, 1, 1),
                ('no step', [str(proj)], None, {}, 1, 0)):
            with self.subTest(case=case):
                result = self.run_c3c('--check', '--clean-missing', *args, env_extra=env)
                out = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1 if fails else 0, out)
                self.assertIn(f'検査対象: {targets} プロジェクト', out)
                self.assertIn(f'FAIL: {fails}\n', out)
                self.assertEqual(len(self.error_lines(out)), sum(lines.values()), out)
                for needle, count in lines.items():
                    self.assertEqual(sum(needle in line for line in self.error_lines(out)), count, out)
        self.assert_no_containers()

    def test_step_passed_twice_is_reported_once(self):
        self.directory(self.proj / 'd')
        self.directory(self.outside / 'data')
        self.link(self.home / 'link', f'{self.proj}/d/../d/../../outside/data')
        self.assert_warns([self.step_text('WARNING', 'EXTRA_MOUNT', step, '作業ディレクトリ', self.proj)
                           for step in (self.proj / 'd', self.proj)], CODEX_DIR=None, EXTRA_MOUNT='~/link')

    def test_symlinked_record_step_is_not_followed(self):
        # 承認の記録のファイルが symlink なら、先へ向かう途中の段がどこにあっても先を見ず、未承認として進む。
        for which in ('mcp', 'claude'):
            for where in ('.claude', 'CODEX_DIR', 'HOME_MOUNT', 'WORK', 'EXTRA_MOUNT', 'SHARED_MOUNT'):
                with self.subTest(which=which, where=where):
                    self.reset()
                    _, area_real, extra = self.place(where)
                    real = self.directory(self.outside / 'records') / 'record'
                    real.write_text('{}')
                    step = self.link(area_real / 'step', real)
                    name = self.project_name()
                    self.link(self.store / name if which == 'mcp' else self.store / 'claude-project' / f'{name}.json', step)

                    def judge(_mode, result, out):
                        self.assertEqual(result.returncode, 0, out)
                        self.assertEqual(self.error_lines(out), [])
                        self.assertNotIn('途中の段', out)
                        self.assertEqual(out.count('が symlink なので使わず、未承認として扱います。'), 1)

                    self.each_mode({'CODEX_DIR': None, **extra}, judge)

    def test_step_lookup_failure_stops(self):
        settings, _, _ = self.route('EXTRA_MOUNT')
        link = self.home / 'link'
        shim = self.bin / 'realpath'
        shim.write_text('#!/bin/sh\nspelled=\nlast=\nfor a in "$@"; do [ "$a" = -ms ] && spelled=1; last=$a; done\n'
                        f'[ "$spelled$last" = 1{shlex.quote(str(link))} ] && exit 1\n'
                        f'exec {shlex.quote(shutil.which("realpath"))} "$@"\n')
        shim.chmod(0o755)
        self.assert_stops(f'ERROR: EXTRA_MOUNT（{link}）へ向かう途中の symlink を調べられません', **settings)

    # --- どの行を出すか -------------------------------------------------------

    def test_check_reports_every_source(self):
        claude = self.home / '.claude'
        settings = {'CODEX_DIR': None}
        needles = []
        for name, key in (('1', 'SECRETS_DIR'), ('2', 'EXTRA_MOUNT')):
            step = claude / f'step{name}'
            settings.update(self.route(key, step, name=name)[0])
            needles.append(self.step_text('ERROR', key, step, '基点の .claude', claude))

        def judge(mode, result, out):
            self.assertEqual(result.returncode, 1, out)
            self.assertEqual(self.compose_calls(), [])
            lines = self.error_lines(out)
            expected = needles if mode == 'check' else needles[:1]
            self.assertEqual(len(lines), len(expected), out)
            for needle, line in zip(expected, lines):
                self.assertTrue(line.startswith(needle), out)
            if mode == 'check':
                self.assertIn('→ 結果: FAIL', out)

        with self.subTest(case='two sources'):
            self.each_mode(settings, judge)

        for key, starts in (('SECRETS_DIR', {'ERROR: CODEX_DIR=': 1, 'ERROR: SECRETS_DIR へ向かう': 1}),
                            ('HOME_MOUNT_RO', {'ERROR: HOME_MOUNT_RO へ向かう': 1})):
            with self.subTest(case='CODEX_DIR', key=key):
                self.reset()
                _, area_real, extra = self.place('CODEX_DIR')
                self.write_env(**extra, **self.route(key, area_real / 'step')[0])
                result = self.run_c3c('--check', str(self.proj))
                out = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, out)
                for start, count in starts.items():
                    self.assertEqual(len([line for line in self.error_lines(out) if line.startswith(start)]), count, out)

    def test_stop_wins_when_places_overlap(self):
        tree = self.directory(self.home / 'tree')
        settings, _, _ = self.route('EXTRA_MOUNT', tree / 'step')
        self.assert_stops(self.step_text('ERROR', 'EXTRA_MOUNT', tree / 'step', 'HOME_MOUNT', tree),
                          CODEX_DIR=None, HOME_MOUNT='~/tree', SHARED_MOUNT='~/tree', **settings)

    def assert_single_error(self, needle, **settings):
        def judge(mode, result, out):
            self.assertEqual(result.returncode, 1, out)
            self.assert_no_containers()
            lines = self.error_lines(out)
            self.assertEqual(len(lines), 1, out)
            self.assertTrue(lines[0].startswith(needle), out)

        self.each_mode(settings, judge)

    def test_first_step_is_reported(self):
        with self.subTest(case='two steps'):
            first = self.home / 'real' / 'first'
            settings, _, real = self.route('HOME_MOUNT', first, self.home / '.claude' / 'second')
            self.assert_single_error(self.step_text('ERROR', 'HOME_MOUNT', first, 'つなぐ先そのもの', real),
                                     CODEX_DIR=None, **settings)
        with self.subTest(case='two settings'):
            self.reset()
            step = self.home / 'real1' / 'step'
            settings, _, real = self.route('HOME_MOUNT', step, name='1')
            settings.update(self.route('HOME_MOUNT_RO', self.home / '.claude' / 'step', name='2')[0])
            self.assert_single_error(self.step_text('ERROR', 'HOME_MOUNT', step, 'つなぐ先そのもの', real),
                                     CODEX_DIR=None, **settings)

    def test_error_hides_warning_of_same_source(self):
        claude = self.home / '.claude'
        settings, _, _ = self.route('EXTRA_MOUNT', self.proj / 'step', claude / 'step')

        def judge(mode, result, out):
            self.assertEqual(result.returncode, 1, out)
            self.assert_no_containers()
            needle = self.step_text('ERROR', 'EXTRA_MOUNT', claude / 'step', '基点の .claude', claude)
            self.assertTrue(any(line.startswith(needle) for line in self.error_lines(out)), out)
            self.assertNotIn('WARNING: EXTRA_MOUNT へ向かう', out)

        self.each_mode({'CODEX_DIR': None, **settings}, judge)

    # --- つながないが、ホストの Claude Code と Codex が読む場所 --------------------

    def file(self, path, text='{}'):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def loop(self, path):
        return self.link(path, path)

    def through(self, entry, step, target):
        """entry → step → target の道を作り、段 step を返す。"""
        self.link(entry, self.link(step, target))
        return step

    def test_step_to_host_config_stops(self):
        home, codex_home = self.home, self.outside / 'ch'
        for entry, target, label, env, settings in (
                (home / '.claude', self.outside / 'dir', '元の ~/.claude', None, {'CLAUDE_CONFIG_DIR': self.cfg}),
                (home / '.claude/settings.json', self.outside / 'f.json', '元の ~/.claude', None, {'CLAUDE_CONFIG_DIR': self.cfg}),
                (home / '.codex', self.outside / 'dir', 'ホストの Codex の設定', None, {}),
                (codex_home / 'config.toml', self.outside / 'f.json', 'ホストの Codex の設定', {'CODEX_HOME': str(codex_home)}, {})):
            with self.subTest(entry=entry.name):
                self.reset()
                self.directory(self.outside / 'dir')
                self.file(self.outside / 'f.json')
                area = (self.cfg if settings else home) / '.claude'
                step = self.through(entry, area / 'step', target)
                self.assert_host_lines([self.host_line('ERROR', label, step, '基点の .claude', area)], env, **settings)

    def test_step_to_host_config_warns(self):
        home, codex_home = self.home, self.outside / 'ch'
        config = {'CLAUDE_CONFIG_DIR': self.cfg}
        for entry, target, label, where, env, settings in (
                (home / '.claude/hooks', 'dir', '元の ~/.claude', 'EXTRA_MOUNT', None, config),
                (home / '.claude.json', 'f.json', '元の ~/.claude.json', '.claude', None, config),
                (home / '.codex/auth.json', 'f.json', 'ホストの Codex の設定', 'WORK', None, {}),
                (codex_home / 'plugins/cache', 'dir', 'ホストの Codex の設定', 'SHARED_MOUNT', {'CODEX_HOME': str(codex_home)}, {})):
            with self.subTest(entry=entry.name):
                self.reset()
                self.directory(self.outside / 'dir')
                self.file(self.outside / 'f.json')
                area, area_real, extra = self.place(where)
                if where == '.claude':
                    area_real = self.cfg / '.claude'
                step = self.through(entry, area_real / 'step', self.outside / target)
                self.assert_host_lines([self.host_line('WARNING', label, step, area, area_real)], env, **settings, **extra)

    def test_dotdot_step_to_host_config(self):
        area = self.home / 'ex'
        self.directory(area / 'sub')
        self.directory(self.home / 'real')
        self.link(self.home / '.codex', f'{area}/sub/../../real')
        self.assert_host_lines([self.host_line('WARNING', 'ホストの Codex の設定', step, 'EXTRA_MOUNT', area)
                                for step in (area / 'sub', area)], EXTRA_MOUNT='~/ex')

    def test_same_end_different_route(self):
        # 着く実体が基点と同じでも、道が違えば段も違う。
        area, area_real, extra = self.place('EXTRA_MOUNT')
        step = self.through(self.home / '.claude', area_real / 'step', self.cfg / '.claude')
        self.assert_host_lines([self.host_line('WARNING', '元の ~/.claude', step, area, area_real)],
                               CLAUDE_CONFIG_DIR=self.cfg, **extra)

    def test_config_dir_same_as_home_warns_once(self):
        # 綴りが HOME と同じ基点へ向かう道は、元の ~/.claude への道と同じなので、2 回知らせない。
        area, area_real, extra = self.place('EXTRA_MOUNT')
        step = self.through(self.home / '.claude', area_real / 'step', self.directory(self.outside / 'dir'))
        for value in (str(self.home), f'{self.home}/', f'{self.home}//', '~', '~/'):
            with self.subTest(value=value):
                self.assert_host_lines([self.step_text('WARNING', '基点の .claude', step, area, area_real) + '…'],
                                       CLAUDE_CONFIG_DIR=value, **extra)

    def test_codex_home_same_as_default_warns_once(self):
        step = self.through(self.home / '.codex', self.proj / 'step', self.directory(self.outside / 'dir'))
        for value in (str(self.home / '.codex'), '~/.codex'):
            with self.subTest(value=value):
                self.assert_host_lines([self.host_line('WARNING', 'ホストの Codex の設定', step, '作業ディレクトリ', self.proj)],
                                       {'CODEX_HOME': value})

    def test_host_place_error_hides_its_warning(self):
        base = self.cfg / '.claude'
        stop = self.link(base / 'step', self.directory(self.outside / 'dir'))
        self.through(self.home / '.codex', self.proj / 'step', stop)
        step = self.through(self.home / '.claude.json', self.proj / 'data', self.file(self.outside / 'f.json'))
        self.assert_host_lines([self.host_line('WARNING', '元の ~/.claude.json', step, '作業ディレクトリ', self.proj),
                                self.host_line('ERROR', 'ホストの Codex の設定', stop, '基点の .claude', base)],
                               CLAUDE_CONFIG_DIR=self.cfg)

    def test_unresolvable_host_place_warns(self):
        codex, codex_home = self.home / '.codex', self.outside / 'ch'
        claude, base = self.home / '.claude', self.cfg / '.claude'
        env = {'CODEX_HOME': str(codex_home)}

        def stop(label, entry, area):
            step = self.through(entry, area / 'step', self.file(self.outside / 'f.json'))
            return self.host_line('ERROR', label, step, '基点の .claude', area)

        with self.subTest(case='loop'):
            self.loop(codex)
            self.assert_host_lines([self.unknown_line('HOME の .codex', codex)])
        with self.subTest(case='loop, and a step to CODEX_HOME'):
            found = stop('ホストの Codex の設定', codex_home / 'auth.json', claude)
            self.assert_host_lines([self.unknown_line('HOME の .codex', codex), found], env)
        with self.subTest(case='relative CODEX_HOME'):
            self.reset()
            self.assert_host_lines(['WARNING: シェル環境の CODEX_HOME（rel）は相対パスなので、ホストの Codex が読む設定へ向かう途中の段を'
                                    '調べられません。絶対パスか ~/ 始まりで指定してください。'], {'CODEX_HOME': 'rel'})
        with self.subTest(case='CODEX_HOME is a loop, and a step to ~/.codex'):
            self.reset()
            self.loop(codex_home)
            found = stop('ホストの Codex の設定', codex / 'auth.json', claude)
            self.assert_host_lines([self.unknown_line('シェル環境の CODEX_HOME', codex_home), found], env)
        with self.subTest(case='two items'):
            self.reset()
            for name in ('auth.json', 'config.toml'):
                self.loop(codex / name)
            self.assert_host_lines([self.unknown_line('HOME の .codex/auth.json', codex / 'auth.json')])
        with self.subTest(case='one item, and a step to another'):
            self.reset()
            self.loop(codex / 'auth.json')
            found = stop('ホストの Codex の設定', codex / 'config.toml', claude)
            self.assert_host_lines([self.unknown_line('HOME の .codex/auth.json', codex / 'auth.json'), found])
        with self.subTest(case='one original item, and a step to another'):
            self.reset()
            self.loop(claude / 'hooks')
            self.directory(self.outside / 'dir')
            step = self.through(claude / 'skills', base / 'step', self.outside / 'dir')
            lines = [self.unknown_line('元の ~/.claude/hooks', claude / 'hooks'),
                     self.host_line('ERROR', '元の ~/.claude', step, '基点の .claude', base)]
            # --check は後の検査へ進み、場所そのものの重なりを比べられないことも知らせる。
            self.assert_host_lines({'launch': lines, 'check': [*lines, f'WARNING: 元の ~/.claude/hooks（{claude}/hooks）を解決できず…']},
                                   CLAUDE_CONFIG_DIR=self.cfg)

    def test_original_step_in_codex_dir_lines(self):
        for name, label, target in (('.claude', '元の ~/.claude', 'dir'), ('.claude/hooks', '元の ~/.claude', 'dir'),
                                    ('.claude.json', '元の ~/.claude.json', 'f.json')):
            with self.subTest(name=name):
                self.reset()
                self.directory(self.outside / 'dir')
                self.file(self.outside / 'f.json')
                area = self.directory(self.home / 'cx')
                step = self.through(self.home / name, area / 'step', self.outside / target)
                first = f'ERROR: CODEX_DIR={area} が 元の ~/{name[:7]}…'
                self.assert_host_lines({'launch': [first], 'check': [first, self.host_line('ERROR', label, step, 'CODEX_DIR', area)]},
                                       CODEX_DIR='~/cx', CLAUDE_CONFIG_DIR=self.cfg)

    def test_same_unresolvable_path_keeps_old_warning(self):
        claude = self.loop(self.home / '.claude')
        self.assert_host_lines([self.unknown_line('元の ~/.claude', claude), self.unknown_line('シェル環境の CODEX_HOME', claude),
                                f'WARNING: 元の ~/.claude（{claude}）を解決できず（symlink のループなど）、書ける場所と重なるかを'
                                '比べられません。'], {'CODEX_HOME': str(claude)}, CLAUDE_CONFIG_DIR=self.cfg)

    def test_unresolvable_original_warns(self):
        for name, extra in (('.claude', {}), ('.claude/hooks', {}), ('.claude/hooks', {'HOME_MOUNT_RO': '~/data'}), ('.claude.json', {})):
            with self.subTest(name=name, extra=extra):
                self.reset()
                self.directory(self.home / 'data')
                path = self.loop(self.home / name)
                self.assert_host_lines([self.unknown_line(f'元の ~/{name}', path),
                                        f'WARNING: 元の ~/{name}（{path}）を解決できず（symlink のループなど）、書ける場所と重なるかを'
                                        '比べられません。'], CLAUDE_CONFIG_DIR=self.cfg, **extra)

    def test_clean_missing_check_sees_host_steps(self):
        area = self.home / '.claude'
        step = self.through(self.home / '.codex', area / 'step', self.directory(self.outside / 'dir'))
        self.write_env(CODEX_DIR=None)
        result = self.run_c3c('--check', '--clean-missing', str(self.proj))
        out = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, out)
        self.assertEqual(self.error_lines(out), [self.host_line('ERROR', 'ホストの Codex の設定', step, '基点の .claude', area)])
        self.assert_no_containers()

    def test_dotfiles_layout_is_silent(self):
        # dotfiles の symlink で置いた ~/.codex。段（~/.codex）は、作業ディレクトリにした dotfiles の外。
        dotfiles = self.home / 'dotfiles'
        self.directory(dotfiles / 'codex')
        self.link(self.home / '.codex', dotfiles / 'codex')
        shutil.copytree(self.conf, dotfiles / '.c3c')
        (dotfiles / '.c3c' / 'env').write_text('')
        self.assert_silent(target=dotfiles)

    def test_home_mount_ro_with_relative_codex_home_stops(self):
        self.directory(self.home / 'data')
        self.assert_stops('ERROR: HOME_MOUNT か HOME_MOUNT_RO を使うときは、シェル環境の CODEX_HOME（rel）を絶対パスか ~/ 始まりで',
                          env_extra={'CODEX_HOME': 'rel'}, CODEX_DIR=None, HOME_MOUNT_RO='~/data')

    def test_codex_home_spellings_are_silent(self):
        real = self.directory(self.outside / 'ch')
        for value in ('', '~', '~/', '/', f'{real}//'):
            with self.subTest(value=value):
                self.assert_host_lines([], {'CODEX_HOME': value})

    def test_codex_home_spellings_with_codex_dir(self):
        for value in ('~', '/'):
            with self.subTest(value=value):
                self.assert_stops('ERROR: CODEX_DIR', env_extra={'CODEX_HOME': value})

    # --- c3c の起動用の symlink ----------------------------------------------

    def test_launcher_step_stops(self):
        for where in ('.claude', 'CODEX_DIR', 'HOME_MOUNT'):
            with self.subTest(where=where):
                self.reset()
                area, area_real, extra = self.place(where)
                entry = self.home / 'bin' / 'c3c'
                step = self.through(entry, area_real / 'step', self.c3c)
                self.assert_host_lines([self.host_line('ERROR', 'c3c の起動用の symlink', step, area, area_real)], entry=entry, **extra)

    def test_launcher_step_warns(self):
        folder = self.home / 'bin'
        path = {'PATH': f'{folder}:{self.env["PATH"]}'}
        for case, options in (('absolute path', {'entry': folder / 'c3c'}), ('./c3c', {'entry': './c3c', 'cwd': folder}),
                              ('PATH', {'entry': 'c3c', 'prefix': (), 'env_extra': path}),
                              ('the directory is a symlink', {'entry': folder / 'c3c'})):
            with self.subTest(case=case):
                self.reset()
                area, area_real, extra = self.place('EXTRA_MOUNT')
                if case == 'the directory is a symlink':
                    self.link(self.outside / 'dir' / 'c3c', self.c3c)
                    step = self.through(folder, area_real / 'step', self.outside / 'dir')
                else:
                    step = self.through(folder / 'c3c', area_real / 'step', self.c3c)
                self.assert_host_lines([self.host_line('WARNING', 'c3c の起動用の symlink', step, area, area_real)], **options, **extra)

    def test_launcher_forms_without_steps_are_silent(self):
        # c3c の checkout を作業ディレクトリにして、その中から呼ぶ。
        shutil.copytree(self.conf, self.runner / '.c3c', dirs_exist_ok=True)
        (self.runner / '.c3c' / 'env').write_text('')
        self.directory(self.runner / 'sub')
        for options in ({'entry': './c3c', 'cwd': self.runner}, {'entry': '../c3c', 'cwd': self.runner / 'sub'},
                        {'entry': 'c3c', 'prefix': (), 'env_extra': {'PATH': f'{self.runner}:{self.env["PATH"]}'}}):
            with self.subTest(entry=options['entry']):
                self.assert_host_lines([], target=self.runner, **options)

    def launcher_route(self, entry, cwd, before=''):
        source = re.search(r'^launcher_route\(\) \{\n.*?^\}\n', self.c3c.read_text(), re.M | re.S)
        self.assertTrue(source, 'c3c に launcher_route() がありません')
        return subprocess.run(['bash', '-c', f'set -euo pipefail\n{source[0]}{before}\nlauncher_route "$1"', 'c3c', entry], cwd=cwd,
                              env={**self.env, 'CDPATH': str(self.root)}, capture_output=True, text=True, timeout=60)

    def test_launcher_route(self):
        cwd = self.directory(self.outside / 't' / 'x')
        newline = self.directory(self.outside / 'name\n')
        link = self.link(self.home / 'cwd', cwd)
        for entry, where, want in (
                ('/a/c3c', cwd, '/a/c3c'), ('c3c', cwd, f'{cwd}/c3c'), ('./c3c', cwd, f'{cwd}/c3c'), ('.//./c3c', cwd, f'{cwd}/c3c'),
                ('../c3c', cwd, f'{cwd.parent}/c3c'), ('..//../c3c', cwd, f'{self.outside}/c3c'),
                ('sub/../c3c', cwd, f'{cwd}/sub/../c3c'), ('../c3c', link, f'{cwd.parent}/c3c'), ('./c3c', newline, f'{newline}/c3c'),
                ('./c3c\n', cwd, f'{cwd}/c3c\n'), ('./c3c', '/', '/c3c')):
            with self.subTest(entry=entry, cwd=where):
                result = self.launcher_route(entry, where)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, f'{want}\n.', ''))
        gone = self.directory(self.outside / 'gone')
        result = self.launcher_route('./c3c', gone, before='rmdir "$PWD"')
        self.assertEqual((result.returncode, result.stdout), (1, ''), result.stderr)

    def test_unknown_launcher_route_warns(self):
        text = self.c3c.read_text()
        head = 'launcher_route() {\n'
        self.assertEqual(text.count(head), 1, 'c3c に launcher_route() がありません')
        self.c3c.write_text(text.replace(head, head + '  return 1\n'))
        self.assert_host_lines([self.unknown_line('c3c の起動用の symlink', self.c3c)])

    # --- 起動の前から在る同じ名前の変数 ------------------------------------------

    def test_unusable_internal_name_does_not_pass(self):
        # 検査の中の変数を使えなければ、比べずに進まない。
        startup = self.root / 'startup.sh'
        self.directory(self.home / 'data' / 'sec')

        def judge(mode, result, out):
            self.assertEqual(result.returncode, 1, out)
            self.assert_no_containers()

        for name in ('warn', 'label', 'path', 'item', 'mid', 'own', 'source', 'what', 'base', 'rc', 'check_paths', 'a', 'b', 'outer', 'inner'):
            startup.write_text(f'readonly {name}=/x\n')
            for settings in ({'CODEX_DIR': None, 'EXTRA_MOUNT': '~/.claude/../data'},
                             {'CODEX_DIR': '~/data', 'SECRETS_DIR': '~/data/sec'},
                             {'CODEX_DIR': None, 'HOME_MOUNT': '~/data', 'SECRETS_DIR': '~/data/sec'}):
                with self.subTest(name=name, settings=settings):
                    self.each_mode(settings, judge, env_extra={'BASH_ENV': str(startup)})
        # 段を 1 つずつたどる数え方が使えなければ、段が無くても進まない。
        startup.write_text('readonly hops=1\n')
        with self.subTest(name='hops'):
            self.each_mode({'CODEX_DIR': None}, judge, env_extra={'BASH_ENV': str(startup)})
        # つながないが、ホストの Codex が読む場所への段。
        self.through(self.home / '.codex', self.home / '.claude' / 'step', self.directory(self.outside / 'dir'))
        for name in ('warn', 'label', 'path', 'item', 'mid', 'own', 'source', 'what', 'base', 'rc', 'check_paths'):
            startup.write_text(f'readonly {name}=/x\n')
            with self.subTest(name=name, case='step to ~/.codex'):
                self.each_mode({'CODEX_DIR': None}, judge, env_extra={'BASH_ENV': str(startup)})
        (self.home / '.codex').unlink()
        # 比べ方の関数は変数を使わないので、段が無ければ何も出ない（警告だけの相手でも、比べられたことにならない）。
        real = self.outside / 'real.json'
        real.write_text('{}')
        (self.home / '.claude.json').unlink()
        self.link(self.home / '.claude.json', self.link(self.outside / 'step', real))
        for name in ('a', 'b', 'outer', 'inner'):
            startup.write_text(f'readonly {name}=/x\n')
            with self.subTest(name=name, case='no step in the area'):
                self.assert_silent(env_extra={'BASH_ENV': str(startup)}, CODEX_DIR=None)

    def test_empty_readonly_what_does_not_stop(self):
        # what は .claude.json の型の検査も使う名前で、空の読み取り専用なら、そこは診断を出すだけで通る。段の検査も、
        # 比べられるので止めない（警告した印にも使わない）。止める段があれば止まる。
        startup = self.root / 'startup.sh'
        startup.write_text("readonly what=''\n")
        env = {'BASH_ENV': str(startup)}
        self.assert_silent(env_extra=env, CODEX_DIR=None)
        codex = self.directory(self.home / '.codex')
        for name in ('auth.json', 'config.toml'):
            self.link(codex / name, codex / name)
        self.assert_host_lines([self.unknown_line('HOME の .codex/auth.json', codex / 'auth.json')], env_extra=env)
        shutil.rmtree(codex)
        base = self.home / '.claude'
        self.through(self.home / '.codex', base / 'step', self.directory(self.outside / 'dir'))
        self.assert_host_lines([self.host_line('ERROR', 'ホストの Codex の設定', base / 'step', '基点の .claude', base)], env_extra=env)

    def test_name_reference_keeps_export(self):
        startup = self.root / 'startup.sh'

        def judge(mode, result, out):
            self.assertEqual(result.returncode, 0, out)
            self.assertEqual(self.error_lines(out), [])
            if mode == 'launch':
                (run,) = self.main_runs()
                self.assertEqual(run['env']['C3C_TEST_PARENT_EXPORT'], 'kept')

        for name in ('EXTRA_MOUNT_SPELLED', 'WORKING_DIR_ROUTE', 'LAUNCHER_ROUTE', 'given_paths', 'rw_areas', 'rw_warn_areas'):
            startup.write_text(f'export C3C_TEST_PARENT_EXPORT=kept\ndeclare -n {name}=C3C_TEST_PARENT_EXPORT\n')
            with self.subTest(name=name):
                self.each_mode({}, judge, env_extra={'BASH_ENV': str(startup)})

    def test_name_reference_keeps_setting(self):
        # 参照先の設定が消えると、指定と違う場所（既定の ~/.claude）で起動してしまう。
        startup = self.root / 'startup.sh'
        startup.write_text(f'export CLAUDE_CONFIG_DIR={self.root}/none\ndeclare -n EXTRA_MOUNT_SPELLED=CLAUDE_CONFIG_DIR\n')
        self.assert_stops(f'ERROR: CLAUDE_CONFIG_DIR={self.root}/none が見つかりません', env_extra={'BASH_ENV': str(startup)})


class LegacyStateLaunchTests(LaunchCase):
    """改名 第 2 段: 旧 state は読まない・移さない・消さない。検出して案内するだけ。"""

    def make_legacy_state(self):
        legacy = self.home / '.local/state/claude-container'
        (legacy / 'mcp-approvals').mkdir(parents=True, mode=0o700)
        (legacy / 'projects').write_text(str(self.proj) + '\n')
        return legacy

    def test_normal_launch_warns_and_leaves_legacy_untouched(self):
        legacy = self.make_legacy_state()
        before = self.snapshot(legacy)
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertIn('WARNING: 旧 state', result.stderr)
        self.assertEqual(self.snapshot(legacy), before)
        self.assertIn(str(self.proj), (self.state_dir / 'projects').read_text())

    def test_launch_hint_can_be_followed_after_the_launch(self):
        # 起動が新 state を作った後でも、案内の mv -T を順に打てば旧が新の名前へ移る（入れ子にならない）。
        legacy = self.make_legacy_state()
        result = self.run_c3c(str(self.proj))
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
        result = self.run_c3c(str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('io.c3c.image-layout', result.stderr)
        self.assertIn('-b', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_gate_runs_before_the_host_mcp_prompt(self):
        # ホストの .mcp.json 承認の対話より前に止める（承認に答えさせてから -b を案内しない）。
        self.use_old_image()
        (self.proj / '.mcp.json').write_text('{"mcpServers": {"s": {"command": "x"}}}\n')
        result = self.run_c3c(str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('io.c3c.image-layout', result.stderr)
        self.assertNotIn('[y/N]', result.stdout + result.stderr)

    def test_rebuild_passes_the_gate(self):
        self.use_old_image()
        result = self.run_c3c('-b', str(self.proj))
        self.assert_single_run(result)
        self.assertEqual(len(self.compose_calls('build')), 1)

    def test_absent_image_is_not_checked(self):
        # 未ビルドなら run_explicit_build() が label 付きで作る（#248）。ゲートは既存イメージだけを見る。
        self.state['image_exists'] = False
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)

    def test_layout_2_image_is_rejected_with_rebuild_hint(self):
        # #241: 記録の置き場を分ける前（label 2）のイメージは古い Claude Code で名前が黙って無視されるので止める
        self.state['image_exists'] = True
        self.state['layout'] = '2'
        result = self.run_c3c(str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('今の c3c のコンテナ内の配置に対応していません', result.stderr)
        self.assertIn('必要な値 3', result.stderr)
        self.assertIn('-b で再ビルド', result.stderr)
        self.assertEqual(self.compose_calls(), [])
        check = self.run_c3c('--check', str(self.proj))
        self.assertNotEqual(check.returncode, 0)
        self.assertIn('結果: FAIL', check.stdout)
        self.assertIn('-b で再ビルド', check.stdout + check.stderr)
        rebuilt = self.run_c3c('-b', str(self.proj))
        self.assert_single_run(rebuilt)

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
    既存イメージで compose を 1 回も呼ばずに止まる。-b・未ビルドは止めない。"""

    def use_image_without_managed_settings(self):
        self.state['image_exists'] = True
        self.state['managed'] = ''

    def image_exists_calls(self):
        return [c for c in self.calls if c['args'][:2] == ['image', 'exists']]

    def test_managed_settings_label_missing_stops_before_compose(self):
        self.use_image_without_managed_settings()
        result = self.run_c3c(str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('io.c3c.claude-managed-settings', result.stderr)
        self.assertIn('-b で再ビルドしてください（#243）', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_managed_settings_label_present_proceeds(self):
        self.state['managed'] = '1'
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)

    def test_managed_settings_build_flag_skips(self):
        self.use_image_without_managed_settings()
        result = self.run_c3c('-b', str(self.proj))
        self.assertNotIn('io.c3c.claude-managed-settings', result.stderr)
        self.assert_single_run(result)
        self.assertEqual(len(self.compose_calls('build')), 1)

    def test_managed_settings_image_absent_skips(self):
        self.state['image_exists'] = False
        self.state['managed'] = ''
        result = self.run_c3c(str(self.proj))
        self.assertNotIn('io.c3c.claude-managed-settings', result.stderr)
        self.assert_single_run(result)

    def test_managed_settings_inspect_failure_stops(self):
        self.state['managed_inspect_rc'] = 125
        result = self.run_c3c(str(self.proj))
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

    def test_managed_settings_no_extra_image_exists(self):
        # 判定は guard_image_layout() が取った podman image exists の rc を使い、呼び直さない（LY-7）。
        # 回数は変更前の c3c（8cd1b5e）で数えた値。
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertEqual(len(self.image_exists_calls()), IMAGE_EXISTS_CALLS_CLAUDE_LAUNCH)



class ClaudeBypassTests(LaunchCase):
    """#278: c3c --bypass だけが Claude を bypass mode で起動する。次の起動に持ち越さず、旧イメージ
    （label io.c3c.claude-permission-mode-support が 1 でない）では起動前に止める。"""

    def assert_rc2(self, result, message):
        out = result.stdout + result.stderr
        self.assertEqual(result.returncode, 2, out)
        self.assertIn(message, result.stderr)
        self.assertNotIn('不明なオプション', out)

    def image_exists_calls(self):
        return [c for c in self.calls if c['args'][:2] == ['image', 'exists']]

    def test_bypass_reaches_main_run(self):
        result = self.run_c3c('--bypass', str(self.proj))
        self.assert_single_run(result)
        self.assertEqual(self.main_runs()[0]['env']['CC_CLAUDE_PERMISSION_MODE'], 'bypass')
        self.assertIn('INFO: Claude を bypass mode', result.stderr)
        (self.root / 'calls').unlink()
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertEqual(self.main_runs()[0]['env']['CC_CLAUDE_PERMISSION_MODE'], 'auto')
        self.assertNotIn('INFO: Claude を bypass mode', result.stderr)

    def test_bypass_option_errors(self):
        self.assert_rc2(self.run_c3c('--bypass', '--bypass', str(self.proj)), '--bypass は 1 回だけ指定してください。')
        for args in (['--bypass', '--clean', str(self.proj)], ['--bypass', '--clean'],
                     ['--check', '--clean-missing', '--bypass']):
            with self.subTest(args=args):
                self.assert_rc2(self.run_c3c(*args), '--bypass は --clean / --clean-missing と併用できません。')
                self.assertEqual(self.calls, [])

    def test_bypass_refuses_image_without_label(self):
        for label, state in (('empty', {'permission_mode_support': ''}), ('other', {'permission_mode_support': '2'}),
                             ('inspect fails', {'permission_mode_inspect_rc': 125})):
            with self.subTest(case=label):
                self.state.pop('permission_mode_support', None)
                self.state.pop('permission_mode_inspect_rc', None)
                self.state.update(state)
                if (self.root / 'calls').exists():
                    (self.root / 'calls').unlink()
                result = self.run_c3c('--bypass', str(self.proj))
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.main_runs(), [])
                if label == 'inspect fails':
                    self.assertIn('--bypass への対応を確認できません', result.stderr)
                else:
                    self.assertIn('io.c3c.claude-permission-mode-support', result.stderr)
                    self.assertIn('-b で再ビルドしてください（#278）', result.stderr)
                result = self.run_c3c(str(self.proj))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.state.pop('permission_mode_inspect_rc', None)
        # -b は既存イメージ（label なし）の事前検査を飛ばし、作り直したイメージ（label あり）を固定して起動する。
        # 作り直したイメージにも label が無ければ、固定の検査（Task 6）で止まる。
        self.state['permission_mode_support'] = ''
        self.state['build_permission_mode_support'] = '1'
        result = self.run_c3c('-b', '--bypass', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.state['permission_mode_support'] = ''
        self.state['build_permission_mode_support'] = ''
        result = self.run_c3c('-b', '--bypass', str(self.proj))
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

    def test_label_with_trailing_newline_is_refused(self):
        # label の末尾の改行を落として比べると、--check --bypass が [OK] を出し、同じイメージの --bypass は
        # pin_run_image() で止まる（#343 の 3）。--check と、その label を見る起動の両方で止める。
        cases = (('permission_mode_support', '1\n', 'io.c3c.claude-permission-mode-support', ['--bypass']),
                 ('layout', '3\n', 'io.c3c.image-layout', []),
                 ('managed', '1\n', 'io.c3c.claude-managed-settings', []))
        for key, value, name, launch_args in cases:
            with self.subTest(label=name):
                for other in ('permission_mode_support', 'layout', 'managed'):
                    self.state.pop(other, None)
                self.state[key] = value
                result = self.run_c3c('--check', '--bypass', str(self.proj))
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn('結果: FAIL', result.stdout)
                self.assertIn(f'label {name}=', result.stdout)
                self.assertNotIn(f': {name}=', result.stdout)  # [OK] の行を出さない
                result = self.run_c3c(*launch_args, str(self.proj))
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(f'label {name}=', result.stderr)
                self.assertEqual(self.compose_calls(), [])

    def test_failed_layout_inspect_output_is_not_taken_for_sentinel(self):
        # 配置の inspect が途中まで出力して失敗したとき、その出力の「改行と x」を番兵と取り違えて 3 と読まない。
        self.state['layout_failing_output'] = '3\nx\n'
        result = self.run_c3c('--check', str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('label io.c3c.image-layout=', result.stdout)
        self.assertNotIn(': io.c3c.image-layout=', result.stdout)
        result = self.run_c3c(str(self.proj))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('label io.c3c.image-layout=', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_bypass_launch_does_not_add_image_exists_calls(self):
        result = self.run_c3c('--bypass', str(self.proj))
        self.assert_single_run(result)
        self.assertEqual(len(self.image_exists_calls()), IMAGE_EXISTS_CALLS_CLAUDE_LAUNCH)

    def test_bypass_pins_main_run_to_checked_image_id(self):
        self.state['image_id'] = 'cd' * 32
        result = self.run_c3c('--bypass', str(self.proj))
        self.assert_single_run(result)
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
                result = self.run_c3c('--bypass', str(self.proj))
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.main_runs(), [])

    def test_bypass_id_check_ignores_inherited_nocasematch(self):
        # 親から nocasematch（BASHOPTS）を受け継いでも、ID の検査は大文字の ID を断る（#299）。
        self.state.update({'image_id': 'AB' * 32})
        result = self.run_c3c('--bypass', str(self.proj), env_extra={'BASHOPTS': 'nocasematch'})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('ID と label を読めません', result.stderr)
        self.assertEqual(self.main_runs(), [])

    def test_rebuild_bypass_pins_after_build(self):
        for label, args, state in (('-b', ('-b', '--bypass'), {}),
                                   ('unbuilt', ('--bypass',), {'image_exists': False})):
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
        self.assertIn('--permission-mode bypassPermissions', result.stdout)
        self.assertIn('既定は auto mode', result.stdout)


class RunImagePinTests(LaunchCase):
    """#281: すべての本起動（--bypass の有無によらず）を、ビルドの後に読んだイメージの ID に固定する。
    --bypass でない起動で ID を読めなければ、止めずに名前で起動する（--bypass の固定の失敗は ClaudeBypassTests）。"""

    def test_every_main_run_pins_image_id(self):
        for gate in (False, True):
            with self.subTest(gate=gate):
                if gate:
                    self.use_claude_gate()
                self.state['image_id'] = '9c' * 32
                result = self.run_c3c(str(self.proj))
                run = self.assert_single_run(result)
                self.assertEqual(len(self.pin_args(run)), 1, run['args'])
                self.assertEqual(run['env']['C3C_IMAGE_REF'], '9c' * 32)
                inspects = self.pin_inspects()
                self.assertEqual(len(inspects), 1, inspects)
                fmt_args = inspects[0][1]['args']
                self.assertEqual(fmt_args[fmt_args.index('--format') + 1], '{{.Id}}')
                self.assertIn('INFO: 起動するイメージを ID ' + '9c' * 32 + ' に固定します。', result.stderr)
                # Claude の検査用コンテナは固定の後に走り、同じ ID で起動する（#281）。
                self.assertEqual(len(self.preflight_calls()), 1 if gate else 0)
                for pre in self.preflight_calls():
                    self.assertEqual(len(self.pin_args(pre)), 1, pre['args'])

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
                result = self.run_c3c(str(self.proj))
                run = self.assert_single_run(result)
                self.assertEqual(self.pin_args(run), [], run['args'])
                self.assertEqual(run['env']['C3C_IMAGE_REF'], '')
                self.assertIn('起動するイメージを ID に固定せず、名前で起動します', result.stderr)
        with self.subTest(case='no override file'):
            # compose.image-pin.yml が無いときは、固定の前に境界アセットのハッシュの段で止まり、名前でも起動しない
            # （pin_run_image() の「無ければ名前で起動」の道には届かない）。
            for key in ('image_id', 'pin_output', 'pin_inspect_rc'):
                self.state.pop(key, None)
            (self.runner / 'compose.image-pin.yml').unlink()
            result = self.run_c3c(str(self.proj))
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
        result = self.run_c3c(str(self.proj),
                              env_extra={'C3C_IMAGE_REF': 'evil', 'RUN_IMAGE_PIN_ARGS': '-f /evil.yml'})
        run = self.assert_single_run(result)
        self.assertEqual(len(self.pin_args(run)), 1, run['args'])
        self.assertNotIn('/evil.yml', run['args'])
        self.assertEqual(run['env']['C3C_IMAGE_REF'], '12' * 32)
        self.state['image_id'] = '34' * 32
        result = self.run_c3c('--bypass', str(self.proj), env_extra={'C3C_IMAGE_REF': 'evil'})
        self.assert_single_run(result)
        self.assertEqual(self.main_runs()[0]['env']['C3C_IMAGE_REF'], '34' * 32)



# #281: compose*.yml の rw の bind の source に使う変数（c3c の RW_MOUNT_SOURCE_KEYS と一致させる）。
RW_MOUNT_SOURCE_KEYS = {'CLAUDE_CONFIG_DIR', 'CONTEXT', 'EXTRA_MOUNT', 'SHARED_MOUNT', 'CODEX_DIR', 'C3C_HOME_MOUNT_SOURCE'}


# compose_binds() が読める行。キーを持つリストの項目は - type: bind だけで、ほかの項目は値だけ（コロンの後に空白か行末が来ない）。引用符を付けたキー・流れの書式・アンカー・タグなどの、マウントが増えても気づけない書き方は読まない。
COMPOSE_KEY_LINE = re.compile(r'''([A-Za-z_][\w.-]*):(?: +(?:"[^"\\]*"|'[^']*'|[^\s"'\[\]{}&*!|>%@`#-][^"']*|-[^\s"']+))?''')
COMPOSE_ITEM_LINE = re.compile(r'''- (?!.*:(?:\s|$))[^\s"'\[\]{}&*!|>%@`#?:,-].*''')
# ほかのファイルのサービスを取り込むか、volumes 以外でホストの場所をつなぐキー。使うなら、読み方を足す。
COMPOSE_UNREAD_KEYS = {'extends', 'include', 'volumes_from', 'configs', 'secrets', 'devices'}


def compose_lines(text):
    """compose の行のリスト（コメントと行末の空白を落とす）。行の区切りや空白の扱いが YAML と Python で違う文字（改行と
    半角の空白以外の、空白・区切り・制御・書式の文字）は、コメントの中でも ValueError。"""
    for char in text:
        if char not in '\n ' and unicodedata.category(char)[0] in 'CZ':
            raise ValueError(f'compose に読めない文字があります: {char!r}')
    return [re.sub(r'(^| )#.*$', '', line).rstrip(' ') for line in text.split('\n')]


def compose_long_bind(lines):
    """長い書式の bind 1 つを (source の式, 宛先の式, 読み取り専用か) にする。lines は - type: bind の次の行からで、項目の
    直下のキーが行頭に来るように、インデントを落としてある。決めたキーが決めた位置に 1 回ずつでなければ ValueError。"""
    fields = {}
    for line in lines:
        match = re.fullmatch(r'(source|target): +(\S.*)|(read_only): +(true|false)|(bind):|  (create_host_path): +(?:true|false)', line)
        if not match:
            raise ValueError(f'bind の書き方を読めません: {line}')
        key, value = [part for part in (*match.groups(), '') if part is not None][:2]
        if key in fields or (key == 'create_host_path' and list(fields)[-1:] != ['bind']):
            raise ValueError(f'bind の書き方を読めません: {line}')
        fields[key] = value
    if not {'source', 'target'} <= set(fields):
        raise ValueError('bind に source か target がありません')
    return fields['source'], fields['target'], fields.get('read_only') == 'true'


def compose_binds(text):
    """compose の volumes の中の bind を、(source の式, 宛先の式, 読み取り専用か) のリストにして、書いてある順に返す。

    読むのは、短い書式（読み取り専用は :ro）と、type: bind の長い書式（読み取り専用は read_only: true）。コメント（行頭か
    空白の後の #）は落として読み、volumes: と同じインデントのリストも volumes の中として読む。YAML の全部は読めないので、
    読める文字（compose_lines()）と行の形（COMPOSE_KEY_LINE・COMPOSE_ITEM_LINE・- type: bind）を決め、
    どの行でも、それ以外は ValueError にする。位置も決める: volumes: は services: の下のサービスの直下、項目は同じ深さ、
    長い書式の source・target・read_only・bind は項目の直下、create_host_path は bind: の直下（compose_long_bind()）だけ。
    同じキーの繰り返しも ValueError。"""
    found = []
    lines = compose_lines(text)
    top = set()
    parents = []  # 今の行を囲むキーの (インデント, 名前, その直下に出たキー)
    for line in filter(None, lines):
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(' '))
        key = COMPOSE_KEY_LINE.fullmatch(stripped)
        if not key and stripped != '- type: bind' and not COMPOSE_ITEM_LINE.fullmatch(stripped):
            raise ValueError(f'compose の書き方を読めません: {stripped}')
        if key and (key.group(1) in COMPOSE_UNREAD_KEYS or (key.group(1) == 'volumes' and stripped != 'volumes:')):
            raise ValueError(f'compose の書き方を読めません: {stripped}')
        while parents and parents[-1][0] >= indent:
            parents.pop()
        if stripped == 'volumes:' and not (len(parents) == 2 and parents[0][:2] == (0, 'services') and parents[1][1] != '- type'):
            raise ValueError('volumes: がサービスの直下にありません')
        if key:
            # 同じキーを 2 回書くと、後の分だけが効く。
            siblings = parents[-1][2] if parents else top
            if key.group(1) in siblings:
                raise ValueError(f'同じキーが 2 回あります: {stripped}')
            siblings.add(key.group(1))
            parents.append((indent, key.group(1), set()))
        elif stripped == '- type: bind':
            parents.append((indent, '- type', {'type'}))
    volumes_indent = item_indent = None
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
            volumes_indent, item_indent = indent, None
            i += 1
            continue
        if volumes_indent is None:
            i += 1
            continue
        item_indent = indent if item_indent is None else item_indent
        if indent != item_indent:
            raise ValueError(f'volumes の項目の深さが違います: {stripped}')
        if stripped.startswith('- type:'):
            j = i + 1
            while j < len(lines):
                inner = lines[j]
                inner_indent = len(inner) - len(inner.lstrip(' '))
                if inner.strip() and (inner_indent <= indent or inner.strip().startswith('- ')):
                    break
                j += 1
            fields = [inner for inner in lines[i + 1:j] if inner]
            if not all(inner.startswith(' ' * (indent + 2)) for inner in fields):
                raise ValueError(f'bind の設定の深さが違います: {fields}')
            found.append(compose_long_bind([inner[indent + 2:] for inner in fields]))
            i = j
            continue
        # 引用・空白を含む書き方などは読めないので、黙って落とさずに止める（突き合わせが赤にならなくなるため）。
        part = r'\$\{[^}]*\}|[^:\s"\'$]'
        match = re.fullmatch(r'- ((?:' + part + r')+):((?:' + part + r'|:)+)', stripped)
        if not match:
            raise ValueError(f'volumes の書き方を読めません: {stripped}')
        target = match.group(2)
        found.append((match.group(1), target.removesuffix(':ro'), target.endswith(':ro')))
        i += 1
    return found


def compose_rw_bind_sources(text):
    """compose_binds() のうち、読み取り専用でない bind の source から、${ の直後の変数名（無ければ source そのもの）を集める。"""
    found = set()
    for source, _, read_only in compose_binds(text):
        if not read_only:
            match = re.match(r'\$\{(\w+)', source)
            found.add(match.group(1) if match else source)
    return found


# 親から受け継いでも c3c が切らない設定（#299。docs/development-invariants.md の「受け継いだ bash の設定を切る」の項）。
KEPT_SET = {'allexport', 'errexit', 'nounset', 'pipefail', 'xtrace', 'verbose', 'posix', 'ignoreeof', 'noexec', 'onecmd'}
KEPT_SHOPT = {'compat31', 'compat32', 'compat40', 'compat41', 'compat42', 'compat43', 'compat44',
              'login_shell', 'restricted_shell'}


def bash_option_defaults():
    """試験を走らせる bash の既定を読み、(set の既定で切れている項目, set の全項目, shopt の既定で切れている項目,
    shopt の全項目) を返す。"""
    out = subprocess.run(['env', '-i', 'PATH=' + os.environ['PATH'], 'bash', '--norc', '--noprofile', '-c',
                          'set +o; shopt -p'], capture_output=True, text=True, check=True).stdout
    set_off, set_all, shopt_off, shopt_all = set(), set(), set(), set()
    for line in out.splitlines():
        command, flag, name = line.split()
        if command == 'set':
            set_all.add(name)
            if flag == '+o':
                set_off.add(name)
        else:
            shopt_all.add(name)
            if flag == '-u':
                shopt_off.add(name)
    return set_off, set_all, shopt_off, shopt_all


def expected_reset_lists():
    """c3c が冒頭で切るべき set と shopt の項目（ABC 順）。c3c の本文からは作らない（直す前の c3c でも同じ入力にする）。"""
    set_off, _, shopt_off, _ = bash_option_defaults()
    return sorted(set_off - KEPT_SET), sorted(shopt_off - KEPT_SHOPT)


def c3c_reset_lists():
    """c3c の本文の、行頭が set +o の文と shopt -u の文（2>/dev/null より前）に並ぶ項目。"""
    set_list, shopt_list = [], []
    for line in (REPO / 'c3c').read_text().splitlines():
        if line.startswith('set +o '):
            set_list += [word for word in line.split()[1:] if word != '+o']
        elif line.startswith('shopt -u '):
            shopt_list += line.split('2>/dev/null', 1)[0].split()[2:]
    return set_list, shopt_list


class InheritedShellOptionListTests(unittest.TestCase):
    def test_reset_lists_match_default_off_options(self):
        # c3c が冒頭で切る一覧が、試験を走らせる bash の既定で切れている項目から「切らない設定」を除いたものと
        # ちょうど一致する（#299）。bash を上げて項目が増えたら落ちるので、切るか KEPT_* に入れるかを決め直す。
        # shopt は、この bash が知らない名前（CI の bash 5.2 での 5.3 の項目）だけ一覧に余ってよい。
        set_off, _, shopt_off, shopt_all = bash_option_defaults()
        set_list, shopt_list = c3c_reset_lists()
        self.assertEqual(set(set_list), set_off - KEPT_SET)
        self.assertEqual(set(shopt_list) & shopt_all, shopt_off - KEPT_SHOPT)
        self.assertEqual(len(set_list), len(set(set_list)), set_list)
        self.assertEqual(len(shopt_list), len(set(shopt_list)), shopt_list)


class MainRunNameTests(LaunchCase):
    def main_name(self, result):
        args = self.assert_single_run(result)['args']
        self.assertEqual(args.count('--name'), 1)
        i = args.index('--name')
        self.assertLess(args.index('run'), args.index('--rm'))
        self.assertLess(args.index('--rm'), i)
        self.assertLess(i + 1, args.index('claude-auth-workspace'))
        pattern = re.escape(self.project_name()) + r'_claude-auth-workspace_[0-9a-f]{16}'
        self.assertIsNotNone(re.fullmatch(pattern, args[i + 1]), args[i + 1])
        return args[i + 1]

    def test_main_run_gets_unique_name(self):
        first = self.main_name(self.run_c3c(self.proj))
        self.assertNotEqual(first, self.main_name(self.run_c3c(self.proj)))

    def test_preflight_gets_no_name(self):
        self.use_claude_gate()
        self.assert_single_run(self.run_c3c(self.proj))
        (preflight,) = self.preflight_calls()
        self.assertNotIn('--name', preflight['args'])

    def test_name_generation_failure_stops_before_run(self):
        self.fake_od('exit 1')
        result = self.run_c3c(self.proj)
        self.assertEqual(result.returncode, 1)
        self.assertIn('ERROR: 本起動のコンテナ名を作れません', result.stderr)
        self.assertEqual(self.main_runs(), [])

    def test_env_cannot_set_name(self):
        with (self.conf / 'env').open('a') as out:
            out.write('MAIN_RUN_CONTAINER_NAME=evil\n')
        self.main_name(self.run_c3c(self.proj, env_extra={'MAIN_RUN_CONTAINER_NAME': 'evil'}))
        for call in self.calls:
            self.assertIsNone(call['env']['MAIN_RUN_CONTAINER_NAME'])

    def test_inherited_allexport_does_not_export_name(self):
        # 親から SHELLOPTS=allexport を受け継いでも、c3c は冒頭で allexport を切り、SHELLOPTS の export も外す（#291）。
        # 本起動の run と、名前の確かめ・終了時の後始末（ps・stop）のどれにも、名前・関数の local・SHELLOPTS が渡らないことを確かめる。
        # 親（self.env）は name を export していない。親が同じ名前を export する起動は
        # test_parent_exports_of_internal_names_do_not_reach_children（#292）。
        self.state = {'image_exists': True, 'left_by_run': True, 'image_id': '9c' * 32}
        self.main_name(self.run_c3c(self.proj, env_extra={'SHELLOPTS': 'allexport'}))
        self.assertTrue(any(c['args'][0] == 'stop' for c in self.calls), [c['args'] for c in self.calls])
        # 明示した export（#278・#281 の固定）は allexport を切っても渡る。漏れの確認より先に見て、与え方の誤りと分ける。
        self.assertEqual(self.main_runs()[0]['env']['C3C_IMAGE_REF'], '9c' * 32)
        leaks = [(key, call['args'][:2]) for call in self.calls
                 for key in ('MAIN_RUN_CONTAINER_NAME', 'name', 'SHELLOPTS') if call['env'][key] is not None]
        self.assertEqual(leaks, [])

    def exported_names(self, env_extra):
        # 本起動と後始末まで走らせ、偽の podman の呼び出しごとに、子に渡った環境の名前の一覧を返す。
        self.state = {'image_exists': True, 'left_by_run': True}
        self.main_name(self.run_c3c(self.proj, env_extra=env_extra))
        return [(call['args'][:2], call['env_keys']) for call in self.calls]

    def test_inherited_shell_options_add_no_exports(self):
        # 親が allexport と組んで export した設定のうち、bash が起動時に自分で変数を作るもの（bash 5.3.15 で posix の
        # POSIXLY_CORRECT、history の HISTSIZE・HISTFILESIZE、ignoreeof の IGNOREEOF）は、set +a より前に export が付く（#291）。
        # 子に渡る環境の名前が、親が SHELLOPTS を export していない起動と同じことを、呼び出しごとに比べる。
        exported_names = self.exported_names
        plain = exported_names({})
        self.assertTrue(any(args[0] == 'stop' for args, _ in plain), [args for args, _ in plain])
        self.assertEqual(exported_names({'SHELLOPTS': 'allexport:posix:history:ignoreeof'}), plain)
        # shopt の compat31〜compat44 は、bash が起動時に BASH_COMPAT を作る（bash 5.3.15）。両方の起動に同じ
        # BASHOPTS を渡し（c3c が BASHOPTS の export も外すので、BASHOPTS は両方とも子に渡らない。#299）、
        # BASH_COMPAT だけの違いを見る。
        plain_compat = exported_names({'BASHOPTS': 'compat44'})
        self.assertEqual(exported_names({'SHELLOPTS': 'allexport', 'BASHOPTS': 'compat44'}), plain_compat)

    def launch_values(self, call):
        # 起動の身元情報のファイルの名前は起動ごとに変わる（launch.<PID>.XXXXXX）ので、非空のパスだけを印に置き換える。
        # 未設定（None）と空文字はそのまま比べる（compose は空なら /dev/null、非空ならそのファイルを載せる）。
        env = dict(call['env'])
        if env['C3C_LAUNCH_IDENTITY_FILE']:
            env['C3C_LAUNCH_IDENTITY_FILE'] = '<起動ごとのファイル>'
        return env

    def run_launch_pair(self, args, state, gate, env_extra):
        """普段の起動と env_extra を足した起動を、同じ状態から走らせる（1 回目が書く起動台帳・承認記録・ビルドの文脈を、
        2 回目の前に戻す）。2 回目の後にも戻し、組の順に結果が左右されないようにする。
        (普段の結果, 普段の呼び出し, もう一方の結果, もう一方の呼び出し) を返す。結果の launch_files は、その起動の後に
        残った起動の身元情報のファイル。"""
        kept = [self.home, self.proj, self.tmpdir, self.runner / '.build-context']
        saved = self.root / 'saved-pair'

        def restore():
            for i, path in enumerate(kept):
                shutil.rmtree(path, ignore_errors=True)
                if (saved / str(i)).exists():
                    shutil.copytree(saved / str(i), path, symlinks=True)

        def launch(extra):
            self.fake_od()
            self.state = dict(state)
            if gate:
                self.use_claude_gate()
            result = self.run_c3c(*args, env_extra=extra)
            # 起動の後に残った起動の身元情報のファイル（launch.<PID>.*）。普段の起動は、本起動の後に自分の分を消す。
            result.launch_files = sorted(str(f.relative_to(self.state_dir))
                                         for f in (self.state_dir / 'launch-identity').rglob('launch.*'))
            return result, self.calls

        shutil.rmtree(saved, ignore_errors=True)
        for i, path in enumerate(kept):
            if path.exists():
                shutil.copytree(path, saved / str(i), symlinks=True)
        try:
            plain_result, plain_calls = launch({})
            restore()
            other_result, other_calls = launch(env_extra)
        finally:
            restore()
        return plain_result, plain_calls, other_result, other_calls

    def test_parent_exports_of_internal_names_do_not_reach_children(self):
        # 親が c3c の内部の変数と同じ名前を自分で export していても、c3c がその名前に入れた値も親の値も子に出ない（#292）。
        # #291 の test_inherited_allexport_does_not_export_name は親が allexport を渡す起動で、こちらは親が同じ名前を
        # export する起動。親に渡す名前は冒頭の一覧からは作らず、c3c の本文から取り出した名前と固定の見張りで作る
        # （一覧の入れ忘れもここで落とすため）。普段の起動と、呼び出しごとに引数・環境の名前・値を比べる。
        text = (REPO / 'c3c').read_text()
        internal = {n for n in names.assigned_names(text) - names.exported_names(text) if not names.is_parent_name(n)}
        parent = dict.fromkeys(internal | {'name', 'BUILD', 'ledger_fd', 'item'}, 'parent-292')

        # -b は build・本起動を通る。.claude を置く本起動の組より先に走らせる（検査用コンテナの応答を与えないため）。
        for label, args, state, gate in (('-b', ('-b', str(self.proj)), {'image_exists': True}, False),
                                         ('launch', (str(self.proj),), {'image_exists': True, 'left_by_run': True}, True)):
            with self.subTest(label):
                result, plain, exported_result, exported = self.run_launch_pair(args, state, gate, parent)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                if gate:
                    # 本起動は、終了時の後始末（stop）と検査用コンテナの呼び出しまで通る。
                    self.assertTrue(any(c['args'][0] == 'stop' for c in plain), [c['args'] for c in plain])
                    self.assertEqual(len(self.preflight_calls(plain)), 1, [c['args'] for c in plain])
                self.assertEqual(exported_result.returncode, 0, exported_result.stdout + exported_result.stderr)
                # 引数の列が違えば、c3c が内部の名前を親の環境から読んでいる（#292 の範囲の外）。
                self.assertEqual([c['args'] for c in exported], [c['args'] for c in plain])
                leaks = [(call['args'][:2], key) for call, base in zip(exported, plain)
                         for key in sorted(parent) if key in call['env_keys'] and key not in base['env_keys']]
                self.assertEqual(leaks, [])
                self.assertEqual([c['env_keys'] for c in exported], [c['env_keys'] for c in plain])
                self.assertEqual([self.launch_values(c) for c in exported], [self.launch_values(c) for c in plain])
                # compose に明示して渡す値は、export を外しても届く（両方で欠けて等しくなる誤りと分ける）。
                for call in plain:
                    passed = call['args'][0] == 'compose' and ('build' in call['args'] or 'run' in call['args'])
                    for key in ('ASSET_HASH', 'BASE_IMAGE'):
                        if passed:
                            self.assertIsNotNone(call['env'][key], (key, call['args']))
                        elif call['args'][0] != 'compose':
                            self.assertIsNone(call['env'][key], (key, call['args']))
                for call in exported:
                    if call['args'][0] != 'compose':
                        for key in ('ASSET_HASH', 'BASE_IMAGE'):
                            self.assertIsNone(call['env'][key], (key, call['args']))

    def test_parent_exports_of_startup_names_follow_allexport(self):
        # 親が自分で export した HISTSIZE・HISTFILESIZE・IGNOREEOF は、普段の起動では子に渡る（c3c が外すのは
        # allexport を受け継いだ起動だけ）。allexport を受け継いだ起動では、bash が作った同じ名前と見分けないので
        # 子に渡らない（2026-12-13 jj1xgo が決めた例外。#291）。ほかの名前の親の export は渡る。
        # POSIXLY_CORRECT と BASH_COMPAT は、親の環境に置くと c3c 自身の動作（posix と互換の水準）が変わるので与えない。
        startup = ('HISTSIZE', 'HISTFILESIZE', 'IGNOREEOF')
        parent = {'HISTSIZE': '123', 'HISTFILESIZE': '234', 'IGNOREEOF': '34', 'C3C_TEST_PARENT_EXPORT': 'kept'}
        # 名前の有無だけでなく値も呼び出しごとに比べ、親の値が別の値に置き換わる誤りも見分ける（偽の podman の記録で、
        # 無い名前は None になる）。
        def values():
            return [(call['args'][:2], {key: call['env'][key] for key in parent}) for call in self.calls]

        plain = self.exported_names(parent)
        self.assertTrue(any(args[0] == 'stop' for args, _ in plain), [args for args, _ in plain])
        self.assertEqual([found for found in values() if found[1] != parent], [])
        inherited = self.exported_names({**parent, 'SHELLOPTS': 'allexport'})
        self.assertEqual([args for args, _ in inherited], [args for args, _ in plain])
        expected = {**dict.fromkeys(startup), 'C3C_TEST_PARENT_EXPORT': 'kept'}
        self.assertEqual([found for found in values() if found[1] != expected], [])

    def test_inherited_shell_options_do_not_change_launches(self):
        # 親が SHELLOPTS・BASHOPTS を export していても、c3c は冒頭で既定で切れている設定を切り、BASHOPTS の export も
        # 外す（#299）。受け継いだ起動の podman の呼び出し（引数・環境の名前・値）が、普段の起動と同じことを確かめる。
        # 受け継がせる項目は c3c の本文から作らず、bash の既定から作る（直す前の c3c でも同じ入力になる）。
        # SECRETS_DIR には中身の無いディレクトリを渡す（failglob で空の glob が止まらないことを見る）。
        empty_store = self.root / 'empty-store'
        empty_store.mkdir(mode=0o700)
        with (self.conf / 'env').open('a') as out:
            out.write('SECRETS_DIR=' + str(empty_store) + '\n')
        (self.root / 'plink').symlink_to(self.proj)
        set_items, shopt_items = expected_reset_lists()
        shopt_known = sorted(set(shopt_items) & bash_option_defaults()[3])
        # -b は build・本起動を通る。link は symlink のパスで起動する。どちらも .claude を置く本起動の組より先に走らせる
        # （検査用コンテナの応答を与えないため。run_launch_pair は組の後にも状態を戻す）。
        pairs = {'-b': (('-b', str(self.proj)), {'image_exists': True}, False),
                 'link': ((str(self.root / 'plink'),), {'image_exists': True, 'left_by_run': True}, False),
                 'launch': ((str(self.proj),), {'image_exists': True, 'left_by_run': True}, True)}
        # SHELLOPTS に privileged があると bash は BASHOPTS を読まないので、まとめた組は分け、privileged は外す。
        cases = (('noclobber', {'SHELLOPTS': 'noclobber'}, ('launch',)),
                 # noglob は本起動の後の launch.<PID>.* の削除を止める（podman の呼び出しは変わらない）。
                 ('noglob', {'SHELLOPTS': 'noglob'}, ('launch',)),
                 ('keyword', {'SHELLOPTS': 'keyword'}, ('-b',)),
                 ('physical', {'SHELLOPTS': 'physical'}, ('link',)),
                 ('failglob', {'BASHOPTS': 'failglob'}, ('launch',)),
                 ('all-set', {'SHELLOPTS': ':'.join(n for n in set_items if n != 'privileged')}, ('-b', 'link', 'launch')),
                 ('all-shopt', {'BASHOPTS': ':'.join(shopt_known)}, ('-b', 'link', 'launch')))
        for inherited, env_extra, labels in cases:
            for label in labels:
                with self.subTest(inherited=inherited, pair=label):
                    args, state, gate = pairs[label]
                    plain_result, plain, other_result, other = self.run_launch_pair(args, state, gate, env_extra)
                    self.assertEqual(plain_result.returncode, 0, plain_result.stdout + plain_result.stderr)
                    self.assertEqual(other_result.returncode, 0, other_result.stdout + other_result.stderr)
                    # CI の bash 5.2 は 5.3 の項目の名前を知らない。shopt -u の診断が漏れていないこと。
                    self.assertNotIn('shopt', other_result.stderr)
                    self.assertEqual([c['args'] for c in other], [c['args'] for c in plain])
                    self.assertEqual([c['env_keys'] for c in other], [c['env_keys'] for c in plain])
                    self.assertEqual([self.launch_values(c) for c in other], [self.launch_values(c) for c in plain])
                    self.assertEqual(plain_result.launch_files, [])
                    self.assertEqual(other_result.launch_files, [])

    def test_inherited_xtrace_still_traces(self):
        # xtrace は切らない（bash -x c3c で調べるため。#299）。冒頭より後の行も trace に出る。
        result = self.run_c3c(self.proj, env_extra={'SHELLOPTS': 'xtrace'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(any(line.startswith('+ resolve_project_directory ') for line in result.stderr.splitlines()),
                        result.stderr[-2000:])

    def test_existing_name_stops_before_run(self):
        self.fake_od()
        name = self.project_name() + '_claude-auth-workspace_0123456789abcdef'
        for state, message in [({'containers': {name: 'ab' * 32}}, 'がすでに使われています'),
                               ({'ps_rc': 125}, 'を確かめられません')]:
            with self.subTest(state=state):
                self.state = {'image_exists': True, **state}
                result = self.run_c3c(self.proj)
                self.assertEqual(result.returncode, 1)
                self.assertIn('ERROR: 本起動のコンテナ名' + message, result.stderr)
                self.assertEqual(self.main_runs(), [])
                self.assertFalse(any(c['args'][0] == 'stop' for c in self.calls))
                # すでにあったコンテナは止めずに残す。
                self.assertEqual(self.state.get('containers', {}), state.get('containers', {}))


class InheritedPwdAttributeTests(LaunchCase):
    """起動の前（BASH_ENV など）に PWD に付いた属性で止める（#316）。

    -l・-u・-c は cd の後の $PWD の綴りを変え、-n は cd が参照先の変数を書き換え、-i・-r は cd を失敗させる。
    c3c は引数の検査の後、最初の cd より前に、export（x）と trace（t）以外の属性があれば止める。
    --help と引数の誤りは引数の解析の中で終わり、属性の影響を受けないので今のまま。
    """

    MESSAGE = 'ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています'
    HINT = '属性を付けている設定（BASH_ENV のファイルなど）から PWD の declare・readonly を外してから起動してください。'
    PROBE_MESSAGE = 'ERROR: 起動の前（BASH_ENV など）に変数 PWD が消され、cd が PWD を書けるかを確かめられませんでした'
    PROBE_HINT = '起動の前の設定（BASH_ENV のファイルなど）から、PWD・OLDPWD に付けた unset・declare・readonly を外してから起動してください。'

    def bash_env(self, text):
        path = self.root / 'pwd-attr.sh'
        path.write_text(text + '\n')
        return {'BASH_ENV': str(path)}

    def assert_stopped(self, result, before):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(self.MESSAGE, result.stderr)
        self.assertIn(self.HINT, result.stderr)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.snapshot(self.home), before)

    def test_pwd_attributes_stop_before_podman(self):
        for text in ('declare -l PWD', 'declare -u PWD', 'declare -c PWD', 'declare -i PWD',
                     'declare -n PWD=HOME', 'declare -n PWD=NOPE', 'declare -a PWD', 'declare -A PWD',
                     'readonly PWD', 'declare -la PWD', 'readonly BASH_REMATCH\ndeclare -l PWD',
                     # PWD が無く属性だけがある形と、参照先の無い nameref（cd が PWD を書けず、PWD が無いまま進む）。
                     'unset PWD\ndeclare -l PWD', 'unset PWD\nreadonly PWD', 'unset PWD\ndeclare -n PWD'):
            with self.subTest(text=text):
                before = self.snapshot(self.home)
                self.assert_stopped(self.run_c3c(self.proj, env_extra=self.bash_env(text)), before)
        # 属性の欄をそのまま出す（-l の例。bash は PWD を export するので x も付く）。
        self.assertIn('（declare -xl）', self.run_c3c(self.proj, env_extra=self.bash_env('declare -l PWD')).stderr)

    def test_pwd_nameref_to_array_element_stops_without_evaluating_subscript(self):
        # 配列の要素を指す nameref は、属性を読む前に nameref と見て止める（PR 後レビュー Sol I1・Astra I1。属性を先に
        # 読むと添字が評価され、bad array subscript や division by 0 で所定の文の前に終わり、添字の副作用も起きた）。
        for text in ('declare -n PWD="dirs[-1]"', 'declare -a items=(foo)\ndeclare -n PWD="items[1/0]"'):
            with self.subTest(text=text):
                before = self.snapshot(self.home)
                result = self.run_c3c(self.proj, env_extra=self.bash_env(text))
                self.assert_stopped(result, before)
                self.assertIn('（declare -n）', result.stderr)
        # 添字の副作用（idx++）が判定で起きない。終わるときの idx を EXIT の trap で出す。
        before = self.snapshot(self.home)
        env = self.bash_env('idx=0\ndirs=(a b c)\ndeclare -n PWD="dirs[idx++]"\ntrap \'echo "idx=$idx" >&2\' EXIT')
        result = self.run_c3c(self.proj, env_extra=env)
        self.assert_stopped(result, before)
        self.assertIn('idx=0', result.stderr.splitlines())

    def test_pwd_probe_failure_is_not_reported_as_nameref(self):
        # PWD が無く、確かめの cd / が別の理由で失敗したとき（readonly OLDPWD）は止めるが、nameref とは言わない
        # （PR 後レビュー Sol M1）。
        before = self.snapshot(self.home)
        result = self.run_c3c(self.proj, env_extra=self.bash_env('unset PWD\nreadonly OLDPWD'))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(self.PROBE_MESSAGE, result.stderr)
        self.assertIn(self.PROBE_HINT, result.stderr)
        self.assertNotIn(self.MESSAGE, result.stderr)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.snapshot(self.home), before)

    def test_pwd_attributes_stop_every_mode(self):
        for args in (('--check', str(self.proj)), ('--clean', str(self.proj)), ('-b', str(self.proj))):
            with self.subTest(args=args):
                before = self.snapshot(self.home)
                self.assert_stopped(self.run_c3c(*args, env_extra=self.bash_env('declare -l PWD')), before)

    def test_pwd_attributes_leave_help_and_usage_errors(self):
        help_result = self.run_c3c('--help', env_extra=self.bash_env('declare -l PWD'))
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertEqual(help_result.stdout.splitlines()[0], '使い方: c3c [オプション] [<ディレクトリ>]')
        self.assertNotIn(self.MESSAGE, help_result.stderr)
        # 引数の解析の誤りと、解析の後の併用・個数の検査（判定はこれらの後に置く）は、終了コード 2 のまま。
        for args in (('--bogus',), (str(self.proj), str(self.proj)), ('--bypass', '--clean'), ('--clean', '--check')):
            with self.subTest(args=args):
                bad = self.run_c3c(*args, env_extra=self.bash_env('declare -l PWD'))
                self.assertEqual(bad.returncode, 2, bad.stderr)
                self.assertNotIn(self.MESSAGE, bad.stderr)

    def test_pwd_attributes_stop_when_trace_goes_to_stdout(self):
        # BASH_ENV が xtrace を標準出力に向けても（コマンド置換に混ざる形）、属性を見落とさない（PR 前レビュー Sol I1）。
        before = self.snapshot(self.home)
        env = self.bash_env('declare -l PWD\nBASH_XTRACEFD=1\nPS4="x "\nset -x')
        self.assert_stopped(self.run_c3c(self.proj, env_extra=env), before)

    def test_pwd_attributes_stop_without_free_file_descriptors(self):
        # ファイル記述子が足りずコマンド置換が失敗しても、属性を見落とさない（PR 前レビュー Astra I1）。上限 5 は、
        # パイプ（2 つ）は作れず、>&2 の複製（1 つ）はできる数（4 では文を出す echo も失敗する）。
        before = self.snapshot(self.home)
        env = self.bash_env('declare -l PWD\nulimit -Sn 5')
        self.assert_stopped(self.run_c3c(self.proj, env_extra=env), before)

    def test_pwd_without_value_attributes_launch(self):
        for text in ('declare -x PWD', 'declare -t PWD', 'declare -t +x PWD', 'declare +x PWD', 'unset PWD'):
            with self.subTest(text=text):
                result = self.run_c3c(self.proj, env_extra=self.bash_env(text))
                self.assert_single_run(result)
                self.assertNotIn(self.MESSAGE, result.stderr)


class LaunchFilesMixin:
    def identity_dir(self, path=None):
        return self.state_dir / 'launch-identity' / self.project_name(path)

    def launch_files(self, path=None):
        directory = self.identity_dir(path)
        return sorted(p.name for p in directory.glob('launch.*')) if directory.is_dir() else []


class StopOwnContainerTests(LaunchCase, LaunchFilesMixin):
    """#282: 本起動のコマンドが先に終わっても、この起動だけを片付ける。"""

    def launch(self, **state):
        self.state = {'image_exists': True, **state}
        return self.run_c3c(self.proj)

    def run_name(self):
        (run,) = self.main_runs()
        args = run['args']
        return args[args.index('--name') + 1]

    def stops(self):
        return [c for c in self.calls if c['args'][0] == 'stop']

    def searches(self):
        return [c['args'] for c in self.calls if c['args'][0] == 'ps' and '{{.ID}}' in c['args']]

    def assert_warning(self, result, message, hint):
        warnings = [line for line in result.stderr.splitlines() if line.startswith('WARNING: 本起動のコンテナ')]
        self.assertEqual(len(warnings), 1, result.stderr)
        self.assertTrue(warnings[0].startswith('WARNING: 本起動のコンテナ' + message), warnings)
        self.assertIn(hint, warnings[0])

    def test_left_container_is_stopped_once(self):
        for state, expected in [({'run_rc': 0}, 0), ({'run_rc': 3}, 3),
                                *[({'signal_parent': s}, rc) for s, rc in SIGNAL_EXIT.items()]]:
            with self.subTest(state=state):
                result = self.launch(left_by_run=True, **state)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual([c['args'] for c in self.stops()], [['stop', '--time', '10', '--', 'cd' * 32]])
                info = f'INFO: 本起動のコンテナが残っていたので止めました（{self.run_name()}）。'
                self.assertEqual(result.stderr.splitlines().count(info), 1)
                self.assertEqual(self.launch_files(), [])

    def test_ps_filter_is_exact_name(self):
        self.assert_single_run(self.launch())
        self.assertEqual(self.searches(), [['ps', '-a', '--no-trunc', '--filter',
                                            f'name=^{self.run_name()}$', '--format', '{{.ID}}']] * 2)

    def test_normal_exit_does_not_stop(self):
        result = self.launch()
        self.assert_single_run(result)
        self.assertEqual(self.stops(), [])
        self.assertNotIn('本起動のコンテナ', result.stderr)

    def test_other_launch_container_is_not_stopped(self):
        self.fake_od()
        prefix = self.project_name() + '_claude-auth-workspace_'
        name = prefix + '0123456789abcdef'
        result = self.launch(containers={prefix + '1' * 16: 'ab' * 32, name + 'x': 'ef' * 32})
        self.assert_single_run(result)
        self.assertEqual(self.run_name(), name)
        self.assertEqual(self.stops(), [])
        self.assertNotIn('本起動のコンテナ', result.stderr)

    def test_ps_failure_or_bad_output_warns_without_stop(self):
        cid = 'cd' * 32
        bad = ['xyz\n', cid + '\n' + 'ef' * 32 + '\n', cid, cid + '\n\n', cid + '\n\0']
        for fault in [{'ps_rc': 125}, *[{'ps_output': s} for s in bad]]:
            with self.subTest(fault=fault):
                result = self.launch(run_rc=3, ps_fault_after_run=True, **fault)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(self.stops(), [])
                self.assert_warning(result, 'が残っていないかを確かめられません', 'podman ps')
                self.assertEqual(self.launch_files(), [])

    def test_stop_failure_warns_and_keeps_exit_code(self):
        result = self.launch(run_rc=3, left_by_run=True, stop_rc=125)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(len(self.stops()), 1)
        self.assert_warning(result, 'を止められません', 'podman stop ' + self.run_name())
        self.assertEqual(self.launch_files(), [])

    def test_vanished_before_stop_is_silent(self):
        result = self.launch(run_rc=3, left_by_run=True, stop_rc=125, stop_removes=True)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(len(self.stops()), 1)
        self.assertEqual(len(self.searches()), 3)
        self.assertNotIn('本起動のコンテナ', result.stderr)

    def test_podman_calls_are_time_limited(self):
        timeout = self.bin / 'timeout'
        timeout.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
root = Path(__file__).parent.parent
args = sys.argv[1:]
if args[3:4] != ['podman']:
    os.execv(%r, sys.argv)
with (root / 'timeouts').open('a') as out:
    print(json.dumps(args), file=out)
state = json.loads((root / 'state.json').read_text())
if state.get('run_started') and state['timeout_rc_for'] == args[4]:
    sys.exit(state['timeout_rc'])
os.execvp(args[3], args[3:])
''' % shutil.which('timeout'))
        timeout.chmod(0o755)
        log = self.root / 'timeouts'
        ps = ['-k', '5', '30', 'podman', 'ps']
        stop = ['-k', '5', '40', 'podman', 'stop']
        for command, calls in [('ps', [ps, ps]), ('stop', [ps, ps, stop, ps])]:
            with self.subTest(command=command):
                log.write_text('')
                result = self.launch(run_rc=3, left_by_run=True, timeout_rc_for=command, timeout_rc=124)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual([json.loads(line)[:5] for line in log.read_text().splitlines()], calls)
                if command == 'ps':
                    self.assert_warning(result, 'が残っていないかを確かめられません', 'podman ps')
                else:
                    self.assert_warning(result, 'を止められません', 'podman stop ' + self.run_name())
                self.assertEqual(self.launch_files(), [])

    def test_stop_survives_group_hup(self):
        for sig, rc in [('HUP', 129), (None, 0)]:
            with self.subTest(sig=sig):
                result = self.launch(left_by_run=True, stop_sends_hup=True, signal_parent=sig)
                self.assertEqual(result.returncode, rc, result.stderr)
                self.assertTrue(self.state.get('stop_survived'))
                self.assertEqual(self.launch_files(), [])

    def test_stop_runs_before_identity_removal(self):
        self.assert_single_run(self.launch(left_by_run=True))
        self.assertEqual([c['identity_exists'] for c in self.stops()], [True])
        self.assertEqual(self.launch_files(), [])
        with (self.conf / 'env').open('a') as out:
            out.write(f'EXTRA_MOUNT={self.home}/.local/state\n')
        run = self.assert_single_run(self.launch(left_by_run=True))
        self.assertEqual(run['env']['C3C_LAUNCH_IDENTITY_FILE'], '')
        self.assertEqual([c['identity_exists'] for c in self.stops()], [False])

    def test_cleanup_survives_closed_stderr(self):
        for kind in ('pty', 'pipe'):
            with self.subTest(kind=kind):
                release = self.root / ('release-' + kind)
                self.state_path.write_text(json.dumps({'image_exists': True, 'left_by_run': True,
                                                       'run_wait_release': str(release)}))
                calls = self.root / 'calls'
                calls.write_text('')
                reader, writer = pty.openpty() if kind == 'pty' else os.pipe()
                # 制御端末にはしない。切断時の EIO と SIGPIPE を SIGHUP と分けて見る。
                try:
                    proc = subprocess.Popen(['bash', self.c3c, self.proj], env=self.env, cwd=self.root,
                                            stdin=subprocess.DEVNULL,
                                            stdout=writer if kind == 'pty' else subprocess.DEVNULL,
                                            stderr=writer, start_new_session=True,
                                            preexec_fn=unblock_signals)
                finally:
                    os.close(writer)
                try:
                    try:
                        deadline = time.monotonic() + 30
                        while not release.with_suffix('.started').exists():
                            self.assertIsNone(proc.poll())
                            self.assertLess(time.monotonic(), deadline)
                            if select.select([reader], [], [], .05)[0]:
                                os.read(reader, 65536)
                    finally:
                        os.close(reader)
                        release.touch()
                    self.assertEqual(proc.wait(timeout=30), 0)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                self.calls = [json.loads(line) for line in calls.read_text().splitlines()]
                self.assertEqual(len(self.stops()), 1)
                self.assertEqual(self.launch_files(), [])


class LaunchIdentityTests(LaunchCase, LaunchFilesMixin):
    """#281: 本起動のたびに起動の身元情報（イメージ ID・プロジェクト名・.c3c の指紋）を作り、本起動にだけ渡して後で消す。
    置き場がその起動の rw のマウントから届くときは渡さない。渡すかどうかで起動は止めない。"""

    def reset_conf(self):
        shutil.rmtree(self.conf, ignore_errors=True)
        self.conf.mkdir()
        (self.conf / 'packages.txt').write_text('htop\n')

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
        cases = (('launch', ()), ('-b', ('-b',)))
        for label, args in cases:
            with self.subTest(case=label):
                self.reset_conf()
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
        result = self.run_c3c(str(self.proj))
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
        result = self.run_c3c(str(self.proj))
        self.assertEqual(self.main_identity(result)[2]['project_config_sha256'], reference)
        shutil.rmtree(self.conf)
        self.conf.mkdir()
        self.assertEqual(reference_fingerprint(self.conf, self.env), (0, EMPTY_C3C_FINGERPRINT))
        result = self.run_c3c(str(self.proj))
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
                result = self.run_c3c(str(self.proj))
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
        result = self.run_c3c(str(self.proj), env_extra={'PATH': path})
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
        result = self.run_c3c(str(self.proj), env_extra={'PATH': path})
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

        def shared_is_local():
            local.mkdir()
            (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nSHARED_MOUNT={local}\n')

        def local_points_into_project():
            (self.proj / 'local').mkdir()
            local.symlink_to(self.proj / 'local')

        def symlink_step_inside_extra():
            # 置き場の実体は rw の外にあるが、途中の段（symlink）が EXTRA_MOUNT の中にある。
            (self.root / 'elsewhere').mkdir()
            extra.mkdir()
            (extra / 'link').symlink_to(self.root / 'elsewhere')
            local.symlink_to(extra / 'link')
            (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nEXTRA_MOUNT={extra}\n')

        def claude_dir_points_at_state():
            (local / 'state').mkdir(parents=True)
            shutil.rmtree(self.home / '.claude')
            (self.home / '.claude').symlink_to(local / 'state')

        cases = (
            ('EXTRA_MOUNT', extra_is_state),
            ('SHARED_MOUNT', shared_is_local),
            ('CONTEXT', local_points_into_project),
            ('EXTRA_MOUNT', symlink_step_inside_extra),
            ('CLAUDE_CONFIG_DIR', claude_dir_points_at_state),
        )
        for key, setup in cases:
            with self.subTest(case=setup.__name__):
                reset()
                setup()
                result = self.run_c3c(str(self.proj))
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
        result = self.run_entry(self.c3c, str(self.proj), command_prefix=prefix)
        self.assert_withheld(result, 'EXTRA_MOUNT')

    def test_identity_path_cannot_be_injected(self):
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nC3C_LAUNCH_IDENTITY_FILE=/evil\n')
        result = self.run_c3c(str(self.proj))
        self.assertIn('キー C3C_LAUNCH_IDENTITY_FILE は c3c が解釈しないため無視します', result.stderr)
        run, path, doc = self.main_identity(result)
        self.assertTrue(path.startswith(str(self.identity_dir()) + '/launch.'), path)
        (self.home / '.local/state').mkdir(parents=True, exist_ok=True)
        (self.conf / 'env').write_text(f'CODEX_DIR={self.codex_dir}\nEXTRA_MOUNT={self.home / ".local/state"}\n')
        result = self.run_c3c(str(self.proj), env_extra={'C3C_LAUNCH_IDENTITY_FILE': '/evil'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertEqual(run['env']['C3C_LAUNCH_IDENTITY_FILE'], '')

    def test_identity_leaves_other_launch_files(self):
        directory = self.identity_dir()
        directory.mkdir(parents=True)
        (directory / 'launch.other').write_text('x')
        result = self.run_c3c(str(self.proj))
        run, path, doc = self.main_identity(result)
        self.assertNotEqual(path, str(directory / 'launch.other'))
        self.assertEqual((directory / 'launch.other').read_text(), 'x')
        self.assertEqual(self.launch_files(), ['launch.other'])

    def test_identity_removed_after_failed_run(self):
        self.state['run_rc'] = 3
        result = self.run_c3c(str(self.proj))
        self.assertEqual(result.returncode, 3, result.stderr)
        (run,) = self.main_runs()
        self.assertTrue(run['identity']['exists'], run)
        self.assertFalse(os.path.lexists(run['env']['C3C_LAUNCH_IDENTITY_FILE']))
        self.assertEqual(self.launch_files(), [])

    def test_identity_removed_when_launcher_gets_signal(self):
        for sig in ('INT', 'TERM', 'HUP'):
            with self.subTest(signal=sig):
                self.state['signal_parent'] = sig
                result = self.run_c3c(str(self.proj))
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
                result = self.run_c3c(str(self.proj))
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
                    result = self.run_c3c(str(self.proj), env_extra=env_extra)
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
                result = self.run_c3c(str(self.proj), env_extra={'PATH': path})
                (run,) = self.main_runs()
                self.assertTrue(run['identity']['exists'], run)
                self.assertEqual(self.launch_files(), [])
                self.assertEqual(result.returncode, 0, result.stderr)  # 終了コードは本 run のまま

    def test_identity_removed_when_creation_fails_midway(self):
        path = self.fake_mktemp('exit 1')
        result = self.run_c3c(str(self.proj), env_extra={'PATH': path})
        self.assert_withheld(result)

    def test_identity_removed_when_signal_arrives_before_publish(self):
        for sig in ('TERM', 'INT', 'HUP'):
            with self.subTest(signal=sig):
                path = self.fake_mktemp('pid=${f##*launch.}; pid=${pid%%.*}\n'
                                        'kill -s ' + sig + ' "$pid"\nsleep 0.5\nprintf \'%s\\n\' "$f"')
                result = self.run_c3c(str(self.proj), env_extra={'PATH': path})
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.main_runs(), [])
                time.sleep(1)
                self.assertTrue(self.identity_dir().is_dir())
                self.assertEqual(self.launch_files(), [])

    def test_identity_removed_when_write_fails(self):
        if os.geteuid() == 0:
            self.skipTest('root は mode 400 のファイルにも書ける')
        path = self.fake_mktemp('chmod 400 "$f"\nprintf \'%s\\n\' "$f"')
        result = self.run_c3c(str(self.proj), env_extra={'PATH': path})
        self.assert_withheld(result)

    def test_identity_withheld_when_dir_cannot_be_made(self):
        self.state_dir.mkdir(parents=True)
        (self.state_dir / 'launch-identity').write_text('')
        result = self.run_c3c(str(self.proj))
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
                result = self.run_c3c(str(self.proj))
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
        # symlink に差し替わっても、作る段（state_dir_enter()）が辿らない（launch_identity_check_dir() の判定より後）。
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
        result = self.run_c3c(str(self.proj), env_extra={'PATH': self.fake_command('mkdir', script)})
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
        result = self.run_c3c(str(self.proj), env_extra={'PATH': self.fake_command('stat', script)})
        self.assertTrue(marker.exists())
        self.assert_withheld_outside_kept(result, outside, before)

    def move_after_stat(self, trigger, moved, dest):
        """state_dir_enter() が段 trigger を lstat した直後（cd の前）に 1 回だけ、絶対パスの moved を dest へ mv し、moved の位置に
        dest への symlink を置く stat を self.bin に置く（#297）。同じファイルシステムの上の rename なので、moved の device と inode は
        変わらず、入った先の照合だけでは見分けられない。marker を返す。"""
        real_stat = shutil.which('stat')
        marker = self.root / ('moved-' + dest.name)
        marker.unlink(missing_ok=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        q = shlex.quote
        fake = self.bin / 'stat'
        fake.write_text('#!/bin/sh\n'
                        f'out=$({q(real_stat)} "$@"); rc=$?\n'
                        f'case "$*" in *"%F %d:%i -- ./{trigger}")\n'
                        f'  if [ ! -e {q(str(marker))} ]; then\n'
                        f'    mv -- {q(str(moved))} {q(str(dest))} && ln -s {q(str(dest))} {q(str(moved))} &&\n'
                        f'      : >| {q(str(marker))}\n'
                        '  fi ;;\n'
                        'esac\n'
                        'printf "%s\\n" "$out"\n'
                        'exit $rc\n')
        fake.chmod(0o755)
        return marker

    def test_identity_store_moved_out_after_lstat_is_not_followed(self):
        # #297: 置き場の段を lstat した直後に、その段か上の段を外へ動かし、元の名前を移動先への symlink にする（device と inode
        # は変わらない）。段ごとの全段の照合で止まり、動かされた先で chmod も作ることもせず、渡さない。chain は、下の段に入る
        # 前に上の段だけを動かす形（下の段の .. は一致する）。
        store = self.state_dir / 'launch-identity'
        cases = (('per-level', 0o755, None, 'launch-identity'),
                 ('chain', 0o700, 0o755, self.project_name()))
        for case, store_mode, project_mode, trigger in cases:
            with self.subTest(case=case):
                if store.is_symlink():
                    store.unlink()
                shutil.rmtree(store, ignore_errors=True)
                (self.bin / 'stat').unlink(missing_ok=True)
                store.mkdir(parents=True)
                store.chmod(store_mode)
                if project_mode is not None:
                    self.identity_dir().mkdir()
                    self.identity_dir().chmod(project_mode)
                dest = self.root / 'moved' / case
                before = self.outside_tree(store)
                st = store.lstat()
                marker = self.move_after_stat(trigger, store, dest)
                result = self.run_c3c(str(self.proj))
                self.assertTrue(marker.exists(), '動かしていない')
                moved = dest.lstat()
                self.assertEqual((moved.st_dev, moved.st_ino), (st.st_dev, st.st_ino),
                                 'rename でない移動で、試験の前提が崩れている')
                self.assert_withheld_outside_kept(result, dest, before)

    def test_identity_passed_when_state_dir_is_symlink(self):
        # state ディレクトリ自体は symlink を辿ってよい（照合の起点は辿った先）。今どおり作って渡し、後で消す。
        real = self.root / 'real-state'
        real.mkdir()
        self.state_dir.parent.mkdir(parents=True, exist_ok=True)
        self.state_dir.symlink_to(real)
        result = self.run_c3c(str(self.proj))
        _run, path, _doc = self.main_identity(result)
        self.assertTrue(path.startswith(str(self.identity_dir()) + '/launch.'), path)
        made = real / 'launch-identity' / self.project_name()
        self.assertTrue(made.is_dir() and not made.is_symlink(), made)
        self.assertEqual(list(made.glob('launch.*')), [])

    def test_identity_passed_when_store_is_bind_mount(self):
        # 置き場の段（launch-identity）に別のディレクトリが bind mount で載る構成。mount の根の .. はカーネルが mount の外の
        # 親へ渡すので、全段の照合は今どおり通り、mount の側に作って渡し、後で消す。
        mounted = self.root / 'mounted'
        store = self.state_dir / 'launch-identity'
        mounted.mkdir()
        store.mkdir(parents=True)
        if shutil.which('unshare') is None:
            self.skipTest('unshare がありません')
        probe = subprocess.run(['unshare', '--user', '--map-root-user', '--mount', 'sh', '-c', 'mount --bind "$1" "$2"',
                                'sh', str(mounted), str(store)], capture_output=True, text=True)
        if probe.returncode != 0:
            self.skipTest('unshare --user --mount か mount --bind を使えません: ' + probe.stderr.strip())
        prefix = ('unshare', '--user', '--map-root-user', '--mount', 'bash', '-c',
                  'mount --bind "$1" "$2" && shift 2 && exec bash "$@"', 'sh', str(mounted), str(store))
        result = self.run_entry(self.c3c, str(self.proj), command_prefix=prefix)
        self.main_identity(result)
        made = mounted / self.project_name()
        self.assertTrue(made.is_dir() and not made.is_symlink(), made)
        self.assertEqual(list(made.glob('launch.*')), [])
        self.assertEqual(list(store.iterdir()), [])

    def test_identity_cleanup_does_not_follow_store_swapped_during_run(self):
        # 本起動の間に launch-identity が symlink に差し替わっても、後始末はリンクを辿って launch.<PID>.* を消さない。
        outside = self.root / 'outside'
        outside.mkdir()
        self.state['swap_store_on_run'] = {'store': str(self.state_dir / 'launch-identity'), 'outside': str(outside),
                                           'project': self.project_name()}
        result = self.run_c3c(str(self.proj))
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
            'word in path': head + '      - /srv/volumes:/x/volumes\n',
            'comment after volumes': 'services:\n  a:\n    volumes:  # mounts\n      - ${EXTRA_MOUNT:-/dev/null}:/extra  # rw\n',
        }
        expected = {'same indent': {'SHARED_MOUNT'}, 'comment after type': {'CODEX_DIR'},
                    'comment after source': {'CODEX_DIR'}, 'word in path': {'/srv/volumes'}, 'comment after volumes': {'EXTRA_MOUNT'}}
        for label, text in readable.items():
            with self.subTest(readable=label):
                self.assertEqual(compose_rw_bind_sources(text), expected[label])
        # 読めない書き方（流れの書式、引用した type）は止める。
        unreadable = {
            'quoted key': 'services:\n  a:\n    "volumes":\n      - ${EXTRA_MOUNT}:/extra\n',
            'space after key': 'services:\n  a:\n    volumes :\n      - ${EXTRA_MOUNT}:/extra\n',
            'flow': 'services:\n  a:\n    volumes: [${EXTRA_MOUNT}:/extra]\n',
            'quoted type': head + '      - type: "bind"\n        source: ${CODEX_DIR}\n        target: /x\n',
            # volumes: と同じインデントで、項目の - だけを 1 行に置く書き方（PR 後の確認限定巡の Codex M1）。
            'dash alone same indent': 'services:\n  a:\n    volumes:\n    -\n      type: bind\n      source: ${CODEX_DIR}\n'
                                      '      target: /x\n',
            # YAML としては正しいが、bind の設定が、読んだとおりの位置に無い書き方。
            'nested read_only': head + long_form.format('', '') + '        x-note:\n          read_only: true\n',
            'read_only in bind': head + long_form.format('', '') + '        bind:\n          read_only: true\n',
            'repeated field': head + long_form.format('', '') + '        target: /y\n',
            'no target': head + '      - type: bind\n        source: ${CODEX_DIR}\n',
            'other type': head + '      - type: volume\n        source: data\n        target: /x\n',
            'joined items': head + '      - /a:/a\n        - /b:/b\n',
            'volumes in another key': 'services:\n  a:\n    x-note:\n      volumes:\n        - /a:/a:ro\n',
            'repeated volumes': head + '      - /a:/a:ro\n    volumes:\n      - /b:/b\n',
            'repeated service': head + '      - /a:/a:ro\n  a:\n    tty: true\n',
            # - の付いたキーは、別の設定のリストになる。
            'service in list': 'services:\n  - a:\n    volumes:\n      - /a:/a:ro\n',
            'services in list': 'x-note:\n- services:\n    a:\n      volumes:\n        - /a:/a:ro\n',
            'service under bind': 'services:\n  - type: bind\n    volumes:\n      - /a:/a:ro\n',
            'repeated key in list': 'services:\n  a:\n    x-notes:\n      - key: one\n        key: two\n',
            'short indent': head + long_form.format('', '') + '       xread_only: true\n',
            # 読めない短い書式で、照らすのに何秒も掛からない（掛かる形に戻ると、この試験が終わらない）。
            'long target': head + '      - /a:/' + 'b' * 60 + '$\n',
            'volumes at top': 'services:\n  a:\n    tty: true\nvolumes:\n  data:\n',
        }
        # 行の区切りや空白の扱いが YAML と Python で違う文字は、どこに在っても読まない。
        for char in '\r\t\v\f\x1c\x85\xa0\u2028\u2029\u200b\u3000\ufeff':
            unreadable[f'character {char!r}'] = f'services:\n  a:\n    tty: true{char}\n    volumes:\n      - /a:/a:ro\n'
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
        result = self.run_c3c('-b', str(self.proj))
        self.assert_single_run(result)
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
                result = self.run_c3c('-b', str(self.proj))
                run = self.assert_single_run(result)
                (pull,) = self.pull_calls()
                self.assertEqual(pull['args'], ['pull', expected])
                (build,) = self.compose_calls('build')
                self.assertEqual(build['env']['BASE_IMAGE'], expected)
                self.assertEqual(run['env']['BASE_IMAGE'], expected)

    def test_base_image_drift_compares_normalized(self):
        # #248 より前のイメージは短い名前を記録している。正規化して比べ、同じベースなら WARNING を出さない。
        self.state['base_image_label'] = 'debian:stable'
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertNotIn('ベースイメージの設定', result.stderr)
        self.state['base_image_label'] = 'docker.io/library/debian:stable'
        result = self.run_c3c(str(self.proj))
        self.assertNotIn('ベースイメージの設定', result.stderr)
        # 違うベースなら、正規化しても WARNING が出る。
        self.state['base_image_label'] = 'docker.io/library/debian:testing'
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertIn('ベースイメージの設定', result.stderr)

    def test_pull_failure_stops_before_compose(self):
        self.state['pull_rc'] = 125
        result = self.run_c3c('-b', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('docker.io/library/debian:stable をレジストリから取り直せませんでした', result.stderr)
        self.assertIn('終了コード 125', result.stderr)
        self.assertIn('イメージは作り直していません', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_build_failure_message(self):
        self.state['build_rc'] = 3
        result = self.run_c3c('-b', str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('podman compose build の終了コード 3', result.stderr)
        self.assertEqual(self.main_runs(), [])

    def test_absent_image_builds_explicitly_claude(self):
        # .claude も .mcp.json も無い Claude の経路（ゲートなし）でも、compose の暗黙のビルドに頼らない。
        self.state['image_exists'] = False
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertEqual(len(self.pull_calls()), 1)
        self.assertEqual(len(self.compose_calls('build')), 1)
        build_at = self.index_of(lambda c: c['args'][:1] == ['compose'] and 'build' in c['args'])
        run_at = self.index_of(lambda c: c['args'][:1] == ['compose'] and 'run' in c['args'])
        self.assertLess(build_at, run_at)

    def test_absent_image_pull_failure_does_not_run(self):
        self.state['image_exists'] = False
        self.state['pull_rc'] = 125
        result = self.run_c3c(str(self.proj))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('をレジストリから取り直せませんでした', result.stderr)
        self.assertEqual(self.compose_calls(), [])

    def test_preflight_gets_the_same_full_name(self):
        # 検査用コンテナ（compose run）にも、build と本起動と同じ完全名を渡す（docs/development-invariants.md）。
        (self.conf / 'base-image.txt').write_text('debian:testing\n')
        self.use_claude_gate()
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        (preflight,) = self.preflight_calls()
        self.assertEqual(preflight['env']['BASE_IMAGE'], 'docker.io/library/debian:testing')

    def test_existing_image_without_rebuild_does_not_pull(self):
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertEqual(self.pull_calls(), [])
        self.assertEqual(self.compose_calls('build'), [])



class ImageAgeWarningTests(LaunchCase):
    """#248: io.c3c.build-epoch から 30 日を過ぎたイメージでは、起動のときと --check で -b を案内する WARNING を出す。
    起動は止めない。label が読めない値・未来の時刻なら何も出さない（境界アセットのドリフトの WARNING が案内する）。"""

    AGE = 'にビルドされました'

    def test_old_image_warns(self):
        self.state['build_epoch'] = int(time.time()) - 31 * 86400
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertIn('は 31 日前にビルドされました', result.stderr)
        self.assertIn('-b で再ビルド', result.stderr)

    def test_boundary(self):
        now = int(time.time())
        self.state['build_epoch'] = now - 30 * 86400 + 60
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertNotIn(self.AGE, result.stderr)
        self.state['build_epoch'] = now - 30 * 86400 - 60
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertIn('は 30 日前にビルドされました', result.stderr)

    def test_fresh_image_does_not_warn(self):
        result = self.run_c3c(str(self.proj))
        self.assert_single_run(result)
        self.assertNotIn(self.AGE, result.stderr)

    def test_missing_or_unknown_label_is_silent(self):
        for value in ('', 'unknown', 'abc', '09', '99999999999999999999', str(int(time.time()) + 86400)):
            with self.subTest(value=value):
                self.state['build_epoch'] = value
                result = self.run_c3c(str(self.proj))
                self.assert_single_run(result)
                self.assertNotIn(self.AGE, result.stderr)

    def test_rebuild_does_not_warn(self):
        self.state['build_epoch'] = int(time.time()) - 400 * 86400
        result = self.run_c3c('-b', str(self.proj))
        self.assert_single_run(result)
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
