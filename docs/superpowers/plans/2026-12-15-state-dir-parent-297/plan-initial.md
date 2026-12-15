# 置き場に入る照合に親の照合を足す（#297）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

`c3c` の `state_dir_enter()` は、state ディレクトリ（`CC_STATE_DIR`）の下の置き場（`launch-identity/<PROJECT_NAME>`、`mcp-approvals`、`mcp-approvals/claude-project`）に 1 段ずつ入る。各段を lstat で確かめ、`cd -P` で入り、入った先の device と inode が lstat と同じことを照合する。ディレクトリを同じファイルシステムの中で rename しても device と inode は変わらないので、lstat と `cd -P` の間に段を外へ動かして元の名前を移動先への symlink にされると照合を通り、動かされた先で `chmod`・作る・書く・消す（#297。#284 の PR 前レビューで Codex〈gpt-6.2-sol〉が Important）。jj1xgo が 2026-12-15 に、直し方に「親の照合を足す」を選び、設計を承認し、この PR で #297 を閉じて、照合の後に動かされる隙間を限界として受け入れると決めた。

**Goal:** `state_dir_enter()` が、各段で親（`..`）も照合し、ループの後に全段を 1 回の `stat` で照合して、照合した時点で置き場の下にあることまでを保証する。

**Architecture:** `c3c` の `state_dir_enter()` だけを変える（呼び出し元 5 か所〈`clean_state_entry()`・`write_claude_project_record()`・`prepare_launch_identity()`・`cleanup_launch_identity()`・`write_mcp_approval_record()`〉と rc の意味は変えない）。試験は既存の偽の `stat`（`swap_after_stat()` と `test_identity_store_swapped_after_lstat_is_not_followed` の形）に倣い、段を lstat した直後にその段か上の段を同じファイルシステムの外へ `mv` して移動先への symlink にする。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、Python unittest（`tests/test_claude_project_launch.py` の `ApprovalStoreSymlinkTests`、`tests/test_c3c_launch.py` の `LaunchIdentityTests`）。

**Spec:** `docs/superpowers/specs/2026-12-15-state-dir-parent-297-design.md`（ブランチ `worktree-state-dir-parent-297` の f3b66b7）

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/state-dir-parent-297`（c3c の checkout からの相対。ブランチ `worktree-state-dir-parent-297`、基点 f756e22）。`~/Projects/c3c` の checkout を切り替えない（`~/bin/c3c` がそこを指す）。
- `c3c` を変える前に `docs/development-invariants.md` の 27 行目（MCP の承認記録）、29 行目（Claude の project 設定の承認記録）、49 行目（起動の身元情報。`state_dir_enter()` の照合の説明）を読む。
- rc の意味は変えない: 0 入れた。2 は `CC_STATE_DIR` に入れないか、段の lstat に失敗した（今どおり）と、`CC_STATE_DIR` に入った先の `stat .` に失敗したとき。1 はそれ以外（今の理由に加えて、親の照合・全段の照合が外れたとき、その `stat` が失敗したとき）。
- `CC_STATE_DIR` 自体は今どおり symlink を辿ってよい（照合の起点は `cd -P` で入った先）。
- 作る場面の `chmod 700 .` は、その段の親の照合の後に置く（動かされたディレクトリのモードを変えない）。
- 照合に使う device と inode は、今どおり外部の `stat -c '%d:%i'` で取る（bash の `$PWD` を使わない）。python3 などの補助は足さない。
- 試験の移動先は、試験の root（`self.root`）の下に置く（state ディレクトリと同じファイルシステム。別のファイルシステムだと rename が失敗するか inode が変わり、直す前でも偶然通る）。試験は、動かした後のディレクトリの inode が動かす前と同じことも確かめる。
- 試験のコマンドは `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル>' -k <名前>` の形にする（`tests.<モジュール>` の形は import の道筋が通らない）。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す（root `AGENTS.md`）。このホストで回すので、Expected は rc 0 で、WARN・SKIP・ERROR の行が無いこと。SKIP が出たら、その検査を `not run` として理由と一緒に報告する。
- 日本語で書く（README「表記」節）。
- 範囲の外（README・invariants と PR 本文に限界として書く。直さない）: 最後の照合の後に置き場の段を外へ動かされる隙間（結果は今の穴と同じで、動かされた先で操作する。動かすには置き場の親と移動先に書ける権限が要り、その権限があれば直接書けるので新しくできることは無い。jj1xgo が 2026-12-15 に受け入れた）。記録を読む処理と、1 行の書き込みと compose の bind が絶対パスのままである限界。
- Task 1 の Step 2・Step 4・Step 5 で結果が Expected と違ったら（直す前なのに通る、直した後に落ちる、変異で落ちない、など）、先へ進まずに止まって jj1xgo に報告する。
- commit: この計画の承認を、計画に書いた commit（計画と計画レビューの資料の保存、Task 1 Step 7、Task 2 Step 3 のレビューの直し）の確認とする（c3c の `.claude/AGENTS.md` の「確認なしに自動コミットしない」）。push は別に jj1xgo に確かめる。

