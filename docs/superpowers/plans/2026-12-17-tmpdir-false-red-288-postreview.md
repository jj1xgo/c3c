# #288 の PR 後レビューの直し（試験の置き場の実体のパスに扱えない文字があれば止める）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ランチャーの試験の仮の置き場の実体のパスが、試験で扱えない文字（`:`・`$`・引用符・改行など）を含むとき、実物の podman の呼び出しや偽の緑になる前に、理由の分かる FAIL で止める（PR #336 の PR 後レビューの Sol C1・Astra I1〜I3・Sol M1）。あわせて、試験の Minor 4 件と注記（Sol M2・Astra M1・M2、PR 本文の Minor 3 件、Claude M1）を直す。

**Architecture:** `test-build.sh` に、判定の関数 `launcher_tmp_safe_chars` と、表示の関数 `launcher_tmp_display`（扱えない文字を `?` に置き換える）を足す。判定は、入口の守り `launcher_tmp_root_guard` と共通の入口 `launcher_sandbox_init` の正規化の後で呼ぶ。外れたら、前者は専用の文で FAIL を 1 件数えて rc 1、後者は今の失敗の枝（空のディレクトリを消す → FAIL → `finish_by_result`）に入る。試験は `tests/test_test_build_tmp_root.py` で、今と同じく `test-build.sh` から関数の定義を取り出して bash で走らせる。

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

計画者は、e251517 の写しで試作し、次を確かめた（計画レビューの初回の前の形。初回の指摘で足した `local LC_ALL=C`・表示の関数・試験は、下の記録節の「反映の確かめ」）。

- 判定の関数が、ロケール C・C.UTF-8・ja_JP.UTF-8（この機械に入っているもの）のどれでも、通すべき 3 件（`/tmp/tmp.AbC-1_2`・`/a/b+c@d%e,f~g=h`・`/`）を通し、外すべき 15 件（Step 1 の `test_safe_chars_reject` の 14 件のうち `\udcff` を除く 13 件と、`/tmp/Ａ`〈全角〉・`/tmp/ß`）を外す。
- 直す前の `test-build.sh`（f00c9a3）に向けると、試験はすべて FAIL。
- `--launcher-only` の実走は、`TMPDIR=/tmp`・途中に symlink・`//tmp` の 3 つで rc 0・PASS=806 FAIL=0、実体に `:` を含むディレクトリへの symlink で rc 1・PASS=0 FAIL=1（入口の守りの文字の枝の文が出た）。
- shellcheck 0.11.0 と ruff 0.16.4（F）は、2 つのファイルで指摘なし（写しは git の外なので `./lint.sh` は対象を見つけられず rc 1。実装では `./lint.sh` で確かめる）。

## Global Constraints

