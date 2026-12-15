# 置き場に入る照合に親の照合を足す（#297）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

`c3c` の `state_dir_enter()` は、state ディレクトリ（`CC_STATE_DIR`）の下の置き場（`launch-identity/<PROJECT_NAME>`、`mcp-approvals`、`mcp-approvals/claude-project`）に 1 段ずつ入る。各段を lstat で確かめ、`cd -P` で入り、入った先の device と inode が lstat と同じことを照合する。ディレクトリを同じファイルシステムの中で rename しても device と inode は変わらないので、lstat と `cd -P` の間に段を外へ動かして元の名前を移動先への symlink にされると照合を通り、動かされた先で `chmod`・作る・書く・消す（#297。#284 の PR 前レビューで Codex〈gpt-6.2-sol〉が Important）。jj1xgo が 2026-12-15 に、直し方に「親の照合を足す」を選び、設計を承認し、この PR で #297 を閉じて、照合の後に動かされる隙間を限界として受け入れると決めた。計画レビューの指摘（下の記録節の Sol・Astra の C1 と I1）から、照合の形を「段ごとに全段の照合」に改め、保証の書き方を改めた（承認の後に設計の文書へ追記する。Task 1 Step 0）。

**Goal:** `state_dir_enter()` が、各段に入るたびに、その段から起点（`CC_STATE_DIR` に入った先）までの全段の device と inode を照合し、照合が通るまでその段で `chmod` も次の段の `mkdir` もしないようにする。

**Architecture:** `c3c` の `state_dir_enter()` を変える（呼び出し元 5 か所〈`clean_state_entry()`・`write_claude_project_record()`・`prepare_launch_identity()`・`cleanup_launch_identity()`・`write_mcp_approval_record()`〉と rc の意味は変えない）。段は多くて 2 つなので、段ごとの全段の照合は `stat` を段ごとに 1 回呼ぶだけで済む。最後の照合は最後の段の照合が兼ねる。試験は既存の偽の `stat`（`swap_after_stat()` と `test_identity_store_swapped_after_lstat_is_not_followed` の形）に倣い、段を lstat した直後に、その段か上の段を、同じファイルシステムの上で state ディレクトリの外へ `mv` して、移動先への symlink にする。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、Python unittest（`tests/test_claude_project_launch.py` の `ApprovalStoreSymlinkTests`、`tests/test_c3c_launch.py` の `LaunchIdentityTests`）。

