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

Codex の PR 前レビュー（e608c26）の Important: label の検査はイメージの名前に対して行い、検査用コンテナと本起動は名前で起動し直すので、その間に同じプロジェクトを古い checkout の c3c で作り直すと、古い entrypoint で起動して黙って auto になる。jj1xgo が「この PR で直す」を選んだ（2026-12-06）。直す範囲は `--bypass` の起動に限る（仕様の「避けること」は `--bypass` の黙殺だけのため。`--bypass` なしの起動と Codex 経路は今どおり名前で起動する）。

**前提の実測（計画者、2026-12-06、podman 5.8.10・podman-compose 1.6.0）:** override の `image:` に、名前が指すものと同じイメージの 64 桁の ID を渡すと、`build:` があってもビルドせずにその ID で run した（`podman inspect` の `.Image` が ID と一致。名前と違う ID での確認は Step 5 で行う）。ID のイメージが無いときは、podman-compose が `build -t <ID>` を試みるが、podman が 64 桁の 16 進のタグを手順の前に拒み（rc 125、0 秒）、続く run も `image not known`（rc 125）で止まる。`build: !reset null` で build を外す案は、設定のマージは通るが run が `TypeError`（podman-compose 1.6.0）で落ちるので使わない。

**Files:**
- 先に読む: `docs/development-invariants.md` の固定 Compose override の項（39 行付近）、`check_claude_permission_mode_support()` の項、readonly と `load_env_file()` の順の項（31 行付近）
- Create: `compose.image-pin.yml`（`services.claude-auth-workspace.image: ${C3C_IMAGE_REF:?...}` だけ。ほかの key を足さない）
- Modify: `c3c`
  - 冒頭（`BYPASS=0` の隣）で `C3C_IMAGE_REF=""` と `RUN_IMAGE_PIN_ARGS=()` を無条件に入れ、`C3C_IMAGE_REF` を export する
  - 新しい関数 `pin_claude_bypass_image()`
  - dispatch で、Codex の分岐の後・`CLAUDE_PROJECT_GATE` の分岐の前に、`BYPASS=1` なら呼ぶ
  - `guard_claude_project_image_support()` の inspect の対象を `${C3C_IMAGE_REF:-$IMAGE_NAME}` にする（固定した ID で protocol の label を読む）
  - `run_claude_project_preflight()` と `run_main_compose()` の run に `"${RUN_IMAGE_PIN_ARGS[@]}"` を足す（`COMPOSE_OVERRIDE_ARGS` の後）
  - `resolve_asset_source()` の固定アセットの case と `ASSET_HASH_TARGETS` に新しいファイルを足す
  - `COMPOSE_OVERRIDE_ARGS` の前のコメント（62〜64 行付近）に、固定用の override はこの配列に入れないことを書く
- Modify: `lint.sh`（`compose.image-pin.yml` を重ねた config で image が `C3C_IMAGE_REF` の値になることの検査。`:?` の検査のループ〈365〜385 行付近の `pair` の一覧〉に `compose.image-pin.yml:C3C_IMAGE_REF` を足す）、`test-build.sh`（runner へ写す 2 か所の一覧）、`tests/test_container_paths.py`・`tests/test_c3c_config.py`（固定アセットの一覧。Step 3 で直す）
- Modify: `docs/development-invariants.md`、`README.md`（`--bypass` の行、`compose.yml` の override の段落〈640 行付近〉、「変更後の確認」）
- Test: `tests/test_c3c_launch.py`、`tests/test_codex_launch.py`（fake podman）、`tests/test_claude_project_launch.py`

