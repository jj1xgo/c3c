# 承認の記録の置き場で symlink を辿らない（#284）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** state ディレクトリの下の 2 つの承認の記録（MCP の承認、Claude の project 設定の承認）の作成・`chmod`・書き込み・削除が、途中の段や記録のファイルの symlink を辿って state ディレクトリの外に効かないようにする。

**Architecture:** PR #283 の `launch_identity_enter()` を、名前を `state_dir_enter()` に変えて state ディレクトリの下の置き場に共通で使う（振る舞いはそのまま）。2 つの承認の記録の書き込みと `--clean <dir>` の削除を、subshell の中で `state_dir_enter()` を通して入った先の相対パスで行う。MCP の承認の記録は、Claude の project 設定の記録と同じ「同じディレクトリの一時ファイルから `mv -fT` で置き換える」書き方にする（`-T` で、記録の位置がディレクトリへの symlink でもその中へ移さない）。

**Tech Stack:** bash（`c3c`）、Python unittest（`tests/test_claude_project_launch.py`、`tests/test_c3c_launch.py`、`tests/test_c3c_internal_names.py`）

**Spec:** `docs/superpowers/specs/2026-12-14-state-dir-symlink-284-design.md`（ブランチ `worktree-state-dir-symlink-284`、af6dbd4。jj1xgo が 2026-12-14 に承認）

**作業場所:** worktree `<checkout>/.claude/worktrees/state-dir-symlink-284`（ブランチ `worktree-state-dir-symlink-284`。main 22fa90f から作成済み。以下 `<worktree>`）。普段の checkout（`<checkout>`）は main のまま触らない（ほかのプロジェクトの起動にも `<checkout>/c3c` を使うため）。この計画ファイルは承認の後、`docs/superpowers/plans/2026-12-14-state-dir-symlink-284.md` に写して commit する。

**単体試験の走らせ方:** `<worktree>` で `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest <モジュール名かクラス名>...)`。試験のファイルは `from test_launch_preflight import LaunchCase` で隣のファイルを読むので、`tests` の中から走らせる。`TMPDIR=/tmp` は README「変更後の確認」のとおり（#288 の偽の赤を避ける）。検証のコマンドは 1 つずつ走らせ、それぞれの終了コードを控える。Expected と違ったら（赤になるはずの試験が通る、別の理由で落ちる、`jq` が無くて MCP の試験が skip になるなど）、その Step で止まって承認者に報告する（skip は `not run` として扱い、緑へ進まない）。

## Context

Issue #284。ホストの state ディレクトリ（`~/.local/state/c3c`）に書き込める者（ホストの利用者か、そこへ届く rw のマウントを持つコンテナ）が `mcp-approvals` などを symlink に差し替えておくと、次にホストで c3c を動かしたとき、`mkdir -p`・`chmod 700`・`rm -f`・`printf >` がリンク先に効く。起票（main 5d75d86）の後に v22 で Codex の承認の記録を外したので、残る対象は MCP の承認の記録（`check_mcp_approval()` の承認時、`clean_project()`）と Claude の project 設定の承認の記録（`write_claude_project_record()`、`clean_project()`）。設計の段で、MCP の承認の記録のファイル自体が symlink だと `printf >` がリンク先を上書きすることも見つけた。計画レビューで、記録の位置がディレクトリへの symlink だと `mv`（`-T` なし）がリンク先のディレクトリへ一時ファイルを移すことも分かった（Claude の記録では今の main にもある）。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に読み込む）
- `c3c` を変える前に `docs/development-invariants.md` の 26・28・48 行目の項（MCP の承認記録、Claude の project 設定の承認記録、起動の身元情報）を読む。
- `CC_STATE_DIR` 自体は symlink を辿ってよい（今の決まりのまま）。`mkdir -p -- "$CC_STATE_DIR"` はそのまま使う。
- 範囲の外（変えない）: 記録を読む処理（`compute_mcp_state()` と `check_claude_project_approval()` の `-f`・`cat`、`--check` の読み取り）、コンテナへの `:ro` の bind、引数なしの `--clean`（`clean_all()` の `rm -rf "$CC_STATE_DIR/mcp-approvals"` は最後の段が symlink ならリンクだけを消す）、`report_leftover_place()`。
- 範囲の外（限界として文書に書く）: c3c が動いている間に、置き場に書き込める別の主体（置き場に届く rw のマウントを持つ、動いているコンテナ）が、入った後の置き場の中の名前（一時ファイル `.tmp.*` など）を差し替える競合。身元情報の置き場の README の限界（「置き場に届く rw のマウントを持つ別のコンテナが動いている間は…向け替えられうる」）と同じ扱いにする。防ぐのは、起動の前に置かれた symlink と、途中の段の確かめた後の差し替え（`state_dir_enter()` の照合）まで。
- 途中の段が symlink かディレクトリでないとき: 承認を書く場面は `ERROR:` を出して起動を止める（exit 1）。`--clean <dir>` は辿らずにスキップしたと表示して続ける（rc 0）。
- 記録の置き換えは `mv -fT --`（`-T` を外さない）。記録の位置が実体のディレクトリなら `mv` が失敗し、書く場面は起動を止める。
- `c3c` に変数を足したり消したりしたら（`local` の名前も含む）、冒頭の `export -n \` の一覧（#292。上がグローバル、下がそれ以外で、それぞれ ABC 順）を直し、`test_c3c_internal_names` を走らせる。#296 の読めない形（展開を含むヒアドキュメントの区切り、`$'…'` の区切り、添字の中の代入）を使わない。
- 挙動を変えた commit には、その挙動の README の該当節と `docs/development-invariants.md` の更新を同じ commit に入れる（root `AGENTS.md`）。
- ファイルを編集したら、そのターン内で `./lint.sh` を実行し、rc 0・警告ゼロを確かめる。
- 日本語で書く。commit メッセージは `fix:`・`test:`・`docs:`・`refactor:` の前置きの後に日本語で、末尾に `（#284）` を付ける。
- commit は worktree のブランチへの Task 1〜4（Task 4 は変更があるときだけ）。この計画の承認と実装者の指定で承認済みとする。push は Task 5 で承認者に確かめる。

