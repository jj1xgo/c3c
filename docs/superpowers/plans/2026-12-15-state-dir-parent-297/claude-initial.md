### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

ありません。確認したことは次のとおりです。今の `state_dir_enter()`（`c3c:2514-2531`）と呼び出し元 5 か所（`c3c:465`・`1416`・`2657`・`2719`・`2881`）を読みました。そのうえで、Step 3 の 3 手順（起点の id、各段の `stat . ..`、ループの後の `. .. ../..`）を次の構成に当てて追いました。どれも意図どおりに通るか止まります。

- per-level の移動（`mcp-approvals`・`claude-project`・`launch-identity`）
- chain の移動
- `CC_STATE_DIR` 自体が symlink
- 段が bind mount（mount の根の `..` は mountpoint の親へ渡る）
- btrfs の subvolume のように段ごとに `st_dev` が違う場合（`..` の値は一つ手前の段を lstat した値と同じになる）

#### Important（直すべき）

**I1. Task 1 Step 5 の (a) の Expected が `--clean` の per-level の subTest では当たらない（確認済み。コードを読んで追跡）**
- 該当箇所: Step 5 の「(a) では per-level の subTest が落ちる（動かした段のモードか中身が変わる）」。
- 問題: `--clean` は `state_dir_enter 0`（作らない）で呼ばれます（`c3c:465`）。このため `chmod`・`mkdir` は起きません。(a) で段ごとの `..` の照合を外しても、ループの後の全段の照合が `..` の不一致（`root/outside` は起点と違う）で rc 1 を返し、`rm` の前に止まります。結果、`test_clean_skips_when_store_moved_out_after_check` の `per-level-mcp-approvals` は (a) の下でも PASS します。Global Constraints の「変異で落ちない → 止まって jj1xgo に報告」（32 行目）に引っかかり、作業が不要に止まります。
- 直し方: (a) の Expected を「作る場面の per-level（書き込みの 3 つのうちの per-level 2 つと、身元情報の per-level）が落ちる。`--clean` の per-level は全段の照合が止めるので通る（これが Review Focus 5 の理由）」と書き分けます。

**I2. 2 つの「通る」試験の Expected が言う「ファイルがある」は、実行の後には成り立たない（確認済み）**
- 該当箇所: Step 1 の `test_identity_passed_when_state_dir_is_symlink`（「ファイルが `real-state/launch-identity/<PROJECT_NAME>/launch.*` にある」）と `test_identity_passed_when_store_is_bind_mount`（「`mounted/<PROJECT_NAME>/launch.*` にある」）。
- 問題: `launch.*` は EXIT の trap（`cleanup_main_run` → `cleanup_launch_identity`、`c3c:2636`・`2713-2725`）が本起動の後に消します。既存の試験も、実行の後は `self.launch_files() == []` を確かめています（`tests/test_c3c_launch.py:1933` ほか）。
  - 偽の podman が残すのは、`C3C_LAUNCH_IDENTITY_FILE` の綴りのパスと、実行時の有無・中身だけです（`tests/test_c3c_launch.py:66-71`）。実体の位置は残りません。
  - 書いてあるとおりに試験を作ると、Step 2 で FAIL し、32 行目の規則で止まります。
- 直し方: どちらかにします。
  - 実行の後は「`real-state/launch-identity/<PROJECT_NAME>` がディレクトリとしてある」で確かめる。bind mount の方は「`mounted/<PROJECT_NAME>` があり、`state_dir/launch-identity` の下が空」で確かめる。
  - 偽の podman に、実行時の `realpath` を記録させる。

**I3. Task 1 Step 5 の控えと戻し方が誤りやすい（`git apply` の挙動は推測、手順の曖昧さは確認済み）**
- 該当箇所: 「戻す前に `git diff > <scratchpad>/297-impl.diff` で控え、戻した後に `git apply` で戻す」。
- 問題が 2 つあります。
  1. Step 5 の時点では `tests/` の 2 ファイルも未 commit で変わっています。パスを付けない `git diff` には試験の差分も入ります。`git checkout -- c3c` は `c3c` しか戻さないので、`git apply` は試験の hunk で失敗し、既定では全体を当てません（推測）。
  2. 「戻す前に」は、変異を入れた後に控えるとも読めます。その場合、控えに変異が入り、戻すと変異が残ります。
- 直し方: 変異を入れる前に `cp c3c <scratchpad>/c3c.impl` で控え、各変異の後に `cp <scratchpad>/c3c.impl c3c` で戻します。差分を使うなら `git diff -- c3c` で控え、控えるのは変異の前と明記します。

#### Minor（直せばよい）

**M1. 移動先の親の作成と、subTest ごとの名前が書かれていない（確認済み）**
- 「`dest` は `self.root / 'outside' / <名前>`」とありますが、`self.root/'outside'` を作る手順がありません。`mv` は無い親へは移せないので、marker が作られずに FAIL します。
- subTest ごとに別の `<名前>` にすることと、各 subTest の前に `reset_store()` と偽の `stat` の削除をすることも書いておくと、迷いません（既存の `test_clean_skips_when_store_is_a_file_or_swapped` の形）。

