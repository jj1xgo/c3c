# 公開の計画からホストのパスを外し、lint で止める（#324）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に読み込む）

**Goal:** `docs/superpowers/` の今のファイルから保守者のホストの置き場を指すパスを外し、決め打ちの形を入れたら `./lint.sh` と CI が落ちるようにする。

**Architecture:** `lint.sh` に関数 `check_public_host_paths` を足し、`docs/superpowers/` の追跡済み・未追跡の通常のファイルを決め打ちの正規表現で検査する。関数は bash の試験（`tests/test-lint-public-host-paths.sh`。`tests/test-lint-ruff.sh` と同じく関数を抜き出して一時の git リポジトリで動かす）で確かめ、`test-build.sh` の `run_launcher_tests` に配線する。その後、今の当たりと、ユーザー名を含む 1 か所を置き換える。

**Tech Stack:** bash、git、grep（ERE）。

**Spec:** `docs/superpowers/specs/2026-12-16-public-plan-host-paths-324-design.md`（f2d1530）

## Context

公開の計画・設計の写しに、保守者の置き場（ホームの下のプロジェクトの置き場、ホームの bin の下の起動口、vault）が残っている。計画ごとの手作業の点検は #316 の計画で漏れた。2026-12-16 に jj1xgo が、守りを公開の `lint.sh` の検査にする案を選んだ（設計の「検討した形」）。過去の commit は書き換えない。

計画レビューで、設計の「`/home/<user>` の形の絶対パスは今は 0 件」が事実と違うと分かった。`plans/2026-10-18-dev-mods-ro-201.md` の 83 行目の点検の grep の式に、保守者のユーザー名を含むホームの絶対パスが 1 か所ある。これは Task 2 で手で置き換え、設計の文も直す。lint の検査には足さない（足すとユーザー名を公開の `lint.sh` に書くことになり、`/home/<名前>` を一般に拒む形は試験の値に当たるため）。この行は過去の commit には残る。

#324 の完了の条件は、Issue 本文の grep でなく、この計画の lint の検査（Task 1）と Task 2 の置き換えにする。Issue の grep の式は、残すと決めた試験の値（一時の HOME の下の vault の名前）に当たるため。この変更は計画の承認で決まる。

計画の承認は、下の「計画の写し」と Task 1・Task 2 の commit（どれもこの worktree のブランチの上）を含む。push は Task 3 で別に承認者に確かめる。

## Global Constraints

- 作業場所: worktree `.claude/worktrees/public-plan-host-paths-324`（c3c の checkout からの相対。ブランチ `worktree-public-plan-host-paths-324`、基点 0e54b10、設計の commit f2d1530）。c3c の checkout を切り替えない（起動口がそこを指す）。
- 検査の正規表現は、次の文字列そのもの（括弧は、この文字列を公開の文書に引用しても自分に当たらないようにするため。意味は変えない）:
  `~/Projects/[[:alnum:]]|~/bin/[c]3c|~/obsidian[-]vault`
- 検査の対象は `docs/superpowers/` の下の、追跡済みと未追跡（gitignore 対象を除く）の通常のファイル（symlink は辿らずに飛ばす）。README など、ほかの場所は見ない（設計の範囲外）。当たりは行ごとに 1 件（1 行に 2 つあっても 1 件）。
- 置き換えの語（文の意味は変えない）:
  - 地の文のパス: `<checkout>`（c3c の checkout）、`<launcher>`（起動口）、`<worktrees>`（worktree の置き場）、`<vault>`（vault）。
  - コマンドの中のパス（行内のコードでもコードブロックでも、シェルが読む位置）: 変数 `"$checkout"`・`"$findsummits"`・`"$sotlas_frontend"` にし、変数が何のパスかを同じ文かブロックの直前の文で 1 回言う（`<…>` はシェルがリダイレクトと読むため）。
  - 製品の使い方の例の vault（#99・#100 の計画）: ホームの下の汎用の名前 `~/vault`（同じ例の `/home/node/…`・`/home/<host user>/…`・`/home/<user>/…` の側も `vault` にそろえる）。
  - 汎用の例のプロジェクト（spec の 107 行目）: `~/work/foo`。
