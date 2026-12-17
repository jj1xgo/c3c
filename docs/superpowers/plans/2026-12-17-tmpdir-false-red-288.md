# #288 ランチャーの試験が TMPDIR の置き場で偽の赤になる形を直す Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `./test-build.sh --launcher-only` が、`TMPDIR` の途中の symlink・先頭の `//` で偽の赤を出さず、コンテナの固定のマウント先の配下では理由を出して FAIL で止まるようにする。

**Architecture:** 試験の仮の置き場を作る共通の入口 `launcher_sandbox_init`（`test-build.sh`）で、`mktemp -d` の結果を実体のパスにし先頭の `/` の連なりを 1 つにする。ランチャーの段の入口 `run_launcher_tests` の頭で 1 回、仮の置き場が固定のマウント先の配下かを判定し、配下なら FAIL を 1 件数えて戻る。正規化・判定・入口の守りは小さな関数に分け、Python の unittest で `test-build.sh` から定義を取り出して確かめる（`tests/test_test_build_check.py` の前例の形）。

**Tech Stack:** bash（`test-build.sh`）、Python unittest（`tests/`）、README（日本語）。

**Spec:** `docs/superpowers/specs/2026-12-17-tmpdir-false-red-288-design.md`

**この計画の置き場:** `docs/superpowers/plans/2026-12-17-tmpdir-false-red-288.md`（計画レビューの全文は同じ名前のディレクトリ）。計画者が承認直後にブランチへ commit する。

## Context

`./test-build.sh --launcher-only` は、`TMPDIR` の置き場によって c3c が正しく動いているのに FAIL を出す（#288）。2026-12-17 に main 0682d4c で再現した: 途中に symlink のある `TMPDIR` で FAIL 6 件、`TMPDIR=//tmp` で FAIL 90 件。どれも c3c の振る舞いは正しく（実体のパスを出す、先頭 `//` を意図して拒む）、試験が `mktemp -d` の綴りのまま照合していることが原因。jj1xgo が 2026-12-17 に案 A（共通の入口で直す）を選び、短い設計を承認した。

## Global Constraints

- c3c 本体（`c3c`・`project-images.py` など）は変えない。変えるのは `test-build.sh`・`tests/` の新しい試験・README だけ。
- 固定のマウント先は `/workspace`・`/data`・`/shared`・`/home/node` の 4 つ（`c3c` の `plugins_alias_target()` の規則 4 と同じ。一致するかその配下）。
- 固定のマウント先の配下では、FAIL を数えて rc を 0 以外にする。skip 扱いにしない（偽の合格を作らない）。止めるのは `run_launcher_tests` を通る経路（`--launcher-only` と通常実行のランチャーの段）だけ。`--config-ro-only`（`run_config_ro_launcher_tests` を直接呼ぶ）は判定を通らない（範囲外）。
- `/var/tmp`・`/run/user/<uid>` の配下の扱いは変えない（範囲外。README の今の `TMPDIR=/tmp` の案内を残す）。
- 新しい bash の関数は、列 0 の `<name>() {` で始め列 0 の `}` で閉じる（試験の取り出しの正規表現がこの形を前提にする）。`cd` は `CDPATH=''` を付け、stdout を捨ててから `pwd -P` を取る（`c3c` の 1148・1155 行目付近と同じ形）。`$( )` を入れ子にして失敗を隠さない（各コマンドの rc を別々に見る）。
- ファイルを編集したら、そのターン内で `./lint.sh` を実行し、rc 0・警告ゼロを確かめる。Compose 検証か ruff を環境の制約で飛ばしたら、その項目を `not run` と理由つきで報告し、lint の完了とは扱わない。shellcheck・ruff の版違いの WARNING は、README「変更後の確認」節が想定内とする開発イメージの中だけ例外にし、版を報告に書く（root `AGENTS.md`）。
- 日本語で書く（コメント・README・試験の説明・commit メッセージ）。commit は計画にある commit だけを行う（計画の承認を、計画にある commit の同意とする。push と PR は別に承認者に確かめる）。commit メッセージの末尾に、transcript で確かめた実効モデルで `Co-Authored-By: Claude <実効モデル名> <noreply@anthropic.com>` を付ける（下の commit のコマンドの `<実効モデル名>` を置き換える）。
- 作業はブランチ `worktree-tmpdir-false-red-288`（worktree `.claude/worktrees/tmpdir-false-red-288`）。
- 公開の計画・PR 本文・コメントにホストの絶対パス（ホームディレクトリやハーネスの一時ディレクトリ）を書かない。
- コードを変える計画なので、Task 1 の前に `superpowers:test-driven-development` を読み込む。

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（Task 1 の前に 1 回）

