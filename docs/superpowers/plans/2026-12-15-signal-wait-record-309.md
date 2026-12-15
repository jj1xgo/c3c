# HUP・TERM でも記録の書き換えを終えてから止まる（#309）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

台帳と承認の記録の書き換え（`c3c` の `clean_project()`・`write_claude_project_record()`・`write_mcp_approval_record()`）の途中で HUP・TERM が届くと、今は本体が先に死に、信号を無視した subshell が後から `mv` する。本体が終わった後に走らせた別の c3c の削除が、遅れて来た `mv` で取り消されうる（#309。#301・#306 の残り）。jj1xgo が 2026-12-15 に、直し方「A. 書き終えてから止まる」を選び、設計を承認した。

**Goal:** 3 か所の書き換えの間だけ、本体も HUP・TERM で書き終えてから exit 129・143 で止まるようにし、本体が終わった時点で書き換えが済んでいることを試験で確かめる。

**Architecture:** 本体のシェルに、subshell を fork する直前に `trap 'trap "" HUP INT TERM; exit 129' HUP`・`trap 'trap "" HUP INT TERM; exit 143' TERM` を掛け、subshell が終わった直後に `trap - HUP TERM` で既定へ戻す。bash は前面の子が終わってから trap を走らせるので、書き換えの後に止まる。subshell の中の `trap '' HUP INT TERM` はそのまま残す。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、Python unittest（`tests/test_claude_project_launch.py`。`LaunchCase` と fake podman は `tests/test_launch_preflight.py`）。