- 残すもの: 製品の既定のパス（`~/.claude`・`~/.agents`・`~/.local/state/c3c` など）、試験の値（#99 の計画の 75・78 行目の一時の HOME の下の値、`~/data/pair` など）、点検の手順を説明する行（`…` で省いた形）。
- 計画と設計の文書（この計画の写しとレビューの写しを含む）には、上の正規表現に当たる文字列を書かない。
- 日本語で書く。挙動を変えたら README の該当の節を同じ commit で直す（root `AGENTS.md`）。

## Review Focus

1. 計画の写しを置いたばかりで、まだ `git add` していないファイル → 検査される（`untracked_hit`）。
2. 名前の末尾や中に空白を含むファイル、複数のファイル → 2 つ目以降も、名前を崩さずに検査される（`space_in_name`・`multi_file`）。
3. この計画のように正規表現を引用した文書 → 当たらない（`regex_self_quote`）。
4. `docs/superpowers/` の中から外のファイルを指す symlink → 辿らない（`symlink_skip`）。
5. git のリポジトリの外で走らせた、grep が読めない → 黙って通さず ERROR で落ちる（`not_git`・`grep_error`）。

検査しない形（既知の制限。README に書く）: `$HOME` で書いた形、`/home/<名前>` の形の絶対パス、ほかの名前の置き場、`docs/superpowers/` の外、過去の commit。

---

### Task 1: lint の検査 `check_public_host_paths` を足す

**Files:**
- Modify: `lint.sh`（関数を `collect_py_files()` の後に置く。本体の `python3 -I tests/md-anchors.py --git || status=1` の直後の行に `check_public_host_paths || status=1` を足す。冒頭の説明のコメントにも 1 句足す）
- Create: `tests/test-lint-public-host-paths.sh`（実行権あり、shebang `#!/usr/bin/env bash`）
- Modify: `test-build.sh`（`run_launcher_tests` の `test-lint-ruff.sh` の `check` の直後に 1 行）
- Modify: `README.md`（「変更後の確認」の `lint.sh` の説明の段落。今 884 行目）

**Interfaces:**
- Produces: `check_public_host_paths()`。引数なし。カレントディレクトリをリポジトリの root として検査する。
  - 当たりが無ければ rc 0 で何も出さない。
  - 当たった行ごとに標準エラー出力へ `ERROR: 公開の文書（docs/superpowers/）に保守者のホストのパスがあります: <ファイル>:<行>: <行の中身>` を 1 行出して rc 1。
  - `git ls-files` が失敗したら `ERROR: docs/superpowers/ のファイルを git ls-files で集められません` で rc 1。
  - grep が rc 2 なら `ERROR: docs/superpowers/ のファイルを読めません` で rc 1。

- [ ] **Step 0: 変更前の lint の出力を取る**

Run: `base_out=$(mktemp); ./lint.sh > "$base_out" 2>&1; echo "lint_rc=$?"; cat "$base_out"`
Expected: `lint_rc=0`、最後の行が `lint OK`。`$base_out` のパスを Step 6 まで控える。rc 0 でなければ、変更の前から壊れているので止まって承認者に報告する。

- [ ] **Step 1: 失敗する試験を書く**

`tests/test-lint-public-host-paths.sh` は `tests/test-lint-ruff.sh` の形に揃える: `sed -n '/^check_public_host_paths()/,/^}/p' "$ROOT/lint.sh"` で関数を抜き出した harness を作り、`env -i PATH="$PATH" HOME="$tmp/home" LC_ALL=C.UTF-8` で走らせる（`GIT_DIR` などを受け継がない）。各ケースは新しい一時ディレクトリで `git init -q` し、`docs/superpowers/plans/` にファイルを置く。`check <名前> <条件>` で ok/FAIL を出し、最後に件数を出し、FAIL が 1 件でもあれば rc 1。当たりの文字列は試験の中で組み立てる（例 `p='~/Pro''jects/c3c'`）。`'~/…'` の形の文字列に SC2088 が出たら、理由付きの `# shellcheck disable=SC2088` を置く。

