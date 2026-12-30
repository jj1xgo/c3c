# セキュリティ主張の詳細（試作）

> **この文書は試作段階です**。README.md から移設した C-1・C-2 と、
> Codex 専用 home の C-4、Claude の project 設定ゲートの C-5 を記載しています（C-3 は v22 で欠番）。README の全ブロックの移設が決まったものではありません。

---

## C-1

**対象**: capability 剥奪（`compose.yml` の `cap_add` 対策）

**成立条件・脅威モデル**: このガードレール（エグレスファイアウォール）が機能するのは、Claude（および
その子プロセス）がこの許可リスト自体を書き換えられないことが前提になる。`compose.yml` の `cap_add`
（`NET_ADMIN`/`NET_RAW`）は rootless podman では非root ユーザーの ambient set にも入り全子プロセスへ
継承されるため、対策しなければ Claude が sudo を介さず直接 iptables を操作できてしまう（`CAP_NET_RAW`
は `AF_PACKET` 経由で netfilter 自体を迂回することもできる）。

**保証**: `Dockerfile.claude` の `ENTRYPOINT` でコンテナ起動時にこれらの capability を剥奪しており、
iptables の実消費者は `sudo` 経由で root になった `init-firewall.sh` のみに限定される。

**限界・非対象**（2件）:
1. capability の bounding set 自体は削除できない（削除には `CAP_SETPCAP` が必要で、これも与えていない）
   ため、プロジェクトが `.c3c/packages.txt` で file capabilities 付きバイナリ
   （`iputils-ping`・`wireshark` 等）を追加導入すると、そのバイナリ固有の機能に限って capability が
   復活しうる（同梱デフォルトの `packages.txt` にはそのようなバイナリは含まれない）
2. ホスト側から `podman exec` で入るプロセスは `Dockerfile.claude` の `ENTRYPOINT` を経由しないため、
   この制限の対象外である

**根拠**: `Dockerfile.claude` の `ENTRYPOINT`（`setpriv --ambient-caps=-all --inh-caps=-all` ラップ）。

**再確認契機**: 静的（`Dockerfile.claude`・`compose.yml` の変更時に再確認）。

---

## C-2

**対象**: claude-in-chrome 連携（`#32`）

**主張**: claude-in-chrome 連携（`mcp__claude-in-chrome__*`）はファイアウォールでは**原理的に遮断できない**。

**理由（保証なし）**: Claude Code 組み込みの claude-in-chrome 連携は `.mcp.json` を介さないネイティブ
機能のため MCP 監査ゲートの対象外であり、コンテナ内から到達・実行可能である。実機調査では、接続時の
新規 TCP 接続はいずれも `claude.ai`/`api.anthropic.com` 系の443番のみで、これは Claude Code 自体の
動作に必須の許可ドメインである——つまりこの経路はエグレスファイアウォールが遮断しようとしている対象
そのものに相乗りしており、許可ドメインを1つも削らずに塞ぐことはできない。

**検知の性質（強制ではなく事後通知）**: ホスト側に表示されるのは Chrome 標準の `chrome.debugger` 通知
（「"claude"がこのブラウザのデバッグを開始しました」）のみで、これは事前承認ではなく**事後通知＋任意
キャンセル**（人間が画面を注視していなければ素通りする fail-open）である。

**限界・非対象**: コンテナ内のコード（プロンプトインジェクションを受けた可能性のあるものを含む）が、
ホストの実ブラウザ（実ログインセッション込み）を人間の事前承認なしに操作しうる——これは「ガードレールは
コンテナ境界」という前提の**外側**にある残存リスクである。

**緩和策（ソフトゲート）**: `.claude/settings.json` の `permissions.deny` に `mcp__claude-in-chrome__*`
を書く方法があるが、他の MCP 向け `permissions.deny` 同様**コンテナ内から書き換え可能なソフトゲート**
にすぎない。

