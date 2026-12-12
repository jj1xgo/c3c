# Codex の対話起動を外す（v22） Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** c3c の入口を `c3c [オプション] [<ディレクトリ>]` だけにし、コンテナの中で Codex を対話で起動する仕組みと、ホストの Codex plugin の共有を、実装・試験・文書から外す。

**Architecture:** 外側から内側へ外す。先に launcher から届かなくし（旧い書き方は案内して終了コード 2、`compose.yml` の `CC_AGENT` は固定値）、その後にコンテナ側の届かなくなった経路を消す。Task は「一緒に変えないと `./lint.sh` と `./test-build.sh --launcher-only` が通らないもの」で区切り、各 Task の終わりで両方が通る。Claude の経路のゲートの順序と中身、Codex のレビュー経路（`codex exec`）は変えない。

**Tech Stack:** bash（`c3c`、`entrypoint.sh`、`lint.sh`、`test-build.sh`）、Python 3 の unittest（`tests/`。偽の podman で launcher を隔離して走らせる）、Podman Compose、Dockerfile。

**Spec:** `docs/superpowers/specs/2026-12-12-remove-codex-interactive-design.md`（commit `41bcf68`。以下「設計」）。実装者は設計を先に全文読む。この計画は設計が決めたことを繰り返さず、設計が実装者に任せた点のうち Task の境目に効くものを決める。

**計画の承認:** 2026-12-12 に jj1xgo が計画を承認。

## Context

保守者は 2026-12-12 に、Codex をレビュアーとしてだけ使い、対話はホストで足りると決めた。コンテナの中で Codex を対話で起動する人がいなくなるので、使わない境界の仕組み（起動時 MCP 審査、承認記録、CLI の選択の記憶、plugin の共有）を、確かめる対象に残さない。利用者から見える入口が減るので MAJOR（v22.0.0 の見込み）。

行番号は作業ブランチ `worktree-remove-codex-interactive` の `41bcf68` のもの。Task を進めると動くので、関数名とクラス名で探す。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画なので、Task 1 の前に 1 回読み込む）
- 作業は作業ツリー（ブランチ `worktree-remove-codex-interactive`）で行う。main の checkout ではブランチを切り替えず、commit もしない（ほかのプロジェクトの起動に使われている）。
- 変更する前に `docs/development-invariants.md` の該当節を読む（root `AGENTS.md`）。fail-closed、`.c3c/env` を読む前に確定する値の順序、マウントの `:ro`、アセットのハッシュ照合を崩さない。
- ファイルを編集したら、そのターンの中で `./lint.sh` を走らせる（終了コード 0、警告ゼロ。README「変更後の確認」節が想定内とする版の WARNING は、版を報告に書く）。
- 各 Task の終わりに `./lint.sh` と `./test-build.sh --launcher-only` が通ること。通らない状態で commit しない。
- commit は Task ごとに作り、7 つのまま PR にする（3 つにまとめ直さない）。2026-12-12 に jj1xgo が決めた。設計の「commit は launcher・コンテナ側・文書と試験に分ける」は、まとまりの順（launcher は Task 1〜4、コンテナ側は Task 5〜6、文書は Task 7）として守り、試験と README は挙動を変えた commit に入れる。計画を commit するときに、設計書の「PR の分け方」の項にこの決定を注記する（進行役が行う）。
- 挙動を変えた Task は、その挙動を説明する README と `docs/development-invariants.md` の箇所を同じ commit で直す（各 Task の「文書」）。Task 7 に回すのは、移行の表の仕上げ、`SECURITY-CLAIMS.md` の C-2・C-4・C-5 の言い回し、横断の grep だけ。
- ファイルを消す・改名する Task は、`git grep -n '<ファイル名>' -- ':!docs/superpowers'` で名指しをすべて直す。`test-build.sh` の隔離用コピーの一覧 2 か所（`run_config_ro_launcher_tests()` と `run_home_mount_launcher_tests()` の `cp`）、`stage_common_context()`、`tests/` のアセットの一覧（`tests/test_c3c_config.py`、`tests/test_network_timeouts.py`、`tests/test_container_paths.py`）を含む。
- 残すものの動作を変えない: Codex CLI の導入と `codex-version.txt`、同梱 bubblewrap の固定リンク、`codex-launcher.sh`、`/etc/codex/requirements.toml`、`CODEX_DIR` のマウントと `guard_codex_dir()`、`RW_MOUNT_SOURCE_KEYS` の `CODEX_DIR`、`guard_build_input_defaults()` の Codex の版の表示と WARNING、それぞれの試験（`tests/test_codex_bwrap.py`、`run_codex_dir_launcher_tests()` など）。直してよいのは、消えた経路（`entrypoint.sh` の Codex の経路）を指すコメントだけ（Task 5）。
- Claude の経路の検査の順序を変えない（`.mcp.json` のゲート → placeholder → ビルド → `pin_run_image` → project 設定ゲート → `prepare_launch_identity` → 本起動）。`io.c3c.image-layout` の値を上げない。
- 過去の計画・設計・検証記録（`docs/superpowers/`、`docs/codex-proc-investigation.md`）は書き換えない。
- 文書・commit・PR にホストのパスと非公開のリポジトリ名を書かない。日本語で書く。commit と push は承認者に確かめてから行う。
- 実機の決まり（設計「検証」）: `-b` は使い捨てのパスのプロジェクトで行う。全消しの `c3c --clean` は実機の state に走らせない。

### 試験の扱いの規則

- 外す機能そのもの（サブコマンドと `--agent` の解析、記憶、Codex の審査と承認、plugin の共有）を確かめる試験は消す。
- 残る仕組み（イメージの ID の固定、起動の身元情報、rw マウントから身元情報の置き場に届くかの検査、実行中の launcher の書き換え、`~/.gitconfig` の bind 元、ベースイメージの取り直し、ビルド入力の opt-out、イメージの配置の版の検査）を、Codex の起動や記憶を使って確かめている試験は、Claude の起動に替えて残す。Codex の経路にしか無かった場面（例: イメージの固定より前に名前で起動する Codex の検査用コンテナ）の部分だけを落とす。
- 消した試験は、名前と理由を 1 行ずつ報告に書く。各 Task の一覧は分かっている分で、網羅ではない。漏れは各 Task の grep の検査で拾う。
- 試験は振る舞いを確かめる。期待値を今の出力から写さず、設計とコードから導く。試験を通すために検査を弱めない。確かめる対象そのものが無くなった確認（消した固定パスの存在の確認など）を外すのは、弱めることに当たらない。規則で決まらない試験が出たら、その Task で止まって報告する。

### この計画で決めたこと（設計が実装者に任せた点）

| 点 | 決定 |
| --- | --- |
| launcher の `CC_AGENT` | launcher は `CC_AGENT` を決めず、export もしない。値は `compose.yml` の固定値 `claude` だけ |
| 旧い書き方と `--help` | 引数を左から 1 回だけ読み、先に現れた方に従う（`c3c claude --help` は案内して 2、`c3c --help claude` は usage を出して 0）。先読みは足さない |
| `--agent` の値 | `--agent=<値>` は `<値>`、`--agent` は次の引数を覗くだけで、案内の種類を選ぶ。値が `claude` なら Claude の案内、`codex` なら Codex の案内、ほか（無い・空・未知）は両方 |
| 試験のファイル名 | `tests/test_codex_launch.py` → `tests/test_launch_preflight.py`（Task 4）、`tests/test_codex_entrypoint.py` → `tests/test_entrypoint.py`（Task 5）。どちらも `git mv` |
| `CODEX_HOST_PLUGINS` の検査の出し方 | 既存の `guard_fail` の形（`ERROR:` で始まる行）で出す。設計の「`[ERROR]` で出し」は、`--check` でエラーとして数えるという意味に読む（`c3c` に `[ERROR]` の形の出力は無い） |
| `--check` でのシェル環境の値 | プロジェクトごとでなく、`run_check_mode()` が 1 回だけ見る（対象が 0 件でも検出し、複数件でも 1 回だけ出す）。`.c3c/env` の行はプロジェクトごと |
| README の移行の節 | 「旧コマンドからの移行」の直後に `### v21 からの移行（v22）`。Task 1 で作り、各 Task が行を足す |

### 試験が固定する文面（部分文字列。残りの言い回しは実装者）