**Interfaces:**
- `pin_claude_bypass_image()`: 引数なし。`podman image inspect --format '{{.Id}}|{{index .Labels "<CLAUDE_PERMISSION_MODE_LABEL>"}}|{{index .Labels "<IMAGE_LAYOUT_LABEL>"}}|{{index .Labels "<CLAUDE_MANAGED_SETTINGS_LABEL>"}}' "$IMAGE_NAME"` の 1 回で、ID と、`--bypass`・配置・managed settings の 3 つの label を読む（label 名は既存の定数で組み立てる）。出力は改行 1 つで終わる 1 行で、`|` で区切った 4 欄でなければ止める（余分な行・欄があれば止める）。ID が `^[0-9a-f]{64}$` でなければ、3 つの label がそれぞれ `CLAUDE_PERMISSION_MODE_VERSION`・`IMAGE_LAYOUT_VERSION`・`CLAUDE_MANAGED_SETTINGS_VERSION` でなければ、inspect が失敗したら、ERROR で exit 1。通れば `C3C_IMAGE_REF=<ID>` を `readonly` にし（`load_env_file()` の後になるが、冒頭で無条件に空にし、許可リストに入れず、値を入れた後に readonly にするので、環境から注入できない。不変条件の `CLAUDE_SHARED_HOME_PATH` の項と同じ型）、`RUN_IMAGE_PIN_ARGS=(-f "$RUN_DIR/compose.image-pin.yml")` にし、`INFO: 起動するイメージを ID <64 桁> に固定します。` を stderr に出す。`COMPOSE_OVERRIDE_ARGS` には入れない（build も同じ配列を使うため）。`podman image exists` を呼ばない。
- ERROR の文面: inspect の失敗は `ERROR: イメージ $IMAGE_NAME を inspect できないため、起動するイメージを固定できません。起動を中止します。`、形の誤りは `ERROR: イメージ $IMAGE_NAME の ID と label を読めません（'<出力>'）。起動を中止します。`、label の不一致は `ERROR: 起動するイメージ（ID ${id:0:12}）は --bypass に対応していません（<label 名>=<値 or なし>、必要な値 <値>）。-b で再ビルドしてください（#278）。起動を中止します。`

- [ ] **Step 1: 失敗する試験を書く**
  - fake podman（2 つ）: format に `{{.Id}}` を含む inspect では、format の中の `{{...}}` を 1 つずつ値に置き換えて出す（`.Id` は `state.get('image_id', 'ab' * 32)`、`--bypass` の label は `state.get('pinned_label', state.get('permission_mode_support', '1'))`、配置の label は `state.get('pinned_layout', state.get('layout', '3'))`、managed settings の label は `state.get('pinned_managed', state.get('managed', '1'))`、それ以外は空）。`state['pin_output']` があればそれをそのまま出し、`pin_inspect_rc` があればその rc で終わる。この分岐を label の分岐より前に置く。format に label が無ければ値も出ないので、実装が format から label を落とすと試験が赤になる。記録する env に `C3C_IMAGE_REF` を足す。
  - `tests/test_c3c_launch.py` の `ClaudeBypassTests`:
    - `test_bypass_pins_main_run_to_checked_image_id`: 本起動の引数に `compose.image-pin.yml` が 1 つ、env の `C3C_IMAGE_REF` が `state['image_id']`、`{{.Id}}` の inspect がちょうど 1 回で、その format が 3 つの label 名を含む。stderr に INFO の行。
    - `test_bypass_refuses_when_label_read_with_id_differs`: 次の各場合で rc 1、本起動が無い、stderr に固有の文面。`pinned_label=''`・`pinned_layout='2'`・`pinned_managed=''`（label の不一致）。`image_id` が `'abc'`・`'sha256:' + 'ab' * 32`・`'AB' * 32`・`'a' * 63`（形の誤り）。`pin_output` が正しい 1 行の後に 2 行目を足したもの（形の誤り）。`pin_inspect_rc=125`（inspect の失敗）。
    - `test_rebuild_bypass_pins_after_build`: `-b --bypass` で、`{{.Id}}` の inspect が compose の build より後、build の引数に `compose.image-pin.yml` が無く、本起動に ID が渡る。`image_exists=False`（未ビルド、`-b` なし）の `--bypass` でも同じ。
    - `test_no_bypass_does_not_pin_even_with_shell_value`: `--bypass` なしで、シェルに `C3C_IMAGE_REF=evil` と `RUN_IMAGE_PIN_ARGS='-f /evil.yml'` を入れても、本起動の引数に `compose.image-pin.yml` も `/evil.yml` も無く、env の `C3C_IMAGE_REF` は空。`--bypass` ありでシェルに `C3C_IMAGE_REF=evil` を入れたときは、固定した ID が渡る。
    - `test_check_bypass_does_not_pin`: `--check --bypass <dir>` は `{{.Id}}` の inspect も compose の run もしない。
  - `tests/test_claude_project_launch.py`:
    - `test_bypass_pins_preflight_and_main_run_to_same_image_id`: 承認済みのゲートありの `--bypass` で、検査用コンテナと本起動の両方に `compose.image-pin.yml` と同じ `C3C_IMAGE_REF` が渡り、ゲートの protocol の label の inspect の対象が `IMAGE_NAME` でなく固定した ID。
    - `test_bypass_pin_failure_starts_no_container`: ゲートありで `pinned_label=''` なら rc 1、`preflight_calls() == []`、`main_runs() == []`。
    - `test_env_file_cannot_set_image_ref`: `.c3c/env` に `C3C_IMAGE_REF=evil` を書くと許可リスト外の WARNING が出て、`--bypass` なしの本起動の env の `C3C_IMAGE_REF` は空。
  - Codex 経路: 既存の Codex の起動の試験の 1 つ（`tests/test_codex_launch.py`）に、検査用コンテナと本起動の引数に `compose.image-pin.yml` が無いことを足す。