## Review Focus

1. **記録のファイル自体が symlink**（ファイルへ、ディレクトリへ）: 承認しても外の中身と mode は変わらず、記録は通常のファイルに置き換わる → Task 3 の `test_mcp_record_leaf_symlink_is_replaced_not_followed`（ファイルへ・ディレクトリへの 2 つの subTest）と Task 2 の `test_claude_record_leaf_dir_symlink_is_replaced_not_followed`。
2. **`claude-project` だけが symlink / 途中の段が通常のファイル**: 承認が止まり、外も置かれたファイルも変わらない → Task 2 の `test_claude_record_write_does_not_follow_store_symlink`（`claude-project`・`mcp-approvals`・`file` の subTest）と Task 3 の `test_mcp_record_write_does_not_follow_store_symlink`（`link`・`file` の subTest）。
3. **`mcp-approvals`・`claude-project` がまだ無い初回の承認**: 段を作ってから入るので、承認が通る（`CC_STATE_DIR` は `record_project_in_ledger()` が先に作る）→ 新しい HOME で走る既存の Claude の承認の試験と、Task 3 の `test_mcp_record_written_as_private_regular_file`。
4. **書き込みの途中の失敗 / 記録の位置が実体のディレクトリ**: 一時ファイルを残さず、前の記録（ディレクトリならその中身）を残して止まる → 既存の `test_record_write_failure_keeps_old_record_and_cleans_temp`（Claude。Task 2 で fake `mv` の当て方を直す）、Task 3 の `test_mcp_record_write_failure_keeps_old_record_and_cleans_temp` と `test_mcp_record_position_is_real_dir_stops`。
5. **清掃で記録の位置が symlink か実体のディレクトリ / 途中の段が通常のファイルか確かめた後に差し替わる**: symlink はリンクだけを消し、実体のディレクトリは中身ごと残し、途中の段では辿らずにスキップする → Task 3 の `test_clean_record_position_link_or_dir`、Task 2 の `test_clean_skips_when_store_is_a_file_or_swapped`。書く場面の差し替えは Task 2 の `test_claude_record_write_stops_when_store_swapped_after_check`。

---

### Task 0: 基準の確認

- [ ] **Step 1: worktree と基点を確かめる**

Run: `git -C <worktree> status -sb` と `git -C <worktree> log --oneline -3`
Expected: `## worktree-state-dir-symlink-284`（未コミットの変更なし）。log は上から、計画の commit、af6dbd4（設計）、22fa90f。

- [ ] **Step 2: 変更前の試験が通ることを確かめる**

Run: `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch test_c3c_launch.LaunchIdentityTests test_launch_preflight.LaunchIdentityPreflightTests test_c3c_internal_names)` と `command -v jq`
Expected: `OK`（skip はあってよい）、`jq` のパスが出る。赤があるか `jq` が無ければ、実装に入らず承認者に報告する。

### Task 1: `launch_identity_enter()` を `state_dir_enter()` に改名する（振る舞いは変えない）

**Files:**
- Modify: `c3c`（関数 `launch_identity_enter()` と注釈、呼び出し 3 か所: `clean_project()`・`prepare_launch_identity()`・`cleanup_launch_identity()`、`launch_identity_check_dir()` の注釈）
- Modify: `docs/development-invariants.md`（48 行目の項の `launch_identity_enter()`）
- Modify: `README.md`（「変更後の確認」の起動の身元情報の段落〈`launch_identity_enter()` を列挙している 915 行目あたり〉）
- Modify: `tests/test_c3c_launch.py`（2321 行目あたりの注釈）

**Interfaces:**
- Produces: `state_dir_enter <create: 0|1> <段>...` — cwd を変えるので subshell の中で呼ぶ。`CC_STATE_DIR` に `cd -P` で入り（ここは辿る）、各段を lstat でディレクトリと確かめ、入った先の `stat -c '%d:%i' .` がそれと同じことを確かめる。`create=1` なら無い段を `mkdir -m 700` で作り、入った後に `chmod 700 .`。rc: 入れたら 0。`CC_STATE_DIR` に入れないか、段の lstat に失敗した（無い、読めない）ら 2。それ以外（symlink、ディレクトリでない、入れない、入った先が違う、chmod できない）は 1。今の `launch_identity_enter()` と同じ。

- [ ] **Step 1: 関数名と呼び出し・注釈・文書の参照を `state_dir_enter` に置き換える**

関数の注釈の 1 行目は「state ディレクトリ（CC_STATE_DIR。ここは symlink を辿ってよい）の下の置き場へ 1 段ずつ入る。起動の身元情報と承認の記録の置き場で使う。」の趣旨に直し、rc 2 の説明を上の Interfaces に合わせる。本体は変えない（`local` の名前も変えないので、`export -n` の一覧は変わらない）。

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
- Modify: `README.md`（「リポジトリの Claude 設定の確認」の箇条、「変更後の確認」の project 設定ゲートの段落と起動の身元情報の段落）
- Modify: `docs/development-invariants.md`（28 行目の Claude の project 設定の承認記録の項、48 行目の身元情報の項の `--clean <dir>`〈`clean_project()`〉の箇所）
- Test: `tests/test_claude_project_launch.py`（`ClaudeProjectLaunchCase` に補助を足す、新しいクラス `ApprovalStoreSymlinkTests(ClaudeProjectLaunchCase)`、既存の `test_record_write_failure_keeps_old_record_and_cleans_temp`）

