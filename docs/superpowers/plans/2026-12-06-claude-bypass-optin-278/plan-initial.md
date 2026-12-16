# Claude を bypass mode で起動する opt-in Implementation Plan（#278）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `c3c claude --bypass` と明示したときだけ、コンテナの Claude を `--permission-mode bypassPermissions` で起動する。既定は今の `--permission-mode auto` のまま。

**Architecture:** Codex の `--read-only`（`CC_CODEX_READ_ONLY`）と同じ型にする。launcher が CLI 引数だけから `CC_CLAUDE_PERMISSION_MODE=auto|bypass` を決めて export し、compose が渡し、`entrypoint.sh` が enum として検証して `exec` の argv を選ぶ。旧イメージは label が無いので、`--bypass` のときだけ起動前に止める（`check_claude_managed_settings()` と同じ型）。

**Tech Stack:** bash（`c3c`、`entrypoint.sh`）、Compose（`compose.yml`）、Dockerfile、Python unittest（`tests/`）。

**Spec:** `docs/superpowers/specs/2026-12-06-claude-bypass-optin-design.md`（commit 0848185、jj1xgo が承認）

**作業場所:** worktree `<worktree>`（ブランチ `claude-bypass-optin`）。`<checkout>` は切り替えない（ほかのプロジェクトの起動に使うため）。実機の確かめも、この worktree の `./c3c` を直接呼ぶ。

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画なので、Task 1 の前に読み込む）

## Global Constraints

- 既定（`--bypass` 無し）の起動の argv は今と同じ `claude --permission-mode auto`。
- bypass の argv は `claude --permission-mode bypassPermissions`。ほかの分岐（旧フラグ `--dangerously-skip-permissions` への再試行など）は設けない。
- 値は launcher の CLI 引数だけから決める。`.c3c/env` の許可リスト（`ENV_FILE_ALLOWED_KEYS`）に加えない。シェルの環境の同名の変数は launcher が無条件に上書きする。
- 環境変数名 `CC_CLAUDE_PERMISSION_MODE`、値は `auto` / `bypass`。compose は `${CC_CLAUDE_PERMISSION_MODE-auto}`（`:-` にしない。明示した空文字を既定に化けさせず、entrypoint の拒否に届かせる）。
- label 名 `io.c3c.claude-permission-mode-support`、値 `"1"`。
- c3c は公式の初回の確認画面（bypass の責任の承諾）を抑えない（`--settings` で `skipDangerousModePermissionPrompt` を渡さない）。
- 文書は日本語（README「表記」節）。挙動の変更は README の該当節を同じ commit で直す（root `AGENTS.md`）。
- 編集したら、そのターンで `./lint.sh` を実行し、rc 0・警告ゼロを確かめる。
- SemVer は MINOR（新しい CLI 引数）。タグはこの計画では作らず、全部終えた後に提案だけする。

## Review Focus

1. **`.c3c/env` とシェルの環境からの注入**: `.c3c/env` に `CC_CLAUDE_PERMISSION_MODE=bypass` を書く、またはシェルで export しても、本起動にも検査用コンテナにも `auto` が渡ること（Task 2 の `test_env_and_shell_cannot_enable_bypass`）。
2. **記憶や初回選択で Codex になったときの `--bypass`**: 黙って無視せず、終了コード 2 で止まること（Task 2 の `test_bypass_requires_final_agent_claude`）。
3. **旧イメージ**: label の無いイメージで `--bypass` を付けたら、起動前に ERROR で止まること。`--bypass` を付けない起動は、今どおりドリフトの WARNING だけで動くこと（Task 2 の `test_bypass_refuses_image_without_label`）。
4. **Codex 経路に不正な値が来たとき**: Codex 経路は `CC_CLAUDE_PERMISSION_MODE` を参照しない（Claude 起動時の `CC_CODEX_START_MODE` と同じ扱い）。Codex の argv が変わらないこと（Task 1 の `test_codex_ignores_claude_permission_mode`）。
5. **bypass で消える確認（side agent の指摘、jj1xgo が転送）**: 公式の permissions 文書によると、bypass では `.git` や `.claude` のような保護された場所への書き込みも確認なしで通る。`/workspace` はホストのフォルダなので、`/workspace/.git/hooks`（ホストで git を使ったときにホストの権限で動く）や `/workspace/.claude`（ホストの Claude Code がそのフォルダを trust していれば読む）への書き込みも、確認なしで通る。c3c は確認の画面を境界に数えていないので境界は変わらない。ただし、auto mode の分類器と保護パスの確認が実際に止めていたものが無くなることを、README「セキュリティモデル」に書く（Task 3）。レビューでは、この説明が README の既存の限界（「ホストの Claude Code 設定の読み取り専用保護」の限界 (2)）と食い違わないかを確かめる。

