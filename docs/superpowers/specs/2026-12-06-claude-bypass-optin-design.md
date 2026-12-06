# Claude を bypass mode で起動する opt-in の 設計（#278）

## 目的と理由

利用側のプロジェクト（findsummits）で、Claude Code の auto mode が分類器の確認でよく止まる。コンテナの中なら bypass mode（`--permission-mode bypassPermissions`）で動かしたい。公式の permission-modes 文書も、bypass の用途を「Isolated containers and VMs only」としている。

今の c3c は `entrypoint.sh` で `exec claude --permission-mode auto` に固定していて、選べない。bypass は起動のときにしか有効にできない。起動フラグは `permissions.defaultMode` より優先されるので、コンテナの中の設定でも切り替えられない。

## ゴール

- 利用者がホストの launcher で `c3c claude --bypass` と明示したときだけ、Claude を `--permission-mode bypassPermissions` で起動する。
- 指定しないときは今と同じ `claude --permission-mode auto` のままにする。
- 新しい CLI 引数なので SemVer の MINOR（README「バージョニング」）。

## ゴールでないもの

- Codex の承認の方針を変えること（Codex は今の `--read-only` だけ）。
- 既定を bypass にすること。
- c3c の境界（firewall、capability の剥奪、`:ro` マウント、MCP の事前審査、project 設定ゲート）を変えること。README「セキュリティモデル」は承認プロンプトを境界に数えていないので、bypass にしても境界の扱いは変わらない。

## 避けること

- `.c3c/env` やシェルの環境の変数で bypass になること。`.c3c/env` はリポジトリ自身が書けるファイルで、MCP の確認のゲートに env の opt-out を設けない理由（README「MCP サーバーの追加」）と同じく、悪意あるリポジトリが同じ行を書けてしまうため。
- 再ビルド前の旧イメージで、`--bypass` が黙って無視されること（auto のまま動き、利用者は bypass と思い込む）。
- 公式の初回の確認画面（責任の承諾）を c3c が抑えること。

## 方式の検討

コンテナへの渡し方:

- **A. launcher の引数から値を決め、Compose の environment で渡し、entrypoint が enum として検証する（採用）**: Codex の `--read-only`（`CC_CODEX_READ_ONLY`）と同じ型で、前例と検査の作りを流用できる。
- B. `.c3c/env` の許可リストにキーを足す: 上の「避けること」に当たるので外した。
- C. ホストの `~/.claude/settings.json` の `permissions.defaultMode` に任せる: 起動フラグの `--permission-mode auto` が優先されるので効かない。フラグを外すと、既定が auto である不変条件が崩れるので外した。

旧イメージの扱い:

- **A. イメージの label で対応を確かめ、無ければ `--bypass` を ERROR で止めて `-b` を案内する（採用）**: 前例は `guard_ipv6()` の `io.c3c.ipv6-support`。明示の opt-in が効かないまま起動するのを防ぐ。
- B. ドリフトの WARNING だけに任せる: 起動は続き、auto のまま動くので外した（WARNING は今どおり出る）。

初回の確認画面の扱い:

- **A. c3c は抑えず、実機で挙動を測る（採用）**: 承諾は `~/.claude/settings.json` の `skipDangerousModePermissionPrompt` に記録される。コンテナはホストのこのファイルを `:ro` でマウントしているので、ホストで承諾済みなら画面は出ない見込み。未承諾のときに起動を妨げるなら、README に「ホストで一度承諾しておく」手順を書く。
- B. entrypoint が `--settings` で `skipDangerousModePermissionPrompt` を渡す: 公式の同意の画面を c3c が黙って消すことになるので外した。

## 決めたこと

1. launcher（`c3c`）に `--bypass` を足す。1 回だけ指定でき、Claude 専用にする。最終的に選ばれた CLI が Codex なら終了コード 2（`--read-only` と同じ検査の位置。明示指定なら引数の解析の直後、記憶・初回選択なら `finalize_agent()`）。CLI 選択の記憶には残さない。`--check`・`--clean` との併用の扱いは、`--read-only` に揃える。
2. launcher は `CC_CLAUDE_PERMISSION_MODE=auto|bypass` を、引数だけから決めて export する（`readonly`、`.c3c/env` の許可リストに加えない。シェルの環境の同名の変数は上書きする）。`compose.yml` は `${CC_CLAUDE_PERMISSION_MODE-auto}` で渡す。
3. `entrypoint.sh` は Claude 経路で `CC_CLAUDE_PERMISSION_MODE` を enum（`auto` / `bypass`。未設定は `auto`、空文字を含む不正値は firewall の適用より前に停止）として検証し、`auto` なら `exec claude --permission-mode auto`、`bypass` なら `exec claude --permission-mode bypassPermissions` にする。ほかの分岐（旧フラグへの再試行など）は設けない。MCP のゲートと project 設定ゲートは今どおり `exec` より前に走る。
4. `Dockerfile.claude` に label（例: `io.c3c.claude-permission-mode-support="1"`）を足す。launcher は `--bypass` のとき、既存のイメージにこの label が無ければ起動前に ERROR で止め、`-b` を案内する（`-b` で作り直すときは見ない。`guard_ipv6()` と同じ）。`--check` と併用できるようにするか、併用したときにこの検査をするかは、1. の `--read-only` に揃える方針で計画で決める（ドリフトの WARNING は今どおり出る）。
5. `docs/development-invariants.md` の起動引数の不変条件を、「既定は `--permission-mode auto`、launcher の `--bypass` だけが `bypassPermissions` に切り替える。env による切替は設けない」に書き直す。README（使い方、`entrypoint.sh` の説明、「セキュリティモデル」、「変更後の確認」）と `c3c --help` も合わせる。
6. 試験: `tests/test_codex_entrypoint.py` の argv の検査に bypass の場合と不正値の場合を足す。launcher の引数の検査（`--bypass` と Codex の併用、重複、env からの注入が効かないこと）を足す。

## 実機で確かめること（実装の検証で行う）

- `-b` で再ビルドした後の `c3c claude` で、指定したときと指定しないときの実 argv（`podman top <container> pid,args`）と、セッションの表示の permission mode。
- `.c3c/env` とシェルの環境に `CC_CLAUDE_PERMISSION_MODE=bypass` を書いても bypass にならないこと。
- `--bypass` でも、未承認の `.mcp.json` の stdio サーバーと未承認の project 設定では起動の前に止まること。
- managed settings の `/cd` の deny と、利用側の hook の ask が bypass でも効くこと（hook の ask は公式文書に bypass の場合の記述が無い）。
- `node`（uid 1000）で root と sudo の制限に当たらないこと。
- 初回の確認画面: ホストで承諾済みのとき出ないこと。未承諾のとき（`:ro` の `settings.json` に書けない）の挙動。
- 旧イメージで `--bypass` が ERROR で止まり、指定しない起動と `--check` はドリフトの WARNING を出すこと。

## 実装する人に任せること

- label と変数の正確な名前、ERROR の文面。
- 試験の置き場（既存の試験のファイルに足すか、新しく作るか）。
- 初回の確認画面が起動を妨げたときの README の書き方（実測の結果に合わせる）。
