# Codex の対話起動を外す（v22） Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** c3c の入口を `c3c [オプション] [<ディレクトリ>]` だけにし、コンテナの中で Codex を対話で起動する仕組みと、ホストの Codex plugin の共有を、実装・試験・文書から外す。

**Architecture:** 外側から内側へ外す。先に launcher から届かなくし（旧い書き方は案内して終了コード 2、`compose.yml` の `CC_AGENT` は固定値）、その後にコンテナ側の届かなくなった経路を消す。Task は「一緒に変えないと `./lint.sh` と `./test-build.sh --launcher-only` が通らないもの」で区切り、各 Task の終わりで両方が通る。Claude の経路のゲートの順序と中身、Codex のレビュー経路（`codex exec`）は変えない。

**Tech Stack:** bash（`c3c`、`entrypoint.sh`、`lint.sh`、`test-build.sh`）、Python 3 の unittest（`tests/`。偽の podman で launcher を隔離して走らせる）、Podman Compose、Dockerfile。

**Spec:** `docs/superpowers/specs/2026-12-12-remove-codex-interactive-design.md`（commit `41bcf68`。以下「設計」）。実装者は設計を先に全文読む。この計画は設計が決めたことを繰り返さず、設計が実装者に任せた点のうち Task の境目に効くものを決める。

## Context

保守者は 2026-12-12 に、Codex をレビュアーとしてだけ使い、対話はホストで足りると決めた。コンテナの中で Codex を対話で起動する人がいなくなるので、使わない境界の仕組み（起動時 MCP 審査、承認記録、CLI の選択の記憶、plugin の共有）を、確かめる対象に残さない。利用者から見える入口が減るので MAJOR（v22.0.0 の見込み）。

行番号は作業ブランチ `worktree-remove-codex-interactive` の `41bcf68` のもの。Task を進めると動くので、関数名とクラス名で探す。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画なので、Task 1 の前に 1 回読み込む）
- 作業は作業ツリー（ブランチ `worktree-remove-codex-interactive`）で行う。main の checkout ではブランチを切り替えず、commit もしない（ほかのプロジェクトの起動に使われている）。
- 変更する前に `docs/development-invariants.md` の該当節を読む（root `AGENTS.md`）。fail-closed、`.c3c/env` を読む前に確定する値の順序、マウントの `:ro`、アセットのハッシュ照合を崩さない。
- ファイルを編集したら、そのターンの中で `./lint.sh` を走らせる（終了コード 0、警告ゼロ。README「変更後の確認」節が想定内とする版の WARNING は、版を報告に書く）。
- 各 Task の終わりに `./lint.sh` と `./test-build.sh --launcher-only` が通ること。通らない状態で commit しない。
- 挙動を変えた Task は、その挙動を説明する README と `docs/development-invariants.md` の箇所を同じ commit で直す（各 Task の「文書」）。
- 残すものに触れない: Codex CLI の導入と `codex-version.txt`、同梱 bubblewrap の固定リンク、`codex-launcher.sh`、`/etc/codex/requirements.toml`、`CODEX_DIR` のマウントと `guard_codex_dir()`、`guard_build_input_defaults()` の Codex の版の表示と WARNING、それぞれの試験（`tests/test_codex_bwrap.py`、`run_codex_dir_launcher_tests()` など）。
- Claude の経路の検査の順序を変えない（`.mcp.json` のゲート → placeholder → ビルド → `pin_run_image` → project 設定ゲート → `prepare_launch_identity` → 本起動）。`io.c3c.image-layout` の値を上げない。
- 試験は振る舞いを確かめる。期待値を今の出力から写さず、設計とコードから導く。試験を通すために検査を弱めない。直せない試験が出たら、その Task で止まって報告する。
- 過去の計画・設計・検証記録（`docs/superpowers/`、`docs/codex-proc-investigation.md`）は書き換えない。
- 文書・commit・PR にホストのパスと非公開のリポジトリ名を書かない。日本語で書く。commit と push は承認者に確かめてから行う。
- 実機の決まり（設計「検証」）: `-b` は使い捨てのパスのプロジェクトで行う。全消しの `c3c --clean` は実機の state に走らせない。

### この計画で決めたこと（設計が実装者に任せた点）

| 点 | 決定 |
| --- | --- |
| launcher の `CC_AGENT` | launcher は `CC_AGENT` を決めず、export もしない。値は `compose.yml` の固定値 `claude` だけ |
| 旧い書き方と `--help` | 引数を左から 1 回だけ読み、先に現れた方に従う（`c3c claude --help` は案内して 2、`c3c --help claude` は usage を出して 0）。先読みは足さない |
| `--agent` の値 | `--agent=<値>` は `<値>`、`--agent` は次の引数を覗くだけで、案内の種類を選ぶ。値が `claude` なら Claude の案内、`codex` なら Codex の案内、ほか（無い・空・未知）は両方 |
| 試験のファイル名 | `tests/test_codex_launch.py` → `tests/test_launch_preflight.py`（Task 4）、`tests/test_codex_entrypoint.py` → `tests/test_entrypoint.py`（Task 5）。どちらも `git mv` |
| `CODEX_HOST_PLUGINS` の検査 | 別の関数 `guard_removed_codex_host_plugins()`。`guard_legacy_env_keys` の直後に呼ぶ（通常起動と `check_one_project()` の両方） |
| README の移行の節 | 「旧コマンドからの移行」の直後に `### v21 からの移行（v22）`。Task 1 で作り、各 Task が行を足す |

### 試験が固定する文面（部分文字列。残りの言い回しは実装者）

