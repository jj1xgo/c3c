### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

なし。次を照らし合わせて確かめました（確認済み）。

- 目的ごとの担保: 目的は「`:` で止まる」「`$`・引用符で止まる」「改行で止まる」「Minor 4 件」「Claude M1 の注記」「README」の 6 つです。順に、Task 1 Step 3 の判定関数と守り・`launcher_sandbox_init` への配線、`test_safe_chars_reject`、Step 1 の試験 3 種、Step 3 の注記、Step 5 が受け持っています。設計の「直すこと」1〜6 にも欠けはありません。
- 試験の件数: 今は `TmpRootFunctionsTests` 8 件と `TmpRootGuardWiringTests` 3 件です。計画で +2・+2・+3 になり、計 18 件で Step 2/4 の Expected と合います。3 つの `setUp` はどれも `launcher_tmp_safe_chars` を取り出すので、f00c9a3 では 18 件すべてが `setUp` の `self.fail` で FAIL になります（`failureException` なので ERROR ではなく FAIL）。
- 変異 1〜7 と赤になる試験の対応:
  - 1 は `test_unsafe_chars_stop_before_any_test` が `calls` を空でないと検出します。
  - 2 は `SandboxInitFailureTests.test_unsafe_chars` が `after` が出ることで検出します。
  - 3 は、`launcher_calls()` が `return` の行を拾わないので、期待の並びが変わらず不一致になります。
  - 4 は init 側の 2 つの試験が `t` が空でないことで検出します。
  - 5 は守り側の 3 つの試験が置き場の残りで検出します。
  - 6 は `結果: PASS=0  FAIL=1\n` の照合で検出します。
  - 7 は `test_safe_chars_reject` で検出します。
- 変異の文の当て先: 変異 4・5・6 が指す文は、今の `test-build.sh:846, 850, 869` と、計画の Step 3 の形に実際にあります。
- 守りの順: 守りは `rmdir -- "$raw"` の後で判定します（`test-build.sh:842-847`）。そのため、文字の枝で止まっても置き場は残らず、`assertEqual(list(target.iterdir()), [])` は成り立ちます。
- 埋め込みの形: 許す記号 `+ @ % , ~ =` が、`printf` の書式の位置、引用なしの展開、BRE の否定照合で害にならないかを grep で見ました。書式の位置に置き場のパスを入れる `printf` はありません。生成スクリプト 4 つ（`:885, 944, 2225, 3232`）は、どれもパスを二重引用の中で使っています。`:2239` の `! grep -q '^PATH=$evil'` は、BRE では `+` などが文字どおりで、偽の緑の向きには崩れません。

#### Important（直すべき）

なし。

#### Minor（直せばよい）

- **M1**（Task 1 Step 3 の守りの枝、Task 2 Step 1 の変異 1）
  - 問題: 守りに足す枝のコードの形が示されていません。示されているのはログの文と `FAIL`・`return 1` だけです。一方で変異 1 は `if ! launcher_tmp_safe_chars "$dir"; then` という行がある前提です。実装者が `launcher_tmp_safe_chars "$dir" || { …; }` の形で書くと、変異 1 の置き換え先が無くなります。
  - 直し方: `launcher_sandbox_init` と同じように、枝の 4〜5 行を逐語で示してください。
  - 根拠: 確認済み（計画の本文）。

- **M2**（Task 1 Step 1 `test_safe_chars_reject`、Review Focus 3）
  - 問題: `LC_ALL=C.UTF-8` が機械に無いと、bash は警告を出して C ロケールのまま動きます。C でも `é` は 2 バイトとして外れるので、試験は緑のままです。その場合、「UTF-8 のロケールで ASCII でない文字を英字として通さない」ことは実際には確かめられていません。
  - 直し方: その subTest で `result.stderr` が空であることも確かめてください。
  - 根拠: 推測（CI の runner に C.UTF-8 があるかは見ていません）。

- **M3**（`test_safe_chars_reject` の入力）
  - 問題: UTF-8 として不正なバイト（例: `'/tmp/\udcff'`。surrogateescape で `\xff` として渡ります）が入っていません。bash は不正な多バイト列のときバイト単位の照合に切り替わると理解しており、外れるはずです。ただし、この試験の範囲では確かめられていません。
  - 直し方: 入力に 1 件足してください。
  - 根拠: 推測。

- **M4**（設計「直すこと」2 の「ログの行が崩れない形にする」）
  - 問題: `printf '%q'` を外しても赤になる試験・変異がありません。入口の守りの文字の枝を通る試験は `c3c:x` の 1 件だけで、`%q` の有無で出力が変わりません。
  - 直し方: 次のどちらかにしてください。
    - 実体に改行を含むディレクトリへの symlink で守りを走らせ、ログの `[FAIL]` の行に `$'` が出ることを確かめる試験を 1 件足す。
    - 確かめないと計画に書く。
  - 根拠: 確認済み（計画の試験一覧）。