**Spec:** `docs/superpowers/specs/2026-12-15-signal-wait-record-309-design.md`（ブランチ `worktree-signal-wait-record-309` の 4266467）

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/signal-wait-record-309`（c3c の checkout からの相対。ブランチ `worktree-signal-wait-record-309`、基点 62f981b）。`~/Projects/c3c` の checkout を切り替えない（`~/bin/c3c` がそこを指す）。
- `c3c` を変える前に `docs/development-invariants.md` の 26・28・29 行目（承認の記録、起動台帳）と、起動の身元情報の項（「本起動の前に HUP を無視にしない」）を読む。
- trap の文（逐語）: HUP は `trap 'trap "" HUP INT TERM; exit 129' HUP`、TERM は `trap 'trap "" HUP INT TERM; exit 143' TERM`、戻しは `trap - HUP TERM`。INT（58 行目の `trap 'exit 1' INT`）は触らない。
- 本体に足すのは trap だけで、本体に `trap ''`（無視）を足さない。subshell の中の `trap '' HUP INT TERM` は消さない・動かさない。
- 掛けてから戻すまでの間に、subshell 以外の処理をはさまない。subshell が失敗した経路でも戻す（戻す前に `return`・`exit` しない）。
- 3 か所は本起動の trap（`prepare_launch_identity()`、3738 行目で呼ぶ）より前で呼ばれ、その時点で本体に HUP・TERM の trap は無い。戻す先が既定でよいのはこのためで、その旨を関数の注釈と不変条件に書く。
  - 実装の後の追記（2026-12-15）: PR 前レビューの Sol の Important（起動の前に `BASH_ENV` などで掛かっていた HUP・TERM の trap が書き換えの後に消える）を受け、jj1xgo が AskUserQuestion で「冒頭で既定に戻す」を選んだ。`c3c` の冒頭（`trap 'exit 1' INT` の直後）で `trap - HUP TERM` を実行し、起動の前の trap を受け継がない（INT と同じ）。戻す先が既定でよい根拠は、この冒頭の `trap - HUP TERM` と、本起動の trap より前でしか呼ばないことの 2 つになる（50c0ac3。試験は `test_hup_term_traps_from_before_launch_are_not_inherited`）。
- `set -euo pipefail` の下なので、subshell の rc は `rc=0; ( … ) || rc=$?` の形で取る。新しい変数の名前を足したら、冒頭の `export -n` の内部の変数の名前の一覧（#292）にも足し、`test_c3c_internal_names.py` で一致を確かめる（`rc` は一覧に既にある）。
- 試験の単独の実行は `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k <語> -v` の形にする（`tests/` に `__init__.py` が無いため）。`-v` の出力で、信号の試験が `skipped` になっていないことも見る（試験のプロセスが信号を無視していたり `jq` が無かったりすると skip になり、rc 0 でも見ていないことになる）。skip が出たら、その試験を `not run` として理由と一緒に報告する。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す（root `AGENTS.md`）。このホストで回すので、Expected は rc 0 で、WARN・SKIP・ERROR の行が無いこと（コンテナ内の開発イメージの版の WARNING の例外は当たらない）。Compose 検証や ruff を飛ばした SKIP が出たら、その検査を `not run` として理由と一緒に報告する。
- 日本語で書く（README「表記」節）。
- 範囲の外: SIGKILL での止まり方そのもの（文書に限界として書くだけ）、並行して走る 2 つの c3c の競合、#308、#305 の SigBlk の件。
- Step 2（直す前の失敗の確かめ）の結果が Expected と違ったら（直す前なのに `alive` が出る、見張りの試験が直す前に落ちる、など）、先へ進まずに止まって jj1xgo に報告する。
- commit: この計画の承認を、計画に書いた commit（計画と計画レビューの資料の保存、Task 1・2 の Step 6、Task 3 Step 3 のレビューの直し）の確認とする（c3c の `.claude/AGENTS.md` の「確認なしに自動コミットしない」）。push は別に jj1xgo に確かめる。
- 計画の置き場: 承認の後、この計画を `docs/superpowers/plans/2026-12-15-signal-wait-record-309.md` に、計画レビューの版と生の出力を `docs/superpowers/plans/2026-12-15-signal-wait-record-309/` に写し（ホストの絶対パスを外す）、ブランチに commit する（c3c の `.claude/AGENTS.md`）。
- subagent-driven-development で実装するときは、Task 3 の Step 3 以降（レビュー、push、PR、handover）はコントローラが行い、実装担当のサブエージェントに渡さず、外したことを台帳に Ruling で書く（グローバル指示）。

## Review Focus

- `nohup` の下（HUP を無視して起動）: trap は掛からず `trap -` も効かない。今までどおり止まらずに進む。試験は、試験のプロセスがその信号を無視していれば skip する（Task 1・2 のどの信号の試験にも入れる）。
- 戻し忘れ・戻し誤り（`trap - TERM` だけにするなど）: 書き換えの後に HUP・TERM が届いたとき、今までどおりすぐ死ぬ（rc −1・−15）。戻し忘れると 129・143 になる。Task 1・2 の「戻した後」の試験で、HUP と TERM の両方を見る。
- 書き換えが失敗した経路（`mv` の失敗など）: trap を戻してからエラーで止まる。失敗の直後に止まるので、戻しを省いた実装でも既存の試験（`test_mcp_record_write_failure_keeps_old_record_and_cleans_temp` など）は通る。戻しがエラーの分岐より前にあることは、PR 前のレビューで確かめる項目にする。
- 端末を閉じたときに HUP が 2 回届く: 待っている間に届いた 2 回は 1 つの保留にまとまり、exit の途中に届く 2 発目の手当て（trap の中で先に無視にする）は試験で再現しにくい。設計の模型（50 ms あけて 2 回、`mv` の後に rc 129）で確かめた事実として扱い、c3c の試験は足さない。trap の文は `prepare_launch_identity()`（2560〜2562 行目）と同じ形にする。
- ゾンビの launcher: 試験の親（`communicate`）は出力のパイプが閉じるまで launcher を回収しないので、死んだ launcher も `kill -0` では生きて見える。生死は `/proc/<pid>/stat` の状態（3 つ目の欄が `Z` でない）で見る。記録するのは本物の `mv` が成功した直後にする（直前に記録すると、記録の直後に launcher が止まり `mv` が後から終わる形でも通る）。

---

### Task 1: 共通の関数と、`--clean <dir>` の台帳の書き換え（#306 の分）

**Files:**
- Modify: `c3c`（58 行目の `trap 'exit 1' INT` の直後に 2 つの関数、`clean_project()` の 452〜489 行目付近）
- Modify: `tests/test_claude_project_launch.py`（`ClaudeProjectLaunchCase` に 2 つの道具、`LedgerCleanSignalTests`）
- Modify: `README.md`（186・906 行目）、`docs/development-invariants.md`（29 行目）

**Interfaces:**
- Produces（`c3c`）: `defer_hup_term()`（引数なし、rc 0。上の 2 つの trap を掛ける）と `restore_hup_term()`（引数なし、rc 0。`trap - HUP TERM`）。Task 2 も使う。
- Produces（試験、`ClaudeProjectLaunchCase` に置く）:
  - `record_launcher_alive_after_mv(self, match_cwd=None, match_dest=None) -> tuple[str, Path]`。偽の `mv` を `self.root / 'fake-mv-alive'` に作り、そのディレクトリ（PATH の先頭に足す 1 項目）と記録の先 `self.root / 'mv-launcher-state'` を返す。呼ぶたびに記録の先を空にする。偽の `mv` は、引数の最後（移し先）が `match_dest` と等しいか、cwd が `*/<match_cwd>` のときだけ、0.5 秒待ってから本物の `mv` を実行し、その rc が 0 なら、自分のプロセスグループの先頭（= launcher。`run_launcher` が setsid・`start_new_session` で先頭にする。pgid は `/proc/$$/stat` の 5 つ目の欄）の `/proc/<pgid>/stat` が読めて状態（3 つ目の欄）が `Z` でなければ `alive`、それ以外は `dead` を記録の先に 1 行足し、本物の `mv` の rc で終わる。当たらない呼び出しは本物の `mv` を exec する。
  - `signal_group_in(self, wrapped, match_args_prefix, signame, extra_check='') -> str`。偽のコマンド `wrapped`（`podman` か `od`）を `self.root / ('fake-' + wrapped + '-' + signame)` に作り、そのディレクトリを返す。引数の先頭が `match_args_prefix`（空白区切りの文字列。空なら常に）に当たり、`extra_check`（sh の条件式。空なら常に真）が真のときだけ、`trap '' <signame>; kill -s <signame> 0` してから、どの呼び出しでも PATH の残りの本物（`podman` は `self.bin / 'podman'`、`od` は `shutil.which('od')`）を exec する。Task 2 も使う。

- [ ] **Step 0: 直す前の lint を控える**

Run: `./lint.sh` と `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k CheckTests -v`
Expected: lint は rc 0、WARN・SKIP・ERROR の行なし。`CheckTests`（隔離環境で `--check` を走らせる試験）は全て PASS。どちらも結果を控える（直す前の裏取り。root `AGENTS.md`「バグ修正」）。#309 そのものは `--check` に出ない不具合なので、再現の記録は Step 2 の試験の失敗にする。

- [ ] **Step 1: 失敗する試験を書く**

`LedgerCleanSignalTests` の `test_ledger_rewrite_survives_group_signal` に、mv の後の生死を足す（既存の一時ファイル・中身・600・prune の確かめは残す）:

```python
for sig in ('HUP', 'TERM', 'INT'):
    with self.subTest(sig=sig):
        # 既存の skip と一時ファイルの掃除はそのまま
        expected = self.write_ledger()
        mv_dir, state = self.record_launcher_alive_after_mv(match_dest=str(self.ledger()))
        path = mv_dir + ':' + self.signal_group_in_ledger_mktemp(sig)
        result = self.run_launcher('--clean', str(self.proj), env_extra={'PATH': path})
        # 既存の 4 つの assert（一時ファイル、中身、600、prune なし）
        self.assertEqual(state.read_text().split(), ['alive'], result.stderr)
        self.assertEqual(result.returncode, {'HUP': 129, 'TERM': 143, 'INT': 1}[sig], result.stderr)
