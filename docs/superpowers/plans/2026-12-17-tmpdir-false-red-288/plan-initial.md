# #288 ランチャーの試験が TMPDIR の置き場で偽の赤になる形を直す Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `./test-build.sh --launcher-only` が、`TMPDIR` の途中の symlink・先頭の `//` で偽の赤を出さず、コンテナの固定のマウント先の配下では理由を出して FAIL で止まるようにする。

**Architecture:** 試験の仮の置き場を作る共通の入口 `launcher_sandbox_init`（`test-build.sh`）で、`mktemp -d` の結果を実体のパスにし先頭の `/` の連なりを 1 つにする。ランチャーの試験の入口 `run_launcher_tests` の頭で 1 回、仮の置き場が固定のマウント先の配下かを判定し、配下なら FAIL を 1 件数えて戻る。判定と正規化は小さな関数に分け、Python の unittest で `test-build.sh` から定義を取り出して確かめる（`tests/test_test_build_check.py` の前例の形）。

**Tech Stack:** bash（`test-build.sh`）、Python unittest（`tests/`）、README（日本語）。

**Spec:** `docs/superpowers/specs/2026-12-17-tmpdir-false-red-288-design.md`

## Context

`./test-build.sh --launcher-only` は、`TMPDIR` の置き場によって c3c が正しく動いているのに FAIL を出す（#288）。2026-12-17 に main 0682d4c で再現した: 途中に symlink のある `TMPDIR` で FAIL 6 件、`TMPDIR=//tmp` で FAIL 90 件。どれも c3c の振る舞いは正しく（実体のパスを出す、先頭 `//` を意図して拒む）、試験が `mktemp -d` の綴りのまま照合していることが原因。jj1xgo が 2026-12-17 に案 A（共通の入口で直す）を選び、短い設計を承認した。

## Global Constraints

- c3c 本体（`c3c`・`project-images.py` など）は変えない。変えるのは `test-build.sh`・`tests/` の新しい試験・README だけ。
- 固定のマウント先は `/workspace`・`/data`・`/shared`・`/home/node` の 4 つ（`c3c` の `plugins_alias_target()` の規則 4 と同じ。一致するかその配下）。
- 固定のマウント先の配下では、FAIL を数えて rc を 0 以外にする。skip 扱いにしない（偽の合格を作らない）。
- `/var/tmp`・`/run/user/<uid>` の配下の扱いは変えない（範囲外。README の今の `TMPDIR=/tmp` の案内を残す）。
- ファイルを編集したら、そのターン内で `./lint.sh` を実行し、rc 0・警告ゼロを確かめる。
- 日本語で書く（コメント・README・試験の名前の説明・commit メッセージ）。commit メッセージの末尾に `Co-Authored-By: Claude <実効モデル名> <noreply@anthropic.com>` を付ける。
- 作業はブランチ `worktree-tmpdir-false-red-288`（worktree `.claude/worktrees/tmpdir-false-red-288`）。push と PR 作成は実行前に承認者に確かめる。
- 公開の計画・PR 本文・コメントにホストの絶対パス（ホームディレクトリやハーネスの一時ディレクトリ）を書かない。
- コードを変える計画なので、Task 1 の前に `superpowers:test-driven-development` を読み込む。

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（Task 1 の前に 1 回）

## Review Focus

1. 仮の置き場を作れない・正規化できないとき（`mktemp -d` の失敗、`cd -P` の失敗）: `root` が空のまま進むと `"$root/bin"` が `/bin` になる。止まって FAIL にするのが期待。→ Task 1 の試験（存在しないパスで関数が非 0・出力なし）と Task 2 の Step 3 の fail-closed の書き方で押さえる。
2. 似た名前のディレクトリ（`/workspace2`・`/home/nodeX`・`/home`）: 固定のマウント先と誤認しないのが期待。→ Task 1 の試験。
3. 途中に `//` を含むパス（`TMPDIR=/tmp/` で `mktemp` が `/tmp//tmp.X` を返す形）: 実体のパスで `//` が残らないのが期待。→ Task 1 の試験。
4. 先頭の `//` が残る Python 側の期待（`os.path.realpath('//tmp')` は `//tmp` を返す）: 試験の期待も先頭の `/` を 1 つにしてから比べる。→ Task 1 の試験の書き方。
5. 固定のマウント先の配下での実際の走行: ホストに 4 つの場所が無く再現できない。→ 判定は Task 1 の文字列の試験で押さえ、実走は `not run`（コンテナの中で確かめられれば行う）。

