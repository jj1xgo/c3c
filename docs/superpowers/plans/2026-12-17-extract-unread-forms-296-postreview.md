# #296 の PR 後レビューの直し（ヒアドキュメントの本文の範囲の読み違いを挙げるか直す）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `tests/test_c3c_internal_names.py` の取り出し（`_Parser`）がヒアドキュメントの本文の範囲を読み違えて後ろの行を黙って飛ばす形（PR #335 の PR 後レビューの Sol I1・Astra I1 と、その兄弟）を、bash どおりに読むか、読めない形（`unsupported_forms`）に挙げる。あわせて Minor 5 件（Sol M2・M3・M4、Astra M2、Claude M1）を扱う。

**Architecture:** `_Parser` に「読めない形の位置」の一覧 `unread` を足し、`_analyze` がその行を `unsupported_forms` に足す（今の `funsubs` と同じ道）。そこに入れるのは次の 5 つ。

- (1) `[[ … ]]` の中の語の先頭の `#`。
- (2) `=~` の右辺の括弧の中の改行。
- (3) bash が先頭のタブを除くか継続をつないだ本文の中で、内側の取り出しが読んだ入れ子のヒアドキュメントとコメント。
- (4) 区切りの行が見つからないまま終わったヒアドキュメント（網。テキストの終わりで保留のまま残ったものを含む）。
- (5) 区切りの語の単一引用の中の `\<改行>`。

あわせて、`[[ … ]]` の読みを 3 か所直す（bash どおり）。改行で保留中のヒアドキュメントの本文を読む。`]]` の直後の `<`・`>` でも閉じる。`=~` の右辺の括弧の中の `]]` では閉じない。また、`[[` の中では `名前=(` を配列の代入として読まない。

**Tech Stack:** Python 3 の unittest と re（試験のファイルの中だけ）、bash 5.3.15（期待値の根拠）。

**Spec:** `docs/superpowers/specs/2026-12-17-extract-unread-forms-296-postreview-design.md`（commit 1a5db5b。jj1xgo が 2026-12-17 に承認）。前の設計 `docs/superpowers/specs/2026-12-17-extract-unread-forms-296-design.md` と前の計画 `docs/superpowers/plans/2026-12-17-extract-unread-forms-296.md` の保証と範囲の外は変えない。

## Context

PR #335（#296）の PR 後の二重レビュー（2026-12-17）で、Sol と Astra が Important を 1 件ずつ出した。どちらも、取り出しがヒアドキュメントの本文の範囲を読み違え、`_unread_lines` がその行を「区切りを引用した本文」として黙って飛ばす型。jj1xgo が、この PR の中で直してからマージすると決めた。計画者（claude-opus-5-5）が bash 5.3.15 で確かめた形は次のとおり（どれも head f318bc0 の取り出しは何も挙げない）。

- Sol I1: `[[` が行をまたぎ、中のコメントに `$(cat <<'EOF')` がある。`skip_conditional` がコメントを知らず、架空のヒアドキュメントを作る。
- 兄弟 1・2（計画者が見つけた）: `: <<'EOF' && [[ -n x` で改行する形と、`[[ -n $(cat <<'EOF') &&` で改行する形。`skip_conditional` が改行で保留中のヒアドキュメントを読まず、`]]` の後の改行から本文を読む。
- Astra I1: `<<-` の本文の中の `$(` の中に入れ子のヒアドキュメントがある。内側をタブを除く前の本文で読むので、内側の区切りを見つけられない。外側の本文の継続でも読みが食い違う（Astra の 2 つ目の例。こちらは誤検出）。
- 保留中のヒアドキュメントがあるほかの所（算術・`"…"`・`${…}` の中の改行）は bash と一致した。

計画レビューの初回（下の記録節）で、Sol・Astra が同じ型の反例をさらに出した。計画者がどれも bash 5.3.15 と試作で再現した。

- `=~` の右辺の括弧の中の改行（Sol C1）。bash はそこで保留中のヒアドキュメントを読まない。
- `=~` の右辺の括弧の中の `]]`（Sol C1）。bash はそこで `[[` を閉じない。
- `]]` の直後のリダイレクト（`[[ x ]]>/dev/null`。Astra C1）。
- `=~` の右辺の `a=(#)` を配列の代入として読む（Astra I2）。
- 外側の本文の継続で、内側のコメントの範囲が変わる（Astra I1。入れ子のヒアドキュメントが無くても起きる）。
- 改行で終わらないテキストで保留のまま残るヒアドキュメント（Sol I1・Astra I3）。

これを受けて、決定 2 のとおり `#` は挙げたまま、`=~` の右辺の括弧の深さだけを数えることにした（Task 1）。決定 2 で jj1xgo に聞いたときは「正規表現の扱いが要らない」と説明していた。直しに要るのは括弧の深さを数えることだけで、括弧の中の `#` の読みは決めない。今の c3c の `=~` の右辺には、1 行で閉じる括弧しかない。

決定（どれも 2026-12-17）。1 と 2 は jj1xgo が問いに答えて選んだ（1 は設計の段、2 は計画の段）。3〜5 は計画者（claude-opus-5-5）の案で、jj1xgo が設計の承認で認めた:

