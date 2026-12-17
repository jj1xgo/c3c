# #288 の PR 後レビューの直し（試験の置き場の実体のパスに扱えない文字があれば止める）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ランチャーの試験の仮の置き場の実体のパスが、試験で扱えない文字（`:`・`$`・引用符・改行など）を含むとき、実物の podman の呼び出しや偽の緑になる前に、理由の分かる FAIL で止める（PR #336 の PR 後レビューの Sol C1・Astra I1〜I3・Sol M1）。あわせて、試験の Minor 4 件と注記（Sol M2・Astra M1・M2、PR 本文の Minor 3 件、Claude M1）を直す。

**Architecture:** `test-build.sh` に判定の関数 `launcher_tmp_safe_chars` を 1 つ足し、入口の守り `launcher_tmp_root_guard` と共通の入口 `launcher_sandbox_init` の正規化の後で呼ぶ。外れたら、前者は専用の文で FAIL を 1 件数えて rc 1、後者は今の失敗の枝（空のディレクトリを消す → FAIL → `finish_by_result`）に入る。試験は `tests/test_test_build_tmp_root.py` で、今と同じく `test-build.sh` から関数の定義を取り出して bash で走らせる。

**Tech Stack:** bash（`test-build.sh`）、Python unittest（`tests/`）、README（日本語）。

**Spec:** `docs/superpowers/specs/2026-12-17-tmpdir-false-red-288-postreview-design.md`（commit e251517。jj1xgo が 2026-12-17 に承認）。前の設計 `docs/superpowers/specs/2026-12-17-tmpdir-false-red-288-design.md` と前の計画 `docs/superpowers/plans/2026-12-17-tmpdir-false-red-288.md` の保証と範囲の外は変えない。

**この計画の置き場:** `docs/superpowers/plans/2026-12-17-tmpdir-false-red-288-postreview.md`（計画レビューの全文は同じ名前のディレクトリ）。計画者が承認直後にブランチへ commit する。

## Context

PR #336（#288）の PR 後の二重レビュー（2026-12-17、head f00c9a3）の判定は、Claude Yes、Sol No（C1）、Astra With fixes（I1〜I3）だった。Sol C1 と Astra I1 は同じ穴を指している。

PR #336 は、試験の置き場 `root` を実体のパスにした。そのため、`TMPDIR` の途中の symlink の先の名前が、そのまま試験の中へ流れ込むようになった。試験は `root` を次の 3 か所で使い、どれも、パスに `:`・`$`・引用符・改行が無いことを前提にしている。

- `PATH="$bin:$PATH"`
- 引用なしのヒアドキュメント（`test-build.sh` の `launcher_sandbox_init` の `<<DUMMY`・`<<CURL` など 4 か所）
- `bash -c "… '$root/…' …"` の単一引用の中への埋め込み（27 か所）

PR 後レビューの Claude 側（claude-opus-5-5。この計画の計画者と同じセッション）は、実体に `:` を含むディレクトリへの symlink を `TMPDIR` にした形で、f00c9a3 の入口の守りが rc 0 で通り、`$bin` が `PATH` の 2 つの要素に分かれることを確かめた。jj1xgo が 2026-12-17 に「直してからマージ」と、直し方の案 A1（安全な文字だけを通す）を選び、設計を承認した。

計画者は、e251517 の写しに下の Task 1 の直しを入れて試作し、次を確かめた。

- 判定の関数が、ロケール C・C.UTF-8・ja_JP.UTF-8（この機械に入っているもの）のどれでも、下の Step 1 の 3 件を通し、15 件を外す。
- 試験 18 件が OK。直す前の `test-build.sh`（f00c9a3）に向けると、18 件すべてが FAIL。
- 下の Task 2 の 7 つの変異が、どれも赤になる（変異 2・4 は、`launcher_sandbox_init` の理由を 2 つに分けた形でも確かめた）。
- `--launcher-only` の実走は、`TMPDIR=/tmp`・途中に symlink・`//tmp` の 3 つで rc 0・PASS=806 FAIL=0、実体に `:` を含むディレクトリへの symlink で rc 1・PASS=0 FAIL=1（入口の守りの文字の枝の文が出た）。
- shellcheck 0.11.0 と ruff 0.16.4（F）は、2 つのファイルで指摘なし（写しは git の外なので `./lint.sh` は対象を見つけられず rc 1。実装では `./lint.sh` で確かめる）。

