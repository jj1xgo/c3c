# Codex の対話起動を外す 設計

- 作成: 2026-12-12、Claude Fable 5.2（`claude-fable-5-2`。jj1xgo がこのセッションのモデルに指定した）
- 対象の版: v21.2.0 の次（MAJOR。v22.0.0 の見込み）
- jj1xgo が 2026-12-12 にこの設計を承認した（まとめての承認。個々の「計画者の判断」は、下の注記のとおり Claude Fable 5.2 が足したもの）。
- この文書で「jj1xgo が決めた」と書いた項は、2026-12-12 の会話で jj1xgo が選んだもの。「計画者の判断」と書いた項は、Claude Fable 5.2 が決めたもので、承認者が直せる。

## 目的と理由

c3c は v21 で、同じ外側の境界の中で Claude Code か Codex CLI のどちらかを対話で起動できる（`c3c claude` / `c3c codex`、`--agent`、前回の CLI の記憶）。Codex の対話起動は、保守者が Codex を計画と実装にも使うために作った。保守者は 2026-12-12 に、Codex をレビュアーとしてだけ使い、対話はホストで足りると決めた。コンテナの中で Codex を対話で起動する人がいなくなるので、その仕組みを外す。

外す理由は、使わない境界の仕組みを確かめる対象に残さないため（root `AGENTS.md`「独自実装の追加は監査対象の拡大として避ける」）。Codex の起動時 MCP 審査（`codex-mcp-audit.py`、承認記録、検査用コンテナ）は c3c の独自実装で、Codex の版が上がるたびに設定の経路を確かめ直す前提だった（`SECURITY-CLAIMS.md` C-3 の「再確認契機」）。使う人がいないまま残すと、確かめられない保証文が残る。

## ゴール

- 入口を `c3c [オプション] [<ディレクトリ>]` だけにする。起動するのは常に Claude Code（jj1xgo が決めた）。
- コンテナの中で Codex を対話で起動する仕組み（サブコマンド、`--agent`、`--read-only`、CLI の選択の記憶、起動時 MCP 審査と承認記録、`entrypoint.sh` の Codex 経路）を、実装・試験・文書から外す。
- ホストの Codex plugin の共有（`CODEX_HOST_PLUGINS`）も外す（jj1xgo が決めた。下の「方式の検討」）。これは対話起動だけの仕組みではなく、Claude を起動したコンテナでも効く設定なので、対話起動とは別の項として扱う。
- Claude のセッションから `codex exec` で Codex を呼ぶ使い方（README「Codex CLI をセカンドオピニオンとして使う」）は、今と同じに動く。例外は 1 つで、ホストの plugin の共有が無くなる（その Codex からも、ホストの plugin キャッシュは読めなくなる）。
- 旧い書き方を打ったら、黙って別の動きにせず、案内を出して止める（jj1xgo が決めた）。
- 利用者から見えるインターフェースの削除なので SemVer の MAJOR（README「バージョニング」）。

## ゴールでないもの

- 作り直していない古いイメージを止めること（計画者の判断。v21 の Copilot の取り外しと同じ）。古いイメージには Codex の経路と審査のスクリプトが残るが、launcher からは届かない（下の「古いイメージと `CC_AGENT` の固定」）。作り直しは、いつもの境界アセットのドリフトの WARNING に任せる。
- セカンドオピニオンの経路に新しい審査を足すこと。C-3 の審査はもともと対話起動だけが対象で、`codex exec` の経路は対象外だった。この範囲は変えない。
- Codex CLI をイメージから外すこと。`codex-version.txt`、npm での導入、同梱 bubblewrap の固定リンク、起動口 `codex-launcher.sh`、`/etc/codex/requirements.toml`、`CODEX_DIR` のマウントと `guard_codex_dir()`、許可ドメインは残す。
- 題名「c3c — Claude Code & Codex Container」と GitHub のリポジトリの説明文を変えること（jj1xgo が決めた。Codex はイメージに入り続ける）。
- 過去の計画・設計・検証記録（`docs/superpowers/plans/` と `specs/`、`docs/codex-proc-investigation.md`）を書き換えること。経緯の記録として残す。段階計画（`specs/2026-09-20-c3c-incremental-design.md`）と Issue #232 の扱いは、この作業の外で承認者が決める。
- 利用者の手元の記録（CLI の選択の記憶、Codex の承認記録）を c3c が個別に消すこと。`--check` が知らせるだけにする（jj1xgo が決めた）。
- 外部のスクリプト・alias・cron にある旧い書き方を c3c が探すこと。打たれたときに案内するだけにする。
- Issue #284（state ディレクトリの置き場が途中の symlink を辿る）を直すこと。Codex の承認の置き場に触れる処理はこの作業で無くなるので、#284 に残るのは Claude の project 設定の承認の置き場の分になる。

