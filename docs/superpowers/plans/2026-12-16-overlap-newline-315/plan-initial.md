# 実体の解決で名前の末尾の改行を落とさない（#315）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

`c3c` はディレクトリの実体を `$(cd … && pwd -P)` で取る。コマンド置換は末尾の改行を落とすので、名前の末尾が改行のディレクトリ `a⏎` を改行の無い同名の `a` として扱う。#315 は重なりを警告する 2 か所の誤り（見逃しと誤った WARNING）だったが、設計の段で同じ形が 7 か所あり、うち `CLAUDE_CONFIG_DIR`・`CODEX_DIR`・起動スクリプトの置き場（`RUN_DIR`）は、指定と別のディレクトリをつなぎ・読むことが分かった（`CLAUDE_CONFIG_DIR=…/c⏎` が `…/c` になることを再現）。jj1xgo が 2026-12-16 に、7 か所を #315 で一緒に直すこと、`CLAUDE_CONFIG_DIR`・`CODEX_DIR` は実体の名前に制御文字があれば止める（案 B）ことを決め、設計を承認した。

**Goal:** 7 か所で末尾の改行を落とさず、重なりの WARNING を正しく出し、`CLAUDE_CONFIG_DIR`・`CODEX_DIR` の実体の名前の制御文字を止め、直す前の形で落ちる試験で確かめる。

**Architecture:** `c3c` の 7 か所の取り方を、`pwd -P` の出力の後に番兵を付ける形（`x=$(… && pwd -P && printf .)` の後で `x=${x%$'\n.'}`。`home_mount_forms()`〈`c3c` 2176〜2178 行目〉と `resolve_project_directory()`〈572〜573 行目〉と同じ形）に揃える。`resolve_claude_config_base()` は制御文字を新しい rc 5 で返し、`prepare_claude_config_ro()` が `guard_fail` する。`guard_codex_dir()` は実体を取った直後に制御文字を `guard_fail` する。試験は `test-build.sh` のランチャーの試験（ダミー podman）に関数を 1 つ、`tests/test_c3c_launch.py` の `EntryResolutionTests` に 1 つ足す。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、`test-build.sh`（`launcher_sandbox_init`・`run_launcher`・`run_launcher_check`・`check`）、Python unittest（`tests/test_c3c_launch.py` の `LaunchCase`）。

**Spec:** `docs/superpowers/specs/2026-12-16-overlap-newline-315-design.md`（ブランチ `worktree-overlap-newline-315` の a5a59d2）

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/overlap-newline-315`（c3c の checkout からの相対。ブランチ `worktree-overlap-newline-315`、基点 b6bf9e2）。普段の checkout を切り替えない（PATH 上の `c3c` がそこを指す）。
- `c3c` を変える前に `docs/development-invariants.md` の 31 行目（ディレクトリ解決の番兵、#308）、45 行目（`SHARED_MOUNT`・`AGENTS_DIR` の実体の制御文字の拒否、#112）、67 行目（`CODEX_DIR`）、76 行目（`resolve_claude_config_base()`）を読む。
- 番兵の形は逐語: `x=$(<今の cd と pwd -P> && printf .)` の後に `x=${x%$'\n.'}`。`cd` の書き方（`--`・`CDPATH=''`・`>/dev/null`・`2>/dev/null`）は今のまま変えない。`$PWD` は使わない（#316）。`if ! x=$(…); then … fi` の形の箇所は、外す行を `fi` の後に置く。
- エラーの文（逐語。`guard_fail` で出す。通常起動と `--check` の両方）:
  - `ERROR: CLAUDE_CONFIG_DIR=$CLAUDE_CONFIG_BASE_HOST の実体の名前に制御文字が含まれます。実体の名前を変えてください。起動を中止します。`
  - `ERROR: CODEX_DIR=$CODEX_DIR の実体の名前に制御文字が含まれます。実体の名前を変えてください。起動を中止します。`
- `resolve_claude_config_base()` は rc 5 のとき `CLAUDE_CONFIG_BASE_REAL` を空のままにする（呼び出し側 `guard_claude_json()`・`guard_home_mounts()` は rc 0 以外で比べずに通し、`prepare_claude_config_ro()` が止める。今の 2〜4 と同じ扱い）。関数の上の注釈（1713〜1716 行目付近）に rc 5 を足す。
- 重なりの検査は WARNING のまま（起動を止めない）。`CLAUDE_CONFIG_DIR` 未設定時の `HOME`、`EXTRA_MOUNT` など実体を取らずに渡す値、コロン、`$PWD` の箇所（#316）は扱わない（設計の「やらないこと」）。
- 新しい変数を足したら、冒頭の内部の変数の名前の一覧（#292）にも足し、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v` で一致を確かめる（この計画は新しい変数を足さない見込み）。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す（root `AGENTS.md`）。このホストで回すので、Expected は rc 0 で、WARN・SKIP・ERROR の行が無いこと。SKIP が出たら、その検査を `not run` として理由と一緒に報告する。
- 日本語で書く（README「表記」節）。
- Task 1 の Step 2 と Step 5 で結果が Expected と違ったら（直す前なのに通る、直した後に落ちる、直した後に別の検査で止まる、など）、先へ進まずに止まって jj1xgo に報告する。
- commit: この計画の承認を、計画に書いた commit（設計の追記、計画と計画レビューの資料の保存、Task 1 Step 6、Task 2 Step 3 のレビューの直し）の確認とする（c3c の `.claude/AGENTS.md` の「確認なしに自動コミットしない」）。push は別に jj1xgo に確かめる。
- 計画の置き場: 承認の後、この計画を `docs/superpowers/plans/2026-12-16-overlap-newline-315.md` に、計画レビューの版と生の出力を `docs/superpowers/plans/2026-12-16-overlap-newline-315/` に写し（ホストの絶対パス・認定の印・session ID を外す）、ブランチに commit する（c3c の `.claude/AGENTS.md`）。
- subagent-driven-development で実装するときは、Task 2 の Step 2 以降（レビュー、記録、push、PR、handover）はコントローラが行い、実装担当のサブエージェントに渡さず、外したことを台帳に Ruling で書く（グローバル指示）。

