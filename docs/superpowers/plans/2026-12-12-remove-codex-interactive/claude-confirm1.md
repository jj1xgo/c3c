確認限定巡の結果、I1・I2・I4・I5 は直っていました。I3 と I6 は、一覧や対象ファイルの直しは入っていますが、新しく足した grep の Expected がそのままでは満たせず、そこだけ直り切っていません。判定は「修正後に渡せる」です。コマンドは実行しておらず、計画とファイルを読んで、grep の対象を Grep で数えただけです。

### 直った項目

- **I1（記憶を外す前に、引数なしで起動していた）**: Task の順を入れ替え、記憶を外すのが Task 1、`CODEX_HOST_PLUGINS` が Task 2 になりました。Task 2 の試験は、引数なしの起動が Claude になった後で走ります。`test_plugins_override_is_never_passed` には「本起動がちょうど 1 回」が足されました（計画 154 行）。Step 2 の「今も通る」も、この順序なら成り立ちます。
- **I2（記憶を前提にした試験の抜け）**: Task 1 Step 4 に 3 つとも入りました（計画 112〜115 行）。
  - `ParserTests` の `no memory no tty` の行
  - `GitIdentityThroughLauncherTests`（消す）
  - `tests/test_c3c_config.py` の `tty=True, answer='1'` と `pref_dir` の部分

  `tests/test_c3c_config.py` は Files にも入りました。Step 5 に `pref_dir|…|set_pref|…|\[1/2\]` の grep があり、Task 4 の一覧からも `GitIdentityThroughLauncherTests` が外れています。
- **I4（`codex_dir_is_state`）**: Task 4 Step 5 に「`approve_codex()` を外して Claude で起動し、`CODEX_DIR` の部分試験を残す」と明記されました（計画 249 行）。Global Constraints の残すものにも `RW_MOUNT_SOURCE_KEYS` の `CODEX_DIR` が入りました（31 行）。
- **I5（`EntrypointCase` の固定パスと Codex の部分試験）**: Task 5 Step 1 の後の段落に、次がそろいました（計画 293〜295 行）。
  - setUp の固定パスの一覧から Codex 専用のもの（`cd -- /workspace` を含む）を外すこと
  - `codex_calls` と `approve_from_preflight()` を消し、代わりの確認を何にするか
  - `ProjectDirEnvTests` を Claude の部分試験だけにすること
  - `test_codex_requires_valid_mode_and_read_only_enum` を消すこと

  Step 5 の grep にも `codex_calls|approve_from_preflight` が足されています。

### 直っていない項目（一部）

- **I3（Codex を起動する試験の抜け）**: 一覧、「試験の扱いの規則」（37〜42 行）、Step 6 の grep の追加は入りました。ただ、Step 6 の 2 つ目の grep の Expected「`RemovedSyntaxTests` と同名ディレクトリの試験だけ」は、そのままでは満たせません。
  - Codex の対話起動と関係なく、残るものに当たります。確認済みです。
    - `tests/test_codex_bwrap.py:87,93,111,178`（`'codex'` のパス。Global Constraints が残すとしたファイル）
    - `tests/test_codex_launcher.py:48`
    - `tests/test_claude_project_audit.py:279,288,310`（Claude の `approve()`）
    - Task 5 で扱う `tests/test_codex_entrypoint.py` の Codex の行
  - 同じ Task 4 Step 5 が足す試験の行にも当たります。
    - `resolved({'CC_AGENT': 'codex'})`: 計画の 255 行にそのまま書かれているので確認済みです。
    - `CheckMigrationInfoTests` の `mcp-approvals/codex`: 書き方次第で当たるので推測です。
  - 直し方は 2 つのどちらかです。
    - grep の対象を launcher の試験のファイル（`tests/test_c3c_launch.py`、`tests/test_launch_preflight.py`、`tests/test_claude_project_launch.py`、`tests/test_c3c_config.py`、`tests/test_project_images.py`）と `test-build.sh` に絞る。
    - または、残ってよい種類（上の残すファイル、Task 5 で扱う entrypoint の試験、Task 4 が足す 2 つ）を Expected に足す。
- **I6（`tests/test_project_images.py` と Task 3 の grep）**: Files への追加と grep を広げたことで、`run_launcher('claude', *extra, …)` と `'claude', '-b'` は拾えるようになりました。ただ、広げた grep `\('claude',|\['claude',` は `tests` 全体が対象です。そのため、Task 3 で触れてはいけない行にも当たり、Expected「残るのは解析を確かめる試験だけ」が成り立ちません。
  - 当たる行は次のとおりで、どれも確認済みです。
    - `run_entrypoint('claude', …)`: コンテナ側の `CC_AGENT` を渡すもので、launcher の起動ではありません。`tests/test_claude_project_entrypoint.py` に 11 行、`tests/test_codex_entrypoint.py` に 188〜207 行など。
    - Codex を含む繰り返し `for agent in ('claude', 'codex')`: `tests/test_c3c_launch.py:1563`、`tests/test_codex_entrypoint.py:231` ほか。
  - Expected に合わせようとして `run_entrypoint` から `'claude'` を落とすと、`CC_AGENT` を渡さない試験に変わってしまいます。
  - 直し方は、I3 と同じく grep の対象を launcher の試験のファイルに絞ることです。

### 判定

**修正後に渡せる**。I3 と I6 の残りは、どちらも grep の Expected の範囲の書き方だけです。Task 3 Step 2 と Task 4 Step 6 の 2 か所を、対象を launcher の試験に絞る形に直せば、そのまま実装に渡せます。
