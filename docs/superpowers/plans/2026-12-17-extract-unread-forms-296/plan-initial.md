# 内部の変数の名前の取り出しが読み違える形を、読めない形に挙げる（#296）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `tests/test_c3c_internal_names.py` の取り出しが、展開を含むヒアドキュメントの区切りと、代入する添字を「読めない形」に挙げ、`<<-` の本文の継続を bash と同じに読む。

**Architecture:** `_Parser` に読めない形の位置の一覧 `unread` を足し、`_analyze` がその行を `unsupported_forms` に足す（今の `funsubs` と同じ流れ）。区切りはリダイレクトを読んだ時点で調べる。添字は、語（引用符を外し、展開の中身を除いた字面）、パラメータ展開の名前の部分、算術の本文、配列の書き方の `[…]` の 4 か所で、共通の関数 `_assigning_subscripts` が調べる。`<<-` は、行をつないでから先頭のタブを除いて区切りと比べる。

**Tech Stack:** Python 3 の unittest と re（試験のファイルの中だけ）、bash 5.3.15（期待値の根拠）。

**Spec:** `docs/superpowers/specs/2026-12-17-extract-unread-forms-296-design.md`（commit 64656c9。jj1xgo が 2026-12-17 に方式 A を選び、設計を承認した。添字を引用を外した字面で見ることは、計画の段で jj1xgo が決めた。下の Context）

## Context

#296 は、PR #295 の確認限定巡 3 で見つかった、取り出しが読み違える 4 つの形。どれも今の c3c には無いが、将来足したときに冒頭の `export -n` の一覧の見張りが黙って効かなくなる。設計で、(a)(b)(c) は読めない形に挙げて試験を落とし、(d) は正しく読むと決めた（jj1xgo、2026-12-17）。

計画の段で計画者が bash 5.3.15 で確かめたところ、引用した名前も添字を計算して代入する（配列 `a` があるときの `unset "a[X=0]"`・`test -v "a[X=0]"`・`[[ -v "a[X=0]" ]]`、`local 'a[X=0]=1'`・`declare 'a[X=0]=1'`）。名前の付かない配列の書き方 `b=([X=0]=v)`・`a+=([X=0]=v)` も代入する（連想配列 `declare -A m; m=([X=0]=v)` はしない）。設計の「引用の外の語」ではこれらを見落とすので、jj1xgo に聞き、**語は引用符を外した字面で見る**と決めた（2026-12-17。単一引用の中の awk などの `a[i++]` も挙がる。今の c3c には無く、当たったら人が決める）。設計書の該当の文は、計画者が承認の直後に直す（下の Global Constraints）。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画のため、Task 1 の前に 1 回読み込む）。
- 作業は worktree `.claude/worktrees/extract-unread-forms-296`（ブランチ `worktree-extract-unread-forms-296`、基点 0d8cb04、設計 64656c9）で行う。普段の checkout（リポジトリの直下）では `git switch` しない。
- 変えるのは `tests/test_c3c_internal_names.py` だけ。`c3c` 本体・README・`docs/`・`test-build.sh` は変えない（取り出しの試験の中の変更で、利用者に見える挙動は変わらない。README の 892 行目は試験の呼び方だけを書いていて、変える文が無い）。
- 合格の基準: 今の `c3c` で `C3cInternalNamesTests.test_no_unsupported_forms` が通る（`unsupported_forms(c3c の本文) == []`）。実装の後に何かが挙がったら、検査を緩めたり c3c を書き換えたりせずに止まり、挙がった行を jj1xgo に示して聞く。
- 添字の検査は語・展開・算術の単位で行い、c3c の本文全体に正規表現をかけない（345 行目のコメントの `dirs[i++]` に当たる）。コメントは見ない。
- (c) を正しく読む（`X` を代入される名前に足す）ことはしない。連想配列では代入しないため（設計の「ゴールでないもの」）。挙げるだけ。
- ファイルを編集したら、同じターンで `./lint.sh` を回し、rc 0・WARNING 0・最後の行 `lint OK` を確かめる。例外は root `AGENTS.md`「開発の進め方」のとおり（shellcheck・ruff の版が CI の固定版と違うという WARNING は、README.md「変更後の確認」節が想定内とする場合だけ認め、報告に版を書く。Compose の検証や ruff の検査を飛ばしたときは理由とともに `not run` と報告し、PR の CI の成功で確かめる）。
- push は jj1xgo に確かめてから行う。
- 計画者が承認の直後に行い、実装者は作らず変えないもの: (1) 設計書の「ゴール」の (c) の文と「決まっていること」の「添字の検査は、語・展開・算術の単位で行う」の文に、語は引用符を外した字面で見ること（引用した名前と配列の書き方の `[…]` も含む）と、その決定（jj1xgo、2026-12-17）を書く。(2) この計画の写し `docs/superpowers/plans/2026-12-17-extract-unread-forms-296.md` を置く。写すときに、記録節のホストの一時パスと session の識別子を外し、保存した生の出力の相対の名前（`2026-12-17-extract-unread-forms-296/<名前>.md`）に置き換える。