**M2. `test_c3c_launch.py` 側の `move_after_stat()` の戻り値と置き場が食い違う（確認済み）**
- Interfaces には「`fake_command('stat', …)` に置く」「marker を返す」とあります。ところが `fake_command()` が返すのは PATH の文字列で（`tests/test_c3c_launch.py:2096-2101`）、`env_extra={'PATH': …}` で渡さないと効きません。
- `test_c3c_launch.py` の `LaunchCase` にも PATH の先頭の `self.bin` があります（`:327`・`:335`）。両方のファイルで `self.bin / 'stat'` に置くか、`(marker, path)` を返すかに決めて書きます。

**M3. Task 2 Step 3 に `superpowers:receiving-code-review` の指定がない（確認済み）**
- Step 3 は、確認限定巡の結果を受け取って反映する Step です。`~/.agents/AGENTS.md` の表の「計画に書く場面」は「レビュー結果（二重レビュー、plan-review の確認限定巡、PR コメント）を受け取って反映する Step」です。Step 2 だけでなく Step 3 にも `**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review` を書きます。

**M4. 計画とレビューの資料の保存先が書かれていない（確認済み）**
- 33 行目は「計画と計画レビューの資料の保存」の commit を承認の範囲に入れています。しかし、保存先がありません（`.claude/AGENTS.md` では product の計画は `docs/superpowers/plans/`）。
- 前例の `docs/superpowers/plans/2026-12-15-ledger-newline-308.md:41` のように、`docs/superpowers/plans/2026-12-15-state-dir-parent-297.md` と同名のディレクトリへ、ホストの絶対パスを外して写す行を足します。

**M5. 書き直す文の範囲が少し狭い（確認済み）**
- Step 3 はコメントの特定の句の後に足すとしています。関数の前のコメントの rc 1 の列挙（`c3c:2512-2513` の「symlink、ディレクトリでない、入れない、入った先が違う、chmod できない」）にも「親が違う、全段の照合が外れた」を足すよう明記します。
- invariants 49 行目の「各段が lstat でディレクトリであることと、入った先（`stat .`）の device と inode がそれと同じことを確かめてから」も、親の照合と全段の照合を含む文に直す対象として挙げます。今の計画は「この照合が保証するのは…」の文だけを指しています。

### 判定

**修正後に渡せる**。直し方の設計と試験の筋道（直す前に落ちる・直した後に通る・2 つの照合をそれぞれ捉える）は成り立ちます。ただし I1 と I2 は、書いてあるとおりに進めると Expected と合わず、32 行目の停止規則で作業が止まります。I3 は実装を戻し損ねる恐れがあります。この 3 つを先に直す必要があります。

補足として、各観点で確認したことを書きます。

- **区分と推奨実装**: 区分「境界」（置き場の守りを変え、不変条件の文も変える）と推奨「Opus」（セキュリティ境界）は、`~/.agents/AGENTS.md` の判定に合っています。
- **REQUIRED SUB-SKILL**: 計画の先頭の `For agentic workers`、Global Constraints の TDD、Task 2 Step 2 と Step 4 の指定は、表のとおりです。想定外の結果では止まって報告するので、systematic-debugging を置かないのも表のとおりです。
- **PR 前のレビュー**: Codex を `gpt-6.2-sol` だけにしていること（Astra は計画レビューだけ）と、起動を Claude → Codex の順にしていることも、規則のとおりです。
- **行番号**: README の 698・906・916 行と invariants の 27・29・49 行は、計画が言う内容と一致しました（`#297`・`ApprovalStoreSymlinkTests`・`LaunchIdentityTests`・`state_dir_enter` の位置で確認）。
- **反例探し（観点 6）**: 次の入力を試しましたが、計画どおりの実装が誤る反例は見つかりませんでした。
  - `CC_STATE_DIR` が symlink
  - 段が bind mount の mountpoint
  - 段ごとに `st_dev` が違う（btrfs の subvolume）
  - per-level の移動と chain の移動
  - 既存の `swap_after_stat` 型の差し替え
  - 入れない段（mode 000）
  - `stat` の失敗
  - 段が 0 個（呼び出し元に無いことを確認）
  - 照合の後に動かして戻す（受け入れた限界の範囲）
- **試験の取り違え**: 偽の `stat` が一致させる `%F %d:%i -- ./<段>` の形の呼び出しは、`c3c` の中では `state_dir_enter()` の 1 か所（`c3c:2522`）だけでした。ほかの処理の `stat` を取り違えないことは確認済みです。

### 見なかったこと

- 計画の検証コマンド（`python3 -m unittest …`、`./test-build.sh --launcher-only`、`./lint.sh`）は実行していません。この環境ではコマンドを実行できないためです。Expected との照合は、コードを読んだ推論だけです。
- README の 906・916 行の全文は読んでいません（長い行のため検索結果で省略され、位置と語の一致だけを確かめました）。
- `test_launch_preflight.py` の `run_launcher`・`main_runs` の実装と、偽の podman のうち `test_claude_project_launch.py` 側が使う部分は読んでいません。
- `unshare --user --map-root-user` の名前空間の中で `launch_identity_check_dir()` が身元情報を渡すかは、rw の source と比べる部分を読んで推論しただけです。実際に動かしてはいません。
- `claude-review`・`codex-review`・`review-data` の各 SKILL.md の本文は読んでいません（plan-review の SKILL.md は手順 5〜7 だけ読みました）。
- handover（`~/obsidian-vault/handovers/c3c/2026-12-15_105513_685d66c8.md`）は読んでいません。