## 避けること

- `c3c codex` が「`codex` という名前のディレクトリ」として解釈され、Claude がそこで黙って起動すること。
- 残す経路（同梱 bubblewrap、起動口、`CODEX_DIR` の検査、要件ファイル）を、外す作業に巻き込むこと。
- Claude の経路のゲート（`.mcp.json` の MCP 監査ゲート、project 設定ゲート、managed settings、イメージの ID の固定、起動の身元情報）の動きを変えること。
- 境界の不変条件（`docs/development-invariants.md`）のうち、Codex の対話起動と関係ない項目を巻き込むこと。
- シェル環境や `.c3c/env` の値で、古いイメージの Codex の経路に届くこと。

## 方式の検討

### 旧い書き方を打ったときの扱い（jj1xgo が 1 を選んだ）

1. **`claude`・`codex` の 2 語を予約したまま、`--agent`・`--read-only` と併せて案内を出し、終了コード 2 で止める（採用）**: 黙って別の動きになる場面が無い。v21 で残った `copilot-version.txt` を止めたのと同じ型。費用は、`c3c claude <dir>` と書いた呼び出しの書き換えが要ることと、2 語が予約語として残ること。
2. `c3c claude <dir>` だけは今までどおり起動し、Codex 側だけ案内して止める: 既存の呼び出しは壊れないが、入口が 2 通り残り、「入口は `c3c <dir>` だけ」とずれる。
3. 予約をやめ、最初の位置引数は常にディレクトリとして読む: コードは最小だが、`c3c codex` は `./codex` があれば Claude が黙って起動し、`c3c claude <dir>` は「ディレクトリは 1 つだけ」という的外れなエラーになる。

### 残った記録の扱い（jj1xgo が 1 を選んだ）

1. **c3c は Codex の承認記録に触れなくなり、`--check` が残った記録を `[INFO]` で知らせる。全消しの `--clean` は記憶の置き場も消す（採用）**: 残る記録は列挙値と hash だけで害が無い。使わない機能の処理が残らない。費用は、`--clean <dir>` で Codex の承認記録が消えなくなることと、前回 Codex を選んだリポジトリでも `c3c <dir>` が何も言わずに Claude を起動すること。
2. 1 に加えて、`--clean <dir>` は今までどおりそのプロジェクトの Codex の承認記録も消す: 途中の symlink を辿らない形に直す分（#284）、範囲が増える。
3. 1 に加えて、記憶が Codex のリポジトリでは起動のときに知らせる: 記憶を読む helper（`agent-preference.py`）と試験が残る。

### ホストの Codex plugin の共有（jj1xgo が 1 を選んだ）

`CODEX_HOST_PLUGINS=1` は、ホストの `~/.codex/plugins/cache` を、コンテナの `CODEX_DIR` の内側へ読み取り専用で重ねる。`guard_codex_host_plugins()` に CLI による分岐は無く、Claude を起動したコンテナでも重なる（2026-09-24 の受入 A5 は、Claude の経路のコンテナで `codex debug prompt-input` の skill の集合がホストと一致したと記録している。`codex exec` そのものでは確かめていない）。

