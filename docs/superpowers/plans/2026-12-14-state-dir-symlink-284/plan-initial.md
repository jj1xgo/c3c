# 承認の記録の置き場で symlink を辿らない（#284）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** state ディレクトリの下の 2 つの承認の記録（MCP の承認、Claude の project 設定の承認）の作成・`chmod`・書き込み・削除が、途中の段や記録のファイルの symlink を辿って state ディレクトリの外に効かないようにする。

**Architecture:** PR #283 の `launch_identity_enter()` を、名前を `state_dir_enter()` に変えて state ディレクトリの下の置き場に共通で使う（振る舞いはそのまま）。2 つの承認の記録の書き込みと `--clean <dir>` の削除を、subshell の中で `state_dir_enter()` を通して入った先の相対パスで行う。MCP の承認の記録は、Claude の project 設定の記録と同じ「同じディレクトリの一時ファイルから `mv` で置き換える」書き方にする。

**Tech Stack:** bash（`c3c`）、Python unittest（`tests/test_claude_project_launch.py`、`tests/test_c3c_launch.py`、`tests/test_c3c_internal_names.py`）

**Spec:** `docs/superpowers/specs/2026-12-14-state-dir-symlink-284-design.md`（ブランチ `worktree-state-dir-symlink-284`、af6dbd4。jj1xgo が 2026-12-14 に承認）

**作業場所:** worktree `<checkout>/.claude/worktrees/state-dir-symlink-284`（ブランチ `worktree-state-dir-symlink-284`。main 22fa90f から作成済み。以下 `<worktree>`）。普段の checkout（`<checkout>`）は main のまま触らない（ほかのプロジェクトの起動にも `<checkout>/c3c` を使うため）。この計画ファイルは承認の後、`docs/superpowers/plans/2026-12-14-state-dir-symlink-284.md` に写して commit する。

**単体試験の走らせ方:** `<worktree>` で `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest <モジュール名かクラス名>...)`。試験のファイルは `from test_launch_preflight import LaunchCase` で隣のファイルを読むので、`tests` の中から走らせる。`TMPDIR=/tmp` は README「変更後の確認」のとおり（#288 の偽の赤を避ける）。検証のコマンドは 1 つずつ走らせ、それぞれの終了コードを控える。

## Context

Issue #284。ホストの state ディレクトリ（`~/.local/state/c3c`）に書き込める者（ホストの利用者か、そこへ届く rw のマウントを持つコンテナ）が `mcp-approvals` などを symlink に差し替えておくと、次にホストで c3c を動かしたとき、`mkdir -p`・`chmod 700`・`rm -f`・`printf >` がリンク先に効く。起票（main 5d75d86）の後に v22 で Codex の承認の記録を外したので、残る対象は MCP の承認の記録（`check_mcp_approval()` の承認時、`clean_project()`）と Claude の project 設定の承認の記録（`write_claude_project_record()`、`clean_project()`）。設計の段で、MCP の承認の記録のファイル自体が symlink だと `printf >` がリンク先を上書きすることも見つけた。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に読み込む）
- `c3c` を変える前に `docs/development-invariants.md` の 26・28・48 行目の項（MCP の承認記録、Claude の project 設定の承認記録、起動の身元情報）を読む。
- `CC_STATE_DIR` 自体は symlink を辿ってよい（今の決まりのまま）。`mkdir -p -- "$CC_STATE_DIR"` はそのまま使う。
- 範囲の外（変えない）: 記録を読む処理（`compute_mcp_state()` と `check_claude_project_approval()` の `-f`・`cat`、`--check` の読み取り）、コンテナへの `:ro` の bind、引数なしの `--clean`（`clean_all()` の `rm -rf "$CC_STATE_DIR/mcp-approvals"` は最後の段が symlink ならリンクだけを消す）、`report_leftover_place()`。
- 途中の段が symlink かディレクトリでないとき: 承認を書く場面は `ERROR:` を出して起動を止める（exit 1）。`--clean <dir>` は辿らずにスキップしたと表示して続ける（rc 0）。
- `c3c` に変数を足したり消したりしたら（`local` の名前も含む）、冒頭の `export -n \` の一覧（#292。上がグローバル、下がそれ以外で、それぞれ ABC 順）を直し、`test_c3c_internal_names` を走らせる。#296 の読めない形（展開を含むヒアドキュメントの区切り、`$'…'` の区切り、添字の中の代入）を使わない。
- ファイルを編集したら、そのターン内で `./lint.sh` を実行し、rc 0・警告ゼロを確かめる。
- 日本語で書く。commit メッセージは `fix:`・`test:`・`docs:`・`refactor:` の前置きの後に日本語で、末尾に `（#284）` を付ける。
- commit は worktree のブランチへの Task 1〜4 の 4 つ（レビューの反映を除く）。この計画の承認と実装者の指定で承認済みとする。push は Task 5 で承認者に確かめる。