| 名前 | 置くもの | 期待 |
| --- | --- | --- |
| `clean` | 追跡済みのファイルに `<checkout>`・`~/.claude`・`~/.agents/skills`・`~/Projects/…`・`~/bin/…`・`~/data/pair`・`~/vault`・`$home/obsidian-vault`・`obsidian-vault-example` | rc 0、stderr 空 |
| `each_form` | 追跡済みのファイルの 1〜4 行目に、c3c の checkout・worktree の置き場の下・ホームの bin の下の c3c・ホームの下の vault の形を 1 行ずつ。5 行目に 2 つの形を 1 行に | rc 1、`:1:`〜`:5:` の ERROR がちょうど 5 行 |
| `multi_file` | 追跡済みの `a.md`（当たり無し）と `b.md`（1 つの形） | rc 1、ERROR は `b.md:1:` の 1 行だけ |
| `untracked_hit` | `git add` しないファイルに 1 つの形 | rc 1、そのファイル名の ERROR |
| `ignored_skip` | `.gitignore` に入れたファイルに 1 つの形 | rc 0 |
| `outside_skip` | `README.md`（`docs/superpowers/` の外）に 1 つの形 | rc 0 |
| `symlink_skip` | 1 つの形を含む `README.md` を指す symlink を `docs/superpowers/plans/link.md` に置いて追跡 | rc 0、stderr 空 |
| `deleted_tracked` | 当たりの無いファイルを `git add` してから `rm` | rc 0、stderr 空 |
| `space_in_name` | 名前が `tail.md `（末尾に空白）と `a b.md` のファイルにそれぞれ 1 つの形 | rc 1、`tail.md :1:`（空白を残した名前）と `a b.md:1:` の ERROR |
| `regex_self_quote` | Global Constraints の正規表現の文字列そのものを書いたファイル | rc 0 |
| `nul_in_file` | 1 行目に 1 つの形と NUL のバイトを含むファイル（`printf` で作る） | rc 1、そのファイルの `:1:` の ERROR が 1 行（`Binary file` の文が出ない）、stderr に NUL のバイトが残る（`od -An -tx1 "$tmp/err" \| grep -qw 00`） |
| `no_dir` | `docs/superpowers/` が無いリポジトリ | rc 0、stderr 空 |
| `not_git` | git でない一時ディレクトリ | rc 1、`git ls-files で集められません` を含む |
| `grep_error` | 1 つの形のファイルを置き、PATH の先頭に `exit 2` する偽の grep | rc 1、`読めません` を含む |
| `wired` | `$ROOT/lint.sh` を読む | `check_public_host_paths || status=1` の行がちょうど 1 行あり、その直前の行が `python3 -I tests/md-anchors.py --git || status=1` |

- [ ] **Step 2: 試験が落ちることを確かめる**

Run: `bash tests/test-lint-public-host-paths.sh`
Expected: rc 1、15 件すべて FAIL（関数がまだ無いので harness の呼び出しが rc 127 になり、`wired` も行が無い）。

- [ ] **Step 3: `lint.sh` に `check_public_host_paths()` を足し、本体に配線する**

- 正規表現は Global Constraints の文字列を関数の中の `local` に置き、括弧の理由をコメントに 1 行書く（SC2088 は理由付きで disable）。
- 関数のコメントに「試験が `sed` で `^check_public_host_paths()` から行頭の `}` までを抜き出すので、開始と終了の行の形を変えず、中に行頭の `}` を置かない」と書く。
- 対象の集め方: `exec {fd}< <(git ls-files -z -co --exclude-standard --deduplicate -- docs/superpowers/)` の直後の文で `pid=$!` を取り、`while IFS= read -r -d '' -u "$fd" f; do …; done` で全部読み、`exec {fd}<&-` で閉じてから `wait "$pid"` で git の終了コードを取る。0 以外なら上の ERROR で rc 1（`$(...)` で変数に取らない。NUL が落ちる）。`[[ -f "$f" && ! -L "$f" ]]` のものだけ配列に入れる。0 件なら rc 0。
- `grep -anHE -- "$re" "${files[@]}"`（`-a` は NUL を含むファイルも行で出すため）。rc 0 は各行を ERROR の形に整えて rc 1、rc 1 は rc 0、それ以外は読めない ERROR で rc 1。ERROR の `<行の中身>` は grep が出したままで、制御文字をエスケープしない（対象は自分たちの公開の文書で、出すのは lint の標準エラー出力だけのため）。

- [ ] **Step 4: 試験が通ることを確かめる** **REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（通らなければその場で原因を調べる）

