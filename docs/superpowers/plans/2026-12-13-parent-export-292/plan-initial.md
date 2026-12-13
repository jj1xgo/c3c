# 親が export した名前と同じ c3c の内部の変数を子に出さない（#292）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 親が c3c の内部の変数と同じ名前（例: `name`・`BUILD`）を export していても、c3c がその名前に代入した値を、子のプロセス（`podman`・`podman compose` など）の環境に出さない。

**Context:** bash は、環境から受け取った変数に export を付けたままにし、関数の `local` もその export を受け継ぐ。このため、親が同じ名前を export していると、c3c の値が子に出る（#292。#291 の計画レビューで Codex が見つけ、#291 の `set +a` では防げない）。グローバル変数も同じ型で漏れる（`env -i BUILD=x bash -c 'BUILD=0; printenv BUILD'` が `0`。2026-12-13、bash 5.3.15）。今わかっている値は秘密ではなく、実害も見つかっていない。ただ c3c は「子に渡す値は `export` かコマンドの前の代入で明示する」（`docs/development-invariants.md` の #291 の項）としており、この件はその例外になっている。

**Architecture:** `c3c` の冒頭の `set +a`・`export -n SHELLOPTS` の直後（最初の代入より前）に、内部の変数の名前の一覧を 1 つの `export -n` の文で置く。一覧は「c3c が代入していて、`export` していない名前」全部にする。一覧の漏れと誤った名前は、c3c の本文から代入される名前を取り出す静的な試験で落とす。仕組みが効いていることは、偽の podman で、一覧の名前を親が export した起動と、しない起動の子の環境を比べて確かめる。

**確かめた事実（2026-12-13、bash 5.3.15、計画者）:**
- 冒頭で `export -n name` を打つと、その後の `local name` もグローバルの代入も子に出ない。環境に無い名前への `export -n` は、`set -eu` の下でも終了コード 0 で通る。`export -n` の後の `readonly name=z` も子に出ない。
- `local +x name` は使えない（局所の export は外れるが、親の値 `parent` が子に出る）。
- 素朴な正規表現の試作は、コマンドの前の代入（`LC_ALL=C sort`、`CDPATH='' cd`、`\` で続く行の `CONTEXT=… C3C_DIR=… \` + `podman compose`）を内部の名前と誤り、`export A=x B=y` の 2 つ目を取りこぼした。取り出しには、下の Task 1 の規則と単体試験が要る。
- `CONTEXT`・`C3C_DIR`・`CACHEBUST`・`CODEX_CACHEBUST` は、コマンドの前の代入だけで compose に渡している（グローバルには代入しない）。`ASSET_HASH`・`BASE_IMAGE` はグローバルにも代入し、compose にはコマンドの前の代入で渡す。
- `.c3c/env` の許可リスト（`ENV_FILE_ALLOWED_KEYS`）の名前と README「環境変数」節の表の名前は、試作の内部の名前に入らなかった。

**Tech Stack:** bash（`c3c`）、Python unittest（偽の podman）、podman 5.8.10・podman-compose 1.6.0（実機）。

**Spec:** `docs/superpowers/specs/2026-12-13-parent-export-292-design.md`（ブランチ `worktree-parent-export-292`、4b5d1fe。jj1xgo が 2026-12-13 に承認。承認直後に計画者が下の 2 点を直す）

**作業場所:** worktree `<checkout>/.claude/worktrees/parent-export-292`（ブランチ `worktree-parent-export-292`。origin/main 43156d4 から作成済み。以下 `<worktree>`）。普段の checkout（`<checkout>`）は main のまま触らない（ほかのプロジェクトの起動にも `<checkout>/c3c` を使うため）。この計画ファイルは承認の後、`docs/superpowers/plans/2026-12-13-parent-export-292.md` に写して commit する。

**単体試験の走らせ方:** `<worktree>` で `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル名>' -k <クラス名> -v`。

## Global Constraints

