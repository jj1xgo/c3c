# 承認の記録まわりの整理（#300・#301・#302）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

#298（#284）の PR 前・PR 後のレビューで見送った 3 つの Minor を、1 つの PR で片付ける（jj1xgo が 2026-12-14 に、まとめることと #301 の直し方「A. 受け流す」を選び、設計を承認した）。

- #300: `write_mcp_approval_record()` が `check_mcp_approval()` の注釈の塊と本体の間に入り、注釈が別の関数の説明に読める。
- #301: 承認の記録を書く subshell の途中で信号が届くと、一時ファイルが置き場に残る。設計の時点の模型の実測（bash 5.3.15）では、プロセスグループへの HUP（端末を閉じたとき）と TERM で残った。
- #302: `--clean <dir>` のスキップの表示が、rc 1（入れない場合を含む）と rc 2（読めない場合を含む）の中身と合わない。段をつなぐ「か」の空白が書く場面と揃っていない。

**Goal:** 3 つの Minor を、振る舞いの変わらない移動・信号の無視・表示の直しで片付ける。

**Architecture:** `c3c` の 2 つの書き込みの subshell で、`state_dir_enter` の後・`mktemp` の直前に `trap '' HUP INT TERM` を置く。無視は subshell の中に閉じる。INT は本体の `trap 'exit 1' INT`（`c3c` の 58 行目）が書き込みの後に起動を止め、HUP と TERM は本体がすぐに止まり、subshell が書き終える。`clean_state_entry()` の表示の文を直す。関数を 1 つ移す。

**Tech Stack:** bash（`c3c`）、Python unittest（`tests/test_claude_project_launch.py`。fake podman と `LaunchCase` は `tests/test_launch_preflight.py`）。

**Spec:** `docs/superpowers/specs/2026-12-14-approval-record-tidy-300-302-design.md`（ブランチ `worktree-approval-record-tidy-300-302` の d0d1055）

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/approval-record-tidy-300-302`（c3c の checkout からの相対。ブランチ `worktree-approval-record-tidy-300-302`、基点 274179a）。`~/Projects/c3c` の checkout を切り替えない（`~/bin/c3c` がそこを指す）。
- `docs/development-invariants.md` の承認の記録の項（26・28 行目）と起動の身元情報の項（48 行目の信号の扱い）を読んでから `c3c` を変える。絶対パスの `mkdir -p`・`chmod`・`printf >`・`rm -f` に戻さない。`mv -fT` の `-T` を外さない。
- 信号の無視は書き込みの subshell の中だけに置く。subshell の外（`write_*_record()` の本体、`check_mcp_approval()`、`run_claude_project_preflight()`、本起動の前）に `trap ''` を足さない。外に置くと、その後のビルド・検査用コンテナ・本起動の前の podman と launcher 自身が無視を受け継ぎ、Ctrl-C で止まらなくなる。
- 表示の文（逐語）:
  - rc 1: `置き場の途中（$parts）が symlink かディレクトリでないか、安全に入れないので、辿らずにスキップします。`
  - rc 2: `見つからないか、確かめられないのでスキップします。`
  - 段のつなぎ: `mcp-approvals か claude-project`（「か」の前後に半角空白 1 つ）。
- 直す「見つからないのでスキップします。」は `clean_state_entry()` の中の 1 つだけ。`clean_all()` などのほかの同じ文は変えない。
- 試験の単独の実行は `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル>' -k <語> -v` の形にする（`tests/` に `__init__.py` が無く、`test_claude_project_launch.py` は `from test_launch_preflight import LaunchCase` で読み込むため、`python3 -m unittest tests.<名前>` は ImportError になる）。
- 範囲の外: 起動台帳の一時ファイル（`c3c` の 461 行目付近の同じ形。PR 本文に書く）、#297。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す（root `AGENTS.md`）。
- 日本語で書く（README「表記」節）。
- 計画の置き場: 承認の後、この計画を `docs/superpowers/plans/2026-12-14-approval-record-tidy-300-302.md` に、計画レビューの版と生の出力を `docs/superpowers/plans/2026-12-14-approval-record-tidy-300-302/` に写し（ホストの絶対パスを外す）、ブランチに commit する（c3c の `.claude/AGENTS.md`）。
- subagent-driven-development で実装するときは、Task 4 の Step 2 以降と Task 5（レビュー、push、PR、handover）はコントローラが行い、実装担当のサブエージェントに渡さない（グローバル指示）。

