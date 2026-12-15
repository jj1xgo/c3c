### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

該当なし。

Task 1・2 の本体の変更は、承認済みの案 A と整合しています。3 か所とも `prepare_launch_identity()` より前に実行され、既存の HUP・TERM の trap を上書きする経路は見つかりませんでした。`rc` も既存の `export -n` の一覧にあります。

#### Important（直すべき）

**I1　承認記録の復元試験が、TERM を無視して起動した環境で失敗する**

- **該当箇所**　Review Focus 37 行目、Task 2 Step 1（136 行目）
- **問題**　Task 1 には TERM を無視している場合の skip が明記されていますが、Task 2 の復元試験にはありません。親が TERM を無視している場合、`trap - HUP TERM` の後も TERM は無視され、期待する `-signal.SIGTERM` になりません。
- **直し方**　Claude・MCP の復元試験にも `self.own_sigign() & (1 << 14)` による skip を明記する。併せて `self.launch(tty=True, answer='y')` と指定する。`run_launcher()` は `tty=False` が既定で、`answer` だけでは承認できません。
- **根拠**　確認済み。`tests/test_launch_preflight.py:248–273` と既存の信号試験を確認しました。Bash 5.3.15 の模型でも、TERM を無視して起動すると復元後の TERM で停止せず rc 0 になりました。

**I2　修正前の検証手順と、Task 2 の Expected に不足がある**

- **該当箇所**　Task 1 Step 2、Task 2 Step 2、Verification 201 行目
- **問題**　Task 2 の `-k survives_group_signal` では、Expected にある `hup_term_restored` の試験は実行されません。また、Task 2 の修正前は Task 1 の変更済みなので、検証対象を一律に「62f981b」とする記述は正確ではありません。root `AGENTS.md` のバグ修正時に求める修正前の `./lint.sh` と `--check` の裏取りも手順にありません。
- **直し方**　最初に現行版の lint と隔離環境の `-k CheckTests` を実行し、結果を控える。Task 2 Step 2 に `-k hup_term_restored` の実行を追加する。各 RED の対象は「Task 1 の製品変更前」「Task 1 完了後・Task 2 の製品変更前」と区別し、対象 SHA を記録する。
- **根拠**　確認済み。現行版の unittest のテスト選択を実行し、`survives_group_signal` が選ぶのは既存の 3 試験だけと確認しました。`CheckTests` は `tests/test_claude_project_launch.py:783` から始まり、実際に `--check` を呼びます。

**I3　commit の承認範囲とレビュー修正後の commit が明示されていない**

- **該当箇所**　Global Constraints 32 行目、Task 1・2 Step 6、Task 3 Step 3・5
- **問題**　`.claude/AGENTS.md:63` は確認なしの自動 commit を禁止しています。計画は push の確認だけを明記しています。また、PR 前レビューで直した場合、再検証と SHA の記録はありますが、修正を commit して確認限定巡と push の対象を一致させる手順がありません。
- **直し方**　計画・レビュー資料・実装・レビュー修正の commit を既存承認がどこまで含むか確認し、未承認分だけ事前に確認すると明記する。レビュー修正後は commit、再検証、確認限定巡を行い、最終確認済み SHA と push 対象の一致を確かめる。
- **根拠**　確認済み。個人運用の Git 規則と計画の手順を照合しました。既存の commit 承認の有無は未確認です。

**I4　PR 作成に必要なスキルの指定位置が規則と合わない**

- **該当箇所**　Task 3 冒頭（172 行目）、Step 4・5
- **問題**　`verification-before-completion` と `finishing-a-development-branch` が Task 冒頭にまとめられています。グローバル指示では該当する Step の先頭に指定します。現在の位置では PR 前レビューと修正の前に読み込む余地があり、実行順が曖昧です。
- **直し方**　Step 4 に最終検証を含めて先頭に `**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion` を置き、Step 5 の先頭に `**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch` を置く。完了報告を別の区切りにするなら、そこにも検証の指定を置く。
- **根拠**　確認済み。グローバル指示の「superpowers との関係」41・46・49 行目との照合によります。

#### Minor（直せばよい）

**M1　台帳試験は既存の試験に統合できる**

- **該当箇所**　Task 1 Step 1（61–89 行目）
- **問題**　新旧の試験で、台帳の準備、信号送信、内容、終了コードの確認が重複します。新しい試験では一時ファイル・権限・prune の確認も省かれています。
- **直し方**　Task 2 と同様に、既存の `test_ledger_rewrite_survives_group_signal` に生存確認と `times=2` を足す。既存の検査を全ケースで維持できます。
- **根拠**　確認済み。`tests/test_claude_project_launch.py:899–923` と計画のコードを比較しました。

