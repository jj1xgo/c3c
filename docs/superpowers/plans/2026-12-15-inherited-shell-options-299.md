# 親から受け継いだ bash の設定を c3c の冒頭で切る（#299）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

親のシェルが `SHELLOPTS`・`BASHOPTS` を export していると、c3c（bash）はその設定を受け継ぐ。`noclobber` を受け継ぐと、`.claude` か `.mcp.json` を持つプロジェクトの起動が止まる（#299）。2026-12-15 に bash 5.3.15 の全項目を 1 つずつ受け継がせて起動の試験を走らせ、ほかに `noglob`・`keyword`・`monitor`・`physical`・`nocasematch`・`failglob` でも動きが変わることを確かめた。jj1xgo が 2026-12-15 に、方式「A. 冒頭で、既定で切れている設定をまとめて切る」を選び、設計を承認した。

計画レビューの後、jj1xgo が 2026-12-15 に設計の 2 点を改めた（AskUserQuestion で選んだ）:
- **CDPATH**: プロジェクトのディレクトリの解決（起動・`--clean`・`--check`）は、README 98 行目が前提にする今の動き（シェルの `cd` と同じく `CDPATH` を探す）のまま残す。c3c 自身の置き場所の解決（`RUN_DIR`、`c3c` 347 行目）だけ `CDPATH` を断つ（`docs/development-invariants.md` 37 行目の「実ファイルの親を基点にする」に反するため。Astra が見つけた）。
- **BASHOPTS**: 親が export した `BASHOPTS` の export を、`SHELLOPTS`（#291）と同じく外し、子に渡さない。

**Goal:** 親が `SHELLOPTS`・`BASHOPTS` を export していても、設計の「切らない設定」を除いて、c3c の動きと子に渡る環境を、それらを export していない起動と同じにする。親が `CDPATH` を export していても、c3c の置き場所（`RUN_DIR`）が実ファイルの親になる。

**Architecture:** `c3c` の冒頭（`export -n SHELLOPTS` の直後）に、`export -n BASHOPTS` と、`set +o …`・`shopt -u …` の 2 つの文を置く。`RUN_DIR` を決める `cd` に `CDPATH=''` を付ける。試験は、一覧が実行中の bash の既定と合うかを見るものと、受け継いだ起動が普段の起動と同じ呼び出しになるかを見るものの 2 種類にする。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、Python unittest（`tests/test_c3c_launch.py`・`tests/test_claude_project_launch.py`）。

**Spec:** `docs/superpowers/specs/2026-12-15-inherited-shell-options-299-design.md`（ブランチ `worktree-shellopts-299` の 9b3a39f。上の 2 点は承認の後の最初の作業で設計にも書き足す）