**Interfaces:**
- Consumes: `state_dir_enter`（Task 1）
- Produces: `clean_state_entry <表示名> <表示パス> <file|tree> <消す相対名> <段>...` — `clean_project()` の中の state ディレクトリの下の削除を共通にする関数。`echo "<表示名>を削除します: <表示パス>"` の後、subshell で `state_dir_enter 0 <段>...` に入り、`file` なら `rm -f -- "./<消す相対名>"`、`tree` なら `rm -rf -- "./<消す相対名>"`（失敗したら rc 3）。rc 0「削除しました。」、2「見つからないのでスキップします。」、3「削除できないのでスキップします。」、それ以外「置き場の途中（<段を「か」でつないだもの>）が symlink かディレクトリでないので、辿らずにスキップします。」を表示し、常に rc 0。承認の記録は `file`（記録の位置が symlink ならリンクだけを消し、実体のディレクトリなら消さずに「削除できない」）、身元情報の置き場は `tree`。今の身元情報の削除（`clean_project()` の `identity_rc` の `case`）もこの関数に置き換える（表示は今と同じ文になる）。
- Produces（試験の補助。Task 3 も使う）: `ClaudeProjectLaunchCase.fail_mv_in(directory_name)`、`ApprovalStoreSymlinkTests` の `outside_tree(top)`・`make_outside(name)`・`reset_store()`・`link_part(part, outside)`。

- [ ] **Step 1: 失敗する試験を書く**

`tests/test_claude_project_launch.py` の先頭に `import shlex` と `import stat` を足す。`ClaudeProjectLaunchCase` に次の補助を足す。

```python
    def fail_mv_in(self, directory_name):
        """cwd が directory_name のディレクトリのときだけ失敗する mv を PATH の先に置く（c3c は入った先で相対パスの mv を呼ぶ）。"""
        real_mv = shutil.which('mv')
        fake = self.bin / 'mv'
        fake.write_text(f'#!/bin/sh\ncase "$(pwd)" in */{directory_name}) exit 1 ;; esac\nexec {real_mv} "$@"\n')
        fake.chmod(0o755)
```

次のクラスを足す。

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
        if self.store.is_symlink() or self.store.is_file():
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
        for part in ('mcp-approvals', 'claude-project', 'file'):
            with self.subTest(part=part):
                outside = self.make_outside('outside-' + part)
                if part == 'file':
                    # 途中の段（claude-project）が通常のファイル。置いたファイルは変わらない。
                    self.reset_store()
                    self.store.mkdir(parents=True)
                    (self.store / 'claude-project').write_text('not a dir\n')
                else:
                    self.link_part(part, outside)
                before = self.outside_tree(outside)
                result = self.launch(tty=True, answer='y')
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('symlink', result.stderr)
                self.assertEqual(self.main_runs(), [])
                self.assertEqual(self.outside_tree(outside), before)
                if part == 'file':
                    self.assertEqual((self.store / 'claude-project').read_text(), 'not a dir\n')

    def swap_after_stat(self, component, outside):
        """state_dir_enter() が段 component を lstat した直後（cd の前）に、その段を outside への symlink に差し替える stat を置く。"""
        real_stat = shutil.which('stat')
        marker = self.root / ('swapped-' + component)
        q = shlex.quote
        fake = self.bin / 'stat'
        fake.write_text('#!/bin/sh\n'
                        f'out=$({q(real_stat)} "$@"); rc=$?\n'
                        f'case "$*" in *"-- ./{component}")\n'
                        f'  if [ ! -e {q(str(marker))} ]; then\n'
                        f'    : > {q(str(marker))}\n'
                        f'    mv -- ./{component} ./{component}.moved && ln -s {q(str(outside))} ./{component}\n'
                        '  fi ;;\n'
                        'esac\n'
                        'printf "%s\\n" "$out"\n'
                        'exit $rc\n')
        fake.chmod(0o755)
        return marker

    def test_claude_record_write_stops_when_store_swapped_after_check(self):
        # 段を lstat で確かめた後、cd の前に mcp-approvals が symlink に差し替わっても、入った先の device と inode の照合で止まる。
        outside = self.make_outside('outside')
        self.reset_store()
        self.store.mkdir(parents=True)
        marker = self.swap_after_stat('mcp-approvals', outside)
        before = self.outside_tree(outside)
        result = self.launch(tty=True, answer='y')
        self.assertTrue(marker.exists(), '差し替えが起きていない')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.main_runs(), [])
        self.assertEqual(self.outside_tree(outside), before)

    def test_claude_record_position_is_real_dir_stops(self):
        # 記録の位置が実体のディレクトリなら、mv -T が失敗して起動を止め、ディレクトリの中身を残す。
        record = self.claude_record()
        (record / 'inner').mkdir(parents=True)
        (record / 'inner' / 'data').write_text('data\n')
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.main_runs(), [])
        self.assertEqual((record / 'inner' / 'data').read_text(), 'data\n')
        self.assertEqual(list(record.parent.glob('.tmp.*')), [])
        self.assertEqual(list(record.rglob('.tmp.*')), [])

    def test_clean_skips_when_store_is_a_file_or_swapped(self):
        # 途中の段が通常のファイルのときと、lstat の後に symlink へ差し替わったときも、清掃は辿らずにスキップする。
        for case in ('file', 'swapped'):
            with self.subTest(case=case):
                outside = self.make_outside('outside-' + case)
                victim = outside / 'claude-project' / (self.project_name() + '.json')
                victim.parent.mkdir()
                victim.write_text('{}')
                self.reset_store()
                self.store.parent.mkdir(parents=True, exist_ok=True)
                (self.bin / 'stat').unlink(missing_ok=True)
                if case == 'file':
                    self.store.write_text('not a dir\n')
                else:
                    self.store.mkdir()
                    marker = self.swap_after_stat('mcp-approvals', outside)
                before = self.outside_tree(outside)
                result = self.run_launcher('--clean', str(self.proj))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('辿らずにスキップします', result.stdout)
                self.assertEqual(self.outside_tree(outside), before)
                if case == 'file':
                    self.assertEqual(self.store.read_text(), 'not a dir\n')
                else:
                    self.assertTrue(marker.exists(), '差し替えが起きていない')

    def test_claude_record_leaf_dir_symlink_is_replaced_not_followed(self):
        # 記録の位置を外のディレクトリへの symlink にする。mv -T なら外へ移さず、リンクを記録で置き換える。
        outside = self.make_outside('outside')
        record = self.claude_record()
        record.parent.mkdir(parents=True)
        record.symlink_to(outside)
        before = self.outside_tree(outside)
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.outside_tree(outside), before)
        self.assertFalse(record.is_symlink())
        self.assertTrue(record.is_file())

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
Expected: 次が FAIL。`test_claude_record_write_does_not_follow_store_symlink`（外の mode が 700 になるか、外に `claude-project/` や `.json` ができる。`file` の subTest は今の `mkdir -p` が失敗して止まるので `symlink` の文が無い）、`test_claude_record_write_stops_when_store_swapped_after_check`（今の実装は `stat -- ./mcp-approvals` を呼ばないので差し替えが起きない）、`test_claude_record_leaf_dir_symlink_is_replaced_not_followed`（一時ファイルが外へ移る）、`test_clean_does_not_follow_claude_store_symlink`（外の記録が消える）、`test_clean_skips_when_store_is_a_file_or_swapped`（`file` は今の絶対パスの `rm -f` の表示に `辿らずにスキップします` が出ない。`swapped` は差し替えが起きない）。`test_claude_record_position_is_real_dir_stops` は今の実装でも `mv` がディレクトリの中へ一時ファイルを移して rc 0 になるので FAIL。一覧と違えば止まって報告する。

