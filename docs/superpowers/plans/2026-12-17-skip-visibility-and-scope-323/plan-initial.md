> 公開の写しの注記: 計画レビューの初回（C1）が挙げたとおり、初版の 159 行目のリンク `(#起動の身元情報)` は計画自身の見出しを指していて、lint のアンカーの検査に掛かる。この写しでは、そのリンク先を README の見出し（`../../../../README.md#起動の身元情報`）に替えた。ほかは初版のまま。

# 「symlink を辿らない」の保証の範囲と、成功した run での試験の skip の見え方（#323）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `test-build.sh` の実行で unittest の skip（試験の名前と理由）を端末に出し、README と不変条件の「symlink を辿らない」の文に保証の範囲を書く。

**Architecture:** `test-build.sh` の unittest の呼び出しをすべて `-v` にし、`check()` がコマンドの出力から skip の行を拾って PASS/FAIL の行の下に出す（端末とログ）。拾えた行の数が unittest の集計の `skipped=N` と合わなければ、その件数も出す。`check()` の振る舞いは、新しい試験 `tests/test_test_build_check.py` が `test-build.sh` から `check()` を取り出し、本物の unittest の出力で確かめる。文書は既にある限界の記述への参照を足すだけで、新しい保証を足さない。

**Tech Stack:** bash（`test-build.sh`）、Python 3 の unittest、Markdown。

**Spec:** `docs/superpowers/specs/2026-12-17-skip-visibility-and-scope-323-design.md`（commit 76009af。jj1xgo が 2026-12-17 に方式 A を選び、設計を承認した）

## Context

PR #317（#297）の二重レビューで、直さずにマージした Minor 2 件が #323 に残っている。(1) README の身元情報の節と不変条件の承認記録の項の「symlink を辿らない」は、単独で読むと競合のときも含めて保証しているように見える（実際の範囲と限界は、README の「限界」、不変条件の身元情報の項、`state_dir_enter()` のコメントに書いてある）。(2) CI の成功した run では、`test_identity_passed_when_store_is_bind_mount` などが走ったのか skip になったのかが見えない。計画者が調べたところ、`test-build.sh` は unittest を `-v` なしで呼ぶので、`.claude/test-results/` のログにも `OK (skipped=N)` の件数しか残らない。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画のため、Task 1 の前に 1 回読み込む）。
- 作業は worktree `.claude/worktrees/skip-visibility-and-scope-323`（ブランチ `worktree-skip-visibility-and-scope-323`、基点 c1382cd、設計 76009af）で行う。普段の checkout（リポジトリの直下）では `git switch` しない。
- `ci.yml` と `c3c` 本体は変えない（設計の「ゴールでないもの」）。skip を失敗として扱わない。
- 挙動を変えたら README の該当の節も同じ commit で直す（root `AGENTS.md`）。`check()` の変更と README「変更後の確認」の CI の段は同じ commit（Task 1）にする。
- 文書は新しい保証を足さない。保証の範囲は `state_dir_enter()`（`c3c`）のコメントと、`docs/development-invariants.md` の起動の身元情報の項（#281 の項）の書き方に合わせる。
- ファイルを編集したら、同じターンで `./lint.sh` を回し、rc 0・WARNING 0・最後の行 `lint OK` を確かめる。例外は root `AGENTS.md`「開発の進め方」のとおり（shellcheck・ruff の版が CI の固定版と違うという WARNING は、README.md「変更後の確認」節が想定内とする場合だけ認め、報告に版を書く。Compose の検証や ruff の検査を飛ばしたときは理由とともに `not run` と報告し、PR の CI の成功で確かめる）。
- push は jj1xgo に確かめてから行う。
- この計画の写し `docs/superpowers/plans/2026-12-17-skip-visibility-and-scope-323.md` は、計画者が承認の直後に置いて commit する。実装者は作らず、変えない。

## Review Focus

- docstring のある試験の skip: `-v` では「`<試験> (<モジュール>.<クラス>.<試験>)`」の行と「`<docstring の 1 行目> ... skipped '<理由>'`」の行に割れる（計画者が Python 3.14.11 で確かめた）。試験の名前が出なければ、どの試験か分からない。Task 1 の `test_docstring_skip_shows_test_name` で見る。
- 試験が skip の前に標準エラー出力へ書いた場合: `skipped '<理由>'` が行頭に来て拾えない（計画者が確かめた。集計は `skipped=3`、拾える行は 2）。黙って落とすと「`skip:` が出ていなければ走った」が偽になる。Task 1 の `test_unmatched_skip_is_counted` で、件数の行が出ることを見る。
- subTest の中の skip（行頭に空白）とクラス単位の skip（`setUpClass (<モジュール>.<クラス>) ... skipped '<理由>'`）: どちらも出る。Task 1 で見る。
- 試験が失敗した run: FAIL の行の下にも skip の行が出る。Task 1 で見る。
- skip の無い run: PASS の行のほかに何も足さない。Task 1 で見る。