| 場面 | 含める文字列 |
| --- | --- |
| 旧い書き方（共通、stderr、1 行目） | `ERROR: c3c v22 で CLI の選択（claude / codex のサブコマンド、--agent、--read-only）を外しました。` |
| Claude の案内 | `c3c <ディレクトリ> で Claude Code を起動します` |
| Codex の案内 | `Codex の対話はホストで起動してください` と `README「Codex CLI をセカンドオピニオンとして使う」` |
| 最初の位置引数で止めたとき | `./codex か -- codex`（`claude` のときは `./claude か -- claude`） |
| 残った `CODEX_HOST_PLUGINS` | `ERROR: c3c v22 で CODEX_HOST_PLUGINS（ホストの Codex plugin の共有）を外しました` と `ホストの plugin は読めなくなります` |
| `--check` の残った記録 | `[INFO] v22 で使わなくなった記録が残っています` と、その置き場のパス |
| `--check` の入口の案内 | `[INFO] 入口: v21 までの c3c claude / c3c codex / --agent / --read-only は v22 で外しました` |

## Review Focus

設計が含むが、書かないと試験が通らないまま残りやすい入力。各行の試験は、対応する Task に入れてある。

1. `c3c --check <dir> codex` と `c3c <dir> codex`: 2 つ目の位置引数の `codex` はディレクトリ。前者は 2 件目として診断し、後者は「ディレクトリは 1 つだけ」で 2。どちらも旧い書き方の `ERROR:` の行を出さない（Task 4）。
2. 旧名の symlink 経由の `claude <dir>`: `c3c` と同じ案内で 2。起動しない（Task 4）。
3. 末尾の `--agent`、`--agent=`、`--agent gemini <dir>`: 止まる。次の引数をディレクトリとして読んで起動しない（Task 4）。
4. 前回 Codex を選んだ記憶が残るリポジトリの `c3c <dir>`: 何も言わずに Claude を起動し、記憶の置き場を変えない（設計が受け入れた費用。Task 1）。
5. `CODEX_HOST_PLUGINS` がシェル環境だけにある場合（起動台帳が空の `c3c --check` を含む）、`.c3c/env` の値が `"0"`・`true` の場合、`.c3c/env` に `=0` と `=1` の 2 行がある場合: 止まる。`--clean <dir>` は止まらない（Task 2）。

---

### Task 1: CLI の選択の記憶と初回選択を外す

**Files:**
- Delete: `agent-preference.py`、`tests/test_agent_preference.py`
- Modify: `c3c`（`AGENT_RESELECT_HINT`、`AGENT_PREFERENCE_HELPER`、`freeze_agent_preference_key()`、`select_c3c_agent()`、`prompt_c3c_agent()`、`write_agent_preference()` と呼び出し、`usage()` の記憶の説明、`clean_all()`、`run_check_mode()`、`resolve_state_dir()` の `CC_STATE_NOTICE` の 3 つの文の「CLI の記憶」）、`test-build.sh`（記憶の helper の check の行、隔離用コピーの一覧）、root `AGENTS.md`（一覧の `agent-preference.py`）
- Test: `tests/test_c3c_launch.py`、`tests/test_c3c_config.py`
- 文書: README「c3c 入口（CLI の選択と記憶）」の記憶と初回選択の説明、「前提」の記憶のための Python 3、「旧名 claude-container からの移行（v16）」の「CLI の記憶」、「変更後の確認」の該当行、新しい節 `### v21 からの移行（v22）`（「CLI の選択の記憶」の行）。`docs/development-invariants.md` の記憶の項（実行中の launcher の書き換えに耐える項は、記憶の節から独立させて残す）

**Interfaces:**
- Produces: CLI を指定しない `c3c <dir>` は、端末と記憶によらず Claude を起動する（`c3c codex <dir>` は Task 4 までまだ動く）。`check_leftover_state()`（引数なし。`run_check_mode()` が入口の案内の直後に 1 回呼ぶ。置き場が `-e` か `-L` なら `[INFO]` を 1 行出す。中には入らない。戻り値は常に 0。Task 4 が 2 つ目の置き場を足す）。README の節 `v21 からの移行（v22）`

- [ ] **Step 1: 失敗する試験を書く**（この時点では helper があるので、`set_pref()` を使ってよい）

| 試験 | 入力 | 確かめること |
| --- | --- | --- |
| `test_bare_launch_starts_claude_without_tty_or_prompt` | 端末なしの `c3c <dir>` | `assert_single_run(result, 'claude')`（今の helper）、stderr に `[1/2]` が無い、`<state>/agent-preferences` ができない |
| `test_launch_without_python3_and_without_gate_targets` | `NoPythonMixin`（残す）。`.claude` も `.mcp.json` も無いプロジェクト | 終了コード 0、stderr に `python3` が無い |
| `test_stale_codex_preference_is_ignored_silently`（Review Focus 4） | v21 が実際に読む名前のファイルを置く。名前は、試験の中で `hashlib.sha256(b'path\0' + <プロジェクトの実体パスのバイト列>).hexdigest() + '.json'` と算出する（v21.2.0 の `agent-preference.py` の、git の管理下に無いディレクトリの側の算出を写したもの。fixture のプロジェクトは git の管理下に無い）。中身は `{"schema":1,"agent":"codex"}`。この Step の時点では、算出した名前が `pref_key()` の値と同じことも確かめる | Claude が起動する。置いたファイルの中身と `st_mtime_ns` が前後で同じ。置き場にほかのファイルができない。stderr に `前回の選択` が無い |
| `test_check_reports_leftover_preferences_once` | 置き場あり / なし。`c3c --check`（引数なし）と `c3c --check <dir> <dir2>` | ありなら `[INFO] v22 で使わなくなった記録が残っています` と置き場のパスがちょうど 1 回。なしなら出ない。終了コードは置き場の有無で変わらない |
| `test_clean_all_removes_preferences_and_project_clean_keeps_them`（今の `test_clean_keeps_preferences_while_removing_approvals_and_ledger` を置き換える） | `c3c --clean <dir>` の後と `c3c --clean` の後 | 前者の後は置き場が残る。後者の後は置き場が無い |