- [ ] **Step 3: `write_claude_project_record()` を直す**

subshell の中で `umask 077`、`mkdir -p -- "$CC_STATE_DIR"`、`state_dir_enter 1 mcp-approvals claude-project`（rc が 0 以外なら、`ERROR: Claude project 設定の承認記録の置き場の途中（mcp-approvals か claude-project）が symlink かディレクトリでないか、入れません: <CLAUDE_PROJECT_APPROVAL_DIR>` を stderr に出して止める）、`tmp=$(mktemp ./.tmp.XXXXXX)`、`chmod 600`、書き込み、`mv -fT -- "$tmp" "./$PROJECT_NAME.json"`。trap による一時ファイルの後始末と、失敗時の今の `ERROR: Claude project 設定の承認記録を書けません: …。起動を中止します` は残す。絶対パスの `mkdir -p "$CLAUDE_PROJECT_APPROVAL_DIR"`・`chmod 700 "$MCP_APPROVAL_STORE" …`・`mktemp "$CLAUDE_PROJECT_APPROVAL_DIR/…"` を消す。

- [ ] **Step 4: 既存の書き込みの失敗の試験の fake `mv` を直す**

Step 3 で `mv` の引数が相対パス（`./.tmp.XXXXXX`・`./<名前>.json`）になるので、`test_record_write_failure_keeps_old_record_and_cleans_temp` の fake `mv`（`case "$*" in *claude-project*) exit 1`）は当たらず、記録が書き換わって赤になる。fake `mv` の 4 行を `self.fail_mv_in('claude-project')` に置き換える。直した後、`fail_mv_in` の `case` の行を一時的に外すとこの試験が赤になることを一度確かめてから戻す（偽の合格でないこと）。

- [ ] **Step 5: `clean_state_entry()` を足し、`clean_project()` で使う**

Claude の記録は `clean_state_entry "Claude project 設定の承認記録" "$CLAUDE_PROJECT_APPROVAL_RECORD" file "$PROJECT_NAME.json" mcp-approvals claude-project`。身元情報は `clean_state_entry "起動の身元情報の置き場" "$LAUNCH_IDENTITY_DIR" tree "$PROJECT_NAME" launch-identity`（`identity_rc` と `case` を消す）。`export -n` の一覧から使わなくなった名前（`identity_rc` など）を外し、新しい関数の `local` の名前を足す。

- [ ] **Step 6: README と不変条件を同じ commit で直す**

