#!/usr/bin/env python3
"""launcher の検査用コンテナ（Claude の project 設定ゲート）と起動の身元情報の回帰試験と、共用の試験部品。

実物の launcher（`c3c`）を隔離 HOME・fixture project・fake podman/compose で起動する。実 Podman・実 network・
実ユーザー設定には触れない。検査用コンテナの protocol は fake compose が fixture を返し、人間確認は専用 PTY で行う。
検査用の override は実アセットを runner へコピーして使う。tests/test_c3c_launch.py と tests/test_claude_project_launch.py が
ここの LaunchCase・reference_fingerprint などを使う（v21 までの tests/test_codex_launch.py。v22 で Codex の対話起動の試験を外した）。
"""

import fcntl
import json
import os
from pathlib import Path
import pty
import shutil
import signal
import subprocess
import tempfile
import termios
import time
import unittest

REPO = Path(__file__).resolve().parents[1]
# codex-version.txt の fixture 値（#150 から審査は Codex の版に依存しない）。
SUPPORTED = '0.156.0'
PREFLIGHT_OVERRIDE = 'compose.preflight.yml'
HASH_A = 'a' * 64

# 実 Podman の代わり。状態ファイルで image の有無・label・検査用コンテナ（Claude の project 設定ゲート）の応答を
# 切り替え、全呼び出しを記録する。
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
          'env': {k: os.environ.get(k) for k in ('MCP_APPROVAL_FILE', 'CODEX_DIR', 'CC_CLAUDE_START_MODE',
                                                  'CLAUDE_PROJECT_APPROVAL_FILE', 'CC_CLAUDE_PERMISSION_MODE', 'C3C_IMAGE_REF',
                                                  'C3C_LAUNCH_IDENTITY_FILE')}}
# #301: 呼ばれた時点で無視している信号（/proc/self/status の SigIgn）。承認の記録を書く間の無視が漏れていないかを見る。
# #321: SigBlk（ブロックしている信号）も残す。
# 読めない環境（procfs が無い・読めない）では記録を省く。0 として扱わない（信号の試験だけが「観測できなかった」として落ちる。#328）。
try:
    with open('/proc/self/status') as handle:
        for line in handle:
            if line.startswith('SigIgn:'):
                record['sigign'] = int(line.split(':', 1)[1].strip(), 16)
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
    elif 'ipv6-support' in fmt:
        print('1')
    elif 'io.c3c.build-epoch' in fmt:
        # #248: 既定は呼ばれた時点（新しいイメージ）。state['build_epoch'] で古さを作る。
        print(state.get('build_epoch', int(time.time())))
    else:
        print('')
elif head.startswith('ps '):
    if '{{.ID}}' not in args:
        print('[]')
elif args[:1] == ['pull']:
    sys.exit(state.get('pull_rc', 0))
elif args[:1] == ['compose']:
    verb = next((a for a in args if a in ('build', 'run')), None)
    if verb == 'build':
        state['image_exists'] = True
        state['build_epoch'] = int(time.time())
        state['layout'] = state.get('build_layout', '3')
        state['managed'] = state.get('build_managed', '1')
        state['claude_label'] = state.get('build_claude_label', '1')
        save()
    elif verb == 'run' and any(a.endswith('compose.preflight.yml') for a in args):
        change_during_preflight()
        spec = state.get('claude_preflight', {})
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


# #281: 起動の身元情報の .c3c の指紋の参照のコマンド（README「起動の身元情報」と同じもの。$1 は .c3c のパス）。
# 期待値は c3c の実装を使わず、このコマンドで出す。
REFERENCE_FINGERPRINT = r'''cd "$1" && [ -z "$(find -L . -type l)" ] && { find . -type l -print0 | LC_ALL=C sort -z | xargs -0 -r -I{} sh -c 'printf "%s -> " "$1"; readlink -f -- "$1"' sh {}; find -L . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum; } | sha256sum'''
# 空の .c3c の指紋（計画者が参照のコマンドで出した値。sha256sum が空の入力に出す 1 行の sha256）。
EMPTY_C3C_FINGERPRINT = 'abcfa6a9d4df344d1781bc2560b5e4cdcae08b39ed303063535e7e1e926a304a'
IDENTITY_KEYS = ['version', 'image_id', 'project_name', 'project_config_sha256']