- コードを変える計画なので、Task 1 の前に **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development を読み込む。
- `c3c` を変える前に、`docs/development-invariants.md` の「環境変数」節と、`**c3c**` の下の #291 の項（受け継いだ allexport を切る）・#282 の項を読む（root `AGENTS.md`）。
- 子に渡す名前（`export` している名前、コマンドの前の代入で渡す名前）の受け渡しを変えない。親が export した、c3c が代入しない名前（`PATH`・`XDG_RUNTIME_DIR`・`CONTAINER_HOST`・proxy の変数・`PODMAN_COMPOSE_PROVIDER`・`CLAUDE_CODE_VERSION` など）は今までどおり子に渡す。
- 普段の起動（親が内部の名前を export していない起動）の子の環境を変えない。
- 冒頭の `MAIN_RUN_CONTAINER_NAME=""` と `export -n MAIN_RUN_CONTAINER_NAME`（36 行目付近）は残す（#282 の不変条件の文面が指すため。一覧と重なるが害は無い。計画者の判断）。
- `local` の名前を変えない（方式 B は採らなかった）。子の環境を許可リストから組み立て直さない（方式 C）。
- c3c が親の環境から内部の名前を読んでしまう件（親の値で c3c の動きが変わる件）を見つけても、この計画では直さない。止まって承認者に報告する（範囲の外。別の Issue の候補）。
- コンテナの中のスクリプト（`entrypoint.sh` など）と `lint.sh` は変えない。
- 編集のたびに `./lint.sh` を走らせ、終了コード 0・警告ゼロにする。shellcheck・ruff の版が CI と違う WARNING を例外にできるのは、README「変更後の確認」節が想定内とする場合（コンテナの中の開発イメージ）だけで、その場合は報告に版を書く。ホストで版の違いの WARNING が出たら、版を書いて承認者に報告する。Compose の検査か ruff の検査を飛ばしたときは、`rc=0` でもその検査を理由付きで `not run` と書く。
- 文書は日本語で書く（README「表記」）。公開の文書にホストの絶対パスを書かない。

## Review Focus

1. **利用者が export した、c3c が使わない名前が子から消えない:** `LC_ALL`・`CDPATH`・`IFS`・`PATH`・`TZ` や `.c3c/env` の許可リストの名前が一覧に入ると、利用者の環境が podman に渡らなくなる。→ Task 1 の `test_list_excludes_parent_names`（静的）と、Task 1 の取り出しの単体試験（コマンドの前の代入を数えない）。
2. **コマンドの前の代入で compose に渡す名前が、export を外しても compose に届く:** `ASSET_HASH`・`BASE_IMAGE` は一覧に入るが、compose の呼び出しにはコマンドの前の代入で届く。→ Task 2 の `test_parent_exports_of_internal_names_do_not_reach_children`（`-b` の build の呼び出しの `ASSET_HASH`・`BASE_IMAGE` の値が普段の起動と同じ）。
3. **後から足した内部の変数が一覧から漏れる:** → Task 1 の `test_internal_names_list_matches_assignments`（一覧と取り出した名前の一致。取り出しの規則は単体試験で固める）。
4. **一覧の名前を親が export しても、c3c の動きが変わらない:** c3c が代入より前にその名前を読んでいると、呼び出しの列が変わる。→ Task 2 の試験の、呼び出しの引数の列の比較。違ったら止まって報告する（Global Constraints）。
5. **実物の bash と podman で、内部の名前を親が export した起動が普段どおり動く:** → Task 3。

---

### Task 1: 内部の名前の取り出しと、一覧の静的な検査

**Files:**
- Create: `tests/test_c3c_internal_names.py`
- Modify: `c3c`（`export -n SHELLOPTS`〈20 行目〉の直後に一覧の文）
- Modify: `test-build.sh`（1177 行目付近の `test_c3c_launch.py` の `check` の直前に、新しい試験の `check` の行）

