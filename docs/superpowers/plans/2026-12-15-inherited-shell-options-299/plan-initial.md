# 親から受け継いだ bash の設定を c3c の冒頭で切る（#299）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

親のシェルが `SHELLOPTS`・`BASHOPTS` を export していると、c3c（bash）はその設定を受け継ぐ。`noclobber` を受け継ぐと、`.claude` か `.mcp.json` を持つプロジェクトの起動が止まる（#299）。2026-12-15 に bash 5.3.15 の全項目を 1 つずつ受け継がせて起動の試験を走らせ、ほかに `noglob`・`keyword`・`monitor`・`physical`・`nocasematch`・`failglob` でも動きが変わることを確かめた。環境変数の `CDPATH` は、相対パスで指定したプロジェクトのディレクトリの解決を変える。jj1xgo が 2026-12-15 に、方式「A. 冒頭で、既定で切れている設定をまとめて切る」を選び、設計を承認した。

**Goal:** 親が `SHELLOPTS`・`BASHOPTS`・`CDPATH` を export していても、設計の「切らない設定」を除いて、c3c の動きを、それらを export していない起動と同じにする。

**Architecture:** `c3c` の冒頭（`export -n SHELLOPTS` の直後）に `set +o …` と `shopt -u …` の 2 つの文を置き、既定で切れている設定を切る。`resolve_project_directory()` の `cd` に `CDPATH=''` を付ける。試験は、一覧が実行中の bash の既定と合うかを見るものと、受け継いだ起動が普段の起動と同じ呼び出しになるかを見るものの 2 種類にする。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、Python unittest（`tests/test_c3c_launch.py`・`tests/test_claude_project_launch.py`。偽の podman は各ファイルの `PODMAN`）。

**Spec:** `docs/superpowers/specs/2026-12-15-inherited-shell-options-299-design.md`（ブランチ `worktree-shellopts-299` の 9b3a39f）

**設計から足した点（計画者の判断）:** CI は `ubuntu-24.04`（bash 5.2）で走る。bash 5.2 には `array_expand_once`・`bash_source_fullpath` などの 5.3 の項目が無い。`shopt -u` は、知らない名前があってもほかの名前は切るが、rc 1 と「無効なシェルオプション名」を返す（bash 5.3.15 で実測）。そのままでは `set -e` の下で毎回の起動が止まるので、`shopt -u` の文は `2>/dev/null || true` で終える。知らない名前は受け継ぎようがないので、無視してよい。一覧の一致の試験も、実行中の bash が知らない名前を許す形にする。

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/shellopts-299`（c3c の checkout からの相対。ブランチ `worktree-shellopts-299`、基点 9592285）。`<c3c の checkout>` の checkout を切り替えない（`<PATH 上の c3c>` がそこを指す）。
- `c3c` を変える前に、`docs/development-invariants.md` の 18 行目（#291）と 19 行目（#292）の項を読む（root `AGENTS.md`）。
- c3c に置く 2 つの文（逐語。`export -n SHELLOPTS` の直後、内部の変数の名前の `export -n \` の注記より前に置き、上に理由の注記を書く）:
  - `set +o emacs +o errtrace +o functrace +o histexpand +o history +o keyword +o monitor +o noclobber +o noglob +o nolog +o notify +o physical +o privileged +o vi`
  - `shopt -u array_expand_once assoc_expand_once autocd bash_source_fullpath cdable_vars cdspell checkhash checkjobs direxpand dirspell dotglob execfail expand_aliases extdebug extglob failglob globstar gnu_errfmt histappend histreedit histverify huponexit inherit_errexit lastpipe lithist localvar_inherit localvar_unset mailwarn no_empty_cmd_completion nocaseglob nocasematch noexpand_translation nullglob progcomp_alias shift_verbose varredir_close xpg_echo 2>/dev/null || true`
- 切らない設定（設計のとおり）: `set -o` の `allexport`・`errexit`・`nounset`・`pipefail`・`xtrace`・`verbose`・`posix`・`ignoreeof`・`noexec`・`onecmd`。`shopt` の `compat31`〜`compat44`・`login_shell`・`restricted_shell`。既定で入っている項目は扱わない。
- #298 の `>|`（`c3c` の 2 か所）は変えない。
- 範囲の外: `BASH_ENV`、export された関数、`GLOBIGNORE`、コンテナの中のスクリプト、`lint.sh`・`test-build.sh`。
- 試験の単独の実行は `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル>' -k <語> -v` の形にする（`tests/` に `__init__.py` が無いため）。信号の試験は `-v` の出力で `skipped` が無いことも見る（skip は `not run` として理由と一緒に報告する）。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す。このホストで回すので、Expected は rc 0 で、WARN・SKIP・ERROR の行が無いこと。SKIP が出たら、その検査を `not run` として理由と一緒に報告する。
- 日本語で書く（README「表記」節）。公開の文書にホストの絶対パスを書かない。
- 直す前の失敗の確かめ（各 Task の Step 2）の結果が Expected と違ったら、先へ進まずに止まって jj1xgo に報告する。
- commit: この計画の承認を、計画に書いた commit（計画と計画レビューの資料の保存、Task 1・2 の最後の Step、Task 3 Step 3 のレビューの直し）の確認とする（c3c の `.claude/AGENTS.md`）。push は別に jj1xgo に確かめる。
- 計画の置き場: 承認の後、この計画を `docs/superpowers/plans/2026-12-15-inherited-shell-options-299.md` に、計画レビューの版と生の出力を `docs/superpowers/plans/2026-12-15-inherited-shell-options-299/` に写し（ホストの絶対パスを外す）、ブランチに commit する。
- subagent-driven-development で実装するときは、Task 3 の Step 3 以降（レビュー、push、PR、handover）はコントローラが行い、実装担当のサブエージェントに渡さず、外したことを台帳に Ruling で書く（グローバル指示）。