- [ ] **Step 2: 走らせて、失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -v`
Expected: 新しい 5 件とも FAIL（端末なしの起動は記憶が無いと 2、記憶が Codex なら Codex へ進む、`[INFO]` が無い、全消しが置き場を残す）

- [ ] **Step 3: 記憶と初回選択を消し、`check_leftover_state()` と `clean_all()` の削除を入れる**

`[INFO]` の文面には、v22 で使わなくなったこと、消してよいこと、置き場のパス、全消しの `c3c --clean` でも消えることを書く（設計「残った記録の扱い」）。

- [ ] **Step 4: 記憶を前提にした試験を直す**

- 消す: `SelectionTests`、`SelectionDegradedTests`、`GitIdentityThroughLauncherTests`（どれも記憶と初回選択そのものの試験）、`MemoryUpdateTests` の記憶の更新・保持の試験。fixture の `pref_dir`・`pref_key()`・`pref_file()`・`set_pref()`・`saved_agent()`。
- Claude の起動に替えて残す: `MemoryUpdateTests` の `test_rewriting_launcher_during_main_run_…` と `test_rewriting_launcher_during_build_…`（実行中の launcher を同じ inode で書き換えても、本起動の終了コードと起動が保たれること。記憶の確認だけを外し、クラス名を `LauncherRewriteTests` にする）。
- 直す: `ParserTests.test_legacy_name_uses_the_strict_c3c_parser` の `no memory no tty` の行（もう 2 にならないので外す）、`tests/test_c3c_config.py` の「無指定起動は初回選択の後に止まる」の部分（`tty=True, answer='1'` と `pref_dir` を使う。端末なしの `c3c <dir>` が同じ終了コード 1 で止まる形にする）、ほかに `set_pref()` で Claude の記憶を置いてから無指定で起動している試験（記憶を置く行を落とす）。
- `test_stale_codex_preference_is_ignored_silently` は、helper が無くなるので、`pref_key()` との一致の確認だけを外す（名前の算出は試験の中に残るので、v21 が読んでいた名前のファイルを無視することを確かめ続ける）。launcher が置き場を読まないことは、下の grep（`c3c` で置き場の名前が出るのは `check_leftover_state()` と `clean_all()` だけ）でも確かめる。

- [ ] **Step 5: 通ることを確かめる**

Run: `./lint.sh && ./test-build.sh --launcher-only`
Expected: すべて PASS。`git grep -nE 'agent-preference|agent_preference|AGENT_RESELECT|select_c3c_agent|CLI の記憶' -- ':!docs/superpowers'` は、`check_leftover_state()` と `clean_all()` の置き場の名前、その試験、README の移行の節だけ。`git grep -nE 'pref_dir|pref_file|pref_key|set_pref|saved_agent|\[1/2\]' -- tests` は、新しい試験の `[1/2]` の確認だけ（残った行を報告に書く）

- [ ] **Step 6: Commit**（`refactor!: CLI の選択の記憶と初回選択を外す`）

### Task 2: `CODEX_HOST_PLUGINS` を外し、残った設定を止める

**Files:**
- Delete: `compose.codex-plugins.yml`
- Modify:
  - `c3c`: `guard_codex_host_plugins()`、`prepare_codex_host_plugins()` と呼び出し 3 か所、`ENV_FILE_ALLOWED_KEYS`、`guard_env_boundary_keys()` の一覧、`ASSET_HASH_TARGETS` などの `compose.codex-plugins.yml`、`run_check_mode()`
  - `lint.sh`: 単独の `:ro` の検査、`compose_merged_overrides_ok()` の必須の一覧の `/home/node/.codex/plugins/cache` と「9 ファイル同時」の数、9 ファイルを重ねる呼び出し、`${VAR:?}` の検査の一覧
  - `tests/test-lint-compose-checks.sh`: `compose_merged_overrides_ok` の fixture（短縮表記と long syntax の両方）から plugin のマウントを外す。残るマウントと IPv6 が欠けたら失敗する否定の場合は残す。override の並びを見る行も直す
  - `test-build.sh`: `run_codex_host_plugins_launcher_tests()` と呼び出し、`run_config_ro_tests()` の「Codex plugin キャッシュは読めて書けず…」の 2 つの check と `CODEX_PLUGINS_PROBE`、隔離用コピーの一覧
  - `tests/test_codex_launch.py`（`HostPluginsTests` と偽 podman の `C3C_CODEX_PLUGINS_SOURCE`）、`tests/test_container_paths.py`、`examples/c3c/env.example`
- Test: `tests/test_c3c_config.py`（新しいクラス `RemovedHostPluginsTests`。同じファイルの `copilot-version.txt` の残存検査の試験が手本）
- 文書: README「環境変数」の表の行（`test-build.sh` の E7 が `ENV_FILE_ALLOWED_KEYS` との一致を見る）、「Codex CLI を対話で使う」節の中の「ホストの Codex plugin を使う」、「アーキテクチャ」の `compose.yml` の説明と「セキュリティモデル」の起動時の可視化の一覧にある `CODEX_HOST_PLUGINS`、「変更後の確認」の該当行、移行の節の `CODEX_HOST_PLUGINS` の行。`docs/development-invariants.md` と `SECURITY-CLAIMS.md` C-4 の `CODEX_HOST_PLUGINS` の記述

**Interfaces:**
- Consumes: Task 1 の「CLI を指定しない `c3c <dir>` は Claude」、README の節 `v21 からの移行（v22）`
- Produces: `guard_removed_codex_host_plugins()`（引数なし。通常起動ではシェル環境の値と `$ENV_FILE` の行の両方を見て、止める条件に当たれば `guard_fail`。`CHECK_MODE` が 1 のときは `$ENV_FILE` の行だけを見て、当たれば `guard_fail` して 1 を返す。`guard_legacy_env_keys` の直後に呼ぶ）。`run_check_mode()` は、プロジェクトの診断の前にシェル環境の値を 1 回見て、当たれば同じ `ERROR:` の文を出し、対象の数によらず 1 で終わる

止める条件: 値が空でも `0` でもない。`.c3c/env` は、`CODEX_HOST_PLUGINS=` で始まる行のうち 1 行でも、`CODEX_HOST_PLUGINS=` と `CODEX_HOST_PLUGINS=0` のどちらでもない行があれば止める。

- [ ] **Step 1: 失敗する試験を書く**（`RemovedHostPluginsTests`。`LaunchCase` は `tests/test_c3c_launch.py` のもの）

| 試験 | 入力 | 確かめること |
| --- | --- | --- |
| `test_env_line_stops_launch_and_build` | `.c3c/env` に `CODEX_HOST_PLUGINS=1`。`c3c <dir>` と `c3c -b <dir>` | 終了コード 1、`assert_no_containers()`、stderr に上の表の 2 つの文字列 |
| `test_shell_env_stops_launch` | シェル環境に `CODEX_HOST_PLUGINS=1`（`.c3c/env` には無い） | 同上 |
| `test_check_reports_error_and_continues` | `.c3c/env` に `=1`。`c3c --check <dir>` | 終了コード 1、出力に同じ ERROR、その後ろに後続の診断（`IPv6 設定` の行）が出る |
| `test_check_reports_shell_env_once_even_without_targets`（Review Focus 5） | シェル環境に `=1`。起動台帳が空の `c3c --check` と、`c3c --check <dir> <dir2>` | どちらも終了コード 1、ERROR の行がちょうど 1 回。前者は `検査対象: 0 プロジェクト` も出る |
| `test_empty_and_zero_do_not_stop` | `.c3c/env` の `CODEX_HOST_PLUGINS=` と `=0`、シェル環境の空文字と `0` | 終了コード 0、本起動 1 回。`.c3c/env` に行があるときは、許可リストに無いキーの今の WARNING（`c3c が解釈しないため無視します`）にキー名が出る |
| `test_other_values_and_duplicate_lines_stop`（Review Focus 5） | `.c3c/env` の `=true`、`="0"`、`=0` の後に `=1` の 2 行、`=1` の後に `=0` の 2 行 | どれも終了コード 1 |
| `test_clean_is_not_blocked` | `.c3c/env` に `=1`。`c3c --clean <dir>` | 終了コード 0 |
| `test_plugins_override_is_never_passed` | 設定なしの `c3c <dir>` | 本起動がちょうど 1 回で、その引数に `compose.codex-plugins.yml` が無い |

- [ ] **Step 2: 走らせて、失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_config.py -k RemovedHostPlugins -v`
Expected: 止める側の 5 件が FAIL（今は override を足して起動するか、別の文面で止まる。`--check` はシェル環境の値を数えない）。`test_empty_and_zero_do_not_stop` は WARNING の確認で FAIL（今は許可リストにあるキー）。`test_clean_is_not_blocked` と `test_plugins_override_is_never_passed` は今も通る（残す挙動の確認）

- [ ] **Step 3: 検査を入れ、共有の仕組みを消す**（Files の一覧のとおり）

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_config.py -v && bash tests/test-lint-compose-checks.sh && ./lint.sh && ./test-build.sh --launcher-only`
Expected: すべて PASS、lint は終了コード 0・警告ゼロ。`./test-build.sh --config-ro-only` は、実行できる環境なら走らせて PASS を確かめ、できなければ理由とともに `not run` と書いて Task 8 に回す。`git grep -nE 'CODEX_HOST_PLUGINS|codex-plugins|C3C_CODEX_PLUGINS|plugins/cache' -- ':!docs/superpowers'` は、`guard_removed_codex_host_plugins()` と `run_check_mode()` の検査、その試験、README の移行の節だけ

- [ ] **Step 5: Commit**（`refactor!: CODEX_HOST_PLUGINS（ホストの Codex plugin の共有）を外す`）

### Task 3: 試験と検査の呼び出しを `c3c [オプション] <dir>` に書き換える

**Files:**
- Modify: `test-build.sh`（`c3c" claude` の 14 か所）、`tests/test_c3c_launch.py`、`tests/test_c3c_config.py`、`tests/test_claude_project_launch.py`、`tests/test_codex_launch.py`、`tests/test_project_images.py`

**Interfaces:**
- Consumes: Task 1 の「CLI を指定しない `c3c <dir>` は Claude」

- [ ] **Step 1: 機械的に書き換える**

Claude を起動するためだけに `claude` のサブコマンドか `--agent claude` を付けている launcher の呼び出しから、その語を落とす（`run_c3c('claude', …)`、`run_entry(link, 'claude', …)`、`run_legacy('claude', …)`、`run_launcher('claude', …)`、`run_launcher('--agent', 'claude', …)`、`run_and_capture('claude', …)`、`['claude', …]` や `('claude', '-b')` の形の引数の表、`"${SCRIPT_DIR}/c3c" claude …`）。次は触れない。挙動は変えない。
- サブコマンドと `--agent` の解析そのものを確かめる試験（`ParserTests`、`tests/test_codex_launch.py` の `ParserTests`・`ExplicitClaudeTests` など）と、Codex を起動する呼び出し、Codex を含む繰り返し（`for agent in ('claude', 'codex')` など）。Task 4 で扱う。
- コンテナ側の試験の `run_entrypoint('claude', …)`（`tests/test_codex_entrypoint.py`、`tests/test_claude_project_entrypoint.py`）。launcher の呼び出しでなく、`CC_AGENT` の値を渡している。

- [ ] **Step 2: 通ることを確かめる**

