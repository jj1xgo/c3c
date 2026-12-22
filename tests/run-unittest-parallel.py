#!/usr/bin/env python3
"""試験のモジュールを 1 つ受け取り、中の試験をいくつかのプロセスに分けて同時に走らせる（#384）。

使い方: run-unittest-parallel.py MODULE
    MODULE は、この道具と同じディレクトリの test_*.py の名前（拡張子なし）。
    TEST_JOBS に 1〜9999 の整数を書くとプロセスの数を変える（未設定か空なら、使えるコアの数。最大 8）。
終了コード: 全部成功 0、試験か照合の失敗 1、入力の誤り 2、割り込み 130・143。

親は試験を読み込まない。発見用の子が id の一覧を返し、実行用の子が割り振りを走らせて結果を返し、
親は「走らせた試験」を一覧と照らす。最後の行は OK・OK (...)・FAILED (...) のどれか。
入力の誤り、割り込み、親の失敗、表示の失敗（表示の順の JSON を読めない、標準出力に書けない）では
この行が出ないことがある（残りの子の出力と集計を出すのは、表示の順の JSON を読めたときだけ）。

停止の約束: 始めから無視されていない SIGINT・SIGTERM を親が受け取ったら、新しい子を起動せず、起動した子を
止めて回収し、一時ディレクトリを消し、先に受け取った信号の番号（130・143）で終わる。次の確かめまでに 2 つとも
届いていれば、どちらになるかは決まらない。起動の直前の確かめより後に届いた信号では、起動してしまった子を
必ず回収する。入力の検査の間と、後始末が済んで信号を戻した後に届いたものは、OS の既定のまま終わる。
約束するのはこれだけで、次は約束の外:
  1. ほかの信号（SIGKILL・SIGHUP など）
  2. 始めから無視されている SIGINT・SIGTERM（無視のままにする）
  3. 信号を送っても OS の中で終わらない処理（ディスクの無応答など）。読み手が止まっただけのパイプや端末への
     書き込み待ちは約束の中
  4. 一時ディレクトリを消せないとき（残る。終了コードの番号は守る）
  5. 試験が自分で作った孫プロセスや置き場
  6. 表示先が詰まったまま、信号も来ないとき（待ち続ける）
子は SIGKILL で止め、terminate() と猶予は使わない（子の SIGTERM は既定の動作で、待っても試験の後始末は
走らない）。止めた試験の一時ディレクトリや孫プロセスは残りうる。

setUpClass が SkipTest を投げるクラスは startTest が呼ばれないので、走っていない試験として失敗になる。
クラスに @unittest.skip を付ける形は、ふつうの skip になる。
"""

import importlib.util
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

TOOL = os.path.abspath(__file__)
TOOL_DIR = os.path.dirname(os.path.realpath(__file__))
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)
RESULT_COUNTS = ('skipped', 'failures', 'errors', 'expectedFailures', 'unexpectedSuccesses')
MODULE_NAME = re.compile(r'test_[A-Za-z0-9_]+')
JOBS = re.compile(r'[1-9][0-9]{0,3}')


class Stopped(Exception):
    """SIGINT か SIGTERM を受け取った。args[0] は番号"""


def block_stop_signals():
    signals = {s for s in (signal.SIGINT, signal.SIGTERM)
               if signal.getsignal(s) != signal.SIG_IGN}
    signal.pthread_sigmask(signal.SIG_BLOCK, signals)
    return signals


def check_stop(signals, seconds=0):
    """seconds まで待ち、信号が届いていれば Stopped を投げる"""
    if not signals:
        time.sleep(seconds)
        return
    info = signal.sigtimedwait(signals, seconds)
    if info is not None:
        raise Stopped(info.si_signo)


def spawn(signals, children, command, **options):
    check_stop(signals)
    child = subprocess.Popen(command, **options)
    children.append(child)
    check_stop(signals)
    return child


def wait_children(signals, children):
    while any(child.poll() is None for child in children):
        check_stop(signals, 0.05)