---

### Task 1: entrypoint と compose で起動モードを受ける

**Files:**
- Modify: `entrypoint.sh`（冒頭の enum 検証の並び〈`CLAUDE_START_MODE` の検証の後〉、Claude 経路の `exec`〈今の `exec claude --permission-mode auto` の行〉と、その上のコメント）
- Modify: `compose.yml`（`environment:` の `CC_CLAUDE_START_MODE` の次）
- Modify: `lint.sh`（`CC_CLAUDE_START_MODE` が compose の environment にあることを確かめる検査〈324 行付近〉の隣に、同じ検査を足す）
- Test: `tests/test_codex_entrypoint.py`

**Interfaces:**
- Produces: コンテナ内の環境変数 `CC_CLAUDE_PERMISSION_MODE`（`auto` | `bypass`。未設定は `auto`）。Task 2 の launcher がこの値を export する。

- [ ] **Step 1: 失敗する試験を書く**（`tests/test_codex_entrypoint.py`）
  - `run_entrypoint()` に引数 `permission_mode=None` を足し、`None` でなければ `env['CC_CLAUDE_PERMISSION_MODE']` に入れる。
  - `ClaudePathTests.test_bypass_mode_uses_bypass_permissions_argv`: `run_entrypoint('claude', permission_mode='bypass')` で rc 0、`self.records[2] == 'claude --permission-mode bypassPermissions'`。
  - `ClaudePathTests.test_explicit_auto_keeps_auto_argv`: `permission_mode='auto'` で `self.records[2] == 'claude --permission-mode auto'`。
  - `ClaudePathTests.test_invalid_permission_mode_stops_before_firewall`: `''`・`'bypassPermissions'`・`'BYPASS'` の各値で rc 1、stderr に `CC_CLAUDE_PERMISSION_MODE` を含み、`self.records == []`（firewall の sudo も走らない）。
  - `ClaudePathTests.test_bypass_still_blocked_by_mcp_gate_without_tty`: 既存の `test_claude_gate_still_blocks_without_tty` と同じ `.mcp.json` を置き、`permission_mode='bypass'` でも同じく止まり、`claude` の行が records に無いこと。
  - Codex 側（既存の Codex の argv を見る試験のクラス）に `test_codex_ignores_claude_permission_mode`: `CC_CLAUDE_PERMISSION_MODE='garbage'` を渡した Codex の run が、渡さないときと同じ argv で起動すること。
  - `ComposeContractTests`: `KEYS` と `resolved()` の正規表現に `CC_CLAUDE_PERMISSION_MODE` を足す。`test_unset_defaults_reach_entrypoint_as_claude_run` の期待に `'CC_CLAUDE_PERMISSION_MODE': 'auto'` を足す。`test_explicit_empty_or_unknown_values_are_not_defaulted_and_are_rejected` の `cases` に `'empty permission mode': ({'CC_AGENT': 'claude', 'CC_CLAUDE_PERMISSION_MODE': ''}, 'CC_CLAUDE_PERMISSION_MODE', '')` と `'unknown permission mode': (… 'yes' …)` を足し、`run_entrypoint` の呼び出しに `permission_mode=values.get('CC_CLAUDE_PERMISSION_MODE')` を渡す。`test_codex_selection_…` の期待にも `'CC_CLAUDE_PERMISSION_MODE': 'auto'` を足す。
