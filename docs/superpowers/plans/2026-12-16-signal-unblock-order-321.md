# launcher を起こす子の信号のブロックの外し方（#321）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 試験の tty の側で信号のブロックを外す順を `setsid()`・`TIOCSCTTY` の後にし、ブロックした親から起こした launcher の子の `SigBlk` が 0 であることを確かめる回帰の試験を足す。

**Architecture:** 2 つの試験ファイル（`tests/test_launch_preflight.py`・`tests/test_c3c_launch.py`）の偽の podman に、呼ばれた時点の `SigBlk` の記録を足し、それぞれに試験を 1 つ足す。試験は自分の中だけ HUP・INT・TERM をブロックし、tty あり・なしの両方で既存の起動の補助（`run_launcher`・`run_c3c`）を通して起こす。c3c 本体は変えない。

**Tech Stack:** Python 3 の unittest、`signal.pthread_sigmask`、Linux の `/proc/self/status`。

**Spec:** `docs/superpowers/specs/2026-12-16-signal-unblock-order-321-design.md`（commit 67a7bce。jj1xgo が 2026-12-16 に承認）

## Context

PR #320（#305 の 2 つ目）で、試験のプロセスが HUP・INT・TERM をブロックしていても信号の試験が通るよう、launcher を起こす子で `unblock_signals()`（`tests/test_launch_preflight.py`）を呼ぶようにした。その PR 後のレビューの Minor 2 件が #321 に残っている。tty の側は外してから `setsid()` するので短い窓があり（Sol M1）、外したことを守る試験が無い（Claude M1）。2026-12-16 にホストで、ブロックした親から起こした bash の子の `SigBlk` は外さなければ `0x4003`、外せば 0（パイプの側も tty の側も、`setsid()`・`TIOCSCTTY` の後に外しても 0）を確かめた。計画者は同じ日に、リポジトリを書かない使い捨ての形で、2 つの `LaunchCase` を HUP・INT・TERM をブロックしたまま `run_launcher(str(self.proj), tty=…)`・`run_c3c(str(self.proj), tty=…)` で tty あり・なしに起こし、4 通りとも rc 0・本起動 1 回・記録 12 件で `sigblk` が無い（`None`）ことを確かめた（Task 1・2 の Step 2 の Expected の根拠）。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（試験のコードを変える計画のため、Task 1 の前に 1 回読み込む）。
- 作業は worktree `.claude/worktrees/signal-unblock-order-321`（ブランチ `worktree-signal-unblock-order-321`、基点 15d2d96、設計 67a7bce）で行う。普段の checkout（リポジトリの直下）では `git switch` しない。
- c3c 本体（`c3c`・`compose.yml` など）は変えない。変えるのは 2 つの試験ファイルだけ。
- `SigBlk` は全体が 0 であることを見る（3 つのビットだけにしない）。設計の「決めたこと」。
- 試験の中でブロックした信号の集合は、`addCleanup` で元の集合（`pthread_sigmask` の戻り値）に戻す。
- 偽の podman の本体は `%` の書式で `state_path` を埋める文字列なので、足すコードに `%` を書かない。改行は `'\\n'` の書き方に合わせる（足すコードには改行の文字列は要らない）。
- ファイルを編集したら、同じターンで `./lint.sh` を回し、rc 0・WARNING 0 を確かめる。
- push は jj1xgo に確かめてから行う。
- この計画の写し `docs/superpowers/plans/2026-12-16-signal-unblock-order-321.md` は、計画者が承認の直後に置いて commit する。実装者は作らず、変えない。

## Review Focus

- テストランナーがすでにほかの信号をブロックしているとき: 試験は `SIG_BLOCK` で足し、終わったら元の集合に戻すので、ほかの試験の前提を変えない（Task 1・2 の試験の `addCleanup`）。
- 記録が 0 件で空振りするとき: 本起動の run がちょうど 1 回あることを見て、podman を呼ぶ経路を通ったことを確かめる（Task 1・2 の試験）。
- subTest の 2 回目（tty=True）が 1 回目の状態を引き継ぐとき: `run_launcher`・`run_entry` は毎回 `calls` を空にし、状態を書き直すので、2 回目の記録は 2 回目のものだけになる（既存の補助のまま）。
- 変異で落ちないとき（試験が実は何も見ていない）: Task 3 で、tty の側と tty でない側の `unblock_signals` を 1 つずつ外して、対応する subTest が落ちることを確かめる。

