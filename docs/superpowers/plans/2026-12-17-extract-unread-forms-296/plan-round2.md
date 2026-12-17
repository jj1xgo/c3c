# 内部の変数の名前の取り出しが読み違える形を、読めない形に挙げる（#296）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `tests/test_c3c_internal_names.py` の取り出しが、展開を含むヒアドキュメントの区切りと、単純でない添字を「読めない形」に挙げ（止める側に倒す）、`<<-` の本文の継続を bash と同じに読む。

**Architecture:** (a)(b)(c) は `_Parser` を変えず、行ごとに字面を見る新しい関数 `_unread_lines(text)` が、読めない形の行を返す。`_analyze` はその行を `unsupported_forms` に足す。区切りは `<<`・`<<-` の後ろの語に `$` か `` ` `` があれば挙げる。添字は、名前・`}`・`)` の直後の `[…]` と、配列の書き方の `[…]=` の中身が、許可した単純な形（`@`・`*`・整数・名前・`$名前`・`${名前}`・引用した文字列・`数:数`・空）でなければ挙げる（閉じなければ挙げる）。除くのは行頭が `#` のコメントの行だけ。(d) は `_Parser.skip_heredocs` で、行をつないでから先頭のタブを除いて区切りと比べる。

**Tech Stack:** Python 3 の unittest と re（試験のファイルの中だけ）、bash 5.3.15（期待値の根拠）。

**Spec:** `docs/superpowers/specs/2026-12-17-extract-unread-forms-296-design.md`（commit 64656c9。jj1xgo が 2026-12-17 に方式 A を選び、設計を承認した。計画の段で jj1xgo が 2 つ決め直した。下の Context）

## Context

#296 は、PR #295 の確認限定巡 3 で見つかった、取り出しが読み違える 4 つの形。どれも今の c3c には無いが、将来足したときに冒頭の `export -n` の一覧の見張りが黙って効かなくなる。設計で、(a)(b)(c) は読めない形に挙げて試験を落とし、(d) は正しく読むと決めた（jj1xgo、2026-12-17）。

計画の段で、jj1xgo が次の 2 つを決めた（2026-12-17）。