## Review Focus

1. 仮の置き場を作れない・正規化できないとき（`mktemp -d` の失敗、空の引数、`cd -P` の失敗）: `root` が空や cwd のまま進むと `"$root/bin"` が `/bin` になり、後片付けの `rm -rf "$root"` が別の場所を消しうる。止まって FAIL にし、作った空のディレクトリは消すのが期待。→ Task 1 の試験（空・存在しない・入口の守りの失敗）と Task 2 Step 3 の書き方。
2. 相対パスの `TMPDIR` と、親から継承した `CDPATH`: `cd` がパスを stdout に出して結果に混ざらないのが期待。→ Task 1 の `test_physical_dir_ignores_cdpath`。
3. 似た名前のディレクトリ（`/workspace2`・`/home/nodeX`・`/home`）: 固定のマウント先と誤認しないのが期待。→ Task 1 の試験。
4. 固定のマウント先の配下で、FAIL を数えずに戻る・最初の試験を走らせてしまう実装: 偽の合格になる。→ Task 1 の入口の守りの配線の試験（固定先を返すスタブで、試験が 1 つも呼ばれず `FAIL=1`・rc 1）。実物の固定先での実走は `not run`（ホストに 4 つの場所が無い）。
5. 先頭や途中の `//`: 実体のパスで `/` が 1 つになるのが期待。試験は `//` を自分で作って確かめ、期待の側も先頭の `/` を 1 つにしてから比べる（Python の `os.path.realpath` が先頭の `//` を残すかは版によるので頼らない）。→ Task 1 の試験。

---

### Task 1: 正規化・判定・入口の守りの関数と、その試験

**Files:**
- Modify: `test-build.sh`（`launcher_sandbox_init` の説明のコメントの前に 3 つの関数を足す。`run_launcher_tests` の頭に守りの呼び出しと、試験の `check` を 1 行足す）
- Create: `tests/test_test_build_tmp_root.py`

**Interfaces:**
- Produces:
  - `launcher_physical_dir <dir>`: `<dir>` が空なら rc 1。`CDPATH='' cd -P -- "$1" >/dev/null` と `pwd -P` で実体のパスを取り、先頭の `/` の連なりを 1 つにし、`/` で始まることを確かめてから、stdout に 1 行で出して rc 0。どこかで失敗したら stdout に何も出さず rc 1（`cd` の文は stderr に出てよい）。
  - `launcher_tmp_in_fixed_mount <path>`: `<path>` が `/workspace`・`/data`・`/shared`・`/home/node` のどれかと一致するかその配下（`"$fixed"/*`）なら rc 0、それ以外は rc 1。何も出さない。`<path>` は正規化済みとして受ける。
  - `launcher_tmp_root_guard`（引数なし）: `mktemp -d` で 1 つ作り（rc を見る）、`launcher_physical_dir` で実体にし（rc を見る）、作ったディレクトリを `rmdir -- "<mktemp の値>"` で消す（`rmdir` の失敗は無視してよい。空のディレクトリが 1 つ残るだけで、試験の結果に効かない）。次のどれかなら、`log` で `  [FAIL] ` から始まる 1 行を出し、`FAIL=$((FAIL + 1))` をして rc 1。それ以外は何も出さず rc 0。
    - `mktemp -d` か `launcher_physical_dir` が失敗した: 「ランチャーの試験の仮の置き場を作れません（TMPDIR=${TMPDIR:-未設定}）。ランチャーの段の試験は走らせません。」
    - `launcher_tmp_in_fixed_mount` が rc 0: 「ランチャーの試験の仮の置き場（<実体のパス>）が、コンテナの固定のマウント先（/workspace・/data・/shared・/home/node）の配下にあります。c3c はここで plugin の別名の WARNING を出すため、試験の前提と合いません。TMPDIR=/tmp で実行してください。ランチャーの段の試験は走らせません。」

