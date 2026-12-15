### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

**C1 — `BASHOPTS` が子に残り、Task 1 の修正後も環境比較が落ちる**  
計画の Global Constraints 25–27 行、Task 1 Step 1・4。**確認済み。** Bash 5.3.15 で計画の 2 文を実行すると、シェル内のオプションは通常起動と同じになりました。一方、親が `BASHOPTS` を渡した起動では `shopt -u` の後も export 属性が残り、子の環境に `BASHOPTS` が現れました。空文字を渡しても同じです。偽の Podman は環境名をすべて記録するので、`env_keys` の一致は成立しません。計画に `export -n BASHOPTS` を加え、通常起動との比較を維持してください。この文で子の環境から `BASHOPTS` が消えることも実測しました。既存の #291 テストの「両方に `BASHOPTS` が残る」という注記も更新してください。`tests/test_c3c_launch.py:56–62,1603–1614`

**C2 — `CDPATH` で `--check` の対象が変わる**  
計画の Task 2 Step 1・3・5、Task 3 Step 2。**確認済み。** Task 2 が変更する `resolve_project_directory()` は通常起動と `--clean <dir>` が使います。`--check` は `check_one_project()` と `run_check_mode()` のイメージ診断引数の正規化で、別々に `cd` します。作業ディレクトリ `/`、相対引数 `bin`、`CDPATH=/usr` で該当の式を実行すると、計画どおり変更した通常起動の式は `/bin`、診断側の 2 式は `/usr/bin` を返しました。両方の診断側 `cd` にも `CDPATH=''` を付け、同名ディレクトリが競合する fixture で診断対象とヘルパーへの引数を検証してください。Task 3 の実機コマンドは `CDPATH` を設定していないので、この検証には相対引数と競合する `CDPATH` を明記してください。`c3c:539,3223,3520,3629–3638`、`docs/development-invariants.md:30`

#### Important（直すべき）

**I1 — RED テストが実装予定の一覧に依存し、設定ごとの回帰を確認できない**  
計画の Task 1 Step 1・2。**確認済み。** 動作テストは `c3c_reset_lists()` が実装から拾った名前を入力にします。修正前の `c3c` にはその 2 文がないため、RED で 7 項目を受け継がせる入力を作れません。空の一覧として続行しても、空の `BASHOPTS` による環境名の差だけで FAIL し得ます。設計 66 行に沿って、動作テストには固定の入力を使い、設定別の `subTest` で原因を特定できるようにしてください。たとえば `physical` は symlink、`failglob` は空の `SECRETS_DIR`、`noclobber` は設定ゲート、`monitor` は信号の既存テストで確かめられます。複数設定を一緒に渡す組も残せます。

**I2 — `launch` の fixture が次の `link` に残る**  
計画の Task 1 Step 1、70 行。**確認済み（コード照合）。** 元の処理で `restore()` は 2 回の起動の間に呼ばれます。2 回目の `launch` は `.claude` を作り直すので、続く `link` は symlink 先にその `.claude` がある状態で始まります。`link` は `gate=False` で、偽の Podman に対応ラベルを渡さないため、通常側も設定ゲートで止まります。組ごとに fixture を分けるか、`run_launch_pair()` が 2 回目の後にも `finally` で初期状態へ戻すよう指定してください。`tests/test_c3c_launch.py:130–131,354–359,1625–1669`、`c3c:1343–1357`

**I3 — `shopt` の照合式が除外項目の混入を通し、CI は stderr を検査しない**  
計画の Review Focus 41 行、Task 1 Step 1・4。**確認済み。** 65–69 行の式に `compat44` を足しても、もともと既定でオフなので全条件を通ります。実行中の Bash が知っている名前について `set(shopt_list) & known == default_off - excluded` を要求してください。また、CI の `--launcher-only` が緑でも、テストが捕捉した stderr に `shopt` の診断がないことは確認できません。成功する対照起動で診断が stderr に出ないことを明示的に検査し、CI の実行 Bash 版と対象 SHA を記録してください。`.github/workflows/ci.yml:26–29,95–96`、`tests/test_c3c_launch.py:404–409`