---

### Task 1: `check()` が unittest の skip を端末に出す

**Files:**
- Create: `tests/test_test_build_check.py`
- Modify: `test-build.sh`（`check()`〈今は 28 行目〉と、`run_launcher_tests()` の中の unittest の呼び出し 19 か所〈今は 1167〜1185 行目〉）
- Modify: `README.md`（「変更後の確認」の CI の段〈今は 878 行目〉）

**Interfaces:**
- Consumes: なし
- Produces: `check "<説明>" <コマンド>...` の呼び出し方は変えない（`PASS`・`FAIL`・`LOG_FILE` の扱いも同じ）。端末に足す行は、どれも `    skip: ` で始まる

- [ ] **Step 1: 失敗する試験を書く**

`tests/test_test_build_check.py` に `class CheckSkipLinesTests(unittest.TestCase)` を作る。`setUp` で、`test-build.sh` の本文から `check()` の定義を取り出し（`re.search(r'^check\(\) \{\n.*?^\}\n', text, re.M | re.S)`）、一時ディレクトリを用意する。補助 `run_check(self, module_source) -> tuple[str, str]` は、試料を一時ディレクトリに `test_sample.py` として書き、`bash -c` で `set -u; LOG_FILE=<一時ディレクトリ>/log; PASS=0; FAIL=0;` と取り出した定義を読み込んでから `check "sample" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s <一時ディレクトリ> -p test_sample.py -v` を走らせ、(標準出力, ログの中身) を返す（呼び出しの形は `test-build.sh` の既存の行と同じ）。skip の理由は ASCII にする（CI のロケールに依存しない）。基本の試料:

```python
SAMPLE = '''
import unittest

class Plain(unittest.TestCase):
    def test_ok(self):
        pass

    def test_plain_skip(self):
        self.skipTest('reason-plain')

    def test_doc_skip(self):
        """docstring line."""
        self.skipTest('reason-doc')

    def test_sub_skip(self):
        with self.subTest(i=1):
            self.skipTest('reason-sub')

class ClassLevel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raise unittest.SkipTest('reason-class')

    def test_never(self):
        pass
'''
```

試験:

- `test_skip_lines_go_to_stdout_and_log`: 標準出力に `[PASS]` の行があり、`reason-plain`・`reason-sub`・`reason-class`・`reason-doc` を含む行がそれぞれちょうど 1 つあり、どれも `    skip: ` で始まり、`[PASS]` の行より後にある。`test_ok` を含む行は標準出力に無い。`unittest の集計` を含む行も無い（件数が合うので）。ログには、標準出力のそれらの行と、unittest の出力の全文（`test_ok` の `... ok` の行を含む）の両方がある。
- `test_docstring_skip_shows_test_name`: 標準出力で `reason-doc` を含む行のすぐ前の行が `    skip: test_doc_skip (` で始まる。
- `test_skip_lines_after_fail`: 基本の試料の `Plain` に `def test_fail(self): self.fail('x')` を足した版で、標準出力に `[FAIL]` の行と `reason-plain` の行がある。
- `test_unmatched_skip_is_counted`: `def test_noisy(self): import sys; sys.stderr.write('noise\n'); self.skipTest('reason-noisy')` と `reason-plain` の試験だけの試料で、標準出力に `    skip: unittest の集計では 2 件の skip、拾えたのは 1 件（全文はログ）` の行がちょうど 1 つある。
- `test_no_skip_adds_nothing`: `test_ok` だけの試料で、標準出力がちょうど 1 行（`[PASS]` の行）。
- `test_every_unittest_call_is_verbose`: `test-build.sh` の本文で `python3 -m unittest discover` を含む行が 20 行（19 か所と、Step 3 で足す 1 か所）あり、どの行も `python3 -m unittest` より後ろの部分に `-v` を語として含む（`re.search(r'(?<!\S)-v(?!\S)', line.split('python3 -m unittest', 1)[1])`）。

