レビューの結果、Critical はありません。Important が 6 件、Minor が 12 件あります。判定は「修正後に渡せる」です。コマンドは 1 つも実行しておらず、根拠はすべてファイルを読んだ結果です。

### 指摘

#### Critical

なし（判定の節に、何を確かめたうえでの「なし」かを書きます）。

#### Important

**I1. Task 1 の試験が、まだ記憶の外れていない時点で引数なしの `c3c <dir>` を使っている**
- **該当箇所**: Task 1 Step 1 の表（`test_env_line_stops_launch_and_build`、`test_shell_env_stops_launch`、`test_empty_and_zero_do_not_stop`、`test_other_values_stop`、`test_plugins_override_is_never_passed`）と、Step 2 の Expected「今も通る」。
- **問題**: Task 1 の時点では、通常起動（`-b` を含む）は `c3c:3915-3916` で `select_c3c_agent` を通ります。記憶が無く `/dev/tty` も無ければ、選択の段で終了コード 2 になり、`.c3c/env` の読み込みやガードまで届きません。試験の起動は `start_new_session=True` で端末を持たず、`LaunchCase.setUp`（`tests/test_c3c_launch.py:260-298`）は記憶を置きません。表を字義どおりに書くと次のようになります。
  - 止める側の 3 件は 2 で終わり、「終了コード 1」が Step 3 の後も満たされません。
  - `test_empty_and_zero_do_not_stop` の「0・本起動 1 回」も満たされません。
  - `test_plugins_override_is_never_passed` は、本起動が無いので空振りで通ります。
  - 影響しないのは `--check` と `--clean` の 2 件です。どちらも `c3c:3881-3910` で選択より前に分かれます。
  - 手本の copilot の試験は `run_c3c('claude', …)` の形です。表の `c3c <dir>` が略記のつもりでも、読み手には分かりません。
- **直し方**: Task 1 の起動系の試験は、`run_c3c('claude', …)` / `run_c3c('claude', '-b', …)` と呼び出しの形を明記します（Task 3 が `claude` を落とす。I6 の grep の拡張とセットで）。もう 1 つの手は Task 1 と Task 2 の順を入れ替えることです。どちらでも、`test_plugins_override_is_never_passed` には「本起動がちょうど 1 回」を加えます。
- **根拠**: 起動の順序と記憶なしで 2 になることは確認済みです（`c3c:3880-3917`、`prompt_c3c_agent`）。「Step 4 が通らない」は推測です（実行していない）。

**I2. Task 2 の試験の洗い出しが、記憶を前提にした試験と一覧の外のファイルを落としている**
- **該当箇所**: Task 2 の Files（`tests/test_c3c_launch.py` の 3 クラスと fixture）と Task 4 Step 5。
- **問題**: 「それを使う試験を直す」という受け皿は fixture を使う試験を拾えます。ただし次は拾えません。
  - **`ParserTests.test_legacy_name_uses_the_strict_c3c_parser` の `no memory no tty`**（`tests/test_c3c_launch.py:580-583`）: 2 を期待しています。fixture を使わないので受け皿に掛かりません。
  - **`GitIdentityThroughLauncherTests`**（同 `1048-1067`）: 試験全体が「記憶を worktree と clone で分けるか」を見ています。1063 行は「別 clone は記憶なし → 2」を期待しています。
    - このクラスは Codex を起動しません。それなのに Task 4 Step 5 は「Codex を起動する試験」を持つクラスに挙げており、行き先がずれています。
  - **`tests/test_c3c_config.py:194-198`**: `tty=True, answer='1'` と `self.pref_dir` を使っています。Task 2 で fixture の `pref_dir` を消すと AttributeError になります（`ConfigCase` は `LaunchCase` を継ぐ）。このファイルは Task 2 の Files にありません。
- **直し方**:
  - 上の 3 つを Task 2 の一覧に入れます。
  - `GitIdentityThroughLauncherTests` は消すか、「どのディレクトリでも Claude が起動する」に直すかを書きます。
  - Step 4 に機械の検査を足します。`git grep -nE 'pref_dir|set_pref|saved_agent|answer=|tty=True' -- tests` が、新しい試験の行を除いて 0 件になることです。
- **根拠**: 各行は確認済みです。「`--launcher-only` で落ちる」は推測です。

