# 承認の記録まわりの整理（#300・#301・#302）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

#298（#284）の PR 前・PR 後のレビューで見送った 3 つの Minor を、1 つの PR で片付ける（jj1xgo が 2026-12-14 に、まとめることと #301 の直し方「A. 受け流す」を選び、設計を承認した）。

- #300: `write_mcp_approval_record()` が `check_mcp_approval()` の注釈の塊と本体の間に入り、注釈が別の関数の説明に読める。
- #301: 承認の記録を書く subshell の途中で信号が届くと、一時ファイルが置き場に残る。設計の時点の実測（bash 5.3.15）では、HUP（端末を閉じたとき）と TERM で残り、INT では残らなかった（時機による）。
- #302: `--clean <dir>` のスキップの表示が、rc 1（入れない場合を含む）と rc 2（読めない場合を含む）の中身と合わない。段をつなぐ「か」の空白が書く場面と揃っていない。

**Goal:** 3 つの Minor を、振る舞いの変わらない移動・信号の無視・表示の直しで片付ける。

**Architecture:** `c3c` の 2 つの書き込みの subshell の先頭（`mktemp` より前）で `trap '' HUP INT TERM` にする。無視は subshell の中に閉じる。INT は本体の `trap 'exit 1' INT`（`c3c` の 58 行目）が書き込みの後に起動を止め、HUP と TERM は本体がすぐに止まり、subshell が書き終える。`clean_state_entry()` の表示の文を直す。関数を 1 つ移す。

**Tech Stack:** bash（`c3c`）、Python unittest（`tests/test_claude_project_launch.py`。fake podman は `tests/test_launch_preflight.py` の `LaunchCase`）。

**Spec:** `docs/superpowers/specs/2026-12-14-approval-record-tidy-300-302-design.md`（worktree のブランチ `worktree-approval-record-tidy-300-302` の d0d1055）

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/approval-record-tidy-300-302`（c3c の checkout からの相対。ブランチ `worktree-approval-record-tidy-300-302`）。`~/Projects/c3c` の checkout を切り替えない（`~/bin/c3c` がそこを指す）。
- `docs/development-invariants.md` の承認の記録の項（26・28 行目）を読んでから `c3c` を変える。絶対パスの `mkdir -p`・`chmod`・`printf >`・`rm -f` に戻さない。`mv -fT` の `-T` を外さない。
- 信号の無視は書き込みの subshell の中だけに置く。本体（`write_*_record()` の subshell の外、`check_mcp_approval()`、本起動の前）に `trap ''` を足さない（本起動の子が無視を受け継ぐ。不変条件の「本起動の前に HUP を無視にしない」）。
- 表示の文（逐語）:
  - rc 1: `置き場の途中（$parts）が symlink かディレクトリでないか、安全に入れないので、辿らずにスキップします。`
  - rc 2: `見つからないか、確かめられないのでスキップします。`
  - 段のつなぎ: `mcp-approvals か claude-project`（「か」の前後に半角空白 1 つ）。
- 直す「見つからないのでスキップします。」は `clean_state_entry()` の中の 1 つだけ。`clean_all()` などのほかの同じ文は変えない。
- 範囲の外: 起動台帳の一時ファイル（`c3c` の 461 行目付近の同じ形。PR 本文に書く）、#297。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す（root `AGENTS.md`）。
- 日本語で書く（README「表記」節）。

## Review Focus

1. 本起動の子に信号の無視が漏れない（記録を書いた起動の本起動のコマンドが、HUP・INT・TERM を無視していない）→ Task 2 の `test_signal_ignore_does_not_leak_to_main_run`。
2. 記録を書く途中で信号が届いても、記録は最後まで書かれ（中身が hash、600）、一時ファイルは残らない → Task 2 の 2 つの試験。
3. INT が launcher 全体に届いたときは、記録を書いた後に起動が止まる（本起動へ進まない）→ 設計の時点の実測（模型）で確かめ済み。試験では、信号を subshell だけに送るので本起動へ進む形を見る。PTY から全体へ送る試験は足さない（時機に頼り不安定になるため。判断は計画者）。
4. 状態ディレクトリが無いときの `--clean <dir>` は rc 2 の新しい表示を出し、rc 0 で終わる → Task 3 の `test_clean_shows_reason_when_store_missing_or_unenterable`。
5. 置き場が実体のディレクトリでも入れない（検索権限なし）ときは rc 1 の新しい表示を出し、消さない → Task 3 の同じ試験（root で動くときは skip）。

---

### Task 1: `write_mcp_approval_record()` を移す（#300）

**Files:**
- Modify: `c3c`（`write_mcp_approval_record()` とその直前の 3 行の注釈〈「# MCP の承認記録を書く（#284）。…」〉を、`compute_mcp_state()` の閉じ括弧の直後、「# MCP監査ゲートのTOFU（Trust On First Use）＋変更検知（#28）。」の注釈の塊の前へ移す。間の空行は前後の関数と同じく 1 行）

**Interfaces:**
- Consumes: なし
- Produces: なし（振る舞いは変わらない）

- [ ] **Step 1: 移す**（中身は 1 文字も変えない）
- [ ] **Step 2: 移動だけであることを確かめる**

Run: `git diff --color=always --color-moved=plain -- c3c` を読む
Expected: 追加・削除の行はすべて移動の色。移動の外の差分は空行の付け替えだけ。

- [ ] **Step 3: 試験と lint**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_*.py'` と `./lint.sh`
Expected: `OK`、lint は終了コード 0・警告ゼロ（コンテナ内で版の WARNING が出たら README「変更後の確認」の例外として版を書く）。