## Review Focus

1. **記録のファイル自体が symlink**（`mcp-approvals/<PROJECT_NAME>` → 外のファイル）: 承認しても外のファイルの中身と mode は変わらず、記録は通常のファイルに置き換わる → Task 3 の `test_mcp_record_leaf_symlink_is_replaced_not_followed`。
2. **`claude-project` だけが symlink**（`mcp-approvals` は実体）: Claude の承認が止まり、外は変わらない → Task 2 の subTest `claude-project`。
3. **state ディレクトリがまだ無い初回の承認**: `CC_STATE_DIR` を作ってから入るので、承認が通る → 新しい HOME で走る既存の Claude の承認の試験と、Task 3 の `test_mcp_record_written_as_private_regular_file`。
4. **書き込みの途中の失敗**: 一時ファイルを残さず、前の記録を残す → 既存の `test_record_write_failure_keeps_old_record_and_cleans_temp`（Claude。Task 2 で fake `mv` の当て方を直す）と Task 3 の `test_mcp_record_write_failure_keeps_old_record_and_cleans_temp`。
5. **確かめた後の差し替え**（lstat と `cd` の間）: 共通にした `state_dir_enter()` の device と inode の照合が担う。今の身元情報の試験（`test_identity_store_swapped_when_creation_starts_is_not_followed` など）が同じ関数を通るので、Task 1〜3 でそれらが通り続けることで担保する。

---

### Task 0: 基準の確認

- [ ] **Step 1: worktree と基点を確かめる**

Run: `git -C <worktree> status -sb` と `git -C <worktree> log --oneline -3`
Expected: `## worktree-state-dir-symlink-284`（未コミットの変更なし）。log は上から、計画の commit、af6dbd4（設計）、22fa90f。

- [ ] **Step 2: 変更前の試験が通ることを確かめる**

Run: `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch test_c3c_launch.LaunchIdentityTests test_launch_preflight.LaunchIdentityPreflightTests test_c3c_internal_names)`
Expected: `OK`（skip はあってよい）。赤があれば実装に入らず承認者に報告する。

### Task 1: `launch_identity_enter()` を `state_dir_enter()` に改名する（振る舞いは変えない）

**Files:**
- Modify: `c3c`（関数 `launch_identity_enter()` と注釈、呼び出し 3 か所: `clean_project()`・`prepare_launch_identity()`・`cleanup_launch_identity()`、`launch_identity_check_dir()` の注釈）
- Modify: `docs/development-invariants.md`（48 行目の項の `launch_identity_enter()`）
- Modify: `README.md`（「変更後の確認」の起動の身元情報の段落〈`launch_identity_enter()` を列挙している 915 行目あたり〉）
- Modify: `tests/test_c3c_launch.py`（2321 行目あたりの注釈）

**Interfaces:**
- Produces: `state_dir_enter <create: 0|1> <段>...` — cwd を変えるので subshell の中で呼ぶ。`CC_STATE_DIR` に `cd -P` で入り（ここは辿る）、各段を lstat でディレクトリと確かめ、入った先の `stat -c '%d:%i' .` がそれと同じことを確かめる。`create=1` なら無い段を `mkdir -m 700` で作り、入った後に `chmod 700 .`。rc: 入れたら 0、`CC_STATE_DIR` か段が無いと 2、それ以外（symlink、ディレクトリでない、入れない、入った先が違う、chmod できない）は 1。今の `launch_identity_enter()` と同じ。

- [ ] **Step 1: 関数名と呼び出し・注釈・文書の参照を `state_dir_enter` に置き換える**

関数の注釈の 1 行目は「state ディレクトリ（CC_STATE_DIR。ここは symlink を辿ってよい）の下の置き場へ 1 段ずつ入る。起動の身元情報と承認の記録の置き場で使う。」の趣旨に直す。本体は変えない（`local` の名前も変えないので、`export -n` の一覧は変わらない）。