## Global Constraints

- 変えるのは `test-build.sh`・`tests/test_test_build_tmp_root.py`・README だけ。c3c 本体（`c3c`・`project-images.py` など）は変えない。
- 試験が扱える文字は、ASCII の英数字と `/ . _ - + @ % , ~ =` だけ（設計の「直すこと」1）。空も外れる。判定はロケールに左右されない形にし、`A-Z` などの範囲を使わず文字を並べて書く。
- 外れたときは FAIL を数え、rc を 0 以外にする。skip 扱いにしない（偽の合格を作らない）。
- 新しい bash の関数は、列 0 の `<name>() {` で始め列 0 の `}` で閉じる（試験の取り出しの正規表現がこの形を前提にする）。
- ファイルを編集したら、そのターン内で `./lint.sh` を実行し、rc 0・警告ゼロを確かめる。Compose 検証か ruff を環境の制約で飛ばしたら、その項目を `not run` と理由つきで報告し、lint の完了とは扱わない（root `AGENTS.md`）。
- 日本語で書く（コメント・README・試験の説明・commit メッセージ）。commit は計画にある commit だけを行う（計画の承認を、計画にある commit の同意とする。push は別に jj1xgo に確かめる）。commit メッセージの末尾に、transcript で確かめた実効モデルで `Co-Authored-By: Claude <実効モデル名> <noreply@anthropic.com>` を付ける。
- 作業はブランチ `worktree-tmpdir-false-red-288`（worktree `.claude/worktrees/tmpdir-false-red-288`）。push の先は既存の PR #336 のブランチで、新しい PR は作らない。
- 公開の計画・PR 本文・コメントにホストの絶対パス（ホームディレクトリやハーネスの一時ディレクトリ）を書かない。
- コードを変える計画なので、Task 1 の前に `superpowers:test-driven-development` を読み込む。

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（Task 1 の前に 1 回）

## Review Focus

1. 実体に `:` を含むディレクトリへの symlink を `TMPDIR` にした形（Sol C1・Astra I1 の反例そのもの）: 入口の守りで止まり、試験が 1 つも走らない。→ Task 1 の `test_unsafe_chars_stop_before_any_test`、Task 2 の実走。
2. `launcher_sandbox_init` を直接使う経路（`--config-ro-only` の `run_config_ro_launcher_tests` など、入口の守りを通らない経路）でも、同じ文字で止まる。→ Task 1 の `SandboxInitFailureTests.test_unsafe_chars`。
3. ASCII でない文字（`é`）を、UTF-8 のロケールで英字として通さない。→ Task 1 の `test_safe_chars_reject` の `C.UTF-8`。
4. 止まったときに、作った空のディレクトリを残さない（守りと `launcher_sandbox_init` の両方、正規化の失敗と文字の判定の両方）。→ Task 1 の `test_unnormalizable_tmp_stops`・`test_unsafe_chars_stop_before_any_test`・`SandboxInitFailureTests`。
5. 正常な置き場で、守りの後の試験がすべて呼ばれる（途中で `return` しても気づける）。→ Task 1 の `test_normal_tmp_runs_tests`。

---

### Task 1: 文字の判定と、入口の守り・`launcher_sandbox_init` への配線

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review（PR #336 の PR 後レビューの Sol C1・M1・M2、Astra I1〜I3・M1・M2、Claude M1 を反映する Task）

**Files:**
- Modify: `test-build.sh`（`launcher_physical_dir` の後ろ、`launcher_tmp_root_guard`、`launcher_sandbox_init`）
- Modify: `tests/test_test_build_tmp_root.py`
- Modify: `README.md`（「変更後の確認」の `SHARED_MOUNT` の段落、`（#288）。` の後ろ）