## Review Focus

1. 書き込みの後に動く子（検査用コンテナなど）と本起動に、信号の無視が漏れない → Task 2 の `test_signal_ignore_does_not_leak_to_later_commands`。
2. 一時ファイルを作ってから名前を変数に入れるまでの間に信号が届いても、一時ファイルは残らない → Task 2 の `test_*_record_write_survives_group_signal`（偽の `mktemp` で、まさにその間に送る）。
3. INT が launcher のプロセスグループ全体に届いたときは、記録を書き終えてから起動が rc 1 で止まり、本起動へ進まない → 同じ試験の INT の subTest。
4. 置き場が無いときの `--clean <dir>` は rc 2 の新しい表示を出し、rc 0 で終わる → Task 3 の `test_clean_shows_reason_when_store_missing_or_unenterable`。
5. 置き場が実体のディレクトリでも入れない（検索権限なし）ときは rc 1 の新しい表示を出し、消さない → 同じ試験（root で動くときは、この部分だけ skip）。

---

### Task 1: `write_mcp_approval_record()` を移す（#300）

**Files:**
- Modify: `c3c`（`write_mcp_approval_record()` とその直前の 3 行の注釈〈「# MCP の承認記録を書く（#284）。…」〉を、`compute_mcp_state()` の閉じ括弧の直後、「# MCP監査ゲートのTOFU（Trust On First Use）＋変更検知（#28）。」の注釈の塊の前へ移す。間の空行は前後の関数と同じく 1 行）

**Interfaces:**
- Consumes: なし
- Produces: なし（振る舞いは変わらない）

- [ ] **Step 1: 移す**（中身は 1 文字も変えない）
- [ ] **Step 2: 移動だけであることを確かめる**

Run: `diff <(git diff -U0 -- c3c | grep '^-[^-]' | cut -c2- | sort) <(git diff -U0 -- c3c | grep '^+[^+]' | cut -c2- | sort) && echo same`
Expected: `same`（削除した行と足した行が、並べ替えれば同じ。空行は `^-[^-]` に当たらないので、空行の付け替えは数えない）。

- [ ] **Step 3: 試験と lint**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_*.py'` と `./lint.sh`
Expected: `OK`、lint は終了コード 0・警告ゼロ（コンテナ内で shellcheck・ruff の版の WARNING が出たら README「変更後の確認」の例外として版を書く）。

- [ ] **Step 4: Commit**

```bash
git add -- c3c
git commit -m "refactor: write_mcp_approval_record() を check_mcp_approval() の注釈の前へ移す（#300）"
```

### Task 2: 書き込みの subshell で信号を無視する（#301）

**Files:**
- Modify: `c3c`（`write_claude_project_record()`・`write_mcp_approval_record()` の subshell の中、`state_dir_enter … || { … }` の後、`tmp=$(mktemp …)` の直前に `trap '' HUP INT TERM`。それぞれの関数の前の注釈に 1 文足す）
- Modify: `tests/test_launch_preflight.py`（fake podman の `record` に `'sigign'` を足す）
- Modify: `tests/test_claude_project_launch.py`
- Modify: `docs/development-invariants.md`（26・28 行目）、`README.md`（承認記録の限界の項〈549 行目付近〉と「変更後の確認」〈906 行目付近〉）

**Interfaces:**
- Consumes: Task 1 の後の `c3c`
- Produces: `ClaudeProjectLaunchCase.signal_group_in_mktemp(directory_name: str, signame: str) -> str`（PATH に足す値を返す）、`ClaudeProjectLaunchCase.ignored_bits(sigign: int) -> int`（HUP・INT・TERM のビットだけを残す）

- [ ] **Step 1: fake podman に SigIgn を記録させる**