- [ ] **Step 2: 古い名前が残っていないことを確かめる**

Run: `grep -rn launch_identity_enter -- c3c README.md docs/development-invariants.md tests`
Expected: 出力なし（rc 1）。`docs/superpowers/` の過去の計画と設計は書き換えない。

- [ ] **Step 3: lint と試験**

Run: `./lint.sh` と `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_c3c_launch.LaunchIdentityTests test_launch_preflight.LaunchIdentityPreflightTests test_c3c_internal_names)`
Expected: `lint OK`、試験は `OK`。

- [ ] **Step 4: Commit**

```bash
git add -- c3c README.md docs/development-invariants.md tests/test_c3c_launch.py
git commit -m "refactor: 身元情報の置き場への入り方を state_dir_enter() に改名し、承認の記録でも使えるようにする（#284）"
```

### Task 2: Claude の project 設定の承認の記録を辿らずに書き・消す

**Files:**
- Modify: `c3c`（`write_claude_project_record()`、新しい関数 `clean_state_entry()`、`clean_project()`、冒頭の `export -n` の一覧）
- Test: `tests/test_claude_project_launch.py`（新しいクラス `ApprovalStoreSymlinkTests(ClaudeProjectLaunchCase)`、既存の `test_record_write_failure_keeps_old_record_and_cleans_temp`）

**Interfaces:**
- Consumes: `state_dir_enter`（Task 1）
- Produces: `clean_state_entry <表示名> <表示パス> <消す相対名> <段>...` — `clean_project()` の中の state ディレクトリの下の削除を共通にする関数。`echo "<表示名>を削除します: <表示パス>"` の後、subshell で `state_dir_enter 0 <段>...` に入り `rm -rf -- "./<消す相対名>"`（失敗したら rc 3）。rc 0「削除しました。」、2「見つからないのでスキップします。」、3「削除できないのでスキップします。」、それ以外「置き場の途中（<段を「か」でつないだもの>）が symlink かディレクトリでないので、辿らずにスキップします。」を表示し、常に rc 0。記録のファイルにも `rm -rf` を使う（記録の位置にディレクトリがある異常なときも、置き場の中だけを消す。今の `rm -f` との違いはその場合だけ）。今の身元情報の削除（`clean_project()` の `identity_rc` の `case`）もこの関数に置き換える（表示は今と同じ文になる）。
- Produces（試験の補助。Task 3 も使う）: `ApprovalStoreSymlinkTests` の `outside_tree(top)`・`make_outside(name)`・`reset_store()`・`link_part(part, outside)`。

- [ ] **Step 1: 失敗する試験を書く**

`tests/test_claude_project_launch.py` の先頭に `import stat` を足し、次のクラスを足す。

```python
class ApprovalStoreSymlinkTests(ClaudeProjectLaunchCase):
    """承認の記録の置き場（mcp-approvals・claude-project）と記録のファイルの symlink を辿らない（#284）。"""

    def outside_tree(self, top):
        """top 自身と、その下の相対パス・種類・mode・通常ファイルの中身の一覧（symlink は辿らない）。"""
        items = [('.', 'dir', stat.S_IMODE(top.lstat().st_mode), None)]
        for path in sorted(top.rglob('*')):
            kind = 'link' if path.is_symlink() else 'dir' if path.is_dir() else 'file'
            items.append((str(path.relative_to(top)), kind, stat.S_IMODE(path.lstat().st_mode),
                          path.read_text() if kind == 'file' else None))
        return items

    def make_outside(self, name):
        outside = self.root / name
        (outside / 'sub').mkdir(parents=True)
        (outside / 'keep').write_text('keep\n')
        outside.chmod(0o755)
        return outside

    def reset_store(self):
        if self.store.is_symlink():
            self.store.unlink()
        elif self.store.exists():
            shutil.rmtree(self.store)

    def link_part(self, part, outside):
        """part の段（mcp-approvals か claude-project）だけを outside への symlink にする。"""
        self.reset_store()
        self.store.parent.mkdir(parents=True, exist_ok=True)
        if part == 'mcp-approvals':
            self.store.symlink_to(outside)
        else:
            self.store.mkdir()
            (self.store / 'claude-project').symlink_to(outside)

    def test_claude_record_write_does_not_follow_store_symlink(self):
        for part in ('mcp-approvals', 'claude-project'):
            with self.subTest(part=part):
                outside = self.make_outside('outside-' + part)
                self.link_part(part, outside)
                before = self.outside_tree(outside)
                result = self.launch(tty=True, answer='y')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('symlink', result.stderr)
                self.assertEqual(self.main_runs(), [])
                self.assertEqual(self.outside_tree(outside), before)

    def test_clean_does_not_follow_claude_store_symlink(self):
        for part in ('mcp-approvals', 'claude-project'):
            with self.subTest(part=part):
                outside = self.make_outside('outside-' + part)
                name = self.project_name() + '.json'
                victim = outside / 'claude-project' / name if part == 'mcp-approvals' else outside / name
                victim.parent.mkdir(exist_ok=True)
                victim.write_text('{}')
                self.link_part(part, outside)
                before = self.outside_tree(outside)
                result = self.run_launcher('--clean', str(self.proj))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('辿らずにスキップします', result.stdout)
                self.assertEqual(self.outside_tree(outside), before)
```