| 場面 | 含める文字列 |
| --- | --- |
| 旧い書き方（共通、stderr、1 行目） | `ERROR: c3c v22 で CLI の選択（claude / codex のサブコマンド、--agent、--read-only）を外しました。` |
| Claude の案内 | `c3c <ディレクトリ> で Claude Code を起動します` |
| Codex の案内 | `Codex の対話はホストで起動してください` と `README「Codex CLI をセカンドオピニオンとして使う」` |
| 最初の位置引数で止めたとき | `./codex か -- codex`（`claude` のときは `./claude か -- claude`） |
| 残った `CODEX_HOST_PLUGINS` | `c3c v22 で CODEX_HOST_PLUGINS（ホストの Codex plugin の共有）を外しました` と `ホストの plugin は読めなくなります` |
| `--check` の残った記録 | `[INFO] v22 で使わなくなった記録が残っています` と、その置き場のパス |
| `--check` の入口の案内 | `[INFO] 入口: v21 までの c3c claude / c3c codex / --agent / --read-only は v22 で外しました` |

## Review Focus

設計が含むが、書かないと試験が通らないまま残りやすい入力。各行の試験は、下の持ち主の Task に入れてある。

1. `c3c --check <dir> codex` と `c3c <dir> codex`: 2 つ目の位置引数の `codex` はディレクトリ。前者は 2 件目として診断し、後者は「ディレクトリは 1 つだけ」で 2。どちらも v22 の案内を出さない（Task 4）。
2. 旧名の symlink 経由の `claude <dir>`: `c3c` と同じ案内で 2。起動しない（Task 4）。
3. 末尾の `--agent`、`--agent=`、`--agent gemini <dir>`: 止まる。次の引数をディレクトリとして読んで起動しない（Task 4）。
4. 前回 Codex を選んだ記憶が残るリポジトリの `c3c <dir>`: 何も言わずに Claude を起動し、記憶のファイルを変えない（設計が受け入れた費用。Task 2）。
5. `CODEX_HOST_PLUGINS` がシェル環境だけにある場合と、`.c3c/env` の値が `"0"`・`true` の場合: 止まる。`--clean <dir>` は止まらない（Task 1）。

---

### Task 1: `CODEX_HOST_PLUGINS` を外し、残った設定を止める

**Files:**
- Delete: `compose.codex-plugins.yml`
- Modify: `c3c`（`guard_codex_host_plugins()`、`prepare_codex_host_plugins()` と呼び出し 3 か所、`ENV_FILE_ALLOWED_KEYS`、`guard_env_boundary_keys()` の一覧、`resolve_asset_source()`・`ASSET_HASH_TARGETS`・`stage_build_context()` の `compose.codex-plugins.yml`）、`lint.sh`（名指しの検査 4 行）、`test-build.sh`（`run_codex_host_plugins_launcher_tests()` と呼び出し、`stage_common_context()`）、`tests/test_codex_launch.py`（`HostPluginsTests` と偽 podman の `C3C_CODEX_PLUGINS_SOURCE`）、`tests/test_container_paths.py`、`tests/test-lint-compose-checks.sh`（override の並びを見る行）、`examples/c3c/env.example`
- Test: `tests/test_c3c_config.py`（新しいクラス `RemovedHostPluginsTests`。同じファイルの `copilot-version.txt` の残存検査の試験が手本）
- 文書: README「環境変数」の表の行（`test-build.sh` の E7 が `ENV_FILE_ALLOWED_KEYS` との一致を見る）、「Codex CLI を対話で使う」節の中の「ホストの Codex plugin を使う」、「変更後の確認」の該当行、新しい節 `### v21 からの移行（v22）`（`CODEX_HOST_PLUGINS` の行）。`docs/development-invariants.md` と `SECURITY-CLAIMS.md` C-4 の `CODEX_HOST_PLUGINS` の記述

**Interfaces:**
- Produces: `guard_removed_codex_host_plugins()`（引数なし。止める条件に当たれば `guard_fail` し、`--check` では 1 を返して続ける）。README の節 `v21 からの移行（v22）`

- [ ] **Step 1: 失敗する試験を書く**（`RemovedHostPluginsTests`。`LaunchCase` は `tests/test_c3c_launch.py` のもの）

| 試験 | 入力 | 確かめること |
| --- | --- | --- |
| `test_env_line_stops_launch_and_build` | `.c3c/env` に `CODEX_HOST_PLUGINS=1`。`c3c <dir>` と `c3c -b <dir>` | 終了コード 1、`assert_no_containers()`、stderr に上の表の 2 つの文字列 |
| `test_shell_env_stops_launch` | シェル環境に `CODEX_HOST_PLUGINS=1`（`.c3c/env` には無い） | 同上 |
| `test_check_reports_error_and_continues` | `.c3c/env` に `=1`。`c3c --check <dir>` | 終了コード 1、出力に同じ ERROR、その後ろに後続の診断（`IPv6 設定` の行）が出る |
| `test_empty_and_zero_do_not_stop` | `.c3c/env` の `CODEX_HOST_PLUGINS=` と `=0`、シェル環境の空文字と `0` | 終了コード 0、本起動 1 回。`.c3c/env` に行があるときは、許可リストに無いキーの今の WARNING にキー名が出る |
| `test_other_values_stop` | `.c3c/env` の `=true` と `="0"` | 終了コード 1 |
| `test_clean_is_not_blocked` | `.c3c/env` に `=1`。`c3c --clean <dir>` | 終了コード 0 |
| `test_plugins_override_is_never_passed` | 設定なしの `c3c <dir>` | 本起動の引数に `compose.codex-plugins.yml` が無い |

