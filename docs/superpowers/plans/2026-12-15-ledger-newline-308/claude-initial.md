# 計画レビュー: #308 起動台帳と改行を含むパス

計画、設計（ce2110c）、`c3c`・`test-build.sh`・README・不変条件の該当箇所を実物と照らしました。

## 指摘

### Critical
なし。
- 目的と直し方は筋が通っています。台帳の判定は引数でなく `WORKING_DIR` に掛けるので、相対パス・symlink・CDPATH で改行が入った場合も捕まえます。
- 番兵の形は `--check` の 3540 行目に先例があり、既存の試験で守られています。

### Important

**I1. T3 の「`podman-args` に na のイメージ名が無い」は、直した後も落ちる（確認済み）**
- 該当: Task 1 Step 1 の T3、「取り違えて清掃しない」の検査。
- 何が問題か:
  - shim は `printf '%s\n' "$@" >> "$HOME/podman-args"` で、呼び出しのたびに追記します（test-build.sh 1334 行目）。
  - `run_launcher` が消すのは `compose-*` などで、`podman-args` は消しません（859 行目）。
  - T3 の最初の `proj="$root/a"; run_launcher` は、通常起動の `podman image exists "$IMAGE_NAME"`（c3c 3744 行目など）で `localhost/${na}_claude-auth-workspace` を 1 行として書きます。
  - そのため直した後でもこの検査は FAIL になり、Step 5 の「新しい 6 つが [PASS]」に届きません。
  - Step 5 で想定外の結果が出たときの扱いも計画に書かれていないので、実装者はここで迷います。
- 直し方:
  - T3 の `--clean "$root/a"$'\n'` の直前に `rm -f "$home/podman-args"` を入れます（既存の 1380・1410 行目と同じ形）。
  - T1 の前にも同じ 1 行を置くと、検査の意味がはっきりします。
- 補足（確認済み）: T1 の「自分のイメージは清掃する」は今の形でも成り立ちます。`--clean` の経路でイメージ名を podman に渡すのは `rmi` だけで、`finalize_permission_mode()` は podman を呼びません。

**I2. 不変条件 31 行目の「`cd -- && pwd -L`」が実装と食い違ったまま残る（確認済み）**
- 該当: Global Constraints（28・30 行目だけを読ませる）、Task 1 Step 4（解決の追記も 30 行目へ）。
- 何が問題か:
  - `docs/development-invariants.md` 31 行目は、ディレクトリの解決を「`cd -- && pwd -L` と絶対パスの検査」と書いています。
  - 同じ行に「同じ述語を足すときは両方に足す」（`resolve_project_directory()` と `check_one_project()`）という決まりもあります。今回の解決の変更に一番近い項です。
  - 計画は 31 行目を読ませず、直しもしません。直した後は 31 行目が実装と食い違います。root `AGENTS.md` の「README・`docs/` と実装の整合」に当たります。
- 直し方:
  - Global Constraints の「読む」に 31 行目を足します。
  - Step 4 の解決の追記（番兵で末尾の改行を残すこと、#308）を 30 行目でなく 31 行目に入れ、31 行目の `pwd -L` も直します。30 行目には台帳の分だけを書きます。
  - あわせて、次の注釈の扱いを Step 3・4 に 1 行で決めておきます。
    - c3c の 544〜553 行目と 3250 行目の、`pwd -L` を前提にした注釈。
    - README 96 行目の「`pwd -L` が `.` をそのまま返す」。bash の挙動の説明としては今も正しいので、残すなら「残す」と書きます。

### Minor

**M1. CDPATH の回帰を見る試験の参照先が違う（確認済み）**
- 該当: Review Focus の 2 つ目。
- `tests/test_c3c_launch.py` の CDPATH の試験（466 行目）は、ランチャー自身の置き場所（RUN_DIR、#299）を見る試験です。プロジェクトのディレクトリの解決は通りません。
- `--check` の解決を CDPATH で通す試験は、`tests/test_project_images.py` の `test_launcher_cdpath_does_not_corrupt_resolved_path`（561 行目）です。
- 通常起動・`--clean` の `resolve_project_directory()` を CDPATH で通す試験は、見た範囲にありません（`test-build.sh` に CDPATH は 0 件）。
- 直し方: 参照を直します。もう一つの手は、新しい関数に「CDPATH で相対の名前から起動しても、`PROJECT:` が絶対パスで起動したときと同じになる」1 ケースを足すことです。
- `$PWD` と `pwd -L` は CDPATH のときも同じ値になる見込みです（推測）。

