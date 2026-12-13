レビューが終わったので、結果をまとめます。

### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

なし。次の点を確かめたうえでの判断です。
- 計画の Step 3 で `set +a` と `export -n SHELLOPTS` を置く位置（`c3c:7` の直後）は、`{` の中で最初の代入（`c3c:13`）より前に当たります。
- c3c に `set -a` はありません（grep で確認）。
- 2 回目の `export -n` は計画の指定どおり `choose_main_run_name()` の末尾にあります。
- 試験の 4 点は実物と合っています。
  - 偽の podman の記録のキーの並び（`tests/test_c3c_launch.py:56-58`）
  - `run_entry` が `bash <c3c>` で起動し、`self.env` に `SHELLOPTS`・`name` が無いこと
  - `image_id` を与えたときに、`--bypass` なしでも `C3C_IMAGE_REF` に ID が入ること（`RunImagePinTests:1410-1414`）
  - `env` を辞書ごと比べる既存の試験が無いこと
- 不変条件の文書で置き換える文字列は、`docs/development-invariants.md:47` に原文どおりあります。

#### Important（直すべき）

**I1. README が #282 の変更に求める実機の確認が、計画に無い（確認済み）**
- 該当箇所: Task 1 Step 6 の「README『変更後の確認』の `c3c` 入口と #282 の行が求める試験」と、Task 2。
- 問題: この変更は `choose_main_run_name()` を直すので、README:889 の「本起動のコンテナ名と後始末（#282）を変えた場合」に当たります。この行は `--launcher-only` に加えて、次の実機の確認を求めています。
  - 同じプロジェクトを 2 つの端末で起動し、一方の端末を閉じる。
  - `podman ps -a` で、閉じた側だけが消えたことを確かめる。
  - もう一方は `/exit` で終了コード 0 になることを確かめる。

  計画は同じ行を `--launcher-only` の根拠に使っていますが、実機の部分は実行するとも `not run` にするとも書いていません。root `AGENTS.md` は、当てはまる検証を実行するか、理由を付けて `not run` と書くことを求めています。
- 直し方（どちらか）:
  - Task 2 に、普段の起動（allexport なし）での 2 端末の確認を足す。片方を `env SHELLOPTS=allexport` で起動すると、Task 2 の今の確認も兼ねられます。
  - 「名前と後始末の動きは変えていない」という理由を付けて、Task 3 Step 1 で `not run` にすると明記する。

  前者をお勧めします。M2 の基準も同時に得られるためです。

#### Minor（直せばよい）

**M1. Step 2 の「`C3C_IMAGE_REF` の確認で落ちたとき」は、Step 2 では起きない（確認済み）**
- 試験は `leaks` の `assertEqual` を先に評価します。直す前の c3c では、すべての呼び出しで `SHELLOPTS` が漏れるため、そこで止まり、`C3C_IMAGE_REF` の行には届きません。
- 直し方: この扱いを Step 4 に移す。「6 件とも ok」でないときの扱いとして、`C3C_IMAGE_REF` で落ちたら試験の与え方を直す、と書く。その場で原因を調べる Step にするなら、`**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging` を付ける。

**M2. Task 2 の Expected「普段は出ない ERROR・WARNING」に比べる基準が無い（確認済み）**
- 同じ `<worktree>/c3c` での普段の起動を取っていないので、何と比べるかが記憶頼みになります。例えばイメージの古さ（`guard_asset_drift()` の 30 日の WARNING）は、普段の起動でも出えます。
- 直し方: allexport なしの起動を先に 1 回行い、その stderr の ERROR・WARNING の行と比べる。I1 の 2 端末の確認で兼ねられます。

**M3. Task 1 Step 2 の「見込みと違う形なら承認者に報告」で止まると、作業が不要に止まりうる（推測）**
- RED の要件は、漏れで試験が落ちることです。`name` が出る呼び出しの細かい形は参考の情報です。ほかの関数（`pin_run_image()` の `local pair name …` など）の中の podman の呼び出しにも、`name` が出る可能性はあります。
- 直し方: 「`leaks` が空でなく、そのため FAIL するなら記録して先へ進み、報告に含める。`MAIN_RUN_CONTAINER_NAME` が漏れているときと、FAIL しないときだけ止まる」とする。

**M4. 消す行の行番号がずれている（確認済み）**
- Task 1 Files の「`choose_main_run_name()` の末尾〈628〜629 行目〉」は、実際には 629〜630 行目です（628 行目は `readonly`）。
- Step 3 にコード片があるので迷いにくいですが、合わせて直すとよいでしょう。

