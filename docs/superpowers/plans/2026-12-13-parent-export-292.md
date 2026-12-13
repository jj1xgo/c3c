# 親が export した名前と同じ c3c の内部の変数を子に出さない（#292）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 親が c3c の内部の変数と同じ名前（例: `name`・`BUILD`）を export していても、c3c がその名前に代入した値を、子のプロセス（`podman`・`podman compose` など）の環境に出さない。

**Context:** bash は、環境から受け取った変数に export を付けたままにし、関数の `local` もその export を受け継ぐ。このため、親が同じ名前を export していると、c3c の値が子に出る（#292。#291 の計画レビューで Codex が見つけ、#291 の `set +a` では防げない）。グローバル変数も同じ型で漏れる（`env -i BUILD=x bash -c 'BUILD=0; printenv BUILD'` が `0`。2026-12-13、bash 5.3.15）。今わかっている値は秘密ではなく、実害も見つかっていない。ただ c3c は「子に渡す値は `export` かコマンドの前の代入で明示する」（`docs/development-invariants.md` の #291 の項）としており、この件はその例外になっている。

**Architecture:** `c3c` の冒頭の `set +a`・`export -n SHELLOPTS` の直後（最初の代入より前）に、内部の変数の名前の一覧を 1 つの `export -n` の文で置く。一覧は「c3c が代入していて、`export` していない名前」全部にする（約 250 個）。一覧の漏れと誤った名前は、c3c の本文から代入される名前を取り出す静的な試験で落とす。仕組みが効いていることは、偽の podman で、内部の名前を親が export した起動と、しない起動の子の環境を、呼び出しごとに比べて確かめる。比べる試験に親が渡す名前は、一覧から作らず、c3c の本文から取り出した名前と固定の見張りの名前で作る（一覧の入れ忘れを実行時の試験でも落とすため）。

**承認者の判断（2026-12-13、jj1xgo）:** 一覧は約 250 個になり、c3c に変数を 1 つ足すたびに一覧にも 1 語足す必要がある（足し忘れは試験が名前を挙げて落とす）。jj1xgo がこの保守の手間を受け入れて進めると決めた（計画レビューの最中に、計画者が「差分が小さい」と説明していた点を訂正して聞いた）。

**確かめた事実（2026-12-13、bash 5.3.15、計画者）:**
- 冒頭で `export -n name` を打つと、その後の `local name` もグローバルの代入も子に出ない。環境に無い名前への `export -n` は、`set -eu` の下でも終了コード 0 で通る。`export -n` の後の `readonly name=z` も子に出ない。
- `local +x name` は使えない（局所の export は外れるが、親の値 `parent` が子に出る）。
- 素朴な正規表現の試作は、コマンドの前の代入（`LC_ALL=C sort`、`CDPATH='' cd`、`\` で続く行の `CONTEXT=… C3C_DIR=… \` + `podman compose`）を内部の名前と誤り、`export A=x B=y` の 2 つ目を取りこぼした。
- `CONTEXT`・`C3C_DIR`・`CACHEBUST`・`CODEX_CACHEBUST` は、コマンドの前の代入だけで compose に渡している。`ASSET_HASH`・`BASE_IMAGE` はグローバルにも代入し、compose にはコマンドの前の代入で渡す（c3c の 658・1337・1478 行付近）。
- c3c には、素朴な規則では拾えない代入の形がある: `exec {ledger_fd}> "$ledger_tmp"`（416 行付近。`ledger_fd` は `local` も無い）、case の腕の `)` の後の代入（181〜184 行付近など）、`local -a a=() b=()`（2108 行付近）、値が空の前置代入 `IFS= read -r x`、動的な代入先 `printf -v "$p"`（1787 行付近。`p` は `base`・`home`）と `export "$_lef_line"`（714 行付近。`.c3c/env` のキー）。
- 本起動の名前は `od` の乱数から作る（624 行付近）ので、2 回の起動を比べる試験は `self.fake_od()`（`tests/test_c3c_launch.py` の 348 行付近）で乱数を固定する。
- 試験の土台は、`setUp` で `REPO` の木を一時ディレクトリにコピーし（319 行付近）、`run_entry` のたびに呼び出しの記録を空にする（378 行付近）。

**Tech Stack:** bash（`c3c`）、Python unittest（偽の podman）、podman 5.8.10・podman-compose 1.6.0（実機）。

**Spec:** `docs/superpowers/specs/2026-12-13-parent-export-292-design.md`（ブランチ `worktree-parent-export-292`、4b5d1fe。jj1xgo が 2026-12-13 に承認。承認直後に計画者が下の「承認直後に計画者が行うこと」の 1 を直す）

**作業場所:** worktree `<checkout>/.claude/worktrees/parent-export-292`（ブランチ `worktree-parent-export-292`。origin/main 43156d4 から作成済み。以下 `<worktree>`）。普段の checkout（`<checkout>`）は main のまま触らない（ほかのプロジェクトの起動にも `<checkout>/c3c` を使うため）。この計画ファイルは承認の後、`docs/superpowers/plans/2026-12-13-parent-export-292.md` に写して commit する。

**単体試験の走らせ方:** `<worktree>` で `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル名>' -k <名前> -v`。検証のコマンドは 1 つずつ走らせ、それぞれの終了コードを控える（`;` でつないで最後の終了コードだけを見ない）。どれかが Expected と違えば、その Step は終わっていない。

## Global Constraints