## Review Focus

- **bash 5.2（CI）**: 5.3 の項目の名前を知らない bash でも、起動が止まらず、stderr に `shopt` の行が出ない。→ CI の `--launcher-only` 全体（ubuntu-24.04）で確かめる。ホストでは確かめられない（`not run` ではなく、CI の結果を PR 本文に書く）。一覧の一致の試験は、実行中の bash が知らない名前を許す（Task 1 Step 1）。
- **`bash -x c3c` で調べられる**: `xtrace` を受け継いだ起動では、冒頭より後の行も trace に出る。→ Task 1 の `test_inherited_xtrace_still_traces`。
- **symlink のパスで起動する人**: `physical` を受け継いでも、普段と同じプロジェクト名で起動する。→ Task 1 の動きの試験の `link` の組。
- **`SECRETS_DIR` が空の人**: `failglob` を受け継いでも起動が止まらない。→ Task 1 の動きの試験で、両方の起動に空の `SECRETS_DIR` を与える。
- **`bypass` の ID の検査**: `nocasematch` を受け継いでも、大文字の ID を断る。→ Task 1 の `test_bypass_id_check_ignores_inherited_nocasematch`。

---

### Task 1: 冒頭で、既定で切れている設定を切る

**Files:**
- Modify: `c3c`（冒頭。`export -n SHELLOPTS`〈20 行目〉の直後）
- Modify: `tests/test_c3c_launch.py`（新しいクラス `InheritedShellOptionListTests`、`MainRunNameTests`、`ClaudeBypassTests`）
- Modify: `tests/test_claude_project_launch.py`（`test_ledger_rewrite_survives_group_signal`〈976 行目〉、`test_mcp_record_written_when_noclobber_is_inherited`〈721 行目〉）
- Modify: `docs/development-invariants.md`（19 行目の #292 の項の後に 1 項）、`README.md`（196 行目の段落）

**Interfaces:**
- Consumes: `MainRunNameTests.test_parent_exports_of_internal_names_do_not_reach_children` の中の `save`・`restore`・`launch`・`values`（1625〜1655 行目）。
- Produces: `MainRunNameTests.run_launch_pair(self, args, state, gate, env_extra) -> tuple[plain_result, plain_calls, other_result, other_calls]`。上の 4 つの内側の関数を method に出したもので、普段の起動と `env_extra` を足した起動を同じ状態から走らせる。#292 の試験もこれを使う形に直す（確かめる内容は変えない）。`c3c_reset_lists() -> tuple[list[str], list[str]]`（試験のファイルの関数。c3c の本文から、行頭が `set +o ` の文の項目と、行頭が `shopt -u ` の文の項目〈`2>/dev/null` より前〉を取り出す）。

