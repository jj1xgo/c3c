### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

**C1. `test_launcher_dir_keeps_trailing_newline` は直した後も通りません。Step 5 で必ず止まります。**（Task 1 Step 1 の Python の試験、Step 5 の Expected、Review Focus の 1 つ目）

- **何が起きるか:** 直した後は `RUN_DIR` が `…/runner⏎` のまま残ります。通常起動では、`guard_gitconfig_file()`（`c3c:968`）が `guard_codex_dir` より前の 3743 行目で呼ばれます。
  - `GITCONFIG_FILE` が未設定だと、`fallback="$RUN_DIR/empty.gitconfig"`（969 行目）が bind 元になります。
  - その bind 元を 984 行目の `[[ "$C3C_GITCONFIG_SOURCE" =~ [[:cntrl:]] ]]` が `guard_fail` します。rc は 1 で、compose は呼ばれません。
- **前提の確認:** `LaunchCase.setUp`（`tests/test_c3c_launch.py:301-337`）の env と `.c3c/env` に `GITCONFIG_FILE` はありません（`.c3c/env` は `CODEX_DIR` だけ）。
- **結果:** 計画の Expected（rc 0、`(run,) = self.main_runs()`、`C3C_DIR == str(nl_runner)`）には届きません。目的の 7 を「直す前に落ち、直した後に通る試験」で確かめられず、Step 5 の停止条件に必ず当たります。
- **直し方:** 計画の段で次のどちらかに決めてください。
  - **(a) 止まることを期待値にする。** rc 1、`~/.gitconfig の bind 元` と `制御文字` を含む、compose の呼び出しが無い、`self.runner` の置き場を使わない、の 4 つを見ます。設計の目的は「つなぐ先を指定どおりにするか止める」なので、止まる側に入ります。
    - ただ、利用者に出る文言は gitconfig の話で分かりにくくなります。
    - `RUN_DIR` の制御文字を解決の段で「起動スクリプトの実体を解決できません」として断るのは、設計の決めたこと 1・3 にない新しい決定です。jj1xgo の判断が要ります。
  - **(b) 試験に `GITCONFIG_FILE` を渡して compose まで進め、`C3C_DIR` を見る。** ただし、その先の下流（実 podman-compose が `-f …/runner⏎/compose.yml` と `dockerfile: ${C3C_DIR}/Dockerfile.claude` を扱えるか）は確かめられず、推測のままです。
- **根拠:** 確認済み（コードの追跡。試験は実行していない）。

#### Important（直すべき）

**I1. README の `CLAUDE_CONFIG_DIR` に書く「symlink はカーネルと同じ物理解決で実体にする」は、今の作りと違います。**（Task 1 Step 4 の 1 つ目）

- **今の作り:** `resolve_claude_config_base()` は論理 `cd "$base"` の後に `pwd -P` を取ります（`c3c:1735`）。注釈（1717 行目）と不変条件の 76 行目も「論理 `cd` の後の `pwd -P`（AGENTS_DIR の cd -P とは別の規則）」としています。
- **違いが出る形:** `link/..` は綴りの上で畳まれるので、カーネルの物理解決とは別の実体になります。境界の文書に偽の保証を書くことになります。
- **直し方:** その 1 文を削るか、「論理 `cd` の後の `pwd -P` で実体にする」と書きます。
- **根拠:** 確認済み。

**I2. 1155 行目は `if x=$(…); then` の形で、Global Constraints の「外す行を `fi` の後に置く」が当てはまりません。**（Global Constraints の番兵の項、Step 3 の 1 つ目）

- **起きうる誤り:** `fi` の後で外すと、1157 行目の比較が `…\n.` と実体の比較になり、常に WARNING を出します。
- **直し方:** 1155 行目は `then` の直後（1156 行目の `//*` のループより前）で外す、と明記します。1842・2092 行目の `|| continue` の形も、「次の行で外し、既存の `${other_real%/}` より前」と書きます。
- 既存の `test-build.sh:1933,1940`（v21 と同じ先なら WARNING を出さない）が Step 5 で捕まえるはずですが、文脈を持たない実装者が迷う書き方です。
- **根拠:** 確認済み。

**I3. R5（`CODEX_DIR`）は綴りの末尾が改行の 1 形だけです。**（Step 1 の R5）

- **設計の要求:** 「計画に回すこと」は「綴りに改行が無く、symlink の先の実体の名前だけが改行で終わる形も含める」を求めています。決めたこと 2 は「名前の途中に改行がある値（今は通る）も断る」で、これは `CODEX_DIR` にも掛かります。
- **抜ける誤り:** 今の R5 は、実体でなく綴りを検査する誤った実装でも通ります。
- **直し方:** R4 の b・c に当たる形を足します。
  - symlink → `cx⏎`
  - `"$root/n⏎/z"`（途中に改行）