**Spec:** `docs/superpowers/specs/2026-12-15-state-dir-parent-297-design.md`（ブランチ `worktree-state-dir-parent-297` の f3b66b7。照合の形と保証の書き方の改めは、承認の後に追記する〈Task 1 Step 0〉）

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/state-dir-parent-297`（c3c の checkout からの相対。ブランチ `worktree-state-dir-parent-297`、基点 f756e22）。普段の checkout は切り替えない（普段使う launcher のリンクがそこを指す）。実機の確かめも worktree の `c3c` を直接呼ぶ。
- `c3c` を変える前に `docs/development-invariants.md` の 20 行目（内部の変数の export を外す一覧）、27 行目（MCP の承認記録）、29 行目（Claude の project 設定の承認記録）、49 行目（起動の身元情報。`state_dir_enter()` の照合の説明）を読む。
- `stat` の呼び方（逐語。試験の偽の `stat` がこの形で見分ける）: 起点は `stat -c '%d:%i' -- .`、段ごとの全段の照合は `stat -c '%d:%i' -- . .. ../..`（入った段の数 + 1 個のパス。1 段目は `. ..`、2 段目は `. .. ../..`）。段の lstat は今のまま `stat -c '%F %d:%i' -- "./$comp"`。
- rc の意味は変えない: 0 入れた。2 は `CC_STATE_DIR` に入れないか、段の lstat に失敗した（今どおり）と、起点の `stat` が失敗したとき。1 はそれ以外（今の理由に加えて、全段の照合の `stat` の終了コードが 0 でないか、出力が期待と違うとき）。終了コードと出力は別々に確かめる（`stat` は途中のパスで失敗しても、ほかのパスの結果を出して rc 1 で終わる）。
- 照合の期待: その段の lstat の id、一つ上の段の id、…、起点の id を、この順に改行でつないだもの。
- 作る場面の `chmod 700 .` は、その段の全段の照合の後に置く。次の段の `mkdir` も、その段の照合の後（ループの次の回）に行われる。
- `CC_STATE_DIR` 自体は今どおり symlink を辿ってよい（起点は `cd -P` で入った先）。
- 照合に使う device と inode は今どおり外部の `stat` で取る（bash の `$PWD` を使わない）。python3 などの補助は足さない。
- 保証の書き方（コメント・README・invariants で同じにする）: 各段で、照合の `stat` がそれぞれのパスを調べたとき、そのパスが期待の device と inode だったことまでを保証する。照合が通るまで、その段では `chmod` も次の段の `mkdir` もしない。照合の途中（パスを順に調べる間）と照合の後に段を外へ動かされる隙間は残る（結果は今の穴と同じで、動かされた先で操作する。動かすには置き場の親と移動先に書ける権限が要り、その権限があれば直接書けるので、新しくできることは無い）。
- 新しい変数名を足したら、`c3c` の冒頭の `export -n` の一覧にも足し、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v` で一致を確かめる。
- 試験の移動先は `self.root / 'moved' / <subTest の名前>`（state ディレクトリと同じファイルシステム。親の `self.root / 'moved'` は補助が作り、移動先そのものは作らない）。試験は、動かした後のディレクトリの device と inode が動かす前と同じことも確かめる（違えば rename でない移動で、試験の前提が崩れている）。用意するディレクトリのモードは `chmod` で決める（umask に頼らない）。subTest ごとに、置き場（`reset_store()` か `shutil.rmtree`）・`self.bin / 'stat'`・marker を消してから用意する。
- 試験のコマンドは `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル>' -k <名前>` の形にする（`tests.<モジュール>` の形は import の道筋が通らない）。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す（root `AGENTS.md`）。このホストで回すので、Expected は rc 0 で、WARN・SKIP・ERROR の行が無いこと。SKIP が出たら、その検査を `not run` として理由と一緒に報告する。
- 日本語で書く（README「表記」節）。公開する計画・設計・PR 本文に、ホストの絶対パス（ホームの下のパス、scratchpad、ハーネスの一時ファイル）を書かない（`.claude/AGENTS.md`）。
- 範囲の外（README・invariants と PR 本文に限界として書く。直さない）: 照合の途中と照合の後に置き場の段を外へ動かされる隙間（上の「保証の書き方」）。記録を読む処理と、1 行の書き込みと compose の bind が絶対パスのままである限界。
- Task 1 の Step 2・Step 4・Step 5 で結果が Expected と違ったら（直す前なのに通る、直した後に落ちる、変異で落ちない、落ちた理由が想定と違う、など）、Step 4 の控えがあれば `c3c` をそれに戻してから、先へ進まずに止まって jj1xgo に報告する。
- 計画と計画レビューの資料の保存（plan-review 手順 7。承認の直後の最初の作業）: 計画を `docs/superpowers/plans/2026-12-15-state-dir-parent-297.md` に、版と生の出力を同名のディレクトリ（`plan-initial.md`、`claude-initial.md`、`codex-sol-initial.md`、`codex-astra-initial.md`、確認限定巡は `*-confirm<N>.md`）に写す。Codex は最終メッセージだけ、Claude は `.result` だけを写す。写すときに、記録節と本文のホストの絶対パス（ハーネスの一時ファイル、`codex_home`、計画ファイルの元の場所）と、生の出力の中のホストの絶対パスのリンクを外し、記録節の生の出力の欄を同名のディレクトリの名前に書き換える。
- commit: この計画の承認を、計画に書いた commit（資料の保存、Task 1 Step 0、Task 1 Step 8、Task 2 Step 3 のレビューの直し）の確認とする（c3c の `.claude/AGENTS.md` の「確認なしに自動コミットしない」）。push は別に jj1xgo に確かめる。

## Review Focus

1. 置き場の段がふつうにある起動・書き込み・`--clean <dir>`（今までどおり動く）→ Task 1 Step 6 で既存の試験を全部回す。
2. `CC_STATE_DIR`（`~/.local/state/c3c`）自体が symlink の構成（辿ってよいので、今どおり書けて渡せる。照合の起点が辿った先になること）→ `test_identity_passed_when_state_dir_is_symlink`。
3. 置き場の段が bind mount の載る位置（mount の根の `..` はカーネルが mount の外の親へ渡すので、今どおり通る）→ `test_identity_passed_when_store_is_bind_mount`（`unshare` が使えなければ skip）。
4. 下の段に入った後で上の段だけが動かされ、下の段がもとは 0755（段の `..` だけの照合なら通って `chmod` してしまう）→ 各試験の chain の subTest で、下の段を 0755 で用意し、モードが変わらないことを見る。
5. 照合の `stat` が失敗する、または期待どおりの出力を出して rc 0 以外で終わる → `test_clean_skips_when_check_stat_fails`。