- [ ] **Step 1: 試験を書く**

`tests/test_c3c_launch.py`:

- `InheritedShellOptionListTests(unittest.TestCase).test_reset_lists_match_default_off_options`: `env -i PATH=<PATH> bash --norc --noprofile -c 'set +o; shopt -p'` の出力から、実行中の bash の既定で切れている項目（`set +o NAME`・`shopt -u NAME` の行）と、全部の項目の名前を作る。`c3c_reset_lists()` の `set_list`・`shopt_list` について、
  - `set(set_list) == 既定で切れている set の項目 - 切らない set の項目`（Global Constraints の一覧）
  - `既定で切れている shopt の項目 - 切らない shopt の項目 <= set(shopt_list)`
  - `set(shopt_list) - 既定で切れている shopt の項目` の名前はどれも、実行中の bash の項目に無い（bash 5.2 の CI で 5.3 の名前を許すため。既定で入っている項目や切らない項目が紛れたら落ちる）
  - 2 つの一覧はそれぞれ重複が無い
- `MainRunNameTests.test_inherited_shell_options_do_not_change_launches`: `.c3c/env` に `SECRETS_DIR=<空の 700 のディレクトリ>` を足し、`self.root / 'plink'` → `proj` の symlink を作る。`env_extra = {'SHELLOPTS': ':'.join(set_list), 'BASHOPTS': ':'.join(n for n in shopt_list if n が実行中の bash の項目 and n != 'extdebug')}`（`extdebug` は起動時の警告が c3c で消せないので外す）。`('-b', ('-b', str(self.proj)), {'image_exists': True}, False)`・`('launch', (str(self.proj),), {'image_exists': True, 'left_by_run': True}, True)`・`('link', (str(self.root / 'plink'),), {'image_exists': True, 'left_by_run': True}, False)` の 3 つの組ごとに `run_launch_pair` を呼び、両方の rc が 0、呼び出しの `args` の列・`env_keys` の列・`values` の列が等しいことを確かめる。
- `MainRunNameTests.test_inherited_xtrace_still_traces`: `env_extra={'SHELLOPTS': 'xtrace'}` で起動し、rc 0 と、stderr に `+ resolve_project_directory` で始まる行があることを確かめる。
- `ClaudeBypassTests.test_bypass_id_check_ignores_inherited_nocasematch`: `test_bypass_refuses_when_label_read_with_id_differs` の `upper id` の組（`{'image_id': 'AB' * 32}`）を、`env_extra={'BASHOPTS': 'nocasematch'}` で `--bypass` 起動し、rc 1、stderr に `ID と label を読めません`、`self.main_runs() == []`。

`tests/test_claude_project_launch.py`:

- `test_ledger_rewrite_survives_group_signal`: 信号の subTest の外側に `for inherited in ({}, {'SHELLOPTS': 'monitor'})` を足し（subTest に `inherited` を入れる）、`env_extra` に `inherited` を合わせる。確かめる内容は変えない。
- `test_mcp_record_written_when_noclobber_is_inherited`: 注釈の「rc は見ない」を消し、`result.returncode == 0` と `len(self.main_runs()) == 1` を足す。

- [ ] **Step 2: 直す前に落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k InheritedShellOptionList -k inherited_shell_options_do_not_change -k inherited_xtrace -k ignores_inherited_nocasematch -v`
Expected: `test_reset_lists_match_default_off_options`・`test_inherited_shell_options_do_not_change_launches`・`test_bypass_id_check_ignores_inherited_nocasematch` が FAIL。`test_inherited_xtrace_still_traces` は PASS（今も xtrace は効く。直した後に壊れないための見張り）。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k ledger_rewrite_survives_group_signal -k noclobber_is_inherited -v`
Expected: `inherited={'SHELLOPTS': 'monitor'}` の subTest と、noclobber の試験が FAIL。`inherited={}` の subTest は PASS で、`skipped` が無い。

- [ ] **Step 3: c3c に 2 つの文を置く**