**I3. Task 4 の Codex の対話起動の試験の一覧が、挙げたクラスの外を落としている**
- **該当箇所**: Task 4 Step 5。
- **問題**: Codex を起動する呼び出しで、一覧に無いものがあります。
  - `tests/test_c3c_launch.py`:
    - `GitconfigSourceTests`（1167-1168 の `codex -b`）
    - `RunImagePinTests`（1562-1577、agent の繰り返し）
    - `LaunchIdentityTests.test_main_run_gets_launch_identity`（1753-1758）
    - `BaseImageRefreshTests`（2375-2377）
  - `tests/test_claude_project_launch.py`: `test_codex_path_exports_empty_claude_gate_variables`（299-305）と `test_codex_check_says_not_used`（404-407）。Step 5 はこのファイルについて `CC_AGENT` の確認とコメントにしか触れていません。
  - `tests/test_c3c_config.py:181`: `('c3c codex', self.run_c3c, ['codex', …])` が 1 を期待しています。Task 4 の後は案内の 2 になります。
  - `test-build.sh`: J（1056-1066）と N8（1185-1195）の `"${SCRIPT_DIR}/c3c" codex`。
  - Global Constraints の「直せない試験が出たら止まって報告」と「検査を弱めない」があるので、一覧に無い試験に当たった実装者は止まりやすくなります。
- **直し方**: 一覧を足すより、Step 6 に機械の検査を置くのを勧めます。`git grep -nE "'codex',|approve_codex|approve\(|launch_codex|c3c\"? codex" -- tests test-build.sh` が、`RemovedSyntaxTests` などの旧い書き方の試験を除いて 0 件になることです。そのうえで、置き換えるべきものは次の I4 で個別に書きます。
- **根拠**: 各行は確認済みです（行番号は `41bcf68` のもの）。落ちることは推測です。

**I4. `codex_dir_is_state` は消さず、Claude の起動に替えて残すべきです**
- **該当箇所**: Task 4 Step 5 の「Codex を起動する試験…を消す」。
- **対象の試験**: `tests/test_c3c_launch.py:1891-1897`。`test_identity_withheld_when_reachable_from_rw_mount` の中の部分試験で、`approve_codex()` を呼び `'codex'` を返します。
- **問題**: v22 でも、Claude のセッションに `CODEX_DIR` が rw でマウントされます。
  - `c3c:2667` の `RW_MOUNT_SOURCE_KEYS` に `CODEX_DIR` が入っています。
  - `guard_codex_dir` は通常起動（3949）でも `--check`（3525）でも、条件なしに呼ばれます。
  - 計画の Global Constraints も `CODEX_DIR` のマウントを残すとしています。
  - つまり「`CODEX_DIR` から起動の識別の置き場に届くなら識別を渡さない」は、v22 でも生きた不変条件です。この試験は Codex で起動しているので、一覧どおりに消すと、試験が黙って 1 つ減ります。
- **直し方**: Step 5 に明記します。「`codex_dir_is_state` は `approve_codex()` を外して `'claude'` を返す形に替え、`('CODEX_DIR', …)` の部分試験を残す」。
- **根拠**: 確認済みです（`c3c:2667`、`3525`、`3949`、試験 1891-1932）。

**I5. Task 5 の試験の一覧が、`EntrypointCase` の固定パスの確認と Codex を起動する部分試験を落としている**
- **該当箇所**: Task 5 Step 1 の後の段落（`PreflightTests`・`RunTests`・`BundledBwrapPathTests` と `approve_from_preflight()` を消す）。
- **問題**:
  - **`EntrypointCase.setUp`**（`tests/test_codex_entrypoint.py:110-113`）: 次の固定パスが `entrypoint.sh` にあることを、全試験の前に assert しています。
    - `FIXED_HOME`、`FIXED_CLI`、`FIXED_APPROVED`、`FIXED_BWRAP_DIR`、`'cd -- /workspace'` など。
    - `cd -- /workspace` は Codex の経路にしかありません（`entrypoint.sh:344`、Claude は 321 で `exec` 済み）。
    - Step 3 の後、このファイルの全試験が setUp で落ちます。
  - **`ProjectDirEnvTests`**（213 以降）: Codex の部分試験が `codex_calls` の `exec` を取ります（225）。
  - **`AgentValidationTests.test_codex_requires_valid_mode_and_read_only_enum`**（290）: 位置引数の `mode`・`read_only` を使います。Interfaces で消す引数です。
  - **`self.codex_calls == []` の assert**（176、250、288、612、687 など）: Codex CLI のダミーを消すと前提が変わります。
- **直し方**: Step 1 の後の段落に、上の 4 点の扱いを足します。
  - setUp の一覧から Codex の固定値を外します。これは確認を弱めるのでなく、確認対象が無くなるためで、その旨も書きます。
  - `ProjectDirEnvTests` は Claude の部分試験だけを残します。
  - `test_codex_requires…` は消します。
  - `codex_calls` の名前と意味（今は呼び出しの記録全般）は、残すか改名するかを決めます。