- 変えるのは `test-build.sh`・`tests/test_test_build_tmp_root.py`・README だけ。c3c 本体（`c3c`・`project-images.py` など）は変えない。
- 試験が扱える文字は、ASCII の英数字と `/ . _ - + @ % , ~ =` だけ（設計の「直すこと」1）。空も外れる。判定はロケールとシェルの設定（`nocasematch` など）に左右されない形にする: 関数の中で `local LC_ALL=C` にし、`A-Z` などの範囲を使わず文字を並べて書く。
- 外れたときは FAIL を数え、rc を 0 以外にする。skip 扱いにしない（偽の合格を作らない）。
- ログに出すパスは `launcher_tmp_display` を通す（扱えない文字を `?` にし、`\` や改行をログに出さない。`log()` は `echo` なので、`xpg_echo` のときに `\n` が改行に戻るため）。`log()` 自体は変えない。
- 新しい bash の関数は、列 0 の `<name>() {` で始め列 0 の `}` で閉じる（試験の取り出しの正規表現がこの形を前提にする）。
- ファイルを編集したら、そのターン内で `./lint.sh` を実行し、rc 0・警告ゼロを確かめる。Compose 検証か ruff を環境の制約で飛ばしたら、その項目を `not run` と理由つきで報告し、lint の完了とは扱わない（root `AGENTS.md`）。
- 日本語で書く（コメント・README・試験の説明・commit メッセージ）。commit は計画にある commit だけを行う（計画の承認を、計画にある commit の同意とする。push は別に jj1xgo に確かめる）。commit メッセージの末尾に、transcript で確かめた実効モデルで `Co-Authored-By: Claude <実効モデル名> <noreply@anthropic.com>` を付ける。
- 作業はブランチ `worktree-tmpdir-false-red-288`（worktree `.claude/worktrees/tmpdir-false-red-288`）。push の先は既存の PR #336 のブランチで、新しい PR は作らない。
- 試験と実走の一時の置き場は `/tmp` の下に作る（実体が固定のマウント先の配下や、扱えない文字を含む場所だと、正常系の Expected を満たせないため）。
- 公開の計画・PR 本文・コメントにホストの絶対パス（ホームディレクトリやハーネスの一時ディレクトリ）を書かない。
- コードを変える計画なので、Task 1 の前に `superpowers:test-driven-development` を読み込む。

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（Task 1 の前に 1 回）

## Review Focus

1. 実体に `:` を含むディレクトリへの symlink を `TMPDIR` にした形（Sol C1・Astra I1 の反例そのもの）: 入口の守りで止まり、試験が 1 つも走らない。→ Task 1 の `test_unsafe_chars_stop_before_any_test`、Task 2 の実走。
2. `launcher_sandbox_init` を直接使う経路（`--config-ro-only` の `run_config_ro_launcher_tests` など、入口の守りを通らない経路）でも、同じ文字で止まる。→ Task 1 の `SandboxInitFailureTests.test_unsafe_chars`。
3. ASCII でない文字を、UTF-8 のロケールや `nocasematch` の下で英字として通さない（`é`・ケルビン記号 U+212A・`İ` U+0130・UTF-8 として不正なバイト）。→ Task 1 の `test_safe_chars_reject`・`test_safe_chars_ignore_nocasematch`。
4. 止まったときに、作った空のディレクトリを残さず、理由の行が 1 行に収まる（`xpg_echo` でも）。→ Task 1 の `test_unnormalizable_tmp_stops`・`test_unsafe_chars_stop_before_any_test`・`test_unsafe_message_is_one_line_with_real_log`・`SandboxInitFailureTests`。
5. 正常な置き場で、守りの後の試験がすべて呼ばれる（途中の `return` も、`run_*` の呼び出し行の削除も気づける）。→ Task 1 の `test_normal_tmp_runs_tests`。

---

### Task 1: 文字の判定と表示、入口の守り・`launcher_sandbox_init` への配線

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review（PR #336 の PR 後レビューの Sol C1・M1・M2、Astra I1〜I3・M1・M2、Claude M1 を反映する Task）

**Files:**
- Modify: `test-build.sh`（`launcher_physical_dir` の後ろ、`launcher_tmp_root_guard`、`launcher_sandbox_init`）
- Modify: `tests/test_test_build_tmp_root.py`
- Modify: `README.md`（「変更後の確認」の `SHARED_MOUNT` の段落、`（#288）。` の後ろ）

**Interfaces:**
- Produces: `launcher_tmp_safe_chars <path>` — 引数が空でなく、ASCII の英数字と `/ . _ - + @ % , ~ =` だけでできていれば rc 0、それ以外は rc 1。何も出さない。
- Produces: `launcher_tmp_display <path>` — 引数の、上の文字以外のバイトをそれぞれ `?` に置き換えて 1 行で出す。rc 0。

- [ ] **Step 0: 作業の場所を確かめる**

Run: `git -C .claude/worktrees/tmpdir-false-red-288 status --short --branch` と `git -C .claude/worktrees/tmpdir-false-red-288 log --oneline -1`
Expected: ブランチ `worktree-tmpdir-false-red-288`、追跡ファイルの差分なし、HEAD はこの計画を commit したもの（設計の e251517 の次）。違えば編集せずに止まって報告する（ほかのセッションの変更を取り込まないため）。

- [ ] **Step 1: 失敗する試験を書く**

`tests/test_test_build_tmp_root.py` を次のとおり直す。