1. Astra I1 は「狭く挙げる」。外側の本文でタブを除いた行か継続をつないだ行があるときだけ、入れ子を挙げる。入れ子をすべて挙げる案は、既存の試験（`<<` の本文の中の `$(: <<'IN' … IN)` は挙げない）を変えるので採らない。
2. `[[ … ]]` の中の語の先頭の `#` は、コメントかを決めずに、どこでも読めない形に挙げる。設計では「bash どおりにコメントとして読む」としていたが、計画の段で計画者が bash で確かめた。`=~` の後ろの正規表現の括弧の中（`[[ "a#" =~ (a|#) ]]`・`[[ "a#b" =~ a(#)b ]]`）では、`#` はコメントにならなかった。そこで、読む案（`=~` の後ろだけ挙げる）と挙げる案を示して聞き、決め直した。設計書の該当の文（「`=~` の後ろでも同じ」）は誤りなので、承認の直後に計画者が直す（下の Global Constraints）。
3. `[[ … ]]` の中の改行では、保留中のヒアドキュメントの本文を読む（bash どおり。兄弟 1・2 を bash で確かめた）。
4. 網（閉じないヒアドキュメントを挙げる）は足す。偶然閉じる形は拾えないので、1〜3 の代わりにはしない。
5. Minor のうち、Sol M2・Astra M2・Claude M1 は試験とコードで直す。Sol M4 は PR 本文だけを直す。Sol M3（`printf '%s\n' '['` の誤検出）は PR 本文の「誤って挙がる形」に書き足し、規則 D は変えない。
6. （計画者の案。この計画の承認で認める）決定 1 より広く締める。bash がタブを除くか継続をつないだ本文では、入れ子のヒアドキュメントに加えて、内側の取り出しが読んだコメントも挙げる。計画レビューの Astra I1 で、継続によって内側のコメントの範囲が変わる形（入れ子のヒアドキュメントが無くても起きる）が出たため。
7. （計画者の案。この計画の承認で認める）決定 2 で jj1xgo に聞いたときは「正規表現の扱いが要らない」と説明した。実際には、`=~` の右辺の括弧の深さだけを数える（括弧の中の改行は挙げ、括弧の中の `]]` では `[[` を閉じない）。計画レビューの Sol C1 の 2 つの反例（bash 5.3.15 でどちらも X=1）を直すため。括弧の中の `#` の読みは決めず、決定 2 のとおり挙げる。

計画者は、Task 1〜2 の規則どおりの試作を今の取り出しにつなぎ、下の Task の試験のコードをそのまま当てて、次を確かめた。

- 試験は 22 件すべて通る（既存の 19 件と、足す 3 件）。計画レビューの反映の後にも、同じことを確かめ直した。
- 今の c3c で `unsupported_forms` は `[]` のまま。`assigned_names`・`exported_names` の集合は head f318bc0 と同じ。
- Task 3 Step 1 の変異 14 個は、どれも対象の試験が FAIL になる。変異 7 は、本文に `$EOF` の行が無い例では網の 1 件が残って生き残ったので、`$EOF` の行を入れた例にした（Task 2 Step 1）。

誤って挙がる形として新しく増えるもの（どれも試験が落ちるので黙っては通らない。今の c3c には無い）:

- `[[ … ]]` の中のコメント（行をまたぐ `[[` の中の `# …` の行と、`=~` の正規表現の中の語の先頭の `#`）。
- `=~` の右辺の括弧の中の改行（bash がその正規表現を受け付ける場合も挙げる）。
- 閉じないヒアドキュメント（bash は本文の終わりまで読んで警告する）。
- `<<-` か継続のある本文の中の入れ子のヒアドキュメントとコメント（bash と読みが一致する場合も挙げる）。
- 区切りの語の単一引用の中の `\<改行>`。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画のため、Task 1 の前に 1 回読み込む）。
- 作業は worktree `.claude/worktrees/extract-unread-forms-296`（ブランチ `worktree-extract-unread-forms-296`、PR #335 の head。設計 1a5db5b）で行う。普段の checkout（リポジトリの直下）では `git switch` しない。
- 実装者が変えるのは `tests/test_c3c_internal_names.py` だけ。c3c 本体・README・`docs/`・`test-build.sh` は変えない。`_Parser` の振る舞いの変更は Task 1〜2 に書いたものだけにする（docstring は直す）。
- 合格の基準: 今の `c3c` で `C3cInternalNamesTests.test_no_unsupported_forms` が通る。あわせて、今の `c3c` で `assigned_names`・`exported_names` の集合が head f318bc0 と同じであること（Task 3 Step 1）。
- 想定外の結果のときは止まる: どの Step でも、Expected と違う結果が出たら止まる（c3c の試験が FAIL、既存の例が新しく挙がる、bash の期待値と合わないなど）。期待値や規則を書き換えて通したり、c3c を書き換えたりせず、出た結果を jj1xgo に示して聞く。変異を入れている途中なら、結果を書き留め、自分の変異を戻してから止まる。
- 前の計画の「範囲の外」と保証の文は変えない。#333・#334 の形は扱わない。
- Task 1〜2 の commit は、この計画の承認で認められたものとして扱う。push は別に確かめる（Task 3）。
- ファイルを編集したら、同じターンで `./lint.sh` を回し、rc 0・WARNING 0・最後の行 `lint OK` を確かめる。例外は root `AGENTS.md`「開発の進め方」のとおり。
- 計画者が承認の直後に、このブランチで行い、実装者は作らず変えないもの（(1)〜(3) は 1 つの commit。`./lint.sh` を通してから）:
  - (1) 設計書 `2026-12-17-extract-unread-forms-296-postreview-design.md` を、Context の決定 2 と計画レビューで足した規則（Architecture の (2)・(3) のコメント・(4) の保留のまま残ったもの、`[[` の読みの 3 か所）に合わせて直す。「ゴール」の Sol I1 の項と網の項、「考えた直し方」の Sol I1 の段落、「`=~` の後ろでも同じ」の文が対象。
  - (2) この計画の写しを `docs/superpowers/plans/2026-12-17-extract-unread-forms-296-postreview.md` に置く。
  - (3) 計画レビューの生の出力と版を `docs/superpowers/plans/2026-12-17-extract-unread-forms-296-postreview/` に置く。写すときにホストの絶対パスと session の識別子を外し、記録節の参照を相対の名前に置き換える。`grep -rnE '/home/[a-z]|/tmp/[a-z]' <置いたファイル>` が何も出さないことを確かめる。