- [ ] **Step 1: 失敗する試験を書く**

`tests/test_test_build_tmp_root.py` を作る。`test-build.sh` から関数の定義を `^<name>\(\) \{\n.*?^\}\n`（`re.M | re.S`）で取り出し（無ければ `self.fail`）、`bash -c` のスクリプトに並べて走らせる（`tests/test_test_build_check.py` の `setUp` と同じ取り出し方）。期待の実体のパスは `os.path.realpath` で取り、比べる前に `'/' + x.lstrip('/')` で先頭の `/` を 1 つにする。

`TmpRootFunctionsTests`（`launcher_physical_dir`・`launcher_tmp_in_fixed_mount` を取り出す）:
- `test_fixed_mounts_match`: `/workspace`・`/data`・`/shared`・`/home/node`、`/workspace/tmp/x`・`/data/a`・`/shared/b/c`・`/home/node/tmp` で rc 0。
- `test_other_paths_do_not_match`: `/workspace2`・`/data-x`・`/sharedx`・`/home/node2`・`/home`・`/home/nodeX/a`・`/tmp/tmp.abc`・`/` で rc 1。
- `test_physical_dir_resolves_symlink`: 一時ディレクトリに `real/` と `link -> real` を作り、`link` を渡すと stdout が `real` の実体のパスと 1 行で等しく、rc 0。
- `test_physical_dir_collapses_leading_slashes`: 実体のパス `p` について、`'//' + p.lstrip('/')` を渡すと stdout が `'/' + p.lstrip('/')` に等しい。
- `test_physical_dir_collapses_inner_double_slash`: `p + '//sub'`（`sub/` を作っておく）を渡すと、`'/' + (p + '/sub').lstrip('/')` に等しい。
- `test_physical_dir_ignores_cdpath`: 一時ディレクトリ `t` に `sub/` を作り、cwd を `t`、環境に `CDPATH=.` を入れて、相対パス `sub` を渡すと、stdout がちょうど 1 行で `t/sub` の実体のパスに等しい。
- `test_physical_dir_fails_for_missing`: 存在しないパスで rc が 0 以外、stdout が空。
- `test_physical_dir_fails_for_empty`: 空の文字列で rc が 0 以外、stdout が空。

`TmpRootGuardWiringTests`（`run_launcher_tests`・`launcher_tmp_root_guard`・`launcher_tmp_in_fixed_mount`・`launcher_physical_dir`・`finish_by_result` を取り出す。スタブ: `log() { printf '%s\n' "$*" >>"$LOG_OUT"; }`、`check() { printf 'check\n' >>"$CALLS"; }`、`run_config_ro_launcher_tests() { printf 'first\n' >>"$CALLS"; }`。ほかの `run_*` は定義しない〈呼ばれても command not found になるだけ〉。スクリプトの最後で `PASS=0; FAIL=0; run_launcher_tests; finish_by_result` を走らせる。`TMPDIR` は試験の一時ディレクトリ `t`）:
- `test_fixed_mount_stops_before_any_test`: 取り出しの後に `launcher_physical_dir() { printf '/workspace/tmp.x\n'; }` で上書きする。rc 1、`$CALLS` が無いか空、`$LOG_OUT` に `[FAIL]`・`/workspace/tmp.x`・`TMPDIR=/tmp` と `結果: PASS=0  FAIL=1` を含む、`t` の中が空（仮の置き場を残さない）。
- `test_unmakeable_tmp_stops`: `TMPDIR` を存在しないパスにする。rc 1、`$CALLS` が無いか空、`$LOG_OUT` に `仮の置き場を作れません` と `FAIL=1` を含む。
- `test_normal_tmp_runs_tests`: 上書きしない（`t` は固定先の外）。`$CALLS` の 1 行目が `first`、rc 0、`t` の中が空。