1. 添字は引用符の中も見る。bash 5.3.15 では、引用した名前も添字を計算して代入する（配列 `a` があるときの `unset "a[X=0]"`・`test -v "a[X=0]"`・`[[ -v "a[X=0]" ]]`、`local 'a[X=0]=1'`）。単一引用の中の awk などの `a[i++]` も挙がることを受け入れた。
2. (c) は「止める側の許可リスト」にする。初回の計画レビューで、語ごとに演算子を探す方式に反例が続けて出た（語が空白や `<<` で切れる `a[X = 0]=v`・`a[X<<=1]=v`、展開の中の `]` の `${a[${y:-]}+(X=0)]}`、`$'a[X\x3d0]'`、`a[X=!i]=v` など。どれも bash 5.3.15 で `X` に代入する）。添字がどこで終わるかを字句から決められないので、演算子を探すのをやめ、許可した単純な形でない添字をすべて挙げる。計画者の試作では、レビューの反例をすべて挙げ、今の c3c では 0 件だった。誤って挙がる形（行末のコメント、データのヒアドキュメント、`grep` の文字クラスの `name[A-Z]` など）は増えるが、どれも試験が落ちるので黙っては通らない。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画のため、Task 1 の前に 1 回読み込む）。
- 作業は worktree `.claude/worktrees/extract-unread-forms-296`（ブランチ `worktree-extract-unread-forms-296`、基点 0d8cb04、設計 64656c9）で行う。普段の checkout（リポジトリの直下）では `git switch` しない。
- 実装者が変えるのは `tests/test_c3c_internal_names.py` だけ。`c3c` 本体・README・`docs/`・`test-build.sh` は変えない（取り出しの試験の中の変更で、利用者に見える挙動は変わらない。README の 892 行目は試験の呼び方だけを書いていて、変える文が無い）。`_Parser` は Task 1 の `skip_heredocs` のほかは変えない。
- 合格の基準: 今の `c3c` で `C3cInternalNamesTests.test_no_unsupported_forms` が通る（`unsupported_forms(c3c の本文) == []`）。
- 想定外の結果のときは止まる: どの Step でも、Expected と違う結果（c3c の試験が FAIL、既存の例が新しく挙がる〈Task 3 で外す `echo $[ a1[D4=0] ]` を除く〉、bash の期待値と合わないなど）が出たら、期待値や許可リストを書き換えて通したり c3c を書き換えたりせずに止まり、出た結果を jj1xgo に示して聞く。
- 範囲の外（挙げない。試験のファイルの説明に書く）: 変数の値が式になる添字（`i='X=0'` のときの `${a[i]}`。値はデータで決まる）、複数行の `"…"` の中で行頭が `#` の行（コメントと区別しない）。
- (c) を正しく読む（`X` を代入される名前に足す）ことはしない。連想配列では代入しないため（設計の「ゴールでないもの」）。
- Task 1〜3 の commit は、この計画の承認で認められたものとして扱う。push は別に確かめる（下）。
- ファイルを編集したら、同じターンで `./lint.sh` を回し、rc 0・WARNING 0・最後の行 `lint OK` を確かめる。例外は root `AGENTS.md`「開発の進め方」のとおり（shellcheck・ruff の版が CI の固定版と違うという WARNING は、README.md「変更後の確認」節が想定内とする場合だけ認め、報告に版を書く。Compose の検証や ruff の検査を飛ばしたときは理由とともに `not run` と報告し、PR の CI の成功で確かめる）。
- push は jj1xgo に確かめてから行う。
- 計画者が承認の直後に、このブランチで行い、実装者は作らず変えないもの（一つの commit。`./lint.sh` を通してから）: (1) 設計書を Context の 2 つの決定に合わせて直す（「ゴール」の (c)、「してはいけないこと」の本文全体への正規表現の項、「作り方の案」、「決まっていること」の添字の検査の単位、「実装者に任せること」の「挙げてはいけない形」の単一引用の例）。(2) この計画の写し `docs/superpowers/plans/2026-12-17-extract-unread-forms-296.md` を置く。(3) 計画レビューの生の出力と版を `docs/superpowers/plans/2026-12-17-extract-unread-forms-296/` に置く。写すときに、ホストの絶対パス（`/home/`・`/tmp/`）と session の識別子を外し、記録節の参照を相対の名前（`2026-12-17-extract-unread-forms-296/<名前>.md`）に置き換え、`grep -rn '/home/\|/tmp/' <置いたファイル>` が何も出さないことを確かめる。

## Review Focus

- 今の c3c の Python・jq・正規表現の中の `[`: 候補を名前・`}`・`)` の直後に絞り、許可リストに引用した文字列・`数:数`・空を入れた。`=~ ^[A-Za-z_][A-Za-z0-9_]*=` の 2 つ目の文字クラス（前が `]`）や `=1[[:space:]]` は候補にならない。Task 4 Step 1 の c3c の試験と `test_simple_subscripts_not_reported` で見る。
- ヒアストリング `<<<"$x"` と算術のシフトの代入 `(( x <<= 2 ))`: 区切りでないので挙げない。Task 2 の `test_heredoc_delimiters_not_reported` で見る。
- 行の継続をまたぐ形（`cat << \<改行>$E`）: 行頭が `#` でない行の行末の奇数個の `\` は次の行とつないで見る。報告する行は最初の物理行。Task 2 の試験で見る。
- 行頭が `#` のコメントの行の行末の `\`: bash は継続しないので、つながずに読み飛ばす（既存の例 `# c \<改行>C1=1`）。Task 2 Step 4 の全件で見る。
- 配列の値の `[…]`（`b=([X=0])`・`b=("[X=0]")`。bash は文字列として入れ、代入しない）: `]` の後ろに `=` か `+=` が続くときだけ添字とみなす。Task 3 の `test_simple_subscripts_not_reported` で見る。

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
Expected: すべて OK（14 件）

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: <<- の本文の継続を、つないでから先頭のタブを除いて区切りと比べる（#296）"
```

---

### Task 2: 行ごとの字面の走査と、展開を含むヒアドキュメントの区切り（(a)(b)）

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（モジュールの定数と関数、`_analyze`、`ShellNameExtractionTests`）

**Interfaces:**
- Consumes: なし
- Produces: `_unread_lines(text: str) -> list[str]`。`text` を論理行に分け（行頭が `#` でない物理行が奇数個の `\` で終われば、`\` と改行を除いて次の行とつなぐ。行頭が `#` の物理行はつながず読み飛ばす）、読めない形を含む論理行ごとに、その最初の物理行の `strip()` を 1 回だけ返す（本文の順）。Task 2 では区切りの規則だけを入れ、Task 3 が同じ関数に添字の規則を足す。`_analyze` は `unsupported.extend(_unread_lines(text))` を足す。`HEREDOC_DELIMITER = re.compile(r'(?<!<)<<-?(?![<=])[ \t]*([^ \t\n;&|<>()]+)')`: 当たった語（group 1）に `$` か `` ` `` があれば、その論理行を挙げる。

