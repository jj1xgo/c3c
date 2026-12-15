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
- `set -euo pipefail` の下なので、subshell の rc は `rc=0; ( … ) || rc=$?` の形で取る。新しい変数の名前を足したら、冒頭の `export -n` の内部の変数の名前の一覧（#292）にも足し、`test_c3c_internal_names.py` で一致を確かめる（`rc` は一覧に既にある）。
- 試験の単独の実行は `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k <語> -v` の形にする（`tests/` に `__init__.py` が無いため）。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回し、rc 0・警告ゼロを確かめる（root `AGENTS.md`）。
- 日本語で書く（README「表記」節）。
- 範囲の外: SIGKILL、並行して走る 2 つの c3c の競合、#308、#305 の SigBlk の件。
- 計画の置き場: 承認の後、この計画を `docs/superpowers/plans/2026-12-15-signal-wait-record-309.md` に、計画レビューの版と生の出力を `docs/superpowers/plans/2026-12-15-signal-wait-record-309/` に写し（ホストの絶対パスを外す）、ブランチに commit する（c3c の `.claude/AGENTS.md`）。
- subagent-driven-development で実装するときは、Task 3 の Step 3 以降（レビュー、push、PR、handover）はコントローラが行い、実装担当のサブエージェントに渡さない（グローバル指示）。

## Review Focus

- `nohup` の下（HUP を無視して起動）: trap は掛からず `trap -` も効かない。今までどおり止まらずに進む。既存の試験は試験のプロセスが無視していれば skip するので、新しい試験も同じ skip を持つ（Task 1・2 の試験に入れる）。
- 戻し忘れ: 書き換えの後に TERM が届いたとき、今までどおりすぐ死ぬ（rc −15）。戻し忘れると 143 になる。Task 1・2 の「戻した後」の試験で見る。
- 書き換えが失敗した経路（`mv` の失敗など）: trap を戻してからエラーで止まる。既存の `test_mcp_record_write_failure_keeps_old_record_and_cleans_temp` などが通ることで見る。
- 端末を閉じたときに HUP が 2 回届く: 設計の模型で確かめた（`mv` の後に rc 129）。c3c でも、Task 1 の試験に偽の `mktemp` から HUP を 2 回続けて送る subTest（`times=2`）を入れて見る。
- ゾンビの launcher: 試験の親（`communicate`）は出力のパイプが閉じるまで launcher を回収しないので、死んだ launcher も `kill -0` では生きて見える。生死は `/proc/<pid>/stat` の状態（3 つ目の欄が `Z` でない）で見る（Task 1 の偽の `mv`）。

---

### Task 1: 共通の関数と、`--clean <dir>` の台帳の書き換え（#306 の分）

**Files:**
- Modify: `c3c`（58 行目の `trap 'exit 1' INT` の直後に 2 つの関数、`clean_project()` の 455〜489 行目付近）
- Modify: `tests/test_claude_project_launch.py`（`ClaudeProjectLaunchCase` に偽の `mv` の道具、`LedgerCleanSignalTests`）
- Modify: `README.md`（186 行目）、`docs/development-invariants.md`（29 行目）

**Interfaces:**
- Produces（`c3c`）: `defer_hup_term()`（引数なし、rc 0。上の 2 つの trap を掛ける）と `restore_hup_term()`（引数なし、rc 0。`trap - HUP TERM`）。Task 2 も使う。
- Produces（試験）: `ClaudeProjectLaunchCase.record_launcher_alive_at_mv(self, match_cwd=None, match_dest=None) -> (path_entry: str, out: Path)`。PATH の先に置く偽の `mv` を作る。引数の最後（移し先）が `match_dest` と等しいか、cwd が `*/<match_cwd>` のときだけ、0.5 秒待ってから、自分のプロセスグループの先頭（= launcher。`run_launcher` が setsid・`start_new_session` で先頭にする）の `/proc/<pgid>/stat` が読めて状態が `Z` でなければ `alive`、それ以外は `dead` を `out` に 1 行足し、本物の `mv` を exec する。それ以外の呼び出しはそのまま本物の `mv` を exec する。pgid は `/proc/$$/stat` の 5 つ目の欄から取る。返す `path_entry` は、偽の `mv` を置いたディレクトリ（PATH の先頭に足す 1 項目）。Task 2 も使う。