**設計から足した点（計画者の判断）:**
- CI は `ubuntu-24.04`（bash 5.2）で走り、bash 5.2 には `array_expand_once`・`bash_source_fullpath` などの 5.3 の項目が無い。`shopt -u` は知らない名前があってもほかの名前は切るが、rc 1 と「無効なシェルオプション名」を返す（bash 5.3.15 で実測）。そのままでは `set -e` の下で毎回の起動が止まるので、`shopt -u` の文は `2>/dev/null || true` で終える（知らない名前は受け継ぎようがない）。一覧の一致の試験も、実行中の bash が知らない名前を許す。
- `SHELLOPTS` に `privileged` があると、bash は `BASHOPTS` を読まない（bash 5.3.15 で実測。`SHELLOPTS=privileged BASHOPTS=nocasematch` で `nocasematch` は off）。まとめて受け継がせる試験では、`SHELLOPTS` の組と `BASHOPTS` の組を分け、`SHELLOPTS` の組から `privileged` を外す。

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/shellopts-299`（c3c の checkout からの相対。ブランチ `worktree-shellopts-299`、基点 9592285。以下 `<worktree>`）。保守者が普段使う checkout は切り替えない（ほかのプロジェクトの起動にも使うため）。
- `c3c` を変える前に、`docs/development-invariants.md` の 18 行目（#291）、19 行目（#292）、37 行目（起動の基点）の項を読む（root `AGENTS.md`）。
- c3c に置く文（逐語。`export -n SHELLOPTS`〈20 行目〉の直後、内部の変数の名前の `export -n \` の注記より前に、この順で置き、上に理由の注記を書く）:
  - `export -n BASHOPTS`
  - `set +o emacs +o errtrace +o functrace +o histexpand +o history +o keyword +o monitor +o noclobber +o noglob +o nolog +o notify +o physical +o privileged +o vi`
  - `shopt -u array_expand_once assoc_expand_once autocd bash_source_fullpath cdable_vars cdspell checkhash checkjobs direxpand dirspell dotglob execfail expand_aliases extdebug extglob failglob globstar gnu_errfmt histappend histreedit histverify huponexit inherit_errexit lastpipe lithist localvar_inherit localvar_unset mailwarn no_empty_cmd_completion nocaseglob nocasematch noexpand_translation nullglob progcomp_alias shift_verbose varredir_close xpg_echo 2>/dev/null || true`
- 切らない設定（設計のとおり。試験の定数 `KEPT_SET`・`KEPT_SHOPT` にもこのまま書く）: `set -o` の `allexport`・`errexit`・`nounset`・`pipefail`・`xtrace`・`verbose`・`posix`・`ignoreeof`・`noexec`・`onecmd`。`shopt` の `compat31`・`compat32`・`compat40`・`compat41`・`compat42`・`compat43`・`compat44`・`login_shell`・`restricted_shell`。既定で入っている項目は扱わない。
- `RUN_DIR` の `cd`（`c3c` 347 行目）だけに `CDPATH=''` を付ける。`resolve_project_directory()`（539 行目）・`check_one_project()`（3223 行目）・`run_check_mode()`（3520 行目）の `cd` は変えない（jj1xgo の決定）。
- #298 の `>|`（`c3c` の 2 か所）は変えない。
- 範囲の外: `BASH_ENV`、export された関数、`GLOBIGNORE`、プロジェクトのディレクトリの解決での `CDPATH`、コンテナの中のスクリプト、`lint.sh`・`test-build.sh`。
- 試験の単独の実行は `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル>' -k <語> -v` の形にする（`tests/` に `__init__.py` が無いため）。`-v` の出力で `skipped` が無いことも見る（信号の試験は試験のプロセスが信号を無視していると、承認の記録の試験は `jq` が無いと skip する）。skip は `not run` として理由と一緒に報告する。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す。このホストで回すので、Expected は rc 0 で、`WARN`・`WARNING`・`SKIP`・`ERROR` の行が無いこと。Compose の検査か ruff を飛ばした `WARNING:` の行が出たら、その検査を `not run` として理由と一緒に報告する。
- 日本語で書く（README「表記」節）。
- 公開の点検: 公開の場所（`docs/superpowers/`、PR の本文とコメント）に書く・写すものは、どれも、書く前に 2 つを行う。(1) `grep -nE '/home/|/tmp/|/root/|~/|tsu|aka|jj1xgo@'` で、ホストの絶対パス（一時ファイルの置き場を含む）、ホーム相対の個人の配置、機械名、メールアドレスを探し、当たったものを `<worktree>`・`<一時ファイル>` などに置き換える。(2) grep は決まった文字列しか拾わないので、写すものを全文読み、ほかの個人の環境の情報（別の形のパス、セッションの中身の写しなど）が無いことを確かめる。承認者の名前 jj1xgo と、リポジトリの中の相対パスはよい。置き換えきれなければ写さない。
- 直す前の失敗の確かめ（各 Task の Step 2）の結果が Expected と違ったら、先へ進まずに止まって jj1xgo に報告する。
- commit: この計画の承認を、計画に書いた commit（計画・設計の追記・計画レビューの資料の保存、Task 1・2 の最後の Step、Task 3 Step 3 のレビューの直し）の確認とする（c3c の `.claude/AGENTS.md`）。push は別に jj1xgo に確かめる。
- 計画の置き場: 承認の後、この計画を `docs/superpowers/plans/2026-12-15-inherited-shell-options-299.md` に、計画レビューの版と生の出力を `docs/superpowers/plans/2026-12-15-inherited-shell-options-299/` に写し（公開の点検をする）、設計に上の 2 点を書き足して、ブランチに commit する。
- subagent-driven-development で実装するときは、Task 3 の Step 2 以降（実機、レビュー、push、PR、handover）はコントローラが行い、実装担当のサブエージェントに渡さず、外したことを台帳に Ruling で書く（グローバル指示）。

## Review Focus

- **bash 5.2（CI）**: 5.3 の項目の名前を知らない bash でも、起動が止まらず、stderr に `shopt` の行が出ない。→ Task 1 の動きの試験で、受け継いだ起動の stderr に `shopt` が無いことを確かめ、CI（ubuntu-24.04）でその試験が通ることを Task 3 Step 6 で確かめる。一覧の一致の試験は、実行中の bash が知らない名前を許す。
- **`bash -x c3c` で調べられる**: `xtrace` を受け継いだ起動では、冒頭より後の行も trace に出る。→ Task 1 の `test_inherited_xtrace_still_traces`。
- **symlink のパスで起動する人**: `physical` を受け継いでも、普段と同じプロジェクト名で起動する。→ Task 1 の動きの試験の `physical` の組（`link`）。
- **`SECRETS_DIR` が空の人**: `failglob` を受け継いでも起動が止まらない。→ Task 1 の動きの試験で、両方の起動に空の `SECRETS_DIR` を与える。
- **`--bypass` の ID の検査**: `nocasematch` を受け継いでも、大文字の ID を断る。→ Task 1 の `test_bypass_id_check_ignores_inherited_nocasematch`。

