"""tests/test-runtime.sh の流れと後始末を、偽の podman で確かめる（#380・#381・#396・#411）。

本物のコンテナもイメージも使わない。一時の checkout にスクリプトを写し、時間の上限を縮めて走らせ、偽の podman が
持つ状態（コンテナ・ネットワーク・イメージ）に何が残ったか、何を呼んだかを見る。
"""

import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import secrets
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest

TESTS = Path(__file__).resolve().parent
LIMITS = {'SHOW_LIMIT': 4, 'GROUP_LIMIT': 1, 'PODMAN_LIMIT': 4, 'CLEANUP_LIMIT': 20}
RUN_LIMIT = 40  # 1 回の実行を待つ上限（秒）
FILE_LIMIT = 4 << 20  # 1 つのファイルに書ける上限（バイト）
BUILT, USER, OTHER, PARENT = 'b' * 64, 'a' * 64, 'd' * 64, 'c' * 64
C1, C2 = '1' * 64, '2' * 64
PHASES = ('environment', 'build', 'mounts', 'control-before', 'protected', 'control-after')
LAYERS = 'ビルドの途中の層（名前の無いイメージ）は'
UNFINISHED = '終わらなかったビルドの'

# podman・provider・cp・rm・test-build.sh の代わり。呼ばれた名前で分ける。環境変数は env -i で消えるので、状態と記録と
# 決まり（rules.json）は $HOME の下に置く。決まりは、呼び出しの行に当たる正規表現と、そのとき走らせる Python の文で、
# 文が quit() しなければ、続けてふつうの答えを出す。@RUN@ は、実行の名前が分かった時に置き換わる。
FAKE = r'''#!@PYTHON@ -IS
import contextlib, fcntl, hashlib, json, os, re, shutil, signal, subprocess, sys, time

HOME = os.environ['HOME']
PROG, ARGS = os.path.basename(sys.argv[0]), sys.argv[1:]
CHECKOUT = ''
if PROG == 'test-build':
    CHECKOUT = os.path.dirname(os.path.realpath(ARGS.pop(0)))
LINE = ' '.join([PROG] + ARGS)
BUILT, USER, OTHER, PARENT = 'b' * 64, 'a' * 64, 'd' * 64, 'c' * 64
C1, C2 = '1' * 64, '2' * 64
PROJECT = 'label=io.podman.compose.project='


@contextlib.contextmanager
def state():
    with open(HOME + '/lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(HOME + '/state.json') as file:
            data = json.load(file)
        yield data
        with open(HOME + '/state.new', 'w') as file:
            json.dump(data, file)
        os.replace(HOME + '/state.new', HOME + '/state.json')


def record(name, value):
    with open(HOME + '/' + name, 'a') as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        file.write(json.dumps(value) + '\n')


def quit(rc):
    sys.stdout.flush()
    os._exit(rc)


def out(text):
    sys.stdout.buffer.write(text.encode())
    sys.stdout.buffer.flush()


def marker(name):
    open(HOME + '/' + name, 'w').close()


def wait_for(name):
    while not os.path.exists(HOME + '/' + name):
        time.sleep(0.02)


def full(name):
    return name if re.fullmatch('[0-9a-f]{64}', name) or ':' in name.rsplit('/', 1)[-1] else name + ':latest'


def add_container(name, project='', image='', id=None):
    with state() as data:
        data['containers'][id or os.urandom(32).hex()] = {'name': name, 'project': project, 'image': image}


def add_network(project, label=None):
    with state() as data:
        if not any(item['name'] == project + '_default' for item in data['networks'].values()):
            data['networks'][os.urandom(32).hex()] = {
                'name': project + '_default', 'project': project if label is None else label}


def add_image(id, name='', mark='', parent=''):
    """イメージを足す。在れば名前だけを足す。名前がほかのイメージに在れば、そちらから外す。"""
    with state() as data:
        for item in data['images'].values():
            if name and full(name) in item['names']:
                item['names'].remove(full(name))
        item = data['images'].setdefault(id, {'names': [], 'mark': mark, 'parent': parent})
        if name:
            item['names'].append(full(name))


def own_mark():
    with state() as data:
        return data['mark']


def fork_child(kind):
    """子なら真。親は、子の PID を残して先へ進む。"""
    pid = os.fork()
    if pid:
        record('children', [kind, pid])
    return not pid


def linger(name, project, after_term=False, wait=0.8, ready='', leader_gone=False):
    """同じプロセスグループに残る子。TERM では終わらず、wait 秒の後に、コンテナを足して終わる。"""
    got = []
    signal.signal(signal.SIGTERM, lambda *_: got.append(1))
    leader = os.getpgrp()
    if not fork_child('linger'):
        return
    while leader_gone:
        try:
            os.kill(leader, 0)
            time.sleep(0.01)
        except ProcessLookupError:
            time.sleep(0.1)
            break
    if ready:
        marker(ready)
    while after_term and not got:
        time.sleep(0.01)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        time.sleep(0.02)
    if name:
        add_container(name, project)
    record('calls', {'prog': 'linger', 'args': [], 'env': {}})
    os._exit(0)


def hang(name, project):
    """合図を待つ。TERM で親は 0 で終わり、子は、その 0.8 秒後にコンテナを足す。"""
    linger(name, project, after_term=True, ready='child-ready')
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    wait_for('child-ready')
    marker('ready')
    while True:
        time.sleep(1)


def hold():
    """別のセッションの子が、標準出力を 60 秒持ち続ける。"""
    if fork_child('hold'):
        os.setsid()
        time.sleep(60)
        os._exit(0)


def ignore_term(seconds):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(seconds)


def find(items, ref):
    for id, item in items.items():
        if ref in (id, item.get('name')) or full(ref) in item.get('names', []):
            return id
    return None


def option(name):
    return ARGS[ARGS.index(name) + 1]


# 名前を持つ引数か環境変数を初めて見た時に、状態の @RUN@ を置き換える
RUN = ''
found = re.search('claude-runtime-[0-9]+-[0-9]+(?:-[0-9a-f]{16})?', ' '.join(
    ARGS + [os.environ.get('TEST_IMAGE', ''), os.environ.get('TEST_COMPOSE_PROJECT', '')]))
with state() as data:
    if found and not data['run']:
        data['run'] = found.group()
        for key in ('containers', 'networks', 'images'):
            data[key] = json.loads(json.dumps(data[key]).replace('@RUN@', data['run']))
    RUN = data['run']
MOUNTS = RUN + '-mounts'
ALIAS = 'localhost/' + MOUNTS + '_claude-auth-workspace:latest'
call = {'prog': PROG, 'args': ARGS, 'checkout': CHECKOUT, 'env': {
    key: os.environ[key] for key in ('CONTAINER_HOST', 'TMPDIR', 'TEST_IMAGE', 'TEST_LOG_DIR', 'TEST_COMPOSE_PROJECT',
                                'PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT')
    if key in os.environ}}
for item in ARGS:
    if item.endswith('/compose.runtime.json'):
        with open(item) as file:
            call['config'] = json.load(file)
record('calls', call)

with open(HOME + '/rules.json') as file:
    rules = json.load(file)
for index, (pattern, code, first, last) in enumerate(rules):
    if re.search(pattern, LINE):
        with state() as data:
            count = data['counts'][str(index)] = data['counts'].get(str(index), 0) + 1
        if first <= count <= (last or count):
            exec(code)

if PROG in ('cp', 'rm'):
    os.execv(shutil.which(PROG, path='/usr/bin:/bin'), [PROG] + ARGS)
if PROG == 'podman-compose':
    out('usage: podman-compose [--in-pod in_pod]\n')
    quit(0)
if PROG == 'test-build':
    if ARGS == ['--build-only']:
        add_image(BUILT, os.environ['TEST_IMAGE'], hashlib.sha256(CHECKOUT.encode()).hexdigest())
        quit(0)
    if ARGS == ['--config-ro-only']:  # 別名とネットワークを残して終わる
        project = os.environ['TEST_COMPOSE_PROJECT']
        add_image(os.environ['TEST_IMAGE'], 'localhost/' + project + '_claude-auth-workspace')
        add_network(project)
        quit(0)
    quit(99)

if ARGS == ['info'] or ARGS == ['compose', 'version']:
    quit(0)
if ARGS == ['info', '--format', '{{.Host.Security.Rootless}}']:
    out('true\n')
    quit(0)
if ARGS[0] == 'compose' and 'run' in ARGS:
    project, name = option('-p'), option('--name')
    add_network(project)
    if name.endswith('-protected'):
        out('RUNTIME_PROBE_OK\n')
    quit(0)
if ARGS[1:2] == ['exists'] and len(ARGS) == 3 and ARGS[0] in ('container', 'network', 'image'):
    with state() as data:
        rc = 0 if find(data[ARGS[0] + 's'], ARGS[2]) else 1
    quit(rc)
if ARGS[:4] == ['ps', '-aq', '--no-trunc', '--filter'] and ARGS[4].startswith(PROJECT) and len(ARGS) == 5:
    with state() as data:
        ids = [id for id, item in data['containers'].items() if item['project'] == ARGS[4][len(PROJECT):]]
    out(''.join(id + '\n' for id in ids))
    quit(0)
FORMATS = {
    ('container', '{{.Id}} {{index .Config.Labels "io.podman.compose.project"}}'): 'project',
    ('network', '{{.ID}} {{index .Labels "io.podman.compose.project"}}'): 'project',
    ('image', '{{.Id}} {{index .Labels "io.c3c.test-checkout"}}'): 'mark', ('image', '{{.Id}}'): None}
if ARGS[1:3] == ['inspect', '--format'] and (ARGS[0], ARGS[3]) in FORMATS:
    key = FORMATS[ARGS[0], ARGS[3]]
    with state() as data:
        items = data[ARGS[0] + 's']
        id = find(items, ARGS[-1])
        answer = id and (id if key is None else id + ' ' + items[id][key])
    if not id:
        quit(125)
    out(answer + '\n')
    quit(0)
if ARGS[:3] == ['rm', '-f', '--ignore'] and len(ARGS) == 4:
    with state() as data:
        data['containers'].pop(find(data['containers'], ARGS[3]), None)
    quit(0)
if ARGS[:2] == ['network', 'rm'] and len(ARGS) == 3:
    with state() as data:
        rc = 0 if data['networks'].pop(find(data['networks'], ARGS[2]), None) else 1
    quit(rc)
if ARGS[0] == 'untag':  # 名前を渡さなければ、全部外す
    with state() as data:
        item = data['images'][find(data['images'], ARGS[1])]
        item['names'] = [name for name in item['names'] if ARGS[2:] and name not in map(full, ARGS[2:])]
    quit(0)
if ARGS[0] == 'rmi':
    rc = 0
    with state() as data:
        images = data['images']
        id = find(images, ARGS[-1])
        if not id:
            rc = 1
        elif len(images[id]['names']) > 1:
            images[id]['names'].remove(full(ARGS[-1]))
        elif any(item['image'] == id for item in data['containers'].values()):
            rc = 2
        else:
            parent = images.pop(id)['parent']
            if '--no-prune' not in ARGS and parent and not images[parent]['names']:
                del images[parent]
    quit(rc)
print('知らない呼び出し: ' + LINE, file=sys.stderr)
quit(99)
'''