- [ ] **Step 1: 落ちる試験を書く**

```python
def test_heredoc_delimiters_with_expansions_are_reported(self):
    # 区切りの語に $ か ` があると、取り出しは区切りを正しく読めない（${P:-"E"} は字面のまま区切りになり本文は展開される。
    # $'EOF' の区切りは EOF）。行ごとの字面で探して挙げる（算術や $(…) の中のヒアドキュメントも）。
    for text, line in ((': <<${P:-"E"}\n${ X1=1; } ${X2:=v}\n${P:-"E"}\nX3=after', ': <<${P:-"E"}'),
                       (": <<$'EOF'\n${Q1:=v}\nEOF\nX3=after", ": <<$'EOF'"),
                       (': <<-"$D"\n\tx\n\t$D', ': <<-"$D"'),
                       (': <<`echo E`\nx\n`echo E`', ': <<`echo E`'),
                       ('cat <<$E >f\nx\n$E', 'cat <<$E >f'),
                       ("echo $(( $(cat <<$'EOF'\n1\nEOF\n) ))", "echo $(( $(cat <<$'EOF'"),
                       ('cat << \\\n$E\nx\n$E', 'cat << \\')):
        with self.subTest(text=text):
            self.assertIn(line, unsupported_forms(text))

def test_heredoc_delimiters_not_reported(self):
    for text in ('cat <<<"$x"', "cat <<< $'a'", 'cat <<EOF\n$x\nEOF', "cat <<'EOF'\n$x\nEOF", 'cat <<-EOF\n\t$x\n\tEOF',
                 '(( x <<= 2 ))', '(( x <<= $y ))', '# cat <<$E'):
        with self.subTest(text=text):
            self.assertEqual(unsupported_forms(text), [])
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k heredoc_delimiters -v`
Expected: `test_heredoc_delimiters_with_expansions_are_reported` が FAIL、`test_heredoc_delimiters_not_reported` は OK

- [ ] **Step 3: `_unread_lines` と `HEREDOC_DELIMITER` を足し、`_analyze` から呼ぶ**

Interfaces のとおり。`_Parser` は変えない。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v`
Expected: すべて OK（16 件。`C3cInternalNamesTests.test_no_unsupported_forms` も OK）

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: 区切りに \$ か \` を含むヒアドキュメントを、取り出しが読めない形に挙げる（#296）"
```

---

### Task 3: 単純でない添字を挙げる（(c)。止める側の許可リスト）

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（モジュールの定数、`_unread_lines`、モジュールの冒頭の説明と `_Parser` の docstring、`ShellNameExtractionTests`、`C3cInternalNamesTests.test_no_unsupported_forms` のコメント）

