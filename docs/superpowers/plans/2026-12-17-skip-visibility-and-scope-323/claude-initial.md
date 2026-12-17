レビューを終えました。指摘の要約は次のとおりです。

- **判定:** 修正後に渡せます。
- **Critical:** ありません。
- **Important:** 1 件あります（I1）。Task 1 Step 6 の変異の書き方が 2 通りに読め、読み方によっては期待の結果が外れます。
- **Minor:** 8 件あります。README に足す一文が言い過ぎになりうる点（M1）、awk の互換（M2）が主なものです。
- **未実行:** 書かれた検証コマンドは 1 つも走らせていません（この場では実行できないため）。実行時の挙動についての判断は推測と明記しています。

### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

なし。確かめたことは「問題なしと確かめたこと」の節に書きます。

#### Important（直すべき）

**I1. 変異の表の 1 行目が 2 通りに読め、片方の読み方では Expected が外れる**
- **該当箇所:** Task 1 Step 6 の表「awk の『前の行も出す』の条件を外す → `test_docstring_skip_shows_test_name` だけ FAIL」
- **問題:** 「条件を外す」は 2 通りに読めます。
  - 読み方 (a)「前の行を出す処理そのものを消す」なら、Expected どおりです。
  - 読み方 (b)「条件の判定を消して、いつでも前の行を出す」なら、結果が逆になります。
- **(b) で実装した場合の反例:** 基本の試料で `Plain` の試験は名前の順に `test_doc_skip`・`test_ok`・`test_plain_skip`・`test_sub_skip` と走ります。
  - `test_plain_skip` の skip の行の直前は `test_ok (...) ... ok` なので、これが `skip:` の行として出ます。すると `test_skip_lines_go_to_stdout_and_log` の「`test_ok` を含む行は標準出力に無い」が落ちます。
  - 一方、docstring の試験の名前の行は変わらず出るので、`test_docstring_skip_shows_test_name` は通ります。
  - 結果は表と逆になり、実装者は systematic-debugging で原因を追うことになります。
- **直し方:** 変異を「前の行（試験の名前の行）を出す処理を消す（skip の行だけを出す）」のように、具体的に書く。
- **根拠:** 推測（unittest の `-v` の出力の並びから組み立てた。実行はしていない）。

#### Minor（直せばよい）

**M1. README に足す一文「`skip:` の行が無ければ、その検査の試験は 1 つも skip にならなかった」が言い過ぎになりうる**
- **該当箇所:** Task 1 Step 3 で README「変更後の確認」に足す文
- **問題:** 次の場合、`skip:` の行が出なくても skip が無かったとは言えません。
  1. unittest の集計の行を読めない場合です。行が無いとき（途中で止まった）や、行頭が別の出力で崩れたときは、計画の awk は件数の行も出しません。
  2. awk 自体が失敗した場合です。
  3. `check()` が回す bash の試験は対象外です。たとえば `tests/test-lint-public-host-paths.sh:116` は、root で走ると `skip - parent_unsearchable（root）` を自分で出しますが、これは `skip:` の行になりません。「その検査の試験」が bash の検査も含むと読まれると誤ります。
- **直し方:** 範囲を書く。例:「unittest の検査で、集計の行があるのに `skip:` の行が無ければ、その unittest の試験は skip にならなかった（bash の試験の中の飛ばしは対象外）」。
- **根拠:** 3 は確認済み（該当行を読んだ）。1 と 2 は計画の awk の仕様からの推測。

**M2. awk の書き方を POSIX の範囲に限ると書いていない**
- **該当箇所:** Task 1 Step 3
- **問題:** `skipped=` の数は、gawk だけの 3 引数の `match()` や `gensub` を使うと手早く取れます。ただし Debian 系の既定の awk は mawk で、開発コンテナと CI の runner が mawk なら構文エラーになります。新しい試験が落ちるので黙っては通りませんが、手元で gawk だと CI で初めて気づくことになります。
- **直し方:** 「POSIX awk の範囲で書く（`match()` と `RSTART`・`RLENGTH`。gawk の拡張は使わない）」と明記する。リポジトリには前例があります（`examples/hooks/block-pr-approve.sh:47` の「POSIX awk のみ…mawk/gawk 双方で動作確認済み」）。
- **根拠:** awk の前例は確認済み。runner の awk の実体は推測。

