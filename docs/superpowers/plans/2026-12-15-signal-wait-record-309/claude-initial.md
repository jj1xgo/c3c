## 計画レビュー（#309 の計画）

### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

なし。次のことを確かめたうえでの判断です。

- 3 か所（`clean_project()`、`write_claude_project_record()`、`write_mcp_approval_record()`）は、どれも `prepare_launch_identity()`（c3c:3738）より前に呼ばれます。呼び出しは c3c:3611・3673・3731 で、ほかからは呼ばれません。その時点で本体に HUP・TERM の trap はありません。EXIT の trap は c3c:1474 で外れています。
- 書き換えに失敗した経路は、戻しの後に `return 1` か `exit 1` で止まります。戻し忘れても実害はありません。
- `rc` は冒頭の `export -n` の一覧に既にあります。`tests/test_c3c_internal_names.py` の読み取りでは、`(( rc == 0 ))` と `(( rc != 0 ))` は代入と数えません（`ARITH_ASSIGNMENT` が `==`・`!=` を除く）。新しい名前は増えません。

ここまで確認済みです。

#### Important（直すべき）

**I1. 不変条件の SIGKILL の限界が、計画どおりに進めると書かれない**
- 該当: Task 1 Step 5 の「不変条件 29 行目: … SIGKILL の限界を残す」、Task 2 Step 5 の「不変条件 26・28 行目」、Verification の「SIGKILL の限界が残っていること」。
- 問題: `docs/development-invariants.md` には SIGKILL の文が 1 つもありません（grep で 0 件）。README の 186・549 行目にもありません。「残す」ものが無いので、文字どおり読むと何も書かずに終わります。Task 2 の 26・28 行目には SIGKILL の指示そのものがありません。設計の「注釈と文書」は、26・28・29 の 3 行に「SIGKILL では今までどおり書き換えが後に残りうる」を限界として書くと決めています。
- 直し方:
  - Task 1 Step 5 の「残す」を「足す」に直す。
  - Task 2 Step 5 の 26・28 行目にも、SIGKILL の限界を足す指示を書く。
  - Verification を「README（186・549）と不変条件（26・28・29）に SIGKILL の限界があること」にする。
- 根拠: 確認済み。

#### Minor（直せばよい）

**M1. Task 1 の commit の時点で、文書と実装がずれる**
- 該当: Task 1 Step 5（不変条件 29 行目の差し替え）と Task 2 Step 5（README 906）。
- 問題 1: 29 行目の「（既知の限界。#301 の承認の記録も同じ形。#309）」を Task 1 で消します。承認の記録はまだ直っていません。26・28 行目と README 549 行目はこの限界を書いていないので、Task 1 の commit では承認の記録の限界がどこにも書かれていない状態になります。
- 問題 2: README 906 行目の `LedgerCleanSignalTests` の説明も、Task 2 まで古いままです。
- 直し方: Task 1 では 29 行目の台帳の分だけを直し、承認の記録の分は Task 2 で消すと書く。906 行目の `LedgerCleanSignalTests` の分は Task 1 で直す。
- 根拠: 確認済み。PR 全体として最後は揃うので Minor にしました。

**M2. 試験の記述が書きかけで、置き場所も決まっていない**
- `test_hup_term_restored_after_ledger_rewrite`: 例のコードで `wrapper_dir` を定義していません。包みの作り方と、TERM を無視しているときの skip は注釈だけです。
- Task 2 の見張り 2 つ: 置くクラスが決まっていません。`use_mcp()` は `ApprovalStoreSymlinkTests` にあり（tests/test_claude_project_launch.py:614）、`test_mcp_record_write_survives_group_signal` も同じクラスです（:712）。MCP の見張りはそこに置く必要があります。
- Task 2 の見張りに、TERM を無視しているときの skip が書かれていません。Review Focus の「Task 1・2 の試験に入れる」だけが手がかりです。
- 「out は呼ぶたびに空にする」は Task 1 の段落にしか書かれていません。Task 2 の `assert_record_survives_group_signal` で `record_launcher_alive_at_mv` を subTest ごとに呼ぶことが読み取りにくく、ループの外で 1 回だけ呼ぶと `['alive', 'alive', …']` で落ちます。
- 直し方: クラス名、skip、呼ぶ位置（subTest の中）を、それぞれの Step に書く。
- 根拠: 確認済み。

**M3. MCP の見張りで `approve_claude()` を呼ぶ必要がない**
- 該当: Task 2 Step 1 の「Claude の記録を先に `approve_claude()` で置き、MCP の書き込みだけが起きる形にする」。
- `use_mcp()` は `claude_preflight` を count=0 にします（:618）。そのため `check_claude_project_approval()` は記録を書かずに返り（c3c:1485）、Claude の記録は元々書かれません。
- 「記録のファイルがあるときだけ」の条件も実質的に効いていません。`od` を呼ぶのは `choose_main_run_name()`（c3c:681）だけで、どの書き込みよりも後です。
- 害は無いので、消すか「念のため」と理由を添える程度で足ります。
- 根拠: 確認済み。

