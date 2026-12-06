# Claude を bypass mode で起動する opt-in Implementation Plan（#278）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `c3c claude --bypass` と明示したときだけ、コンテナの Claude を `--permission-mode bypassPermissions` で起動する。既定は今の `--permission-mode auto` のまま。

**Architecture:** Codex の `--read-only`（`CC_CODEX_READ_ONLY`）と同じ型にする。launcher が CLI 引数だけから `CC_CLAUDE_PERMISSION_MODE=auto|bypass` を決めて export し、compose が渡し、`entrypoint.sh` が enum として検証して `exec` の argv を選ぶ。旧イメージは label が無いので、`--bypass` のときだけ起動前に止める（`check_claude_managed_settings()` と同じ型）。

**Tech Stack:** bash（`c3c`、`entrypoint.sh`）、Compose（`compose.yml`）、Dockerfile、Python unittest（`tests/`）。

**Spec:** `docs/superpowers/specs/2026-12-06-claude-bypass-optin-design.md`（commit 0848185、jj1xgo が承認）

**作業場所:** c3c の checkout の隣の worktree `c3c-bypass`（ブランチ `claude-bypass-optin`。以下「worktree」）。普段の c3c の checkout は切り替えない（ほかのプロジェクトの起動に使うため）。実機の確かめも、worktree の `./c3c` を直接呼ぶ。以下のコマンドはすべて worktree の root で実行する。

**commit の範囲:** この計画の承認は、このブランチの commit を含む（push と PR は Task 5 で jj1xgo に確かめる）。root `AGENTS.md` は「挙動を変えたら README.md の該当節も同じコミットで更新する」と定めるので、Task 1〜3 は commit せずに進め、Task 3 の終わりに挙動・試験・README・不変条件を 1 つの `feat:` commit にする。Task 4 の実測の結果で文を確定する変更だけは、別の `docs:` commit にしてよい。

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画なので、Task 1 の前に読み込む）

## Global Constraints

- 既定（`--bypass` 無し）の起動の argv は今と同じ `claude --permission-mode auto`。
- bypass の argv は `claude --permission-mode bypassPermissions`。ほかの分岐（旧フラグ `--dangerously-skip-permissions` への再試行など）は設けない。
- 値は launcher の CLI 引数だけから決める。`.c3c/env` の許可リスト（`ENV_FILE_ALLOWED_KEYS`）に加えない。シェルの環境の同名の変数は launcher が無条件に上書きする。
- 環境変数名 `CC_CLAUDE_PERMISSION_MODE`、値は `auto` / `bypass`。compose は `${CC_CLAUDE_PERMISSION_MODE-auto}`（`:-` にしない。明示した空文字を既定に化けさせず、entrypoint の拒否に届かせる）。
- label 名 `io.c3c.claude-permission-mode-support`、値 `"1"`。
- c3c は公式の初回の確認画面（bypass の責任の承諾）を抑えない（`--settings` で `skipDangerousModePermissionPrompt` を渡さない）。
- 文書は日本語（README「表記」節）。
- ファイルを編集したら、そのターンで `./lint.sh` を実行し、rc 0・警告ゼロを確かめる（試験を書いただけの赤の段階も含む）。
- 単独の試験の呼び方は README「変更後の確認」と同じ `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル名>' -v`（`tests/` は package でなく、`test_claude_project_launch.py` が `from test_codex_launch import LaunchCase` で同じフォルダを import するため、`python3 -m unittest tests.x` では止まる）。
- 実機の確かめで想定と違う結果が出たら、その場で直さずに止まり、観測（コマンドと出力）を添えて jj1xgo に報告する。
- SemVer は MINOR（新しい CLI 引数）。タグはこの計画では作らず、マージ後に提案だけする。

## Review Focus

1. **`.c3c/env` とシェルの環境からの注入**: `.c3c/env` に `CC_CLAUDE_PERMISSION_MODE=bypass`、シェルで `CC_CLAUDE_PERMISSION_MODE=bypass` と `BYPASS=1` を export しても、本起動にも検査用コンテナにも `auto` が渡ること（Task 2 の `test_env_and_shell_cannot_enable_bypass`）。
2. **記憶や初回選択で Codex になったときの `--bypass`**: 黙って無視せず、終了コード 2 で止まること（Task 2 の `test_bypass_requires_final_agent_claude`）。
3. **旧イメージ**: label の無い・値の違う・inspect が失敗するイメージで `--bypass` を付けたら、起動前に ERROR で止まること。`--bypass` を付けない起動は今どおり動くこと（Task 2 の `test_bypass_refuses_image_without_label`）。再ビルドしたイメージに label が実際に入ること（Task 2 の `test-build.sh` の検査と Task 4 Step 3）。
4. **Codex 経路に不正な値が来たとき**: Codex 経路は `CC_CLAUDE_PERMISSION_MODE` を参照しない（Claude 起動時の `CC_CODEX_START_MODE` と同じ扱い）。Codex の argv が変わらないこと（Task 1 の `test_codex_ignores_claude_permission_mode`）。
5. **bypass で消える確認**: 公式の permissions 文書によると、bypass では `.git` や `.claude` のような保護された場所への書き込みも確認なしで通る。`/workspace` はホストのフォルダなので、`/workspace/.git/hooks`（ホストで git を使ったときにホストの権限で動く）や `/workspace/.claude`（ホストの Claude Code がそのフォルダを trust していれば読む）への書き込みも、確認なしで通る。c3c は確認の画面を境界に数えていないので境界は変わらない。ただし、auto mode の分類器と保護パスの確認が実際に止めていたものが無くなることを README「セキュリティモデル」に書く（Task 3）。レビューでは、この説明が README の既存の限界（「ホストの Claude Code 設定の読み取り専用保護」の限界 (2)）と食い違わないかを確かめる。