---

### Task 1: `state_dir_enter()` の段ごとの全段の照合、試験、文書

**Files:**
- Modify: `c3c`（`state_dir_enter()` とその前のコメント。冒頭の `export -n` の一覧は、新しい変数名を足したときだけ）
- Test: `tests/test_claude_project_launch.py`（`ApprovalStoreSymlinkTests`）、`tests/test_c3c_launch.py`（`LaunchIdentityTests`）
- Modify: `README.md`（「起動の身元情報」の限界の段落〈`#297` を含む段落〉、「変更後の確認」の `ApprovalStoreSymlinkTests` と `LaunchIdentityTests` の説明）、`docs/development-invariants.md`（49 行目の照合の説明）
- Modify: `docs/superpowers/specs/2026-12-15-state-dir-parent-297-design.md`（Step 0 の追記）

**Interfaces:**
- Consumes: 既存の `outside_tree()`・`reset_store()`・`clean_result()`・`project_name()`・`SKIP_UNSAFE_MCP`・`SKIP_UNSAFE_CLAUDE`・`SKIP_MISSING`（`tests/test_claude_project_launch.py`）、`outside_tree()`・`main_identity()`・`identity_dir()`・`project_name()`・`run_c3c()`・`run_entry()`（`tests/test_c3c_launch.py`）。
- Produces: `state_dir_enter <create:0|1> <段...>`（引数・rc の意味は今のまま）。試験の補助 `move_after_stat(self, trigger, moved, dest) -> pathlib.Path`（marker を返す。両方の試験ファイルに同じ形で置く）: `self.bin / 'stat'` に偽の `stat` を置く（`self.bin` は両方の試験で PATH の先頭）。偽の `stat` は本物の `stat` を呼んで出力と rc を返し、引数が `*"%F %d:%i -- ./<trigger>"` で終わる呼び出しのときだけ、1 回だけ（marker が無いとき）、絶対パスの `moved` を `dest` へ `mv` し、`moved` の位置に `dest` への symlink を置いて marker を作る。`dest.parent` は補助が作る。

- [ ] **Step 0: 設計に追記して commit する**

設計の文書の末尾に「## 承認の後の追記」を足し、計画レビューで改めた 2 点を書く: (1) 照合の形を「各段で親の照合 + ループの後の全段の照合」から「各段で全段の照合（最後の段の照合が最後の照合を兼ねる）」に改めた（Sol・Astra の I1: 上の段が動いた後も下の段の `..` は一致し、最後の照合の前に下の段の `chmod` と次の段の `mkdir` が走るため）。(2) 保証の書き方を、Global Constraints の「保証の書き方」に改めた（Sol・Astra の C1: 複数のパスの `stat` はパスを順に調べるので、1 時点で全段がそろっていたとは言えないため）。jj1xgo が決めたことの行（下の記録節の判断）も書く。

```bash
git add -- docs/superpowers/specs/2026-12-15-state-dir-parent-297-design.md
git commit -m "docs: #297 の設計に照合の形と保証の書き方の改めを足す" -- docs/superpowers/specs/2026-12-15-state-dir-parent-297-design.md
```

- [ ] **Step 0.5: 直す前の lint と `--check` を控える**（root `AGENTS.md` のバグ修正の裏取り）

Run: `./lint.sh` と、scratchpad に作った空のプロジェクトのディレクトリでの `./c3c --check <そのディレクトリ>`（worktree の `c3c`）。
Expected: lint は rc 0 で WARN・SKIP・ERROR の行が無い（あれば直す前からのものとして控える）。`--check` の出力を `<scratchpad>/check-before.txt` に控える（Step 7 で比べる）。

- [ ] **Step 1: 失敗する試験を書く**

`tests/test_claude_project_launch.py` の `ApprovalStoreSymlinkTests` に `move_after_stat()` と次の 3 つ、`tests/test_c3c_launch.py` の `LaunchIdentityTests` に `move_after_stat()` と次の 3 つを足す。動かす subTest は、動かす前に `moved` の `outside_tree()` と `(st_dev, st_ino)` を取り、実行の後に、marker があること、`dest` の `(st_dev, st_ino)` が同じこと、`dest` の `outside_tree()` が下の期待と同じことを、この順に確かめる（marker と inode の確かめが先なので、落ちたときの理由が分かる）。