**根拠**: `#32`（実機調査の記録）。

**再確認契機**: 静的（claude-in-chrome 連携の実装変更時に再確認）。


---

## C-3

v22 で Codex の対話起動（`c3c codex`・`--agent codex`）と起動時 MCP 審査を外した。v21 以前の本文は、タグ v21.2.0 の同じファイル（[v21.2.0 の C-3](https://github.com/jj1xgo/c3c/blob/v21.2.0/SECURITY-CLAIMS.md#c-3)）を参照する。番号は欠番として残し、詰めない。

---

## C-4

**対象**: Codex 専用 home（`CODEX_DIR`）と既存 Claude 状態の共有。

**保証する動作**: `CODEX_DIR` を設定したときだけ、その専用ディレクトリを `/home/node/.codex` に rw で
載せる（未設定なら `/home/node/.codex` には `/dev/null` が載り、専用 home は無い）。`CODEX_DIR` の symlink と `..` はカーネルと同じ物理解決で実体にし、検査もつなぐのもその実体にする。`CODEX_DIR` の実体が、ホストの Codex の設定ディレクトリ（実 `~/.codex` と、ホストのシェル環境の `CODEX_HOME`）と同一の実体の場合と、設定ディレクトリかその中の `auth.json`・`config.toml`・`plugins/cache` の綴りか実体と重なる（一致するか、含むか、その中にある）場合は拒否する（`CODEX_DIR` 側は実体、比べる相手の側は綴りと実体で比べる）。設定ディレクトリへ向かう解決の途中の symlink と `..` で出るディレクトリを `CODEX_DIR` が含む場合、設定ディレクトリかその中の 3 項目を解決できない（symlink のループなど）場合、`CODEX_HOME` が相対パスの場合も、比べられないか差し替えられるので拒否する。これらの比べる相手のパスのうち、途中が通常ファイルか入れないディレクトリでたどれない値は、解決できない場合に含めず、たどれない段も名前として扱い、`.` と `..` を処理しながら解決を続けた位置で比べる（`..` で出る段は途中の段として比べる。入れないディレクトリの中の symlink の行き先とは比べられない）。`CODEX_DIR` の実体が、`~/.claude`・`~/.claude.json`（`CLAUDE_CONFIG_DIR` を設定したら、その下と元の両方。元の `~/.claude` は `:ro` 保護 13 項目の symlink の先も）・`SECRETS_DIR`・`GITCONFIG_FILE`・`AGENTS_DIR`・c3c の checkout・`~/.local/state/c3c` と重なる場合も、同じ比べ方で拒否する（#369）。`CODEX_DIR` の値へ向かう途中の symlink と `..` で出るディレクトリが、基点の `.claude`・`HOME_MOUNT`・`CODEX_DIR` の実体の中にある場合も、コンテナから差し替えると次の起動で別の場所をつなげるので拒否する。拒否する段が無く、作業ディレクトリ・`EXTRA_MOUNT`・`SHARED_MOUNT` の中にある段だけがある場合は、`WARNING` を出して起動する（README の限界）。コンテナの中の
Codex CLI（Claude のセッションから呼ぶ `codex exec` など）は、設定・認証・履歴等をこの専用 home に保存する。
launcher は認証の本文を解析・表示・ホストから自動コピーしない。新規 ChatGPT 認証は、
2026-09-20 に codex-cli 0.155.1 で、既存イメージと認証用 shim を使った専用の fixture で成立した。

**限界・非対象**: 専用 home は「ホストの実 Codex home を共有しない」という範囲の保護である。
Claude のセッション（とその子プロセス）から `CODEX_DIR` を読み書きでき、Codex の認証も読める。
逆に、共通 Compose の `.claude.json` と `.claude` の rw 共有があるので、コンテナの中の Codex からも
Claude の認証・履歴等を読み書きできる。既存の Claude 設定 13 項目の内側 `:ro` 保護は維持するが、
CLI 間の認証・状態の隔離はしない。Codex 専用 home 自体もコンテナ内から変更可能なので、
ホストの通常作業でその home を使えば、変更された設定をホストで読み込むことになる。
この 2026-09-20 の認証成功は現在の launcher 全体の受入や、期限切れ認証の refresh 成功を保証しない。
c3c が比べる `CODEX_HOME` は c3c を起動したシェル環境の値だけで、ホストの Codex を起動するときだけ設定する値は見えない。
設定ディレクトリの中のほかの項目（`skills` など）が `CODEX_DIR` の中への symlink のときの実体は比べない。
重なりはパスで比べ、同一の実体（`-ef`）は Codex の設定ディレクトリと `~/.claude`（`CLAUDE_CONFIG_DIR` を設定したら、その下の `.claude` と元の `~/.claude`）そのものだけを比べるので、bind mount の別名を通した包含と、ほかの相手の別名は見えない。比べるのは 1 回の起動が検査のときに読んだ値どうしだけで、別の起動の設定との重なりは見ない。

**根拠**: `c3c` の `guard_codex_dir()`・`guard_codex_dir_overlaps()`（重なり）・`guard_mount_source_mids()`（途中の段）、`compose.yml` のマウント。

**再確認契機**: 認証・設定の全面分離、home の指定方法、CLI の認証保存方式、共有マウントの変更時。

## C-5

**対象**: Claude 経路の project 設定ゲート（protocol 1、#163）。

**成立条件・脅威モデル**: 信頼する launcher・イメージ・Podman を通常の起動経路で使い、利用者が表示された設定を
確認する。対象はリポジトリ同梱の `/workspace/.claude/settings.json` と `/workspace/.claude/settings.local.json`
（第三者が内容を制御しうる project 設定。`settings.local.json` は git で追跡していなくても対象にする）。
前提として、Claude Code は workspace trust を `~/.claude.json` の `projects["<repo root>"]` に保存し、
c3c は全プロジェクトを `/workspace` にマウントして `~/.claude.json` を共有するため、`/workspace` の
trust は全プロジェクトで 1 つになる。一度受け入れると、この 2 ファイルの hook・`env`・`apiKeyHelper` 等の helper・
`statusLine`・allow 規則は確認なしで効く。README「帰結の重大性で線を引いている」節（`#29`）の
基準（セッション開始と同時の任意コード実行）に当たるため、`.mcp.json` の stdio ゲートと同じ扱いでゲートを置く。

**保証する動作**: `.claude` か `.mcp.json`（symlink を含む）を持つ repo だけを対象にする。イメージの label
`io.c3c.claude-project-audit-protocol` が対応 protocol と一致しなければ `-b` を案内して止める。ホストに python3 が
無ければ止める。検査用コンテナ（非 TTY、stdin は `/dev/null`）でイメージ内の `claude-project-audit.py` が 2 ファイルの
ファイル全体を hash し、表示用の内容と合わせて protocol の JSON 1 文書を出す。launcher はそれを厳密に検証し、
初回・変更時にホストで内容（各ファイルの先頭 200 行まで。`env` の値を含む。ASCII 制御文字は除く）を表示して確認する。承認記録
（protocol と hash だけ）はホスト側に、置き場の途中の symlink を辿らずに atomic に書き（#284。保証は、段へ入る前の lstat の判定と、入るたびの全段の device と inode の照合〈#297〉まで。段の名前が続いていることと、照合の途中・後の差し替えは確かめない。記録のファイルが symlink なら使わず、未承認として扱い、置き場の途中が symlink か、ディレクトリでないか、入る権限が無くて中を確かめられなければ、確認より前に起動を止める。確かめた後の差し替えは見つけない。README の限界）、本起動には `:ro` で渡す。本起動の `entrypoint.sh` は
`.mcp.json` ゲートの後・秘密の export より前に同じ helper で再照合し、一致しなければ `/dev/tty` で確認する
（TTY が無ければ止める。記録はしない）。確認を出さずに止める条件: `enabledPlugins` に `false` でない値、
`env` の `CLAUDE_CODE_PLUGIN_*`、空でない `extraKnownMarketplaces`、`.claude/skills/*/.claude-plugin/plugin.json`、
`.mcp.json` のサーバーの `headersHelper`。判定不能として止める条件: 壊れた JSON・最上位がオブジェクトでない・
重複 key、`/workspace` の外を指す symlink・解決できない symlink、通常ファイルでない対象、読み取り・列挙・
パスの確認の失敗、1 MiB を超えるファイル。0 バイトの settings は中身の無い設定として hash する（0 バイトでは何も設定できず、利用者が
空の `settings.json` を置くこともあるため。c3c 自身が作る `~/.claude/settings.json` の中身は `{}`）。0 バイトや空白だけの `.mcp.json` は対象にしない（従来の `.mcp.json` ゲートと同じ）。判定不能・停止のエラー文も、repo 側が決めた名前を含みうるので ASCII 制御文字を除いてから出す。環境変数による opt-out は無く、`CLAUDE_PROJECT_APPROVAL_FILE`・
`CC_CLAUDE_START_MODE` は launcher が全経路で明示 export する（`.c3c/env` やシェル環境の値は使わない）。
c3c は対象 repo で git を実行せず、ホストの `~/.claude.json` に書かない。

ゲートが見るのは起動したディレクトリの設定だけなので、コンテナの中で Claude Code の `/cd` を使って別の
ディレクトリ（別の branch の worktree など）へ移る経路は、イメージの managed settings
（`/etc/claude-code/managed-settings.json`、root:root 0644、中身は `{"permissions": {"deny": ["Cd"]}}`）で
`/cd` 全体を拒否して塞ぐ（#243）。launcher は、既存イメージの label
`io.c3c.claude-managed-settings` が対応値でなければ `-b` を案内して止める（`-b`・
未ビルドは見ない）。base image が managed settings（`managed-settings.json` か
`managed-settings.d`、symlink を含む）を既に持つか、既存の `/etc/claude-code` が symlink でない root:root 0755 の
ディレクトリでなければ、ビルドを止める。

**限界・非対象**:

- 本起動の再照合の後（Claude Code が設定を読むまでの間を含む）の変更は検出しない。project 設定は稼働中の
  セッションにも反映されうる。書き換える主体には、セッション自身・同じプロジェクトを開いた別コンテナ・ホストの
  エディタがある。検出は次回起動になる。判定・表示・hash は同じ読み取りから作るが、ファイル群を原子的に固定する
  ことは保証しない。
- skills・agents・commands（入れ子を含む）の frontmatter と本文（hook・`allowed-tools`・inline `mcpServers`・
  本文の `` !`cmd` ``）は審査しない。呼び出しにモデルか利用者の判断が入るため #29 の外とし、プロンプト
  インジェクション一般と同じ扱いにする。`CLAUDE.md` とその import、`--add-dir` の追加ディレクトリも対象外。
- コンテナ内で書き換えられた repo の hook が、ホストで Claude Code を起動したときにホストの権限で走る経路は
  ホスト側の trust の問題で、このゲートの外にある。
- `~/.claude.json` の `projects["/workspace"]` に、侵害されたセッションが local scope の MCP 等を書き足す経路は
  残る（README の既存の記述と同じ）。
- 定義の承認であり、hook が呼ぶスクリプトや依存パッケージの内容や安全性を保証しない。
- 確認で表示するのは各ファイルの先頭 200 行までで、それより後ろは省略した行数だけを出す。201 行目以降の hook や
  `env` は画面に出ないまま承認できる。停止条件の検査と hash はファイル全体が対象なので、省略した部分の変更も次の起動で検出し、
  停止条件に当たれば止め、当たらなければ確認を出す。省略が出たら、承認の前にファイルを直接読む（symlink なら、
  `/workspace` を基点にコンテナの中で解決される先のファイル。ホストで開くと、別のファイルになるか、開けないことがある）。
- 表示から除くのは ASCII 制御文字（C0 と DEL）だけで、C1 制御文字（U+0080〜U+009F）や Unicode の bidi 制御等は
  除かない。ただし行の分割に使う文字（C1 の U+0085 と、U+2028・U+2029 を含む）は改行として表示し、文字そのものは残らない
  （200 行の上限も、この分割の後の行数で数える）。表示した範囲の `env` の値は画面に出る（秘密を置けば見える。永続化するのは hash だけ）。
- `.claude/skills` 自体と、各項目 `.claude/skills/<name>` から `.claude-plugin/plugin.json` までのどこかの段が、`/workspace` の外を指す symlink や解決できない symlink だと、判定不能で起動しない。それより下にある skill の他のファイル（`SKILL.md` など）の symlink は辿らず、止めない（本文を審査しないのと同じ扱い）。
- 作業ディレクトリが Claude Code の設定ディレクトリの親（既定ではホームディレクトリ）だと、user 設定（settings と skills）が `/workspace/.claude/` の配下として見え、project 設定として審査される。user 設定での plugin の有効化・`extraKnownMarketplaces`・`CLAUDE_CODE_PLUGIN_*`・skills-directory plugin・外を指す symlink も、確認の前に止める対象や判定不能になる。
- 網羅性（審査対象の集合）は、実装時（2026-09-26）の公式ドキュメント（permissions の「What runs before you trust
  a folder」、plugins/loading、skills）でだけ確認している。同梱の既定は `CLAUDE_CODE_VERSION=latest` なので、
  新しい版が新しい経路を足しても追えない。`CLAUDE_CODE_PLUGIN_*` を止めるのは、project の `env` から plugin の
  読み込み先が変わるかを確認していないための保守的な措置である。
- `--check` の判定はホスト上での参考実行で、コンテナ内の見え方（symlink 等）と違う場合は起動時の判定が優先する。
- `/cd` を止める managed settings（#243）の外にある経路: (1) `/workspace` で branch を切り替えたときの
  project 設定の変化（この節の 1 つ目の限界に当たる）、(2) `EnterWorktree`（2.1.318 では移った先の設定を
  読み直さなかったが、版で変わりうる）、(3) `/add-dir` で加えたディレクトリのサブディレクトリの skills・
  commands・subagents の読み込み、(4) Team・Enterprise の server-managed settings がある利用者（既定の
  `"first-wins"` で server-managed が選ばれ、イメージのファイルは読まれない）、(5) `Cd` 規則に対応していない
  古い Claude Code（`CLAUDE_CODE_VERSION` で固定したとき。解釈できない項目は読み飛ばされる）。label は
  焼き込みを示すだけで、効き目は示さない。効き目はビルドの検査では確かめられず、実機の起動で確かめる。

**根拠・検証範囲**: `c3c`（`claude_project_gate_needed()`・`guard_claude_project_image_support()`・
`run_claude_project_preflight()`・`check_claude_project_approval()`・`check_claude_managed_settings()`・`--check` の診断）、`Dockerfile.claude` の `claude-managed-settings` の RUN、`entrypoint.sh`、
`claude-project-audit.py`、`compose.yml`・`compose.preflight.yml` と `tests/test_claude_project_*.py`。
実機受入の記録は PR を参照する。

**再確認契機**: Claude Code の設定形式・workspace trust・plugin の読み込み・Claude Code の mod の読み込み（置き場と承認の扱い）・MCP の `headersHelper` の仕様の変更、
`CLAUDE_CODE_VERSION` の既定の変更、起動経路・承認保存先・マウントの変更時。