Run: `./lint.sh && ./test-build.sh --launcher-only`
Expected: PASS。`git grep -nE 'c3c"? claude ' -- test-build.sh` は 0 件。`git grep -nE "\('claude',|\['claude',|'--agent', 'claude'" -- tests/test_c3c_launch.py tests/test_c3c_config.py tests/test_claude_project_launch.py tests/test_codex_launch.py tests/test_project_images.py`（launcher の試験のファイルだけ）に残るのは、解析を確かめる試験と、Codex を含む繰り返しだけ（残った行を、どちらかと一緒に報告に書く）

- [ ] **Step 3: Commit**（`test: 試験の呼び出しを c3c <dir> の形にする`）

### Task 4: launcher から Codex の対話起動を外し、旧い書き方を案内して止める

**Files:**
- Modify: `c3c`、`compose.yml`（`CC_AGENT` の行だけ）、`test-build.sh`（Codex の対話起動の check の行と名前、`tests/` のファイル名、`c3c" codex` で起動する J と N8 の 2 つの check）
- Rename: `tests/test_codex_launch.py` → `tests/test_launch_preflight.py`（`tests/test_c3c_launch.py` と `tests/test_claude_project_launch.py` の import を直す）
- Test: `tests/test_c3c_launch.py`（新しいクラス `RemovedSyntaxTests`）、`tests/test_launch_preflight.py`、`tests/test_claude_project_launch.py`、`tests/test_c3c_config.py`、`tests/test_codex_entrypoint.py`（`ComposeContractTests` の 3 か所）
- 文書:
  - README: 「使い方」の例と本文、「前提」の「Codex だけを使う場合」、「c3c 入口（CLI の選択と記憶）」を v22 の入口の説明に書き直す（題は `## c3c 入口`）、「Codex CLI を対話で使う」節を消す（同梱 bubblewrap と起動口〈#145・#152〉、専用 home、device-auth のログインの説明は「Codex CLI をセカンドオピニオンとして使う」節へ移す。`entrypoint.sh` の Codex の経路の記述は移さない。確かめていない動作を新しく主張しない）、目次とアンカー、`c3c claude …` の例のすべて（`--bypass` の 2 か所を含む）、「変更後の確認」の該当行、移行の節の入口と Codex の承認記録の行
  - `SECURITY-CLAIMS.md`: C-3 は見出しを残し、本文を「v22 で Codex の対話起動と起動時 MCP 審査を外した。v21 以前の本文はタグ v21.2.0 の同じファイルを参照」にする（欠番。番号を詰めない）
  - `docs/development-invariants.md` の `c3c` 入口・`CC_AGENT`・Codex の承認記録の項。`docs/firewall-refresh.md` の例

**Interfaces:**
- Consumes: Task 1 の `check_leftover_state()`
- Produces: `reject_removed_syntax <kind> [<word>]`（`kind` は `claude`・`codex`・`both`。`word` は最初の位置引数で止めたときの語。stderr に案内を出して `exit 2`）。`finalize_permission_mode()`（`finalize_agent()` の後継。`--bypass` から `CC_CLAUDE_PERMISSION_MODE` を決めて readonly にして export するだけ。呼ぶ位置は今と同じで、`.c3c/env` を読むより前）。`tests/test_launch_preflight.py` の `LaunchCase`・`reference_fingerprint`・`EMPTY_C3C_FINGERPRINT`・`IDENTITY_KEYS`（名前は今のまま）

- [ ] **Step 1: 失敗する試験を書く**（`RemovedSyntaxTests`）

止める側。どの行も、終了コード 2、stdout が空、`self.calls == []`、`snapshot(self.home)` と `snapshot(self.proj)` が前後で同じ（台帳・state・ビルドに書かない）ことを確かめる。

| 試験 | 入力 | 加えて確かめること |
| --- | --- | --- |
| `test_removed_forms_stop_in_every_mode` | `claude <dir>`、`codex <dir>`、`--agent claude <dir>`、`--agent=codex <dir>`、`--read-only <dir>`、`<dir> --read-only` を、通常起動・`--check` を付けた形・`--clean` を付けた形で | 共通の 1 行目。`claude` の形は Claude の案内、`codex` と `--read-only` の形は Codex の案内 2 つ |
| `test_first_positional_names_the_directory_spelling` | `codex`、`claude`（cwd に同名のディレクトリを置く） | `./codex か -- codex`、`./claude か -- claude` |
| `test_agent_without_or_with_unknown_value_stops`（Review Focus 3） | `--agent`（末尾）、`--agent=`、`--agent gemini <dir>`、`--agent <dir>`、`--agent -b <dir>` | Claude の案内と Codex の案内の両方 |
| `test_legacy_symlink_gets_the_same_guidance`（Review Focus 2） | `run_legacy('claude', <dir>)` | 共通の 1 行目 |
| `test_removed_form_before_help_stops` | `claude --help` | 共通の 1 行目（usage は出ない） |

止めない側（上の共通の確認は当てない。行ごとに書いたものだけを確かめる）。

| 試験 | 入力 | 確かめること |
| --- | --- | --- |
| `test_help_before_removed_form_shows_usage` | `--help claude` | 終了コード 0、stdout が usage、`self.calls == []` |
| `test_same_named_directories_are_directories` | `./codex`、`-- codex`、`-- claude`、`--check -- claude`（cwd に同名のディレクトリ） | 起動の形は終了コード 0 で本起動の `CONTEXT` がそのディレクトリ。`--check` の形はそのディレクトリを診断する |
| `test_second_positional_codex_is_a_directory`（Review Focus 1） | `--check <dir> codex`（cwd に `codex` ディレクトリ）、`<dir> codex` | 前者は 2 件とも診断の見出し（`=== … ===`）が出る。後者は 2 で「ディレクトリは 1 つだけ」。どちらも、上の表の旧い書き方の `ERROR:` の行が出ない（`--check` の `[INFO] 入口: …` は出てよい） |
| `test_shell_cc_agent_does_not_change_the_launch` | シェル環境に `CC_AGENT=codex` を置いた `c3c <dir>` | 終了コード 0、本起動 1 回、検査用コンテナ 0 回。`compose.yml` の該当行が `CC_AGENT: claude` ちょうど（`${` を含まない）。実 provider での解決は Step 5 の `test_shell_cc_agent_does_not_reach_compose` |
| `test_bypass_launches_without_a_cli_choice` | `--bypass <dir>` | 終了コード 0、本起動の `CC_CLAUDE_PERMISSION_MODE` が `bypass` |

`--help` の試験 `test_help_shows_c3c_syntax_per_entry_name` は、1 行目が `使い方: c3c [オプション] [<ディレクトリ>]` で、usage に `--agent`・`--read-only`・`サブコマンド`・`Claude 専用` が無いことに直す。`CheckMigrationInfoTests.INFO` は上の表の文字列に直す。