- `test_claude_record_write_stops_when_store_moved_out_after_check`（`launch(tty=True, answer='y')`）。Expected: rc 1、`main_runs()` が空、`dest` の一覧が動かす前と同じ。
  - `per-level-mcp-approvals`: `mcp-approvals` だけを 0755 で用意。trigger・moved とも `mcp-approvals`。
  - `per-level-claude-project`: `mcp-approvals`（0700）と `claude-project`（0755）。trigger・moved とも `claude-project`。
  - `chain`: `mcp-approvals`（0700）と `claude-project`（0755）。trigger は `claude-project`、moved は `mcp-approvals`。
- `test_clean_skips_when_store_moved_out_after_check`（`run_launcher('--clean', str(self.proj))`）。`mcp-approvals/<name>` と `mcp-approvals/claude-project/<name>.json` を置く（ディレクトリは 0700）。Expected: rc 0、Claude の行が `SKIP_UNSAFE_CLAUDE`。
  - `per-level-mcp-approvals`（trigger・moved とも `mcp-approvals`）: MCP の行も `SKIP_UNSAFE_MCP`。`dest` の一覧が動かす前と同じ。
  - `chain`（trigger は `claude-project`、moved は `mcp-approvals`）: MCP の清掃は動かす前に走って MCP の記録を消す（今どおり）ので、MCP の行は「削除しました。」、`dest` の一覧は動かす前から MCP の記録の行を除いたもの。
- `test_clean_skips_when_check_stat_fails`: 両方の記録を置き、偽の `stat`（本物を呼ぶ）を subTest ごとに置く。どれも rc 0。下の Expected で「残る」とした記録が残り、「消える」とした記録が消える。
  - `start-fails`: 引数がちょうど `-c %d:%i -- .` の呼び出しで、何も出さずに rc 1。Expected: MCP と Claude の行が `SKIP_MISSING`、両方の記録が残る。
  - `check-fails`: 引数が `-c %d:%i -- . ..` で始まる呼び出し（1 段目と 2 段目の照合の両方）で、何も出さずに rc 1。Expected: `SKIP_UNSAFE_MCP` と `SKIP_UNSAFE_CLAUDE`、両方の記録が残る。
  - `check-rc-only`: 引数が `-c %d:%i -- . ..` で始まる呼び出しで、本物の出力をそのまま出して rc 1。Expected: `SKIP_UNSAFE_MCP` と `SKIP_UNSAFE_CLAUDE`、両方の記録が残る。
  - `check-partial`: 引数が `-c %d:%i -- . ..` で始まる呼び出しで、本物の出力の 1 行目だけを出して rc 1。Expected: `SKIP_UNSAFE_MCP` と `SKIP_UNSAFE_CLAUDE`、両方の記録が残る。
  - `second-level-fails`: 引数がちょうど `-c %d:%i -- . .. ../..` の呼び出し（2 段目の照合）だけで、何も出さずに rc 1。Expected: MCP の行は「削除しました。」で MCP の記録が消え（1 段だけの置き場）、Claude の行は `SKIP_UNSAFE_CLAUDE` で Claude の記録が残る。
- `test_identity_store_moved_out_after_lstat_is_not_followed`（`run_c3c(str(self.proj))`）。Expected: rc 0、本起動の env の `C3C_LAUNCH_IDENTITY_FILE` が空、標準エラー出力に `INFO: 起動の身元情報を渡しません（`、`dest` の一覧が動かす前と同じ。
  - `per-level`: `launch-identity` だけを 0755 で用意。trigger・moved とも `launch-identity`。
  - `chain`: `launch-identity`（0700）と `identity_dir()`（0755）。trigger は `project_name()`、moved は `launch-identity`。
- `test_identity_passed_when_state_dir_is_symlink`: `self.root / 'real-state'` を作り、`self.state_dir` をそこへの symlink にする（親の `~/.local/state` は作る）。Expected: `main_identity(result)` が通り（本起動の中でファイルがあった）、渡ったパスが `str(self.identity_dir()) + '/launch.'` で始まり、実行の後に `real-state/launch-identity/<PROJECT_NAME>` がディレクトリで、その中に `launch.*` が無い（後始末で消える）。
- `test_identity_passed_when_store_is_bind_mount`: `test_identity_withheld_when_rw_source_is_bind_alias` と同じ `unshare` の probe と skip の形。`self.root / 'mounted'` と `self.state_dir / 'launch-identity'` を作り、`command_prefix` で前者を後者に `mount --bind` してから `run_entry(self.c3c, str(self.proj), command_prefix=prefix)` で起動する。Expected: `main_identity(result)` が通り、実行の後（mount は外れている）に `mounted/<PROJECT_NAME>` がディレクトリで、その中に `launch.*` が無く、`self.state_dir / 'launch-identity'` の中が空（作られたのは mount の側）。