## Review Focus

1. 置き場の段がふつうにある起動・書き込み・`--clean <dir>`（今までどおり動く）→ Task 1 Step 6 で既存の試験を全部回す。
2. `CC_STATE_DIR`（`~/.local/state/c3c`）自体が symlink の構成（辿ってよいので、今どおり書けて渡せる。全段の照合の起点が辿った先になること）→ Task 1 の `test_identity_passed_when_state_dir_is_symlink`。
3. 置き場の段が bind mount の載る位置（mount の根の `..` はカーネルが mount の外の親へ渡すので、今どおり通る）→ Task 1 の `test_identity_passed_when_store_is_bind_mount`（`unshare` が使えなければ skip）。
4. 下の段に入った後で上の段だけが動かされる（段ごとの照合では気づけない）→ Task 1 の chain の subTest。
5. 段ごとの照合を外しても全段の照合が最後に止めるが、その前に動かされた先で `chmod`・`mkdir` をしてしまう → Task 1 の per-level の subTest で、動かした段のモード（0755 で用意）と中身が変わらないことを見る（Step 5 の変異で確かめる）。

---

### Task 1: `state_dir_enter()` の親の照合と全段の照合、試験、文書

**Files:**
- Modify: `c3c`（`state_dir_enter()` とその前のコメント。2506 行目付近）
- Test: `tests/test_claude_project_launch.py`（`ApprovalStoreSymlinkTests`）、`tests/test_c3c_launch.py`（`LaunchIdentityTests`）
- Modify: `README.md`（698 行目の「起動の身元情報」の限界の段落、906 行目と 916 行目の試験の説明）、`docs/development-invariants.md`（49 行目の照合の説明。27・29 行目に照合の範囲の記述があれば合わせる）

**Interfaces:**
- Consumes: 既存の `swap_after_stat()`・`outside_tree()`・`make_outside()`・`reset_store()`・`clean_result()`・`SKIP_UNSAFE_MCP`・`SKIP_UNSAFE_CLAUDE`（`tests/test_claude_project_launch.py`）、`fake_command()`・`outside_tree()`・`main_identity()`・`assert_withheld_outside_kept()`・`identity_dir()`・`project_name()`（`tests/test_c3c_launch.py`）。
- Produces: `state_dir_enter <create:0|1> <段...>`（引数・rc の意味は今のまま）。試験の補助 `move_after_stat(self, trigger, moved, dest) -> pathlib.Path`（marker を返す。両方の試験ファイルに置く）: 段 `trigger` の lstat（`stat` の引数が `*"%F %d:%i -- ./<trigger>"` で終わる呼び出し）の直後に 1 回だけ、絶対パスの `moved` を `dest` へ `mv` し、`moved` の位置に `dest` への symlink を置いて marker を作る偽の `stat` を、`self.bin`（`test_c3c_launch.py` では `fake_command('stat', …)`）に置く。

- [ ] **Step 1: 失敗する試験を書く**

`tests/test_claude_project_launch.py` の `ApprovalStoreSymlinkTests` に `move_after_stat()` と次の 2 つ、`tests/test_c3c_launch.py` の `LaunchIdentityTests` に `move_after_stat()` と次の 4 つを足す。どの subTest も、動かす前に `moved` の `outside_tree()` と inode を取り、実行の後に `dest` の `outside_tree()` がそれと同じこと（`--clean` の chain は下の注のとおり）、`dest` の inode が同じこと、marker があることを確かめる。`dest` は `self.root / 'outside' / <名前>`。

- `test_claude_record_write_stops_when_store_moved_out_after_check`（`launch(tty=True, answer='y')`）。Expected: rc 1、`main_runs()` が空。
  - subTest `per-level-mcp-approvals`: `mcp-approvals` だけを 0755 で作り、trigger・moved とも `mcp-approvals`。
  - subTest `per-level-claude-project`: `mcp-approvals`（0700）と `claude-project`（0755）を作り、trigger・moved とも `claude-project`。
  - subTest `chain`: `mcp-approvals` と `claude-project` を 0700 で作り、trigger は `claude-project`、moved は `mcp-approvals`。