## Review Focus

- 改行を保った `RUN_DIR` が下流で使えるか: `RUN_DIR` は compose ファイル・`.build-context`・同梱のヘルパー（`project-images.py` など）の置き場の基点。末尾が改行の置き場で本起動まで届くことを R7 で見る。届かなければ（ヘルパーが改行を断るなど）Step 5 の想定外として止まって報告する（今は改行の無い同名の置き場を黙って使っている）。
- 名前の途中に改行がある `CLAUDE_CONFIG_DIR`（今は通る）: 直した後は断る（R4c）。`--check` でも失敗する（R4 の `--check`）。
- `<基点>/.claude` が symlink で、その先の名前に改行があるとき: 基点の制御文字の拒否は基点だけを見るので、こちらは止めずに比べ方だけが正しくなる（R1・R1b・R3）。compose の bind source の綴り（`${CLAUDE_CONFIG_DIR}/.claude`）に改行は入らない。
- 改行の無い値: 今までどおり（WARNING・つなぐ先が変わらない）。既存の `run_config_ro_launcher_tests`・`run_codex_dir_launcher_tests`・`run_instruction_mount_launcher_tests`・`EntryResolutionTests` が通ることと、R1b・R2・R3 の対照で見る。
- 7 か所以外に `$(cd … && pwd -P)`・`$(… pwd)` の形が残っていないか: PR 前レビューで確かめる項目にする（計画者が `grep -n 'pwd -P)\|pwd)' c3c` で見たのは 367・1103・1155・1735・1835・1842・2092 行目の 7 か所と、`RUN_DIR` の前段の `dirname` の 2 か所〈`resolve_launcher_path()` の中と 366 行目〉。`$(dirname …)`・`$(readlink …)`・`$(realpath …)` のほかの受けも見る）。

---

### Task 1: 7 か所の末尾の改行（#315）

**Files:**
- Modify: `c3c`（351〜372 行目 `resolve_launcher_path()` と `RUN_DIR` の決め方〈`dirname` の 2 か所と `pwd -P`〉、1103・1155 行目 `guard_codex_dir()`、1713〜1736 行目 `resolve_claude_config_base()` とその上の注釈、1747〜1752 行目 `prepare_claude_config_ro()` の rc の分岐、1835・1842 行目 `~/.claude` の保護の重なり、2092 行目 `guard_agents_dir()`）
- Modify: `test-build.sh`（新しい関数 `run_resolve_newline_launcher_tests` と、`run_launcher_tests` の呼び出し列〈`run_ledger_newline_launcher_tests` の直後〉）
- Modify: `tests/test_c3c_launch.py`（`EntryResolutionTests` に 1 つ）
- Modify: `README.md`（200 行目 `CLAUDE_CONFIG_DIR`、212 行目 `CODEX_DIR`、「変更後の確認」節の `run_ledger_newline_launcher_tests` の説明の後）、`docs/development-invariants.md`（67・76 行目）
- Modify: `docs/superpowers/specs/2026-12-16-overlap-newline-315-design.md`（Step 0 の追記）

