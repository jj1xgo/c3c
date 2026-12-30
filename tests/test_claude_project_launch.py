#!/usr/bin/env python3
"""launcher の Claude project 設定ゲート（#163）の回帰試験。

tests/test_launch_preflight.py の LaunchCase（隔離 HOME・fixture project・fake podman/compose・専用 PTY）を使う。
検査用コンテナの protocol は fake compose が state['claude_preflight'] から返す。
"""

import hashlib
import itertools
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import unittest

from test_launch_preflight import LaunchCase

HASH_A = 'a' * 64
# use_mcp() が書く .mcp.json の stdio の部分を `jq -S -c` した形に改行を足したものの sha256。MCP の承認記録の中身（#340）。
MCP_RECORD_HASH = hashlib.sha256(b'[{"key":"s","value":{"command":"x"}}]\n').hexdigest()
HASH_B = 'b' * 64
SIG_MASK = (1 << 0) | (1 << 1) | (1 << 14)  # HUP・INT・TERM（SigIgn のビットは信号番号 - 1）
# --clean <dir> のスキップの表示（#302）。rc 1 は入れない、rc 2 は見つからないか確かめられない。
SKIP_UNSAFE_MCP = '置き場の途中（mcp-approvals）が symlink かディレクトリでないか、安全に入れないので、辿らずにスキップします。'
SKIP_UNSAFE_CLAUDE = ('置き場の途中（mcp-approvals か claude-project）が symlink かディレクトリでないか、安全に入れないので、'
                      '辿らずにスキップします。')
SKIP_MISSING = '見つからないか、確かめられないのでスキップします。'


def claude_protocol(hash_value=HASH_A, count=1, lines=None, extra=None):
    if lines is None:
        lines = ['--- .claude/settings.json ---', '  {"hooks": {}}'] if count else []
    doc = {'protocol_version': 1, 'hash': hash_value, 'count': count, 'lines': lines}
    doc.update(extra or {})
    return json.dumps(doc, ensure_ascii=False) + '\n'


class ClaudeProjectLaunchCase(LaunchCase):
    def setUp(self):
        super().setUp()
        (self.conf / 'env').write_text('')
        self.state.update({'claude_label': '1', 'claude_preflight': {'stdout': claude_protocol()}})
        (self.proj / '.claude').mkdir()
        (self.proj / '.claude' / 'settings.json').write_text('{"hooks": {}}')

    def claude_record(self):
        return self.store / 'claude-project' / (self.project_name() + '.json')

    def approve_claude(self, hash_value=HASH_A):
        record = self.claude_record()
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({'protocol_version': 1, 'hash': hash_value}, separators=(',', ':')) + '\n')
        return record

    def launch(self, **kwargs):
        return self.run_launcher(str(self.proj), **kwargs)

    def fail_mv_in(self, directory_name):
        """cwd が directory_name のディレクトリのときだけ失敗する mv を PATH の先に置く（c3c は入った先で相対パスの mv を呼ぶ）。"""
        real_mv = shutil.which('mv')
        fake = self.bin / 'mv'
        fake.write_text(f'#!/bin/sh\ncase "$(pwd)" in */{directory_name}) exit 1 ;; esac\nexec {real_mv} "$@"\n')
        fake.chmod(0o755)

    def signal_group_in_mktemp(self, directory_name, signame):
        """cwd が directory_name で、引数が ./.tmp.XXXXXX の mktemp のときだけ、本物の mktemp で一時ファイルを作り、
        自分では signame を無視にしてから自分のプロセスグループ（launcher を含む。run_launcher は setsid・
        start_new_session で launcher をグループの先頭にする）へ signame を送り、作った名前を出す mktemp を置く（#301。
        一時ファイルを作ってから名前を変数に入れるまでの間に信号が届く場面）。PATH に足す値を返す。"""
        real = shlex.quote(shutil.which('mktemp'))
        fake_bin = self.root / ('fake-mktemp-' + signame)
        fake_bin.mkdir(exist_ok=True)
        fake = fake_bin / 'mktemp'
        fake.write_text('#!/bin/sh\n'
                        f'case "$(pwd)" in */{directory_name}) ;; *) exec {real} "$@" ;; esac\n'
                        f'[ "$*" = ./.tmp.XXXXXX ] || exec {real} "$@"\n'
                        f'f=$({real} "$@") || exit 1\n'
                        f"trap '' {signame}\n"
                        f'kill -s {signame} 0\n'
                        "printf '%s\\n' \"$f\"\n")
        fake.chmod(0o755)
        return str(fake_bin) + ':' + self.env['PATH']

    def ignored_bits(self, sigign):
        return sigign & SIG_MASK

    def own_sigign(self):
        """試験のプロセス自身の SigIgn（launcher は試験のプロセスの無視を受け継ぐ）。"""
        with open('/proc/self/status') as handle:
            return next(int(line.split(':', 1)[1].strip(), 16) for line in handle if line.startswith('SigIgn:'))

    def record_od_sigign(self):
        """呼ばれた時点の SigIgn を 1 行ずつ書き残してから本物の od を実行する od を置き、書き残す先を返す。
        od は本起動の前の choose_main_run_name() が timeout を通さずに呼ぶ（#301。Claude の記録を書いた後、
        prepare_launch_identity() が trap を掛け直す前に走る子）。"""
        out = self.root / 'od-sigign'
        real = shlex.quote(shutil.which('od'))
        fake = self.bin / 'od'
        fake.write_text('#!/bin/sh\n'
                        f"sed -n 's/^SigIgn:[[:space:]]*//p' /proc/$$/status >> {shlex.quote(str(out))}\n"
                        f'exec {real} "$@"\n')
        fake.chmod(0o755)
        return out

    def record_launcher_alive_after_mv(self, match_cwd=None, match_dest=None):
        """移し先（最後の引数）が match_dest と等しいか、cwd が */match_cwd のときだけ、0.5 秒待ってから本物の mv を
        実行し、成功した直後に自分のプロセスグループの先頭（= launcher。run_launcher が setsid・start_new_session で
        先頭にする）が生きているか（/proc/<pgid>/stat が読めて状態が Z でない）を alive / dead で 1 行書く mv を置く
        （#309。本体が書き換えの終わりを待ってから止まるかを見る。試験の親は出力のパイプが閉じるまで launcher を
        回収しないので、kill -0 ではゾンビも生きて見える）。PATH に足すディレクトリと、書く先を返す。"""
        real = shlex.quote(shutil.which('mv'))
        fake_bin = self.root / 'fake-mv-alive'
        fake_bin.mkdir(exist_ok=True)
        state = self.root / 'mv-launcher-state'
        state.write_text('')
        conds = []
        if match_dest is not None:
            conds.append(f'[ "$last" = {shlex.quote(match_dest)} ]')
        if match_cwd is not None:
            conds.append(f'case "$(pwd)" in */{match_cwd}) true ;; *) false ;; esac')
        fake = fake_bin / 'mv'
        fake.write_text('#!/bin/sh\n'
                        'for last; do :; done\n'
                        f'if ! {{ {" || ".join(conds) or "false"}; }}; then exec {real} "$@"; fi\n'
                        'sleep 0.5\n'
                        f'{real} "$@" || exit $?\n'
                        'set -- $(cat /proc/$$/stat)\n'
                        's=dead\n'
                        'if [ -r "/proc/$5/stat" ]; then set -- $(cat "/proc/$5/stat"); [ "$3" = Z ] || s=alive; fi\n'
                        f'echo "$s" >> {shlex.quote(str(state))}\n')
        fake.chmod(0o755)
        return str(fake_bin), state

    def signal_group_in(self, wrapped, match_args_prefix, signame, extra_check=''):
        """偽の wrapped（podman か od）を置き、PATH に足すディレクトリを返す。引数の先頭が match_args_prefix（空なら
        常に）に当たり、extra_check（sh の条件式。空なら常に真）が真のときだけ、自分では signame を無視にしてから
        自分のプロセスグループ（launcher を含む）へ signame を送る。どの呼び出しでも最後に本物（podman は
        self.bin の fake podman）を exec する（#309。書き換えの後に trap を戻したかを見る）。"""
        real = shlex.quote(str(self.bin / 'podman') if wrapped == 'podman' else shutil.which(wrapped))
        fake_bin = self.root / ('fake-' + wrapped + '-' + signame)
        fake_bin.mkdir(exist_ok=True)
        lines = ['#!/bin/sh', 'hit=1']
        if match_args_prefix:
            prefix = shlex.quote(match_args_prefix)
            lines.append(f'case "$*" in {prefix}|{prefix}" "*) ;; *) hit=0 ;; esac')
        check = extra_check or 'true'
        lines.append(f"if [ $hit = 1 ] && {check}; then trap '' {signame}; kill -s {signame} 0; fi")
        lines.append(f'exec {real} "$@"')
        fake = fake_bin / wrapped
        fake.write_text('\n'.join(lines) + '\n')
        fake.chmod(0o755)
        return str(fake_bin)

    def assert_record_survives_group_signal(self, directory_name, record, check_content):
        # 信号ごとに、書き込みの途中（一時ファイルを作った直後）で launcher のグループに送る。記録は書き終わり、
        # 一時ファイルは残らず、本起動へ進まない。INT は本体の trap が書き終えた後に rc 1 で、HUP・TERM も本体が
        # 書き終えた後に 129・143 で止める（#309。順は mv の直後の launcher の状態で見る）。
        bits = {'HUP': 1 << 0, 'INT': 1 << 1, 'TERM': 1 << 14}
        for sig in ('HUP', 'TERM', 'INT'):
            with self.subTest(sig=sig):
                if self.own_sigign() & bits[sig]:
                    # nohup の下などで試験のプロセスが既に無視していると、launcher も受け継いで止まらない
                    self.skipTest(f'試験のプロセスが {sig} を無視している（受け継ぐと launcher が止まらない）')
                if record.parent.is_dir():
                    for left in record.parent.glob('.tmp.*'):
                        left.unlink()
                record.unlink(missing_ok=True)
                mv_dir, state = self.record_launcher_alive_after_mv(match_cwd=directory_name)
                path = mv_dir + ':' + self.signal_group_in_mktemp(directory_name, sig)
                result = self.launch(tty=True, answer='y', env_extra={'PATH': path})
                # 先に一時ファイルを見る（直す前の失敗が、残ったことで出るように）
                self.assertEqual(list(record.parent.glob('.tmp.*')), [], result.stderr)
                check_content(record.read_text())
                self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
                self.assertEqual(self.main_runs(), [])
                self.assertEqual(state.read_text().split(), ['alive'], result.stderr)
                self.assertEqual(result.returncode, {'HUP': 129, 'TERM': 143, 'INT': 1}[sig], result.stderr)

    def assert_hup_term_restored_after_record_write(self, record, check_content):
        # #309: 記録を書いた後（本起動の trap を掛ける前の choose_main_run_name() の od）の HUP・TERM では、今までどおり
        # launcher がすぐ死ぬ（書き込みの間だけ掛けた trap を戻した）。記録は書かれ、本起動へ進まない。
        bits = {'HUP': 1 << 0, 'TERM': 1 << 14}
        for sig in ('HUP', 'TERM'):
            with self.subTest(sig=sig):
                if self.own_sigign() & bits[sig]:
                    self.skipTest(f'試験のプロセスが {sig} を無視している（受け継ぐと launcher が止まらない）')
                record.unlink(missing_ok=True)
                wrapper = self.signal_group_in('od', '', sig, extra_check=f'[ -f {shlex.quote(str(record))} ]')
                result = self.launch(tty=True, answer='y', env_extra={'PATH': wrapper + ':' + self.env['PATH']})
                check_content(record.read_text())
                self.assertEqual(self.main_runs(), [])
                self.assertEqual(result.returncode, -getattr(signal, 'SIG' + sig), result.stderr)


