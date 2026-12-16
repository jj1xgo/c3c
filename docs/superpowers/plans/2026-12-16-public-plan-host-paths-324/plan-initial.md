# 公開の計画からホストのパスを外し、lint で止める（#324）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `docs/superpowers/` の今のファイルから保守者のホストの置き場を指すパスを外し、入れたら `./lint.sh` と CI が落ちるようにする。

**Architecture:** `lint.sh` に関数 `check_public_host_paths` を足し、`git ls-files -z -co --exclude-standard -- docs/superpowers/` の通常のファイルを決め打ちの正規表現で検査する。関数は bash の試験（`tests/test-lint-public-host-paths.sh`。`tests/test-lint-ruff.sh` と同じく関数を抜き出して一時の git リポジトリで動かす）で確かめ、`test-build.sh` の `run_launcher_tests` に配線する。その後、今の 24 行を置き換える。

**Tech Stack:** bash、git、grep（ERE）。

**Spec:** `docs/superpowers/specs/2026-12-16-public-plan-host-paths-324-design.md`（f2d1530）

## Context

公開の計画・設計の写しに、保守者の置き場（ホームの下のプロジェクトの置き場、ホームの bin の下の起動口、vault）が残っている。計画ごとの手作業の点検は #316 の計画で漏れた。2026-12-16 に jj1xgo が、守りを公開の `lint.sh` の検査にする案を選んだ（設計の「検討した形」）。過去の commit は書き換えない。

## Global Constraints

- 作業場所: worktree `.claude/worktrees/public-plan-host-paths-324`（c3c の checkout からの相対。ブランチ `worktree-public-plan-host-paths-324`、基点 0e54b10、設計の commit f2d1530）。c3c の checkout を切り替えない（起動口がそこを指す）。
- 検査の正規表現は、次の文字列そのもの（括弧は、この文字列を公開の文書に引用しても自分に当たらないようにするため。意味は変えない）:
  `~/Projects/[[:alnum:]]|~/bin/[c]3c|~/obsidian[-]vault`
- 検査の対象は `docs/superpowers/` の下の、追跡済みと未追跡（gitignore 対象を除く）の通常のファイル。README など、ほかの場所は見ない（設計の範囲外）。
- 置き換えの語: `<checkout>`（c3c の checkout）、`<launcher>`（起動口）、`<worktrees>`（worktree の置き場）、`<findsummits>`・`<sotlas-frontend>`（ほかのプロジェクトの checkout）、`<project>`（汎用の例のプロジェクト）、`<vault>`（vault）。ホームの下の vault の例は `~/<vault>`。過去の計画の文の意味は変えない。
- 残すもの: 製品の既定のパス（`~/.claude`・`~/.agents`・`~/.local/state/c3c` など）、試験の値（`$home/obsidian-vault` のような一時の HOME の下の値、`~/data/pair` など）、点検の手順を説明する行（`…` で省いた形）。
- 計画と設計の文書（この計画の写しを含む）には、上の正規表現に当たる文字列を書かない。
- 日本語で書く。挙動を変えたら README の該当の節を同じ commit で直す（root `AGENTS.md`）。
- コードを変えるので、Task 1 の前に **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development

## Review Focus

1. 計画の写しを置いたばかりで、まだ `git add` していないファイル → 検査される（Task 1 の `untracked_hit`）。
2. 名前に空白を含むファイル → 検査され、ファイル名がそのまま出る（`space_in_name`）。
3. この計画や README のように正規表現を引用した文書 → 当たらない（`regex_self_quote`）。
4. 追跡済みで作業ツリーから消したファイル → エラーにならずに飛ばす（`deleted_tracked`）。
5. git のリポジトリの外で走らせた → 黙って通さず ERROR で落ちる（`not_git`）。

検査しない形（既知の制限。README に書く）: `$HOME` で書いた形、`/home/<user>` の形の絶対パス、ほかの名前の置き場。

---

### Task 1: lint の検査 `check_public_host_paths` を足す