- 冒頭の docstring の 1 行目の `（#288）` を `（#288 と、その PR 後レビュー）` にする。
- `one_slash` の後ろに、`run_launcher_tests` の本体から呼び出しの並びを読む関数と、`run_*` の並びの独立の期待を足す。`LAUNCHER_RUNS` は、今の `run_launcher_tests` の `run_*` の 15 行の並びそのもの（`run_config_ro_launcher_tests` から `run_allowed_ports_tests` まで）を書き写す。コメントに「`run_launcher_tests` に `run_*` を足したら、ここにも足す」と書く。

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


LAUNCHER_RUNS = ('run_config_ro_launcher_tests', 'run_claude_json_launcher_tests', …, 'run_allowed_ports_tests')
```

- `TmpRootFunctionsTests.setUp` の取り出しに `'launcher_tmp_safe_chars'` と `'launcher_tmp_display'` を足し、4 つの試験を足す。`run_function` は `extra_env` で `BASHOPTS` も渡せる（今の形のまま）。

```python
    def test_safe_chars_accept(self):
        for path in ('/tmp/tmp.AbC-1_2', '/a/b+c@d%e,f~g=h', '/'):
            with self.subTest(path=path):
                self.assertEqual(self.run_function('launcher_tmp_safe_chars', path).returncode, 0)

    def test_safe_chars_reject(self):
        for locale in ('C', 'C.UTF-8'):
            for path in ('', '/tmp/a b', '/tmp/a:b', '/tmp/$x', "/tmp/a'b", '/tmp/a"b', '/tmp/a\\b',
                         '/tmp/a`b', '/tmp/a\nb', '/tmp/a\tb', '/tmp/\u00e9', '/tmp/\udcff',
                         '/tmp/a*b', '/tmp/a[b'):
                with self.subTest(locale=locale, path=path):
                    result = self.run_function(
                        'launcher_tmp_safe_chars', path, extra_env={'LC_ALL': locale})
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr, '')  # ロケールが無くて C に落ちたときの警告も拾う

    def test_safe_chars_ignore_nocasematch(self):
        env = {'LC_ALL': 'C.UTF-8', 'BASHOPTS': 'nocasematch'}
        for path, rc in (('/tmp/\u212a', 1), ('/tmp/\u0130', 1), ('/tmp/k', 0), ('/tmp/K', 0)):
            with self.subTest(path=path):
                self.assertEqual(
                    self.run_function('launcher_tmp_safe_chars', path, extra_env=env).returncode, rc)

    def test_display_replaces_unsafe_chars(self):
        env = {'LC_ALL': 'C.UTF-8', 'BASHOPTS': 'nocasematch'}
        for path, shown in (('/a/b+c@d%e,f~g=h', '/a/b+c@d%e,f~g=h'),
                            ('/tmp/a\nb:c\\d', '/tmp/a?b?c?d'),
                            ('/tmp/\u00e9', '/tmp/??'),
                            ('/tmp/\u212a', '/tmp/???')):
            with self.subTest(path=path):
                result = self.run_function('launcher_tmp_display', path, extra_env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, shown + '\n')
```

- `STUBS` を、`log`・`check` に加えて、`launcher_calls()` にあるすべての `run_*` を「自分の名前を `$CALLS` に 1 行書く」関数にする形に替える（今の `run_config_ro_launcher_tests` が `first` を書く形と、その上の 2 行のコメントは消す）。コメントは `# log は記録へ書き、run_launcher_tests が呼ぶ試験（run_* と check）は、呼ばれた名前を記録する形に差し替える。` の 1 行。

```python
STUBS = r'''
log() { printf '%s\n' "$*" >>"$LOG_OUT"; }
check() { printf 'check\n' >>"$CALLS"; }
''' + ''.join(f"{name}() {{ printf '%s\\n' {name} >>\"$CALLS\"; }}\n"
             for name in sorted(set(launcher_calls()) - {'check'}))
```

- `TmpRootGuardWiringTests.setUp`:
  - 取り出しに `'launcher_tmp_safe_chars'`・`'launcher_tmp_display'`・`'log'` を足す。`log` は取り出した定義の後ろに `STUBS` の `log` が来るので、ふだんは上書きされる。`real_log` の試験だけが、`override` で取り出した `log` をもう一度定義する。そのため、取り出した `log` の定義の文字列を `self.real_log` にも控える。
  - 作業用の一時ディレクトリは `tempfile.TemporaryDirectory(dir='/tmp')` で作る（Global Constraints）。
