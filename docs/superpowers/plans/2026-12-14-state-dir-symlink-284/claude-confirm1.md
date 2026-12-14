### 確認限定の結果

**直った項目**

- **C1**（記録の位置がディレクトリへの symlink のとき、`mv` がリンク先のディレクトリの中へ移す）: 直っています。計画ファイルで次を確かめました。
  - **置き換えのコマンド**: Claude の記録（Task 2 Step 3）と MCP の記録（Task 3 Interfaces）の両方が `mv -fT --` になりました。Global Constraints にも「`-T` を外さない」が入り、記録の位置が実体のディレクトリなら止める扱いも決まっています。
  - **試験**:
    - Claude の記録をディレクトリへの symlink にする試験 `test_claude_record_leaf_dir_symlink_is_replaced_not_followed` が足されました。今の実装（`-T` なし）では一時ファイルが外へ移るので FAIL し、直した後は外の木が変わらず、記録が通常のファイルになることを確かめます。
    - MCP の記録の試験 `test_mcp_record_leaf_symlink_is_replaced_not_followed` に、ディレクトリへの symlink の subTest（`dir`）が加わりました。
    - 記録の位置が実体のディレクトリのとき止まることを見る試験 `test_mcp_record_position_is_real_dir_stops` も足されました。
  - **不変条件の文**: Task 2 Step 6 と Task 3 Step 5 で、「`mv -fT` で置き換える（`-T` を外さない。記録の位置がディレクトリへの symlink でもその中へ移さない）」と書く形になりました。
  - **Review Focus 1**: ファイルへの symlink とディレクトリへの symlink の両方を挙げる形になりました。
  - Task 2 Step 2 と Task 3 Step 2 の「直す前に落ちる」という Expected は、今のコード（`c3c:1330` の `-T` なしの `mv`、`c3c:2822` の `printf >`）と合っています。読んで確かめただけで、実行はしていません。

**直っていない項目**

- なし。

### 判定

実装に渡せる。前回の Critical（C1）は、コマンド・試験・不変条件の文のすべてで直っています。前回の Important はありませんでした。