**Files:**
- Modify: `lint.sh`（関数を `collect_py_files()` の後に置き、本体の `python3 -I tests/md-anchors.py --git || status=1` の直後に `check_public_host_paths || status=1` の 1 行を足す。冒頭の説明のコメントにも 1 句足す）
- Create: `tests/test-lint-public-host-paths.sh`（実行権あり、shebang `#!/usr/bin/env bash`）
- Modify: `test-build.sh`（`run_launcher_tests` の `test-lint-ruff.sh` の `check` の直後に 1 行）
- Modify: `README.md`（「変更後の確認」の `lint.sh` の説明の段落。今 884 行目）

**Interfaces:**
- Produces: `check_public_host_paths()`。引数なし。カレントディレクトリをリポジトリの root として、上の対象を検査する。当たりが無ければ rc 0 で何も出さない。当たりがあれば 1 件ごとに標準エラー出力へ `ERROR: 公開の文書（docs/superpowers/）に保守者のホストのパスがあります: <ファイル>:<行>: <行の中身>` を出して rc 1。`git ls-files` が失敗したら `ERROR: docs/superpowers/ のファイルを git ls-files で集められません` を出して rc 1。grep が rc 2（読めない）なら `ERROR: docs/superpowers/ のファイルを読めません` を出して rc 1。

- [ ] **Step 1: 失敗する試験を書く**

`tests/test-lint-public-host-paths.sh` は `tests/test-lint-ruff.sh` の形に揃える（`sed -n '/^check_public_host_paths()/,/^}/p' "$ROOT/lint.sh"` で関数を抜き出した harness、`mktemp -d` の一時ディレクトリで `git init -q`、`check <名前> <条件>`、最後に `ok`/`FAIL` の件数を出し、失敗が 1 件でもあれば rc 1）。各ケースは新しい一時リポジトリで、`docs/superpowers/plans/` にファイルを置いて harness を走らせる。当たりの文字列は試験の中で組み立てる（例 `p='~/Pro''jects/c3c'`。試験のファイル自体は検査の対象外だが、読み手の grep に当たりにくくする）。

| 名前 | 置くもの | 期待 |
| --- | --- | --- |
| `clean` | 追跡済みのファイルに `<checkout>`・`~/.claude`・`~/.agents/skills`・`~/Projects/…`・`~/bin/…`・`~/data/pair`・`$home/obsidian-vault`・`obsidian-vault-example` | rc 0、stderr 空 |
| `each_form` | 追跡済みのファイル 1 つの 1〜4 行目に、c3c の checkout・worktree の置き場の下・ホームの bin の下の c3c・ホームの下の vault の 4 つの形を 1 行ずつ | rc 1、stderr にそのファイルの `:1:`〜`:4:` の ERROR がちょうど 4 行 |
| `untracked_hit` | `git add` しないファイルに 1 つの形 | rc 1、そのファイル名の ERROR |
| `ignored_skip` | `.gitignore` に入れたファイルに 1 つの形 | rc 0 |
| `outside_skip` | `README.md`（`docs/superpowers/` の外）に 1 つの形 | rc 0 |
| `deleted_tracked` | 追跡済みで当たりの無いファイルを `git add` してから `rm` | rc 0、stderr 空 |
| `space_in_name` | 名前が `a b.md` のファイルに 1 つの形 | rc 1、`a b.md:1:` を含む ERROR |
| `regex_self_quote` | Global Constraints の正規表現の文字列そのものを書いたファイル | rc 0 |
| `not_git` | git でない一時ディレクトリで走らせる | rc 1、`git ls-files で集められません` を含む |
| `wired` | 一時リポジトリでなく `$ROOT/lint.sh` を読む | `check_public_host_paths || status=1` の行がちょうど 1 行ある |

- [ ] **Step 2: 試験が落ちることを確かめる**

Run: `bash tests/test-lint-public-host-paths.sh`
Expected: rc 1、10 件すべて FAIL（関数がまだ無いので harness の呼び出しが rc 127 になり、`wired` も行が無い）。

- [ ] **Step 3: `lint.sh` に `check_public_host_paths()` を足し、本体に配線する**