**Interfaces:**
- Produces（Task 2 が `from test_c3c_internal_names import internal_names_list` で使う。どれも c3c の本文の文字列を受け取る）:
  - `assigned_names(text: str) -> set[str]`: 単独の代入文（`NAME=`・`NAME+=`・`NAME[…]=`）、`local`・`declare`・`typeset`・`readonly` の引数、`read` の変数、`for NAME in`、`printf -v NAME`、`mapfile`・`readarray` の配列の名前。コマンドの前の代入（同じ単純コマンドの後ろにコマンドの語がある代入。`\` で続く行を含む）は数えない。コメント、引用符の中（複数行の `'…'` を含む）、ヒアドキュメントの本文は読まない。
  - `exported_names(text: str) -> set[str]`: `export` の引数の名前（`export A B=1` の両方。`export -n` は数えない）。
  - `internal_names_list(text: str) -> list[str]`: c3c の一覧の文（1 行目がちょうど `export -n \` の文。c3c にこの形は 1 つだけ）の名前を、書かれた順に返す。その形の文が 1 つでなければ `ValueError`。
  - `PARENT_NAMES: frozenset[str]` と `is_parent_name(name: str) -> bool`: 一覧に入れてはいけない名前。固定の名前（`PATH`・`HOME`・`USER`・`LOGNAME`・`SHELL`・`TERM`・`TMPDIR`・`LANG`・`LANGUAGE`・`TZ`・`IFS`・`CDPATH`・`PWD`・`OLDPWD`・`SHELLOPTS`・`BASHOPTS`）と、接頭辞・接尾辞（`LC_`・`XDG_`・`CONTAINER_`・`CONTAINERS_`・`DOCKER_`・`PODMAN_`・`_proxy`・`_PROXY`）で決める。

- [ ] **Step 1: 取り出しの単体試験を書く**

`tests/test_c3c_internal_names.py` に `ShellNameExtractionTests` を作り、次の入力と期待を `subTest` で並べる（左が入力、右が `assigned_names` の値）。

| 入力 | 期待 |
|---|---|
| `FOO=1` | `{'FOO'}` |
| `FOO=1 BAR=2` | `{'FOO', 'BAR'}` |
| `LC_ALL=C sort file` | `set()` |
| `CONTEXT="$x" C3C_DIR="$y" \`（改行）`  podman compose up` | `set()` |
| `x=$(CDPATH='' cd -P -- "$d" && pwd -P)` | `{'x'}` |
| `local a b=1 c` / `local -a arr` / `readonly R=1` / `declare -g G` | `{'a','b','c'}` / `{'arr'}` / `{'R'}` / `{'G'}` |
| `IFS='\|' read -r id v rest <<<"$s"` | `{'id','v','rest'}` |
| `read -r -d '' item` | `{'item'}` |
| `for f in a b; do :; done` | `{'f'}` |
| `printf -v q '%q' "$s"` / `mapfile -t lines < f` | `{'q'}` / `{'lines'}` |
| `if t; then A=1; fi` / `[[ -n x ]] && B=1` / `arr+=(x)` / `m[k]=v` | `{'A'}` / `{'B'}` / `{'arr'}` / `{'m'}` |
| `cat <<'EOF'`（改行）`ZZ=1`（改行）`EOF` | `set()` |
| `python3 -c '`（改行）`obj=1`（改行）`'` | `set()` |
| `# Y=1` / `echo "W=1"` / `echo X=1` | `set()` |