```

注釈の「HUP・TERM では本体はその信号で終わる（trap で exit するのでない）。本体と subshell の終わる順は見ない」を、「HUP・TERM でも本体は mv が終わった後に 129・143 で終わる（#309）。順は mv の直後の launcher の状態で見る」に直す。

同じクラスに足す:

```python
def test_hup_term_restored_after_ledger_rewrite(self):
    # #309: 書き換えの後（podman image prune の途中）の HUP・TERM では、今までどおり launcher がすぐ死ぬ（trap を戻した）。
    bits = {'HUP': 1 << 0, 'TERM': 1 << 14}
    for sig in ('HUP', 'TERM'):
        with self.subTest(sig=sig):
            if self.own_sigign() & bits[sig]:
                self.skipTest(f'試験のプロセスが {sig} を無視している（受け継ぐと launcher が止まらない）')
            expected = self.write_ledger()
            wrapper = self.signal_group_in('podman', 'image prune', sig)
            result = self.run_launcher('--clean', str(self.proj), env_extra={'PATH': wrapper + ':' + self.env['PATH']})
            self.assertEqual(self.ledger().read_text(), expected)
            self.assertEqual(result.returncode, -getattr(signal, 'SIG' + sig), result.stderr)
```

- [ ] **Step 2: 失敗を確かめる（Task 1 の製品の変更の前。基点 62f981b の `c3c` と、設計の commit 2 つだけのブランチ）**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k LedgerCleanSignal -v`
Expected: `test_ledger_rewrite_survives_group_signal` の HUP・TERM が FAIL（`['dead'] != ['alive']`、または rc が −1・−15）。INT は PASS。`test_hup_term_restored_after_ledger_rewrite` は HUP・TERM とも PASS（直す前から trap が無いため。戻し忘れの見張り）。`test_ledger_rewrite_does_not_leak_signal_ignore` は PASS。失敗の出力と、その時点の HEAD の SHA を控える（PR 本文に書く）。