- [ ] **Step 1: 失敗する試験を書く**

`LedgerCleanSignalTests` に足す:

```python
def test_ledger_rewrite_finishes_before_launcher_exits(self):
    # #309: 書き換えの途中で HUP・TERM・INT が届いても、launcher は台帳の mv が終わるまで生きている。
    bits = {'HUP': 1 << 0, 'INT': 1 << 1, 'TERM': 1 << 14}
    for sig, times in (('HUP', 1), ('TERM', 1), ('INT', 1), ('HUP', 2)):
        with self.subTest(sig=sig, times=times):
            if self.own_sigign() & bits[sig]:
                self.skipTest(f'試験のプロセスが {sig} を無視している（受け継ぐと launcher が止まらない）')
            for left in self.ledger().parent.glob('projects.tmp.*'):
                left.unlink()
            expected = self.write_ledger()
            mv_dir, out = self.record_launcher_alive_at_mv(match_dest=str(self.ledger()))
            path = mv_dir + ':' + self.signal_group_in_ledger_mktemp(sig, times=times)
            result = self.run_launcher('--clean', str(self.proj), env_extra={'PATH': path})
            self.assertEqual(out.read_text().split(), ['alive'], result.stderr)
            self.assertEqual(self.ledger().read_text(), expected)
            self.assertEqual(result.returncode, {'HUP': 129, 'TERM': 143, 'INT': 1}[sig], result.stderr)

def test_hup_term_restored_after_ledger_rewrite(self):
    # #309: 書き換えの後（podman image prune の途中）の TERM では、今までどおり launcher がすぐ死ぬ（trap を戻した）。
    # 試験のプロセスが TERM を無視していれば skip する（上と同じ形）。
    # PATH の先（self.root / 'fake-prune-term'）に podman の包みを置く: 引数が `image prune` で始まるときだけ
    # `trap '' TERM; kill -s TERM 0` してから、どの引数でも本物の fake podman（self.bin / 'podman'）を exec する。
    expected = self.write_ledger()
    result = self.run_launcher('--clean', str(self.proj), env_extra={'PATH': wrapper_dir + ':' + self.env['PATH']})
    self.assertEqual(self.ledger().read_text(), expected)
    self.assertEqual(result.returncode, -signal.SIGTERM, result.stderr)
```

`signal_group_in_ledger_mktemp(self, signame, times=1)` に送る回数の引数を足し（`kill -s <sig> 0` を times 回続ける。2 回目が端末を閉じたときの 2 発目に当たる）。既存の `test_ledger_rewrite_survives_group_signal` の `expected_rc` を `{'HUP': 129, 'TERM': 143, 'INT': 1}` に直し、注釈の「HUP・TERM では本体はその信号で終わる（trap で exit するのでない）。本体と subshell の終わる順は見ない」を新しい振る舞いに直す。out は呼ぶたびに空にする（subTest ごとに 1 行）。