**Interfaces:**
- Consumes: `_unread_lines`（Task 2）
- Produces: `SIMPLE_SUBSCRIPT = re.compile(r'@|\*|-?\d+|' + NAME + r'|\$' + NAME + r'|\$\{' + NAME + r'\}|\'[^\'$\\]*\'|"[^"$\\`]*"|-?\d*:-?\d*|')`（`fullmatch` で使う。最後の空の枝で空の添字も許す）。`_unread_lines` の各論理行で、各 `[` について次を調べる。
  - 候補: `[` の前が、前に英数字・`_` の無い `NAME`（`$NAME` の `$` は英数字でないので含む）か、`}` か `)`。または、前が `(`・空白・タブで、対応する `]` の直後が `=` か `+=`（配列の書き方の `[…]=`）。
  - 対応する `]`: `[` の次から論理行の終わりまで、`[` と `]` だけを数えて深さ 0 に戻る `]`。
  - 候補で、対応する `]` が無いか、中身が `SIMPLE_SUBSCRIPT` に `fullmatch` しなければ、その論理行を挙げる。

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
                 'x=$(f a[X=0])',
                 # 誤って挙がるが、止める側に倒す形（どれも bash は代入しない）。
                 "awk '{ a[i++] }'", 'echo "a[X=0]"', 'echo ${x:-a[X=0]}', 'x=1 # a[X=0]',
                 "[[ $s =~ x[a-z] ]]"):
        with self.subTest(text=text):
            self.assertIn(text, unsupported_forms(text))
    for text, line in (('a[X<<=1]=v\nY=2', 'a[X<<=1]=v'), (': ${a[\nX=0]}', ': ${a['),
                       ('echo ${a[$(echo 0 # ]\n)+ (X=0)]}', 'echo ${a[$(echo 0 # ]'),
                       (': <<EOF\n${a[X=0]}\nEOF', '${a[X=0]}'), (": <<'EOF'\na[i++]\nEOF", 'a[i++]')):
        with self.subTest(text=text):
            self.assertIn(line, unsupported_forms(text))

def test_simple_subscripts_not_reported(self):
    for text in ('a[i]=1', 'm[k]=v', 'a[-1]=v', 'echo ${a[0]} ${a[@]} ${#a[*]} ${a[-1]} ${a[$i]} ${a[${i}]} ${!t[@]}',
                 'arr=([0]=a [1]=b)', 'arr+=([k]=v)', 'b=([X=0])', 'b=("[X=0]")', 'arr=(a b)', '(( a[0] == 1 ))',
                 '(( a[i] <= 2 ))', '(( a1[0]++ ))', '# a[i++]', '  # ${a[X=0]}', '# c \\\na[i]=1', '[ "$a" = b ]',
                 '[[ $x =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]', "grep -E '^C=1[[:space:]]*$'", "jq '.[] | to_entries[]'",
                 "python3 -c 'print(d[\"hash\"], sys.argv[1:4])'", "x=${v//[^a-z]/}", 'echo $[D5=1]'):
        with self.subTest(text=text):
            self.assertEqual(unsupported_forms(text), [])
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k subscripts -v`
Expected: `test_complex_subscripts_are_reported` が FAIL、`test_simple_subscripts_not_reported` は OK

- [ ] **Step 3: 実装する**

Interfaces の `SIMPLE_SUBSCRIPT` と添字の規則を `_unread_lines` に足す。試験のファイルの冒頭の説明、`_Parser` の docstring、`test_no_unsupported_forms` のコメントに、新しく挙げる形（展開を含む区切り、単純でない添字〈引用の中も。止める側に倒す〉）と、Global Constraints の「範囲の外」の 2 つを書く。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v`
Expected: すべて OK（18 件）。`C3cInternalNamesTests.test_no_unsupported_forms` も OK（今の c3c で何も挙がらない）。