Run: `bash tests/test-lint-public-host-paths.sh`
Expected: 15 件すべて `ok`、rc 0。

- [ ] **Step 5: `test-build.sh` に配線し、README を直す**

- `test-build.sh`: `check "lint の公開の文書のホストのパスの検査（決め打ちの形・行ごと・未追跡も見る・gitignore と外と symlink は見ない・自分を引用しても当たらない・git の外と読めないときは落ちる・配線）" bash "${SCRIPT_DIR}/tests/test-lint-public-host-paths.sh"`
- README: `lint.sh` の説明の段落の、実行する検査の列挙に「公開の計画と設計（`docs/superpowers/`）に保守者のホストの置き場のパスが無いことの検査」を足す。その段落のアンカーの検査の説明の後に、2〜3 文で次を書く: 対象（追跡済み・未追跡、gitignore 対象と symlink を除く）、決め打ちの形であること（ホームの下のプロジェクトの置き場、起動口、vault）、Review Focus の「検査しない形」。README にも正規表現に当たる文字列を書かない。

- [ ] **Step 6: 今の文書で lint が落ちることを確かめる（置き換えの前）** **REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（下の Expected と違えば、その場で原因を調べる）

Run: `out=$(mktemp); ./lint.sh > "$out" 2>&1; echo "lint_rc=$?"; cat "$out"; m='公開の文書（docs/superpowers/）に保守者のホストのパスがあります'; grep -c "$m" "$out"; diff <(grep -v -e "$m" -e '^lint NG: ' "$out") <(grep -v '^lint OK$' "$base_out"); echo "diff_rc=$?"`
Expected:
- `lint_rc=1`、件数 `24`。
- `diff_rc=1` で、差分は次の 2 つだけ（この ERROR の 24 行と `lint NG` の行を除くと、ほかは Step 0 の変更前の出力〈`lint OK` の行を除く〉と同じ。ほかの検査の失敗も警告も増えていない）: `対象スクリプト (N):` の行の N が 1 増える、その一覧に `  tests/test-lint-public-host-paths.sh` の行が 1 行増える（新しい試験が shellcheck の対象に入るため。`lint.sh` の `printf '  %s\n' "${scripts[@]}"`）。
- 当たりの 24 行（`$out` の ERROR の行で確かめる。行番号は 0e54b10 のもの。どれも `docs/superpowers/` の下）:
  `plans/2026-09-13-codex-exec-recipe-100.md:177`、`plans/2026-09-14-shared-instruction-paths-99.md:3,144,148,228,231`、`plans/2026-09-23-issue150-codex-audit-scope.md:13`、`plans/2026-09-24-issue149-gitconfig-empty-fallback.md:13`、`plans/2026-09-26-issue163-claude-project-gate.md:1864`、`plans/2026-09-27-rename-legacy-identifiers-stage1.md:1235`、`plans/2026-12-06-claude-bypass-optin-278/claude-initial.md:72`、`plans/2026-12-06-claude-bypass-optin-278/plan-initial.md:13,129`、`plans/2026-12-14-approval-record-tidy-300-302.md:25`、`plans/2026-12-14-approval-record-tidy-300-302/plan-initial.md:25`、`plans/2026-12-15-ledger-newline-308.md:21,164`、`plans/2026-12-15-ledger-newline-308/plan-initial.md:21`、`plans/2026-12-15-signal-wait-record-309.md:21`、`plans/2026-12-15-signal-wait-record-309/plan-initial.md:21`、`plans/2026-12-16-pwd-attributes-316.md:175,176,177`、`specs/2026-12-12-remove-codex-interactive-design.md:107`。
- 計画の写し（下の節）を Task 1 の前に commit していれば、写しは当たらない（当たれば写しを直す）。

- [ ] **Step 7: Commit**

```bash
git add -- lint.sh tests/test-lint-public-host-paths.sh test-build.sh README.md
git commit -m "lint: 公開の計画・設計に保守者のホストのパスがあれば落とす（#324）"
```

### Task 2: 当たりの 24 行と、ユーザー名を含む 1 か所を置き換える