---

### Task 1: entrypoint と compose で起動モードを受ける

**Files:**
- 先に読む: `docs/development-invariants.md` の entrypoint と compose の節（root `AGENTS.md` の求め）
- Modify: `entrypoint.sh`（冒頭の enum の一覧のコメント〈5 行付近〉、`CLAUDE_START_MODE` の検証の後、Claude 経路の `exec`〈今の `exec claude --permission-mode auto` の行〉とその上のコメント）
- Modify: `compose.yml`（`environment:` の `CC_CLAUDE_START_MODE` の次）
- Modify: `lint.sh`（`CC_CLAUDE_START_MODE` が compose の environment にあることを確かめる検査の隣）
- Test: `tests/test_codex_entrypoint.py`

**Interfaces:**
- Produces: コンテナ内の環境変数 `CC_CLAUDE_PERMISSION_MODE`（`auto` | `bypass`。未設定は `auto`）。Task 2 の launcher がこの値を export する。

- [ ] **Step 1: 失敗する試験を書く**（`tests/test_codex_entrypoint.py`）
  - `run_entrypoint()` に引数 `permission_mode=None` を足し、`None` でなければ `env['CC_CLAUDE_PERMISSION_MODE']` に入れる。
  - `ClaudePathTests.test_bypass_mode_uses_bypass_permissions_argv`: `run_entrypoint('claude', permission_mode='bypass')` で rc 0、`self.records[2] == 'claude --permission-mode bypassPermissions'`。
  - `ClaudePathTests.test_explicit_auto_keeps_auto_argv`: `permission_mode='auto'` で `self.records[2] == 'claude --permission-mode auto'`。
  - `ClaudePathTests.test_invalid_permission_mode_stops_before_firewall`: `''`・`'bypassPermissions'`・`'BYPASS'` の各値で rc 1、stderr に `CC_CLAUDE_PERMISSION_MODE が不正です` を含み、`self.records == []`（firewall の sudo も走らない）。
  - `ClaudePathTests.test_bypass_still_blocked_by_mcp_gate_without_tty`: 既存の `test_claude_gate_still_blocks_without_tty` と同じ `.mcp.json` を置き、`permission_mode='bypass'` でも同じく止まり、records に `claude ` で始まる行が無いこと。
  - Codex 側（既存の Codex の argv を見る試験のクラス）に `test_codex_ignores_claude_permission_mode`: `CC_CLAUDE_PERMISSION_MODE='garbage'` を渡した Codex の run が rc 0 で、渡さないときと同じ argv で起動すること。
  - `ComposeContractTests`: `KEYS` と `resolved()` の正規表現に `CC_CLAUDE_PERMISSION_MODE` を足す。`test_unset_defaults_reach_entrypoint_as_claude_run` の期待に `'CC_CLAUDE_PERMISSION_MODE': 'auto'` を足し、`run_entrypoint` に `permission_mode=values['CC_CLAUDE_PERMISSION_MODE']` を渡して `claude --permission-mode auto` の行まで照合する。`test_explicit_empty_or_unknown_values_are_not_defaulted_and_are_rejected` の `cases` に `'empty permission mode': ({'CC_AGENT': 'claude', 'CC_CLAUDE_PERMISSION_MODE': ''}, 'CC_CLAUDE_PERMISSION_MODE', '')` と `'unknown permission mode': ({'CC_AGENT': 'claude', 'CC_CLAUDE_PERMISSION_MODE': 'yes'}, 'CC_CLAUDE_PERMISSION_MODE', 'yes')` を足し、`run_entrypoint` の呼び出しに `permission_mode=values.get('CC_CLAUDE_PERMISSION_MODE')` を渡す。`test_codex_selection_resolves_to_run_or_preflight_only_when_explicit` の期待にも `'CC_CLAUDE_PERMISSION_MODE': 'auto'` を足す。
- [ ] **Step 2: 失敗を確かめる**
  Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_codex_entrypoint.py' -v; ./lint.sh`
  Expected: 新しい試験と、期待に新しいキーを足した既存の Compose の試験が FAIL（argv が auto のまま、compose の KEYS が合わない）。それ以外は PASS。lint は rc 0・警告ゼロ。
- [ ] **Step 3: 実装する**
  - `entrypoint.sh`: `CC_AGENT=claude` のときだけ、`case "${CC_CLAUDE_PERMISSION_MODE-auto}" in auto | bypass) …;; *) …; exit 1;; esac` で検証し、`CLAUDE_PERMISSION_MODE` に入れて `readonly` にする（`CLAUDE_START_MODE` の検証の隣。firewall の適用より前）。ERROR の文面: `ERROR: CC_CLAUDE_PERMISSION_MODE が不正です（auto または bypass）: '<値>'。起動を中止します`。Claude 経路の `exec` は `auto` → `exec claude --permission-mode auto`、`bypass` → `exec claude --permission-mode bypassPermissions`。上のコメントを「既定は auto。launcher の `--bypass` だけが bypassPermissions にする。旧フラグへの再試行や env による切替は設けない」に直す。冒頭の enum の一覧のコメントにも足す。
  - `compose.yml`: `CC_CLAUDE_PERMISSION_MODE: ${CC_CLAUDE_PERMISSION_MODE-auto}` を、`CC_CLAUDE_START_MODE` と同じ書き方のコメント付きで足す。
  - `lint.sh`: `CC_CLAUDE_START_MODE` の検査と同じ形で、`CC_CLAUDE_PERMISSION_MODE` が無ければ ERROR にする検査を足す。
