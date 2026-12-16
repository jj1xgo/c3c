**直った項目**

- **I1** — Task 1 Step 3 は壊れたリンクの診断でコマンド置換内の位置引数を使い、Task 2 Step 3 は `%q` 付きの `printf` で直接 stderr に出力します。どちらも `shown` に代入せず、Global Constraints の記述とも一致しています。
- **I3** — Global Constraints の lint 項は、各 Task の `WARNING 0` に共通の例外が適用されることを明記しています。許容される版差は版を記録し、スキップした Compose・ruff の検証は理由付きで `not run` と報告したうえで、PR の CI で確認する手順になっています。

**直っていない項目**　なし。

実行検証は `not run`（計画の読み取り確認に限定）。

**判定　実装に渡せる**

