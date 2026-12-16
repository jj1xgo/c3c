# #315 の周りの残り（診断の表示・試験の無い判定・エラー文の制御文字と、文書の範囲。#322）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `c3c` の 2 つのエラーの文でパスを `printf %q` の形で見せ、`resolve_launcher_path()` のループの中の `dirname` の判定に試験を足し、不変条件と README の 2 か所を実際の動きに合わせる。

**Architecture:** `c3c` の変更は表示だけで、拒否の条件は変えない。壊れたリンクの診断（`guard_claude_json()`）は `readlink` の出力に番兵を付けて `%q` で出し、置き場の名前の制御文字のエラーは `$RUN_DIR` を `%q` で出す。試験は `tests/test_c3c_launch.py` の `LaunchCase` を使う。

**Tech Stack:** bash（`c3c`）、Python 3 の unittest。

**Spec:** `docs/superpowers/specs/2026-12-17-display-and-docs-322-design.md`（commit 240ff41。jj1xgo が 2026-12-17 に方式 A を選んだ）

## Context

PR #318（#315）の二重レビューで、直さずにマージした Minor 5 件が #322 に残っている。どれも拒否（起動を止めること）は働いているが、(1) 壊れたリンクの診断がリンク先の末尾の改行を落とし、制御文字をそのまま端末に出す、(2) 相対リンクを辿るループの中の `dirname` の判定に試験が無い、(3) 置き場の名前に制御文字があるときのエラーが、そのパスをそのまま端末に出す、(4) 不変条件が `HOME` も制御文字の検査を受けるように読める、(5) README の「どのモードでも」が `--help` と引数の誤りを含むように読める。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画のため、Task 1 の前に 1 回読み込む。Task 3 は今の動きを守る試験なので、変異で赤を見る）。
- 作業は worktree `.claude/worktrees/display-and-docs-322`（ブランチ `worktree-display-and-docs-322`、基点 3fe82e1、設計 240ff41）で行う。普段の checkout（リポジトリの直下）では `git switch` しない。
- `c3c` を変える前に `docs/development-invariants.md` の `c3c` の節を読む（root `AGENTS.md`）。拒否の条件・終了コード・止まる場所を変えない。
- パスの見せ方は `printf -v <変数> '%q' "<値>"`（設計の「決めたこと」）。番兵は c3c の既存の形（`$(readlink -- "$x" && printf .)` の後に `${x%$'\n.'}`。`c3c` の 2260 行目付近）に合わせる。
- 変える 2 つの文（「リンク先 … を辿れません」「c3c の置き場 <パス> の実体の名前」）を引いているのは、`tests/test_c3c_launch.py` の既存の試験（「c3c の置き場」と「制御文字が含まれます」の部分一致。新しい文でも通る）と、`test-build.sh` の J2（「壊れた symlink」で照合）と、過去の計画・設計だけ（計画者が 2026-12-17 に grep で確かめた）。README・`docs/development-invariants.md` は文を引いていないので、表示の変更のための直しは要らない。
- `c3c` に新しい変数の名前を足さない。使う `link`・`shown` は、冒頭の内部の変数の名前の一覧（`export -n \` で始まる文。#292）にすでにある。`tests/test_c3c_internal_names.py` がこの一覧と代入を突き合わせる（Task 5 で回す）。
- ファイルを編集したら、同じターンで `./lint.sh` を回し、rc 0・WARNING 0・最後の行 `lint OK` を確かめる。
- 試験の実行は `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -k <名前> -v` の形。
- push は jj1xgo に確かめてから行う。
- この計画の写し `docs/superpowers/plans/2026-12-17-display-and-docs-322.md` は、計画者が承認の直後に置いて commit する。実装者は作らず、変えない。

## Review Focus

- 普通の名前のリンク先（`missing-target.json`）: 見え方は今と同じ（`%q` は何も足さない）。Task 1 の subTest で固定する。
- 空白を含むリンク先（`a b.json`）: `a\ b.json` と見える（設計が受け入れた見え方の変化）。Task 1 の subTest で固定する。
- ANSI エスケープを含むリンク先（`\x1b[31mx`）: 端末に生の ESC が出ない。Task 1 の subTest で見る。
- `readlink` が失敗したとき: リンク先を出さず「リンク先を辿れません」で止まる（設計の計画者の判断）。Task 1 の試験で見る。
- 置き場の実体のパスの生の改行: エラーの文に出ない。Task 2 で見る。

---

### Task 1: 壊れたリンクの診断でリンク先を `%q` で見せる（#322 の 1）

**Files:**
- Modify: `c3c`（`guard_claude_json()` の壊れた symlink の枝。今は 1754 行目付近）
- Test: `tests/test_c3c_launch.py`（新しいクラス `ClaudeJsonDiagnosticTests(LaunchCase)` を `EntryResolutionTests` の前に足す）

**Interfaces:**
- Consumes: `LaunchCase`（`self.home/.claude.json` が基点の `.claude.json`。`run_c3c`・`run_entry(..., env_extra=)`・`assert_no_containers`）
- Produces: なし

- [ ] **Step 1: 失敗する試験を書く**

```python
class ClaudeJsonDiagnosticTests(LaunchCase):
    """#322: 基点の .claude.json が壊れた symlink のとき、診断はリンク先を printf %q の形で見せる。"""

    def break_claude_json(self, target):
        claude_json = self.home / '.claude.json'
        claude_json.unlink()
        claude_json.symlink_to(target)

    def test_broken_link_target_is_shown_quoted(self):
        for target, shown in (('missing-target.json', 'missing-target.json'),
                              ('missing\n', "$'missing\\n'"),
                              ('a b.json', 'a\\ b.json'),
                              ('\x1b[31mx', "$'\\E[31mx'")):
            with self.subTest(target=target):
                self.break_claude_json(target)
                result = self.run_c3c(str(self.proj))
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(f'は壊れた symlink です（リンク先 {shown} を辿れません', result.stderr)
                self.assertNotIn('\x1b', result.stderr)
                self.assert_no_containers()

    def test_unreadable_link_target_is_not_shown(self):
        # readlink が .claude.json で失敗したら、リンク先を出さずに同じ診断で止まる（ほかの readlink は本物を呼ぶ）。
        self.break_claude_json('missing-target.json')
        fake = self.root / 'fake-readlink'
        fake.mkdir()
        real = shutil.which('readlink', path=os.environ['PATH'])
        (fake / 'readlink').write_text('#!/bin/sh\ncase "$2" in */.claude.json) exit 1 ;; esac\n'
                                       f'exec {shlex.quote(real)} "$@"\n')
        (fake / 'readlink').chmod(0o755)
        result = self.run_c3c(str(self.proj), env_extra={'PATH': str(fake) + ':' + self.env['PATH']})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('は壊れた symlink です（リンク先を辿れません', result.stderr)
        self.assert_no_containers()
```

`'\x1b[31mx'` の `%q` の形（`$'\E[31mx'`）は、Step 2 の前に `bash -c 'printf "%q\n" $'"'"'\e[31mx'"'"''` で確かめ、違えばその出力に合わせる（bash 5.3.15 では `$'missing\n'`・`a\ b.json`・`missing-target.json` を確かめた）。

- [ ] **Step 2: 落ちることを見る**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -k ClaudeJsonDiagnosticTests -v`
Expected: `missing\n`・`a b.json`・ESC の subTest と `test_unreadable_link_target_is_not_shown` が FAIL（今は `$(readlink …)` をそのまま埋める）。`missing-target.json` の subTest は PASS。returncode や `assert_no_containers` で落ちたら止まって原因を調べる（**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging）。

- [ ] **Step 3: `guard_claude_json()` を直す**

関数の先頭の `local f` を `local f link shown=''` にし、壊れた symlink の枝を次にする（文の残りは今のまま）。

```bash
  if [[ -L "$f" && ! -e "$f" ]]; then
    # リンク先は番兵で末尾の改行を保ち、%q で 1 語にして見せる（制御文字を端末に効かせない。#322）。
    # readlink が失敗したらリンク先を出さない。
    if link=$(readlink -- "$f" && printf .) && [[ "$link" == *$'\n.' ]]; then
      printf -v shown ' %q ' "${link%$'\n.'}"
    fi
    guard_fail "ERROR: $f は壊れた symlink です（リンク先${shown}を辿れません。存在しないかループしています）。リンク先を直すか、実ファイルに置き換えてください。起動を中止します。" || return 1
```

（空白は前後とも `shown` に入れる。読めたときは「リンク先 <名前> を辿れません」、失敗して `shown` が空のときは「リンク先を辿れません」になる。）関数の上のコメントに 1 行、「壊れた symlink の診断はリンク先を %q で見せる（#322）。」を足す。

- [ ] **Step 4: 通ることを見る**

Run: Step 2 と同じ。Expected: OK。

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。

```bash
git add -- c3c tests/test_c3c_launch.py
git commit -m "c3c: 壊れた .claude.json のリンク先を %q で見せる（#322）" -- c3c tests/test_c3c_launch.py
```

### Task 2: 置き場の名前の制御文字のエラーでパスを `%q` で見せる（#322 の 3）

**Files:**
- Modify: `c3c`（`RUN_DIR` の制御文字の検査。今は 416〜419 行目）
- Test: `tests/test_c3c_launch.py`（既存の `EntryResolutionTests.test_launcher_dir_with_control_character_is_an_explicit_error`）

**Interfaces:**
- Consumes: なし
- Produces: なし

- [ ] **Step 1: 失敗する確かめを足す**

既存の試験の終わりに足す。

```python
        real = os.path.realpath(self.root)
        self.assertIn(f"c3c の置き場 $'{real}/runner\\n' の実体の名前", result.stderr)
        self.assertNotIn(f'{real}/runner\n', result.stderr)
```

- [ ] **Step 2: 落ちることを見る**

Run: `… -k test_launcher_dir_with_control_character_is_an_explicit_error -v`
Expected: FAIL（今は生のパスを出す）。

- [ ] **Step 3: エラーの文を直す**

`if [[ "$RUN_DIR" =~ [[:cntrl:]] ]]; then` の中で、`printf -v shown '%q' "$RUN_DIR"` を作り、文の `$RUN_DIR` を `$shown` にする（ほかの文言は変えない。この後すぐ `exit 1` するので、トップレベルで `shown` に代入してよい）。上のコメント（388〜389 行目付近の「置き場の実体の名前に制御文字があれば止める」）に「エラーはパスを %q で見せる（#322）」を足す。

- [ ] **Step 4: 通ることを見る**

Run: Step 2 と同じ。Expected: OK。

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。

```bash
git add -- c3c tests/test_c3c_launch.py
git commit -m "c3c: 置き場の名前の制御文字のエラーでパスを %q で見せる（#322）" -- c3c tests/test_c3c_launch.py
```

### Task 3: 相対リンクのループの中の `dirname` の判定の試験（#322 の 2）

**Files:**
- Test: `tests/test_c3c_launch.py`（`EntryResolutionTests` の `test_dirname_failure_is_an_explicit_error` の後に足す）
- 変異の確かめでは `c3c` を一時的に変え、`git restore -- c3c` で戻す（作業ツリーが clean のときだけ）

**Interfaces:**
- Consumes: `copy_tree_keeping_symlinks`、`LaunchCase.run_entry(entry, ..., cwd=, env_extra=)`
- Produces: なし

- [ ] **Step 1: 試験を書く**

```python
    def test_relative_link_dirname_failure_is_an_explicit_error(self):
        # #322: 相対リンクを辿るループの中で dirname が失敗するか空を返すと、明示エラーで止まる。cwd から見た同じ相対
        # パスに囮の置き場を置き、判定が無いと cwd を基点に解決して囮に進む形にする。偽の dirname はそのリンクの名前の
        # ときだけ振る舞いを変え、後ろの dirname（実ファイルの親を取るもの）には本物を呼ばせる。
        link = self.root / 'links' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'runner' / 'c3c')
        cwd = self.root / 'work' / 'sub'
        cwd.mkdir(parents=True)
        decoy = self.root / 'work' / 'runner'
        decoy.mkdir()
        copy_tree_keeping_symlinks(REPO, decoy)
        real = shutil.which('dirname', path=os.environ['PATH'])
        for label, action in (('fail', 'exit 1'), ('empty', 'exit 0')):
            with self.subTest(dirname=label):
                fake = self.root / f'fake-dirname-{label}'
                fake.mkdir()
                (fake / 'dirname').write_text(f'#!/bin/sh\nif [ "$2" = {shlex.quote(str(link))} ]; then {action}; fi\n'
                                              f'exec {shlex.quote(real)} "$@"\n')
                (fake / 'dirname').chmod(0o755)
                result = self.run_entry(link, str(self.proj), cwd=cwd,
                                        env_extra={'PATH': str(fake) + ':' + self.env['PATH']})
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn('起動スクリプトの実体を解決できません', result.stderr)
                self.assertNotIn('RUN DIR:', result.stdout)
                self.assertEqual(self.calls, [])
```

- [ ] **Step 2: 通ることを見る**

Run: `… -k test_relative_link_dirname_failure_is_an_explicit_error -v`
Expected: OK（今の動きを守る試験）。

- [ ] **Step 3: 変異で落ちることを見る**

作業ツリーが clean であることを `git status --porcelain` で確かめてから、1 つずつ行い、それぞれ `git restore -- c3c` で戻す。

| 変異（`resolve_launcher_path()` のループの中） | Expected |
|---|---|
| `[[ "$dir" == ?*$'\n.' ]] \|\| return 1` の行を消す | `empty` の subTest だけ FAIL（cwd の囮の置き場に進む）。`fail` は PASS（`\|\| return 1` が止める） |
| `dir=$(dirname -- "$target" && printf .) \|\| return 1` の `\|\| return 1` だけを消す | 両方 PASS（空の `dir` を `[[ … ]]` が止める。2 つの判定は失敗について重なっていて、空を止めるのは `[[ … ]]` だけ） |

2 つの後に `git status --porcelain` が空であることを確かめ、結果を PR 本文に書く。

Issue の完了の条件（判定を外すと落ちる）を満たすのは、`empty` の subTest と `[[ … ]]` の判定の組だけ。`fail` の subTest は、どちらの判定を外しても、両方を外しても落ちない（`dir` が空なら `/../runner/c3c` になり、`[[ -f ]]` が止める）。`|| return 1` は試験で見分けられない（残すのは、失敗の扱いを読んで分かる形にするため）。このことを PR 本文と、#322 へのコメント（Task 5 の Step 2 の後）に書く。

- [ ] **Step 4: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。

```bash
git add -- tests/test_c3c_launch.py
git commit -m "test: 相対リンクを辿るループの中の dirname の失敗と空を止める判定を試験する（#322）" -- tests/test_c3c_launch.py
```

### Task 4: 文書（#322 の 4・5）

**Files:**
- Modify: `docs/development-invariants.md`（`c3c` の節の、基点〈`CLAUDE_CONFIG_DIR`、未設定なら `HOME`〉の解決の項。今は 77 行目）
- Modify: `README.md`（「c3c 入口」の「**c3c の置き場**」の行。今は 614 行目）

- [ ] **Step 1: 不変条件を直す**

その項の最初の文を次に置き換える（2 文目の「`guard_claude_json()`（#159）と `prepare_claude_config_ro()` は…」以降は今のまま）。

> 基点（`CLAUDE_CONFIG_DIR`、未設定なら `HOME`）の解決は `resolve_claude_config_base()` に一本化する（`guard_fail` も export もしない）。`CLAUDE_CONFIG_DIR` を設定したときは、論理 `cd` の後の `pwd -P` で実体にする（出力に番兵を付けて末尾の改行を落とさない。実体の名前に制御文字があれば rc 5 で、`prepare_claude_config_ro()` が `guard_fail`。#315）。未設定なら `HOME` をそのまま基点にし、解決も制御文字の検査もしない（#322）。

書く前に `resolve_claude_config_base()`（`c3c`）を読み、未設定のときに `HOME` をそのまま返すことを確かめる。

- [ ] **Step 2: README を直す**

その行を次にする。

> - **c3c の置き場**: symlink を辿った実ファイルの親の実体。その名前に制御文字（末尾の改行を含む）があれば、引数の検査の後、どのモードでも明示のエラーで止まる（終了コード 1。[#315](https://github.com/jj1xgo/c3c/issues/315)。`--help` と引数の誤りは、この検査より前に終わる）。c3c の checkout は制御文字の無い名前のディレクトリに置く。

書く前に、`c3c` で `parse_cli_args "$@"` が `resolve_launcher_path` の呼び出しより前にあることを確かめる。

- [ ] **Step 3: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。

```bash
git add -- docs/development-invariants.md README.md
git commit -m "docs: 基点の制御文字の検査の範囲と、c3c の置き場の検査の範囲を実際に合わせる（#322）" -- docs/development-invariants.md README.md
```

### Task 5: 全体の確かめと PR

- [ ] **Step 1: 全体の確かめ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。
Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py` → OK。
Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_internal_names.py -v` → OK（新しい変数の名前が無い）。
Run: `./test-build.sh --launcher-only` → 最後の集計が `FAIL=0`（`.claude.json` の検査の試験 J2 は「壊れた symlink」で照合するので通る）。
コンテナのビルドなど、ほかの `test-build.sh` のモードは not run（c3c のエラーの表示と試験と文書だけの変更のため）と PR 本文に書く。

- [ ] **Step 2: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch（push して PR を作る選択肢を名前で選ぶ）

push の前に jj1xgo に確かめる。PR の題は「c3c: 制御文字を含むパスを %q で見せ、dirname の判定の試験と文書の範囲を足す（#322）」、本文は `Closes #322`、変更（5 項目それぞれ）、変異の確かめの結果、検証（実行したものと not run）、区分 通常で計画レビュー済み・PR 前の正式なレビューなし・PR 後の二重レビューはこれから作成に関わっていないセッションで行うこと、署名（実効モデルを transcript で確かめてから書く）。

- [ ] **Step 3: handover**

handover skill で、PR 後の二重レビュー（作成に関わっていない対話セッション。Claude → Sol → Astra）を次の一手の先頭に書く。台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。

---

## 計画レビューの記録

- Self-Review: 新しい変数の名前 1 件（Task 2 の `run_dir_shown` → 一覧にある `shown`。`tests/test_c3c_internal_names.py` を Task 5 に足した）、Task 2〜4 の lint の Run を明記、advisor の指摘で Task 1 の `readlink` 失敗時の空白（`' %q '` と `リンク先${shown}`）と Task 3 の変異の言い切りと文を引く箇所の grep の結果を反映

区分: 通常（`c3c` 本体のエラーの表示を変える。拒否の条件・権限・秘密・`~/.claude` には触れない。計画レビューと PR 後の二重レビューを行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、設計判断は設計で済み、ホスト専用でもない。計画が試験のコードと Expected まで決めているので 6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。表示を端末に効かせない変更はあるが、拒否の条件は変えない。push は Task 5 で jj1xgo に確かめる）