- [ ] **Step 2: 直す前に落ちることを、理由まで確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k moved_out -k check_stat_fails -v` と、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k moved_out -k state_dir_is_symlink -k store_is_bind_mount -v`
Expected: `moved_out` の subTest はすべて FAIL し、落ちた assert が marker と inode の後の、振る舞いの assert（書き込みは rc か `dest` の一覧、清掃は行か `dest` の一覧、身元情報は `C3C_LAUNCH_IDENTITY_FILE`）であること。`check_stat_fails` は 5 つとも FAIL（今は起点と照合の `stat` を呼ばないので、ふつうに両方を消す）。`state_dir_is_symlink` と `store_is_bind_mount` は PASS（今の作りでも通る。Review Focus 2・3 の守り）か、bind mount は skip（理由を控える）。

- [ ] **Step 3: `state_dir_enter()` を直す**

`c3c` の `state_dir_enter()` を、Global Constraints の `stat` の呼び方・rc・照合の期待・`chmod` の位置のとおりにする。手順: `cd -P -- "$CC_STATE_DIR"` の後に起点の id を取る。各段で、（作るなら `mkdir`）→ lstat → `cd -P` → 全段の照合 → （作るなら `chmod 700 .`）。照合に使うパスの並びと期待の並びは、段を進むたびに 1 つずつ伸ばす。関数の前のコメントを、照合の形、rc 1 の理由の列挙（「全段の照合が外れた」を足す）、Global Constraints の「保証の書き方」に合わせて書き直す。新しい変数名を足したら、冒頭の `export -n` の一覧にも足す。

- [ ] **Step 4: 直した後に通ることを確かめ、控える**