`tests/test_launch_preflight.py` の `PODMAN` の `record` に、`/proc/self/status` の `SigIgn:` の値を 16 進から int にしたものを `'sigign'` で足す。`PODMAN` は `%` で値を差し込む文字列なので、足すコードに `%` を使わない（使うなら `%%`）。改行を文字列に入れるなら `\\n` と書く。

- [ ] **Step 2: 補助と失敗する試験を書く**

`ClaudeProjectLaunchCase` に、`tests/test_c3c_launch.py` の `fake_mktemp()` と同じ形の補助を足す:

```python
SIG_MASK = (1 << 0) | (1 << 1) | (1 << 14)  # HUP・INT・TERM（SigIgn のビットは信号番号 - 1）

def signal_group_in_mktemp(self, directory_name, signame):
    """cwd が directory_name で、引数が ./.tmp.XXXXXX の mktemp のときだけ、本物の mktemp で一時ファイルを作り、
    自分では signame を無視にしてから自分のプロセスグループ（launcher を含む。run_launcher は setsid・
    start_new_session で launcher をグループの先頭にする）へ signame を送り、作った名前を出す mktemp を置く。
    PATH に足す値を返す。"""

def ignored_bits(self, sigign):
    return sigign & SIG_MASK
```

fake の本体: `case "$(pwd)" in */<directory_name>) ;; *) exec <real> "$@" ;; esac`、`[ "$*" = ./.tmp.XXXXXX ] || exec <real> "$@"`、`f=$(<real> "$@") || exit 1`、`trap '' <signame>`、`kill -s <signame> 0`、`printf '%s\n' "$f"`。

試験（信号ごとに subTest。各回の前に記録と置き場の `.tmp.*` を消す）:

```python
# ApprovalTests
def test_claude_record_write_survives_group_signal(self):
    for sig in ('HUP', 'TERM', 'INT'):
        with self.subTest(sig=sig):
            path = self.signal_group_in_mktemp('claude-project', sig)
            result = self.launch(tty=True, answer='y', env_extra={'PATH': path})
            record = self.claude_record()
            # 先に一時ファイルを見る（直す前の失敗が、残ったことで出るように）
            self.assertEqual(list(record.parent.glob('.tmp.*')), [])
            self.assertEqual(json.loads(record.read_text()), {'protocol_version': 1, 'hash': HASH_A})
            self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
            self.assertEqual(self.main_runs(), [])
            if sig == 'INT':
                self.assertEqual(result.returncode, 1, result.stderr)
            else:
                self.assertNotEqual(result.returncode, 0)

# ApprovalStoreSymlinkTests（use_mcp() があるため）
def test_mcp_record_write_survives_group_signal(self):
    # 先頭で self.use_mcp() を呼ぶ。directory_name は 'mcp-approvals'、記録は self.store / self.project_name()、
    # 中身は assertRegex(r'\A[0-9a-f]{64}\Z')。ほかの assert は上と同じ。

def test_signal_ignore_does_not_leak_to_later_commands(self):
    # self.use_mcp() の後、answer='y' で起動して MCP の記録を書かせる（rc 0）。書いた後に検査用コンテナ
    # （preflight_calls()）と本起動（main_runs()）が動く。その起動で記録された podman の呼び出しのすべて
    # （self.calls）で、ignored_bits(call['sigign']) が、試験のプロセス自身の SigIgn（/proc/self/status）の
    # ignored_bits と等しい（試験を nohup などの下で回しても誤らないよう、試験のプロセスと比べる）。
    # preflight_calls() が 1 件以上あることも確かめる（書いた後の子を見ていることの確かめ）。
```

HUP・TERM では launcher はすぐに止まるが、書き込みの subshell は stdout・stderr を持ったまま書き終えるので、`communicate()` はそれを待つ。