**Interfaces:**
- Produces: `launcher_tmp_safe_chars <path>` — 引数が空でなく、ASCII の英数字と `/ . _ - + @ % , ~ =` だけでできていれば rc 0、それ以外は rc 1。何も出さない。

- [ ] **Step 1: 失敗する試験を書く**

`tests/test_test_build_tmp_root.py` を次のとおり直す。

- 冒頭の docstring の 1 行目の `（#288）` を `（#288 と、その PR 後レビュー）` にする。
- `one_slash` の後ろに、`run_launcher_tests` の本体から呼び出しの並びを読む関数を足す。

```python
def launcher_calls():
    """run_launcher_tests の本体が、守りの後に呼ぶ試験の並び（run_* の名前と check）。"""
    source = TEST_BUILD.read_text(encoding='utf-8')
    body = re.search(r'^run_launcher_tests\(\) \{\n(.*?)^\}\n', source, re.M | re.S).group(1)
    calls = []
    for line in body.splitlines():
        line = line.strip()
        if re.fullmatch(r'run_\w+', line):
            calls.append(line)
        elif line.startswith('check '):
            calls.append('check')
    return calls
```

- `TmpRootFunctionsTests.setUp` の取り出しに `'launcher_tmp_safe_chars'` を足し、2 つの試験を足す。