- [ ] **Step 2: 試験が落ちることを確かめる**

Run: `python3 -B -m unittest tests.test_test_build_tmp_root -v`
Expected: 関数の定義が無いので `setUp` の `self.fail` で全件 FAIL。

- [ ] **Step 3: 3 つの関数を足し、`run_launcher_tests` の頭で守りを呼ぶ**

Interfaces のとおり `launcher_physical_dir`・`launcher_tmp_in_fixed_mount`・`launcher_tmp_root_guard` を `launcher_sandbox_init` の説明のコメントの前に置き、各関数に 1〜2 行の日本語のコメント（何を返すか、#288）を付ける。`launcher_physical_dir` の先頭の正規化は `while [[ $d == //* ]]; do d=${d#/}; done`。`run_launcher_tests` の `log "## ランチャー（c3c）…"` の直後、`run_config_ro_launcher_tests` の前に `launcher_tmp_root_guard || { log ""; return; }` を置く（236 行目付近の `log "  [FAIL] layer1: mktemp -d failed"; FAIL=$((FAIL + 1))` が前例）。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: `python3 -B -m unittest tests.test_test_build_tmp_root -v`
Expected: 11 件 OK。

- [ ] **Step 5: `run_launcher_tests` に試験の check を足す**

`test_test_build_check.py` の `check` 行（#323）の直後に、同じ形で次を足す:
`check "試験の仮の置き場の正規化・固定のマウント先の判定・ランチャーの段の入口の守り（#288）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_test_build_tmp_root.py" -v`

- [ ] **Step 6: lint**

Run: `./lint.sh`
Expected: rc 0、警告ゼロ（Global Constraints の例外の扱い）。

- [ ] **Step 7: Commit**

```bash
git add -- test-build.sh tests/test_test_build_tmp_root.py
git commit -m "test-build: 試験の仮の置き場を実体のパスにする関数と、固定のマウント先の配下でランチャーの段を始めない守りを足す（#288）" -m "Co-Authored-By: Claude <実効モデル名> <noreply@anthropic.com>" -- test-build.sh tests/test_test_build_tmp_root.py
```

### Task 2: 置き場の入口で使い、照合の文を固有にし、README を直す

**Files:**
- Modify: `test-build.sh`（`launcher_sandbox_init`、1045 行目付近の `j_real_root` のコメント、H28・H31 の期待の文）
- Modify: `README.md`（「変更後の確認」の `TMPDIR` の説明。924 行目付近）

**Interfaces:**
- Consumes: Task 1 の `launcher_physical_dir`。

- [ ] **Step 1: 直す前の数を控える**

```bash
d=$(mktemp -d /tmp/c3c-288.XXXXXXXX) || exit 1
mkdir -- "$d/real" && ln -s -- "$d/real" "$d/link"
TEST_LOG_DIR="$d/logs-tmp" TMPDIR=/tmp ./test-build.sh --launcher-only > "$d/before-tmp.txt" 2>&1; echo "rc=$?"
TEST_LOG_DIR="$d/logs-link" TMPDIR="$d/link" ./test-build.sh --launcher-only > "$d/before-link.txt" 2>&1; echo "rc=$?"
TEST_LOG_DIR="$d/logs-dslash" TMPDIR=//tmp ./test-build.sh --launcher-only > "$d/before-dslash.txt" 2>&1; echo "rc=$?"
grep '結果:' "$d"/before-*.txt
```

Expected: `/tmp` は `FAIL=0`・rc 0 で、その PASS を P0 として控える（Task 1 の check を含む数）。`link` は `FAIL=6`（C の前提のステージング、N6 の 2 件、env の opt-in の別名、relative の清掃 2 件）・rc 1。`//tmp` は `FAIL=` が 90 前後・rc 1（`[FAIL] イメージ診断・清掃に失敗しました: 対象は改行・先頭 // を含まない…` など）。`/tmp` が赤なら、先へ進まずに承認者に報告する（前提が崩れている）。