- [ ] **Step 4: 通ることを確かめる**
  Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_codex_entrypoint.py' -v && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_ipv6_entrypoint.py' -v && ./lint.sh`
  Expected: 全 PASS（ホストには podman があるので ComposeContractTests も実行される）、`lint OK`、警告ゼロ。commit はしない（Task 3 の終わりにまとめる）。

### Task 2: launcher の `--bypass` と、旧イメージの検査

**Files:**
- 先に読む: `docs/development-invariants.md` の launcher（`c3c`）と `Dockerfile.claude` の label の節
- Modify: `c3c`（変数の初期化〈`READ_ONLY=0` の隣〉、ラベルの定数〈`CLAUDE_MANAGED_SETTINGS_LABEL` の隣〉、冒頭の「CLI 引数だけから決め」のコメント、`usage()`、`parse_cli_args()`、引数解析の後の早期の検査〈`--read-only` の早期検査の隣〉、`finalize_agent()`、`check_image_layout()` の末尾、新しい関数、通常起動の dispatch の `guard_image_layout` の直後）
- Modify: `Dockerfile.claude`（`LABEL io.c3c.claude-managed-settings="1"` の後）
- Modify: `test-build.sh`（実ビルドのモードの label の検査の並び。`check "Claude managed settings label" …` の行の次）
- Test: `tests/test_codex_launch.py`（`PODMAN` の fake と `LaunchCase`。`test_claude_project_launch.py` はここから import する）、`tests/test_c3c_launch.py`（自前の `PODMAN` の fake）、`tests/test_claude_project_launch.py`

**Interfaces:**
- Consumes: Task 1 の `CC_CLAUDE_PERMISSION_MODE`（`auto` | `bypass`）。
- Produces: `c3c` の変数 `BYPASS`（0|1）・`BYPASS_SET`、定数 `CLAUDE_PERMISSION_MODE_LABEL=io.c3c.claude-permission-mode-support`・`CLAUDE_PERMISSION_MODE_VERSION=1`、関数 `check_claude_permission_mode_support()`（引数なし。`check_image_layout()` が rc 0 で配置と managed settings を確かめた後に呼ぶ。`BYPASS` が 1 でなければ何もしない）。

- [ ] **Step 1: 失敗する試験を書く**
  - fake podman（`tests/test_c3c_launch.py` と `tests/test_codex_launch.py` の `PODMAN`）: `image inspect` の format に `io.c3c.claude-permission-mode-support` が含まれたら、`state.get('permission_mode_inspect_rc')` があればその rc で終わり、無ければ `state.get('permission_mode_support', '1')` を出す分岐を足す。記録する env のキーに `CC_CLAUDE_PERMISSION_MODE` を足す。
  - 以下、rc 2 を見る試験は、どれも stderr に固有の文面を含むことと、`不明なオプション` を含まないことも確かめる（実装前の `--bypass` は未知オプションの rc 2 になり、rc だけでは赤にならないため）。
  - `tests/test_c3c_launch.py` の `test_bypass_reaches_main_run`: `run_c3c('claude', '--bypass', proj)` が rc 0、本起動の env が `CC_CLAUDE_PERMISSION_MODE == 'bypass'`、stderr に `INFO: Claude を bypass mode` を含む。`run_c3c('claude', proj)` は `'auto'` で、その INFO を含まない。
  - `test_bypass_requires_final_agent_claude`（`test_read_only_requires_final_agent_codex` の裏返し）: `codex --bypass`、`--agent codex --bypass`（文面 `--bypass は Claude 専用です。`）、記憶が codex のときの `--bypass`、初回選択で 2（Codex）を選んだときの `--bypass`（文面 `--bypass は Claude 専用です（選ばれた CLI: codex）`）がどれも rc 2 で、本起動が無い。記憶が claude のときの `--bypass` は rc 0 で `bypass` が渡り、その後に同じプロジェクトを `--bypass` 無しで起動すると `auto` が渡る（フラグは記憶されない）。記憶が `claude` のときに `--bypass` で起動した後、記憶のファイルの中身が起動前と同じこと。
  - `test_bypass_option_errors`: `claude --bypass --bypass` は rc 2（文面 `--bypass は 1 回だけ指定してください。`）。`--bypass --clean <dir>`、`--bypass --clean`、`--check --clean-missing --bypass` は rc 2 で podman の呼び出しが無い（文面は clean 系との併用拒否のもの）。`codex --read-only --bypass` も rc 2（文面 `--bypass は Claude 専用です。`）。
  - `test_bypass_refuses_image_without_label`: `state['permission_mode_support']` を `''` と `'2'` に、また `state['permission_mode_inspect_rc'] = 125` にした各場合で、`claude --bypass` は rc ≠ 0、本起動が無く、stderr に `io.c3c.claude-permission-mode-support`（inspect の失敗では `対応を確認できません`）と `-b で再ビルド` を含む。同じ状態で `--bypass` 無しの `claude` は rc 0。`claude -b --bypass` は label を検査せず rc 0。`--check --bypass <dir>` は `結果: FAIL` と label 名を出す。label が `1` のときの `--check --bypass <dir>` は `[OK]   Claude bypass mode: io.c3c.claude-permission-mode-support=1` の行を出し、`--check <dir>`（`--bypass` 無し）はその行を出さない。
  - `test_bypass_launch_does_not_add_image_exists_calls`: `claude --bypass` の起動の `podman image exists` の回数が `IMAGE_EXISTS_CALLS_CLAUDE_LAUNCH`（3）のまま（label の検査は `check_image_layout()` の中で、`image exists` を呼び直さない）。
  - `test_help_documents_bypass`: `--help` の出力に `--bypass` と `Claude 専用` が含まれる。
  - `tests/test_claude_project_launch.py` の `test_env_file_cannot_set_claude_gate_variables` の隣に `test_env_and_shell_cannot_enable_bypass`: `.c3c/env` に `CC_CLAUDE_PERMISSION_MODE=bypass`、シェルの環境に `CC_CLAUDE_PERMISSION_MODE=bypass` と `BYPASS=1` を入れて（`--bypass` 無しで）起動し、検査用コンテナと本起動の両方に `auto` が渡り、stderr に許可リスト外のキーの警告（`CC_CLAUDE_PERMISSION_MODE` を含む）が出ること。
- [ ] **Step 2: 失敗を確かめる**
  Run: `for f in test_c3c_launch.py test_codex_launch.py test_claude_project_launch.py; do PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "$f" -v; done; ./lint.sh`
  Expected: 新しい試験が FAIL（未知オプション `--bypass` など）。既存の試験は PASS。lint は rc 0・警告ゼロ。
- [ ] **Step 3: 実装する**
  - `parse_cli_args()`: `--bypass` を `--read-only` と同じ形で足す（2 回目は `ERROR: --bypass は 1 回だけ指定してください。` で exit 2）。
  - 早期の検査（`--read-only` の早期検査の隣）: `BYPASS=1` で明示の agent が codex なら `ERROR: --bypass は Claude 専用です。c3c claude --bypass のように指定してください。` で exit 2。`BYPASS=1` で `CLEAN=1` か `CLEAN_MISSING=1` なら `ERROR: --bypass は --clean / --clean-missing と併用できません。` で exit 2（`--agent` と clean 系の併用拒否と同じ位置）。
  - `finalize_agent()`: `BYPASS=1` で最終の `AGENT` が claude でなければ `ERROR: --bypass は Claude 専用です（選ばれた CLI: $AGENT）。c3c claude --bypass のように指定してください。` で exit 2。`CC_CLAUDE_PERMISSION_MODE` を `BYPASS` から `bypass` / `auto` に決め、`readonly` と `export` に加える（`CC_CODEX_READ_ONLY` と同じ並び）。`BYPASS` も `readonly` にする。
  - `check_claude_permission_mode_support()`: `check_claude_managed_settings()` と同じ型。`[[ $BYPASS -eq 1 ]] || return 0`。label を `podman image inspect` で読み、inspect の失敗は `ERROR: イメージ $IMAGE_NAME を inspect できないため、--bypass への対応を確認できません。起動を中止します。` で `guard_fail`。値が `1` でなければ `ERROR: イメージ $IMAGE_NAME は --bypass に対応していません（label $CLAUDE_PERMISSION_MODE_LABEL=${v:-なし}、必要な値 $CLAUDE_PERMISSION_MODE_VERSION）。-b で再ビルドしてください（#278）。起動を中止します。` で `guard_fail`。`CHECK_MODE=1` なら `[OK]   Claude bypass mode: $CLAUDE_PERMISSION_MODE_LABEL=$v`。`check_image_layout()` の `check_claude_managed_settings || return 1` の次で呼ぶ。そのため `--check` で managed settings が FAIL したときは bypass の行は出ない（先の FAIL で足りるので、これでよい）。`-b` の通常起動を見ないのは `guard_image_layout()` の既存の分岐が担う。
  - 通常起動の dispatch で、`guard_image_layout` の直後に、`BYPASS=1` なら `INFO: Claude を bypass mode（--permission-mode bypassPermissions）で起動します。` を stderr に出す。
  - `usage()`: `--read-only` の隣に `--bypass  Claude 専用。Claude を bypass mode（--permission-mode bypassPermissions）で起動する。既定は auto mode。最終的に選ばれた CLI が Codex なら終了コード 2。CLI 選択の記憶には残さない` を足す。
  - 冒頭のコメント（「CLI 引数だけから決め」）に `--bypass` も同じ扱いであることを足す。
  - `Dockerfile.claude`: `LABEL io.c3c.claude-permission-mode-support="1"` を、`LABEL io.c3c.claude-managed-settings="1"` の後に、何の label かのコメント（launcher の `check_claude_permission_mode_support()` が `--bypass` のときだけ見る、#278）付きで足す。
  - `test-build.sh`: `check "Claude managed settings label" …` の次に、同じ形で `check "Claude bypass 対応 label" … io.c3c.claude-permission-mode-support … = 1` を足す。
