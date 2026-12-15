# 計画レビュー: #299（親から受け継いだ bash の設定を c3c の冒頭で切る）

レビューした計画は `<計画ファイル>`、照らした設計は `docs/superpowers/specs/2026-12-15-inherited-shell-options-299-design.md` です。

## 指摘

### Critical（このまま実装すると目的を外す・壊れる）

**C1. 動きの試験は、`c3c` を直した後も `env_keys` の比較で落ちる（`BASHOPTS` が子に渡るため）**
- **該当箇所**: Task 1 Step 1 の `MainRunNameTests.test_inherited_shell_options_do_not_change_launches`。普段の起動を `{}` で走らせ、もう一方の起動に `BASHOPTS` を足して、`env_keys` の列が等しいことを確かめています。
- **問題**:
  - `c3c` は `SHELLOPTS` の export を外します（20 行目の `export -n SHELLOPTS`）。しかし `BASHOPTS` の export は外しません。計画も外しません。
  - 親が export した `BASHOPTS` は、そのまま偽の podman に渡ります。偽の podman は `'env_keys': sorted(os.environ)` を記録します（`tests/test_c3c_launch.py:62`）。
  - 既存の #291 の試験も、この性質を前提にしています（`tests/test_c3c_launch.py:1611-1614` の「BASHOPTS は親が export した名前として両方に残る」）。そのため、両方の起動に同じ `BASHOPTS` を渡しています。
  - 結果として、Task 1 Step 4 の「すべて PASS」は成り立ちません。実装者は試験を崩すか、設計の外で `c3c` に `export -n BASHOPTS` を足すかの判断を迫られます。
- **もう 1 点**: `shopt -u` を打つと `BASHOPTS` の値が書き換わり、親が export したものと違う値が子に渡ります。設計は `compat31`〜`compat44` について、「`BASH_COMPAT` の値が子に変わって渡るのは #291 の不変条件に反する」として、切らない側に置きました。同じ理屈が `BASHOPTS` にも当たりますが、設計にも計画にも記述がありません。
- **直し方**:
  1. 試験では、`env_keys` の比較から `BASHOPTS` だけを除きます。
  2. 偽の podman の `env` の記録に `BASHOPTS` を足し、子に渡った値に「切る一覧」の名前が無いことを別に確かめます。このとき `values()` の比較からも `BASHOPTS` を除きます。
  3. 「子には、親が export した `BASHOPTS` が既定に戻った値で渡る」ことを、不変条件の新しい項と README に書きます。
  4. #291 の不変条件と合わせて、これを例外として認めるかを、計画レビューの記録で承認者に示します。
  - `export -n BASHOPTS` を足す案は設計の変更なので、採るなら承認者に聞きます。
- **根拠**: 確認済み（`c3c:20`・`c3c:26-57` に `BASHOPTS` が無いこと、偽の podman の記録、既存の試験の注記）。

### Important（直すべき）

**I1. `--check` の相対パスでは、`CDPATH` でプロジェクトの解決が変わるまま残る（設計のゴール 2 を外す）**
- **該当箇所**: Task 2 は `c3c:539`（`resolve_project_directory()`）だけを直します。
- **問題**:
  - `--check` は `resolve_project_directory` を通りません（`c3c:3630-3634` で `run_check_mode` に分かれます）。
  - その先の `check_one_project()` の `WORKING_DIR=$(cd -- "$dir" ... && pwd -L)`（`c3c:3223`）と、`run_check_mode` のイメージ診断の `normalized=$(cd -- "$d" ...)`（`c3c:3520`）には、`CDPATH=''` がありません。
  - そのため直した後も、`CDPATH=<x>` を export した状態で `c3c --check proj` を打つと、`<x>/proj` を診断します。3520 行の値は `--check --clean-missing` のヘルパーの `--project=` にも渡ります。
  - 設計のゴール「親が `CDPATH` を export していても、プロジェクトのディレクトリの解決が変わらない」に、`--check` が入りません。
  - このほか `c3c:347`（`RUN_DIR`）も、`bash sub/c3c` のように相対で起動されたとき、`CDPATH` の先の `sub` に解決されえます。こちらはアセットの基点の問題で、設計のゴールの外です。
- **直し方**: Task 2 で 3223 行と 3520 行にも `CDPATH=''` を付け、`--check proj`（相対）＋ `CDPATH` の試験を足します。347 行を範囲に入れるかは、計画レビューの記録で承認者に問います。
- **根拠**: 確認済み（grep で、`CDPATH=''` の無い `cd` が 347・539・3223・3239・3520・3656 行にあることを確認。3239 行と 3656 行は絶対パスなので影響しません）。