- [ ] **Step 5: lint と commit**

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: 単純でない添字を、取り出しが読めない形に挙げる（#296）"
```

---

### Task 4: 全体の確かめと PR

- [ ] **Step 1: 全体の確かめ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。
Run: `./test-build.sh --launcher-only` → 最後の集計が `FAIL=0`（`c3c の内部の変数の名前の一覧` の検査が PASS）。
変異の確かめ。3 つを 1 つずつ行う。各変異の前に `git status --porcelain -- tests/test_c3c_internal_names.py` が何も出さないことを確かめ、変異を入れ、下のコマンドで Expected FAIL を見て、`git checkout -- tests/test_c3c_internal_names.py` で自分の変異だけを戻し、もう一度 `git status --porcelain -- tests/test_c3c_internal_names.py` が何も出さないことを確かめる。
  1. `_unread_lines` の区切りの規則を外す → `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k test_heredoc_delimiters_with_expansions_are_reported` が FAIL
  2. `SIMPLE_SUBSCRIPT` を、どの中身にも当たる `.*` にする → `… -k test_complex_subscripts_are_reported` が FAIL
  3. `skip_heredocs` を物理行ごとにタブを除く形に戻す → `… -k test_heredoc_tab_strip_after_joining` が FAIL
最後に `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -v` がすべて OK で、`git status --porcelain` が何も出さないことを確かめる。結果を PR 本文に書く。
引数なしの `./test-build.sh`・`--build-only`・`--config-ro-only` は not run（実イメージのビルドと実 podman が要る。変更は試験のファイルの中だけで、`--launcher-only` が含む）と PR 本文に書く。

- [ ] **Step 2: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch（push して PR を作る選択肢を名前で選ぶ）

push の前に jj1xgo に確かめる。PR の題は「test: 内部の変数の名前の取り出しが読み違える形を、読めない形に挙げる（#296）」、本文は `Closes #296`、変更（(a)(b)(c) は挙げる、(d) は直す、(c) は止める側の許可リストにしたことと、計画の段の 2 つの決定、範囲の外の 2 つ）、変異の確かめの結果、検証（実行したものと not run）、区分 通常で計画レビュー済み・PR 前の正式なレビューなし・PR 後の二重レビューはこれから作成に関わっていないセッションで行うこと、署名（実効モデルを transcript で確かめてから書く）。

- [ ] **Step 3: handover と完了の報告**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（CI の run の SHA と結果、PR 本文に書いたことを確かめてから報告する）

handover skill（`~/.agents/skills/handover/SKILL.md`）で、PR 後の二重レビューを次の一手の先頭に書く（作成に関わっていない対話セッションが Claude 側を担い、Codex は Sol を起動した直後に Astra も起動する。グローバル `AGENTS.md` の『ホストのレビューの Codex 側に Astra（6.3）も加える』）。台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。

---

## 計画レビューの記録

- Self-Review: 「今も通る」と書いた例（Task 1 の X6・X7）が今の取り出しで期待どおりになることを計画者が実行して確かめた。`$a[X=0]`・`${x:-a[X=0]}` が bash で代入しないこと、`b+=([i++]=v)` が代入することを bash 5.3.15 で確かめた。既存の例 `echo $[ a1[D4=0] ]` が新しい検査に当たるので、Task 3 Step 1 で外して挙げる側へ移すと書いた。2 巡目の前に、Task 2・3 の規則どおりの試作をメモリの上で今の取り出しにつなぎ、Task 2・3 の試験の例（挙げる側・挙げない側）がすべて期待どおりになること、既存の例で新しく挙がるのは `echo $[ a1[D4=0] ]` だけであること、c3c で 0 件であることを確かめた。
- 版: `plan-initial.md` `plan-initial.md`
- Claude（claude-opus-5-5、所要 346 秒、1.86 USD）: 修正後に渡せる。生の出力 `claude-initial.md`
  - I1 `$a[X=0]` を挙げない理由が `echo "a[X=0]"` と合わず、`unset $x[X=0]` を見落とす → 採用（許可リストで `$NAME[` も候補にし、挙げる側へ移した。計画者が bash で `x=a; unset $x[X=0]` が代入することを確かめた）
  - I2 語の字面の作り方で挙げない形が挙がる → 方式を替えて解消（語の字面を作らず、行ごとの字面で見る）
  - M1 配列の書き方の `keyless` の渡し方 → 方式を替えて解消（`[…]=` を行の字面で見る）
  - M2 区分の理由に不変条件とのつながり → 採用（区分の行）
  - M3 想定外の結果の扱い → 採用（Global Constraints の「想定外の結果のときは止まる」）
  - M4 変異の確かめのコマンドと Expected → 採用（Task 4 Step 1）
