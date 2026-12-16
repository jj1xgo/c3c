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
- パスの見せ方は `printf '%q'`（設計の「決めたこと」は `printf -v <変数> '%q' "<値>"` だが、Sol の計画レビュー I1 を受けて変数に代入しない形にした。見え方は同じ）。番兵は c3c の既存の形（`$(readlink -- "$x" && printf .)` の後に `${x%$'\n.'}`。`c3c` の 2260 行目付近）に合わせる。
- 変える 2 つの文（「リンク先 … を辿れません」「c3c の置き場 <パス> の実体の名前」）を引いているのは、`tests/test_c3c_launch.py` の既存の試験（「c3c の置き場」と「制御文字が含まれます」の部分一致。新しい文でも通る）と、`test-build.sh` の J2（「壊れた symlink」で照合）と、過去の計画・設計だけ（計画者が 2026-12-17 に grep で確かめた）。README・`docs/development-invariants.md` は文を引いていないので、表示の変更のための直しは要らない。
- `c3c` の変更では変数に代入しない（Task 1 は位置引数、Task 2 は `printf` の書式で出す）。冒頭の内部の変数の名前の一覧（`export -n \` で始まる文。#292）は変わらない。`tests/test_c3c_internal_names.py` がこの一覧と代入を突き合わせる（Task 5 で回す）。
- ファイルを編集したら、同じターンで `./lint.sh` を回し、rc 0・WARNING 0・最後の行 `lint OK` を確かめる（各 Task の「WARNING 0」はこの項の例外を含む）。例外は root `AGENTS.md`「開発の進め方」のとおり。shellcheck・ruff の版が CI の固定版と違うという WARNING は、README.md「変更後の確認」節が想定内とする場合（コンテナ内の開発イメージ）だけ認め、報告に版を書く。Compose の検証や ruff の検査を飛ばしたときは、理由とともに `not run` と報告し、lint の全項目を済ませたと扱わない。その分は PR の CI（「lint とビルド不要のテスト」。Compose 検証と ruff を含む）の成功で確かめ、PR 本文に書く。2026-12-17 に計画者がホストのこの worktree で回したときは rc 0・WARNING 0 だった。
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

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（Expected と違う落ち方なら、その場で原因を調べる）

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -k ClaudeJsonDiagnosticTests -v`
Expected: `missing\n`・`a b.json`・ESC の subTest と `test_unreadable_link_target_is_not_shown` が FAIL（今は `$(readlink …)` をそのまま埋める）。`missing-target.json` の subTest は PASS。returncode や `assert_no_containers` で落ちたら、その場で原因を調べる。

- [ ] **Step 3: `guard_claude_json()` を直す**

関数の先頭の `local f` は今のまま。壊れた symlink の枝を次にする（変数に代入しない。リンク先はコマンド置換の中の位置引数で受ける。文の残りは今のまま）。

```bash
  if [[ -L "$f" && ! -e "$f" ]]; then
    # リンク先は番兵で末尾の改行を保ち、%q で 1 語にして見せる（制御文字を端末に効かせない。#322）。
    # readlink が失敗したらリンク先を出さない。起動の前に readonly にされうる変数に代入しないよう、位置引数で受ける。
    guard_fail "ERROR: $f は壊れた symlink です（リンク先$(set -- "$(readlink -- "$f" && printf .)" && [[ "$1" == *$'\n.' ]] && printf ' %q ' "${1%$'\n.'}")を辿れません。存在しないかループしています）。リンク先を直すか、実ファイルに置き換えてください。起動を中止します。" || return 1
```

（空白は前後ともコマンド置換の出力に入れる。読めたときは「リンク先 <名前> を辿れません」、`readlink` が失敗して番兵が付かないときは何も出さず「リンク先を辿れません」になる。コマンド置換は末尾の改行だけを落とすので、末尾の空白は残る。）関数の上のコメントに 1 行、「壊れた symlink の診断はリンク先を %q で見せる（#322）。」を足す。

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

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（FAIL にならないか、足した確かめ以外で落ちたら、その場で原因を調べる）

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -k test_launcher_dir_with_control_character_is_an_explicit_error -v`
Expected: FAIL（今は生のパスを出す）。

- [ ] **Step 3: エラーの文を直す**

`if [[ "$RUN_DIR" =~ [[:cntrl:]] ]]; then` の中の `echo "ERROR: … $RUN_DIR …" >&2` を、変数に代入せずに書式付きで出す形にする（ほかの文言は変えない）。

```bash
  printf 'ERROR: c3c の置き場 %q の実体の名前に制御文字が含まれます。c3c の checkout を制御文字の無い名前のディレクトリに置いてください。\n' "$RUN_DIR" >&2