- [ ] **Step 3: 失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k survives_group_signal -k does_not_leak -v`
Expected: 2 つの `survives_group_signal` の HUP と TERM の subTest が、`.tmp.*` が残ったことで FAIL（最初の assert）。INT の subTest は通っても落ちてもよい。`test_signal_ignore_does_not_leak_to_later_commands` は通る（直す前から通る守りの試験）。HUP と TERM のどちらかが通ってしまったら、止まって承認者に報告する（再現の前提が崩れている）。どの assert で落ちたかと、残った `.tmp.*` の名前を控える（PR 本文の根拠にする）。

- [ ] **Step 4: `c3c` を直す**

2 つの subshell で、`state_dir_enter … || { … }` の後、`tmp=$(mktemp …)` の直前に `trap '' HUP INT TERM` を置く。注釈には「一時ファイルを作ってから置き換えるまでは HUP・INT・TERM を無視する（#301。途中で止まって一時ファイルを置き場に残さない。無視は subshell の中だけ。INT は本体の trap が書き込みの後に起動を止める）」の趣旨を足す。

- [ ] **Step 5: 通ることを確かめる**

Run: Step 3 と同じ
Expected: すべて OK。

- [ ] **Step 6: 文書**

- `docs/development-invariants.md` の 26 行目と 28 行目の「`mktemp` も相対の名前」の後に、「書き込みの subshell は、置き場に入った後・`mktemp` の前に `trap '' HUP INT TERM` で信号を無視する（#301。途中の信号で一時ファイルを置き場に残さない）。無視を subshell の外へ広げない（その後のビルド・検査用コンテナ・本起動の前の podman と launcher 自身が受け継ぎ、Ctrl-C で止まらなくなる）。起動の身元情報の項の『本起動の前に HUP を無視にしない』は本体のシェルの決まりで、この subshell の中の無視はそれに当たらない」の趣旨を足す。
- README.md の承認記録の項（549 行目付近の「限界:」の前）に、記録を書く一瞬の間は Ctrl-C や端末を閉じたときの信号を受け流し、一時ファイルを残さないこと（Ctrl-C では記録を書き終えてから起動が止まる。端末を閉じたときと TERM では c3c はすぐに止まり、記録だけが書き終わる）を足す。
- README.md 906 行目付近の、承認記録の書き込みと削除の試験の括弧に「書き込みの途中の信号（`ApprovalTests` と `ApprovalStoreSymlinkTests`）、書き込みの後の子に無視が漏れないこと」を足す。

- [ ] **Step 7: 試験と lint**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_*.py'`、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_launch_preflight.py'`、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py'`（共有の fake podman を変えたため）、`./lint.sh`
Expected: どれも OK・終了コード 0。

- [ ] **Step 8: Commit**

```bash
git add -- c3c tests/test_launch_preflight.py tests/test_claude_project_launch.py docs/development-invariants.md README.md
git commit -m "fix: 承認の記録を書く間は信号を無視し、一時ファイルを残さない（#301）"
```

### Task 3: `--clean <dir>` のスキップの表示を直す（#302）

**Files:**
- Modify: `c3c`（`clean_state_entry()` の `parts` のつなぎと、rc 2・rc 1 の表示。関数の前の注釈の「途中の段が symlink かディレクトリでなければ辿らずにスキップする」を、rc 1 と rc 2 の両方の場合の書き方に揃える）
- Modify: `tests/test_claude_project_launch.py`
- Modify: `README.md`（549 行目付近と 906 行目付近）

**Interfaces:**
- Consumes: Task 2 の後の `c3c`
- Produces: なし

- [ ] **Step 1: 試験を直し、足す**

- `test_clean_skips_when_store_is_a_file_or_swapped`: Claude の行は `'置き場の途中（mcp-approvals か claude-project）が symlink かディレクトリでないか、安全に入れないので、辿らずにスキップします。'` と、MCP の行は `'置き場の途中（mcp-approvals）が symlink かディレクトリでないか、安全に入れないので、辿らずにスキップします。'` と等しいことに替える（`assertIn` の部分一致から `assertEqual` へ）。
- 新しい試験 `test_clean_shows_reason_when_store_missing_or_unenterable`（`ApprovalStoreSymlinkTests`。2 つの subTest）:
  - `missing`: `reset_store()` の後、state ディレクトリ（`self.store.parent`）だけを作り、`mcp-approvals` を作らない。`--clean` の MCP と Claude の行がどちらも `'見つからないか、確かめられないのでスキップします。'`、rc 0。
  - `unenterable`（`os.geteuid() == 0` ならこの subTest だけ `self.skipTest`）: `mcp-approvals` を実体のディレクトリで作り、MCP の記録（`'a' * 64`）を置いてから mode 000 にする（`addCleanup` で 700 に戻す）。MCP の行と Claude の行が、上の rc 1 の MCP の文と Claude の文（入れないのは `mcp-approvals` の段）、rc 0。mode を 700 に戻してから、MCP の記録が `'a' * 64` のまま残っていることを確かめる。

- [ ] **Step 2: 失敗を確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k clean -v`
Expected: 直した試験と新しい試験が、表示の不一致で FAIL。