- コードを変える計画なので、Task 1 の前に **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development を読み込む。
- `c3c` を変える前に、`docs/development-invariants.md` の「環境変数」節と、`**c3c**` の下の #291 の項（受け継いだ allexport を切る）・#282 の項を読む（root `AGENTS.md`）。
- 子に渡す名前（`export` している名前、コマンドの前の代入で渡す名前）の受け渡しを変えない。親が export した、c3c が代入しない名前（`PATH`・`XDG_RUNTIME_DIR`・`CONTAINER_HOST`・proxy の変数・`PODMAN_COMPOSE_PROVIDER`・`CLAUDE_CODE_VERSION` など）は今までどおり子に渡す。
- 普段の起動（親が内部の名前を export していない起動）の子の環境を変えない。
- 冒頭の `MAIN_RUN_CONTAINER_NAME=""` と `export -n MAIN_RUN_CONTAINER_NAME`（36 行目付近）は残す（#282 の不変条件の文面が指すため。一覧と重なるが害は無い。計画者の判断）。
- `local` の名前を変えない（方式 B は採らなかった）。子の環境を許可リストから組み立て直さない（方式 C）。
- 範囲の外（直さない。不変条件の文に範囲の外と書く）: c3c がどこかで `export` する名前は一覧に入れないので、親が同じ名前を export していると、代入から `export` までの間に起動した子には c3c の値が出うる（例: `BUILD_CONTEXT_DIR`）。
- c3c が親の環境から内部の名前を読んでしまう件（親の値で c3c の動きが変わる件）を見つけても、この計画では直さない。止まって承認者に報告する（範囲の外。別の Issue の候補）。
- コンテナの中のスクリプト（`entrypoint.sh` など）と `lint.sh` は変えない。`test-build.sh` は、新しい試験のファイルを走らせる `check` の 1 行だけを足す（設計の「ゴールでないもの」は、これらのスクリプト自身の変数の扱いを指す。承認直後に計画者が設計に書き足す）。
- c3c の挙動の変更と、README・`docs/development-invariants.md` の更新は同じ commit に入れる（root `AGENTS.md`）。その commit の前に `./test-build.sh --launcher-only` を通す。
- 編集のたびに `./lint.sh` を走らせ、終了コード 0・警告ゼロにする。shellcheck・ruff の版が CI と違う WARNING を例外にできるのは、README「変更後の確認」節が想定内とする場合（コンテナの中の開発イメージ）だけで、その場合は報告に版を書く。ホストで版の違いの WARNING が出たら、版を書いて承認者に報告する。Compose の検査か ruff の検査を飛ばしたときは、`rc=0` でもその検査を理由付きで `not run` と書く。
- 文書は日本語で書く（README「表記」）。公開の文書にホストの絶対パスを書かない。
- commit は worktree のブランチへの Task 1・Task 2 の 2 つ（レビューの反映を除く）。この計画の承認と実装者の指定で承認済みとする。push は Task 4 で承認者に確かめる。

## Review Focus

1. **利用者が export した、c3c が使わない名前が子から消えない:** `LC_ALL`・`CDPATH`・`IFS`・`PATH`・`TZ` や `.c3c/env` の許可リストの名前が一覧に入ると、利用者の環境が podman に渡らなくなる。→ Task 2 の `test_list_excludes_parent_names`、Task 1 の取り出しの単体試験（コマンドの前の代入を数えない）。
2. **コマンドの前の代入で compose に渡す名前が、export を外しても compose に届く:** `ASSET_HASH`・`BASE_IMAGE` は一覧に入るが、compose の build・検査用・本起動の呼び出しには、コマンドの前の代入で同じ値が届く。→ Task 2 の `test_parent_exports_of_internal_names_do_not_reach_children`（呼び出しごとの値の比較と、compose の呼び出しでの値の存在）。
3. **後から足した内部の変数が一覧から漏れる:** → Task 2 の `test_internal_names_list_matches_assignments`（静的）と、一覧から作らない親の名前で比べる実行時の試験（Task 2 Step 6 の変異で落ちることを確かめる）。取り出しの対応外の形は Task 1 の `dynamic_targets` で落とす。
4. **内部の名前を親が export しても、c3c の動きが変わらない:** c3c が代入より前にその名前を読んでいると、呼び出しの列が変わる。→ Task 2 の試験の、呼び出しの `args` の列の比較。違ったら止まって報告する（Global Constraints）。
5. **実物の bash と podman で、内部の名前を親が export した起動が普段どおり動き、子に出ない:** → Task 3（実際の podman の子の `/proc/<pid>/environ` を見る）。

---

### Task 1: 代入される名前の取り出し

**Files:**
- Create: `tests/test_c3c_internal_names.py`