- [ ] **Step 2: 走らせて、失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_config.py -k RemovedHostPlugins -v`
Expected: 止める側の 4 件（`…stops_launch_and_build`、`…shell_env_stops_launch`、`…check_reports_error_and_continues`、`…other_values_stop`）が FAIL（今は override を足して起動するか、別の文面で止まる）。`test_empty_and_zero_do_not_stop` は WARNING の確認で FAIL（今は許可リストにあるキー）。`test_clean_is_not_blocked` と `test_plugins_override_is_never_passed` は今も通る

- [ ] **Step 3: `guard_removed_codex_host_plugins()` を入れ、共有の仕組みを消す**

見るのは `guard_legacy_env_keys()` と同じ 2 つ（シェル環境の値、`$ENV_FILE` の `^CODEX_HOST_PLUGINS=` の行）。行が `CODEX_HOST_PLUGINS=` か `CODEX_HOST_PLUGINS=0` ちょうどなら止めない。それ以外の値は止める。Files の一覧のとおり、関数・キー・override・lint と試験の名指しを消す。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_config.py -v && ./lint.sh && ./test-build.sh --launcher-only`
Expected: すべて PASS、lint は終了コード 0・警告ゼロ。`git grep -nE 'CODEX_HOST_PLUGINS|codex-plugins|C3C_CODEX_PLUGINS' -- ':!docs/superpowers'` は、`guard_removed_codex_host_plugins()`、その試験、README の移行の節だけ

- [ ] **Step 5: Commit**（`refactor!: CODEX_HOST_PLUGINS（ホストの Codex plugin の共有）を外す`）

### Task 2: CLI の選択の記憶と初回選択を外す

**Files:**
- Delete: `agent-preference.py`、`tests/test_agent_preference.py`
- Modify: `c3c`（`AGENT_RESELECT_HINT`、`AGENT_PREFERENCE_HELPER`、`freeze_agent_preference_key()`、`select_c3c_agent()`、`prompt_c3c_agent()`、`write_agent_preference()` と呼び出し、`usage()` の記憶の説明、`clean_all()`、`run_check_mode()`）、`test-build.sh`（記憶の helper の check の行と名指し）、`tests/test_c3c_launch.py`（`SelectionTests`・`SelectionDegradedTests`・`MemoryUpdateTests` を消す。fixture の `pref_dir`・`pref_key()`・`pref_file()`・`set_pref()`・`saved_agent()` を消し、それを使う試験を直す）、root `AGENTS.md`（一覧の `agent-preference.py`）
- Test: `tests/test_c3c_launch.py`
- 文書: README「c3c 入口（CLI の選択と記憶）」の記憶と初回選択の説明、「前提」の記憶のための Python 3、「変更後の確認」の該当行、移行の節の「CLI の選択の記憶」の行。`docs/development-invariants.md` の記憶の項

**Interfaces:**
- Produces: CLI を指定しない `c3c <dir>` は、端末と記憶によらず Claude を起動する（`c3c codex <dir>` は Task 4 までまだ動く）。`check_leftover_state()`（引数なし。`run_check_mode()` が入口の案内の直後に 1 回呼ぶ。置き場が `-e` か `-L` なら `[INFO]` を 1 行出す。戻り値は常に 0。Task 4 が 2 つ目の置き場を足す）

- [ ] **Step 1: 失敗する試験を書く**

| 試験 | 入力 | 確かめること |
| --- | --- | --- |
| `test_bare_launch_starts_claude_without_tty_or_prompt` | 端末なしの `c3c <dir>` | `assert_single_run(result, 'claude')`（今の helper）、stderr に `[1/2]` が無い、`<state>/agent-preferences` ができない |
| `test_launch_without_python3_and_without_gate_targets` | `NoPythonMixin`（残す）。`.claude` も `.mcp.json` も無いプロジェクト | 終了コード 0、stderr に `python3` が無い |
| `test_stale_codex_preference_is_ignored_silently`（Review Focus 4） | `<state>/agent-preferences/x.json` に `{"schema":1,"agent":"codex"}` を手で置く | Claude が起動する、ファイルが変わらない、stderr に `前回の選択` が無い |
| `test_check_reports_leftover_preferences_once` | 置き場あり / なし。`c3c --check`（引数なし）と `c3c --check <dir> <dir2>` | ありなら `[INFO] v22 で使わなくなった記録が残っています` と置き場のパスがちょうど 1 回。なしなら出ない。終了コードは置き場の有無で変わらない |
| `test_clean_all_removes_preferences_and_project_clean_keeps_them`（今の `test_clean_keeps_preferences_while_removing_approvals_and_ledger` を置き換える） | `c3c --clean <dir>` の後と `c3c --clean` の後 | 前者の後は置き場が残る。後者の後は置き場が無い |

- [ ] **Step 2: 走らせて、失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -v`
Expected: 新しい 5 件のうち、端末なしの起動（今は記憶が無いと 2）、`[INFO]`、全消しが FAIL

- [ ] **Step 3: 記憶と初回選択を消し、`check_leftover_state()` と `clean_all()` の削除を入れる**

`[INFO]` の文面には、v22 で使わなくなったこと、消してよいこと、置き場のパス、全消しの `c3c --clean` でも消えることを書く（設計「残った記録の扱い」）。置き場の中には入らない。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -v && ./lint.sh && ./test-build.sh --launcher-only`
Expected: すべて PASS。`git grep -nE 'agent-preference|agent_preference|AGENT_RESELECT|select_c3c_agent' -- ':!docs/superpowers'` は `check_leftover_state()` と `clean_all()` の置き場の名前、その試験、README の移行の節だけ