---

### Task 1: `tests/test_launch_preflight.py` の順と試験

**Files:**
- Modify: `tests/test_launch_preflight.py`（偽の podman `PODMAN`、`LaunchCase.run_launcher` の tty の側の `preexec()`、新しいクラス）

**Interfaces:**
- Consumes: なし
- Produces: 偽の podman の記録に `sigblk`（int。`/proc/self/status` の `SigBlk:` の 16 進を読んだ値）。`unblock_signals()` はこのファイルのまま（`tests/test_c3c_launch.py` が import する）。

- [ ] **Step 1: 失敗する試験を書く**

`LaunchIdentityPreflightTests` の後に足す。

```python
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
```

- [ ] **Step 2: 落ちることを見る**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_launch_preflight.py -k UnblockSignalsTests -v`
Expected: 2 つの subTest とも FAIL（記録に `sigblk` が無く `None` の並びになる）。`returncode` や `main_runs` で落ちたら、起動の形が合っていないので止まって原因を調べる（**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging）。

- [ ] **Step 3: 偽の podman に `sigblk` を記録する**

`PODMAN` の、`/proc/self/status` から `SigIgn:` を読む既存のループで、`SigBlk:` の行も同じ形で `record['sigblk']` に入れる。ループの上のコメントに「#321: `SigBlk`（ブロックしている信号）も残す」を足す。

- [ ] **Step 4: 通ることを見る**

Run: Step 2 と同じ。
Expected: OK（2 つの subTest とも成功）。

- [ ] **Step 5: tty の側の順を直す**

`run_launcher` の `preexec()` を `os.setsid()`、`fcntl.ioctl(slave, termios.TIOCSCTTY, 0)`、`unblock_signals()` の順にする。`unblock_signals()` の docstring の終わりに「tty の側では `setsid()` と `TIOCSCTTY` の後に呼ぶ（外してから `setsid()` までに、親のプロセスグループへの信号を受けないため。#321）。」を足す。

- [ ] **Step 6: ファイル全体を回す**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_launch_preflight.py` と `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_claude_project_launch.py`（`LaunchCase` を受け継ぐ）
Expected: どちらも OK。

- [ ] **Step 7: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、最後の行 `lint OK`。

```bash
git add -- tests/test_launch_preflight.py
git commit -m "test: tty の側で信号のブロックを setsid の後に外し、子の SigBlk を見る試験を足す（#321）" -- tests/test_launch_preflight.py
```

### Task 2: `tests/test_c3c_launch.py` の順と試験

**Files:**
- Modify: `tests/test_c3c_launch.py`（偽の podman `PODMAN`、`LaunchCase.run_entry` の tty の側の `preexec()`、新しいクラス）

**Interfaces:**
- Consumes: Task 1 の `unblock_signals()`（import 済み）
- Produces: このファイルの偽の podman の記録に `sigblk`（Task 1 と同じ意味）

- [ ] **Step 1: 失敗する試験を書く**

`EntryResolutionTests` の前に足す。Task 1 の試験と同じ形で、起こし方と確かめ方だけ次にする。

```python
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
```

このファイルの先頭の import には `signal` が無い（偽の podman の文字列の中の import は別）ので、`import shutil` の後に `import signal` を足す。

- [ ] **Step 2: 落ちることを見る**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -k UnblockSignalsTests -v`
Expected: 2 つの subTest とも FAIL（`sigblk` が `None`）。`assert_single_run` で落ちたら、Task 1 の Step 2 と同じく止まって原因を調べる。

- [ ] **Step 3: 偽の podman に `sigblk` を記録する**

`PODMAN` の、`record = {...}` を作った後、`#281` のコメントの前に、`/proc/self/status` を読んで `SigBlk:` の行を `record['sigblk']` に入れる 4 行を足す（Task 1 の `SigIgn` の読み方と同じ形）。上に「#321: 呼ばれた時点でブロックしている信号（/proc/self/status の SigBlk）。」のコメントを付ける。