```python
    def test_safe_chars_accept(self):
        for path in ('/tmp/tmp.AbC-1_2', '/a/b+c@d%e,f~g=h', '/'):
            with self.subTest(path=path):
                self.assertEqual(self.run_function('launcher_tmp_safe_chars', path).returncode, 0)

    def test_safe_chars_reject(self):
        for locale in ('C', 'C.UTF-8'):
            for path in ('', '/tmp/a b', '/tmp/a:b', '/tmp/$x', "/tmp/a'b", '/tmp/a"b', '/tmp/a\\b',
                         '/tmp/a`b', '/tmp/a\nb', '/tmp/a\tb', '/tmp/\u00e9', '/tmp/a*b', '/tmp/a[b'):
                with self.subTest(locale=locale, path=path):
                    result = self.run_function(
                        'launcher_tmp_safe_chars', path, extra_env={'LC_ALL': locale})
                    self.assertEqual(result.returncode, 1)
```

- `STUBS` を、`log`・`check` に加えて、`launcher_calls()` にあるすべての `run_*` を「自分の名前を `$CALLS` に 1 行書く」関数にする形に替える（今の `run_config_ro_launcher_tests` が `first` を書く形と、その上の 2 行のコメントは消す）。コメントは `# log は記録へ書き、run_launcher_tests が呼ぶ試験（run_* と check）は、呼ばれた名前を記録する形に差し替える。` の 1 行。

```python
STUBS = r'''
log() { printf '%s\n' "$*" >>"$LOG_OUT"; }
check() { printf 'check\n' >>"$CALLS"; }
''' + ''.join(f"{name}() {{ printf '%s\\n' {name} >>\"$CALLS\"; }}\n"
             for name in sorted(set(launcher_calls()) - {'check'}))
```

- `TmpRootGuardWiringTests.setUp` の取り出しに `'launcher_tmp_safe_chars'` を足す。
- `TmpRootGuardWiringTests` の試験を次のとおりにする（`test_fixed_mount_stops_before_any_test` は今のまま）。

```python
    def test_unsafe_chars_stop_before_any_test(self):
        target = self.tmp / 'c3c:x'
        target.mkdir()
        link = self.tmp / 'link'
        link.symlink_to(target)
        result = self.run_tests_entry(tmpdir=link)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read(self.calls), '')
        log = self.read(self.log_out)
        for text in ('[FAIL]', '試験が扱えない文字', 'c3c:x', 'TMPDIR=/tmp', '結果: PASS=0  FAIL=1'):
            self.assertIn(text, log)
        self.assertEqual(list(target.iterdir()), [])

    # test_unmakeable_tmp_stops: 最後の assertIn('FAIL=1', log) を次に替える（Sol M2・Astra M2）
        self.assertIn('結果: PASS=0  FAIL=1\n', log)

    def test_unnormalizable_tmp_stops(self):
        result = self.run_tests_entry(override='launcher_physical_dir() { return 1; }')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read(self.calls), '')
        log = self.read(self.log_out)
        self.assertIn('仮の置き場を作れません', log)
        self.assertIn('結果: PASS=0  FAIL=1\n', log)
        self.assertEqual(list(self.tmp.iterdir()), [])

    # test_normal_tmp_runs_tests: splitlines()[0] == 'first' の行を次に替える（Astra M1）
        self.assertEqual(self.read(self.calls).splitlines(), launcher_calls())
```

- 新しいクラス `SandboxInitFailureTests` を足す（docstring は `launcher_sandbox_init が置き場を使えないとき、作ったものを残さず FAIL を数えて全体を終える。`）。
  - `setUp` は `launcher_sandbox_init`・`launcher_physical_dir`・`launcher_tmp_safe_chars`・`finish_by_result` を取り出し、作業用の一時ディレクトリの下に `log`（ファイル）と `t`（ディレクトリ）を用意する。
  - `run_init(tmpdir, override='')` は、取り出した定義、`log() { printf '%s\n' "$*" >>"$LOG_OUT"; }`、`override`、`PASS=0; FAIL=0; launcher_sandbox_init; printf 'after\n' >>"$LOG_OUT"` をつないで `bash -c` で走らせる（環境は `os.environ` に `TMPDIR` と `LOG_OUT` を足す）。
  - `assert_stopped(result)` は、rc 1、記録に `[FAIL] launcher_sandbox_init` と `結果: PASS=0  FAIL=1\n` があり、`after` が無いことを確かめる。
  - `test_unmakeable_tmp`: `TMPDIR` を `t/missing` にする → `assert_stopped`、かつ記録に `仮の置き場を作れません` がある。
  - `test_unnormalizable_tmp`: `TMPDIR` を `t`、`override='launcher_physical_dir() { return 1; }'` → `assert_stopped`、かつ記録に `仮の置き場を作れません` があり、`t` が空。
  - `test_unsafe_chars`: `t/c3c:x` を作り、`t/link` をそこへの symlink にして `TMPDIR` にする → `assert_stopped`、かつ記録に `試験が扱えない文字` と `TMPDIR=/tmp` があり、`t/c3c:x` が空。

- [ ] **Step 2: 試験が失敗することを確かめる**

Run: `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_test_build_tmp_root -v`
Expected: `Ran 18 tests`、18 件すべてが `test-build.sh に launcher_tmp_safe_chars() の定義が無い` で FAIL（3 つのクラスの `setUp` がどれもこの関数を取り出すため）。

- [ ] **Step 3: `test-build.sh` を直す**

- `launcher_physical_dir` の閉じの `}` の後ろ、`launcher_tmp_in_fixed_mount` の注記の前に、`launcher_tmp_safe_chars` を足す。本体は次の 1 行（ロケールに左右されないよう、範囲を使わず文字を並べる）。注記には、何を通し何を外すか、なぜ断るか（試験は置き場のパスを `PATH`・引用なしのヒアドキュメント・単一引用の中の式に入れる）、範囲を使わない理由、`#288 の PR 後レビュー` を書く。

```bash
  [[ -n "$1" && "$1" != *[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/._+@%,~=-]* ]]
```

- `launcher_tmp_root_guard`: 「作れない」の枝の後ろ、固定のマウント先の判定の前に、`launcher_tmp_safe_chars "$dir"` が外れたときの枝を足す。ログの文は次のとおり（パスは改行でログの行が崩れないよう `printf '%q'` で出す）。その後 `FAIL=$((FAIL + 1))`、`return 1`。関数の上の注記の「仮の置き場を作れないか、」の後ろに「実体のパスに試験が扱えない文字があるか、」を足す。

```
  [FAIL] ランチャーの試験の仮の置き場の実体（$(printf '%q' "$dir")）に、試験が扱えない文字があります（使えるのは ASCII の英数字と / . _ - + @ % , ~ =）。TMPDIR=/tmp で実行してください。ランチャーの段の試験は走らせません。
```

- `launcher_sandbox_init`: 失敗の理由を 2 つに分け、どちらも今の失敗の枝（`raw` があれば `rmdir`、FAIL を数え、`finish_by_result`）に入れる。`--config-ro-only` のように入口の守りを通らない経路では、ここの文が唯一の理由になるため、文字の枝にも `TMPDIR=/tmp` の案内を出す。形は次のとおり（今の `# 空や cwd の root で…` のコメントと `rmdir` の枝は、`if [[ -n "$reason" ]]` の中へ移す）。

```bash
  local raw="" reason=""
  if ! raw=$(mktemp -d) || ! root=$(launcher_physical_dir "$raw"); then
    reason="仮の置き場を作れません（TMPDIR=${TMPDIR:-未設定}）"
  elif ! launcher_tmp_safe_chars "$root"; then
    reason="仮の置き場の実体（$(printf '%q' "$root")）に、試験が扱えない文字があります（使えるのは ASCII の英数字と / . _ - + @ % , ~ =）。TMPDIR=/tmp で実行してください"
  fi
  if [[ -n "$reason" ]]; then
    …（rmdir の枝）
    log "  [FAIL] launcher_sandbox_init: $reason"
    FAIL=$((FAIL + 1))
    finish_by_result
  fi
```

  - 関数の上の注記の最後に、「実体のパスに試験が扱えない文字があれば止める。止まるときは finish_by_result でスクリプト全体を終える（後ろの段と後片付けは走らない。#288 の PR 後レビュー）。」を足す（Claude M1）。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_test_build_tmp_root -v`
Expected: `Ran 18 tests`、`OK`。

- [ ] **Step 5: README を直す**

`README.md` の「変更後の確認」の `SHARED_MOUNT` の段落で、`ランチャーの段の試験をすべて走らせずに FAIL を 1 件数えて止まる（#288）。` の直後に、次の 1 文を足す。

```
仮の置き場の実体のパスに、試験が扱えない文字（ASCII の英数字と `/ . _ - + @ % , ~ =` 以外。空白・`:`・`$`・引用符・改行など）があるときも、同じく止まる（試験はこのパスを `PATH` や生成するスクリプトに入れるため）。
```

- [ ] **Step 6: lint**

Run: `./lint.sh`
Expected: rc 0、警告 0。

- [ ] **Step 7: commit**

```bash
git add -- test-build.sh tests/test_test_build_tmp_root.py README.md
git commit -m "test-build: 試験の置き場の実体のパスに扱えない文字があれば止める（#288 の PR 後レビュー）" -- test-build.sh tests/test_test_build_tmp_root.py README.md
```

（メッセージの末尾に `Co-Authored-By` の行を足す。Global Constraints。）

### Task 2: 確かめ、push、PR 本文、handover

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（実走・変異・CI の結果を確かめてから PR 本文と報告に書く）

**Files:**
- なし（確かめと、GitHub の PR 本文、vault の handover・台帳）

- [ ] **Step 1: 実走と変異の確かめ**

- `./test-build.sh --launcher-only` を、次の 4 つの `TMPDIR` で 1 つずつ走らせ、rc と `結果:` の行を書き留める（置き場は作業ツリーの外の scratchpad に作る）。
  1. `TMPDIR=/tmp` → Expected: rc 0、`PASS=806  FAIL=0`
  2. 途中に symlink のある `TMPDIR`（scratchpad に実ディレクトリとそれへの symlink を作り、symlink を渡す）→ Expected: rc 0、`PASS=806  FAIL=0`
  3. `TMPDIR=//tmp` → Expected: rc 0、`PASS=806  FAIL=0`
  4. 実体に `:` を含むディレクトリ（`<scratchpad>/c3c:tmp`）への symlink を `TMPDIR` にする → Expected: rc 1、`PASS=0  FAIL=1`、`[FAIL]` の行に `試験が扱えない文字` がある
- 変異の確かめ。7 つを 1 つずつ行う。
  - 各変異の前に `git status --porcelain -- test-build.sh` が何も出さないことを確かめる。
  - 変異を入れ、`env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_test_build_tmp_root` が FAILED になることを書き留める。
  - `git checkout -- test-build.sh` で自分の変異だけを戻し、もう一度 `git status --porcelain` が何も出さないことを確かめる。Expected と違っても、戻してから止まる。
  1. 守りの `if ! launcher_tmp_safe_chars "$dir"; then` を `if false; then` にする
  2. `launcher_sandbox_init` の `elif ! launcher_tmp_safe_chars "$root"; then` を `elif false; then` にする
  3. `run_launcher_tests` の `run_config_ro_launcher_tests` の次の行に `return` を入れる
  4. `launcher_sandbox_init` の失敗の枝の `if [[ -n "$raw" ]]; then` を `if false; then` にする
  5. 守りの `rmdir -- "$raw" || true` を `:` にする
  6. 守りの「作れない」の枝の `FAIL=$((FAIL + 1))` を `FAIL=$((FAIL + 10))` にする
  7. `launcher_tmp_safe_chars` の本体の先頭に `return 0;` を足す
  - 最後に試験がすべて OK で、`git status --porcelain` が何も出さないことを確かめる。

- [ ] **Step 2: push と PR 本文**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review → superpowers:verification-before-completion（PR 本文で Sol・Astra の指摘の扱いを書くため）

- push の前に jj1xgo に確かめる。push の先は既存の PR #336 のブランチ。
- push の後、`gh pr edit 336 --body-file <ファイル>` で PR 本文を直す。直すのは次の 4 か所。
  - 「概要」に、扱えない文字で止める直しを足す。
  - 「検証」の HEAD・試験の件数（18 件）・実走 4 つ・変異 7 つを、新しい結果にする。
  - 「レビュー」に、PR 後の二重レビューの初回の判定（Claude Yes、Sol No〈C1〉、Astra With fixes〈I1〜I3〉）と、この直しの計画（計画レビュー済み）を書く。
  - 「未対応の Minor」から直した 3 件を消し、直さないもの（Astra M3: 前の計画の Step 番号のずれ。前の計画は記録として残す）を書く。
- 署名は、実効モデルを transcript で確かめてから書く。
- CI の run が head の SHA で成功し、`mergeStateStatus` が CLEAN であることを確かめる。

- [ ] **Step 3: handover と完了の報告**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（CI の run の SHA と結果、PR 本文に書いたことを確かめてから報告する）

- handover skill（`~/.agents/skills/handover/SKILL.md`）で、次の一手の先頭に PR 後の確認限定巡を書く。
  - Sol（C1・M1・M2）と Astra（I1・I2・I3・M1・M2）のそれぞれに、新しい起動で頼む（順は Sol → Astra）。
  - 前回の出力は、PR コメント（Sol は issuecomment-7800128061、Astra は 7800128552）を `gh api` でファイルにして `-r` で渡す。
  - 起動の前に認定を照合し直す。
  - Claude 側の判定とマージは、作成に関わっていない対話セッションが担う。計画者（PR 後レビューの Claude 側を兼ねたセッション）と実装者のセッションは担わない。
  - Claude 側は初回で Critical・Important を出していないので確認限定巡が無い。f00c9a3 から新しい head までの差分を、前回見なかった範囲として全文読むよう書く（グローバル `AGENTS.md` の PR 後の Claude の項）。
- 台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。
- 完了の報告の前に、`~/.agents/skills/review-data/SKILL.md` の手順で、この作業の計画レビューの初回の行で当否が未確認のものを 1 回見直す。

## 計画レビューの記録

（計画レビューの後に書く）

区分: 通常（変わるのは `test-build.sh` の試験の段・試験のファイル・README だけ。c3c 本体・止める条件・権限・秘密・`~/.claude` には触れない。変更は試験の前提を締める向きだけ。#288 と同じ区分。計画レビューと PR 後の二重レビュー〈確認限定巡〉を行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、ホスト専用でもない。設計判断は設計と計画の段で済み〈方式は jj1xgo が選び、関数・文・試験・変異は計画が確定し、計画者が試作で確かめた〉。6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。push は Task 2 で jj1xgo に確かめる）

[exited with code 0]