`docs/development-invariants.md` の 28 行目の項に次の趣旨を足す: 置き場の `mcp-approvals` と `claude-project` の段では symlink を辿らない。書き込み（`write_claude_project_record()`）と `--clean <dir>`（`clean_project()` の `clean_state_entry()`）は、subshell の中で `state_dir_enter()` を通して入り、相対パスで行う。記録は同じディレクトリの一時ファイルから `mv -fT` で置き換える（`-T` を外さない。記録の位置がディレクトリへの symlink でもその中へ移さない）。絶対パスの `mkdir -p`・`chmod`・`rm -f` に戻さない。途中の段が symlink かディレクトリでなければ、書く場面は起動を止め、`--clean <dir>` はスキップする。読む処理と `:ro` の bind は絶対パスのまま（身元情報の置き場と同じ限界。動いている間の置き場の中の名前の差し替えも同じ）。48 行目の項の `--clean <dir>` の削除の説明を、`clean_state_entry()` を通す形に合わせる。
README の「リポジトリの Claude 設定の確認」の箇条（「承認記録は `--clean <ディレクトリ>`…で消える」の前後）に 1 項: 承認の記録の置き場の途中（`mcp-approvals`・`claude-project`）が symlink かディレクトリでないときは、承認を記録せずに起動を止め、`--clean <ディレクトリ>` はその記録を消さずにスキップする。限界として、記録を読む処理とコンテナへの bind は置き場のパスで開き、置き場に届く rw のマウントを持つコンテナが動いている間は向け替えられうる。「変更後の確認」の project 設定ゲートの段落に、`write_claude_project_record()`・`clean_state_entry()`・`state_dir_enter()` の変更も `--launcher-only`（`tests/test_claude_project_launch.py` の `ApprovalStoreSymlinkTests`）に含むと足す。起動の身元情報の段落の関数の列挙に `clean_state_entry()` を足す。

- [ ] **Step 7: 試験が通ることを確かめる**

Run: `./lint.sh` と `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch test_c3c_launch.LaunchIdentityTests test_c3c_internal_names)`
Expected: `lint OK`、`OK`。

- [ ] **Step 8: Commit**

```bash
git add -- c3c README.md docs/development-invariants.md tests/test_claude_project_launch.py
git commit -m "fix: Claude の project 設定の承認記録の置き場で symlink を辿らない（#284）"
```

### Task 3: MCP の承認の記録を辿らずに書き・消す

**Files:**
- Modify: `c3c`（`check_mcp_approval()` の承認時、新しい関数 `write_mcp_approval_record()`、`clean_project()` の MCP の記録の削除、冒頭の `export -n` の一覧）
- Modify: `README.md`（「TOFU による確認の省略」の段落、「変更後の確認」の project 設定ゲートの段落）
- Modify: `docs/development-invariants.md`（26 行目の MCP の承認記録の項）
- Test: `tests/test_claude_project_launch.py`（`ApprovalStoreSymlinkTests` に足す）

**Interfaces:**
- Consumes: `state_dir_enter`（Task 1）、`clean_state_entry` と試験の補助（Task 2）
- Produces: `write_mcp_approval_record <hash>` — `write_claude_project_record()` と同じ形で、subshell の中で `umask 077`、`mkdir -p -- "$CC_STATE_DIR"`、`state_dir_enter 1 mcp-approvals`（rc が 0 以外なら `ERROR: MCP の承認記録の置き場の途中（mcp-approvals）が symlink かディレクトリでないか、入れません: <MCP_APPROVAL_STORE>` を出して止める）、`./.tmp.XXXXXX` に `printf '%s' "<hash>"`（今と同じく末尾の改行なし）を書いて 600 にし、`mv -fT -- "$tmp" "./$PROJECT_NAME"`。失敗したら一時ファイルを消し、`ERROR: MCP の承認記録を書けません: $MCP_APPROVAL_RECORD。起動を中止します` で exit 1。

- [ ] **Step 1: 失敗する試験を書く**

`ApprovalStoreSymlinkTests` に足す。MCP の確認に届くよう、`use_mcp()` で `.mcp.json` に stdio のサーバーを置き、Claude の project 設定ゲートを `count=0` で素通りさせる（`test_zero_count_passes_without_record` と同じ）。

```python
    def use_mcp(self):
        if shutil.which('jq') is None:
            self.skipTest('jq がないため .mcp.json ゲートに到達しない')
        (self.proj / '.mcp.json').write_text('{"mcpServers": {"s": {"command": "x"}}}\n')
        self.state['claude_preflight'] = {'stdout': claude_protocol(count=0)}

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
        for part in ('link', 'file'):
            with self.subTest(part=part):
                outside = self.make_outside('outside-' + part)
                if part == 'link':
                    self.link_part('mcp-approvals', outside)
                else:
                    self.reset_store()
                    self.store.parent.mkdir(parents=True, exist_ok=True)
                    self.store.write_text('not a dir\n')
                before = self.outside_tree(outside)
                result = self.launch(tty=True, answer='y')
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('symlink', result.stderr)
                self.assertEqual(self.main_runs(), [])
                self.assertEqual(self.outside_tree(outside), before)
                if part == 'file':
                    self.assertEqual(self.store.read_text(), 'not a dir\n')

    def test_mcp_record_leaf_symlink_is_replaced_not_followed(self):
        self.use_mcp()
        for kind in ('file', 'dir'):
            with self.subTest(kind=kind):
                self.reset_store()
                self.store.mkdir(parents=True)
                if kind == 'file':
                    target = self.root / 'target'
                    target.write_text('secret\n')
                    target.chmod(0o644)
                else:
                    target = self.make_outside('target-dir')
                before = self.outside_tree(target) if kind == 'dir' else None
                record = self.store / self.project_name()
                record.symlink_to(target)
                result = self.launch(tty=True, answer='y')
                self.assertEqual(result.returncode, 0, result.stderr)
                if kind == 'file':
                    self.assertEqual(target.read_text(), 'secret\n')
                    self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
                else:
                    self.assertEqual(self.outside_tree(target), before)
                self.assertFalse(record.is_symlink())
                self.assertRegex(record.read_text(), r'\A[0-9a-f]{64}\Z')

    def test_mcp_record_position_is_real_dir_stops(self):
        # 記録の位置が実体のディレクトリなら、mv -T が失敗して起動を止め、ディレクトリの中身を残す。
        self.use_mcp()
        record = self.store / self.project_name()
        (record / 'inner').mkdir(parents=True)
        (record / 'inner' / 'data').write_text('data\n')
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.main_runs(), [])
        self.assertEqual((record / 'inner' / 'data').read_text(), 'data\n')
        self.assertEqual(list(self.store.glob('.tmp.*')), [])
        self.assertEqual(list(record.rglob('.tmp.*')), [])

    def test_mcp_record_write_failure_keeps_old_record_and_cleans_temp(self):
        self.use_mcp()
        self.store.mkdir(parents=True)
        record = self.store / self.project_name()
        record.write_text('0' * 64)
        self.fail_mv_in('mcp-approvals')
        result = self.launch(tty=True, answer='y')
        self.assertEqual(result.returncode, 1, result.stderr)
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

    def test_clean_record_position_link_or_dir(self):
        # 記録の位置が symlink ならリンクだけを消し、実体のディレクトリなら中身ごと残す（rm -f）。MCP と Claude の両方。
        records = {'mcp': self.store / self.project_name(), 'claude': self.claude_record()}
        for kind in ('link', 'dir'):
            for label, record in records.items():
                with self.subTest(kind=kind, record=label):
                    self.reset_store()
                    record.parent.mkdir(parents=True, exist_ok=True)
                    outside = self.make_outside(f'outside-{kind}-{label}')
                    if kind == 'link':
                        record.symlink_to(outside)
                    else:
                        (record / 'inner').mkdir(parents=True)
                        (record / 'inner' / 'data').write_text('data\n')
                    before = self.outside_tree(outside)
                    result = self.run_launcher('--clean', str(self.proj))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(self.outside_tree(outside), before)
                    if kind == 'link':
                        self.assertFalse(os.path.lexists(record))
                    else:
                        self.assertEqual((record / 'inner' / 'data').read_text(), 'data\n')
```

