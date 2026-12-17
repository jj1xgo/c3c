# 内部の変数の名前の取り出しが読み違える形を、読めない形に挙げる（#296）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `tests/test_c3c_internal_names.py` の取り出しが、c3c に普通に書く形（範囲の外は Context の 3・4・6）で本文の字面に現れるヒアドキュメントの区切りと添字のうち、境界と中身を字句で確かめられないものを「読めない形」に挙げ（止める側に倒す）、`<<-` の本文の継続を bash と同じに読む。

**Architecture:** 新しい関数 `_unread_lines(text, heredoc_bodies, comments)` が、論理行ごとに字面を見て、読めない形の行を返す。`_analyze` はその行を `unsupported_forms` に足す。`_Parser` は、ヒアドキュメントの本文の範囲と、コメントとして読んだ `#` の位置を記録するだけにする（`skip_heredocs` の比べ方の直しは (d)）。区切りは、取り出しの引用の外し方と bash の読みが一致する形だけを認め、それ以外は挙げる。添字は、名前（間に引用符・`$'`・`$"`・`\` が挟まってもよい）・`}`・`)`・`` ` ``・`$1` などの直後の `[…]` の中身が許可した単純な形でないか閉じなければ挙げ、配列の書き方の `[…]=` は境界が決まらなければ挙げ、境に引用の欠片や `\` を貼った `[`・`]=` も挙げる。`$'…'` の中の `\x` などの逃がしも挙げる。読まずに飛ばすのは、区切りを引用したヒアドキュメントの本文と、取り出しがコメントとして読んだ `#` で始まる行だけ。

**Tech Stack:** Python 3 の unittest と re（試験のファイルの中だけ）、bash 5.3.15（期待値の根拠）。

**Spec:** `docs/superpowers/specs/2026-12-17-extract-unread-forms-296-design.md`（commit 64656c9。jj1xgo が 2026-12-17 に方式 A を選び、設計を承認した。計画の段で jj1xgo が決め直したことは下の Context。設計書への反映は承認の直後に計画者が行う）

## Context

#296 は、PR #295 の確認限定巡 3 で見つかった、取り出しが読み違える 4 つの形。どれも今の c3c には無いが、将来足したときに冒頭の `export -n` の一覧の見張りが黙って効かなくなる。設計で、(a)(b)(c) は読めない形に挙げて試験を落とし、(d) は正しく読むと決めた（jj1xgo、2026-12-17）。

計画の段で、jj1xgo が次を決めた（どれも 2026-12-17）。

1. 添字は引用符の中も見る（bash 5.3.15 で、`unset "a[X=0]"`・`local 'a[X=0]=1'` なども代入する）。単一引用の中の awk などの `a[i++]` も挙がることを受け入れた。
2. (c) は「止める側の許可リスト」にする。初回の計画レビューで、語ごとに演算子を探す方式に反例が続けて出たため（語が空白や `<<` で切れる、展開の中の `]`、`$'\x3d'`、`X=!i` など）。
3. 保証は「本文の字面に現れる区切りと添字は、境界と中身を字句で確かめられなければ挙げる」。範囲の外は種類で書く: (1) 名前・添字・区切りが展開の値で決まるもの（`i='X=0'` のときの `${a[i]}`、`$(printf 'a[X=0]')`、nameref、`declare -a a=($x)`、波括弧の展開 `a{[,}X=0]` など）、(2) 複数行の `"…"` の中で行頭が `#` の行。2 巡目のレビューで、候補の選び方と区切りの語の終わりにも同じ型の反例が出て、計画に関わっていない Claude の診断（「悪い形を探す」作りが候補の判定と区切りに残っている）を受けて決めた。（3 巡目の後に計画者の判断で (2) を外したが、4 巡目の後に 6 で戻した。）
4. 添字のほかに算術として計算され代入が起きる場所（`${x:i++}`・`${a[@]:i++}` の位置と長さ、`[[ 1 -eq X=1 ]]`、`declare -i` の変数への代入。計画者が bash 5.3.15 で 5 つとも代入を確かめた）は #296 の外で、別の Issue に起票する（計画者が承認の直後に行う）。
5. 名前・`[`・`]`・`=` の境に固定の引用片や `\` を貼る形（`unset a$''[X=1]`、`declare -a 'b=(''[X=1]=v)'` など）は、狭めた規則（Task 3 の規則 D）で挙げる。3 巡目のレビューで巡ごとに新しい例が出る型と分かり、計画者が 3 つの扱い（狭めた規則で挙げる、範囲の外にする、方式を見直す）を示して聞いた。
6. 保証は「c3c に普通に書く形」に絞る。4 巡目でも、bash を実行できる Codex 側が bash で確かめた新しい Critical を出し続けた（引用片で名前や `+=` を組み立てる形、取り出し自身が bash と違う読みをする入れ子の形）ため、計画者が 3 つの扱い（保証を絞る、方式を見直す、5 巡目も直しを重ねる）を示して聞いた。#296 は c3c をうっかり書き換えたときの見張りで、わざと組み立てた形まで保証しない。範囲の外に次を足し、3 の (2) を戻す。(3)(4) は字句で閉じた種類で、取り出しの読みで後から決めない: (3) 名前・`[`・`]`・`+`・`=` のどれかの隣で、引用（`'`・`"`・`$'`・`$"`）か `\` が始まるか終わる形（`'a'1[X=7]`・`a''1[X=7]`・`a\1[X=7]`・`unset a'[X=0]'`・`[X=7]+''=v` など。語全体を引用する `unset "a[X=0]"` は範囲の中。規則 D などで当たる形は挙げるが、この種類の検出は保証しない）、(4) 算術（`$((…))`・`((…))`・`$[…]`）か添字の中にある `$(…)`・バッククォートの、さらに内側の引用符・コメント（`$(( $( : ")))"; … ))`、`[0$( : # ]<改行>…` など）、ヒアドキュメントを保留した行で改行をまたぐ `$(…)`、extglob のパターン（`?(`・`*(`・`+(`・`@(`・`!(`。`<<@(…)` など）。`${x:-$(cmd)}`・`"${x:-"既定値"}"`・`$(( $(wc -l < f) + 1 ))` のような c3c にふつうにある形は範囲の中（5 巡目の直しで (4) を広く書きすぎたのを、計画者が承認の前に狭め直した）。理由: 飛ばす行（引用した本文、コメントの行）の判定は取り出し（`_Parser`）の読みに頼り、(4) の形では取り出しが bash と違う読みをして、その行を黙って飛ばしうる。範囲の外にした形は、別の Issue に記録する（計画者が承認の直後に行う）。