- [ ] **Step 2: 試験が落ちることを確かめる**

Run: `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch.ApprovalStoreSymlinkTests -v)`
Expected: 2 つとも FAIL（書く試験は外の mode が 700 になるか、外に `claude-project/` や `.json` ができる。清掃の試験は外の記録が消える）。

- [ ] **Step 3: `write_claude_project_record()` を直す**

subshell の中で `umask 077`、`mkdir -p -- "$CC_STATE_DIR"`、`state_dir_enter 1 mcp-approvals claude-project`（rc が 0 以外なら、rc 1 のとき「置き場の途中（mcp-approvals か claude-project）が symlink かディレクトリでない」と分かる文を stderr に出して止める）、`tmp=$(mktemp ./.tmp.XXXXXX)`、`chmod 600`、書き込み、`mv -f -- "$tmp" "./$PROJECT_NAME.json"`。trap による一時ファイルの後始末と、失敗時の今の `ERROR: Claude project 設定の承認記録を書けません: …。起動を中止します` は残す。絶対パスの `mkdir -p "$CLAUDE_PROJECT_APPROVAL_DIR"`・`chmod 700 "$MCP_APPROVAL_STORE" …`・`mktemp "$CLAUDE_PROJECT_APPROVAL_DIR/…"` を消す。

- [ ] **Step 4: 既存の書き込みの失敗の試験の fake `mv` を直す**

Step 3 で `mv` の引数が相対パス（`./.tmp.XXXXXX`・`./<名前>.json`）になるので、`test_record_write_failure_keeps_old_record_and_cleans_temp` の fake `mv`（`case "$*" in *claude-project*) exit 1`）は当たらず、記録が書き換わって赤になる。判定を cwd で見る形（`case "$(pwd)" in */claude-project) exit 1 ;; esac`）に直す。直した後、判定の行を一時的に外すとこの試験が赤になることを一度確かめてから戻す（偽の合格でないこと）。

- [ ] **Step 5: `clean_state_entry()` を足し、`clean_project()` で使う**

Claude の記録は `clean_state_entry "Claude project 設定の承認記録" "$CLAUDE_PROJECT_APPROVAL_RECORD" "$PROJECT_NAME.json" mcp-approvals claude-project`。身元情報は `clean_state_entry "起動の身元情報の置き場" "$LAUNCH_IDENTITY_DIR" "$PROJECT_NAME" launch-identity`（`identity_rc` と `case` を消す）。`export -n` の一覧から使わなくなった名前（`identity_rc` など）を外し、新しい関数の `local` の名前を足す。

- [ ] **Step 6: 試験が通ることを確かめる**

Run: `./lint.sh` と `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch test_c3c_launch.LaunchIdentityTests test_c3c_internal_names)`
Expected: `lint OK`、`OK`。

- [ ] **Step 7: Commit**

```bash
git add -- c3c tests/test_claude_project_launch.py
git commit -m "fix: Claude の project 設定の承認記録の置き場で symlink を辿らない（#284）"
```

### Task 3: MCP の承認の記録を辿らずに書き・消す

**Files:**
- Modify: `c3c`（`check_mcp_approval()` の承認時、新しい関数 `write_mcp_approval_record()`、`clean_project()` の MCP の記録の削除、冒頭の `export -n` の一覧）
- Test: `tests/test_claude_project_launch.py`（`ApprovalStoreSymlinkTests` に足す）