Run: Step 2 と同じ 2 つのコマンドと、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v`
Expected: すべて PASS（bind mount は skip でもよい。skip なら理由を控える）。通ったら `cp c3c <scratchpad>/c3c.step4` で控える（Step 5 の戻し先）。

- [ ] **Step 5: 変異で、試験が照合の形と `chmod` の位置を捉えることを確かめる**

次の 2 つを 1 つずつ行う。それぞれ、`c3c` に変異を入れ、Step 2 の 2 つのコマンドを回し、`cp <scratchpad>/c3c.step4 c3c` で戻して `cmp <scratchpad>/c3c.step4 c3c` が一致することを確かめ、続けて Step 4 のコマンドがすべて PASS することを確かめる（変異ごとに）。途中で止まるとき（Expected と違う、コマンドが中断した）も、先に `cp` と `cmp` で戻してから報告する。
- (a) 全段の照合を、`. ..` の 2 つだけの照合にする（段ごとに一つ上の段とだけ比べる形）。Expected: 3 つの試験の `chain` の subTest が FAIL（書き込みは `dest` のモード、清掃は Claude の記録、身元情報は渡される）と、`second-level-fails` が FAIL（2 段目の照合が `. .. ../..` でなくなり、Claude の記録を消す）。per-level の subTest と、ほかの `check_stat_fails` の subTest は PASS。
- (b) `chmod 700 .` を、全段の照合の前へ動かす。Expected: 0755 で用意した段のある subTest（書き込みの 3 つと、身元情報の `per-level` と `chain`）が FAIL（`dest` の中のモードが 0700 になる）。清掃の subTest は PASS（作らない場面なので `chmod` しない）。
2 つとも、戻した直後に Step 4 のコマンドがすべて PASS すること。

- [ ] **Step 6: 既存の試験と lint を回す**

Run: `./test-build.sh --launcher-only` と `./lint.sh`
Expected: どちらも rc 0。lint は WARN・SKIP・ERROR の行が無い。`--launcher-only` の skip は理由を控えて報告する。

- [ ] **Step 7: 実機で確かめる**（README「変更後の確認」の起動の身元情報の項）

実装者の Bash には端末が無いので、起動は jj1xgo に頼む: 実装者が、scratchpad に作った空のプロジェクトのディレクトリと、worktree の `c3c` で起動するコマンド（イメージが無ければ作る）を示し、jj1xgo が自分の端末で起動する。起動している間に、実装者が `podman exec` でコンテナの中を確かめる。直す前と後で `<worktree>/c3c --check <そのディレクトリ>` の出力が同じこと（root `AGENTS.md` のバグ修正の裏取り。直す前の出力は Step 0.5 の `<scratchpad>/check-before.txt`）。起動したコンテナで: `/etc/c3c/launch-identity.json` が `:ro` で載ること（`/proc/self/mountinfo` の選択肢と、書き込みが `Read-only file system` で失敗すること）、`image_id` が `podman inspect <container> --format '{{.Image}}'` と、`project_name` がコンテナ名の先頭と、`project_config_sha256` がホストで README「起動の身元情報」の参照のコマンドの値と同じこと。普通に終了した後に、置き場（`~/.local/state/c3c/launch-identity/<PROJECT_NAME>`）に `launch.*` が無いこと。端末のウィンドウを閉じた場合は、jj1xgo に、起動のコマンドを貼って別の端末で起動し、ウィンドウを閉じてもらい、その後に置き場に `launch.*` が無いことを確かめる。終わりに `<worktree>/c3c --clean <そのディレクトリ>` を実装者が走らせ、イメージ・承認の記録・身元情報の置き場・起動台帳の行が消えること（清掃の経路の実機の確かめを兼ねる）を確かめる。jj1xgo が行えないときや podman が使えないときは、その項目を `not run` と理由で控える。

- [ ] **Step 8: 文書を直して commit する**

README.md の「起動の身元情報」の限界の段落の「また、辿らないことの確かめは、…（#297。承認記録の置き場も同じ）」を、Global Constraints の「保証の書き方」の内容に書き換える。「変更後の確認」の `ApprovalStoreSymlinkTests` の説明に「外へ動かした置き場の段（段ごとの全段の照合）、照合の `stat` の失敗」を、`LaunchIdentityTests` の説明に「外へ動かした置き場の段、state ディレクトリの symlink、bind mount の載る段（`unshare` が使えない環境では skip）」を足す。`docs/development-invariants.md` の 49 行目の「各段が lstat でディレクトリであることと、入った先（`stat .`）の device と inode がそれと同じことを確かめてから」と「この照合が保証するのは、…（#297 で扱う）」を、段ごとの全段の照合と「保証の書き方」に書き換え、「段ごとの全段の照合を、段の `..` だけの照合に戻さない。`chmod 700 .` を照合より前に置かない。照合の `stat` の終了コードを出力と別に見る」を足す。27・29 行目は `state_dir_enter()` を指しているだけなら変えない。`./lint.sh` を回してから commit する。

```bash
git add -- c3c tests/test_claude_project_launch.py tests/test_c3c_launch.py README.md docs/development-invariants.md
git commit -m "fix: #297 置き場に入る照合を段ごとの全段の照合にする" -- c3c tests/test_claude_project_launch.py tests/test_c3c_launch.py README.md docs/development-invariants.md
```

### Task 2: 実装完了時の二重レビュー、PR

- [ ] **Step 1: 実装完了時の二重レビューを起動する**（区分が境界のため。グローバル指示「モデルと実装者の使い分け」）

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Claude 側は `claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）、Codex 側は `codex-review` skill（`~/.agents/skills/codex-review/SKILL.md`）の `codex-review.sh --provider openai -m gpt-6.2-sol`（PR 前は Sol だけ）。対象は f756e22..<Task 1 Step 8 の SHA> の差分（設計・計画の commit を含む）。起動は Claude → Codex の順で、続けて background で。

- [ ] **Step 2: レビュー結果を受け取る**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

初回は Critical・Important の当否を付け、`review-data`（`~/.agents/skills/review-data/SKILL.md`）の表と月次台帳に記録する。

- [ ] **Step 3: Critical・Important を直し、確認限定巡の結果を受け取って commit する**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

直したら `./lint.sh` と、直した箇所に関係する試験を回し、パス指定で commit する。Critical か Important を出したレビュアーにだけ確認限定巡を頼み、未解消のものが無いことを確かめる。

- [ ] **Step 4: PR を作る**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

push は jj1xgo に確かめる。PR 本文に `Closes #297`、範囲の外（「保証の書き方」の限界）、検証の結果（`not run` は理由と一緒に）、判定と未対応の Minor、版はパッチの見込み（守りが強まるだけで、できることは変わらない）を書き、末尾に実効モデル（transcript の `.message.model` で確かめる）で `— <モデル名> (c3c)` と署名する。レビューの全文 2 件を PR コメントに載せる（ホストの絶対パスを外す）。

- [ ] **Step 5: 完了を報告して引き継ぐ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