- [ ] **Step 2: 走らせて、失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -v`
Expected: 止める側の 5 件、`test_shell_cc_agent_does_not_change_the_launch`（`compose.yml` の行の確認）、`test_help_shows_c3c_syntax_per_entry_name`、`CheckMigrationInfoTests` の `INFO` を見る試験が FAIL。止めない側の残りの 4 件は今も通る（残す挙動の確認）

- [ ] **Step 3: 引数の解析を直す**

`parse_cli_args()` の `claude|codex)`・`--agent`・`--agent=*`・`--read-only)` を `reject_removed_syntax` の呼び出しにする（位置引数は「`POSITIONAL_ARGS` が空のときだけ」という今の規則のまま）。`set_agent_option()`、`C3C_SUBCOMMAND`、`AGENT`・`AGENT_SET`・`READ_ONLY`・`READ_ONLY_SET`、併用の検査、`--bypass` の「Claude 専用」の検査を消す。`finalize_agent()` を `finalize_permission_mode()` にする。`usage()` を設計「v22 の入口」の形に書き直す。

- [ ] **Step 4: Codex の対話起動の経路を消す**

設計「外すもの」の `c3c` の節のうち、Task 1・2 で済んでいない分: `guard_codex_agent()`、`guard_codex_image_support()`、`CODEX_AUDIT_PROTOCOL_*`、`codex_record_content()`、`validate_codex_record_file()`、`write_codex_record()`、`run_codex_preflight()`、`cleanup_codex_preflight()`、`check_codex_approval()`、`CODEX_APPROVAL_DIR`・`CODEX_APPROVAL_RECORD` の算出と作成と `chmod`、`CODEX_MCP_APPROVAL_FILE`、`CC_CODEX_START_MODE`・`CC_CODEX_READ_ONLY`、`clean_project()` の Codex の承認記録の削除、`check_one_project()` の Codex の診断と「Codex 経路では使用しない」の分岐。`[[ "$AGENT" == claude ]]` の分岐（`check_claude_managed_settings()` の冒頭を含む）は Claude の側だけを残す（順序は変えない）。`check_leftover_state()` に `<state>/mcp-approvals/codex` を足し、`run_check_mode()` の入口の案内を v22 の文にする。`compose.yml` の `CC_AGENT` を `claude` の固定値にする。

`codex-mcp-audit.py` の名前は、ビルドの配線（`resolve_asset_source()`・`ASSET_HASH_TARGETS`・`stage_build_context()`）に残る。Task 5 で消す。

- [ ] **Step 5: 共用の試験の部品を移し、試験を「試験の扱いの規則」で仕分ける**

- `git mv tests/test_codex_launch.py tests/test_launch_preflight.py`。`ParserTests`・`ExplicitClaudeTests`・`CodexStaticGuardTests`・`ImageLabelTests`・`PreflightTests`・`ApprovalTests`・`CheckAndCleanTests` を消す。`LaunchCase` から `approve()` と Codex の記録の fixture を消す。偽 podman は、検査用コンテナの応答を常に `state['claude_preflight']` から取り、記録する環境変数から `CC_AGENT`・`CC_CODEX_*`・`CODEX_MCP_APPROVAL_FILE` を外す（`tests/test_c3c_launch.py` の偽 podman も同じ）。
- `LaunchIdentityPreflightTests` は残し、Codex の検査用コンテナの代わりに Claude の project 設定ゲートの検査用コンテナを使う。`launch_codex()` を `launch_with_gate()` にする: プロジェクトに `.claude/settings.json`（`{"hooks": {}}`）を置き、`state` に `claude_label: '1'` と、対象 0 件の protocol（今の `test_preflights_get_no_identity` の後半と同じ形）を入れ、`c3c <dir>` を走らせ、**`len(self.preflight_calls()) == 1` を確かめてから**結果を返す（検査用コンテナが走らないと、途中で `.c3c` を変える仕掛けが発火しないまま通るため）。指紋を出す側の 2 つの試験（`…kept_when…`）は、仕掛けが作るファイルができたことも確かめる。`test_preflights_get_no_identity` は Claude のゲートの側だけを残す。Claude のゲートは `pin_run_image` の後・`prepare_launch_identity` の前に走る（Codex のときは `pin_run_image` の前だった）。期待値は今の値を写さず、走らせて確かめる。合わない試験が出たら、弱めずに止まって報告する。
- `tests/test_c3c_launch.py`:
  - 消す: `ParserTests` のサブコマンド・`--agent`・`--read-only` の試験、`ImageLayoutGateTests.test_codex_launch_rejects_old_image_before_preflight`、`ClaudeManagedSettingsGateTests` の Codex の 2 件、`ClaudeBypassTests.test_bypass_requires_final_agent_claude` など「Claude 専用」を確かめる部分、`approve_codex()`。
  - Claude の起動に替えて残す: `GitconfigSourceTests`（`codex -b` で build・検査用コンテナ・本起動のすべての compose 呼び出しを見ている試験。Claude のゲートありの `-b` に替える）、`RunImagePinTests`（agent の繰り返しを Claude だけにする）、`LaunchIdentityTests.test_main_run_gets_launch_identity`（Codex の場合を落とす）、`LaunchIdentityTests.test_identity_withheld_when_reachable_from_rw_mount` の `codex_dir_is_state`（`approve_codex()` を外して Claude で起動し、`CODEX_DIR` の部分試験を残す。`CODEX_DIR` は v22 でも rw でマウントされる）、`BaseImageRefreshTests` と `EntryResolutionTests` の Codex を起動する部分。
  - `assert_single_run(result, context=None)` と `assert_run_dir()` は `CC_AGENT` を見ない形にする（launcher は渡さない。呼び出しの第 2 引数 `'claude'` を落とす）。
  - `CheckMigrationInfoTests` に、`<state>/mcp-approvals/codex` の `[INFO]`（ありで 1 回、なしで出ない、終了コードを変えない）と、`c3c --clean <dir>` がその置き場を変えないことを足す。
- `tests/test_claude_project_launch.py`: `test_codex_path_exports_empty_claude_gate_variables` と `test_codex_check_says_not_used` を消す。`call['env']['CC_AGENT'] == 'claude'` の確認と、「CLI 選択記憶も python3 不在の WARNING を出す」のコメントの前提を直す。
- `tests/test_c3c_config.py`:
  - `test_codex_guard_names_the_adopted_env_path` を消す。`('c3c codex', …)` の行を落とす。
  - `test_empty_project_file_is_an_explicit_opt_out_not_missing` は、先頭の `self.approve_codex()`、Codex を起動して止まることを見る繰り返し、`run_c3c('codex', '--check', …)` の確認の 3 つを落とす。残すのは、その前の Claude の起動の確認（空のファイルをそのまま COPY する、opt-out の INFO）と、その後ろの Claude の `--check` の確認（opt-out を表示するだけで FAIL にしない）。docstring の「Codex を勝手に導入しない」は残す（ビルド入力の話）。
  - 設定の置き場の選び方と `--clean` の契約を Codex の起動で確かめている試験（`SelectionTableTests.test_new_layout_is_adopted_by_both_entries_without_warning`、`test_env_cannot_move_the_config_directory_after_selection`、`CheckAndCleanContractTests` の Codex の承認記録を使う部分など）は、「試験の扱いの規則」のとおり Claude の起動に替えて残す（`.c3c/env` を読んだことは、本起動に渡る `CODEX_DIR` で今と同じに確かめられる）。Codex の承認記録が `--clean <dir>` で消えることを見る部分だけを落とす。
- `test-build.sh`: J と N8（「Codex 経路も…」を見る 2 つの check）を消す。同じ関数の Claude の check は残す。`run_launcher_tests` の check の名前の `--agent claude の project 設定ゲート` から `--agent claude の` を落とす。
- `tests/test_codex_entrypoint.py` の `ComposeContractTests`: `test_codex_selection_resolves_to_run_or_preflight_only_when_explicit` を消す。`test_explicit_empty_or_unknown_values_are_not_defaulted_and_are_rejected` から `CC_AGENT` と `CC_CODEX_*` の 6 件を外す。`test_shell_cc_agent_does_not_reach_compose` を足す（`resolved({'CC_AGENT': 'codex'})['CC_AGENT'] == 'claude'`。podman が無いと skip になるので、skip は報告に `not run` と書く）。

- [ ] **Step 6: 通ることを確かめる**

Run: `./lint.sh && ./test-build.sh --launcher-only`
Expected: PASS。次の grep を走らせ、残った行を理由と一緒に報告に書く。
- `git grep -nE 'CODEX_AUDIT_PROTOCOL|CODEX_MCP_APPROVAL|CODEX_APPROVAL_|guard_codex_agent|select_c3c_agent|AGENT_SET|READ_ONLY|\$AGENT\b|\$\{AGENT' -- c3c` は 0 件
- `git grep -nE "'codex'|approve_codex|approve\(|launch_codex|c3c\"? codex" -- tests/test_c3c_launch.py tests/test_launch_preflight.py tests/test_claude_project_launch.py tests/test_c3c_config.py tests/test_project_images.py test-build.sh`（launcher の試験のファイルだけ。コンテナ側の試験は Task 5、`tests/test_codex_bwrap.py`・`tests/test_codex_launcher.py`・`tests/test_claude_project_audit.py` は対象外）で、Codex を起動する呼び出し（`run_c3c('codex', …)`、`'--agent', 'codex'`、`approve_codex()`、`approve()`、`launch_codex()`、`c3c" codex`）が、`RemovedSyntaxTests` と同名ディレクトリの試験の外に残っていない。ほかの一致（パスの部品の `'codex'`、`CheckMigrationInfoTests` の置き場の名前など）は、何の一致かを報告に書く
- `git grep -nE 'c3c (claude|codex)' -- README.md docs/firewall-refresh.md` は、移行の節と旧い書き方の説明だけ

- [ ] **Step 7: Commit**（`feat!: 入口を c3c [オプション] [<ディレクトリ>] だけにし、Codex の対話起動を launcher から外す`）

### Task 5: コンテナ側から Codex の対話起動の経路を消す