- [ ] **Step 3: `c3c` を直す**

- 58 行目の直後に `defer_hup_term()` と `restore_hup_term()` を置く。注釈に、使う場面（記録の書き換えの subshell の前後）、戻す先が既定でよい理由（本起動の trap より前でしか呼ばない。後で呼ぶようにするなら戻し方を見直す）、本体に掛けるのは無視でなく trap で子へ漏れないことを書く。
- `clean_project()` の台帳の書き換えを、`local rc=0` → `defer_hup_term` → `( … ) || rc=$?` → `restore_hup_term` → `(( rc == 0 )) || return 1` の形にする。
- 注釈を直す: subshell の前の「trap はこのサブシェルだけに閉じ」（454 行目付近）を、「EXIT の trap と信号の無視はこのサブシェルだけに閉じ」に限定する。subshell の中の「HUP・TERM では本体がすぐ止まり、ここが書き終える」を、「HUP・TERM でも、本体は defer_hup_term の trap でここが書き終えた後に止まる（#309）」に直す。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: Step 2 と同じ。
Expected: `LedgerCleanSignalTests` が全て PASS で、`skipped` が無い。

- [ ] **Step 5: 文書を直す（台帳の分だけ）**

- README 186 行目: 「端末を閉じたときと TERM では c3c はすぐに止まり、台帳の書き換えだけが終わる」を、Ctrl-C と同じく書き換えを終えてから止まる（終了コードは端末を閉じたとき 129、TERM 143）に直す。「どちらの場合も、その後の dangling イメージの整理は行わない」と `nohup` の但し書きは残す。既知の限界（#309）の文を消し、代わりに「SIGKILL で止められたときは、書き換えが c3c の終了の後に終わりうる」を限界として 1 文足す。
- README 906 行目: `LedgerCleanSignalTests` の説明に、「launcher が書き換えを終えてから止まること、書き換えの後は HUP・TERM の trap を戻していること」を足す。
- 不変条件 29 行目: 「本体が HUP・TERM を受け取ったとき … 台帳の変更（削除など）を取り消しうる（既知の限界。#301 の承認の記録も同じ形。#309）」のうち、台帳の分を、書き換えの間は本体に `defer_hup_term()`・`restore_hup_term()` で trap を掛けて書き終えてから止まること、掛けてから戻すまでに subshell 以外をはさまないこと、戻す先が既定でよい理由（本起動の trap より前でしか呼ばない）に置き換える。SIGKILL の限界を 1 文足す。「#301 の承認の記録も同じ形（#309）」の限界は、この Task では残す（Task 2 で消す）。

- [ ] **Step 6: lint と commit**

Run: `./lint.sh`
Expected: rc 0、WARN・SKIP・ERROR の行なし。

```bash
git add c3c tests/test_claude_project_launch.py README.md docs/development-invariants.md
git commit -m "fix: --clean <dir> の台帳の書き換えを、HUP・TERM でも書き終えてから止まる（#309）"
```

---

### Task 2: 承認の記録の 2 か所（#301 の分）

**Files:**
- Modify: `c3c`（`write_claude_project_record()` 1341 行目付近、`write_mcp_approval_record()` 2801 行目付近）
- Modify: `tests/test_claude_project_launch.py`（`assert_record_survives_group_signal`、`ApprovalTests` と `ApprovalStoreSymlinkTests`）
- Modify: `README.md`（549・906 行目）、`docs/development-invariants.md`（26・28・29 行目）

**Interfaces:**
- Consumes: Task 1 の `defer_hup_term()`・`restore_hup_term()`、`record_launcher_alive_after_mv(match_cwd=…)`、`signal_group_in('od', '', sig, extra_check=…)`。

- [ ] **Step 1: 失敗する試験を書く**