- [ ] **Step 2: 失敗を確かめる**
  Run: `cd <worktree> && python3 -m unittest tests.test_codex_entrypoint -v`
  Expected: 新しい試験が FAIL（argv が auto のまま、compose の KEYS が合わない）。既存の試験は PASS。
- [ ] **Step 3: 実装する**
  - `entrypoint.sh`: `CC_AGENT=claude` のときだけ、`case "${CC_CLAUDE_PERMISSION_MODE-auto}" in auto | bypass) …;; *) ERROR …; exit 1;; esac` で検証し、`CLAUDE_PERMISSION_MODE` に入れて `readonly` にする（`CLAUDE_START_MODE` の検証の隣。firewall の適用より前）。ERROR の文面は既存の型に揃える: `ERROR: CC_CLAUDE_PERMISSION_MODE が不正です（auto または bypass）: '<値>'。起動を中止します`。Claude 経路の `exec` は `auto` → `exec claude --permission-mode auto`、`bypass` → `exec claude --permission-mode bypassPermissions`。上のコメントを「既定は auto。launcher の `--bypass` だけが bypassPermissions にする。旧フラグへの再試行や env による切替は設けない」に直す。冒頭のコメント（5 行目付近の enum の一覧）にも足す。
  - `compose.yml`: `CC_CLAUDE_PERMISSION_MODE: ${CC_CLAUDE_PERMISSION_MODE-auto}` を、`CC_CLAUDE_START_MODE` と同じ書き方のコメント付きで足す。
  - `lint.sh`: 324 行付近と同じ形で、`CC_CLAUDE_PERMISSION_MODE` が無ければ ERROR にする検査を足す。
- [ ] **Step 4: 通ることを確かめる**
  Run: `python3 -m unittest tests.test_codex_entrypoint -v && ./lint.sh`
  Expected: 全 PASS（podman が無い環境の ComposeContractTests は skip。ホストには podman があるので実行される）、`lint OK`、警告ゼロ。
- [ ] **Step 5: commit**
  `git add entrypoint.sh compose.yml lint.sh tests/test_codex_entrypoint.py && git commit -m "feat: entrypoint が CC_CLAUDE_PERMISSION_MODE で bypass を選べるようにする（#278）"`（末尾に attribution の 2 行）

### Task 2: launcher の `--bypass` と、旧イメージの検査

**Files:**
- Modify: `c3c`（変数の初期化〈`READ_ONLY=0` の隣〉、ラベルの定数〈44 行付近の `CLAUDE_MANAGED_SETTINGS_LABEL` の隣〉、`usage()`、`parse_cli_args()`、引数解析の後の早期の検査〈`--read-only` の早期検査の隣〉、`finalize_agent()`、`check_image_layout()` の末尾、新しい関数）
- Modify: `Dockerfile.claude`（`LABEL io.c3c.claude-managed-settings="1"` の後）
- Test: `tests/test_c3c_launch.py`（fake podman に label の分岐、記録する env に `CC_CLAUDE_PERMISSION_MODE`）、`tests/test_claude_project_launch.py`（注入の試験）

**Interfaces:**
- Consumes: Task 1 の `CC_CLAUDE_PERMISSION_MODE`（`auto` | `bypass`）。
- Produces: `c3c` の変数 `BYPASS`（0|1）・`BYPASS_SET`、定数 `CLAUDE_PERMISSION_MODE_LABEL=io.c3c.claude-permission-mode-support`・`CLAUDE_PERMISSION_MODE_VERSION=1`、関数 `check_claude_permission_mode_support()`（引数なし。`check_image_layout()` が rc 0 で配置と managed settings を確かめた後に呼ぶ。`BYPASS` が 1 でなければ何もしない）。