## Review Focus

- 今の c3c の単一引用の中のコード（awk・python・jq）: 語を引用符を外した字面で見るので、`NAME[…]` の添字に代入の演算子があれば挙がる。計画者の grep では、c3c の本文で当たるのはコメントの 345 行目だけ。Task 4 Step 1 の c3c の試験で確かめる。
- 展開の中のコメント（`x=$(# a[i++]<改行>:)`）と、引用していない区切りのヒアドキュメントの本文の地の文（`a[X=0]` は bash に読まれない）: 挙げない。語の字面に `$(…)` の中身を入れないこと、本文は展開だけを読むことで守る。Task 3 の `test_subscripts_not_reported` で見る。
- ヒアストリング `<<<"$x"`・`<<< $'a'`: 区切りでないので挙げない。Task 2 の `test_heredoc_delimiters_not_reported` で見る。
- `$a[X=0]`（`${a}` の後ろに字の `[X=0]`。bash は代入しない）と、既定値の語 `${x:-a[X=0]}`: 挙げない。Task 3 の `test_subscripts_not_reported` で見る。
- 比較の演算子（`==`・`!=`・`<=`・`>=`）と、添字の外の `++`（`a[0]++`）: 挙げない。今ある `(( a1[0]++ ))`・`(( ++a2[i] ))` の例が `unsupported_forms == []` のまま通ることでも見る。

---

### Task 1: `<<-` の本文の継続を、つないでからタブを除く（(d)）

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（`_Parser.skip_heredocs`、`ShellNameExtractionTests`）

**Interfaces:**
- Consumes: なし
- Produces: なし（`skip_heredocs` の中の比べ方だけを変える）

- [ ] **Step 1: 落ちる試験を書く**

`ShellNameExtractionTests` に足す:

```python
def test_heredoc_tab_strip_after_joining(self):
    # bash は <<- の本文で、行末の \ でつないでから先頭のタブを除く（<タブ>E\<改行><タブ>OF は E<タブ>OF で区切りでない）。
    text = ': <<-EOF\n\tE\\\n\tOF\nX3=after\nEOF'
    self.assertEqual(assigned_names(text), set())
    self.assertIn('E\\', unsupported_forms(text))  # 語の中の継続としては今までどおり挙がる
```

`test_assigned_names` の `cases` に足す（今も通る。つないでから除いても変わらないことを留める）:

```python
(': <<-EOF\n\t\\\n\tEOF\nX6=a\nEOF', {'X6'}),
(': <<-EOF\n\\\n\t\tEOF\nX7=a\nEOF', {'X7'}),
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k test_heredoc_tab_strip_after_joining -v`
Expected: FAIL（`assigned_names` が `{'X3'}`）

- [ ] **Step 3: `skip_heredocs` を直す**