**M2. Task 2 Step 4（PR 作成）のスキルの指定が足りない（確認済み）**
- Step 1 の検証の後に、Step 3 の直しの commit が入ります。
- PR 作成の直前の Step には `**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch` と書くのが表の決まりです（#309 の計画 223 行目と同じ形）。

**M3. review-data と台帳への記録の Step が無い（確認済み）**
- グローバル指示は、レビューの区切りで台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に所要などを書き、review-data の表にも書くよう求めています。完了の報告の前に、未確認の当否を見直すことも求めています。
- 計画は Task 2 Step 3 で「当否を付ける」と書くだけで、表と台帳に書く Step がありません。#309 の計画には、この Step がありました（219 行目）。
- 直し方: Task 2 Step 5 の前に 1 Step を足します。

**M4. Step 5 で想定外の結果が出たときの扱いが無い**
- 末尾が改行の `WORKING_DIR` が通常起動の下流（身元情報、preflight、compose の環境など）まで届くのは、直した後が初めてです。Step 2 では確かめられません。
- 中ほどに改行があるパスは、T2 で直す前から通常起動が rc 0 に届くかを見ます。これと同じ扱いになる見込みです（推測）。
- 直し方: Step 5 にも「止まって報告する」か、「その場で原因を調べる（systematic-debugging を指定）」かのどちらかを書きます。

**M5. 曖昧な言葉と書き落とし**
- Step 1 の「`name_of() { … }` のような取り出しは関数の中のローカルな式で行う」:
  - bash では、関数の中で定義した関数もグローバルになります。
  - 既存と同じ `launched_name=$(sed -n 's/^PROJECT: //p' <<<"$out")` の形に揃えるよう、逐語で書くのがよいです。
- 新しい関数の上に `# shellcheck disable=SC2016` が要ります（既存の 2 つの関数と同じ。位置引数を子シェルで評価するため）。書いておくと lint で迷いません。
- T3 の承認の記録のダミーを置く前に、`mkdir -p "$home/.local/state/c3c/mcp-approvals"` が要ります（既存の 1374 行目と同じ）。

**M6. 台帳が無いときも WARNING が出る（確認済み・軽微）**
- Step 3 の `if 改行; then WARNING; elif [[ -f 台帳 ]]` の順だと、台帳が無いときにも「台帳に触れずに飛ばします」が出ます。
- 害はありませんが、意図した文面なら計画にそう書きます。不要なら判定を `-f` の内側に入れます。

**M7. 引数なしの起動の再現を足すと、よくある場面を捉えられる**
- 名前の末尾が改行のディレクトリの中で、引数なし（または `.`）で起動する場面です。
- 直す前は、`$(cd . && pwd -L)` が `…/a` を返して取り違えます。今の T3 は絶対パスの引数だけです。
- 例: `out=$(cd "$root/a"$'\n' && env -i HOME="$home" PATH="$bin:$PATH" PWD="$PWD" "${SCRIPT_DIR}/c3c" 2>&1)`。
- 引数なしのときにパーサーが `.` を補うかは読んでいません（推測）。

**M8. 直す前のランチャー試験の基準が無い**
- Step 2 の「それ以外の [FAIL] は無い」は、このホストで既存の試験が全部通ることを前提にしています。
- Step 0 で、`./test-build.sh --launcher-only` を直す前に 1 回回して控えておくと、元からの FAIL と区別できます。

## 照合して合っていたこと（確認済み）

**行番号と関数名**
- c3c: `resolve_project_directory()` 559 行目、`clean_project()` の台帳の段 494〜539 行目、`record_project_in_ledger()` 697〜711 行目、`check_one_project()` 3243 行目（`if ! …; then` の形）、`--check` の番兵 3537〜3546 行目。
- test-build.sh: 呼び出し列 1190 行目の `run_missing_directory_launcher_tests`。
- README の 96・186・906 行目、不変条件の 28・30 行目。

