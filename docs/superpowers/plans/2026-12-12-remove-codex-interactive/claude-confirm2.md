I3 と I6 はどちらも直っていました。判定は「実装に渡せる」です。コマンドは実行しておらず、計画を読み、grep の対象ファイルを Grep で当たって確かめました。

### 直った項目

- **I3（Task 4 Step 6 の grep の Expected）**: 直りました。
  - grep の対象を launcher の試験 5 ファイルと `test-build.sh` に絞りました（計画 267 行）。`tests/test_codex_bwrap.py`・`tests/test_codex_launcher.py`・`tests/test_claude_project_audit.py` と、コンテナ側の試験は外すと明記されています。
  - 前回挙げた外の一致は、どれも対象から外れました。
    - `tests/test_codex_bwrap.py` のパスの部品
    - `tests/test_claude_project_audit.py` の `approve()`
    - Task 4 が足す `resolved({'CC_AGENT': 'codex'})`（`tests/test_codex_entrypoint.py` にある）
  - Expected は「一致が無い」ではなくなりました。Codex を起動する呼び出しの形を挙げ、それが `RemovedSyntaxTests` と同名ディレクトリの試験の外に残らないことを見る形です。それ以外の一致（パスの部品や `CheckMigrationInfoTests` の置き場の名前）は、何の一致かを報告すればよくなったので、字義どおりに満たせます。
  - `test-build.sh` で当たるのは `c3c" codex` の 1061 行と 1190 行だけで、どちらも同じ Step 5 で消す J と N8 です。
- **I6（Task 3 Step 2 の grep の Expected）**: 直りました。
  - grep の対象を launcher の試験 5 ファイルに絞りました（計画 187 行）。これで `run_entrypoint('claude', …)` の行（`tests/test_claude_project_entrypoint.py`、`tests/test_codex_entrypoint.py`）は当たらなくなりました。
  - Expected の「残ってよいもの」に「Codex を含む繰り返し」が足されました。
  - 絞った範囲での当たり方を Grep で確かめました。書き換えの後に残るのは、次の 2 種類だけになるはずです。
    - 解析の試験（`tests/test_c3c_launch.py:539, 560, 579, 631, 650`）
    - Codex を含む繰り返し（`tests/test_c3c_launch.py:1563`、`1753`）
  - `tests/test_codex_launch.py:905, 925` の `('claude', '--check')` は `HostPluginsTests` の中です。Task 2 で消えるので、Task 3 の時点では残りません。

### 直っていない項目

なし。

### 判定

**実装に渡せる**。前回直り切っていなかった 2 つの grep は、対象が launcher の試験に絞られ、Expected も字義どおりに満たせる形になりました。