- **根拠**: 確認済みです（`tests/test_codex_entrypoint.py:110-113`、`135`、`152`、`213-225`、`290`、`entrypoint.sh:312-347`）。

**I6. `tests/test_project_images.py` が Task 3 と Task 4 の対象から抜け、Task 3 の grep も取りこぼす**
- **該当箇所**: Task 3 の Files と Step 2 の grep。
- **問題**:
  - `tests/test_project_images.py:602` に `self.run_launcher('claude', *extra, self.live)` があります。このファイルは Task 3 にも Task 4 にも入っていません。
  - Step 2 の grep `'claude', (str|cwd|'--)` は、`'claude', *extra` と `'claude', '-b'` に当たりません。`'claude', ('-b'|\*)` で数えると 3 ファイル 17 か所あります（test_c3c_launch.py 12、test_c3c_config.py 4、test_project_images.py 1。Grep の count は行の数）。
  - 書き換え漏れがあっても、Task 3 の Expected は「残るのは解析の試験だけ」と出ます。Task 4 で `claude` が案内の 2 になったところで、初めて落ちます。
- **直し方**:
  - Files に `tests/test_project_images.py` を足します。
  - grep を `"\('claude',|\['claude',|'--agent', 'claude'"` くらいに広げ、残った行を報告させます。
- **根拠**: 確認済みです（行と数は Grep による）。落ちる時点は推測です。

#### Minor

- **M1. 記憶の説明の残り**: 次は Task 2 の「文書」にも Task 7 の grep `選択の記憶` にも掛かりません。
  - README 356 行の「CLI の記憶は空から始まる」。
  - `c3c:368`・`372`・`376` の `CC_STATE_NOTICE`。今も実行時に出る文面で、「CLI の記憶」に触れています。
  - README 131 行（「旧コマンドからの移行」の本文。表の列ではない）は、Task 7 Step 1 が「表の移行後の列」としか書いていないので、範囲があいまいです。
  - 直し方: Task 7 の grep に `CLI の記憶` を足し、131 行の本文も範囲に入れます。（確認済み）
- **M2. `[ERROR]` と `ERROR:`**: 設計の `CODEX_HOST_PLUGINS` の節は「`--check` は `[ERROR]` で出し」です。`c3c`・README・invariants には `[ERROR]` の形が無く、既存は `ERROR:` です。計画はどちらとも書いていません。どちらにするかを計画に書きます。（確認済み）
- **M3. `CODEX_HOST_PLUGINS` の行が `.c3c/env` に複数あるとき**（例: `=0` の後に `=1`）: Task 1 Step 3 は扱いを決めていません。最初の行だけを見る実装でも、表の試験はすべて通ります。「どれか 1 行でも止める値なら止める」と書き、この入力を試験に足します。（v21 で後の行が勝つかは確かめていないので、推測）
- **M4. Task 2 Step 2 の Expected**: 次の 2 件は今も FAIL するはずなのに、Expected の挙げ方から読み取れません。
  - `test_stale_codex_preference_is_ignored_silently`: 今は記憶どおり Codex に進みます。
  - `test_launch_without_python3_and_without_gate_targets`: 端末なしで 2 になります。

  「5 件とも FAIL」と書くのが正確です。（推測。実行していない）
- **M5. Task 5 Step 2 の Expected「`ComposeContractTests` の 2 件が FAIL」**: `resolved()` を使う試験は、podman が無いと skip になります。「podman が無い環境では skip。そのときは `not run`」と書き、件数は「`resolved()` を使う試験」と書くのが確かです。（skip になることは確認済み。件数は推測）
- **M6. Task 3 の「`c3c" claude` の 16 か所」**: `c3c" claude ` に当たる行は 14 です。`c3c" codex` が 1061 と 1190 の 2 行で、合わせると 16 になります。Codex の 2 行は Task 3 では触れないので、「14 か所」と書きます。（確認済み）
- **M7. `test_bypass_no_longer_depends_on_a_cli_choice` の「文面」**: 起動時の出力か、usage か、`c3c` のソースか、どれを指すか分かりません。（確認済み）
- **M8. Task 4 Step 6 の grep**: `\$AGENT\b`・`"\$AGENT"` を足します。`check_claude_managed_settings`（`c3c:1251`）の `[[ "$AGENT" == claude ]]` が消し残ると、`set -u` で起動が止まります。試験でも見つかりますが、grep の方が原因を直接示します。（推測）
- **M9. `SecretIsolationTests` の新しい試験**: `HOME` が変わらないことを見ます。しかし Claude のダミーの記録（`MCP_TOKEN`、`CODEX_HOME`、`CLAUDE_CONFIG_DIR`、`CLAUDE_CODE_PROJECT_DIR_NAME`、`PATH`）には `HOME` がありません。記録の項目に足すことを書きます。（確認済み）
- **M10. Global Constraints と Task 7 の食い違い**: Global Constraints は「挙動を変えた Task は同じ commit で文書を直す」です。しかし「Codex CLI を対話で使う」節の削除と C-3 の欠番は Task 7 に回されています（設計の commit の分け方どおり）。例外として明記します。（確認済み）
- **M11. `test-build.sh` の `cp` の一覧**: 2179 行と 2917 行が `agent-preference.py`・`compose.codex-plugins.yml`・`compose.codex-preflight.yml`・`codex-mcp-audit.py` を名指ししています。各 Task の Files に書いていません（各 Task の grep では見つかる）。（確認済み）
- **M12. Task 8 の記録**: Task 8 Step 3 に、台帳（モデル別の実績）と `review-data` への記録が書かれていません。グローバル指示は、レビューの区切りで進行役が残すとしています。（確認済み）
- **M13. 推奨実装の根拠**: 判定順の 2 にも当たりそうです。Task 5 で、秘密を export する前に固定値を置く順序（SecretIsolation）に触れるためです。結論の Opus は変わりません。（推測）