- [ ] **Step 2: `launcher_sandbox_init` で実体のパスを使う**

`root="$(mktemp -d)"` を、次の順の書き方にする（入れ子の `$( )` にしない）: ローカル変数 `raw` に `mktemp -d` の値を取り rc を見る → 成功なら `root` に `launcher_physical_dir "$raw"` の値を取り rc を見る → どちらかが失敗したら、`raw` が空でなければ `rmdir -- "$raw"`（失敗は無視）、`log "  [FAIL] launcher_sandbox_init: 仮の置き場を作れません（TMPDIR=${TMPDIR:-未設定}）"`・`FAIL=$((FAIL + 1))` の後に `finish_by_result` で終える（`bin`・`home`・`proj` を作る前。Review Focus 1）。関数の上の説明のコメントに、置き場を実体のパスにし先頭の `/` を 1 つにする理由（c3c は実体のパスを出し、先頭 `//` を拒むため。#288）を 1〜2 行足す。

- [ ] **Step 3: `j_real_root` のコメントを直す**

1045 行目付近の「TMPDIR が symlink の下でも一致するよう実体の root で照合する」を、「root は launcher_sandbox_init が実体のパスにするので同じ値になるが、局所の守りとして実体で照合する」の趣旨に直す（行は残す。設計の 4）。

- [ ] **Step 4: H28・H31 の期待の文を固有にする**

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（期待と実際の文が合わないとき）

`reject_case_expect` の第 3 引数を、`guard_codex_dir()` の文（`c3c` の「ホストの Codex の設定（$label の $path）へ向かう解決の途中の段（$form。」）の前置きまで含む形にする:
- H28: `"ホストの Codex の設定（HOME の .codex の $home/.codex）へ向かう解決の途中の段（$cc_real/mid。"`
- H31: ローカル変数 `h31_home="$home/.codex-container/sub/../../host-codex-home"` を作り、`CODEX_HOME="$h31_home"` と期待の両方に使う。期待は `"ホストの Codex の設定（CODEX_HOME=$h31_home の $h31_home）へ向かう解決の途中の段（$cc_real/sub。"`。

Step 5 の走行でこの 2 つが落ちたら、期待を緩めない。ログの実際の文が `guard_codex_dir()` の途中の段の枝（`c3c` 1201 行目付近）から出ているかを確かめ、同じ枝で綴りだけが違うなら、その綴りに合わせて合わせたことを報告に書く。別の枝やほかのガードで止まっているなら、先へ進まずに承認者に報告する。

- [ ] **Step 5: README を直す**

「変更後の確認」の 924 行目付近の `TMPDIR` の文を次の趣旨に直す: ランチャーテストは試験用の仮の置き場を `mktemp` で作り、実体のパスにして先頭の `/` を 1 つにしてから使う（`TMPDIR` の途中の symlink や先頭の `//` の綴りに試験の照合を左右させない）。`TMPDIR` が `/var/tmp` や `/run/user/<uid>` の配下だと予約領域の拒否条件に当たり正常系も失敗するので `TMPDIR=/tmp` で実行する（今のまま）。`--launcher-only` と通常実行のランチャーの段は、仮の置き場の実体がコンテナの固定のマウント先（`/workspace`・`/data`・`/shared`・`/home/node`）の配下なら、ランチャーの段の試験をすべて走らせずに FAIL を 1 件数えて止まる（#288）。926 行目付近の `TMPDIR=/tmp ./test-build.sh --launcher-only` の案内はそのまま。

- [ ] **Step 6: lint と Commit**

Run: `./lint.sh` → rc 0、警告ゼロ（Global Constraints の例外の扱い）。

```bash
git add -- test-build.sh README.md
git commit -m "test-build: ランチャーの試験の仮の置き場を実体のパスにし、H28・H31 の照合の文を固有にする（#288）" -m "Co-Authored-By: Claude <実効モデル名> <noreply@anthropic.com>" -- test-build.sh README.md
```

