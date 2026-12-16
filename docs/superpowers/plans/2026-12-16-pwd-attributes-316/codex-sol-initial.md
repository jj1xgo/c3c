### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

- **C1 · Global Constraints、Task 1 Step 3 · 確認済み。** `[[ … =~ … ]]` は `BASH_REMATCH` に書き込みます。`BASH_ENV` に `readonly BASH_REMATCH` だけを置くと、現行の `--help` は終了コード 0 ですが、計画の判定を所定の位置に挿した検証では Bash のエラーで終了コード 1 になりました。さらに `declare -l PWD` を加えても、予定の `ERROR:` は出ません。`declare -p PWD` の属性欄を `BASH_REMATCH` に依存せずに取り出し、この 2 ケースを回帰試験に加えてください。抽出用の変数を足す場合は #292 の一覧と照合してください。計画（2026-12-16-pwd-attributes-316.md:23）

#### Important（直すべき）

- **I1 · Task 1 Steps 1・2・4 · 確認済み。** 計画の unittest コマンドは両方とも、`test_c3c_launch.py` の `import test_c3c_internal_names` で `ModuleNotFoundError` になりました。`PYTHONPATH=tests` を付けて `test_c3c_launch.InheritedPwdAttributeTests` と `test_c3c_internal_names` を指定してください。また、Step 1 の説明は `self.MESSAGE` を指定していますが、例の 3 か所は `MESSAGE` のままです。例も直し、Step 2 では #316 を実装していないために失敗したことを判定できるようにしてください。テストの import（tests/test_c3c_launch.py:30）
- **I2 · Task 1 Steps 3・6 · 確認済み。** README の `--check` 節は、診断対象に FAIL がなければ終了コード 0 と説明しています。環境変数節への追記に加え、診断開始前の #316 の `ERROR:` は終了コード 1 になることを `--check` 節にも記載してください。不変条件の既存項は新しい起動ガードに `guard_fail` / `guard_warn` を求めています。新しい #316 の項と相互参照し、モード判定より前の共通処理であることを明記してください。README（README.md:190） · 不変条件（docs/development-invariants.md:30）
- **I3 · Task 2 Step 4 · 確認済み。** PATCH の見込みは README の SemVer 基準と食い違います。旧 T8 は `declare -l PWD` が設定された通常起動の成功を期待しており、現行の `--help` も同じ設定で終了コード 0 でした。変更後は設定を直すまでこれらの呼び出しが止まります。MAJOR を番号案の見込みとし、実機の `--check` で移行が必要な設定を検出できることをタグ提案の前提にしてください。旧 T8（test-build.sh:1639） · SemVer 基準（README.md:946）
- **I4 · Global Constraints、Task 1 Step 8 · 確認済み。** 公開計画の保存先を参照する `grep` は、対象ファイルが存在せず終了コード 2 でした。この計画には、レビュー結果を反映した計画を `docs/superpowers/plans/` に保存する手順がありません。実装へ渡す前に、計画者がレビュー記録を含む確定版を所定の場所へ保存し、公開する資料が存在することを確かめてから絶対パスを検査する手順を置いてください。個人運用の補足（.claude/AGENTS.md:12）
- **I5 · Task 2 Steps 2〜4 · 確認済み。** レビュー指摘で修正した後に、どのコミットで検証をやり直すかが未指定です。初回レビューの当否と `review-data`・月次台帳への記録、PR 本文の実効モデル名による署名、完了報告前の当否の見直しも手順に落ちていません。最終 HEAD と検証結果を対応づけ、完了報告の Step に `verification-before-completion` を指定してください。Task 2 Step 3 の同スキルと `finishing-a-development-branch` は、その順で個別の指定行にしてください。グローバル規則（~/.agents/AGENTS.md:32）

#### Minor（直せばよい）

- **M1 · Review Focus R5、設計の「置き場所」 · 確認済み。** `--help` は引数解析中に usage を出して終了し、最初の `cd` はその後にあります。説明を「全モードで止めるという承認済みの要件を満たすため、引数解析より前に判定する」に直してください。ヘルプの分岐（c3c:275） · 最初の `cd` （c3c:370）
- **M2 · Global Constraints、Task 1 Step 3 · 確認済み。** `set -x` を併用すると、計画の判定式は `declare -p PWD` の展開結果を属性欄と値ごと stderr に出します。c3c は xtrace を維持する方針なので、C1 の修正と併せて、属性欄だけが比較式に渡るようにしてください。xtrace の扱い（c3c:24） · 設計のエラー出力（docs/superpowers/specs/2026-12-16-pwd-attributes-316-design.md:44）
- **M3 · Task 1 Steps 5・7、Task 2 Step 1 · 確認済み。** T8 の `nm` 取得を外すと、既存のログ出力に `nm` の参照が残ります。`nm`・`nb` の取得、宣言、ログ出力をまとめて整理し、期待結果を実際の表示である `[PASS]` 2 件としてください。実機の対照は、通常診断の出力が確認できるプロジェクトを選び、終了コードと診断行を記録してください。#316 の文が出ないという条件だけでは、別の理由で診断前に止まった場合も通ります。T8（test-build.sh:1639） · 実機確認の手順（2026-12-16-pwd-attributes-316.md:130）

### 判定

**修正後に渡せる。** Task 1 の共通判定を引数解析より前に置く構成で、全モードを最初の `cd`・Podman 呼び出し・記録書き込みより前に止められます。T8 の更新、境界区分、Opus 推奨、直列の `executing-plans` は妥当です。実装に渡す前に、属性抽出の回帰と RED/GREEN を実行できない問題を解消してください。

### 見なかったこと

- `--launcher-only` と新規テストの RED/GREEN は `not run`。試験は一時ファイルやログを書き、新規クラスは現行 checkout にまだありません。現行の内部変数テストは 13 件成功し、`c3c` と `test-build.sh` の `bash -n`・ShellCheck も成功しました。
- 変更後の実機 `--check` は `not run`。Bash 5.3.15 では、計画の判定式を単体で試し、禁止属性、複合属性、参照先のない nameref、値のない `declare -l PWD` が停止側に入ることと、属性なし・unset・export・trace が通過側に入ることを確認しました。C1 と M2 は、判定を現行スクリプトの所定位置にメモリ上で挿した検証です。
- `./lint.sh` は worktree 外の Git メタデータにアクセスできず、対象列挙で停止しました。現在のブランチ・差分・基点 SHA、lint 後段の Compose・ruff は未確認です。superpowers 各スキルの原文は参照できなかったため、指定の照合には提示された表とグローバル規則を使いました。