**Interfaces:**
- Consumes: `state_dir_enter`（Task 1）、`clean_state_entry` と試験の補助（Task 2）
- Produces: `write_mcp_approval_record <hash>` — `write_claude_project_record()` と同じ形で、subshell の中で `umask 077`、`mkdir -p -- "$CC_STATE_DIR"`、`state_dir_enter 1 mcp-approvals` に入り、`./.tmp.XXXXXX` に `printf '%s' "<hash>"`（今と同じく末尾の改行なし）を書いて 600 にし、`mv -f -- "$tmp" "./$PROJECT_NAME"`。失敗したら `ERROR: MCP の承認記録を書けません: $MCP_APPROVAL_RECORD。起動を中止します`（途中の段のときは、それと分かる文を前に出す）で exit 1。

- [ ] **Step 1: 失敗する試験を書く**

`ApprovalStoreSymlinkTests` に足す。MCP の確認に届くよう、`use_mcp()` で `.mcp.json` に stdio のサーバーを置き、Claude の project 設定ゲートを `count=0` で素通りさせる（`test_zero_count_passes_without_record` と同じ）。

```python
    def use_mcp(self):
        if shutil.which('jq') is None:
            self.skipTest('jq がないため .mcp.json ゲートに到達しない')
        (self.proj / '.mcp.json').write_text('{"mcpServers": {"s": {"command": "x"}}}\n')
        self.state['claude_preflight'] = {'stdout': claude_protocol(count=0)}

    def fail_mv_in(self, directory_name):
        """cwd が directory_name のディレクトリのときだけ失敗する mv を PATH の先に置く。"""
        real_mv = shutil.which('mv')
        fake = self.bin / 'mv'
        fake.write_text(f'#!/bin/sh\ncase "$(pwd)" in */{directory_name}) exit 1 ;; esac\nexec {real_mv} "$@"\n')
        fake.chmod(0o755)

    def test_mcp_record_written_as_private_regular_file(self):
        self.use_mcp()
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stderr)
        record = self.store / self.project_name()
        self.assertTrue(record.is_file() and not record.is_symlink())
        self.assertRegex(record.read_text(), r'\A[0-9a-f]{64}\Z')
        self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.store.stat().st_mode), 0o700)
        self.assertEqual(list(self.store.glob('.tmp.*')), [])
        self.assertEqual(self.main_runs()[0]['env']['MCP_APPROVAL_FILE'], str(record))

    def test_mcp_record_write_does_not_follow_store_symlink(self):
        self.use_mcp()
        outside = self.make_outside('outside')
        self.link_part('mcp-approvals', outside)
        before = self.outside_tree(outside)
        result = self.launch(tty=True, answer='y')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('symlink', result.stderr)
        self.assertEqual(self.main_runs(), [])
        self.assertEqual(self.outside_tree(outside), before)

    def test_mcp_record_leaf_symlink_is_replaced_not_followed(self):
        self.use_mcp()
        self.store.mkdir(parents=True)
        target = self.root / 'target'
        target.write_text('secret\n')
        target.chmod(0o644)
        record = self.store / self.project_name()
        record.symlink_to(target)
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_text(), 'secret\n')
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
        self.assertFalse(record.is_symlink())
        self.assertRegex(record.read_text(), r'\A[0-9a-f]{64}\Z')

    def test_mcp_record_write_failure_keeps_old_record_and_cleans_temp(self):
        self.use_mcp()
        self.store.mkdir(parents=True)
        record = self.store / self.project_name()
        record.write_text('0' * 64)
        self.fail_mv_in('mcp-approvals')
        result = self.launch(tty=True, answer='y')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(record.read_text(), '0' * 64)
        self.assertEqual(list(self.store.glob('.tmp.*')), [])
        self.assertEqual(self.main_runs(), [])

    def test_clean_project_removes_mcp_record_and_keeps_others(self):
        self.store.mkdir(parents=True)
        record = self.store / self.project_name()
        record.write_text('a' * 64)
        other = self.store / 'other-0123456789ab'
        other.write_text('b' * 64)
        result = self.run_launcher('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(record.exists())
        self.assertEqual(other.read_text(), 'b' * 64)

    def test_clean_does_not_follow_mcp_store_symlink(self):
        outside = self.make_outside('outside')
        (outside / self.project_name()).write_text('a' * 64)
        self.link_part('mcp-approvals', outside)
        before = self.outside_tree(outside)
        result = self.run_launcher('--clean', str(self.proj))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('辿らずにスキップします', result.stdout)
        self.assertEqual(self.outside_tree(outside), before)
```