- [ ] **Step 2: 失敗を確かめる**
  Run: `bash -c 'for f in test_c3c_launch.py test_codex_launch.py test_claude_project_launch.py; do PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "$f" -v; done'; ./lint.sh`
  Expected: 赤（FAIL）は `test_bypass_pins_main_run_to_checked_image_id`・`test_bypass_refuses_when_label_read_with_id_differs`・`test_rebuild_bypass_pins_after_build`・`test_bypass_pins_preflight_and_main_run_to_same_image_id`・`test_bypass_pin_failure_starts_no_container` と、`test_no_bypass_does_not_pin_even_with_shell_value` のうち `--bypass` ありの部分（固定が無いので ID が渡らない）。実装前から PASS してよいのは `test_check_bypass_does_not_pin`・`test_env_file_cannot_set_image_ref`・Codex 経路の追加と、Task 2 からある `test_bypass_launch_does_not_add_image_exists_calls`（変わってはいけない挙動を固定する回帰の試験）。既存の試験は PASS。lint は rc 0・警告ゼロ。
- [ ] **Step 3: 実装する**（Files と Interfaces のとおり）。不変条件の固定 override の項に、`compose.image-pin.yml` は `COMPOSE_OVERRIDE_ARGS` に入れず `--bypass` の run の 2 か所だけに渡すこと、ID のイメージが無いときは止まる（前提の実測）ことを書く。`check_claude_permission_mode_support()` の項に、起動の前の ID への固定と、ゲートの label も固定した ID で読むことを書く。readonly の項に `C3C_IMAGE_REF` の扱い（Interfaces の括弧の中）を書く。README の `--bypass` の行・override の段落・「変更後の確認」にも書く。`tests/test_container_paths.py`・`tests/test_c3c_config.py` の一覧に `compose.image-pin.yml` を足す。
- [ ] **Step 4: 通ることを確かめる**
  Run: `bash -c 'set -e; for f in test_c3c_launch.py test_codex_launch.py test_claude_project_launch.py test_codex_entrypoint.py test_claude_project_entrypoint.py test_c3c_config.py test_container_paths.py test_ipv6_entrypoint.py test_md_anchors.py; do PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "$f"; done' && ./test-build.sh --launcher-only && ./lint.sh`
  Expected: 全 PASS（どれか 1 つでも FAIL なら `set -e` で非ゼロ終了する）、`--launcher-only` の `FAIL=0`、`lint OK`・警告ゼロ。commit（`fix: --bypass の起動を label を確かめたイメージの ID に固定する（#278）`、末尾に attribution の 2 行）。