**Files:**
- Delete: `codex-mcp-audit.py`、`tests/test_codex_mcp_audit.py`
- Modify: `entrypoint.sh`、`compose.yml`（`CC_CODEX_START_MODE`・`CC_CODEX_READ_ONLY` の行、`CODEX_MCP_APPROVAL_FILE` のマウント）、`compose.codex-preflight.yml`（`CC_CODEX_*` に触れるコメント）、`Dockerfile.claude`（`COPY codex-mcp-audit.py`・`chmod`・`LABEL io.c3c.codex-audit-protocol` とコメント）、`c3c`（`resolve_asset_source()`・`ASSET_HASH_TARGETS`・`stage_build_context()` の `codex-mcp-audit.py`）、`lint.sh`（`:ro` の検査の一覧と検査用の override の検査にある `/etc/c3c/codex-mcp-approved.json`、`CC_CODEX_*` の検査）、`test-build.sh`（`stage_common_context()`、隔離用コピーの一覧、審査 helper の check の行、イメージの中の helper の起動の検査）、`project-images.py`（コメントの例に挙げた label 名を、残る label に替える）、`codex-launcher.sh`（コメントの中の「`entrypoint.sh` の Codex 経路」への言及 3 か所だけ。動作は 1 字も変えない）、`tests/test_network_timeouts.py` と `tests/test_c3c_config.py`（アセットの一覧の `codex-mcp-audit.py` と、その中身を読む 1 行）
- Rename: `tests/test_codex_entrypoint.py` → `tests/test_entrypoint.py`（`tests/test_claude_project_entrypoint.py` の import、`test-build.sh` の check の行、README「変更後の確認」の名指しを直す）
- Test: `tests/test_entrypoint.py`、`tests/test_claude_project_entrypoint.py`、`tests/test_codex_launcher.py`、`tests/test_container_paths.py`、`tests/test-lint-compose-checks.sh`、`tests/test_launch_preflight.py`（`LaunchCase.setUp` の同梱の確認から `codex-mcp-audit.py`）
- 文書: README「変更後の確認」の `entrypoint.sh` の Codex 本起動の引数・Codex の経路の PATH の行。`docs/development-invariants.md` の `codex-mcp-audit.py`、Codex の経路の PATH、`CC_CODEX_*` の項（起動口・同梱 bubblewrap・要件ファイルの項は残す）

**Interfaces:**
- Consumes: Task 4 の「`compose.yml` の `CC_AGENT` は固定値」
- Produces: `EntrypointCase.run_entrypoint(agent=None, tty_answer=None, claude_mode=None, permission_mode=None)`（`mode` と `read_only` の位置引数を消す。呼び出しはすべてキーワードか 1 引数に直す）

- [ ] **Step 1: 失敗する試験を書く**（`git mv` した後の `tests/test_entrypoint.py` で）

| 試験 | 入力 | 確かめること |
| --- | --- | --- |
| `AgentValidationTests.test_anything_but_claude_stops_before_firewall` | `CC_AGENT` が `codex`、空文字、`gemini` | 終了コード 1、stderr に `CC_AGENT`、記録が空（`sudo` も `claude` も呼ばれない） |
| `AgentValidationTests.test_unset_agent_runs_claude` | `CC_AGENT` を渡さない | `claude --permission-mode auto` が呼ばれる |
| `SecretIsolationTests.test_secrets_cannot_replace_fixed_values_but_general_secrets_pass` | `secrets/export/` に `HOME`・`PATH`・`CLAUDE_CONFIG_DIR`・`MCP_TOKEN` | Claude に渡る `HOME`・`PATH`・`CLAUDE_CONFIG_DIR` は変わらず、`MCP_TOKEN` は渡る。前の 3 つに「既に環境変数に設定されています」の WARNING。Claude のダミーの記録（`claude-env` の行）に `HOME` を足す |
| `ComposeContractTests.test_no_codex_env_keys`（`KEYS` から `CC_CODEX_*` を外す） | 実 provider の `config` | 環境変数に `CC_CODEX_START_MODE`・`CC_CODEX_READ_ONLY` が無い |
| `ComposeContractTests.test_no_codex_approval_mount` | 実 provider の `config` | `/etc/c3c/codex-mcp-approved.json` のマウントが無い |
| `tests/test_codex_launcher.py` の `test_fixed_values_match_dockerfile`（`test_fixed_values_match_entrypoint` を置き換える） | `codex-launcher.sh` と `Dockerfile.claude` | 起動口の同梱 bubblewrap のディレクトリが、`Dockerfile.claude` の `# >>> c3c codex-bwrap` の区間がリンクを置くディレクトリと同じ |

共用の部品と、ほかの試験の扱い:

- `EntrypointCase.setUp` が「`entrypoint.sh` にあること」を確かめる固定パスの一覧から、Codex の経路だけにあるもの（`FIXED_HOME`・`FIXED_CLI`・`FIXED_HELPER`・`FIXED_APPROVED`・`FIXED_BWRAP_DIR`・`FIXED_PROJECT_CONFIG`・`cd -- /workspace`）を外し、置換からも外す（確かめる対象が無くなるため）。Codex CLI の dummy、審査の fixture、`approve_from_preflight()`、`codex_calls`、`kinds()` を消す。「何も起動していない」ことを `self.codex_calls == []` で見ていた確認は、`self.records` に `claude` の行が無いことで見る。
- 消す: `PreflightTests`、`RunTests`、`BundledBwrapPathTests` の Codex を起動する試験、`AgentValidationTests.test_codex_requires_valid_mode_and_read_only_enum`。
- 残す: `ClaudePathTests`、`ProjectDirEnvTests`（Claude の部分試験だけにする）、`BundledBwrapPathTests.test_claude_path_is_unchanged_and_does_not_need_bundled_bwrap`、`ComposeContractTests` の残り。
- `tests/test-lint-compose-checks.sh` の `:ro` の検査の fixture は、残る `:ro` のマウント（Claude の project 設定の承認記録 `/etc/c3c/claude-project-approved.json`）に替える（検査の関数そのものは残す）。

- [ ] **Step 2: 走らせて、失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_entrypoint.py -v`
Expected: `codex` で止まる試験が FAIL（今は Codex の経路に入る）。`ComposeContractTests` の新しい 2 件は FAIL（podman が無い環境では skip。skip は `not run` と書く）

- [ ] **Step 3: `entrypoint.sh` の Codex の経路を消す**

冒頭の `case` は `claude` だけを通し、ほかは今と同じ位置（firewall より前）で止める。`CODEX_START_MODE`・`CODEX_READ_ONLY`、Codex の経路の `CODEX_HOME`・`CODEX_CLI`・`CODEX_BWRAP_DIR`・PATH、審査と `exec codex` を消す。`[ "$CC_AGENT" = claude ]` の条件は外して中身を残す（順序は変えない）。コメントの「Codex の preflight と同じく」などの言及も直す。

- [ ] **Step 4: 審査 helper とビルドの配線、`compose.yml` の残りを消す**（Files の一覧のとおり）

- [ ] **Step 5: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*entrypoint.py' -v && ./lint.sh && ./test-build.sh --launcher-only && ./test-build.sh --validator-only && ./test-build.sh --build-only`
Expected: PASS。`--build-only` を実行できない環境なら、理由とともに `not run` と書き、Task 8 で実行できる環境に回す。`git grep -nE 'codex-mcp-audit|codex-mcp-approved|codex-audit-protocol|CC_CODEX_|codex_calls|approve_from_preflight' -- ':!docs/superpowers' ':!docs/codex-proc-investigation.md'` は 0 件（`SECURITY-CLAIMS.md` に残る分は Task 7）

- [ ] **Step 6: Commit**（`refactor!: コンテナ側から Codex の対話起動の経路と起動時 MCP 審査を外す`）

### Task 6: 検査用コンテナの override を `compose.preflight.yml` に改名する

**Files:**
- Rename: `compose.codex-preflight.yml` → `compose.preflight.yml`（コメントは Claude の project 設定ゲートだけの説明にする）
- Modify: `c3c`、`compose.yml`、`lint.sh`、`test-build.sh`（隔離用コピーの一覧を含む）、`tests/test_launch_preflight.py`（偽 podman の `is_preflight`）、`tests/test_c3c_launch.py`（偽 podman と `PREFLIGHT_OVERRIDE`）、`tests/test_c3c_config.py`、`tests/test_container_paths.py`、README、`docs/development-invariants.md`、`SECURITY-CLAIMS.md`（C-5）

- [ ] **Step 1: `git mv` して、参照を直す**
- [ ] **Step 2: 通ることを確かめる**

Run: `./lint.sh && ./test-build.sh --launcher-only`
Expected: PASS。`git grep -n 'compose\.codex-preflight' -- ':!docs/superpowers'` は 0 件

- [ ] **Step 3: Commit**（`refactor: 検査用コンテナの override を compose.preflight.yml に改名する`）

### Task 7: 文書の残り

**Files:**
- Modify: `README.md`、`SECURITY-CLAIMS.md`、`docs/development-invariants.md`

