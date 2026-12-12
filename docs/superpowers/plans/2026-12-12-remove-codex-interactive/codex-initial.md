### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

- **C1｜Task 1 Step 3–4、Task 2 Step 3–4、Task 5 Step 4–5。削除したファイルを必須試験がコピーする（確認済み）。** `--launcher-only` が呼ぶ `run_config_ro_launcher_tests()` と `run_home_mount_launcher_tests()` は、隔離用コピーに `compose.codex-plugins.yml`、`agent-preference.py`、`codex-mcp-audit.py` を要求する。計画が明示する `stage_common_context()` の修正だけでは、最初のファイルを削除した Task 1 でコピーが失敗する。さらに `--config-ro-only` と通常モードが使う `run_config_ro_tests()` には、削除する plugin override の実マウント試験が残る。各ファイルの削除と同じ Task で両方のコピー一覧を更新し、Task 1 で plugin 専用の実マウント試験とその probe も外す。 [ランチャー試験の入口](test-build.sh:1223) · [隔離用コピー 1](test-build.sh:2179) · [隔離用コピー 2](test-build.sh:2917) · [実マウント試験](test-build.sh:737)

- **C2｜Task 1 Step 3–4。Compose の統合 lint が廃止するマウントを要求する（確認済み）。** `compose_merged_overrides_ok()` の必須 `:ro` 一覧に `/home/node/.codex/plugins/cache` がある。計画が列挙する override 名の削除や配線を確認する行の変更だけでは、この検査が残る。現行の検査関数に、残すマウントと IPv6 設定をそろえ、plugin マウントだけを省いた fixture を渡すと終了コード 1 になった。Task 1 で必須一覧と短縮・long syntax の両 fixture を同時に変え、残るマウントと IPv6 の否定ケースを維持する。 [lint の検査関数](lint.sh:198) · [両形式の fixture](tests/test-lint-compose-checks.sh:128)

- **C3｜Task 4 Step 5–6、Task 5 Step 1–5。残す試験に旧経路の期待値と fixture が残る（確認済み）。** Task 4 は `test_codex_guard_names_the_adopted_env_path` の削除を指定するが、別の `test_empty_project_file_is_an_explicit_opt_out_not_missing` も `approve_codex()` を呼び、旧構文で終了コード 1 と opt-out 案内を期待する。新 parser では終了コード 2 になる。Task 5 では、保持する `ProjectDirEnvTests` が Codex を実行し、共用 `EntrypointCase.setUp()` が削除する固定パスの存在を必須にしている。Task 4 で opt-out 試験の Codex 対話部分だけを外し、Claude 側のステージングと診断を残す。Task 5 では共用 fixture の切り替えと `ProjectDirEnvTests` の Claude 化を明記し、`test_claude_project_entrypoint.py` も通過条件に含める。 [opt-out 試験](tests/test_c3c_config.py:658) · [共用 fixture](tests/test_codex_entrypoint.py:109) · [記録先の試験](tests/test_codex_entrypoint.py:213)

#### Important（直すべき）

- **I1｜Task 1 Step 1・3。診断対象が 0 件だと、シェルに残った設定を見落とす（確認済み）。** 空の起動台帳で `CODEX_HOST_PLUGINS=1 c3c --check` を実行する場合、計画が指定する `check_one_project()` は一度も呼ばれない。設計は `--check` で旧設定をエラーとして知らせ、診断を続けた上で非ゼロにする。シェル環境の値は `run_check_mode()` で一度検査し、`.c3c/env` の行は各プロジェクトで検査する形にすれば、0 件での見落としと複数件での重複を防げる。空台帳での終了コードと案内を試験に加える。 [設計の残存設定要件](docs/superpowers/specs/2026-12-12-remove-codex-interactive-design.md:190) · [診断対象の組み立て](c3c:3732) · [診断ループ](c3c:3840)

- **I2｜Task 2 Step 1–4。実際の v21 の記憶を使わず、維持すべき回帰試験も一緒に消す（確認済み）。** `x.json` は v21 が対象プロジェクトについて読むファイル名にならないため、実際に保存された Codex 選択を無視することを検証できない。Step 1 で削除前の `set_pref()` を使うか、非 Git fixture の旧キーを算出し、記録の内容と更新時刻を比較する。また `MemoryUpdateTests` には、ビルド中・本起動中に launcher が同じ inode で更新されても動作を続ける試験がある。記憶の assertion だけを外し、Claude の試験として残す。不変条件も記憶の節から独立させる。 [旧キーの算出](agent-preference.py:133) · [保存先を作る試験 helper](tests/test_c3c_launch.py:315) · [起動中の更新試験](tests/test_c3c_launch.py:919)

- **I3｜Task 2 Step 3–4、Task 4 Step 5–6。試験の移動時期と削除対象が曖昧（確認済み）。** `GitIdentityThroughLauncherTests` は CLI 選択の記憶だけを検証し、別 clone の無指定起動が終了コード 2 になることを期待する。Task 2 の新仕様では Claude が起動するが、Task 4 の削除指示は「Codex を起動する試験」に限られている。一方、`RunImagePinTests` と `LaunchIdentityTests` には、残すべき起動固定・身元情報の試験にも `approve_codex()` と Codex の呼び出しが残る。前者は Task 2 で除き、後者は Task 4 で Codex のケースだけを削って Claude の検証を残すと明記する。 [Git worktree の記憶試験](tests/test_c3c_launch.py:1041) · [イメージ固定の試験](tests/test_c3c_launch.py:1561) · [起動の身元情報の試験](tests/test_c3c_launch.py:1752)