class GateSelectionTests(ClaudeProjectLaunchCase):
    def test_no_targets_skips_gate_even_on_old_image(self):
        shutil.rmtree(self.proj / '.claude')
        self.state['claude_label'] = ''
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.preflight_calls(), [])
        self.assertEqual(len(self.main_runs()), 1)
        self.assertEqual(self.main_runs()[0]['env']['CLAUDE_PROJECT_APPROVAL_FILE'], '')
        self.assertEqual(self.main_runs()[0]['env']['CC_CLAUDE_START_MODE'], 'run')

    def test_mcp_json_alone_or_symlinked_claude_dir_triggers_gate(self):
        shutil.rmtree(self.proj / '.claude')
        (self.proj / '.mcp.json').write_text('{}')
        self.state['claude_preflight'] = {'stdout': claude_protocol(count=0)}
        self.launch()
        self.assertEqual(len(self.preflight_calls()), 1)
        (self.proj / '.mcp.json').unlink()
        (self.proj / '.claude').symlink_to('/nonexistent-outside')
        self.launch()
        self.assertEqual(len(self.preflight_calls()), 1)

    def test_missing_or_unknown_label_blocks_before_any_container_run(self):
        for label in ('', '2', '0'):
            with self.subTest(label=label):
                self.state['claude_label'] = label
                result = self.launch()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('-b', result.stderr)
                self.assertEqual(self.compose_calls('run'), [])

    def test_absent_image_pulls_base_once_and_builds_once(self):
        # #248: ゲートの経路でも、イメージが無いときは compose の build の前にベースを 1 回だけ取り直す。
        self.approve_claude()
        self.state['image_exists'] = False
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        pulls = [c for c in self.calls if c['args'][:1] == ['pull']]
        self.assertEqual([c['args'] for c in pulls], [['pull', 'docker.io/library/debian:stable']])
        self.assertEqual(len(self.compose_calls('build')), 1)
        self.assertEqual(len(self.preflight_calls()), 1)
        self.assertEqual(len(self.main_runs()), 1)

    def test_missing_host_python_blocks(self):
        # PATH から python3 だけを外す。fake podman は python3 で書かれているので、shebang を絶対パスに替える。
        podman = self.bin / 'podman'
        text = podman.read_text().split('\n', 1)[1]
        podman.write_text('#!' + sys.executable + '\n' + text)
        bare = self.root / 'bare-bin'
        bare.mkdir()
        for directory in os.environ['PATH'].split(':'):
            if not os.path.isdir(directory):
                continue
            for name in os.listdir(directory):
                target = Path(directory) / name
                if name.startswith('python') or (bare / name).exists() or not os.access(target, os.X_OK):
                    continue
                (bare / name).symlink_to(target)
        result = self.run_launcher(str(self.proj),
                                   env_extra={'PATH': str(self.bin) + ':' + str(bare)})
        self.assertNotEqual(result.returncode, 0)
        # python3 の不在で止めたのがこのゲートであることを、ゲート固有の文言で確かめる。
        self.assertIn('Claude project 設定ゲート', result.stderr)
        self.assertIn('python3', result.stderr)
        self.assertEqual(self.main_runs(), [])


class PreflightTests(ClaudeProjectLaunchCase):
    def test_preflight_is_non_tty_claude_preflight_with_devnull_stdin(self):
        self.approve_claude()
        self.launch()
        call = self.preflight_calls()[0]
        self.assertEqual(call['env']['CC_CLAUDE_START_MODE'], 'preflight')
        self.assertEqual(call['stdin'], '/dev/null')
        self.assertIn('-T', call['args'])

    def test_preflight_failure_or_malformed_protocol_blocks_run_and_writes_nothing(self):
        bad = ({'stdout': '', 'rc': 1}, {'stdout': 'noise\n' + claude_protocol()},
               {'stdout': claude_protocol(extra={'x': 1})}, {'stdout': claude_protocol(hash_value='A' * 64)},
               {'stdout': claude_protocol(count=0, lines=['x'])}, {'stdout': claude_protocol().replace('"protocol_version": 1', '"protocol_version": 2')})
        for spec in bad:
            with self.subTest(spec=spec):
                self.state['claude_preflight'] = spec
                result = self.launch(tty=True, answer='y')
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.main_runs(), [])
                self.assertFalse(self.claude_record().exists())

    def test_preflight_temp_files_are_owner_only(self):
        modes = self.root / 'modes'
        (self.bin / 'python3').write_text(f'''#!/bin/bash
{shlex.quote(sys.executable)} "$@"
rc=$?
if [[ "${{1:-}}" == -I && "${{2:-}}" == - && "${{4:-}}" == */summary ]]; then
  stat -c '%a' "${{4%/*}}" "$3" "$4" > {shlex.quote(str(modes))} 2>&1
fi
exit $rc
''')
        (self.bin / 'python3').chmod(0o755)
        self.approve_claude()
        old = os.umask(0o022)
        try:
            result = self.launch()
        finally:
            os.umask(old)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(modes.read_text().split(), ['700', '600', '600'])
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_launcher_strips_control_characters_from_preflight_lines(self):
        # #175 (a): 検査用コンテナの表示行に ESC 等が混じっても、launcher 側（run_claude_project_preflight の
        # CONTROL.sub）で除いてから端末へ出す。helper 側の除去とは独立の二重の防御。
        lines = ['--- .claude/settings.json ---', '  {"x": "\x1b[2J\x1b[Hfake\x07"}']
        self.state['claude_preflight'] = {'stdout': claude_protocol(lines=lines)}
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('\n  {"x": "[2J[Hfake"}\n', result.stderr)
        self.assertNotIn('\x1b', result.stderr)
        self.assertNotIn('\x07', result.stderr)
        self.assertEqual(self.main_runs(), [])