- [ ] **Step 5: Commit**（`refactor!: CLI の選択の記憶と初回選択を外す`）

### Task 3: 試験と検査の呼び出しを `c3c [オプション] <dir>` に書き換える

**Files:**
- Modify: `test-build.sh`（`c3c" claude` の 16 か所）、`tests/test_c3c_launch.py`、`tests/test_c3c_config.py`、`tests/test_claude_project_launch.py`、`tests/test_codex_launch.py`

**Interfaces:**
- Consumes: Task 2 の「CLI を指定しない `c3c <dir>` は Claude」

- [ ] **Step 1: 機械的に書き換える**

Claude を起動するためだけに `claude` のサブコマンドか `--agent claude` を付けている呼び出しから、その語を落とす（`run_c3c('claude', …)`、`run_entry(link, 'claude', …)`、`run_legacy('claude', …)`、`run_launcher('--agent', 'claude', …)`、`"${SCRIPT_DIR}/c3c" claude …`）。サブコマンドと `--agent` の解析そのものを確かめる試験（`ParserTests`、`ExplicitClaudeTests` など）と、Codex を起動する試験は、Task 4 で置き換えるので触れない。挙動は変えない。

- [ ] **Step 2: 通ることを確かめる**

Run: `./lint.sh && ./test-build.sh --launcher-only`
Expected: PASS。`git grep -nE 'c3c"? claude ' -- test-build.sh` は 0 件。`git grep -nE "'claude', (str|cwd|'--)|'--agent', 'claude'" -- tests` に残るのは、解析を確かめる試験だけ（残った行を報告に書く）

- [ ] **Step 3: Commit**（`test: 試験の呼び出しを c3c <dir> の形にする`）

### Task 4: launcher から Codex の対話起動を外し、旧い書き方を案内して止める

**Files:**
- Modify: `c3c`、`compose.yml`（`CC_AGENT` の行だけ）、`test-build.sh`（Codex の対話起動の check の行と名前、`tests/` のファイル名）
- Rename: `tests/test_codex_launch.py` → `tests/test_launch_preflight.py`（`tests/test_c3c_launch.py` と `tests/test_claude_project_launch.py` の import を直す）
- Test: `tests/test_c3c_launch.py`（新しいクラス `RemovedSyntaxTests`）、`tests/test_launch_preflight.py`、`tests/test_claude_project_launch.py`、`tests/test_c3c_config.py`、`tests/test_codex_entrypoint.py`（`ComposeContractTests` の 3 か所）
- 文書: README「使い方」の例と本文、「前提」の「Codex だけを使う場合」、「c3c 入口（CLI の選択と記憶）」を v22 の入口の説明に書き直す（題は `## c3c 入口`。目次とアンカーも）、`c3c claude …` の例のすべて（`--bypass` の 2 か所を含む）、「変更後の確認」の該当行、移行の節の入口の行。`docs/development-invariants.md` の `c3c` 入口・`CC_AGENT`・Codex の承認記録の項。`docs/firewall-refresh.md` の例

**Interfaces:**
- Consumes: Task 2 の `check_leftover_state()`
- Produces: `reject_removed_syntax <kind> [<word>]`（`kind` は `claude`・`codex`・`both`。`word` は最初の位置引数で止めたときの語。stderr に案内を出して `exit 2`）。`finalize_permission_mode()`（`finalize_agent()` の後継。`--bypass` から `CC_CLAUDE_PERMISSION_MODE` を決めて readonly にして export するだけ。呼ぶ位置は今と同じで、`.c3c/env` を読むより前）。`tests/test_launch_preflight.py` の `LaunchCase`・`reference_fingerprint`・`EMPTY_C3C_FINGERPRINT`・`IDENTITY_KEYS`（名前は今のまま）

- [ ] **Step 1: 失敗する試験を書く**（`RemovedSyntaxTests`）

どの行も、終了コード 2、stdout が空、`self.calls == []`、`snapshot(self.home)` と `snapshot(self.proj)` が前後で同じ（台帳・state・ビルドに書かない）ことを確かめる。

| 試験 | 入力 | 加えて確かめること |
| --- | --- | --- |
| `test_removed_forms_stop_in_every_mode` | `claude <dir>`、`codex <dir>`、`--agent claude <dir>`、`--agent=codex <dir>`、`--read-only <dir>` を、通常起動・`--check` を付けた形・`--clean` を付けた形で | 共通の 1 行目。`claude` の形は Claude の案内、`codex` と `--read-only` の形は Codex の案内 2 つ |
| `test_first_positional_names_the_directory_spelling` | `codex`、`claude`（cwd に同名のディレクトリを置く） | `./codex か -- codex`、`./claude か -- claude` |
| `test_agent_without_or_with_unknown_value_stops`（Review Focus 3） | `--agent`（末尾）、`--agent=`、`--agent gemini <dir>`、`--agent <dir>` | Claude の案内と Codex の案内の両方 |
| `test_legacy_symlink_gets_the_same_guidance`（Review Focus 2） | `run_legacy('claude', <dir>)` | 共通の 1 行目 |
| `test_help_and_removed_form_follow_argument_order` | `claude --help`、`--help claude` | 前者は 2 と案内、後者は 0 と usage（`self.calls == []` は両方） |

同じクラスに、止めない側も書く（終了コードと起動先を確かめる）。