handover に、PR 後の二重レビュー（作成に関わっていない Codex〈`gh` の出力〈CI・`mergeStateStatus`・本文とコメント・差分〉をファイルにして `-r` で渡す〉と、作成に関わっていない Claude の対話セッション）、マージの 3 条件、マージ後の SemVer タグの提案（パッチの見込み）を書く。

## Verification

- Task 1 Step 2（直す前に、想定した理由で落ちる）、Step 4（直した後に通る）、Step 5（変異で照合の形と `chmod` の位置を捉える）。
- `./test-build.sh --launcher-only` と `./lint.sh` が rc 0。
- 実機（Task 1 Step 7）。端末のウィンドウを閉じる確かめは jj1xgo の手を借りる。できなければ `not run`。
- PR の必須 CI は、PR 後の対話セッションがマージの前に確かめる。
- not run の見込み: bind mount の試験は、`unshare --user --mount` が使えない環境では skip（理由を報告する）。


## 計画レビューの記録

- Self-Review: `resolve_state_dir()` が `CC_STATE_DIR` の symlink を断らないことを確かめ、Review Focus 2 の前提にした。ほかは指摘なし
- 版: `plan-initial.md` `2026-12-15-state-dir-parent-297/plan-initial.md`
- 照合: ホストの Sol は印 canary-20261213T123650Z、Astra は印 canary-20261213T124629Z のキーと一致（機械名 aka、codex-cli 0.177.4、ハッシュ 6 つ、model、codex_home `~/.codex`、起動の経路。同じキーの開始の行は各 1 行、結果は canary.py rc 0・sandbox テスト fail=0、判定: 使える）
- Claude（claude-opus-5-5、session `c732f2c8-c5d9-4698-b705-0f0a273f9589`、所要 271 秒）: 修正後に渡せる。生の出力 `2026-12-15-state-dir-parent-297/claude-initial.md`
  - I1 変異 (a) の Expected が `--clean` の per-level では当たらない → 採用（変異を「`. ..` だけの照合」と「`chmod` を照合の前へ」に改め、subTest ごとの Expected を書き分けた。Sol I3・Astra I4 と同じ）
  - I2 通る試験の「ファイルがある」は後始末で消える → 採用（本起動の中は `main_identity()`、実行の後はディレクトリがあり `launch.*` が無いことで確かめる。Sol I2・Astra I2 と同じ）
  - I3 変異の控えと戻し方 → 採用（Step 4 の後に `cp` で控え、変異ごとに `cp` で戻して `cmp`。Sol I3・Astra I3 と同じ）
  - M1 移動先の親の作成、subTest ごとの初期化 → 採用（Global Constraints と Interfaces）
  - M2 `fake_command()` の戻り値と置き場 → 採用（両方とも `self.bin / 'stat'` に置く。`self.bin` が両方の PATH の先頭にあることを確かめた）
  - M3 Task 2 Step 3 のスキル → 採用
  - M4 計画と資料の保存先 → 採用（承認の後に `docs/superpowers/plans/` へ、ホストのパスを外して写す。plan-review 手順 7）
  - M5 コメントの rc 1 の列挙と invariants 49 行目の前半 → 採用（Step 3・Step 8）
- Codex（gpt-6.2-sol、所要 210 秒）: 見直しが必要。生の出力 `2026-12-15-state-dir-parent-297/codex-sol-initial.md`
  - C1 複数のパスの `stat` は 1 時点の全段の一致を保証しない → 採用（保証の書き方を改め、照合の途中の隙間も限界に含めた。設計の改めとして jj1xgo に確かめる。`stat` がパスを順に調べることは GNU coreutils の `stat` の作りどおりで、Astra も同じ指摘）
  - I1 最後の照合の前に下の段の `chmod`・`mkdir` が走る → 採用（段ごとに全段の照合をする形に改め、chain の下の段を 0755 にした。設計の改めとして jj1xgo に確かめる）
  - I2 通る試験の Expected が後始末と食い違う → 採用（Claude I2 と同じ）
  - I3 変異の戻し方と (a) の Expected → 採用（Claude I1・I3 と同じ）
  - I4 冒頭の内部の変数の一覧 → 採用（invariants 20 行目を読む対象に足し、Step 3・4 に一覧と試験を足した。20 行目の文を確かめた）
  - I5 README が求める実機の確かめと `--check` の裏取り → 採用（Task 1 Step 7。README 916 行目の文を確かめた）
  - M1 件数と移動先の言い方、fixture の初期化 → 採用
  - M2 直す前の失敗の理由、`stat` の失敗の rc → 採用（Step 1 の確かめの順と Step 2 の Expected、`test_clean_skips_when_check_stat_fails`）
  - M3 確認限定巡と完了報告のスキル → 採用（Task 2 Step 3・Step 5）
  - M4 保存先、署名、PR 後の材料、版の見込み → 採用（Task 2 Step 4・5）