- [ ] **Step 2: 失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k LedgerCleanSignal -v`
Expected: `test_ledger_rewrite_finishes_before_launcher_exits` の HUP・TERM が `['dead'] != ['alive']` で FAIL（INT は PASS）。`test_ledger_rewrite_survives_group_signal` の HUP・TERM が rc で FAIL。`test_hup_term_restored_after_ledger_rewrite` は PASS（直す前から trap が無いため。戻し忘れの見張り）。失敗の出力を控える（PR 本文に書く）。

- [ ] **Step 3: `c3c` を直す**

- 58 行目の直後に `defer_hup_term()` と `restore_hup_term()` を置く。注釈に、使う場面（記録の書き換えの subshell の前後）、戻す先が既定でよい理由（本起動の trap より前でしか呼ばない。後で呼ぶようにするなら戻し方を見直す）、本体に掛けるのは無視でなく trap で子へ漏れないことを書く。
- `clean_project()` の台帳の書き換えを `local rc=0` → `defer_hup_term` → `( … ) || rc=$?` → `restore_hup_term` → `(( rc == 0 )) || return 1` の形にする。subshell の中の注釈（「HUP・TERM では本体がすぐ止まり、ここが書き終える」）を「HUP・TERM でも本体は書き終えた後に止まる（#309）」に直す。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: Step 2 と同じ。
Expected: `LedgerCleanSignalTests` が全て PASS（`test_ledger_rewrite_does_not_leak_signal_ignore` を含む）。

- [ ] **Step 5: 文書を直す**

- README 186 行目: 「端末を閉じたときと TERM では c3c はすぐに止まり、台帳の書き換えだけが終わる」を、Ctrl-C と同じく書き換えを終えてから止まる（終了コードは端末を閉じたとき 129、TERM 143）に直す。「どちらの場合も、その後の dangling イメージの整理は行わない」と `nohup` の但し書きは残す。既知の限界（#309）の文を消す。SIGKILL で止められたときは書き換えが後に残りうることを 1 文で書く。
- 不変条件 29 行目: 「本体が HUP・TERM を受け取ったとき … 既知の限界。… #309」の文を、書き換えの間は本体に `defer_hup_term()`・`restore_hup_term()` で trap を掛けて書き終えてから止まること、掛けてから戻すまでに subshell 以外をはさまないこと、戻す先が既定でよい理由に置き換える。SIGKILL の限界を残す。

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
- Modify: `tests/test_claude_project_launch.py`（`assert_record_survives_group_signal`、Claude と MCP の試験）
- Modify: `README.md`（549・906 行目）、`docs/development-invariants.md`（26・28 行目）

**Interfaces:**
- Consumes: Task 1 の `defer_hup_term()`・`restore_hup_term()`、`record_launcher_alive_at_mv(match_cwd=…)`。

- [ ] **Step 1: 失敗する試験を書く**

- `assert_record_survives_group_signal(self, directory_name, record, check_content)` に、`record_launcher_alive_at_mv(match_cwd=directory_name)` の偽の `mv` を PATH の先に足し、各 subTest で `out` が `['alive']` であることを見る。HUP・TERM の `assertNotEqual(result.returncode, 0)` を、HUP は 129、TERM は 143 に締める。
- 戻し忘れの見張りを 2 つ足す: `test_hup_term_restored_after_claude_record_write`（Claude）と `test_hup_term_restored_after_mcp_record_write`（`use_mcp()`）。どちらも、書き込みの後・本起動の trap の前に呼ばれる `od`（`choose_main_run_name()`。`record_od_sigign` の注釈を参照）を、そのテストの記録のファイルがあるときだけ（書き込みより前の呼び出しでは送らない）`trap '' TERM; kill -s TERM 0` してから本物の `od` を exec する偽物にし、`answer='y'` で起動して、記録が書かれていることと rc が `-signal.SIGTERM` であることを見る。MCP の方は、Claude の記録を先に `approve_claude()` で置き、MCP の書き込みだけが起きる形にする。

- [ ] **Step 2: 失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k survives_group_signal -v`
Expected: Claude と MCP の HUP・TERM が `['dead'] != ['alive']` か rc で FAIL。INT は PASS。`-k hup_term_restored` は PASS（見張り）。失敗の出力を控える。

- [ ] **Step 3: `c3c` を直す**

2 つの関数を `local hash="$1" tmp rc=0` → `defer_hup_term` → `( … ) || rc=$?` → `restore_hup_term` → `if (( rc != 0 )); then echo "ERROR: …（今の文のまま）" >&2; exit 1; fi` の形にする。subshell の中の注釈と関数の前の注釈（#301）に、HUP・TERM でも本体は書き終えた後に止まること（#309）を足す。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_*.py' -v`
Expected: 全て PASS（`test_claude_record_write_does_not_leak_signal_ignore`、`test_signal_ignore_does_not_leak_to_later_commands`、`test_mcp_record_write_failure_keeps_old_record_and_cleans_temp` を含む）。

- [ ] **Step 5: 文書を直す**