**Files:**
- Modify: Task 1 Step 6 の 16 ファイル、`docs/superpowers/plans/2026-10-18-dev-mods-ro-201.md`、設計 `docs/superpowers/specs/2026-12-16-public-plan-host-paths-324-design.md`

**Interfaces:**
- Consumes: Task 1 の `check_public_host_paths`（`./lint.sh` 経由）

- [ ] **Step 1: 置き換える**

ファイルごとの形（Global Constraints の置き換えの語。文の意味は変えない）:
- #100 の計画 177 行目: ホームの下の vault の参照 → `@~/vault`。
- #99 の計画 3・144・148・153・228・231 行目: vault の名前を、`~/` の側も `/home/node/` の側も `/home/<host user>/`・`/home/<user>/` の側もすべて `vault` に（75・78 行目の試験の値は残す）。
- #150・#149 の計画 13 行目: worktree の置き場 → `<worktrees>/c3c-issue150`・`<worktrees>/c3c-issue149`。
- #163 の計画 1864 行目（コードブロック）: `for r in "$checkout" "$findsummits" "$sotlas_frontend"; do …`。ブロックの直前の行（1862 行目の Step の見出しの後）に「`checkout`・`findsummits`・`sotlas_frontend` はそれぞれの checkout のパス。」の 1 文を足す。
- 改名の計画 1235 行目: `c3c --check "$findsummits"`（findsummits の checkout のパス）。
- #278 の `claude-initial.md` 72 行目: 地の文の c3c の checkout → `<checkout>`、grep のコマンドの中 → `"$checkout/Dockerfile.claude"`（`checkout` は c3c の checkout のパス）。
- #278 の `plan-initial.md` 13 行目: 地の文 → `<checkout>`。129 行目: `"$checkout/c3c" -b claude <dir>`（`checkout` は main の c3c の checkout のパス）。
- #300-302・#308・#309 の計画とその `plan-initial.md` の 21・25 行目: 地の文の c3c の checkout → `<checkout>`、起動口 → `<launcher>`。
- #308 の計画 164 行目: 台帳のパス → `<vault>/knowledge/モデル別の実績-本運用-2026-12.md`。
- #316 の計画 175 行目: 括弧の中を「`$checkout`。c3c 自身の checkout のパス」に。176・177 行目: `--check "$checkout"`。
- spec 107 行目: `$ c3c codex ~/work/foo`。
- #201 の計画 83 行目: grep の式の中のユーザー名を含むホームの絶対パス → `/home/<user>`。
- 設計 12 行目の「`/home/<user>` の形の絶対パス（今は 0 件。…）」を「`/home/<名前>` の形の絶対パス（2026-10-18 の計画の 1 か所は手で置き換えた。試験の値の `/home/node` などと見分ける規則が要り、名前を書けば公開の lint に載るので、検査しない）」に、目的の節の「ユーザー名は入っていない」を「ほとんどは `~` で始まる形で、ユーザー名を含むのは 1 か所」に直す。

- [ ] **Step 2: lint が通ることを確かめる** **REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（通らなければその場で原因を調べる）

Run: `./lint.sh; echo "lint_rc=$?"`
Expected: `lint OK`、`lint_rc=0`、警告なし（コンテナで走らせたときの版の WARNING と Compose の省略は root `AGENTS.md` の例外のとおり報告する）。

- [ ] **Step 3: 差分が置き換えだけであることを確かめる**

Run: `git diff --stat` と `git diff --word-diff=plain -- docs/superpowers/` と `grep -F 'for r in "$checkout"' docs/superpowers/plans/2026-09-26-issue163-claude-project-gate.md | bash -n; echo "bash_n_rc=$?"`
Expected: 18 ファイル。変更は Step 1 に挙げた行（#99 は 153 行目を含む、#163 は足した 1 文を含む）だけで、消えた語は保守者の置き場の形・#99 と #100 の vault の名前・ユーザー名、足した語は置き換えの語と変数の説明の文だけ。`bash -n` は rc 0 で何も出さない。`git grep -nE '/home/[a-z]' -- docs/superpowers/` の当たりが `/home/node`・`/home/u/`・`/home/hostuser-probe`・`$ROOT/home` の形だけ。

- [ ] **Step 4: Commit**

