# 「symlink を辿らない」の保証の範囲と、成功した run での試験の skip の見え方（#323）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `test-build.sh` の実行で unittest の skip（試験の名前と理由）を端末に出し、README と不変条件の「symlink を辿らない」の文に保証の範囲を書く。

**Architecture:** `test-build.sh` の unittest の呼び出しをすべて `-v` にし、`check()` が unittest の出力から skip の結果の行を拾って PASS/FAIL の行の下に出す（端末とログ）。拾えた数が unittest の集計の `skipped=N` と合わなければその件数を、集計の行を読めなければその旨を出す。unittest の検査かどうかはコマンドの引数（`-m unittest`）で決める。拾うのは unittest の結果の形（試験の識別子で始まる行）だけ。件数の行と読めない旨の行は分かる範囲の手がかりで、`skip:` の行が無いことで skip が無かったことは保証しない（出力の文字から拾う方式の限界。jj1xgo が 2026-12-17 に、この保証を外して縮めると決めた）。`check()` の振る舞いは、新しい試験 `tests/test_test_build_check.py` が `test-build.sh` から `check()` を取り出し、本物の unittest の出力で確かめる。文書は既にある限界の記述への参照を足すだけで、新しい保証を足さない。

**Tech Stack:** bash（`test-build.sh`）、POSIX awk、Python 3 の unittest、Markdown。

**Spec:** `docs/superpowers/specs/2026-12-17-skip-visibility-and-scope-323-design.md`（commit 76009af。jj1xgo が 2026-12-17 に方式 A を選び、設計を承認した）

## Context

PR #317（#297）の二重レビューで、直さずにマージした Minor 2 件が #323 に残っている。(1) README の身元情報の節と不変条件の承認記録の項の「symlink を辿らない」は、単独で読むと競合のときも含めて保証しているように見える（実際の範囲と限界は、README の「限界」、不変条件の身元情報の項、`state_dir_enter()` のコメントに書いてある）。(2) CI の成功した run では、`test_identity_passed_when_store_is_bind_mount` などが走ったのか skip になったのかが見えない。計画者が調べたところ、`test-build.sh` は unittest を `-v` なしで呼ぶので、`.claude/test-results/` のログにも `OK (skipped=N)` の件数しか残らない。#323 の完了の条件 2（走ったか skip になったか、skip ならその理由が見える）は、skip になった試験は拾えた場合に名前と理由が出て、出なければ「skip の行は出なかった」という手がかりが見えることで満たすと扱う（jj1xgo が 2026-12-17 に、`skip:` が無いことで skip が無かったと保証する案を外して縮めると決めた。計画レビューの記録の診断の行）。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画のため、Task 1 の前に 1 回読み込む）。
- 作業は worktree `.claude/worktrees/skip-visibility-and-scope-323`（ブランチ `worktree-skip-visibility-and-scope-323`、基点 c1382cd、設計 76009af）で行う。普段の checkout（リポジトリの直下）では `git switch` しない。
- `ci.yml` と `c3c` 本体は変えない（設計の「ゴールでないもの」）。skip を失敗として扱わない。`check()` の PASS/FAIL の判定と `PASS`・`FAIL` の数え方は変えない。
- 挙動を変えたら README の該当の節も同じ commit で直す（root `AGENTS.md`）。`check()` の変更と README「変更後の確認」の CI の段は同じ commit（Task 1）にする。
- 保証しないこと（jj1xgo が 2026-12-17 に決めた）: `skip:` の行が出ないことは、skip が無かったことの保証にしない。約束するのは「skip になった試験は、拾えれば名前と理由が出る」「拾えなかったことが分かる範囲では件数の行か読めない旨の行で知らせる」まで。README・コメント・PR 本文で「`skip:` が無いので走った」と言い切らない。件数の行と読めない旨の行への新しい反例（試験の出力が結果や集計の行と同じ形になる、など）は、この線の外の手がかりの限界として扱う。
- 文書は新しい保証を足さない。保証の範囲は `state_dir_enter()`（`c3c`）のコメントと、`docs/development-invariants.md` の起動の身元情報の項（#281 の項）の書き方に合わせる。
- awk は POSIX の範囲で書く（`match()` と `RSTART`・`RLENGTH`、`sub`・`gsub`。gawk だけの 3 引数の `match()`・`gensub` などは使わない。前例 `examples/hooks/block-pr-approve.sh`）。CI の runner の awk が mawk でも動くため。
- ファイルを編集したら、同じターンで `./lint.sh` を回し、rc 0・WARNING 0・最後の行 `lint OK` を確かめる。例外は root `AGENTS.md`「開発の進め方」のとおり（shellcheck・ruff の版が CI の固定版と違うという WARNING は、README.md「変更後の確認」節が想定内とする場合だけ認め、報告に版を書く。Compose の検証や ruff の検査を飛ばしたときは理由とともに `not run` と報告し、PR の CI の成功で確かめる）。
- push は jj1xgo に確かめてから行う。PR 本文やコメントに写す出力（`skip:` の行、CI のログ）は、写す前にホストの絶対パス（`/home/`・`/tmp/` など）が無いことを確かめ、あれば外す（skip の理由には `probe.stderr` がそのまま入る。`tests/test_c3c_launch.py` の `unshare` の probe）。
- この計画の写し `docs/superpowers/plans/2026-12-17-skip-visibility-and-scope-323.md` は、計画者が承認の直後に置いて commit する。実装者は作らず、変えない。計画者は写すときに、記録節のホストの一時パスと session の識別子を外し、保存した生の出力の相対の名前（`2026-12-17-skip-visibility-and-scope-323/<名前>.md`）に置き換える。計画の中の文案は、計画自身のリンクとして Markdown のアンカーの検査（`lint.sh` の `tests/md-anchors.py --git`。`docs/superpowers/` も見る）に掛からないよう、コードブロックに入れてある。