- [ ] **Step 1: 失敗する試験を書く**
  - fake podman（`tests/test_c3c_launch.py` の `PODMAN`）: `image inspect` の format に `io.c3c.claude-permission-mode-support` が含まれたら `state.get('permission_mode_support', '1')` を出す分岐を足す。記録する env のキーに `CC_CLAUDE_PERMISSION_MODE` を足す。`tests/test_claude_project_launch.py` が使う fake の記録にも同じキーを足す（そのファイルの fake の定義を見て合わせる）。
  - `test_bypass_reaches_main_run`: `run_c3c('claude', '--bypass', proj)` が rc 0、本起動の env が `CC_CLAUDE_PERMISSION_MODE == 'bypass'`。`run_c3c('claude', proj)` は `'auto'`。
  - `test_bypass_requires_final_agent_claude`（`test_read_only_requires_final_agent_codex` の裏返し）: `codex --bypass`、`--agent codex --bypass`、記憶が codex のときの `--bypass`、初回選択で 2（Codex）を選んだときの `--bypass` がどれも rc 2 で、本起動が無い。記憶が claude のときの `--bypass` は rc 0 で `bypass` が渡る。`--bypass` を付けた起動の後も、記憶のファイルの中身が変わらないこと（CLI だけを記憶する）。
  - `test_bypass_option_errors`: `--bypass --bypass` は rc 2（「1 回だけ」）。`--bypass --clean <dir>`、`--bypass --clean`、`--check --clean-missing --bypass` は rc 2 で podman の呼び出しが無い。`--read-only --bypass`（codex）も rc 2。
  - `test_bypass_refuses_image_without_label`: `state['permission_mode_support'] = ''` で `claude --bypass` は rc ≠ 0、本起動が無く、stderr に `io.c3c.claude-permission-mode-support` と `-b で再ビルド` を含む。同じ状態で `--bypass` 無しの `claude` は rc 0（今どおり）。`-b` を付けた `claude -b --bypass` は検査しない（rc 0）。`--check --bypass <dir>` は `結果: FAIL` と label 名を出す。label があるときの `--check --bypass <dir>` は `[OK]   Claude bypass mode:` の行を出す。`--check <dir>`（`--bypass` 無し）はその行を出さない。
  - `test_bypass_launch_does_not_add_image_exists_calls`: `--bypass` 無しの Claude の起動の `podman image exists` の回数が `IMAGE_EXISTS_CALLS_CLAUDE_LAUNCH`（3）のまま。
  - `tests/test_claude_project_launch.py` の `test_env_file_cannot_set_claude_gate_variables` の隣に `test_env_and_shell_cannot_enable_bypass`: `.c3c/env` に `CC_CLAUDE_PERMISSION_MODE=bypass`、シェルの環境に同じ値を入れて（`--bypass` 無しで）起動し、検査用コンテナと本起動の両方に `auto` が渡り、stderr に許可リスト外のキーの警告が出ること。
  - `test_help_documents_bypass`: `--help` の出力に `--bypass` と「Claude 専用」が含まれる。
- [ ] **Step 2: 失敗を確かめる**
  Run: `python3 -m unittest tests.test_c3c_launch tests.test_claude_project_launch tests.test_codex_launch -v`
  Expected: 新しい試験が FAIL（未知オプション `--bypass` で rc 2 など）。既存の試験は PASS。