- [ ] **Step 2: 試験が落ちることを確かめる**

Run: `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch.ApprovalStoreSymlinkTests -v)`
Expected: 次が FAIL。`test_mcp_record_write_does_not_follow_store_symlink`（`link` は外の mode が 700 になる。`file` は今の `mkdir -p` の失敗で `symlink` の文が無い）、`test_mcp_record_leaf_symlink_is_replaced_not_followed`（`file` は外のファイルが上書きされる。`dir` は `printf >` が失敗して rc 0 にならない）、`test_mcp_record_position_is_real_dir_stops` は今の実装でも止まる（`printf >` がディレクトリへ書けない）ので PASS してよい、`test_mcp_record_write_failure_keeps_old_record_and_cleans_temp`（今の実装は `mv` を使わず `printf >` で書くので古い記録が残らない）、`test_clean_does_not_follow_mcp_store_symlink`（外の記録が消える）、`test_clean_record_position_link_or_dir` の `dir` の `claude` は Task 2 で直っているので PASS、`mcp` も今の `rm -f` がディレクトリを消さないので PASS、`link` は両方 PASS（`rm -f` はリンクだけを消す）。`test_mcp_record_written_as_private_regular_file` と `test_clean_project_removes_mcp_record_and_keeps_others` も PASS（回帰の見張り）。Task 2 の試験は PASS。FAIL・PASS がこの一覧と違えば止まって報告する。

- [ ] **Step 3: `write_mcp_approval_record()` を足し、`check_mcp_approval()` の承認時の `mkdir -p`・`chmod 700`・`printf >`・`chmod 600` をその呼び出しに置き換える**

`export -n` の一覧に新しい関数の `local` の名前を足す（すでにある名前は足さない）。

- [ ] **Step 4: `clean_project()` の MCP の記録の削除を `clean_state_entry "MCP 承認記録" "$MCP_APPROVAL_RECORD" file "$PROJECT_NAME" mcp-approvals` にする**

- [ ] **Step 5: README と不変条件を同じ commit で直す**

`docs/development-invariants.md` の 26 行目の項に、28 行目の項に Task 2 で足した趣旨を MCP の記録（`write_mcp_approval_record()`、段は `mcp-approvals`）について足す。加えて「記録のファイルが symlink でも `printf >` で辿って書かない（一時ファイルから置き換える）」と書く。README の「TOFU による確認の省略」の段落に、Task 2 で「リポジトリの Claude 設定の確認」に足した項と同じことが MCP の承認の記録にも当たると 1 文で書く。「変更後の確認」の project 設定ゲートの段落の列挙に `write_mcp_approval_record()` を足す。

- [ ] **Step 6: 試験が通ることを確かめる**

Run: `./lint.sh` と `(cd tests && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch test_c3c_launch test_launch_preflight test_c3c_internal_names)`
Expected: `lint OK`、`OK`（`ApprovalStoreSymlinkTests` に skip が無いこと）。

- [ ] **Step 7: Commit**

```bash
git add -- c3c README.md docs/development-invariants.md tests/test_claude_project_launch.py
git commit -m "fix: MCP の承認記録の置き場と記録のファイルで symlink を辿らない（#284）"
```

### Task 4: 全体の確認と実機の確認

**Files:**
- Modify（要るときだけ）: `SECURITY-CLAIMS.md`（114 行目あたりの「承認記録（protocol と hash だけ）はホスト側に atomic に書き」）

- [ ] **Step 1: SECURITY-CLAIMS を照らす**