- `assert_record_survives_group_signal(self, directory_name, record, check_content)`: 各 subTest の中で（subTest ごとに記録の先が空になるよう、ループの中で）`record_launcher_alive_after_mv(match_cwd=directory_name)` を呼び、その偽の `mv` のディレクトリを `signal_group_in_mktemp` の PATH の先に足す。各 subTest で記録の先が `['alive']` であることを見る。HUP・TERM の `assertNotEqual(result.returncode, 0)` を、HUP は 129、TERM は 143 に締める（INT の 1 はそのまま）。
- 戻し忘れの見張りを 2 つ足す。どちらも HUP・TERM の subTest を持ち、試験のプロセスがその信号を無視していれば skip する（Task 1 の `test_hup_term_restored_after_ledger_rewrite` と同じ形）:
  - `ApprovalTests.test_hup_term_restored_after_claude_record_write`: `signal_group_in('od', '', sig, extra_check=f'[ -f {shlex.quote(str(self.claude_record()))} ]')` の偽の `od`（書き込みの後・本起動の trap の前に呼ばれる `choose_main_run_name()` の `od`。`record_od_sigign` の注釈を参照）を PATH の先に置き、`self.launch(tty=True, answer='y', env_extra={'PATH': …})` で起動する。記録が書かれていること（`check` と同じ中身）、本起動に進まないこと（`main_runs() == []`）、rc が `-getattr(signal, 'SIG' + sig)` であることを見る。
  - `ApprovalStoreSymlinkTests.test_hup_term_restored_after_mcp_record_write`: 先に `self.use_mcp()` を呼び（Claude の記録は count=0 で書かれない）、`extra_check` を MCP の記録（`self.store / self.project_name()`）の有無にして、上と同じ形で見る。

- [ ] **Step 2: 失敗を確かめる（Task 1 の commit の後、Task 2 の製品の変更の前）**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k record_write_survives_group_signal -v`
Expected: `test_claude_record_write_survives_group_signal` と `test_mcp_record_write_survives_group_signal` の HUP・TERM が FAIL（`['dead'] != ['alive']` か rc）。INT は PASS。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k hup_term_restored -v`
Expected: 3 つとも（Task 1 の台帳の分を含む）HUP・TERM で PASS（見張り）。`skipped` が無い。

失敗の出力と、その時点の HEAD の SHA を控える。

- [ ] **Step 3: `c3c` を直す**

2 つの関数を、`local hash="$1" tmp rc=0` → `defer_hup_term` → `( … ) || rc=$?` → `restore_hup_term` → `if (( rc != 0 )); then echo "ERROR: …（今の文のまま）" >&2; exit 1; fi` の形にする。subshell の中の注釈と関数の前の注釈（#301）に、HUP・TERM でも本体は書き終えた後に止まること（#309）を足す。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_*.py' -v`
Expected: 全て PASS（`test_claude_record_write_does_not_leak_signal_ignore`、`test_signal_ignore_does_not_leak_to_later_commands`、`test_mcp_record_write_failure_keeps_old_record_and_cleans_temp` を含む）。信号の試験と見張りに `skipped` が無い。

- [ ] **Step 5: 文書を直す（承認の記録の分）**

- README 549 行目: 「端末を閉じたときと TERM では c3c はすぐに止まり、記録だけが書き終わる」を、書き終えてから起動を止める（129・143）に直す。「SIGKILL で止められたときは、記録の書き込みが c3c の終了の後に終わりうる」を限界として 1 文足す。
- README 906 行目: `ApprovalTests` と `ApprovalStoreSymlinkTests` の説明に、「launcher が書き込みを終えてから止まること、書き込みの後は HUP・TERM の trap を戻していること」を足す。
- 不変条件 26・28 行目: 書き込みの間は本体に `defer_hup_term()`・`restore_hup_term()` で trap を掛けて書き終えてから止まること、本体に掛けるのは無視でなく trap なので「無視を subshell の外へ広げない」と身元情報の項の「本起動の前に HUP を無視にしない」に当たらないことを足す。SIGKILL の限界を 1 文足す。
- 不変条件 29 行目: Task 1 で残した「#301 の承認の記録も同じ形（#309）」の限界を消す。

- [ ] **Step 6: lint と commit**

Run: `./lint.sh` と `grep -n '#309' README.md docs/development-invariants.md`
Expected: lint は rc 0、WARN・SKIP・ERROR の行なし。grep は「既知の限界」の文を 1 行も出さない（#309 を参照する残りの行があれば、新しい振る舞いの説明であることを確かめる）。

```bash
git add c3c tests/test_claude_project_launch.py README.md docs/development-invariants.md
git commit -m "fix: 承認の記録の書き込みを、HUP・TERM でも書き終えてから止まる（#309、#301）"
```

---

### Task 3: 全体の検証、PR 前の二重レビュー、PR

**Files:** なし（レビューの指摘の直しは該当のファイル）

- [ ] **Step 1: 全体の検証**

Run: `./test-build.sh --launcher-only` と `./lint.sh`
Expected: どちらも失敗 0（lint は rc 0・WARN・SKIP・ERROR の行なし）。