物理行ごとの `line.lstrip('\t')` をやめ、区切りと比べるときに、つないだ論理行の先頭のタブを除く（`strip_tabs` のときだけ）。行末の `\` の数え方と、区切りを引用したとき（つながない）の比べ方は変えない。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v`
Expected: すべて OK（13 件と、足した 1 件）

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: <<- の本文の継続を、つないでから先頭のタブを除いて区切りと比べる（#296）"
```

---

### Task 2: 展開を含むヒアドキュメントの区切りを挙げる（(a)(b)）

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（`_Parser.__init__`・`merge`・`next_token`、`_analyze`、`ShellNameExtractionTests`）

**Interfaces:**
- Consumes: なし
- Produces: `_Parser.unread: list[int]`（読めない形の位置。本文の先頭からの文字の位置）。`merge(inner, offset)` は `inner.unread` を `offset` だけずらして足す。`_analyze` は `parser.unread` の各位置の行（`line_of`）を `unsupported` に足す。Task 3 も同じ一覧に足す。

- [ ] **Step 1: 落ちる試験を書く**

```python
def test_heredoc_delimiters_with_expansions_are_reported(self):
    # 区切りの語に $ か ` があると、取り出しは区切りを正しく読めない（${P:-"E"} は字面のまま区切りになり本文は展開される。
    # $'EOF' の区切りは EOF）。読まずに挙げる。
    for text, line in ((': <<${P:-"E"}\n${ X1=1; } ${X2:=v}\n${P:-"E"}\nX3=after', ': <<${P:-"E"}'),
                       (": <<$'EOF'\n${Q1:=v}\nEOF\nX3=after", ": <<$'EOF'"),
                       (': <<-"$D"\n\tx\n\t$D', ': <<-"$D"'),
                       (': <<`echo E`\nx\n`echo E`', ': <<`echo E`'),
                       ('cat <<$E >f\nx\n$E', 'cat <<$E >f')):
        with self.subTest(text=text):
            self.assertIn(line, unsupported_forms(text))

def test_heredoc_delimiters_not_reported(self):
    for text in ('cat <<<"$x"', "cat <<< $'a'", 'cat <<EOF\n$x\nEOF', "cat <<'EOF'\n$x\nEOF", 'cat <<-EOF\n\t$x\n\tEOF'):
        with self.subTest(text=text):
            self.assertEqual(unsupported_forms(text), [])
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k heredoc_delimiters -v`
Expected: `test_heredoc_delimiters_with_expansions_are_reported` が FAIL、`test_heredoc_delimiters_not_reported` は OK

- [ ] **Step 3: 実装する**

`next_token` の `<<`・`<<-` の枝で、区切りの語の `target.raw` に `$` か `` ` `` があれば `self.unread.append(target.pos)`。区切りの読み方（`heredocs` に足すこと）は今のまま。`__init__` に `self.unread = []`、`merge` と `_analyze` に上の Interfaces のとおり足す。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v`
Expected: すべて OK

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: 区切りに \$ か \` を含むヒアドキュメントを、取り出しが読めない形に挙げる（#296）"
```

---

### Task 3: 代入する添字を挙げる（(c)）

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（モジュールの定数と関数、`_Parser` の `read_word`・`double_quote`・`expansions`・`param`・`arith`、モジュールの冒頭の説明と `_Parser` の docstring、`ShellNameExtractionTests`、`C3cInternalNamesTests.test_no_unsupported_forms` のコメント）

**Interfaces:**
- Consumes: `_Parser.unread`（Task 2）
- Produces: `SUBSCRIPT_OPERATOR`（添字の中の代入の演算子の正規表現: `<<=`・`>>=`・`[-+*/%&|^]=`・前後が `=!<>` でない `=`・`++`・`--`）。`_assigning_subscripts(text: str, keyless: bool = False) -> list[int]`: `text` の中の、前が英数字・`_`・`$` でない `NAME[` の添字（`[` から対応する `]` まで。入れ子の `[…]` を数える。閉じなければ終わりまで）に `SUBSCRIPT_OPERATOR` があれば、その `NAME` の位置を返す。`keyless` なら、`text` が `[` で始まるときその添字も調べ、当たれば 0 を返す（配列の書き方の `[…]=`）。