| 試験 | 入力 | 確かめること |
| --- | --- | --- |
| `test_same_named_directories_are_directories` | `./codex`、`-- codex`、`-- claude`（cwd に同名のディレクトリ） | 終了コード 0、本起動の `CONTEXT` がそのディレクトリ |
| `test_second_positional_codex_is_a_directory`（Review Focus 1） | `--check <dir> codex`（cwd に `codex` ディレクトリ）、`<dir> codex` | 前者は 2 件を診断し、v22 の案内が無い。後者は 2 で「ディレクトリは 1 つだけ」、v22 の案内が無い |
| `test_shell_cc_agent_does_not_change_the_launch` | シェル環境に `CC_AGENT=codex` を置いた `c3c <dir>` | 終了コード 0、本起動 1 回、検査用コンテナ 0 回。`compose.yml` の該当行が `CC_AGENT: claude` ちょうど（`${` を含まない）。実 provider での解決は Step 5 の `test_shell_cc_agent_does_not_reach_compose` |
| `test_bypass_no_longer_depends_on_a_cli_choice` | `--bypass <dir>` | 本起動の `CC_CLAUDE_PERMISSION_MODE` が `bypass`。文面に `c3c claude --bypass` が無い |

`--help` の試験 `test_help_shows_c3c_syntax_per_entry_name` は、1 行目が `使い方: c3c [オプション] [<ディレクトリ>]` で、`--agent`・`--read-only`・サブコマンドの説明が無いことに直す。`CheckMigrationInfoTests.INFO` は上の表の文字列に直す。