**M3. 試料の `'noise\n'` の書き写しで試料が壊れうる**
- **該当箇所:** Task 1 Step 1 の `test_unmatched_skip_is_counted`
- **問題:** 計画どおり試料を `'''...'''` の文字列（raw でない）に書くと、`\n` が本物の改行になります。試料が `sys.stderr.write('noise` で行が切れて SyntaxError になり、Step 4 で原因の分かりにくい失敗になります。
- **直し方:** 試料は `r'''...'''` で書く、または `print('noise', file=sys.stderr)` にする、と指定する。
- **根拠:** 推測（Python の文字列の規則から）。

**M4. 「前の行も出す」の判定が、試験の出力を名前と取り違えうる**
- **該当箇所:** Task 1 Step 3 の awk の 1 つ目の項
- **問題:** 名前の行の形 `^[^ ].* \([^ ]+\)$` は、試験が直前に出した行（例: `note (x)`）にも当たります。skip の行が `test_x (m.C.test_x) ... skipped` のように名前を含む普通の形でも、直前の行を `skip:` として出してしまいます。
- **直し方:** 前の行を出すのは、skip の行の ` ... ` より前の部分が名前の形でないとき（docstring の 1 行目のとき）に限る、と書く。
- **関連する反例（参考）:** 試験が失敗して、assert の文に内側の unittest の出力（`OK (skipped=4)` など）が入ると、集計の行が 2 つになります。どちらを採るかが決まっていません。失敗のときだけ起きるので、取り扱いを 1 行書いておけば足ります。
- **根拠:** 推測。

**M5. 完了の報告の前の verification-before-completion が 1 回分足りない**
- **該当箇所:** Task 3 Step 3〜4
- **問題:** verification-before-completion は Step 1（PR 作成の前）にあります。ただし Step 3 で CI のログという新しい根拠を PR 本文に書き、Step 4 の後に完了を報告します。グローバルの表は「区切りごとに呼ぶ」「完了の報告の前に呼ぶ」としています。
- **直し方:** Step 3 か Step 4 の先頭に `**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion` を足す。
- **根拠:** 確認済み（`~/.agents/AGENTS.md` の表の verification-before-completion の行）。

**M6. README の承認記録の段に足す文の「同じ」が広く読まれうる**
- **該当箇所:** Task 2 Step 2「この保証の範囲は起動の身元情報の置き場と同じで…」
- **問題:** 同じ段落（README.md:549）の後ろには「限界: 記録を読む処理と…bind は…symlink を辿る（…身元情報の置き場と違い、読む前に symlink を確かめない）」があります。「同じ」が置き場全体の扱いと読まれると、この「違い」と食い違って見えます。
- **直し方:** 「この（作る・書く・消すの）保証の範囲は…」のように、#284 の文の範囲に限る。
- **根拠:** 確認済み（README.md:549 を読んだ）。

**M7. Step 3 に指定の足りない箇所が 3 つある**
- **該当箇所:** Task 1 Step 1・Step 3
- **問題と直し方:**
  - 新しい試験が `test-build.sh` をどこから読むか（`Path(__file__).resolve().parents[1] / 'test-build.sh'`）を書く。
  - 「同じ塊の最後」が 19 か所の unittest の直後（1185 行目の後）か、`run_launcher_tests()` の最後かを決める。
  - 試験は `check()` の定義だけを取り出すので、awk のプログラムは `check()` の本文の中に置く（外の変数や関数にしない）こと、行頭の `}` を置かないことを書く。