**Interfaces:**
- Produces（Task 2 が `import test_c3c_internal_names as names` の形で使う。`test_c3c_launch.py` の `MainRunNameTests.exported_names()` とぶつからないよう、関数を名前で import しない。どれも c3c の本文の文字列を受け取る）:
  - `assigned_names(text: str) -> set[str]`: 単独の代入文（`NAME=`・`NAME+=`・`NAME[…]=`。値が空でもよい）、`local`・`declare`・`typeset`・`readonly` の引数（`-a` などの選択肢と `=()` の値を飛ばす）、`read` の変数（`-d ''` などの選択肢の値を飛ばす）、`for NAME in …`・`for NAME; do`・`for NAME do`、`printf -v NAME`、`mapfile`・`readarray` の配列の名前、リダイレクトの代入 `{NAME}>`・`{NAME}>>`・`{NAME}<`。コマンドの前の代入（同じ単純コマンドの後ろにコマンドの語がある代入。`\` で続く行を含む）は数えない。コメント（語の先頭の `#` だけ。`${x#…}` は違う）、引用符の中の文字（`'…'`・`"…"`・`$'…'`。複数行を含む）、ヒアドキュメントの本文は読まない。ただし引用符は中身を消しても語として残し（`''` は空の語）、`"…"` の中の `$(…)` の中身は読む。単純コマンドの切れ目は、行頭・`;`・`&&`・`||`・`|`・`&`・`(`・`{`・case の腕の `)`・`$(`・`then`・`do`・`else`・`elif`・`if`・`while`・`until`・`!`。
  - `exported_names(text: str) -> set[str]`: `export` の引数の名前（`export A B=1` の両方。`export -n` は数えない）。
  - `assigned_names` は、算術の代入も数える: `(( … ))` と `$(( … ))` の中で、代入の演算子（`=`〈`==` は除く〉・`+=`・`-=`・`*=`・`/=`・`%=`・`<<=`・`>>=`・`&=`・`|=`・`^=`）の直前の名前と、`++`・`--` の付いた名前。
  - `assigned_names` は、パラメータ展開の代入も数える: `${NAME:=…}`・`${NAME=…}`（`"…"` の中を含む）。
  - 取り出しが扱う形は、bash のマニュアルの、変数に代入する形（代入文、`declare` の仲間、`read`・`mapfile`・`readarray`・`printf -v`・`for`、算術、`${NAME:=…}`、`{NAME}>` のリダイレクト）と、`unsupported_forms` が落とす形（`let`・`getopts`・`select`・`coproc`・`wait -p`・`eval`・`source`・`.`）で全部になるようにする（計画者の判断）。
  - `dynamic_targets(text: str) -> list[str]`: 代入先が `$` で始まる形（`printf -v "$p"`、`export "$x"`、`read "$x"`、`declare "$x"` など）の行を、前後の空白を落として、出てくる順に返す。
  - `unsupported_forms(text: str) -> list[str]`: 取り出しが扱わない、変数に代入しうるコマンドの語（単純コマンドの先頭の `let`・`getopts`・`select`・`coproc`・`eval`・`source`・`.`、`wait -p`）の行を、前後の空白を落として、出てくる順に返す。コメント・引用符の中・ヒアドキュメントの本文は読まない。
  - `internal_names_list(text: str) -> list[str]`: c3c の一覧の文（1 行目がちょうど `export -n \` の文。c3c にこの形は 1 つだけ）の名前を、書かれた順に返す。その形の文が 1 つでなければ `ValueError`。
  - `PARENT_NAMES: frozenset[str]` と `is_parent_name(name: str) -> bool`: 一覧に入れてはいけない名前。固定の名前（`PATH`・`HOME`・`USER`・`LOGNAME`・`SHELL`・`TERM`・`TMPDIR`・`LANG`・`LANGUAGE`・`TZ`・`IFS`・`CDPATH`・`PWD`・`OLDPWD`・`SHELLOPTS`・`BASHOPTS`）と、接頭辞・接尾辞（`LC_`・`XDG_`・`CONTAINER_`・`CONTAINERS_`・`DOCKER_`・`PODMAN_`・`COMPOSE_`・`_proxy`・`_PROXY`）で決める。

- [ ] **Step 1: 取り出しの単体試験を書く**

`tests/test_c3c_internal_names.py` に `ShellNameExtractionTests` を作り、次の入力と期待を `subTest` で並べる（左が入力、右が `assigned_names` の値。`/` は別々の入力）。

| 入力 | 期待 |
|---|---|
| `FOO=1` / `FOO=` / `FOO=1 BAR=2` | `{'FOO'}` / `{'FOO'}` / `{'FOO','BAR'}` |
| `LC_ALL=C sort file` / `IFS= read -r x` | `set()` / `{'x'}` |
| `CONTEXT="$x" C3C_DIR="$y" \`（改行）`  podman compose up` | `set()` |
| `x=$(CDPATH='' cd -P -- "$d" && pwd -P)` | `{'x'}` |
| `y="$(z=1; echo "$z")"` | `{'y','z'}` |
| `local a b=1 c` / `local -a arr` / `local -a p=() q=()` / `readonly R=1` / `declare -g G` | `{'a','b','c'}` / `{'arr'}` / `{'p','q'}` / `{'R'}` / `{'G'}` |
| `IFS='\|' read -r id v rest <<<"$s"` / `read -r -d '' item` | `{'id','v','rest'}` / `{'item'}` |
| `for f in a b; do :; done` / `for g; do :; done` / `for h do :; done` | `{'f'}` / `{'g'}` / `{'h'}` |
| `printf -v q '%q' "$s"` / `mapfile -t lines < f` | `{'q'}` / `{'lines'}` |
| `exec {fd}> "$f"` / `exec {fd2}<"$f"` | `{'fd'}` / `{'fd2'}` |
| `if t; then A=1; fi` / `[[ -n x ]] && B=1` / `arr+=(x)` / `m[k]=v` | `{'A'}` / `{'B'}` / `{'arr'}` / `{'m'}` |
| `case $a in`（改行）`  -b) C=1 ;;`（改行）`  -c) D=1; E=2 ;;`（改行）`esac` | `{'C','D','E'}` |
| `cat <<'EOF'`（改行）`ZZ=1`（改行）`EOF` / `cat <<-EOF`（改行）`	ZY=1`（改行）`	EOF` | `set()` / `set()` |
| `python3 -c '`（改行）`obj=1`（改行）`'` | `set()` |
| `# Y=1` / `echo "W=1"` / `echo X=1` / `v=${w#*=}` / `nl=$'\n'` | `set()` / `set()` / `set()` / `{'v'}` / `{'nl'}` |
| `(( ++hops <= 40 ))` / `(( z += 2 ))` / `x=$(( y + 1 ))` / `(( a == b ))` / `echo $(( k = 3 ))` | `{'hops'}` / `{'z'}` / `{'x'}` / `set()` / `{'k'}` |
| `echo "${v:=1}"` / `: ${w=2}` / `echo "${u:-3}"` / `echo "${t#*=}"` | `{'v'}` / `{'w'}` / `set()` / `set()` |

ほかの関数:
- `exported_names`: `export A B=1` で `{'A','B'}`、`export -n C` で `set()`。
- `dynamic_targets`: `printf -v "$p" '%s' "$v"` で `['printf -v "$p" \'%s\' "$v"']`、`FOO=1` で `[]`。
- `unsupported_forms`: `let n=1`・`getopts ab opt`・`eval "$x"`・`source f`・`. f`・`wait -p pid` でその行 1 つ、`echo let`・`# eval x`・`jq 'select(.a)'` で `[]`。
- `internal_names_list`: `export -n \`（改行）`  A B \`（改行）`  C` で `['A','B','C']`。その形の文が無い本文と 2 つある本文で `ValueError`。
- `is_parent_name`: `LC_ALL`・`http_proxy`・`XDG_RUNTIME_DIR`・`COMPOSE_FILE` で真、`name`・`BUILD` で偽。

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v`
Expected: 関数をまだ書いていないので、全部 ERROR（`NameError` か `AttributeError`）。