---

### Task 1: 冒頭で、既定で切れている設定を切り、BASHOPTS の export を外す

**Files:**
- Modify: `c3c`（冒頭。`export -n SHELLOPTS`〈20 行目〉の直後）
- Modify: `tests/test_c3c_launch.py`（新しいクラス `InheritedShellOptionListTests`、`MainRunNameTests`、`ClaudeBypassTests`、`test_inherited_shell_options_add_no_exports` の注記〈1611〜1612 行目〉）
- Modify: `tests/test_claude_project_launch.py`（`test_ledger_rewrite_survives_group_signal`〈976 行目〉、`test_mcp_record_written_when_noclobber_is_inherited`〈721 行目〉）
- Modify: `docs/development-invariants.md`（19 行目の #292 の項の位置の記述を直し、その後に #299 の項を足す）、`README.md`（196 行目の段落）

**Interfaces:**
- Consumes: `MainRunNameTests.test_parent_exports_of_internal_names_do_not_reach_children` の中の `save`・`restore`・`launch`・`values`（1625〜1655 行目）。
- Produces（すべて `tests/test_c3c_launch.py`）:
  - `KEPT_SET`・`KEPT_SHOPT`（モジュールの定数。Global Constraints の切らない設定）。
  - `bash_option_defaults() -> tuple[set[str], set[str], set[str], set[str]]`: `env -i PATH=<PATH> bash --norc --noprofile -c 'set +o; shopt -p'` の出力から、`set` の既定で切れている項目、`set` の全項目、`shopt` の既定で切れている項目、`shopt` の全項目を返す。
  - `expected_reset_lists() -> tuple[list[str], list[str]]`: `bash_option_defaults()` から `KEPT_SET`・`KEPT_SHOPT` を除いた、切るべき `set` と `shopt` の項目（ABC 順）。動きの試験の入力はこれから作り、c3c の本文から作らない（直す前の c3c でも同じ入力になる）。
  - `c3c_reset_lists() -> tuple[list[str], list[str]]`: c3c の本文から、行頭が `set +o ` の文の項目と、行頭が `shopt -u ` の文の項目（`2>/dev/null` より前）を取り出す。一覧の一致の試験だけで使う。
  - `MainRunNameTests.launch_values(self, call) -> dict`: 今の内側の `values` を method にしたもの。
  - `MainRunNameTests.run_launch_pair(self, args, state, gate, env_extra) -> tuple[plain_result, plain_calls, other_result, other_calls]`: 今の内側の `save`・`restore`・`launch` を method にしたもの。普段の起動と `env_extra` を足した起動を同じ状態から走らせ、2 回目の起動の後にも `restore()` して、組の前の状態に戻す（`finally` で。組の順に結果が左右されないため）。#292 の試験もこれを使う形に直す。#292 の試験が普段の起動の直後に `self.preflight_calls()` で数えている所は、`plain_calls` から同じ条件で数える（確かめる内容は変えない）。

- [ ] **Step 1: 試験を書く**

`tests/test_c3c_launch.py`:

- `InheritedShellOptionListTests(unittest.TestCase).test_reset_lists_match_default_off_options`: `set_off, set_all, shopt_off, shopt_all = bash_option_defaults()`、`set_list, shopt_list = c3c_reset_lists()` で、
  - `set(set_list) == set_off - KEPT_SET`
  - `set(shopt_list) & shopt_all == shopt_off - KEPT_SHOPT`（実行中の bash が知る名前について、ちょうど一致。切らない項目や既定で入っている項目が紛れたら落ちる）
  - `set(shopt_list) - shopt_all` は許す（bash 5.2 の CI で 5.3 の名前を許すため）
  - `len(set_list) == len(set(set_list))`、`len(shopt_list) == len(set(shopt_list))`