# 画面を待った時間を測るための包み。to_screen の timeout と、wait_viewer の sleep だけを数える（wait_group は 0.2）。
TIMEOUT_WRAPPER = r'''#!/bin/bash
if [[ "$1" != --signal=KILL || ( "$3" != printf && "$3" != cat ) ]]; then exec /usr/bin/timeout "$@"; fi
read -r begin _ < /proc/uptime
/usr/bin/timeout "$@"; rc=$?
read -r end _ < /proc/uptime
echo "$((10#${end/./} - 10#${begin/./}))" >> "$HOME/waits"
exit "$rc"
'''
SLEEP_WRAPPER = r'''#!/bin/bash
if [[ "$1" == 0.?? ]]; then echo "$((10#${1#0.}))" >> "$HOME/waits"; fi
exec /usr/bin/sleep "$@"
'''


def stat_fields(pid):
    """(状態, 親, グループ, セッション, …)。読めなければ None。"""
    try:
        return Path(f'/proc/{pid}/stat').read_text(encoding='utf-8', errors='replace').rpartition(') ')[2].split()
    except OSError:
        return None


def command_line(pid):
    try:
        return Path(f'/proc/{pid}/cmdline').read_bytes().replace(b'\0', b' ').decode('utf-8', 'replace')
    except OSError:
        return ''


def session_members(session):
    for path in Path('/proc').glob('[0-9]*'):
        fields = stat_fields(path.name)
        if fields and fields[0] not in 'ZX' and fields[3] == str(session):
            yield int(path.name)


class World:
    """1 回の実行の置き場。"""

    def __init__(self, case, checkout='checkout'):
        self.case = case
        self.base = Path(os.path.realpath(tempfile.mkdtemp()))
        case.addCleanup(self.remove, self.base)
        case.assertNotIn('\n', str(self.base), '名前に改行の入った一時ディレクトリでは試験できない')
        self.home, self.bin = self.base / 'home', self.base / 'bin'
        self.home.mkdir()
        self.bin.mkdir()
        self.checkout = self.make_checkout(checkout)
        self.results = self.base / 'results'
        self.nonce = secrets.token_hex(8)
        self.root = self.base / ('claude-runtime.' + self.nonce)
        self.rules = []
        self.state = {'run': '', 'counts': {}, 'containers': {}, 'networks': {}, 'images': {},
                      'mark': hashlib.sha256(os.fsencode(self.checkout)).hexdigest()}
        self.fake('podman')
        self.fake('podman-compose')
        self.script('od', f'#!/bin/sh\necho " {self.nonce}"\n')
        for name in ('curl', 'jq'):
            self.script(name, '#!/bin/sh\nexit 0\n')
        self.process = None

    @staticmethod
    def remove(path):
        if path.is_dir():
            subprocess.run(['chmod', '-R', 'u+rwX', '--', path], check=False, stderr=subprocess.DEVNULL)
            shutil.rmtree(path, ignore_errors=True)

    def script(self, name, text):
        path = self.bin / name
        path.write_text(text, encoding='utf-8')
        path.chmod(0o755)
        return path

    def fake(self, name):
        return self.script(name, FAKE.replace('@PYTHON@', sys.executable))

    def make_checkout(self, name):
        checkout = self.base / name
        (checkout / 'tests').mkdir(parents=True)
        shutil.copy(TESTS / 'runtime-probe.py', checkout / 'tests')
        text = (TESTS / 'test-runtime.sh').read_text(encoding='utf-8')
        for limit, value in LIMITS.items():
            text, count = re.subn(rf'^{limit}=[0-9]+$', f'{limit}={value}', text, flags=re.M)
            self.case.assertEqual(count, 1, limit)
        # 仮の置き場は、この試験の置き場の中に作らせる（終わりに、共有の /tmp の名前を消さない）
        line = 'candidate="/tmp/claude-runtime.$nonce"\n'
        self.case.assertEqual(text.count(line), 1)
        text = text.replace(line, f'candidate={shlex.quote(str(self.base))}/claude-runtime.$nonce\n')
        (checkout / 'tests' / 'test-runtime.sh').write_text(text, encoding='utf-8')
        tool = self.fake('test-build')
        (checkout / 'test-build.sh').write_text(f'#!/bin/bash\nexec {shlex.quote(str(tool))} "$0" "$@"\n', encoding='utf-8')
        return checkout

    def rule(self, pattern, code, first=1, last=None):
        self.rules.append([pattern, code, first, last])

    def image(self, id, *names, mark=''):
        self.state['images'][id] = {'names': list(names), 'mark': mark, 'parent': ''}

    def container(self, id, name, project='', image=''):
        self.state['containers'][id] = {'name': name, 'project': project, 'image': image}

    def start(self, *argv, stdout=None, stderr=None, env=()):
        for name, value in (('state.json', self.state), ('rules.json', self.rules)):
            (self.home / name).write_text(json.dumps(value), encoding='utf-8')
        (self.home / 'calls').touch()
        env = {'HOME': str(self.home), 'PATH': f'{self.bin}:/usr/local/bin:/usr/bin:/bin', 'LC_ALL': 'C.UTF-8',
               'CONTAINER_HOST': 'unix:///nonexistent', 'RUNTIME_RESULTS_DIR': str(self.results), **dict(env)}

        def prepare():
            # /dev/full を読み続けるような退行で、仮の置き場を埋めない
            resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))
            # 並べて走らせる道具は合図を止めていて、そのままだと trap できない
            for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                signal.signal(number, signal.SIG_DFL)
            signal.pthread_sigmask(signal.SIG_SETMASK, [])

        self.began = time.monotonic()
        with open(self.base / 'screen', 'wb') as screen:
            self.process = subprocess.Popen(
                ['bash', 'tests/test-runtime.sh', *argv], cwd=self.checkout, env=env, start_new_session=True,
                stdin=subprocess.DEVNULL, stdout=screen if stdout is None else stdout,
                stderr=screen if stderr is None else stderr,
                preexec_fn=prepare)
        self.case.addCleanup(self.stop)
        return self

    def children(self, kind):
        path = self.home / 'children'
        lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
        return [pid for found, pid in map(json.loads, lines)
                if found == kind and str(self.bin) in command_line(pid)]

    def stop(self):
        """自分が起動したものだけを止める。"""
        if self.process.poll() is None:
            for pid in session_members(self.process.pid):
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
        self.process.wait()
        for pid in self.children('hold') + self.children('linger'):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)

    def finish(self):
        """終わるのを待ち、裏の子が終わってから、残った状態を読む。"""
        try:
            self.rc = self.process.wait(RUN_LIMIT)
        except subprocess.TimeoutExpired:
            self.stop()
            self.case.fail(f'{RUN_LIMIT} 秒で終わらない\n{self.screen()}')
        self.took = time.monotonic() - self.began
        limit = time.monotonic() + 5
        while self.children('linger') and time.monotonic() < limit:
            time.sleep(0.02)
        self.left = json.loads((self.home / 'state.json').read_text(encoding='utf-8'))
        self.run = self.left['run']
        self.calls = [json.loads(line) for line in (self.home / 'calls').read_text(encoding='utf-8').splitlines()]
        path = self.results / 'summary.md'
        self.summary = path.read_text(encoding='utf-8') if path.is_file() else ''
        return self

    def go(self, *argv, **options):
        return self.start(*argv, **options).finish()

    def screen(self):
        return (self.base / 'screen').read_text(encoding='utf-8', errors='replace')

    def wait_until(self, what, ready):
        limit = time.monotonic() + RUN_LIMIT / 2
        while not ready():
            if time.monotonic() > limit or self.process.poll() is not None:
                self.case.fail(f'{what} にならない\n{self.screen()}')
            time.sleep(0.02)

    def wait_marker(self, name='ready'):
        self.wait_until(name, (self.home / name).exists)

    def wait_command(self, *words):
        """スクリプトが、words を全部含むコマンドを走らせるまで待つ。"""
        self.wait_until(' '.join(words), lambda: any(
            all(word in line for word in words) for line in map(command_line, session_members(self.process.pid))))

    # 結果の読み方
    def podman(self, *start):
        """start で始まる podman の呼び出しの引数。"""
        return [call['args'] for call in self.calls
                if call['prog'] == 'podman' and call['args'][:len(start)] == list(start)]

    def removals(self):
        return [args for args in self.podman()
                if args[0] in ('rm', 'rmi', 'untag') or args[:2] == ['network', 'rm']]

    def changes(self):
        """podman の状態を変える呼び出し。"""
        return (self.removals() + [call['args'] for call in self.calls if call['prog'] == 'test-build']
                + [args for args in self.podman('compose') if 'run' in args])

    def outcome(self, phase):
        found = re.search(rf'^\| {phase} \| (.*) \|$', self.summary, re.M)
        return found.group(1) if found else None

    def names(self, kind):
        return sorted(item['name'] for item in self.left[kind].values())

    def tags(self):
        return {id: item['names'] for id, item in self.left['images'].items()}