- `test_clean_skips_when_store_moved_out_after_check`（`run_launcher('--clean', str(self.proj))`）。両方の記録（`mcp-approvals/<name>` と `mcp-approvals/claude-project/<name>.json`）を置く。Expected: rc 0、Claude の行が `SKIP_UNSAFE_CLAUDE`、`dest` の下の Claude の記録が残る。
  - subTest `per-level-mcp-approvals`（trigger・moved とも `mcp-approvals`）: MCP の行も `SKIP_UNSAFE_MCP`、MCP の記録も残り、`dest` の一覧が動かす前と同じ。
  - subTest `chain`（trigger は `claude-project`、moved は `mcp-approvals`）: MCP の清掃が先に走って MCP の記録を消す（今どおり）ので、`dest` の一覧は動かす前から MCP の記録を除いたものと同じ。
- `test_identity_store_moved_out_after_lstat_is_not_followed`。Expected: `assert_withheld_outside_kept()` と同じ形（rc 0、`C3C_LAUNCH_IDENTITY_FILE` が空、`INFO: 起動の身元情報を渡しません（`）。
  - subTest `per-level`: `launch-identity` だけを 0755 で作り、trigger・moved とも `launch-identity`。
  - subTest `chain`: `launch-identity` と `identity_dir()` を 0700 で作り、trigger は `<PROJECT_NAME>`（`project_name()`）、moved は `launch-identity`。
- `test_identity_passed_when_state_dir_is_symlink`: `self.state_dir` を `self.root / 'real-state'`（mkdir 済み）への symlink にする（親の `~/.local/state` は作る）。Expected: `main_identity(result)` が通り、ファイルが `real-state/launch-identity/<PROJECT_NAME>/launch.*` にある。
- `test_identity_passed_when_store_is_bind_mount`: `test_identity_withheld_when_rw_source_is_bind_alias` と同じ `unshare` の probe と skip の形で、`self.root / 'mounted'` を `self.state_dir / 'launch-identity'`（どちらも mkdir 済み）に `mount --bind` してから起動する（`command_prefix`）。Expected: `main_identity(result)` が通り、ファイルが `mounted/<PROJECT_NAME>/launch.*` にある。

