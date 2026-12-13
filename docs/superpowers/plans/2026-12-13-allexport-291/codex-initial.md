### 指摘

#### Critical

- **C1 — 親が同名の変数を export 済みだと、計画のゴールどおりにはならない（確認済み）。** Goal、Review Focus 1、Task 1 Step 1・3・5。Bash 5.3.15 で計画の変更をメモリ上の `c3c` に適用し、名前決定と後始末の関数をダミーの Podman で実行した。親の環境が `SHELLOPTS=allexport` と空の `name` を含む場合、`SHELLOPTS` は消えたが、`ps` と `stop` には関数内で代入したコンテナ名が `name` として届いた。`set +a` は新たな自動 export を止めるが、同名変数に既に付いている export 属性は外さない。承認済みの二行で進めるなら、保証を「allexport が新たに付ける export を止める」と明記し、Goal・テストの前提・不変条件をそろえる。親が export 済みの同名変数まで保証の対象にするなら、先に承認者と扱いを決め、この入力を回帰試験に加える。 名前決定（`c3c:611`）・後始末（`c3c:2535`）

#### Important

- **I1 — 実機試験に、片方の起動だけが消えることの確認がない（確認済み）。** Task 2 Step 1〜3。単一起動の `/exit` と前後のコンテナ一覧では、端末を閉じたときに並走中の起動を巻き込まないことを判定できない。README が #282 の変更時に求めるとおり、同一プロジェクトを二つの端末で起動して本起動の名前または ID を記録し、一方の端末を閉じる。閉じた側だけが消え、残った側が `/exit` で終了コード 0 になることを Expected に加える。 README「変更後の確認」（`README.md:889`）

- **I2 — Codex を選んだ場合のレビュー経路と実行条件が食い違う（確認済み）。** Task 3 Step 2・5、178〜182 行。Step 2 は Claude headless → Codex の起動を指示する一方、`/goal` は Codex 側だけを起動して止まると指定している。Claude 実装時の CLI 二重起動と、Codex 実装時に独立した Claude 対話セッションへ渡す手順を明記する。後者では、Claude 側の結果が出るまで Codex の結果を一時ファイルに置き、handover には対象 SHA と計画の場所を記す。その後に誰が指摘反映・再検証・PR 作成を再開するかも指定する。`ネットワークは要らない` はローカル試験に限り、`/goal` に含まれる独立 Codex のモデル接続と、承認者が行う実機起動の実行条件を明記する。 グローバル規則（グローバル規則の 58 行目）

- **I3 — レビュアーが対象差分を取得できる手順と、修正後の検証手順が不足している（確認済み）。** Task 3 Step 1〜5。今回の read-only レビューでは worktree 外の `.git` を参照できず、Git コマンドが失敗した。Step 2 の `origin/main..<HEAD の SHA>` に加え、進行役が基点と対象 SHA を確定し、差分と検証ログを `-r` で渡す手順を書く。Step 3 で修正した場合は、影響する検証を修正後の版で再実行し、その SHA で確認限定巡を終えてから PR に進む。Step 5 の引き継ぎには、PR 後の Codex に渡す PR 本文・コメント・差分・CI・`mergeStateStatus` の取得担当も書く。 グローバル規則（グローバル規則の 89 行目）

- **I4 — 計画を指示どおり公開先へ写すと、ホスト固有のパスが入る（確認済み）。** 15・28・190 行。レビュー記録の一時出力先が絶対パスのまま残っている。公開コピーをコミットする前に、検証対象の版を識別できる記述を残し、実際の出力先は非公開の記録に置く。 個人運用の補足（個人運用の補足の 11 行目）

#### Minor

- **M1 — 「普段の起動」の比較条件を明示する（確認済み）。** Global Constraints、Review Focus 3、Task 1 Step 5。親が空の `SHELLOPTS` を export した場合も、変更前は子に `SHELLOPTS` が届き、変更後は消えた。比較の基準を「親が `SHELLOPTS` を export していない起動」とし、export 済みなら `allexport` の有無を問わず外すと書く。
- **M2 — 想定外の失敗を調べる Step にスキル指定を足す（確認済み）。** Task 1 Step 2 は `C3C_IMAGE_REF` の失敗時に試験を直す指示があるため、先頭に `**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging` を置く。`C3C_IMAGE_REF` の assertion を `leaks` の assertion より前にすると、想定した赤が出たときも fixture の誤りを判別できる。グローバル表に照らし、計画先頭の実行スキル、TDD、Task 3 の完了確認・レビュー受け取り・PR 前の指定は場面と一致している。Task 2 の異常時は報告して止まる手順なので、同スキルの追記は不要。 グローバル規則（グローバル規則の 38 行目）
- **M3 — lint と PR 作成の細則を手順に反映する（確認済み）。** Task 1 Step 6 の版差警告の例外は、版が判明している開発コンテナの場合に限定する。Compose または ruff の検査を省いた場合は、`rc=0` でもその検査を理由付きで `not run` と記録する。Task 3 Step 2 は `claude-review` と `codex-review` の `SKILL.md` の場所を示し、Step 4 は PR 本文末尾に実効モデル名とプロジェクト名の署名を加える。 プロジェクト規則（`AGENTS.md:17`）・グローバル規則（グローバル規則の 16 行目）

### 判定

**修正後に渡せる。** 承認済みの二行と既存 fake Podman の拡張は、allexport による自動 export を起動全体で止める最小の構成で、区分「境界」とホスト実測を含む場合の Codex 推奨・ホスト Opus 代案は規則に沿っている。C1 の保証範囲を確定し、二端末の実機試験と独立レビューの経路を計画に反映してから実装へ渡せる。

**確認した結果。** メモリ上で適用した変更は `bash -n` と ShellCheck 0.11.0 を通過し、試験コードの Python 構文も通った。Bash 5.3.15 の関数抜粋では、`SHELLOPTS` 未設定、空、`allexport`、`allexport:nounset` を確認した。同名の `name` が親にない条件では、変更前に `ps`・`stop` に出た `name` と、`compose` を含む各呼び出しに出た `SHELLOPTS` が変更後に消えた。親の `MAIN_RUN_CONTAINER_NAME` が空で export 済みでも、冒頭に残す処理で子には届かなかった。`C3C_IMAGE_REF` は変更前後とも明示した値が届いた。`C3C_LAUNCH_IDENTITY_FILE` と `.c3c/env` の許可キーは、既存の明示 export を残す記述をコードと照合した。

### 見なかったこと

- `MainRunNameTests` は現行版で 6 件を選択したが、すべて fixture が `/tmp` を作る段階で `ERROR`。計画どおりの赤・緑の全体実行は `not run`。赤の漏出箇所は上記の関数抜粋で確認した。
- `./lint.sh` は対象列挙の `git ls-files` が失敗し、`rc=1`。集約 lint の各検査は `not run`。同じ理由でブランチ・差分・対象 SHA を Git からは確認できなかった。
- `./test-build.sh --launcher-only` はログと fixture の書き込みが必要なため `not run`。実 Podman の一覧、findsummits のイメージと起動・終了は、ホストの Podman 状態を使うため `not run`。
- Issue #291 の本文と superpowers の各 `SKILL.md` の description は、渡された読み取り範囲では確認できなかった。スキル指定の判定には、渡されたグローバル規則の対応表を使った。