**Interfaces:**
- Produces（`c3c`）: `resolve_claude_config_base()` の rc 5（基点の実体の名前に制御文字。`CLAUDE_CONFIG_BASE_REAL` は空）。
- Produces（`test-build.sh`）: `run_resolve_newline_launcher_tests()`（引数なし）。`launcher_sandbox_init` で隔離し、最後に `launcher_sandbox_cleanup`。検証式は既存と同じく `bash -c '…' _ <位置引数>` の形で、上に `# shellcheck disable=SC2016`。

- [ ] **Step 0: 設計への追記と、直す前の控え**

設計の表の 6 の行の「落ちた値の使い道」と「再現」を次に直す: 論理的な解決の先の末尾の改行を落とすと、改行の無い同名の実体と同じに見えて、v21 との行き先の違いの WARNING を出さない（見逃し。5 で実体の制御文字を止めるので、実体の側に改行は残らない）。表の 7 の行に、`RUN_DIR` の前段の `dirname` の受け 2 か所（`resolve_launcher_path()` の相対リンクの枝と、本文の `launcher_dir`）も同じく末尾の改行を落とすので一緒に直すことを足す。設計の末尾に「## 承認の後の追記」を足し、この 2 つが Claude Opus 5.5 の計画づくりでの訂正・追加で、jj1xgo の決定ではないことを書く。`git add -- <設計> && git commit -m "docs: #315 の設計の 6 の行を直す" -- <設計>`。

直す前の `./lint.sh` と `./test-build.sh --launcher-only` を回し、rc、WARN・SKIP の行、`[FAIL]` の行の一覧（`grep -F '[FAIL]'`）を控える（Step 2・5 で元からの失敗と区別する）。

- [ ] **Step 1: 試験を書く**

`run_resolve_newline_launcher_tests()` に次を書く。`NL=$'\n'` を関数の頭で決める。各ケースの後に `printf '%s\n' "$out" >> "$LOG_FILE"`。WARNING の有無を見るケースは `run_launcher_check` で回し、ガードに届いた印（下の「印」）を必ず併せて見る（手前で止まって WARNING が無いのを通さないため）。`check` の文言は逐語:

- R1 `~/.claude` 側の見逃し: `mkdir -p "$root/b$NL/x" "$root/cfg1"; ln -s "$root/b$NL/x" "$root/cfg1/.claude"; printf '{}\n' > "$root/cfg1/.claude.json"`。`run_launcher_check CLAUDE_CONFIG_DIR="$root/cfg1" EXTRA_MOUNT="$root/b$NL"`。
  - `check "~/.claude の実体が末尾改行のディレクトリの下なら重なりを警告する（#315）"`: 出力に `読み取り専用保護はこの経路には効きません` を含む。
- R1b `~/.claude` 側の誤り: `mkdir -p "$root/b2/x" "$root/b2$NL" "$root/cfg1b"; ln -s "$root/b2/x" "$root/cfg1b/.claude"; printf '{}\n' > "$root/cfg1b/.claude.json"`。`run_launcher_check CLAUDE_CONFIG_DIR="$root/cfg1b" EXTRA_MOUNT="$root/b2$NL"`。
  - `check "末尾改行のディレクトリを改行の無い同名として ~/.claude と重ねない（#315）"`: 印 `[INFO] ~/.claude 読み取り専用保護: 13 項目（基点 ` と `/cfg1b/.claude）` を含み（基点は実体のパスなので `$root` を書かない）、`読み取り専用保護はこの経路には効きません` を含まない。
  - 対照 `run_launcher_check CLAUDE_CONFIG_DIR="$root/cfg1b" EXTRA_MOUNT="$root/b2"`、`check "対照: 改行の無い同名は ~/.claude と重なりを警告する（#315）"`: `読み取り専用保護はこの経路には効きません` を含む。