- [ ] **Step 5: 実機で確かめる**（worktree の `./c3c`、Task 4 と同じ試験用プロジェクト `<dir>`。結果に Claude Code の版を添える。想定と違えば止まって報告する）
  - 準備: 別の端末で `podman events --filter event=start --format '{{.Name}} {{.Image}}'`（以下「events」）を、確かめの間だけ流しておく（`--rm` の検査用コンテナのイメージも残るため。止めるときは自分で起動した PID だけを止める）。
  - (a) `-b --bypass` と、その後の `-b` なしの `--bypass`: INFO の固定した ID と、events の本起動のイメージと、`podman top <container> pid,args` の `bypassPermissions` を照合する。
  - (b) 作り直しの競合の再現: `<dir>` に未承認の `.claude/settings.json` を置き、`./c3c claude --bypass <dir>` を project 設定ゲートの `[y/N]` で止める（固定の後）。止めている間に、別の端末で普段の checkout の `c3c -b claude <dir>` を実行して名前を付け替え、すぐ終了する。`podman image inspect --format '{{.Id}}' localhost/<PROJECT>_claude-auth-workspace` の名前の指す ID が、固定した ID と違うことを控える。そのあと最初の端末で `y` を押す。Expected: events の検査用コンテナと本起動のイメージがどちらも固定した ID（付け替え前）で、argv は `bypassPermissions`。
  - (b2) (b) の本起動の最中に、`podman inspect <本起動のコンテナ> --format '{{.Image}}'` が固定した ID と同じことも取る。
  - (b3) 固定した ID が消えたとき: まず `<dir>/.claude/settings.json` の中身を (b) と違うもの（allow の文字列を変える）に書き換えて未承認に戻し、`[y/N]` がもう一度出るようにする。(b) と同じく `[y/N]` で止め、止めている間に別の端末で普段の checkout の `c3c -b claude <dir>` で名前を付け替えてすぐ終了し、続けて `podman rmi <固定した ID>`（付け替えで名前が外れたイメージ。ほかのコンテナが使っていなければ消せる）を実行する。そのあと `y` を押す。Expected: 検査用コンテナか本起動のどこかで `image not known` などのエラーで止まり、launcher が非ゼロで終わり、events に本起動のコンテナが出ない（黙って別のイメージで起動しない）。消せなかったら、理由を書いて `not run` とする。
  - (c) `--bypass` なしの起動は argv が `auto` で、INFO の固定の行が出ない。
  - (d) Task 4 Step 1 の「旧イメージで `--bypass` なしの起動がドリフトの WARNING を出す」は単独では取っていなかった。(b) の付け替え後のイメージ（普段の checkout で作った旧イメージ）で `--bypass` なしの起動をして取る。
  - 取り終えたら `.claude/settings.json` を消し、承認記録は `./c3c --clean <dir>` で消す。
- [ ] **Step 6: レビューと PR に戻る**
  - PR 前の二重レビューの 2 巡目を、`origin/main` から Task 6 の commit を含む HEAD までの全体の差分で行う（新しい起動の経路を含むので確認限定巡にしない。review-data には 2 巡目の初回として書く）。起動は Task 5 Step 1 と同じ。

  **REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

  - 2 巡目の結果を受け取り、Critical・Important を直して確認限定巡を終える（実装のレビューの巡数の上限は初回 2 回と確認限定巡を合わせて claude-review skill のとおり。超えたら jj1xgo に判断を仰ぐ）。

  **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

  - Task 5 Step 2〜4 を、最後の確認限定巡で見た HEAD で行う（`./test-build.sh --build-only` を含む）。PR 本文には、Task 6 を足した経緯、計画レビュー（Task 6 は jj1xgo の判断で挟んだ）、PR 前レビューの 1 巡目と 2 巡目の判定を書く。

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

- Task 6 の追記: PR 前レビューの Codex の Important（検査と起動のイメージのずれ）を、jj1xgo が「この PR で直す」と判断（2026-12-06）。jj1xgo が Task 6 の計画レビューを挟むと判断（2026-12-06。当初は Claude Opus 5.5 が省くと判断していたのを、チャットで確かめて改めた）
- Task 6 の Self-Review: 記録の行が記録節の外（末尾）にあったのを移した。ほかは指摘なし
- Task 6 の版: `plan-task6-round1.md` `/tmp/claude-1000/s/718919565144/scratchpad/plan6/plan-task6-round1.md`
- Task 6 の Claude（claude-opus-5-5、session `5cf58648-cc3e-4586-9417-5358ddc31d30`、所要 315 秒）: 修正後に渡せる。生の出力 `/tmp/claude-1000/s/718919565144/scratchpad/plan6/claude.md`
  - I1 実機の確認が固定の効果を区別できない → 採用（Step 5 (b) に作り直しの競合の再現、INFO で固定した ID を出す）
  - I2 レビュー・PR をやり直す Step とスキルの指定が無い → 採用（Step 6）
  - M1 Step 2 の Expected → 採用 / M2 lint の `:?` の検査 → 採用 / M3 README と c3c のコメント → 採用 / M4 readonly の不変条件との関係 → 採用 / M5 境界の値と注入の試験 → 採用 / M6 名前で読む label → 採用（固定の inspect で配置と managed settings の label も読み、ゲートの label は固定した ID で読む） / M7 ID が消えたとき → 採用（前提の実測に記録） / M8 attribution → 採用