**I2. 3 つの組の順のせいで、`link` の組は普段の起動から rc 0 にならない**
- **該当箇所**: Task 1 Step 1 の動きの試験は、`-b` → `launch`（gate=True）→ `link`（gate=False）の順で `run_launch_pair` を呼びます。
- **問題**:
  - 元の #292 の試験の `restore()` が呼ばれるのは、普段の起動ともう一方の起動の間だけです。
  - そのため `launch` の組の 2 回目の起動で `use_claude_gate()` が置いた `proj/.claude` は、組が終わっても残ります。
  - `link`（`plink` → `proj`）の組の state には `claude_label` がありません。偽の podman は空を返し（`tests/test_c3c_launch.py:131`）、`c3c:1356-1357` の `guard_fail` で止まります。
  - 既存の #292 の試験も、同じ理由で `-b` を先に置いています（`tests/test_c3c_launch.py:1657` の注記）。
- **直し方**: `link` の組を `launch` の組より前に置きます。あるいは `run_launch_pair` が終わりに状態を戻すことを Interfaces に書きます。
- **根拠**: 確認済み（`.claude` が残ることと、label が空のときに止まる経路）。

**I3. 動きの試験の `SHELLOPTS` に `privileged` が入ると、`BASHOPTS` の側が効かなくなる疑い**
- **該当箇所**: Task 1 Step 1 の `env_extra = {'SHELLOPTS': ':'.join(set_list), 'BASHOPTS': ...}`。`set_list` には `privileged` が入ります。
- **問題**:
  - 私の記憶では、bash は起動時に `SHELLOPTS` を読んでから `initialize_bashopts(privileged_mode||…)` を呼びます。そうなら、`SHELLOPTS` で privileged が入ると `BASHOPTS` を読みません。
  - その場合、`nocasematch`・`failglob` などの `shopt` 側の受け継ぎは、この試験で一度も起きません。
  - 直す前の失敗は `keyword`・`noglob` がもたらすので、Step 2 の FAIL ではこれに気づけません。
  - 設計の実測は 1 項目ずつだったので、この組み合わせは試されていません。設計は「受け継いだ設定ごとに起動」と書いていて、計画はそれを 1 回の起動にまとめています。
- **直し方**: どちらかにします。
  - 動きの試験の `SHELLOPTS` から `privileged` を外し、`SHELLOPTS` と `BASHOPTS` を別の組で起動する。
  - 計画者がホストで `env SHELLOPTS=privileged BASHOPTS=nocasematch bash -c 'shopt nocasematch'` を実測し、結果を計画に書く。
- **根拠**: 推測（bash のソースの記憶による。実行できないので未確認）。

**I4. 実機の確かめが、#299 の症状そのもの（本起動が止まること）を通らない**
- **該当箇所**: Task 3 Step 2。
- **問題**:
  - #299 の症状は、`.claude` か `.mcp.json` を持つプロジェクトの「起動」が `noclobber` で止まることです。
  - 計画の実機確認は `--check` だけで、承認の記録や検査用コンテナの準備で一時ファイルに書く経路を通りません。
  - README「変更後の確認」には「実 Podman と実認証での対話受入は fake Podman の成功で代替しない」（`README.md:890`。`c3c` 入口の変更の段落）とあります。計画の「冒頭の変更に求めていない」という読みは、争いうるところです。
- **直し方**: ホストで `env SHELLOPTS=noclobber <worktree>/c3c <.claude を持つプロジェクト>` を 1 回起動し、`/exit` で rc 0 になることを確かめる Step を足します。足さないなら、PR 本文の `not run` の理由に README 890 行の読み方を書きます。
- **根拠**: 推測（README 890 行の適用範囲の解釈による）。

### Minor（直せばよい）

- **M1**（Interfaces）: #292 の試験は、普段の起動の直後に `self.preflight_calls()`（`self.calls` を読む）で数を確かめています（1667 行）。`run_launch_pair` に出すと、`self.calls` はもう一方の起動のものになります。`plain_calls` から数えるよう明記してください。`values()` も method にする（あるいは外に出す）ことを Produces に書いてください。根拠は確認済み。
- **M2**: `test_mcp_record_written_when_noclobber_is_inherited` は、jq が無いと `use_mcp()` で skip します（`tests/test_claude_project_launch.py:684-685`）。Step 2・4 の Expected に「この試験も `skipped` なし」を足してください。根拠は確認済み。
- **M3**（Task 1 Step 5 の README の文）: 「`xtrace`・`verbose`・`posix`・`ignoreeof`・`compat*` を除いて c3c の中では効かない」と書くと、`noexec`・`onecmd`（c3c 自体が動かない）が抜けて不正確になります。設計の「ゴールでないもの」に合わせて足してください。
- **M4**: 動きの試験から `extdebug` を外す理由は「起動時の警告が消せない」です。しかし、この試験は stderr を比べません。入れたまま比べられないかを確かめ、外すなら別の理由（デバッガの読み込みなど）を書いてください。根拠は推測。
- **M5**: 設計は「受け継いだ設定ごとに起動」です。計画はまとめて 1 回起動しています。1 回にまとめると個別の検出力は Step 2 で示せないので、まとめた理由を計画に 1 行書いてください（I3 と合わせて直すと楽です）。
- **M6**: 設計が計画に委ねた「#291 の項の『bash を上げたら比べ直す』とまとめるか」について、計画は別の項として足す形を取っています。決めたことを明記してください。README「変更後の確認」に、bash を上げたときに `test_reset_lists_match_default_off_options` を回す 1 文を足すかも決めてください（#292 の前例は `README.md:890`）。
- **M7**: 空の `SECRETS_DIR` の置き場（`kept` の内側か外側か）を書いてください。空なので結果は変わらない見込みですが、実装者が迷わずに済みます。