- [ ] **Step 2: 走らせて、失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -k RemovedSyntax -v`
Expected: 止める側の 5 件と `test_shell_cc_agent_does_not_change_the_launch`（`compose.yml` の行の確認）・`test_bypass_no_longer_depends_on_a_cli_choice`（文面の確認）が FAIL

- [ ] **Step 3: 引数の解析を直す**

`parse_cli_args()` の `claude|codex)`・`--agent`・`--agent=*`・`--read-only)` を `reject_removed_syntax` の呼び出しにする（位置引数は「`POSITIONAL_ARGS` が空のときだけ」という今の規則のまま）。`set_agent_option()`、`C3C_SUBCOMMAND`、`AGENT`・`AGENT_SET`・`READ_ONLY`・`READ_ONLY_SET`、併用の検査、`--bypass` の「Claude 専用」の検査を消す。`finalize_agent()` を `finalize_permission_mode()` にする。`usage()` を設計「v22 の入口」の形に書き直す。

- [ ] **Step 4: Codex の対話起動の経路を消す**

設計「外すもの」の `c3c` の節のうち、Task 1・2 で済んでいない分: `guard_codex_agent()`、`guard_codex_image_support()`、`CODEX_AUDIT_PROTOCOL_*`、`codex_record_content()`、`validate_codex_record_file()`、`write_codex_record()`、`run_codex_preflight()`、`cleanup_codex_preflight()`、`check_codex_approval()`、`CODEX_APPROVAL_DIR`・`CODEX_APPROVAL_RECORD` の算出と作成と `chmod`、`CODEX_MCP_APPROVAL_FILE`、`CC_CODEX_START_MODE`・`CC_CODEX_READ_ONLY`、`clean_project()` の Codex の承認記録の削除、`check_one_project()` の Codex の診断と「Codex 経路では使用しない」の分岐。`[[ "$AGENT" == claude ]]` の分岐は Claude の側だけを残す（順序は変えない）。`check_leftover_state()` に `<state>/mcp-approvals/codex` を足し、`run_check_mode()` の入口の案内を v22 の文にする。`compose.yml` の `CC_AGENT` を `claude` の固定値にする。

`codex-mcp-audit.py` の名前は、ビルドの配線（`resolve_asset_source()`・`ASSET_HASH_TARGETS`・`stage_build_context()`）に残る。Task 5 で消す。

- [ ] **Step 5: 共用の試験の部品を移し、Codex の対話起動の試験を消す**

- `git mv tests/test_codex_launch.py tests/test_launch_preflight.py`。`ParserTests`・`ExplicitClaudeTests`・`CodexStaticGuardTests`・`ImageLabelTests`・`PreflightTests`・`ApprovalTests`・`CheckAndCleanTests` を消す。`LaunchCase` から `approve()` と Codex の記録の fixture を消す。偽 podman は、検査用コンテナの応答を常に `state['claude_preflight']` から取り、記録する環境変数から `CC_AGENT`・`CC_CODEX_*`・`CODEX_MCP_APPROVAL_FILE` を外す（`tests/test_c3c_launch.py` の偽 podman も同じ）。`test_preflights_get_no_identity` は Claude のゲートの側だけを残し、`CC_AGENT` の確認を消す。
- `LaunchIdentityPreflightTests` は残し、Codex の検査用コンテナの代わりに Claude の project 設定ゲートの検査用コンテナを使う。`launch_codex()` を `launch_with_gate()` にする: プロジェクトに `.claude/settings.json`（`{"hooks": {}}`）を置き、`state` に `claude_label: '1'` と、対象 0 件の protocol（今の `test_preflights_get_no_identity` の後半と同じ形）を入れ、`c3c <dir>` を走らせ、**`len(self.preflight_calls()) == 1` を確かめてから**結果を返す（検査用コンテナが走らないと、途中で `.c3c` を変える仕掛けが発火しないまま通るため）。指紋を出す側の 2 つの試験（`…kept_when…`）は、仕掛けが作るファイルができたことも確かめる。Claude のゲートは `pin_run_image` の後・`prepare_launch_identity` の前に走る（Codex のときは `pin_run_image` の前だった）。期待値は今の値を写さず、走らせて確かめる。合わない試験が出たら、弱めずに止まって報告する。
- `tests/test_c3c_launch.py`: `ParserTests` のサブコマンド・`--agent`・`--read-only` の試験、`ImageLayoutGateTests`・`ClaudeManagedSettingsGateTests`・`ClaudeBypassTests`・`GitIdentityThroughLauncherTests`・`EntryResolutionTests` の Codex を起動する試験と `approve_codex()` を消す。`assert_single_run(result, context=None)` と `assert_run_dir()` は `CC_AGENT` を見ない形にする（launcher は渡さない。呼び出しの第 2 引数 `'claude'` を落とす）。`CheckMigrationInfoTests` に、`<state>/mcp-approvals/codex` の `[INFO]`（ありで 1 回、なしで出ない、終了コードを変えない）と、`c3c --clean <dir>` がその置き場を変えないことを足す。
- `tests/test_claude_project_launch.py`: `call['env']['CC_AGENT'] == 'claude'` の確認と、「CLI 選択記憶も python3 不在の WARNING を出す」のコメントの前提を直す。`tests/test_c3c_config.py`: `test_codex_guard_names_the_adopted_env_path` を消す（`guard_codex_agent()` の文面の試験）。
- `tests/test_codex_entrypoint.py` の `ComposeContractTests`: `test_codex_selection_resolves_to_run_or_preflight_only_when_explicit` を消す。`test_explicit_empty_or_unknown_values_are_not_defaulted_and_are_rejected` から `CC_AGENT` と `CC_CODEX_*` の 6 件を外す。`test_shell_cc_agent_does_not_reach_compose` を足す（`resolved({'CC_AGENT': 'codex'})['CC_AGENT'] == 'claude'`。podman が無いと skip になるので、skip は報告に `not run` と書く）。

- [ ] **Step 6: 通ることを確かめる**

Run: `./lint.sh && ./test-build.sh --launcher-only`
Expected: PASS。`git grep -nE 'CODEX_AUDIT_PROTOCOL|CODEX_MCP_APPROVAL|CODEX_APPROVAL_|guard_codex_agent|select_c3c_agent|AGENT_SET|READ_ONLY' -- c3c` は 0 件。`git grep -nE 'c3c (claude|codex)' -- README.md docs/firewall-refresh.md` は移行の節と旧い書き方の説明だけ

- [ ] **Step 7: Commit**（`feat!: 入口を c3c [オプション] [<ディレクトリ>] だけにし、Codex の対話起動を launcher から外す`）

### Task 5: コンテナ側から Codex の対話起動の経路を消す

**Files:**
- Delete: `codex-mcp-audit.py`、`tests/test_codex_mcp_audit.py`
- Modify: `entrypoint.sh`、`compose.yml`（`CC_CODEX_START_MODE`・`CC_CODEX_READ_ONLY` の行、`CODEX_MCP_APPROVAL_FILE` のマウント）、`compose.codex-preflight.yml`（`CC_CODEX_*` に触れるコメント）、`Dockerfile.claude`（`COPY codex-mcp-audit.py`・`chmod`・`LABEL io.c3c.codex-audit-protocol` とコメント）、`c3c`（`resolve_asset_source()`・`ASSET_HASH_TARGETS`・`stage_build_context()` の `codex-mcp-audit.py`）、`lint.sh`（`/etc/c3c/codex-mcp-approved.json` と `CC_CODEX_*` の検査）、`test-build.sh`（`stage_common_context()`、審査 helper の check の行、イメージの中の helper の起動の検査）、`project-images.py`（コメントの例に挙げた label 名を、残る label に替える）、`tests/test_network_timeouts.py` と `tests/test_c3c_config.py`（アセットの一覧の `codex-mcp-audit.py` と、その中身を読む 1 行）
- Rename: `tests/test_codex_entrypoint.py` → `tests/test_entrypoint.py`（`tests/test_claude_project_entrypoint.py` の import、`test-build.sh` の check の行、README「変更後の確認」の名指しを直す）
- Test: `tests/test_entrypoint.py`、`tests/test_codex_launcher.py`、`tests/test_container_paths.py`、`tests/test-lint-compose-checks.sh`、`tests/test_launch_preflight.py`（`LaunchCase.setUp` の同梱の確認から `codex-mcp-audit.py`）
- 文書: README「変更後の確認」の `entrypoint.sh` の Codex 本起動の引数・Codex の経路の PATH の行。`docs/development-invariants.md` の `codex-mcp-audit.py`、Codex の経路の PATH、`CC_CODEX_*` の項（起動口・同梱 bubblewrap・要件ファイルの項は残す）

**Interfaces:**
- Consumes: Task 4 の「`compose.yml` の `CC_AGENT` は固定値」
- Produces: `EntrypointCase.run_entrypoint(agent=None, tty_answer=None, claude_mode=None, permission_mode=None)`（`mode` と `read_only` の位置引数を消す。呼び出しはすべてキーワードか 1 引数に直す）

- [ ] **Step 1: 失敗する試験を書く**（`tests/test_entrypoint.py` に移した後のファイルで）

| 試験 | 入力 | 確かめること |
| --- | --- | --- |
| `AgentValidationTests.test_anything_but_claude_stops_before_firewall` | `CC_AGENT` が `codex`、空文字、`gemini` | 終了コード 1、stderr に `CC_AGENT`、記録が空（`sudo` も `claude` も呼ばれない） |
| `AgentValidationTests.test_unset_agent_runs_claude` | `CC_AGENT` を渡さない | `claude --permission-mode auto` が呼ばれる |
| `SecretIsolationTests.test_secrets_cannot_replace_fixed_values_but_general_secrets_pass` | `secrets/export/` に `HOME`・`PATH`・`CLAUDE_CONFIG_DIR`・`MCP_TOKEN` | Claude に渡る `HOME`・`PATH`・`CLAUDE_CONFIG_DIR` は変わらず、`MCP_TOKEN` は渡る。前の 3 つに「既に環境変数に設定されています」の WARNING |
| `ComposeContractTests`（`KEYS` から `CC_CODEX_*` を外す） | 実 provider の `config` | 環境変数に `CC_CODEX_START_MODE`・`CC_CODEX_READ_ONLY` が無い。`/etc/c3c/codex-mcp-approved.json` のマウントが無い |
| `tests/test_codex_launcher.py` の `test_fixed_values_match_dockerfile`（`test_fixed_values_match_entrypoint` を置き換える） | `codex-launcher.sh` と `Dockerfile.claude` | 起動口の同梱 bubblewrap のディレクトリが、`Dockerfile.claude` の `# >>> c3c codex-bwrap` の区間がリンクを置くディレクトリと同じ |