- [ ] **Step 4: 通ることを確かめる**
  Run: `for f in test_c3c_launch.py test_codex_launch.py test_claude_project_launch.py test_codex_entrypoint.py; do PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "$f" -v || break; done && ./test-build.sh --launcher-only && ./lint.sh`
  Expected: 全 PASS、`lint OK`、警告ゼロ。commit はしない。

### Task 3: 不変条件と README、commit

**Files:**
- Modify: `docs/development-invariants.md`（下の各行）
- Modify: `README.md`（「使い方」のオプション、「`entrypoint.sh`」の説明、「セキュリティモデル」、「変更後の確認」）
- 確かめる: `SECURITY-CLAIMS.md` に auto を前提にした主張が無いか（`grep -n "permission-mode\|auto mode\|dangerously" SECURITY-CLAIMS.md`）。あれば同じ commit で直す。

行番号は今の main（cf2fa4b）のもの。ずれていたら、引いた文で探す。

- [ ] **Step 1: 不変条件を書き直す**（`docs/development-invariants.md`）
  - 34 行（Codex 経路の `AGENT`/`READ_ONLY` を readonly にして export する項）と 35 行（parser の変数の一覧）: `BYPASS` を CLI 引数だけから決めて `readonly` にし、`CC_CLAUDE_PERMISSION_MODE` を `load_env_file()` より前に export する（許可リストへ加えない）ことを足す。
  - 80 行（`check_claude_managed_settings()` の項）の次に、`check_claude_permission_mode_support()` の項を足す: `--bypass` のときだけ、既存イメージの `io.c3c.claude-permission-mode-support` が `1` でなければ `guard_fail` で `-b` を案内する（inspect の失敗も止める）。`check_image_layout()` の rc 0 の分岐で配置と managed settings の照合の後にだけ呼び、`podman image exists` を呼び直さない。
  - 85 行（label と RUN の置き場の規則）: `LABEL io.c3c.claude-permission-mode-support` は `io.c3c.claude-managed-settings` の label の後に置くことを足す。
  - 95 行（起動引数の項）: 「Claude 経路の起動引数は、既定が `claude --permission-mode auto`、launcher の `--bypass`（CLI 引数だけ）を指定したときだけ `claude --permission-mode bypassPermissions`。値は `CC_CLAUDE_PERMISSION_MODE`（`auto`/`bypass`）で渡し、`.c3c/env` の許可リストに加えず、entrypoint が enum として検証する。旧フラグへ戻す分岐と、env による切替（`.c3c/env`・シェルの環境）は設けない」という内容にする（日付と前の経緯は残す）。
  - 100 行（Claude 経路の enum の検証）: `CC_CLAUDE_PERMISSION_MODE` は未設定のときだけ `auto`、空文字を含む `auto`/`bypass` 以外は firewall 適用前に停止する、を足す。
  - 157 行（セキュリティモデルの段落）: `--bypass` のときは `bypassPermissions` で動き、確認プロンプトは出ないが、境界の扱いは変わらない、を 1 文足す。