```

上のコメント（388〜389 行目付近の「置き場の実体の名前に制御文字があれば止める」）に「エラーはパスを %q で見せる（#322）」を足す。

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
        # ときだけ振る舞いを変え、後ろの dirname（実ファイルの親を取るもの）には本物を呼ばせる。fail-after-output は、
        # 番兵の形の出力（.\n.）を出してから失敗するので、終了状態の判定（|| return 1）だけが止める。empty は形の判定
        # （[[ … ]]）だけが止める。
        link = self.root / 'links' / 'c3c'
        link.parent.mkdir()
        link.symlink_to(Path('..') / 'runner' / 'c3c')
        cwd = self.root / 'work' / 'sub'
        cwd.mkdir(parents=True)
        decoy = self.root / 'work' / 'runner'
        decoy.mkdir()
        copy_tree_keeping_symlinks(REPO, decoy)
        real = shutil.which('dirname', path=os.environ['PATH'])
        for label, action in (('fail', 'exit 1'), ('empty', 'exit 0'),
                              ('fail-after-output', "printf '.\\n.\\n'; exit 1")):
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

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（OK にならなければ、その場で原因を調べる）

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_c3c_launch.py -k test_relative_link_dirname_failure_is_an_explicit_error -v`
Expected: OK（今の動きを守る試験。3 つの subTest とも PASS）。

- [ ] **Step 3: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。

```bash
git add -- tests/test_c3c_launch.py
git commit -m "test: 相対リンクを辿るループの中の dirname の失敗と空を止める判定を試験する（#322）" -- tests/test_c3c_launch.py
```

- [ ] **Step 4: 変異で落ちることを見る**

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（結果が表と違えば、先に `git restore -- c3c` で戻してから、その場で原因を調べる）

`git status --porcelain` が空であることを確かめてから（Step 3 で commit 済み）、1 つずつ行い、それぞれ Step 2 のコマンドを回して `git restore -- c3c` で戻す。

| 変異（`resolve_launcher_path()` のループの中） | Expected |
|---|---|
| `[[ "$dir" == ?*$'\n.' ]] \|\| return 1` の行を消す | `empty` の subTest だけ FAIL（cwd の囮の置き場に進む） |
| `dir=$(dirname -- "$target" && printf .) \|\| return 1` の `\|\| return 1` だけを消す | `fail-after-output` の subTest だけ FAIL（`dir` が `.\n.` になり形の判定を通って、囮の置き場に進む） |

`fail`（出力なしで失敗）は、どちらの判定でも止まるので、どちらの変異でも PASS。2 つの後に `git status --porcelain` が空であることを確かめ、結果を PR 本文に書く。

### Task 4: 文書（#322 の 4・5）

**Files:**
- Modify: `docs/development-invariants.md`（`compose.yml` の節の、基点〈`CLAUDE_CONFIG_DIR`、未設定なら `HOME`〉の解決の項。今は 77 行目）
- Modify: `README.md`（「c3c 入口」の「**c3c の置き場**」の行。今は 614 行目）

- [ ] **Step 1: 不変条件を直す**

その項の最初の文を次に置き換える（2 文目の「`guard_claude_json()`（#159）と `prepare_claude_config_ro()` は…」以降は今のまま）。

> 基点（`CLAUDE_CONFIG_DIR`、未設定か空なら `HOME`）の解決は `resolve_claude_config_base()` に一本化する（`guard_fail` も export もしない）。`CLAUDE_CONFIG_DIR` が空でないときは、論理 `cd` の後の `pwd -P` で実体にする（出力に番兵を付けて末尾の改行を落とさない。実体の名前に制御文字があれば rc 5 で、`prepare_claude_config_ro()` が `guard_fail`。#315）。未設定か空なら `HOME` をそのまま基点にし、解決も制御文字の検査もしない（#322）。