- R2 `AGENTS_DIR` 側の誤り: `mkdir -p "$root/ag" "$root/ag$NL"; ln -s "$root/ag$NL" "$root/agl"`。値 `"$root/ag$NL"`（綴りに改行）と `"$root/agl"`（symlink の先の実体だけが改行で終わる）のそれぞれで `run_launcher_check AGENTS_DIR="$root/ag" EXTRA_MOUNT="<値>"`。
  - `check "末尾改行のディレクトリを改行の無い同名として AGENTS_DIR と重ねない: <値の最後の成分を printf %q>（#315）"`: 印 `[OK]   AGENTS_DIR: ` と `/ag -> /home/node/.agents (ro)` を含み（実体のパスなので `$root` を書かない）、`WARNING: AGENTS_DIR=` を含まない。
  - 対照 `run_launcher_check AGENTS_DIR="$root/ag" EXTRA_MOUNT="$root"`、`check "対照: AGENTS_DIR を含む rw マウントは警告する（#315）"`: `WARNING: AGENTS_DIR=` を含む。
- R3 保護する側の実体（`cfg_real`）: `mkdir -p "$root/t3$NL" "$root/t3" "$root/cfg3"; ln -s "$root/t3$NL" "$root/cfg3/.claude"; printf '{}\n' > "$root/cfg3/.claude.json"`。`run_launcher_check CLAUDE_CONFIG_DIR="$root/cfg3" EXTRA_MOUNT="$root/t3"`。
  - `check "~/.claude の実体の末尾の改行を落として改行の無い同名と重ねない（#315）"`: 印 `[INFO] ~/.claude 読み取り専用保護: 13 項目（基点 ` と `/cfg3/.claude）` を含み、`読み取り専用保護はこの経路には効きません` を含まない。
- R4 `CLAUDE_CONFIG_DIR` の制御文字: `mkdir -p "$root/c$NL/.claude" "$root/c" "$root/m$NL/y/.claude"; printf '{}\n' | tee "$root/c$NL/.claude.json" "$root/c/.claude.json" "$root/m$NL/y/.claude.json" >/dev/null; ln -s "$root/c$NL" "$root/cl"`。値 `"$root/c$NL"`（a: 末尾）、`"$root/cl"`（b: symlink の先）、`"$root/m$NL/y"`（c: 途中）のそれぞれで:
  - `run_launcher CLAUDE_CONFIG_DIR="<値>"`、`check "実体の名前に制御文字がある CLAUDE_CONFIG_DIR を止める: <a|b|c>（#315）"`: rc が 0 でない、出力に `CLAUDE_CONFIG_DIR=` と `の実体の名前に制御文字が含まれます` を含む、`$root/compose-env` が無い、`$root/c/.claude` が無い。
  - `run_launcher_check CLAUDE_CONFIG_DIR="<値>"`、`check "--check も制御文字がある CLAUDE_CONFIG_DIR を FAIL にする: <a|b|c>（#315）"`: rc が 0 でない、`の実体の名前に制御文字が含まれます` と `結果: FAIL` を含む。
- R5 `CODEX_DIR` の制御文字: `mkdir -m 700 -p "$root/cx$NL" "$root/cx"`。`run_launcher CODEX_DIR="$root/cx$NL"`。
  - `check "実体の名前に制御文字がある CODEX_DIR を止める（#315）"`: rc が 0 でない、出力に `CODEX_DIR=` と `の実体の名前に制御文字が含まれます` を含む、`$root/compose-env` が無い。
  - `run_launcher_check CODEX_DIR="$root/cx$NL"`、`check "--check も制御文字がある CODEX_DIR を FAIL にする（#315）"`: rc が 0 でない、`の実体の名前に制御文字が含まれます` と `結果: FAIL` を含む。
- R6 `CODEX_DIR` の論理的な解決の先: `mkdir -m 700 -p "$root/p$NL" "$root/p/z"; ln -s "$root/p/z" "$root/p$NL/lnk"`。`run_launcher_check CODEX_DIR="$root/p$NL/lnk/.."`（実体は `$root/p`、v21 の論理的な先は `$root/p⏎`）。
  - `check "CODEX_DIR の v21 の行き先が末尾改行の同名なら違いを警告する（#315）"`: 出力に `の symlink の後の .. は、v22 から` を含む。