- [ ] **Step 4: Commit**

```bash
git add -- c3c
git commit -m "refactor: write_mcp_approval_record() を check_mcp_approval() の注釈の前へ移す（#300）"
```

### Task 2: 書き込みの subshell で信号を無視する（#301）

**Files:**
- Modify: `c3c`（`write_claude_project_record()`・`write_mcp_approval_record()` の subshell の先頭、`umask 077` の前に `trap '' HUP INT TERM`。それぞれの関数の前の注釈に 1 文足す）
- Modify: `tests/test_launch_preflight.py`（fake podman の `record` に `'sigign': <自分の /proc/self/status の SigIgn を 16 進から int にしたもの>` を足す）
- Modify: `tests/test_claude_project_launch.py`
- Modify: `docs/development-invariants.md`（26・28 行目）、`README.md`（承認記録の限界の項〈549 行目付近〉と「変更後の確認」〈906 行目付近〉）

**Interfaces:**
- Consumes: Task 1 の後の `c3c`
- Produces: `ClaudeProjectLaunchCase.signal_on_temp_chmod(directory_name: str, signame: str) -> None`（試験の補助。Task 3 は使わない）

- [ ] **Step 1: 補助と失敗する試験を書く**

`ClaudeProjectLaunchCase` に、`fail_mv_in()` と同じ形の補助を足す:

```python
def signal_on_temp_chmod(self, directory_name, signame):
    """cwd が directory_name で、一時ファイル（./.tmp.*）を chmod するときだけ、親（書き込みの subshell）へ signame を送る
    chmod を PATH の先に置く。送った後は本物の chmod を実行する。"""
```

fake は `#!/bin/sh` で、`case "$(pwd)" in */<directory_name>) case "$2" in ./.tmp.*) kill -<signame> "$PPID" ;; esac ;; esac` の後に本物の chmod を `exec`（本物のパスは `shutil.which('chmod')`）。`state_dir_enter()` の `chmod 700 .` には反応しない（`$2` が `.`）。

試験（各信号は subTest。各回の前に記録と `.tmp.*` を消し、fake を置き直す）:

```python
# ApprovalTests
def test_record_write_signal_leaves_no_temp(self):
    for sig in ('HUP', 'TERM', 'INT'):
        with self.subTest(sig=sig):
            # 記録（self.claude_record()）と、その親の .tmp.* を消す（親が無ければ何もしない）
            self.signal_on_temp_chmod('claude-project', sig)
            result = self.launch(tty=True, answer='y')
            record = self.claude_record()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(record.read_text()), {'protocol_version': 1, 'hash': HASH_A})
            self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
            self.assertEqual(list(record.parent.glob('.tmp.*')), [])

# ApprovalStoreSymlinkTests（use_mcp() があるため）
def test_mcp_record_write_signal_leaves_no_temp(self):
    # 同じ形。directory_name は 'mcp-approvals'、記録は self.store / self.project_name()、
    # 中身は r'\A[0-9a-f]{64}\Z'、600、self.store.glob('.tmp.*') が空、rc 0。

def test_signal_ignore_does_not_leak_to_main_run(self):
    # MCP の記録を書いた起動（answer='y'）と、記録が既にある起動（同じ hash を先に書いておく）の
    # 本起動（self.main_runs()[-1]）の 'sigign' の、HUP・INT・TERM のビット（1<<0、1<<1、1<<14）が等しく、
    # 書いた起動の方でそれらのビットが立っていない。
```