- [ ] **Step 2: README を直す**
  - 「使い方」とオプションの一覧: `c3c claude --bypass [<dir>]`、Claude 専用、記憶に残らない、`.c3c/env` やシェルの環境では指定できない、旧イメージでは `-b` が要る、を書く（`--help` の文と揃える）。
  - 「`entrypoint.sh`」の説明（`claude --permission-mode auto` を起動する、の文）: 既定 auto と `--bypass` の場合に分けて書き、`CC_CLAUDE_PERMISSION_MODE` の不正値は firewall の前に止まることを足す。
  - 「セキュリティモデル」: 冒頭の「Claude は `--permission-mode auto`（Claude Code の auto mode）で起動する」の段落を、既定と `--bypass` に分けて書き直す。「MCP サーバーの承認プロンプトを壁に数えない」の段落の「現在の既定 `--permission-mode auto` 下の挙動は未計測」も、bypass の場合を含めて書き直す（bypass でも未計測で、いずれにせよ壁に数えない）。そのうえで次の 4 点を書く。(a) bypass にしてもコンテナ境界（firewall、capability の剥奪、`:ro` マウント、MCP の事前審査、project 設定ゲート）は変わらない。c3c は確認の画面を境界に数えていないため。(b) ただし、auto mode の分類器と保護パスの確認が実際に止めていたものは無くなる。公式の permissions 文書のとおり、`/workspace/.git`・`/workspace/.claude` への書き込みも確認なしで通る。`/workspace` はホストのフォルダなので、`.git/hooks` に書かれたものはホストで git を使ったときにホストの権限で動き、`/workspace/.claude` はホストの Claude Code がそのフォルダを trust していれば読む（既存の限界 (2) を参照させる）。この項は実測せず、公式文書の確認日（2026-12-06）を書く。(c) deny 規則と ask 規則は bypass でも効く（公式 permission-modes 文書、2026-12-06 確認）。managed settings の `/cd` の deny と hook の ask の実測の結果は Task 4 で書き足す（ここでは「Task 4 で確かめる」の仮の文を置かず、実測の後に書く）。(d) 初回の確認画面: 承諾は `~/.claude/settings.json` の `skipDangerousModePermissionPrompt` に記録され、コンテナはホストのこのファイルを `:ro` で読むので、ホストで承諾済みなら画面は出ない。未承諾のときにコンテナの中で承諾が記録できるかは、Task 4 で確かめられたときだけ書き、確かめられなければ「未計測。ホストで一度 `claude --permission-mode bypassPermissions` を起動して承諾しておくことを勧める」と書く。
  - 「変更後の確認」: `entrypoint.sh` の Claude 起動引数の項を、`--bypass` の場合の実 argv と表示の確認、`-b` なしの `--bypass` が再ビルド後のイメージで label の検査を通ること、旧イメージで `--bypass` が止まることの確認を含む形に直す。
- [ ] **Step 3: 確かめる**: `./lint.sh`（Markdown のアンカー検査を含む）で rc 0・警告ゼロ。`./c3c --help` の文と README の文が食い違わないことを目で確かめる。Task 1・2 の Step 4 の試験を、もう一度すべて通す。
- [ ] **Step 4: commit**: `git add entrypoint.sh compose.yml lint.sh c3c Dockerfile.claude test-build.sh tests/ README.md docs/development-invariants.md && git commit -m "feat: c3c claude --bypass で Claude を bypass mode で起動する（#278）"`（SECURITY-CLAIMS.md を変えたら add に足す。メッセージの末尾に attribution の 2 行）。

### Task 4: 実機で確かめる