Global Constraints の逐語の 2 つの文を、`export -n SHELLOPTS` の直後に置く。注記には、受け継いだ設定で c3c の動きを変えないこと（#299）、切らない設定と理由（設計の「切らない設定」の要約）、`shopt -u` の `2>/dev/null || true` は古い bash が知らない名前のためであること、bash を上げたら `test_reset_lists_match_default_off_options` が一覧の見直しを求めることを書く。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: Step 2 の 2 つのコマンド
Expected: すべて PASS、`skipped` なし。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k MainRunName -v`
Expected: #292 の試験を含めすべて PASS（`run_launch_pair` に出しても #292 の試験が通る）。

- [ ] **Step 5: 文書を直す**

`docs/development-invariants.md` の 19 行目（#292）の後に、「受け継いだ bash の設定を切る（#299）」の項を足す: 置く位置（`export -n SHELLOPTS` の直後）、切る一覧の正本は `c3c` の 2 つの文であること、切らない設定とその理由、`shopt -u` を `2>/dev/null || true` で終える理由、`test_reset_lists_match_default_off_options` が実行中の bash の既定との一致を確かめること。README.md 196 行目の段落の末尾に、起動するシェルが export した `SHELLOPTS`・`BASHOPTS` の設定は、`xtrace`・`verbose`（`bash -x c3c` で調べるため）と `posix`・`ignoreeof`・`compat31`〜`compat44`（切ると、シェル環境で export した `POSIXLY_CORRECT`・`IGNOREEOF`・`BASH_COMPAT` が変わるため）を除いて、c3c の中では効かないことを、`#299` へのリンクと一緒に足す。

- [ ] **Step 6: lint と commit**

Run: `./lint.sh`
Expected: rc 0、WARN・SKIP・ERROR の行なし。

```bash
git add -- c3c tests/test_c3c_launch.py tests/test_claude_project_launch.py docs/development-invariants.md README.md
git commit -m "fix: 親から受け継いだ bash の設定を c3c の冒頭で切る（#299）"
```

### Task 2: 相対パスのプロジェクトの解決で CDPATH を断つ

**Files:**
- Modify: `c3c`（`resolve_project_directory()` の `cd -- "$input"`〈539 行目〉）
- Modify: `tests/test_c3c_launch.py`（`EntryResolutionTests`）
- Modify: `README.md`（Task 1 で足した文に `CDPATH` を足す）、`docs/development-invariants.md`（Task 1 で足した項に 1 文）

**Interfaces:**
- Consumes: `LaunchCase.run_c3c(..., cwd=..., env_extra=...)`、`MainRunNameTests.main_name` と同じ正規表現の考え方（本起動の `--name` に `self.project_name()` が入る）。
- Produces: なし。

- [ ] **Step 1: 試験を書く**

`EntryResolutionTests.test_relative_directory_ignores_inherited_cdpath`: `self.root / 'cdp' / 'proj'`（別のディレクトリ。中身は空）を作る。`cwd=self.root`、引数 `proj`（相対）、`env_extra={'CDPATH': str(self.root / 'cdp')}` で起動し、rc 0 と、本起動の引数の `--name` の値が `self.project_name()` で始まること（`self.root / 'cdp' / 'proj'` の名前でない）を確かめる。

- [ ] **Step 2: 直す前に落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k relative_directory_ignores_inherited_cdpath -v`
Expected: FAIL（名前が `cdp/proj` のもの、または `.c3c` が無いことによる別の結果）。

- [ ] **Step 3: `cd -- "$input"` を `CDPATH='' cd -- "$input"` にする**

注記に、ほかの `cd` と同じく `CDPATH` を断つこと（#299）を足す。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: Step 2 のコマンドと `-k EntryResolution`
Expected: すべて PASS。

- [ ] **Step 5: README・lint・commit**

README.md の Task 1 の文に、起動するシェルが export した `CDPATH` は対象のディレクトリの解決に使わないことを足す。不変条件の Task 1 の項にも 1 文足す。`./lint.sh`（Expected は Task 1 Step 6 と同じ）。

```bash
git add -- c3c tests/test_c3c_launch.py README.md docs/development-invariants.md
git commit -m "fix: 相対パスのプロジェクトの解決で CDPATH を断つ（#299）"
```

### Task 3: 全体の検証、PR 前の二重レビュー、PR

**Files:** なし（レビューの指摘の直しは該当のファイル）

- [ ] **Step 1: 全体の検証**

Run: `./test-build.sh --launcher-only` と `./lint.sh`
Expected: どちらも失敗 0（lint は rc 0・WARN・SKIP・ERROR の行なし）。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_launch.py' -k survives_group_signal -v`（出力を scratchpad に控える）
Expected: すべて `ok`、`skipped` なし。