class ApprovalTests(ClaudeProjectLaunchCase):
    def test_first_run_prompts_on_tty_and_records_atomically(self):
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--- .claude/settings.json ---', result.stderr)
        record = self.claude_record()
        self.assertEqual(record.read_text(), '{"protocol_version":1,"hash":"%s"}\n' % HASH_A)
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.assertEqual(record.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.main_runs()[0]['env']['CLAUDE_PROJECT_APPROVAL_FILE'], str(record))
        self.assertEqual(list(record.parent.glob('.tmp.*')), [])

    def test_same_hash_skips_prompt_without_tty(self):
        record = self.approve_claude()
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.main_runs()[0]['env']['CLAUDE_PROJECT_APPROVAL_FILE'], str(record))

    def test_changed_hash_prompts_and_rejection_keeps_old_record(self):
        record = self.approve_claude(HASH_B)
        result = self.launch(tty=True, answer='n')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.main_runs(), [])
        self.assertIn(HASH_B, record.read_text())

    def test_no_tty_blocks_unapproved(self):
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('TTY', result.stderr)
        self.assertEqual(self.main_runs(), [])
        self.assertNotIn('/dev/tty:', result.stderr)

    def test_no_tty_mcp_gate_defers_without_redirect_error(self):
        # #170: TTY なしで .mcp.json の確認に来ても、bash のリダイレクト失敗の行を出さずにコンテナ内ゲートへ委ねる。
        if shutil.which('jq') is None:
            self.skipTest('jq がないため .mcp.json ゲートに到達しない')
        self.approve_claude()
        (self.proj / '.mcp.json').write_text(json.dumps({'mcpServers': {'s': {'command': 'evil'}}}))
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('確認はコンテナ内の MCP 監査ゲートに委ねます', result.stderr)
        self.assertNotIn('/dev/tty:', result.stderr)
        (run,) = self.main_runs()
        self.assertIn(run['env'].get('MCP_APPROVAL_FILE'), (None, ''))

    def test_zero_count_passes_without_record(self):
        self.state['claude_preflight'] = {'stdout': claude_protocol(count=0)}
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.main_runs()[0]['env']['CLAUDE_PROJECT_APPROVAL_FILE'], '')
        self.assertFalse(self.claude_record().exists())

    def test_corrupt_record_requires_reconfirmation(self):
        record = self.approve_claude()
        record.write_text('{"protocol_version":1,"hash":"%s","x":1}\n' % HASH_A)
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.main_runs(), [])

    def test_env_file_cannot_set_claude_gate_variables(self):
        # 承認済みで本起動まで進め、本起動へ渡る値が env ファイル・シェル環境ではなく launcher の値であることを見る。
        record = self.approve_claude()
        evil = self.root / 'evil.json'
        evil.write_text(record.read_text())
        (self.conf / 'env').write_text(f'CLAUDE_PROJECT_APPROVAL_FILE={evil}\nCC_CLAUDE_START_MODE=preflight\n')
        shell = {'CLAUDE_PROJECT_APPROVAL_FILE': str(evil), 'CC_CLAUDE_START_MODE': 'preflight'}
        result = self.launch(env_extra=shell)
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.main_runs()[0]['env']
        self.assertEqual(run['CLAUDE_PROJECT_APPROVAL_FILE'], str(record))
        self.assertEqual(run['CC_CLAUDE_START_MODE'], 'run')
        self.assertIn('CLAUDE_PROJECT_APPROVAL_FILE', result.stderr)  # 許可リスト外の key の警告
        # 対象なしの経路でも launcher の値（空と run）になる。
        shutil.rmtree(self.proj / '.claude')
        result = self.launch(env_extra=shell)
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.main_runs()[0]['env']
        self.assertEqual(run['CLAUDE_PROJECT_APPROVAL_FILE'], '')
        self.assertEqual(run['CC_CLAUDE_START_MODE'], 'run')

    def test_env_and_shell_cannot_enable_bypass(self):
        # #278: bypass は launcher の --bypass だけ。.c3c/env とシェル環境の同名の値・BYPASS=1 では変わらない。
        self.approve_claude()
        (self.conf / 'env').write_text('CC_CLAUDE_PERMISSION_MODE=bypass\n')
        result = self.launch(env_extra={'CC_CLAUDE_PERMISSION_MODE': 'bypass', 'BYPASS': '1'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.preflight_calls()[0]['env']['CC_CLAUDE_PERMISSION_MODE'], 'auto')
        self.assertEqual(self.main_runs()[0]['env']['CC_CLAUDE_PERMISSION_MODE'], 'auto')
        self.assertIn('CC_CLAUDE_PERMISSION_MODE', result.stderr)  # 許可リスト外の key の警告

    def test_bypass_pins_preflight_and_main_run_to_same_image_id(self):
        # #278: 検査用コンテナと本起動の両方を、label を確かめたイメージの ID で起動し、ゲートの label もその ID で読む。
        self.approve_claude()
        self.state['image_id'] = '12' * 32
        result = self.run_launcher('--bypass', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stderr)
        for call in (self.preflight_calls()[0], self.main_runs()[0]):
            self.assertTrue(any(a.endswith('compose.image-pin.yml') for a in call['args']), call['args'])
            self.assertEqual(call['env']['C3C_IMAGE_REF'], '12' * 32)
        gate = [c['args'] for c in self.calls
                if c['args'][:2] == ['image', 'inspect'] and 'io.c3c.claude-project-audit-protocol' in ' '.join(c['args'])]
        self.assertEqual(len(gate), 1, gate)
        self.assertEqual(gate[0][-1], '12' * 32)

    def test_bypass_gate_label_error_names_pinned_id(self):
        # 固定した ID で読んだ protocol の label が合わないとき、ERROR は名前でなく固定した ID を示す。
        self.approve_claude()
        self.state['image_id'] = '56' * 32
        self.state['claude_label'] = ''
        result = self.run_launcher('--bypass', str(self.proj))
        self.assertEqual(result.returncode, 1, result.stderr)
        errors = [line for line in result.stderr.splitlines() if line.startswith('ERROR:')]
        self.assertTrue(any('ID ' + '56' * 6 in line for line in errors), errors)
        self.assertEqual(self.main_runs(), [])

    def test_bypass_pin_failure_starts_no_container(self):
        self.approve_claude()
        self.state['pinned_label'] = ''
        result = self.run_launcher('--bypass', str(self.proj))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.preflight_calls(), [])
        self.assertEqual(self.main_runs(), [])

    def test_env_file_cannot_set_image_ref(self):
        # #281: --bypass でない起動も、検査用コンテナと本起動をビルドの後に読んだ ID に固定する。.c3c/env の値は使わない。
        self.approve_claude()
        self.state['image_id'] = '78' * 32
        (self.conf / 'env').write_text('C3C_IMAGE_REF=evil\n')
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('C3C_IMAGE_REF', result.stderr)
        for call in (self.preflight_calls()[0], self.main_runs()[0]):
            self.assertEqual(call['env']['C3C_IMAGE_REF'], '78' * 32)
            self.assertEqual(sum(a.endswith('compose.image-pin.yml') for a in call['args']), 1, call['args'])

    def test_record_write_failure_keeps_old_record_and_cleans_temp(self):
        record = self.approve_claude(HASH_B)
        self.fail_mv_in('claude-project')
        result = self.launch(tty=True, answer='y')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(HASH_B, record.read_text())
        self.assertEqual(list(record.parent.glob('.tmp.*')), [])
        self.assertEqual(self.main_runs(), [])

    def test_claude_record_write_survives_group_signal(self):
        # #301: 書き込みの途中で launcher のグループに HUP・TERM・INT が届いても、一時ファイルを置き場に残さない。
        def check(text):
            self.assertEqual(json.loads(text), {'protocol_version': 1, 'hash': HASH_A})
        self.assert_record_survives_group_signal('claude-project', self.claude_record(), check)

    def test_hup_term_restored_after_claude_record_write(self):
        def check(text):
            self.assertEqual(json.loads(text), {'protocol_version': 1, 'hash': HASH_A})
        self.assert_hup_term_restored_after_record_write(self.claude_record(), check)

    def test_claude_record_write_does_not_leak_signal_ignore(self):
        # #301: Claude の記録を書いた後、prepare_launch_identity() が trap を掛け直す前に走る子（choose_main_run_name()
        # の od）が、試験のプロセスより多く HUP・INT・TERM を無視していない。書き込みの間の無視は subshell の中だけ。
        out = self.record_od_sigign()
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.claude_record().is_file())
        self.assertEqual(len(self.main_runs()), 1)
        lines = out.read_text().split()
        self.assertGreaterEqual(len(lines), 1)
        own = self.ignored_bits(self.own_sigign())
        for line in lines:
            self.assertEqual(self.ignored_bits(int(line, 16)), own, line)


class CleanTests(ClaudeProjectLaunchCase):
    def test_clean_project_removes_record_and_keeps_others(self):
        record = self.approve_claude()
        other = record.parent / 'other-0123456789ab.json'
        other.write_text('{}')
        result = self.run_launcher('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(record.exists())
        self.assertTrue(other.exists())

    def test_clean_all_removes_store(self):
        self.approve_claude()
        result = self.run_launcher('--clean')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.claude_record().exists())