- [ ] **Step 3: 実装する**
  - `parse_cli_args()`: `--bypass` を `--read-only` と同じ形で足す（2 回目は `ERROR: --bypass は 1 回だけ指定してください。` で exit 2）。
  - 早期の検査（`--read-only` の早期検査の隣）: `BYPASS=1` で明示の agent が codex なら `ERROR: --bypass は Claude 専用です。c3c claude --bypass のように指定してください。` で exit 2。`BYPASS=1` で `CLEAN=1` か `CLEAN_MISSING=1` なら exit 2（`--agent` と clean 系の併用拒否と同じ位置・同じ理由）。
  - `finalize_agent()`: `BYPASS=1` で最終の `AGENT` が claude でなければ `ERROR: --bypass は Claude 専用です（選ばれた CLI: $AGENT）。c3c claude --bypass のように指定してください。` で exit 2。`CC_CLAUDE_PERMISSION_MODE` を `BYPASS` から `bypass` / `auto` に決め、`readonly` と `export` に加える（`CC_CODEX_READ_ONLY` と同じ並び）。`BYPASS` も `readonly` にする。
  - `check_claude_permission_mode_support()`: `check_claude_managed_settings()` と同じ型。`[[ $BYPASS -eq 1 ]] || return 0`。label を `podman image inspect` で読み、inspect の失敗は「対応を確認できません」で `guard_fail`。値が `1` でなければ `ERROR: イメージ $IMAGE_NAME は --bypass に対応していません（label $CLAUDE_PERMISSION_MODE_LABEL=${v:-なし}、必要な値 $CLAUDE_PERMISSION_MODE_VERSION）。-b で再ビルドしてください（#278）。起動を中止します。` で `guard_fail`。`CHECK_MODE=1` なら `[OK]   Claude bypass mode: $CLAUDE_PERMISSION_MODE_LABEL=$v`。`check_image_layout()` の `check_claude_managed_settings || return 1` の次で呼ぶ（`-b` の通常起動を見ないのは `guard_image_layout()` の既存の分岐が担う）。
  - 通常起動で `BYPASS=1` のとき、本起動の直前に `INFO: Claude を bypass mode（--permission-mode bypassPermissions）で起動します。` を stderr に出す（どこで出すかは実装する人が決める。検査用コンテナの前でも後でもよい）。
  - `usage()`: `--read-only` の隣に `--bypass  Claude 専用。Claude を bypass mode（--permission-mode bypassPermissions）で起動する。既定は auto mode。最終的に選ばれた CLI が Codex なら終了コード 2。CLI 選択の記憶には残さない` を足す。
  - `Dockerfile.claude`: `LABEL io.c3c.claude-permission-mode-support="1"` を、何の label かのコメント（launcher の `check_claude_permission_mode_support()` が `--bypass` のときだけ見る、#278）付きで足す。
  - 冒頭のコメント（15 行付近の「CLI 引数だけから決め」）に `--bypass` も同じ扱いであることを足す。
- [ ] **Step 4: 通ることを確かめる**
  Run: `python3 -m unittest tests.test_c3c_launch tests.test_claude_project_launch tests.test_codex_launch tests.test_codex_entrypoint -v && ./test-build.sh --launcher-only && ./lint.sh`
  Expected: 全 PASS、`lint OK`、警告ゼロ。
- [ ] **Step 5: commit**
  `git add c3c Dockerfile.claude tests/ && git commit -m "feat: c3c claude --bypass で Claude を bypass mode で起動する（#278）"`

### Task 3: 不変条件と README

**Files:**
- Modify: `docs/development-invariants.md`（95 行の起動引数の項、157 行のセキュリティモデルの段落）
- Modify: `README.md`（「使い方」のオプション、「`entrypoint.sh`」の説明〈638 行付近〉、「セキュリティモデル」〈769 行付近〉、「変更後の確認」〈868 行付近〉）
- 確かめる: `SECURITY-CLAIMS.md` に auto を前提にした主張が無いか（`grep -n "auto\b\|permission"`）。あれば同じ commit で直す。