`--launcher-only` は試験を `-v` なしで回すので、どの試験が skip されたかはわからない。信号の試験は、別に `-v` で回して詳細を控える:

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k survives_group_signal -k hup_term_restored -v`（出力をセッションの scratchpad に保存して控える）
Expected: 6 つの試験（台帳・Claude・MCP の 3 つの `…survives_group_signal` と、台帳・Claude・MCP の 3 つの `test_hup_term_restored_after_…`）が全て `ok` で、`skipped` の行が無い。skip があれば、その試験と理由を控える。

走らなかった検査（skip した試験、lint の Compose 検証や ruff の SKIP）があれば、どれも Step 5 の PR 本文に `not run`・理由・ほかに確かめられる場所（CI の `lint.sh`〈`LINT_REQUIRE_RUFF=1`〉と `--launcher-only` など）と一緒に書く。

- [ ] **Step 2: 実機の確かめの判断を書く**

README 906 行目は、承認の記録と台帳の書き換えの変更を `--launcher-only` の範囲とし、実機の確かめを求めていない。実機の `--clean <dir>` は実 podman の `image prune -f` を走らせるので、行わない（`not run`、理由を PR 本文に書く）。

- [ ] **Step 3: PR 前の二重レビュー（区分が境界）**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review（結果を受け取るとき）

`claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）と `codex-review` skill（`~/.agents/skills/codex-review/SKILL.md`。`codex-review.sh --provider openai -m gpt-6.2-sol`、起動の前にホストの Sol の認定を照合する）で、基点 62f981b から head までの差分（`docs/superpowers/` を除く）を、Claude → Codex の順に background で続けて起動する。Codex 側が「Codex 側だけが使えないときの例外」で `not run` になったら、理由と事後レビューの段を PR 本文に書く。依頼文に、Review Focus の「書き換えが失敗した経路で、戻しがエラーの分岐より前にあること」を確かめる項目を入れる。結果を受け取ったら、採否と併せて Critical・Important の当否を付ける（`~/.agents/skills/review-data/SKILL.md`）。Critical・Important を直し、`fix: #309 の PR 前レビューの指摘を直す（…）` の形で commit し、Step 1 を回し直してから確認限定巡を頼む。確認限定巡を終えた head の SHA を控える。

- [ ] **Step 4: 当否の見直しと記録**

`review-data` の SKILL.md の手順で、Step 3 で付けられなかった当否を見直し、表と台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に書く。

- [ ] **Step 5: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

finishing では「push して PR を作る」選択肢を名前で選ぶ。push の前に jj1xgo に確かめ、push する SHA が Step 3 で控えた SHA と同じことを確かめる。PR 本文に、変更の要約、Task 1・2 の Step 2 の直す前の失敗（SHA 付き）、検証の結果、`not run`（実機と、Step 1 で控えた走らなかった検査。どれも理由とほかに確かめられる場所を添える）、二重レビューの判定と未対応の Minor を書き、`Closes #309` を入れ、末尾に `— <実効モデル名> (c3c)` の署名を書く。Claude と Codex のレビューの全文を PR コメントに投稿する（ホストの絶対パスを外す）。#305 に、終わる順を見ていない件がこの PR の試験で埋まった旨のコメントを足すかを jj1xgo に聞く。

- [ ] **Step 6: 完了の報告とタグの判断**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

HUP・TERM での終わり方（信号で死ぬ → exit 129・143）が利用者から見える変化なので、README「バージョニング」節で番号を判定し（見込みは PATCH）、マージの後にタグを提案するかを根拠と一緒に報告に書く（root `AGENTS.md`。タグは承認後に作る）。handover を書き、PR 後の二重レビューは作成に関わっていない対話セッションに渡す。

## Verification

- Task 1・2 の Step 2 で、直す前に HUP・TERM の「mv の直後に launcher が生きている」試験が落ちること（Task 1 は基点の `c3c`、Task 2 は Task 1 の commit の後の `c3c`）。
- `./test-build.sh --launcher-only` と `./lint.sh` が失敗 0 で、信号の試験に skip が無いこと。
- `grep -n '#309\|SIGKILL' README.md docs/development-invariants.md` で、#309 の既知の限界の文が無く、README 186・549 行目と不変条件 26・28・29 行目に SIGKILL の限界があること。

## 計画レビューの記録

