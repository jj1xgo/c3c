## 確認限定巡の結果

### 直った項目

- **I1（変異の表の 1 行目が 2 通りに読めた件）**: 直っています。
  - 計画の 145 行目で、変異が「docstring で割れた場合の処理（前の行と組で記録する枝）を消す。skip の行は、識別子で始まる行だけを記録する」と具体的に書かれ、読み方が 1 つに決まりました。
  - Expected も直っています。直した後の awk（105〜111 行目）でこの枝を消すと、基本の試料の `docstring line. ... skipped 'reason-doc'` は記録されず、数にも入りません。
    - 落ちる試験は、`reason-doc` の行が無いか件数の行が出る `test_docstring_skip_shows_test_name`・`test_docstring_subtest_skip_shows_test_name`・`test_skip_lines_go_to_stdout_and_log`・`test_colored_output_is_read` の 4 件で、表のとおりです。
    - ほかの試験は docstring の試料を使わないので落ちません（`test_skip_lines_after_fail`・`test_unmatched_skip_is_counted`・`test_fake_skip_text_is_not_taken`・`test_non_unittest_output_adds_nothing`・`test_no_skip_adds_nothing`・`test_every_unittest_call_is_verbose`）。
  - 根拠は推測です。計画の awk の仕様と、unittest の `-v` の出力の形から組み立てました。Step 6 は実行していません（この場では実行できないため）。

### 直っていない項目

なし。

### 判定

**実装に渡せる**: 前回の Important（I1）は直っていて、Critical はもともとありません。