def run_guarded(signals, body, cleanup):
    number = None
    try:
        try:
            return body()
        except Stopped as stop:
            number = stop.args[0]
    finally:
        try:
            cleanup()
        finally:
            if number is None:
                try:
                    check_stop(signals)
                except Stopped as stop:
                    number = stop.args[0]
            if number is not None:
                raise SystemExit(128 + number)
            signal.pthread_sigmask(signal.SIG_UNBLOCK, signals)


def open_module(name):
    """道具の隣の MODULE.py を開き、開いたものが通常のファイルと確かめて (パス, fd) を返す"""
    path = os.path.join(TOOL_DIR, name + '.py')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError('通常のファイルではない')
    except BaseException:
        os.close(fd)
        raise
    return path, fd


def load_module(name):
    """確かめたファイルから読んだソースを実行する（__pycache__ の古い .pyc を読まない）"""
    sys.path.insert(0, TOOL_DIR)
    path, fd = open_module(name)
    with os.fdopen(fd, 'rb') as stream:
        source = stream.read()
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    exec(compile(source, path, 'exec'), module.__dict__)
    return module


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def custom_suites(suite):
    """標準のままでない束の説明。flatten() で束を開くと、足した run() などが走らなくなる"""
    if type(suite) is not unittest.TestSuite:
        yield type(suite).__name__
        return
    added = set(vars(suite)) - set(vars(unittest.TestSuite()))
    if added:
        yield 'TestSuite（%s を足している）' % '・'.join(sorted(added))
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from custom_suites(item)


def collect(name, report):
    """モジュールの試験を集める。読み込みの失敗、独自の束、別のモジュールの試験があれば report に書いて None"""
    module = load_module(name)
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(module, pattern=name + '.py')
    if loader.errors:
        for error in loader.errors:
            report.write(error + '\n')
        return None
    custom = sorted(set(custom_suites(suite)))
    if custom:
        report.write('ERROR: load_tests が標準の unittest.TestSuite でないものを返しています: %s\n' % ', '.join(custom))
        return None
    tests = list(flatten(suite))
    foreign = [test.id() for test in tests if not test.id().startswith(name + '.')]
    if foreign:
        report.write('ERROR: このモジュールのものではない試験: %s\n' % ', '.join(foreign))
        return None
    return tests


def open_report(path):
    return open(path, 'w', encoding='utf-8', errors='backslashreplace')


def write_json(path, data):
    with open(path, 'x', encoding='utf-8') as stream:
        json.dump(data, stream)


def run_discover(name, report_path, out_path):
    with open_report(report_path) as report:
        tests = collect(name, report)
    if tests is None:
        return 1
    write_json(out_path, [test.id() for test in tests])
    return 0


def run_worker(name, ids_path, index, count, report_path, out_path):
    with open(ids_path, encoding='utf-8') as stream:
        ids = json.load(stream)
    with open_report(report_path) as report:
        tests = collect(name, report)
        if tests is None:
            return 1
        found = [test.id() for test in tests]
        if found != ids:
            report.write('ERROR: 見つけた試験が、発見のときの一覧と違う\n')
            return 1
        ran = []

        class Result(unittest.TextTestResult):
            def startTest(self, test):
                ran.append(test.id())
                super().startTest(test)

        # python3 -m unittest と同じく、-W や PYTHONWARNINGS の指定が無ければ非推奨などの警告も出す
        runner = unittest.TextTestRunner(stream=report, verbosity=2, resultclass=Result,
                                         warnings=None if sys.warnoptions else 'default')
        result = runner.run(unittest.TestSuite(tests[index::count]))
    data = {'ran': ran}
    for key in RESULT_COUNTS:
        data[key] = len(getattr(result, key))
    write_json(out_path, data)
    return 0


def read_json(path):
    try:
        with open(path, encoding='utf-8') as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


def read_ids(path):
    return read_json(path)


def list_difference(assigned, ran):
    """走った id の不足・余分・重複を文にする"""
    missing = sorted(set(assigned) - set(ran))
    extra = sorted(set(ran) - set(assigned))
    duplicate = sorted({name for name in ran if ran.count(name) > 1})
    parts = []
    for label, names in (('不足', missing), ('余分', extra), ('重複', duplicate)):
        if names:
            parts.append('%s %s' % (label, ', '.join(names)))
    return '走った試験が割り振りと違う（%s）' % '; '.join(parts)