## Review Focus

- c3c の `[[` の中の `#`: `${#…}`・`$#`・`${x#…}`・`== a#b` の `#` は語の先頭でないので挙げない。`[[ … ]]` の後ろの同じ行のコメント（`[[ -n x ]] # c`）は `next_token` が読むので挙げない。Task 1 の試験と、Task 3 Step 1 の c3c の試験で見る。
- 入れ子の規則の「変わった」の判定: 閉じる区切りの行（`\tOUT`・継続でつないだ区切り）は数えない。数えると、本文の中にタブの行が無い `<<-` で入れ子を誤って挙げる。Task 2 の挙げない側の例で見る。
- 網と `<<<`: ヒアストリング（`cat <<<"$x"`）はヒアドキュメントでないので網に掛けない。既存の `test_heredoc_delimiters_not_reported` で見る。
- 網とテキストの終わり: 最後の行が区切りで、後ろに改行が無い（`cat <<EOF\nx\nEOF`）ときは閉じたとみなす。既存の例で見る。
- `=~` の右辺の括弧の深さは、`&&`・`||`（深さ 0 のとき）で数えるのをやめる。後ろの `( -n y )` のような組み分けの括弧の中の改行を挙げないため。Task 1 の挙げない側の例で見る。
- 同じ行が 2 回挙がること（網と `_has_unread_heredoc` が同じ行に当たる場合など）は認める。既存の `test_unread_lines_report_each_logical_line_once` の 3 つの例は変わらない（計画者が試作で確かめた）。

---

### Task 1: `[[ … ]]` の中の読みを直す（Sol I1・兄弟 1・2、計画レビューの Sol C1・Astra C1・Astra I2）

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（`_Parser.__init__`・`_Parser.merge`・`_Parser.read_word`・`_Parser.skip_conditional`・`_analyze`、`ShellNameExtractionTests`）

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review（PR #335 の PR 後レビューの Sol I1 と、計画レビューの指摘を反映する Task）

**Interfaces:**
- Consumes: なし
- Produces: `_Parser.unread: list[int]`（読めない形の位置。`_analyze` が `line_of(pos)` で行にして `unsupported` に足す）。`merge` は `inner.unread` も `offset` をずらして足す。Task 2 も同じ一覧に足す。

- [ ] **Step 1: 落ちる試験を書く**

`ShellNameExtractionTests` に足す（`\t` は実際のタブ。文字列はそのまま使う）。

```python
    def test_conditional_hash_and_pending_heredocs(self):
        # [[ の中の語の先頭の # は、コメントかを決めずに挙げる（=~ の正規表現の括弧の中ではコメントでない。2026-12-17 jj1xgo 決定）。
        self.assertEqual(unsupported_forms('[[ -n x\n # c\n]]'), ['# c'])
        self.assertIn("# Example: $(cat <<'EOF')",
                      unsupported_forms("a=(0 0)\n[[ -n text\n   # Example: $(cat <<'EOF')\n]]\nunset \"a[X=1]\""))
        for text in ('[[ "a#" =~ (a|#) ]] && Y=1', '[[ "a#b" =~ a(#)b ]] && Y=1'):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), [text])
        # [[ の中の改行で、保留中のヒアドキュメントの本文を読む（bash 5.3.15 はどちらも X=1。2 つ目は command substitution の
        # 閉じないヒアドキュメントの警告を出す）。]] の直後のリダイレクトでも [[ を閉じ、=~ の右辺の括弧の中の ]] では閉じない
        # （bash 5.3.15 はどちらも X=1）。
        for text in ("a=(0 0)\n: <<'EOF' && [[ -n x\nbody\nEOF\n]]\nunset \"a[X=1]\"",
                     "a=(0 0)\n[[ -n $(cat <<'EOF') &&\nbody\nEOF\n-n y ]]\nunset \"a[X=1]\"",
                     "a=(0 0)\n[[ x ]]>/dev/null\n: <<'OUT'\n$(cat <<'EOF')\nOUT\nunset \"a[X=1]\"\n: <<'EOF'\nfoo\nEOF",
                     "a=(0 0)\n[[ x =~ (]]|<<'true') ]]\nunset \"a[X=1]\"\ntrue"):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), ['unset "a[X=1]"'])
        # =~ の右辺の括弧の中の改行は挙げる（bash はそこで保留中のヒアドキュメントを読まない。bash 5.3.15 は X=1）。
        self.assertIn(": <<'EOF' && [[ x =~ (x|foo",
                      unsupported_forms("a=(0 0)\n: <<'EOF' && [[ x =~ (x|foo\n${a[X=1]}\nbar) ]]\nbody\nEOF"))
        # [[ の中では NAME=( を配列の代入として読まない（読むと中の # をコメントとして飛ばす）。
        self.assertEqual(unsupported_forms('[[ "a=#" =~ a=(#) ]] && Y=1'), ['[[ "a=#" =~ a=(#) ]] && Y=1'])
        # 語の先頭でない #、]] の後ろのコメント、深さ 0 の && の後ろの組み分けの括弧、=~ の右辺の 1 行で閉じる括弧、
        # ]] の直後のリダイレクトは挙げない。
        for text in ('[[ $# -gt 0 && ${#a[@]} -gt 0 && x == a#b && ${x#y} ]]\nY=1', '[[ -n x ]] # c\nY=1',
                     '[[ $x =~ a && ( -n x\n) ]] && Y=1', '[[ $x =~ ^(a|b)$ || ( -n y ) ]] && Y=1',
                     '[[ "a" =~ a=(x|y) ]] && Y=1', '[[ -n x ]]>/dev/null\nY=1'):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), [])
                self.assertEqual(assigned_names(text), {'Y'})
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k test_conditional_hash_and_pending_heredocs`
Expected: FAIL（`[[ -n x\n # c\n]]` が `[]` を返す、など）