- `TmpRootGuardWiringTests` の試験を次のとおりにする。

```python
    # test_fixed_mount_stops_before_any_test: 照合の '結果: PASS=0  FAIL=1' を末尾の改行つきにする（Claude M7・Astra M1）
            '結果: PASS=0  FAIL=1\n'

    def test_unsafe_chars_stop_before_any_test(self):
        target = self.tmp / 'c3c:x'
        target.mkdir()
        link = self.tmp / 'link'
        link.symlink_to(target)
        result = self.run_tests_entry(tmpdir=link)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.read(self.calls), '')
        log = self.read(self.log_out)
        for text in ('[FAIL]', '試験が扱えない文字', 'c3c?x', 'TMPDIR=/tmp', '結果: PASS=0  FAIL=1\n'):
            self.assertIn(text, log)
        self.assertEqual(list(target.iterdir()), [])

    def test_unsafe_message_is_one_line_with_real_log(self):
        # 実物の log（echo）で、xpg_echo のときも理由の行が 1 行に収まる（Sol I2・Astra I3）
        target = self.tmp / 'a\nb\\nc'
        target.mkdir()
        link = self.tmp / 'link'
        link.symlink_to(target)
        result = self.run_tests_entry(tmpdir=link, override=self.real_log,
                                      extra_env={'BASHOPTS': 'xpg_echo', 'LOG_FILE': str(self.log_out)})
        self.assertEqual(result.returncode, 1, result.stderr)
        fail_lines = [line for line in self.read(self.log_out).splitlines() if '[FAIL]' in line]
        self.assertEqual(len(fail_lines), 1, fail_lines)
        self.assertIn('試験が扱えない文字', fail_lines[0])
        self.assertIn('TMPDIR=/tmp', fail_lines[0])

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

    # test_normal_tmp_runs_tests: splitlines()[0] == 'first' の行を次の 2 行に替える（Astra M1・計画レビューの Astra I2）
        calls = self.read(self.calls).splitlines()
        self.assertEqual(calls, launcher_calls())
        self.assertEqual(tuple(c for c in calls if c != 'check'), LAUNCHER_RUNS)
```

  - `run_tests_entry` に `extra_env=None` を足し、`env` に重ねる。
  - 実物の `log` は `echo "$@" | tee -a "$LOG_FILE"` なので、`LOG_FILE` に記録のファイルを渡す。

- 新しいクラス `SandboxInitFailureTests` を足す（docstring は `launcher_sandbox_init が置き場を使えないとき、作ったものを残さず FAIL を数えて全体を終える。`）。
  - `setUp` は `launcher_sandbox_init`・`launcher_physical_dir`・`launcher_tmp_safe_chars`・`launcher_tmp_display`・`finish_by_result` を取り出し、`tempfile.TemporaryDirectory(dir='/tmp')` の下に `log`（ファイル）と `t`（ディレクトリ）を用意する。
  - `run_init(tmpdir, override='')` は、取り出した定義、`log() { printf '%s\n' "$*" >>"$LOG_OUT"; }`、`override`、`PASS=0; FAIL=0; launcher_sandbox_init; printf 'after\n' >>"$LOG_OUT"` をつないで `bash -c` で走らせる（環境は `os.environ` に `TMPDIR` と `LOG_OUT` を足す）。
  - `assert_stopped(result)` は、rc 1、記録に `[FAIL] launcher_sandbox_init` と `結果: PASS=0  FAIL=1\n` があり、記録の行に `after` の行が無い（`assertNotIn('after', log.splitlines())`。パスの中の `after` に当たらないため。Astra M2）ことを確かめる。
  - `test_unmakeable_tmp`: `TMPDIR` を `t/missing` にする → `assert_stopped`、かつ記録に `仮の置き場を作れません` がある。
  - `test_unnormalizable_tmp`: `TMPDIR` を `t`、`override='launcher_physical_dir() { return 1; }'` → `assert_stopped`、かつ記録に `仮の置き場を作れません` があり、`t` が空。
  - `test_unsafe_chars`: `t/c3c:x` を作り、`t/link` をそこへの symlink にして `TMPDIR` にする → `assert_stopped`、かつ記録に `試験が扱えない文字` と `c3c?x` と `TMPDIR=/tmp` があり、`t/c3c:x` が空。