- **I4｜Task 4 Step 1–2、Task 5 Step 1–2。Expected が試験の入力と合わない（確認済み。新規試験の結果は静的判定）。** Task 4 は拒否側の全ケースに「終了コード 2、stdout が空」を要求し、同じ表の `--help claude` には終了コード 0 と usage を要求する。また正常な `--bypass` で旧案内が出ないことは、Task 2 後の正例であり、旧案内は現行コードでもエラー分岐にしかない。Task 5 の Compose の「キーなし」と「マウントなし」の一方を先に失敗すると、まとめた試験ではもう一方を判定できない。ケースごとに旧版と新版の Expected を表にし、Compose の二つの否定条件を独立して観測する。 [現行の help と bypass 分岐](c3c:201) · [旧案内の出力条件](c3c:265)

- **I5｜Task 7 Step 4、Task 8 Step 1–2、Task 9 Step 1。最終版の検証項目を具体化する必要がある（確認済み）。** 最終 grep の許容一覧に、Task 8 の対応表が本当に確認すべき除去漏れと、残す検証の名前を区別できる規則がない。例えば Task 1 で触らない README「概要」の Compose 説明と「起動時の可視化」に `CODEX_HOST_PLUGINS` が残る。さらに `--build-only` では引数なしの `test-build.sh` が見る項目を代替できず、Claude の project 設定ゲートの実イメージにおける helper・label の確認も README は通常モードに置いている。Task 7 に残存箇所を列挙し、Task 8 に通常モードを明記する。Task 9 には、旧イメージを使い捨ての同じプロジェクトパスでどう用意するか、どの版を対象に `--check` と `codex exec` をどう合格と判定するかを書く。 [README の残存箇所](README.md:847) · [README の検証要件](README.md:919) · [設計の実機要件](docs/superpowers/specs/2026-12-12-remove-codex-interactive-design.md:242)

- **I6｜Task 1–7 のコミット、Task 8 Step 3–4、Task 9 の完了。承認済みの分割とレビュー手順を計画に反映する必要がある（確認済み）。** 設計は 1 PR・3 コミットだが、計画には 7 回のコミットがある。Task ごとの検証を残して「launcher」「コンテナ側」「文書と試験」の 3 つにまとめられる。Task 8 の PR 作成直前には `verification-before-completion` → `finishing-a-development-branch` があり、TDD とレビュー受け取りの指定もある。PR 後の handover には、独立した Codex と Claude の両レビュー、Codex に渡す CI・PR 本文とコメント・差分・`mergeStateStatus`、結果反映時の `receiving-code-review` を明記する。タグ工程の完了報告の直前にも `verification-before-completion` を指定する。実装に渡す確定版の保存先は個人運用の `docs/superpowers/plans/` とする。 [設計のコミット分割](docs/superpowers/specs/2026-12-12-remove-codex-interactive-design.md:65) · [グローバルのスキル指定](~/.agents/AGENTS.md:41) · [個人運用の計画配置](<個人運用の補足>:12)

#### Minor（直せばよい）

- **M1｜Task 4 Step 1。`--check` の通常の移行 INFO と旧構文拒否の区別を試験に書く（確認済み）。** `--check <dir> codex` の「v22 の案内が無い」は、同じ Task が指定する `[INFO] 入口: … v22 …` まで除外するようにも読める。拒否の共通 `ERROR:` 行が出ないことと、2 件目が診断されることを明記する。
- **M2｜Review Focus の導入。グローバル指示で避ける語が残っている（確認済み）。** 「下の持ち主の Task」を「対応する Task」に直す。 [グローバルの用語規則](~/.agents/AGENTS.md:5)

### 判定

**修正後に渡せる。** Task 1 が plugin 共有、Task 2・4 が残存記録、Task 4・5 が Claude に固定した入口と対話起動の撤去、Task 6・7 が残る検査経路と文書、Task 8・9 が `codex exec` の受け入れと MAJOR の確認を担う構成は設計に沿っている。境界区分と Opus・`executing-plans` の推奨は妥当で、上記の試験依存、0 件診断、検証と受け渡しの手順を修正すれば実装へ進める。

### 見なかったこと

- `git status`、`git worktree list`、計画に記載された `git grep` は、checkout 外の Git メタデータを読めず失敗した。`41bcf68` との同一性と、実装後に grep が返す行は未確認。参照箇所は checkout の `rg` で確認した。
- `./lint.sh` は実行したが、`git ls-files` で対象を列挙できず終了コード 1。Compose と ruff の検証は `not run`。現行のシェル構文検査と `test_container_paths.py` は通過した。
- 計画の新規 unittest、`test-build.sh` の各モード、実 Podman・旧イメージ・認証済み `codex exec` は `not run`。新規試験は実装前で、既存の統合試験も一時ファイルやログを書き込む。読み取りだけで確認できる現行の引数順と lint 関数は個別に実行した。
- superpowers 各スキルの description 本文、`release-tag` の本文、計画者の会話と承認の実行記録は未確認。スキル指定は提示された対応表と、渡された AGENTS.md で照合した。