worktree の `./c3c` で、テスト用の小さなプロジェクト（scratchpad に `git init` した空のフォルダ。以下 `<dir>`）を使う。画面を見る手順は jj1xgo に頼み、結果を記録する。確かめられなかったものは `not run` と理由を書く。想定と違う結果が出たら止まって報告する（Global Constraints）。各結果に Claude Code の版（コンテナの中の `claude --version`）を添える。

- [ ] **Step 1: 旧イメージ**: 普段の c3c の checkout に新しい label が無いことを `grep -c claude-permission-mode-support <checkout>/Dockerfile.claude`（0）で確かめ、その HEAD の SHA を記録する。その checkout の `c3c -b claude <dir>` でイメージを作り、すぐ終了する（イメージ名はプロジェクトのパスで決まるので、worktree の c3c も同じイメージを使う）。そのうえで worktree の `./c3c claude --bypass <dir>` が label の ERROR で止まり、`./c3c --check <dir>` と `--bypass` 無しの `./c3c claude <dir>` がドリフトの WARNING を出す（後者は起動するので、すぐ終了する）。
- [ ] **Step 2: 再ビルド**: `./c3c -b claude --bypass <dir>` で起動する。別の端末で `podman top <container> pid,args` を取り、`claude --permission-mode bypassPermissions` が出ること。画面の permission mode の表示が bypass であること（jj1xgo が見る）。
- [ ] **Step 3: 再ビルド後の label**: いったん終了し、`-b` なしの `./c3c claude --bypass <dir>` が label の検査を通って起動し（argv は Step 2 と同じ）、`./c3c --check --bypass <dir>` が `[OK]   Claude bypass mode:` を出すこと。
- [ ] **Step 4: 既定**: `./c3c claude <dir>` で argv が `claude --permission-mode auto`。画面の表示は auto（Manual なら、auto が使えなかった理由を記録する）。
- [ ] **Step 5: 注入**: `<dir>/.c3c/env` に `CC_CLAUDE_PERMISSION_MODE=bypass` を書き、シェルでも `CC_CLAUDE_PERMISSION_MODE=bypass` と `BYPASS=1` を export して `--bypass` 無しで起動し、argv が auto のまま。書いた行は後で消す。
- [ ] **Step 6: ゲート**: `--bypass` で、未承認の `.mcp.json` の stdio サーバー、未承認の `.claude/settings.json` を置いたとき、それぞれ起動の前に確認になる（承認せずに止める）。
- [ ] **Step 7: deny・ask・root**: bypass のセッションで次を見る。(a) 実在するテスト用のディレクトリ（`<dir>` の中に作る）を移動先にして `/cd <そのディレクトリ>` を打ち、managed settings の `Cd` の deny による拒否のメッセージを写す。(b) ホストの user scope の hook のうち、PreToolUse で `ask` を返すもの（jj1xgo の環境では pattern kill を確認する hook。実在しないプロセス名を指定する）が当たる Bash の呼び出しを Claude に頼み、その hook の理由が表示された確認が出ること。(c) `podman exec <container> id -u` が 1000 で、セッションが起動していること（root と sudo の制限に当たらない）。
- [ ] **Step 8: 初回の確認画面**: (a) ホストで承諾済み（今のホストの `~/.claude/settings.json` に `skipDangerousModePermissionPrompt: true`）のとき、Step 2 の起動で画面が出なかったこと。(b) 未承諾のとき: 承諾フラグの無い、認証済みの検証用の Claude 設定（c3c の `CLAUDE_CONFIG_DIR` の基点として渡せるもの）を jj1xgo が用意できるときだけ、通常の `./c3c claude --bypass <dir>` の経路（本物の `:ro` マウント）で、画面が出るか、承諾したときに書き込みの失敗で止まるか・続くかを見る。用意できなければ `not run（承諾フラグの無い認証済みの設定を用意できない）` とし、Task 3 (d) の「未計測」の文のままにする（`chmod 444` などの代わりの再現はしない。親ディレクトリが書けると `:ro` を再現できないため）。
- [ ] **Step 9: README の実測の文を書く**: Step 7 の結果で Task 3 (c) に `/cd` と hook の ask の実測（版と日付付き）を、Step 8 (b) を確かめられたなら (d) にその結果を書く。既存の `/cd` の節の制約（server-managed settings がある環境、古い CLI）は残す。`./lint.sh` の後に commit する（`docs: --bypass の実測の結果を README に書く（#278）`）。

### Task 5: 完了の確認と PR

- [ ] **Step 1: 実装完了時の二重レビューを起動する**（区分が境界のため）: `claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）→ `codex-review` skill（`~/.agents/skills/codex-review/SKILL.md`）の順で、続けて background で起動し、`origin/main` からの差分を見せる。
- [ ] **Step 1b: レビュー結果を受け取って反映する**

  **REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

  初回は Critical・Important の当否も付ける。Critical・Important を直して commit し、確認限定巡を終える。初回の結果は `~/.agents/skills/review-data/SKILL.md` の手順で表に書く。
- [ ] **Step 2: 完了の確認と取り込みの準備**（Step 1 の修正の後の最新の差分で行う）

  **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

  `./lint.sh`、`./test-build.sh --launcher-only`、`./test-build.sh --build-only`（label の検査を含む）、README「変更後の確認」節が `entrypoint.sh`・`c3c`・`compose.yml`・`Dockerfile.claude` の変更に求める検証を実行し、結果を記録する（実行できないものは `not run` と理由）。finishing では「push して PR を作る」を選ぶ。
- [ ] **Step 3: PR**: push は jj1xgo に確かめてから行う。PR の本文の末尾に `— <実効モデル名> (c3c)` の署名と attribution を書き、`Closes #278`。Claude と Codex のレビューの全文を PR コメントに、判定と未対応の Minor を PR 本文に書く。
- [ ] **Step 4: 記録と引き継ぎ**: vault の台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に、計画と実装完了時のレビューの所要・見落とし・巡数・枠の残量を事実だけ書く。PR 後の二重レビューは、作成に関わっていない対話セッションに handover で渡す。マージ後に MINOR のタグを提案する（`release-tag` skill）。