@contextlib.contextmanager
def full_pipe():
    """読まれない、満杯の pipe。(書く側, 満杯にする関数, 読む側) を返す。"""
    read_end, write_end = os.pipe()
    fcntl.fcntl(write_end, fcntl.F_SETPIPE_SZ, 4096)
    # 開き直した口だけを、待たない書き込みにする（書く側をそうすると、スクリプトの書き込みも待たなくなる）
    filler = os.open(f'/proc/self/fd/{write_end}', os.O_WRONLY | os.O_NONBLOCK)

    def fill():
        for size in (4096, 1):
            with contextlib.suppress(BlockingIOError):
                while True:
                    os.write(filler, b'.' * size)

    try:
        yield write_end, fill, read_end
    finally:
        for descriptor in (read_end, write_end, filler):
            os.close(descriptor)


class RuntimeCase(unittest.TestCase):
    def assert_result(self, world, rc, cleanup):
        """終了コードと、サマリに書いた終了コードと、後始末の結果。"""
        shown = f'{world.screen()}\n--- summary\n{world.summary}'
        self.assertEqual(world.rc, rc, shown)
        self.assertIn(f'- 終了コード: {rc}\n', world.summary, shown)
        self.assertRegex(world.summary, rf'(?m)^- 後始末の終了コード: {cleanup}', shown)
        for args in world.podman('untag'):
            self.assertEqual(len(args), 3, args)

    def assert_gone(self, world, images=None, containers=()):
        """この実行のものが全部消え、images と containers だけが残った。"""
        self.assertEqual(world.tags(), images or {}, world.screen())
        self.assertEqual(sorted(world.left['containers']), sorted(containers), world.screen())
        self.assertEqual(world.names('networks'), [], world.screen())
        self.assertFalse(os.path.lexists(world.root))

    def assert_left(self, world, *names):
        """サマリに、names のそれぞれを含む「残った」の行が在る。"""
        lines = re.findall(r'^  - 残った: (.*)$', world.summary, re.M)
        for name in names:
            self.assertTrue(any(name in line for line in lines), (name, lines))

    def assert_untouched(self, world, rc=1):
        """何も作らず、何も消さずに止まった。"""
        self.assert_result(world, rc, 'not run（何も作っていない）')
        self.assertEqual(world.changes(), [])
        self.assertFalse(os.path.lexists(world.root))


class SourceTests(unittest.TestCase):
    def test_return_has_a_code(self):
        # bash 5.2 は、EXIT trap から呼ばれた関数の、引数なしの return で、直前のコマンドの結果でなく、trap に入る前の
        # 終了コードを返す（5.3 は直前の結果。引数なしの exit は、どの版でも trap に入る前のもの）。新しい bash では、
        # ほかの試験が落ちないので、書き方を見る（#451）。引数の無い形を並べて探すと漏れるので、空白 1 つの後に、数字か
        # "$変数" が続くものだけを認める。行末の \ で続く形は、続く行をつないでも見る（語の途中の \ もあるため）。
        # 引用符で割った名前（re''turn）や、変数に入れた名前は見ない。
        bare = re.compile(r'(?<![\w$-])(?:return|exit)(?![\w-])(?! (?:[0-9]+|"\$(?:\?|\w+)")(?:[\s;&|)}]|$)).*')

        def found(text):
            code = ''.join(line for line in text.splitlines(keepends=True) if not line.lstrip().startswith('#'))
            return [match.group() for part in (code, code.replace('\\\n', '')) for match in bare.finditer(part)]

        for text in ('return', '  a || return', 'wait "$1"; return; fi', '{ exit; }', '(exit)', 'return # x', 'a && return || b',
                     'return >/dev/null', 'return 2>/dev/null', 'exit </dev/null', 'return > /dev/null 2>&1; fi', 'exit &>"$log"',
                     'return >"a b"', 'return 2>"a b"', 'retu\\\nrn', 'return \\\n  2>/dev/null', '# x \\\nreturn', 'a # x\\\nreturn',
                     'return "$rc"x', 'return 1x'):
            self.assertTrue(found(text + '\n'), text)
        for text in ('return 1', 'return "$?"; fi', 'exit "$rc"', '{ cat; return 1; }', 'returned', 'trap - EXIT',
                     'return 1 >/dev/null', 'return "$?" 2>&1', '# return', 'exit "$1"; }'):
            self.assertEqual(found(text + '\n'), [], text)
        self.assertEqual(found((TESTS / 'test-runtime.sh').read_text(encoding='utf-8')), [])

    def test_whole_answer_is_compared(self):
        # 答えを ID と印に分けて比べると、区切りと印の無い答えで、ID が project 名と同じなら、印が合ったことになる
        text = (TESTS / 'test-runtime.sh').read_text(encoding='utf-8')
        for name, remove in (('drop_container', f'rm -f --ignore {C1}'), ('drop_network', f'network rm {C1}')):
            body = re.search(rf'^{name}\(\) \{{\n.*?^\}}\n', text, re.M | re.S).group()
            for answer, expected in ((C1, ''), (f'{C1} {C1}', remove + '\n')):
                with self.subTest(name=name, answer=answer):
                    result = subprocess.run(
                        ['bash', '-c', f'ask() {{ answer=$ANSWER; }}; pm() {{ echo "$*"; }}\n{body}{name} x {C1}'],
                        env={**os.environ, 'ANSWER': answer}, capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.stdout, expected, result.stderr)