- [ ] **Step 1: README**: 「旧コマンドからの移行」の表の移行後の列と本文（`c3c claude` と明示する、無指定は前回の CLI を使う、の説明）を v22 の書き方にする。`### v21 からの移行（v22）` を、設計「v22 の移行の節」の 6 行と 2 つの文がそろう形にする。
- [ ] **Step 2: `SECURITY-CLAIMS.md`**: 冒頭の説明。C-4 は専用 home（`CODEX_DIR`）の保証と限界だけにし、「Claude のセッションから `CODEX_DIR` を読み書きできる」を限界に書く。C-2・C-5 の「Codex 経路」の言及を直す。
- [ ] **Step 3: `docs/development-invariants.md`**: 各 Task で直し残した項を、設計「文書」の節と突き合わせて直す。
- [ ] **Step 4: 残りを grep で確かめる**

Run: `git grep -niE -e 'agent-preference|選択の記憶|CLI の記憶|codex-mcp-audit|codex-mcp-approved|CODEX_MCP_APPROVAL|codex-audit-protocol|CODEX_HOST_PLUGINS|compose\.codex-(plugins|preflight)|CC_CODEX_|select_c3c_agent|AGENT_RESELECT|Codex 経路|c3c (claude|codex)([^-]|$)|--agent|--read-only' -- ':!docs/superpowers' ':!docs/codex-proc-investigation.md'`（`c3c (claude|codex)` の後ろの `([^-]|$)` は、`Dockerfile.claude` の区間の印 `# >>> c3c codex-bwrap` などを外すため）

Expected: 残ってよいのは次の 7 種類だけ。当たった行をすべて、どの種類かと一緒に報告に書く。どれにも入らない行は直す。
1. 旧い書き方の検査と案内（`c3c` の `reject_removed_syntax` と `usage()`、その試験）
2. `guard_removed_codex_host_plugins()` と `run_check_mode()` の検査、その試験
3. `check_leftover_state()` と `clean_all()`、`run_check_mode()` の入口の案内、その試験
4. README の `v21 からの移行（v22）` 節、「旧コマンドからの移行」節、`c3c 入口` 節の旧い書き方の説明
5. `SECURITY-CLAIMS.md` の C-3 の見出しと置き換えた本文
6. `docs/development-invariants.md` の「旧い書き方は案内して止める」の項
7. 外した機能と関係のない一致（例: Codex のレビュー経路の説明にある `codex exec` の引数）。理由を 1 行ずつ書く

- [ ] **Step 5: `./lint.sh`（Markdown のアンカーの検査を含む）が通ることを確かめて Commit**（`docs: v22 の移行と保証文を直す`）

### Task 8: 検証、PR 前の二重レビュー、PR