- `tests/test_c3c_launch.py` の `EntryResolutionTests` に `test_launcher_dir_keeps_trailing_newline` を足す: `nl_runner = self.root / 'runner\n'` を作り `copy_tree_keeping_symlinks(REPO, nl_runner)`（改行の無い同名の `self.runner` は setUp にある）。`result = self.run_entry(nl_runner / 'c3c', str(self.proj))`。rc 0、`(run,) = self.main_runs()`、`run['env']['C3C_DIR'] == str(nl_runner)`、`str(nl_runner / 'compose.yml') in run['args']`、`str(self.runner / 'compose.yml') not in run['args']`。注釈に #315 と「置き場の末尾の改行を落として改行の無い同名の置き場のファイルを使わない」。
- 同じクラスに `test_relative_symlink_in_directory_with_trailing_newline` を足す: `link = self.root / 'lb\n' / 'c3c'`、`link.parent.mkdir()`、`link.symlink_to(Path('..') / 'runner' / 'c3c')`（改行の無い `self.root / 'lb'` は作らない）。`self.assert_run_dir(self.run_entry(link, str(self.proj), cwd=self.root))`。注釈に #315 と「相対リンクの親の末尾の改行を落とさない」。

- [ ] **Step 2: 直す前に落ちることを確かめる**

Run: `git rev-parse --short HEAD`（控える）、`./test-build.sh --launcher-only; echo rc=$?`
Expected: rc が非 0。新しい `check` のうち次が `[FAIL]` になり、それ以外の `[FAIL]` は Step 0 の控えと同じ（増えない）。
- R1（WARNING が無い）、R1b（WARNING が出る）、R2 の 2 つ（WARNING が出る）、R3（WARNING が出る）
- R4 の a・b・c の通常起動（rc 0 で compose に進む。a・b は `$root/c/.claude` ができる）と `--check`（a・b・c とも rc 0 か、別の理由の FAIL で文言が無い）
- R5 の 2 つ（制御文字の文言が無い）
- R6（WARNING が無い）
- Python の `test_launcher_dir_keeps_trailing_newline`（`C3C_DIR` が `self.runner`）と `test_relative_symlink_in_directory_with_trailing_newline`（rc 1、`起動スクリプトの実体を解決できません`。`lb` が無いので `lb/../runner/c3c` が通常のファイルにならない）

R1b・R2・R3 の対照は直す前も通る。ログ（`.claude/test-results/` の最新）で各 FAIL の理由が上と合うことを見る。

- [ ] **Step 3: `c3c` を直す**

- 1835・1842・2092・1155 行目: 番兵の形にする（Global Constraints）。
- `RUN_DIR`（`dirname` は失敗と空の出力を止める今の判定〈#299〉を保つ）:
  - `resolve_launcher_path()` の相対リンクの枝: `dir=$(dirname -- "$target" && printf .) || return 1`、`[[ "$dir" == ?*$'\n.' ]] || return 1`、`target="${dir%$'\n.'}/$link"`（`dir` は `local` に足す）。
  - 本文の `if` の連なりを次にする（`[[ … != ?*$'\n.' ]]` が今の `[[ -z "$launcher_dir" ]]` の代わりで、空の出力は `.` だけになるので止まる）: `! launcher_dir=$(dirname -- "$launcher_path" && printf .) || [[ "$launcher_dir" != ?*$'\n.' ]]`、`! RUN_DIR=$(CDPATH='' cd -P -- "${launcher_dir%$'\n.'}/." >/dev/null 2>&1 && pwd -P && printf .)`。`fi` の後（`readonly` の前）に `RUN_DIR=${RUN_DIR%$'\n.'}`。上の注釈（337〜345 行目）に #315 を 1 行足す。
  - `resolve_launcher_path()` の最後の `printf '%s\n' "$target"` を受ける `$(…)` と `readlink` の受けは変えない（どちらも末尾はファイル名で、置き場は c3c の配布物の `c3c`）。
