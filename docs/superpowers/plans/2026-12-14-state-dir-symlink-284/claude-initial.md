### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

**C1. 記録のファイルがディレクトリへの symlink のとき、`mv -f` がリンク先のディレクトリへ一時ファイルを移す**
- 該当箇所: Task 2 Step 3（`mv -f -- "$tmp" "./$PROJECT_NAME.json"`）、Task 3 Interfaces（`mv -f -- "$tmp" "./$PROJECT_NAME"`）、Task 4 Step 1（「記録のファイルが symlink でもリンク先を書かない」）、Review Focus 1
- 問題: GNU の `mv` は `-T` を付けないと、最後の引数が既存のディレクトリに解決されるとき（ディレクトリへの symlink も含む）、そのディレクトリの中へ移します。たとえば `mcp-approvals/<PROJECT_NAME>` を外のディレクトリ `D` への symlink にしておくと、承認したときに `./.tmp.XXXXXX` が `D/.tmp.XXXXXX`（600、中身は hash）として外に作られます。rc は 0 なので起動も続きます。Claude の記録（`claude-project/<名前>.json` → 外のディレクトリ）でも同じで、こちらは今の main にもある穴です。Goal の「作成・書き込みが記録のファイルの symlink を辿って外に効かない」と、Task 4 で不変条件に書く文が偽になります。記録の位置が実体のディレクトリのときも、一時ファイルがその中へ移って rc 0 で進みます。Review Focus 1 と `test_mcp_record_leaf_symlink_is_replaced_not_followed` は、ファイルへの symlink しか見ていません。
- 直し方:
  - 2 か所の `mv` を `mv -f -T --` にします（c3c はすでに `mv -T` を案内に使っていて、ホストは GNU が前提です）。
  - Task 2 と Task 3 に、記録の位置を外のディレクトリへの symlink にする試験を足します。期待は、承認が通り（rc 0）、記録が通常のファイルになり、`outside_tree(外)` が変わらないことです。`outside_tree` は `rglob('*')` で隠しファイルも数えるので、外にできた `.tmp.*` を検出できます。
  - Task 4 Step 1 の不変条件にも「`mv -T`（`-T` を外さない）」と書きます。
  - 承認済みの設計の「`mv` で置き換えるのでファイル自体の symlink は辿らない」という意図を実際に満たすための直しで、決定事項は変わりません。
- 根拠: 推測です。GNU coreutils の `mv` の文書にある挙動（`-T`/`--no-target-directory` が無ければ、DEST がディレクトリなら中へ移す）によるもので、実行では確かめていません。`c3c:1330` が `-T` なしであることは確認済みです。

#### Important（直すべき）

なし。確認した内容は次のとおりです。
- Task 2・3 の試験が今の実装で落ちる理由と、直した後に通る理由をコードで追いました。
  - `check_mcp_approval` が Claude のゲートより先に走るので、MCP の試験で TTY に送る答えは MCP の確認だけが読みます。
  - `record_project_in_ledger` が先に `CC_STATE_DIR` を作ります。
  - `stat -c` は既定で symlink を辿らないので、壊れた symlink も rc 1 になります。
  - fake `mv` を cwd で判定する形は、ほかの `mv`（台帳）に当たりません。
- `test_clean_does_not_follow_claude_store_symlink` の `mcp-approvals` の subTest は、Task 2 の時点で MCP の記録をまだ絶対パスで消しますが、外には `<PROJECT_NAME>` が無いので、外の木は変わりません。
- `identity_rc` を使っているのは `clean_project()` だけです。
- `PROJECT_NAME` の形（末尾が 16 進 8 桁）なので、`rm -rf ./<名前>` が `claude-project` や `codex` と同じ名前になることはありません。

#### Minor（直せばよい）