### Task 6: `--bypass` の起動を、label を確かめたイメージの ID に固定する（PR 前レビューの Codex の Important、2026-12-06 追記）

Codex の PR 前レビュー（e608c26）の Important: label の検査はイメージの名前に対して行い、検査用コンテナと本起動は名前で起動し直すので、その間に同じプロジェクトを古い checkout の c3c で作り直すと、古い entrypoint で起動して黙って auto になる。jj1xgo が「この PR で直す」を選んだ（2026-12-06）。直した後は、PR 前の二重レビュー（Claude と Codex）を修正の差分でやり直し、Task 4 の実機の確かめのうち argv と label を取り直す。

**Files:**
- 先に読む: `docs/development-invariants.md` の固定 Compose override の項（39 行付近）と `check_claude_permission_mode_support()` の項
- Create: `compose.image-pin.yml`（`services.claude-auth-workspace.image: ${C3C_IMAGE_REF:?...}` だけ）
- Modify: `c3c`（`C3C_IMAGE_REF`・`RUN_IMAGE_PIN_ARGS` の無条件の初期化、新しい関数 `pin_claude_bypass_image()`、dispatch で Codex の分岐の後・project 設定ゲートの前に `BYPASS=1` なら呼ぶ、`run_claude_project_preflight()` と `run_main_compose()` の run に `"${RUN_IMAGE_PIN_ARGS[@]}"` を足す、`resolve_asset_source()` と `ASSET_HASH_TARGETS` に新しいファイル）
- Modify: `lint.sh`（`compose.image-pin.yml` を重ねた config で image が `C3C_IMAGE_REF` になることの検査）、`test-build.sh`（runner へ写す 2 か所の一覧）、`tests/test_container_paths.py`・`tests/test_c3c_config.py`（固定アセットの一覧）
- Modify: `docs/development-invariants.md`、`README.md`
- Test: `tests/test_c3c_launch.py`、`tests/test_codex_launch.py`（fake podman）、`tests/test_claude_project_launch.py`

**Interfaces:**
- `pin_claude_bypass_image()`: 引数なし。`podman image inspect --format '{{.Id}} {{index .Labels "io.c3c.claude-permission-mode-support"}}' "$IMAGE_NAME"` の 1 回で ID と label を取り、ID が 64 桁の小文字の 16 進でなければ、label が `1` でなければ、inspect が失敗したら ERROR で exit 1。通れば `C3C_IMAGE_REF=<ID>` を `readonly`・export し、`RUN_IMAGE_PIN_ARGS=(-f "$RUN_DIR/compose.image-pin.yml")` にする。`COMPOSE_OVERRIDE_ARGS` には入れない（build も同じ配列を使うため）。`podman image exists` を呼ばない。
- `C3C_IMAGE_REF` は launcher が冒頭で無条件に空にして export する（`.c3c/env` の許可リストに入れない）。

- [ ] **Step 1: 失敗する試験を書く**: fake podman に `{{.Id}}` を含む format の分岐（`state['image_id']`〈既定は 64 桁の固定値〉と `state.get('pinned_label', state.get('permission_mode_support', '1'))` を空白でつないで出す。`pin_inspect_rc` があればその rc）を、label の分岐より前に足し、記録する env に `C3C_IMAGE_REF` を足す。試験: (a) `--bypass` で、検査用コンテナ（`.claude/settings.json` あり）と本起動の両方の run の引数に `compose.image-pin.yml` があり、env の `C3C_IMAGE_REF` が `state['image_id']` と同じ。build の引数には無い。(b) 名前の label は `1` のまま、ID と一緒に読んだ label が `''` なら rc 1 で本起動が無い。ID が不正な形（`abc`）、inspect が失敗したときも rc 1。(c) `-b --bypass` で、ID の inspect が build の後にあり、本起動に `C3C_IMAGE_REF` が渡る。(d) `--bypass` なしでは、シェルの環境に `C3C_IMAGE_REF=evil` を入れても run の引数に `compose.image-pin.yml` が無く、env の `C3C_IMAGE_REF` は空。(e) `--bypass` の `podman image exists` の回数は 3 のまま。
- [ ] **Step 2: 失敗を確かめる**（Task 2 Step 2 と同じコマンドと `./lint.sh`）。
- [ ] **Step 3: 実装する**（Interfaces のとおり。ERROR の文面: inspect の失敗は `ERROR: イメージ $IMAGE_NAME を inspect できないため、起動するイメージを固定できません。起動を中止します。`、label の不一致は `ERROR: 起動するイメージ（ID ${id:0:12}）は --bypass に対応していません（label $CLAUDE_PERMISSION_MODE_LABEL=${v:-なし}）。-b で再ビルドしてください（#278）。起動を中止します。`、ID の形の誤りは `ERROR: イメージ $IMAGE_NAME の ID を読めません（'$id'）。起動を中止します。`）。不変条件の固定 override の項に `compose.image-pin.yml` は `COMPOSE_OVERRIDE_ARGS` に入れず `--bypass` の run の 2 か所だけに渡すことを、`check_claude_permission_mode_support()` の項に ID への固定を書く。README の `--bypass` の行と「変更後の確認」にも書く。
- [ ] **Step 4: 通ることを確かめる**: Task 2 Step 4 のコマンドに `test_c3c_config.py`・`test_container_paths.py`・`test_claude_project_entrypoint.py` を足して全 PASS、`./test-build.sh --launcher-only` PASS、`./lint.sh` OK。commit（`fix: --bypass の起動を label を確かめたイメージの ID に固定する（#278）`）。
- [ ] **Step 5: 実機で取り直す**: `-b --bypass` と `-b` なしの `--bypass` の argv（bypassPermissions）、`--bypass` なしの argv（auto）、`podman inspect <container> --format '{{.Image}}'` が固定した ID と同じこと。Task 4 Step 1 の「旧イメージで `--bypass` なしの起動がドリフトの WARNING を出す」は単独で取っていないので、取れなければ `not run` と書く。