- `MainRunNameTests.test_inherited_shell_options_do_not_change_launches`: 準備として、`.c3c/env` に `SECRETS_DIR=<self.root / 'secrets'>` を足し（`kept` の外。中身の無い 700 のディレクトリ）、`self.root / 'plink'` → `proj` の symlink を作る。組（`label`, `args`, `state`, `gate`）は次の 3 つ:
  - `-b`: `('-b', str(self.proj))`、`{'image_exists': True}`、`gate=False`
  - `link`: `(str(self.root / 'plink'),)`、`{'image_exists': True, 'left_by_run': True}`、`gate=False`
  - `launch`: `(str(self.proj),)`、`{'image_exists': True, 'left_by_run': True}`、`gate=True`

  受け継がせる設定（`subTest(inherited=…)`）と、走らせる組は次のとおり（`set_items, shopt_items = expected_reset_lists()`、`shopt_known` は `shopt_items` のうち実行中の bash が知る名前）:

  | inherited | env_extra | 組 |
  |---|---|---|
  | `noclobber` | `{'SHELLOPTS': 'noclobber'}` | `launch` |
  | `noglob` | `{'SHELLOPTS': 'noglob'}` | `-b`（実装中に `launch` に替えた。下の記録の節の「実装中の逸脱」） |
  | `keyword` | `{'SHELLOPTS': 'keyword'}` | `-b` |
  | `physical` | `{'SHELLOPTS': 'physical'}` | `link` |
  | `failglob` | `{'BASHOPTS': 'failglob'}` | `launch` |
  | `all-set` | `{'SHELLOPTS': ':'.join(n for n in set_items if n != 'privileged')}` | 3 つとも |
  | `all-shopt` | `{'BASHOPTS': ':'.join(shopt_known)}` | 3 つとも |

  `privileged` を外すのは、`SHELLOPTS` に `privileged` があると bash が `BASHOPTS` を読まなくなり、組み合わせの試験の意味が変わるため（単独では、設計の実測で動きを変えなかった）。各組で `run_launch_pair` を呼び、両方の rc が 0、`other_result.stderr` に `shopt` が無いこと、呼び出しの `args` の列・`env_keys` の列・`launch_values` の列が等しいこと（`BASHOPTS` も `SHELLOPTS` も、子には両方とも無い）を確かめる。
- `MainRunNameTests.test_inherited_xtrace_still_traces`: `env_extra={'SHELLOPTS': 'xtrace'}` で `self.run_c3c(self.proj, …)` を走らせ、rc 0 と、stderr に `+ resolve_project_directory ` で始まる行があることを確かめる。
- `ClaudeBypassTests.test_bypass_id_check_ignores_inherited_nocasematch`: `test_bypass_refuses_when_label_read_with_id_differs` の `upper id` の組（`self.state` に `{'image_id': 'AB' * 32}`）を、`env_extra={'BASHOPTS': 'nocasematch'}` で `--bypass` 起動し、rc 1、stderr に `ID と label を読めません`、`self.main_runs() == []`。
- `test_inherited_shell_options_add_no_exports` の 1611〜1612 行目の注記の「BASHOPTS は親が export した名前として両方に残る」を、c3c が `BASHOPTS` の export も外すので両方に無い、という内容に直す（確かめる内容は変えない）。

`tests/test_claude_project_launch.py`:

- `test_ledger_rewrite_survives_group_signal`: 信号の subTest の外側に `for inherited in ({}, {'SHELLOPTS': 'monitor'})` を足し（subTest に `inherited` を入れる）、`env_extra` に `inherited` を合わせる。確かめる内容は変えない。
- `test_mcp_record_written_when_noclobber_is_inherited`: 注釈の「rc は見ない」を消し、`result.returncode == 0` と `len(self.main_runs()) == 1` を足す。

- [ ] **Step 2: 直す前に落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k InheritedShellOptionList -k inherited_shell_options -k inherited_xtrace -k ignores_inherited_nocasematch -k parent_exports_of_internal_names -v`
Expected:
- FAIL（実装中に noglob の組を `launch` に替え、残った `launch.*` で落ちる形にした。記録の節の「実装中の逸脱」）: `test_reset_lists_match_default_off_options`、`test_bypass_id_check_ignores_inherited_nocasematch`、`test_inherited_shell_options_do_not_change_launches` の `noclobber`・`noglob`・`keyword`・`physical`・`failglob`・`all-set` の subTest と、`all-shopt` の subTest（`BASHOPTS` が子に残るため）。
- PASS: `test_inherited_xtrace_still_traces`、`test_inherited_shell_options_add_no_exports`、`test_parent_exports_of_internal_names_do_not_reach_children`（`run_launch_pair` に出しても通る）。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k ledger_rewrite_survives_group_signal -k noclobber_is_inherited -v`
Expected: `inherited={'SHELLOPTS': 'monitor'}` の subTest と、`test_mcp_record_written_when_noclobber_is_inherited` が FAIL。`inherited={}` の subTest は PASS。`skipped` が無い。

- [ ] **Step 3: c3c に 3 つの文を置く**