## Review Focus

- docstring のある試験の skip: `-v` では「`<試験> (<モジュール>.<クラス>.<試験>)`」の行と「`<docstring の 1 行目> ... skipped '<理由>'`」の行に割れる。subTest と重なると、名前の行が字下げされ subTest の引数を伴う（「`  test_doc (…) (i=1, s='a b')`」。計画者が Python 3.14.11 で確かめた）。試験の名前が出なければ、どの試験か分からない。Task 1 の `test_docstring_skip_shows_test_name`・`test_docstring_subtest_skip_shows_test_name` で見る。
- 試験自身の出力が混じる場合: skip の前に試験が書いた出力で `skipped '<理由>'` が行頭に来て拾えない。逆に、試験が「`… ... skipped …`」の形の文を出すと、skip と取り違えうる（Sol・Astra の計画レビューで再現）。識別子で始まる結果の形の行だけを拾うので、計画レビューで再現した形（識別子の後に試験の文が続く行、識別子の無い行）は取り違えず、拾えなかった分は分かる範囲で件数の行で知らせる。試験自身が結果や集計の行とまったく同じ形の文を出す場合は取り違えうる（出力の文字から拾う方式 A の限界。Global Constraints の「保証しないこと」）。Task 1 の `test_unmatched_skip_is_counted`・`test_fake_skip_text_is_not_taken` で見る。
- 色付きの出力: `PYTHON_COLORS=1`（か `FORCE_COLOR`）を受け継ぐと、Python 3.14 の unittest は結果の語と集計を ANSI で色付けする（計画者が `python3 -m unittest` で確かめた）。色の制御の文字を除いてから判定する。Task 1 の `test_colored_output_is_read` で見る。
- unittest でないコマンドの出力: `check()` はほかの検査にも使う。引数に `-m unittest` の無いコマンドの出力からは何も出さない。逆に unittest の検査が途中で抜けて（`os._exit(0)` など）rc 0 で集計の行が無いときは、読めない旨を出す（Astra の確認限定巡で再現）。Task 1 の `test_non_unittest_output_adds_nothing`・`test_unreadable_summary_is_reported` で見る。
- 試験が失敗した run: FAIL の行の下にも skip の行が出て、`FAIL` が 1 増える。Task 1 の `test_skip_lines_after_fail` で見る。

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

`tests/test_test_build_check.py` に `class CheckSkipLinesTests(unittest.TestCase)` を作る。`test-build.sh` は `Path(__file__).resolve().parents[1] / 'test-build.sh'` から読む。`setUp` で、その本文から `check()` の定義を取り出し（`re.search(r'^check\(\) \{\n.*?^\}\n', text, re.M | re.S)`。見つからなければ失敗）、一時ディレクトリを用意する。補助 `run_check(self, module_source, extra_env=None) -> tuple[str, str, int, int]` は、試料を一時ディレクトリに `test_sample.py` として書き、`bash -c` で `set -u; LOG_FILE=<一時ディレクトリ>/log; PASS=0; FAIL=0;` と取り出した定義を読み込んでから `check "sample" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s <一時ディレクトリ> -p test_sample.py -v` を走らせ、最後に `PASS` と `FAIL` の値を一時ファイルに書かせて、(標準出力, ログの中身, PASS, FAIL) を返す（呼び出しの形は `test-build.sh` の既存の行と同じ。`extra_env` は子の環境に足す）。補助 `run_check_command(self, *command) -> tuple[str, str, int, int]` は、同じ形で任意のコマンドを `check "sample"` に渡す。試料は raw 文字列（`r'''…'''`）で書き、skip の理由は ASCII にする（CI のロケールに依存しない）。基本の試料:

```python
SAMPLE = r'''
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

- `test_skip_lines_go_to_stdout_and_log`: 基本の試料で、標準出力に `[PASS]` の行があり、`reason-plain`・`reason-sub`・`reason-class`・`reason-doc` を含む行がそれぞれちょうど 1 つあり、どれも `    skip: ` で始まり、`[PASS]` の行より後にある。`test_ok` を含む行と `unittest の集計` を含む行は標準出力に無い。ログには、標準出力のそれらの行と、unittest の出力の全文（`test_ok` の `... ok` の行を含む）の両方がある。PASS は 1、FAIL は 0。
- `test_docstring_skip_shows_test_name`: 基本の試料で、標準出力の `reason-doc` を含む行のすぐ前の行が `    skip: test_doc_skip (` で始まる。
- `test_docstring_subtest_skip_shows_test_name`: `test_doc` に docstring `"""docstring line."""` があり、`with self.subTest(i=1, s='a b'): self.skipTest('reason-docsub')` をする試料で、標準出力の `reason-docsub` を含む行のすぐ前の行が `    skip: test_doc (` で始まり、`(i=1, s='a b')` を含む。`unittest の集計` を含む行は無い。
- `test_skip_lines_after_fail`: 基本の試料の `Plain` に `def test_fail(self): self.fail('x')` を足した版で、標準出力の `[FAIL]` の行より後に `reason-plain` の行がある。PASS は 0、FAIL は 1。
- `test_unmatched_skip_is_counted`: `test_noisy`（`print('noise', file=sys.stderr)` の後に `self.skipTest('reason-noisy')`）と `test_plain_skip` だけの試料で、標準出力に `    skip: unittest の集計では 2 件の skip、拾えたのは 1 件（全文はログ）` の行がちょうど 1 つあり、`reason-plain` の行がある。
- `test_fake_skip_text_is_not_taken`: `test_noisy`（`print("ignored ... skipped 'fake'", file=sys.stderr)` の後に `self.skipTest('reason-real')`）と、skip しない `test_chatty`（`print("message ... skipped 'cache'", file=sys.stderr)` だけ）の試料で、標準出力に `fake` と `cache` を含む行が無く、`    skip: unittest の集計では 1 件の skip、拾えたのは 0 件（全文はログ）` の行がちょうど 1 つある。
- `test_colored_output_is_read`: 基本の試料を `extra_env={'PYTHON_COLORS': '1'}` で走らせ、`reason-plain`・`reason-doc` の行があり、`    skip: ` で始まる行に `\x1b` が無い。`unittest の集計` を含む行は無い。
- `test_non_unittest_output_adds_nothing`: `run_check_command('printf', "a (b.c) ... skipped 'x'\\n")` で、標準出力がちょうど 1 行（`[PASS]` の行）。
- `test_no_skip_adds_nothing`: `test_ok` だけの試料で、標準出力がちょうど 1 行（`[PASS]` の行）。
- `test_unreadable_summary_is_reported`: `test_a_skip`（`self.skipTest('reason-a')`）と `test_b_exit`（`os._exit(0)`）の試料（rc 0 で、`Ran` の行も集計の行も出ない）で、標準出力に `[PASS]` の行があり、最後の行が `    skip: unittest の集計の行を読めない（skip の有無は全文のログで見る）`。
- `test_every_unittest_call_is_verbose`: `test-build.sh` の本文で、`check "` の呼び出しの行（`re.match(r'\s*check "', line)`）のうち `python3 -m unittest discover` を含むものが 19 行以上あり、どの行も `python3 -m unittest` より後ろの部分に `-v` を語として含み（`re.search(r'(?<!\S)-v(?!\S)', line.split('python3 -m unittest', 1)[1])`）、そのうち 1 行が `-p "test_test_build_check.py"` を含む。

- [ ] **Step 2: 試験が落ちることを見る**

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（下の Expected と違えば、その場で原因を調べる）

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_test_build_check.py -v`
Expected: `test_no_skip_adds_nothing` と `test_non_unittest_output_adds_nothing` が PASS、ほかの 9 件は FAIL か ERROR。

- [ ] **Step 3: `check()`・unittest の呼び出し・README を直す**

`check()` は、PASS/FAIL の行を出した後、ログに全文を書く前に、`output` を awk 1 本に通し、出た行を `tee -a "$LOG_FILE"` で端末とログに出す。awk のプログラムは `check()` の本文の中に書く（試験は `check()` の定義だけを取り出すため。外の変数や関数に置かない。行頭に `}` を置かない）。awk のすること（下の「識別子」は、行頭の空白を除いた後の `^[A-Za-z_][A-Za-z0-9_]* \([A-Za-z0-9_.]+\)( \(.*\))?`）:

- 各行から、色の制御の文字（ESC `[` 数字と `;` の並び `m`）を除き、行頭の空白を除く。
- 「識別子 ` ... skipped '` … `'`」で行全体ができている行を skip の行として記録し、数える。
- そうでなく、行が ` ... skipped '` … `'` で終わり、すぐ前の行（同じく除いた後）が「識別子」だけでできているとき（docstring で割れた場合）は、前の行と、この行を記録し、この行を数える。
- unittest の検査かどうかは、awk の前に bash で、`check()` が受け取ったコマンドの引数に `-m` のすぐ後の `unittest` があるかで決め、awk に変数で渡す（出力の `Ran` の行では決めない。途中で抜けた unittest を見落とさないため）。行全体が `^(OK|FAILED)( \(.*\))?$` の行を集計の行とし（同じ形の行が 2 つ以上あれば最後のもの）、その行の `skipped=<数>` の数を取る（無ければ 0）。
- 終わりに、unittest の検査のときだけ、記録した行を `    skip: ` を前に付けて順に出す。集計の行が無ければ、最後に `    skip: unittest の集計の行を読めない（skip の有無は全文のログで見る）` を出す。集計の行があり、その数が数えた数と違えば、最後に `    skip: unittest の集計では <N> 件の skip、拾えたのは <M> 件（全文はログ）` を出す。unittest の検査でなければ何も出さない。

関数の上のコメントに、unittest は `-v` で呼び、skip の行を端末にも出す理由（成功した run でも skip と理由が見えるように。#323）、拾うのは unittest の結果の形の行だけで、試験の出力が混じって拾えなかった skip は分かる範囲で件数の行か読めない旨の行で知らせること、出力の文字から拾うので取りこぼしや取り違えがありうること（試験自身が結果や集計の行と同じ形の文を出す場合、docstring の 1 行目がその形の場合など）、`skip:` の行が無いことは skip が無かったことの保証にならないこと（README と同じ。#323）、を書く。コメントに `python3 -m unittest discover` の文字列を書かない。

`run_launcher_tests()` の unittest の 19 か所の末尾（`-p "<パターン>"` の後）に ` -v` を足す。19 か所の最後の行（今は 1185 行目の Codex 起動口の行）の直後に 1 行足す: `check "test-build.sh の check() が unittest の skip（試験の名前と理由）を端末に出す（#323）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_test_build_check.py" -v`。

README「変更後の確認」の「`test-build.sh` は検査の詳細を `.claude/test-results/` のログにしか書かないので、CI はどれかが失敗したときだけそのログを Actions に出す。」の直後に、次の文を足す。

```markdown
ただし unittest の検査で skip になった試験は、名前と理由を検査の行の下に `skip:` で端末にも出す（成功した run でも見える）。試験の出力が混じって理由の行を拾えなかった skip は、分かる範囲で、unittest の集計との件数の差か、集計の行を読めなかったこと（途中で抜けたときなど）を `skip:` の行で知らせる。拾うのは出力の文字なので、取りこぼしや取り違えはありうる（試験自身が結果や集計の行と同じ形の文を出すときなど）。`skip:` の行が無いことは、skip が無かったことの保証にはしない（確かめるときは `.claude/test-results/` の全文のログで見る）。bash で書いた検査の中の飛ばしは対象外。`check()` のこの振る舞いは `tests/test_test_build_check.py` が見る（`--launcher-only` に含む。[#323](https://github.com/jj1xgo/c3c/issues/323)）。
```

- [ ] **Step 4: 試験が通ることを見る**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_test_build_check.py -v`
Expected: 11 件 OK。

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。

```bash
git add -- tests/test_test_build_check.py test-build.sh README.md
git commit -m "test-build: unittest を -v で呼び、skip の試験の名前と理由を端末にも出す（#323）" -- tests/test_test_build_check.py test-build.sh README.md
```

- [ ] **Step 6: 変異で落ちることを見る**

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（結果が表と違えば、先に `git restore -- test-build.sh` で戻してから、その場で原因を調べる）

`git status --porcelain` が空であることを確かめてから（Step 5 で commit 済み）、変異を 1 つずつ入れて Step 4 のコマンドを回し、`git restore -- test-build.sh` で戻す。

| 変異（`test-build.sh` の `check()` の awk、または呼び出し） | Expected |
|---|---|
| docstring で割れた場合の処理（前の行と組で記録する枝）を消す。skip の行は、識別子で始まる行だけを記録する | `test_docstring_skip_shows_test_name`・`test_docstring_subtest_skip_shows_test_name`・`test_skip_lines_go_to_stdout_and_log`・`test_colored_output_is_read` が FAIL（`reason-doc` が出ず、件数の行が出る） |
| 件数の突き合わせ（終わりの件数の行）を消す | `test_unmatched_skip_is_counted`・`test_fake_skip_text_is_not_taken` だけ FAIL |
| 色の制御の文字を除く処理を消す | `test_colored_output_is_read` だけ FAIL |
| unittest の検査かどうかの判定を外し、いつでも unittest の検査として扱う | `test_non_unittest_output_adds_nothing` だけ FAIL |
| 集計の行を読めないときの行を消す | `test_unreadable_summary_is_reported` だけ FAIL |
| 19 か所のうち 1 か所の ` -v` を消す | `test_every_unittest_call_is_verbose` だけ FAIL |

5 つの後に `git status --porcelain` が空であることを確かめ、結果を PR 本文に書く。

### Task 2: 文書（「symlink を辿らない」の保証の範囲）

**Files:**
- Modify: `README.md`（承認記録の段〈今は 549 行目〉、起動の身元情報の節の「symlink を辿らない」の段〈今は 693 行目〉）
- Modify: `docs/development-invariants.md`（MCP の承認記録の項〈今は 28 行目〉と Claude の project 設定ゲートの承認記録の項〈今は 30 行目〉。PR #317 の Sol Minor 2 が当時の 27・29 行目として挙げた 2 項）

書く前に、`c3c` の `state_dir_enter()` の上のコメントと、不変条件の起動の身元情報の項（`照合は名前が続いていることを確かめない` の文）を読み、言い方を合わせる。下の文案は、どれもコードブロックの中身をそのまま（コードブロックの印は除いて）貼る。

- [ ] **Step 1: README の起動の身元情報の段**

「…途中が symlink なら、作らずに渡さず、`--clean <dir>` はリンク先を消さない）。」の直後に、次の文を足す。

```markdown
辿らないことで保証するのは、段へ入る前の lstat で symlink かディレクトリでないと判定した段には入らないことと、入るたびに、その段から state ディレクトリまでの全段の device と inode を照合すること（[#297](https://github.com/jj1xgo/c3c/issues/297)）まで。段の名前が続いていることと、照合の途中・照合の後の差し替えは確かめない（下の「限界」）。
```

- [ ] **Step 2: README の承認記録の段**

計画者が足したもの（設計が挙げた 2 か所の外）。同じ置き場の仕組み（`state_dir_enter()`）について「どちらもリンク先の外のディレクトリを作る・モードを変える・書く・消すことはしない」と言い切っており、単独で読むと同じく競合のときも含めて保証しているように見えるため。その #284 の文（「…消さずにスキップする（[#284](…)。どちらも…ことはしない）。」）の直後に、次の文を足す（範囲は記録の書き込みと `--clean <ディレクトリ>` だけ。同じ段の後ろの「限界」にある、記録を読む処理と bind は symlink を辿ることとは別）。

```markdown
この書き込みと `--clean <ディレクトリ>` が保証するのは、起動の身元情報の置き場と同じく、段へ入る前の lstat で symlink かディレクトリでないと判定した段に入らないことと、入るたびの全段の device と inode の照合（[#297](https://github.com/jj1xgo/c3c/issues/297)）まで。段の名前が続いていることと、照合の途中・照合の後の差し替えは確かめない（「[起動の身元情報](#起動の身元情報)」の限界）。
```

- [ ] **Step 3: 不変条件の承認記録の 2 項**

28 行目の「置き場の `mcp-approvals` の段では symlink を辿らない（#284）:」と、30 行目の「置き場の `mcp-approvals` と `claude-project` の段では symlink を辿らない（#284）:」の、それぞれ「（#284）」を次にする（コロンの後ろは今のまま）。

```markdown
（#284。保証するのは、書き込みと `--clean <dir>` が、段へ入る前の lstat で symlink かディレクトリでないと判定した段に入らないことと、入るたびの全段の device と inode の照合〈#297〉まで。名前が続いていることと、照合の途中・照合の後の差し替えは確かめない。起動の身元情報の項と README の限界）
```

- [ ] **Step 4: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`（Markdown のアンカーの検査が README の `#起動の身元情報` を通すこと）。

```bash
git add -- README.md docs/development-invariants.md
git commit -m "docs: symlink を辿らない保証の範囲を、承認記録と身元情報の文にも書く（#323）" -- README.md docs/development-invariants.md
```

### Task 3: 全体の確かめと PR

- [ ] **Step 1: 全体の確かめ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。
Run: `./test-build.sh --launcher-only` → 最後の集計が `FAIL=0`。変えた `check()` を通るのはこのモード。端末の出力の `skip:` の行を全部、ホストの絶対パスを外して PR 本文に写す（無ければ「`skip:` の行は出なかった」と書く）。
Run: `./test-build.sh --validator-only` → 最後の集計が `FAIL=0`（CI と同じ検証を回すため。このモードの検査は `check()` を通らない）。
引数なしの `./test-build.sh`・`--build-only`・`--config-ro-only` は not run（実イメージのビルドと実 podman が要る。`check()` の変更は `--launcher-only` と Task 1 の試験で通っている）と PR 本文に書く。

- [ ] **Step 2: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch（push して PR を作る選択肢を名前で選ぶ）

push の前に jj1xgo に確かめる。PR の題は「test-build: 試験の skip を端末に出し、symlink を辿らない保証の範囲を書く（#323）」、本文は `Closes #323`、変更、変異の確かめの結果、検証（実行したものと not run）、区分 通常で計画レビュー済み・PR 前の正式なレビューなし・PR 後の二重レビューはこれから作成に関わっていないセッションで行うこと、署名（実効モデルを transcript で確かめてから書く）。

- [ ] **Step 3: CI のログで見えることを確かめる**

CI の「lint とビルド不要のテスト」の、PR の head の SHA に対する run が成功したら、`gh run view <run の ID> --log` の「test-build.sh --launcher-only を実行する」の段で、`c3c 入口（` で始まる検査の行（`tests/test_c3c_launch.py`）が PASS であることと、その下の `skip:` の行を見る。対象は `test_identity_passed_when_store_is_bind_mount` と `test_identity_withheld_when_rw_source_is_bind_alias`（どちらも `unshare` の probe で skip しうる）。判定と PR 本文への書き方:

- その試験の名前の `skip:` の行がある → 「その試験の名前と理由を含む `skip:` の行が出た」と、見えた事実として書き、理由を（ホストの絶対パスを外して）写す（取り違えの限界があるので「skip になった」と言い切らない）。
- その試験の名前の `skip:` の行が無く、その検査の下に件数の行（`unittest の集計では`）も読めない旨の行（`集計の行を読めない`）も無い → 「その試験の `skip:` の行は出なかった（件数の行・読めない旨の行も無し）」と、見えた事実だけを書く。「走った」と言い切らない（Global Constraints の「保証しないこと」）。
- その試験の名前の行が無く、件数の行か読めない旨の行がある → 「判定不能」と書き、その行をそのまま（ホストの絶対パスを外して）写す。

- [ ] **Step 4: handover と完了の報告**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（CI の run の SHA と結果、PR 本文に書いたことを確かめてから報告する）

handover skill（`~/.agents/skills/handover/SKILL.md`）で、PR 後の二重レビューを次の一手の先頭に書く（作成に関わっていない対話セッションが Claude 側を担い、Codex は Sol を起動した直後に Astra も起動する。グローバル `AGENTS.md` の『ホストのレビューの Codex 側に Astra（6.3）も加える』）。台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。

---

## 計画レビューの記録

- Self-Review: Task 1 の変異の前に commit を置いた（未 commit の変更と変異を分けるため）。advisor（1 回）の指摘で、不変条件の 28 行目（MCP の承認記録）を足した（PR #317 当時の 27・29 行目を `git show 9558ae2` で確かめた）、README の CI の段を Task 1 の commit に移した（root `AGENTS.md` の同じ commit の決まり）、拾えなかった skip を集計との件数の差で知らせるようにした（出力が混じる形を計画者が確かめた）、`--validator-only` を確かめに足した、`tests/test_network_timeouts.py`（`stage_common_context` を取り出すだけ）と `tests/test_codex_bwrap.py`（コメントだけ）が影響を受けないことを確かめた。
- 版: `2026-12-17-skip-visibility-and-scope-323/plan-initial.md`
- Claude（claude-opus-5-5、所要 358 秒、2.25 USD）: 修正後に渡せる。生の出力 `2026-12-17-skip-visibility-and-scope-323/claude-initial.md`
  - I1 変異の表の「条件を外す」が 2 通りに読め、片方で Expected が外れる → 採用（変異を具体的に書き、Expected を直した）
  - M1 README の「`skip:` が無ければ skip なし」の言い過ぎ → 採用（unittest の検査が PASS のときに限り、bash の検査を対象外と書いた）
  - M2 awk を POSIX の範囲に → 採用（Global Constraints）
  - M3 試料の `\n` → 採用（raw 文字列と `print(..., file=sys.stderr)`）
  - M4 前の行を名前と取り違える → 採用（Sol I3・Astra I2 と同じ直し。前の行は識別子だけの行に限る）
  - M5 完了の報告の前の verification-before-completion → 採用（Task 3 Step 2・4）。深刻度は Sol I5 に合わせ Important
  - M6 承認記録の段の「同じ」が広い → 採用（書き込みと `--clean` に限った）
  - M7 試験の読み先・足す行の位置・awk の置き場 → 採用
  - M8 写す出力のホストのパス → 採用（Global Constraints・Task 3）
- Codex（gpt-6.2-sol、所要 173 秒、93,611 tokens）: 修正後に渡せる。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-sol-initial.md`
  - C1 計画の文案の `#起動の身元情報` が公開の写しのアンカーの検査で落ちる → 採用（文案をコードブロックに入れた。計画者が `lint.sh` の `tests/md-anchors.py --git` が `docs/superpowers/` を見ることを確かめた）
  - I1 記録節のホストの一時パスと識別子 → 採用（写すときに外すと Global Constraints に書いた）。深刻度は Astra C2 に合わせ Critical
  - I2 `PYTHON_COLORS=1` で色付きになり拾えない → 採用（色の制御の文字を除く。計画者が `python3 -m unittest` で `^[[32mok^[[0m` を再現した）
  - I3 試験の出力を skip と取り違え、件数でも隠れる → 採用（識別子で始まる結果の形だけを拾う。反例を試験にした）
  - I4 CI での判定の条件 → 採用（Task 3 Step 3。2 つの試験、head の SHA、判定不能の扱い）
  - I5 PR 作成と完了の報告の前の verification-before-completion → 採用
  - M1 「段へ入る前の lstat で」、承認記録は書き込みと `--clean` に限る → 採用
  - M2 FAIL の後の順、固定件数 → 採用（順を見る。件数は 19 行以上と新しい試験の行）
- Codex（gpt-6.3-astra、所要 227 秒、93,069 tokens）: 修正後に渡せる。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-astra-initial.md`
  - C1 計画の文案のアンカー → 採用（Sol C1 と同じ）
  - C2 公開の写しのホストの絶対パスと識別子 → 採用（Sol I1 と同じ）
  - I1 docstring と subTest が重なると名前の行が字下げされて拾えない → 採用（行頭の空白を除き、subTest の引数を許す。計画者が `(i=1, s='a b')` の形を再現した。試験を足した）
  - I2 通常の出力を skip と誤認し、件数の一致で隠れる → 採用（Sol I3 と同じ。unittest の出力のときだけ出す）
  - M1 `--validator-only` は `check()` を通らない → 採用（Task 3 Step 1 の説明を直した）
  - M2 固定件数 → 採用（Sol M2 と同じ）
  - M3 FAIL の順と PASS・FAIL の値 → 採用（補助が PASS・FAIL を返す）
  - M4 完了の報告の前の verification-before-completion → 採用（Sol I5 と同じ）
- 確認限定巡 1: Claude（claude-opus-5-5、`--resume`、I1、所要 13 秒）: I1 は直った。実装に渡せる。生の出力 `2026-12-17-skip-visibility-and-scope-323/claude-confirm1.md`
- 確認限定巡 1: Codex（gpt-6.3-astra、C1・C2・I1・I2、所要 33 秒、37,245 tokens）: C1・C2・I1 は直った。I2 は一部残る（集計の行を読めたかを確かめずに、PASS で `skip:` の行が無ければ走ったと断定している）。修正後に渡せる。→ 採用（集計の行を読めないときも `skip:` の行で知らせ、README と Task 3 Step 3 の言い方をそれに合わせ、試験 `test_unreadable_summary_is_reported` と変異を足した）。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-astra-confirm1.md`
- 確認限定巡 1: Codex（gpt-6.2-sol、C1・I1〜I5、所要 67 秒、46,979 tokens）: C1・I1・I2・I5 は直った。I3 が残る（試験自身が識別子を含む結果の行とまったく同じ形の文を出すと、偽の理由を拾い件数も合う。Sol が再現）。I4 が残る（ほかの試験だけに `skip:` があり件数が合うときの判定が無い）。修正後に渡せる。→ I3: 出力の文字から拾う方式 A では除けないので、Sol の初回の直し方にあった「README の説明を確かめられる範囲に絞る」を採り、限界として README・コメント・Review Focus・Task 3 Step 3 に書いた。I4: 採用（件数の行も読めない旨の行も無ければ、対象の名前が無いことは走ったことを示すと書いた）。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-sol-confirm1.md`
- 確認限定巡 2: Codex（gpt-6.2-sol、I3・I4、所要 39 秒、44,367 tokens）: I4 は直った。I3 は、限界は書かれたが、README の文案・コメント案・Architecture に「拾えなかった skip は件数差で知らせる」「試験自身の出力は拾わない」の言い切りが残る。修正後に渡せる（方式 A のまま記述をそろえれば渡せる）。→ 採用（3 か所を、結果の行と同じ形の偽の行は取り違え件数が合えば知らせられない、と限界に合わせた）。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-sol-confirm2.md`
- 確認限定巡 2: Codex（gpt-6.3-astra、I2、所要 31 秒、30,884 tokens）: I2 は一部残る（`Ran` の行が無いと unittest の検査とみなさないので、試験が `os._exit(0)` で抜けると rc 0 で何も出ず、走ったと誤認する。Astra が再現）。修正後に渡せる。→ 採用（unittest の検査かどうかをコマンドの引数〈`-m unittest`〉で決め、`test_unreadable_summary_is_reported` の試料を `os._exit(0)` にした。計画者が rc 0 で `Ran` の行も集計の行も出ないことを再現した）。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-astra-confirm2.md`
- 収束しない理由の診断（plan-review 手順 5。Astra の I2 が 3 巡、Sol の I3 が 2 巡、同型で続いたため）: 作成に関わっていない headless の Claude（claude-opus-5-5、所要 118 秒、1.48 USD）。原因は要件で、計画者が設計に無い否定の保証（`skip:` の行が無ければ skip は無かった）を README の文案に足し、出力の文字から拾う方式では反例が開放集合になること。今の版にも反例が残る見込み（推測: 雑音の後の skip と、偽の `OK` の行を出して `os._exit(0)` する試験）。推奨は、否定の保証を外して「見えるようにする（分かる範囲で知らせる）」までに縮め、確認限定巡 3 を Astra の I2 と Sol の I3 に限って頼むこと。→ jj1xgo に AskUserQuestion で聞き、jj1xgo が「保証を外して縮める（推奨）」を選んだ（2026-12-17）。Global Constraints に「保証しないこと」を置き、Context・Architecture・Review Focus・awk の説明・コメント案・README の文案・Task 3 Step 3 を合わせた（足した仕組みと試験は手がかりとして残す）。生の出力 `2026-12-17-skip-visibility-and-scope-323/claude-diagnosis.md`
- 確認限定巡 3: Codex（gpt-6.3-astra、I2、所要 20 秒、37,191 tokens）: README の文案・コメント案・Task 3 Step 3 は決定と合う。Task 3 Step 1 の「無ければ『skip なし』と書く」が残る。修正後に渡せる。→ 採用（「`skip:` の行は出なかった」と書く形にした）。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-astra-confirm3.md`
- 確認限定巡 3: Codex（gpt-6.2-sol、I3、所要 69 秒、65,352 tokens）: Architecture・コメント案・README の文案・Task 3 の出なかった場合は直った。Context の「skip になれば名前と理由が出て」が「拾えれば」より広い、Task 3 Step 3 の名前の行が出た場合に「skip になった」と言い切る、の 2 か所が残る。修正後に渡せる。→ 採用（Context を「拾えた場合に」に、Step 3 を「名前と理由を含む `skip:` の行が出た」と見えた事実を書く形にした）。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-sol-confirm3.md`
- 確認限定巡 4: Codex（gpt-6.3-astra、I2、所要 19 秒、26,896 tokens）: I2 は直った。実装に渡せる。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-astra-confirm4.md`
- 確認限定巡 4: Codex（gpt-6.2-sol、I3 の残り 2 か所、所要 24 秒、32,390 tokens）: 2 か所とも直った。実装に渡せる。生の出力 `2026-12-17-skip-visibility-and-scope-323/codex-sol-confirm4.md`
- まとめ: 3 本とも、Critical・Important はすべて直り、実装に渡せる（巡は初回を含めて 5 巡で、上限の内）。未採用の指摘は無い。

区分: 通常（`test-build.sh` の出し方と試験、文書だけ。止める条件・権限・秘密・`~/.claude` には触れない。文書は保証の範囲を既にある限界に合わせて正確にするだけで、規則を変えない。計画レビューと PR 後の二重レビューを行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、設計判断は設計と計画で済み、ホスト専用でもない。計画が試験の中身と Expected まで決めているので 6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。push は Task 3 で jj1xgo に確かめる）
実装: Sonnet（jj1xgo 指定、2026-12-17。handover で新しいセッションに渡し、その最初に /model で Sonnet に切り替える）
