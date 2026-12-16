### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

なし。

#### Important（直すべき）

**I1. Task 3: `|| return 1` も試験で見分けられる。それなのに計画は「見分けられない」として、設計のゴール 2 を半分しか満たさない**
- 該当箇所: Task 3 Step 1 の `('fail', 'exit 1')`、Step 3 の変異の表の 2 行目（「両方 PASS」）、Step 3 の最後の段落（「`|| return 1` は試験で見分けられない」。PR 本文と #322 へのコメントにも書くとしている）。
- 何が問題か: 設計のゴール 2 は、2 つの判定のどちらについても「判定を外すと落ちる」ことを求めています。計画の `fail` の subTest は出力が空のまま `exit 1` するので、`|| return 1` を外しても `[[ … ]]` が止めます。そのため、計画は「`|| return 1` は見分けられない」と結論しています。しかし、偽の `dirname` が番兵の形で終わる出力をしてから失敗すれば、見分けられます。
  - 反例: 偽の `dirname` を `printf '.\n.\n'; exit 1` にする。
  - コマンド置換は末尾の改行だけを落とすので、`dir` は `.\n.`、終了状態は 1 になる。
  - `|| return 1` を外すと、`[[ ".\n." == ?*$'\n.' ]]` は真になり、`target="./../runner/c3c"` になる。cwd が `work/sub` なので、囮の `work/runner/c3c` に進む。つまりこの subTest は FAIL になる。
  - `[[ … ]]` の行だけを外したときは、`|| return 1` が止めるので PASS になる。
  - 結果として、`empty` の subTest が `[[ … ]]` に、この subTest が `|| return 1` に、それぞれ 1 対 1 で対応します。
- 直し方:
  - `fail` の action を `printf '.\n.\n'; exit 1` に替えるか、3 つ目の subTest（例 `('fail-after-output', "printf '.\\n.\\n'; exit 1")`）として足す。
  - 変異の表の 2 行目の Expected を「その subTest だけ FAIL（囮に進む）」に直す。
  - Step 3 の最後の段落の「見分けられない」という記述と、それを PR 本文・Issue に書く指示を消す。偽の主張を外に出さないためです。
- 根拠: 推測。`c3c:401-403` と bash のコマンド置換の規則を読んで追いました。実行はしていません。

**I2. Task 3 Step 3 の「作業ツリーが clean」は、計画の順序どおりでは必ず満たせない**
- 該当箇所: Task 3 の Files の「`git restore -- c3c` で戻す（作業ツリーが clean のときだけ）」、Step 3 の「作業ツリーが clean であることを `git status --porcelain` で確かめてから」と「2 つの後に `git status --porcelain` が空」。
- 何が問題か: Step 1 で `tests/test_c3c_launch.py` を変え、その commit は Step 4 です。そのため Step 3 の時点では、`git status --porcelain` に ` M tests/test_c3c_launch.py` が必ず出ます。文脈を持たない実装者は、ここで止まるか、条件を独自に解釈することになります。
- 直し方: 次のどちらかにする。
  - 確かめを `git status --porcelain -- c3c` が空であることに絞る。前後の両方とも同じにする。
  - Step 4 の commit を Step 3 の前に移す。
- 根拠: 確認済み。計画の Step の順を読みました。

#### Minor（直せばよい）

**M1. 想定外の結果になったときの扱いが、Task 1 Step 2 にしか書かれていない**
- 該当箇所: Task 2 Step 2・Step 4、Task 3 Step 2・Step 3、Task 1 Step 4。
- 何が問題か: 次の場合に、止まって報告するのか、その場で調べるのかが書かれていません。
  - Task 3 Step 2 が OK にならない。
  - 変異の結果が表と違う。
  - Task 2 Step 2 が FAIL にならない。
- 直し方: どちらにするかを書く。その場で調べるなら、該当 Step に `**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging` を付ける。
- 根拠: 確認済み。

**M2. Task 4 Step 1 の「未設定なら」は、コードの条件と少し違う**
- 何が問題か: `resolve_claude_config_base()` は `[[ -z "${CLAUDE_CONFIG_DIR:-}" ]]` で分けています（`c3c:1779`）。空文字を設定した場合も `HOME` をそのまま使い、検査をしません。
- 直し方: 「未設定か空なら `HOME` をそのまま基点にし」にする。既存の文書の表記に合わせて今のままにするなら、Step 1 の「書く前に確かめる」の対象に、空の場合も入れる。
- 根拠: 確認済み。