class ApprovalStoreSymlinkTests(ClaudeProjectLaunchCase):
    """承認の記録の置き場（mcp-approvals・claude-project）と記録のファイルの symlink を辿らない（#284）。"""

    def outside_tree(self, top):
        """top 自身と、その下の相対パス・種類・mode・通常ファイルの中身の一覧（symlink は辿らない）。"""
        items = [('.', 'dir', stat.S_IMODE(top.lstat().st_mode), None)]
        for path in sorted(top.rglob('*')):
            kind = 'link' if path.is_symlink() else 'dir' if path.is_dir() else 'file'
            items.append((str(path.relative_to(top)), kind, stat.S_IMODE(path.lstat().st_mode),
                          path.read_text() if kind == 'file' else None))
        return items

    def make_outside(self, name):
        outside = self.root / name
        (outside / 'sub').mkdir(parents=True)
        (outside / 'keep').write_text('keep\n')
        outside.chmod(0o755)
        return outside

    def reset_store(self):
        if self.store.is_symlink() or self.store.is_file():
            self.store.unlink()
        elif self.store.exists():
            shutil.rmtree(self.store)

    def link_part(self, part, outside):
        """part の段（mcp-approvals か claude-project）だけを outside への symlink にする。"""
        self.reset_store()
        self.store.parent.mkdir(parents=True, exist_ok=True)
        if part == 'mcp-approvals':
            self.store.symlink_to(outside)
        else:
            self.store.mkdir()
            (self.store / 'claude-project').symlink_to(outside)

    def test_claude_record_write_does_not_follow_store_symlink(self):
        for part in ('mcp-approvals', 'claude-project', 'file'):
            with self.subTest(part=part):
                outside = self.make_outside('outside-' + part)
                if part == 'file':
                    # 途中の段（claude-project）が通常のファイル。置いたファイルは変わらない。
                    self.reset_store()
                    self.store.mkdir(parents=True)
                    (self.store / 'claude-project').write_text('not a dir\n')
                else:
                    self.link_part(part, outside)
                before = self.outside_tree(outside)
                result = self.launch(tty=True, answer='y')
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('symlink', result.stderr)
                self.assertEqual(self.main_runs(), [])
                self.assertEqual(self.outside_tree(outside), before)
                if part == 'file':
                    self.assertEqual((self.store / 'claude-project').read_text(), 'not a dir\n')

    def swap_after_stat(self, component, outside):
        """state_dir_enter() が段 component を lstat した直後（cd の前）に、その段を outside への symlink に差し替える stat を置く。"""
        real_stat = shutil.which('stat')
        marker = self.root / ('swapped-' + component)
        q = shlex.quote
        fake = self.bin / 'stat'
        fake.write_text('#!/bin/sh\n'
                        f'out=$({q(real_stat)} "$@"); rc=$?\n'
                        f'case "$*" in *"-- ./{component}")\n'
                        f'  if [ ! -e {q(str(marker))} ]; then\n'
                        f'    mv -- ./{component} ./{component}.moved && ln -s {q(str(outside))} ./{component} &&\n'
                        f'      : >| {q(str(marker))}\n'
                        '  fi ;;\n'
                        'esac\n'
                        'printf "%s\\n" "$out"\n'
                        'exit $rc\n')
        fake.chmod(0o755)
        return marker

    def test_claude_record_write_stops_when_store_swapped_after_check(self):
        # 段を lstat で確かめた後、cd の前に mcp-approvals が symlink に差し替わっても、入った先の device と inode の照合で止まる。
        outside = self.make_outside('outside')
        self.reset_store()
        self.store.mkdir(parents=True)
        marker = self.swap_after_stat('mcp-approvals', outside)
        before = self.outside_tree(outside)
        result = self.launch(tty=True, answer='y')
        self.assertTrue(marker.exists(), '差し替えが起きていない')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.main_runs(), [])
        self.assertEqual(self.outside_tree(outside), before)

    def test_claude_record_position_is_real_dir_stops(self):
        # 記録の位置が実体のディレクトリなら、mv -T が失敗して起動を止め、ディレクトリの中身を残す。
        record = self.claude_record()
        (record / 'inner').mkdir(parents=True)
        (record / 'inner' / 'data').write_text('data\n')
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.main_runs(), [])
        self.assertEqual((record / 'inner' / 'data').read_text(), 'data\n')
        self.assertEqual(list(record.parent.glob('.tmp.*')), [])
        self.assertEqual(list(record.rglob('.tmp.*')), [])

    def clean_result(self, stdout, label):
        """--clean <dir> の表示から、label（「MCP 承認記録」など）の削除の結果の行を返す。"""
        lines = stdout.splitlines()
        heads = [i for i, line in enumerate(lines) if line.startswith(label + 'を削除します: ')]
        self.assertEqual(len(heads), 1, stdout)
        return lines[heads[0] + 1]

    def test_clean_skips_when_store_is_a_file_or_swapped(self):
        # 途中の段が通常のファイルのときと、lstat の後に symlink へ差し替わったときも、清掃は辿らずにスキップする。
        # 外には両方の記録（MCP の <PROJECT_NAME> と Claude の <PROJECT_NAME>.json）を置き、差し替えが起きた呼び出しの
        # 結果の行を見る（差し替えは最初にその段を lstat した呼び出しで起きる）。
        name = self.project_name()
        for case in ('file', 'swapped-mcp-approvals', 'swapped-claude-project'):
            with self.subTest(case=case):
                outside = self.make_outside('outside-' + case)
                if case == 'swapped-claude-project':
                    # claude-project の段を外へ向ける。外の直下が Claude の記録の置き場になる。
                    (outside / (name + '.json')).write_text('{}')
                else:
                    (outside / name).write_text('a' * 64)
                    (outside / 'claude-project').mkdir()
                    (outside / 'claude-project' / (name + '.json')).write_text('{}')
                self.reset_store()
                self.store.parent.mkdir(parents=True, exist_ok=True)
                (self.bin / 'stat').unlink(missing_ok=True)
                marker = None
                if case == 'file':
                    self.store.write_text('not a dir\n')
                elif case == 'swapped-mcp-approvals':
                    self.store.mkdir()
                    marker = self.swap_after_stat('mcp-approvals', outside)
                else:
                    (self.store / 'claude-project').mkdir(parents=True)
                    marker = self.swap_after_stat('claude-project', outside)
                before = self.outside_tree(outside)
                result = self.run_launcher('--clean', str(self.proj))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.outside_tree(outside), before)
                claude_line = self.clean_result(result.stdout, 'Claude project 設定の承認記録')
                self.assertEqual(claude_line, SKIP_UNSAFE_CLAUDE)
                if case != 'swapped-claude-project':
                    self.assertEqual(self.clean_result(result.stdout, 'MCP 承認記録'), SKIP_UNSAFE_MCP)
                if case == 'file':
                    self.assertEqual(self.store.read_text(), 'not a dir\n')
                else:
                    self.assertTrue(marker.exists(), '差し替えが起きていない')

    def test_clean_shows_reason_when_store_missing_or_unenterable(self):
        # #302: 置き場（mcp-approvals）が無いときは rc 2 の表示、実体のディレクトリでも入れないときは rc 1 の表示を出し、
        # どちらも消さずに rc 0 で続ける。
        with self.subTest(case='missing'):
            self.reset_store()
            self.store.parent.mkdir(parents=True, exist_ok=True)
            result = self.run_launcher('--clean', str(self.proj))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.clean_result(result.stdout, 'MCP 承認記録'), SKIP_MISSING)
            self.assertEqual(self.clean_result(result.stdout, 'Claude project 設定の承認記録'), SKIP_MISSING)
        with self.subTest(case='unenterable'):
            if os.geteuid() == 0:
                self.skipTest('root は検索権限の無いディレクトリにも入れる')
            self.reset_store()
            self.store.mkdir(parents=True)
            record = self.store / self.project_name()
            record.write_text('a' * 64)
            self.store.chmod(0o000)
            self.addCleanup(self.store.chmod, 0o700)
            result = self.run_launcher('--clean', str(self.proj))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.clean_result(result.stdout, 'MCP 承認記録'), SKIP_UNSAFE_MCP)
            self.assertEqual(self.clean_result(result.stdout, 'Claude project 設定の承認記録'), SKIP_UNSAFE_CLAUDE)
            self.store.chmod(0o700)
            self.assertEqual(record.read_text(), 'a' * 64)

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

    def assert_moved(self, marker, dest, ident):
        """差し替えが起き、dest が動かす前と同じディレクトリ（rename での移動）であることを確かめる。"""
        self.assertTrue(marker.exists(), '動かしていない')
        st = dest.lstat()
        self.assertEqual((st.st_dev, st.st_ino), ident, 'rename でない移動で、試験の前提が崩れている')

    def test_claude_record_write_stops_when_store_moved_out_after_check(self):
        # #297: 段を lstat した直後に、その段か上の段を外へ動かし、元の名前を移動先への symlink にする（device と inode は
        # 変わらない）。段ごとの全段の照合で止まり、動かされた先で chmod も作ることも書くこともしない。chain は、下の段に
        # 入る前に上の段だけを動かす形（下の段の .. は一致するので、一つ上の段とだけ比べる照合では通って chmod してしまう）。
        cases = (('per-level-mcp-approvals', 0o755, None, 'mcp-approvals', 'mcp-approvals'),
                 ('per-level-claude-project', 0o700, 0o755, 'claude-project', 'claude-project'),
                 ('chain', 0o700, 0o755, 'claude-project', 'mcp-approvals'))
        for case, store_mode, project_mode, trigger, moved_part in cases:
            with self.subTest(case=case):
                self.reset_store()
                (self.bin / 'stat').unlink(missing_ok=True)
                self.store.mkdir(parents=True)
                self.store.chmod(store_mode)
                if project_mode is not None:
                    (self.store / 'claude-project').mkdir()
                    (self.store / 'claude-project').chmod(project_mode)
                moved = self.store if moved_part == 'mcp-approvals' else self.store / 'claude-project'
                dest = self.root / 'moved' / case
                before = self.outside_tree(moved)
                st = moved.lstat()
                marker = self.move_after_stat(trigger, moved, dest)
                result = self.launch(tty=True, answer='y')
                self.assert_moved(marker, dest, (st.st_dev, st.st_ino))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(self.main_runs(), [])
                self.assertEqual(self.outside_tree(dest), before)

    def test_clean_skips_when_store_moved_out_after_check(self):
        # #297: --clean <dir> も、段を lstat した直後に外へ動かされた段（か上の段）の中を消さずにスキップする。MCP の記録と
        # Claude の記録を置き、chain では MCP の清掃は動かす前に走る（MCP の記録を今どおり消す）。
        name = self.project_name()
        for case, trigger in (('per-level-mcp-approvals', 'mcp-approvals'), ('chain', 'claude-project')):
            with self.subTest(case=case):
                self.reset_store()
                (self.bin / 'stat').unlink(missing_ok=True)
                (self.store / 'claude-project').mkdir(parents=True)
                self.store.chmod(0o700)
                (self.store / 'claude-project').chmod(0o700)
                (self.store / name).write_text('a' * 64)
                (self.store / 'claude-project' / (name + '.json')).write_text('{}')
                dest = self.root / 'moved' / ('clean-' + case)
                before = self.outside_tree(self.store)
                st = self.store.lstat()
                marker = self.move_after_stat(trigger, self.store, dest)
                result = self.run_launcher('--clean', str(self.proj))
                self.assert_moved(marker, dest, (st.st_dev, st.st_ino))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.clean_result(result.stdout, 'Claude project 設定の承認記録'), SKIP_UNSAFE_CLAUDE)
                if case == 'chain':
                    self.assertEqual(self.clean_result(result.stdout, 'MCP 承認記録'), '削除しました。')
                    self.assertEqual(self.outside_tree(dest), [item for item in before if item[0] != name])
                else:
                    self.assertEqual(self.clean_result(result.stdout, 'MCP 承認記録'), SKIP_UNSAFE_MCP)
                    self.assertEqual(self.outside_tree(dest), before)

    def test_clean_skips_when_check_stat_fails(self):
        # #297: 起点の stat が失敗したら「見つからないか、確かめられない」、全段の照合の stat が失敗するか、期待どおりの出力を
        # 出しても rc 0 以外で終わったら「安全に入れない」として、消さずにスキップする（終了コードと出力を別々に見る）。
        name = self.project_name()
        real_stat = shutil.which('stat')
        any_level = "'-c %d:%i -- . ..'*"
        cases = (('start-fails', "'-c %d:%i -- .'", 'exit 1', SKIP_MISSING, SKIP_MISSING, True),
                 ('check-fails', any_level, 'exit 1', SKIP_UNSAFE_MCP, SKIP_UNSAFE_CLAUDE, True),
                 ('check-rc-only', any_level, 'printf "%s\\n" "$out"; exit 1', SKIP_UNSAFE_MCP, SKIP_UNSAFE_CLAUDE, True),
                 ('check-partial', any_level, 'printf "%s\\n" "$out" | head -n 1; exit 1',
                  SKIP_UNSAFE_MCP, SKIP_UNSAFE_CLAUDE, True),
                 ('second-level-fails', "'-c %d:%i -- . .. ../..'", 'exit 1', '削除しました。', SKIP_UNSAFE_CLAUDE, False))
        for case, pattern, action, mcp_line, claude_line, mcp_kept in cases:
            with self.subTest(case=case):
                self.reset_store()
                (self.store / 'claude-project').mkdir(parents=True)
                self.store.chmod(0o700)
                (self.store / 'claude-project').chmod(0o700)
                mcp_record = self.store / name
                claude_record = self.store / 'claude-project' / (name + '.json')
                mcp_record.write_text('a' * 64)
                claude_record.write_text('{}')
                fake = self.bin / 'stat'
                fake.write_text('#!/bin/sh\n'
                                f'out=$({shlex.quote(real_stat)} "$@"); rc=$?\n'
                                f'case "$*" in {pattern}) {action} ;; esac\n'
                                'printf "%s\\n" "$out"\n'
                                'exit $rc\n')
                fake.chmod(0o755)
                result = self.run_launcher('--clean', str(self.proj))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.clean_result(result.stdout, 'MCP 承認記録'), mcp_line)
                self.assertEqual(self.clean_result(result.stdout, 'Claude project 設定の承認記録'), claude_line)
                self.assertEqual(mcp_record.exists(), mcp_kept)
                self.assertTrue(claude_record.exists())

    def test_claude_record_leaf_dir_symlink_is_replaced_not_followed(self):
        # 記録の位置を外のディレクトリへの symlink にする。mv -T なら外へ移さず、リンクを記録で置き換える。
        outside = self.make_outside('outside')
        record = self.claude_record()
        record.parent.mkdir(parents=True)
        record.symlink_to(outside)
        before = self.outside_tree(outside)
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.outside_tree(outside), before)
        self.assertFalse(record.is_symlink())
        self.assertTrue(record.is_file())

    def test_claude_record_leaf_file_symlink_is_replaced_not_followed(self):
        # 記録の位置を、今の承認と一致しない中身を持つ外の通常のファイルへの symlink にする（#303）。
        # 承認の確認が出て、リンク先へ書かずに、リンクを記録の通常のファイルで置き換える。
        target = self.root / 'target'
        target.write_text(json.dumps({'protocol_version': 1, 'hash': HASH_B}, separators=(',', ':')) + '\n')
        target.chmod(0o644)
        before = target.read_text()
        record = self.claude_record()
        record.parent.mkdir(parents=True)
        record.symlink_to(target)
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--- .claude/settings.json ---', result.stderr)
        self.assertEqual(target.read_text(), before)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
        self.assertFalse(record.is_symlink())
        self.assertTrue(record.is_file())
        self.assertEqual(record.read_text(), '{"protocol_version":1,"hash":"%s"}\n' % HASH_A)
        self.assertEqual(stat.S_IMODE(record.lstat().st_mode), 0o600)

    def test_clean_does_not_follow_claude_store_symlink(self):
        for part in ('mcp-approvals', 'claude-project'):
            with self.subTest(part=part):
                outside = self.make_outside('outside-' + part)
                name = self.project_name() + '.json'
                victim = outside / 'claude-project' / name if part == 'mcp-approvals' else outside / name
                victim.parent.mkdir(exist_ok=True)
                victim.write_text('{}')
                self.link_part(part, outside)
                before = self.outside_tree(outside)
                result = self.run_launcher('--clean', str(self.proj))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('辿らずにスキップします', result.stdout)
                self.assertEqual(self.outside_tree(outside), before)

    def use_mcp(self):
        if shutil.which('jq') is None:
            self.skipTest('jq がないため .mcp.json ゲートに到達しない')
        (self.proj / '.mcp.json').write_text('{"mcpServers": {"s": {"command": "x"}}}\n')
        self.state['claude_preflight'] = {'stdout': claude_protocol(count=0)}

    def test_mcp_record_written_as_private_regular_file(self):
        self.use_mcp()
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stderr)
        record = self.store / self.project_name()
        self.assertTrue(record.is_file() and not record.is_symlink())
        self.assertEqual(record.read_text(), MCP_RECORD_HASH)
        self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.store.stat().st_mode), 0o700)
        self.assertEqual(list(self.store.glob('.tmp.*')), [])
        self.assertEqual(self.main_runs()[0]['env']['MCP_APPROVAL_FILE'], str(record))

    def test_mcp_record_write_does_not_follow_store_symlink(self):
        self.use_mcp()
        for part in ('link', 'file'):
            with self.subTest(part=part):
                outside = self.make_outside('outside-' + part)
                if part == 'link':
                    self.link_part('mcp-approvals', outside)
                else:
                    self.reset_store()
                    self.store.parent.mkdir(parents=True, exist_ok=True)
                    self.store.write_text('not a dir\n')
                before = self.outside_tree(outside)
                result = self.launch(tty=True, answer='y')
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('symlink', result.stderr)
                self.assertEqual(self.main_runs(), [])
                self.assertEqual(self.outside_tree(outside), before)
                if part == 'file':
                    self.assertEqual(self.store.read_text(), 'not a dir\n')

    def test_mcp_record_written_when_noclobber_is_inherited(self):
        # 親から noclobber（SHELLOPTS）を受け継いでも、mktemp で作った一時ファイルへ書ける（初回の承認で記録が書ける）。
        # c3c は冒頭で noclobber を切るので（#299）、この後の Claude の検査用コンテナの準備も止まらず、本起動まで進む。
        self.use_mcp()
        result = self.launch(tty=True, answer='y', env_extra={'SHELLOPTS': 'noclobber'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.main_runs()), 1)
        record = self.store / self.project_name()
        self.assertTrue(record.is_file() and not record.is_symlink())
        self.assertEqual(record.read_text(), MCP_RECORD_HASH)
        self.assertEqual(list(self.store.glob('.tmp.*')), [])

    def test_mcp_record_leaf_symlink_is_replaced_not_followed(self):
        self.use_mcp()
        for kind in ('file', 'dir'):
            with self.subTest(kind=kind):
                self.reset_store()
                self.store.mkdir(parents=True)
                if kind == 'file':
                    target = self.root / 'target'
                    target.write_text('secret\n')
                    target.chmod(0o644)
                else:
                    target = self.make_outside('target-dir')
                before = self.outside_tree(target) if kind == 'dir' else None
                record = self.store / self.project_name()
                record.symlink_to(target)
                result = self.launch(tty=True, answer='y')
                self.assertEqual(result.returncode, 0, result.stderr)
                if kind == 'file':
                    self.assertEqual(target.read_text(), 'secret\n')
                    self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
                else:
                    self.assertEqual(self.outside_tree(target), before)
                self.assertFalse(record.is_symlink())
                self.assertEqual(record.read_text(), MCP_RECORD_HASH)

    def test_mcp_record_position_is_real_dir_stops(self):
        # 記録の位置が実体のディレクトリなら、mv -T が失敗して起動を止め、ディレクトリの中身を残す。
        self.use_mcp()
        record = self.store / self.project_name()
        (record / 'inner').mkdir(parents=True)
        (record / 'inner' / 'data').write_text('data\n')
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.main_runs(), [])
        self.assertEqual((record / 'inner' / 'data').read_text(), 'data\n')
        self.assertEqual(list(self.store.glob('.tmp.*')), [])
        self.assertEqual(list(record.rglob('.tmp.*')), [])

    def test_mcp_record_write_failure_keeps_old_record_and_cleans_temp(self):
        self.use_mcp()
        self.store.mkdir(parents=True)
        record = self.store / self.project_name()
        record.write_text('0' * 64)
        self.fail_mv_in('mcp-approvals')
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(record.read_text(), '0' * 64)
        self.assertEqual(list(self.store.glob('.tmp.*')), [])
        self.assertEqual(self.main_runs(), [])

    def test_mcp_record_write_survives_group_signal(self):
        # #301: MCP の記録でも、書き込みの途中の HUP・TERM・INT で一時ファイルを置き場に残さない。
        self.use_mcp()

        def check(text):
            self.assertEqual(text, MCP_RECORD_HASH)
        self.assert_record_survives_group_signal('mcp-approvals', self.store / self.project_name(), check)

    def test_hup_term_restored_after_mcp_record_write(self):
        # MCP の記録だけを書く（use_mcp() は Claude の記録を count=0 で書かせない）。
        self.use_mcp()

        def check(text):
            self.assertEqual(text, MCP_RECORD_HASH)
        self.assert_hup_term_restored_after_record_write(self.store / self.project_name(), check)

    def test_signal_ignore_does_not_leak_to_later_commands(self):
        # #301: 書き込みの間の信号の無視は subshell の中だけ。書いた後に動く検査用コンテナと本起動（どちらも fake
        # podman の呼び出し）が、試験のプロセスより多く HUP・INT・TERM を無視していない（nohup の下でも誤らないよう、
        # 試験のプロセスと比べる）。本起動の後の後始末（cleanup_main_run()）は意図して信号を無視するので、見るのは
        # 本起動の呼び出しまで。timeout を通す呼び出し（podman ps・stop）は、timeout が受け継いだ TERM の無視を外す
        # ので比べない。
        self.use_mcp()
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.store / self.project_name()).is_file())
        self.assertGreaterEqual(len(self.preflight_calls()), 1)
        (main_run,) = self.main_runs()
        own = self.own_sigign()
        for call in self.calls[:self.calls.index(main_run) + 1]:
            if call['args'][0] in ('ps', 'stop'):
                continue
            self.assertEqual(self.ignored_bits(call['sigign']), self.ignored_bits(own), call['args'])

    def test_clean_project_removes_mcp_record_and_keeps_others(self):
        self.store.mkdir(parents=True)
        record = self.store / self.project_name()
        record.write_text('a' * 64)
        other = self.store / 'other-0123456789ab'
        other.write_text('b' * 64)
        result = self.run_launcher('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(record.exists())
        self.assertEqual(other.read_text(), 'b' * 64)

    def test_clean_does_not_follow_mcp_store_symlink(self):
        outside = self.make_outside('outside')
        (outside / self.project_name()).write_text('a' * 64)
        self.link_part('mcp-approvals', outside)
        before = self.outside_tree(outside)
        result = self.run_launcher('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('辿らずにスキップします', result.stdout)
        self.assertEqual(self.outside_tree(outside), before)

    def test_clean_record_position_link_or_dir(self):
        # 記録の位置が symlink ならリンクだけを消し、実体のディレクトリなら中身ごと残す（rm -f）。MCP と Claude の両方。
        records = {'mcp': self.store / self.project_name(), 'claude': self.claude_record()}
        for kind in ('link', 'dir'):
            for label, record in records.items():
                with self.subTest(kind=kind, record=label):
                    self.reset_store()
                    record.parent.mkdir(parents=True, exist_ok=True)
                    outside = self.make_outside(f'outside-{kind}-{label}')
                    if kind == 'link':
                        record.symlink_to(outside)
                    else:
                        (record / 'inner').mkdir(parents=True)
                        (record / 'inner' / 'data').write_text('data\n')
                    before = self.outside_tree(outside)
                    result = self.run_launcher('--clean', str(self.proj))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(self.outside_tree(outside), before)
                    if kind == 'link':
                        self.assertFalse(os.path.lexists(record))
                    else:
                        self.assertEqual((record / 'inner' / 'data').read_text(), 'data\n')

    # --- 記録か置き場の途中が symlink のとき、先を使わない ------------------------

    RECORD_NOTICE = 'が symlink なので使わず、未承認として扱います。'
    STEP_ERROR = 'ERROR: 承認の記録の置き場の途中（'
    LEFTOVER = 'v22 で使わなくなった記録が残っています'
    APPROVED = {'mcp': 'MCP監査ゲート: stdio 型サーバー承認済み', 'claude': 'Claude project 設定ゲート: 承認済み'}

    def use_project(self, *gates):
        """プロジェクトを、gates（mcp・claude）の設定だけを持つものにする。"""
        shutil.rmtree(self.proj / '.claude', ignore_errors=True)
        (self.proj / '.mcp.json').unlink(missing_ok=True)
        self.state['claude_preflight'] = {'stdout': claude_protocol()}
        if 'mcp' in gates:
            self.use_mcp()
        if 'claude' in gates:
            (self.proj / '.claude').mkdir()
            (self.proj / '.claude' / 'settings.json').write_text('{"hooks": {}}')
            self.state['claude_preflight'] = {'stdout': claude_protocol()}

    def record_path(self, which, store=None):
        store = store or self.store
        return store / self.project_name() if which == 'mcp' else store / 'claude-project' / f'{self.project_name()}.json'

    def record_text(self, which, check=False):
        """今の設定と一致する記録の中身。--check の Claude の分は、ホストの検査が出す hash で作る。"""
        if which == 'mcp':
            return MCP_RECORD_HASH
        value = HASH_A
        if check:
            result = subprocess.run([sys.executable, '-I', str(self.runner / 'claude-project-audit.py'), '--root', str(self.proj),
                                     'snapshot'], capture_output=True, text=True, check=True)
            value = json.loads(result.stdout)['hash']
        return '{"protocol_version":1,"hash":"%s"}\n' % value

    def fresh_outside(self):
        shutil.rmtree(self.root / 'outside', ignore_errors=True)
        return self.make_outside('outside')

    def put_record(self, path, kind, text, outside):
        """記録 path を、通常ファイルか、outside の中のファイルへの symlink（先が在る・無い）にする。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == 'file':
            path.write_text(text)
            return
        target = outside / f'record-{path.name}'
        if kind == 'link':
            target.write_text(text)
            target.chmod(0o644)
        path.symlink_to(target)

    def quiet_check(self):
        """--check が、承認の記録のほかの理由では WARN にならない土台にする。"""
        for name in ('packages.txt', 'requirements.txt', 'allowed-domains.txt'):
            (self.conf / name).write_text('')
        for name in ('hooks', 'skills', 'plugins', 'commands', 'agents', 'workflows', 'rules', 'output-styles', 'dev-mods', '.git'):
            (self.home / '.claude' / name).mkdir()
        for name in ('settings.json', 'CLAUDE.md', 'statusline.sh', '.claude.json'):
            (self.home / '.claude' / name).write_text('')
        self.state['image_exists'] = False

    def run_out(self, *args, **kwargs):
        result = self.run_launcher(*args, **kwargs)
        return result, result.stdout + result.stderr

    def test_check_reports_symlinked_record_as_unapproved(self):
        self.quiet_check()
        for which in ('mcp', 'claude'):
            for kind in ('file', 'link', 'dangling'):
                with self.subTest(which=which, kind=kind):
                    self.use_project(which)
                    self.reset_store()
                    outside = self.fresh_outside()
                    self.put_record(self.record_path(which), kind, self.record_text(which, check=True), outside)
                    before = self.outside_tree(outside)
                    result, out = self.run_out('--check', str(self.proj))
                    self.assertEqual(result.returncode, 0, out)
                    if kind == 'file':    # 土台の確かめ: 通常ファイルなら承認済みで、ほかの WARN も無い
                        self.assertIn(self.APPROVED[which], out)
                        self.assertIn('→ 結果: PASS', out)
                    else:
                        self.assertIn(self.RECORD_NOTICE, out)
                        self.assertNotIn(self.APPROVED[which], out)
                        self.assertIn('→ 結果: WARN', out)
                    self.assertEqual(self.outside_tree(outside), before)

    def test_symlinked_record_is_reported_when_unused(self):
        self.quiet_check()
        self.use_project()
        for which in ('mcp', 'claude'):
            for kind in ('link', 'dangling'):
                for mode, args in (('launch', ()), ('check', ('--check',))):
                    with self.subTest(which=which, kind=kind, mode=mode):
                        self.reset_store()
                        outside = self.fresh_outside()
                        self.put_record(self.record_path(which), kind, self.record_text(which), outside)
                        before = self.outside_tree(outside)
                        result, out = self.run_out(*args, str(self.proj))
                        self.assertEqual(result.returncode, 0, out)
                        self.assertIn(self.RECORD_NOTICE, out)
                        if mode == 'launch':
                            self.assertEqual(len(self.main_runs()), 1, out)
                        else:
                            self.assertIn('→ 結果: WARN', out)
                        self.assertEqual(self.outside_tree(outside), before)

    def test_symlinked_record_without_tty(self):
        for which in ('mcp', 'claude'):
            for kind in ('link', 'dangling'):
                for args in ((), ('-b',)):
                    with self.subTest(which=which, kind=kind, args=args):
                        self.use_project(which)
                        self.reset_store()
                        outside = self.fresh_outside()
                        self.put_record(self.record_path(which), kind, self.record_text(which), outside)
                        before = self.outside_tree(outside)
                        result, out = self.run_out(*args, str(self.proj))
                        if which == 'claude':
                            self.assertEqual(result.returncode, 1, out)
                            self.assertIn('対話可能な TTY がないため project 設定を確認できません', out)
                            self.assertEqual(self.main_runs(), [])
                        else:
                            self.assertEqual(result.returncode, 0, out)
                            self.assertEqual(self.main_runs()[0]['env']['MCP_APPROVAL_FILE'], '')
                        self.assertIn(self.RECORD_NOTICE, out)
                        self.assertEqual(self.outside_tree(outside), before)

    def test_approval_replaces_symlinked_record(self):
        for which in ('mcp', 'claude'):
            for kind in ('link', 'dangling'):
                for args in ((), ('-b',)):
                    with self.subTest(which=which, kind=kind, args=args):
                        self.use_project(which)
                        self.reset_store()
                        outside = self.fresh_outside()
                        record, expected = self.record_path(which), self.record_text(which)
                        self.put_record(record, kind, expected, outside)
                        before = self.outside_tree(outside)
                        result, out = self.run_out(*args, str(self.proj), tty=True, answer='y')
                        self.assertEqual(result.returncode, 0, out)
                        self.assertFalse(record.is_symlink())
                        self.assertEqual(record.read_text(), expected)
                        self.assertEqual(self.outside_tree(outside), before)

    def put_step(self, part, kind, outside):
        """置き場の途中の段 part を、outside への symlink か、先の無い symlink か、通常ファイルにして、そのパスを返す。"""
        self.reset_store()
        self.store.parent.mkdir(parents=True, exist_ok=True)
        step = self.store
        if part == 'claude-project':
            self.store.mkdir()
            step = self.store / part
        if kind == 'file':
            step.write_text('not a dir\n')
        else:
            step.symlink_to(outside if kind == 'link' else self.root / 'nowhere')
        return step

    def test_store_step_stops_before_the_prompt(self):
        for part in ('mcp-approvals', 'claude-project'):
            for kind in ('link', 'dangling', 'file'):
                for gates in (('mcp',), ('claude',), ()):
                    for args in ((), ('-b',)):
                        with self.subTest(part=part, kind=kind, gates=gates, args=args):
                            self.use_project(*gates)
                            outside = self.fresh_outside()
                            step = self.put_step(part, kind, outside)
                            before = self.outside_tree(outside)
                            result, out = self.run_out(*args, str(self.proj))
                            self.assertEqual(result.returncode, 1, out)
                            self.assertIn(f'{self.STEP_ERROR}{step}）が symlink か、ディレクトリではありません。', out)
                            self.assertNotIn('[y/N]', out)
                            self.assertEqual(self.main_runs(), [])
                            self.assertEqual(self.outside_tree(outside), before)
                            self.assertFalse((self.root / 'nowhere').exists())

    def test_check_reports_store_step_once(self):
        self.quiet_check()
        self.use_project('mcp', 'claude')
        texts = {which: self.record_text(which, check=True) for which in ('mcp', 'claude')}

        def put_records(form, stores):
            """stores（which → 置き場）に、一致する中身の記録を form（file・link）で置く。symlink の先は、outside とは別に置く。"""
            shutil.rmtree(self.root / 'targets', ignore_errors=True)
            (self.root / 'targets').mkdir()
            for which, store in stores.items():
                self.put_record(self.record_path(which, store), form, texts[which], self.root / 'targets')

        with self.subTest(case='土台の確かめ: 途中が正しければ、どちらも承認済み'):
            self.reset_store()
            put_records('file', {'mcp': self.store, 'claude': self.store})
            result, out = self.run_out('--check', str(self.proj))
            self.assertEqual(result.returncode, 0, out)
            for text in self.APPROVED.values():
                self.assertIn(text, out)

        for part in ('mcp-approvals', 'claude-project'):
            for kind in ('link', 'dangling', 'file'):
                for form in ('file', 'link'):
                    for targets in ((str(self.proj),), ()):
                        with self.subTest(part=part, kind=kind, form=form, targets=len(targets)):
                            outside = self.fresh_outside()
                            step = self.put_step(part, kind, outside)
                            if part == 'claude-project':
                                stores = {'mcp': self.store}
                                if kind == 'link':
                                    stores['claude'] = self.store
                            else:
                                stores = {'mcp': outside, 'claude': outside} if kind == 'link' else {}
                                if kind == 'link':
                                    (outside / 'codex').mkdir()
                            put_records(form, stores)
                            before = self.outside_tree(outside)
                            result, out = self.run_out('--check', *targets)
                            self.assertEqual(result.returncode, 1, out)
                            self.assertEqual(out.count(self.STEP_ERROR), 1, out)
                            self.assertIn(f'{self.STEP_ERROR}{step}）', out)
                            self.assertIn('c3c が自分で使う場所: FAIL', out)
                            for text in self.APPROVED.values():
                                self.assertNotIn(text, out)
                            self.assertNotIn('が symlink なので使わず', out)
                            if part == 'mcp-approvals':
                                self.assertNotIn(self.LEFTOVER, out)
                            self.assertEqual(self.outside_tree(outside), before)

    def test_store_without_search_permission_stops(self):
        # 入れないディレクトリの中の名前は、-L も -e も偽になる。「まだ無い」と読まずに止める。一致する記録が在っても、
        # 承認済みとは言わない。
        if os.geteuid() == 0:
            self.skipTest('root は許可によらず入れる')
        self.quiet_check()
        self.use_project('mcp', 'claude')
        texts = {which: self.record_text(which, check=True) for which in ('mcp', 'claude')}
        needle = f"ERROR: 承認の記録の置き場（{self.store / 'claude-project'}）の中を確かめられません。"
        for part in ('state', 'mcp-approvals', 'claude-project'):
            for form in ('file', 'link'):
                for args in ((), ('-b',), ('--check', str(self.proj)), ('--check',)):
                    if part == 'state' and args[:1] != ('--check',):
                        continue    # 起動は、台帳に書く前に、置き場の許可を 700 に直す
                    with self.subTest(part=part, form=form, args=args):
                        self.reset_store()
                        (self.store / 'claude-project').mkdir(parents=True)
                        shutil.rmtree(self.root / 'targets', ignore_errors=True)
                        (self.root / 'targets').mkdir()
                        for which, text in texts.items():
                            self.put_record(self.record_path(which), form, text, self.root / 'targets')
                        place = {'state': self.store.parent, 'mcp-approvals': self.store}.get(part, self.store / part)
                        place.chmod(0o600)
                        try:
                            result, out = self.run_out(*(args if '--check' in args else (*args, str(self.proj))))
                        finally:
                            place.chmod(0o700)
                        self.assertEqual(result.returncode, 1, out)
                        self.assertEqual(out.count(needle), 1, out)
                        self.assertNotIn('[y/N]', out)
                        self.assertEqual(self.main_runs(), [])
                        for text in self.APPROVED.values():
                            self.assertNotIn(text, out)
                        self.assertNotIn(self.RECORD_NOTICE, out)
                        if '--check' in args:
                            self.assertIn('c3c が自分で使う場所: FAIL', out)

    def test_store_behind_symlinked_state(self):
        # state（~/.local/state/c3c）そのものの symlink は使える。先へ行く途中に入れなければ、先が在っても無くても止める。
        # 途中に入れて、先が無いだけなら、「まだ無い」と読む。
        if os.geteuid() == 0:
            self.skipTest('root は許可によらず入れる')
        self.quiet_check()
        self.use_project()
        state = self.store.parent
        needle = f"ERROR: 承認の記録の置き場（{self.store / 'claude-project'}）の中を確かめられません。"
        for case, target, mode, stops in (
            ('入れない・先が在る', 'private/state', 0o600, True),
            ('入れない・先が無い', 'private/nowhere', 0o600, True),
            ('入れない・.. で出た先が在る', 'private/../state', 0o600, True),
            ('入れる・先が在る', 'private/state', 0o700, False),
            ('入れる・.. で出た先が在る', 'private/../state', 0o700, False),
            ('入れる・先が無い', 'private/nowhere', 0o700, False),
        ):
            for args in ((), ('-b',), ('--check', str(self.proj)), ('--check',)):
                with self.subTest(case=case, args=args):
                    self.reset_store()
                    if state.is_symlink():
                        state.unlink()
                    shutil.rmtree(state, ignore_errors=True)
                    state.parent.mkdir(parents=True, exist_ok=True)
                    base = self.root / 'moved'
                    shutil.rmtree(base, ignore_errors=True)
                    for path in ('private/state', 'state'):
                        (base / path / 'mcp-approvals' / 'claude-project').mkdir(parents=True)
                    state.symlink_to(base / target)
                    (base / 'private').chmod(mode)
                    try:
                        result, out = self.run_out(*(args if '--check' in args else (*args, str(self.proj))))
                    finally:
                        (base / 'private').chmod(0o700)
                        state.unlink()
                    self.assertEqual(out.count(needle), int(stops), out)
                    self.assertEqual(result.returncode, int(stops), out)
                    self.assertEqual(len(self.main_runs()), int(not stops and '--check' not in args), out)
                    if '--check' in args:
                        self.assertEqual('c3c が自分で使う場所: FAIL' in out, stops, out)

    def test_check_reports_leftover_codex_record(self):
        # mcp-approvals が実体のディレクトリなら、v21 までの codex は、種類によらず 1 行で知らせる。
        for claude_step in (None, 'file'):
            for kind in ('dir', 'link', 'dangling'):
                with self.subTest(claude_step=claude_step, kind=kind):
                    outside = self.fresh_outside()
                    if claude_step:
                        self.put_step('claude-project', claude_step, outside)
                    else:
                        self.reset_store()
                        self.store.mkdir(parents=True)
                    codex = self.store / 'codex'
                    if kind == 'dir':
                        codex.mkdir()
                    else:
                        codex.symlink_to(outside if kind == 'link' else self.root / 'nowhere')
                    result, out = self.run_out('--check')
                    self.assertEqual(out.count(self.LEFTOVER), 1, out)
                    if claude_step:
                        self.assertEqual(result.returncode, 1, out)


class CheckTests(ClaudeProjectLaunchCase):
    def check(self):
        return self.run_launcher('--check', str(self.proj))

    def test_no_targets_is_ok(self):
        shutil.rmtree(self.proj / '.claude')
        result = self.check()
        self.assertIn('[OK]   Claude project 設定ゲート: 対象なし', result.stdout)
        self.assertEqual(self.compose_calls(), [])

    def test_unapproved_is_info_and_writes_nothing(self):
        before = self.snapshot(self.home)
        result = self.check()
        self.assertIn('[INFO] Claude project 設定ゲート: 未承認または変更あり', result.stdout)
        self.assertEqual(self.compose_calls(), [])
        self.assertEqual(self.snapshot(self.home), before)

    def test_approved_matching_host_view_is_ok(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('audit', str(self.runner / 'claude-project-audit.py'))
        audit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(audit)
        self.approve_claude(audit.snapshot(str(self.proj))['hash'])
        result = self.check()
        self.assertIn('[OK]   Claude project 設定ゲート: 承認済み', result.stdout)

    def test_plugin_setting_is_fail_for_migration(self):
        (self.proj / '.claude' / 'settings.json').write_text('{"enabledPlugins": {"x@y": true}}')
        result = self.check()
        self.assertIn('[FAIL]', result.stdout)
        self.assertIn('enabledPlugins', result.stdout)
        self.assertNotEqual(result.returncode, 0)

    def test_outward_or_dangling_skills_symlink_is_fail(self):
        # #175 (b): .claude/skills/<name> が proj の外を指す、または解決できない symlink なら、--check は
        # ホストの実 helper の判定不能を [FAIL] で知らせる。helper 単体の検査は test_claude_project_audit.py にある。
        outside = self.root / 'outside-skill'
        outside.mkdir()
        skills = self.proj / '.claude' / 'skills'
        skills.mkdir()
        for name, target in (('outward', outside), ('dangling', self.root / 'missing-skill')):
            with self.subTest(name=name):
                link = skills / name
                link.symlink_to(target)
                try:
                    result = self.check()
                finally:
                    link.unlink()
                self.assertIn('[FAIL] Claude project 設定ゲート: 起動時に止まります', result.stdout)
                self.assertIn('判定できません', result.stdout)
                self.assertNotEqual(result.returncode, 0)

    def test_headers_helper_is_fail(self):
        # #175 (c): .mcp.json の http 型サーバーに headersHelper があれば、--check は [FAIL] を出す。
        (self.proj / '.mcp.json').write_text(json.dumps(
            {'mcpServers': {'remote': {'type': 'http', 'url': 'https://example.invalid', 'headersHelper': '/bin/x'}}}))
        result = self.check()
        self.assertIn('[FAIL] Claude project 設定ゲート: 起動時に止まります', result.stdout)
        self.assertIn('headersHelper', result.stdout)
        self.assertNotEqual(result.returncode, 0)

    def test_check_strips_control_characters_from_helper_stderr(self):
        # #175 (d): --check は helper の stderr を tr -d で除いてから [FAIL] の行に出す（c3c の --check 経路）。
        # 本物の helper は自分で除くので、runner のコピーを、制御文字を出して rc 1 で終わる stub に差し替える。
        (self.runner / 'claude-project-audit.py').write_text(
            'import sys\nsys.stderr.write("ERROR: \\x1b[2Jfake\\x07\\n")\nsys.exit(1)\n')
        result = self.check()
        self.assertIn('[FAIL] Claude project 設定ゲート: 起動時に止まります（ホストでの参考判定）: ERROR: [2Jfake', result.stdout)
        self.assertNotIn('\x1b', result.stdout)
        self.assertNotIn('\x07', result.stdout)
        self.assertNotEqual(result.returncode, 0)

    def test_old_image_label_is_fail_with_rebuild_hint(self):
        self.state['claude_label'] = ''
        result = self.check()
        self.assertIn('[FAIL] Claude project 設定ゲート: イメージが未対応', result.stdout)
        self.assertIn('-b', result.stdout)
        self.assertNotEqual(result.returncode, 0)


class LedgerCleanSignalTests(ClaudeProjectLaunchCase):
    """--clean <dir> の起動台帳の書き換え（clean_project()）の途中の信号（#306。#301 と同じ形）。"""

    def ledger(self):
        return self.home / '.local/state/c3c/projects'

    def write_ledger(self):
        """対象とほかの 1 行を持つ 600 の台帳を置き、--clean の後に残るべき中身を返す。"""
        ledger = self.ledger()
        ledger.parent.mkdir(parents=True, exist_ok=True)
        other = str(self.root / 'other project') + '\n'
        ledger.write_text(other + str(self.proj) + '\n')
        ledger.chmod(0o600)
        return other

    def signal_group_in_ledger_mktemp(self, signame):
        """引数が <台帳>.tmp.XXXXXX の mktemp のときだけ、本物の mktemp で一時ファイルを作り、自分では signame を
        無視にしてから自分のプロセスグループ（launcher を含む。run_launcher は start_new_session で launcher を
        グループの先頭にする）へ signame を送り、作った名前を出す mktemp を置く（一時ファイルを作ってから名前を
        変数に入れるまでの間に信号が届く場面）。PATH に足す値を返す。"""
        real = shlex.quote(shutil.which('mktemp'))
        fake_bin = self.root / ('fake-ledger-mktemp-' + signame)
        fake_bin.mkdir(exist_ok=True)
        fake = fake_bin / 'mktemp'
        fake.write_text('#!/bin/sh\n'
                        f'[ "$*" = {shlex.quote(str(self.ledger()) + ".tmp.XXXXXX")} ] || exec {real} "$@"\n'
                        f'f=$({real} "$@") || exit 1\n'
                        f"trap '' {signame}\n"
                        f'kill -s {signame} 0\n'
                        "printf '%s\\n' \"$f\"\n")
        fake.chmod(0o755)
        return str(fake_bin) + ':' + self.env['PATH']

    def prune_calls(self):
        return [c for c in self.calls if c['args'][:2] == ['image', 'prune']]

    def test_ledger_rewrite_survives_group_signal(self):
        # 書き換えの途中（一時ファイルを作った直後）で launcher のグループに HUP・TERM・INT が届いても、台帳の
        # 書き換えは終わり（対象の行だけが消え、600 のまま）、一時ファイルは残らず、その後のイメージの整理へ進まない。
        # INT は本体の trap 'exit 1' INT が書き終えた後に rc 1 で止める。HUP・TERM でも本体は mv が終わった後に
        # 129・143 で終わる（#309）。順は mv の直後の launcher の状態で見る（run_launcher は subshell が受け継いだ
        # 出力のパイプが閉じるまで待つので、rc だけでは順が分からない。#305）。
        bits = {'HUP': 1 << 0, 'INT': 1 << 1, 'TERM': 1 << 14}
        # 親から monitor（SHELLOPTS）を受け継いでも同じ（c3c は冒頭で monitor を切る。#299）。
        ledger = self.ledger()
        for inherited, sig in itertools.product(({}, {'SHELLOPTS': 'monitor'}), ('HUP', 'TERM', 'INT')):
            with self.subTest(inherited=inherited, sig=sig):
                if self.own_sigign() & bits[sig]:
                    # nohup の下などで試験のプロセスが既に無視していると、launcher も受け継いで止まらない
                    self.skipTest(f'試験のプロセスが {sig} を無視している（受け継ぐと launcher が止まらない）')
                for left in ledger.parent.glob('projects.tmp.*'):
                    left.unlink()
                expected = self.write_ledger()
                mv_dir, state = self.record_launcher_alive_after_mv(match_dest=str(ledger))
                path = mv_dir + ':' + self.signal_group_in_ledger_mktemp(sig)
                result = self.run_launcher('--clean', str(self.proj), env_extra={'PATH': path, **inherited})
                # 先に一時ファイルを見る（直す前の失敗が、残ったことで出るように）
                self.assertEqual(list(ledger.parent.glob('projects.tmp.*')), [], result.stderr)
                self.assertEqual(ledger.read_text(), expected)
                self.assertEqual(stat.S_IMODE(ledger.stat().st_mode), 0o600)
                self.assertEqual(self.prune_calls(), [])
                self.assertEqual(state.read_text().split(), ['alive'], result.stderr)
                self.assertEqual(result.returncode, {'HUP': 129, 'TERM': 143, 'INT': 1}[sig], result.stderr)

    def test_hup_term_restored_after_ledger_rewrite(self):
        # #309: 書き換えの後（podman image prune の途中）の HUP・TERM では、今までどおり launcher がすぐ死ぬ
        # （書き換えの間だけ掛けた trap を戻した）。
        bits = {'HUP': 1 << 0, 'TERM': 1 << 14}
        for sig in ('HUP', 'TERM'):
            with self.subTest(sig=sig):
                if self.own_sigign() & bits[sig]:
                    self.skipTest(f'試験のプロセスが {sig} を無視している（受け継ぐと launcher が止まらない）')
                expected = self.write_ledger()
                wrapper = self.signal_group_in('podman', 'image prune', sig)
                result = self.run_launcher('--clean', str(self.proj),
                                           env_extra={'PATH': wrapper + ':' + self.env['PATH']})
                self.assertEqual(self.ledger().read_text(), expected)
                self.assertEqual(result.returncode, -getattr(signal, 'SIG' + sig), result.stderr)

    def test_hup_term_traps_from_before_launch_are_not_inherited(self):
        # #309: 起動の前（BASH_ENV など）に掛かっていた HUP・TERM の trap は受け継がず、冒頭で既定に戻す（INT と同じく
        # c3c が自分の信号の扱いを決める）。書き換えの前（podman rmi の途中）に届いても、その trap は動かずに死ぬ。
        bits = {'HUP': 1 << 0, 'TERM': 1 << 14}
        env_file = self.root / 'bash-env.sh'
        marker = self.root / 'inherited-trap-ran'
        env_file.write_text(f"trap 'echo HUP >> {shlex.quote(str(marker))}; exit 7' HUP\n"
                            f"trap 'echo TERM >> {shlex.quote(str(marker))}; exit 7' TERM\n")
        for sig in ('HUP', 'TERM'):
            with self.subTest(sig=sig):
                if self.own_sigign() & bits[sig]:
                    self.skipTest(f'試験のプロセスが {sig} を無視している（受け継ぐと launcher が止まらない）')
                marker.unlink(missing_ok=True)
                self.write_ledger()
                wrapper = self.signal_group_in('podman', 'rmi', sig)
                result = self.run_launcher('--clean', str(self.proj),
                                           env_extra={'PATH': wrapper + ':' + self.env['PATH'],
                                                      'BASH_ENV': str(env_file)})
                self.assertFalse(marker.exists(), result.stderr)
                self.assertEqual(result.returncode, -getattr(signal, 'SIG' + sig), result.stderr)

    def test_ledger_rewrite_does_not_leak_signal_ignore(self):
        # 書き換えの間の信号の無視は subshell の中だけ。書き換えた後のイメージの整理（fake podman の image prune）が、
        # 試験のプロセスより多く HUP・INT・TERM を無視していない（nohup の下でも誤らないよう、試験のプロセスと比べる）。
        expected = self.write_ledger()
        result = self.run_launcher('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.ledger().read_text(), expected)
        (prune,) = self.prune_calls()
        self.assertEqual(self.ignored_bits(prune['sigign']), self.ignored_bits(self.own_sigign()))


if __name__ == '__main__':
    unittest.main()