Global Constraints の逐語の 3 つの文を、`export -n SHELLOPTS` の直後に置く。注記には、受け継いだ設定で c3c の動きと子の環境を変えないこと（#299）、`BASHOPTS` の export を外すのは `SHELLOPTS` と同じ理由であること、切らない設定と理由（設計の「切らない設定」の要約）、`shopt -u` の `2>/dev/null || true` は古い bash が知らない名前のためであること、bash を上げたら `test_reset_lists_match_default_off_options` が一覧の見直しを求めることを書く。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: Step 2 の 2 つのコマンドと、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v`
Expected: すべて PASS、`skipped` なし。

- [ ] **Step 5: 文書を直す**

- `docs/development-invariants.md` の 19 行目（#292）の「`export -n SHELLOPTS` の直後」を、「#299 の文（`export -n BASHOPTS` と、設定を切る 2 つの文）の後、最初の代入より前」に直す。その後に「受け継いだ bash の設定を切る（#299）」の項を足す: 置く位置と順、`BASHOPTS` の export を外すこと（子の環境を、親が `BASHOPTS` を export していない起動と同じにする）、切る一覧の正本は `c3c` の 2 つの文であること、切らない設定とその理由、`shopt -u` を `2>/dev/null || true` で終える理由、`test_reset_lists_match_default_off_options` が実行中の bash の既定との一致を確かめること（#291 の項の「bash を上げたら比べ直す」とは別の項にし、#291 の項から 1 文でこの項を指す）。
- README.md 196 行目の段落: 「`SHELLOPTS` を子に渡さない」に `BASHOPTS` を足し、段落の末尾に次を足す（`#299` へのリンク付き）。起動するシェルが export した `SHELLOPTS`・`BASHOPTS` の設定は、c3c が実行を始められる限り、c3c の中では効かない。例外は、`xtrace`・`verbose`（`bash -x c3c` で調べるため）、`posix`・`ignoreeof`・`compat31`〜`compat44`（切ると、シェル環境で export した `POSIXLY_CORRECT`・`IGNOREEOF`・`BASH_COMPAT` が変わるため）。`noexec`・`onecmd` を受け継ぐと c3c は動き出さず、`extdebug` は c3c が動き出す前に bash が警告を出す。

- [ ] **Step 6: lint と commit**

Run: `./lint.sh`
Expected: rc 0、`WARN`・`WARNING`・`SKIP`・`ERROR` の行なし。

```bash
git add -- c3c tests/test_c3c_launch.py tests/test_claude_project_launch.py docs/development-invariants.md README.md
git commit -m "fix: 親から受け継いだ bash の設定を c3c の冒頭で切る（#299）"
```

### Task 2: c3c の置き場所（RUN_DIR）の解決で CDPATH を断つ

**Files:**
- Modify: `c3c`（347 行目の `RUN_DIR=$(cd -- "$(dirname -- "$launcher_path")" …)`）
- Modify: `tests/test_c3c_launch.py`（`EntryResolutionTests`）
- Modify: `docs/development-invariants.md`（37 行目の起動の基点の項に 1 文）

**Interfaces:**
- Consumes: `EntryResolutionTests.assert_run_dir(result)`（453 行目。`RUN DIR: <self.runner>`、本起動の `C3C_DIR`、compose.yml の引数を確かめる）、`LaunchCase.run_entry(entry, *args, cwd=…, env_extra=…)`。
- Produces: なし。

- [ ] **Step 1: 試験を書く**

`EntryResolutionTests.test_relative_launcher_ignores_inherited_cdpath`: `self.root / 'decoy' / 'runner'` を作る（空のディレクトリ）。`self.run_entry('runner/c3c', str(self.proj), cwd=self.root, env_extra={'CDPATH': str(self.root / 'decoy')})` を走らせ、`self.assert_run_dir(result)` で確かめる。

- [ ] **Step 2: 直す前に落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k relative_launcher_ignores_inherited_cdpath -v`
Expected: FAIL（`RUN DIR:` が `decoy/runner` になるか、そこにアセットが無くて起動が失敗する）。

- [ ] **Step 3: `cd -- "$(dirname -- "$launcher_path")"` を `CDPATH='' cd -- "$(dirname -- "$launcher_path")"` にする**

注記に、実ファイルの親を基点にするため `CDPATH` を断つこと（#299。プロジェクトのディレクトリの解決は README の案内どおり `CDPATH` を探す）を足す。不変条件の 37 行目の項に同じ趣旨を 1 文足す。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: Step 2 のコマンドと `-k EntryResolution`
Expected: すべて PASS。

- [ ] **Step 5: lint と commit**

Run: `./lint.sh`（Expected は Task 1 Step 6 と同じ）

```bash
git add -- c3c tests/test_c3c_launch.py docs/development-invariants.md
git commit -m "fix: c3c の置き場所の解決で CDPATH を断つ（#299）"
```

### Task 3: 全体の検証、実機、PR 前の二重レビュー、PR

**Files:** なし（レビューの指摘の直しは該当のファイル）

- [ ] **Step 1: 全体の検証**

Run: `./test-build.sh --launcher-only` と `./lint.sh`
Expected: どちらも失敗 0（lint は Task 1 Step 6 と同じ）。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k survives_group_signal -k noclobber_is_inherited -v`（出力を scratchpad に控える）
Expected: すべて `ok`、`skipped` なし。