- [ ] **Step 2: 試験が失敗することを確かめる**

Run: `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_test_build_tmp_root -v`
Expected: `Ran 21 tests`、21 件すべてが `test-build.sh に launcher_tmp_safe_chars() の定義が無い` で FAIL（3 つのクラスの `setUp` がどれもこの関数を取り出すため）。

- [ ] **Step 3: `test-build.sh` を直す**

- `launcher_physical_dir` の閉じの `}` の後ろ、`launcher_tmp_in_fixed_mount` の注記の前に、2 つの関数を足す。注記には、何を通し何を外すか、なぜ断るか（試験は置き場のパスを `PATH`・引用なしのヒアドキュメント・単一引用の中の式に入れる）、`local LC_ALL=C` と文字を並べる理由（ロケールと `nocasematch` に左右されない）、表示で `?` にする理由（`log()` の `echo` が `xpg_echo` で `\` を解く）、`#288 の PR 後レビュー` を書く。

```bash
launcher_tmp_safe_chars() {
  local LC_ALL=C
  [[ -n "$1" && "$1" != *[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/._+@%,~=-]* ]]
}

launcher_tmp_display() {
  local LC_ALL=C
  printf '%s\n' "${1//[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789\/._+@%,~=-]/?}"
}
```

- `launcher_tmp_root_guard`: 「作れない」の枝の後ろ、固定のマウント先の判定の前に、次の枝を足す。関数の上の注記の「仮の置き場を作れないか、」の後ろに「実体のパスに試験が扱えない文字があるか、」を足す。

```bash
  if ! launcher_tmp_safe_chars "$dir"; then
    log "  [FAIL] ランチャーの試験の仮の置き場の実体（$(launcher_tmp_display "$dir")。扱えない文字は ? で示す）に、試験が扱えない文字があります（使えるのは ASCII の英数字と / . _ - + @ % , ~ =）。TMPDIR=/tmp で実行してください。ランチャーの段の試験は走らせません。"
    FAIL=$((FAIL + 1))
    return 1
  fi
```

- `launcher_sandbox_init`: 失敗の理由を 2 つに分け、どちらも今の失敗の枝（`raw` があれば `rmdir`、FAIL を数え、`finish_by_result`）に入れる。`--config-ro-only` のように入口の守りを通らない経路では、ここの文が唯一の理由になるため、文字の枝にも `TMPDIR=/tmp` の案内を出す。形は次のとおり（今の `# 空や cwd の root で…` のコメントと `rmdir` の枝は、`if [[ -n "$reason" ]]` の中へ移す）。

```bash
  local raw="" reason=""
  if ! raw=$(mktemp -d) || ! root=$(launcher_physical_dir "$raw"); then
    reason="仮の置き場を作れません（TMPDIR=${TMPDIR:-未設定}）"
  elif ! launcher_tmp_safe_chars "$root"; then
    reason="仮の置き場の実体（$(launcher_tmp_display "$root")。扱えない文字は ? で示す）に、試験が扱えない文字があります（使えるのは ASCII の英数字と / . _ - + @ % , ~ =）。TMPDIR=/tmp で実行してください"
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
Expected: `Ran 21 tests`、`OK`。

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

- 実走の前に、`git rev-parse HEAD` が Task 1 の commit で、`git status --porcelain` が何も出さないことを確かめ、HEAD を書き留める。
- 置き場は `/tmp` の下の作業用のディレクトリ `<W>`（`mktemp -d /tmp/c3c-288-XXXXXX`）に作る。`<W>` の実体のパスが、扱える文字だけで固定のマウント先の配下でないことを確かめる。
- `./test-build.sh --launcher-only` を、次の 5 つの `TMPDIR` で 1 つずつ走らせる。それぞれ `TEST_LOG_DIR=<W>/logs-<n>` を付け、標準出力と標準エラー出力を `<W>/run-<n>.out` に残し、rc と `結果:` の行を書き留める。
  1. `TMPDIR=/tmp` → Expected: rc 0、`PASS=806  FAIL=0`
  2. 途中に symlink のある `TMPDIR`（`<W>/real` と、それへの symlink `<W>/link`）→ Expected: rc 0、`PASS=806  FAIL=0`
  3. `TMPDIR=//tmp` → Expected: rc 0、`PASS=806  FAIL=0`
  4. 実体に `:` を含むディレクトリ（`<W>/c3c:tmp`）への symlink を `TMPDIR` にする → Expected: rc 1、`PASS=0  FAIL=1`、`[FAIL]` の行に `試験が扱えない文字` がある
  5. 許す記号を含むディレクトリ（`<W>/a+b@c%d,e~f=g`）への symlink を `TMPDIR` にする → Expected: rc 0、`PASS=806  FAIL=0`（Claude M6。c3c が許す記号を含むパスを拒んで偽の赤にならないこと）