- [ ] **Step 3: 実装する**

- `_Parser.__init__` に `self.unread = []` を足す。`merge` は `self.unread += [pos + offset for pos in inner.unread]` を足す。
- `_analyze` で、`parser.funsubs` の行を足す文の直後に `unsupported.extend(line_of(pos) for pos in parser.unread)` を足す。
- `read_word(self, array=True)` にする。`array` が偽のときは、`名前=(`・`名前+=(` を配列の代入として読まない（今の `elif c == '(' and …` の枝の条件に `array and` を足す）。
- `skip_conditional` を次のとおりにする。中の `read_word` の呼び出しは、どれも `array=False` にする。
  - 局所の変数を 2 つ持つ。`regex` は、`=~` の右辺を読んでいるか（初めは偽）。`depth` は、その中の `(` の深さ（初めは 0）。
  - 改行（`\n`）: `depth` が 0 でなければ、その位置を `self.unread` に足す。そのうえで `self.i += 1` の後に `self.skip_heredocs()` を呼ぶ。空白とタブは今までどおり飛ばすだけ。
  - `#`: 位置を `self.unread` に足してから、今までどおり語として読む（`read_word(array=False)`。進まなければ 1 字進める）。コメントとしては記録しない。
  - `]]`: `depth` が 0 で、直後がテキストの終わりか `' \t\n;&|)<>'` のどれかのときだけ閉じる（今の並びに `<`・`>` を足す）。
  - `()<>&|;` の 1 字の枝:
    - `regex` が真で `(` なら `depth += 1`。
    - `depth` が正で `)` なら `depth -= 1`。
    - `depth` が 0 で、`&&` か `||` の始まりなら `regex = False`。
    - どの場合も 1 字進める。
  - 語の枝: 読んだ語の `raw` が `=~` なら、`regex = True`、`depth = 0` にする。
  - 枝の順は、空白とタブ、改行、`#`、`\<改行>`、`]]`、1 字の演算子、語。
  - docstring に、`#` を挙げること、改行でヒアドキュメントを読むこと、`=~` の右辺の括弧の深さを数えることを足す。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -W error -m unittest tests.test_c3c_internal_names`
Expected: OK（20 件）。続けて `./lint.sh` → rc 0、WARNING 0、`lint OK`。

- [ ] **Step 5: commit**

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: [[ の中の語の先頭の # を読めない形に挙げ、改行で保留中のヒアドキュメントを読む（#296）"
```

（commit メッセージの末尾には、実装者の実効モデルの Co-Authored-By の行を付ける。）

### Task 2: 入れ子・閉じない・単一引用の中の継続のヒアドキュメントを挙げる（Astra I1・網・Sol M2）と、Astra M2・Claude M1 の試験

**Files:**
- Modify: `tests/test_c3c_internal_names.py`（`_Parser.__init__`・`_Parser.merge`・`_Parser.skip_heredocs`・`_Parser.next_token`・`_analyze`、ファイル冒頭の説明と `_Parser` の docstring、`ShellNameExtractionTests`、`C3cInternalNamesTests.test_no_unsupported_forms` の上のコメント）

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review（PR #335 の PR 後レビューの Astra I1・Sol M2・Astra M2・Claude M1 を反映する Task）

**Interfaces:**
- Consumes: Task 1 の `_Parser.unread`
- Produces: `_Parser.heredoc_ops: list[int]`（このパーサが読んだ `<<`・`<<-` の演算子の位置。`merge` で `offset` をずらして足す）。`self.heredocs` の要素を `(delimiter, strip_tabs, quoted, op_pos)` にする（`op_pos` は演算子の位置）。

- [ ] **Step 1: 落ちる試験を書く**

`ShellNameExtractionTests` に足す。