---

### Task 1: 正規化と判定の関数と、その試験

**Files:**
- Modify: `test-build.sh`（`launcher_sandbox_init` の定義の直前に 2 つの関数を足す。`run_launcher_tests` に試験の `check` を 1 行足す）
- Create: `tests/test_test_build_tmp_root.py`

**Interfaces:**
- Produces:
  - `launcher_physical_dir <dir>`: `<dir>` の実体のパス（`cd -P -- "$1"` の後の `pwd -P`）を、先頭の `/` の連なりを 1 つにして 1 行で出す。rc 0。`cd` できなければ何も出さず rc 1。
  - `launcher_tmp_in_fixed_mount <path>`: `<path>` が `/workspace`・`/data`・`/shared`・`/home/node` のどれかと一致するかその配下（`"$fixed"/*`）なら rc 0、それ以外は rc 1。何も出さない。`<path>` は正規化済みとして受ける（正規化は呼ぶ側が `launcher_physical_dir` で行う）。

- [ ] **Step 1: 失敗する試験を書く**

`tests/test_test_build_tmp_root.py` を作る。`test-build.sh` から 2 つの関数の定義を `^<name>\(\) \{\n.*?^\}\n`（`re.M | re.S`）で取り出し（無ければ `self.fail`）、`bash -c '<定義>\n<name> "$@"' bash <引数>` で走らせる（`tests/test_test_build_check.py` の `setUp` と同じ取り出し方）。試験:

- `test_fixed_mounts_match`: `/workspace`・`/data`・`/shared`・`/home/node`、`/workspace/tmp/x`・`/data/a`・`/shared/b/c`・`/home/node/tmp` で rc 0。
- `test_other_paths_do_not_match`: `/workspace2`・`/data-x`・`/sharedx`・`/home/node2`・`/home`・`/home/nodeX/a`・`/tmp/tmp.abc`・`/` で rc 1。
- `test_physical_dir_resolves_symlink`: 一時ディレクトリに `real/` と `link -> real` を作り、`link` を渡すと出力（末尾の改行を除く）が `real` の実体のパスと等しく、rc 0。
- `test_physical_dir_collapses_leading_slashes`: 実体のパス `p` について、`'//' + p.lstrip('/')` を渡すと出力が `'/' + p.lstrip('/')` に等しい。
- `test_physical_dir_collapses_inner_double_slash`: `p + '//sub'`（`sub/` を作っておく）を渡すと、`'/' + (p + '/sub').lstrip('/')` に等しい。
- `test_physical_dir_fails_for_missing`: 存在しないパスで rc が 0 以外、stdout が空。

期待の実体のパスは `os.path.realpath` で取り、比べる前に `'/' + x.lstrip('/')` で先頭の `/` を 1 つにする（`TMPDIR=//tmp` で走っても試験が自分で偽の赤にならないように）。

- [ ] **Step 2: 試験が落ちることを確かめる**

Run: `python3 -B -m unittest tests.test_test_build_tmp_root -v`
Expected: 関数の定義が無いので `setUp` の `self.fail` で全件 FAIL。

- [ ] **Step 3: 2 つの関数を `test-build.sh` に足す**

`launcher_sandbox_init` の説明のコメントの前に置き、各関数に 1〜2 行の日本語のコメント（何を返すか、#288）を付ける。`launcher_physical_dir` は `$( … )` の中で `cd -P -- "$1" && pwd -P` を取り、`while [[ $d == //* ]]; do d=${d#/}; done` で先頭を 1 つにする。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: `python3 -B -m unittest tests.test_test_build_tmp_root -v`
Expected: 6 件 OK。

- [ ] **Step 5: `run_launcher_tests` に試験の check を足す**