誤って挙がる形（どれも試験が落ちるので黙っては通らない。今の c3c には無い）: 行末のコメントの中、引用していない区切りのヒアドキュメントの本文の地の文（`a[X=0]` など）、`grep`・`=~` の名前の直後の文字クラス（`x[a-z]`）、算術のシフト（`$(( 1 << $n ))`・`(( x <<=$y ))`）、`[ … ]` の後ろの同じ行の `NAME[…]=`（`[ -n "$x" ] && a[0]=1`）、`echo "a[X=0]"` のような文字列、引用の欠片を前に貼った配列の要素（`b=(''[X=1]=v)`。bash は代入しない）、`<<` の後ろの `<(`・`>(`。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画のため、Task 1 の前に 1 回読み込む）。
- 作業は worktree `.claude/worktrees/extract-unread-forms-296`（ブランチ `worktree-extract-unread-forms-296`、基点 0d8cb04、設計 64656c9）で行う。普段の checkout（リポジトリの直下）では `git switch` しない。
- 実装者が変えるのは `tests/test_c3c_internal_names.py` だけ。`c3c` 本体・README・`docs/`・`test-build.sh` は変えない（README の 892 行目は試験の呼び方だけを書いていて、変える文が無い）。`_Parser` の振る舞いの変更は、Task 1 の `skip_heredocs` の比べ方と、Task 2 の本文の範囲とコメントの位置の記録（`__init__`・`skip_heredocs`・`next_token`・`merge`）だけ（docstring は直す）。
- 合格の基準: 今の `c3c` で `C3cInternalNamesTests.test_no_unsupported_forms` が通る（`unsupported_forms(c3c の本文) == []`）。
- 想定外の結果のときは止まる: どの Step でも、Expected と違う結果（c3c の試験が FAIL、既存の例が新しく挙がる〈Task 3 で外す `echo $[ a1[D4=0] ]` を除く〉、bash の期待値と合わないなど）が出たら、期待値や規則を書き換えて通したり c3c を書き換えたりせずに止まり、出た結果を jj1xgo に示して聞く。変異を入れている途中なら、結果を書き留めて自分の変異を戻してから止まる。
- 範囲の外（検出を保証しない。字面が検査に当たれば挙がってよい。試験のファイルの説明に書く）: Context の 3 の (1)(2)、6 の (3)(4)、4 の算術の場所。
- (c) を正しく読む（`X` を代入される名前に足す）ことはしない。連想配列では代入しないため（設計の「ゴールでないもの」）。
- Task 1〜3 の commit は、この計画の承認で認められたものとして扱う。push は別に確かめる（下）。
- ファイルを編集したら、同じターンで `./lint.sh` を回し、rc 0・WARNING 0・最後の行 `lint OK` を確かめる。例外は root `AGENTS.md`「開発の進め方」のとおり（shellcheck・ruff の版が CI の固定版と違うという WARNING は、README.md「変更後の確認」節が想定内とする場合だけ認め、報告に版を書く。Compose の検証や ruff の検査を飛ばしたときは理由とともに `not run` と報告し、PR の CI の成功で確かめる）。
- push は jj1xgo に確かめてから行う。
- 計画者が承認の直後に、このブランチで行い、実装者は作らず変えないもの（(1)〜(3) は一つの commit。`./lint.sh` を通してから）: (1) 設計書を Context の 1〜6 に合わせて直す（「ゴール」の (a)(b)(c)、「ゴールでないもの」、「してはいけないこと」の本文全体への正規表現の項、「作り方の案」、「決まっていること」の区切りの検査の時点と添字の検査の単位、「実装者に任せること」の検査の場所・行の決め方・「挙げてはいけない形」の単一引用の例）。(2) この計画の写し `docs/superpowers/plans/2026-12-17-extract-unread-forms-296.md` を置く。(3) 計画レビューと診断の生の出力と版を `docs/superpowers/plans/2026-12-17-extract-unread-forms-296/` に置く。写すときに、ホストの絶対パスと session の識別子を外し、記録節の参照を相対の名前（`2026-12-17-extract-unread-forms-296/<名前>.md`）に置き換え、`grep -rnE '/home/[a-z]|/tmp/[a-z]' <置いたファイル>` が何も出さないことを確かめる。(4) 別の Issue を 2 つ起票する（どちらも enhancement、priority-low。署名は実効モデル）: Context の 4 の算術の場所（bash 5.3.15 の確かめと、#296 の範囲の外にしたことを書く）と、Context の 6 の (3)(4) の形（計画レビューで bash 5.3.15 で確かめた反例と、`_Parser` の読みに頼らない検査〈本物の構文解析器を使うなど〉が要ることを書く）。

## Review Focus