```python
    def test_nested_heredocs_in_changed_bodies_are_reported(self):
        # 区切りを引用していない本文で bash がタブを除くか継続をつなぐと、内側の区切りの読みが変わる（Astra I1。
        # 2026-12-17 jj1xgo 決定: その本文の中の入れ子のヒアドキュメントを挙げる）。bash 5.3.15 は 1 つ目と 2 つ目で X=7。
        self.assertIn(": <<'IN'", unsupported_forms(": <<-OUT\n\t$(\n\t: <<'IN'\n\tIN\n\t)\n\t${a[X=7]}\nOUT"))
        self.assertEqual(unsupported_forms(": <<-OUT\n\t$(\n\t: <<'IN'\n\tIN\n\t)\n\t${a[X=7]}\nIN\nOUT"), [": <<'IN'"])
        self.assertIn(": <<'IN'", unsupported_forms(": <<OUT\n$(\n: <<'IN'\ntext \\\nIN\n${a[X=7]}\nIN\n)\nOUT"))
        # 継続で内側のコメントの範囲も変わる（Astra の計画レビュー I1。bash 5.3.15 は X=7）。内側のコメントも挙げる。
        self.assertEqual(unsupported_forms(": <<OUT\n$(\n# n \\\n(\n)\n# ${a[X=7]}\nOUT"), ['# n \\', '# ${a[X=7]}'])
        # 本文が変わらなければ挙げない（閉じる区切りの行のタブは数えない）。
        self.assertEqual(unsupported_forms(": <<-OUT\n$(: <<'IN'\nx\nIN\n)\n\tOUT"), [])
        self.assertEqual(unsupported_forms(": <<OUT\n$(\n# c\n)\nOUT"), [])

    def test_unterminated_heredocs_are_reported(self):
        # 網: 区切りの行が見つからないまま終わったヒアドキュメントは挙げる（読み違いで本文の範囲がずれた形を拾う）。
        # テキストの終わりで保留のまま残ったもの（改行で終わらない）も挙げる（Sol・Astra の計画レビュー）。
        for text, line in (("cat <<'EOF'\nx", "cat <<'EOF'"), ('cat <<EOF\nx', 'cat <<EOF'), (": <<'EOF'", ": <<'EOF'"),
                           ("cat <<'EOF' <<'END'", "cat <<'EOF' <<'END'")):
            with self.subTest(text=text):
                self.assertIn(line, unsupported_forms(text))
        self.assertEqual(unsupported_forms("cat <<'EOF'\nEOF"), [])
        # 内側のパーサ（本文の中の $(…) など）で保留のまま残ったものも挙げる（bash 5.3.15 は閉じないヒアドキュメントの警告を出す）。
        self.assertIn("$(cat <<'IN')", unsupported_forms(": <<EOF\n$(cat <<'IN')\nEOF"))
        # Sol M2: bash は単一引用の中の \<改行> を消さない（区切りは見つからず、後ろは本文）。取り出しは E OF の行で閉じる。
        self.assertIn(": <<'E \\", unsupported_forms(": <<'E \\\nOF'\nE OF\nY=1"))
```

既存の試験に足す。

- `test_heredoc_tab_strip_after_joining` の末尾に `self.assertEqual(assigned_names(': <<EOF\n\tEOF\nX=1\nEOF'), set())`。`<<` では先頭のタブを除かない（Astra M2）。
- `test_heredoc_delimiters_with_expansions_are_reported` の表に `(": <<- $'EOF'\ntext\n$EOF\nX=1", ": <<- $'EOF'")` を足す。`<<-` と区切りの語の間に空白がある形（Astra M2）。`$EOF` の行は、取り出しの読み（区切りを `$EOF` とする）で本文を閉じ、網に当たらないようにするため。これが無いと、`-?` を除く変異でも網の 1 件が残って試験が通る。
- `test_complex_subscripts_are_reported` の末尾に `self.assertEqual(assigned_names('echo $[ a1[D4=0] ]'), {'D4'})`。取り出しが `$[…]` の中の添字の代入を読むこと（Claude M1）。

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_internal_names -k test_nested_heredocs_in_changed_bodies_are_reported -k test_unterminated_heredocs_are_reported`
Expected: FAIL（どちらの試験も落ちる）。Astra M2 と Claude M1 の 3 つの assert は、今の取り出しで通る。Astra M2 の 2 つは変異で守る試験で、Task 3 Step 1 の変異 6・7 で確かめる。Claude M1 の assert は、取り出しの読みをそのまま確かめるもの。

- [ ] **Step 3: 実装する**

- `_Parser.__init__` に `self.heredoc_ops = []` を足す。`merge` は `inner.heredoc_ops` も `offset` をずらして足す。
- `next_token` で `<<`・`<<-` を読んだら:
  - 演算子の位置を `self.heredoc_ops` に足し、`self.heredocs` の要素の 4 つ目にも入れる。
  - 区切りの語の字面（`target.raw`）で、単一引用の中に `\<改行>` があれば、`target.pos` を `self.unread` に足す。判定は字面を先頭から 1 字ずつ見る。
    - 単一引用の中では、`\<改行>` があれば挙げる。`'` で単一引用を閉じる。
    - 単一引用の外では、`\` は次の 1 字と組で飛ばす。`"` で二重引用の中かを切り替える。二重引用の外の `'` で単一引用を開く。
    - `"…"` の中の `\<改行>`（既存の例 `cat <<"EO \<改行>F"`）は挙げない。