走らなかった検査があれば、PR 本文に `not run`・理由・ほかに確かめられる場所と一緒に書く。

- [ ] **Step 2: 実機の確かめ**

1. `--check`: ホストで、`.claude` を持つ手元のプロジェクト（c3c 自身でよい）について、`env -u SHELLOPTS -u BASHOPTS -u CDPATH <worktree>/c3c --check <プロジェクト>` と、`env -u CDPATH SHELLOPTS=noclobber:keyword:noglob:physical BASHOPTS=nocasematch:failglob <worktree>/c3c --check <プロジェクト>` を走らせ、rc と `PASS`・`WARN`・`FAIL` の行が同じことを確かめる。
2. 本起動（#299 の症状）: jj1xgo に、`env SHELLOPTS=noclobber <worktree>/c3c <.claude を持つプロジェクト>` で起動し、Claude Code が立ち上がったら `/exit` して、終了コードを教えてもらう（対話の起動なので承認者が打つ）。Expected: 起動が止まらず、rc 0。

この Step の後に `c3c` を変えたら（Step 3 のレビューの直しで、冒頭・起動の流れ・`--check` の経路のどれを変えた場合も）、最後の SHA でこの Step の 1 と 2 をやり直す。

- [ ] **Step 3: PR 前の二重レビュー（区分が境界）**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review（結果を受け取るとき）

`claude-review` skill（`<agents>/skills/claude-review/SKILL.md`）と `codex-review` skill（`<agents>/skills/codex-review/SKILL.md`。`codex-review.sh --provider openai -m gpt-6.2-sol`、起動の前にホストの Sol の認定を照合する）で、基点 9592285 から head までの差分（`docs/superpowers/` を除く）を、Claude → Codex の順に background で続けて起動する。依頼文に Review Focus を入れる。結果を受け取ったら、採否と併せて Critical・Important の当否を付ける（`<agents>/skills/review-data/SKILL.md`）。Critical・Important を直して `fix: #299 の PR 前レビューの指摘を直す（…）` の形で commit し、Step 1（必要なら Step 2）を回し直してから確認限定巡を頼む。確認限定巡を終えた head の SHA を控える。

- [ ] **Step 4: 当否の見直しと記録**

`review-data` の SKILL.md の手順で、Step 3 で付けられなかった当否を見直し、表と台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に書く。

- [ ] **Step 5: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

finishing では「push して PR を作る」選択肢を名前で選ぶ。push の前に jj1xgo に確かめ、push する SHA が Step 3 で控えた SHA と同じことを確かめる。PR 本文に、変更の要約、jj1xgo が計画レビューの後に決めた 2 点（CDPATH の範囲、BASHOPTS）、Task 1・2 の Step 2 の直す前の失敗（SHA 付き）、検証の結果、実機の結果、`not run`、二重レビューの判定と未対応の Minor を書き、CI は「待っている」と書く。`Closes #299` を入れ、末尾に `— <実効モデル名> (c3c)` の署名を書く。Claude と Codex のレビューの全文を PR コメントに投稿する。本文・コメントは公開の点検をしてから書く。

- [ ] **Step 6: CI の確かめ、完了の報告、タグの判断**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

PR の head の SHA で CI（ubuntu-24.04。`lint とビルド不要のテスト` を含む）が終わるのを待ち、結果を PR 本文と handover に書き足す。CI の bash の版も書く: CI は bash の版を出さないので、`gh run view <run id> --log` の「Set up job」にあるランナーのイメージの版（`Version:` の行）を取り、`gh release view <その版のタグ> -R actions/runner-images` の本文（ソフトの一覧）で bash の版を引く。引けなければ「CI の bash の版は確かめられなかった（理由）」と書く。CI が失敗したら原因を調べて直す（Step 1 からやり直す）。確かめられなければ、理由を PR 本文と handover に書く。受け継いだ設定で起動が止まらなくなることは利用者から見える変化なので、README「バージョニング」節で番号を判定し（見込みは PATCH）、マージの後にタグを提案するかを根拠と一緒に報告に書く（タグは承認後に作る）。handover を書き、PR 後の二重レビューは作成に関わっていない対話セッションに渡す。

## Verification