- **補足:** `check()` の上のコメントに `python3 -m unittest discover` という文字列を書くと、20 行という件数の試験が落ちます。これも一言あるとよいです。
- **根拠:** 確認済み（`test-build.sh:28-40`・`1158-1203` を読んだ。`check()` は 1 つだけ）。

**M8. PR 本文に写す `skip:` の行の確認**
- **該当箇所:** Task 3 Step 1・Step 3
- **問題:** skip の理由には `probe.stderr` がそのまま入ります（`tests/test_c3c_launch.py:2511`）。マウントの失敗の文にパスが入りうるので、写す前にホストの絶対パスが無いことを確かめる一文があるとよいです。
- **根拠:** 理由の作り方は確認済み。中身にパスが入るかは推測。

### 問題なしと確かめたこと

- **行番号と件数:** `check()` は 28 行目にあり、`python3 -m unittest discover` は 19 行で、すべて 1167〜1185 行目にあります。README の 549・693・878 行目と、不変条件の 28・30 行目の文は、計画の引用と合っています。
- **アンカー:** `### 起動の身元情報` は README.md:665 にだけあり、`#起動の身元情報` で届きます。
- **出力を読む側への影響:** `ci.yml` と `tests/test-runtime.sh` は `test-build.sh` の出力の行を読んでいません。`tests/test_network_timeouts.py` が取り出すのは `stage_common_context` だけで、今回の変更の影響を受けません。
- **文案と既にある限界の記述の整合:** Task 2 の文案を、`c3c:2576-2591` の `state_dir_enter()` のコメント、不変条件 50 行目、README.md:700 と突き合わせました。保証を「照合する」まで、保証しないものを「名前が続いていること」「照合の途中と後の差し替え」とする書き方は、どれとも食い違わず、新しい保証も足していません（M6 の言い回しを除く）。
- **Step 2 の Expected（1 件 PASS・5 件 FAIL）:** 今の `check()` から推測すると妥当です。ただし docstring の試験は、書き方によっては FAIL でなく ERROR になりえます。
- **`**REQUIRED SUB-SKILL:**` の指定:** 先頭の `For agentic workers`、Global Constraints の TDD、Task 1 Step 2・Step 6 の systematic-debugging、Task 3 Step 1 の verification-before-completion、Task 3 Step 2 の finishing-a-development-branch があり、誤った指定はありません。漏れは M5 だけです。worktree は作成済みなので、using-git-worktrees の Step は要りません。
- **区分と推奨実装:** 通常・Sonnet は妥当です。PASS/FAIL の判定と終了コードは変えず、不変条件の変更も規則でなく記述の範囲を正確にするだけです。
- **公開の写しに残るもの:** ホストの絶対パス、private リポジトリの名前、session の識別子はありません。`~/.agents/skills/...` と vault の相対パスは、既にある公開の計画にも前例があり、`lint.sh:79` の検査の形にも当たりません。

### 判定

**修正後に渡せる**

I1 は検証の Expected が読み方次第で外れる点なので、直してから渡すのがよいです。Minor は言い回しと指定の追加で、設計と計画の骨組みは目的の 2 つを満たします。

### 見なかったこと

- 書かれた検証コマンド（Step 2・4・6、`./lint.sh`、`./test-build.sh --validator-only`・`--launcher-only`）は、どれも実行していません（not run。この場では実行できないため）。unittest の `-v` の出力の形は、計画者が書いた 3.14.11 での確認と、私の知る 3.12 以降の挙動に頼っています。
- CI の runner（ubuntu-24.04）の awk が mawk か gawk か、system python の版は確かめていません。
- Issue #323 の本文（「完了の条件 2」の文言）と PR #317 のレビューの記録（Sol Minor 2 の当時の行番号）は読んでいません。
- `.github/workflows/ci.yml` は該当の行の周りだけを見て、全文は読んでいません。

この後は、I1 と、採る Minor を計画に反映してください。そのうえで、plan-review の手順 5 の確認限定巡に回すのが次の一手です。
