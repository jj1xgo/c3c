**直った項目**

- **C1** — ファイル削除と同じ Task で隔離用コピーの一覧2か所を更新し、plugin の実マウント試験と probe も削除する手順になっています。
- **C2** — Compose lint の必須マウント一覧と、短縮表記・long syntax 両方の fixture を更新し、残るマウントと IPv6 の否定ケースを維持します。
- **I1** — `run_check_mode()` がシェル環境の値を一度検査し、対象0件でもエラーを1回出して終了コード1になることを試験します。
- **I3** — 記憶専用の試験は Task 1 で削除し、イメージ固定と起動時の身元情報の試験は Task 4 で Claude の検証を残します。
- **I4** — `--help claude` と `--bypass` の期待結果が整理され、Compose の環境変数とマウントの不在を別々に検証します。
- **I5** — README の修正箇所、最終 grep で許容する行、通常モードの `test-build.sh`、旧イメージの準備手順と実機での合格条件が明記されています。

**直っていない項目**

- **C3** — Task 5 の共用 fixture、`ProjectDirEnvTests`、Claude 側の試験実行条件は反映済みです。Task 4 は opt-out 試験の「末尾だけ」を削る指示なので、先頭の `self.approve_codex()` が残ります。この呼び出しも削り、Codex の確認より後ろにある Claude の `--check` は残すと明記する必要があります。 [Task 4 Step 5](<計画>:253) · [対象の試験](tests/test_c3c_config.py:658)
- **I2** — launcher の書き換え試験と不変条件は維持されています。ただし、最終的に残る試験は任意名のファイルを使うため、v21 が実際に読む記録を無視する回帰確認になりません。既存の `snapshot()` は更新時刻も比較しません。 [Task 1 Step 4](<計画>:115) · [snapshot の実装](tests/test_c3c_launch.py:335)
- **I6** — PR 後の引き継ぎ、完了報告前のスキル指定、計画の保存先は反映済みです。コミットは引き続き Task ごとの7本で、PR 前に設計の3本へまとめる手順がありません。 [Global Constraints](<計画>:28) · [設計のコミット分割](docs/superpowers/specs/2026-12-12-remove-codex-interactive-design.md:65)

**判定 — 修正後に渡せる**