- Task 2 Step 6 の版の判定と PR 本文も、途中に改行がある `CODEX_DIR` を断るようになることを書きます。
- **根拠:** 確認済み。

**I4. 不変条件 38 行目（`RUN_DIR` の決め方）が、読む行にも直す行にもありません。**（Global Constraints の「`c3c` を変える前に読む」、Step 4）

- 38 行目は「dirname を単独の代入で受けて、失敗したときと空を返したときは明示エラーで止め」と、Step 3 が変える箇所の形を書いた行です。
- **直し方:** 読む行に 38 行目を足し、Step 4 で「出力に番兵を付けて末尾の改行を落とさない。#315」を足します。
- **根拠:** 確認済み。

#### Minor（直せばよい）

- **M1. Review Focus の「R7 で見る」の R7 が Step 1 にありません。** `test_launcher_dir_keeps_trailing_newline` を指すなら、名前を揃えます。確認済み。
- **M2. Step 3 の「`readlink` の受けは変えない（どちらも末尾はファイル名）」の根拠が、多段リンクでは崩れます。**
  - 途中のリンクの指す先が `x⏎`（改行で終わる名前の symlink）だと、`link=$(readlink …)`（355 行目）が改行を落として別のパスへ行きます。
  - 置き場の改行とは別の、ごく稀な形です。範囲の外とするなら「やらないこと」に理由を書きます。確認済み（コードの形から）。
- **M3. R1b・R3 の印（1765 行目の `[INFO] … 13 項目（基点 …）`）は、重なりのループ（1838 行目）より前に出ます。**
  - 間の `guard_fail`（1770・1785〜1811・1836 行目）で止まっても、印は出ます。
  - 負の `check` に「`結果: FAIL` を含まない」を足すと、「ガードに届いた」証拠が強くなります。
  - R3 には、直した後に WARNING が出る正の対照もありません（R1b の対照で代えるなら、その旨を書く）。確認済み。
- **M4. Task 2 Step 4 の台帳の記録に、Claude・Codex の 5 時間枠と週枠の残量（%）がありません。** グローバル指示「モデルと実装者の使い分け」の 2 項目目が求めています。確認済み。
- **M5. Python の 2 試験は `test-build.sh:1180` の `check` 1 行にまとまります。** Step 2 の「FAIL の理由をログで見る」は、unittest の出力（ログ）で個々の試験名と assert を見る、と書くと迷いません。確認済み。

### R1〜R6 の追跡（コードを読んだ結果で、実行はしていない）

**R1**（直す前は WARNING が無く、直した後は出る）
- 直す前: `cfg_real` は `$root/b⏎/x` です（1835 行目）。`other_real` は `$root/b` で、改行が落ちます（1842 行目）。1844 行目の比較で一致しないので、WARNING は出ません。
- 直した後: `$root/b⏎` を `$root/b⏎/x` が含むので、WARNING が出ます。計画どおりです。

**R1b**（直す前は誤って出て、直した後は出ない）
- 直す前: `other_real` が `$root/b2` になり、`$root/b2/x` を含むので WARNING が出ます。
- 直した後: 含まないので出ません。
- 対照の `$root/b2` は、直す前も後も WARNING が出ます。計画どおりです。

**R2**（`guard_agents_dir`、2092 行目。`instruction_paths_overlap` は 2009 行目）
- 2 つの値とも、直す前は `$root/ag` に畳まれて WARNING が出ます。直した後は出ません。
- 印 `[OK]   AGENTS_DIR: …/ag -> /home/node/.agents (ro)`（2086 行目）は、ループより前に出ます。
- 対照（`EXTRA_MOUNT="$root"`）は WARNING が出ます。計画どおりです。

**R3**
- 直す前: `cfg_real` の末尾の改行が落ちて `$root/t3` になり、`other_real` と一致して WARNING が出ます。
- 直した後: 一致せず、出ません。計画どおりです。

**R4**
- a・b の直す前: `CLAUDE_CONFIG_BASE_REAL` は `$root/c` です（1735 行目）。`guard_claude_json` は `$CLAUDE_CONFIG_BASE_REAL/.claude.json`（1696 行目）を見ますが、計画がこのファイルを作るので通ります。続いて `prepare_claude_config_ro` が `mkdir -p $root/c/.claude` を行います（1776 行目）。計画どおりです。
- c の直す前: 途中の改行は残るので、通って compose に進みます。rc 0 は推測です（ダミー podman）。
- 直した後: rc 5 になります。`guard_claude_json`（1695 行目）と `guard_home_mounts`（2277 行目）は比べずに通し、`prepare_claude_config_ro` が `guard_fail` します。通常起動の呼び出しの順（3754・3772 行目）では、compose より前で止まります。`--check` の順（3343・3344 行目）では「→ 結果: FAIL」（3485 行目）になります。

**R5**
- 直す前: 1103 行目で `$root/cx` になり、compose に進みます。
- 直した後: 制御文字の検査で止まります。計画どおりです。