- [ ] **Step 2: 試験が落ちることを見る**

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（下の Expected と違えば、その場で原因を調べる）

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_test_build_check.py -v`
Expected: `test_no_skip_adds_nothing` だけ PASS、ほかの 5 件は FAIL。

- [ ] **Step 3: `check()`・unittest の呼び出し・README を直す**

`check()` は、PASS/FAIL の行を出した後、ログに全文を書く前に、`output` を `awk` 1 本に通し、出た行を `tee -a "$LOG_FILE"` で端末とログに出す。awk のすること:

- ` ... skipped ` を含む行を、行頭の空白を除いて `    skip: ` を前に付けて出す。その行のすぐ前の行が ` ... ` を含まず、試験の名前の形（`^[^ ].* \([^ ]+\)$`）なら、その前の行も同じ形で先に出す（docstring で割れた場合）。数えるのは ` ... skipped ` の行だけ。
- unittest の集計の行（`^(OK|FAILED) \(.*skipped=[0-9]+`）から `skipped=` の数を取り、拾えた数と違えば、最後に `    skip: unittest の集計では <N> 件の skip、拾えたのは <M> 件（全文はログ）` を出す。集計の行が無いか `skipped=` が無ければ、何もしない。

関数の上のコメントに、unittest は `-v` で呼び、skip の行を端末にも出す理由（成功した run でも skip と理由が見えるように。#323）と、試験の出力が混じって拾えなかった skip は件数の行で知らせることを書く。

`run_launcher_tests()` の unittest の 19 か所の末尾（`-p "<パターン>"` の後）に ` -v` を足す。同じ塊の最後に 1 行足す: `check "test-build.sh の check() が unittest の skip（試験の名前と理由）を端末に出す（#323）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_test_build_check.py" -v`。

README「変更後の確認」の「`test-build.sh` は検査の詳細を `.claude/test-results/` のログにしか書かないので、CI はどれかが失敗したときだけそのログを Actions に出す。」の直後に、次の文を足す。

> ただし unittest で skip になった試験は、名前と理由を検査の行の下に `skip:` で端末にも出す（成功した run でも見える。理由の行を拾えなかった skip は、unittest の集計との件数の差を `skip:` の行で知らせる。`skip:` の行が無ければ、その検査の試験は 1 つも skip にならなかった。`check()` のこの振る舞いは `tests/test_test_build_check.py` が見る〈`--launcher-only` に含む〉。[#323](https://github.com/jj1xgo/c3c/issues/323)）。

- [ ] **Step 4: 試験が通ることを見る**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_test_build_check.py -v`
Expected: 6 件 OK。

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。

```bash
git add -- tests/test_test_build_check.py test-build.sh README.md
git commit -m "test-build: unittest を -v で呼び、skip の試験の名前と理由を端末にも出す（#323）" -- tests/test_test_build_check.py test-build.sh README.md
```

- [ ] **Step 6: 変異で落ちることを見る**

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（結果が表と違えば、先に `git restore -- test-build.sh` で戻してから、その場で原因を調べる）

`git status --porcelain` が空であることを確かめてから（Step 5 で commit 済み）、変異を 1 つずつ入れて Step 4 のコマンドを回し、`git restore -- test-build.sh` で戻す。

| 変異（`test-build.sh`） | Expected |
|---|---|
| awk の「前の行も出す」の条件を外す | `test_docstring_skip_shows_test_name` だけ FAIL |
| awk の件数の突き合わせ（最後の行）を外す | `test_unmatched_skip_is_counted` だけ FAIL |
| 19 か所のうち 1 か所の ` -v` を消す | `test_every_unittest_call_is_verbose` だけ FAIL |

3 つの後に `git status --porcelain` が空であることを確かめ、結果を PR 本文に書く。

### Task 2: 文書（「symlink を辿らない」の保証の範囲）

**Files:**
- Modify: `README.md`（承認記録の段〈今は 549 行目〉、起動の身元情報の節の「symlink を辿らない」の段〈今は 693 行目〉）
- Modify: `docs/development-invariants.md`（MCP の承認記録の項〈今は 28 行目〉と Claude の project 設定ゲートの承認記録の項〈今は 30 行目〉。PR #317 の Sol Minor 2 が当時の 27・29 行目として挙げた 2 項）

書く前に、`c3c` の `state_dir_enter()` の上のコメントと、不変条件の起動の身元情報の項（`照合は名前が続いていることを確かめない` の文）を読み、言い方を合わせる。

- [ ] **Step 1: README の起動の身元情報の段**

「…途中が symlink なら、作らずに渡さず、`--clean <dir>` はリンク先を消さない）。」の直後に、次の文を足す。

> 辿らないことで保証するのは、入る時点で symlink かディレクトリでないと判定した段には入らないことと、入るたびに、その段から state ディレクトリまでの全段の device と inode を照合すること（[#297](https://github.com/jj1xgo/c3c/issues/297)）まで。段の名前が続いていることと、照合の途中・照合の後の差し替えは確かめない（下の「限界」）。

- [ ] **Step 2: README の承認記録の段**

計画者が足したもの（設計が挙げた 2 か所の外）。同じ置き場の仕組み（`state_dir_enter()`）について「どちらもリンク先の外のディレクトリを作る・モードを変える・書く・消すことはしない」と言い切っており、単独で読むと同じく競合のときも含めて保証しているように見えるため。その #284 の文（「…消さずにスキップする（[#284](…)。どちらも…ことはしない）。」）の直後に、次の文を足す。

> この保証の範囲は起動の身元情報の置き場と同じで、入る時点で symlink かディレクトリでないと判定した段に入らないことと、入るたびの全段の device と inode の照合（[#297](https://github.com/jj1xgo/c3c/issues/297)）まで。段の名前が続いていることと、照合の途中・照合の後の差し替えは確かめない（「[起動の身元情報](../../../../README.md#起動の身元情報)」の限界）。

- [ ] **Step 3: 不変条件の承認記録の 2 項**

28 行目の「置き場の `mcp-approvals` の段では symlink を辿らない（#284）:」と、30 行目の「置き場の `mcp-approvals` と `claude-project` の段では symlink を辿らない（#284）:」の、それぞれ「（#284）」を次にする（コロンの後ろは今のまま）。

> （#284。保証するのは、入る時点で lstat が symlink かディレクトリでないと判定した段に入らないことと、入るたびの全段の device と inode の照合〈#297〉まで。名前が続いていることと、照合の途中・照合の後の差し替えは確かめない。起動の身元情報の項と README の限界）

- [ ] **Step 4: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`（Markdown のアンカーの検査が `#起動の身元情報` を通すこと）。

```bash
git add -- README.md docs/development-invariants.md
git commit -m "docs: symlink を辿らない保証の範囲を、承認記録と身元情報の文にも書く（#323）" -- README.md docs/development-invariants.md
```

### Task 3: 全体の確かめと PR

- [ ] **Step 1: 全体の確かめ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。
Run: `./test-build.sh --validator-only` → 最後の集計が `FAIL=0`（`check()` は全モード共通のため。CI も回す）。
Run: `./test-build.sh --launcher-only` → 最後の集計が `FAIL=0`。端末の出力の `skip:` の行を全部 PR 本文に写す（無ければ「skip なし」と書く）。
引数なしの `./test-build.sh`・`--build-only`・`--config-ro-only` は not run（実イメージのビルドと実 podman が要る。`check()` の変更は上の 2 つのモードと Task 1 の試験で通っている）と PR 本文に書く。

- [ ] **Step 2: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch（push して PR を作る選択肢を名前で選ぶ）

push の前に jj1xgo に確かめる。PR の題は「test-build: 試験の skip を端末に出し、symlink を辿らない保証の範囲を書く（#323）」、本文は `Closes #323`、変更、変異の確かめの結果、検証（実行したものと not run）、区分 通常で計画レビュー済み・PR 前の正式なレビューなし・PR 後の二重レビューはこれから作成に関わっていないセッションで行うこと、署名（実効モデルを transcript で確かめてから書く）。

- [ ] **Step 3: CI のログで見えることを確かめる**

CI の「lint とビルド不要のテスト」が終わったら、`gh run view <run の ID> --log` の「test-build.sh --launcher-only を実行する」の段で `skip:` の行を探し、`test_identity_passed_when_store_is_bind_mount` と、同じ skip の条件を持つ前からの試験（`unshare` の probe の試験）が skip になったか（なったなら理由）を PR 本文に書き足す（#323 の完了の条件 2）。件数の行（`unittest の集計では`）が出ていれば、それも書く。

- [ ] **Step 4: handover**

handover skill（`~/.agents/skills/handover/SKILL.md`）で、PR 後の二重レビューを次の一手の先頭に書く（作成に関わっていない対話セッションが Claude 側を担い、Codex は Sol を起動した直後に Astra も起動する。グローバル `AGENTS.md` の『ホストのレビューの Codex 側に Astra（6.3）も加える』）。台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。

---

## 計画レビューの記録

- Self-Review: Task 1 の変異の前に commit を置いた（未 commit の変更と変異を分けるため）。advisor（1 回）の指摘で、不変条件の 28 行目（MCP の承認記録）を足した（PR #317 当時の 27・29 行目を `git show 9558ae2` で確かめた）、README の CI の段を Task 1 の commit に移した（root `AGENTS.md` の同じ commit の決まり）、拾えなかった skip を集計との件数の差で知らせるようにした（出力が混じる形を計画者が確かめた）、`--validator-only` を確かめに足した、`tests/test_network_timeouts.py`（`stage_common_context` を取り出すだけ）と `tests/test_codex_bwrap.py`（コメントだけ）が影響を受けないことを確かめた。
- （計画レビューの結果は、この後に書く）

区分: 通常（`test-build.sh` の出し方と試験、文書だけ。止める条件・権限・秘密・`~/.claude` には触れない。文書は保証の範囲を既にある限界に合わせて正確にするだけで、規則を変えない。計画レビューと PR 後の二重レビューを行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、設計判断は設計と計画で済み、ホスト専用でもない。計画が試験の中身と Expected まで決めているので 6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。push は Task 3 で jj1xgo に確かめる）