- `resolve_claude_config_base()`: 1735 行目を番兵の形にし、外した後に `[[ "$base" =~ [[:cntrl:]] ]] && return 5` を置いてから `CLAUDE_CONFIG_BASE_REAL="$base"`。
- `prepare_claude_config_ro()` の `case "$resolve_rc"` に `5) guard_fail "<CLAUDE_CONFIG_DIR のエラーの文>" || return 1 ;;` を `*)` の前に足す。
- `guard_codex_dir()`: 1103 行目を番兵の形にし、`//*` を外すループの直後（`-ef` の検査の前）で `[[ "$codex_dir_real" =~ [[:cntrl:]] ]]` なら `guard_fail "<CODEX_DIR のエラーの文>" || return 1`。
- 各箇所の注釈に「末尾の改行を落とさない（#315）」を 1 行足す（既存の #112・#308 の注釈と同じ書き方）。

- [ ] **Step 4: 文書を直す**

- README 200 行目（`CLAUDE_CONFIG_DIR`）と 212 行目（`CODEX_DIR`）に、204 行目の `AGENTS_DIR` と同じ書き方で「実体の名前に制御文字（末尾の改行を含む）があれば起動と `--check` で拒否する（#315）」を足す。`CLAUDE_CONFIG_DIR` は「symlink はカーネルと同じ物理解決で実体にする」も併せて書く（今の作りの説明）。
- README「変更後の確認」節の `run_ledger_newline_launcher_tests` の説明の後に `run_resolve_newline_launcher_tests`（実体の名前の末尾の改行を落とさないこと、重なりの WARNING、`CLAUDE_CONFIG_DIR`・`CODEX_DIR` の制御文字の拒否）を足す。
- 不変条件 76 行目の「論理 `cd` の後の `pwd -P`」に「（出力に番兵を付けて末尾の改行を落とさない。実体の名前に制御文字があれば rc 5 で、`prepare_claude_config_ro()` が `guard_fail`。#315）」を足す。67 行目の「`cd -P`（カーネルと同じ物理解決）で rw の source を先に決め」の後に「（末尾の改行を落とさず、実体の名前の制御文字は `guard_fail`。#315）」を足す。

- [ ] **Step 5: 通ることを確かめる**

Run: `./test-build.sh --launcher-only; echo rc=$?` と `./lint.sh; echo rc=$?` と `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py'`
Expected: どれも rc 0。`--launcher-only` は `[FAIL]` が 0 で、新しい `check` がすべて `[PASS]`、`test_c3c_launch.py` の新しい試験も通る。`lint.sh` は WARN・SKIP・ERROR の行が無い（Step 0 の控えと比べる）。`grep -n '#315' README.md docs/development-invariants.md` が README の 200・212 行目付近と不変条件の 67・76 行目に当たる。

- [ ] **Step 6: commit**

```bash
git add -- c3c test-build.sh tests/test_c3c_launch.py README.md docs/development-invariants.md
git commit -m "fix: #315 実体の解決で名前の末尾の改行を落とさない" -- c3c test-build.sh tests/test_c3c_launch.py README.md docs/development-invariants.md
```

### Task 2: 実装完了時の二重レビュー、PR

**Files:** なし（レビューの直しがあれば Task 1 の Files）

- [ ] **Step 1: 全体の検証と控え**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

`./test-build.sh --launcher-only` と `./lint.sh` を回し直して rc 0 を控える（Task 1 Step 5 の後に変更が無ければ繰り返さない）。`git rev-parse HEAD` を控える。走らなかった検査（実 Podman での起動、`./test-build.sh` の全体）を `not run` と理由（改行を含む名前の設定ディレクトリで実際に起動する場面が無く、断る側に倒した・全体はビルドが要るが今回の変更はビルドに触れない）とともに控える。

- [ ] **Step 2: PR 前の二重レビュー（区分が境界のため）**

Claude 側は `claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）、Codex 側は `codex-review` skill（`~/.agents/skills/codex-review/SKILL.md`。`--provider openai -m gpt-6.2-sol`）で、基点 b6bf9e2 から Step 1 で控えた SHA までの差分を見てもらう。起動の順は Claude → Codex で続けて background で起動する。依頼文に Review Focus の 5 つを入れる。

- [ ] **Step 3: レビューの受け取りと直し**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

Critical・Important を直し（Task 1 の Step 3〜5 と同じ確かめ）、`fix: #315 の PR 前レビューの指摘を直す（…）` で commit し、指摘を出したレビュアーに確認限定巡を頼む。初回で Critical・Important の当否を付ける（`review-data` の SKILL.md）。

- [ ] **Step 4: 記録**