- Codex（gpt-6.3-astra、所要 177 秒）: 見直しが必要。生の出力 `2026-12-15-state-dir-parent-297/codex-astra-initial.md`
  - C1 1 回の `stat` で全段の同時点の一致を保証できない → 採用（Sol C1 と同じ）
  - I1 上の段の移動を検出する前に下の段のモードを変えうる → 採用（Sol I1 と同じ）
  - I2 正常系 2 件が後始末と矛盾する → 採用（Claude I2 と同じ）
  - I3 変異の復元手順 → 採用（Claude I3 と同じ）
  - I4 変異 (a) の Expected が `--clean` と合わない → 採用（Claude I1 と同じ）
  - I5 実機の確かめと修正前の裏取り → 採用（Sol I5 と同じ。実機は worktree の `c3c` で）
  - I6 新しい `stat` の失敗と rc の区別 → 採用（`test_clean_skips_when_check_stat_fails` の 3 つの subTest。終了コードと出力を別々に見ることを Global Constraints に書いた）
  - I7 内部の変数の一覧 → 採用（Sol I4 と同じ）
  - I8 公開する計画にホストのパスが残る → 採用（本文を「普段の checkout」などに改め、Global Constraints に公開の規則を書いた）
  - M1 移動先の言い方 → 採用
  - M2 試験の件数、PATH の渡し方、marker、モードの決め方 → 採用
  - M3 Task 2 Step 3 のスキル → 採用
  - M4 署名と CI の確かめの担当 → 採用（Task 2 Step 4・5、Verification）
- 設計の改め: Sol・Astra の C1 と I1 を受けて、照合の形を「各段で全段の照合」に、保証の書き方を「照合でそれぞれのパスを調べたとき期待どおりだった。照合の途中と照合の後の隙間は限界」に改めることを、jj1xgo が 2026-12-15 に AskUserQuestion で「両方改めて進める」を選んで決めた（案は claude-opus-5-5）。設計の文書への追記は Task 1 Step 0
- 確認限定巡 1: Codex（gpt-6.2-sol、C1・I1〜I5、所要 47 秒）→ C1・I1・I2・I4・I5 は直った。I3（変異ごとに戻した直後の全件の確かめと、中断のときの戻し）が残る → 反映（Step 5）。生の出力 `2026-12-15-state-dir-parent-297/codex-sol-confirm1.md`
- 確認限定巡 1: Codex（gpt-6.3-astra、C1・I1〜I8、所要 39 秒）→ C1・I1〜I4・I7・I8 は直った。I5（直す前の lint）と I6（2 段目だけの失敗、途中まで出して失敗）が残る → 反映（Step 0.5、`check-partial`・`second-level-fails`、Step 2・5 の Expected）。生の出力 `2026-12-15-state-dir-parent-297/codex-astra-confirm1.md`
- 確認限定巡 1: Claude（claude-opus-5-5、I1〜I3、所要 21 秒）→ すべて直った。実装に渡せる。生の出力 `2026-12-15-state-dir-parent-297/claude-confirm1.md`
- 確認限定巡 2: Codex（gpt-6.2-sol、I3、所要 34 秒）→ 直った。実装に渡せる。生の出力 `2026-12-15-state-dir-parent-297/codex-sol-confirm2.md`
- 確認限定巡 2: Codex（gpt-6.3-astra、I5・I6、所要 25 秒）→ 直った。実装に渡せる。生の出力 `2026-12-15-state-dir-parent-297/codex-astra-confirm2.md`

区分: 境界（置き場の守り〈セキュリティ境界〉の照合を変えるため。不変条件の文も変える）
推奨実装: Opus（セキュリティ境界を含むので、グローバル指示の「Opus を推す」条件に当たる。Sonnet は判定順の 6 では既定だが、この条件が優先する。Codex は c3c ではレビュアーだけに使う方針〈2026-11-06 jj1xgo〉で、判定順の 4・5 にも当たらない。実行方法は executing-plans〈Task が 2 つで互いに依存し、1 セッションに収まる〉）
実装: Opus（jj1xgo 指定。2026-12-15 に AskUserQuestion で「Opus（推奨）」を選んだ。handover で新しいセッションへ渡し、executing-plans で実装する）