**M4. HUP 2 回の subTest が、確かめたいことを確かめていない**
- 該当: Task 1 Step 1 の `('HUP', 2)` と、Review Focus の「c3c でも … 見る」。
- 問題: 偽の `mktemp` が `kill` を続けて 2 回送ると、本体が子を待っている間に 2 つとも保留になり、1 つにまとまります。「trap の中で先に無視にしてから exit する」部分（exit の途中に届く 2 発目）は通りません。
- 直し方: 注釈を「待っている間に 2 回届いても止まらない」程度に弱める。2 発目の扱いは、設計の模型で確かめた事実として書く。
- 根拠: 推測（bash の保留の扱いからの推論）。

**M5. Step 2 の Expected と違う結果が出たときの扱いが書かれていない**
- 例: 直す前に `alive` が出る、見張りが直す前に落ちる。
- 直し方: 止まって承認者に報告するか、その場で調べるかを決めて書く。その場で調べるなら、その Step の先頭に `**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging` を書く（グローバル指示の表の「計画に書く場面」）。

**M6. REQUIRED SUB-SKILL の置き場所**
- 該当: Task 3 の先頭の「verification-before-completion → finishing-a-development-branch（Step 5 の前）」。
- 問題: 表の「計画に書く場面」は「PR 作成の直前の Step」です。Task の先頭に置くと、Step 3 の直しより前に呼ぶと読めます。
- 直し方: Step 5 の先頭へ移す。finishing では「push して PR を作る」選択肢を名前で選ぶ旨を足す。

**M7. タグを提案するかどうかの判断が無い**
- HUP・TERM で止まるときの終わり方が、信号で死ぬ形から exit 129・143 に変わります。root `AGENTS.md` の「バージョン管理」に照らして、提案するかしないかとその理由を 1 行書く（例: PATCH 相当で、マージの後に提案する）。

**M8. 細かい点**
- Verification の 3 項目めに、確かめるコマンドがありません（例: `grep -n '既知の限界' README.md docs/development-invariants.md` で #309 の文が無いこと）。
- Task 3 Step 3 の、レビューの指摘の直しをどう commit するか（メッセージの形）が書かれていません。
- 「区分」「推奨実装」の行が「## 計画レビューの記録」の見出しの下にあり、レビューの記録と混ざります。別の見出しにするか、記録の節の前へ移す。

### 確かめた入力（観点 6）

次の入力では、計画どおりに実装しても目的を外す反例は見つかりませんでした（どれも推測で、実行はしていません）。

- **defer と fork の間に届く信号**: trap がすぐ走って 129・143 で止まります。書き換えは始まっておらず、遅れて来る `mv` もありません。
- **restore の最中・直後に届く信号**: 書き換えは済んでいて、trap か既定の処理で止まります。
- **`write_*` の subshell が `trap ''` に入る前（`mkdir`・`state_dir_enter` の間）**: subshell は親の trap を受け継がず既定で死に、一時ファイルはまだありません。親は 129・143 で止まります。
- **`mv` の失敗と HUP が重なる**: 親の ERROR の文は出ず 129 になります。記録は元のままで、一時ファイルは EXIT の trap が消します。
- **HUP 2 回、HUP と TERM の同着**: 同着では番号の小さい HUP の trap が先に走ります（tests/test_c3c_launch.py:2198 の注釈と同じ）。
- **`nohup` の下（HUP を無視して起動）**: trap も `trap -` も効かず rc 0 で、`set -e` でも止まらない見込みです。
- **INT**: 振る舞いは変わりません。
- **台帳が無い `--clean`**: `if [[ -f ]]` で書き換えに入らず、trap も掛けません。
- **偽の `mv` の照合**: `match_dest` は、既存の偽の `mktemp` が同じ文字列で当たっているので一致します。`match_cwd` は、Claude の記録が `*/claude-project`、MCP の記録が `*/mcp-approvals` で、互いに当たりません。

### 判定

**修正後に渡せる。** 仕組み（trap の掛け方と戻し方、終了コード、試験で生死を見る方法）は目的を満たします。ただし I1 のままだと、設計が決めた不変条件の SIGKILL の限界が書かれずに終わるので、I1 と M1・M2 を直してから実装に渡すのがよいです。

### 見なかったこと

- コマンドを 1 つも実行できていません（Bash を使えない設定）。Step 2・4 の Expected、`./lint.sh`、`./test-build.sh --launcher-only` は、読んだうえでの推測です。
- bash が前面の子の終わりを待ってから trap を走らせる振る舞いと、ハード無視の信号への `trap` の rc は、設計の実測（bash 5.3.15）と bash の動きの知識に頼っています。CI（ubuntu-24.04 の bash 5.2 系）での挙動は確かめていません。
- Issue #309・#305・#301・#306 の本文。
- plan-review、claude-review、codex-review、review-data の各 SKILL.md と、superpowers の各 SKILL.md の本文（description は一覧の 1 行だけ読みました）。
- 設計の実測に使った模型（scratchpad）、handover。