- [ ] **Step 2: 失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_claude_project_launch -k signal -v`
Expected: `test_record_write_signal_leaves_no_temp` と `test_mcp_record_write_signal_leaves_no_temp` の HUP と TERM の subTest が FAIL（rc 1 か `.tmp.*` が残る）。INT の subTest と `test_signal_ignore_does_not_leak_to_main_run` は通ってよい（INT は時機で残らないことがある。漏れの試験は直す前から通る守りの試験）。HUP と TERM が通ってしまったら、止まって承認者に報告する（再現の前提が崩れている）。

- [ ] **Step 3: `c3c` を直す**

2 つの subshell の先頭に `trap '' HUP INT TERM` を置く。注釈には「書き込みの間は HUP・INT・TERM を無視する（#301。途中で止まって一時ファイルを置き場に残さない。無視は subshell の中だけ。INT は本体の trap が書き込みの後に起動を止める）」の趣旨を足す。

- [ ] **Step 4: 通ることを確かめる**

Run: Step 2 と同じ
Expected: すべて OK。

- [ ] **Step 5: 文書**

- `docs/development-invariants.md` の 26 行目と 28 行目の「`mktemp` も相対の名前」の後に、「書き込みの subshell は `mktemp` より前に `trap '' HUP INT TERM` で信号を無視する（#301。途中の信号で一時ファイルを置き場に残さない）。無視を subshell の外へ広げない（本起動の子が受け継ぐ）」の趣旨を足す。
- README.md の承認記録の項（549 行目付近の「限界:」の前）に、記録を書く間に Ctrl-C や端末を閉じる信号が届いても、記録を書き終えてから止まり、一時ファイルを残さないこと（INT は書いた後に起動を止め、HUP と TERM では c3c はすぐに止まり記録だけが書き終わる）を足す。
- README.md 906 行目付近の `ApprovalStoreSymlinkTests` の括弧の列挙に「書き込みの途中の信号」を足す（`ApprovalTests` の試験も同じ単独の実行のコマンドで回る）。

- [ ] **Step 6: 試験と lint**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_*.py'`、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_launch_preflight.py'`、`./lint.sh`
Expected: どれも OK・終了コード 0。

- [ ] **Step 7: Commit**

```bash
git add -- c3c tests/test_launch_preflight.py tests/test_claude_project_launch.py docs/development-invariants.md README.md
git commit -m "fix: 承認の記録を書く間は信号を無視し、一時ファイルを残さない（#301）"
```

### Task 3: `--clean <dir>` のスキップの表示を直す（#302）

**Files:**
- Modify: `c3c`（`clean_state_entry()` の `parts` のつなぎと、rc 2・rc 1 の表示。関数の前の注釈の「途中の段が symlink かディレクトリでなければ辿らずにスキップする」を、rc 1 と rc 2 の両方の場合の書き方に揃える）
- Modify: `tests/test_claude_project_launch.py`
- Modify: `README.md`（549 行目付近の「`--clean <ディレクトリ>` はその記録を消さずにスキップする」）

**Interfaces:**
- Consumes: Task 2 の後の `c3c`
- Produces: なし

- [ ] **Step 1: 試験を直し、足す**

- `test_clean_skips_when_store_is_a_file_or_swapped`: Claude の行は `'置き場の途中（mcp-approvals か claude-project）が symlink かディレクトリでないか、安全に入れないので、辿らずにスキップします。'` と等しいこと、MCP の行は `'置き場の途中（mcp-approvals）が symlink かディレクトリでないか、安全に入れないので、辿らずにスキップします。'` と等しいことに替える（`assertIn` の部分一致から `assertEqual` へ）。
- 新しい試験 `test_clean_shows_reason_when_store_missing_or_unenterable`（`ApprovalStoreSymlinkTests`）:
  - 置き場が無い（`reset_store()` の後、`mcp-approvals` を作らない）: MCP と Claude の行がどちらも `'見つからないか、確かめられないのでスキップします。'`、rc 0。
  - 置き場（`mcp-approvals`）が実体のディレクトリで mode 000（`os.geteuid() == 0` なら `self.skipTest`。`addCleanup` で 700 に戻す）: MCP の行が上の rc 1 の MCP の文、Claude の行が上の rc 1 の Claude の文（入れないのは `mcp-approvals` の段）、置き場の中に置いた MCP の記録が残る、rc 0。

