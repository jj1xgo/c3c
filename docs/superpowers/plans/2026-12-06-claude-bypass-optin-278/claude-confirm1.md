I1〜I5 の 5 件とも直っています。判定は **実装に渡せる** です。

### 直った項目

- **I1（README と不変条件の commit が挙動と別）**: 直っています。
  - 計画の先頭の「commit の範囲」で、Task 1〜3 は commit せずに進め、Task 3 の終わりに挙動・試験・README・不変条件を 1 つの `feat:` commit にすると決めています。
  - Task 1 と Task 2 の Step 4 には「commit はしない」とあります。
  - Task 3 Step 4 の `git add` には、全部のファイルが入っています。
  - 別の commit にするのは、Task 4 の実測の結果を書く `docs:` だけです。
- **I2（試験のコマンドが import で止まる）**: 直っています。
  - Global Constraints に、README と同じ `discover -s tests -p '<ファイル名>'` の形を書き、そうする理由も添えています。
  - Task 1 の Step 2・4 と Task 2 の Step 2・4 のコマンドは、どれもこの形になりました。
- **I3（再ビルドしたイメージの label を確かめる手順が無い）**: 直っています。
  - Task 2 で `test-build.sh` に `check "Claude bypass 対応 label"` を足します。
  - Task 4 Step 3 で、`-b` なしの `--bypass` が起動することと、`--check --bypass` が `[OK]   Claude bypass mode:` を出すことを確かめます。
  - Task 5 Step 2 に `./test-build.sh --build-only` を明記しています。
- **I4（不変条件の行の漏れ）**: 直っています。Task 3 Step 1 に 34・35・80・85・100 行が加わり、それぞれ何を足すかが書いてあります。95 行と 157 行も対象のままです。
- **I5（rc 2 だけを見る試験が実装前から通る）**: 直っています。
  - Task 2 Step 1 の 89 行目で、rc 2 を見る試験はすべて、固有の文面があることと `不明なオプション` が無いことを確かめると決めています。
  - それぞれの試験に、確かめる文面が書いてあります（`--bypass は 1 回だけ指定してください。`、`--bypass は Claude 専用です。`、`（選ばれた CLI: codex）`）。
  - clean 系と併用したときの文面も、Step 3 で決めています。

### 直っていない項目

なし。

### 判定

**実装に渡せる。** 前回の Critical と Important はすべて、計画の手順と Expected に反映されています。