- [ ] **Step 1: 不変条件を書き直す**: 95 行を「Claude 経路の起動引数は、既定が `claude --permission-mode auto`、launcher の `--bypass`（CLI 引数だけ）を指定したときだけ `claude --permission-mode bypassPermissions`。値は `CC_CLAUDE_PERMISSION_MODE`（`auto`/`bypass`）で渡し、`.c3c/env` の許可リストに加えず、entrypoint が enum として検証する（不正値は firewall の前に停止）。旧フラグへ戻す分岐と、env による切替（`.c3c/env`・シェルの環境）は設けない。旧イメージでは `--bypass` を label `io.c3c.claude-permission-mode-support` で検査して止める」という内容にする（日付と前の経緯は残す）。157 行にも bypass の場合を 1 文足す。
- [ ] **Step 2: README を直す**
  - 「使い方」: `c3c claude --bypass [<dir>]` の使い方と、Claude 専用・記憶に残らない・`.c3c/env` では指定できないことを書く。
  - `entrypoint.sh` の説明: 起動の argv の文を、既定 auto と `--bypass` の場合に分けて書く。
  - 「セキュリティモデル」: 次の 4 点を書く。(a) bypass にしてもコンテナ境界（firewall、capability の剥奪、`:ro` マウント、MCP の事前審査、project 設定ゲート）は変わらない。c3c は確認の画面を境界に数えていないため。(b) ただし、auto mode の分類器と保護パスの確認が実際に止めていたものは無くなる。公式の permissions 文書のとおり、`/workspace/.git`・`/workspace/.claude` への書き込みも確認なしで通る。`/workspace` はホストのフォルダなので、`.git/hooks` に書かれたものはホストで git を使ったときにホストの権限で動き、`/workspace/.claude` はホストの Claude Code がそのフォルダを trust していれば読む（既存の限界 (2) を参照させる）。(c) deny 規則と ask 規則は bypass でも効く（公式 permission-modes 文書）。managed settings の `/cd` の deny もそのまま効く（Task 4 の実測の結果を書く）。(d) 初回の確認画面と `skipDangerousModePermissionPrompt`: コンテナはホストの `~/.claude/settings.json` を `:ro` で読むので、ホストで承諾済みなら画面は出ない。未承諾のときの挙動は Task 4 の実測の結果を書く（起動を妨げるなら「ホストで一度 `claude --permission-mode bypassPermissions` を起動して承諾しておく」と案内する）。各項に確認日（2026-12-?? の実測日）を付ける。
  - 「変更後の確認」: 868 行の項を、`--bypass` の場合の実 argv と表示の確認、旧イメージで `--bypass` が止まることの確認を含む形に直す。
- [ ] **Step 3: 確かめる**: `./lint.sh`（Markdown のアンカー検査を含む）で rc 0・警告ゼロ。`--help` の文と README の文が食い違わないことを目で確かめる。
- [ ] **Step 4: commit**: `git add README.md docs/development-invariants.md SECURITY-CLAIMS.md && git commit -m "docs: --bypass の使い方と境界の扱いを書く（#278）"`（SECURITY-CLAIMS.md を変えなければ add から外す）。(b)(c)(d) の実測に依る文は、Task 4 の後に同じブランチで直す（Task 4 の Step 8）。

### Task 4: 実機で確かめる

この worktree の `./c3c` で、テスト用の小さなプロジェクト（例: scratchpad に `git init` した空のフォルダ。Task の中で場所を決める）を使う。画面の表示を見る手順は jj1xgo に頼み、結果を記録する。確かめられなかったものは `not run` と理由を書く。