- README 549 行目: 「端末を閉じたときと TERM では c3c はすぐに止まり、記録だけが書き終わる」を、書き終えてから起動を止める（129・143）に直す。SIGKILL の限界を 1 文。
- README 906 行目: `ApprovalTests` と `LedgerCleanSignalTests` の説明に、「launcher が書き換えを終えてから止まること、書き換えの後は信号の trap を戻していること」を足す。
- 不変条件 26・28 行目: 書き込みの間は本体に `defer_hup_term()`・`restore_hup_term()` で trap を掛けて書き終えてから止まること、本体に掛けるのは無視でなく trap なので「無視を subshell の外へ広げない」と身元情報の項の「本起動の前に HUP を無視にしない」に当たらないことを足す。

- [ ] **Step 6: lint と commit**

Run: `./lint.sh`
Expected: rc 0、WARN・SKIP・ERROR の行なし。

```bash
git add c3c tests/test_claude_project_launch.py README.md docs/development-invariants.md
git commit -m "fix: 承認の記録の書き込みを、HUP・TERM でも書き終えてから止まる（#309、#301）"
```

---

### Task 3: 全体の検証、PR 前の二重レビュー、PR

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch（Step 5 の前）

**Files:** なし（レビューの指摘の直しは該当のファイル）

- [ ] **Step 1: 全体の検証**

Run: `./test-build.sh --launcher-only` と `./lint.sh`
Expected: どちらも失敗 0（lint は rc 0・警告ゼロ）。

- [ ] **Step 2: 実機の確かめの判断を書く**

README 906 行目は、承認の記録と台帳の書き換えの変更を `--launcher-only` の範囲とし、実機の確かめを求めていない。実機の `--clean <dir>` は実 podman の `image prune -f` を走らせるので、行わない（`not run`、理由を PR 本文に書く）。

- [ ] **Step 3: PR 前の二重レビュー（区分が境界）**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review（結果を受け取るとき）

`claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）と `codex-review` skill（`codex-review.sh --provider openai -m gpt-6.2-sol`）で、基点 62f981b から head までの差分を、Claude → Codex の順に background で続けて起動する（Sol の認定を先に照合する）。Critical・Important を直し、確認限定巡を終える。直したら Step 1 を回し直し、レビューした head の SHA を控える。

- [ ] **Step 4: 未確認の当否の見直し**

`review-data` の SKILL.md の手順で、初回の Critical・Important の当否を見直し、表と台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に書く。

- [ ] **Step 5: push と PR**

push の前に jj1xgo に確かめる（c3c の `.claude/AGENTS.md`）。PR 本文に、変更の要約、Task 1・2 の Step 2 の直す前の失敗、検証の結果、`not run`（実機）、二重レビューの判定と未対応の Minor を書き、`Closes #309` を入れる。#305 には、終わる順を見ていない件がこの PR の試験で埋まった旨のコメントを足すかを jj1xgo に聞く。Claude と Codex のレビューの全文を PR コメントに投稿する（ホストの絶対パスを外す）。handover を書き、PR 後の二重レビューは作成に関わっていない対話セッションに渡す。

## Verification

- Task 1・2 の Step 2 で、直す前（62f981b）に HUP・TERM の「launcher が mv の時点で生きている」試験が落ちること。
- `./test-build.sh --launcher-only` と `./lint.sh` が失敗 0。
- README と不変条件から #309 の既知の限界の文が消え、SIGKILL の限界が残っていること。

## 計画レビューの記録

（plan-review の後に書く）

区分: 境界（`docs/development-invariants.md` の承認の記録の項〈26・28 行目〉と起動台帳の項〈29 行目〉が決める処理の、本体の信号の扱いを変える。MCP 監査ゲートの TOFU の承認の記録に触れる）
推奨実装: Opus（セキュリティ境界の不変条件に触れるため、グローバル指示の「Opus を推す条件」に当たる。Sonnet は、手順が具体的なので実装はできる見込みだが、境界の条件で外した。Codex は c3c の運用で専らレビュアー）

[exited with code 0]