def unblock_signals():
    """launcher を起こす子で、信号のブロックを外す（#305）。ブロックは fork と exec を通して受け継がれ、bash も
    起動時に外さない（SIGCHLD だけは外す）。そのため、試験のプロセスが HUP・INT・TERM をブロックしていると、
    グループに送った信号が launcher に届かず、正しい実装でも信号の試験が落ちる。端末から普通に起動したときと
    同じく、何もブロックしない状態にする。fork した子は保留中の信号を受け継がない。
    tty の側では `setsid()` と `TIOCSCTTY` の後に呼ぶ（#321。#321 の完了の条件に合わせた順で、今も残している）。
    順で変わらないこと: `setsid()` より前に（子が親のプロセスグループにいる間に）子にも送られた信号は、
    ブロック中なら保留になり、`setsid()` を経ても外したときに届く。どちらの順でも子は受ける。
    `setsid()` の後に古いグループへ送った信号は、どちらの順でも子に届かない。
    順で変わりうること: 同じ標準の信号がブロック中に 2 回送られると 1 回にまとまるので、届く回数は順で変わりうる。"""
    signal.pthread_sigmask(signal.SIG_SETMASK, [])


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
        # 実 launcher と実アセット（検査用の override を含む）を runner へコピーする。
        self.runner = self.root / 'runner'
        self.runner.mkdir()
        for source in REPO.iterdir():
            if source.is_file() and not source.name.startswith('.'):
                shutil.copy2(source, self.runner / source.name)
        self.assertTrue((self.runner / PREFLIGHT_OVERRIDE).is_file(), '固定 preflight override が同梱されていない')
        self.launcher = self.runner / 'c3c'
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
        self.store = self.home / '.local/state/c3c/mcp-approvals'

    def project_name(self):
        """既存 Bash のキー算出を独立した期待値として使う（tests/test_project_images.py と同じ流儀）。"""
        func = self.launcher.read_text().split('compute_project_name() {', 1)[1].split('\n}', 1)[0]
        result = subprocess.run(['bash', '-c', 'WORKING_DIR=$1\ncompute_project_name() {' + func + '\n}\n'
                                 'compute_project_name\nprintf %s "$PROJECT_NAME"', '_', str(self.proj)],
                                capture_output=True, check=True)
        return os.fsdecode(result.stdout)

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
                unblock_signals()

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
                                    capture_output=True, text=True, timeout=90, start_new_session=True,
                                    preexec_fn=unblock_signals)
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


class LaunchIdentityPreflightTests(LaunchCase):
    """#281: 起動の身元情報は本起動だけに渡し、起動の途中で .c3c が変わったら指紋を null にする。"""

    def launch_with_gate(self):
        """Claude の project 設定ゲートの検査用コンテナ（対象 0 件の protocol は記録なしで通る）を通して起動する。

        検査用コンテナが走ったことを確かめてから返す（走らないと、途中で .c3c を変える仕掛けが発火しないまま通るため）。
        """
        claude = self.proj / '.claude'
        claude.mkdir(exist_ok=True)
        (claude / 'settings.json').write_text('{"hooks": {}}')
        gate = json.dumps({'protocol_version': 1, 'hash': HASH_A, 'count': 0, 'lines': []}) + '\n'
        self.state.update({'claude_label': '1', 'claude_preflight': {'stdout': gate}})
        result = self.run_launcher(str(self.proj))
        self.assertEqual(len(self.preflight_calls()), 1, result.stdout + result.stderr)
        return result

    def main_identity(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.main_runs()
        self.assertTrue(run['env']['C3C_LAUNCH_IDENTITY_FILE'], result.stderr)
        self.assertTrue(run['identity']['exists'], run)
        return json.loads(run['identity']['content'])

    def test_preflights_get_no_identity(self):
        # 検査用コンテナに渡らないことだけを見る（本起動に渡ることは、ほかの試験が見る）。
        result = self.launch_with_gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (pre,) = self.preflight_calls()
        self.assertFalse(pre['env']['C3C_LAUNCH_IDENTITY_FILE'], pre)

    def test_identity_fingerprint_null_when_c3c_changes_during_launch(self):
        (self.conf / 'packages.txt').write_text('htop\n')
        self.state['modify_on_preflight'] = str(self.conf / 'packages.txt')
        result = self.launch_with_gate()
        doc = self.main_identity(result)
        self.assertIsNone(doc['project_config_sha256'])
        self.assertEqual(doc['image_id'], 'ab' * 32)
        self.assertIn('WARNING: .c3c が起動の途中で変わりました', result.stderr)

    def test_identity_fingerprint_null_when_c3c_changed_and_restored(self):
        # .c3c/env は今の CODEX_DIR を残し、TZ=UTC の 1 行を足す。刻みを越えるため 0.1 秒待つ。
        env_file = self.conf / 'env'
        env_file.write_text(env_file.read_text() + 'TZ=UTC\n')
        time.sleep(0.1)
        before = reference_fingerprint(self.conf, self.env)
        self.assertEqual(before[0], 0)
        self.state['restore_on_preflight'] = str(env_file)
        result = self.launch_with_gate()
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
                result = self.launch_with_gate()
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
        result = self.launch_with_gate()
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
        result = self.launch_with_gate()
        self.assertTrue((self.proj / 'new-file').exists(), '検査用コンテナの間の仕掛けが発火していない')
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
                result = self.launch_with_gate()
                self.assertTrue((self.proj / f'new-file-{linked}').exists(), '検査用コンテナの間の仕掛けが発火していない')
                doc = self.main_identity(result)
                self.assertEqual(doc['project_config_sha256'], expected[1])
                self.assertNotIn('起動の途中で変わりました', result.stderr)


class UnblockSignalsTests(LaunchCase):
    """#321: HUP・INT・TERM をブロックした親から起こしても、launcher の子は何もブロックしていない。"""

    def test_child_blocks_no_signals(self):
        old = signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
        self.addCleanup(signal.pthread_sigmask, signal.SIG_SETMASK, old)
        for tty in (False, True):
            with self.subTest(tty=tty):
                result = self.run_launcher(str(self.proj), tty=tty)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(len(self.main_runs()), 1, result.stdout + result.stderr)
                self.assertEqual([c.get('sigblk') for c in self.calls], [0] * len(self.calls),
                                 [c['args'] for c in self.calls])


if __name__ == '__main__':
    unittest.main()