正規表現は Global Constraints の文字列を関数の中の `local` に置き、括弧の理由をコメントに 1 行書く。対象は `git ls-files -z -co --exclude-standard -- docs/superpowers/` を `read -r -d ''` で読み、`[[ -f ]]` のものだけ配列に入れる（プロセス置換の終了コードは取れないので、`git ls-files` は先に変数へ取るか `wait $!` で rc を確かめる。どちらかは実装者に任せるが、失敗を黙って通さない）。0 件なら rc 0。`grep -nHE -- "$re" "${files[@]}"` の rc 0 は ERROR の行に整えて rc 1、rc 1 は rc 0、それ以外は読めない ERROR で rc 1。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: `bash tests/test-lint-public-host-paths.sh`
Expected: 10 件すべて `ok`、rc 0。

- [ ] **Step 5: `test-build.sh` に配線し、README を直す**

`test-build.sh`: `check "lint の公開の文書のホストのパスの検査（決め打ちの形・未追跡も見る・gitignore と外は見ない・自分を引用しても当たらない・git の外は落ちる・配線）" bash "${SCRIPT_DIR}/tests/test-lint-public-host-paths.sh"`。
README: `lint.sh` の説明の段落の、実行する検査の列挙に「公開の計画と設計（`docs/superpowers/`）に保守者のホストの置き場のパスが無いことの検査」を足し、その段落のアンカーの検査の説明の後に、対象（追跡済み・未追跡、gitignore 対象を除く）、決め打ちの形であることと検査しない形（Review Focus の既知の制限）、過去の commit は対象でないことを 2〜3 文で書く。README にも正規表現に当たる文字列を書かない（README は検査の対象外だが、写しを作るときに持ち込まないため）。

- [ ] **Step 6: 今の文書で lint が落ちることを確かめる（置き換えの前）**

Run: `./lint.sh 2>&1 | grep -c '公開の文書（docs/superpowers/）に保守者のホストのパスがあります'`
Expected: `24`。当たるのは次の 16 ファイル・24 行（行番号は 0e54b10 のもの）:
`plans/2026-09-13-codex-exec-recipe-100.md:177`、`plans/2026-09-14-shared-instruction-paths-99.md:3,144,148,228,231`、`plans/2026-09-23-issue150-codex-audit-scope.md:13`、`plans/2026-09-24-issue149-gitconfig-empty-fallback.md:13`、`plans/2026-09-26-issue163-claude-project-gate.md:1864`、`plans/2026-09-27-rename-legacy-identifiers-stage1.md:1235`、`plans/2026-12-06-claude-bypass-optin-278/claude-initial.md:72`、`plans/2026-12-06-claude-bypass-optin-278/plan-initial.md:13,129`、`plans/2026-12-14-approval-record-tidy-300-302.md:25`、`plans/2026-12-14-approval-record-tidy-300-302/plan-initial.md:25`、`plans/2026-12-15-ledger-newline-308.md:21,164`、`plans/2026-12-15-ledger-newline-308/plan-initial.md:21`、`plans/2026-12-15-signal-wait-record-309.md:21`、`plans/2026-12-15-signal-wait-record-309/plan-initial.md:21`、`plans/2026-12-16-pwd-attributes-316.md:175,176,177`、`specs/2026-12-12-remove-codex-interactive-design.md:107`（どれも `docs/superpowers/` の下）。
ほかの検査（shellcheck・ruff・アンカー・Compose）は通ること（`lint NG` の原因がこの 24 行だけ）を出力で確かめる。数が違えば止まって原因を調べる（**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging）。

- [ ] **Step 7: Commit**

```bash
git add -- lint.sh tests/test-lint-public-host-paths.sh test-build.sh README.md
git commit -m "lint: 公開の計画・設計に保守者のホストのパスがあれば落とす（#324）"
```

### Task 2: 今の 24 行を置き換える

**Files:**
- Modify: Task 1 Step 6 の 16 ファイル（`docs/superpowers/` の下だけ）

**Interfaces:**
- Consumes: Task 1 の `check_public_host_paths`（`./lint.sh` 経由）

- [ ] **Step 1: 24 行を Global Constraints の語で置き換える**