**M1. 「失敗する試験を確かめる」段で、期待と違ったときの扱いが書かれていない**
- 該当箇所: Task 2 Step 2、Task 3 Step 2
- 問題: 期待どおり FAIL しないとき（PASS する、別の理由で落ちる）にどうするかがありません。また Task 3 の MCP の試験は `jq` が無いと skip するので、赤を確かめられないまま緑へ進めてしまいます。
- 直し方: 「期待と違えば先へ進まず原因を調べる」と書き、その Step に `**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging` を付けます（止まって報告する形にするなら付けません）。あわせて「skip が出たら `not run` として止める」と書きます。
- 根拠: 確認済みです（`use_mcp` の `skipTest`）。

**M2. 途中の段で止めるときの MCP 側の文が曖昧**
- 該当箇所: Task 3 Interfaces の「途中の段のときは、それと分かる文を前に出す」
- 問題: 試験は `assertIn('symlink', result.stderr)` で見ています。文言を実装者に任せると、`symlink` を含まない文を書いて赤になりえます。
- 直し方: Task 2 Step 3 と同じく、「置き場の途中（mcp-approvals）が symlink かディレクトリでない」を含む文、と指定します。
- 根拠: 確認済みです。

**M3. Review Focus 3 の説明が実際の経路と合わない**
- 該当箇所: Review Focus 3
- 問題: 承認を書くより前に、`record_project_in_ledger()`（`c3c:631`）が必ず `CC_STATE_DIR` を作ります。このため、挙げた試験が確かめているのは「`mcp-approvals` がまだ無い初回」で、「state ディレクトリがまだ無い」場合ではありません。
- 直し方: 文を「`mcp-approvals`・`claude-project` がまだ無い初回」に直します。
- 根拠: 確認済みです。

**M4. PR 本文の署名が抜けている**
- 該当箇所: Task 5 Step 3
- 問題: グローバル指示「全般」は、ユーザー所有のリポジトリへの PR 本文の末尾に `— <実際のモデル名> (c3c)` の署名を求めていますが、Step に書かれていません。
- 直し方: Step 3 に「PR 本文の末尾に、実効モデルを確かめてから署名する」を足します。
- 根拠: 確認済みです（~/.agents/AGENTS.md）。

**M5. Claude の記録の書き込み失敗の試験と、MCP の `fail_mv_in` が二重に書かれる**
- 該当箇所: Task 2 Step 4、Task 3 の `fail_mv_in`
- 問題: 同じ fake `mv` を 2 か所で書くことになります。
- 直し方: 任意です。Task 2 Step 4 でも `fail_mv_in` と同じ形の補助を使えば揃います（クラスが違うので、補助を `ClaudeProjectLaunchCase` に置く必要があります）。
- 根拠: 確認済みです。

### 判定

修正後に渡せる。共通の入り方（`state_dir_enter()`）、途中の段の扱い、清掃の扱いは目的を満たす作りになっていて、試験の赤と緑の筋もコードと合っています。ただ、C1（記録の位置がディレクトリへの symlink のとき、`mv` が外へ書く）が残っていると Goal と不変条件の文が偽になるので、`mv -T` とその試験を足してから渡すべきです。

区分（境界）と推奨実装（Opus。セキュリティ境界の変更で、Sonnet と Codex を選ばない理由も書かれている）は妥当です。REQUIRED SUB-SKILL の指定（計画の先頭、Global Constraints の TDD、Task 5 の receiving-code-review・verification-before-completion・finishing-a-development-branch）にも、M1 のほかは漏れも誤りもありません。

### 見なかったこと

- コマンドは一切実行していません（`./lint.sh`、unittest、`git status`/`log`、計画の `grep`）。計画の検証コマンドの Expected は、すべて読んだうえでの推測です。C1 の `mv` の挙動も実行では確かめていません。
- `tests/test_c3c_internal_names.py` と `lint.sh` の中身は読んでいません（`export -n` の一覧の判定の細部）。
- `~/.agents/skills/` の codex-review・claude-review・review-data・plan-review の SKILL.md は読んでいません（Task 5 Step 1 の起動の細部）。
- README と SECURITY-CLAIMS.md は、該当の行と段落（534・548・905・915 行目、SECURITY-CLAIMS の 114–115 行目）だけを読みました。
- handover（`2026-12-14_002202_e7f4dd76.md`）は読んでいません。