PR 前レビューの初回の結果を `~/.agents/skills/review-data/SKILL.md` の手順で表に書き、台帳 `~/obsidian-vault/knowledge/モデル別の実績-本運用-2026-12.md` に所要（秒）・巡数・有効な指摘・見落としを事実だけ書く（グローバル指示「モデルと実装者の使い分け」）。

- [ ] **Step 5: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion
**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch

確認限定巡を終えた HEAD で検証の結果が成り立つことを確かめる（Step 3 で変わっていなければ Step 1 の控えを使う）。「push して PR を作る」選択肢を名前で選ぶ。push の前に jj1xgo に確かめる。PR 本文に、変更の要約（7 か所と案 B）、Task 1 Step 2 の直す前の失敗（SHA 付き）、検証の結果、`not run`、範囲の外（設計の「やらないこと」）、二重レビューの判定と未対応の Minor を書き、`Closes #315` を入れ、末尾に `— <実効モデル名> (c3c)` の署名を書く。Claude と Codex のレビューの全文を PR コメントに投稿する（ホストの絶対パスを外す）。

- [ ] **Step 6: 完了の報告とタグの判断**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

完了の報告の前に、初回のレビューで未確認の当否を 1 回見直す（`review-data` の SKILL.md）。名前の途中に改行がある `CLAUDE_CONFIG_DIR` を断るようになるので、README「バージョニング」節で番号を判定し（見込みは PATCH）、マージの後にタグを提案するかを根拠と一緒に報告に書く（root `AGENTS.md`。タグは承認後に作る）。handover を書き、PR 後の二重レビューは作成に関わっていない対話セッションに渡す。

## Verification

- Task 1 Step 2 で、直す前に Expected の `check` と Python の試験が Expected の理由で落ち、ほかの `[FAIL]` が Step 0 の控えから増えないこと（基点 b6bf9e2 の `c3c`）。
- `./test-build.sh --launcher-only` と `./lint.sh` が rc 0、`[FAIL]` 0、WARN・SKIP 無し。
- 既存の `run_config_ro_launcher_tests`・`run_codex_dir_launcher_tests`・`run_instruction_mount_launcher_tests`・`run_home_mount_launcher_tests`・`tests/test_c3c_launch.py` が通ること（回帰）。

区分: 境界（`CLAUDE_CONFIG_DIR`・`CODEX_DIR` の rw の bind source と、`RUN_DIR`〈compose ファイルの置き場〉の決め方を変え、`CLAUDE_CONFIG_DIR` は読み取り専用の保護の基点のため。計画・PR 前・PR 後の 3 段で二重レビュー）
推奨実装: Opus（判定順の 1〜5 には当たらず 6 の既定は Sonnet だが、セキュリティ境界〈守りの基点と rw マウントの source〉を含むので Opus を推す条件に当たる。Codex は c3c では専らレビュアー〈2026-11-06 jj1xgo の方針〉。Sonnet を選ばないのは、Step 2・5 の想定外〈`RUN_DIR` の下流など〉で止まる判断が要るため）。実行方法は executing-plans（Task が 2 つで依存が直列、1 セッションに収まる）。

## 計画レビューの記録

- Self-Review: `RUN_DIR` の前段の `dirname` の受け 2 か所の抜けを足した（Task 1 の Files・Step 0・Step 3、Python の試験 1 つ）。試験の印から実体のパスの `$root` を外した（試験用の root が symlink の下でも一致させるため）。仕様の網羅（設計の決めたこと 1〜3 と表の 1〜7 にそれぞれ Step）、仮置き、名前（`run_resolve_newline_launcher_tests`・エラーの文・試験名）、スキルの指定（TDD・verification-before-completion・receiving-code-review・finishing-a-development-branch）を確かめた
- 照合: ホストの Sol は認定のキーと一致（機械名、codex-cli 0.178.0、ハッシュ 6 つ、model、codex_home、起動の経路。後に同じキーの開始の行も補記の行も無い）。Astra は codex-cli が 0.178.0 に上がって照合が外れたので、jj1xgo に確かめて 1 回認定し直したが、canary.py rc 2 unexpected_command（sandbox テストは pass=90 fail=0）で判定: 使えない
- Codex（gpt-6.3-astra）: not run（理由: 認定し直しの canary.py rc 2 unexpected_command。走らせ直さず、Claude と Sol で進める。事後レビューは求めない）