走らなかった検査があれば、Step 5 の PR 本文に `not run`・理由・ほかに確かめられる場所と一緒に書く。

- [ ] **Step 2: 実機の確かめ**

ホストで、作業の worktree の `c3c` を直接呼び、`env SHELLOPTS=noclobber:keyword BASHOPTS=nocasematch:failglob <worktree>/c3c --check <.claude を持つ手元のプロジェクト>` が、`env` を付けない `--check` と同じ結果（rc と `PASS`・`WARN`・`FAIL` の行）になることを確かめる。本起動の実機の確かめは、README「変更後の確認」節が冒頭の変更に求めていないので行わない（`not run`、理由を PR 本文に書く）。

- [ ] **Step 3: PR 前の二重レビュー（区分が境界）**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review（結果を受け取るとき）

`claude-review` skill（`<agents>/skills/claude-review/SKILL.md`）と `codex-review` skill（`<agents>/skills/codex-review/SKILL.md`。`codex-review.sh --provider openai -m gpt-6.2-sol`、起動の前にホストの Sol の認定を照合する）で、基点 9592285 から head までの差分（`docs/superpowers/` を除く）を、Claude → Codex の順に background で続けて起動する。依頼文に Review Focus を入れる。結果を受け取ったら、採否と併せて Critical・Important の当否を付ける（`<agents>/skills/review-data/SKILL.md`）。Critical・Important を直して `fix: #299 の PR 前レビューの指摘を直す（…）` の形で commit し、Step 1 を回し直してから確認限定巡を頼む。確認限定巡を終えた head の SHA を控える。

- [ ] **Step 4: 当否の見直しと記録**

`review-data` の SKILL.md の手順で、Step 3 で付けられなかった当否を見直し、表と台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に書く。

- [ ] **Step 5: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

finishing では「push して PR を作る」選択肢を名前で選ぶ。push の前に jj1xgo に確かめ、push する SHA が Step 3 で控えた SHA と同じことを確かめる。PR 本文に、変更の要約、Task 1・2 の Step 2 の直す前の失敗（SHA 付き）、検証の結果、CI（bash 5.2）の結果、`not run`、二重レビューの判定と未対応の Minor を書き、`Closes #299` を入れ、末尾に `— <実効モデル名> (c3c)` の署名を書く。Claude と Codex のレビューの全文を PR コメントに投稿する（ホストの絶対パスを外す）。

- [ ] **Step 6: 完了の報告とタグの判断**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

受け継いだ設定で起動が止まらなくなることは利用者から見える変化なので、README「バージョニング」節で番号を判定し（見込みは PATCH）、マージの後にタグを提案するかを根拠と一緒に報告に書く（タグは承認後に作る）。handover を書き、PR 後の二重レビューは作成に関わっていない対話セッションに渡す。

## Verification

- Task 1・2 の Step 2 で、直す前に新しい試験が落ちること（xtrace の見張りは通ること）。
- `./test-build.sh --launcher-only` と `./lint.sh` が失敗 0、信号の試験に skip が無いこと。
- CI（ubuntu-24.04、bash 5.2）の `lint とビルド不要のテスト` が成功すること。
- 実機の `--check` が、受け継いだ設定の有無で同じ結果になること（Task 3 Step 2）。

## 計画レビューの記録

（plan-review の後に書く）

区分: 境界（c3c 本体の冒頭と `docs/development-invariants.md` の不変条件を変え、`--bypass` の ID の検査と `SECRETS_DIR` の検査の動きに関わる）
推奨実装: Opus（セキュリティ境界の不変条件に触れるため、グローバル指示の「Opus を推す条件」に当たる。Sonnet は、手順が具体的なので実装はできる見込みだが、境界の条件で外した。Codex は c3c の運用で専らレビュアー）