書く前に `resolve_claude_config_base()`（`c3c`）を読み、`[[ -z "${CLAUDE_CONFIG_DIR:-}" ]]`（未設定と空の両方）のときに `HOME` をそのまま返すことを確かめる。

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
（上の 2 つの unittest は `--launcher-only` にも含まれる。先に単独で回すのは、落ちたときに切り分けやすくするため。）
コンテナのビルドなど、ほかの `test-build.sh` のモードは not run（c3c のエラーの表示と試験と文書だけの変更のため）と PR 本文に書く。`%q` の期待の形は実装者のホストの bash で確かめたもので、CI（`ubuntu-24.04`）の bash では CI の結果で確かめる、と PR 本文に書く。

- [ ] **Step 2: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch（push して PR を作る選択肢を名前で選ぶ）

push の前に jj1xgo に確かめる。PR の題は「c3c: 制御文字を含むパスを %q で見せ、dirname の判定の試験と文書の範囲を足す（#322）」、本文は `Closes #322`、変更（5 項目それぞれ）、変異の確かめの結果、検証（実行したものと not run）、区分 通常で計画レビュー済み・PR 前の正式なレビューなし・PR 後の二重レビューはこれから作成に関わっていないセッションで行うこと、署名（実効モデルを transcript で確かめてから書く）。

- [ ] **Step 3: handover**

handover skill（`~/.agents/skills/handover/SKILL.md`）で、PR 後の二重レビューを次の一手の先頭に書く（作成に関わっていない対話セッションが Claude 側を担い、Codex は Sol を起動した直後に Astra も起動する。グローバル `AGENTS.md` の『ホストのレビューの Codex 側に Astra（6.3）も加える』）。台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。

---

## 計画レビューの記録

- Self-Review: 新しい変数の名前 1 件（Task 2 の `run_dir_shown` → 一覧にある `shown`。`tests/test_c3c_internal_names.py` を Task 5 に足した）、Task 2〜4 の lint の Run を明記、advisor の指摘で Task 1 の `readlink` 失敗時の空白（`' %q '` と `リンク先${shown}`）と Task 3 の変異の言い切りと文を引く箇所の grep の結果を反映
- 版: `2026-12-17-display-and-docs-322/plan-initial.md`
- Claude（claude-opus-5-5、session `642c4f9d-fae6-4976-bcb1-19588e739d9a`、所要 243 秒）: 修正後に渡せる。生の出力 `2026-12-17-display-and-docs-322/claude-initial.md`
  - I1 `|| return 1` も番兵の形の出力を出して失敗する偽の `dirname` で見分けられる → 採用（Task 3 に `fail-after-output` を足し、変異の表と「見分けられない」の段落を直した。計画者が関数の偽の `dirname` で、`|| return 1` を外したときだけ `./../runner/c3c` に進むことを確かめた）。深刻度は Astra C1 に合わせ Critical
  - I2 Task 3 で試験の commit の前に `git status --porcelain` が空になれない → 採用（commit を変異の前の Step 3 に移した）。深刻度は Sol C1 に合わせ Critical
  - M1 想定外の結果の扱いが Task 1 Step 2 にしか無い → 採用（Task 2 Step 2・Task 3 Step 2・Step 4 の先頭に systematic-debugging）
  - M2 「未設定なら」は空文字も含む → 採用（Task 4 Step 1 を「未設定か空」に）。深刻度は Astra I2 に合わせ Important
  - M3 `%q` の形を CI の bash で見ていない → 採用（Task 5 Step 1 で PR 本文に書く）