1. **外す（採用）**: 保守者は使っておらず、レビューの起動は plugin を切っている。使わない境界の仕組み（マウント先の symlink の検査、override、不変条件の項、C-4 の記述）が残らない。費用は、Claude のセッションから呼ぶ Codex でもホストの plugin が読めなくなることと、公開の設定が 1 つ減ること。
2. 残す: 仕組みをそのまま残し、README の説明をセカンドオピニオンの節へ移す。使っていない仕組みが確かめる対象に残る。

代わりの手段は用意しない。`CODEX_DIR/config.toml` に plugin の有効化の行が残っていても、Codex は起動し、その plugin を読み込まないだけになる（README の今の説明。codex-cli 0.156.0 での受入 A6 の記録）。

### PR の分け方（jj1xgo が 1 を選んだ）

1. **1 本の PR で外す（採用）**: commit は「launcher」「コンテナ側」「文書と試験」に分ける。途中の状態が main に残らない。v21 の Copilot の取り外し（PR #277）と同じ形。
   - 2026-12-12 追記（jj1xgo が計画レビューの中で決めた）: commit は計画の Task ごとの 7 つのままにし、3 つにまとめ直さない。上の 3 つは、まとまりの順（launcher → コンテナ側 → 文書）として守り、試験と README は挙動を変えた commit に入れる（どの commit でも lint と launcher の試験が通る）。
2. 2 本に分ける（launcher → コンテナ側）: 1 回のレビューは小さくなるが、二重レビューとマージの回数が倍になり、1 本目の後は届かない Codex の経路がイメージに残る。
3. v21.x で予告の WARNING を出してから外す: 外に利用者がいない今は、待つ意味が無い。

## v22 の入口

```
使い方: c3c [オプション] [<ディレクトリ>]
        c3c --check [<ディレクトリ>...]
        c3c --clean [<ディレクトリ>]
        c3c --check --clean-missing [<ディレクトリ>...]
```

- ディレクトリを省いた通常起動は、今と同じく現在のディレクトリ。
- 残るオプション: `-b` / `--build`、`--bypass`、`--`、`--clean`、`--check`、`--clean-missing`、`-h` / `--help`。意味は今と同じ。
- `--bypass` は「Claude 専用」の検査（選ばれた CLI が Codex なら止める）が無くなる。`--clean` / `--clean-missing` と併用できないのは今と同じ。案内とエラーの文の `c3c claude --bypass` は `c3c --bypass` に直す。
- 初回の CLI の選択（端末で 1 / 2 を尋ねる）と、正常終了の後の記憶の更新は無くなる。記憶のためのホストの Python 3 の前提も無くなる（Claude の project 設定ゲートが使う Python 3 の前提は今と同じ）。
- 終了コード: 引数の誤りは 2、ガードによる中止は 1、それ以外は本起動の終了コード。初回選択の 130 は無くなる。

## 旧い書き方の案内

次のどれかを見つけたら、ほかの処理（ディレクトリの解決、`.c3c/env` の読み込み、ビルド、台帳への記録）より前に、標準エラー出力に案内を出して終了コード 2 で止める。通常起動・`--check`・`--clean` のどのモードでも同じ。

| 入力 | 判定 |
| --- | --- |
| 最初の位置引数が `claude` | 今のサブコマンドの判定と同じ規則（`--` より前で、最初の位置引数のときだけ）。`./claude` と `-- claude` はディレクトリ |
| 最初の位置引数が `codex` | 同上。`./codex` と `-- codex` はディレクトリ |
| `--agent`、`--agent=<値>` | 値が何であっても（値が無くても）止める |
| `--read-only` | 止める |

案内の文面は実装者に任せるが、次を必ず含める。

- c3c v22 で CLI の選択（`claude` / `codex` のサブコマンド、`--agent`、`--read-only`）を外したこと。
- 代わりの書き方。`c3c claude <dir>` と `--agent claude` には「`c3c <dir>` で Claude Code を起動する」。`c3c codex`、`--agent codex`、`--read-only` には「コンテナの中で Codex を対話で起動する機能は外した。Codex の対話はホストで起動する。Claude のセッションから `codex exec` で呼ぶ使い方は残っている（README の節の名前）」。
- 最初の位置引数で止めたときは、その名前のディレクトリの書き方（`./codex` または `-- codex`）。