`exported_names` は、`export A B=1` で `{'A','B'}`、`export -n C` で `set()`。`internal_names_list` は、`export -n \`（改行）`  A B \`（改行）`  C` で `['A','B','C']`、その形の文が無い本文と 2 つある本文で `ValueError`。`is_parent_name` は `LC_ALL`・`http_proxy`・`XDG_RUNTIME_DIR` で真、`name`・`BUILD` で偽。

- [ ] **Step 2: c3c の本文に対する試験を書く**

同じファイルに `C3cInternalNamesTests` を作る（`REPO / 'c3c'` を読む）。

- `test_internal_names_list_matches_assignments`: `set(internal_names_list(t)) == assigned_names(t) - exported_names(t)`。違ったら、足りない名前と余分な名前を分けてメッセージに出す。
- `test_internal_names_list_has_no_duplicates`: 一覧に同じ名前が 2 回無い。
- `test_list_excludes_parent_names`: 一覧に、`is_parent_name` が真の名前と、c3c の `ENV_FILE_ALLOWED_KEYS=(…)` の名前が無い。
- `test_compose_names_in_list_are_passed_by_prefix`: `compose*.yml` の `${NAME` の名前のうち一覧にあるもの（`ASSET_HASH`・`BASE_IMAGE` の見込み）が、どれも c3c の中でコマンドの前の代入として書かれている（`NAME="$…"` の後ろに同じ単純コマンドが続く形が 1 つ以上ある）。

- [ ] **Step 3: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v`
Expected: `ShellNameExtractionTests` は、取り出しを書く前なので全部 FAIL か ERROR。`C3cInternalNamesTests` は、一覧の文が無いので `ValueError` で ERROR。

- [ ] **Step 4: 取り出しを書き、単体試験を通す**

`assigned_names` などを同じファイルに書く。行をまたいで、引用符・コメント・ヒアドキュメントの状態を追う小さな字句の読み取りで、引用符の中とコメントを空白に置き換えてから、単純コマンドの切れ目（行頭・`;`・`&&`・`||`・`|`・`(`・`{`・`then`・`do`・`else`・`elif`・`if`・`while`・`until`・`!`・`$(`）の後の語を見る。`\` で続く行は 1 行につなげて読む。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -k ShellNameExtraction -v`
Expected: 全部 ok。

- [ ] **Step 5: c3c に一覧の文を置く**

`export -n SHELLOPTS` の次の行（`trap 'exit 1' INT` より前）に、注記と `export -n \` で始まる文を置く。名前は `assigned_names − exported_names` の値を、グローバル（大文字）と小文字・`_` 始まりに分けて、それぞれ ABC 順に並べる。

注記に書くこと:
- 親が同じ名前を export していると、bash はその export を残し、関数の `local` も受け継ぐので、c3c の値が子に出る（#292）。だから最初の代入より前に、内部の変数の名前の export を外す。
- 一覧は「c3c が代入していて `export` していない名前」全部。変数を足したら、ここにも足す（`tests/test_c3c_internal_names.py` が一致を確かめる）。
- 子に渡す値は `export` かコマンドの前の代入で明示する（#291 の注記と同じ）。

#291 の注記の「親が同名の変数に付けた export は残る（#292）。」は、この文で外すことに書き換える。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v; ./lint.sh; echo rc=$?`
Expected: 試験は全部 ok。`rc=0`、警告ゼロ（Global Constraints の例外を除く）。
`test_list_excludes_parent_names` か `test_compose_names_in_list_are_passed_by_prefix` が落ちたら、その名前と c3c の該当行を書き残して止まり、承認者に報告する（子に渡す名前の扱いを決め直すことになるため）。

- [ ] **Step 6: test-build.sh に足す**

`test_c3c_launch.py` の `check` の直前に、`check "c3c の内部の変数の名前の一覧（代入される名前との一致・親の名前を含めない・#292）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_c3c_internal_names.py"` を足す。

Run: `./lint.sh; echo rc=$?`
Expected: `rc=0`、警告ゼロ。

- [ ] **Step 7: commit**

```bash
git add tests/test_c3c_internal_names.py c3c test-build.sh
git commit -m "fix: 親が export した名前と同じ内部の変数の export を冒頭で外す（#292）"
```

（commit メッセージの末尾には、そのセッションの attribution の行を付ける。）

### Task 2: 子の環境の比較試験と文書

**Files:**
- Modify: `tests/test_c3c_launch.py`（`MainRunNameTests`。`exported_names()`〈1594 行目付近〉の近く）
- Modify: `docs/development-invariants.md`（#291 の項〈18 行目〉の末尾の文）
- Modify: `README.md`（「環境変数」節の 196 行目の段落、「変更後の確認」節の `c3c` 入口の段落〈889 行目付近〉）

**Interfaces:**
- Consumes: Task 1 の `internal_names_list(text: str) -> list[str]`。偽の podman の `self.calls[i]['args']`・`['env']`・`['env_keys']`、`self.exported_names(env_extra)`、`self.main_name()`、`self.run_c3c()`。

- [ ] **Step 1: 試験を書く**

`MainRunNameTests.test_parent_exports_of_internal_names_do_not_reach_children` を足す。

- `parent = {name: 'parent-292' for name in internal_names_list((REPO / 'c3c').read_text())}`。
- 本起動（`self.exported_names({})` と `self.exported_names(parent)`）で、呼び出しごとの `(args[:2], env_keys)` の列が等しい。`stop` の呼び出しがあることも確かめる。
- どの呼び出しの `env_keys` にも、`parent` の名前が無い（集計して `assertEqual(leaks, [])`。漏れた名前と呼び出しが見えるようにする）。
- `-b` の起動（`self.state = {'image_exists': True}` の上で `self.run_c3c('-b', str(self.proj), env_extra=…)`）でも、`parent` を渡したときと渡さないときで、呼び出しの引数の列と `env_keys` の列が等しく、compose の build の呼び出しの `env` の `ASSET_HASH`・`BASE_IMAGE` の値が等しい。
- 試験の注記に、#291 の `test_inherited_allexport_does_not_export_name` との違い（こちらは親が同じ名前を自分で export する起動）を書く。#291 の試験の注記の「親が同じ名前を export しているときは、この対策の外（#292）。」は、この試験を指す文に替える。

- [ ] **Step 2: 一覧を外した c3c で落ちることを確かめる**

Task 1 で c3c を直して commit しているので、変異で確かめる。試験の土台は `setUp` で `REPO` の木を一時ディレクトリにコピーして使う（`tests/test_c3c_launch.py` の 319 行目付近）ので、作業ツリーの `c3c` の一覧の文から `name` だけを一時的に消して走らせ、終わったら `git checkout -- c3c` で commit 済みの版に戻す（`git status --short` が空になることを確かめる）。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k test_parent_exports_of_internal_names -v`
Expected: 変異の版では、`leaks` に `name` が出て FAIL する（`C3cInternalNamesTests` も一致の試験で落ちる）。戻した版では ok。
- 戻した版でも、呼び出しの引数の列の比較で FAIL したら、c3c が内部の名前を親の環境から読んでいる。その名前と呼び出しを書き残して止まり、承認者に報告する（Global Constraints）。
- `-b` の起動の与え方（偽の podman の状態）で FAIL したら、**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging。`tests/test_c3c_launch.py` の 1065 行目付近の `-b` の試験と照らして、与え方だけを直す。

- [ ] **Step 3: 文書を直す**

- `docs/development-invariants.md` の #291 の項の末尾の「親が内部の変数と同じ名前を自分で export しているときは、bash の `local` がその export を受け継ぐので、この対策では外れない（#292）。」を、次の項に分けて書き直す: 「内部の変数の export を外す（#292）: `export -n SHELLOPTS` の直後、最初の代入より前に、c3c が代入していて `export` していない名前全部に `export -n` を打つ。親が同じ名前を export していると、bash はその export を残し、関数の `local` も受け継ぐので、c3c の値が子に出るため。一覧に入れるのは c3c が代入する名前だけで、コマンドの前の代入だけで渡す名前と、c3c が代入しない名前（`PATH`・`LC_ALL` など）は入れない。変数を足したら一覧にも足す（`tests/test_c3c_internal_names.py` が一致を確かめる）。」
- README「環境変数」節の 196 行目の段落の末尾の「ほかの export した変数は従来どおり渡る。」の前に、「起動するシェルが c3c の内部の変数と同じ名前（例: `name`・`BUILD`）を export していても、その名前は子に渡らない（c3c の値を子に渡さないため。[`#292`](https://github.com/jj1xgo/c3c/issues/292)）。」を足す。
- README「変更後の確認」節の `c3c` 入口の段落の末尾に、「`c3c` に変数を足したり消したりしたときは、冒頭の内部の変数の名前の一覧（#292）も直し、`... -p 'test_c3c_internal_names.py' -v` で一致を確かめる（`--launcher-only` にも含む）。」を足す。

Run: `./lint.sh; echo rc=$?`
Expected: `rc=0`、警告ゼロ（アンカーの検査を含む）。

- [ ] **Step 4: launcher の試験の全体**

Run: `./test-build.sh --launcher-only; echo rc=$?`
Expected: `rc=0`。

- [ ] **Step 5: commit**

```bash
git add tests/test_c3c_launch.py docs/development-invariants.md README.md
git commit -m "test: 親が内部の名前を export した起動で、子の環境が普段と同じことを確かめる（#292）"
```

### Task 3: 実機で確かめる（ホスト、1 端末）

`<worktree>/c3c` を直接使い、`<checkout>/c3c` は使わない。対象は findsummits（イメージが既にあるプロジェクト）。端末の操作は承認者が行い、`podman ps -a` は実装者が打つ。

- [ ] **Step 1: 前を取る**

Run: `podman ps -a --format '{{.ID}} {{.Names}} {{.Status}}'`
Expected: findsummits のコンテナが無い。あれば、ほかのセッションのものかを承認者に確かめ、止めずに待つ。

- [ ] **Step 2: 内部の名前を export して起動する**（承認者が端末で打つ）

承認者に `env name=parent-292 BUILD=1 CHECK=1 path=/nonexistent <worktree>/c3c <findsummits の checkout>` を打ってもらう。Claude Code が起動するところまで進め、起動の途中の ERROR・WARNING の行を控えてもらう。

Run: `podman ps -a --format '{{.ID}} {{.Names}} {{.Status}}'`
Expected: findsummits の本起動のコンテナが 1 つ Up。ERROR の行が無い（ビルドが始まらない。`BUILD=1` が効いていない）。

- [ ] **Step 3: /exit で終える**（承認者が打つ）

承認者に `/exit` の後に `echo $?` を打ってもらう。

Expected: `0`。`podman ps -a` で findsummits のコンテナが無い。

どの Step でも、Expected と違うときは、その場で原因を調べない。出力を記録して承認者に報告する。

### Task 4: 完了の確認・PR 前の二重レビュー・PR

- [ ] **Step 1: 完了の確認**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Task 1〜3 の結果を、実行したもの・`not run`（理由付き）に分けて、検証のログのファイル（scratchpad など root の外）に書く。対象の SHA（`git rev-parse HEAD` の値）と基点（`git merge-base origin/main HEAD` の値）を控え、以後は値で書く。差分を `git diff <基点>..<対象の SHA>` で root の外のファイルに書き出す。

- [ ] **Step 2: PR 前の二重レビュー**（区分が境界）

依頼文には、計画の写し（`docs/superpowers/plans/2026-12-13-parent-export-292.md`）、設計、差分のファイル、検証のログのファイルの場所を書く。`claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）の headless と、`codex-review` skill（`~/.agents/skills/codex-review/SKILL.md`）の `codex-review.sh --provider openai -m gpt-6.2-sol -C <worktree> -r <差分のファイル> -r <検証のログのファイル>` を、Claude → Codex の順に、background で続けて起動する。

- [ ] **Step 3: レビュー結果の反映**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

- Critical・Important を直して commit する。直した版で、影響する検証（Task 1 Step 5・Task 2 Step 4。実機の動きにかかわる修正なら Task 3）をやり直す。
- 出したレビュアーに、直した後の SHA と、直した差分のファイルで確認限定巡を頼む（Codex → Claude の順）。確認限定巡を終えてから PR に進む。
- 初回の結果は `~/.agents/skills/review-data/SKILL.md` の手順で表に書く。各レビュアーの所要と、Claude と Codex の枠の残量を、vault の台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に事実だけ書く。

- [ ] **Step 4: PR を作る**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

- push して PR を作る選択肢を選ぶ。push の前に承認者に確かめる（ops の AGENTS.md）。
- PR 本文: `Closes #292`、利用者から見える変化（内部の変数と同じ名前を export しても子に渡らない）、検証の結果（実行したもの・`not run`）、レビューの判定と未対応の Minor、末尾に実効モデル（transcript の `.message.model` で確かめる）の署名 `— <実際のモデル名> (c3c)`。
- Claude と Codex のレビューの全文は、ホストの絶対パスを外してから PR コメントに載せる。
- SemVer: 既定の挙動の修正なので、マージ後に PATCH（v22.0.3）の提案を見込む。メジャーが西暦の下 2 桁に届いていない（22 < 26）ことも確かめる。

- [ ] **Step 5: PR 後のレビューへ渡す**

PR 後の二重レビューとマージは、作成に関わっていない対話セッションが担う。handover に、PR 番号、対象の SHA、PR 前のレビューの結果の場所を書き、PR 後の Codex に渡す材料（CI の結果・`mergeStateStatus`・PR の本文とコメント・`gh pr diff`）は、そのセッションが `gh` で `/tmp` などのファイルに書き出して `-r` で渡すことを書く。

## 承認直後に計画者が行うこと

plan-review の手順 7 に加えて行う。

1. 設計を直す。「一覧に入れる名前の決まり」の「コマンドの前の代入だけで渡す名前（`CONTEXT`・`BASE_IMAGE`・`ASSET_HASH` など）は、グローバルにも代入しているので一覧に入れる」を、「`ASSET_HASH`・`BASE_IMAGE` はグローバルにも代入するので一覧に入れる（compose には前の代入で届く）。`CONTEXT`・`C3C_DIR`・`CACHEBUST`・`CODEX_CACHEBUST` はコマンドの前の代入だけなので入れない」に直す。README の項を「計画で決める」から「直す（root `AGENTS.md`: 挙動を変えたら README も同じ commit で）」に直す。
2. この計画を `docs/superpowers/plans/2026-12-13-parent-export-292.md` に写し、レビューの生の出力と版を `docs/superpowers/plans/2026-12-13-parent-export-292/` に写す。写した記録節の一時の絶対パスは写した先のファイル名に置き換え、生の出力の中のホストの絶対パスも外す。
3. 設計の直しと一緒に、計画・生の出力・版をブランチに commit する。
4. 実装は、handover で新しいセッションへ渡す。

## 計画レビューの記録

- Self-Review: 1 件を修正（Task 2 Step 2 の変異の手順が「試験の土台がコピーするなら」と分岐していたので、`setUp` が `REPO` の木をコピーすることを確かめて 1 つの手順にした）

区分: 境界（`c3c` 本体が子のプロセスに渡す環境を変え、`docs/development-invariants.md` の不変条件を変えるため。計画・実装完了時・PR 後の 3 段の二重レビュー）

推奨実装: Opus（ホストの Claude の新しいセッション）。判定順 3（取り出しの規則に境界事例が多く、Task 2 Step 2 で c3c が親の環境を読む件が見つかるなど、実装中に判断が残る見込み）で Claude。Sonnet でなく Opus にするのは、c3c の launcher が子に渡す環境という、セキュリティ境界にかかわる変更で、グローバル指示の「Opus を推す条件」に当たるため。Task 3 はホストの podman と承認者の端末が要るが、ホストの Claude のセッションで進められるので、判定順 4（Codex）には当たらない。実行方法は executing-plans（Task は 4 つで順に依存し、1 セッションに収まる）。

[exited with code 0]