Run: `grep -n 'mcp-approvals\|承認記録\|launch-identity\|state ディレクトリ' SECURITY-CLAIMS.md`
保証する動作に承認の記録の書き方を書いている行（114 行目あたり）があれば、「置き場の途中の symlink を辿らずに」を足して README と揃える。保証の範囲を広げる書き方（読む処理や bind まで守る、動いている間の差し替えも防ぐ、など）はしない。変えたら commit する（`docs: SECURITY-CLAIMS の承認記録の書き方を README に揃える（#284）`）。

- [ ] **Step 2: 全体の確認**

Run: `./lint.sh` と `TMPDIR=/tmp ./test-build.sh --launcher-only`
Expected: `lint OK`、`--launcher-only` の末尾が全件成功（`test_c3c_internal_names.py` の行を含む）。shellcheck・ruff の版の WARNING が出たら、版を報告に書く（README「変更後の確認」）。

- [ ] **Step 3: 実機の確認（README「変更後の確認」の起動の身元情報の段落と、承認の記録）**

`<worktree>/c3c` を直接使い、`<checkout>/c3c` は使わない。対象は、`.claude/settings.json` と stdio の `.mcp.json` を持つ使い捨てのリポジトリ（scratchpad に作る）。端末の操作（承認の `y`、コンテナの中の確認、端末のウィンドウを閉じる）は承認者が行い、`podman`・ファイルの読み取りは実装者が行う。確かめること:
1. MCP と Claude の project 設定を `y` で承認すると、`~/.local/state/c3c/mcp-approvals/<PROJECT_NAME>`（600）と `mcp-approvals/claude-project/<PROJECT_NAME>.json`（600）が通常のファイルで、`mcp-approvals` と `claude-project` が 700。
2. 起動したコンテナで、`/etc/c3c/mcp-approved-hash`・`/etc/c3c/claude-project-approved.json`・`/etc/c3c/launch-identity.json` が `:ro`（`/proc/self/mountinfo` の選択肢と、書き込みが `Read-only file system` で失敗する）。`launch-identity.json` の `image_id`・`project_name`・`project_config_sha256` が README の段落のとおりの値。
3. 本起動の後に身元情報の置き場のファイルが消える（普通に終了したときと、端末のウィンドウを閉じたときの両方）。
4. `<worktree>/c3c --clean <使い捨てのリポジトリ>` で、2 つの承認の記録と身元情報の置き場が消え、ほかのプロジェクトの記録が残る。
できなかった項目は `not run` と理由を報告に書く。

### Task 5: PR 前の二重レビューと PR

- [ ] **Step 1: PR 前の二重レビュー（区分が境界のため）**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

対象は `22fa90f..HEAD`。`~/.agents/skills/claude-review/SKILL.md` と `~/.agents/skills/codex-review/SKILL.md`（`--provider openai -m gpt-6.2-sol -C <worktree>`。差分は root の外のファイルにして `-r` で渡す）の手順で、グローバル指示の既定の順（初回は Claude → Codex）で続けて background で起動する。ホストのセッションの初回なので、グローバル指示「Sol と Astra（6.3）の並走」の対象（台帳の `- 数える:` が 5 未満で照合が合えば、`-m gpt-6.3-astra -t 900` を Sol の直後に起動）。結果は receiving-code-review で受け、Critical・Important を直して確認限定巡を終える。初回は `~/.agents/skills/review-data/SKILL.md` の表と、vault の台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に記録する。Codex が起動した後に失敗したときは、グローバル指示の「Codex 側だけが使えないときの例外」に当たるかを確かめ、当たれば `not run` と理由と事後レビューの段を PR 本文に書く。

- [ ] **Step 2: SemVer の判定**

利用者から見える振る舞いの変化は、置き場が差し替えられた異常なときだけ（起動を止める・清掃をスキップする）。root `AGENTS.md` の基準でタグを提案するか（するなら PATCH の番号案）を決め、Step 4 の PR 本文に 1 行書く。タグは作らない。

- [ ] **Step 3: 完了前の確認**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh`、`TMPDIR=/tmp ./test-build.sh --launcher-only`、`git status --short`
Expected: `lint OK`、全件成功、作業ツリーが clean。

- [ ] **Step 4: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch

push して PR を作る選択肢を選ぶ。push の前に承認者に確かめる。PR 本文に `Closes #284`、判定、未対応の Minor、`not run` の項目と理由（Task 4 Step 3 を含む）、Astra を並べたか、Step 2 の SemVer の判定を書き、末尾に実効モデル（transcript の `.message.model` で確かめる）で `— <モデル名> (c3c)` と署名する。Claude と Codex のレビューの全文を、ホストの絶対パスを外してから PR コメントに投稿する。PR 後の二重レビューとマージは、作成に関わっていない対話セッションが担う（handover で渡す）。

- [ ] **Step 5: 完了の報告**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

変更内容、実際の検証結果（`not run` の項目と理由を分けて）、未解決事項を承認者に報告し、handover を書く（PR 後のレビューを担う対話セッションへ渡す）。

## 計画レビューの記録