置き換えの型（文の意味は変えない）: c3c の checkout → `<checkout>`（その下のファイルは `<checkout>/c3c`・`<checkout>/Dockerfile.claude`）、起動口 → `<launcher>`、worktree の置き場の下 → `<worktrees>/c3c-issue150` のように置き場だけを置き換える、ほかのプロジェクトの checkout → `<findsummits>`・`<sotlas-frontend>`、汎用の例のプロジェクト → `<project>`、ホームの下の vault → `~/<vault>`（#99 の計画と #100 の計画の、`@~/…` の参照と `SHARED_MOUNT=` の例と `ls`・`touch` の確かめ）、vault の中の台帳のパス → `<vault>/knowledge/…`。#99 の計画の 75 行目（一時の HOME の下の `$home/obsidian-vault`）は試験の値なので残す。

- [ ] **Step 2: lint が通ることを確かめる**

Run: `./lint.sh`
Expected: rc 0、`lint OK`、警告なし（コンテナで走らせたときの版の WARNING と Compose の省略は root `AGENTS.md` の例外のとおり報告する）。

- [ ] **Step 3: 差分が置き換えだけであることを確かめる**

Run: `git diff --stat` と `git diff --word-diff=plain -- docs/superpowers/`
Expected: 16 ファイル、各ファイルの変更が Step 6 の行だけで、消えた語が保守者の置き場の形、足した語が Global Constraints の置き換えの語だけ。

- [ ] **Step 4: Commit**

```bash
git add -- docs/superpowers/
git commit -m "docs: 公開の計画・設計からホストのパスを外す（#324）"
```

### Task 3: 検証と PR

- [ ] **Step 1: 必須の検証** **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh`、`bash tests/test-lint-public-host-paths.sh`、`./test-build.sh --launcher-only`（コンテナでは README「変更後の確認」の TMPDIR の注意に従う）。
Expected: 3 つとも rc 0。走らせなかったものは `not run` と理由を書く。

- [ ] **Step 2: PR を作る** **REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch

push して PR を作る選択肢を名前で選ぶ。push の前に承認者に確かめる。PR 本文: `Closes #324`、変更の要約、検証結果、守りの結論（公開の `lint.sh` に決め打ちの形の検査を足した。2026-12-16 jj1xgo が選んだ。検査しない形）、過去の commit は書き換えていないこと、区分と計画レビューの要約、署名 `— <実際のモデル名> (c3c)`。#324 の完了の条件の grep（Issue 本文）は、試験の値（`$home/obsidian-vault`）と点検の手順を説明する行に当たるので、代わりに lint の検査を完了の条件にしたことを本文に書く。PR 後の二重レビュー（Claude・Sol・Astra）は、作成に関わっていない対話セッションが行う（handover で渡す）。

## 検証のまとめ

- `bash tests/test-lint-public-host-paths.sh` 10 件 ok。
- 置き換えの前に `./lint.sh` が 24 行で落ち、置き換えの後に通る。
- `./test-build.sh --launcher-only` rc 0。CI（lint とビルド不要のテスト）成功。

## 計画の写し

承認の後、この計画を `docs/superpowers/plans/2026-12-16-public-plan-host-paths-324.md` に、計画レビューの版と生の出力を `docs/superpowers/plans/2026-12-16-public-plan-host-paths-324/` に写し、ブランチに commit する（c3c の `.claude/AGENTS.md`）。写す前に、ホストの絶対パス・ホスト固有の相対表記・認定の印・session ID を外す。写した後の確かめは、Task 1 の後なら `./lint.sh`、前なら Global Constraints の正規表現での `grep -rnE` と `grep -rnE '/home/[a-z]|/tmp/claude'`（`/home/node` は残してよい）。

区分: 通常（`lint.sh` と試験・README・公開の文書の変更。開発の道具の検査を足すが、セキュリティ境界・`~/.claude`・hook・秘密の経路には触れない）
推奨実装: Sonnet（判定順の 6。手順と期待が決まっていて、設計判断は残らない。コンテナでもホストでも進められる）