- [ ] **Step 2: 失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_claude_project_launch -k clean -v`
Expected: 直した試験と新しい試験が、表示の不一致で FAIL。

- [ ] **Step 3: `c3c` を直す**

`parts="${parts:+${parts} か }$part"`、rc 2 と rc 1 の `echo` を Global Constraints の逐語の文にする。

- [ ] **Step 4: 通ることを確かめる**

Run: Step 2 と同じ
Expected: OK（mode 000 の部分は root なら skip）。

- [ ] **Step 5: README**

549 行目付近を「`--clean <ディレクトリ>` はその記録を消さずにスキップする（途中の段に安全に入れないときと、置き場が見つからないか確かめられないときも、消さずにスキップしてその旨を表示する）」の趣旨にする。

- [ ] **Step 6: 試験と lint**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_*.py'` と `./lint.sh`
Expected: OK・終了コード 0。

- [ ] **Step 7: Commit**

```bash
git add -- c3c tests/test_claude_project_launch.py README.md
git commit -m "fix: --clean <dir> のスキップの表示を理由に合わせ、「か」の空白を揃える（#302）"
```

### Task 4: 全体の検証と PR 前の二重レビュー

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

- [ ] **Step 1: 全体の検証**

Run: `./test-build.sh --launcher-only` と `./lint.sh`
Expected: 失敗 0。実行できなかった検証は `not run` と理由を書く。実機の起動の確かめ（README「変更後の確認」が求めるもの）のうち、この変更に当たるものが無いかを README 906・916 行目で確かめ、当たれば行う。

- [ ] **Step 2: PR 前の二重レビュー（区分が境界のため）**

Claude 側は `~/.agents/skills/claude-review/SKILL.md`、Codex 側は `~/.agents/skills/codex-review/SKILL.md`（`--provider openai -m gpt-6.2-sol -C <worktree>`。差分は root の外のファイルにして `-r` で渡す）の手順。初回の起動順は Claude → Codex（グローバル指示）で、続けて background で起動する。root は git のリポジトリにする（worktree。git でないと rc 1）。対象は `274179a..HEAD`（設計の commit を含む）。初回は `~/.agents/skills/review-data/SKILL.md` の表と、vault の台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に記録する。Codex が起動した後に失敗したときは、グローバル指示の「Codex 側だけが使えないときの例外」に当たるかを確かめる。Sol と Astra の並走は、起動の前に台帳の `- 数える:` が 5 未満か、キーの照合と実装者（Astra の commit が無いこと）を確かめ、当たれば `gpt-6.3-astra` を Sol の直後に起動する（グローバル指示の並走の項）。

- [ ] **Step 3: 指摘の反映**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

Critical・Important を直し、確認限定巡（Codex → Claude）を回す。review-data と台帳に記録する。

### Task 5: PR を作る

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

- [ ] **Step 1:** push の前に承認者に確かめる（ops の AGENTS.md）。
- [ ] **Step 2:** PR を作り、本文に判定・未対応の Minor・起動台帳の一時ファイルの件（範囲の外）・#301 の実測（HUP と TERM で残っていた）を書き、`Closes #300`・`Closes #301`・`Closes #302`。Claude と Codex のレビューの全文を PR コメントに投稿する（ホストの絶対パスを外す）。署名は `— Opus 5.5 (c3c)` の形で実効モデルを確かめて書く。
- [ ] **Step 3:** PR 後のレビューとマージは、作成に関わっていない対話セッションに handover で渡す。

## Verification

- Task 2 の Step 2 で、直す前に HUP・TERM で一時ファイルが残ることを試験で再現し、直した後に通ること。
- `./test-build.sh --launcher-only` と `./lint.sh` が失敗 0。
- `git diff --color-moved` で Task 1 が移動だけであること。

区分: 境界（`docs/development-invariants.md` の承認の記録の項が決める書き込み関数の信号の扱いを変える。セキュリティ境界の不変条件の文書も変える）
推奨実装: Opus（セキュリティ境界の不変条件に触れるため、グローバル指示の「Opus を推す条件」に当たる。Sonnet は、手順が逐語に近いので実装はできる見込みだが、境界の条件で外した。Codex は c3c の運用で専らレビュアー）

