### 指摘

#### Critical

- **C1 — `RUN_DIR` の起動試験は修正後も落ちます。** 計画 Review Focus と Task 1 Step 1・3・5。`runner` の末尾の改行を正しく保持すると、`GITCONFIG_FILE` 未設定時の bind 元は `runner⏎/empty.gitconfig` になります。既存の `guard_gitconfig_file()` がこの制御文字を拒否するため、試験が期待する rc 0 と `main_runs()` まで到達できません。既存ガードを保ち、既定設定では明示エラーで止まるケースと、改行のない `GITCONFIG_FILE` を明示して正しい `C3C_DIR`・`compose.yml` が渡るケースを用意するのが最小の修正です。Step 2・5 の Expected も両方に合わせてください。**根拠は確認済み。** 呼び出し順とガードを確認し、対象の文字列が Bash の `[[:cntrl:]]` に一致することを実行で確認しました。ランチャー全体は未実行です。 [c3c](c3c:968) · [既存の `RUN_DIR` 拒否試験](tests/test_c3c_launch.py:1094)

#### Important

- **I1 — 改行を保持した `RUN_DIR` では、ビルド時に既存のスナップショットを見つけられない経路があります。** 計画 Review Focus と Task 2 Step 1。GitHub meta の取得に失敗し、当該プロジェクトのキャッシュが無く、別プロジェクトに有効なキャッシュだけがある場合、`ls -t` の出力を `mapfile -t` が改行で分割します。`runner⏎/.build-context/prev/github-meta.json` は 2 要素になり、有効な候補を再利用できません。C1 の起動許可ケースを採るなら、候補を名前ごとに保持する形に直し、取得失敗時の回帰を加えてください。**根拠は確認済み。** 同じ形式の候補を `mapfile -t` に渡して分割を確認しました。実ビルドは未実行です。 [c3c のキャッシュ再利用](c3c:3152)

- **I2 — `CLAUDE_CONFIG_DIR` の README が実装と食い違います。** Task 1 Step 3・4。実装案は「論理 `cd` の後に `pwd -P`」を維持しますが、README にはカーネルと同じ物理解決と書く指示があります。現行試験 J の `lk/../cfgL` は、論理側の `cfgL` と物理側の `phys/cfgL` を区別し、論理側を使うことを契約にしています。README では論理 `cd` の後に得た基点に制御文字の検査を行うと記述し、試験 J を維持してください。**根拠は確認済み。** [既存試験 J](test-build.sh:993) · [開発者向け不変条件](docs/development-invariants.md:76)

- **I3 — README が要求する実 Podman 検証が抜けています。** Task 1 Step 5、Task 2 Step 1。今回編集する `prepare_claude_config_ro()` は `./test-build.sh --config-ro-only` の実行条件に明記されています。これは通常名の設定基点でも 13 項目の `:ro` が実際に効くかを確認します。ビルド済みのテストイメージを前提にコマンドと Expected を追加し、環境上実行できない場合は理由と実行先を記録してください。**根拠は確認済み。** [README「変更後の確認」](README.md:884)

- **I4 — WARNING を出しても起動を続ける要件を、追加試験が判定できません。** Task 1 Step 1 の R1〜R3・R6。`--check` は `guard_fail` の後も診断を続けるので、対象 WARNING やガード到達の印があっても、最終結果が FAIL の可能性があります。これらのケースで `--check` の rc 0 も確かめ、重なりを検出する 2 系統では通常起動が WARNING を出して compose に進むことも確認してください。R6 は移行 WARNING に加えて、v22 の接続先と v21 の末尾改行付きの接続先が文言に保たれていることを照合できます。**根拠は確認済み。** [ガードの終了規則](c3c:159) · [`--check` の呼び出し列](c3c:3328)