- Self-Review: Task 1 Step 1 の試験の例の「…」の仮置き 2 つを具体的な手順に直した（skip と掃除、包みの作り方）。HUP を 2 回送る場合を試験の例に組み込んだ（レビューの後に、まとまって 1 回になるので外した）
- 版: `2026-12-15-signal-wait-record-309/plan-initial.md`
- Claude（claude-opus-5-5・claude-fable-5-2、session `c0866cba-feab-4de0-a5d3-82dbb19525c5`、所要 580 秒、4.81 USD）: 修正後に渡せる。生の出力 `2026-12-15-signal-wait-record-309/claude-initial.md`
  - I1 不変条件と README に SIGKILL の文が無く「残す」では何も書かれない → 採用（README 186・549 と不変条件 26・28・29 に「足す」にし、Verification を grep で確かめる形にした。grep で 0 件を確かめた）
  - M1 Task 1 の commit で承認の記録の限界が消え、906 の説明が古い → 採用（29 行目の承認の記録の分は Task 2 で消す。906 の `LedgerCleanSignalTests` の分は Task 1 で直す）
  - M2 試験の書きかけ・置くクラス・skip・呼ぶ位置 → 採用（`signal_group_in` の Interfaces を決め、クラスと skip と subTest の中で呼ぶことを書いた）
  - M3 MCP の見張りに `approve_claude()` は要らない → 採用（`use_mcp()` が count=0 にすることを確かめて外した）
  - M4 HUP 2 回の subTest は 1 回にまとまる → 採用（subTest を外し、設計の模型の事実として Review Focus に書いた）
  - M5 Step 2 が Expected と違うときの扱い → 採用（止まって jj1xgo に報告する、と Global Constraints に書いた）
  - M6 REQUIRED SUB-SKILL の置き場所 → 採用（Task 3 Step 5・6 の先頭へ移し、finishing の選択肢を名前で選ぶ旨を足した）
  - M7 タグの判断 → 採用（Task 3 Step 6）
  - M8 Verification のコマンド、直しの commit の形 → 採用。区分の行の位置 → 不採用（plan-review の記録の雛形が、記録の節を区分・推奨実装の行より前に置く形のため）
- Codex（gpt-6.2-sol、所要 244 秒、128,217 tokens）: 修正後に渡せる。生の出力 `2026-12-15-signal-wait-record-309/codex-sol-initial.md`
  - I1 生死を本物の `mv` の直前に記録すると、記録の直後に launcher が止まる形でも通る → 採用（`mv` が成功した直後に記録する `record_launcher_alive_after_mv` に改めた）
  - I2 Task 2 の見張りに `tty=True` が無い、Step 2 の選び方で見張りが走らない → 採用（`self.launch(tty=True, answer='y', …)`、MCP は `ApprovalStoreSymlinkTests` に置き、Step 2 を 2 つのコマンドに分けた。`run_launcher` の既定が `tty=False` であることを確かめた）
  - I3 見張りが TERM だけで、`trap - TERM` の誤りを見つけない → 採用（3 経路とも HUP・TERM の subTest にした）
  - I4 lint の Expected の例外と、skip の見落とし → 採用（ホストで回すので版の例外は当たらないこと、SKIP は `not run` として報告すること、`-v` とログで skip が無いことを見ることを書いた）
  - I5 commit の確認、当否の付け方、例外の `not run`、署名 → 採用（計画の承認を計画に書いた commit の確認とする旨、Step 3 で当否を付ける、例外の扱い、署名を書いた）
  - M1 HUP 2 回の間隔、台帳の生死の試験を既存の試験にまとめる → 採用（2 回の subTest を外し、生死を既存の `test_ledger_rewrite_survives_group_signal` に足した）
  - M2 スキルの指定の位置と完了の報告、Ruling → 採用（systematic-debugging は、Step 2 の想定外は止まって報告すると決めたので指定しない）
  - M3 タグの判断 → 採用（Claude M7 と同じ）
- Codex（gpt-6.3-astra、所要 191 秒、110,829 tokens）: 修正後に渡せる。生の出力 `2026-12-15-signal-wait-record-309/codex-astra-initial.md`
  - I1 承認の記録の見張りに skip と `tty=True` が無い → 採用（Sol I2 と同じ）
  - I2 Step 2 の選び方、直す前の対象の SHA、直す前の lint と `--check` → 採用（Step 2 を分け、対象を「基点」「Task 1 の commit の後」と分けて SHA を控える。Task 1 Step 0 で直す前の lint を控える。`--check` は #309 を出さないので使わず、理由を書いた）
  - I3 commit の確認の範囲と、レビューの直しの commit → 採用（Sol I5 と同じ。Step 3 に直しの commit と回し直しを書いた）
  - I4 スキルの指定の位置 → 採用（Claude M6 と同じ。Claude・Sol は Minor で、深刻度は重い方の Important を採った）
  - M1 台帳の試験を既存の試験にまとめる → 採用
  - M2 `wrapper_dir` が未定義 → 採用（`signal_group_in` を決めた）
  - M3 HUP 2 回 → 採用（Claude M4 と同じ）
  - M4 失敗の経路の戻しは既存の試験で見られない → 採用（Review Focus を直し、PR 前のレビューで確かめる項目にした）
  - M5 454 行目の注釈、906 の `ApprovalStoreSymlinkTests`、署名と SKILL.md のパス → 採用