- [ ] **Step 1: 落ちる試験を書く**

`test_assigned_names` の `cases` から `('echo $[ a1[D4=0] ]', {'D4'})` を外す（下で挙げる形になる）。`ShellNameExtractionTests` に足す:

```python
def test_assigning_subscripts_are_reported(self):
    # 添字の中の代入は、配列の種類で代入するかが変わる（連想配列ではしない）ので、取り出しは読まずに挙げる。
    # 語は引用符を外した字面で見る（引用した名前も代入に使われる。単一引用の中のコードも挙がる。2026-12-17 jj1xgo 決定）。
    for text in (': ${a[X=0]:=v}', 'echo $((a[X=0]=1))', '(( a[X=0]=1 ))', 'echo $[a[X=0]=1]', 'echo $[ a1[D4=0] ]',
                 'a[X=0]=v', 'echo ${a[X=0]}', 'echo "${a[X=0]}"', 'echo ${#a[X=0]}', 'local a[X=0]=1',
                 "local 'a[X=0]=1'", 'read a[X=0]', 'printf -v a[X=0] %s v', '[[ -v a[X=0] ]]', '[[ -v "a[X=0]" ]]',
                 'unset "a[X=0]"', "test -v 'a[X=0]'", "unset $'a[X=0]'", 'b=([X=0]=v)', 'a+=([i++]=v)',
                 'x=${a[i++]}', '(( a[i++] ))', '(( a[X+=1] ))', '(( a[X<<=1] ))', '(( a[--i] ))',
                 'echo ${a[b[X=0]]}', '(( a[b[0]+X=1] ))', 'x=$(f a[X=0])', "awk '{ a[i++] }'", 'echo "a[X=0]"'):
        with self.subTest(text=text):
            self.assertIn(text, unsupported_forms(text))
    # 引用していない区切りのヒアドキュメントの本文の展開も、組み込みや関数に渡すと今のシェルで計算される。
    self.assertIn('${a[X=0]}', unsupported_forms(': <<EOF\n${a[X=0]}\nEOF'))

def test_subscripts_not_reported(self):
    for text in ('a[i]=1', 'm[k]=v', 'echo ${a[0]}', '(( a[0] == 1 ))', '(( a[i] <= 2 ))', '(( a[i] != 2 ))',
                 '(( a[x>=1] ))', 'echo $a[X=0]', 'echo ${x:-a[X=0]}', '# a[i++]', 'x=1 # a[X=0]',
                 'x=$(# a[i++]\n:)', ": <<'EOF'\n${a[X=0]}\nEOF", ': <<EOF\na[X=0]\nEOF', 'arr=(a b)'):
        with self.subTest(text=text):
            self.assertEqual(unsupported_forms(text), [])
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k subscripts -v`
Expected: `test_assigning_subscripts_are_reported` が FAIL、`test_subscripts_not_reported` は OK

- [ ] **Step 3: 実装する**

Interfaces の `SUBSCRIPT_OPERATOR` と `_assigning_subscripts` を足し、次の 4 か所で呼んで、当たった位置を `self.unread` に入れる。