- Codex（gpt-6.2-sol、所要 263 秒）: 修正後に渡せる。生の出力 `2026-12-17-display-and-docs-322/codex-sol-initial.md`
  - C1 Task 3 の clean の条件を満たせない → 採用（Claude I2 と同じ）
  - I1 `BASH_ENV` で `shown` を readonly にされると、関数の先頭の `local … shown=''` が通常起動を止める。Task 2 の `printf -v shown` も所定の文を出せない → 採用（Task 1 の `local link shown=''` を壊れた symlink の枝の中に移し、通常起動の道に新しい宣言を足さない。Task 2 は変数に代入せず `printf '…%q…\n' "$RUN_DIR" >&2` で出す。Task 1 の枝の中の `link`・`shown` は、止まる直前の文の道だけで、通常起動の道の `resolve_launcher_path()` がすでに `local … link` を持つのと同じ型）
  - I2 `|| return 1` を見分ける subTest が無い → 採用（Claude I1 と同じ。Sol の案の「リンクの親と `\n.` を出す」の代わりに `.\n.` を出し、囮に進む形にそろえた）
  - I3 lint の例外（コンテナの版差、Compose・ruff を飛ばしたときの `not run`）が計画に無い → 採用（Global Constraints に root `AGENTS.md` への参照を足した）
  - M1 不変条件の項は `compose.yml` の節、空文字も → 採用
  - M2 systematic-debugging を Step の先頭に → 採用
  - M3 `--launcher-only` が 2 つの unittest を含む、handover の書き方 → 採用（Task 5 Step 1 に注記、Step 3 を Astra の段落に沿った書き方に）
- Codex（gpt-6.3-astra、所要 157 秒）: 修正後に渡せる。生の出力 `2026-12-17-display-and-docs-322/codex-astra-initial.md`
  - C1 `|| return 1` を見分ける反例（`printf '.\n.'; exit 1`）→ 採用（Claude I1 と同じ）
  - I1 Task 3 の clean の条件 → 採用（Claude I2 と同じ）
  - I2 空文字の `CLAUDE_CONFIG_DIR` → 採用（Claude M2 と同じ）
  - M1 不変条件の節の名前 → 採用
  - M2 systematic-debugging の位置、handover の SKILL.md の場所 → 採用
  - M3 囮のコピーを省き `self.legacy_link` と `self.home` を使える → 不採用（変異で進む先が本物の置き場になり、試験の読み手が「囮に進んだ」と読めなくなるため。コピーの費用は小さい）
- 確認限定巡 1: Codex（gpt-6.2-sol、C1・I1・I2・I3、所要 53 秒）: C1・I2 は直った。I1 は Task 1 の枝の中の `local link shown=''` と `printf -v shown` が残る、I3 は各 Task の「WARNING 0」と、版差の記録・飛ばした検証を CI で確かめる手順が無い → 直した（Task 1 は変数に代入せず、コマンド置換の中の位置引数で受けて `printf ' %q '` で出す。計画者が `readonly link shown` の下で 4 つの形と `readlink` の失敗の形を確かめた。Global Constraints の lint の項に版差・`not run`・PR の CI での確認を書いた）。生の出力 `2026-12-17-display-and-docs-322/codex-sol-confirm1.md`
- 確認限定巡 2: Codex（gpt-6.2-sol、I1・I3、所要 30 秒）: 2 件とも直った。実装に渡せる。生の出力 `2026-12-17-display-and-docs-322/codex-sol-confirm2.md`
- 確認限定巡 1: Codex（gpt-6.3-astra、C1・I1・I2、所要 25 秒）: 3 件とも直った。実装に渡せる。生の出力 `2026-12-17-display-and-docs-322/codex-astra-confirm1.md`
- 確認限定巡 1: Claude（claude-opus-5-5、I1・I2、所要 21 秒）: 2 件とも直った。実装に渡せる。範囲の外で Task 2 Step 3 のコードブロックの閉じの後に改行が無い → 直した。生の出力 `2026-12-17-display-and-docs-322/claude-confirm1.md`

区分: 通常（`c3c` 本体のエラーの表示を変える。拒否の条件・権限・秘密・`~/.claude` には触れない。計画レビューと PR 後の二重レビューを行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、設計判断は設計で済み、ホスト専用でもない。計画が試験のコードと Expected まで決めているので 6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。表示を端末に効かせない変更はあるが、拒否の条件は変えない。push は Task 5 で jj1xgo に確かめる）
実装: Sonnet（jj1xgo 指定、2026-12-17。handover で新しいセッションへ渡し、最初に /model で Sonnet に切り替える）