**R6**
- 実体は `$root/p` で、制御文字は無いので通ります。
- 論理の先 `$root/p⏎` は、直す前は落ちて一致し、WARNING が出ません。直した後は出ます。計画どおりです。
- 設計の 6 の行の訂正（「誤った WARNING」ではなく「見逃し」）は妥当です。

**境界の入力として試したもの**

| 入力 | 結果 |
|---|---|
| 末尾の改行が 2 つの `a⏎⏎` | `%$'\n.'` は 1 つだけ外し、`a⏎` が残る（正しい） |
| `x⏎.` という名前 | 正しく残る |
| `other_real` が `/` | 今と同じく空になる |
| dirname の出力が空 | `.` だけになり、`?*$'\n.'` に当たらず止まる |
| dirname が無い | rc 127 で止まる |
| 相対リンクの枝の `lb⏎/../runner/c3c` | 直した後は `-f` が真になり、`RUN_DIR` は `self.runner` になる |

`dir` は冒頭の一覧（`c3c:58`）に既にあるので、#292 の一覧に足す名前はありません。

### 問題がないことを確かめたもの

- **行番号と名前:** 計画が書く `c3c` の行番号（351〜372・1103・1155・1713〜1752・1835・1842・2092、`home_mount_forms` の 2176〜2178、`resolve_project_directory` の 572〜573）は、実物と一致しました。
- **試験の道具:** `launcher_sandbox_init`・`run_launcher`・`run_launcher_check`・`check`・`launcher_sandbox_cleanup`・`run_ledger_newline_launcher_tests`（1193 行目の呼び出し）・`--launcher-only`（3139 行目）・`LaunchCase`・`EntryResolutionTests`・`copy_tree_keeping_symlinks`・`assert_run_dir` は実在し、計画の使い方と合います。
- **README と不変条件:** README の 200・204・212 行目、不変条件の 31・45・67・76 行目は、計画の説明どおりの内容です。
- **不変条件との整合:** `guard_*` を通常起動と `--check` で共用する形は保たれます（rc 5 は両モードの `prepare_claude_config_ro()` で扱い、`guard_codex_dir` も両方から呼ばれる）。fail-closed にも反しません。
- **ほかに同じ形が残っていないか:** `$(… pwd …)`・`$(dirname`・`$(readlink`・`$(realpath` を `c3c` 全体で grep しました。7 か所と、`RUN_DIR` の前段の `dirname` 2 か所のほかに当たるのは、すでに番兵か `$PWD` の番兵を使う箇所（2044・2077・2136・2176・2195・2465・3578 行目）だけでした。3585・3587 行目は、改行を含む引数を 3575 行目で外しています（M2 の `readlink` は別）。
- **スキルの指定:** 先頭の `For agentic workers`、Global Constraints の TDD、Task 2 の Step 1・5・6 の verification-before-completion、Step 3 の receiving-code-review、Step 5 の finishing-a-development-branch は、表の「計画に書く場面」と合います。外部 CLI のレビュアーの起動に dispatching-parallel-agents を付けていないのも、表どおりです。
- **区分と推奨実装:** 区分の「境界」（rw の bind source と保護の基点を変える）と、推奨の「Opus」（セキュリティ境界）は妥当です。
- **起動の順とモデル:** PR 前のレビューの起動の順（Claude → Codex）と、Codex 側が Sol だけであることは規則と合います。
- **計画の置き場:** 公開の `docs/superpowers/plans/` に置き、ホストのパスを外すことは c3c の `.claude/AGENTS.md` と合います。

### 判定

**修正後に渡せる。** 計画の大筋（7 か所の番兵、rc 5、`guard_codex_dir` の制御文字、R1〜R6）は、コードを追うかぎり計画どおりに落ち、通ります。ただ、C1 で Step 5 が必ず止まるので、`RUN_DIR` の試験の期待値（止まる側にするか、`GITCONFIG_FILE` を渡すか）を先に決め、I1〜I4 を直してから渡すのがよいと考えます。

### 見なかったこと

- コマンドは実行していません。`./test-build.sh --launcher-only`、`./lint.sh`、unittest のどれも走らせておらず、Step 2・5 の Expected の照合は、すべてコードを読んで追った結果です。
- R4 の a・b・c の、直す前の `--check` の rc は追っていません（`check` の判定には効きません）。
- 改行を含む `RUN_DIR` が gitconfig の検査を越えた先（`project-images.py`、実 podman-compose）での扱いは見ていません。
- README「ホストの Claude Code 設定の読み取り専用保護」節と「変更後の確認」節（906 行目付近）の本文は読んでいません。
- `tests/test_c3c_internal_names.py` の、関数の中の `local` の扱いは見ていません。`dir` が一覧にあることだけ確かめました。
- `claude-review`・`codex-review`・`review-data`・`plan-review` の各 SKILL.md は読んでいません。