```bash
git add -- docs/superpowers/plans/2026-09-13-codex-exec-recipe-100.md docs/superpowers/plans/2026-09-14-shared-instruction-paths-99.md docs/superpowers/plans/2026-09-23-issue150-codex-audit-scope.md docs/superpowers/plans/2026-09-24-issue149-gitconfig-empty-fallback.md docs/superpowers/plans/2026-09-26-issue163-claude-project-gate.md docs/superpowers/plans/2026-09-27-rename-legacy-identifiers-stage1.md docs/superpowers/plans/2026-10-18-dev-mods-ro-201.md docs/superpowers/plans/2026-12-06-claude-bypass-optin-278/claude-initial.md docs/superpowers/plans/2026-12-06-claude-bypass-optin-278/plan-initial.md docs/superpowers/plans/2026-12-14-approval-record-tidy-300-302.md docs/superpowers/plans/2026-12-14-approval-record-tidy-300-302/plan-initial.md docs/superpowers/plans/2026-12-15-ledger-newline-308.md docs/superpowers/plans/2026-12-15-ledger-newline-308/plan-initial.md docs/superpowers/plans/2026-12-15-signal-wait-record-309.md docs/superpowers/plans/2026-12-15-signal-wait-record-309/plan-initial.md docs/superpowers/plans/2026-12-16-pwd-attributes-316.md docs/superpowers/specs/2026-12-12-remove-codex-interactive-design.md docs/superpowers/specs/2026-12-16-public-plan-host-paths-324-design.md
git diff --cached --stat
git commit -m "docs: 公開の計画・設計からホストのパスを外す（#324）"
```

`git diff --cached --stat` が Step 3 と同じ 18 ファイルだけであることを確かめてから commit する（違えば `git restore --staged` で外して止まる）。

### Task 3: 検証と PR

- [ ] **Step 1: 必須の検証** **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh` と `./test-build.sh --launcher-only`（新しい試験はこの中で走る。コンテナでは README「変更後の確認」の TMPDIR の注意に従う）。
Expected: どちらも rc 0、`--launcher-only` のログに Task 1 Step 5 の `check` の行が PASS。走らせなかったものは `not run` と理由を書く。

- [ ] **Step 2: PR を作る** **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

push して PR を作る選択肢を名前で選ぶ。push の前に承認者に確かめる。PR 本文:
- `Closes #324`、変更の要約、検証結果。
- 守りの結論: 公開の `lint.sh` に決め打ちの形の検査を足した（2026-12-16 jj1xgo が選んだ）。検査しない形。
- 完了の条件を Issue の grep から lint の検査に替えた理由（Context）。
- 過去の commit は書き換えていないこと。ユーザー名を含む 1 か所も過去の commit には残ること。
- 区分と計画レビューの要約、署名 `— <実際のモデル名> (c3c)`。

PR 後の二重レビュー（Claude・Sol・Astra）は、作成に関わっていない対話セッションが行う（handover で渡す）。

## 検証のまとめ

- `bash tests/test-lint-public-host-paths.sh` 15 件 ok。
- 置き換えの前に `./lint.sh` が 24 行で落ち、置き換えの後に通る。
- `./test-build.sh --launcher-only` rc 0。CI（lint とビルド不要のテスト）成功。

## 計画の写し

承認の直後、Task 1 の前に行う（plan-review 手順 7）。
- この計画を `docs/superpowers/plans/2026-12-16-public-plan-host-paths-324.md` に、計画レビューの版と生の出力（`plan-initial.md`・`claude-initial.md`・`sol-initial.md`・`astra-initial.md`、確認限定巡があればその出力）を `docs/superpowers/plans/2026-12-16-public-plan-host-paths-324/` に写す。
- 写す前に、ホストの絶対パス（計画ファイル・一時の出力のパス）・認定の印・セッションの ID を外す。
- 写した後、写したファイルだけについて、次の 2 つの grep をかけ、当たりを 1 つずつ目で見る（括弧は、式そのものに当たらないようにするため）。
  - 1 つ目（0 件であること）: Global Constraints の正規表現での `grep -nE`（式は Global Constraints からそのまま取り、ここには書かない）
  - 2 つ目: `grep -nE '/home/[a-z]|/tmp/[a-z]|canary[-]2|sessio[n]|~[/]'`