- [ ] **Step 4: 通ることを見る**

Run: Step 2 と同じ。
Expected: OK。

- [ ] **Step 5: tty の側の順を直す**

`run_entry` の `preexec()` を Task 1 の Step 5 と同じ順にする。

- [ ] **Step 6: ファイル全体を回す**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py`
Expected: OK。

- [ ] **Step 7: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。

```bash
git add -- tests/test_c3c_launch.py
git commit -m "test: c3c の入口の試験も、tty の側で信号のブロックを setsid の後に外し、子の SigBlk を見る（#321）" -- tests/test_c3c_launch.py
```

### Task 3: 変異の確かめ、全体の確かめ、計画の写し、PR

**Files:**
- 変更するファイルは無い。変異の確かめでは 2 つの試験ファイルを一時的に変え、`git restore` で戻す（作業ツリーが clean で、Task 1・2 を commit 済みのときだけ行う）

**Interfaces:**
- Consumes: Task 1・2 の試験
- Produces: PR

- [ ] **Step 1: 変異で落ちることを見る（2 ファイル × 2 つの側）**

作業ツリーが clean であることを `git status --porcelain` で確かめてから、次の 4 通りを 1 つずつ行う。それぞれ、変えて、そのファイルの `-k UnblockSignalsTests -v` を回し、`git restore -- <ファイル>` で戻す。

| 変異 | Expected |
|---|---|
| `tests/test_launch_preflight.py` の tty の側の `preexec()` から `unblock_signals()` の行を消す | `tty=True` の subTest だけ FAIL（`sigblk` が 0 でない） |
| `tests/test_launch_preflight.py` の tty でない側の `preexec_fn=unblock_signals` を消す | `tty=False` の subTest だけ FAIL |
| `tests/test_c3c_launch.py` の tty の側から同じく消す | `tty=True` だけ FAIL |
| `tests/test_c3c_launch.py` の tty でない側から同じく消す | `tty=False` だけ FAIL |

4 通りの後に `git status --porcelain` が空であることを確かめる。結果（どの subTest が落ちたか、`sigblk` の値）を PR 本文に書く。

- [ ] **Step 2: 全体の確かめ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。
Run: `./test-build.sh --launcher-only` → 最後の集計が `FAIL=0`。
コンテナのビルドなど、ほかの `test-build.sh` のモードは not run（試験のファイルだけの変更のため）と PR 本文に書く。

- [ ] **Step 3: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch（push して PR を作る選択肢を名前で選ぶ）

push の前に jj1xgo に確かめる。PR の題は「test: launcher を起こす子の信号のブロックを setsid の後に外し、回帰の試験を足す（#321）」、本文は `Closes #321`、変更、変異の確かめの結果、検証（実行したものと not run）、区分 軽量で PR 前のレビューなし・PR 後の二重レビューはこれから作成に関わっていないセッションで行うこと、署名 `— Claude Sonnet 5.5（実装）、Claude Opus 5.5（計画） (c3c)`（実効モデルを transcript で確かめてから書く）。

- [ ] **Step 4: handover**

handover skill で、PR 後の二重レビュー（作成に関わっていない対話セッション。Claude → Sol → Astra）を次の一手の先頭に書く。台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。

---

区分: 軽量（変えるのは試験のファイル 2 つだけで、c3c 本体・権限・秘密・`~/.claude` に触れない、影響が局所的な変更。計画レビューと PR 前のレビューはなく、PR 後の二重レビューだけ）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、設計判断は設計で済み、ホスト専用でもない。計画が試験のコードと Expected まで決めているので 6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。push は Step 3 で jj1xgo に確かめる）
実装: Sonnet（jj1xgo 指定。2026-12-16 に AskUserQuestion で推奨の Sonnet を選んだ。計画者のセッションは handover で渡し、新しいセッションで Sonnet に切り替えて実装する）
