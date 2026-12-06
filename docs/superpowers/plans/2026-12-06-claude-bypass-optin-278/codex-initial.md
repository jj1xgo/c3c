### 指摘

#### Critical

該当なし。計画の launcher、Compose、entrypoint の配線と既存の分岐を照合した範囲では、承認済みの方式で目的を満たせます。

#### Important

- **I1｜Task 2 Step 2・4、指定のテストコマンドが import で止まる（確認済み）。** `tests.test_claude_project_launch` は `from test_codex_launch import LaunchCase` を使っています。計画どおりのモジュール指定では `ModuleNotFoundError` になり、新規テストの意図した失敗も、既存テストの成功も判定できません。`PYTHONPATH=tests python3 -m unittest test_c3c_launch test_claude_project_launch test_codex_launch -v` に揃え、Step 4 では `test_codex_entrypoint` も加えてください。この形で現行の4モジュールから187件を読み込めることは確認しました。 [テストの import](tests/test_claude_project_launch.py:15)
- **I2｜Task 4 Step 7(b)、未承諾時の `:ro` マウントを再現できない（確認済み）。** `/tmp/cfg/settings.json` を `chmod 444` にしても親ディレクトリには書き込めます。たとえば保存処理が一時ファイルを作って rename する方式なら、ファイルのモードが `444` でも置換できます。さらに空の設定ディレクトリから起動すると、ログインが先に必要になりえます。承諾フラグのない検証用の認証済み設定を用意し、通常の `c3c claude --bypass` 経路で実際の `:ro` マウントを使って確認してください。用意できなければ `not run` とし、Task 3・4 で書き込み失敗時の挙動を断定しないでください。 [Compose のマウント](compose.yml:96) · [Claude Code の初回確認] (https://code.claude.com/docs/en/permission-modes#skip-all-checks-with-bypasspermissions-mode)
- **I3｜Task 3 Step 2(c)・Task 4 Step 6、`/cd` と hook の判定条件が弱い（確認済み）。** `/cd` を引数なしで打って止まっただけでは `Cd` deny が働いたか判別できません。移動先として実在するテスト用ディレクトリを指定し、managed settings の `Cd` 規則による拒否メッセージを採取してください。hook の `ask` も、指定した Bash 呼び出しに対して対象 hook の理由が表示されたことを判定条件にしてください。README の結果には検証した Claude Code の版を添え、既存の server-managed settings と古い CLI の制約を維持してください。 [既存の `/cd` 実測と制約](README.md:791) · [PreToolUse の判定仕様](https://code.claude.com/docs/en/hooks#pretooluse-decision-control)
- **I4｜Task 1・2 のコミットと Task 3・4 の文書更新が分離している（確認済み）。** root `AGENTS.md` は挙動と該当 README 節を同じコミットで更新するよう求めています。Task 1・2 はコードだけを先にコミットするため、計画どおりに進めるとその要件を外します。タスクは実行順として維持し、挙動と対応する README・不変条件の更新をまとめてコミットしてください。コミットの承認範囲も計画に明記してください。 [root AGENTS.md](AGENTS.md:15) · [個人運用の Git 規則](<c3c の checkout>/.claude/AGENTS.md:61)
- **I5｜計画の公開コピーと Task 5 のレビュー後の手順が不足している（確認済み）。** 公開計画へ写す前に、冒頭・Task 1・Task 4 にあるホスト固有パスを、作業ツリー相対の表記や変数に置き換えてください。Task 5 では `receiving-code-review` の指定を Step 2 の先頭に置き、そこで使うレビュー用 `SKILL.md` のパスを明記してください。Step 2 の指摘対応で差分が変わるため、Step 3 の PR 作成直前に最新差分の `verification-before-completion` と `finishing-a-development-branch` をこの順で適用することも明記してください。計画先頭の実行方法と TDD の指定は所定の位置にあります。 [公開計画の配置規則](<c3c の checkout>/.claude/AGENTS.md:11) · [グローバル指示のスキル表](~/.agents/AGENTS.md:32)

#### Minor

- **M1｜Task 1 Step 1・2、Compose テストの期待値と入力の受け渡しを揃える（確認済み）。** 既存の Compose テストの期待値にも新キーを足すので、実装前はその既存テストも失敗します。また、`test_unset_defaults_reach_entrypoint_as_claude_run` にも Compose が解決した `permission_mode` を渡し、argv まで照合してください。現状の計画では、このケースの entrypoint 呼び出しが変数未設定のままでも通ります。 [Compose 契約テスト](tests/test_codex_entrypoint.py:535)
- **M2｜Task 2 Step 1、CLI 選択の記憶と診断を具体化する（確認済み）。** 記憶済みの Claude で `--bypass` 起動した後、同じプロジェクトをフラグなしで起動して `auto` を確認すれば、フラグが永続化されないことを直接確かめられます。初回の正常終了時には `claude` が記憶されるので、記憶ファイルの不変は既存値が `claude` のケースに限ってください。旧イメージは空ラベルに加え、異なる値と inspect の非ゼロ終了も同じテストで扱うと、拒否分岐まで確認できます。 [CLI 選択の記憶](c3c:696) · [既存のラベル検査](c3c:1183)
- **M3｜Task 4 Step 1・3、比較条件を固定する（確認済み）。** 旧ランチャーは変動する `main` という指定に加え、実際に使った変更前 SHA と新ラベルがないことを記録してください。既定起動では argv の `auto` を必須とし、画面が Manual の場合は auto が使えなかった理由を記録してください。既存 README もそのフォールバックを検証条件に含めています。 [既存の実機確認手順](README.md:868)

### 判定

**修正後に渡せる。** Task 1・2 は CLI の opt-in、既定 `auto`、Codex への影響の回避、旧イメージの拒否をカバーし、Task 3・4 は境界の説明と実機確認を担っています。区分「境界」と Opus の推奨は妥当です。既存の `--read-only` とラベル検査を流用する構成で足り、方式の追加は不要です。

### 見なかったこと

- worktree 外の Git メタデータを読めず、ブランチ、差分、設計 commit `0848185` は確認できませんでした。`./lint.sh` は実行しましたが、同じ制約で `git ls-files` が失敗し、検査前に終了コード 1 で止まりました。
- ユニットテスト本体、`test-build.sh --launcher-only`、Podman での実ビルドと対話確認は `not run` です。一時ファイルやコンテナの作成が必要です。読み取りで実行できたシェル構文検査4本と現行 `./c3c --help` は成功しました。`SECURITY-CLAIMS.md` の指定の検索では、既定 `auto` を前提にした記述は見つかりませんでした。
- `SKILL.md` の実体は許可範囲から参照できなかったため、計画中の指定は提示されたスキル表と description、および参照できた `AGENTS.md` に照らして確認しました。