見えかたの例:

```
$ c3c codex ~/Projects/foo
ERROR: c3c v22 で CLI の選択（claude / codex のサブコマンド、--agent、--read-only）を外しました。
  コンテナの中で Codex を対話で起動する機能はありません。Codex の対話はホストで起動してください。
  Claude のセッションから codex exec で呼ぶ使い方は残っています（README「Codex CLI をセカンドオピニオンとして使う」）。
  codex という名前のディレクトリを指すときは ./codex か -- codex と書いてください。
$ echo $?
2
```

2 語の予約と案内をいつ外すかは決めない（次の MAJOR 以降に承認者が決める）。

## 外すもの

### ファイルを消す

- `agent-preference.py`、`codex-mcp-audit.py`、`compose.codex-plugins.yml`
- `tests/test_agent_preference.py`、`tests/test_codex_mcp_audit.py`
- `tests/test_codex_launch.py`、`tests/test_codex_entrypoint.py`: Codex の対話起動の試験を消す。この 2 つに、残す仕組みの試験（Claude の起動引数、`CODEX_DIR` の検査など）が入っていれば、消さずに残す（ファイルを残すか、ほかの試験のファイルへ移すかは実装者に任せる）。

### `c3c`

- 引数の解析: サブコマンドの採用、`set_agent_option()`、`--agent`、`--read-only`、それらの併用の検査。代わりに上の「旧い書き方の案内」を入れる。`usage()` を書き直す。
- CLI の確定と記憶: `AGENT`・`AGENT_SET`・`AGENT_RESELECT_HINT`・`READ_ONLY`、`finalize_agent()` の Codex の部分、`freeze_agent_preference_key()`、`select_c3c_agent()`、`write_agent_preference()`、`AGENT_PREFERENCE_HELPER`。`--bypass` から `CC_CLAUDE_PERMISSION_MODE` を決めて readonly にして export する処理は残す（`.c3c/env` を読むより前に確定する順序も今と同じ）。
- Codex の対話起動の前提と審査: `guard_codex_agent()`、`guard_codex_image_support()`、`CODEX_AUDIT_PROTOCOL_*`、`codex_record_content()`、`validate_codex_record_file()`、`write_codex_record()`、`run_codex_preflight()`、`cleanup_codex_preflight()`、`check_codex_approval()`、Codex の承認の置き場（`CODEX_APPROVAL_DIR` など）の算出・作成・`chmod`、`CODEX_MCP_APPROVAL_FILE`、`CC_CODEX_START_MODE`・`CC_CODEX_READ_ONLY`。
- `CODEX_HOST_PLUGINS`: `guard_codex_host_plugins()`、`prepare_codex_host_plugins()`、`ENV_FILE_ALLOWED_KEYS` と `guard_env_boundary_keys()` の一覧のキー。代わりに下の「残った設定の検査」を入れる。
- `--clean <dir>`（`clean_project()`）: Codex の承認記録を消す処理。
- `--check`（`check_one_project()` など）: Codex の静的診断と、「Codex 経路では使用しない」の分岐。入口の移行の案内は v22 の内容に直す。
- 境界アセットの一覧（`resolve_asset_source()` の case、`ASSET_HASH_TARGETS`、`stage_build_context()`）から `codex-mcp-audit.py` と `compose.codex-plugins.yml`。`compose.codex-preflight.yml` は改名する（下）。
- `[[ "$AGENT" == claude ]]` の条件分岐は、常に Claude の側を通る形に畳む（Claude の経路の検査の順序と中身は変えない）。
- `guard_build_input_defaults()` の Codex の版の表示と、Node が空で Codex が有効なときの WARNING は残す（イメージに Codex を入れるかどうかの設定は残るため）。`guard_codex_agent()` が持っていた版の書式の検査は移さない（Claude の経路では今も launcher は検査せず、`Dockerfile.claude` のビルド時の検証が止める。計画者の判断）。