`test_test_build_check.py` の `check` 行（#323）の直後に、同じ形で次を足す:
`check "試験の仮の置き場の正規化と固定のマウント先の判定（#288）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_test_build_tmp_root.py" -v`

- [ ] **Step 6: lint**

Run: `./lint.sh`
Expected: rc 0、警告ゼロ。

- [ ] **Step 7: Commit**

```bash
git add -- test-build.sh tests/test_test_build_tmp_root.py
git commit -m "test-build: 試験の仮の置き場を実体のパスにする関数と、固定のマウント先の判定を足す（#288）" -- test-build.sh tests/test_test_build_tmp_root.py
```

### Task 2: 入口で使い、固定のマウント先の配下で止め、照合の文を固有にし、README を直す

**Files:**
- Modify: `test-build.sh`（`launcher_sandbox_init`、`run_launcher_tests` の頭、1045 行目付近の `j_real_root` のコメント、H28・H31 の期待の文）
- Modify: `README.md`（「変更後の確認」の `TMPDIR` の説明。924・926 行目付近）

**Interfaces:**
- Consumes: Task 1 の `launcher_physical_dir`・`launcher_tmp_in_fixed_mount`。

- [ ] **Step 1: 赤を確かめる（直す前）**

Run（symlink の置き場。`<d>` は任意の一時ディレクトリ）:
`mkdir -p <d>/real && ln -sfn <d>/real <d>/link && TEST_LOG_DIR=<d>/logs TMPDIR=<d>/link ./test-build.sh --launcher-only`
Expected: `結果: PASS=… FAIL=6`（C の前提のステージング、N6 の 2 件、env の opt-in の別名、relative の清掃 2 件）。
Run: `TEST_LOG_DIR=<d>/logs2 TMPDIR=//tmp ./test-build.sh --launcher-only`
Expected: `FAIL=90` 前後（`[FAIL] イメージ診断・清掃に失敗しました: 対象は改行・先頭 // を含まない…` など）。

- [ ] **Step 2: `run_launcher_tests` の頭に判定を置く**

`log "## ランチャー（c3c）…"` の直後、最初のテスト関数の前に、`mktemp -d` で 1 つ作り、`launcher_physical_dir` で実体にし、`rmdir` で消してから判定する。次のどれかなら、`log` で `  [FAIL] ` から始まる 1 行を出し、`FAIL=$((FAIL + 1))`、`log ""`、`return` する（以降のランチャーの試験を走らせない）:
- `mktemp -d` か `launcher_physical_dir` が失敗した: 文「ランチャーの試験の仮の置き場を作れません（TMPDIR=${TMPDIR:-未設定}）。ランチャーの試験は走らせません。」
- `launcher_tmp_in_fixed_mount` が rc 0: 文「ランチャーの試験の仮の置き場（<実体のパス>）が、コンテナの固定のマウント先（/workspace・/data・/shared・/home/node）の配下にあります。c3c はここで plugin の別名の WARNING を出すため、試験の前提と合いません。TMPDIR=/tmp で実行してください。ランチャーの試験は走らせません。」
（前例: 236 行目付近の `log "  [FAIL] layer1: mktemp -d failed"; FAIL=$((FAIL + 1))`）

- [ ] **Step 3: `launcher_sandbox_init` で実体のパスを使う**

`root="$(mktemp -d)"` を、`mktemp -d` の結果を `launcher_physical_dir` に通した値にする。どちらかが失敗したら、`log "  [FAIL] launcher_sandbox_init: 仮の置き場を作れません"`・`FAIL=$((FAIL + 1))` の後に `finish_by_result` で終える（`root` が空のまま `"$root/bin"` などを作らない。Review Focus 1）。関数の上の説明のコメントに、置き場を実体のパスにし先頭の `/` を 1 つにする理由（c3c は実体のパスを出し、先頭 `//` を拒むため。#288）を 1〜2 行足す。

- [ ] **Step 4: `j_real_root` のコメントを直す**

1045 行目付近の「TMPDIR が symlink の下でも一致するよう実体の root で照合する」を、「root は launcher_sandbox_init が実体のパスにするので同じ値になるが、局所の守りとして実体で照合する」の趣旨に直す（行は残す。設計の 4）。

- [ ] **Step 5: H28・H31 の期待の文を固有にする**