- どれかが Expected と違えば、push に進まずに止まって、HEAD・`<W>` の結果のファイルを添えて jj1xgo に報告する。
- 変異の確かめ。作業ツリーは変えず、写しで行う（Astra M3）。
  - `<W>/mut/` に `test-build.sh` と `tests/test_test_build_tmp_root.py` を同じ相対配置で写す。
  - 各変異の前に `test-build.sh` を作業ツリーから写し直し、変異を入れ、`env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s <W>/mut/tests -p test_test_build_tmp_root.py` が FAILED になることを書き留める。
  1. 守りの `if ! launcher_tmp_safe_chars "$dir"; then` を `if false; then` にする
  2. `launcher_sandbox_init` の `elif ! launcher_tmp_safe_chars "$root"; then` を `elif false; then` にする
  3. `run_launcher_tests` の `run_config_ro_launcher_tests` の次の行に `return` を入れる
  4. `launcher_sandbox_init` の失敗の枝の `if [[ -n "$raw" ]]; then` を `if false; then` にする
  5. 守りの `rmdir -- "$raw" || true` を `:` にする
  6. 守りの「作れない」の枝の `FAIL=$((FAIL + 1))` を `FAIL=$((FAIL + 10))` にする
  7. `launcher_tmp_safe_chars` の本体の先頭に `return 0;` を足す
  8. `run_launcher_tests` の `run_project_dir_launcher_tests` の行を消す（計画レビューの Astra I2）
  9. `launcher_tmp_safe_chars` の `local LC_ALL=C` の行を消す（計画レビューの Sol I1・Astra I1）
  10. 守りの文字の枝の `$(launcher_tmp_display "$dir")` を `$dir` にする（計画レビューの Sol I2・Astra I3）
  - 最後に作業ツリーの試験がすべて OK で、`git status --porcelain` が何も出さないことを確かめる。

- [ ] **Step 2: push と PR 本文**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review → superpowers:verification-before-completion（PR 本文で Sol・Astra の指摘の扱いを書くため）

- push の前に jj1xgo に確かめる。push の先は既存の PR #336 のブランチ。
- push の後、`gh pr edit 336 --body-file <ファイル>` で PR 本文を直す。直すのは次の 4 か所。
  - 「概要」に、扱えない文字で止める直しを足す。
  - 「検証」の HEAD・試験の件数（21 件）・実走 5 つ・変異 10 個を、新しい結果にする。
  - 「レビュー」に、次を書く。
    - PR 後の二重レビューの初回の判定（Claude Yes、Sol No〈C1〉、Astra With fixes〈I1〜I3〉）と、この直しの計画（計画レビュー済み）。
    - Sol M3（前の計画にコロンの symlink の確かめが無い）は、実走 4 と `test_unsafe_chars_stop_before_any_test` で扱ったこと。
    - Astra I3 は入口で改行を断る形で扱い、`grep -qF` の照合は書き換えないこと（設計の「やらないこと」）。
  - 「未対応の Minor」から直した 3 件を消し、直さないもの（Astra M3: 前の計画の Step 番号のずれ。前の計画は記録として残す）を書く。