### `compose.yml` と override

- `CC_AGENT` は固定値 `claude` にする（補間をやめる。下の「古いイメージと `CC_AGENT` の固定」）。`CC_CODEX_START_MODE`・`CC_CODEX_READ_ONLY` の行と、`CODEX_MCP_APPROVAL_FILE` のマウントを消す。
- `compose.codex-preflight.yml` を `compose.preflight.yml` に改名し、コメントを Claude の project 設定ゲートだけの説明にする（計画者の判断。v22 ではこのゲートだけが使う）。参照（`c3c`、`lint.sh`、`test-build.sh`、試験、README、不変条件、`SECURITY-CLAIMS.md` C-5）も直す。
- `${CODEX_DIR:-/dev/null}:/home/node/.codex` のマウントは残す。

### `entrypoint.sh`

- Codex の経路をすべて消す（`CC_CODEX_START_MODE`・`CC_CODEX_READ_ONLY` の検証、検査用コンテナの stdout の切り替えの Codex の分、Codex の経路の `CODEX_HOME`・`CODEX_CLI`・`CODEX_BWRAP_DIR` と PATH、審査の snapshot / verify、`exec codex`）。
- `CC_AGENT` の検証は残し、`claude` 以外（空文字を含む）が届いたら、今と同じく firewall の適用より前に止める（別の CLI に黙って切り替えない。計画者の判断）。
- Claude の経路（検査用コンテナ、`.mcp.json` のゲート、permission mode、記録の置き場、秘密の export、`exec claude`）は変えない。

### `Dockerfile.claude`

- `COPY codex-mcp-audit.py` とその `chmod`、`LABEL io.c3c.codex-audit-protocol`、それらのコメント。
- Codex の導入、`# >>> c3c codex-bwrap`・`codex-launcher`・`codex-requirements` の区間、`/etc/codex` の権限の検査は残す。`io.c3c.image-layout` の値は上げない。

### `lint.sh`・`test-build.sh`・ほかの試験

- `lint.sh`: `compose.codex-plugins.yml` と `/etc/c3c/codex-mcp-approved.json` を名指しする検査を外し、改名したファイル名に直す。
- `test-build.sh`: `run_codex_host_plugins_launcher_tests()`、アセットの写しの一覧、`run_launcher()` などの `c3c claude` の呼び出し、Codex の対話起動に関わる検査。`run_codex_dir_launcher_tests()` と、同梱 bubblewrap・起動口・要件ファイル・Codex の版の検査は残す。
- `tests/test_c3c_launch.py`・`tests/test_c3c_config.py`・`tests/test_claude_project_launch.py`・`tests/test_container_paths.py`・`tests/test-lint-compose-checks.sh`: 旧い書き方の呼び出しと、外したファイル・キーの名前。
- `tests/test_codex_launcher.py`: 起動口の固定値を `entrypoint.sh` と照合する部分は、`entrypoint.sh` から値が無くなるので、起動口と `Dockerfile.claude` の照合だけにする。`tests/test_codex_bwrap.py` は残す。

### 文書

- `README.md`:
  - 「Codex CLI を対話で使う」節を消す。残る仕組みの説明は「Codex CLI をセカンドオピニオンとして使う」節へ移す: 同梱 bubblewrap と起動口（#145・#152。`entrypoint.sh` の Codex の経路の記述は除く）、専用 home の説明、device-auth のログインの手順。「ホストの Codex plugin を使う」の説明は移さずに消す。
  - 「c3c 入口（CLI の選択と記憶）」節を、v22 の入口の説明に書き直す（題も直す）。目次と、この 2 つの節へのアンカーを直す。
  - 「使い方」の例と本文、「前提」の Python 3 と「Codex だけを使う場合」の文、「環境変数」の表の `CODEX_HOST_PLUGINS` の行、「変更後の確認」の該当行、そのほかの `c3c claude …`・`c3c codex …` の例。
  - 「旧コマンドからの移行」の表の移行後の列を v22 の書き方に直し、v22 の移行の節を足す（下の「v22 の移行の節」）。