- [ ] **Step 2: 試験が落ちることを確かめる**

Run: `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch.ApprovalStoreSymlinkTests -v)`
Expected: `test_mcp_record_write_does_not_follow_store_symlink`（外の mode が 700 になる）・`test_mcp_record_leaf_symlink_is_replaced_not_followed`（外のファイルが上書きされる）・`test_mcp_record_write_failure_keeps_old_record_and_cleans_temp`（今の実装は `mv` を使わず `printf >` で書くので古い記録が残らない）・`test_clean_does_not_follow_mcp_store_symlink`（外の記録が消える）が FAIL。`test_mcp_record_written_as_private_regular_file` と `test_clean_project_removes_mcp_record_and_keeps_others` は今の実装でも PASS（回帰の見張り）。Task 2 の 2 つは PASS。

- [ ] **Step 3: `write_mcp_approval_record()` を足し、`check_mcp_approval()` の承認時の `mkdir -p`・`chmod 700`・`printf >`・`chmod 600` をその呼び出しに置き換える**

`export -n` の一覧に新しい関数の `local` の名前を足す（すでにある名前は足さない）。

- [ ] **Step 4: `clean_project()` の MCP の記録の削除を `clean_state_entry "MCP 承認記録" "$MCP_APPROVAL_RECORD" "$PROJECT_NAME" mcp-approvals` にする**

- [ ] **Step 5: 試験が通ることを確かめる**

Run: `./lint.sh` と `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch test_c3c_launch test_launch_preflight test_c3c_internal_names)`
Expected: `lint OK`、`OK`。

- [ ] **Step 6: Commit**

```bash
git add -- c3c tests/test_claude_project_launch.py
git commit -m "fix: MCP の承認記録の置き場と記録のファイルで symlink を辿らない（#284）"
```

### Task 4: 文書を揃え、全体を確かめる

**Files:**
- Modify: `docs/development-invariants.md`（26 行目の MCP の承認記録の項、28 行目の Claude の project 設定の承認記録の項、48 行目の身元情報の項の `--clean <dir>`〈`clean_project()`〉の箇所）
- Modify: `README.md`（「TOFU による確認の省略」の段落、「リポジトリの Claude 設定の確認」の箇条、「変更後の確認」の project 設定ゲートの段落と起動の身元情報の段落）
- Modify（要るときだけ）: `SECURITY-CLAIMS.md`（114 行目あたりの「承認記録（protocol と hash だけ）はホスト側に atomic に書き」）

- [ ] **Step 1: 不変条件に書く**

26・28 行目の項に、次の趣旨を足す: 承認の記録の置き場の `mcp-approvals` と `claude-project` の段では symlink を辿らない。書き込み（`write_mcp_approval_record()`・`write_claude_project_record()`）と `--clean <dir>`（`clean_project()` の `clean_state_entry()`）は、subshell の中で `state_dir_enter()` を通して入り、相対パスで行う。記録は同じディレクトリの一時ファイルから `mv` で置き換える（記録のファイルが symlink でもリンク先を書かない）。絶対パスの `mkdir -p`・`chmod`・`printf >`・`rm -f` に戻さない。途中の段が symlink なら、承認を書く場面は起動を止め、`--clean <dir>` はスキップする。読む処理と `:ro` の bind は絶対パスのまま（身元情報の置き場と同じ限界）。48 行目の項の `--clean <dir>` の削除の説明を、`clean_state_entry()` を通す形に合わせる。

- [ ] **Step 2: README に書く**

「リポジトリの Claude 設定の確認」の箇条（「承認記録は `--clean <ディレクトリ>`…で消える」の前後）に 1 項: 承認の記録の置き場の途中（`mcp-approvals`・`claude-project`）が symlink かディレクトリでないときは、承認を記録せずに起動を止め、`--clean <ディレクトリ>` はその記録を消さずにスキップする。MCP の承認（「TOFU による確認の省略」の段落）も同じであることを 1 文で書く。限界として、記録を読む処理とコンテナへの bind は置き場のパスで開く（置き場に届く rw のマウントを持つコンテナが動いている間は向け替えられうる）。「変更後の確認」の project 設定ゲートの段落に、`write_mcp_approval_record()`・`write_claude_project_record()`・`clean_state_entry()`・`state_dir_enter()` の変更も `--launcher-only`（`tests/test_claude_project_launch.py` の `ApprovalStoreSymlinkTests`）に含むと足す。起動の身元情報の段落の関数の列挙に `clean_state_entry()` を足す。