- Task 1・2 の Step 2 で、直す前に新しい試験が落ちること（xtrace と #291・#292 の試験は通ること）。
- `./test-build.sh --launcher-only` と `./lint.sh` が失敗 0、信号と承認の記録の試験に skip が無いこと。
- CI（ubuntu-24.04、bash 5.2）の `lint とビルド不要のテスト` が、PR の head の SHA で成功すること。
- 実機の `--check` が、受け継いだ設定の有無で同じ結果になり、`SHELLOPTS=noclobber` の本起動が止まらないこと（Task 3 Step 2）。

## 計画レビューの記録

- Self-Review: 名前の不一致 1 件（Task 2 の Files に `docs/development-invariants.md` が無かった）を修正
- 版: `2026-12-15-inherited-shell-options-299/plan-initial.md`
- 照合: ホストの Sol は印 canary-20261213T123650Z、Astra は印 canary-20261213T124629Z のキーと一致（機械名、codex-cli 0.177.4、ハッシュ 6 つを全桁で、model、codex_home。同じキーの開始の行は各 1 行で補記なし、判定は使える）
- Claude（claude-opus-5-5。modelUsage には claude-fable-5-2 も出た、session `1f105169-fd63-4f0a-8a5a-f5c6ecbea365`、所要 546 秒）: 修正後に渡せる。生の出力 `2026-12-15-inherited-shell-options-299/claude-initial.md`
  - C1 `BASHOPTS` が子に残り、直した後も `env_keys` の比較で落ちる → 採用（jj1xgo が AskUserQuestion で「子に渡さない」を選んだ。`export -n BASHOPTS` を足し、#291 の試験の注記も直す）
  - I1 `--check`（3223・3520 行目）に `CDPATH` が残る、347 行目も → 採用の形を変えた（jj1xgo が「置き場所だけ断つ」を選び、プロジェクトの解決は README 98 行目の今の動きのまま。347 行目だけ直す）
  - I2 `launch` の組の `.claude` が `link` の組に残る → 採用（`run_launch_pair` が 2 回目の後にも戻し、順も `-b`・`link`・`launch`）
  - I3 `SHELLOPTS` に `privileged` があると `BASHOPTS` が読まれない → 採用（実測で確かめた。組を分け、`privileged` を外した）
  - I4 実機が #299 の症状（本起動）を通らない → 採用（Task 3 Step 2 に、jj1xgo が `SHELLOPTS=noclobber` で起動して `/exit` する確かめを足した）
  - M1 `plain_calls` から数える、`values` を method に → 採用
  - M2 noclobber の試験の jq による skip → 採用（Global Constraints と Expected）
  - M3 README の例外に `noexec`・`onecmd` → 採用
  - M4 `extdebug` を外す理由 → 採用（stderr は比べないので外さない。`shopt` の行が無いことだけ見る）
  - M5 まとめた理由 → 採用（設定ごとの組と、まとめた組の両方にした）
  - M6 #291 の項とまとめるか → 採用（別の項にし、#291 の項から 1 文で指す。README「変更後の確認」には足さない。試験が自分で落ちるため）
  - M7 `SECRETS_DIR` の置き場 → 採用（`kept` の外）
- Codex（gpt-6.2-sol、所要 267 秒、138,054 tokens）: 見直しが必要。生の出力 `2026-12-15-inherited-shell-options-299/codex-sol-initial.md`
  - C1 `BASHOPTS` が子に残る → 採用（Claude C1 と同じ）
  - C2 `--check` の `CDPATH` → 採用の形を変えた（Claude I1 と同じ。深刻度は重い方の Critical を採った）
  - I1 RED の試験が c3c の一覧に頼る → 採用（動きの試験の入力を `expected_reset_lists()` から作り、設定ごとの subTest にした）
  - I2 fixture が残る → 採用（Claude I2 と同じ）
  - I3 `shopt` の照合式が除外項目の混入を通す、stderr を見ない → 採用（等式にし、`shopt` が stderr に無いことを見る）
  - I4 PR と CI の結果の順 → 採用（Task 3 Step 6 で PR の head の CI を待って書き足す。直しで起動の流れを変えたら実機をやり直す）
  - I5 公開の点検が絶対パスだけ → 採用（Global Constraints に公開の点検を足し、個人の配置の書き方を直した）
  - I6 `CDPATH` の利用者の移行とタグ → 当たらなくなった（jj1xgo の決定で、プロジェクトの解決の `CDPATH` は変えない）
  - M1 #292 の位置の記述 → 採用（Task 1 Step 5）
  - M2 lint の省略は `WARNING:` の行 → 採用