- `skip_heredocs` を次のとおりにする。
  - 区切りの行で `break` しないまま本文の終わりまで読んだら、`op_pos` を `self.unread` に足す（網）。
  - 本文の行（閉じる区切りの論理行を除く）のどれかで、次のどちらかが起きたら「変わった」とする。(a) 行末の `\` でつないだ。(b) `strip_tabs` で、論理行が `\t` で始まる。
  - 区切りを引用していない本文で「変わった」なら、内側の `_Parser`（`inner`）の `heredoc_ops` と `comments` を、`body_start` だけずらして `self.unread` に足す。
- テキストの終わりで保留のまま残ったヒアドキュメントも挙げる。
  - `_analyze` で、`parser.parse_list()` の直後に、`parser.heredocs` に残った要素の `op_pos` を `parser.unread` に足す。
  - `merge` でも、`inner.heredocs` に残った要素の `op_pos` を、`offset` をずらして `self.unread` に足す（バッククォートの中と、本文を読む内側のパーサ）。
- ファイル冒頭の説明の「挙げるのは、…」の文と、`_Parser` の docstring に、Task 1・2 で挙げる形を足す。足すのは Architecture の (1)〜(5) の 5 つ。「読まずに飛ばすのは…だけ」の文と、範囲の外の一覧は変えない。
- `C3cInternalNamesTests.test_no_unsupported_forms` の上のコメントは、挙げる形を並べず「挙げる形はファイル冒頭の説明を見る」とだけ書く形に縮める（Claude M3。並べたままだと古くなるため）。

- [ ] **Step 4: 通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -W error -m unittest tests.test_c3c_internal_names`
Expected: OK（22 件）。続けて `./lint.sh` → rc 0、WARNING 0、`lint OK`。

- [ ] **Step 5: commit**

```bash
git add tests/test_c3c_internal_names.py
git commit -m "test: 本文が変わる入れ子・閉じない・単一引用の中で継続する区切りのヒアドキュメントを、読めない形に挙げる（#296）"
```

### Task 3: 全体の確かめ・push・PR 本文と handover

- [ ] **Step 1: 全体の確かめ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

- Run: `./lint.sh` → rc 0、WARNING 0、`lint OK`。
- Run: `./test-build.sh --launcher-only` → 最後の集計が `FAIL=0`。
- c3c の取り出しの集合が head と同じことを確かめる。worktree の直下で次を打つ（`<scratchpad>` はセッションの scratchpad の絶対パス）。
  - Run: `git show f318bc0:tests/test_c3c_internal_names.py > <scratchpad>/head_names.py`
  - Run: `PYTHONDONTWRITEBYTECODE=1 python3 -c 'import sys, importlib.util as u; sys.path.insert(0, "tests"); import test_c3c_internal_names as n; s = u.spec_from_file_location("h", sys.argv[1]); h = u.module_from_spec(s); s.loader.exec_module(h); t = open("c3c").read(); print(h.assigned_names(t) == n.assigned_names(t), h.exported_names(t) == n.exported_names(t), n.unsupported_forms(t))' <scratchpad>/head_names.py`
  - Expected: `True True []`
- 変異の確かめ。14 個を 1 つずつ行う。
  - 各変異の前に `git status --porcelain -- tests/test_c3c_internal_names.py` が何も出さないことを確かめる。
  - 変異を入れ、Expected FAIL を見て結果を書き留める。
  - `git checkout -- tests/test_c3c_internal_names.py` で自分の変異だけを戻し、もう一度 `git status --porcelain` が何も出さないことを確かめる。Expected と違っても、戻してから止まる。
  1. `skip_conditional` の `#` の枝を外す → `-k test_conditional_hash_and_pending_heredocs` が FAIL
  2. `skip_conditional` の改行で `skip_heredocs()` を呼ばない → 同じ試験が FAIL
  3. 入れ子を挙げる行を外す → `-k test_nested_heredocs_in_changed_bodies_are_reported` が FAIL
  4. 網（閉じないときに `op_pos` を足す行）を外す → `-k test_unterminated_heredocs_are_reported` が FAIL
  5. 単一引用の中の `\<改行>` を挙げる行を外す → 同じ試験が FAIL
  6. `skip_heredocs` で区切りと比べる式 `(joined.lstrip('\t') if strip_tabs else joined) == delimiter` を、`joined.lstrip('\t') == delimiter` にする → `-k test_heredoc_tab_strip_after_joining` が FAIL
  7. `_has_unread_heredoc` の `r'<<(?!<)-?'` から `-?` を除く → `-k test_heredoc_delimiters_with_expansions_are_reported` が FAIL
  8. `skip_conditional` の改行の枝で、`depth` が 0 でないときに位置を足す 2 行を外す → `-k test_conditional_hash_and_pending_heredocs` が FAIL
  9. `skip_conditional` の `]]` の枝の `not depth and` を外す → 同じ試験が FAIL
  10. `skip_conditional` の `]]` の直後の並びから `<>` を外す → 同じ試験が FAIL
  11. `skip_conditional` の中の `read_word(array=False)` を、どれも `read_word()` にする → 同じ試験が FAIL
  12. `_analyze` で、保留のまま残ったヒアドキュメントを足す行を外す → `-k test_unterminated_heredocs_are_reported` が FAIL
  13. `merge` で、保留のまま残ったヒアドキュメントを足す行を外す → 同じ試験が FAIL
  14. 「変わった」本文で `inner.comments` を足すのをやめる（`heredoc_ops` だけにする）→ `-k test_nested_heredocs_in_changed_bodies_are_reported` が FAIL
  - 最後に `PYTHONDONTWRITEBYTECODE=1 python3 -W error -m unittest tests.test_c3c_internal_names -v` がすべて OK で、`git status --porcelain` が何も出さないことを確かめる。