- `SECURITY-CLAIMS.md`: 冒頭の説明を直す。C-3 は見出しを残し、本文を「v22 で Codex の対話起動と起動時 MCP 審査を外した。v21 以前の本文はタグ v21.2.0 の同じファイルを参照」に置き換える（番号を欠番として残し、詰めない。README などからの C-5 への参照を壊さないため。計画者の判断）。C-4 は、専用 home（`CODEX_DIR`）の保証と限界だけに書き直す（`--agent codex` の前提と `CODEX_HOST_PLUGINS` の記述を外し、「Claude のセッションから `CODEX_DIR` を読み書きできる」ことを限界に書く）。C-2・C-5 の「Codex 経路」とファイル名の言及を直す。
- `docs/development-invariants.md`: Codex の経路、CLI の選択の記憶、`compose.codex-plugins.yml`、Codex の承認記録のマウント、`codex-mcp-audit.py`、`entrypoint.sh` の Codex の経路の PATH の項を外す。`c3c` 入口の項と `CC_AGENT` の項は v22 の形（旧い書き方は案内して止める、`CC_AGENT` は `compose.yml` の固定値、`entrypoint.sh` は `claude` 以外を止める）に書き直す。起動口・同梱 bubblewrap・要件ファイル・`CODEX_DIR` のマウントの項は残す。
- root `AGENTS.md`: 「変更する前に該当節を読む」の一覧から `agent-preference.py` と `codex-mcp-audit.py` を外す。
- `examples/c3c/env.example`: `CODEX_HOST_PLUGINS` の例を消す。`CODEX_DIR` の説明は残す。
- `docs/firewall-refresh.md` などに残る `c3c claude …` の例を直す。

## 残すもの（念のため）

- Codex CLI の導入と版の指定（`codex-version.txt`、同梱 default `latest`、opt-out の空ファイル）。
- 同梱 bubblewrap の固定リンク（#145）、起動口 `codex-launcher.sh`（#152）、`/etc/codex/requirements.toml`（#190）と、それぞれのビルド時の検査・試験。
- `CODEX_DIR` のマウント（rw）と `guard_codex_dir()`（ホストの実 `~/.codex` を拒む）。`HOME_MOUNT`・`HOME_MOUNT_RO` の、秘密と認証の置き場との重なりの検査。
- Claude の経路のすべてのゲートと、検査用コンテナの override（改名するだけ）。
- 起動の身元情報（#281）。欄（`version`・`image_id`・`project_name`・`project_config_sha256`）は変えない。

## 古いイメージと `CC_AGENT` の固定

- 今の `compose.yml` は `CC_AGENT: ${CC_AGENT-claude}` で、launcher が export した値を渡している。launcher が値を決めなくなると、シェル環境の `CC_AGENT=codex` が、作り直していないイメージの `entrypoint.sh`（Codex の経路が残っている）に届きうる。
- `compose.yml` の値を固定の `claude` にする。補間が無いので、シェル環境からも `.c3c/env` からも変えられない。古いイメージの `entrypoint.sh` は常に Claude の経路を通る（`CC_CODEX_*` は Codex の経路でしか読まない）。
- 新しい `entrypoint.sh` は、`CC_AGENT` が `claude` 以外なら止まる。`podman run` で直接 `CC_AGENT=codex` を渡された場合も、黙って Claude を起動しない。
- v21 の launcher が v22 で作ったイメージを `c3c codex` で起動しようとすると、label `io.c3c.codex-audit-protocol` が無いので、今の検査が `-b` を案内して止める（v21 の動きのまま）。
- 試験: シェル環境に `CC_AGENT=codex` を置いて v22 の launcher を起動しても、compose に渡る値が `claude` であること。`entrypoint.sh` が `claude` 以外で止まること。