`PreflightTests`、`RunTests`、`BundledBwrapPathTests` の Codex を起動する試験、`approve_from_preflight()`、Codex CLI の dummy と審査の fixture を消す。`test_claude_path_is_unchanged_and_does_not_need_bundled_bwrap` は残す。`tests/test-lint-compose-checks.sh` の `:ro` の検査の fixture は、残る `:ro` のマウント（Claude の project 設定の承認記録 `/etc/c3c/claude-project-approved.json`）に替える（検査の関数そのものは残す）。

- [ ] **Step 2: 走らせて、失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_entrypoint.py -v`
Expected: `codex` で止まる試験が FAIL（今は Codex の経路に入る）、`ComposeContractTests` の 2 件が FAIL

- [ ] **Step 3: `entrypoint.sh` の Codex の経路を消す**

冒頭の `case` は `claude` だけを通し、ほかは今と同じ位置（firewall より前）で止める。`CODEX_START_MODE`・`CODEX_READ_ONLY`、Codex の経路の `CODEX_HOME`・`CODEX_CLI`・`CODEX_BWRAP_DIR`・PATH、審査と `exec codex` を消す。`[ "$CC_AGENT" = claude ]` の条件は外して中身を残す（順序は変えない）。コメントの「Codex の preflight と同じく」などの言及も直す。

- [ ] **Step 4: 審査 helper とビルドの配線、`compose.yml` の残りを消す**

- [ ] **Step 5: 通ることを確かめる**

Run: `./lint.sh && ./test-build.sh --launcher-only && ./test-build.sh --validator-only && ./test-build.sh --build-only`
Expected: PASS。`--build-only` を実行できない環境なら、理由とともに `not run` と書き、Task 8 で実行できる環境に回す。`git grep -nE 'codex-mcp-audit|codex-mcp-approved|codex-audit-protocol|CC_CODEX_' -- ':!docs/superpowers' ':!docs/codex-proc-investigation.md'` は 0 件（`SECURITY-CLAIMS.md` に残る分は Task 7）

- [ ] **Step 6: Commit**（`refactor!: コンテナ側から Codex の対話起動の経路と起動時 MCP 審査を外す`）

### Task 6: 検査用コンテナの override を `compose.preflight.yml` に改名する

**Files:**
- Rename: `compose.codex-preflight.yml` → `compose.preflight.yml`（コメントは Claude の project 設定ゲートだけの説明にする）
- Modify: `c3c`、`compose.yml`、`lint.sh`、`test-build.sh`、`tests/test_launch_preflight.py`（偽 podman の `is_preflight`）、`tests/test_c3c_launch.py`（偽 podman と `PREFLIGHT_OVERRIDE`）、`tests/test_c3c_config.py`、`tests/test_container_paths.py`、README、`docs/development-invariants.md`、`SECURITY-CLAIMS.md`（C-5）

- [ ] **Step 1: `git mv` して、参照を直す**
- [ ] **Step 2: 通ることを確かめる**

Run: `./lint.sh && ./test-build.sh --launcher-only`
Expected: PASS。`git grep -n 'compose\.codex-preflight' -- ':!docs/superpowers'` は 0 件

- [ ] **Step 3: Commit**（`refactor: 検査用コンテナの override を compose.preflight.yml に改名する`）

### Task 7: 文書の残り

**Files:**
- Modify: `README.md`、`SECURITY-CLAIMS.md`、`docs/development-invariants.md`、root `AGENTS.md`

- [ ] **Step 1: README**
  - 「Codex CLI を対話で使う」節を消す。同梱 bubblewrap と起動口（#145・#152）、専用 home、device-auth のログインの説明を「Codex CLI をセカンドオピニオンとして使う」節へ移す（`entrypoint.sh` の Codex の経路の記述は移さない。確かめていない動作を新しく主張しない）。目次とアンカーを直す。
  - 「旧コマンドからの移行」の表の移行後の列を v22 の書き方にする。`### v21 からの移行（v22）` を、設計「v22 の移行の節」の 6 行と 2 つの文がそろう形にする。