def check_result(path, returncode, assigned):
    """実行用の子の結果を照合して (形の正しい結果か None, 失敗の理由のリスト) を返す"""
    data = read_json(path)
    valid = (
        isinstance(data, dict)
        and isinstance(data.get('ran'), list)
        and all(isinstance(name, str) for name in data['ran'])
        and all(type(data.get(key)) is int and data[key] >= 0 for key in RESULT_COUNTS)
    )
    if not valid:
        return None, ['結果不明（有効な結果が得られません。割り振り %d 件、終了コード %s）' % (len(assigned), returncode)]
    reasons = []
    if returncode != 0:
        reasons.append('結果を書いた後に終了コード %s で終わりました' % returncode)
    if sorted(data['ran']) != sorted(assigned):
        reasons.append(list_difference(assigned, data['ran']))
    if data['expectedFailures'] + data['unexpectedSuccesses'] > len(data['ran']):
        reasons.append('expectedFailures と unexpectedSuccesses の合計が走った件数より多い')
    return data, reasons


def write_all(data):
    view = memoryview(data)
    while view:
        view = view[os.write(1, view):]


def show_file(path):
    """path の中身を標準出力に流す。読めなければ False（書き込みの失敗はそのまま投げる）"""
    try:
        source = open(path, 'rb')
    except OSError:
        return False
    with source:
        last = b''
        while True:
            try:
                chunk = source.read(65536)
            except OSError:
                return False
            if not chunk:
                break
            write_all(chunk)
            last = chunk[-1:]
    if last and last != b'\n':
        write_all(b'\n')
    return True


def show_items(path):
    with open(path, 'rb') as stream:
        items = json.load(stream)
    failed = False
    for kind, value in items:
        if kind == 'text':
            write_all((value + '\n').encode('utf-8', 'backslashreplace'))
        elif not show_file(value):
            failed = True
            # 途中まで出した文とつながらないように、いつも改行から始める
            message = '\nERROR: 表示できません: %s\n' % os.path.basename(value)
            write_all(message.encode('utf-8', 'backslashreplace'))
    return 1 if failed else 0