- [ ] **Step 2: 直す前に落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k moved_out -v` と、`… -p 'test_c3c_launch.py' -k moved_out -k state_dir_is_symlink -k store_is_bind_mount -v`
Expected: `moved_out` の試験はすべて FAIL（書き込みは rc 0 か `dest` に記録ができる、清掃は `dest` の記録が消える、身元情報は渡される）。`state_dir_is_symlink` と `store_is_bind_mount` は PASS（今の作りでも通る。Review Focus 2・3 の守り）か、bind mount は skip（理由を控える）。

- [ ] **Step 3: `state_dir_enter()` を直す**

`c3c` の `state_dir_enter()` を次の形にする（引数と rc は Global Constraints のとおり）:
1. `cd -P -- "$CC_STATE_DIR"` の後、`stat -c '%d:%i' .` で起点の id を取る（失敗は rc 2）。
2. 各段で、今の lstat・`cd -P`・入った先の照合を、`stat -c '%d:%i' . ..` の 1 回の呼び出しの 2 行が「lstat の id」「一つ手前の段の id（最初の段では起点）」であることの照合にする（失敗か不一致は rc 1）。その後に、作る場面なら `chmod 700 .`。
3. ループの後、`.`・`..`・`../..` …（段の数 + 1 個。最後が起点）を 1 回の `stat -c '%d:%i' --` で取り、段ごとに取った id を下から順に並べたもの（最後が起点）と一致することを確かめる（失敗か不一致は rc 1）。
関数の前のコメントの「入った先（カーネルの cwd）がその device と inode と同じことを確かめる」の後に、親の照合と全段の照合と、それが保証すること（最後の照合の時点で置き場の下にある）・保証しないこと（その後に動かされる隙間。#297 で受け入れた限界）を書く。

- [ ] **Step 4: 直した後に通ることを確かめる**

Run: Step 2 と同じ 2 つのコマンド。
Expected: すべて PASS（bind mount は skip でもよい。skip なら理由を控える）。

- [ ] **Step 5: 変異で、試験が 2 つの照合をそれぞれ捉えることを確かめる**

作業ツリーで一時的に、(a) 段ごとの照合の `..` の行の比べを外す（入った先の照合だけに戻す）、(b) ループの後の全段の照合を外す、をそれぞれ単独で行い、Step 2 のコマンドを回して `git checkout -- c3c` で戻す（Step 3 の後に commit していないので、戻す前に `git diff > <scratchpad>/297-impl.diff` で控え、戻した後に `git apply` で戻す）。
Expected: (a) では per-level の subTest が落ちる（動かした段のモードか中身が変わる）。(b) では chain の subTest が落ちる。どちらも、Step 4 の状態に戻した後にすべて PASS。

- [ ] **Step 6: 既存の試験と lint を回す**

Run: `./test-build.sh --launcher-only` と `./lint.sh`
Expected: どちらも rc 0。lint は WARN・SKIP・ERROR の行が無い。`--launcher-only` の skip は理由を控えて報告する。

- [ ] **Step 7: 文書を直して commit する**

README.md の 698 行目の段落の「また、辿らないことの確かめは、…（#297。承認記録の置き場も同じ）」を、各段の親の照合と全段の照合で、最後の照合の時点で置き場の下にあることまでを保証し、その後に段を外へ動かされると動かされた先で操作する（既知の限界。動かす権限があれば直接書けるので新しくできることは無い）、という説明に書き換える。906 行目の `ApprovalStoreSymlinkTests` の説明と 916 行目の `LaunchIdentityTests` の説明に、外へ動かした置き場の段（親の照合と全段の照合）、state ディレクトリの symlink、bind mount の載る段（`unshare` が使えない環境では skip）を足す。`docs/development-invariants.md` の 49 行目の「この照合が保証するのは、…（#297 で扱う）」を同じ内容に書き換え、「親の照合と全段の照合を外さない。`chmod 700 .` を親の照合より前に置かない」を足す。27・29 行目は `state_dir_enter()` を指しているだけなら変えない。`./lint.sh` を回してから commit する。

```bash
git add -- c3c tests/test_claude_project_launch.py tests/test_c3c_launch.py README.md docs/development-invariants.md
git commit -m "fix: #297 置き場に入る照合に親の照合と全段の照合を足す" -- c3c tests/test_claude_project_launch.py tests/test_c3c_launch.py README.md docs/development-invariants.md
```

### Task 2: 実装完了時の二重レビュー、PR

- [ ] **Step 1: 実装完了時の二重レビューを起動する**（区分が境界のため。グローバル指示「モデルと実装者の使い分け」）

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Claude 側は `claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）、Codex 側は `codex-review` skill（`~/.agents/skills/codex-review/SKILL.md`）の `codex-review.sh --provider openai -m gpt-6.2-sol`。対象は f756e22..HEAD の差分（設計・計画の commit を含む）。起動は Claude → Codex の順で、続けて background で。

- [ ] **Step 2: レビュー結果を受け取る**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

初回は Critical・Important の当否を付け、`review-data`（`~/.agents/skills/review-data/SKILL.md`）の表と台帳に記録する。

- [ ] **Step 3: Critical・Important を直し、確認限定巡を回して commit する**

直したら `./lint.sh` と、直した箇所に関係する試験を回す。commit はパス指定で。

- [ ] **Step 4: PR を作る**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

push は jj1xgo に確かめる。PR 本文に `Closes #297`、範囲の外（限界）、検証の結果（`not run` は理由と一緒に）、判定と未対応の Minor を書き、レビューの全文 2 件を PR コメントに載せる（ホストの絶対パスを外す）。PR 後の二重レビューとマージは、作成に関わっていない対話セッションが担う（handover で渡す）。

## Verification

- Task 1 Step 2（直す前に落ちる）、Step 4（直した後に通る）、Step 5（変異で 2 つの照合をそれぞれ捉える）。
- `./test-build.sh --launcher-only` と `./lint.sh` が rc 0。
- PR の CI（必須のもの）が成功。
- not run の見込み: bind mount の試験は、`unshare --user --mount` が使えない環境では skip（理由を報告する）。

区分: 境界（置き場の守り〈セキュリティ境界〉の照合を変えるため。不変条件の文も変える）
推奨実装: Opus（セキュリティ境界を含むので、グローバル指示の「Opus を推す」条件に当たる。Sonnet は判定順の 6 では既定だが、この条件が優先する。Codex は c3c ではレビュアーだけに使う方針〈2026-11-06 jj1xgo〉で、判定順の 4・5 にも当たらない。実行方法は executing-plans〈Task が 2 つで互いに依存し、1 セッションに収まる〉）

[exited with code 0]