**M5. lint を走らせる時機が、計画の Global Constraints とずれている（確認済み）**
- Global Constraints と root `AGENTS.md` は、編集のたびに `./lint.sh` を求めています。ところが Task 1 では、Step 1・3・5 の編集の後に lint の Step が無く、Step 6 にまとめています。
- 直し方: Step 1・3・5 の末尾に `./lint.sh` を足すか、Step 6 にまとめる理由を書く。

**M6. 実装者の推奨で、判定順 4 の前提がやや弱い（推測）**
- ホストでしか成立しない部分のうち、Step 2 の起動は承認者が打ちます。Step 1・3 の `podman ps -a` も承認者に頼めます。
- そうすると、Task 1・3 はホストの Claude で進められます。計画が代案として示している「ホストの Claude（Opus）」が、実際には本線に近い形です。
- 判断は承認者に委ねられているので、そのままでも構いません。ただ、判定順 4 に当たる理由に「承認者が打つ部分を除くと、何がホストでしか成立しないか」を 1 行足すと、承認者が選びやすくなります。

**M7. グローバル規則の、完了の前後の記録の Step が無い（確認済み）**
- Task 3 には次の 3 点がありません。
  - Step 4: 署名 `— <実際のモデル名> (c3c)` と、PR を作る前に実効モデルを確かめること
  - Step 2・3: レビュアーの所要（`elapsed=`・`duration_ms`）と枠の残量を、台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に残すこと
- グローバル規則なので、実装者は計画に無くても行うべきです。ただ、Codex が実装者のときは抜けやすいので、書いておくとよいでしょう。

**M8. 範囲外の確認（推測。直す必要はありません）**
- `SHELLOPTS` で受け継ぐ allexport 以外の設定（`noglob`・`noclobber`・`xtrace` など）は、この計画では切りません。
- 設計の「ゴール」は allexport と `SHELLOPTS` の export に限っているので、計画は設計に沿っています。
- ほかの設定も c3c の動きを変えうるので、気になるなら別の Issue の候補です。なお c3c 本体がトークンをシェルの変数に読み込む箇所は見当たりませんでした（`TOKEN=` の grep）。

**境界の反例を探した入力:**
- 親の環境の状態:
  - `SHELLOPTS` を受け継がない
  - `SHELLOPTS=allexport`
  - `SHELLOPTS=''`
  - allexport を含まない `SHELLOPTS` の export
  - `bash -a c3c`（引数で allexport）
  - posix モード
  - 環境から受け継いだ関数
- `set +a` だけ、または `export -n SHELLOPTS` だけを入れた誤った実装を、試験が見分けるか。

計画どおりに実装して誤る反例は見つかりませんでした。誤った実装は、どちらも `leaks` が空にならないので試験が落ちます。`export -n SHELLOPTS` が通るかは bash 5.3.15 の実測だけですが、`--launcher-only` は CI（ubuntu-24.04 の bash）でもすべて c3c を起動するので、そこで確かめられます（推測）。

**superpowers の指定（確認済み）:** 計画の先頭の `For agentic workers` の行、Global Constraints の TDD、Task 3 の verification-before-completion・receiving-code-review・verification→finishing は、どれも表の場面と合っています。using-git-worktrees は worktree を作成済みなので不要です。Task 2 の失敗時は「その場で調べず報告」なので、systematic-debugging は不要です。漏れは M1 で、Step 4 を「その場で直す Step」にするときだけ必要になります。

**区分（確認済み）:** 境界が妥当です。c3c が子のプロセスに渡す環境と、`docs/development-invariants.md` の不変条件を変えるためです。

### 判定

**修正後に渡せる。** 目的・TDD の手順・試験の判別力・不変条件の文書の書き換えは、実物と合っています。直すべきなのは、README:889 が求める実機の 2 端末の確認の扱い（I1）だけです。

### 見なかったこと

- この環境にはコマンドを実行する道具が無いので、計画のコマンドは 1 つも実行していません（`unittest -k MainRunName`、`./lint.sh`、`./test-build.sh --launcher-only`、`podman ps`）。Expected との照合は、コードを読んでの推測です。
- 計画の「確かめた事実」（bash 5.3.15 の実測）は再現していません。
- 直す前の試験の赤で、`name` がどの呼び出しに出るかは、すべての関数を追ってはいません（`choose_main_run_name()`・`stop_own_main_container()`・`guard_build_input_defaults()`・`compute_asset_hash()` は読みましたが、`pin_run_image()` は一部だけです）。
- 次のものは読んでいません。
  - `~/.agents/skills/plan-review`・`claude-review`・`codex-review`・`review-data` の SKILL.md
  - superpowers の各スキルの本文
  - handover
  - Issue #291 の本文
  - `test-build.sh` の `--launcher-only` の中身
  - `.github/workflows/ci.yml`