class Parent:
    def __init__(self, name, jobs, signals):
        self.name = name
        self.jobs = jobs
        self.signals = signals
        self.children = []
        self.tmp = None

    def path(self, name):
        return os.path.join(self.tmp, name)

    def empty_files(self, *names):
        """子がどの段階で落ちても表示のときに必ずあるように、親が先に空で作る"""
        paths = [self.path(name) for name in names]
        for path in paths:
            open(path, 'xb').close()
        return paths

    def start(self, args, out_path=None):
        command = [sys.executable, TOOL, *args]
        if out_path is None:
            return spawn(self.signals, self.children, command, stdin=subprocess.DEVNULL)
        with open(out_path, 'wb') as out:
            return spawn(self.signals, self.children, command,
                         stdin=subprocess.DEVNULL, stdout=out, stderr=out)

    def show(self, items):
        order = self.path('order.json')
        write_json(order, items)
        child = self.start(['--show', order])
        wait_children(self.signals, [child])
        return child.returncode

    def body(self):
        started = time.monotonic()
        self.tmp = tempfile.mkdtemp()
        check_stop(self.signals)
        out, report = self.empty_files('discover.out', 'discover.report')
        found = self.path('discover.json')
        discover = self.start(['--discover', self.name, report, found], out_path=out)
        wait_children(self.signals, [discover])
        ids = read_ids(found)
        items = [['file', out], ['file', report]]
        problem = None
        if discover.returncode != 0 or ids is None:
            problem = '試験を見つけられません（終了コード %s）' % discover.returncode
        elif not (isinstance(ids, list) and all(isinstance(name, str) for name in ids)):
            problem = '試験の一覧の形が違います'
        elif not ids:
            problem = '試験が 0 件です'
        elif len(set(ids)) != len(ids):
            problem = '試験の id が重複しています'
        if problem is not None:
            items += [['text', 'ERROR: ' + problem], ['text', 'FAILED (errors=1)']]
            self.show(items)
            return 1
        return self.run_workers(ids, items, started)

    def run_workers(self, ids, items, started):
        count = min(self.jobs, len(ids))
        ids_path = self.path('ids.json')
        write_json(ids_path, ids)
        workers = []
        for index in range(count):
            out, report = self.empty_files('%d.out' % index, '%d.report' % index)
            result = self.path('%d.json' % index)
            args = ['--run', self.name, ids_path, str(index), str(count), report, result]
            workers.append((self.start(args, out_path=out), out, report, result))
        wait_children(self.signals, [worker[0] for worker in workers])

        totals = dict.fromkeys(RESULT_COUNTS, 0)
        ran = 0
        bad = 0
        for index, (child, out, report, result) in enumerate(workers):
            items += [['file', out], ['file', report]]
            data, reasons = check_result(result, child.returncode, ids[index::count])
            if data is not None:
                ran += len(data['ran'])
                for key in RESULT_COUNTS:
                    totals[key] += data[key]
            bad += len(reasons)
            items += [['text', 'ERROR: プロセス %d: %s' % (index + 1, reason)] for reason in reasons]

        errors = totals['errors'] + bad
        success = not (totals['failures'] or errors or totals['unexpectedSuccesses'])
        details = ['%s=%d' % (label, number) for label, number in (
            ('failures', totals['failures']), ('errors', errors), ('skipped', totals['skipped']),
            ('expected failures', totals['expectedFailures']),
            ('unexpected successes', totals['unexpectedSuccesses'])) if number]
        summary = 'OK' if success else 'FAILED'
        if details:
            summary += ' (%s)' % ', '.join(details)
        items += [
            ['text', 'Ran %d tests in %.3fs（%d プロセス）' % (ran, time.monotonic() - started, count)],
            ['text', ''],
            ['text', summary],
        ]
        shown = self.show(items)
        return 0 if success and shown == 0 else 1

    def cleanup(self):
        try:
            for child in self.children:
                child.kill()
            for child in self.children:
                child.wait()
        finally:
            if self.tmp is not None:
                shutil.rmtree(self.tmp)


def usage_error(message):
    print(message, file=sys.stderr)
    return 2


def run_internal(argv):
    signal.pthread_sigmask(signal.SIG_UNBLOCK, set(STOP_SIGNALS))
    mode, rest = argv[0], argv[1:]
    if mode == '--show':
        try:
            os._exit(show_items(rest[0]))
        except BaseException:
            # 標準エラー出力も詰まっていると、例外の表示で止まるので、何も書かずに終わる
            os._exit(1)
    if mode == '--discover':
        return run_discover(*rest)
    name, ids_path, index, count, report, out = rest
    return run_worker(name, ids_path, int(index), int(count), report, out)


def main(argv):
    if argv and argv[0] in ('--discover', '--run', '--show'):
        return run_internal(argv)
    # Python は SIGINT を KeyboardInterrupt に変え、その表示が詰まると止まらないので、既定の動作に戻す。
    # 起動元が止めたまま（ブロックしたまま）の信号も受け取れるようにする
    handled = {s for s in STOP_SIGNALS if signal.getsignal(s) != signal.SIG_IGN}
    for number in handled:
        signal.signal(number, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, handled)
    # 起動元が SIGCHLD を無視していると、子の終了コードを受け取れず、失敗した子も 0 に見える
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)

    if len(argv) != 1 or not MODULE_NAME.fullmatch(argv[0]):
        return usage_error('使い方: %s MODULE（MODULE は test_ で始まる、この道具と同じ場所の試験の名前）'
                           % os.path.basename(TOOL))
    name = argv[0]
    try:
        os.close(open_module(name)[1])
    except OSError as error:
        return usage_error('%s.py を通常のファイルとして開けません: %s' % (name, error))
    value = os.environ.get('TEST_JOBS', '')
    if value and not JOBS.fullmatch(value):
        return usage_error('TEST_JOBS は 1〜9999 の整数です: %r' % value)
    jobs = int(value) if value else min(8, len(os.sched_getaffinity(0)))

    signals = block_stop_signals()
    parent = Parent(name, jobs, signals)
    return run_guarded(signals, parent.body, parent.cleanup)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