- [ ] **Step 2: `SECURITY-CLAIMS.md`**: 冒頭の説明。C-3 は見出しを残し、本文を「v22 で Codex の対話起動と起動時 MCP 審査を外した。v21 以前の本文はタグ v21.2.0 の同じファイルを参照」にする（欠番。番号を詰めない）。C-4 は専用 home（`CODEX_DIR`）の保証と限界だけにし、「Claude のセッションから `CODEX_DIR` を読み書きできる」を限界に書く。C-2・C-5 の「Codex 経路」の言及を直す。
- [ ] **Step 3: `docs/development-invariants.md` と root `AGENTS.md`**: 各 Task で直し残した項を、設計「文書」の節と突き合わせて直す。`AGENTS.md` の一覧から `codex-mcp-audit.py` を外す。
- [ ] **Step 4: 残りを grep で確かめる**

Run: `git grep -niE 'agent-preference|選択の記憶|codex-mcp-audit|codex-mcp-approved|CODEX_MCP_APPROVAL|codex-audit-protocol|CODEX_HOST_PLUGINS|compose\.codex-(plugins|preflight)|CC_CODEX_|select_c3c_agent|AGENT_RESELECT|Codex 経路|c3c (claude|codex)|--agent|--read-only' -- ':!docs/superpowers' ':!docs/codex-proc-investigation.md'`
Expected: 旧い書き方の案内と検査（`c3c` とその試験）、`guard_removed_codex_host_plugins()` とその試験、`check_leftover_state()` と `clean_all()`、README の移行の節と `c3c 入口` 節、C-3 の見出しだけ。残った行を 1 つずつ、残す理由と一緒に報告に書く

- [ ] **Step 5: `./lint.sh`（Markdown のアンカーの検査を含む）が通ることを確かめて Commit**（`docs: v22 の入口と移行、保証文を直す`）

### Task 8: 検証、PR 前の二重レビュー、PR

- [ ] **Step 1: 全体の検証**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh`、`./test-build.sh --launcher-only`、`./test-build.sh --validator-only`、`./test-build.sh --build-only`、README「変更後の確認」節が今回の変更箇所に求める残りの検証
Expected: すべて通る。実行できないもの（Compose の実解決の skip、`--build-only`、実機）は、理由とともに `not run` と書く。設計「検証」の試験の一覧を 1 行ずつ、対応する試験の名前と突き合わせる

- [ ] **Step 2: 使い捨てのプロジェクトで実機を確かめる**（設計「検証」の実機の決まりを守る）

`-b` で作り直したイメージで Claude が起動すること、旧い書き方の案内が端末で読めること、`--check` が `CODEX_HOST_PLUGINS=1` の ERROR を出すこと。作り直していない v21 のイメージでの起動と、`codex exec` のセカンドオピニオンは、承認者の協力が要るなら Task 9 に回して `not run` と書く。

- [ ] **Step 3: PR 前の二重レビュー**（区分が境界のため）

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

Claude 側は `claude-review` skill、Codex 側は `codex-review` skill（`codex-review.sh --provider openai -m gpt-6.2-sol`）の手順で、作成に関わっていないセッションを起動する。Critical と Important を直し、確認限定巡を終える。レビューの全文は、ホストのパスを外してから PR コメントにする。

- [ ] **Step 4: PR を作る**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（レビューの指摘を直した後の版で、Step 1 の検証をやり直す）
**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch

push は承認者に確かめてから行う。PR 本文に、判定、未対応の Minor、`not run` の検証と理由、SemVer の判定（MAJOR、v22.0.0 の見込み）を書き、末尾に `— <実際のモデル名> (c3c)` と署名する。PR 後のレビューとマージは、作成に関わっていない対話セッションが担う（handover で渡す）。

### Task 9: マージの後（保守者の手順とタグ）

進行役のセッションが、マージの後に行う。実装のサブエージェントには渡さない。

- [ ] **Step 1**: タグの前の実機確認（root `AGENTS.md`「利用側に移行作業が必要な変更は、タグ提案前に `--check` が検出できることを実機確認する」）: `--check` が、手元に残る記録の `[INFO]` 2 件と、`CODEX_HOST_PLUGINS=1` の ERROR を出す。作り直していない v21 のイメージで Claude が起動し、ドリフトの WARNING が出る。作り直したイメージの Claude のセッションから `codex exec` のセカンドオピニオンが動く。
- [ ] **Step 2**: `release-tag` skill の手順で、v22.0.0 のタグを根拠と一緒に提案する（作成は承認者の承認の後）。
- [ ] **Step 3**: 保守者の手元の片付けを、承認者に 1 つずつ確かめながら行う: 手元の起動の手順書と進行中の計画に残る `c3c claude …`（ほかのプロジェクトへは個人運用の Issue で知らせる）、各プロジェクトのイメージの `-b`、コンテナの中のセッションの Codex のレビューの照合と認定のやり直し、手元の記録の削除。
- [ ] **Step 4**: 段階計画（`specs/2026-09-20-c3c-incremental-design.md`）と Issue #232 の扱いを承認者に聞く（設計「ゴールでないもの」）。

---

区分: 境界（セキュリティ境界の仕組み〈起動時の審査、`CC_AGENT` の固定、fail-closed の検査〉と保証文を変える。計画・PR 前・PR 後の 3 段階で二重レビュー）

推奨実装: Opus（判定順の 3。試験の付け替えに判断が残る。セキュリティ境界を含むので Sonnet でなく Opus。実行方法は executing-plans を推す。Task が同じ試験の部品と `c3c` の同じ関数を順に変えるので、Task ごとに新しいサブエージェントへ分ける利点が小さい）