## 残った設定の検査（`CODEX_HOST_PLUGINS`）

- 対象: `.c3c/env` の `CODEX_HOST_PLUGINS=` の行と、シェル環境の `CODEX_HOST_PLUGINS`（`guard_legacy_env_keys()` と同じ 2 つの見方）。
- 値が空か `0` なら止めない（もともと「共有しない」の意味で、意味が変わらない）。`.c3c/env` に行が残っていれば、許可リストに無いキーの今の WARNING が出る。
- それ以外の値なら、通常の起動・`-b`・`--check` のどれでも止める。文面は「c3c v22 で `CODEX_HOST_PLUGINS`（ホストの Codex plugin の共有）を外した。`.c3c/env` とシェルの起動ファイルからこの行を消してから起動する」。`--check` では `[ERROR]` で出し、ほかの検査は続けたうえで非 0 で終わる（今の旧キーの検査と同じ扱い）。
- 外すことは jj1xgo が決めた。止める条件と文面の形は計画者の判断（v16 の旧キー、v21 の `copilot-version.txt` と同じ型）。
- 案内には、Claude のセッションから呼ぶ Codex でもホストの plugin は読めなくなることを書く。
- launcher が以前に作った `CODEX_DIR/plugins/cache` の空のディレクトリは、c3c は消さない（害が無い）。

## 残った記録の扱い

- `--check` は、次の置き場が残っていれば、`[INFO]` で 1 行ずつ出す（引数の有無によらず、1 回の `--check` につき 1 回）。見るのは有無だけで、中には入らない。出ても `--check` の終了コードは変えない。
  - CLI の選択の記憶: `<state>/agent-preferences`
  - Codex の承認記録: `<state>/mcp-approvals/codex`
- 文面には、v22 で使わなくなったこと、消してよいこと、置き場のパス、全消しの `c3c --clean` でも消えることを書く。
- 全消しの `--clean`（`clean_all()`）は、今の `mcp-approvals` の置き場ごとの削除に加えて、`agent-preferences` の置き場も消す。
- `--clean <dir>` は、Codex の承認の置き場に触れない。
- 通常の起動は、残った記録について何も言わない。

## v22 の移行の節（README）

次を表と短い文で書く。

| v21 まで | v22 |
| --- | --- |
| `c3c claude [<dir>]`、`c3c --agent claude [<dir>]` | `c3c [<dir>]` |
| `c3c claude -b <dir>`、`c3c claude --bypass <dir>` | `c3c -b <dir>`、`c3c --bypass <dir>` |
| `c3c codex …`、`c3c --agent codex …`、`--read-only` | 無い。Codex の対話はホストで起動する。コンテナの中からは `codex exec`（セカンドオピニオンの節） |
| `c3c codex --check <dir>` | `c3c --check <dir>` |
| `.c3c/env` の `CODEX_HOST_PLUGINS=1` | 行を消す（残っていると止まる）。ホストの plugin の共有は無くなり、Claude のセッションから呼ぶ Codex でも読めない。`CODEX_DIR/config.toml` の有効化の行は、残っていても起動を妨げない |
| CLI の選択の記憶、Codex の承認記録 | 使わない。`--check` が残りを知らせる。消してよい |

- `-b` で作り直すまで、境界アセットのドリフトの WARNING が出る。作り直していないイメージでも、Claude は今までどおり起動する。
- `--check` は、残った `CODEX_HOST_PLUGINS` と記録を検出するが、外部のスクリプトの旧い書き方は探さない。

## このリポジトリ自身の手順（保守者）

公開の計画には、手元のパスとプロジェクトの名前を書かない。

- 手元の起動の手順書に `c3c claude …` と書いたものがあれば、`c3c …` に直す（製品の変更の外）。
- 各プロジェクトのイメージを `-b` で作り直す。作り直すとイメージの ID が変わるので、コンテナの中のセッションから正式な Codex のレビューをする場合は、いつもの照合と認定をやり直す。
- 手元の記録（記憶と Codex の承認記録）は、タグの前の実機確認（下の「検証」）に使ってから消す。

