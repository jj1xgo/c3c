### 指摘

#### Critical

該当なし。現行コードの呼び出し順を照合し、計画どおりに 3 か所を前面の subshell のまま囲めることを確認しました。Bash 5.3.15 のファイルを書かない模型では、HUP・TERM を受けた launcher が子の完了まで生き、完了後に 129・143 で終了しました。[実装の呼び出し順](c3c:3608)

#### Important

- **I1 — Task 1 の `record_launcher_alive_at_mv()` と Task 2 の共用試験。確認済み。** 3 か所とも `alive` を記録するのは本物の `mv` の**直前**です。その直後に launcher が終了し、`mv` が後から完了しても、`communicate()` が子の出力パイプを待つため、生存・終了コード・最終内容の全 assertion を通りえます。ファイルを書かない模型で、観測結果が `alive`、launcher の終了コードが 143、書き換え完了の通知はその後、という順序を確認しました。偽の `mv` は本物の `mv` を実行して戻り値を受け取り、**成功直後**に launcher の状態を記録してから、その戻り値で終了する形にしてください。[計画の試験ヘルパー](plan-initial.md（レビュー時の計画）:54) [テストランナー](tests/test_launch_preflight.py:248)

- **I2 — Task 2 Steps 1–2。実行条件と選択範囲は確認済み。試験の成否は推測。** `answer='y'` だけでは `tty=False` のままで、Claude と MCP のどちらもホストの承認記録を書きません。また、Step 2 の `-k survives_group_signal` は Task 1 の台帳試験も選びますが、追加する復元試験は選びません。両方の復元試験を `tty=True, answer='y'` で起動し、MCP 側は `use_mcp()` のある `ApprovalStoreSymlinkTests` に置いてください。Step 2 に承認の 2 本だけを選ぶ失敗確認と、復元試験を実行して成功を確認するコマンドをそれぞれ書いてください。[計画の Task 2](plan-initial.md（レビュー時の計画）:133) [Claude の TTY 分岐](c3c:1500) [MCP の TTY 分岐](c3c:2866)

- **I3 — Task 1・2 の trap 復元試験。確認済み。** 3 本とも TERM だけを送るため、例えば `restore_hup_term()` を誤って `trap - TERM` と実装しても通ります。Bash の模型で、その場合は復元後の TERM が `-15`、HUP が 129 になることを確認しました。既存の `SigIgn` 試験も、残った捕捉用の trap は検出しません。3 経路の復元試験を HUP・TERM の両方で回し、対象の信号を試験プロセスが無視している場合だけ、そのケースを skip してください。[台帳の復元試験](plan-initial.md（レビュー時の計画）:78) [承認の復元試験](plan-initial.md（レビュー時の計画）:136)

- **I4 — Task 1・2 Step 6、Task 3 Steps 1・5。確認済み。** `lint.sh` の Expected が警告ゼロだけを指定し、PR 本文に書く `not run` も実機だけです。コンテナ内で許容される既知の版差警告と、Compose・ruff の検査を実施できなかった場合の扱いを明記してください。また、信号の継承や `jq` 不在で対象試験が skip されても unittest は終了コード 0 になりえます。Task 3 は失敗件数に加えて、3 経路の HUP・TERM が実際に走ったことをログで確認し、未実行項目は理由と残る確認先を記録してください。[開発ガイダンス](AGENTS.md:11) [README の lint 要件](README.md:882) [MCP 試験の skip 条件](tests/test_claude_project_launch.py:614)

- **I5 — Global Constraints の計画保存、Task 1・2 Step 6、Task 3 Steps 3–5。確認済み。** 計画保存と実装のコミットには、`.claude/AGENTS.md` が求める確認をどの承認で満たすか書いてください。初回レビューの Critical・Important の当否は Step 3 の受領時に採否と併せて記録し、Step 4 は未確認分の見直しにしてください。Step 5 には、正式な例外で進む場合のレビューの `not run`・理由・事後レビュー先と、PR 本文末尾の実効モデル名による署名も必要です。[c3c の Git 運用](.claude/AGENTS.md:62) [グローバル指示](~/.agents/AGENTS.md:12)

#### Minor

- **M1 — Review Focus と Task 1 Step 1 の連続 HUP。確認済み。** `kill` を直後にもう一度呼んでも、未処理の標準シグナルは合流しうるため、2 回送ったことだけでは設計の「50 ms 間隔で 2 回」と同じ試験になりません。未処理の HUP を 2 回送って 1 回分だけ待ち受けられることを確認しました。設計の間隔を再現し、2 回目まで書き換えが続くよう試験側で制御してください。台帳の生存確認と終了コード確認は、既存の `test_ledger_rewrite_survives_group_signal` にまとめられます。[設計の実測条件](docs/superpowers/specs/2026-12-15-signal-wait-record-309-design.md:20) [既存の台帳試験](tests/test_claude_project_launch.py:899)

- **M2 — Task 3 のスキル指定と完了手順。提示された対応表で確認済み。** `verification-before-completion → finishing-a-development-branch` は Task の先頭から PR 作成の Step の先頭へ移し、完了報告にも `verification-before-completion` を指定してください。TDD の先頭指定、実行方法の定型行、Step 3 の `receiving-code-review` は対応表に沿っています。想定外の試験結果を現場で調べる Step には `systematic-debugging` を指定し、停止して報告する Step はその条件を明記してください。サブエージェント経路を選んだ場合は、コントローラに残した Step を台帳の `Ruling` に記録する指示も足してください。[Task 3](plan-initial.md（レビュー時の計画）:170) [スキルの指定規則](~/.agents/AGENTS.md:32)

- **M3 — Task 3 の完了報告。確認済み。** プロセスの終了状態がシグナル終了から `exit 129/143` に変わり、Python の `returncode` などから観測できます。コミット後に、README の基準で SemVer の番号案と互換性の根拠を報告する手順を足してください。[タグ提案の規則](AGENTS.md:22) [README の判定基準](README.md:936)

### 判定

**修正後に渡せる。** Task 1 が台帳、Task 2 が両方の承認記録を担当する順序と文書更新の範囲は妥当で、承認記録の不変条件に触れるため区分「境界」と Opus 推奨にも整合します。案 A のまま、書き換え**完了**と両信号の復元を観測できる試験に直し、実行・報告の条件を補えば実装に渡せます。

### 見なかったこと

- launcher の回帰試験と `./test-build.sh --launcher-only` は `not run`。fixture とログの書き込みが必要です。現行ファイルの試験選択は読み取り専用で確認し、`test_c3c_internal_names.py` は 13 件すべて通りました。現行の `c3c` と、計画の変更をメモリ上だけで反映した版は、`bash -n` と ShellCheck 0.11.0 を通過しました。
- `LINT_SKIP_COMPOSE=1 ./lint.sh` は worktree 外の Git メタデータを読めず、対象列挙で終了コード 1 でした。完全な lint は `not run` です。同じ制約で、ブランチ・基点・設計コミットの SHA と作業ツリー差分は確認できませんでした。
- superpowers 7.1.0 の各 `SKILL.md` は許可された読み取り範囲に無く、各 description との独立照合はできませんでした。スキル指定は提示された対応表とグローバル指示に照らして判定しました。