- **M5**（Task 2 Step 2 の PR 本文、Step 3 の handover）
  - 問題: Sol M3 の扱いが PR 本文にも handover にもありません。Sol M3 は前の計画への指摘で、コロンの symlink の走行を Expected に入れるよう求めたものです。今回の実走 4 で実質的に満たしています。同じく、Astra I3 の照合の書き換えはしない方針（入口で改行を断るので要らない）も、PR 本文の扱いとして書かれていません。
  - 直し方: 「レビュー」か「未対応の Minor」に、Sol M3 を実走 4 で対応したこと、Astra I3 は入口で断る形で対応し照合は書き換えないことを 1 行ずつ足してください。handover の Sol の確認限定巡の対象にも Sol M3 を入れてください。
  - 根拠: 確認済み（codex-sol.md の M3、計画 Step 2/3 の本文）。

- **M6**（試験と実走の範囲）
  - 問題: 許す記号（`+ @ % , ~ =`）を含む実体のパスで `--launcher-only` を通しで走らせる確かめがありません。c3c が、その記号を含む HOME やマウント元を独自に拒めば偽の赤になります。偽の緑の向きではないので害は小さいです。
  - 直し方: Task 2 Step 1 に、例えば `<scratchpad>/a+b@c` への symlink の実走を 1 つ足すか、確かめない旨を書いてください。
  - 根拠: 推測（c3c 側の文字の制限は網羅して読んでいません）。

- **M7**（`test_fixed_mount_stops_before_any_test`）
  - 問題: この試験には `'結果: PASS=0  FAIL=1'`（末尾の改行なし）の照合が残り、固定のマウント先の枝が `FAIL=10` を数えても緑のままです。今回、ほかの 2 つの試験は集計行の全体で照合するよう直しています。
  - 直し方: 同じ形（末尾 `\n`）に揃えてください（任意）。
  - 根拠: 確認済み（`tests/test_test_build_tmp_root.py:135`）。

#### プロセス規則との整合（問題なしの確認）

- REQUIRED SUB-SKILL の指定（確認済み）:
  - 計画の先頭に `For agentic workers` があります。
  - TDD は Global Constraints で Task 1 の前に指定されています。
  - Task 1 は receiving-code-review（レビューの指摘を反映する Task）です。
  - Task 2 は verification-before-completion（完了の報告の前）です。
  - 既存の PR への push だけで、PR の作成や取り込みが無いので、finishing-a-development-branch は不要です。
  - Task 2 Step 1 は「戻してから止まる」なので、systematic-debugging は不要です。
- 次の点はグローバル指示と `.claude/AGENTS.md` に合っています。
  - push の前に jj1xgo に確かめる。
  - 同じ commit で README を更新する。
  - `./lint.sh` の扱い。
  - 確認限定巡の順（Sol → Astra）と、Claude 側が前回見なかった範囲を全文読むこと。
  - 判定とマージを作成に関わっていない対話セッションに渡すこと。
- 区分「通常」・推奨「Sonnet」: 変更は試験のスクリプト・試験・README だけで、止める条件を締める向きです。判定順の 1〜5 にも Opus を推す条件にも当たりません。妥当と考えます。

### 判定

**実装に渡せる**。目的ごとの担保、試験の件数、7 つの変異が赤になる経路を、今のコードと突き合わせて食い違いが無いことを確かめました。Minor（特に M1 の逐語化と M5 の PR 本文の扱い）は、反映すれば実装者が迷う余地がさらに減ります。

### 見なかったこと

- コマンドの実行は一切していません。次の点は、試作の報告と読み合わせで判断しました。
  - bash の `printf '%q'` が `:` をエスケープしないこと（`'c3c:x'` の照合が通る前提）
  - 各ロケールでの `[[ != *[!…]* ]]` の挙動
  - `PASS=806` の件数
  - shellcheck・ruff の結果
- `--launcher-only` の入口から守りまでの間に走る処理（実走 4 の `PASS=0  FAIL=1` の前提）は読んでいません。
- 前の設計・前の計画の全文と、その計画レビューの記録は読んでいません（Astra M3 の参照だけ確認）。
- `docs/development-invariants.md`、handover、superpowers の各 SKILL.md の本文は読んでいません。スキルの対応は `~/.agents/AGENTS.md` の表で判定しました。
- c3c 本体が HOME やマウント元のパスに課す文字の制限は網羅して読んでいません（M6 は推測です）。