- [ ] **Step 3: SECURITY-CLAIMS を照らす**

Run: `grep -n 'mcp-approvals\|承認記録\|launch-identity\|state ディレクトリ' SECURITY-CLAIMS.md`
保証する動作に承認の記録の書き方を書いている行（114 行目あたり）があれば、「置き場の途中の symlink を辿らずに」を足して README と揃える。保証の範囲を広げる書き方（読む処理や bind まで守る、など）はしない。

- [ ] **Step 4: 全体の確認**

Run: `./lint.sh` と `TMPDIR=/tmp ./test-build.sh --launcher-only`
Expected: `lint OK`、`--launcher-only` の末尾が全件成功（`test_c3c_internal_names.py` の行を含む）。shellcheck・ruff の版の WARNING が出たら、版を報告に書く（README「変更後の確認」）。

- [ ] **Step 5: Commit**

```bash
git add -- README.md docs/development-invariants.md SECURITY-CLAIMS.md
git commit -m "docs: 承認の記録の置き場で symlink を辿らないことを不変条件と README に書く（#284）"
```

（`SECURITY-CLAIMS.md` を変えなかったら `git add` から外す。）

### Task 5: PR 前の二重レビューと PR

- [ ] **Step 1: PR 前の二重レビュー（区分が境界のため）**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

対象は `22fa90f..HEAD`。`~/.agents/skills/claude-review/SKILL.md` と `~/.agents/skills/codex-review/SKILL.md`（`--provider openai -m gpt-6.2-sol -C <worktree>`。差分は root の外のファイルにして `-r` で渡す）の手順で、グローバル指示の既定の順（初回は Claude → Codex）で続けて background で起動する。ホストのセッションの初回なので、グローバル指示「Sol と Astra（6.3）の並走」の対象（台帳の `- 数える:` が 5 未満で照合が合えば、`-m gpt-6.3-astra -t 900` を Sol の直後に起動）。結果は receiving-code-review で受け、Critical・Important を直して確認限定巡を終える。初回は `~/.agents/skills/review-data/SKILL.md` の表と、vault の台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に記録する。

- [ ] **Step 2: 完了前の確認**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh`、`TMPDIR=/tmp ./test-build.sh --launcher-only`、`git status --short`
Expected: `lint OK`、全件成功、作業ツリーが clean。

- [ ] **Step 3: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch

push して PR を作る選択肢を選ぶ。push の前に承認者に確かめる。PR 本文に `Closes #284`、判定、未対応の Minor、Astra を並べたかを書き、Claude と Codex のレビューの全文を、ホストの絶対パスを外してから PR コメントに投稿する。PR 後の二重レビューとマージは、作成に関わっていない対話セッションが担う（handover で渡す）。

- [ ] **Step 4: SemVer の判定を添える**

利用者から見える振る舞いの変化は、置き場が差し替えられた異常なときだけ（起動を止める・清掃をスキップする）。root `AGENTS.md` の基準でタグを提案するか（するなら PATCH の番号案）を、PR 本文に 1 行書く。タグは作らない。

## 計画レビューの記録

（レビューの後に書く）

区分: 境界（セキュリティ境界。state ディレクトリの外へ効く作成・`chmod`・削除・上書きを止め、`docs/development-invariants.md` の不変条件を変えるため。計画・実装完了時・PR 後の 3 段の二重レビュー）

推奨実装: Opus（ホストの Claude の新しいセッション。handover で渡す）。判定順の 1〜5 には当たらず 6 で Claude だが、Sonnet でなく Opus にするのは、セキュリティ境界の変更でグローバル指示の「Opus を推す条件」に当たるため。Codex は c3c では専らレビュアーとして使う（2026-11-06 jj1xgo の方針）。実行方法は executing-plans（Task が 5 つで、Task 2・3 が `state_dir_enter()`・`clean_state_entry()`・試験の補助を通じて前の Task に依存し、1 セッションに収まるため）。