- 語: `read_word` で、引用符を外し展開の中身を除いた字面を作る（地の字、`\` の次の字、`'…'`・`$'…'` の中身、`"…"` の中の展開でない字。`$(…)`・`` `…` ``・`${…}`・`$((…))`・`$[…]`・`<(…)` の中身は入れない。中は、それぞれの読み取りが見る）。`"…"` の中の地の字は、`double_quote`・`expansions` に集める先を渡すなどして取る。当たれば語の始まりの位置（`start`）を入れる。配列の書き方の枝（`NAME=(…)` の中の語）では `keyless=True` で調べる。
- パラメータ展開: `param` で、`${` の後ろが `[#!]?NAME[` で始まるとき、その名前の添字だけを調べる（既定値などの後ろの語は見ない）。当たれば `${` の位置。
- 算術: `arith` の本文（`s[start:self.i]`）を調べ、当たれば `start` に返った位置を足した位置。
- 試験のファイルの冒頭の説明、`_Parser` の docstring、`test_no_unsupported_forms` のコメントに、新しく挙げる形（展開を含む区切り、代入する添字〈引用した名前、単一引用の中も〉）を足す。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v`
Expected: すべて OK。`C3cInternalNamesTests.test_no_unsupported_forms` も OK（今の c3c で何も挙がらない）。ここが FAIL なら、Global Constraints の合格の基準のとおり止まって jj1xgo に聞く。

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: 添字の中に代入がある形を、取り出しが読めない形に挙げる（#296）"
```

---

### Task 4: 全体の確かめと PR

- [ ] **Step 1: 全体の確かめ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。
Run: `./test-build.sh --launcher-only` → 最後の集計が `FAIL=0`（`c3c の内部の変数の名前の一覧` の検査が PASS）。
変異の確かめ（commit の後の作業ツリーで行い、確かめたら `git checkout -- tests/test_c3c_internal_names.py` で戻す）: (1) Task 2 の `unread.append` を外すと `test_heredoc_delimiters_with_expansions_are_reported` が落ちる。(2) `_assigning_subscripts` が常に空を返すと `test_assigning_subscripts_are_reported` が落ちる。(3) `skip_heredocs` を物理行ごとにタブを除く形に戻すと `test_heredoc_tab_strip_after_joining` が落ちる。結果を PR 本文に書く。
引数なしの `./test-build.sh`・`--build-only`・`--config-ro-only` は not run（実イメージのビルドと実 podman が要る。変更は試験のファイルの中だけで、`--launcher-only` が含む）と PR 本文に書く。

- [ ] **Step 2: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch（push して PR を作る選択肢を名前で選ぶ）

push の前に jj1xgo に確かめる。PR の題は「test: 内部の変数の名前の取り出しが読み違える形を、読めない形に挙げる（#296）」、本文は `Closes #296`、変更（(a)(b)(c) は挙げる、(d) は直す、(c) の範囲を Issue の表から広げたことと引用を外して見る決定）、変異の確かめの結果、検証（実行したものと not run）、区分 通常で計画レビュー済み・PR 前の正式なレビューなし・PR 後の二重レビューはこれから作成に関わっていないセッションで行うこと、署名（実効モデルを transcript で確かめてから書く）。

- [ ] **Step 3: handover と完了の報告**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（CI の run の SHA と結果、PR 本文に書いたことを確かめてから報告する）

handover skill（`~/.agents/skills/handover/SKILL.md`）で、PR 後の二重レビューを次の一手の先頭に書く（作成に関わっていない対話セッションが Claude 側を担い、Codex は Sol を起動した直後に Astra も起動する。グローバル `AGENTS.md` の『ホストのレビューの Codex 側に Astra（6.3）も加える』）。台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。

---

## 計画レビューの記録

- Self-Review: 「今も通る」と書いた例（Task 1 の X6・X7、Task 2 の `test_heredoc_delimiters_not_reported`、Task 3 の `test_subscripts_not_reported`）が今の取り出しで `[]` と期待どおりになることを計画者が実行して確かめた。`$a[X=0]`・`${x:-a[X=0]}` が bash で代入しないこと、`b+=([i++]=v)` が代入することを bash 5.3.15 で確かめ、`$` の後ろの名前を除く条件を Interfaces に書いた。既存の例 `echo $[ a1[D4=0] ]` が新しい検査に当たるので、Task 3 Step 1 で外して挙げる側へ移すと書いた。

区分: 通常（変わるのは試験のファイル `tests/test_c3c_internal_names.py` だけ。c3c 本体・止める条件・権限・秘密・`~/.claude` には触れない。見張りの検査を締める向きの変更で、緩めない。計画レビューと PR 後の二重レビューを行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、設計判断は設計と計画で済み〈引用の扱いも計画の段で jj1xgo が決めた〉、ホスト専用でもない。計画が試験の中身と Expected まで決めているので 6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。push は Task 4 で jj1xgo に確かめる）