- 今の c3c の Python・jq・正規表現の中の `[`: c3c の `r'[0-9a-f]'`（名前と引用符の後ろの `[`）は `<<'PYTHON'` の本文にあり、引用したヒアドキュメントの本文として飛ばす。`=~ ^[A-Za-z_][A-Za-z0-9_]*=` の 2 つ目の文字クラス（前が `]`）や `=1[[:space:]]` は候補にならない。単一引用の終わりの `…$'`（`grep 'x$' f`）を `$'…'` と取り違えない（規則 C は、閉じない `$'` では論理行の残りに逃がしがあるときだけ挙げる）。Task 4 Step 1 の c3c の試験と、Task 3 の `test_simple_subscripts_not_reported` で見る。
- ヒアストリング `<<<"$x"` と算術のシフトの代入 `(( x <<= 2 ))`・`(( x <<= $y ))`: 区切りの語が `=` だけなので挙げない。Task 2 の `test_heredoc_delimiters_not_reported` で見る。
- 行の継続をまたぐ形（`cat << \<改行>$E`）と、継続の後ろで閉じる引用（`cat <<"EO \<改行>F"`）: 行頭が `#` でない行の行末の奇数個の `\` は次の行とつなぐ。報告する行は最初の物理行。Task 2 の試験と既存の例で見る。
- 行頭が `#` の行の扱い: 取り出しがコメントとして読んだ `#`（`next_token` の `#`）で始まる行だけを、行末の `\` でもつながずに飛ばす（既存の例 `# c \<改行>C1=1`）。引用していないヒアドキュメントの本文、`${v:-…}` の中、複数行の `"…"` の中の `#` の行は読む（`# ${a[X=0]}` は展開される）。関数の本体や `$(…)` の中のコメントは飛ばす。Task 3 の試験で見る。
- 配列の値の `[…]`（`b=([X=0])`・`b=("[X=0]")`。bash は文字列として入れ、代入しない）と `[[ … ]]`・`[ … ]`: 配列の書き方の規則に当たらない。Task 3 の `test_simple_subscripts_not_reported` で見る。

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
(': <<-EOF\n\t\\\n\tEOF\nX6=a', {'X6'}),
(': <<-EOF\n\\\n\t\tEOF\nX7=a', {'X7'}),
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k test_heredoc_tab_strip_after_joining -v`
Expected: FAIL（`assigned_names` が `{'X3'}`）

- [ ] **Step 3: `skip_heredocs` を直す**

物理行ごとの `line.lstrip('\t')` をやめ、区切りと比べるときに、つないだ論理行の先頭のタブを除く（`strip_tabs` のときだけ）。行末の `\` の数え方と、区切りを引用したとき（つながない）の比べ方は変えない。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v`
Expected: すべて OK（14 件）

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: <<- の本文の継続を、つないでから先頭のタブを除いて区切りと比べる（#296）"
```

---

### Task 2: 論理行の走査と、区切りの語の検査（(a)(b)）

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（モジュールの定数と関数、`_Parser.__init__`・`skip_heredocs`・`next_token`・`merge`、`_analyze`、`ShellNameExtractionTests`）

**Interfaces:**
- Consumes: なし
- Produces:
  - `_Parser.heredoc_bodies: list[tuple[int, int, bool]]`: `skip_heredocs` が読んだ本文ごとの `(body_start, body_end, quoted)`（今の関数の中の同じ名前の値。本文の先頭からの文字の位置で、`body_end` は区切りの行の先頭）。
  - `_Parser.comments: list[int]`: `next_token` がコメントとして読み飛ばした `#` の位置（`elif c == '#':` の枝で `self.i` を足す）。
  - `merge(inner, offset)` は `inner.heredoc_bodies` と `inner.comments` を `offset` だけずらして足す。
  - `HEREDOC_WORD = re.compile(r'''(?:[^\s;&|<>()$`'"\\]|'[^'"$`\\\t]*'|"[^"'$`\\\t]*"|\\[^\n'"\\$`\t])*(?=[ \t;&|()]|[<>](?!\()|$)''')`: 区切りの語として認める形。取り出し（`next_token` は引用符と `\` を入れ子によらずすべて消して区切りにする）と bash の引用の外し方が一致する形だけにする: `$`・`` ` ``・タブを含まない、`'…'` の中に `"` も `\` も無い、`"…"` の中に `'` も `\` も無い、`\` の後ろが引用符・`\`・`$`・`` ` `` でない、引用が論理行の中で閉じる、語の終わりが空白・`;&|()`・論理行の終わりか、後ろに `(` が続かない `<`・`>`。
  - `_unread_lines(text: str, heredoc_bodies: list[tuple[int, int, bool]], comments: list[int]) -> list[str]`: 物理行を順に見て、(1) 行の先頭が区切りを引用した本文の中（`body_start <= 行の先頭 < body_end` で `quoted`）なら飛ばす、(2) 空白とタブを除いた最初の字が `#` で、その位置が `comments` にあれば飛ばす（つながない）、(3) それ以外は、行末の `\` の連なりが奇数なら最後の `\` を除いて次の物理行とつなぎ（繰り返す）、論理行を作る。ただし、その物理行の中に `comments` の位置があるとき（`\` はコメントの一部）と、次の物理行が (1)(2) で飛ばす行のときは、つながない。論理行が読めない形を含めば、その最初の物理行の `strip()` を 1 回だけ返す（本文の順。同じ字面の行が別の場所にあれば、それぞれ返す。ほかの検査〈`_in_word_continuations` など〉が同じ行を挙げても重ねてよい）。Task 2 では区切りの規則だけを入れ、Task 3 が添字の規則を足す。
  - 区切りの規則: 論理行の `<<(?!<)-?` の各一致について、(a) 直前が `<` なら（ヒアストリングの `<<<` の後ろの 2 字）、その `<` の前の `\` の連なりが奇数のとき（`\<<<` は `\<` と `<<` に分かれる）だけ挙げ、ほかは飛ばす、(b) そうでなければ、後ろの空白とタブを飛ばした位置から `HEREDOC_WORD.match` が失敗すれば挙げる。
  - `_analyze` は `unsupported.extend(_unread_lines(text, parser.heredoc_bodies, parser.comments))` を足す。

- [ ] **Step 1: 落ちる試験を書く**

```python
def test_heredoc_delimiters_with_expansions_are_reported(self):
    # 区切りの語に $ か ` があるか、語の終わりが決まらないと、取り出しは区切りを正しく読めない（${P:-"E"} は字面のまま
    # 区切りになり本文は展開される。$'EOF' の区切りは EOF）。論理行の字面で探して挙げる（算術や $(…) の中も）。
    for text, line in ((': <<${P:-"E"}\n${ X1=1; } ${X2:=v}\n${P:-"E"}\nX3=after', ': <<${P:-"E"}'),
                       (": <<$'EOF'\n${Q1:=v}\nEOF\nX3=after", ": <<$'EOF'"),
                       (': <<-"$D"\n\tx\n\t$D', ': <<-"$D"'),
                       (': <<`echo E`\nx\n`echo E`', ': <<`echo E`'),
                       ('cat <<$E >f\nx\n$E', 'cat <<$E >f'),
                       ("echo $(( $(cat <<$'EOF'\n1\nEOF\n) ))", "echo $(( $(cat <<$'EOF'"),
                       ('cat << \\\n$E\nx\n$E', 'cat << \\'),
                       (": <<'A '$'B'\nfoo\nA B\nY=1", ": <<'A '$'B'"),
                       (": <<=$'B'\nfoo\n=B\nY=1", ": <<=$'B'"),
                       (": <<A\\ $'B'\nfoo\nA B\nY=1", ": <<A\\ $'B'"),
                       (": <<'EO\nF'\nx", ": <<'EO"),
                       # 取り出しは引用符と \ をすべて消して区切りにするので、bash と読みが食い違う（後ろの X=1 を本文とみなす）。
                       (': <<\'A"B\'\nA"B\nX=1', ': <<\'A"B\''), (": <<\"a'b\"\na'b\nX=1", ": <<\"a'b\""),
                       (': <<A\\\\B\nA\\B\nX=1', ': <<A\\\\B'), (': <<\\\\\nbody\n\\\nX=1', ': <<\\\\'),
                       (': <<\\$E\n$E\nX=1', ': <<\\$E'), (": <<-'\tE'\n\tE\nX=1", ": <<-'\tE'"),
                       # 語の途中の <( は語の終わりでない。\< の後ろの << はヒアドキュメント。
                       (': <<E<(printf F)\nbody\nE<(printf F)\nX=1', ': <<E<(printf F)'),
                       (": <<A<(true)$'B'\nA<(true)B\nX=1", ": <<A<(true)$'B'"), (": \\<<<$'E'\nE\nX=1", ": \\<<<$'E'"),
                       # 誤って挙がるが、止める側に倒す形（算術のシフト）。
                       ('(( x <<=$y ))', '(( x <<=$y ))'),
                       ('echo $(( 1 << $n ))', 'echo $(( 1 << $n ))')):
        with self.subTest(text=text):
            self.assertIn(line, unsupported_forms(text))

def test_heredoc_delimiters_not_reported(self):
    for text in ('cat <<<"$x"', "cat <<< $'a'", 'cat <<EOF\n$x\nEOF', "cat <<'EOF'\n$x\nEOF", 'cat <<-EOF\n\t$x\n\tEOF',
                 '(( x <<= 2 ))', '(( x <<= $y ))', '# cat <<$E', 'f() {\n  # cat <<$E\n  :\n}', 'cat <<"E F"\nx\nE F',
                 # コメントの中の \ ではつながず、飛ばす行（引用した本文・コメントの行）にもつながない。
                 ": <<'EOF' # comment \\\ncat <<$E\nEOF", ': \\\n# cat <<$E',
                 'cat <<EOF>f\nx\nEOF', 'cat <<\\EOF\nx\nEOF', 'cat <<E"O"F\nx\nEOF'):
        with self.subTest(text=text):
            self.assertEqual(unsupported_forms(text), [])

def test_unread_lines_report_each_logical_line_once(self):
    # 1 つの論理行は最初の物理行で 1 回だけ。同じ字面の行が 2 か所にあれば 2 回。
    self.assertEqual(unsupported_forms('cat <<$A <<$B\nx\n$A\ny\n$B'), ['cat <<$A <<$B'])
    self.assertEqual(unsupported_forms('x=1 \\\n  cat <<$E\nb\n$E'), ['x=1 \\'])
    self.assertEqual(unsupported_forms('cat <<$E\n$E\ncat <<$E\n$E'), ['cat <<$E', 'cat <<$E'])
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k heredoc_delimiters -k unread_lines -v`
Expected: `test_heredoc_delimiters_with_expansions_are_reported` と `test_unread_lines_report_each_logical_line_once` が FAIL、`test_heredoc_delimiters_not_reported` は OK

- [ ] **Step 3: 実装する**

Interfaces のとおり、`_Parser` に本文の範囲とコメントの位置の記録（`__init__`・`skip_heredocs`・`next_token`・`merge`）を足し、`HEREDOC_WORD` と `_unread_lines` を足して `_analyze` から呼ぶ。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v`
Expected: すべて OK（17 件。`C3cInternalNamesTests.test_no_unsupported_forms` も OK）

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: 区切りの語に展開があるか終わりが決まらないヒアドキュメントを、読めない形に挙げる（#296）"
```

---

### Task 3: 単純でない添字を挙げる（(c)。止める側の許可リスト）

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（モジュールの定数、`_unread_lines`、モジュールの冒頭の説明と `_Parser` の docstring、`ShellNameExtractionTests`、`C3cInternalNamesTests.test_no_unsupported_forms` のコメント）

**Interfaces:**
- Consumes: `_unread_lines`（Task 2）
- Produces:
  - `SIMPLE_SUBSCRIPT = re.compile(r'@|\*|-?\d+|' + NAME + r'|\$' + NAME + r'|\$\{' + NAME + r'\}|\'' + NAME + r'\'|"' + NAME + r'"|-?\d*:-?\d*|')`（`fullmatch` で使う。最後の空の枝で空の添字も許す）。
  - 対応する `]`: `[` の次から論理行の終わりまで、`[` と `]` だけを数えて深さ 0 に戻る最初の `]`。
  - 規則 A（名前の添字）: `[` の前の字面から末尾の `(?:\$?['"]|\\)+`（引用符・`$'`・`$"`・`\` の連なり）を除いたものが、前に ASCII の英数字・`_`（`[A-Za-z0-9_]`）の無い `NAME` で終わるか、`}`・`)`・`` ` `` で終わるか、`$` と `[0-9@*#?$!-]` の 1 字で終わるとき、対応する `]` が無いか、中身が `SIMPLE_SUBSCRIPT` に `fullmatch` しなければ挙げる。名前の途中に展開が入る形（`$1a[X=0]`・`${x}1a[X=0]`）は候補にしない（Context の 3 の (1)）。
  - 規則 B（配列の書き方）: 規則 A の候補でなく、前が論理行の頭か `(`・空白・タブで、次の字が `[` でない `[` について、(1) 対応する `]` が無ければ挙げる、(2) 後ろのどこかに直後が `=` か `+=` の `]` があり、かつ「中身が `SIMPLE_SUBSCRIPT` に当たり、対応する `]` の直後が `=` か `+=`」でなければ挙げる。
  - 規則 C（ANSI-C の引用）: 論理行の `$'` の開始の位置ごとに（重ならない検索で前の一致に飲まれないよう、位置ごとに `\$'((?:[^'\\]|\\.)*)'` を `match` する）、閉じていればその中身、閉じていなければ論理行の残りに、`\x`・`\u`・`\U`・`\` と 8 進数の数字のどれかがあれば挙げる。
  - 規則 D（境に貼った引用の欠片）: 規則 A の候補でない `[` で、直前の字が `'`・`"`・`\` のものは、対応する `]` が無いか、その直後が `(?:\$?['"]|\\)*\+?=` に当たれば挙げる。論理行に `\](?:\$?['"]|\\)+\+?=`（`]` と `=` の間に引用の欠片）があれば挙げる。論理行を頭から `[`・`]` を数えて、対応する `[` の無い `]` の直後が `=` か `+=` なら挙げる（行をまたいだ配列の要素の終わり）。

- [ ] **Step 1: 落ちる試験を書く**

`test_assigned_names` の `cases` から `('echo $[ a1[D4=0] ]', {'D4'})` を外す（下で挙げる形になる）。`ShellNameExtractionTests` に足す:

```python
def test_complex_subscripts_are_reported(self):
    # 添字は算術として計算され、中で代入しうる（連想配列ではしない）。添字の終わりも字句からは決められない（空白・<<・
    # 展開の中の ]・$'\x3d'）。止める側に倒し、許可した単純な形でない添字をすべて挙げる（2026-12-17 jj1xgo 決定）。
    for text in (': ${a[X=0]:=v}', 'echo $((a[X=0]=1))', '(( a[X=0]=1 ))', 'echo $[a[X=0]=1]', 'echo $[ a1[D4=0] ]',
                 'a[X=0]=v', 'echo ${a[X=0]}', 'echo "${a[X=0]}"', 'echo ${#a[X=0]}', 'local a[X=0]=1',
                 "local 'a[X=0]=1'", 'read a[X=0]', 'printf -v a[X=0] %s v', '[[ -v a[X=0] ]]', '[[ -v "a[X=0]" ]]',
                 'unset "a[X=0]"', "test -v 'a[X=0]'", "unset $'a[X\\x3d0]'", 'b=([X=0]=v)', 'a+=([i++]=v)',
                 'x=${a[i++]}', '(( a[i++] ))', '(( a[--i] ))', 'a[X = 0]=v', 'a[X<<=1]=v', 'a[X&=1]=v',
                 'b=([X = 0]=v)', 'b=([ X=0 ]=v)', 'a[X=!i]=v', 'echo ${a[X=!i]}', '(( a[X!=i] ))',
                 ': "${a[${y:-]}+(X=0)]}"', "(( a[$(printf 0 ']')+(X=0)] ))", '(( a[b[0]+(X=1)] ))',
                 '(( a[b[0],X=1] ))', 'echo $a[X=0]', 'unset $x[X=0]', 'test -v ${a}[X=0]', 'echo a$(printf 0)[X=0]',
                 'x=$(f a[X=0])', 'a["X=0"]=v', ': ${a["X=0"]}', 'a["i++"]=v', 'a=(["X=0"]=v)', "unset a['X=0']",
                 'y=0; b=([${y:-]}+(X=0)]=v)', "a=([$(printf 0 ']')+(X=0)]=v)", 'unset `printf a`[X=0]',
                 'unset "$1[X=0]"', "unset $'a\\x5bX=0]'", "unset a'[X=0]'", 'unset "a"[X=0]', 'unset a\\[X=0\\]',
                 "unset 'a'[X=0]", 'unset a"["X=0]', "unset a$'[X=1]'", "unset a$''[X=1]", 'local a$"[X=0]"=1',
                 "[[ -v a$'[X=1]' ]]", "declare -a 'b=(''[X=1]=v)'", "declare -a 'b=([X=1]''=v)'", "b=(\\[X=1]=v)",
                 ": 'x$'; unset $'a\\x5bX=1]'",
                 # 誤って挙がるが、止める側に倒す形（どれも bash は代入しない）。
                 "awk '{ a[i++] }'", 'echo "a[X=0]"', 'echo ${x:-a[X=0]}', 'x=1 # a[X=0]', "[[ $s =~ x[a-z] ]]",
                 '[ -n "$x" ] && a[0]=1', "b=(''[X=1]=v)"):
        with self.subTest(text=text):
            self.assertIn(text, unsupported_forms(text))
    for text, line in (('a[X<<=1]=v\nY=2', 'a[X<<=1]=v'), (': ${a[\nX=0]}', ': ${a['),
                       ('echo ${a[$(echo 0 # ]\n)+ (X=0)]}', 'echo ${a[$(echo 0 # ]'),
                       (': <<EOF\n${a[X=0]}\nEOF', '${a[X=0]}'), ('a=(\n[X=0]=v\n)', '[X=0]=v'),
                       ('a=([X=0\n]=v)', 'a=([X=0'), (': <<EOF\n# ${a[X=0]}\nEOF', '# ${a[X=0]}'),
                       (': <<EOF\n  # ${a[X=0]}\nEOF', '# ${a[X=0]}'),
                       # コメントとして読まれない # の行（${…} の中、複数行の "…" の中）は読む。
                       (': ${v:-\n# ${a[X=1]}\n}', '# ${a[X=1]}'), (': ${x:-\n#${a[X=0]}\n}', '#${a[X=0]}'),
                       ('echo "x\n# ${a[X=0]}\n"', '# ${a[X=0]}'),
                       # 内側の ] や、コメントの中の ] で閉じて見える配列の要素と、行をまたぐ $'…'。
                       ('c=([b[0]+(X=7)\n]=v)', 'c=([b[0]+(X=7)'), ('b=([0$( : # ]\n)+(X=1)]=v)', ')+(X=1)]=v)'),
                       ("unset $'a\\x5bX=\n7]'", "unset $'a\\x5bX=")):
        with self.subTest(text=text):
            self.assertIn(line, unsupported_forms(text))
    self.assertEqual(unsupported_forms('a[i++]=1; b[j++]=2'), ['a[i++]=1; b[j++]=2'])

def test_simple_subscripts_not_reported(self):
    for text in ('a[i]=1', 'm[k]=v', 'a[-1]=v', 'echo ${a[0]} ${a[@]} ${#a[*]} ${a[-1]} ${a[$i]} ${a[${i}]} ${!t[@]}',
                 'arr=([0]=a [1]=b)', 'arr+=([k]=v)', 'b=([X=0])', 'b=("[X=0]")', 'arr=(a b)', '(( a[0] == 1 ))',
                 '(( a[i] <= 2 ))', '(( a1[0]++ ))', '# a[i++]', '  # ${a[X=0]}', '# c \\\na[i]=1', '[ "$a" = b ]',
                 '[[ -n x ]] && a[0]=1', '[[ $x =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]', "grep -E '^C=1[[:space:]]*$'",
                 "grep 'x$' f", "jq '.[] | to_entries[]'", "python3 -c 'print(d[\"hash\"], sys.argv[1:4])'",
                 "x=${v//[^a-z]/}", 'echo $[D5=1]', "printf '... [y/N] '", 'echo "[INFO] x"', "nl=$'\\n' tab=$'\\t'",
                 "cat <<'PY'\nre.fullmatch(r'[0-9a-f]{64}', d['h'])\nx[i+1]\nPY", ": <<'EOF'\na[i++]\nEOF",
                 'cat <<\\EOF\n${a[X=0]}\nEOF', ": <<OUT\n$(: <<'IN'\na[i++]\nIN\n)\nOUT", 'f() {\n  # ${a[X=0]}\n  :\n}',
                 'x=$(\n  # a[i++]\n  :)', 'echo "[OK] x"', "tr '[:upper:]' '[:lower:]'",
                 ': <<OUT\n$(\n  # a[i++]\n  :\n)\nOUT', ": <<'EOF' # comment \\\na[i++]\nEOF", ': \\\n# a[i++]'):
        with self.subTest(text=text):
            self.assertEqual(unsupported_forms(text), [])
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k subscripts -v`
Expected: `test_complex_subscripts_are_reported` が FAIL、`test_simple_subscripts_not_reported` は OK

- [ ] **Step 3: 実装する**

Interfaces の `SIMPLE_SUBSCRIPT` と規則 A〜D を `_unread_lines` に足す。試験のファイルの冒頭の説明、`_Parser` の docstring、`test_no_unsupported_forms` のコメントに、Context の 3 の保証の文と、6 の「c3c に普通に書く形」に絞ったこと、新しく挙げる形（区切り、単純でない添字〈引用の中も〉、境に貼った引用の欠片、`$'…'` の逃がし）、飛ばす行（区切りを引用した本文と、コメントとして読んだ `#` の行。どちらも取り出しの読みに頼る）、範囲の外（Context の 3 の (1)(2)、6 の (3)(4)、4 の算術の場所。検出を保証しないだけで、字面が当たれば挙がる）を書く。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v`
Expected: すべて OK（19 件）。`C3cInternalNamesTests.test_no_unsupported_forms` も OK（今の c3c で何も挙がらない）。

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: 単純でない添字・境に貼った引用・\$'…' の逃がしを、取り出しが読めない形に挙げる（#296）"
```

---

### Task 4: 全体の確かめと PR

- [ ] **Step 1: 全体の確かめ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。
Run: `./test-build.sh --launcher-only` → 最後の集計が `FAIL=0`（`c3c の内部の変数の名前の一覧` の検査が PASS）。
変異の確かめ。3 つを 1 つずつ行う。各変異の前に `git status --porcelain -- tests/test_c3c_internal_names.py` が何も出さないことを確かめ、変異を入れ、下のコマンドで Expected FAIL を見て結果を書き留め、`git checkout -- tests/test_c3c_internal_names.py` で自分の変異だけを戻し、もう一度 `git status --porcelain -- tests/test_c3c_internal_names.py` が何も出さないことを確かめる（Expected と違っても、戻してから止まる）。
  1. `_unread_lines` の区切りの規則を外す → `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k test_heredoc_delimiters_with_expansions_are_reported` が FAIL
  2. `SIMPLE_SUBSCRIPT` を、どの中身にも当たる `.*` にする → `… -k test_complex_subscripts_are_reported` が FAIL
  3. `skip_heredocs` を物理行ごとにタブを除く形に戻す → `… -k test_heredoc_tab_strip_after_joining` が FAIL
最後に `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v` がすべて OK で、`git status --porcelain` が何も出さないことを確かめる。結果を PR 本文に書く。
引数なしの `./test-build.sh`・`--build-only`・`--config-ro-only` は not run（実イメージのビルドと実 podman が要る。変更は試験のファイルの中だけで、`--launcher-only` が含む）と PR 本文に書く。

- [ ] **Step 2: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch（push して PR を作る選択肢を名前で選ぶ）

push の前に jj1xgo に確かめる。PR の題は「test: 内部の変数の名前の取り出しが読み違える形を、読めない形に挙げる（#296）」、本文は `Closes #296`、変更（(a)(b)(c) は挙げる、(d) は直す、(c) は止める側の許可リストにしたことと、Context の 1〜6 の決定、保証の文と範囲の外、誤って挙がる形）、変異の確かめの結果、検証（実行したものと not run）、区分 通常で計画レビュー済み・PR 前の正式なレビューなし・PR 後の二重レビューはこれから作成に関わっていないセッションで行うこと、別の Issue 2 つ（Context の 4 と 6）の番号、署名（実効モデルを transcript で確かめてから書く）。

- [ ] **Step 3: handover と完了の報告**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（CI の run の SHA と結果、PR 本文に書いたことを確かめてから報告する）

handover skill（`~/.agents/skills/handover/SKILL.md`）で、PR 後の二重レビューを次の一手の先頭に書く（作成に関わっていない対話セッションが Claude 側を担い、Codex は Sol を起動した直後に Astra も起動する。グローバル `AGENTS.md` の『ホストのレビューの Codex 側に Astra（6.3）も加える』）。台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。完了の報告の前に、`~/.agents/skills/review-data/SKILL.md` の手順で、この作業の計画レビューの初回の行で当否が未確認のものを 1 回見直す。

---

## 計画レビューの記録

- Self-Review: 「今も通る」と書いた例（Task 1 の X6・X7）が今の取り出しで期待どおりになることを計画者が実行して確かめた。既存の例 `echo $[ a1[D4=0] ]` が新しい検査に当たるので、Task 3 Step 1 で外して挙げる側へ移すと書いた。3 巡目の前に、Task 2・3 の規則どおりの試作（`_Parser` の本文の範囲の記録を含む）をメモリの上で今の取り出しにつなぎ、次を確かめた: 初回と 2 巡目の 3 本の反例をすべて挙げる、Task 2・3 の試験の例（挙げる側・挙げない側・報告の単位）がすべて期待どおり、既存の例で新しく挙がるのは `echo $[ a1[D4=0] ]` だけ、c3c で 0 件。試作の途中で、診断の R1（区切りの許可リスト）が既存の例 `cat <<"EO \<改行>F"`・`<<E"O"F` を挙げること、R4 の「閉じなければ挙げる」が c3c の単一引用の終わりの `…$'` を挙げることを見つけ、区切りは引用に沿った語の読み方（`HEREDOC_WORD`）に、`$'…'` は閉じたものだけを見る形に直した。4 巡目の前に、3 巡目の直し（Task 2・3 の Interfaces どおり。`HEREDOC_WORD` は計画の文字列をそのまま読んで使った）の試作に計画の試験のコードをそのまま当て、Task 2・3 の 5 つの試験がすべて通ること、Task 2 だけの時点では `test_complex_subscripts_are_reported` だけが落ちること、c3c で 0 件、既存の例で新しく挙がるのは `echo $[ a1[D4=0] ]` だけ、を確かめた。3 巡目の反例は 14 件とも bash 5.3.15 で代入を確かめた。
- 版: `2026-12-17-extract-unread-forms-296/plan-initial.md`、`2026-12-17-extract-unread-forms-296/plan-round2.md`、`2026-12-17-extract-unread-forms-296/plan-round3.md`、`2026-12-17-extract-unread-forms-296/plan-round4.md`、`2026-12-17-extract-unread-forms-296/plan-round5.md`
- Claude（claude-opus-5-5、所要 346 秒、1.86 USD）: 修正後に渡せる。生の出力 `2026-12-17-extract-unread-forms-296/claude-initial.md`
  - I1 `$a[X=0]` を挙げない理由が `echo "a[X=0]"` と合わず、`unset $x[X=0]` を見落とす → 採用（`$NAME[` も候補にし、挙げる側へ移した。計画者が bash で `x=a; unset $x[X=0]` の代入を確かめた）
  - I2 語の字面の作り方で挙げない形が挙がる → 方式を替えて解消（行ごとの字面で見る）
  - M1 配列の書き方の `keyless` の渡し方 → 方式を替えて解消
  - M2 区分の理由に不変条件とのつながり → 採用（区分の行）
  - M3 想定外の結果の扱い → 採用（Global Constraints）
  - M4 変異の確かめのコマンドと Expected → 採用（Task 4 Step 1）
- Codex（gpt-6.2-sol、所要 242 秒、105,093 tokens）: 見直しが必要。生の出力 `2026-12-17-extract-unread-forms-296/codex-sol-initial.md`
  - C1 `a[X<<=1]=v`・`b=([ X=0 ]=v)` で添字が語の途中で切れる → 採用（行ごとの字面で見る。試験にした）
  - C2 展開の中の `]` を添字の終わりと誤る → 採用（許可リスト。試験にした。計画者が bash で代入を確かめた）
  - I1 `$'a[X\x3d0]'` のエスケープ → 採用（中身が単純でないので挙がる）
  - I2 `b=([X=0])`・`b=("[X=0]")` は代入しない → 採用（挙げない側の試験にした。計画者が bash で確かめた）
  - I3 `echo a$(printf 0)[X=0]` は代入しないのに挙がる → 不採用（止める側に倒す決定で `)[` も挙げる。展開とつながる名前は代入しうる）
  - I4 計画者の文書を同じブランチに入れる手順が無い → 採用（Global Constraints の最後の項）
  - M1 `(( a[b[0]+X=1] ))` は bash で算術の誤り → 採用（`(X=1)` と `,X=1` の 2 例に）。深刻度は Astra I3 に合わせ Important
  - M2 変異の戻し方 → 採用（Task 4 Step 1）。深刻度は Astra I4 に合わせ Important
- Codex（gpt-6.3-astra、所要 270 秒、83,565 tokens）: 修正後に渡せる。生の出力 `2026-12-17-extract-unread-forms-296/codex-astra-initial.md`
  - C1 代入語と配列の要素で添字が途中で切れる → 採用（Sol C1 と同じ）
  - C2 `=` の条件が `X=!i` を除く → 採用（許可リストで挙がる。試験にした。計画者が bash で代入を確かめた）
  - I1 算術の中の `$(…)` のコメント → 一部採用（コメントの `]` で終わる正の例は挙がり、試験にした。行頭でないコメントの `a[i++]` は止める側に倒して挙がる側に置いた）
  - I2 算術の中の `$(…)` のヒアドキュメントの区切り → 採用（論理行の字面で探す。試験にした）
  - I3 入れ子の例が算術の誤り → 採用（Sol M1 と同じ）
  - I4 変異の戻し方 → 採用（Task 4 Step 1）
  - M1 設計書の単一引用の例 → 採用（Global Constraints の最後の項）
  - M2 比較の負例が添字の外 → 方式を替えて前提が変わる（`(( a[X!=i] ))` を挙げる側に置いた）
  - M3 commit の承認範囲 → 採用（Global Constraints）
- 方式の決め直し 1: 3 本の (c) の Critical・Important が同じ型（添字の終わりを字句から決められない）なので、確認限定巡で個別に塞がず、jj1xgo に AskUserQuestion で聞き、jj1xgo が「止める側の許可リスト（推奨）」を選んだ（2026-12-17）。2 巡目は通常の巡にした。
- 2 巡目 Claude（claude-opus-5-5、`--resume`、所要 336 秒、累計 3.12 USD）: 修正後に渡せる。生の出力 `2026-12-17-extract-unread-forms-296/claude-round2.md`
  - C1 引用した添字の枝が `"X=0"` を通す → 採用（`'NAME'`・`"NAME"` に絞った。Sol・Astra が bash で代入を確かめ、計画者も `a["X=0"]=v`・`unset a['X=0']` で確かめた）
  - I1 引用していないヒアドキュメントの本文の `#` の行を飛ばす → 採用（本文の中の `#` の行は読む。試験にした）
  - I2 配列の書き方に行頭が無い → 採用（規則 B）
  - I3 名前と `[` の間に字が挟まる形 → 採用（`'`・`"`・`\` を除いてから名前を見る、`` ` ``・`$1` の直後も候補、`$'…'` の逃がしを挙げる。c3c の `r'[` は引用したヒアドキュメントの本文として飛ぶ）
  - M1 「行頭が `#`」の定義 → 採用（空白とタブを除いて `#` で始まる）
  - M2 算術のシフトが挙がる → 採用（Context の誤って挙がる形に足し、試験にした）
  - M3 `_Parser` は変えないと docstring の変更の食い違い → 採用（Global Constraints を「振る舞いの変更は…だけ（docstring は直す）」に）
  - M4 添字のほかの算術の場所 → 採用（jj1xgo が別の Issue に起票すると決めた。Context の 4）
- 2 巡目 Codex（gpt-6.2-sol、所要 208 秒、82,959 tokens）: 見直しが必要。生の出力 `2026-12-17-extract-unread-forms-296/codex-sol-round2.md`
  - C1 引用した添字が広い → 採用（Claude C1 と同じ）
  - C2 配列の書き方で展開の中の `]` ・閉じない・改行をまたぐ → 採用（規則 B の (1)(2)。試験にした）
  - C3 区切りの語を途中で切る（`<<'a b'$'c'`、`<<=$'EOF'`） → 採用（`HEREDOC_WORD`。試験にした）
  - I1 引用や位置パラメータが名前の前に挟まる → 採用（Claude I3 と同じ）
  - I2 設計書の直す箇所が足りない → 採用（Global Constraints の最後の項）
  - I3 変異の復元と止まる順 → 採用（Task 4 Step 1 と Global Constraints）
  - M1 公開の写しの検査が計画自身に当たる → 採用（`/home/[a-z]|/tmp/[a-z]` にした）
- 2 巡目 Codex（gpt-6.3-astra、所要 261 秒、95,705 tokens）: 見直しが必要。生の出力 `2026-12-17-extract-unread-forms-296/codex-astra-round2.md`
  - C1 引用した添字が広い → 採用（Claude C1 と同じ）
  - C2 配列の書き方の行頭・閉じない・展開の中の括弧 → 採用（Sol C2 と同じ）
  - C3 区切りの語を途中で切る → 採用（Sol C3 と同じ）
  - I1 引用符やエスケープを挟んだ名前 → 採用（Claude I3 と同じ）
  - I2 ヒアドキュメントの本文の `#` の行 → 採用（Claude I1 と同じ）
  - M1 X6・X7 の例の余分な `EOF` → 採用（末尾の `\nEOF` を削った）
  - M2 報告の単位の試験 → 採用（`test_unread_lines_report_each_logical_line_once` と、Task 3 の `assertEqual`。ほかの検査との重なりは許すと書いた）
- 収束しない理由の診断（plan-review 手順 5。配列の書き方の添字の終わりが初回と同じ型で 2 巡続いたため）: 計画に関わっていない headless の Claude（claude-opus-5-5、所要 383 秒、2.48 USD）。原因は規則の選び方で、止める側に倒したのが添字の中身だけで、候補の判定・配列の書き方・区切りの語は「悪い形を探す」作りのまま。推奨は R0〜R4 で規則を閉じ、保証の文を書いて範囲の外を種類で明記し、3 巡目を通常の巡にすること。→ jj1xgo に AskUserQuestion で 2 問聞き、保証の文と範囲の外の種類（「この形で書く（推奨）」）と、添字のほかの算術の場所を別の Issue に起票すること（「別の Issue に起票（推奨）」）を決めた（2026-12-17）。R0〜R4 は計画者の試作の結果で R1 と R4 を直して採った（Self-Review）。生の出力 `2026-12-17-extract-unread-forms-296/claude-diagnosis.md`
- 3 巡目 Claude（claude-opus-5-5、`--resume`、所要 415 秒、累計 5.06 USD）: 修正後に渡せる。生の出力 `2026-12-17-extract-unread-forms-296/claude-round3.md`
  - C1 `HEREDOC_WORD` が、取り出し（引用符と `\` をすべて消す）と bash で区切りが食い違う形（`<<'a"b'`・`<<a\\b`・`<<"a'b"`）を通す（下の 3 本の型 (i)）
  - I1 名前と `[` の間の `$'`・`$"`（`a$'[X=0]'`・`a$''[X=0]`）（型 (iii)）
  - I2 `${x:-<改行>#${a[X=0]}<改行>}` のコメントでない `#` の行を飛ばす（型 (i)）
  - M1 名前の途中に展開が入る形（`$1a[X=0]`）の境目 / M2 「英数字」は ASCII と明記
- 3 巡目 Codex（gpt-6.2-sol、所要 325 秒、110,304 tokens）: 見直しが必要。生の出力 `2026-12-17-extract-unread-forms-296/codex-sol-round3.md`
  - C1 `<<\\` の区切りを取り出しが読み違え、後ろを飛ばす（型 (i)）
  - C2 `<<E<(printf F)` で語の終わりを早く決める（型 (ii)）
  - C3 規則 B の (1) が内側の `]` で満たされる（`a=([b[0]+(X=7)<改行>]=v)`）（型 (ii)）
  - C4 `a$''[X=7]` と、行をまたぐ `$'a\x5bX=<改行>7]'`（型 (iii) と (ii)）
  - I1 範囲の外の「挙げない」の書き方が、試験（`$x[X=0]` は挙げる）と食い違う
- 3 巡目 Codex（gpt-6.3-astra、所要 283 秒、104,189 tokens）: 見直しが必要。生の出力 `2026-12-17-extract-unread-forms-296/codex-astra-round3.md`
  - C1 引用した区切りの読み違い（`<<'A"B'`・`<<A\\B`・`<<-'<タブ>E'`）（型 (i)）
  - C2 `\<<<$'E'` と `<<A<(true)$'B'`（型 (ii)）
  - C3 `${v:-<改行># ${a[X=1]}<改行>}`（型 (i)）
  - C4 `a$'[X=1]'`・`a$''[X=1]`（型 (iii)）
  - C5 引用で分けた配列の要素（`'b=(''[X=1]=v)'`・`'b=([X=1]''=v)'`）（型 (iii)）と、コメントの `]` で行が閉じて見える `b=([0$( : # ]<改行>)+(X=1)]=v)`（型 (ii)）
  - I1 規則 C を重ならない検索で書くと `'x$'` の後ろの `$'a\x5b…'` を見落とす（型 (ii)）
  - I2 `\\[^\n]` が `\$` を通し、説明と食い違う（型 (i)）
  - I3 `merge` の本文の範囲の引き継ぎを確かめる例が無い
  - M1 範囲の外の書き方（Sol I1 と同じ） / M2 完了の報告の前の review-data の見直しの記載
- 3 巡目の扱い: 計画者が 3 本の反例 14 件を bash 5.3.15 で再現した（すべて代入する）。advisor の助言で仕組みごとに分けた: (i) 取り出しと bash の読みの食い違い（区切りの引用、コメントでない `#` の行）と (ii) 括弧と語の終わりの判定（規則 B の (1)、`<(`、`\<<<`、規則 C の重なりと行をまたぐ形）は閉じた規則で塞げる。(iii) 名前・`[`・`]`・`=` の境に固定の引用片や `\` を貼る形は、巡ごとに新しい例が出る開いた集合。(i)(ii) と (iii) の狭めた規則（前に引用符か `\` がある `[` で対応する `]` の後ろが `=`、`]` の後ろに引用片を挟んだ `=`、行の中で対応する `[` の無い `]=`）を試作で確かめ、3 巡分の反例をすべて挙げ、c3c で 0 件、既存の例で新しく挙がるのは `echo $[ a1[D4=0] ]` だけ（引用符の前の `[` をすべて挙げる粗い規則は c3c で約 80 行に当たるので採らない）。診断が決めた止まる条件（3 巡目でも同じ型）に当たったので、(iii) の扱いを jj1xgo に AskUserQuestion で聞き、jj1xgo が「狭めた規則で挙げる（推奨）」を選んだ（2026-12-17。Context の 5）。4 巡目は通常の巡にする（5 巡の上限のうち 4 巡目）。
- 3 巡目の採否: Claude C1・Sol C1・Astra C1・Astra I2 → 採用（`HEREDOC_WORD` を取り出しの引用の外し方と一致する形に絞った。試験にした）。Claude I2・Astra C3 → 採用（Claude の案 (a): `_Parser.comments` に記録した `#` の行だけを飛ばす。これで Context の 3 の (2) の形も読むようになった）。Sol C2・Astra C2 → 採用（`<(`・`>(` の前を語の終わりにしない、`\<<<` を挙げる）。Sol C3・Astra C5 の後半 → 採用（規則 B の (1) を対応する `]` で見る、規則 D の対応する `[` の無い `]=`）。Claude I1・Sol C4・Astra C4・Astra C5 の前半 → 採用（規則 A の除く連なりに `$'`・`$"`、規則 D）。Astra I1・Sol C4 の後半 → 採用（規則 C を `$'` の位置ごとに、閉じなければ残りを見る）。Astra I3 → 採用（`merge` の負例）。Sol I1・Astra M1 → 採用（Global Constraints と Context の 3 の書き方）。Claude M1 → 採用（規則 A に名前の途中の展開は範囲の外と書いた）。Claude M2 → 採用（ASCII と明記）。Astra M2 → 採用（Task 4 Step 3）。Astra の推奨実装の指摘 → 採用（推奨実装の行に、未解消の Critical・Important が残るうちは渡さないと書いた）。
- 4 巡目 Claude（claude-opus-5-5、`--resume`、所要 413 秒、累計 6.73 USD）: 実装に渡せる（コマンドは実行していない）。生の出力 `2026-12-17-extract-unread-forms-296/claude-round4.md`
  - M1 Task 2 の Files と Step 3 に `next_token` の記録が無い / M2 Context の並びと、範囲の外の (2) を外したことを承認の要約に書く / M3 波括弧の展開（`a{[,}X=0]`）を範囲の外の例に / M4 飛ばす行は取り出しの読みに頼ると説明に書く
- 4 巡目 Codex（gpt-6.2-sol、所要 248 秒、97,658 tokens）: 見直しが必要。生の出力 `2026-12-17-extract-unread-forms-296/codex-sol-round4.md`
  - C1 算術の中の引用 `")))"` で取り出しが算術を早く閉じ、次の `# ${a[X=7]}` をコメントとして記録して飛ばす（取り出しの読みに頼る型）
  - C2 `'a'1[X=7]`・`a\1[X=7]`・`[X=7]+'"=v` で名前や `+=` を引用片で分ける（型 (iii)）
  - I1 `<<'E \<改行>F'` を継続でつないで区切りと読む（bash は区切りを見つけられず `X=7` を本文にする。取り出しは名前を多めに数えるので試験は落ちる側）
  - M1 Task 2 の Files と Step 3 の `next_token`（Claude M1 と同じ）
- 4 巡目 Codex（gpt-6.3-astra、所要 320 秒、101,626 tokens）: 見直しが必要。生の出力 `2026-12-17-extract-unread-forms-296/codex-astra-round4.md`
  - C1 `<<'E' "$(<改行>:<改行>)" <<$'B' "${a[X=7]}"` で、取り出しが `$(…)` の中の改行で外の保留中のヒアドキュメントを読み始め、区切りと添字を飛ばす（取り出しの読みに頼る型）
  - C2 `a''1[X=7]`・`a\1[X=7]`・`a'1[X=7]'`（型 (iii)） / C3 `[X=7]+''=v`（型 (iii)） / C4 コメントの `]` と次の行の文字列の `[` で対応がずれる（型 (ii)） / C5 extglob の `<<@(a $E)`（取り出しの読みに頼る型）
  - I1 変異の確かめだけでは見落としを見つけられない / M1 Review Focus の規則 C の説明が古い / M2 Task 2 の `next_token`（Claude M1 と同じ）
- 4 巡目の扱い: 計画者が Codex の反例 10 件を bash 5.3.15 で確かめ、9 件は代入した（Sol I1 は上のとおり bash が区切りを見つけられない形）。bash を実行できる Codex 側が、4 巡続けて新しい Critical を出した。3 巡目の後に「閉じられる」とした (i)(ii) も、飛ばす行を取り出しの読み（コメントの記録・本文の範囲）に頼る限り閉じない（Sol C1・Astra C1・C5）。Sol C1 は、計画者が自分の判断で範囲の外の (2) を外したために範囲の中に入った形。advisor の助言で、5 巡目に直しを重ねる前に jj1xgo に AskUserQuestion で進め方を聞き、jj1xgo が「保証を絞る（推奨）」を選んだ（2026-12-17。Context の 6）。
- 4 巡目の採否: Sol C1・Astra C1・C4・C5 → 範囲の外（jj1xgo の決定で Context の 6 の (4)。別の Issue に記録）。Sol C2・Astra C2・C3 → 範囲の外（Context の 6 の (3)。規則 D は残す）。Sol I1 → 変えない（取り出しは名前を多めに数え、試験は落ちる側に倒れる）。Astra I1 → 範囲の外の反例は試験に足さない（範囲の中の見落としを確かめる例は既にある）。Claude M1・Sol M1・Astra M2 → 採用（Task 2 の Files と Step 3 に `next_token`）。Claude M2 → 採用（Context の番号を並べ直し、(2) を戻した経緯を 3 に書いた）。Claude M3 → 採用（波括弧の展開を (1) の例に）。Claude M4 → 採用（Task 3 Step 3 と Context の 6 の (4)）。Astra M1 → 採用（Review Focus の規則 C の説明）。5 巡目（上限の最後の巡）は、範囲の中の反例だけを見る通常の巡にする。
- 5 巡目 Claude（claude-opus-5-5、`--resume`、所要 92 秒、累計 7.60 USD）: 実装に渡せる（コマンドは実行していない）。生の出力 `2026-12-17-extract-unread-forms-296/claude-round5.md`
  - M1 PR 本文の別の Issue を 2 つに → 採用 / M2 範囲の外の (3) の境目を字句で定める → 採用（Context の 6 の (3)） / M3 (4) を取り出しの読みでなく字句で閉じる → 採用（Context の 6 の (4)。理由は後ろに回した）
- 5 巡目 Codex（gpt-6.2-sol、所要 356 秒、124,689 tokens）: 修正後に渡せる。生の出力 `2026-12-17-extract-unread-forms-296/codex-sol-round5.md`
  - I1 コメントの中の `\` や、飛ばす行（引用した本文・コメントの行）にもつないで、誤って挙げる（`: <<'EOF' # comment \<改行>cat <<$E<改行>EOF`、`: \<改行># cat <<$E`） → 採用（Task 2 Interfaces の (3) に「コメントのある物理行の `\` と、飛ばす行へはつながない」。挙げない側の試験に 4 例。計画者が試作で 4 例とも挙がらず、`x=1 # a[i++] \<改行>b[j++]=2` の 2 行目は挙がる〈bash で 2 行目が走ることも確かめた〉ことを確かめた）
  - M1 Goal に絞った保証の範囲 → 採用
- 5 巡目 Codex（gpt-6.3-astra、所要 243 秒、97,689 tokens）: 実装に渡せる。生の出力 `2026-12-17-extract-unread-forms-296/codex-astra-round5.md`
  - M1 継続の先が飛ばす行のときの扱い → Sol I1 と同じ形。深刻度は重い方の Important を採り、Sol I1 と一緒に直した
  - M2 `merge` のコメントの位置の引き継ぎの負例 → 採用（Task 3 の挙げない側。計画者が試作で、引き継がないと `['# a[i++]']` になり試験が落ちることを確かめた）
- 5 巡目の扱い: 範囲の中の Critical は 3 本とも無し。Important は Sol I1（Astra M1 と同じ形）の 1 件で、誤って挙げる向き（黙って通す向きではない）。直した後の計画の試験は試作ですべて通り、c3c で 0 件。plan-review の上限（5 巡）に達したので、Sol I1 の直しを確かめる確認限定巡を 6 巡目として行うかを jj1xgo に AskUserQuestion で聞き、jj1xgo が「確認限定巡を 1 回（推奨）」を選んだ（2026-12-17）。
- 確認限定巡 1（6 巡目）: Codex（gpt-6.2-sol、I1、所要 26 秒、35,913 tokens）→ 直った。判定 実装に渡せる。生の出力 `2026-12-17-extract-unread-forms-296/codex-sol-confirm1.md`
- 承認の前の狭め直し: 5 巡目の Claude M3 を受けて (4) を字句で書いたときに `${…}` の中の引用符・`$(…)` まで含めてしまい、`${x:-$(cmd)}` のような c3c にふつうにある形まで保証の外になっていた（サイドの指摘）。jj1xgo の決定（わざと組み立てた形だけを外す）に合わせ、レビューで出た形（算術か添字の中の `$(…)`・バッククォートのさらに内側の引用符・コメント）に狭めた。範囲の外を狭める向き（保証が広がる）で、規則と試験は変えていない。

- 承認の後: jj1xgo が計画を承認した（2026-12-17）。計画者が別の Issue を起票した: #333（Context の 4 の算術の場所）、#334（Context の 6 の (3)(4) の形）。

区分: 通常（変わるのは試験のファイル `tests/test_c3c_internal_names.py` だけ。c3c 本体・止める条件・権限・秘密・`~/.claude` には触れない。この試験は不変条件〈`docs/development-invariants.md` の #292 の項〉を見張るが、変更は見張りを締める向きだけで、緩めれば c3c の試験で止まる。計画レビューと PR 後の二重レビューを行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、設計判断は設計と計画で済み〈方式・保証の範囲・境に貼った引用の扱いは計画の段で jj1xgo が決め、規則・正規表現・試験の例は計画が確定する。計画レビューで規則に未解消の Critical・Important が残るうちは実装に渡さない〉、ホスト専用でもない。計画が規則・試験の中身・Expected まで決めているので 6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。push は Task 4 で jj1xgo に確かめる）
実装: Sonnet（jj1xgo 指定、2026-12-17。handover で新しいセッションに渡し、そのセッションの最初に Sonnet へ切り替える。実行方法は executing-plans）