- [ ] **Step 3: `c3c` を直す**

`parts="${parts:+${parts} か }$part"`、rc 2 と rc 1 の `echo` を Global Constraints の逐語の文にする。

- [ ] **Step 4: 通ることを確かめる**

Run: Step 2 と同じ
Expected: OK（`unenterable` は root なら skip）。

- [ ] **Step 5: README**

- 549 行目付近を「`--clean <ディレクトリ>` はその記録を消さずにスキップする（途中の段に安全に入れないときと、置き場が見つからないか確かめられないときも、消さずにスキップしてその旨を表示する）」の趣旨にする。
- 906 行目付近の試験の括弧に「`--clean <dir>` のスキップの理由の表示」を足す。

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
Expected: 失敗 0。

- [ ] **Step 2: 実機の確認（README「変更後の確認」の起動の身元情報の段落〈916 行目付近。`clean_state_entry()` の変更が対象に入る〉と、承認の記録）**

`<worktree>/c3c` を直接使い、`<checkout>/c3c` は使わない。対象は、`.claude/settings.json` と stdio の `.mcp.json` を持つ使い捨てのリポジトリ（scratchpad に作る。#284 の計画の Task 4 Step 3 と同じ形）。端末の操作（承認の `y`、コンテナの中の確認、端末のウィンドウを閉じる）は承認者が行い、`podman`・ファイルの読み取りは実装者が行う。確かめること:
1. MCP と Claude の project 設定を `y` で承認すると、`~/.local/state/c3c/mcp-approvals/<PROJECT_NAME>`（600）と `mcp-approvals/claude-project/<PROJECT_NAME>.json`（600）が通常のファイルで、`mcp-approvals` と `claude-project` が 700、置き場に `.tmp.*` が無い。
2. 起動したコンテナで、`/etc/c3c/launch-identity.json` が `:ro`（`/proc/self/mountinfo` の選択肢と、書き込みが `Read-only file system` で失敗する）。`image_id`・`project_name`・`project_config_sha256` が README の段落のとおりの値。
3. 本起動の後に身元情報の置き場のファイルが消える（普通に終了したときと、端末のウィンドウを閉じたときの両方）。
4. `<worktree>/c3c --clean <使い捨てのリポジトリ>` で、2 つの承認の記録と身元情報の置き場が「削除しました。」で消え、ほかのプロジェクトの記録が残る。（置き場のディレクトリがあれば、記録が無くても `rm -f`・`rm -rf` は 0 で終わり「削除しました。」になるので、rc 2 の表示は実機では見ない。試験〈Task 3〉で見る）
できなかった項目は `not run` と理由を報告と PR 本文に書く。README 906 行目の「実イメージの helper と label は `test-build.sh` の通常モード」は、helper と label を変えないので `not run` と理由を書く。

- [ ] **Step 3: PR 前の二重レビュー（区分が境界のため）**

Claude 側は `~/.agents/skills/claude-review/SKILL.md`、Codex 側は `~/.agents/skills/codex-review/SKILL.md`（`--provider openai -m gpt-6.2-sol -C <worktree>`。差分は root の外のファイルにして `-r` で渡す）の手順。初回の起動順は Claude → Codex（グローバル指示）で、続けて background で起動する。root は git のリポジトリにする（worktree。git でないと rc 1）。対象は `274179a..<その時の HEAD の SHA>`（設計の commit を含む。`HEAD` と書かず SHA で固定する）。Sol と Astra の並走は、起動の前に台帳の `- 数える:` が 5 未満か、キーの照合と実装者（Astra の commit が無いこと）を確かめ、当たれば `gpt-6.3-astra` を Sol の直後に起動する（グローバル指示の並走の項）。初回は `~/.agents/skills/review-data/SKILL.md` の表と、vault の台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に記録する。Codex が起動した後に失敗したときは、グローバル指示の「Codex 側だけが使えないときの例外」に当たるかを確かめる。全レビュアーが終わるまで worktree を編集しない。