- [ ] **Step 7: commit した版で緑を確かめる**

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（FAIL が残ったとき）

`git status --porcelain` が空（試験の対象が commit した版そのもの）であることを確かめ、`git rev-parse HEAD` を控えてから、Step 1 の 3 つを `after-*.txt` に書く形で走らせる（同じ `d`、`TEST_LOG_DIR` は `logs-after-*`）。
Expected: 3 つとも `FAIL=0`・rc 0、PASS は 3 つとも P0（Step 1 の `/tmp`）と同じ。
FAIL が残ったら、その場で原因を調べる。原因が試験の側なら直して新しい commit を足し、この Step をやり直す。原因が c3c 本体の側なら、本体を変えずに承認者に報告する。確かめ終えたら `rm -rf -- "$d"`。

### Task 3: 仕上げ（検証のまとめ、PR、引き継ぎ、完了の報告）

- [ ] **Step 1: 検証のまとめ**

Task 2 Step 7 の 3 つの結果（PASS・FAIL の数、rc）と控えた SHA、`./lint.sh` の結果（`not run` の項目があれば理由）を控える。次は `not run` と理由を書く:
- 固定のマウント先の配下での実走（ホストに 4 つの場所が無い。判定と入口の守りは Task 1 の試験で確かめた）。
- `./test-build.sh` の全体と `--config-ro-only`（実 Podman・イメージが要る。変えた `launcher_sandbox_init` を使うダミーの podman の部分〈`run_config_ro_launcher_tests` ほか〉は `--launcher-only` が走らせた。`--config-ro-only` は固定先の判定を通らない〈範囲外〉）。

- [ ] **Step 2: push と PR（承認者に確かめてから）**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

finishing-a-development-branch の「push して PR を作る」を名前で選ぶ。push の前に承認者に確かめる。PR 本文: 概要、Closes #288、設計と計画のパス、検証の結果と `not run` の理由、区分（通常）と計画レビューの記録の要約。末尾に、transcript で確かめた実効モデルで `— <実効モデル名> (c3c)` の署名と、`🤖 Generated with [Claude Code](https://claude.com/claude-code)`。ホストの絶対パスを書かない。

- [ ] **Step 3: handover**

PR 後の二重レビュー（Claude と Codex〈Sol・Astra〉）を、作成に関わっていない対話セッションへ渡す handover を書く。

- [ ] **Step 4: 完了の報告**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

PR の番号、検証の結果、`not run` と理由、未解決の点を承認者に報告する。

---

## 計画レビューの記録

- Self-Review: Task 2 Step 7 の期待に、確かめていない PASS の数を書いていたのを直した（初回の前）。
- 版: `plan-initial.md` `2026-12-17-tmpdir-false-red-288/plan-initial.md`
- Claude（claude-opus-5-5、session `2e4a2e68`、所要 226 秒）: 修正後に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288/claude-initial.md`
  - I1 入れ子の `$( )` と空の引数で `root` が cwd になりうる → 採用（空の引数を断る、入れ子にしない書き方を Global Constraints と Task 2 Step 2 に、空の引数の試験を Task 1 に。ホストの bash 5.3.15 では `cd ""` は rc 1 になることを確かめた。CI の版は確かめていないので守りとして入れる）
  - M1 頭で戻るとランチャーの段の試験すべてが走らない → 採用（意図として明記し、README も「ランチャーの段の試験をすべて」にした）
  - M2 `--config-ro-only` は判定を通らない → 採用（範囲外と Global Constraints に書き、Task 3 Step 1 の `not run` に足した）
  - M3 commit のコマンドに Co-Authored-By が無い → 採用
  - M4 緑にならなかったときの扱い → 採用（Task 2 Step 7 に systematic-debugging と扱い）
  - M5 PASS の絶対数 → 採用（Task 2 Step 1 で `/tmp` の P0 を控え、Step 7 で比べる）
  - M6 細部（rmdir、stdout、列 0、CDPATH）→ 採用
- Codex（gpt-6.2-sol、所要 191 秒）: 修正後に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288/codex-sol-initial.md`
  - I1 `CDPATH` で `cd` が出力し結果に混ざる → 採用（ホストで再現を確かめた。`CDPATH=''` と stdout を捨てる形、試験を足した）
  - I2 正規化の失敗時の後片付け → 採用（`raw` を別に持って `rmdir`。守りの `rmdir` の失敗は無視と明記）
  - I3 固定先で止まる配線の検証が無い → 採用（`launcher_tmp_root_guard` に分け、`run_launcher_tests` を取り出してスタブで確かめる `TmpRootGuardWiringTests`）
  - I4 承認後の計画の保存先 → 採用（冒頭に置き場を書いた。保存と commit は計画者が承認直後に行う）
  - M1 `<d>` の作り方 → 採用（`mktemp -d /tmp/c3c-288.XXXXXXXX` から書き、H28・H31 の不一致は枝を確かめてから合わせる）
  - M2 lint の例外と、検証と SHA の対応 → 採用（Global Constraints に例外、Task 2 Step 7 を commit の後にした）
  - M3 Co-Authored-By、commit の確認、PR の署名 → 採用
  - M4 systematic-debugging と PR の Step の指定 → 採用
  - M5 Python の `realpath('//tmp')` の説明 → 採用（版に頼らない書き方にした）