- [ ] **Step 1: 全体の検証**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh`、`./test-build.sh`（引数なしの通常モード。README「変更後の確認」節は、project 設定ゲートの実イメージでの確認などをこのモードに置いている）、`./test-build.sh --launcher-only`、`--validator-only`、`--build-only`、`--config-ro-only`、README「変更後の確認」節が今回の変更箇所に求める残りの検証
Expected: すべて通る。実行できないもの（Compose の実解決の skip、実ビルドを伴うモード）は、理由とともに `not run` と書く。設計「検証」の試験の一覧を 1 行ずつ、対応する試験の名前と突き合わせる

- [ ] **Step 2: 使い捨てのプロジェクトで実機を確かめる**

対話の起動は承認者に端末で打ってもらう（貼るだけのコマンドを 1 つずつ示し、結果が合うかは実装者が判断する）。使い捨てのプロジェクトは、普段使わないパスに新しく作る。

| 確かめること | 手順 | 合格の判定 |
| --- | --- | --- |
| 作り直していない v21 のイメージで起動する | マージ前の main の checkout の `c3c`（v21.2.0）で `c3c claude -b <使い捨て>` を走らせてイメージを作り、終える。同じパスを作業ツリーの `c3c <使い捨て>` で起動する | Claude が起動し、境界アセットのドリフトの WARNING が出る |
| 旧い書き方の案内 | 作業ツリーの `c3c codex <使い捨て>` と `c3c claude <使い捨て>` | 案内が端末で読め、終了コード 2 |
| 残った設定と記録の検出 | 使い捨ての `.c3c/env` に `CODEX_HOST_PLUGINS=1` を書いて、作業ツリーの `c3c --check <使い捨て>` | `CODEX_HOST_PLUGINS` の ERROR と非 0。手元の state に残っている置き場（記憶、Codex の承認記録）ごとに `[INFO]` が 1 行（`--check` は何も書かない）。確かめたら行を消す |
| 作り直したイメージと `codex exec` | 作業ツリーの `c3c -b <使い捨て>` で起動し、その Claude のセッションから README「Codex CLI をセカンドオピニオンとして使う」節の手順を走らせる（`CODEX_DIR` は承認者の設定を使う） | Claude が起動する。`codex exec` が終了コード 0 で応答を返す。同梱 bubblewrap が選ばれることは、README「変更後の確認」節の同梱 bubblewrap と起動口の行が定める確認で見る |

承認者の都合で行えない行は、理由とともに `not run` と書き、Task 9 Step 1 に回す。終わったら、使い捨てのプロジェクトのイメージを `c3c --clean <使い捨て>` で消す。

- [ ] **Step 3: PR 前の二重レビュー**（区分が境界のため）

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

Claude 側は `claude-review` skill、Codex 側は `codex-review` skill（`codex-review.sh --provider openai -m gpt-6.2-sol`。起動の前に、その skill の合格の照合を行う）の手順で、作成に関わっていないセッションを起動する。Critical と Important を直し、確認限定巡を終える。初回の結果は `review-data` の表に、所要・巡数・見落としは月次の台帳（`knowledge/モデル別の実績-本運用-2026-12.md`）に書く。

- [ ] **Step 4: PR を作る**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（レビューの指摘を直した後の版で、Step 1 の検証をやり直す）
**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch

push は承認者に確かめてから行う。PR 本文に、判定、未対応の Minor、`not run` の検証と理由、SemVer の判定（MAJOR、v22.0.0 の見込み）を書き、末尾に `— <実際のモデル名> (c3c)` と署名する。レビューの全文は、ホストのパスを外してから PR コメントにする。

- [ ] **Step 5: PR 後のレビューを別のセッションに渡す**

`handover` skill で引き継ぎを作る。書くこと: PR の番号と対象の commit、計画と設計のパス、PR 前のレビューの結果の場所（PR コメント）、`not run` の検証、PR 後の二重レビューの手順（作成に関わっていない Claude の対話セッションと Codex。Codex には、CI の結果・`mergeStateStatus`・PR の本文とコメント・`gh pr diff` を起動場所の外のファイルにして `-r` で渡す。結果を受け取るときは superpowers:receiving-code-review を呼ぶ）、マージの 3 条件（未対応の should-fix 以上が無い、必須 CI が成功、`mergeStateStatus` が CLEAN）。

### Task 9: マージの後（保守者の手順とタグ）

進行役のセッションが、マージの後に行う。実装のサブエージェントには渡さない。

- [ ] **Step 1**: タグの前の実機確認（root `AGENTS.md`「利用側に移行作業が必要な変更は、タグ提案前に `--check` が検出できることを実機確認する」）: マージ後の main の `c3c --check` が、手元に残っている置き場（記憶、Codex の承認記録）ごとに `[INFO]` を 1 行出す。Task 8 Step 2 で `not run` にした行があれば、ここで同じ手順と判定で行う。
- [ ] **Step 2**: `release-tag` skill の手順で、v22.0.0 のタグを根拠と一緒に提案する（作成は承認者の承認の後）。
- [ ] **Step 3**: 保守者の手元の片付けを、承認者に 1 つずつ確かめながら行う: 手元の起動の手順書と進行中の計画に残る `c3c claude …`（ほかのプロジェクトへは個人運用の Issue で知らせる）、各プロジェクトのイメージの `-b`、コンテナの中のセッションの Codex のレビューの照合と認定のやり直し、手元の記録の削除。
- [ ] **Step 4**: 段階計画（`specs/2026-09-20-c3c-incremental-design.md`）と Issue #232 の扱いを承認者に聞く（設計「ゴールでないもの」）。
- [ ] **Step 5**: 完了を報告する。

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

---

## 計画レビューの記録

計画者は Claude Fable 5.2（jj1xgo が `/model` で指定）。生の出力と初回の版は、この計画と同じ名前のディレクトリに置いた（Codex は最終メッセージだけ。ホストのパスは外した）。

- Self-Review: Task 1 Step 2 の Expected の誤り 1 件、Files の誤検出 1 件（`tests/test_codex_bwrap.py`）、Task 5 の Files の仮置き 3 件（`project-images.py`・`tests/test_network_timeouts.py`・`tests/test_c3c_config.py`）、偽 podman の `CC_AGENT` の記録の扱い、PR 作成の Step のスキル指定の抜け 1 件を修正
- 版: `plan-initial.md` （`2026-12-12-remove-codex-interactive/plan-initial.md`）
- Codex（gpt-6.2-sol、所要 244 秒）: 修正後に渡せる。生の出力 `2026-12-12-remove-codex-interactive/codex-initial.md`
  - C1 消すファイルを `test-build.sh` の隔離用コピー 2 か所が要求し、plugin の実マウント試験と probe が残る → 採用（Global Constraints にコピーの一覧、Task 2 の Files に実マウント試験と probe。Claude M11 と同じ点で、深刻度は重い方の Critical で扱った）
  - C2 `lint.sh` の重ね合わせの検査の必須一覧と、その試験の 2 つの fixture に plugin のマウントが残る → 採用（Task 2 の Files）
  - C3 残す試験の fixture が Codex の経路に依存する（opt-out の試験、`ProjectDirEnvTests`、`EntrypointCase.setUp`、`tests/test_claude_project_entrypoint.py`）→ 採用（Task 4 Step 5、Task 5 Step 1 と Step 5 の Run）
  - I1 対象 0 件の `--check` がシェル環境の `CODEX_HOST_PLUGINS` を見落とす → 採用（`run_check_mode()` が 1 回見る。試験を追加）
  - I2 `x.json` は v21 が読む名前でない、launcher の書き換えの回帰試験 2 件を巻き込む、不変条件が記憶の節にある → 採用（Task 1 Step 1・Step 4 と文書）
  - I3 `GitIdentityThroughLauncherTests` は記憶の Task で扱う、`RunImagePinTests` と `LaunchIdentityTests` は Claude の検証を残す → 採用（Task 1 Step 4、Task 4 Step 5）
  - I4 表の前置きと `--help claude` の食い違い、今も通る試験の Expected、Compose の「キーなし」と「マウントなし」の混同 → 採用（表を止める側と止めない側に分け、Expected を書き直し、Compose の試験を 2 つに分けた）
  - I5 最終 grep の許容の規則、README に残る `CODEX_HOST_PLUGINS` の箇所、通常モードの `test-build.sh`、実機の手順と合格の判定 → 採用（Task 7 Step 4、Task 2 の文書、Task 8 Step 1 と Step 2 の表）
  - I6 commit の数と設計の 3 つの分け方、PR 後の handover の中身、タグの工程のスキル、計画の保存先 → 採用（Global Constraints、Task 8 Step 5、Task 9、冒頭の「保存先」）
  - M1 `[INFO] 入口: …v22…` と拒否の `ERROR:` の区別 → 採用。M2 「持ち主の Task」→「対応する Task」→ 採用
- Claude（claude-opus-5-5、session `cef173ea-18b7-4f60-97e3-53d724165319`、所要 866 秒）: 修正後に渡せる。生の出力 `2026-12-12-remove-codex-interactive/claude-initial.md`（`--model opus` で起動。`modelUsage` のキーは `claude-opus-5-5` と `claude-fable-5-2` の 2 つ。打ち切りの秒数は skill の 900 でなく 1800 にした）
  - I1 Task 1 の試験が、記憶を外す前に CLI を指定しない起動を使う（記憶なし・端末なしは 2 で止まる）→ 採用（記憶を外す Task を 1、`CODEX_HOST_PLUGINS` を 2 に入れ替えた。「本起動がちょうど 1 回」も足した）
  - I2 記憶を前提にした試験の洗い出しの抜け（`ParserTests` の 1 行、`GitIdentityThroughLauncherTests`、`tests/test_c3c_config.py` の 1 か所）→ 採用（Task 1 Step 4 と Step 5 の grep）
  - I3 Codex を起動する試験の一覧の抜け（`GitconfigSourceTests`、`RunImagePinTests`、`BaseImageRefreshTests`、`tests/test_claude_project_launch.py` の 2 件、`test-build.sh` の J と N8 など）→ 採用（「試験の扱いの規則」、Task 4 Step 5 と Step 6 の grep）
  - I4 `codex_dir_is_state` は消さずに Claude の起動で残す → 採用（Task 4 Step 5）
  - I5 `EntrypointCase.setUp` の固定パス、Codex を起動する部分試験、`codex_calls` → 採用（Task 5 Step 1）
  - I6 `tests/test_project_images.py` の抜けと grep の取りこぼし → 採用（Task 3）
  - M1（「CLI の記憶」の残り）、M2（`ERROR:` の形に決めた）、M3（重複行）、M4（5 件とも FAIL）、M5（podman が無いと skip）、M6（14 か所）、M7（文面の確認をやめ、起動の確認にした）、M8（`$AGENT` の grep）、M9（`HOME` の記録）、M10（文書を各 Task に寄せ、Task 7 の範囲を書いた）、M11（Codex C1 と同じ）、M12（台帳と review-data）、M13（判定順の 2）→ すべて採用
- 確認限定巡 1: Codex（C1・C2・C3・I1〜I6、所要 70 秒）→ C1・C2・I1・I3・I4・I5 は反映済み。C3（opt-out の試験の先頭の `approve_codex()` が残る）、I2（任意の名前のファイルでは v21 が読む記録の確認にならない、`snapshot()` は更新時刻を比べない）、I6（commit が 7 つのままで、設計の 3 つにまとめる手順が無い）は未解消。生の出力 `2026-12-12-remove-codex-interactive/codex-confirm1.md`
- 確認限定巡 1: Claude（I1〜I6、所要 90 秒、`modelUsage` のキーは `claude-opus-5-5` と `claude-fable-5-2`）→ I1・I2・I4・I5 は反映済み。I3 と I6 は、足した grep の対象が `tests` 全体で、残す試験とコンテナ側の試験にも当たるので未解消。生の出力 `2026-12-12-remove-codex-interactive/claude-confirm1.md`
  - 反映: C3 は落とす 3 か所と残す 2 か所を Task 4 Step 5 に書いた。I2 は v21 の名前の算出を試験の中に残し、中身と `st_mtime_ns` を比べる形にした（Task 1）。Claude の I3・I6 は grep の対象を launcher の試験のファイルに絞り、触れない呼び出しを書いた（Task 3、Task 4 Step 6）。
  - Codex の I6 のうち commit の数: jj1xgo が 2026-12-12 に「7 つのまま」と決めた（計画者が、設計の文面・Task ごとの 7 つ・PR の前に 3 つにまとめる、の 3 つの選択肢で聞いた。設計が同じ形とした PR #277 は 6 つの commit だった）。Global Constraints に書いた。
- 確認限定巡 1 の後に計画者が足した点（advisor の助言による。レビュアーが出した指摘ではない）: Task 7 Step 4 の grep が `Dockerfile.claude` の区間の印に当たらないようにし、7 つ目の種類を足した。`codex-launcher.sh` の、消える経路を指すコメント 3 か所を Task 5 の Files に足した（動作は変えない）。`test-build.sh` の check の名前の `--agent claude の` を Task 4 に足した。`tests/test_c3c_config.py` の、Codex の起動で設定の置き場の選び方を確かめている試験の扱いを Task 4 Step 5 に足した。実機確認の `[INFO]` の行数を「残っている置き場ごとに 1 行」に直した。
- 確認限定巡 2: Codex（C3・I2・I6、所要 27 秒）→ 反映済み。判定は「実装に渡せる」。生の出力 `2026-12-12-remove-codex-interactive/codex-confirm2.md`
- 確認限定巡 2: Claude（I3・I6、所要 32 秒、`modelUsage` のキーは `claude-opus-5-5` と `claude-fable-5-2`）→ 反映済み。判定は「実装に渡せる」。生の出力 `2026-12-12-remove-codex-interactive/claude-confirm2.md`
- 計画の確定時の実効モデル: 計画者のセッションは transcript で `claude-fable-5-2` だけ（2026-12-12T04:22Z に確認、API エラーの記録なし）。全 3 巡（初回、確認限定巡 1、確認限定巡 2）で収束。Claude と Codex の枠の残量は未取得。

---

区分: 境界（セキュリティ境界の仕組み〈起動時の審査、`CC_AGENT` の固定、fail-closed の検査〉と保証文を変える。計画・PR 前・PR 後の 3 段階で二重レビュー）

推奨実装: Opus（判定順の 3。試験の付け替えに判断が残る。`entrypoint.sh` の秘密の export の前後の順序に触れるので、判定順の 2 にも当たりうる。どちらでも Opus。実行方法は executing-plans を推す。Task が同じ試験の部品と `c3c` の同じ関数を順に変えるので、Task ごとに新しいサブエージェントへ分ける利点が小さい）

実装: Opus、executing-plans（2026-12-12 jj1xgo 指定。推奨どおり）