**M3. `%q` の期待の文字列は bash 5.3.15 でしか確かめておらず、CI の bash では見ていない**
- 何が問題か: CI は `ubuntu-24.04` で動きます（README「変更後の確認」）。この runner の bash は 5.2 系のはずです。`$'\E[31mx'`・`$'missing\n'`・`a\ b.json` は 5.2 でも同じ形だと考えますが、確かめていません。
- 直し方: Task 5 か PR 本文に、「CI の bash での `%q` の形は CI の結果で確かめる」と 1 行足す。
- 根拠: 推測（bash 5.2 の `ansic_quote` の記憶による。実行していません）。

### 判定

**修正後に渡せる。** I1 を直さないと、ゴール 2 の「判定を外すと落ちる」を片方の判定でしか満たしません。しかも、事実と違う主張が PR と Issue に出ます。I2 は Task 3 の手順をそのまま実行すると必ず詰まる箇所です。どちらも局所的な直しで済みます。

**問題なしとしたこと（読んで確かめた範囲）:**
- **Task 1**
  - 今の文と照らすと、Step 2 の Expected（3 つの subTest と `test_unreadable…` が FAIL、`missing-target.json` が PASS）は正しい。今は `readlink` が失敗すると「リンク先  を辿れません」と空白が 2 つになる。
  - 偽の `readlink` が `$2` で `.claude.json` を見分ける形は、ほかの `readlink` の呼び出し（`c3c:397`・`2260`・`2489`・`2530`・`3866`）に当たらない。
  - `guard_claude_json` は `guard_home_mounts` などの後（`c3c:3819`）にあり、試験の環境で届く。
- **Task 2**: `%q` の期待（`$'<root>/runner\n'`）は、`tempfile` の名前に使う文字（英小文字・数字・`_`）で崩れない。
- **変数名**: `link`・`shown` は一覧にすでにある（`c3c:63`・`68`）。`test_c3c_internal_names.py` は `printf -v` を代入として数え、一覧が代入と一致するかを見る。
- **Task 3**: `run_entry` は `bash <entry>` で起動するので、`$0` はリンクの絶対パスになり、偽の `dirname` の `$2` の照合が当たる。`empty` と `[[ … ]]` の変異の対応は計画のとおり。
- **Task 4**
  - 不変条件の 77 行目の「最初の文」の範囲は明確。
  - 置き換え後の文は `c3c:1775-1798` と合う。
  - README 614 行目の新しい文は、`--help`（`c3c:275`）と引数の誤り（exit 2）が `resolve_launcher_path` より前に終わる順と合う。
- **Task 5**
  - J2 は `ERROR`・`.claude.json`・`壊れた symlink` を行単位で照合するので、新しい文でも通る（`test-build.sh:959`・`971`）。
  - 集計の行は `結果: PASS=… FAIL=…`（`test-build.sh:46`）。
- **文の引用**: README と `docs/development-invariants.md` に、変える 2 つの文の引用は無い（grep で確認）。
- **スキルの指定**: 計画の先頭、TDD（Global Constraints）、verification-before-completion → finishing-a-development-branch の順、handover skill の存在（`~/.agents/skills/handover/SKILL.md`）。using-git-worktrees と receiving-code-review は、当たる Step が無い。
- **規則との整合**: push を確かめる位置、PR の署名、区分の「PR 前の正式なレビューなし」の記載。
- **区分と推奨実装**: 通常と Sonnet は妥当と判断。拒否の条件・権限・秘密・`~/.claude` に触れず、判定順の 1〜5 にも Opus を推す条件にも当たらないため。

**境界で試した入力（I1 以外）:**
- リンク先: 末尾の改行だけ、`'` を含む名前、`~` で始まる名前、ESC。どれも `%q` で 1 語になり、空白を前後に付けた `shown` の連結でも文は崩れない。
- `readlink` が失敗したとき: `shown=''` から「リンク先を辿れません」になる。
- `RUN_DIR` の末尾の改行: 番兵を外した後も残り、`%q` の対象になる。

### 見なかったこと

- コマンドの実行（`./lint.sh`、unittest、`test-build.sh`、`printf %q` の実際の出力）。書き込みとコマンド実行ができないため、上の検証はすべてコードを読んで追ったもの。
- Issue #322 の本文（GitHub を読めないため）。完了の条件は、設計と計画が引いた形（「判定を外すと落ちる」）で判断した。
- `lint.sh` の中身、`guard_fail` の `--check` モードでの出力の形。
- `test_c3c_launch.py` のうち、`LaunchCase` と `EntryResolutionTests` 以外のクラス（新しい試験と名前が衝突しないかは、grep の範囲でだけ確かめた）。
- vault の handover・台帳、`~/.agents/skills/plan-review` などの skill の本文。