## 実装者に任せること

- 削除の順番と、3 つの commit の中の細かい分け方。
- 案内・ERROR・`[INFO]` の文面（上に挙げた必須の内容を満たす範囲で）。
- 旧い書き方の検査を置く関数の形と、`-h` / `--help` と同時に指定されたときの優先。
- `CODEX_HOST_PLUGINS` の検査を、`guard_legacy_env_keys()` に足すか別の関数にするか。
- 試験のファイルの分け方（残す試験の移し先、ファイル名）。
- README の移した説明の細かい言い回し（確かめていない動作を新しく主張しない）。

## 検証

- 試験（振る舞いを確かめるもの）:
  - 旧い書き方の 4 つの形が、通常起動・`--check`・`--clean` で、終了コード 2 と案内で止まる。止まるときに、台帳・ビルド・state への書き込みが無い。
  - `./codex`、`-- codex`、2 つ目以降の位置引数の `codex` は、ディレクトリとして読まれる。
  - `c3c <dir>`、`c3c -b <dir>`、`c3c --bypass <dir>`、`c3c --check`、`c3c --clean` が今と同じに動く。端末が無くても選択を待たない。ホストに Python 3 が無くても、project 設定ゲートの対象が無いプロジェクトは起動する。
  - `CC_AGENT` の固定（上の節）。
  - `CODEX_HOST_PLUGINS` の検査（`.c3c/env` とシェル環境、空と `0` は止めない、`--check` はほかの診断を続ける）。
  - `--check` の `[INFO]`（置き場があれば出る、無ければ出ない、終了コードを変えない）。`--clean <dir>` が Codex の承認の置き場を変えない。全消しの `--clean` が記憶の置き場を消す。
  - 残す経路: 同梱 bubblewrap、起動口、要件ファイル、`CODEX_DIR` の検査の今の試験が通る。
- `./lint.sh`（終了コード 0、警告ゼロ）、`./test-build.sh` の該当するモード（少なくとも `--launcher-only` と `--build-only`）、README「変更後の確認」節にある残りの検証。実行できないものは理由とともに `not run` と書く。
- `git grep -niE 'agent-preference|選択の記憶|codex-mcp-audit|codex-mcp-approved|CODEX_MCP_APPROVAL|codex-audit-protocol|CODEX_HOST_PLUGINS|compose\.codex-(plugins|preflight)|CC_CODEX_|select_c3c_agent|AGENT_RESELECT|Codex 経路|c3c (claude|codex)|--agent|--read-only'` で、残してよいもの（旧い書き方の案内と検査、v22 の移行の節、C-3 の見出し、過去の計画・設計・検証記録）だけが出ること。
- 実機の確かめ方の決まり: 作業ツリーの `c3c` も、同じパスのプロジェクトには同じイメージの名前と同じ state ディレクトリを使う。`-b` での作り直しは、使い捨てのパスのプロジェクトで行う（普段使うプロジェクトのイメージを、マージの前の版で作り直さない）。全消しの `--clean` は、実機の state には走らせない（試験の隔離した HOME だけで確かめる）。
- 実機（タグの前。root `AGENTS.md` の要件）:
  - `-b` で作り直したイメージで Claude が起動し、その中から `codex exec` のセカンドオピニオンの手順が動く（同梱 bubblewrap が選ばれる）。
  - 作り直していない v21 のイメージで、v22 の launcher から Claude が起動し、ドリフトの WARNING が出る。
  - `--check` が、残った記録の `[INFO]` と、`CODEX_HOST_PLUGINS=1` の `[ERROR]` を出す。
  - 旧い書き方の案内が端末で読める。
- 区分: 境界（セキュリティ境界の仕組みと保証文を変える）。計画、PR 前、PR 後の 3 段階で二重レビューを行う。
- タグ: MAJOR（v22.0.0 の見込み）。タグの提案と作成は承認者の承認の後。