- [ ] **Step 2: push と PR 本文**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review → superpowers:verification-before-completion（PR 本文で Sol M3・M4 を反映するため）

- push の前に jj1xgo に確かめる。push の先は既存の PR #335 のブランチで、新しい PR は作らない。
- push の後、`gh pr edit 335 --body-file <ファイル>` で PR 本文を直す。直すのは次の 6 か所。
  - 「変更」に、Task 1・2 の直しを足す。
  - 「誤って挙がる形」に、Context の「誤って挙がる形として新しく増えるもの」の 5 つと、Sol M3 の `printf '%s\n' '['` を足す。
  - 「検証」の HEAD・試験の件数・変異の確かめ（14 個）を、新しい結果にする。
  - not run の理由を直す（Sol M4）。引数なしの `./test-build.sh` と `--build-only` は、実イメージのビルドと実 podman が要る。`--config-ro-only` は、実 podman とビルド済みのテストイメージが要る。
  - 「レビュー」に、PR 後の二重レビューの初回の判定（Claude Yes、Sol・Astra With fixes）と、この直しの計画（計画レビュー済み）を書く。
  - 「Deferred items」に、2 つ足す。Sol M3 は書き足しだけにしたこと。`time -p [[ … ]]` のように、取り出しが `[[` と見ない位置の `[[` には Task 1 の読みが効かないこと（計画レビューの Claude M2。c3c には無い）。
- 署名は、実効モデルを transcript で確かめてから書く。
- CI の run が head の SHA で成功し、`mergeStateStatus` が CLEAN であることを確かめる。

- [ ] **Step 3: handover と完了の報告**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion（CI の run の SHA と結果、PR 本文に書いたことを確かめてから報告する）

- handover skill（`~/.agents/skills/handover/SKILL.md`）で、次の一手の先頭に PR 後の確認限定巡を書く。
  - Sol と Astra のそれぞれに、新しい起動で頼む（順は Sol → Astra）。
  - 前回の出力は、PR コメント（Sol は issuecomment-7796065090、Astra は 7796065535）を `gh api` でファイルにして `-r` で渡す。
  - 起動の前に認定を照合し直す。
  - Claude 側の判定とマージは、作成に関わっていない対話セッションが担う。計画者と実装者のセッションは担わない。
  - Claude 側は初回で Critical・Important を出していないので確認限定巡が無い。f318bc0 から新しい head までの差分を、前回見なかった範囲として全文読むよう書く（計画レビューの Claude M4。グローバル `AGENTS.md` の PR 後の Claude の項）。
- 台帳（vault `knowledge/モデル別の実績-本運用-2026-12.md`）に実装の行を足す。
- 完了の報告の前に、`~/.agents/skills/review-data/SKILL.md` の手順で、この作業の計画レビューの初回の行で当否が未確認のものを 1 回見直す。

## 計画レビューの記録