- Codex（gpt-6.3-astra、所要 202 秒）: 修正後に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288/codex-astra-initial.md`
  - I1 `CDPATH` → 採用（Sol I1 と同じ）
  - I2 固定先で FAIL を数えて止まる配線の検証 → 採用（Sol I3 と同じ）
  - I3 H28・H31 をログに合わせる指示が誤検出を戻しうる → 採用（期待を緩めず、枝を確かめ、別の枝なら止まって報告。systematic-debugging）
  - I4 commit の確認・PR の署名・Co-Authored-By → 採用（計画の承認を計画にある commit の同意とすると明記）
  - I5 PR 作成の直前と完了の報告の前のスキル指定 → 採用（Task 3 Step 2 と Step 4）
  - M1 `<d>` の条件 → 採用（Sol M1 と同じ）
  - M2 正規化の説明と実測の食い違い → 採用（Sol M5 と同じ）
  - M3 正規化の失敗時の後片付け → 採用（Sol I2 と同じ）
  - M4 README の保証の範囲 → 採用（`--config-ro-only` を外し、処理をそのまま書いた。引用符を含むパスへの対応は広げない〈範囲外〉）
  - M5 検証と commit の対応・lint の省略の報告 → 採用（Sol M2 と同じ）
- 確認限定巡 1: Codex（gpt-6.2-sol、I1〜I4、所要 38 秒）→ すべて直った、実装に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288/codex-sol-confirm1.md`
- 確認限定巡 1: Codex（gpt-6.3-astra、I1〜I5、所要 33 秒）→ すべて直った、実装に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288/codex-astra-confirm1.md`
- 確認限定巡 1: Claude（claude-opus-5-5、`--resume` session `2e4a2e68`、I1、所要 10 秒）→ 直った、実装に渡せる。生の出力 `2026-12-17-tmpdir-false-red-288/claude-confirm1.md`

区分: 通常（試験と README だけを変え、セキュリティ境界・不可逆の操作・`~/.claude`・hook・秘密に当たらない。迷う点は無い）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。計画が関数の形・試験・期待の数まで決めており、残る判断は H28・H31 の文の実物合わせだけで、その扱いも決めてあるので Opus は要らない。Codex は c3c では専らレビュアー）
実装: Sonnet（jj1xgo 指定、2026-12-17。handover で新しいセッションに渡し、executing-plans で実装する）
commit の同意: Global Constraints の「計画の承認を、計画にある commit の同意とする」は、承認の前のまとめで伝えていなかったので承認の後に jj1xgo に確かめ、jj1xgo が 2026-12-17 に「残す」と決めた（push と PR は別に確かめる）