**I4 — PR 作成と CI 結果の記録の順が逆になっている**  
計画の Review Focus 41 行、Task 3 Step 5・6、Verification。**確認済み。** CI の起動条件は `pull_request` と `main` への push です。作業ブランチを push した時点では、作成する PR の本文に CI 結果を書けません。PR を作成し、レビュー済み SHA の CI 完了を待ち、本文と handover に結果を追記する順を明示してください。Step 3 の指摘対応で起動・診断経路を触った場合は、Step 2 の実機確認も最終 SHA でやり直す条件を加えてください。`.github/workflows/ci.yml:6–9`

**I5 — 公開用の確認が絶対パスだけに限られている**  
計画の Global Constraints 23・33・36 行、Task 3 Step 5。**確認済み。** 計画には `<c3c の checkout>` や `<PATH 上の c3c>` といった個人環境の配置が含まれます。絶対パスの除去だけではこれらを拾えず、今後生成するレビューの出力や実機ログにも個人環境の情報が入り得ます。公開用の計画では個人固有の配置を `<worktree>` などに置き換え、計画の各版、レビュー本文、引用するログを公開前に点検する手順にしてください。個人運用の補足 11・17–27 行。

**I6 — 既存の `CDPATH` 利用者の移行とタグ判定が計画に入っていない**  
計画の Task 2 Step 5、Task 3 Step 6。**確認済み。** README 98 行は、`CDPATH` で起動したプロジェクトの清掃方法を案内しています。現在のディレクトリに対象がなく `CDPATH` の先にだけある場合、修正後は起動できず、絶対パスなどへの変更が必要です。README の使い方にも新旧の扱いを記載し、`--check` で新しい指定を確認できることを実機で検証してください。タグの判定では、README 947 行の「利用者が対応しないと従来どおり動かないもの」に当たるかを根拠付きで扱ってください。`README.md:94–98,945–949`、`AGENTS.md:24–26`

#### Minor（直せばよい）

**M1 — #292 の位置の記述が新しい配置と食い違う**  
計画の Global Constraints 25 行、Task 1 Step 5。**確認済み。** 不変条件の #292 は内部名の `export -n` を「`export -n SHELLOPTS` の直後」と指定しています。#299 の処理を間に入れるなら、#292 の記述も「#299 の初期化の後、最初の代入より前」に揃えてください。`docs/development-invariants.md:18–19`

**M2 — lint のスキップを拾う条件を実際の出力に合わせる**  
計画の Global Constraints 32 行、Task 1 Step 6、Task 3 Step 1。**確認済み。** Compose と ruff の省略は `WARNING:` の行として出力されます。`SKIP` の有無に加えて、省略を示す `WARNING:` を拾って `not run` と理由を記録するよう明記してください。`lint.sh:46–52,395–397`

### 判定

**見直しが必要。** 冒頭で設定を切る方式のまま、Bash 5.3.15 で計画の 14 個の `set` 項目と 37 個の `shopt` 項目が既定値の一覧に合い、`xtrace` が続くことを確認できましたが、子の `BASHOPTS` と `--check` の `CDPATH` が残るため、現状の計画では目的に届きません。起動時の境界に触れる変更として区分「境界」と Opus の推奨は妥当で、共有指示の表に照らして実行方式、TDD、レビュー受領、PR 作成、完了確認のスキル指定も揃っています。

### 見なかったこと

- **新設テストと起動回帰テスト** — 新設テストの 2 コマンドは現 checkout で 0 件でした。既存テストは選択件数まで確認し、一時ディレクトリに書き込む本実行は `not run`。RED/GREEN の実測は未確認です。
- **集約 lint と実機確認** — `c3c` の `bash -n` と ShellCheck 0.11.0、計画の変更をメモリ上で適用した `bash -n` は成功しました。`LINT_SKIP_COMPOSE=1 ./lint.sh` は worktree 外の Git 管理情報を参照できず rc 1 で停止しました。`--launcher-only`、実機の `--check`、Bash 5.2 の CI は `not run`。対象のブランチと commit も照合できていません。
- **スキル本文と公開予定のレビュー原本** — superpowers の各 description は閲覧範囲外だったため、指定の照合には提供された表を使いました。公開予定のレビュー原本に個人情報が実際に含まれるかは未確認です。

