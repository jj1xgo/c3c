### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

- **C1 — 変異試験が、消した名前を親から渡さなくなる。** Task 2 Steps 1–2 は `export -n` の一覧から試験入力を作り、変異では同じ一覧から `name` を消す。そのため、変異版でも親は `name` を export せず、Expected の `leaks` に `name` が現れない。指定の `-p 'test_c3c_launch.py' -k ...` では `C3cInternalNamesTests` も走らない。`name` と `BUILD` は固定の回帰入力にし、全件試験では変更前に取得した一覧を使う。変更前の `c3c`、または fixture 内の `self.launcher` だけを変異させた版で、漏れを検出することを確かめる。これで作業ツリーの復元も不要になる。現手順の `git status --short` には Step 1 で編集したテストが残る。**根拠は確認済み。** [計画 Task 2](../2026-12-13-parent-export-292.md:148) · [fixture](../../../../tests/test_c3c_launch.py:317)
- **C2 — `-b` の引数比較は、正しい実装でも失敗する。** Task 2 Steps 1–2 の指示どおりに全引数を比較すると、各起動で生成する `--name` と、同じ名前を使う `podman ps` の引数が異なる。既存テストも連続起動で名前が異なることを確認している。この差を内部変数の先読みと判定すると、正常な版で作業が止まる。既存の `self.fake_od()` で乱数を固定し、各ケースの fixture 状態を揃える。**根拠はコードで確認済み。新テストの失敗結果は推測。** [計画 Task 2](../2026-12-13-parent-export-292.md:153) · [名前の生成](../../../../c3c:624) · [既存テスト](../../../../tests/test_c3c_launch.py:1558)
- **C3 — 静的検査が、一覧への追加漏れを見逃す。** Task 1 Steps 1–4 の規則は `for NAME in` を数えるが、Bash は `for item; do ...; done` でも `item` に代入する。親が `item` を export した状態では、一覧から漏れたまま子へループ変数の値が渡ることを Bash 5.3.15 で確認した。現行 `c3c` にも、区切りの列挙にない `case` の `)` 直後の代入がある。また、二重引用符の中を一律に空白化すると、内部で実行される `$(...)` の代入も消える。`for` の両形式、`case` の枝、二重引用符内のコマンド置換を試験に足す。対応範囲を絞るなら、対応外の代入を見つけた時点で検査を失敗させる規則も計画に書く。**根拠は Bash の挙動と現行コードで確認済み。未実装の抽出器がどこまで拾うかは推測。** [計画 Task 1](../2026-12-13-parent-export-292.md:58) · [現行の `case` 文](../../../../c3c:176)

#### Important（直すべき）