**直す前の FAIL の理屈**
- T1:
  - `grep -vxF` は改行を 2 つのパターンとして扱い、one と two の行を消します。
  - 自分のイメージの `rmi`（483 行目）は台帳より前に走るので、直す前も PASS です。
- T2: one と two の 2 行が足されます。
- T3:
  - 3 つとも、直す前は `$root/a` に解決されます（同じ名前になり、`[OK]   設定ディレクトリ:` が出ます）。
  - 直した後は `select_project_conf_dir` が `[INFO] 設定ディレクトリ: なし…` を出します（675 行目）。
  - `--check` に改行を含む引数を渡すと、ヘルパーは `|| image_rc=1` で続くので、rc を見ない判断は妥当です。

**判定の位置と不変条件**
- `record_project_in_ledger` の判定は `mkdir`・`chmod` の後で、不変条件 28 行目に合います。
- 台帳の判定は `defer_hup_term` の外です。
- 新しい変数は足しません。

**区分と推奨実装**
- 区分「境界」は妥当です。不変条件 30 行目の台帳の書き換えと、`--clean` の削除の対象の識別を変えるためです。
- 推奨「Opus」は、取り返しのつかない削除の対象に触れる点で、グローバル指示の条件に当たります。

**スキルの指定と手順の規則**
- 合っているもの:
  - 先頭の `For agentic workers`。
  - TDD を Global Constraints に置いていること。
  - Task 2 Step 1 と Step 5 の verification-before-completion。
  - Step 3 の receiving-code-review。
  - Step 4 の finishing-a-development-branch（M2 を除く）。
- 不要で、指定が無いのが正しいもの:
  - worktree は既にあるので、using-git-worktrees の Step は要りません。
  - 外部 CLI のレビュアーの起動なので、dispatching-parallel-agents は当たりません。
- 手順の規則に合っているもの: PR 前の二重レビュー（Claude → Sol の順）、push の前の確認、全文を PR コメントに載せる前にホストのパスを外すこと、計画を `docs/superpowers/plans/` に置くこと。

**境界の反例として試した入力**
`$PWD` と `pwd -L` の差は、反例として断定しません。
- 試した入力:
  - 削除済み cwd での `.`・`..`・`../sibling`（環境の `PWD` が無いときと古いとき）。
  - CDPATH を使った相対の名前。
  - 中ほどの改行と末尾の改行。
  - 台帳が無いときと空のとき。
- 削除済み cwd の場合は、bash の `cd` が `PWD` を `pwd -L` と同じ値にすると読みました。`--check` の 3540 行目が同じ形で、1436 行目からの既存の試験（none・stale）が通っていることが傍証です。
- 実行はしていません。

## 判定
**修正後に渡せる。**
- I1 は、このままでは Step 5 の Expected に届かない試験の誤りです。
- I2 は、実装と不変条件の文書が食い違う抜けです。
- どちらも 1〜数行で直せ、設計と目的の筋はそのまま使えます。

## 見なかったこと
- コマンドは何も実行していません（`./test-build.sh --launcher-only`、`./lint.sh`、bash 5.3 で `cd .`・CDPATH・末尾の改行のときの `$PWD` を測ること）。Expected との照合は、すべてコードを読んだ推定です。
- 末尾が改行の `WORKING_DIR` で、通常起動の下流（`prepare_launch_identity()`、preflight、`guard_*` の全部）が rc 0 まで届くかは追い切っていません。
- 引数なしのときに、パーサーが `.` を補うかどうか。
- `tests/test_claude_project_launch.py` の `LedgerCleanSignalTests` の中身。`--launcher-only` に含まれるので回帰は拾える見込みです。
- `claude-review`・`codex-review`・`review-data`・`plan-review` の各 SKILL.md の本文と、superpowers の各スキルの SKILL.md の本文。スキルの対応は、グローバル指示の表とスキル一覧の説明で判断しました。
- README「変更後の確認」節は 867〜906 行目まで読みました。908 行目より後と、「バージョニング」節は読んでいません。
- handover（`2026-12-15_072237_3e58e244.md`）。