- [ ] **Step 4: 指摘の反映**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

Critical・Important を直し、直した箇所に関係する試験と `./lint.sh`（`c3c` を変えたら `./test-build.sh --launcher-only` も）を回し直して commit する。確認限定巡（Codex → Claude）は、修正後の SHA と修正の差分（`git diff <初回の SHA>..<修正後の SHA>` を root の外のファイルに書いたもの）を指定して頼む。巡を重ねたら、最後に確かめた SHA を控える。台帳の行（所要・枠の残量・見落とし）をこの区切りで書く。

### Task 5: PR を作る

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

- [ ] **Step 1:** `git rev-parse HEAD` が Task 4 の最後に確かめた SHA と同じことを確かめてから、push の前に承認者に確かめる（ops の AGENTS.md）。
- [ ] **Step 2:** PR を作り、本文に判定・未対応の Minor・`not run` の検証と理由・起動台帳の一時ファイルの件（範囲の外）・#301 の再現（Task 2 Step 3 で控えた、HUP と TERM で残った一時ファイル）を書き、`Closes #300`・`Closes #301`・`Closes #302`。Claude と Codex のレビューの全文を PR コメントに投稿する（ホストの絶対パスを外す）。署名は実効モデルを確かめて `— <モデル名> (c3c)` の形で書く。
- [ ] **Step 3:** PR 後のレビューとマージは、作成に関わっていない対話セッションに handover で渡す。handover には、PR 後の二重レビュー（作成に関わっていない Claude〈Opus〉の対話セッションと Codex〈Sol〉）と、グローバル指示の 3 条件（未対応の should-fix 以上が無い、必須 CI が成功、`mergeStateStatus` が CLEAN）が揃えばそのセッションがマージすることを書く。

## Verification

- Task 2 の Step 3 で、直す前に HUP・TERM で一時ファイルが残ることを試験で再現し、直した後に通ること。
- `./test-build.sh --launcher-only` と `./lint.sh` が失敗 0。
- Task 1 の Step 2 で、移動だけであること。

## 計画レビューの記録

- Self-Review: ホストの絶対パス（worktree の場所）を相対に直した。Task 2 の試験の「…」の仮置きを、消すものの書き方に直した。Task 3 の mode 000 の試験に Claude の行の期待を足した。Task 4 の Step 2 に、前回の計画と同じ粒度のレビューの手順を書いた
- 版: `plan-initial.md` `2026-12-14-approval-record-tidy-300-302/plan-initial.md`
- Claude（claude-opus-5-5、session `b75cbe17-95de-4ff4-a6a1-f428f3d32035`、所要 360 秒）: 修正後に渡せる。生の出力 `2026-12-14-approval-record-tidy-300-302/claude-initial.md`
  - I1 試験の単独の実行のコマンドが ImportError → 採用（`discover -s tests -p … -k …` の形にし、Global Constraints に理由を書いた。`tests/__init__.py` が無く `from test_launch_preflight import` であることを確かめた）
  - I2 漏れの試験が本起動だけを見るので、無視を誤った場所に置いても通る → 採用（`prepare_launch_identity()` が本起動の前に trap を掛け直すことを `c3c` の 2552〜2554・3662〜3727 行目で確かめた。検査用コンテナを含むすべての podman の呼び出しで見る形にし、Global Constraints と不変条件の理由を直した）
  - I3 グループ全体に届いたときの振る舞いを c3c で確かめない → 採用（偽の `mktemp` からプロセスグループへ送る試験にし、INT の rc 1 と本起動なしを確かめる）
  - M1 README 906 のクラス名と Task 3 の試験 → 採用
  - M2 移動の確かめを機械的に → 採用（削除と追加の行を並べ替えて比べる）
  - M3 mode 000 のまま記録を確かめない → 採用
  - M4 漏れの試験の hash の得方と nohup → 採用（書いた起動だけで見て、試験のプロセスの SigIgn と比べる）
  - M5 直す前の失敗の記録 → 採用（一時ファイルを先に assert し、控える）
  - M6 実機の確かめの判断 → 採用（計画者が判断を書いた。Sol I3 と同じ）
  - M7 48 行目との関係 → 採用
  - M8 `trap ''` の位置 → 採用（`state_dir_enter` の後・`mktemp` の直前）
  - M9 `PODMAN` の `%` → 採用
  - M10 `test_c3c_launch.py` も回す → 採用
  - M11 コントローラの注記・台帳・計画の置き場 → 採用