- 2 つ目で認めてよい当たりは次だけ。ほかの当たり（ホストの置き場や一時の出力を指すパス、認定の印、セッションの ID）は外してから commit する。
  - コンテナの中のホーム（名前が node のもの）と、山括弧で伏せたホームの形。
  - セッションという語の一般の用法（ID が続かないもの）。
  - 製品の既定の置き場（ホームの下の .claude・.agents・.local/state/c3c など）、Global Constraints の置き換えの語（ホームの下の vault・work/foo）、点検の手順の三点リーダーで省いた形。
- 写したファイルだけを `git add -- <写したファイル>` で commit する。

## 計画レビューの記録

- Self-Review: Task 1 Step 2 の Expected（関数が無いときの落ち方）を実際の rc 127 に合わせて直した。スキルの指定・名前の一致・仮置きは指摘なし
- 版: `plan-initial.md` `2026-12-16-public-plan-host-paths-324/plan-initial.md`
- Claude（claude-opus-5-5、headless、所要 257 秒）: 修正後に渡せる。生の出力 `2026-12-16-public-plan-host-paths-324/claude-initial.md`
  - I1 `$(...)` で NUL が落ちて 0 件で通る、試験がファイル 1 つだけ → 採用（プロセス置換と `wait "$!"` に固定、`multi_file`）
  - I2 `IFS=` が無く頭の空白が落ちる → 採用（`IFS=`、`space_in_name`）。承認の後に確かめると、git の出力は `docs/` で始まるので頭の空白は落ちず、落ちるのは名前の末尾の空白だった。試験の名前を末尾に空白のある `tail.md ` に直した（頭の空白の名前では `IFS=` が無くても通るため）
  - I3 ユーザー名を含むホームの絶対パスが 1 か所ある（設計の「0 件」が誤り） → 採用（Task 2 で置き換え、設計を直し、Context と PR 本文に書く。lint には足さない）
  - I4 #99 の vault の名前の例が食い違う → 採用（同じ例の全部を `~/vault`・`vault` にそろえ、153 行目も対象に）
  - I5 完了の条件の変更が PR の Step に埋まっている → 採用（Context に書いた）
  - M1 SC2088 → 採用。M2 `wired` の位置 → 採用。M3 衝突中の重複 → 採用（`--deduplicate`）。M4 `env -i` → 採用。M5 関数の形のコメント → 採用。M6 #308 の 164 行目の形 → 採用（ファイルごとの形を書いた）。M7 想定外のときの扱い → 採用（Task 1 Step 4・Task 2 Step 2 に systematic-debugging）。M8 写しの確かめの grep の自己一致 → 採用（認めてよい当たりを書いた）
- Codex（gpt-6.2-sol、所要 172 秒）: 修正後に渡せる。生の出力 `2026-12-16-public-plan-host-paths-324/codex-sol-initial.md`
  - C1 `$(...)` で NUL が落ちる → 採用（Claude I1 と同じ）
  - C2 `<…>` をコマンドに入れると壊れる、#99 の例の食い違い → 採用（コマンドの中は変数、#99 は `~/vault`、`bash -n` の確かめ）
  - I1 `[[ -f ]]` が symlink を辿る、NUL を含むファイルで行が出ない → 採用（`! -L`、`grep -a`、`symlink_skip`）
  - I2 Step 6 のコマンドが出力を捨てる → 採用（全出力を保存して rc・件数・ほかの ERROR を見る）
  - I3 写しの点検の時期と自己一致 → 採用（Task 1 の前に固定、写しだけに 2 つの grep、`git add` を写しと対象に絞る）
  - I4 commit の承認の範囲 → 採用（Context に書いた）
  - M1 スキルの指定の位置 → 採用（Step の先頭へ、Task 3 Step 2 に順を書いた）。M2 Task 3 の繰り返し → 採用（Task 3 は `./lint.sh` と `--launcher-only` だけ）