---

## 承認の直後にすること（計画者）

計画を worktree の `docs/superpowers/plans/2026-12-06-claude-bypass-optin-278.md` に写し、レビューの生の出力（Codex は最終メッセージだけ、Claude は `.result`）と版 `plan-initial.md` を同じ名前のフォルダ（`docs/superpowers/plans/2026-12-06-claude-bypass-optin-278/`）に写して commit する。公開のリポジトリなので、写すときにホストの絶対パス（`/home/...`、`<一時パス>`）を `<一時パス>` や worktree の相対パスに置き換える。版と生の出力から掃除しきれなければ写さず、記録節の一時パスだけを残す（その記録節のパスも、公開側では `<一時パス>` にする）。

## 計画レビューの記録

- Self-Review: Task 4 Step 1 の旧イメージの作り方の曖昧な文を修正。ほかは指摘なし
- 版: `plan-initial.md` `<一時パス>`
- Claude（claude-opus-5-5、session `386a030f-889d-45bd-9fec-a0dd17c9fbee`、所要 293 秒）: 修正後に渡せる。生の出力 `<一時パス>`
  - I1 README と不変条件が挙動の commit と別 → 採用（Task 1〜3 を 1 つの feat commit に。「commit の範囲」）
  - I2 `python3 -m unittest tests.x` が import で止まる → 採用（README の `discover -s tests -p` の形に）
  - I3 再ビルド後の label を確かめる手順が無い → 採用（test-build.sh の label 検査、Task 4 Step 3、Task 5 の `--build-only`）
  - I4 不変条件の 34・35・80・85・100 行が漏れる → 採用（Task 3 Step 1）
  - I5 rc 2 だけの試験は実装前から通る → 採用（固有の文面と `不明なオプション` が無いことを見る）
  - M1 fake は test_codex_launch.py → 採用 / M2 回数は `--bypass` で数える → 採用 / M3 INFO の位置と試験 → 採用 / M4 --check の行の出る条件 → 採用（明記） / M5 シェルの `BYPASS=1` → 採用 / M6 README の既存文と確認日の書き分け → 採用 / M7 main に label が無いことの事前確認 → 採用 / M8 想定外の扱い → 採用（止まって報告。systematic-debugging は指定しない） / M9 不変条件を読む手順 → 採用 / M10 台帳と review-data → 採用 / M11 試験を書いた後の lint → 採用
- Codex（gpt-6.2-sol、所要 147 秒）: 修正後に渡せる。生の出力 `<一時パス>`
  - I1 試験のコマンドが import で止まる → 採用（Claude I2 と同じ）
  - I2 Task 4 の未承諾の再現で `:ro` を再現できない → 採用（本物の経路でだけ確かめ、できなければ not run、README で断定しない）
  - I3 `/cd` と hook の判定条件が弱い → 採用（実在の移動先、拒否のメッセージと hook の理由、版を記録）
  - I4 挙動と文書の commit が別 → 採用（Claude I1 と同じ）
  - I5 公開のコピーのホストのパスと、Task 5 のスキルの順 → 採用（「承認の直後にすること」、Task 5 の並べ替え）
  - M1 Compose の既存試験の期待と argv の照合 → 採用 / M2 記憶の不変の範囲と旧イメージの場合分け → 採用 / M3 変更前の SHA の記録と Manual の扱い → 採用
- 確認限定巡 1: Codex（I1〜I5、所要 44 秒）→ I1〜I4 は直った、I5 は一部残り（receiving-code-review の指定がレビュー結果を扱う Step の先頭にない）。修正後に渡せる。Task 5 を Step 1（起動）と Step 1b（受け取り、先頭に指定）に分けて反映。生の出力 `<一時パス>`
- 確認限定巡 2: Codex（I5 の残り、所要 19 秒）→ 直った、実装に渡せる。生の出力 `<一時パス>`
- 確認限定巡 1: Claude（I1〜I5、claude-opus-5-5、所要 12 秒）→ すべて直った、実装に渡せる。生の出力 `<一時パス>`

---

区分: 境界（起動引数の不変条件・セキュリティモデルの説明と、launcher の env の受け方を変える。bypass で消える確認があるため）
推奨実装: Opus（グローバル指示の Opus を推す条件の「セキュリティ境界を含む」に当たる。c3c の既定の Sonnet にしない理由はこれ。Codex にしない理由は、c3c の Claude Code 面で計画したことと、Task 4 の実機の確かめで jj1xgo と対話しながら進めるため）
実装: Opus（jj1xgo 指定、推奨どおり）
- Task 6 の追記: PR 前レビューの Codex の Important（検査と起動のイメージのずれ）を、jj1xgo が「この PR で直す」と判断（2026-12-06）。計画レビューはせず、修正の差分の PR 前の二重レビューのやり直しで確かめる（Claude Opus 5.5 の判断）