- 確認限定巡 1: Codex（gpt-6.2-sol、I1〜I5、所要 52 秒、52,641 tokens）→ I1・I2・I3・I5 は直った。I4 が一部残る（`--launcher-only` は `-v` なしで skip した試験を特定できない、PR 本文に走らなかった検査の理由と確かめられる場所を書く手順が無い）。修正後に渡せる。生の出力 `2026-12-15-signal-wait-record-309/codex-sol-confirm1.md`。反映: Task 3 Step 1 に信号の試験を `-v` で回して控える手順と、走らなかった検査を PR 本文に書く手順を足した
- 確認限定巡 1: Codex（gpt-6.3-astra、I1〜I4、所要 32 秒、37,240 tokens）→ I1・I3・I4 は直った。I2 が一部残る（root `AGENTS.md` のバグ修正の項の `--check` による裏取り）。修正後に渡せる。生の出力 `2026-12-15-signal-wait-record-309/codex-astra-confirm1.md`。反映: Task 1 Step 0 に `-k CheckTests` を走らせて控える手順を足した
- 確認限定巡 1: Claude（I1、session `c0866cba-feab-4de0-a5d3-82dbb19525c5`、所要 9 秒。cost は resume で累計 4.97 USD）→ 直った。実装に渡せる。生の出力 `2026-12-15-signal-wait-record-309/claude-confirm1.md`
- 確認限定巡 2: Codex（gpt-6.3-astra、I2、所要 19 秒、23,323 tokens）→ 直った。実装に渡せる。生の出力 `2026-12-15-signal-wait-record-309/codex-astra-confirm2.md`
- 確認限定巡 2: Codex（gpt-6.2-sol、I4、所要 36 秒、36,141 tokens）→ I4 が一部残る（Task 3 Step 1 の試験の数が「5 つ」で、列挙は 6 つ）。修正後に渡せる。生の出力 `2026-12-15-signal-wait-record-309/codex-sol-confirm2.md`。反映: 6 つに直した（`-k survives_group_signal` が 3 つ、`-k hup_term_restored` が 3 つ）
- 確認限定巡 3: Codex（gpt-6.2-sol、I4、所要 21 秒、29,440 tokens）→ 直った。実装に渡せる。生の出力 `2026-12-15-signal-wait-record-309/codex-sol-confirm3.md`。計 4 巡（初回と確認限定巡 3 回）で収束
- 照合: ホストの Sol は印 canary-20261213T123650Z、Astra は印 canary-20261213T124629Z のキーと一致（機械名 aka、codex-cli 0.177.4、ハッシュ 6 つ、model、codex_home `~/.codex`。同じキーの開始の行は各 1 行で補記なし）
- 計画者: claude-opus-5-5（このセッションの transcript の `.message.model` が 191 応答すべて claude-opus-5-5）。確認限定巡の後に advisor の助言で、`signal_group_in` の前提 2 つを確かめた（`c3c` は `podman image prune -f` を直に呼び、`--remote=false` を前に足さない〈409・492 行目〉。`choose_main_run_name()` は 3737 行目で、承認の記録の書き込み〈3673・3731 行目〉の後、`prepare_launch_identity`〈3738 行目〉の前）。計画は直していない
- 承認の後の最初の作業（plan-review の手順 7）: この計画を `docs/superpowers/plans/2026-12-15-signal-wait-record-309.md` に、版と生の出力（Codex は最終メッセージだけ、Claude は `.result` だけ。ホストの絶対パスを外す）を `docs/superpowers/plans/2026-12-15-signal-wait-record-309/` に写し、記録の節のパスをそこへの相対パスに直して、ブランチに commit する。review-data の表に初回の結果（Claude・Sol・Astra。Astra も `role=formal`）を写して Astra の見直しの件数を数え、台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に所要を書く

区分: 境界（`docs/development-invariants.md` の承認の記録の項〈26・28 行目〉と起動台帳の項〈29 行目〉が決める処理の、本体の信号の扱いを変える。MCP 監査ゲートの TOFU の承認の記録に触れる）
推奨実装: Opus（セキュリティ境界の不変条件に触れるため、グローバル指示の「Opus を推す条件」に当たる。Sonnet は、手順が具体的なので実装はできる見込みだが、境界の条件で外した。Codex は c3c の運用で専らレビュアー）
実装: Opus（jj1xgo 指定、2026-12-15。計画者と同じセッション〈claude-opus-5-5〉で executing-plans により実装する）