- Self-Review: 試験のコマンドの書き方の揺れ（`-s tests` と `cd tests`）を 1 つに揃えた。既存の fake `mv` の試験が Task 2 の変更で赤になる時機を Task 2 に移した。advisor（claude-fable-5-2）の指摘で、ホストの絶対パスを `<worktree>`・`<checkout>` に替え、試験の準備をコードで書き、内部の変数の一覧（#292）の扱いを足した。`clean_state_entry()`・SECURITY-CLAIMS・README 915 行目も足した
- 版: `plan-initial.md` `2026-12-14-state-dir-symlink-284/plan-initial.md`
- Claude（claude-opus-5-5、session `fdf268d4-283a-4834-9fc3-d7f1b9adb0dd`、所要 277 秒）: 修正後に渡せる。生の出力 `2026-12-14-state-dir-symlink-284/claude-initial.md`
  - C1 記録の位置がディレクトリへの symlink だと、`-T` なしの `mv` がリンク先へ一時ファイルを移す → 採用（両方の `mv` を `mv -fT`、ディレクトリへの symlink の試験を Task 2・3 に、不変条件に `-T` を外さないと書く）
  - M1 赤の確かめで期待と違ったとき・`jq` の skip の扱いが無い → 採用（止まって報告する形。systematic-debugging は付けない）
  - M2 MCP 側の止める文が曖昧 → 採用（文を指定）
  - M3 Review Focus 3 の説明が経路と合わない → 採用
  - M4 PR 本文の署名が無い → 採用
  - M5 fake `mv` が二重 → 採用（`fail_mv_in` を `ClaudeProjectLaunchCase` に置く）
- Codex（gpt-6.2-sol、所要 207 秒）: 修正後に渡せる。生の出力 `2026-12-14-state-dir-symlink-284/codex-initial.md`
  - C1 Claude の C1 と同じ → 採用（同上。記録の位置が実体のディレクトリなら止める試験も足した）
  - I1 一時ファイルの名前を、動いている間に差し替えられる余地 → 採用（Codex の示した 2 つの直し方のうち「保証の範囲を明文化する」を採り、Global Constraints と Task 2 Step 6 の不変条件・README に、身元情報の置き場と同じ限界として書く。fd で書く形は採らない: 設計が防ぐのは起動の前に置かれた symlink と途中の段の差し替えまでで、動いている間の置き場の中の差し替えは身元情報の置き場で限界として受け入れた型と同じため）
  - I2 `clean_state_entry()` の `rm -rf` が記録の位置の実体のディレクトリを消す → 採用（`file|tree` の引数で、記録は `rm -f`、身元情報は `rm -rf`。試験を足した）
  - I3 呼び出し側の失敗処理の試験と、README 915 行目の実機の確認が足りない → 採用（途中の段が通常のファイルの subTest、`jq` の skip を `not run` で止める、Task 4 Step 3 の実機の確認）。照合中の差し替えの承認の記録側の試験は足さない（`state_dir_enter()` の照合は身元情報の試験が同じ関数で見ていて、呼び出し側は rc を見るだけのため）
  - I4 挙動を変える commit と README の更新が分かれている → 採用（README と不変条件を Task 2・3 の commit に移した）
  - M1 完了の報告の Step・署名・SemVer の順 → 採用
  - M2 `state_dir_enter()` の rc 2 の説明が狭い → 採用（Interfaces を直した）
- 確認限定巡 1: Claude（C1、session `fdf268d4-283a-4834-9fc3-d7f1b9adb0dd`、所要 14 秒）→ 直った。実装に渡せる。生の出力 `2026-12-14-state-dir-symlink-284/claude-confirm1.md`
- 確認限定巡 1: Codex（C1・I1〜I4、所要 62 秒）→ I1・I2・I4 は直った。C1（Claude の記録の位置が実体のディレクトリのときの試験が無い）と I3（照合の後の差し替えを承認の記録の側で見る試験、清掃で途中の段が通常のファイルの試験、書く場面の rc が 1 であることの確かめ）が残った。修正後に渡せる。生の出力 `2026-12-14-state-dir-symlink-284/codex-confirm1.md`
  - 反映: `test_claude_record_position_is_real_dir_stops`、`swap_after_stat()` を使う `test_claude_record_write_stops_when_store_swapped_after_check` と `test_clean_skips_when_store_is_a_file_or_swapped` を Task 2 に足し、書く場面の試験の rc を `1` で確かめる形にした（I3 の「照合中の差し替えの試験は足さない」という初回の扱いは取り下げた）
- 確認限定巡 2: Codex（C1・I3、所要 47 秒）→ 直った。実装に渡せる。生の出力 `2026-12-14-state-dir-symlink-284/codex-confirm2.md`
- 承認の後の最初の作業（plan-review の手順 7）: この計画を `docs/superpowers/plans/2026-12-14-state-dir-symlink-284.md` に、版と生の出力（Codex は最終メッセージだけ、Claude は `.result` だけ。ホストの絶対パスを外す）を `docs/superpowers/plans/2026-12-14-state-dir-symlink-284/` に写し、記録の節のパスをそこへの相対パスに直して、worktree のブランチに commit する。review-data の表に初回の結果を写し、台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に所要と枠の残量を書く。

区分: 境界（セキュリティ境界。state ディレクトリの外へ効く作成・`chmod`・削除・上書きを止め、`docs/development-invariants.md` の不変条件を変えるため。計画・実装完了時・PR 後の 3 段の二重レビュー）

推奨実装: Opus（ホストの Claude の新しいセッション。handover で渡す）。判定順の 1〜5 には当たらず 6 で Claude だが、Sonnet でなく Opus にするのは、セキュリティ境界の変更でグローバル指示の「Opus を推す条件」に当たるため。Codex は c3c では専らレビュアーとして使う（2026-11-06 jj1xgo の方針）。実行方法は executing-plans（Task が 5 つで、Task 2・3 が `state_dir_enter()`・`clean_state_entry()`・試験の補助を通じて前の Task に依存し、1 セッションに収まるため）。Task 4 Step 3 はホストの podman と承認者の端末が要るので、ホストのセッションで行う。

計画の承認: jj1xgo が計画を承認（2026-12-14、Plan Mode の終了）。

実装: Opus（ホストの Claude の新しいセッション。handover で渡し、executing-plans で進める。jj1xgo 指定、2026-12-14）