- Self-Review: スキルの指定 1 件（Task 1・2 の先頭に receiving-code-review）、区分と推奨実装の行を足した。advisor の指摘で、変異 7 が網の 1 件で生き残ることを試作で確かめ、Astra M2 の例に `$EOF` の行を入れた。Sol M2 の判定を計画の文と試作で揃え、決定の行を「jj1xgo が選んだもの」と「計画者の案」に書き分け、Task 3 の比べるコマンドを打てる形にした。
- 版: `2026-12-17-extract-unread-forms-296-postreview/plan-initial.md`
- Claude（claude-opus-5-5、所要 487 秒、2.47 USD）: 修正後に渡せる。生の出力 `2026-12-17-extract-unread-forms-296-postreview/claude-initial.md`
  - I1 外側の本文が変わらなくても、前の `$(…)` から保留を持ち越して入れ子を読み違える → 不採用。計画者が bash 5.3.15 で 2 通り確かめた（`a=(0 0)` の後に、1 つ目は `: <<EOF` / `$(cat <<'IN')` / `$(` / `:)` / `${a[X=1]}` / `IN` / `EOF` の各行、2 つ目は 1 つ目から `$(` と `:)` の行を除いたもの）。どちらも、本文の展開で `$(cat <<'IN')` が構文エラーになり（「対応する `)' を探索中に予期せずファイルが終了」）、`X` は未設定のまま。取り出しが飛ばす行を bash も実行しないので、見落としにならない。改行で終わらない内側のテキストで保留が残る形は、Task 2 の `merge` の規則で挙げる。
  - M1 変異 6 が 2 通りに読める → 採用（式で書いた）
  - M2 `time -p [[` には Task 1 の読みが効かない → 採用（PR 本文の Deferred items に書く。c3c には無い）
  - M3 `test_no_unsupported_forms` のコメントが古くなる → 採用（Task 2 Step 3）
  - M4 handover に、Claude 側が前回見なかった範囲を書く → 採用（Task 3 Step 3）
- Codex（gpt-6.2-sol、印 canary-20261216T013355Z と照合して一致、所要 270 秒、119,212 tokens）: 修正後に渡せる。生の出力 `2026-12-17-extract-unread-forms-296-postreview/codex-sol-initial.md`
  - C1 `=~` の右辺の括弧の中の改行と `]]` を、`[[` の区切りと取り違える → 採用（Task 1。括弧の深さを数え、括弧の中の改行は挙げ、`]]` では閉じない。計画者が bash 5.3.15 で 2 例とも X=1 を確かめた）
  - I1 改行で終わらないテキストで、閉じないヒアドキュメントを網が拾わない → 採用（Task 2。`_analyze` と `merge` で、保留のまま残ったものを挙げる）
  - M1 兄弟 2 の試験の入力に `a=(0 0)` が無く、bash の実測と食い違う → 採用（入力に足し、警告をコメントに書いた）
  - M2 Task 3 Step 2 に receiving-code-review が無い → 採用
  - M3 Goal の Minor の件数 → 採用（5 件にし、内訳を書いた）
- Codex（gpt-6.3-astra、印 canary-20261216T013452Z と照合して一致、所要 283 秒、110,582 tokens）: 修正後に渡せる。生の出力 `2026-12-17-extract-unread-forms-296-postreview/codex-astra-initial.md`
  - C1 `]]` の直後のリダイレクトで `[[` を閉じたと読まない → 採用（Task 1。閉じる並びに `<>` を足す。計画者が bash 5.3.15 で X=1 を確かめた）
  - I1 外側の本文の継続で、内側のコメントの範囲も変わる → 採用（Task 2。「変わった」本文では内側のコメントも挙げる。Astra の案〈継続のあるコメントの行だけを挙げる〉より広く、入れ子のヒアドキュメントの無い形〈`# n \` の後ろの `(`〉も拾う。計画者が bash 5.3.15 で X=7 を確かめた）
  - I2 `=~` の右辺の `a=(#)` を配列の代入として読む → 採用（Task 1。`[[` の中では `read_word(array=False)`）
  - I3 改行で終わらない、閉じないヒアドキュメント → 採用（Sol I1 と同じ直し。開始の行だけ、複数の保留、閉じる形を試験にした。空の区切りの例は足していない〈bash の読みを確かめていないため〉）
  - M1 兄弟 2 の前提 → 採用（Sol M1 と同じ）
  - M2 Claude M1 を変異 6・7 で確かめるという説明が合わない → 採用（Task 2 Step 2 の文を直した）
  - M3 Task 3 Step 2 のスキルの指定 → 採用（Sol M2 と同じ）
- 反映の後、計画者が試作に計画の試験のコードをそのまま当てて確かめた。試験 22 件 OK、c3c は head と同じ集合で `[]`、変異 13 個はどれも FAIL。
- 確認限定巡の後に、計画者が advisor の指摘で次を足した（どれも締める向きの試験と確かめで、新しい食い違いは出なかったので、巡のやり直しはしない）。
  - `merge` の道の網を守る試験（`": <<EOF\n$(cat <<'IN')\nEOF"`）と、変異 12 を `_analyze` と `merge` の 2 つに分けたこと。
  - Task 1 だけの時点で 20 件 OK、その時点で Task 2 の 2 つの試験だけが FAIL することを、試作で確かめた。
  - 直した `[[` の読みを、bash 5.3.15 と 10 形 × 末尾の改行のあり・なしで突き合わせた。`[(]`・`\(`・`"("`、`||` の後ろの `=~` の括弧の中の改行、組み分けの括弧の中の改行、`=~(`、閉じない括弧などで、後ろの `unset "a[X=1]"` の行はどれも挙がった。
  - Context の決定 6・7 を、計画者の案として決定の一覧に置いたこと。
- 確認限定巡 1: Codex（gpt-6.2-sol、C1・I1、所要 33 秒、45,372 tokens）→ どちらも直った、実装に渡せる。生の出力 `2026-12-17-extract-unread-forms-296-postreview/codex-sol-confirm1.md`
- 確認限定巡 1: Codex（gpt-6.3-astra、C1・I1・I2・I3、所要 29 秒、37,752 tokens）→ どれも直った、実装に渡せる。生の出力 `2026-12-17-extract-unread-forms-296-postreview/codex-astra-confirm1.md`
- 確認限定巡 1: Claude（claude-opus-5-5、I1、`--resume`、所要 25 秒、累計 2.83 USD〈この巡 約 0.35 USD〉）→ 不採用の理由は妥当、実装に渡せる。生の出力 `2026-12-17-extract-unread-forms-296-postreview/claude-confirm1.md`

---

区分: 通常（変わるのは試験のファイル `tests/test_c3c_internal_names.py` だけ。c3c 本体・止める条件・権限・秘密・`~/.claude` には触れない。この試験は不変条件〈`docs/development-invariants.md` の #292 の項〉を見張るが、変更は見張りを締める向きだけで、緩めれば c3c の試験で止まる。#296 と同じ区分。計画レビューと PR 後の二重レビュー〈確認限定巡〉を行い、PR 前の正式なレビューはない）
推奨実装: Sonnet（判定順の 1〜5 に当たらない。コンテナの中でしか成り立たない作業でなく、`~/.claude` や秘密に触れず、ホスト専用でもない。設計判断は設計と計画の段で済み〈方式は jj1xgo が 2 問で決め、規則・試験の中身・Expected・変異は計画が確定し、計画者が試作で確かめた〉。6 の既定の Sonnet。Opus を推す条件〈不可逆・対外操作、セキュリティ境界〉にも当たらない。push は Task 3 で jj1xgo に確かめる）
実装: Sonnet（jj1xgo 指定、2026-12-17。handover で新しいセッションに渡し、そのセッションの最初に `/model` で Sonnet に切り替える）