- **I5 — 修正前に別のディレクトリを渡したことを、R4・R5 の合否で特定できません。** Task 1 Step 1・2。拒否の検証式は修正後の契約に合いますが、修正前は無関係な理由で compose に届かなくても、目的どおりの RED と区別できません。とくに R5 の Expected は指定のエラー文が無いことだけです。次の `run_launcher` が記録を消す前に、修正前の R4a・b では `CLAUDE_CONFIG_DIR` が `c`、R5 では `CODEX_DIR` が `cx` として実際に compose に渡ったことを `compose-env0` で照合し、rc とともに残してください。**根拠は確認済み。** 修正前の個々の起動結果は静的な推測です。 [テストの記録とリセット](test-build.sh:812)

- **I6 — PATCH の見込みとタグ提案前の確認を再判定してください。** Task 2 Step 6。計画自身が、名前の途中に改行を含む R4c は従来起動でき、変更後は名前を変える必要があるとしています。この前提なら、README の「後方互換なバグ修正のみ」という PATCH の要件と食い違います。R4c の変更前後を実測し、番号判定と、移行が必要な場合にタグ提案前に実機の `--check` で検出する手順を記載してください。**根拠は確認済み。** 版の規則と計画の前提を照合しました。R4c の変更前の起動は未実行です。 [README「バージョニング」](README.md:945) · [root AGENTS.md](AGENTS.md:26)

#### Minor

- **M1 — RED の集計単位と試験名を揃えてください。** Context・Architecture と Task 1 Step 1・2。Architecture は Python 試験 1 件と書いていますが、Step 1 は 2 件を追加します。`--launcher-only` 上では、その 2 件は既存の Python 一式の `check` 1 件の `[FAIL]` になります。その集計行と unittest 内の失敗名を別々に指定すると、既存の失敗一覧と比較できます。また、Step 2 にある R3 の対照は Step 1 に定義されていません。**根拠は確認済み。** [Python 一式の呼び出し](test-build.sh:1180)

- **M2 — 公開用の計画とレビュー資料から除く項目を揃えてください。** Global Constraints 34 行目と Task 2 Step 5。個人運用規則はホストのパスを含む計画の公開を禁じています。絶対パスに加え、計画に残る ホストの checkout の相対表記のようなホスト固有の表記も対象にし、保存する計画・過去版・レビュー出力と投稿用レビューを公開前に確認する手順にしてください。**根拠は確認済み。** [c3c の個人運用規則](/home/tsu/Projects/c3c/.claude/AGENTS.md:11)

### 判定

**修正後に渡せる。** 7 か所と `dirname` の前段 2 か所は計画に対応しており、案 B で通常起動と `--check` に同じガードを通す方針も妥当です。`RUN_DIR` の既定設定での停止と起動可能な条件を計画に反映し、必須検証と RED の判定条件を揃えてから実装へ渡せます。

境界区分、Opus 推奨、既存 worktree での `executing-plans` は、変更対象とタスクの依存順に合っています。提示されたスキル対応表に照らして、計画冒頭の実行・TDD、Task 2 のレビュー受け取り、PR 前と完了報告前の指定を確認しました。Task 1 Step 2・5 は想定外なら停止する指示なので、`systematic-debugging` の指定は不要です。

### 見なかったこと

- `.git` の実体を読めず、ブランチ・HEAD・差分と計画の SHA の照合はできませんでした。`./lint.sh` も対象ファイルの列挙で終了コード 1。Compose・ruff・Markdown 検査は `not run` です。対象シェルの構文検査と `c3c`・`test-build.sh` の shellcheck は成功し、内部変数の unittest は現行コードで 13 件成功しました。
- `./test-build.sh --launcher-only`、個別の `EntryResolutionTests`、実 Podman 検証は、一時ディレクトリ・ログ等への書き込みが必要なため `not run` です。修正前後のランチャー全体の挙動は実測していません。
- superpowers 各スキルの `SKILL.md` 本文とレビュー認定の記録は、許可された読み取り範囲に含まれていません。スキル指定は、渡された規則と対応表で照合しました。