class FlowTests(RuntimeCase):
    def test_ok(self):
        for leaves in (True, False):  # マウント検査が別名とネットワークを残すとき、片付けて終わるとき
            with self.subTest(leaves=leaves):
                world = World(self)
                if not leaves:
                    world.rule('^test-build --config-ro-only', 'quit(0)')
                world.go()
                self.assert_result(world, 0, 0)
                self.assert_gone(world)
                self.assertEqual([world.outcome(phase) for phase in PHASES], ['PASS'] * 6)
                self.assertEqual([call['args'] for call in world.calls if 'CONTAINER_HOST' in call['env']], [])
                self.assertEqual(len(world.podman('untag')), int(leaves))
                builds = [call for call in world.calls if call['prog'] == 'test-build']
                self.assertEqual([call['args'] for call in builds], [['--build-only'], ['--config-ro-only']])
                for call in builds:
                    self.assertTrue(call['env']['TMPDIR'].startswith(f'{world.root}/'), call)
                runs = [call for call in world.calls if call['args'][:1] == ['compose'] and 'run' in call['args']]
                self.assertEqual(len(runs), 3)
                for call in runs:  # 名前の区切りを変える設定（.env など）を読ませない（#442）
                    self.assertIn('--env-file /dev/null', ' '.join(call['args']))
                    self.assertEqual(call['env'].get('PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT'), 'false')
                self.assertEqual((world.results / 'cleanup.log').read_text(encoding='utf-8').splitlines()[-1],
                                 '後始末の終わり')

    def test_parent_layers_are_kept(self):
        world = World(self)
        world.rule('^test-build --build-only', 'add_image(PARENT); add_image(BUILT, parent=PARENT, mark=own_mark())')
        world.go()
        self.assert_result(world, 0, 0)
        self.assert_gone(world, images={PARENT: []})
        self.assertIn(LAYERS, world.summary)

    def test_occupied(self):
        def container(name, project):
            return lambda world: world.container(C1, name, project)

        def network(world):
            world.state['networks'][C2] = {'name': '@RUN@-mounts_default', 'project': ''}

        for setup, name in (
                (container('@RUN@-protected', ''), 'container @RUN@-protected'),
                (network, 'network @RUN@-mounts_default'),
                (lambda world: world.image(USER, 'localhost/@RUN@-mounts_claude-auth-workspace:latest'),
                 'image localhost/@RUN@-mounts_claude-auth-workspace'),
                (lambda world: world.image(USER, 'localhost/@RUN@:latest'), 'image localhost/@RUN@'),
                (container('x', '@RUN@-mounts'), C1), (container('x', '@RUN@'), C1)):
            with self.subTest(name=name):
                world = World(self)
                setup(world)
                world.go()
                self.assert_untouched(world)
                self.assertRegex(world.screen(), '使えない: .*' + re.escape(name.replace('@RUN@', world.run)))
                self.assertEqual([len(world.left[kind]) for kind in ('containers', 'networks', 'images')].count(1), 1)

    def test_query_fails(self):
        for pattern, code in (
                ('container exists', 'quit(125)'), ('network exists', 'quit(125)'), ('image exists', 'quit(125)'),
                ('ps -aq', 'quit(125)'), ('network exists', 'ignore_term(30)'),
                ('ps -aq', 'out("\\n"); quit(0)'), ('ps -aq', 'out(C1); quit(0)')):  # 最後は、改行の無い、正しい形の ID
            with self.subTest(pattern=pattern, code=code):
                world = World(self)
                world.rule(pattern, code, last=1)
                world.go()
                self.assert_untouched(world)
                self.assertRegex(world.screen(), '使えない: .*(確かめられない|一覧を取れない)')
                self.assertNotIn(C1, world.screen())

    def test_environment_failure(self):
        for pattern, code in (('podman info$', 'quit(1)'), ('podman info --format', 'out("true\\n\\n"); quit(0)'),
                              ('podman info --format', 'out("true"); quit(0)')):
            with self.subTest(pattern=pattern, code=code):
                world = World(self)
                world.results.mkdir()
                (world.results / 'summary.md').write_text('前の中身\n', encoding='utf-8')
                world.rule(pattern, code)
                world.go()
                self.assert_untouched(world, 77)
                self.assertNotIn('前の中身', world.summary)

    def test_mounts_fail(self):
        world = World(self)
        world.rule('^test-build --config-ro-only', 'add_image(BUILT, ALIAS); add_network(MOUNTS); quit(5)')
        world.go()
        self.assert_result(world, 5, 0)
        self.assert_gone(world)
        self.assertEqual(len(world.podman('untag')), 1)
        self.assertEqual(world.outcome('mounts'), 'FAIL（終了コード 5）')
        self.assertEqual(world.outcome('control-before'), 'not run（未到達）')

    def test_leftover_child(self):
        world = World(self)
        world.rule('^test-build --config-ro-only', 'linger(MOUNTS + "-late", MOUNTS)')
        world.go()
        self.assert_result(world, 0, 0)
        self.assert_gone(world)
        order = [call['prog'] for call in world.calls if call['prog'] == 'linger' or 'run' in call['args']]
        self.assertEqual(order, ['linger'] + ['podman'] * 3)  # 子が終わってから、次の段へ進む

    def test_group_remains(self):
        world = World(self)
        script = world.checkout / 'tests' / 'test-runtime.sh'
        text, count = re.subn(r'^wait_group\(\) \{\n.*?^\}$', 'wait_group() { lingering=1; }',
                              script.read_text(encoding='utf-8'), flags=re.M | re.S)
        self.assertEqual(count, 1)
        script.write_text(text, encoding='utf-8')
        world.go()
        self.assert_result(world, 1, 1)
        self.assertEqual(world.changes(), [['--build-only']])
        self.assertTrue(world.root.is_dir())
        self.assert_left(world, '段のプロセス')
        self.assertEqual(world.tags(), {BUILT: [f'localhost/{world.run}:latest']})

    def test_leftover_child_with_odd_settings(self):
        # 呼び出し元のファイル名の展開の設定で、残った子を見落とさない（#444）
        for env in ({'SHELLOPTS': 'noglob'}, {'GLOBIGNORE': '/proc/*'}, {'BASHOPTS': 'failglob'}):
            with self.subTest(env=env):
                world = World(self)
                world.rule('compose .* run .*-protected',
                           'linger(option("--name"), RUN, wait=0.5, ready="ready", leader_gone=True); quit(6)')
                world.start(env=env).finish()
                self.assert_result(world, 6, 0)
                self.assert_gone(world)

    def test_group_alive(self):
        # グループに 1 つでも残っていれば、終わったまま回収されていないものだけでも、居ると答える（#444）
        text = (TESTS / 'test-runtime.sh').read_text(encoding='utf-8')
        function = re.search(r'^group_alive\(\) \{.*?\}$', text, re.M | re.S).group()
        ended = subprocess.Popen(['true'], start_new_session=True)  # 回収しない（Z のまま）
        self.addCleanup(ended.wait)
        # 親は終わったまま回収されず、子だけが動いている
        parent = subprocess.Popen(['bash', '-c', 'sleep 30 > /dev/null & echo "$!"'], start_new_session=True,
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(parent.wait)
        with parent.stdout:
            child = int(parent.stdout.readline())
        self.addCleanup(os.kill, child, signal.SIGKILL)
        for process in (ended, parent):
            limit = time.monotonic() + 5
            while (stat_fields(process.pid) or 'Z')[0] != 'Z' and time.monotonic() < limit:
                time.sleep(0.01)
        # 動いている子を調べ損ねる形（一覧に出ない、読めない）でも、答えは変わらない
        for setting, group, rc in ((':', parent.pid, 0), (':', ended.pid, 0), (':', 2 ** 22 + 1, 1),
                                   (f"GLOBIGNORE='/proc/{child}/stat'", parent.pid, 0), ('set -f', parent.pid, 0),
                                   ('read() { return 1; }', parent.pid, 0),
                                   ('kill() { echo "kill: Operation not permitted" >&2; return 1; }', parent.pid, 0),
                                   ('kill() { echo "/No such process/x: kill: (-1) - Operation not permitted" >&2; return 1; }',
                                    parent.pid, 0)):
            with self.subTest(setting=setting, group=group):
                result = subprocess.run(['bash', '-c', f'set -Eeuo pipefail\n{function}\n{setting}\n'
                                         'group_alive "$1" && rc=0 || rc=$?; exit "$rc"', '_', str(group)],
                                        timeout=20, check=False)
                self.assertEqual(result.returncode, rc)

    def test_answer_is_not_waited(self):
        # 後始末の途中（network inspect）では、ログの出力もつかむ。全部書けたと確かめられないので、待たずに失敗にする（#445）
        for pattern, first, failed in (('^podman-compose --help', 1, 0), ('ps -aq', 1, 0), ('network inspect', 1, 1)):
            with self.subTest(pattern=pattern):
                world = World(self)
                world.rule(pattern, 'hold()', first=first, last=first)
                world.go()
                self.assertEqual(len(world.children('hold')), 1)
                self.assert_result(world, failed, failed)
                self.assertNotIn('残った', world.summary)
                self.assert_gone(world)


class BuildTests(RuntimeCase):
    def test_build_not_started(self):
        world = World(self)
        world.rule('^test-build --build-only', 'quit(77)')
        world.go()
        self.assert_result(world, 77, 0)
        self.assert_gone(world)
        self.assertNotIn(LAYERS, world.summary)

    def test_existing_root_is_kept(self):
        world = World(self)
        world.root.mkdir()
        (world.root / 'keep').write_text('x', encoding='utf-8')
        world.go()
        self.assert_result(world, 1, 'not run（何も作っていない）')
        self.assertEqual(world.changes(), [])
        self.assertEqual([path.name for path in world.root.iterdir()], ['keep'])
        self.assertNotIn(LAYERS, world.summary)

    def test_build_fails(self):
        world = World(self)
        world.rule('^test-build --build-only', '''
mnt = os.environ['TMPDIR'] + '/buildah1/mnt'
os.makedirs(mnt + '/dir')
os.chmod(mnt, 0)
quit(1)''')
        world.go()
        self.assert_result(world, 1, 1)
        self.assert_gone(world)
        self.assertEqual(world.podman('rmi'), [])
        self.assertIn(LAYERS, world.summary)
        self.assert_left(world, UNFINISHED)
        self.assertNotIn('仮の置き場', world.summary)

    def test_startup_check_fails(self):
        world = World(self)
        world.rule('^test-build --build-only', 'add_image(BUILT, os.environ["TEST_IMAGE"], own_mark()); quit(1)')
        world.go()
        self.assert_result(world, 1, 1)
        self.assert_gone(world)
        self.assertIn(LAYERS, world.summary)
        self.assert_left(world, UNFINISHED)

    def test_build_container(self):
        world = World(self)
        world.rule('^test-build --build-only', '''
add_image(BUILT, os.environ['TEST_IMAGE'], own_mark())
add_container('startup-check', image=BUILT, id=C1)
hang('', '')''')
        world.start().wait_marker()
        os.kill(world.process.pid, signal.SIGTERM)
        world.finish()
        self.assert_result(world, 143, 1)
        self.assertIn(LAYERS, world.summary)
        self.assert_left(world, UNFINISHED, f'image localhost/{world.run}')
        passed = World(self)
        passed.rule('^test-build --config-ro-only', 'add_container("user", image=BUILT, id=C1)')
        passed.go()
        self.assert_result(passed, 1, 1)
        self.assert_left(passed, f'image localhost/{passed.run}')
        for each in (world, passed):
            self.assertEqual(each.podman('rm'), [])
            self.assertEqual(list(each.left['containers']), [C1])
            self.assertEqual(each.tags(), {BUILT: [f'localhost/{each.run}:latest']})


class ImageArgumentTests(RuntimeCase):
    def test_image_by_id_is_kept(self):
        world = World(self)
        world.image(USER)
        world.container(C1, 'user', image=USER)
        world.go('--image', USER)
        self.assert_result(world, 0, 0)
        self.assert_gone(world, images={USER: []}, containers=[C1])
        self.assertEqual(len(world.podman('untag')), 1)
        self.assertNotIn(LAYERS, world.summary)
        self.assertEqual(world.outcome('build'), 'not run（--image で既存イメージを指定）')

    def test_image_reference_is_pinned(self):
        world = World(self)
        world.image(USER, 'localhost/user:latest')
        world.image(OTHER)
        world.rule('image inspect .*localhost/user$',
                   'out(USER + "\\n"); add_image(OTHER, "localhost/user"); quit(0)', last=1)
        world.go('--image', 'localhost/user')
        self.assert_result(world, 0, 0)
        used = [call['env']['TEST_IMAGE'] for call in world.calls if call['args'] == ['--config-ro-only']]
        used += [call['config']['services']['claude-auth-workspace']['image'] for call in world.calls
                 if 'config' in call]
        self.assertEqual(used, [USER] * 4)
        self.assert_gone(world, images={USER: [], OTHER: ['localhost/user:latest']})

    def test_image_missing(self):
        for name, code in (('localhost/none', ''), ('localhost/user', 'out(USER + "\\n\\n"); quit(0)'),
                           ('localhost/user', 'out(USER); quit(0)')):
            with self.subTest(name=name, code=code):
                world = World(self)
                world.image(USER, 'localhost/user:latest')
                world.rule('image inspect', code)
                world.go('--image', name)
                self.assert_result(world, 1, 0)
                self.assertIn('イメージが無いか', world.screen())
                self.assertEqual(world.changes(), [])
                self.assert_gone(world, images={USER: ['localhost/user:latest']})


class ResultsTests(RuntimeCase):
    def test_results_dir_is_reused(self):
        with self.subTest('前の完了印'):
            world = World(self)
            world.results.mkdir()
            (world.results / 'protected.log').write_text('RUNTIME_PROBE_OK\n', encoding='utf-8')
            world.rule('compose .* run .*-protected', 'quit(0)')
            world.go()
            self.assert_result(world, 1, 0)
            self.assertEqual(world.outcome('protected'), 'FAIL（検査プログラムの完了印なし）')
            self.assert_gone(world)
        with self.subTest('リンク'):
            world = World(self)
            world.results.mkdir()
            outside = world.base / 'outside'
            outside.mkdir()
            names = ('script.log', 'build.log', 'summary.md', 'answer.txt')
            for name in names:
                (outside / name).write_text('外の中身\n', encoding='utf-8')
                (world.results / name).symlink_to(outside / name)
            (world.results / 'details').symlink_to(outside)
            world.go()
            self.assert_result(world, 0, 0)
            self.assertEqual({path.name: path.read_text(encoding='utf-8') for path in outside.iterdir()},
                             dict.fromkeys(names, '外の中身\n'))
            for call in world.calls:
                if call['prog'] == 'test-build':
                    self.assertEqual(Path(call['env']['TEST_LOG_DIR']).resolve(),
                                     world.results / f'details-{world.nonce}')
        with self.subTest('FIFO'):
            world = World(self)
            world.results.mkdir()
            for name in ('cleanup.log', 'mounts.log'):
                os.mkfifo(world.results / name)
            world.go()
            self.assert_result(world, 0, 0)
            self.assert_gone(world)

    def test_results_dir_is_blocked(self):
        for fifo in (False, True):
            with self.subTest(fifo=fifo):
                world = World(self)
                (world.results / 'script.log').mkdir(parents=True)
                summary = world.results / 'summary.md'
                if fifo:
                    os.mkfifo(summary)
                else:
                    summary.write_text('前の中身\n', encoding='utf-8')
                world.go()
                self.assertEqual(world.rc, 1, world.screen())
                self.assertEqual(world.podman(), [])
                self.assertFalse(os.path.lexists(summary))

    def test_results_dir_is_blocked_and_stderr_is_stuck(self):
        # 置き場を用意できないときの診断は、詰まった標準エラーを待ち続けない（#396）
        def block_name(world):
            (world.results / 'script.log').mkdir(parents=True)

        def block_directory(world):
            world.results.write_text('', encoding='utf-8')

        for block in (block_name, block_directory):
            with self.subTest(block=block.__name__):
                world = World(self)
                block(world)
                world.go()
                self.assertEqual(world.rc, 1)
                self.assertIn(str(world.results) if block is block_directory else 'script.log', world.screen())
                with full_pipe() as (stuck, fill, _):
                    fill()
                    world = World(self)
                    block(world)
                    world.go(stderr=stuck)
                self.assertEqual(world.rc, 1)
                self.assertEqual(world.podman(), [])
                self.assertLess(world.took, LIMITS['SHOW_LIMIT'] + 5)

    def place_old_files(self, directory):
        directory.mkdir(parents=True)
        for name in ('script.log', 'summary.md', 'protected.log'):
            (directory / name).write_text('別の場所\n', encoding='utf-8')
        return {path.name: '別の場所\n' for path in directory.iterdir()}

    def test_real_paths_are_used(self):
        for used, real, similar in (('r\n', 'r\n', 'r'), ('link/../out', 'x/out', 'out')):
            with self.subTest(used=used):
                world = World(self)
                (world.base / 'x' / 'y').mkdir(parents=True)
                (world.base / 'link').symlink_to('x/y')
                kept = self.place_old_files(world.base / similar)
                world.results = f'{world.base}/{used}'
                world.start()
                world.results = world.base / real
                world.finish()
                self.assert_result(world, 0, 0)
                self.assertEqual({path.name: path.read_text(encoding='utf-8')
                                  for path in (world.base / similar).iterdir()}, kept)
        with self.subTest('checkout'):
            world = World(self, checkout='co\n')
            world.make_checkout('co')
            world.go()
            self.assertEqual({call['checkout'] for call in world.calls if call['prog'] == 'test-build'},
                             {str(world.base / 'co\n')}, world.screen())

    def test_unwritable_results(self):
        for rc, shown in ((6, 6), (0, 1)):
            with self.subTest(rc=rc):
                world = World(self)
                world.rule('compose .* run .*-control-after',
                           f'add_network(RUN); shutil.rmtree({str(world.results)!r}); quit({rc})')
                world.go()
                screen = world.screen()
                self.assertEqual(world.rc, shown, screen)
                self.assertIn(f'- 終了コード: {shown}\n', screen)
                self.assertIn('ERROR: 後始末のログを書けません', screen)
                self.assertIn('ERROR: サマリを書けません', screen)
                self.assert_gone(world)

    def test_disk_full(self):
        for name, reason in (('cleanup.log', '後始末のログ'), ('summary.md', 'サマリ')):
            with self.subTest(name=name):
                world = World(self)
                world.rule('compose .* run .*-protected', f'os.symlink("/dev/full", {str(world.results / name)!r})')
                world.go()
                screen = world.screen()
                self.assertEqual(world.rc, 1, screen)
                self.assertIn('- 終了コード: 1\n', screen)
                self.assertNotIn('- 終了コード: 0\n', screen)
                self.assertIn(f'ERROR: {reason}を書けません', screen)
                self.assert_gone(world)


    def test_cleanup_log_keeps_everything(self):
        # podman の側だけがファイルに書けないときも、その出力を失って成功にしない（#445）
        world = World(self)
        world.rule('network rm', '''
import resource
soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
resource.setrlimit(resource.RLIMIT_FSIZE, (0, hard))
with contextlib.suppress(OSError):
    os.write(2, '途中の診断'.encode() + b'\\n')
resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))''', last=1)
        world.go()
        self.assert_result(world, 0, 0)
        self.assert_gone(world)
        self.assertIn('途中の診断\n', (world.results / 'cleanup.log').read_text(encoding='utf-8'))

    def test_cleanup_log_fails_midway(self):
        # 途中から書けなくなっても、消すことは最後まで続け、結果は失敗にする（#445）
        for rc, shown in ((0, 1), (6, 6)):
            with self.subTest(rc=rc):
                world = World(self)
                world.rule('compose .* run .*-control-after', f'quit({rc})')
                world.rule('network rm', f'os.write(2, b"x" * {FILE_LIMIT + 4096})', last=1)
                world.go()
                self.assertEqual(world.rc, shown, world.summary)
                self.assertRegex(world.summary, '(?m)^- 後始末の終了コード: 1$')
                self.assertEqual(len(world.podman('network', 'rm')), 2)
                self.assert_gone(world)

    def test_cleanup_log_failure_does_not_stop_podman(self):
        # 書けなくなった後も出力を読み続ける。読む側が居なくなると、消している途中の podman も、後始末をしている
        # スクリプトも、出力を書く所で SIGPIPE で終わる（#445）
        world = World(self)
        world.rule('network rm', f'''
with open(2, 'wb', closefd=False) as err:
    for _ in range({FILE_LIMIT // 512}):
        err.write(b'x' * 1023 + b'\\n')''', last=1)
        world.go()
        self.assert_result(world, 1, 1)
        self.assertEqual(len(world.podman('network', 'rm')), 2)
        self.assertNotIn('残った', world.summary)
        self.assert_gone(world)

    def test_cleanup_log_is_not_judged_by_text(self):
        # 前に終わりの印にしていた行が podman の出力に在っても、その後のログを失わない（#445）
        world = World(self)
        world.rule('network rm', '''
os.write(2, ('後始末の終わり ' + RUN.rsplit('-', 1)[1]).encode() + b'\\n')
os.write(2, '後の診断'.encode() + b'\\n')''', last=1)
        world.go()
        self.assert_result(world, 0, 0)
        self.assertIn('後の診断\n', (world.results / 'cleanup.log').read_text(encoding='utf-8'))
        self.assert_gone(world)


class UnstartedPhaseTests(RuntimeCase):
    """始めていない段の名前に在るものには、後始末でも触れない。"""

    MOUNTS = 'add_container("other", MOUNTS); add_network(MOUNTS);'

    def test_unstarted_phase_is_untouched(self):
        with self.subTest('a: 仮の置き場を作った直後に止まる'):
            world = World(self)
            world.fake('cp')
            world.rule('^cp ', f'add_image(BUILT, "localhost/" + RUN, own_mark()); {self.MOUNTS} add_network(RUN); quit(1)')
            world.go()
            self.assert_result(world, 1, 1)
            self.assertEqual(world.changes(), [])
            self.assert_left(world, f'image localhost/{world.run}', f'project {world.run}-mounts のコンテナ',
                             f'network {world.run}-mounts_default', f'network {world.run}_default')
        with self.subTest('b: 前の段が失敗する'):
            world = World(self)
            world.rule('compose .* run .*-control-before', '''
add_network(RUN)
for name in ('control-before', 'protected', 'control-after'):
    add_container(RUN + '-' + name, RUN)
quit(5)''')
            world.go()
            self.assert_result(world, 5, 1)
            left = [f'{world.run}-control-after', f'{world.run}-protected']
            self.assertEqual(world.names('containers'), left)
            self.assert_left(world, *left)
        with self.subTest('c: マウント検査のログを作れない'):
            world = World(self)
            world.rule('^test-build --build-only', f'''
os.mkdir({str(world.results / 'mounts.log')!r})
{self.MOUNTS}
add_image(BUILT, ALIAS, own_mark())''')
            world.go()
            self.assert_result(world, 1, 1)
            self.assertNotIn(['--config-ro-only'], world.changes())
            alias = f'localhost/{world.run}-mounts_claude-auth-workspace:latest'
            self.assertEqual(world.tags(), {BUILT: [alias]})
            self.assertEqual((world.names('containers'), world.names('networks')),
                             (['other'], [f'{world.run}-mounts_default']))
            self.assert_left(world, f'image {alias}', f'project {world.run}-mounts のコンテナ',
                             f'network {world.run}-mounts_default')
        with self.subTest('d: 保護の段のログを作れない'):
            world = World(self)
            world.rule('compose .* run .*-control-before', f'''
os.mkdir({str(world.results / 'protected.log')!r})
add_container(RUN + '-protected', RUN)''')
            world.go()
            self.assert_result(world, 1, 1)
            self.assertFalse(any(f'{world.run}-protected' in args for args in world.podman('compose')))
            self.assertEqual(world.names('containers'), [f'{world.run}-protected'])
            self.assert_left(world, f'container {world.run}-protected')
        with self.subTest('e: ビルドのログを作れない'):
            world = World(self)
            world.fake('cp')
            world.rule('^cp ', f'''
os.mkdir({str(world.results / 'build.log')!r})
add_image(BUILT, 'localhost/' + RUN, own_mark())''')
            world.go()
            self.assert_result(world, 1, 1)
            self.assertEqual(world.changes(), [])
            self.assert_left(world, f'image localhost/{world.run}')


class CleanupTests(RuntimeCase):
    LEAVE = 'add_container("m1", MOUNTS, id=C1); add_container("m2", MOUNTS, id=C2)'
    MOUNT_LIST = 'ps -aq .*-mounts$'  # 1 回目が始める前、2 回目が消す前、3 回目が最後の見直し

    def assert_only_left(self, world, *names, containers=(), networks=()):
        """後始末が 1 になり、挙げたもののほかは消えた。"""
        self.assert_result(world, 1, 1)
        self.assert_left(world, *names)
        self.assertEqual(sorted(world.left['containers']), sorted(containers))
        self.assertEqual(world.names('networks'), sorted(networks))
        self.assertEqual(world.tags(), {})
        self.assertFalse(os.path.lexists(world.root))

    def test_foreign_mark(self):
        for mark in ('other', ''):
            with self.subTest(mark=mark):
                world = World(self)
                world.rule('image inspect .*test-checkout', f'out(BUILT + " {mark}\\n"); quit(0)')
                self.check_image_is_kept(world, BUILT)

    def test_image_moved(self):
        world = World(self)
        world.rule('image inspect .*test-checkout', 'add_image(OTHER, "localhost/" + RUN, own_mark())')
        self.check_image_is_kept(world, OTHER)

    def check_image_is_kept(self, world, id):
        world.go()
        self.assert_result(world, 1, 1)
        self.assertEqual(world.podman('rmi'), [])
        self.assertEqual(world.tags()[id], [f'localhost/{world.run}:latest'])
        self.assert_left(world, f'image localhost/{world.run}')

    def test_alias_moved(self):
        for code in ('out(OTHER + "\\n"); quit(0)', 'quit(0)', 'quit(125)'):
            with self.subTest(code=code):
                world = World(self)
                world.rule('image inspect --format {{.Id}} localhost/.*_claude-auth-workspace', code)
                world.go()
                self.assert_result(world, 1, 1)
                self.assertEqual(world.podman('untag'), [])
                alias = f'localhost/{world.run}-mounts_claude-auth-workspace:latest'
                self.assertEqual(world.tags(), {BUILT: [alias]})
                self.assert_left(world, f'image {alias}')

    def leave_containers(self):
        """マウント検査が C1 を、control-after が C2 を残す。"""
        world = World(self)
        world.rule('^test-build --config-ro-only', 'add_container("m1", MOUNTS, id=C1)')
        world.rule('compose .* run .*-control-after', 'add_container(RUN + "-control-after", RUN, id=C2)')
        return world

    def test_foreign_container(self):
        self.assertEqual(self.leave_containers().go().rc, 0)  # 印が合えば、どちらも消える
        for id, ref in ((C1, C1), (C2, '-control-after')):
            for code in (f'out("{id} other\\n"); quit(0)', f'out("{id} \\n"); quit(0)', 'quit(125)'):
                with self.subTest(ref=ref, code=code):
                    world = self.leave_containers()
                    world.rule(f'container inspect .*{ref}$', code)
                    world.go()
                    self.assertEqual([args for args in world.podman('rm') if id in args], [])
                    self.assert_only_left(world, 'コンテナ ' + C1 if id == C1 else f'container {world.run}{ref}',
                                          containers=[id])

    def test_foreign_network(self):
        for suffix in ('-mounts_default', '_default'):
            for code in ('out(C1 + " other\\n"); quit(0)', 'out(C1 + " \\n"); quit(0)', 'quit(125)'):
                with self.subTest(suffix=suffix, code=code):
                    world = World(self)
                    world.rule(f'network inspect .*[0-9a-f]{suffix}$', code)
                    world.go()
                    self.assertEqual([args for args in world.podman('network', 'rm') if C1 in args], [])
                    self.assert_only_left(world, f'network {world.run}{suffix}', networks=[f'{world.run}{suffix}'])

    def test_other_case_is_foreign(self):
        # 大文字と小文字だけが違う印と ID は別のもの。親から nocasematch を受け継いでも、合っているとみなさない（#455）
        env = {'BASHOPTS': 'nocasematch'}
        alias = 'image inspect --format {{.Id}} localhost/.*_claude-auth-workspace'
        for pattern, code, start, bad, left in (
                (f'container inspect .*{C1}$', 'out(C1 + " " + MOUNTS.upper() + "\\n"); quit(0)', ['rm'], C1, C1),
                ('container inspect .*-control-after$', 'out(C2 + " " + RUN.upper() + "\\n"); quit(0)', ['rm'], C2,
                 'container @RUN@-control-after'),
                ('network inspect .*-mounts_default$', 'out(C1 + " " + MOUNTS.upper() + "\\n"); quit(0)',
                 ['network', 'rm'], C1, 'network @RUN@-mounts_default'),
                ('image inspect .*test-checkout', 'out(BUILT + " " + own_mark().upper() + "\\n"); quit(0)', ['rmi'], None,
                 'image localhost/@RUN@'),
                (alias, 'out(BUILT.upper() + "\\n"); quit(0)', ['untag'], None,
                 'image localhost/@RUN@-mounts_claude-auth-workspace')):
            with self.subTest(pattern=pattern):
                world = self.leave_containers()
                world.rule('^test-build --config-ro-only', 'add_image(os.environ["TEST_IMAGE"], ALIAS); add_network(MOUNTS)')
                world.rule(pattern, code)
                world.go(env=env)
                self.assert_result(world, 1, 1)
                self.assertEqual([args for args in world.podman(*start) if bad is None or bad in args], [])
                self.assert_left(world, left.replace('@RUN@', world.run))
        with self.subTest('イメージの ID'):
            world = World(self)
            world.rule('image inspect --format {{.Id}} -- ', 'out(BUILT.upper() + "\\n"); quit(0)')
            world.go(env=env)
            self.assertEqual(world.outcome('build'), 'FAIL（イメージの ID を読めない）')
            self.assertEqual(world.changes(), [['--build-only']])

    def test_bad_container_id(self):
        for bad in ('1' * 12, 'g' * 64):
            with self.subTest(where='一覧', bad=bad):
                world = World(self)
                world.rule('^test-build --config-ro-only', self.LEAVE)
                world.rule(self.MOUNT_LIST, f'out("{bad}\\n"); quit(0)', first=2, last=2)
                world.go()
                self.assertFalse(any(bad in args for args in world.podman()))
                self.assert_only_left(world, 'ID でない行', containers=[C1, C2])
            with self.subTest(where='inspect', bad=bad):
                world = self.leave_containers()
                world.rule(f'container inspect .*{C1}$', f'out("{bad} " + MOUNTS + "\\n"); quit(0)')
                world.go()
                self.assertFalse(any(bad in args for args in world.podman()))
                self.assert_only_left(world, C1, containers=[C1])

    def test_bad_container_list(self):
        both = [C1, C2]
        for raw, reason, left in (
                ('*\n', 'ID でない行', both), (f'{C1} {C2}\n', 'ID でない行', both),
                (f'{C1}\n\n{C2}\n', 'ID でない行', []), (f'{C1}\n{C2}\n\n', 'ID でない行', []),
                ('\n', '一覧を取れない', both), (f'{C1}\0\n', 'ID でない行', both), (C1, '一覧を取れない', both)):
            with self.subTest(raw=raw):
                world = World(self)
                (world.checkout / OTHER).touch()  # * が展開されると、これが当たる
                world.rule('^test-build --config-ro-only', self.LEAVE)
                world.rule(self.MOUNT_LIST, f'out({raw!r}); quit(0)', first=2, last=2)
                world.go()
                gone = [id for id in both if id not in left]
                self.assertEqual([args[-1] for args in world.podman('container', 'inspect')][:len(gone)], gone)
                self.assertEqual({args[-1] for args in world.podman('container', 'inspect')
                                  if world.run not in args[-1]}, set(gone))
                self.assertEqual([args[-1] for args in world.podman('rm')], gone)
                self.assert_only_left(world, reason, containers=left)

    def test_container_already_gone(self):
        world = World(self)
        world.rule('^test-build --config-ro-only', 'add_container("m1", MOUNTS, id=C1)')
        world.rule(f'container inspect .*{C1}$', '''
with state() as data:
    del data['containers'][C1]''')
        world.go()
        self.assertEqual(len([args for args in world.podman('container', 'inspect') if C1 in args]), 1)
        self.assert_result(world, 0, 0)
        self.assert_gone(world)

    def test_cleanup_query_fails(self):
        for pattern, code, count in ((self.MOUNT_LIST, 'quit(125)', 2), (self.MOUNT_LIST, 'out("\\n"); quit(0)', 3),
                                     ('ps -aq .*[0-9a-f]{16}$', 'out("\\n"); quit(0)', 2)):
            with self.subTest(pattern=pattern, code=code):
                world = World(self)
                world.rule(pattern, code, first=count, last=count)
                world.go()
                self.assert_only_left(world, '一覧を取れない')

    def test_cleanup_continues(self):
        world = World(self)
        world.rule('network rm', 'quit(1)')
        world.go()
        self.assert_only_left(world, f'network {world.run}-mounts_default', f'network {world.run}_default',
                              networks=[f'{world.run}-mounts_default', f'{world.run}_default'])

    def test_podman_hangs(self):
        world = World(self)
        world.rule('network rm', 'ignore_term(30)')
        world.go()
        self.assert_only_left(world, f'network {world.run}_default',
                              networks=[f'{world.run}-mounts_default', f'{world.run}_default'])
        self.assertLess(world.took, 30)

    def test_root_removal_fails(self):
        world = World(self)
        world.fake('rm')
        world.rule('^rm -rf .*/claude-runtime', 'shutil.rmtree(ARGS[-1]); quit(1)')
        world.go()
        self.assert_only_left(world, f'仮の置き場 {world.root}')


class SignalTests(RuntimeCase):
    HANG = 'add_network(RUN); hang(option("--name"), RUN)'

    def check_signal_in_phase(self, number, rc):
        world = World(self)
        world.rule('compose .* run .*-protected', self.HANG)
        world.start().wait_marker()
        os.kill(world.process.pid, number)
        world.finish()
        self.assert_result(world, rc, 0)
        self.assert_gone(world)
        self.assertEqual(world.outcome('control-before'), 'PASS')
        self.assertRegex(world.outcome('protected'), '^FAIL')
        self.assertEqual(world.outcome('control-after'), 'not run（未到達）')

    def test_term_in_phase(self):
        self.check_signal_in_phase(signal.SIGTERM, 143)

    def test_int_in_phase(self):
        self.check_signal_in_phase(signal.SIGINT, 130)

    def test_hup_in_phase(self):
        self.check_signal_in_phase(signal.SIGHUP, 129)

    def test_signals_in_cleanup(self):
        world = World(self)
        world.rule('network rm', 'marker("ready"); time.sleep(1)', last=1)
        world.start().wait_marker()
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            os.killpg(world.process.pid, number)
        world.finish()
        self.assert_result(world, 0, 0)
        self.assert_gone(world)

    def test_first_rc(self):
        with self.subTest('後の段も失敗する'):
            world = World(self)
            world.rule('compose .* run .*-protected', 'quit(6)')
            world.rule('compose .* run .*-control-after', 'quit(7)')
            world.go()
            self.assert_result(world, 6, 0)
            self.assert_gone(world)
        with self.subTest('残った子を待つ間の合図'):
            world = World(self)
            world.rule('compose .* run .*-protected',
                       'linger("", "", wait=0.5, ready="ready", leader_gone=True); quit(6)')
            world.start().wait_marker()
            os.kill(world.process.pid, signal.SIGTERM)
            world.finish()
            self.assert_result(world, 6, 0)
            self.assertEqual(world.outcome('control-after'), 'not run（未到達）')
        with self.subTest('0 で終わった段の、残った子を待つ間の合図'):  # 通ったことにしない（#446）
            world = World(self)
            world.rule('compose .* run .*-protected', 'print("RUNTIME_PROBE_OK", flush=True); '
                       'linger("", "", wait=0.5, ready="ready", leader_gone=True); quit(0)')
            world.start().wait_marker()
            os.kill(world.process.pid, signal.SIGTERM)
            world.finish()
            self.assert_result(world, 143, 0)
            self.assertEqual(world.outcome('protected'), 'FAIL（終了コード 143）')
            self.assertEqual(world.outcome('control-after'), 'not run（未到達）')
        with self.subTest('環境の結果を出す間の合図'), full_pipe() as (screen, fill, _):
            world = World(self)
            world.rule('podman info$', 'quit(1)')
            fill()
            world.start(stdout=screen).wait_command('cat', 'environment.log')
            os.kill(world.process.pid, signal.SIGTERM)
            self.assert_untouched(world.finish(), 77)
        with self.subTest('完了印なしを知らせる間の合図'), full_pipe() as (screen, fill, read_end):
            world = World(self)
            world.rule('compose .* run .*-protected', 'marker("ready"); wait_for("go"); quit(0)')
            with open(world.base / 'reader', 'wb') as copy:
                reader = subprocess.Popen(['cat'], stdin=read_end, stdout=copy)
                self.addCleanup(reader.wait)
                self.addCleanup(reader.kill)
                world.start(stdout=screen).wait_marker()
                time.sleep(0.5)  # 段の見出しを読み終わるのを待ってから、画面を詰まらせる
                reader.kill()
                reader.wait()
            fill()
            (world.home / 'go').touch()
            world.wait_command('printf', 'entrypoint から')
            os.kill(world.process.pid, signal.SIGTERM)
            world.finish()
            self.assert_result(world, 1, 0)
            self.assert_gone(world)


    def test_signal_before_phase(self):
        # 段の見出しを出す間に止めたら、その段を起動しない（#454）
        with full_pipe() as (screen, fill, read_end):
            world = World(self)
            world.fake('cp')
            world.rule('^cp ', 'marker("ready"); wait_for("go")')  # 環境の結果を出した後、ビルドの前
            world.start(stdout=screen).wait_marker()
            fill()
            (world.home / 'go').touch()
            world.wait_command('timeout', 'printf')
            os.kill(world.process.pid, signal.SIGTERM)
            reader = subprocess.Popen(['cat'], stdin=read_end, stdout=subprocess.DEVNULL)
            self.addCleanup(reader.wait)
            self.addCleanup(reader.kill)
            world.finish()
        self.assert_result(world, 143, 0)
        self.assertEqual(world.changes(), [])
        self.assertEqual([world.outcome(phase) for phase in PHASES], ['PASS'] + ['not run（未到達）'] * 5)
        self.assert_gone(world)


class DisplayTests(RuntimeCase):
    def test_stuck_display(self):
        with full_pipe() as (screen, fill, _):
            fill()
            world = World(self).go(stdout=screen)
        self.assert_result(world, 0, 0)
        self.assert_gone(world)

    def test_stuck_midway(self):
        with full_pipe() as (screen, _, _):
            world = World(self)
            world.rule('^test-build --build-only', 'out("x" * 300000 + "\\n")')
            world.go(stdout=screen)
        self.assert_result(world, 0, 0)
        self.assert_gone(world)
        self.assertEqual((world.results / 'build.log').read_text(encoding='utf-8'), 'x' * 300000 + '\n')

    def test_closed_display(self):
        read_end, write_end = os.pipe()
        os.close(read_end)
        self.addCleanup(os.close, write_end)
        world = World(self).go(stdout=write_end)
        self.assert_result(world, 0, 0)
        self.assert_gone(world)

    def test_slow_display(self):
        stopped = threading.Event()
        with full_pipe() as (screen, fill, read_end):
            fill()

            def waiting():
                return struct.unpack('i', fcntl.ioctl(read_end, termios.FIONREAD, bytes(4)))[0]

            def read_slowly():  # 1 秒に 1 回だけ空け、1 つ書かれたら、次が書く前にまた詰まらせる
                while not stopped.wait(1):
                    os.read(read_end, 4096)
                    while not waiting() and not stopped.wait(0.001):
                        pass
                    fill()

            reader = threading.Thread(target=read_slowly)
            world = World(self)
            world.script('timeout', TIMEOUT_WRAPPER)
            world.script('sleep', SLEEP_WRAPPER)
            world.start(stdout=screen)  # スレッドより先に起動する（start は preexec_fn を使う）
            reader.start()
            try:
                world.finish()
            finally:
                stopped.set()
                reader.join()
        self.assert_result(world, 0, 0)
        self.assert_gone(world)
        waits = [int(line) for line in (world.home / 'waits').read_text(encoding='utf-8').splitlines()]
        self.assertGreater(sum(waits), 100)
        self.assertLessEqual(sum(waits), (LIMITS['SHOW_LIMIT'] + 2) * 100, waits)

    def test_viewer_wait_is_capped(self):
        text = (TESTS / 'test-runtime.sh').read_text(encoding='utf-8')
        functions = [re.search(pattern, text, re.M | re.S) for pattern in
                     (r'^tick\(\) \{[^\n]*\}$', r'^wait_viewer\(\) \{\n.*?^\}$')]
        self.assertNotIn(None, functions)
        for left in (1, 25):
            with self.subTest(left=left), tempfile.TemporaryDirectory() as directory:
                log = Path(directory, 'naps')
                result = subprocess.run(['bash', '-c', '\n'.join([
                    'set -Eeuo pipefail', *(found.group() for found in functions),
                    'sleep() { printf "%s\\n" "$1" >> "$log"; command sleep "$1"; }',
                    'log=$1; now=0; display_left=$2; command sleep 30 & viewer=$!; disown "$viewer"',
                    'wait_viewer "$viewer"; command sleep 0.1',
                    'state=$(ps -o stat= -p "$viewer" || true); echo "left=$display_left state=${state:0:1}"',
                ]), '_', str(log), str(left)], stdout=subprocess.PIPE, text=True, timeout=20, check=True)
                shown = re.fullmatch(r'left=(-?[0-9]+) state=(Z?)\n', result.stdout)
                self.assertIsNotNone(shown, result.stdout)
                self.assertLessEqual(int(shown.group(1)), 0)
                naps = [round(float(line) * 100) for line in log.read_text(encoding='utf-8').splitlines()]
                self.assertTrue(naps)
                self.assertLessEqual(sum(naps), left, naps)


if __name__ == '__main__':
    unittest.main()