- Codex（gpt-6.2-sol、所要 242 秒、105,093 tokens）: 見直しが必要。生の出力 `codex-sol-initial.md`
  - C1 `a[X<<=1]=v`・`b=([ X=0 ]=v)` で添字が語の途中で切れる → 採用（行ごとの字面で見る。両例を試験にした）
  - C2 展開の中の `]` を添字の終わりと誤る → 採用（許可リストで、閉じた中身が単純でなければ挙げる。両例を試験にした。計画者が bash で代入を確かめた）
  - I1 `$'a[X\x3d0]'` のエスケープ → 採用（中身が単純でないので挙がる。試験の例を替えた）
  - I2 `b=([X=0])`・`b=("[X=0]")` は代入しない → 採用（`]` の後ろに `=`・`+=` が続くときだけ。挙げない側の試験にした。計画者が bash で確かめた）
  - I3 `echo a$(printf 0)[X=0]` は代入しないのに挙がる → 不採用（止める側に倒す決定で `)[` も挙げる。`unset $x[X=0]` のように展開とつながる名前は代入しうる）
  - I4 計画者の文書を同じブランチに入れる手順が無い → 採用（Global Constraints の最後の項）
  - M1 `(( a[b[0]+X=1] ))` は bash で算術の誤り → 採用（`(X=1)` と `,X=1` の 2 例に）。深刻度は Astra I3 に合わせ Important
  - M2 変異の戻し方 → 採用（Task 4 Step 1）。深刻度は Astra I4 に合わせ Important
- Codex（gpt-6.3-astra、所要 270 秒、83,565 tokens）: 修正後に渡せる。生の出力 `codex-astra-initial.md`
  - C1 代入語と配列の要素で添字が途中で切れる（`a[X = 0]=v` など 5 例） → 採用（Sol C1 と同じ。行ごとの字面で見る）
  - C2 `=` の条件が `X=!i` を除く → 採用（許可リストで中身が単純でなければ挙げるので、`X=!i` も `X!=i` も挙がる。試験にした。計画者が bash で `a[X=!i]=v` の代入を確かめた）
  - I1 算術の中の `$(…)` のコメント → 一部採用（コメントの `]` で終わる正の例は挙がり、試験にした。行頭でないコメントの `a[i++]` は、止める側に倒す決定で挙がる側に置いた）
  - I2 算術の中の `$(…)` のヒアドキュメントの区切り → 採用（行ごとの字面で探す。試験にした）
  - I3 入れ子の例が算術の誤り → 採用（Sol M1 と同じ）
  - I4 変異の戻し方が未 commit の変更を消しうる → 採用（Task 4 Step 1）
  - M1 設計書の「挙げてはいけない形」の単一引用 → 採用（Global Constraints の最後の項）
  - M2 比較の負例が添字の外 → 方式を替えて前提が変わる（添字の中の比較も挙がる。`(( a[X!=i] ))` を挙げる側に置いた）
  - M3 commit の承認範囲 → 採用（Global Constraints）
- 方式の決め直し: 3 本の (c) の Critical・Important が同じ型（添字の終わりを字句から決められない）なので、確認限定巡で個別に塞がず、jj1xgo に AskUserQuestion で聞き、jj1xgo が「止める側の許可リスト（推奨）」を選んだ（2026-12-17）。計画者の試作で、3 本の反例をすべて挙げ、今の c3c では 0 件だった。Task 2・3 を書き直したので、次は 2 巡目の通常の巡にする（確認限定巡でない）。

区分: 通常（変わるのは試験のファイル `tests/test_c3c_internal_names.py` だけ。c3c 本体・止める条件・権限・秘密・`~/.claude` には触れない。この試験は不変条件〈`docs/development-invariants.md` の #292 の項〉を見張るが、変更は見張りを締める向きだけで、緩めれば c3c の試験で止まる。計画レビューと PR 後の二重レビューを行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、設計判断は設計と計画で済み〈引用の扱いと方式は計画の段で jj1xgo が決めた〉、ホスト専用でもない。計画が試験の中身と Expected まで決めているので 6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。push は Task 4 で jj1xgo に確かめる）