- 署名は、実効モデルを transcript で確かめてから書く。
- CI の run が head の SHA で成功し、`mergeStateStatus` が CLEAN であることを確かめる。

- [ ] **Step 3: handover と完了の報告**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（CI の run の SHA と結果、PR 本文に書いたことを確かめてから報告する）

- handover skill（`~/.agents/skills/handover/SKILL.md`）で、次の一手の先頭に PR 後の確認限定巡を書く。
  - Sol（C1・M1・M2・M3）と Astra（I1・I2・I3・M1・M2）のそれぞれに、新しい起動で頼む（順は Sol → Astra）。
  - 前回の出力は、PR コメント（Sol は issuecomment-7800128061、Astra は 7800128552）を `gh api` でファイルにして `-r` で渡す。
  - 確かめる対象の SHA（Task 1 の commit を含む新しい head）と、Step 1 の実走の結果のファイルの場所を書く。
  - 起動の前に認定を照合し直す。
  - Claude 側の判定とマージは、作成に関わっていない対話セッションが担う。計画者（PR 後レビューの Claude 側を兼ねたセッション）と実装者のセッションは担わない。
  - Claude 側は初回で Critical・Important を出していないので確認限定巡が無い。f00c9a3 から新しい head までの差分を、前回見なかった範囲として全文読むよう書く（グローバル `AGENTS.md` の PR 後の Claude の項）。
- 台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。
- 完了の報告の前に、`~/.agents/skills/review-data/SKILL.md` の手順で、この作業の計画レビューの初回の行で当否が未確認のものを 1 回見直す。

## 計画レビューの記録

- Self-Review: 設計の「直すこと」1〜6 と確かめ方が、どれも Task 1・2 にあることを確かめた。advisor の指摘で 4 点を直した。
  - Context のロケールから、この機械に無い en_US.UTF-8 を外した（入っていないと bash が警告を出して C に落ちるため）。
  - Task 1 Step 2 の Expected（すべて FAIL）を、試作の試験を f00c9a3 の `test-build.sh` に向けて確かめた。
  - `launcher_sandbox_init` の理由を「作れない」と「扱えない文字」の 2 つに分け、文字の枝にも `TMPDIR=/tmp` の案内を出す形にした。この形でも試作の試験が OK、変異 2・4 が赤になることを確かめた。
  - 写しでは `./lint.sh` が git の外で落ちるので、shellcheck と ruff を直接かけた。
- 版: `2026-12-17-tmpdir-false-red-288-postreview/plan-initial.md`
- Claude（claude-opus-5-5、session 1da99f13、所要 251 秒、1.76 USD）: 実装に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288-postreview/claude-initial.md`
  - M1 守りの枝の形が逐語でなく、変異 1 の置き換え先が無くなりうる → 採用（Task 1 Step 3 に逐語で示した）
  - M2 C.UTF-8 が無い機械では C に落ちて確かめにならない → 採用（`stderr` が空であることも確かめる）
  - M3 UTF-8 として不正なバイトが入力に無い → 採用（`'/tmp/\udcff'` を足した）
  - M4 `%q` を外しても赤になる試験が無い → 採用（表示の関数と、その試験・変異 10 に置き換えた）
  - M5 Sol M3 と Astra I3 の扱いが PR 本文と handover に無い → 採用（Task 2 Step 2・3）
  - M6 許す記号を含むパスでの通しの実走が無い → 採用（Task 2 Step 1 の実走 5）
  - M7 固定のマウント先の試験の `FAIL=1` の照合 → 採用（末尾の改行つき）
- Codex（gpt-6.2-sol、所要 232 秒）: 修正後に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288-postreview/codex-sol-initial.md`
  - I1 `nocasematch` が有効だと ASCII でない文字が通る → 採用（`local LC_ALL=C` と `test_safe_chars_ignore_nocasematch`、変異 9。計画者が bash で、U+0130 とケルビン記号が通り、`local LC_ALL=C` で外れることを再現した）
  - I2 `log()` の `echo` が `xpg_echo` で `%q` の `\n` を改行に戻す → 採用（表示の関数で `?` に置き換える形にし、`log()` は変えない。実物の `log` で 1 行に収まる試験と変異 10。計画者が再現した）
  - I3 試験と実走の置き場が親の `TMPDIR` に左右される → 採用（Global Constraints と Task 1・2 で `/tmp` の下に作る。Expected と違えば push の前に止まる）
  - M1 呼び出しの削除と `FAIL=10` を見逃す → 採用（Astra I2 と同じく `LAUNCHER_RUNS`、末尾の改行つきの照合）
  - M2 編集の前の Git の状態の確かめが無い → 採用（Task 1 Step 0）