- Task 6 の Codex（gpt-6.2-sol、所要 177 秒）: 修正後に渡せる。生の出力 `/tmp/claude-1000/s/718919565144/scratchpad/plan6/codex.md`
  - I1 ID が消えると run が暗黙のビルドを試みる → 一部採用。ビルドを試みることは実機で確認したが、podman が 64 桁の 16 進のタグを手順の前に拒み（rc 125、0 秒）、run も `image not known` で止まるので、黙って起動はしない。直し方の `build: !reset null` は podman-compose 1.6.0 の run が `TypeError` で落ちるので採らず、前提の実測に書いた
  - I2 ゲートの label を名前で読む → 採用（`${C3C_IMAGE_REF:-$IMAGE_NAME}`）
  - I3 試験の終了判定と fake の応答 → 採用（Step 4 は `set -e`、fake は format の label だけを返す、赤の試験名）
  - I4 実機で検査用コンテナの ID を照合する手順が無い → 採用（`podman events`、Step 5 (b)）
  - I5 レビューと PR へ戻る手順 → 採用（Step 6）
  - M1 出力の形 → 採用 / M2 固定を使わない経路の期待 → 採用
  - 受け取りでは、計画者が superpowers:receiving-code-review を呼んだ（Claude と Codex の初回と確認限定巡の結果のそれぞれで）
- 確認限定巡 1（Task 6）: Claude（I1・I2、所要 15 秒）→ どちらも直った、実装に渡せる。生の出力 `/tmp/claude-1000/s/718919565144/scratchpad/plan6/claude-confirm1.md`
- 確認限定巡 1（Task 6）: Codex（I1〜I5、所要 39 秒）→ I1〜I3 は直った。I4 は一部（本起動の `.Image` と、固定した ID を消したときに止まることの実機の手順が無い）→ Step 5 (b2)・(b3) を足した。I5 は一部（計画レビューの受け取りに receiving-code-review の指定が無い）→ 計画の Step には足さない。計画レビューの受け取りは計画者の工程で実装の Step ではなく、計画者は受け取りのたびに呼んでいる（上の行）。生の出力 `/tmp/claude-1000/s/718919565144/scratchpad/plan6/codex-confirm1.md`
- 確認限定巡 2（Task 6）: Codex（I4・I5 の残り、所要 37 秒）→ I5 と I4 の (b2) は直った。I4 の (b3) は、(b) の承認で `[y/N]` が出なくなる → (b3) の初めに設定を書き換えて未承認に戻す手順を足した。生の出力 `/tmp/claude-1000/s/718919565144/scratchpad/plan6/codex-confirm2.md`
- 確認限定巡 3（Task 6）: Codex（I4 の残り、所要 25 秒）→ 直った、実装に渡せる。生の出力 `/tmp/claude-1000/s/718919565144/scratchpad/plan6/codex-confirm3.md`

---

区分: 境界（起動引数の不変条件・セキュリティモデルの説明と、launcher の env の受け方を変える。bypass で消える確認があるため）
推奨実装: Opus（グローバル指示の Opus を推す条件の「セキュリティ境界を含む」に当たる。c3c の既定の Sonnet にしない理由はこれ。Codex にしない理由は、c3c の Claude Code 面で計画したことと、Task 4 の実機の確かめで jj1xgo と対話しながら進めるため）
実装: Opus（jj1xgo 指定、推奨どおり）