- Codex（gpt-6.2-sol、所要 278 秒）: 修正後に渡せる。生の出力 `2026-12-14-approval-record-tidy-300-302/codex-initial.md`
  - I1 試験のコマンドが import で落ちる → 採用（Claude I1 と同じ）
  - I2 `chmod` で送ると直す前も後始末が走り、無視を `mktemp` の後に置いても通る → 採用（偽の `mktemp` で、作ってから名前を返す前にプロセスグループへ送る形にした。`tests/test_c3c_launch.py` の `fake_mktemp()` と `kill -s <sig> 0` の前例に合わせた）
  - I3 実機の確かめの判断 → 初回は「表示だけの変更なので行わない」と計画者が判断を書いたが、確認限定巡 1 で Sol が未解消とした。README 916 行目の文言どおり #284 と同じ実機の確認を行う形（Task 4 Step 2）に改めて採用
  - I4 レビューの後の検証・commit・SHA の扱い → 採用（Task 4 Step 3・4 を SHA で固定し、Task 5 Step 1 で push する SHA を照らす）
  - M1 `use_mcp()` を明記 → 採用
  - M2 欠落のときは state ディレクトリだけ作る・mode を戻してから確かめる・skip は権限の場合だけ → 採用
  - M3 計画の置き場と PR 後の担当 → 採用
- 確認限定巡 1: Codex（I1〜I4、所要 44 秒）→ I1・I2・I4 は直った。I3 が残った（README が `clean_state_entry()` の変更に実機の確認を求めるのに、計画は表示だけの変更を理由に省いていた）。修正後に渡せる。生の出力 `2026-12-14-approval-record-tidy-300-302/codex-confirm1.md`
- 確認限定巡 1: Claude（I1〜I3、session `b75cbe17-95de-4ff4-a6a1-f428f3d32035`、所要 24 秒）→ 直った。実装に渡せる。生の出力 `2026-12-14-approval-record-tidy-300-302/claude-confirm1.md`
- 確認限定巡 2: Codex（I3、所要 25 秒）→ 直った。実装に渡せる。生の出力 `2026-12-14-approval-record-tidy-300-302/codex-confirm2.md`
- 承認の後の最初の作業（plan-review の手順 7。済み）: この計画を `docs/superpowers/plans/2026-12-14-approval-record-tidy-300-302.md` に、版と生の出力（Codex は最終メッセージだけ、Claude は `.result` だけ。ホストの絶対パスを外す）を `docs/superpowers/plans/2026-12-14-approval-record-tidy-300-302/` に写し、記録の節のパスをそこへの相対パスに直して、ブランチに commit する。review-data の表に初回の結果を写し、台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に所要と枠の残量を書く。

承認: jj1xgo が 2026-12-14 にこの計画を承認した（ExitPlanMode）。

区分: 境界（`docs/development-invariants.md` の承認の記録の項が決める書き込み関数の信号の扱いを変える。セキュリティ境界の不変条件の文書も変える）
推奨実装: Opus（セキュリティ境界の不変条件に触れるため、グローバル指示の「Opus を推す条件」に当たる。Sonnet は、手順が逐語に近いので実装はできる見込みだが、境界の条件で外した。Codex は c3c の運用で専らレビュアー）
実装: Opus（jj1xgo 指定、2026-12-14。計画者と同じセッション〈claude-opus-5-5〉で executing-plans により実装する）