- Codex（gpt-6.3-astra、所要 205 秒）: 修正後に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288-postreview/codex-astra-initial.md`
  - I1 Sol I1 と同じ → 採用
  - I2 正常経路の試験が呼び出し行の削除に気づけない → 一部採用。`run_*` の並びを試験の側に `LAUNCHER_RUNS` として独立に持ち、変異 8 で確かめる。`check` の件数は独立に持たない（`check` を 1 つ足すたびにこの試験を直すことになり、#288 の目的〈守りが試験を途中で止めない〉の外のため。`check` の行の削除は差分で見える）
  - I3 Sol I2 と同じ → 採用
  - M1 新しい試験の `FAIL=1` の部分一致 → 採用
  - M2 `after` の部分一致がパスに当たる → 採用（行で比べる）
  - M3 変異の戻しが並行の編集も消しうる → 採用（写しで変異する）
  - M4 実走と対象の commit の対応 → 採用（HEAD を書き留め、ログを残し、handover に書く）
  - M5 Context の件数が合わない → 採用（内訳を書いた）
- 反映の確かめ（計画者）: `local LC_ALL=C` を付けた判定と表示の関数を、ロケール C・C.UTF-8・ja_JP.UTF-8 と `nocasematch` の有無の 6 通りで確かめた。どれも、`/tmp/k` と許す記号は通し、ケルビン記号・U+0130・`\xff`・改行・空白は外し、表示は `?` に置き換えた（stderr なし）。さらに、試作の写しに Task 1 Step 1・3 の形を当てた版をメモリの上で組み立て（ファイルは書かない）、次を確かめた。
  - 試験 21 件が OK。
  - f00c9a3 の `test-build.sh` に向けると 21 件すべて FAIL。
  - Task 2 Step 1 の変異 1〜10 は、どれも 1 件以上が FAIL。
- 確認限定巡 1: Codex（gpt-6.2-sol、I1・I2・I3、所要 1069 秒）→ どれも直った、実装に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288-postreview/codex-sol-confirm1.md`
- 確認限定巡 1: Codex（gpt-6.3-astra、I1・I2・I3、所要 38 秒）→ どれも直った、I2 の一部だけの採用は理由が妥当、実装に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288-postreview/codex-astra-confirm1.md`
- Claude は初回で Critical・Important を出していないので、確認限定巡は無い。

- jj1xgo が 2026-12-17 に計画を承認。

- 実装中の変更（2026-12-17）: Task 2 Step 1 の実走 5（`a+b@c%d,e~f=g`）が rc 1・PASS=712 FAIL=6 になった。原因は `env` が `=` を含むパスを代入とみなすこと。jj1xgo が `=` を許す文字から外すことを選んだ。この計画の本文に残る `=` を含む許す文字の一覧・コードブロック・実走 5 の置き場の名前は、直す前の形として読む。実走 5 は `a+b@c%d,e~f`、実走 6 として実体に `=` を含む置き場（Expected: rc 1、`PASS=0  FAIL=1`）を足す。

区分: 通常（変わるのは `test-build.sh` の試験の段・試験のファイル・README だけ。c3c 本体・止める条件・権限・秘密・`~/.claude` には触れない。変更は試験の前提を締める向きだけ。#288 と同じ区分。計画レビューと PR 後の二重レビュー〈確認限定巡〉を行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、ホスト専用でもない。設計判断は設計と計画の段で済み〈方式は jj1xgo が選び、関数・文・試験・変異は計画が確定し、計画者が試作で確かめた〉。6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。push は Task 2 で jj1xgo に確かめる）
実装: Sonnet（jj1xgo 指定、2026-12-17。推奨と一致）