**M2　復元試験のコード例がそのままでは動かない**

- **該当箇所**　Task 1 Step 1（78–86 行目）
- **問題**　`wrapper_dir` の定義、偽の podman の生成、実行権付与、skip の処理がコメントだけです。コードをそのまま追加すると `NameError` になります。
- **直し方**　実行可能なコードを載せるか、偽の podman を作って PATH の 1 項目を返すヘルパーのインターフェースを定める。
- **根拠**　確認済み。計画の Python コードを AST で読み、`wrapper_dir` が未定義であることを確認しました。

**M3　HUP の連続送信で確認できる範囲を明確にする**

- **該当箇所**　Review Focus 40 行目、Task 1 Step 1（89 行目）
- **問題**　間隔なしの HUP 2 回は、受信側で 1 回にまとめられる可能性があります。設計の模型は 50 ms 間隔なので、同じ条件の再現にはなりません。
- **直し方**　2 回目の前に短い待ち時間を置き、偽の `mv` の待ち時間内に収める。試験の説明も「2 回送信しても正常に終了する」とする。
- **根拠**　推測。送信手順の違いは確認済みですが、実際の配送回数は測定していません。

**M4　失敗経路の試験について、確認できる内容を区別する**

- **該当箇所**　Review Focus 39 行目、Task 2 Step 4
- **問題**　既存の `mv` 失敗試験では、旧記録の保持、一時ファイルの削除、起動停止を確認できます。失敗直後に終了するため、trap の復元を省いた実装でも通りえます。
- **直し方**　失敗経路の復元は、`restore_hup_term` がエラー分岐より前にあることをレビューで確認する項目にする。既存試験の説明は実際の検査内容に合わせる。
- **根拠**　確認済み。`tests/test_claude_project_launch.py:367–374,700–710` を確認しました。

**M5　文書と PR 作成の細部を補う**

- **該当箇所**　Task 1 Step 3、Task 2 Step 5、Task 3 Step 3–5
- **問題**　`c3c:454` の「trap はこのサブシェルだけに閉じ」は本体にも trap を追加すると紛らわしくなります。README の試験説明では MCP 側の `ApprovalStoreSymlinkTests` が更新対象から漏れています。また、PR の署名と `codex-review`・`review-data` の SKILL.md のパスが明記されていません。
- **直し方**　注釈は EXIT の trap と信号の無視を指すように限定する。README の対象クラスを補い、PR 本文末尾の実効モデル名による署名と各 SKILL.md の参照先を加える。
- **根拠**　確認済み。現行コード、README 906 行目、グローバル指示 16・41 行目を照合しました。

### 判定

**修正後に渡せる。** 案 A の実装方針と Task 1 → 2 の依存順は目的に合っており、承認記録の不変条件に関わるため区分「境界」・推奨実装「Opus」も妥当です。復元試験の境界条件、修正前の検証、commit と PR 前の手順を補ってから渡すのが適切です。

### 見なかったこと

| 検証 | 結果 |
|---|---|
| 現行 `c3c` の `bash -n` | PASS |
| `test_c3c_internal_names.py` | 13 件 PASS |
| 計画の変更をメモリ上で反映した `c3c` の構文検査・ShellCheck 0.11.0 | ともに rc 0 |
| Bash 5.3.15 の独立した模型 | 旧方式の HUP・TERM は本体が `Z`、案 A は `S`。案 A の終了コードは 129・143、INT は 1。復元後の TERM は −15 |
| `./lint.sh` | rc 1。worktree 外の Git 管理情報を読めず、対象スクリプトの列挙で停止。Expected 未達 |
| Task 1・2 の実際の RED・GREEN、`--check`、`./test-build.sh --launcher-only` | `not run`。一時ディレクトリ、fixture、ログの書き込みが必要 |
| Git の branch・差分・commit SHA | `not run` 相当。Git 管理情報へのアクセス制限により照合不能 |
| superpowers 各スキルの description 原文 | `not run`。読み取り許可範囲に含まれず、提示された対応表とグローバル指示で判定 |
| 実 Podman・CI・実際の端末閉鎖 | `not run`。今回の独立した計画レビューの範囲外 |

模型は信号処理の確認用です。実際の台帳・承認記録の書き換え完了と実装後の回帰試験の成功は未確認です。