- [ ] **Step 1: 旧イメージ**: テスト用のプロジェクトに、変更前の c3c（`main` の checkout の `"$checkout/c3c" -b claude <dir>`。`checkout` は main の c3c の checkout のパス）でイメージを作ってすぐ終了する。イメージ名はプロジェクトのパスで決まるので、worktree の c3c からも同じイメージを使う。そのうえで、worktree の `./c3c claude --bypass <dir>` が ERROR で止まる。`./c3c --check <dir>` と `--bypass` 無しの起動がドリフトの WARNING を出す。
- [ ] **Step 2: 再ビルド**: `./c3c -b claude --bypass <dir>` で起動する。別の端末で `podman top <container> pid,args` を取り、`claude --permission-mode bypassPermissions` が出ること。画面の下の permission mode の表示が bypass であること（jj1xgo が見る）。
- [ ] **Step 3: 既定**: `./c3c claude <dir>` で `claude --permission-mode auto` と auto の表示。
- [ ] **Step 4: 注入**: `<dir>/.c3c/env` に `CC_CLAUDE_PERMISSION_MODE=bypass` を書き、シェルでも export して `--bypass` 無しで起動し、argv が auto のまま。書いた行は後で消す。
- [ ] **Step 5: ゲート**: `--bypass` で、未承認の `.mcp.json` の stdio サーバー、未承認の `.claude/settings.json` を置いたとき、それぞれ起動の前に確認か停止になる（承認せずに止める）。
- [ ] **Step 6: deny・ask・root**: bypass のセッションで (a) `/cd` を打って止まる（managed settings の deny）、(b) ホストの `~/.claude/settings.json` の hook が ask を返すコマンド（`~/.claude/hooks/guard-pattern-kill` が確認するパターンの kill。実在しない名前を指定する）を Claude に頼んで、確認が出る、(c) セッションが起動していること自体で root と sudo の制限に当たらないこと（`podman top` の user 列が node か、`id` が uid 1000）。
- [ ] **Step 7: 初回の確認画面**: (a) ホストで承諾済み（今の `~/.claude/settings.json` に `skipDangerousModePermissionPrompt: true`）のとき、Step 2 の起動で画面が出なかったこと。(b) 未承諾のとき: 起動中の bypass のコンテナで `podman exec -it <container> bash` に入り、`mkdir /tmp/cfg && echo '{}' > /tmp/cfg/settings.json && chmod 444 /tmp/cfg/settings.json && CLAUDE_CONFIG_DIR=/tmp/cfg claude --permission-mode bypassPermissions` を jj1xgo に打ってもらい、画面が出るか、承諾したときに書き込みの失敗で止まるか・続くかを見る（ログインが無いので、画面より前でログインを求められたら、そこまでを記録して `not run（ログインの前に出ない）` とする）。
- [ ] **Step 8: README の実測の文を直す**: Step 6・7 の結果で Task 3 の (c)(d) の文を確定し、`./lint.sh` の後に commit する（`docs: --bypass の実測の結果を README に書く（#278）`）。

### Task 5: 完了の確認と PR

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

- [ ] **Step 1:** `./lint.sh`、`./test-build.sh --launcher-only`、README「変更後の確認」節が `entrypoint.sh`・`c3c`・`compose.yml`・`Dockerfile.claude` の変更に求める検証を実行し、結果を記録する（実行できないものは `not run` と理由）。
- [ ] **Step 2:** 区分が境界なので、PR の前に実装完了時の二重レビュー（`claude-review` skill → `codex-review` skill、初回は Claude → Codex の順）を行い、Critical・Important を直して確認限定巡を終える。

  **REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review（レビュー結果の受け取り）
- [ ] **Step 3:** push は jj1xgo に確かめてから行う。PR を作り、本文の末尾に `— <実効モデル名> (c3c)` の署名と attribution、Claude と Codex のレビューの全文を PR コメントに、判定と未対応の Minor を PR 本文に書く。`Closes #278`。
- [ ] **Step 4:** PR 後の二重レビューは、作成に関わっていない対話セッションに handover で渡す。マージ後に MINOR のタグを提案する（`release-tag` skill）。

---

区分: 境界（起動引数の不変条件・セキュリティモデルの説明と、launcher の env の受け方を変える。bypass で消える確認があるため）
推奨実装: Opus（グローバル指示の Opus を推す条件の「セキュリティ境界を含む」に当たる。c3c の既定の Sonnet にしない理由はこれ。Codex にしない理由は、c3c の Claude Code 面で計画したことと、Task 4 の実機の確かめで jj1xgo と対話しながら進めるため）