- **I1 — 子の環境の値が維持されることを判定できない。** Task 2 Step 1 の通常起動はキーだけを比較する。`-b` の `ASSET_HASH`・`BASE_IMAGE` も等値だけなら、両方で欠落して `None` になった場合に通る。変更前の通常起動も対照に含め、呼び出しごとの環境の値を比べる。時刻や起動ごとのファイル名は固定するか、その値の意味を個別に検証する。build・preflight・本 run では両キーの存在と値を確かめ、他の呼び出しでは両キーが出ないことを確かめる。README の「その名前は子に渡らない」にも、compose には明示した値が渡る例外を反映する。**根拠は確認済み。** [設計のゴール](../../../../docs/superpowers/specs/2026-12-13-parent-export-292-design.md:15) · [計画 Task 2](../2026-12-13-parent-export-292.md:150) · [偽 Podman の記録](../../../../tests/test_c3c_launch.py:55)
- **I2 — 実装、文書、試験の順序が規則と設計に合っていない。** Task 1 Step 7 で挙動変更をコミットし、Task 2 Step 5 で README を更新する順番は、root `AGENTS.md` の同一コミット要件に反する。承認済み設計は変更前に回帰試験が落ちることも求めている。固定入力の試験を先に作り、漏れで失敗することを確認してから `c3c` を変更し、README と同じコミットに入れる。コミット操作は個人運用の補足に従い、既存の承認範囲を確認する。**根拠は確認済み。** [計画 Task 1 Step 7](../2026-12-13-parent-export-292.md:129) · [設計の試験順序](../../../../docs/superpowers/specs/2026-12-13-parent-export-292-design.md:43) · [root AGENTS.md](../../../../AGENTS.md:15)
- **I3 — `test-build.sh` の変更が承認済み設計の範囲を越える。** Task 1 Step 6 が変更する `test-build.sh` は、設計の「ゴールでないもの」に明記されている。計画が予定している設計の二つの訂正にも含まれない。既存の `--launcher-only` が読む `test_c3c_launch.py` から新しい静的検査も実行する構成なら、CI への配線を増やさずに済む。独立ファイルを `test-build.sh` に加える構成を選ぶ場合は、設計に配線変更を明記する。**根拠は確認済み。** [設計の対象外](../../../../docs/superpowers/specs/2026-12-13-parent-export-292-design.md:20) · [計画 Task 1 Step 6](../2026-12-13-parent-export-292.md:122) · [既存の試験入口](../../../../test-build.sh:1177)
- **I4 — 実機試験の事前条件と合否に穴がある。** Task 3 の `podman ps -a` はコンテナの有無を確認する。イメージの有無は確認せず、現行 `c3c` はイメージが無ければ `-b` が無くてもビルドする。対象イメージを起動前に確認し、起動中に見る出力と終了後に見るコンテナを同じ起動に紐づける。Task 4 へ進める条件も明記する。**根拠はコードで確認済み。実機でイメージが存在するかは未確認。** [計画 Task 3](../2026-12-13-parent-export-292.md:188) · [自動ビルドの分岐](../../../../c3c:3623)

#### Minor（直せばよい）

- **M1 — スキルの指定位置と完了報告。** 提示された対応表では、Task 2 Step 2 の `systematic-debugging` は Step の先頭に置き、fixture の失敗をその場で調べる分岐だけに適用すると明記する。Task 4 Step 5 で最終報告まで行うなら、その直前にも `verification-before-completion` を指定する。既存の worktree を使うため、`using-git-worktrees` が必要な Step は無い。PR 前の CLI 二重レビューも `dispatching-parallel-agents` の対象外。**根拠は提示表と計画で確認済み。** [計画 Task 2 Step 2](../2026-12-13-parent-export-292.md:158) · [計画 Task 4](../2026-12-13-parent-export-292.md:212)
- **M2 — 検証コマンドの終了コードを個別に取る。** Task 1 Step 5 の `unittest ...; ./lint.sh; echo rc=$?` は、試験が失敗しても続行し、最後に lint の終了コードだけを表示する。二つのコマンドを分け、各終了コードと期待値を書き、片方が落ちたらその Step は未完了とする。**根拠は確認済み。** [計画 Task 1 Step 5](../2026-12-13-parent-export-292.md:118)

### 判定

**見直しが必要。** 方式 A は承認済みの方針に合い、Bash 5.3.15 の短い再現でも `export -n` が `local` とグローバルの両方に効いた。区分「境界」とホストの Opus 推奨は妥当だが、Task 1 の漏れ検出と Task 2 の失敗・成功の判定を直すまで、全タスクを実行しても設計のゴールを確認できない。

### 見なかったこと

- 計画指定の `unittest` コマンド 3 本は実行した。いずれも現 checkout に対象テストがまだ無く、0 件・終了コード 5。実装後の Expected は未確認。
- `bash -n` は `c3c`・`test-build.sh`・`lint.sh` で成功。`./lint.sh` は worktree 外の Git メタデータを読めず終了コード 1。lint の各検査は `not run`。ブランチ・差分・worktree 一覧・SHA・タグも Git では照合できなかった。
- `./test-build.sh --launcher-only` はログと一時ファイルを書き込むため `not run`。実 Podman の起動・終了確認も、ホストの状態を変更するため `not run`。
- superpowers の各 `SKILL.md` の description は閲覧範囲外。スキル指定は提示表と `~/.agents/AGENTS.md` で照合した。