## 判定

**修正後に渡せる。** 方式 A そのものは目的に合っています。ただ、動きの試験は直した後も通らない形です（C1・I2）。`CDPATH` は `--check` の経路で目的を外します（I1）。これらを直せば実装に渡せます。

## 確認したことと「問題なし」の範囲

- **行番号**: 計画が前提にする行番号と名前は、実物と一致しました。
  - `c3c:20`（`export -n SHELLOPTS`）、`c3c:539`
  - `tests/test_c3c_launch.py` の 1625〜1655 行、`ClaudeBypassTests` の `upper id` の組
  - `tests/test_claude_project_launch.py` の 721 行・976 行
  - `docs/development-invariants.md` の 18・19 行、`README.md:196`
  - 設計の commit 9b3a39f と基点 9592285（git log）
- **`set +o` の 14 項目**: 非対話の bash の既定で切れている `set -o` の項目から、切らない一覧を除いたものと一致することを、手で確かめました。
- **冒頭に置く 2 つの文**: 位置（`set +a` と `export -n SHELLOPTS` の後、最初の代入の前）は設計と合っています。`c3c` に、ほかに行頭が `set +o`・`shopt` の文が無いことを grep で確かめました（`c3c_reset_lists()` の取り出しを乱しません）。
- **nocasematch の試験**: ID の検査は `[[ ... =~ ^[0-9a-f]{64}$ ]]`（`c3c:1317`）で、`nocasematch` の影響を受けます。試験の狙いは成り立ちます。
- **xtrace の試験**: 試験の環境は `self.env` だけで組まれ、`PS4` が入りません。`resolve_project_directory "$1"` はトップレベルで呼ばれるので（`c3c:3638`）、`+ resolve_project_directory` で始まる行が出る見込みです。
- **REQUIRED SUB-SKILL**: 漏れも誤指定もありませんでした。
  - 計画の先頭の `For agentic workers` の行
  - Global Constraints の test-driven-development
  - Task 3 Step 3 の receiving-code-review
  - Step 5 の verification-before-completion → finishing-a-development-branch
  - Step 6 の verification-before-completion
  - Step 2 の不一致では止まって報告するので、systematic-debugging は付けないのが正しい
- **PR 前のレビュー**: Claude → Codex（Sol）の起動の順と、Astra を計画レビューに限る扱いは、グローバル指示と合っています。
- **区分と推奨実装**: 区分は境界、推奨実装は Opus で、妥当です。セキュリティ境界の不変条件、`--bypass` の検査、push と PR を含みます。
- **公開の文書**: 計画に `~/…` の表記がありますが、既存の公開の計画（`docs/superpowers/plans/` の 39 ファイル）に前例があります。`/home/<user>` の形の絶対パスと、メールアドレスは見当たりませんでした。

## 見なかったこと

- **コマンドは 1 つも実行していません**（書き込みとコマンドの実行はできません）。計画の検証コマンドの Expected との照合は、読んだうえでの推測です。
  - bash 5.2 で `shopt -u` が知らない名前の後も続けて切るか
  - I3 の `privileged` の挙動
  - `monitor` の subTest が直す前に FAIL するか
- `<agents>/skills/plan-review/SKILL.md`、`claude-review`・`codex-review`・`review-data` の SKILL.md は読んでいません。
- `tests/test_c3c_internal_names.py` は読んでいません。冒頭の 2 つの文や `CDPATH=''` が名前の一覧の試験に影響しないかは未確認です。
- `c3c` の本体は、上に挙げた範囲（1〜120 行、330〜360 行、525〜555 行、960〜1010 行、1296〜1360 行、2236〜2260 行、3205〜3250 行、3505〜3535 行、3600〜3670 行）しか読んでいません。
- 設計の実測（228 件）は再現していません。
- `.github/workflows/ci.yml` で CI の bash の版（5.2）は確かめていません。
- `README.md` は 194〜197 行と 867〜906 行だけを読みました。
