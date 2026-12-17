## 確認限定巡の結果（#288 の計画、前回の I1）

前回の Critical・Important は I1 の 1 件だけで、直っています。

### 直った項目

- **I1（入れ子の `$( )` と空の引数で、`root` がカレントディレクトリになりうる）**: 前回挙げた 3 つの直し方が、すべて入っています。
  - **(a) 空の引数を断る**: `launcher_physical_dir` は空の引数で rc 1 を返します。加えて、出す前に `/` で始まることを確かめ、失敗したときは stdout に何も出しません（Task 1 の Interfaces、52 行目）。空の文字列を渡す試験 `test_physical_dir_fails_for_empty` も足されています（70 行目）。
  - **(b) 入れ子にしない書き方**: Task 2 Step 2（132 行目）に書き方が明記されました。
    - `mktemp -d` の値をローカル変数 `raw` に取って rc を見ます。成功したら `launcher_physical_dir "$raw"` の rc を別に見ます。
    - どちらかが失敗したら `raw` を `rmdir` し、FAIL を数え、`bin`・`home`・`proj` を作る前に `finish_by_result` で終えます。
    - Global Constraints（25 行目）にも「`$( )` を入れ子にして失敗を隠さない（各コマンドの rc を別々に見る）」とあります。
  - **(c) 頭の判定も rc を分けて見る**: `run_launcher_tests` の頭の判定は `launcher_tmp_root_guard` という関数に分けられました。`mktemp -d` と `launcher_physical_dir` の rc を別々に見ます（54 行目）。仮の置き場を作れないとき止まることは、`test_unmakeable_tmp_stops` で確かめます（74 行目）。

### 直っていない項目

なし。

### 判定

**実装に渡せる**。