`reject_case_expect` の第 3 引数を、`guard_codex_dir()` の文（`c3c` の「ホストの Codex の設定（$label の $path）へ向かう解決の途中の段（$form。」）の前置きまで含む形にする:
- H28: `"ホストの Codex の設定（HOME の .codex の $home/.codex）へ向かう解決の途中の段（$cc_real/mid。"`
- H31: `"ホストの Codex の設定（CODEX_HOME=<渡した値> の <渡した値>）へ向かう解決の途中の段（$cc_real/sub。"`。`<渡した値>` は `"$home/.codex-container/sub/../../host-codex-home"`（`CODEX_HOME=` に渡すのと同じ値。ローカル変数に入れて両方で使う）。
実際の文がこの形と違ったら（`$path` が正規化されて出るなど）、ログの実際の文に合わせ、合わせたことを報告に書く。

- [ ] **Step 6: README を直す**

「変更後の確認」の 924 行目付近の `TMPDIR` の文を次の趣旨に直す: ランチャーテストの仮の置き場は `mktemp` で作り、実体のパスにして先頭の `/` を 1 つにするので、`TMPDIR` の途中の symlink や先頭の `//` では失敗しない。`TMPDIR` が `/var/tmp` や `/run/user/<uid>` の配下だと予約領域の拒否条件に当たり正常系も失敗するので `TMPDIR=/tmp` で実行する（今のまま）。`TMPDIR` の実体がコンテナの固定のマウント先（`/workspace`・`/data`・`/shared`・`/home/node`）の配下なら、ランチャーの試験は始める前に FAIL を 1 件数えて止まる（#288）。926 行目付近の `TMPDIR=/tmp ./test-build.sh --launcher-only` の案内はそのまま（`/var/tmp` などのため）。

- [ ] **Step 7: lint と緑を確かめる**

Run: `./lint.sh` → rc 0、警告ゼロ。
Run: Step 1 の 2 つ（symlink の置き場、`//tmp`）と `TEST_LOG_DIR=<d>/logs3 TMPDIR=/tmp ./test-build.sh --launcher-only`。
Expected: 3 つとも `FAIL=0`、rc 0、PASS の数は 3 つで同じ（置き場が違っても走る試験は同じなので）。

- [ ] **Step 8: Commit**

```bash
git add -- test-build.sh README.md
git commit -m "test-build: ランチャーの試験の仮の置き場を実体のパスにし、固定のマウント先の配下では始める前に止める（#288）" -- test-build.sh README.md
```

### Task 3: 仕上げ（検証のまとめ、PR）

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

- [ ] **Step 1: 検証のまとめ**

Task 2 の Step 7 の 3 つの結果（PASS・FAIL の数、rc）と `./lint.sh` の結果を、実行した head の SHA とともに控える。固定のマウント先の配下での実走は `not run`（ホストに 4 つの場所が無い。判定は Task 1 の試験で確かめた）。`./test-build.sh` の全体（実 Podman の段）は `not run`（ランチャーの段だけの変更で、全体実行は `run_launcher_tests` を同じ形で呼ぶため）とし、理由を書く。

- [ ] **Step 2: push と PR（承認者に確かめてから）**

finishing-a-development-branch の「push して PR を作る」を名前で選ぶ。push の前に承認者に確かめる。PR 本文: 概要、Closes #288、設計と計画のパス、検証の結果と `not run` の理由、区分（通常）と計画レビューの記録の要約。末尾に `🤖 Generated with [Claude Code](https://claude.com/claude-code)`。ホストの絶対パスを書かない。

- [ ] **Step 3: handover**

PR 後の二重レビュー（Claude と Codex〈Sol・Astra〉）を、作成に関わっていない対話セッションへ渡す handover を書く。

---

区分: 通常（試験と README だけを変え、セキュリティ境界・不可逆の操作・`~/.claude`・hook・秘密に当たらない。迷う点は無い）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。計画が関数の形・試験・期待の数まで決めており、残る判断は H31 の文の実物合わせだけなので Opus は要らない。Codex は c3c では専らレビュアー）

## 計画レビューの記録

（plan-review の手順で記入する）