### 判定

**修正後に渡せる**。目的・順序・区分は妥当です。ただ、試験の付け替えの洗い出しに抜けがあり（I1〜I6）、計画どおりに進めると Step の Expected と合わない試験に当たって実装者が止まります。そのため、呼び出しの形と、機械で確かめる検査を足してから渡すのがよいと考えます。

Critical を「なし」とした根拠は次のとおりです。
- 黙って保護が消える型を探しました。`CODEX_DIR` の検査（`guard_codex_dir`、`RW_MOUNT_SOURCE_KEYS`）は Codex の分岐の外にあり、計画も残す側に挙げています（`c3c:2667`、`3525`、`3949`）。
- `CC_AGENT: claude` を固定しても、v21 のイメージの `entrypoint.sh` は `CC_CODEX_*` を Codex のときしか検証しないので、古いイメージでも起動は壊れません（`entrypoint.sh:7-15`、`62`、`255`）。

ほかに確かめて、指摘にしなかったこと:
- **REQUIRED SUB-SKILL の印**: TDD は Global Constraints にあります。verification-before-completion は Task 8 Step 1 と 4、receiving-code-review は Step 3 にあります。finishing-a-development-branch は verification の後にあります。`For agentic workers` の行もあります。worktree を作る Step は無いので using-git-worktrees は不要です。止まって報告する Step に systematic-debugging が無いのは正しい形です。
- **区分**: 境界で妥当です。
- **反例として追った入力**（読んで追っただけで、実行はしていない）:
  - `.c3c/env` の重複行（M3）。
  - CRLF の `=0\r`: Step 3 の「ちょうど」の規則では止まる側になり、fail-closed です。
  - シェル環境が `1` で `.c3c/env` が `0`: 止まります。
  - `c3c "" codex`: 2 つ目の位置引数として扱われ、「1 つだけ」で 2 になります。
  - `--agent -b`: 未知の値として両方の案内を出します。
  - `<dir> --read-only`、`--clean claude`、`--check -- claude`、シェルの `CC_AGENT=codex`。
  - 空の `mcp-approvals/codex`: `-e` で `[INFO]` が出ます。

  計画の規則で扱いが決まっていなかったのは、重複行だけでした。

### 見なかったこと

- **コマンドの実行**: 一切していません（`./lint.sh`、unittest、`test-build.sh` の各モード、`git grep`、podman）。Expected と合わないとした点は、すべて読んで導いたものです。
- **全文を読んでいないもの**:
  - `docs/development-invariants.md`、`SECURITY-CLAIMS.md`。見出しと grep の結果だけ読みました。
  - README。読んだのは「旧コマンドからの移行」「セカンドオピニオン」「Codex CLI を対話で使う」「c3c 入口」「変更後の確認」と、grep で当たった行です。
  - `examples/c3c/env.example`、`tests/test_container_paths.py`、`tests/test-lint-compose-checks.sh`、`tests/test_network_timeouts.py`、`tests/test_legacy_state.py`。
  - `agent-preference.py`、`codex-mcp-audit.py`、`project-images.py`、`Dockerfile.claude`。`Dockerfile.claude` は grep で当たった区間だけ読みました。
  - `.github` の workflow。
- **確かめていない挙動**: v21 の `.c3c/env` の読み込みが、重複行や `export` 付きの行をどう扱うか。
- **読んでいないプロセスの文書**: superpowers の各 `SKILL.md`、`claude-review`・`codex-review`・`plan-review` の skill、handover。