- Codex（gpt-6.3-astra、所要 153 秒）: 修正後に渡せる。生の出力 `2026-12-16-public-plan-host-paths-324/codex-astra-initial.md`
  - I1 `$(...)` で NUL が落ちる → 採用（Claude I1 と同じ）
  - I2 symlink を辿る → 採用（Sol I1 と同じ）
  - I3 Step 6 のコマンド → 採用（Sol I2 と同じ）
  - I4 #163 の `for` が壊れる、#99 の例の食い違い → 採用（Sol C2 と同じ）
  - I5 写しの点検 → 採用（Sol I3 と同じ）
  - M1 行ごとに 1 件 → 採用（`each_form` の 5 行目）。M2 grep の rc 2 と空の場合 → 採用（`grep_error`・`no_dir`）。M3 commit の対象と順 → 採用。M4 スキルの指定の位置 → 採用
- 確認限定巡 1: Codex（gpt-6.2-sol、C1・C2・I1・I2・I3・I4、所要 75 秒）→ C2・I4 は直った。C1（専用の fd と PID の保存）、I1（制御文字の扱いと NUL の試験）、I2（ほかの失敗を `ERROR|WARNING|NG` で拾いきれない）、I3（点検の式の自己一致、相対表記の目視、Task 2 の `git add`）は残り → 反映（`exec {fd}<` と `pid=$!`、`nul_in_file` と制御文字を出すままにする旨、Step 0 の変更前の出力との `diff`、写しの点検に `~/` と認めてよい当たり、`git diff --cached --stat`）。生の出力 `2026-12-16-public-plan-host-paths-324/codex-sol-confirm1.md`
- 確認限定巡 1: Codex（gpt-6.3-astra、I1〜I5、所要 42 秒）→ I1・I2・I4・I5 は直った。I3（ほかの検査の失敗を見落とす）は残り → 反映（Sol I2 と同じ）。生の出力 `2026-12-16-public-plan-host-paths-324/codex-astra-confirm1.md`
- 確認限定巡 2: Codex（gpt-6.2-sol、C1・I1・I2・I3、所要 47 秒）→ C1・I2 は直った。I1（NUL が診断に残ることを試験が見ていない）、I3（点検の式が自分の行に当たる、Task 2 の `git add` が広い）は残り → 反映（`nul_in_file` に stderr の NUL の確かめ、点検の式を括弧で自分に当たらない形に、`git add` を 18 ファイルの明示に）。生の出力 `2026-12-16-public-plan-host-paths-324/codex-sol-confirm2.md`
- 確認限定巡 2: Codex（gpt-6.3-astra、I3、所要 35 秒）→ I3 は残り（新しい試験のスクリプトで lint の「対象スクリプト」の件数と一覧が変わり、`diff_rc=0` にならない。lint.sh 217〜218 行目で確かめた）→ 反映（Step 6 の Expected を、差分がその 2 行だけ、に直した）。生の出力 `2026-12-16-public-plan-host-paths-324/codex-astra-confirm2.md`
- 確認限定巡 3: Codex（gpt-6.2-sol、I1・I3、所要 38 秒）→ I1 は直った。I3（点検の行の説明の語に点検の式が当たる）は残り → 反映（写しの節の本文から、2 つ目の式に当たる語〈セッションの英語、ホームの下の形〉を除き、1 つ目の式は Global Constraints を指す形に。写しの節に 2 つ目の式をかけて 0 件を確かめた）。生の出力 `2026-12-16-public-plan-host-paths-324/codex-sol-confirm3.md`
- 確認限定巡 3: Codex（gpt-6.3-astra、I3、所要 44 秒）→ 直った、実装に渡せる。生の出力 `2026-12-16-public-plan-host-paths-324/codex-astra-confirm3.md`
- 確認限定巡 4: Codex（gpt-6.2-sol、I3、所要 26 秒）→ 直った、実装に渡せる。生の出力 `2026-12-16-public-plan-host-paths-324/codex-sol-confirm4.md`
- 確認限定巡 1: Claude（claude-opus-5-5、`--resume`、I1〜I5、所要 13 秒）→ 5 件とも直った、実装に渡せる。生の出力 `2026-12-16-public-plan-host-paths-324/claude-confirm1.md`

区分: 通常（`lint.sh` と試験・README・公開の文書の変更。開発の道具の検査を足すが、セキュリティ境界・`~/.claude`・hook・秘密の経路には触れない）
推奨実装: Sonnet（判定順の 6。置き換えの形と試験の表まで決まっていて、設計判断は残らない。コンテナでもホストでも進められる）
実装: Sonnet（jj1xgo 指定、2026-12-16。handover で新しいセッションへ渡す）