- [ ] **Step 3: 取り出しを書き、単体試験を通す**

同じファイルに Interfaces の関数を書く。行をまたいで引用符・コメント・ヒアドキュメントの状態を追う小さな字句の読み取りにする。`\` で続く行は 1 行につなげて読み、引用符は中身を空にした語として残し、`"…"` の中の `$(…)` は再帰して読む。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v`
Expected: 全部 ok。

Run: `./lint.sh; echo rc=$?`
Expected: `rc=0`、警告ゼロ（Global Constraints の例外を除く）。

- [ ] **Step 4: commit**

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: c3c の本文から代入される名前を取り出す（#292）"
```

（commit メッセージの末尾には、そのセッションの attribution の行を付ける。）

### Task 2: 試験を先に足して落とし、c3c と文書を直す

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（`C3cInternalNamesTests` を足す）
- Modify: `tests/test_c3c_launch.py`（`MainRunNameTests`。`exported_names()`〈1594 行目付近〉の近くと、#291 の試験の注記〈1585 行目付近〉）
- Modify: `c3c`（`export -n SHELLOPTS`〈20 行目〉の直後に一覧の文、9 行目の注記）
- Modify: `docs/development-invariants.md`（#291 の項〈18 行目〉の末尾の文）
- Modify: `README.md`（「環境変数」節の 196 行目の段落、「変更後の確認」節の `c3c` 入口の段落〈889 行目付近〉）
- Modify: `test-build.sh`（1177 行目付近の `test_c3c_launch.py` の `check` の直前）

**Interfaces:**
- Consumes: Task 1 の `assigned_names`・`exported_names`・`dynamic_targets`・`internal_names_list`・`is_parent_name`（`names.` で呼ぶ）。偽の podman の `self.calls[i]['args']`・`['env']`（記録する名前の値。無ければ `None`）・`['env_keys']`（その呼び出しの環境の名前全部）、`self.fake_od()`、`self.run_c3c()`、`self.main_name()`。

- [ ] **Step 1: 静的な試験を書く**

`tests/test_c3c_internal_names.py` に `C3cInternalNamesTests` を作る（`REPO / 'c3c'` を読む。以下 `t`）。

- `test_internal_names_list_matches_assignments`: `set(names.internal_names_list(t)) == {n for n in assigned_names(t) - exported_names(t) if not is_parent_name(n)}`。違ったら、足りない名前と余分な名前を分けてメッセージに出す。
- `test_no_parent_name_is_assigned_unexported`: `{n for n in assigned_names(t) - exported_names(t) if is_parent_name(n)} == set()`（c3c が `PATH`・`IFS` などを単独で代入して export しないなら、一覧に入れるかを決め直すために落とす）。
- `test_internal_names_list_has_no_duplicates`: 一覧に同じ名前が 2 回無い。
- `test_list_excludes_parent_names`: 一覧に、`is_parent_name` が真の名前と、c3c の `ENV_FILE_ALLOWED_KEYS=(…)` の名前が無い。
- `test_compose_names_in_list_are_passed_by_prefix`: `compose*.yml` の `${NAME` の名前のうち一覧にあるもの（`ASSET_HASH`・`BASE_IMAGE` の見込み）が、どれも c3c の中でコマンドの前の代入として書かれている。
- `test_dynamic_targets_are_known`: `dynamic_targets(t)` が、次の 2 行だけ（順も同じ）。`printf -v "$p" '%s' "$v"`（`p` は `local` の `base`・`home`。一覧に入る）、`export "$_lef_line"`（`.c3c/env` の許可リストのキー。export する）。試験の注記にこの理由を書く。新しい動的な代入先が足されたら落ち、一覧に入れるかを人が決める。
- `test_no_unsupported_forms`: `unsupported_forms(t) == []`（取り出しが扱わない形が c3c に足されたら落ちる。取り出しを広げるか、一覧に手で足すかを人が決める）。

- [ ] **Step 2: 実行時の比較試験を書く**

`tests/test_c3c_launch.py` の先頭で `import test_c3c_internal_names as names` とし、`MainRunNameTests.test_parent_exports_of_internal_names_do_not_reach_children` を足す。

- 親に渡す名前: `t = (REPO / 'c3c').read_text()` から `{n for n in names.assigned_names(t) - names.exported_names(t) if not names.is_parent_name(n)}` に、固定の見張り `{'name', 'BUILD', 'ledger_fd', 'item'}` を足したもの。一覧（`internal_names_list`）からは作らない。値はどれも `'parent-292'`。
- 起動は 2 種類。どちらも、親に渡さない起動（普段の起動）と渡す起動を、同じ状態から 1 回ずつ走らせる。両方の前に `self.fake_od()` を呼ぶ。
  - 本起動: `self.state = {'image_exists': True, 'left_by_run': True}` の後に `self.use_claude_gate()`（検査用コンテナの compose の呼び出しも比べるため）、`self.run_c3c(self.proj, env_extra=…)`。普段の起動に検査用コンテナの呼び出し（`self.preflight_calls()`）が 1 つあることも確かめる。
  - `-b`: `self.state = {'image_exists': True}`、`self.run_c3c('-b', str(self.proj), env_extra=…)`。
  - どちらも、普段の起動の終了コードが 0 で、本起動には `stop` の呼び出しがあることを先に確かめる。
- 比べること（呼び出しごと）:
  - `args` の列が等しい（違えば、c3c が内部の名前を親から読んでいる。Step 3 の扱い）。
  - 漏れ: 親に渡した名前のうち、渡した起動の呼び出しの `env_keys` にあって、普段の起動の同じ呼び出しの `env_keys` に無いもの。`(呼び出しの args[:2], 名前)` の組を集めて `assertEqual(leaks, [])`。
  - `env_keys` の列が等しい。
  - `env` の値が等しい（`C3C_LAUNCH_IDENTITY_FILE` は起動ごとに作る一時ファイルなので、値の代わりに `None` かどうかを比べる）。
  - compose の build・検査用・本起動の呼び出しでは、普段の起動の `ASSET_HASH`・`BASE_IMAGE` が `None` でない（両方で欠けて等しくなる誤りを見分ける）。compose でない呼び出し（`args[0] != 'compose'`）では、両方の起動で `ASSET_HASH`・`BASE_IMAGE` が `None`。
- 注記に、#291 の `test_inherited_allexport_does_not_export_name` との違い（こちらは親が同じ名前を自分で export する起動）を書く。#291 の試験の注記の「親が同じ名前を export しているときは、この対策の外（#292）。」は、この試験を指す文に替える。

- [ ] **Step 3: 直す前の c3c で落ちることを確かめる**

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（下の 3 つ目の箇条の、試験の与え方で落ちたときだけ）

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -k C3cInternalNames -v`
Expected: 一覧の文がまだ無いので、`internal_names_list` を使う試験は `ValueError` で ERROR。`test_no_parent_name_is_assigned_unexported`・`test_dynamic_targets_are_known`・`test_no_unsupported_forms` は ok（ok でなければ、名前か行を書き残して止まり、承認者に報告する）。

普段の起動の、直す前の記録を控える（直した後に、普段の起動の子の環境が変わらないことを確かめるため）。scratchpad に `snapshot.py` を書く。`sys.path` に `<worktree>/tests` を足して `test_c3c_launch` を import し、`MainRunNameTests('test_main_run_gets_unique_name')` の `setUp()` を呼んで、Step 2 の 2 種類の起動（本起動は `use_claude_gate()` 付き、`-b`）を、親に何も渡さずに `fake_od()` の上で 1 回ずつ走らせ、`doCleanups()` で片付ける。一時ディレクトリの根を毎回同じパスにするため、`setUp()` の前に `test_c3c_launch.tempfile.TemporaryDirectory` を、固定のパス（`<scratchpad>/snaproot`。前の回のものは消してから作る）を `.name` に持ち、`.cleanup()` で消す小さな置き換えに差し替える（プロジェクト名の hash などパスから作る値を、直す前と後でそろえるため）。呼び出しごとの `args`・`env`・`env_keys` を、`launch.` に続く一時ファイルの名前の部分だけを `launch.X` に置き換えて、引数のパスへ JSON で書く。
Run: `python3 <scratchpad>/snapshot.py <scratchpad>/before.json; echo rc=$?`
Expected: `rc=0`、`before.json` に 2 つの起動の呼び出しが入っている。

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k test_parent_exports_of_internal_names -v`
Expected: `leaks` の `assertEqual` で FAIL し、`leaks` に `name` と `BUILD` が出る。
- `leaks` の中身（名前と呼び出し）を書き残して先へ進む。
- `args` の列の比較で FAIL したら、c3c が内部の名前を親の環境から読んでいる。その名前と呼び出しを書き残して止まり、承認者に報告する（Global Constraints）。
- 普段の起動の終了コードや `stop` の有無で FAIL したら、試験の与え方の誤り。`tests/test_c3c_launch.py` の 1065 行目付近の `-b` の試験と 1600 行目付近の `exported_names()` と照らして、与え方だけを直し、この Step をやり直す。

- [ ] **Step 4: c3c を直す**

`export -n SHELLOPTS` の次の行（`trap 'exit 1' INT` より前）に、注記と `export -n \` で始まる文を置く。名前は `assigned_names − exported_names` から `is_parent_name` が真のものを除いた値を、グローバル（大文字で始まる）と、小文字・`_` で始まるものに分けて、それぞれ ABC 順に並べる。

注記に書くこと:
- 親が同じ名前を export していると、bash はその export を残し、関数の `local` も受け継ぐので、c3c の値が子に出る（#292）。だから最初の代入より前に、内部の変数の名前の export を外す。
- 一覧は「c3c が代入していて `export` していない名前」全部。変数を足したら、ここにも足す（`tests/test_c3c_internal_names.py` が一致を確かめ、足りない名前を挙げて落ちる）。
- 子に渡す値は `export` かコマンドの前の代入で明示する（#291 の注記と同じ）。

9 行目の #291 の注記の「親が同名の変数に付けた export は残る（#292）。」は、この文で外すことを指す文に書き換える。

- [ ] **Step 5: 文書と配線を直す**

- `docs/development-invariants.md` の #291 の項の末尾の「親が内部の変数と同じ名前を自分で export しているときは、bash の `local` がその export を受け継ぐので、この対策では外れない（#292）。」を消し、すぐ後に次の項を足す: 「内部の変数の export を外す（#292）: `export -n SHELLOPTS` の直後、最初の代入より前に、c3c が代入していて `export` していない名前全部に `export -n` を打つ。親が同じ名前を export していると、bash はその export を残し、関数の `local` も受け継ぐので、c3c の値が子に出るため。一覧に入れるのは c3c が代入する名前だけで、コマンドの前の代入だけで渡す名前と、c3c が代入しない名前（`PATH`・`LC_ALL` など）は入れない。変数を足したら一覧にも足す（`tests/test_c3c_internal_names.py` が一致を確かめる）。範囲の外: c3c がどこかで `export` する名前は一覧に入れないので、親が同じ名前を export していると、代入から `export` までの間に起動した子には c3c の値が出うる。」
- README「環境変数」節の 196 行目の段落の末尾の「ほかの export した変数は従来どおり渡る。」の前に、次を足す: 「起動するシェルが c3c の内部の変数と同じ名前（例: `name`・`BUILD`。一覧は `c3c` の冒頭の `export -n` の文）を export していても、その名前は子に渡らない。c3c が明示して渡す値（compose に渡す `ASSET_HASH`・`BASE_IMAGE` など）は c3c の値が渡る（[`#292`](https://github.com/jj1xgo/c3c/issues/292)）。」
- README「変更後の確認」節の `c3c` 入口の段落（889 行目付近）の末尾に、次を足す: 「`c3c` に変数を足したり消したりしたときは、冒頭の内部の変数の名前の一覧（#292）も直し、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v` で一致を確かめる（`--launcher-only` にも含む）。」
- `test-build.sh` の `test_c3c_launch.py` の `check` の直前に、`check "c3c の内部の変数の名前の一覧（代入される名前との一致・親の名前を含めない・#292）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_c3c_internal_names.py"` を足す。

- [ ] **Step 6: 試験が通り、変異で落ちることを確かめる**

Run（1 つずつ）:
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v` → Expected: 全部 ok。
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k MainRunName -v` → Expected: 全部 ok（#291 の 3 件を含む）。

変異: `cp c3c <scratchpad>/c3c.fixed` で控え、作業ツリーの `c3c` の一覧の文から `name` と `BUILD` だけを消す。
- `... -p 'test_c3c_launch.py' -k test_parent_exports_of_internal_names -v` → Expected: FAIL し、`leaks` に `name` と `BUILD` が出る。
- `... -p 'test_c3c_internal_names.py' -k test_internal_names_list_matches_assignments -v` → Expected: FAIL し、足りない名前に `name` と `BUILD` が出る。
- `cp <scratchpad>/c3c.fixed c3c` で戻し、`cmp c3c <scratchpad>/c3c.fixed && echo same` → Expected: `same`。

普段の起動が直す前と同じことを確かめる: `python3 <scratchpad>/snapshot.py <scratchpad>/after.json; echo rc=$?` → Expected: `rc=0`。`cmp <scratchpad>/before.json <scratchpad>/after.json && echo same` → Expected: `same`（違えば差分を書き残して止まり、承認者に報告する）。

Run: `./lint.sh; echo rc=$?`
Expected: `rc=0`、警告ゼロ（Global Constraints の例外を除く。アンカーの検査を含む）。

Run: `./test-build.sh --launcher-only; echo rc=$?`
Expected: `rc=0`。

- [ ] **Step 7: commit**

```bash
git add tests/test_c3c_internal_names.py tests/test_c3c_launch.py c3c docs/development-invariants.md README.md test-build.sh
git commit -m "fix: 親が export した名前と同じ内部の変数の export を冒頭で外す（#292）"
```

### Task 3: 実機で確かめる（ホスト、1 端末）

`<worktree>/c3c` を直接使い、`<checkout>/c3c` は使わない。対象は findsummits。端末の操作は承認者が行い、`podman`・`pgrep`・`/proc` の読み取りは実装者が行う。

- [ ] **Step 1: 前を取る**

Run: `podman ps -a --format '{{.ID}} {{.Names}} {{.Status}}'`
Expected: findsummits のコンテナが無い。あれば、ほかのセッションのものかを承認者に確かめ、止めずに待つ。

Run: `<worktree>/c3c --check <findsummits の checkout>; echo rc=$?`（何も書かない診断）
Expected: 出力に、このプロジェクトのイメージ名（`localhost/<プロジェクト名>_claude-auth-workspace`。`<プロジェクト名>` は checkout の名前と絶対パスの sha256 の先頭 8 桁から c3c が作る）が出る。その名前を控える。出なければ、`podman images --format '{{.Repository}}' | grep '_claude-auth-workspace$'` の候補を承認者に見せ、findsummits のこの checkout のものを選んでもらう（推測で決めない）。

Run: `podman image exists <控えたイメージ名>; echo rc=$?`
Expected: `rc=0`（0 でなければ起動でビルドが始まるので、承認者に報告して止まる）。

- [ ] **Step 2: 内部の名前を export して起動する**（承認者が端末で打つ）

承認者に `env name=parent-292 BUILD=1 path=/nonexistent ledger_fd=parent-292 <worktree>/c3c <findsummits の checkout>` を打ってもらう。Claude Code が起動するところまで進め、起動の途中の ERROR・WARNING の行を控えてもらう。

Run: `podman ps -a --format '{{.ID}} {{.Names}} {{.Status}}'`
Expected: findsummits の本起動のコンテナが 1 つ Up（その名前を控える）。承認者の控えに ERROR の行が無く、ビルドが始まっていない。

- [ ] **Step 3: 子の環境を見る**

Run: `pgrep -af '<Step 2 で控えた名前>'`（一覧を見るだけで、止めない）
Expected: その名前を引数に持つ podman・podman-compose のプロセスが 1 つ以上ある。

それぞれの PID について、環境を root の外のファイルに写してから探す（読み取りの失敗・検索のエラー・名前が無い、を分ける。`… | grep … || echo none` の形は読み取りに失敗しても `none` を出すので使わない。PR 前レビューの I2 で実機の確認はこの分け方でやり直し、計画の文は PR 後レビューの I2 で合わせた）。

Run: `tr '\0' '\n' < /proc/<PID>/environ > <ファイル>; echo read_rc=$?; wc -l < <ファイル>; grep -c '^PATH=' <ファイル>`
Expected: `read_rc=0`、件数が 1 以上、`PATH=` が 1 件（読めたことの確かめ。0 でない rc・0 件・`PATH=` が 0 件なら、読めていないので次へ進まず報告する）。

Run: `grep -E '^(name|BUILD|path|ledger_fd)=' <ファイル>; echo grep_rc=$?`
Expected: 何も出ず `grep_rc=1`（名前が無い）。`grep_rc=0` は名前が子に出ている、2 以上は検索のエラーで、どちらも Expected と違う。

対照として、c3c 自身のプロセス（`pgrep -af '<worktree>/c3c'` の PID）にも同じ 2 つを打つ。
Expected: 読み取りは上と同じく成功し、`grep_rc=0` で 4 つの名前が親の値（`parent-292`・`1`・`/nonexistent`）で出る（c3c は export を外すだけで、自分の環境は親から受け継いだまま）。

- [ ] **Step 4: /exit で終える**（承認者が打つ）

承認者に `/exit` の後に `echo $?` を打ってもらう。

Expected: `0`。`podman ps -a --format '{{.ID}} {{.Names}} {{.Status}}'` で、Step 2 で控えたコンテナが無い。

どの Step でも、Expected と違うときは、その場で原因を調べない。出力を記録して承認者に報告し、Task 4 へ進まない。全部 Expected どおりなら Task 4 へ進む。

### Task 4: 完了の確認・PR 前の二重レビュー・PR

- [ ] **Step 1: 完了の確認**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Task 1〜3 の結果を、実行したもの・`not run`（理由付き）に分けて、検証のログのファイル（scratchpad など root の外）に書く。対象の SHA（`git rev-parse HEAD` の値）と基点（`git merge-base origin/main HEAD` の値）を控え、以後は値で書く。差分を `git diff <基点>..<対象の SHA>` で root の外のファイルに書き出す。

- [ ] **Step 2: PR 前の二重レビュー**（区分が境界）

依頼文には、計画の写し（`docs/superpowers/plans/2026-12-13-parent-export-292.md`）、設計、差分のファイル、検証のログのファイルの場所を書く。`claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）の headless と、`codex-review` skill（`~/.agents/skills/codex-review/SKILL.md`）の `codex-review.sh --provider openai -m gpt-6.2-sol -C <worktree> -r <差分のファイル> -r <検証のログのファイル>` を、Claude → Codex の順に、background で続けて起動する。

- [ ] **Step 3: レビュー結果の反映**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

- Critical・Important を直して commit する。直した版で、影響する検証（Task 2 Step 6。実機の動きにかかわる修正なら Task 3）をやり直す。
- 出したレビュアーに、直した後の SHA と、直した差分のファイルで確認限定巡を頼む（Codex → Claude の順）。確認限定巡を終えてから PR に進む。
- 初回の結果は `~/.agents/skills/review-data/SKILL.md` の手順で表に書く（採否と併せて Critical・Important の当否）。各レビュアーの所要と、Claude と Codex の枠の残量を、vault の台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に事実だけ書く。

- [ ] **Step 4: PR を作る**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

- 取り込みの前に、初回のレビューで未確認の当否を 1 回見直す（`review-data` の SKILL.md）。
- push して PR を作る選択肢を選ぶ。push の前に承認者に確かめる（ops の AGENTS.md）。
- PR 本文: `Closes #292`、利用者から見える変化（内部の変数と同じ名前を export しても子に渡らない。c3c が明示して渡す値は除く）、範囲の外（Global Constraints の `export` する名前）、検証の結果（実行したもの・`not run`）、レビューの判定と未対応の Minor、末尾に実効モデル（transcript の `.message.model` で確かめる）の署名 `— <実際のモデル名> (c3c)`。
- Claude と Codex のレビューの全文は、ホストの絶対パスを外してから PR コメントに載せる。
- SemVer: 既定の挙動の修正なので、マージ後に PATCH（v22.0.3）の提案を見込む。メジャーが西暦の下 2 桁に届いていない（22 < 26）ことも確かめる。

- [ ] **Step 5: PR 後のレビューへ渡す**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（承認者への完了の報告の前）

PR 後の二重レビューとマージは、作成に関わっていない対話セッションが担う。handover に、PR 番号、対象の SHA、PR 前のレビューの結果の場所を書き、PR 後の Codex に渡す材料（CI の結果・`mergeStateStatus`・PR の本文とコメント・`gh pr diff`）は、そのセッションが `gh` で `/tmp` などのファイルに書き出して `-r` で渡すことを書く。

## 承認直後に計画者が行うこと

plan-review の手順 7 に加えて行う。

1. 設計を直す（承認者が承認した設計の、事実の誤りと計画レビューで分かった点の反映）。
   - 「一覧に入れる名前の決まり」の「コマンドの前の代入だけで渡す名前（`CONTEXT`・`BASE_IMAGE`・`ASSET_HASH` など）は、グローバルにも代入しているので一覧に入れる」を、「`ASSET_HASH`・`BASE_IMAGE` はグローバルにも代入するので一覧に入れる（compose には前の代入で届く）。`CONTEXT`・`C3C_DIR`・`CACHEBUST`・`CODEX_CACHEBUST` はコマンドの前の代入だけなので入れない」に直す。
   - README の項を「計画で決める」から「直す（root `AGENTS.md`: 挙動を変えたら README も同じ commit で）」に直す。
   - 「ゴールでないもの」の開発用スクリプトの項に、「`test-build.sh` には新しい試験を走らせる `check` の 1 行を足す（スクリプト自身の変数の扱いは変えない）」を足す。
   - 承認者の判断（約 250 個の一覧の保守の手間を受け入れた）と、範囲の外（`export` する名前の、代入から `export` までの間）を足す。
2. この計画を `docs/superpowers/plans/2026-12-13-parent-export-292.md` に写し、レビューの生の出力と版を `docs/superpowers/plans/2026-12-13-parent-export-292/` に写す。写した記録節の一時の絶対パスは写した先のファイル名に置き換え、生の出力の中のホストの絶対パスも外す。
3. 設計の直しと一緒に、計画・生の出力・版をブランチに commit する。
4. 実装は、handover で新しいセッションへ渡す。

## 計画レビューの記録

- Self-Review: 1 件を修正（Task 2 Step 2 の変異の手順が「試験の土台がコピーするなら」と分岐していたので、`setUp` が `REPO` の木をコピーすることを確かめて 1 つの手順にした）
- 版: `plan-initial.md` `2026-12-13-parent-export-292/plan-initial.md`
- 承認者への確認（レビューの最中）: 一覧が約 250 個になり保守の手間が増える点を jj1xgo に聞き、受け入れて進めると決まった（計画の冒頭に書いた）
- Claude（claude-opus-5-5、session `223ad4d8-17c3-46b8-953c-32008f30c10a`、所要 650 秒。`modelUsage` に claude-fable-5-2 も出た）: 修正後に渡せる。生の出力 `2026-12-13-parent-export-292/claude-initial.md`
  - C1 `ASSET_HASH`・`BASE_IMAGE` が一覧に入り、compose の呼び出しの `env_keys` に普段の起動でも出るので、漏れの判定が正しい c3c でも落ちる → 採用（漏れを「普段の起動の同じ呼び出しに無い名前」と定め、値も呼び出しごとに比べる）
  - C2 比較試験の親の名前を一覧から作るので、一覧から消す変異で落ちない → 採用（取り出した名前と固定の見張りで作る）
  - I1 `exec {ledger_fd}>` が規則から漏れ、今まさに漏れている → 採用（規則・表・見張りに足した）
  - I2 case の `)`・`local -a p=() q=()`・`IFS= read`・`${x#…}`・`$'\n'`・`''`・動的な代入先 → 採用（規則と表に足し、動的な代入先は `dynamic_targets` で既知の 2 行に固定）
  - I3 挙動の変更と README・不変条件が別の commit、commit 前に `--launcher-only` が無い → 採用（Task 2 の 1 つの commit にまとめ、その前に `--launcher-only`）
  - I4 試験と修正の順が設計と逆 → 採用（Task 2 で試験を先に足し、直す前の c3c で落ちることを確かめる）
  - I5 `-b` の比較が乱数の名前で落ちる → 採用（`self.fake_od()`）
  - M1 Step 3 の Expected の誤り → 採用 / M2 `git status` と走らない試験 → 採用（`cmp` で戻りを確かめ、両方の試験を走らせる） / M3 `local IFS` のときの矛盾と `COMPOSE_` → 採用（`test_no_parent_name_is_assigned_unexported`、`COMPOSE_` を足した） / M4 README の省略したコマンドと一覧の場所 → 採用 / M5 実機で子の環境を見ていない → 採用（Task 3 Step 3 で `/proc/<PID>/environ`） / M6 `export` する名前の、代入から `export` までの間 → 採用（範囲の外として不変条件と PR 本文に書く） / M7 review-data の当否の見直し → 採用（Task 4 Step 4）
- Codex（gpt-6.2-sol、所要 246 秒）: 見直しが必要。生の出力 `2026-12-13-parent-export-292/codex-initial.md`
  - C1 変異で消した名前を親から渡さなくなる、走らない試験、`git status` → 採用（Claude C2・M2 と同じ直し）
  - C2 `-b` の引数の比較が乱数の名前で落ちる → 採用（Claude I5 と同じ）
  - C3 `for item;`、case の `)`、`"…"` の中の `$(…)` を取り出しが拾わない。対応外の形を落とす規則が無い → 採用（規則と表に足し、`dynamic_targets` で対応外を落とす）
  - I1 値が維持されることを判定できない、両方で欠けると通る、README の例外 → 採用（値の比較、compose の呼び出しでの存在、README に「明示して渡す値は除く」）
  - I2 実装・文書・試験の順と commit → 採用（Claude I3・I4 と同じ）
  - I3 `test-build.sh` の変更が設計の「ゴールでないもの」に当たる → 採用（設計に `check` の 1 行を足すと書く。承認直後の 1）
  - I4 実機の前にイメージを確かめていない、Task 4 へ進む条件 → 採用（Task 3 Step 1 と末尾）
  - M1 systematic-debugging の位置、最後の報告の前の verification → 採用 / M2 検証の終了コードを個別に → 採用（走らせ方の節と各 Step）
- 確認限定巡 1: Codex（C1・C2・C3・I1〜I4、所要 86 秒）→ C1・C2・I2・I3 は直った。C3（対応外の形を落とす規則が動的な代入先だけ）・I1（直す前の普段の起動との対照、compose でない呼び出しでの不在、検査用コンテナが起動しない）・I4（`grep -i findsummits` がほかの checkout のイメージにも当たる）が一部残る → 反映（算術の代入を規則と表に足し、`unsupported_forms` と `test_no_unsupported_forms` を足した。Task 2 Step 3・6 に直す前と後の普段の起動の記録の比較、本起動に `use_claude_gate()`、compose でない呼び出しでの不在を足した。Task 3 Step 1 を `--check` で得たイメージ名の `podman image exists` にした）。生の出力 `2026-12-13-parent-export-292/codex-confirm1.md`
- 確認限定巡 2: Codex（C3・I1・I4、所要 64 秒）→ I4 は直った。C3（`${v:=値}` を拾わない）・I1（一時ディレクトリの名前がそろわず、直す前と後の `cmp` が挙動が同じでも落ちる）が残る → 反映（パラメータ展開の代入を規則と表に足し、扱う形が bash の代入の形で全部になると書いた。記録の一時ディレクトリを固定のパスにした）。生の出力 `2026-12-13-parent-export-292/codex-confirm2.md`
- 確認限定巡 3: Codex（C3・I1、所要 50 秒）→ 直った。実装に渡せる。生の出力 `2026-12-13-parent-export-292/codex-confirm3.md`
- 確認限定巡 1: Claude（C1・C2・I1〜I5、所要 30 秒）→ 全部直った。実装に渡せる。生の出力 `2026-12-13-parent-export-292/claude-confirm1.md`

区分: 境界（`c3c` 本体が子のプロセスに渡す環境を変え、`docs/development-invariants.md` の不変条件を変えるため。計画・実装完了時・PR 後の 3 段の二重レビュー）

推奨実装: Opus（ホストの Claude の新しいセッション）。判定順 3（取り出しの規則に境界事例が多く、Task 2 Step 3 で c3c が親の環境を読む件が見つかるなど、実装中に判断が残る見込み）で Claude。Sonnet でなく Opus にするのは、c3c の launcher が子に渡す環境という、セキュリティ境界にかかわる変更で、グローバル指示の「Opus を推す条件」に当たるため。Task 3 はホストの podman と承認者の端末が要るが、ホストの Claude のセッションで進められるので、判定順 4（Codex）には当たらない。実行方法は executing-plans（Task は 4 つで順に依存し、1 セッションに収まる）。

実装: Opus（ホストの Claude の新しいセッション。jj1xgo 指定、2026-12-13。推奨と同じ。実行方法は executing-plans）