- Codex（gpt-6.3-astra、所要 221 秒）: 修正後に渡せる。生の出力 `2026-12-15-inherited-shell-options-299/codex-astra-initial.md`
  - C1 `--check` の `CDPATH` → 採用の形を変えた（Claude I1 と同じ）
  - C2 `BASHOPTS` による `env_keys` の差 → 採用（Claude C1 と同じ。対照側に空の `BASHOPTS` を与える案ではなく、子に渡さない形にした）
  - I1 RED の入力 → 採用（Sol I1 と同じ）
  - I2 `.claude` が残る → 採用（Claude I2 と同じ）
  - I3 照合式 → 採用（Sol I3 と同じ）
  - I4 #292 の位置の不変条件 → 採用（Sol M1 と同じ。深刻度は重い方の Important を採った）
  - I5 `RUN_DIR` の `CDPATH` → 採用（Task 2 をこれに替えた）
  - I6 CI の stderr と順 → 採用（Sol I3・I4 と同じ）
  - I7 公開の点検 → 採用（Sol I5 と同じ）
  - M1 README の例外 → 採用（Claude M3 と同じ）
  - M2 実機の対照側の環境 → 採用（`env -u SHELLOPTS -u BASHOPTS -u CDPATH`）
  - M3 `values` の所在 → 採用（Claude M1 と同じ）
- 確認限定巡 1: Codex（gpt-6.2-sol、C1〜I6、所要 62 秒、53,413 tokens）→ C1・C2・I1・I2・I6 は直った。I3（CI の bash の版を記録する手順）・I4（handover への記録が CI を確かめられなかったときだけ、`--check` の経路を直したときの実機のやり直し）・I5（grep が `/tmp/` などを拾わない）が一部残る。修正後に渡せる。生の出力 `2026-12-15-inherited-shell-options-299/codex-sol-confirm1.md`。反映: Task 3 Step 6 に、CI の結果を PR 本文と handover に書くことと、ランナーのイメージの版から bash の版を引く手順を足した。Step 2 のやり直しを「この Step の後に c3c を変えたら」にした。公開の点検の grep に `/tmp/`・`/root/` を足し、全文を読む手順を足した
- 確認限定巡 2: Codex（gpt-6.2-sol、I3・I4・I5、所要 36 秒、40,526 tokens）→ すべて直った。実装に渡せる。生の出力 `2026-12-15-inherited-shell-options-299/codex-sol-confirm2.md`。計 3 巡（初回と確認限定巡 2 回）で収束
- 計画者: claude-opus-5-5。レビューの後に jj1xgo が AskUserQuestion で 2 点（CDPATH は置き場所だけ断つ、BASHOPTS は子に渡さない）を決めた
- 承認の後の最初の作業（plan-review の手順 7）: この計画を `docs/superpowers/plans/2026-12-15-inherited-shell-options-299.md` に、版と生の出力（Codex は最終メッセージだけ、Claude は `.result` だけ）を `docs/superpowers/plans/2026-12-15-inherited-shell-options-299/` に写す（公開の点検をし、記録の節のパスをそこへの相対パスに直す）。設計に jj1xgo の 2 点を書き足す。ブランチに commit する。review-data の表に初回の結果（Claude・Sol・Astra。Astra も `role=formal`）を写して Astra の見直しの件数を数え、台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に所要を書く
- 確認限定巡 1: Codex（gpt-6.3-astra、C1〜I7、所要 37 秒、45,729 tokens）→ すべて直った。実装に渡せる。生の出力 `2026-12-15-inherited-shell-options-299/codex-astra-confirm1.md`
- 確認限定巡 1: Claude（C1・I1・I2・I3・I4、session `1f105169-fd63-4f0a-8a5a-f5c6ecbea365`、所要 27 秒）→ すべて直った。実装に渡せる。生の出力 `2026-12-15-inherited-shell-options-299/claude-confirm1.md`

- 実装中の逸脱（2026-12-15）: Task 1 Step 2 で noglob の組（`-b`）が直す前の c3c でも通った（noglob が壊すのは本起動の後の `rm -f -- ./launch."$$".*` で、podman の呼び出しは変わらない）。jj1xgo が AskUserQuestion で「直して進める」を選び、noglob の組を `launch` に替え、すべての組で本起動の後に `launch.*` が残らないことも確かめる形にした。

区分: 境界（c3c 本体の冒頭と `docs/development-invariants.md` の不変条件を変え、`--bypass` の ID の検査と `SECRETS_DIR` の検査の動きに関わる）
推奨実装: Opus（セキュリティ境界の不変条件に触れるため、グローバル指示の「Opus を推す条件」に当たる。Sonnet は、手順が具体的なので実装はできる見込みだが、境界の条件で外した。Codex は c3c の運用で専らレビュアー）
実装: Opus（このセッションで続ける。jj1xgo 指定、2026-12-15）
