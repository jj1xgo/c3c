# c3c — Claude Code & Codex Container

Podman 上の Claude Code コンテナ実行環境。

Podman + Compose を使い、ホストの Claude 認証情報を共有しながら任意のディレクトリを `/workspace` にマウントして Claude Code を起動する。

apt/pip パッケージは `.c3c/`（後述。旧名 `.claude-container.d/` は v16 で読み取りを廃止した）でプロジェクトごとに指定でき、本リポジトリ自体にはプロジェクト固有のパッケージを持たせない。

- [前提](#前提)
- [使い方](#使い方)
- [起動前チェック（--check）](#起動前チェック--check)
- [環境変数](#環境変数)
- [IPv6 を任意で有効にする](#ipv6-を任意で有効にする)
- [ホストの指示ファイルとスキルをコンテナ内で解決する](#ホストの指示ファイルとスキルをコンテナ内で解決する)
- [利用側プロジェクトの設定](#利用側プロジェクトの設定)
- [GitHub トークンの配線](#github-トークンの配線)
- [MCP サーバーの追加](#mcp-サーバーの追加)
- [Codex CLI をセカンドオピニオンとして使う](#codex-cli-をセカンドオピニオンとして使う)
- [c3c 入口](#c3c-入口)
- [アーキテクチャ](#アーキテクチャ)
- [イメージの変更](#イメージの変更)
- [コンテナ間の永続化](#コンテナ間の永続化)
- [何ができて何ができないか（git / gh / PAT / hook 早見表）](#何ができて何ができないかgit--gh--pat--hook-早見表)
- [セキュリティモデル](#セキュリティモデル)
- [Podman 固有の注意](#podman-固有の注意)
- [変更後の確認](#変更後の確認)
- [表記](#表記)
- [バージョニング](#バージョニング)
- [参考](#参考)
- [ライセンス](#ライセンス)

## 前提

- [Podman](https://podman.io/) および `podman-compose`
- ホストの取得処理に `curl`、`jq`、GNU coreutils の `timeout`
- 起動前のビルドの材料の置き場の検査に GNU findutils の `find`（ビルドしない起動と `--check` でも使う）
- ビルドの設定ファイル（`.c3c/` のものと、同梱の既定値）をビルドの材料へ写すのに GNU coreutils の `dd`
- 残存イメージの診断・清掃にホストの Python 3.9 以上とローカル Podman（`rmi --no-prune` / `ps --external` 対応版）
  - 実機検証は Podman 5.8.6。非対応オプションや未知の JSON 形式は清掃を失敗として報告し、強制削除へ切り替えない。
- ホストに `~/.claude.json`（Claude Code の設定。`CLAUDE_CONFIG_DIR` を設定した場合はその基点の `.claude.json`）が通常ファイル（通常ファイルへの symlink も可）として存在すること。ホストで Claude Code に一度ログインすれば作られる。欠けている・壊れた symlink・ディレクトリ・通常ファイル以外のときは、通常起動と `--check` が compose より前に `ERROR` で止まる（[`#159`](https://github.com/jj1xgo/c3c/issues/159)。以前は podman が空のディレクトリを作り、`crun: ... Not a directory` の rc=126 で分かりにくく失敗していた）

## 使い方

公開リポジトリは [jj1xgo/c3c](https://github.com/jj1xgo/c3c)（旧名 `jj1xgo/claude-container`）。origin が旧 `jj1xgo/claude-container` を指す既存 clone では、そのリポジトリ内で origin を更新する。

```bash
# HTTPS の場合
git remote set-url origin https://github.com/jj1xgo/c3c.git
# SSH の場合は上のコマンドに代えて次を使う
# git remote set-url origin git@github.com:jj1xgo/c3c.git
git fetch origin
```

ローカルの checkout ディレクトリ名や、checkout 内の `c3c` を指す既存の起動用 symlink はそのまま使える（削除済みの旧実行ファイル `claude-container` を指す symlink は後述「旧コマンドからの移行」）。旧 URL の転送は GitHub が提供するが、旧リポジトリ名を再利用すると失われる（[GitHub の改名仕様](https://docs.github.com/en/repositories/creating-and-managing-repositories/renaming-a-repository)）。

```bash
# 任意のディレクトリで Claude Code を起動
./c3c /path/to/project

# イメージを強制リビルドして起動
./c3c -b /path/to/project

# Claude を bypass mode（--permission-mode bypassPermissions）で起動する（既定は auto mode）
./c3c --bypass /path/to/project

# そのプロジェクトのイメージ・ネットワーク・ビルドコンテキストを削除して終了
./c3c --clean /path/to/project

# 全プロジェクト分のイメージ・ネットワーク・ビルドコンテキストを削除して終了
./c3c --clean

# 起動せず設定を診断（引数なしなら起動台帳の全プロジェクトを一括診断）
./c3c --check
./c3c --check /path/to/project

# 削除済みパスに対応する、確認済みのイメージだけを清掃する（台帳は保持）
./c3c --check --clean-missing
./c3c --check --clean-missing /path/to/deleted-project
```

入口は通常ファイルの `c3c` だけで、起動するのは Claude Code。ディレクトリを省くと現在のディレクトリを使う（詳細は後述「[c3c 入口](#c3c-入口)」）。v21 までの CLI の選択の書き方は v22 で外し、案内を出して終了コード 2 で止まる（後述「[v21 からの移行（v22）](#v21-からの移行v22)」）。旧入口 `claude-container` は削除済み。旧実行ファイルを指していた symlink・wrapper は `c3c` へ向け直す必要があり、向け直した後は旧名で呼んでも `c3c` と同じ解釈になる（後述「[旧コマンドからの移行](#旧コマンドからの移行)」）。

```bash
# インストール例（PATH 上に symlink を置く。相対・絶対・多段のどれでもよい）
ln -s /path/to/checkout/c3c ~/.local/bin/c3c

# 起動（ディレクトリ省略時は現在のディレクトリ）
c3c /path/to/project
c3c
# 診断・清掃
c3c --check
c3c --check /path/to/project
c3c --clean /path/to/project
```

スクリプトはシンボリックリンク経由でも動作する（`c3c` を指していれば旧名 `claude-container` を含むどの呼出名でも、実ファイルまで symlink を辿ってから自身のディレクトリを解決する。絶対・相対・多段リンク、PATH 経由、`bash ./c3c` のいずれも同じ基点になり、解決できない場合は起動前にエラーで止まる）。異なるターゲットプロジェクトを交互に起動・リビルドしても互いのイメージ・ビルドコンテキストを上書きしない（後述「アーキテクチャ」参照）。同時に別々のプロジェクトを起動することもできる。

通常起動には実在してアクセスできるディレクトリが必要で、不正なパスは `ERROR:` で案内する。`--clean <ディレクトリ>` は、削除済みでも起動台帳（`~/.local/state/c3c/projects`）に同じ絶対パスが残っていれば実行できる。相対パス・`.`・`..`・末尾の `/` は正規化し、シンボリックリンクの綴りは起動時と同じものを使う（リンク先の実体パスとは別プロジェクト扱い）。先頭が `//` の綴りで起動したプロジェクトは対象外（bash は先頭の `//` を保持し `realpath` は `/` に畳むため、削除後の照合が一致せずエラーで停止する）。台帳にない削除済みパスや、改行を含む削除済みパスからは清掃対象を推測せず、エラーで停止する。実在するディレクトリのパスに含まれる改行は（末尾の改行も）そのまま対象にし、末尾の改行を落として改行の無い同名のディレクトリと取り違えない。改行を含むパスは起動台帳に記録せず（WARNING）、`--clean <ディレクトリ>` も台帳の段だけを飛ばす（台帳のファイルがあれば WARNING を出す。ほかの清掃は行う）。古い版が改行を含むパスを台帳に 2 行以上に割って書いた行は、ふつうの行と見分けられないので直さない。最後の成分の途中か初めに改行があり、そこから作ったプロジェクト名に改行が残ると（残らない名前もあり、そのときは止まらない）、イメージの名前に使えないので、起動・`-b` はビルドの材料を置く前に `ERROR:` で止まり、`--check` も失敗になる（`--clean <ディレクトリ>` はできる。[#467](https://github.com/jj1xgo/c3c/issues/467)）。`--check <ディレクトリ>` のイメージ診断は改行を含むパスで失敗する（[#308](https://github.com/jj1xgo/c3c/issues/308)）。現在のディレクトリを特定できない場合（cwd が削除済みで環境の `PWD` も無いか空）も、相対パスからは対象を推測せず、絶対パスの指定を求めてエラーで停止する。cwd が削除済みのまま `.`・`..` を指定した場合も同様で、bash は削除済み cwd からの `cd .` を成功させ `pwd -L` が `.` をそのまま返すため、通常起動・`--clean`・`--check` のいずれも `.` の幽霊名で清掃・台帳記録・診断を始めず、絶対パスの指定を求めてエラーで停止する。同じ状態でも `--clean <存在しない子ディレクトリ名>` は、環境の `PWD` と結合した絶対パスが起動台帳にあれば、それを対象にして進む（`resolve_project_directory()` の台帳照合の分岐）。環境の `PWD` が無いか空なら止まる（前述）。実在する相対パス（`.`・`..`・`../<隣>` 等）は `pwd -L` が相対のまま返すため、この場合も止まる。`.`・`..` は利用者の意図が曖昧なので絶対パスを求める（[`#127`](https://github.com/jj1xgo/c3c/issues/127)）。対象のイメージ・ネットワーク・ビルドコンテキスト・MCP 承認記録・台帳エントリを清掃するほか、従来どおり最後に dangling イメージ全体を整理する。

`CDPATH` を使って相対パスから起動したプロジェクトを削除した場合は、起動台帳に記録された絶対パスを `--clean` に指定する。削除済みパスの復元では `CDPATH` を探索しない。

### 旧コマンドからの移行

旧入口 `claude-container` の実行ファイルは削除済み（旧入口を残した最後のメジャー版は v11 系。廃止予告と移行診断は v11.1.0 で提供した）。`c3c` が唯一の入口である。

- 削除済みの `<checkout>/claude-container` を指していた symlink・wrapper・alias は、リンク先が無くなるため起動できない（シェルの「No such file or directory」で止まり、launcher の案内は出ない）。`<checkout>/c3c` へ向け直す。
- `c3c` を指す旧名の symlink・alias から呼んだ場合は起動できるが、引数解釈は `c3c` と同じになる（無指定なら Claude、旧 parser は復活しない）。

PATH 上の入口を checkout の `c3c` に向け、alias・wrapper・Makefile・CI・cron 等の呼び出しを次の表で更新する。

| 旧呼び出し | 移行後 |
| --- | --- |
| `claude-container <dir>` | `c3c <dir>` |
| `claude-container -b <dir>` | `c3c -b <dir>` |
| `claude-container --agent codex <dir>` | 無い（v22 で外した。Codex の対話はホストで起動する） |
| `claude-container --agent codex --read-only <dir>` | 無い（同上） |
| `claude-container --check [<dir>...]` | `c3c --check [<dir>...]` |
| `claude-container --agent codex --check <dir>` | `c3c --check <dir>` |
| `claude-container --clean [<dir>]` | `c3c --clean [<dir>]` |
| `claude-container --check --clean-missing` | `c3c --check --clean-missing` |

従来の Claude 固定の呼び出しは `c3c <dir>` にする（v22 の `c3c` は Claude Code だけを起動する。v21 までの `c3c claude` / `c3c codex` の書き方は案内を出して止まる。後述「[v21 からの移行（v22）](#v21-からの移行v22)」）。`claude` / `codex` という相対ディレクトリは `./claude` / `./codex`、先頭が `-` のパスは `--` の後に指定する。通常起動のディレクトリは最大1件で、未知オプションは拒否する。

`--check` は入口移行の案内（v21 までの `c3c claude` / `c3c codex` の書き方は v22 で外した。外部の呼び出しのうち、Claude Code を起動していたものは `c3c [オプション] [<ディレクトリ>]` へ直し、Codex を起動していたものは外す。`c3c codex --check <dir>` は `c3c --check <dir>` へ直す）を表示する。外部のスクリプト・alias・PATH を自動走査する機能ではなく、案内が出ないことは利用側すべての移行完了を意味しない。

切替後は `c3c --check` と起動を確認する。問題があれば、旧入口を残した v11 系（v11.1.0 以降）の checkout に戻す。v11 系に戻したときは、v21 までの書き方（`c3c claude <dir>` など）で起動する。設定・認証・承認記録の削除や再作成は不要（コマンド削除だけを戻す場合の話。v16 の移行を済ませた後に v15.0 以前へ戻したときの挙動は、後述の移行節の「v15.1 系へ戻したとき」を参照）。旧設定 `.claude-container.d/` や内部の保存先（env キー、state directory、イメージ label）はこのコマンド削除とは別の話で、旧名の識別子の改名は後述「[旧名 claude-container からの移行（v16）](#旧名-claude-container-からの移行v16)」で扱う。


### v26 からの移行（ビルドの材料の置き場の中を指す設定）

c3c の checkout の `.build-context`（ビルドの材料の置き場）の中を設定が指しているとき、起動を止めるようにした。前の版は、`-b` と `--clean` で、そこに在る利用者のファイルを上書きするか消していた。更新したら `c3c --check`（一度も起動していないプロジェクトは `c3c --check <ディレクトリ>`）を走らせ、次の `ERROR:` が無いかを見る。

| 形 | この変更の後 | 直し方 |
| --- | --- | --- |
| `GITCONFIG_FILE`・`SECRETS_DIR`・`EXTRA_MOUNT`・`SHARED_MOUNT`・`AGENTS_DIR`・`HOME_MOUNT_RO`、対象のディレクトリ、`.c3c`、`.c3c/env`、`~/.claude`・`~/.claude.json`（`CLAUDE_CONFIG_DIR` を設定したらその下）のどれかが、置き場自身か、その中を指す（symlink なら、先で見る。`.c3c/env` は、先がまだ無い symlink も） | 起動・`-b` が、設定の名前と場所を示した `ERROR:` で止まる。`--check` も失敗になる | ファイルかディレクトリを置き場の外へ移し、設定（symlink なら、その先）を書き直す。**前の版の `c3c -b`・`c3c --clean` を、移す前に走らせない**（消えるか、上書きされる） |
| `~/.local/state/c3c`（c3c の記録の置き場。`HOME` で決まる）か、`TMPDIR`、`/tmp` の実体が、置き場自身か、その中にある。または、これらか置き場自身のパスを、symlink のループなどで解決できない | 起動・`-b`・`--check`・`--clean`（どれも、対象のディレクトリの有無によらず）が、何かを書くか消す前に `ERROR:` で止まる | 置き場の外へ移す。置き場自身が symlink のループなら、その symlink を取り除く |
| `TMPDIR` が相対パス（`~` で始まる字のまま渡ったものも）か、起動用ファイル（`BASH_ENV`）の `declare -n` で、ほかの変数を指している | どの操作も、何かを書くか消す前に `ERROR:` で止まる（前の版は、相対パスを、c3c を呼んだ場所か、対象のディレクトリから見ていて、使う所ごとに違うことがあった） | `declare -n` が在れば外し、使いたいディレクトリを、絶対パスで指定する。`/tmp` でよければ、`TMPDIR` の指定を外す |
| 置き場に、利用者が自分のファイルを置いている | `--clean` は、c3c が置く名前のファイルだけを消し、ほかは残して場所を知らせる（それだけでは失敗にしない）。c3c と同じ名前（`packages.txt` など）のファイルは、見分けられないので、`-b` で置き換わることがあり、`--clean` で消える | 置き場には自分のファイルを置かない |

### v25 からの移行（`.c3c/` の中のビルドの設定ファイルの symlink）

`.c3c/` の中のビルドの設定ファイルが symlink のとき、先を使わずに止めるようにした。更新したら `c3c --check`（一度も起動していないプロジェクトは `c3c --check <ディレクトリ>`）を走らせ、次の `ERROR:` が無いかを見る。`.c3c/` そのものをディレクトリへの symlink にする形は、今までどおり使える。

| 形 | この変更の後 | 直し方 |
| --- | --- | --- |
| `.c3c/` の中の `packages.txt`・`requirements.txt`・`allowed-domains.txt`・`node-version.txt`・`codex-version.txt`・`allowed-ports.txt`・`apt-sources.txt`・`base-image.txt` のどれかが symlink（先がどこか、先が在るかは見ない） | 起動・`-b` が、symlink のファイルを全部並べた `ERROR: ビルドの設定ファイルが symlink です` で止まる（ビルドしない起動も）。`--check` は同じ `ERROR:` を出し、そのプロジェクトの残りの診断をせずに失敗とし、次のプロジェクトへ進む | symlink を取り除く。先の中身を使っていたなら、中身を見て確かめてから、同じ名前の通常のファイルとして置く。先が無いか、`/dev/null` かディレクトリなら、今までも使われていなかったので、取り除くだけでよい。複数のプロジェクトで同じ設定を使いたいなら、ファイルごとでなく、`.c3c/` をディレクトリごと symlink にする |

### v24 からの移行（HOME と `~/`、つなぐ場所の重なり）

c3c を起動するシェルの `HOME` の形を初めに確かめ、`~/` で始まる値の読み方を 1 つにそろえた（[#371](https://github.com/jj1xgo/c3c/issues/371)・[#370](https://github.com/jj1xgo/c3c/issues/370)）。`HOME` がふつうの絶対パスで、名前に `&` も、2 つ以上続く `\` も無ければ、この 2 つでは何も変わらない。

| v24 まで | この変更の後 | 見つけ方と直し方 |
| --- | --- | --- |
| `HOME` が相対パスか、途中に `..` の段がある: c3c が検査した `~/.claude` と違う場所の `~/.claude` をつなぐことがあった。空か未設定: `/` の下を見るか、bash の `unbound variable` だけで止まっていた | 起動・`-b`・`--check`・`--clean` のどれも、何も書かず何も消さずに `ERROR: HOME` で止まる（終了コード 1。`--help` と引数の誤りは今までどおり） | `c3c --check` が `ERROR: HOME` で止まる。`HOME` を、途中に `..` の段が無い絶対パスに直す（`HOME` を書き換えて c3c を呼ぶ wrapper・cron・systemd の設定を見る） |
| `HOME` の名前に `&` か、2 つ以上続く `\` があるときの、`CODEX_DIR`・`CLAUDE_CONFIG_DIR`・`AGENTS_DIR`・`HOME_MOUNT`・`HOME_MOUNT_RO`・シェル環境の `CODEX_HOME` の `~/`（bash 5.2 以降）: 別の場所と読み、つなぐ場所が違うか、重なりの検査が外れていた | 正しい場所と読む。今まで外れていた重なりの検査も効く | つなぐ設定の正しい場所に何も無いか、止める重なりがあれば、`c3c --check <dir>` が `ERROR:`（`CODEX_HOME` は重なりを比べるだけなので、その場所が無いことでは止まらない）。別の場所に物が在ったときは分からないので、`&` を `~/` に替えた場所（`HOME` が `/home/a&b` なら `/home/a~/b`）に使っていたものが無いかを見る。名前に `\` もあるときは、`\&` は `&` に、`\\` は `\` に替わった場所を見る（`/home/a\\b` なら `/home/a\b`） |

`CODEX_DIR`・`HOME_MOUNT`・`HOME_MOUNT_RO` が、c3c の守っている場所と重なるときも、起動・`-b`・`--check` が `ERROR:` で止まる（[#369](https://github.com/jj1xgo/c3c/issues/369)。比べる場所の一覧は「ホストの HOME 配下を `~` の同じ位置につなぐ」節）。更新したら `c3c --check <dir>` を走らせ、次の `ERROR:` が無いかを見る。専用のディレクトリ（例: `~/.codex-container`）を `CODEX_DIR` にし、`CLAUDE_CONFIG_DIR`・`HOME_MOUNT`・`HOME_MOUNT_RO` を使っていなければ、当たりうるのは、初めの行、途中の段の 2 つの行、終わりの行だけ。表の「途中の段」は、設定の値や比べる相手のパスから、その実体に着くまでに通る symlink と、`..` で出るディレクトリを指す。

| 止まる設定 | `ERROR:` の見分け方 | 直し方 |
| --- | --- | --- |
| `CODEX_DIR` が、`~/.claude`・`~/.claude.json`（`CLAUDE_CONFIG_DIR` を設定したらその下。symlink ならその先も）・`AGENTS_DIR`・`SECRETS_DIR`・`GITCONFIG_FILE`・c3c の checkout・`~/.local/state/c3c` のどれかと重なる（同じか、含むか、その中にある）か、そこへ向かう途中の段を含む | `CODEX_DIR=` で始まり、相手の名前とパスが出る | `CODEX_DIR` を、重ならない専用のディレクトリに変える |
| `CLAUDE_CONFIG_DIR` を設定していて、`CODEX_DIR`・`HOME_MOUNT`・`HOME_MOUNT_RO` が元の `~/.claude`・`~/.claude.json`（symlink ならその先も）と重なるか、`CODEX_DIR`・`HOME_MOUNT` が元の `~/.claude` の `:ro` 保護 13 項目の symlink の先と重なる。それぞれへ向かう途中の段を含むときも同じ | 「元の ~/.claude」と出る | 重ならないディレクトリに変える |
| c3c がつなぐ場所（`CODEX_DIR`・`SECRETS_DIR`・`AGENTS_DIR`・`GITCONFIG_FILE`・`EXTRA_MOUNT`・`SHARED_MOUNT`・`HOME_MOUNT`・`HOME_MOUNT_RO`・`CLAUDE_CONFIG_DIR` の値、起動時に渡すディレクトリ、`~/.claude`、`~/.claude.json`、`~/.local/state/c3c`）へ向かう途中の段が、`~/.claude`（`CLAUDE_CONFIG_DIR` を設定したらその下の `.claude`）・`CODEX_DIR`・`HOME_MOUNT`・書き込みでつなぐ先そのもののどれかの中にある（基点の `.claude.json` へ向かう段が、この中で基点の `.claude` の中だけにあるときは、表の下の警告になる）。例: `HOME_MOUNT=~/work` で、`~/work/link → ~/work/proj` を使った `c3c ~/work/link` | つなぐ場所の名前（起動時に渡すディレクトリは `作業ディレクトリ`、`~/.claude` は `基点の .claude`、`~/.claude.json` は `基点の .claude.json`）と「へ向かう解決の途中の段」が出る | symlink をその外に置くか、値に実体のパスを書く（例では `c3c ~/work/proj`）。起動時に渡すディレクトリのパスを変えると、別のプロジェクトとして扱うので、プロジェクト名が変わり、イメージの作り直し、MCP などの承認のやり直しが要り、コンテナの中の Claude Code の会話の記録の置き場も変わる。`HOME_MOUNT`・`HOME_MOUNT_RO` は、コンテナの中のマウント先もそのパスに合わせて変わるので、使う側のパスも直す |
| つながないが、ホストの Claude Code と Codex が読む場所（`CLAUDE_CONFIG_DIR` を設定していれば元の `~/.claude` とその 13 項目、いつでも `~/.codex` とシェル環境の `CODEX_HOME`、それぞれの `auth.json`・`config.toml`・`plugins/cache`）か、c3c の起動用の symlink（`~/bin/c3c` など、`c3c` を呼んだパス）へ向かう途中の段が、基点の `.claude` の中にある（起動用の symlink は `CODEX_DIR`・`HOME_MOUNT` の中も。ほかの場所へ向かう `CODEX_DIR`・`HOME_MOUNT` の中の段は、今までどおり、その 2 つの検査が止める）。例: `~/.codex → ~/.claude/step → ~/data/codex` | `元の ~/.claude`・`ホストの Codex の設定`・`c3c の起動用の symlink` のどれかと「へ向かう解決の途中の段」が出る | symlink を書ける場所の外に置く |
| 比べる相手を解決できない（symlink のループなど）。`CODEX_DIR` があれば、`~/.claude`・c3c の置き場など。`CODEX_DIR`・`HOME_MOUNT`・`HOME_MOUNT_RO` のどれかと `CLAUDE_CONFIG_DIR` があれば元の `~/.claude`・`~/.claude.json` も、`CODEX_DIR` か `HOME_MOUNT` と `CLAUDE_CONFIG_DIR` があれば元の 13 項目も | 「解決できません」と出る。`AGENTS_DIR`・`.claude.json`・`CLAUDE_CONFIG_DIR` などの設定そのものが誤っているときは、その設定の `ERROR:` が出る。ほかの理由（`CODEX_DIR` との重なりなど）が残っていても、表示されないことがある | 名前の出たパスの symlink か設定を直す。`ERROR:` が無くなるまで、直すたびに `--check` を繰り返す |

途中の段が作業ディレクトリ・`EXTRA_MOUNT`・`SHARED_MOUNT` の中にあるときと、基点の `.claude.json`（`CLAUDE_CONFIG_DIR` を設定していれば、元の `~/.claude.json` も）へ向かう途中の段が基点の `.claude` の中にあるときは、止まらずに、同じ形の `WARNING:` が出る（`--check` は、ほかに失敗する検査が無ければ `WARN` で終わる）。直し方は同じ。ただし、同じ場所へ向かう道のどこかに、上の表の「止まる」に当たる段が 1 つでもあれば、起動は `WARNING:` を出さずに止まる（同じ段が両方に当たるときも同じ）。`--check` は止まる所の後も残りを調べるので、同じ道の `WARNING:` も出ることがあり、`FAIL` で終わる。基点は、`CLAUDE_CONFIG_DIR` を設定したらそのディレクトリ、なければ `HOME`。

書ける場所そのものの重なりと、ホストの Claude Code と Codex が読む場所か c3c の起動用の symlink へ向かう段でも、止まらずに `WARNING:` が増える（[#369](https://github.com/jj1xgo/c3c/issues/369)。これだけなら、起動はでき、`--check` は `WARN` で終わる。ほかの検査が止める構成では、今までどおり止まる）。今まで何も出なかった次の形で出る。見つけ方は `c3c --check <dir>`。重なりの行は、重ならない場所に変えれば消える。重ねるつもりで使っているなら、そのままでもよい（コンテナからその場所に書ける）。

| 増える `WARNING:` | 直し方 |
| --- | --- |
| `EXTRA_MOUNT` に書いたファイルが、`~/.claude`・`AGENTS_DIR`・`HOME_MOUNT`・`HOME_MOUNT_RO` の中にある | そのファイルを、重ならない場所に写して指定する |
| `~/.claude.json`（symlink ならその先）が、作業ディレクトリ・`EXTRA_MOUNT`・`SHARED_MOUNT`・`AGENTS_DIR`・13 項目のどれかと重なる | symlink の先を、それらの外に置く |
| `CLAUDE_CONFIG_DIR` を設定していて、元の `~/.claude`・その 13 項目の symlink の先・`~/.claude.json` が、作業ディレクトリ・`EXTRA_MOUNT`・`SHARED_MOUNT`・基点の `.claude`・`.claude.json` のどれかと重なる（基点と同じ場所なら出ない。基点の `.claude` とは、項目の先が基点の 13 項目と同じか、その中なら出ない） | つなぐ場所か symlink の先を、重ならない場所に変える |
| `~/.claude` がまだ無いときの `--check` と、`HOME`・`CLAUDE_CONFIG_DIR`・`AGENTS_DIR` を `//` で始めたとき: 今まで見落としていた重なりも出る | 重ならない場所に変える |
| 「解決できず」と出る: `CLAUDE_CONFIG_DIR` を設定していて、元の `~/.claude`・その 13 項目・`~/.claude.json` が symlink のループなど | 名前の出た symlink を直す |
| 「途中の段」と出る: 元の `~/.claude`・その 13 項目・`~/.claude.json`（`CLAUDE_CONFIG_DIR` を設定したとき）か、`~/.codex`・`CODEX_HOME` とその中の 3 項目か、c3c の起動用の symlink へ向かう段が、作業ディレクトリ・`EXTRA_MOUNT`・`SHARED_MOUNT` の中にある。元の `~/.claude.json` は、基点の `.claude` の中の段も | symlink を書ける場所の外に置く |
| 「途中の段が書ける場所の中にあるかを調べられません」と出る: 上の行の場所が symlink のループなどで解決できない | 名前の出た symlink を直す |
| 「途中の段を調べられません」と出る: シェル環境の `CODEX_HOME` が相対パス | 絶対パスか `~/` 始まりに直す |

`CDPATH` を使う相対パスで起動するとき、`CDPATH` か渡すパスに `..` があるか、`CDPATH` に `~` と `~/…` 以外のチルダの形（`~-` など）があれば、通る道を決められないので止まる。絶対パスか `./` で始まるパスで指定する。

c3c がホストで自分のために使う場所の名前が symlink のとき、先を使わないようにした。更新したら `c3c --check` を走らせ、次の表の文が出ないかを見る。見るのは名前そのものの種類だけで、先がどこか、先が在るかは比べない。`~/.local/state/c3c` そのものの symlink は、今までどおり使える。

| 形 | この変更の後 | 直し方 |
| --- | --- | --- |
| 起動台帳（`~/.local/state/c3c/projects`）が、symlink か、通常ファイルでない | 台帳を使わない。起動は `WARNING:` を出して続き、`--check` は `[FAIL]`（終了コード 1）、`--clean <dir>` は台帳の行を消さずに `WARNING:`（操作ごとの動きは「[通常診断の契約](#通常診断の契約)」節の「起動台帳」の項） | 取り除く。次の起動で新しく作る。中身を残すなら、symlink の先のファイルを `~/.local/state/c3c/projects` へ移す |
| 承認の記録のファイル（`~/.local/state/c3c/mcp-approvals/<PROJECT_NAME>`、`…/claude-project/<PROJECT_NAME>.json`）が symlink | 使わずに、未承認として扱う。起動と `--check` が `WARNING:` を出す。その記録に対応する確認の対象（`mcp-approvals/<PROJECT_NAME>` なら MCP の stdio 型サーバー、`claude-project/<PROJECT_NAME>.json` なら Claude の project 設定）が在る起動では、その確認の画面がもう一度出る（端末が無ければ、Claude の project 設定では止まり、MCP ではコンテナの中の確認に任せる）。対応する対象が無ければ、その記録については警告だけを出す。もう一方の対象が在れば、その確認は、その承認の状態のとおりに行う（未承認で端末が無ければ、Claude の project 設定の確認で止まる） | 取り除く。確認の画面で `y` と答えると、通常のファイルの記録に置き換わる（先のファイルは変えない） |
| 承認の記録の置き場の途中（`~/.local/state/c3c/mcp-approvals`、その下の `claude-project`）が、symlink か、ディレクトリでない。そこか、そこまでの途中（`~/.local/state/c3c` が symlink なら、その先への途中も）に入る権限（`x`）が無く、中を確かめられない | どのプロジェクトの起動・`-b` も `ERROR:` で止まり、`--check` も同じ `ERROR:` を出して終了コード 1（`~/.local/state/c3c` 自身に入る権限が無いだけで、起動がその許可を 700 に直せるときは、直して続き、`--check` だけが失敗する。ほかの利用者の所有などで直せなければ、起動も止まる） | 取り除く。次の起動で確認してから作り直す。残すなら、symlink の先のディレクトリをその場所へ移す。権限が無いときは、入れないディレクトリに入る権限を付ける（c3c の置き場なら `chmod 700`） |
| ビルドの材料の置き場（c3c の checkout の `.build-context`、`.build-context/<PROJECT_NAME>`）が、symlink か、ディレクトリでない。`.build-context/<PROJECT_NAME>` の直下に、通常ファイルでないものが在る。権限が無く、中を確かめられない | 起動・`-b` が `ERROR:` で止まり、`--check` も失敗になる（`.build-context` 自身なら、どのプロジェクトでも） | `.build-context` を別のディスクへの symlink にしているなら、symlink を取り除き、c3c の checkout ごとそのディスクへ移す（`c3c` を呼ぶ symlink も付け替える）。ほかは、中を確かめ、自分で置いたファイルが在れば `.build-context` の外へ移してから、取り除く。c3c が置いたものは次のビルドで作り直すので、移さなくてよい。権限が無いときは、`chmod 700` で直す |
| c3c の checkout の固定のファイル（`compose.yml`・`Dockerfile.claude`・`packages.txt` など、c3c が使う checkout 直下のファイル）が symlink | どのプロジェクトの起動・`-b` も、symlink のファイルを全部並べた `ERROR:` で止まる。`--check` は同じ `ERROR:` を出し、診断をせずに終了コード 1 で終わる | symlink を取り除き、`git -C <checkout> checkout -- <ファイル>` で元のファイルに戻す。別のディスクに置きたいときは、checkout ごと移す。利用側の設定を変えたいときは、対象プロジェクトの `.c3c/` に置く |

### v23 からの移行（つなぐ場所の設定）

つなぐ場所を書く 4 つの設定（`EXTRA_MOUNT`・`SHARED_MOUNT`・`SECRETS_DIR`・`GITCONFIG_FILE`）の決まりを 1 つにそろえた（[#358](https://github.com/jj1xgo/c3c/issues/358)・[#367](https://github.com/jj1xgo/c3c/issues/367)・[#368](https://github.com/jj1xgo/c3c/issues/368)）。v23 までは、c3c が検査する場所と、podman-compose がつなぐ場所の読み方が違い、別の場所や空のディレクトリが黙ってつながることがあった。この変更の後は、c3c が検査した実体をそのままつなぐ。

| v23 まで | この変更の後 | `c3c --check <dir>` で分かるか |
| --- | --- | --- |
| 相対パス（`EXTRA_MOUNT=../x` など）: 対象プロジェクトでなく、c3c の checkout を基準につないでいた | 止まる。絶対パスか `~/` 始まりに書き直す | `ERROR:` |
| `~` だけと `~user/x`: 値によって動いていた | 止まる。`~/` か絶対パスに書き直す | `ERROR:` |
| `EXTRA_MOUNT` の無いパス: 空のディレクトリを作ってつないでいた | 止まる。先に `mkdir` するか、行を消す | `ERROR:` |
| 実体の名前のコロンと制御文字: 値によって動いていた | 止まる。名前を変える | `ERROR:` |
| symlink の後の `..`（例: `~/link/../x`）: `link/..` を文字で畳んだ先につないでいた | symlink をたどってから上がった先につなぐ。`..` を使わない値に書き直す | 前の行き先を解決できて、今と違うときに `WARNING:`（両方の行き先を出す。起動は止めない） |
| `EXTRA_MOUNT` の、途中の段が無いか、ディレクトリでない `..`（例: `none` が無いときの `/a/none/../x`）: 文字で畳んだ `/a/x` につないでいた | 止まる。`..` を使わない値に書き直す | `ERROR:` |
| HOME の名前に `&` があるときの、`GITCONFIG_FILE`・`SECRETS_DIR`・`SHARED_MOUNT` の `~/`: 別の場所を見ていた | 正しい場所につなぐ | 正しい場所に何も無ければ `ERROR:`。在れば分からない |

前の版が作った空のディレクトリと、実在する別の場所の書き間違いは、`--check` でも見つからない。コンテナの中の `/data` などが空か、思った中身でなければ、値を確かめる。前の版が作った空のディレクトリは、中身を見てから `rmdir` で消す。

この 4 つの設定は、初めの検査で symlink をたどって決めた実体の場所を、コンテナを起動する直前にもう一度確かめる。その間（ビルドや承認の確認など）に、その場所が消えたか、別の場所を指すようになったか、種類（ファイルかディレクトリかなど）が変わっていれば、`ERROR:` で止まる。設定に書いた symlink は読み直さない（間に張り替えても、初めに決めた場所をつなぐ）。同じ場所に同じ種類のものを作り直したとき（`git config --global` が設定ファイルを置き直すなど）は止めない。

### v21 からの移行（v22）

v22 で、CLI の選択（`claude` / `codex` のサブコマンド、`--agent`、`--read-only`）と、コンテナの中で Codex を対話で起動する機能（起動時の MCP 審査を含む）を外した。`c3c <dir>` は、端末の有無や前回の選択によらず Claude Code を起動する。CLI の選択の記憶と初回選択、ホストの Codex plugin の共有（`CODEX_HOST_PLUGINS`）も外した。v21 までの書き方は、ほかの処理より前に案内を出して終了コード 2 で止まる。

| v21 まで | v22 |
| --- | --- |
| `c3c claude [<dir>]`、`c3c --agent claude [<dir>]` | `c3c [<dir>]` |
| `c3c claude -b <dir>`、`c3c claude --bypass <dir>` | `c3c -b <dir>`、`c3c --bypass <dir>`。v21 で Codex を記憶したリポジトリの `c3c --bypass <dir>` は、v21 では「`--bypass` は Claude 専用」で止まった（終了コード 2）が、v22 では記憶を見ないので、イメージとほかの検査の条件が揃えば、権限確認なしのモード（bypass）で Claude Code を起動する。`--bypass` を付けて呼ぶ wrapper やスクリプトは、v21 の止まり方を頼りにしていないか見直す |
| `c3c codex …`、`c3c --agent codex …`、`--read-only` | 無い。Codex の対話はホストで起動する。コンテナの中からは、Claude のセッションから `codex exec` で呼ぶ（「[Codex CLI をセカンドオピニオンとして使う](#codex-cli-をセカンドオピニオンとして使う)」） |
| `c3c codex --check <dir>` | `c3c --check <dir>` |
| CLI の選択の記憶（`~/.local/state/c3c/agent-preferences`） | 使わない。前回 Codex を選んだリポジトリでも、`c3c <dir>` は何も言わずに Claude Code を起動する。`c3c --check` が残った置き場を `[INFO]` で知らせる。消してよい（全消しの `c3c --clean` でも消える。`c3c --clean <dir>` は消さない） |
| `.c3c/env` かシェル環境の `CODEX_HOST_PLUGINS`（ホストの `~/.codex/plugins/cache` を `CODEX_DIR` の内側へ重ねる設定） | 行を消す。空と `0` 以外の値が残っていると、通常の起動と `-b` は `ERROR:` で止まり、`--check` は同じ `ERROR:` を出してほかの診断を続け、1 で終わる。c3c がホストの plugin のキャッシュを `CODEX_DIR` の中へ重ねる共有は無くなり、代わりの設定は無い。Claude のセッションから `codex exec` で呼ぶ Codex は、専用の `CODEX_DIR/plugins/cache` にある plugin だけを読む。`CODEX_DIR/config.toml` に plugin の有効化の行が残っていても Codex は起動する（専用の `CODEX_DIR/plugins/cache` に無い plugin は読み込まれず、ログに `plugin is not installed` の WARN が残る。2026-09-25 に、v22 で外した対話起動〈`c3c codex`〉で、有効化の行を残し `CODEX_DIR/plugins/cache` が空の状態で、codex-cli 0.156.0 で確かめた）。以前の c3c が作った `CODEX_DIR/plugins/cache` の空のディレクトリは、c3c は消さない |
| Codex の MCP 承認記録（`~/.local/state/c3c/mcp-approvals/codex`） | 使わない。`c3c --check` が残った置き場を `[INFO]` で知らせる。消してよい（全消しの `c3c --clean` でも消える。`c3c --clean <dir>` は消さない） |
| ホストの `~/.codex` か、その中の `auth.json`・`config.toml` が、HOME の中の別の場所（例: `~/dotfiles/codex`）への symlink で、`HOME_MOUNT` か `HOME_MOUNT_RO` がその実体を含むか、その中にある（例: `HOME_MOUNT_RO=~/dotfiles`） | 通常の起動と `-b` は `ERROR:` で止まり、`--check` も同じ `ERROR:` を出す。v22 から、ホストの Codex の認証と設定を秘密と認証の置き場として扱い、読み取り専用でもつながないため。つなぐディレクトリを、それらの実体と重ならないものに変える。どれも symlink でなければ影響しない（HOME 直下の `.` で始まる項目は、もともとつなげない） |
| ホストのシェル環境の `CODEX_HOME`（ホストの Codex の設定ディレクトリを `~/.codex` から移す）が HOME の中を指し、`HOME_MOUNT` か `HOME_MOUNT_RO` がそれを含むか、その中にある | 同じく `ERROR:` で止まる。v22 から、`CODEX_HOME` の先を `~/.codex` と同じに守るため（`plugins/cache` は `HOME_MOUNT` だけを止める）。つなぐディレクトリを、`CODEX_HOME` の先と重ならないものに変える。c3c が見るのは、c3c を起動したシェル環境の `CODEX_HOME` だけ。相対パスの `CODEX_HOME` は比べられないので止まる（絶対パスか `~/` 始まりにする） |
| `CODEX_DIR` が、ホストのシェル環境の `CODEX_HOME` と同じディレクトリ（symlink で同じ実体を含む） | 同じく `ERROR:` で止まる。v22 から、`~/.codex` と同じ理由（コンテナから `config.toml` を書けると、ホストで Codex を起動したときにコマンドが走る）で拒否するため。`CODEX_DIR` を専用のディレクトリ（例: `~/.codex-container`）に変える。相対パスの `CODEX_HOME` も、`CODEX_DIR` を使うときは比べられないので止まる（絶対パスか `~/` 始まりにする） |
| `CODEX_DIR` が、ホストの Codex の設定ディレクトリ（`~/.codex` と、ホストのシェル環境の `CODEX_HOME`）を中に含むか、その中にある（例: `CODEX_DIR=~/`、`CODEX_HOME` の親、`~/.codex/container`）。または、その設定ディレクトリの中の `auth.json`・`config.toml`・`plugins/cache` が `CODEX_DIR` の中への symlink（ホストとコンテナで共有する形）か、設定ディレクトリへ向かう途中の symlink が `CODEX_DIR` の中にあるか、設定ディレクトリかその中の 3 項目が解決できない（symlink のループなど） | 同じく `ERROR:` で止まる。v21 は `~/.codex` と同じ実体だけを止めていたが、v22 から、重なる（含む・含まれる）値も同じ理由で拒否するため（比べ方は `HOME_MOUNT` と同じ。後述「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「比べ方」）。`CODEX_DIR` を、重ならない専用のディレクトリ（例: `~/.codex-container`）に変える。共有していた項目は symlink をやめ、コンテナ用に別に置く（`auth.json` の写し方は「[Codex CLI をセカンドオピニオンとして使う](#codex-cli-をセカンドオピニオンとして使う)」の手順 3） |
| `CODEX_DIR` の `..` の前に symlink がある値（例: `~/link/../codex`） | v22 から、symlink をたどってから `..` で上がる、カーネルと同じ物理解決の実体をつなぐ。v21 は `link/..` を文字で畳んだ先をつないでおり、検査した先と別のディレクトリをつなぐことがあった。行き先が v21 と違う値では、通常の起動と `--check` が両方の行き先を書いた `WARNING:` を出す（起動は止めない。`--check` は WARN で終わる）。`..` を使わない値に書き直す |
| [#243](https://github.com/jj1xgo/c3c/issues/243) より前に作り、v21 では Codex だけを起動していたイメージ | `c3c <dir>` は、コンテナの中の `/cd` を止める managed settings の label が無いとして `-b` を求めて止まる（v21 は Codex の起動でこの検査を飛ばしていた）。`c3c -b <dir>` で作り直す |

- `-b` で作り直すまで、境界アセットのドリフトの WARNING が出る。v21 で Claude Code を起動していたイメージなら、作り直さなくても Claude Code は今までどおり起動する。
- `--check` は、残った `CODEX_HOST_PLUGINS` と記録を検出するが、外部のスクリプト・alias・PATH の旧い書き方は探さない。

## 起動前チェック（`--check`）

複数のファミリープロジェクトが本リポジトリを直接参照して稼働している運用（内部運用issue参照）では、破壊的変更（v3.0.0 の旧設定形式削除、v4.0.0 のトークン配線変更等）の後、各プロジェクトの設定を更新しないと起動が fail-closed ガードで停止する。`--check` は起動せずにこれを事前診断し、リビルド・起動前に必要な移行作業を一括提示する。

```bash
# 起動台帳（後述）の全プロジェクトを一括診断
./c3c --check

# 個別のディレクトリを診断（複数指定可）
./c3c --check /path/to/project-a /path/to/project-b
```

通常の `--check` は台帳が空でも残存イメージを調べ、台帳外のイメージ、欠落パスの候補、由来不明の候補を報告する。明示したパスがある場合は、そのパスに対応すると確認できるイメージだけを報告する。Python または Podman がない場合はこの追加診断をスキップする。利用可能でも一覧取得・JSON 解析・台帳検査などに失敗した場合は、プロジェクトの設定診断が成功していても終了コードは非 0 になる。通常診断ではイメージを削除しない。

`--check` は `~/.local/state/c3c` を作らないので、設定の検査の結果が起動と違うことがある。たとえば、そこがまだ無いときに `EXTRA_MOUNT`・`SECRETS_DIR`・`CODEX_DIR` などの設定がそこを指すと、`--check` は無いものとして FAIL にする。起動は検査より前にそこを作るので、作れれば、在るかの検査は通る（[#376](https://github.com/jj1xgo/c3c/issues/376)）。ただし、`CODEX_DIR` がそこを指すか含むときは、重なりの検査で起動も止まる（[#369](https://github.com/jj1xgo/c3c/issues/369)）。

各プロジェクトのイメージがビルドから 30 日を過ぎていれば、`--check` は `WARNING: イメージ … は <N> 日前にビルドされました。…-b で再ビルドしてください。` を出し、結果を WARN にする（通常の起動でも同じ WARNING を出すが、起動は止めない。後述「イメージの変更」の「イメージの古さ」）。

### 欠落パスのイメージ清掃（`--check --clean-missing`）

明示した場合だけ、元の論理絶対パスが欠落し、由来と名前が一致し、稼働中・停止中・ビルド用コンテナから参照されていないイメージを削除する。引数なしなら台帳とイメージの由来ラベルを調べるため、台帳を移動先へ更新した後も、ラベルが残る旧イメージを見つけられる。権限拒否、通常ファイルへの置換、壊れた symlink、検査エラーは欠落として扱わない。旧 symlink 自体を削除した場合は、元の綴りを指定する。改行を含むパスは、`.` / `..` 等の相対指定を解決した後も清掃対象にしない。

現在の名前が `localhost/<project>_claude-auth-workspace:latest` だけのイメージが対象。別名・別タグ付き、名前なし、由来不明・不整合のものは保持する。旧イメージは、台帳の完全一致パスから現在の名前を一意に確認できる場合に限り対象となる。名前なし候補は、由来ラベルから欠落パスを確認できたものだけを個別表示し、それ以外は件数を表示する。詳細は `podman images --all --no-trunc` と `podman image inspect <id>` で確認する。

削除前に対象を表示し、対象ごとに名前・ラベル・パス・参照を再検査する。強制削除や全体 prune は使わず、`rmi --no-prune` で親イメージも保持する。中間イメージ・キャッシュが残るため、ディスク使用量の回収が小さい場合がある。結果には削除成功・対象なし・保留理由・失敗を分けて表示する。**台帳、ネットワーク、MCP 承認記録、ビルドコンテキストは変更しない。** 台帳を保持するので、後から従来の `--clean <path>` も使える（この旧コマンドは全体の dangling prune を伴う）。清掃後も通常の `--check` は欠落台帳パスを FAIL として報告する。清掃モードで対象イメージが既にない場合は正常終了する。由来ラベルから見つかった台帳外の実在ディレクトリも、清掃モードでは通常のプロジェクト診断に回す。

新しいビルドには `io.c3c.project-metadata` / `project-path` / `project-name` ラベルを記録する（v15.1 系は旧名 `claude-container.project-*` も併記していた。v16 は旧名を読まず、由来 label を旧名でだけ持つイメージは清掃の対象外として `[WARN]` で ID と削除の手順を示す）。**ホストの絶対パスはイメージを共有・export した場合にも含まれる。** 既存イメージへの後付けはせず、次回の `-b`、またはイメージが無いときのビルドから付く。Dockerfile の変更による既存のドリフト診断は、従来どおり再ビルドを案内する。改行や先頭 `//` を含むパスは清掃用の由来情報を付けない。

清掃はこのホストのローカル Podman を対象とし、`--remote=false` で接続先の切り替えを防ぐ。未マウントの媒体・切断中の共有上のプロジェクトも欠落と判定されうるため、媒体を接続した状態で実行する。検査と削除は全体として原子的ではないので、同時にビルド・タグ変更・起動・移動を行わない。読み取りの Podman 検査は30秒を上限とし、タイムアウトも失敗として報告する。削除処理には上限を設けず完了を待つ（ストレージ更新中の強制終了を避けるため）。

| 終了コード | 清掃モードの結果 |
| --- | --- |
| `0` | 対象の清掃成功または対象なし。名前なし・由来不明の候補報告だけでは失敗にしない |
| `1` | 診断・削除・消失確認の失敗、必要な依存の不在、対象の参照・別名・由来矛盾・パス検査不能 |
| `2` | `--clean-missing` 単独、`--clean` と `--check` / `--clean-missing` の併用 |

### 通常診断の契約

- **起動台帳**: 通常起動（`--clean`/`--check` を除く）のたびに、対象ディレクトリのホスト絶対パスが `~/.local/state/c3c/projects` へ自動記録される（手動メンテ不要）。`--check` を引数なしで実行すると、この台帳に記録された全プロジェクトを一括診断する。`--clean <directory>` はそのプロジェクトを台帳からも削除し、`--clean`（引数なし）は台帳自体を削除する。改行を含むパスは台帳（1 行に 1 つのパス）に記録せず WARNING を出し、引数なしの `--check` の一括診断の対象にならない。`--clean <directory>` もそのパスでは台帳の段を飛ばす（台帳があれば WARNING を出す。[#308](https://github.com/jj1xgo/c3c/issues/308)）。台帳から削除する一瞬の間は Ctrl-C や端末を閉じたときの信号（INT・HUP・TERM）を受け流し、書き換え用の一時ファイルを置き場に残さない（[#306](https://github.com/jj1xgo/c3c/issues/306)。Ctrl-C・端末を閉じたとき・TERM のどれでも、書き換えの途中に届けば台帳を書き換え終えてから c3c が止まる（書き換えに入る直前に届けば、書き換えずに止まる。ただし c3c の PID だけに送った信号〈`kill <PID>` など〉は書き換えの処理に届かないので、その処理が始まった後〈書き換えの準備中を含む〉に届けば書き終えてから止まる。終了コードは Ctrl-C で 1、端末を閉じたとき 129、TERM 143。[#309](https://github.com/jj1xgo/c3c/issues/309)）。どの場合も、その後の dangling イメージの整理は行わない。止まるのは c3c がその信号を受け取ったときで、`nohup` の下などでその信号を無視した状態で起動された c3c は止まらず、整理まで進む。起動の前に `BASH_ENV` などで HUP・TERM に掛けた trap は、Ctrl-C の trap と同じく c3c が受け継がない）。SIGKILL で止められたときは、台帳の書き換えが c3c の終了の後に終わりうる（その直後に走らせた別の c3c による台帳の変更が取り消されうる。既知の限界）。台帳の名前が symlink（先が無いものも）か、通常ファイルでないもの（ディレクトリ・FIFO など）なら、c3c は台帳を使わない（読まず、書かず、許可も変えない。先のファイルも変えない）。起動は `WARNING:` を出し、そのプロジェクトを記録せずに続ける。`--check` は `[FAIL]` を 1 行出して終了コード 1 で終わる（引数なしの一括診断と、台帳と照らすイメージの一括の診断・清掃〈`--clean-missing`〉はしない。引数で渡したディレクトリの診断は続ける）。`--clean <directory>` は `WARNING:` を出し、台帳の行を消さずに、ほかの清掃を続ける。削除済みのディレクトリは台帳と照らせないので `ERROR:` で止まる。改行を含むパスでは、上の WARNING だけを出す。台帳がほかのファイルとハードリンクでつながっているか、つながっていないことを確かめられないときは、起動は `WARNING:` を出し、そのプロジェクトを記録せずに続ける（つながった先のファイルの中身と許可を変えないため。もう記録してあれば何も出さない。読むことと `--clean` は、ふつうの台帳と同じ。[#466](https://github.com/jj1xgo/c3c/issues/466)）。引数なしの `--clean` は今までどおり、その名前のもの（symlink ならリンクだけ）を消す。`~/.local/state/c3c` そのものの symlink は許す。シンボリックリンク経由と実体パスで起動すると別エントリとして記録される点に注意（`compute_project_name()` のプロジェクト識別基準と同じ）。
- **検査項目**: 設定ディレクトリの選択（`.c3c/` の有無・型と、旧名 `.claude-container.d/` の残存。前述「利用側プロジェクトの設定」節）・旧名の env キー（`CLAUDE_CONTAINER_*`）・旧 state の残存・legacy トークン変数（`GH_TOKEN_FILE` 等）・`EXTRA_MOUNT`/`SHARED_MOUNT`/`SHARED_MOUNT_HOME_ALIAS`/`AGENTS_DIR`/`HOME_MOUNT`/`HOME_MOUNT_RO`/`GITCONFIG_FILE`/`SECRETS_DIR`/`CODEX_DIR` の存在とレイアウト（`noexport/` 残存等）・パーミッション・基点の `.claude.json` の有無と型（前述「前提」）・`packages.txt`/`requirements.txt`/`allowed-domains.txt` の有無・イメージの既ビルド有無と配置 label（`io.c3c.image-layout`。今の c3c とコンテナ内の配置が違うイメージ〈v15 以前のものと、記録の置き場を分ける [#241](https://github.com/jj1xgo/c3c/issues/241) より前のもの〉は `ERROR` 行で `-b` を案内し、結果を `FAIL` にする。`podman` 利用可能な場合のみ）・MCP 監査ゲートの承認状態・`packages.txt`/`requirements.txt` の内容診断。**起動時ガードと内容診断は別モードで動く**: 上記の有無チェック等は通常起動時の fail-closed ガードと同一の関数を共有する（起動だけが先に作るものなどで、結果が違うことはある。この節の初めの例を参照）が、内容診断（`packages.txt`/`requirements.txt` の allowlist 検証）は `--check` 専用の助言診断で、通常起動時の強制点（`Dockerfile.claude` の `RUN`）とは別に呼ばれる。ただし両者は同じ `validate-build-input.sh` を呼ぶため、判定ロジック自体が乖離することはない。
- **非対話・対象リポジトリは不変**: `--check` は TTY 確認を一切行わない（MCP stdio 型サーバーが未承認の場合は「初回起動時に確認プロンプトが出ます」と報告するのみ）。台帳に記録があるが実体が見つからないプロジェクトも FAIL として報告するだけで、台帳を黙って書き換えない。**保証の範囲は「対象リポジトリと `.build-context/` を変更しない」こと**（内容診断は `mktemp` 経由で `/tmp` 配下に作業ファイルを必ず作るため、無限定の「書き込みゼロ」ではない）。
- **Claude project 設定ゲート**（#163、Claude 経路だけ）: `.claude` も `.mcp.json` も無ければ `[OK]` 対象なし。あれば、イメージの `io.c3c.claude-project-audit-protocol` を照合し（未対応は `[FAIL]` と `-b` の案内、未ビルドは `[INFO]`、podman が無ければ `[SKIP]`）、ホストの python3 で `claude-project-audit.py` を参考実行する。承認済みは `[OK]`、未承認・変更ありは `[INFO]`（起動時に確認が出る）、起動時に止まる設定（plugin の有効化・判定できない状態等）とホストに python3 が無い場合は `[FAIL]`。判定はホスト上での参考で、コンテナ内の見え方（symlink 等）と違う場合は起動時の判定が優先される。検査用コンテナは起動せず、確認も記録の書き込みも行わない。後述「リポジトリの Claude 設定の確認」節も参照。
- **終了コード**: 診断対象のいずれかが FAIL の場合は非0、それ以外は0で終了する。`-b` は `--check` と併用しても無視される。診断の前に `PWD` の属性（[`#316`](https://github.com/jj1xgo/c3c/issues/316)）か `HOME` の形（[`#371`](https://github.com/jj1xgo/c3c/issues/371)）で止まったときは、診断を出さずに `ERROR:` と終了コード 1 で終わる。

## 環境変数

**利用側プロジェクト**のルートに `.c3c/env`（後述「利用側プロジェクトの設定」節。旧名 `.claude-container.d/env` は v16 で読み取りを廃止した）を置くと起動前に自動で読み込まれる。読み込まれるのは `KEY=VALUE` 形式の行のうち **下表のキーだけ**で、クォートやシェル展開は解釈されない（ホスト上でのシェル構文の即時解釈を避けるため、意図的に `source` していない）。下表にないキーは export されず `WARNING` を出して無視する（[`#44`](https://github.com/jj1xgo/c3c/issues/44)。`PATH`・`HOME`・`LD_PRELOAD` 等、ホスト側で動くランチャーや podman・git・gh の挙動を変えうるキーをリポジトリ側から書けないようにするため）。また、対象プロジェクト直下の `.env` は compose の変数補間に使わない（`podman compose` を `--env-file /dev/null` で呼ぶ。[`#60`](https://github.com/jj1xgo/c3c/issues/60)）。リポジトリ同梱のファイルから設定できる入口は `.c3c/env` の 1 つだけである（シェル環境から渡した変数は従来どおり有効なので、以前 `env` に書いて効いていた `PATH`・`PODMAN_COMPOSE_PROVIDER`・`CLAUDE_CODE_VERSION` 等はシェル環境へ移すこと。例: `CLAUDE_CODE_VERSION=1.2.3 ./c3c <dir>`）。これはビルド時に焼き込まれる設定ではなく起動のたび毎回読み込まれるランタイム設定なので、変更してもリビルド（`-b`）は不要。

`c3c` は冒頭で allexport（`set -a`）を切り、起動するシェルが export した `SHELLOPTS` を子に渡さない（allexport を受け継いだときに、c3c の内部の変数を `podman` などの子に渡さないため。[`#291`](https://github.com/jj1xgo/c3c/issues/291)）。起動するシェルが `SHELLOPTS` を export していて allexport を受け継いだ場合は、シェル環境で export した `POSIXLY_CORRECT`・`HISTSIZE`・`HISTFILESIZE`・`IGNOREEOF`・`BASH_COMPAT` も子に渡らない（bash が起動時に同じ名前を作るので、親が渡したものと見分けない）。起動するシェルが c3c の内部の変数と同じ名前（例: `name`・`BUILD`。一覧は `c3c` の冒頭の `export -n \` で始まる文）を export していても、その名前は子に渡らない。c3c が明示して渡す値（compose に渡す `ASSET_HASH`・`BASE_IMAGE` など）は c3c の値が渡る（[`#292`](https://github.com/jj1xgo/c3c/issues/292)）。ほかの export した変数は従来どおり渡る。起動するシェルが export した `SHELLOPTS`・`BASHOPTS` の設定（`noclobber`・`noglob` など）は、c3c が実行を始められる限り、c3c の中では効かず、`BASHOPTS` も子に渡さない（[`#299`](https://github.com/jj1xgo/c3c/issues/299)。`extglob` のように解析に効く設定は、c3c が本体を読む時点では効くが、本体はどちらでも同じに読める書き方にしている）。例外は、`xtrace`・`verbose`（`bash -x c3c` で調べるため）と、`posix`・`ignoreeof`・`compat31`〜`compat44`（切ると、シェル環境で export した `POSIXLY_CORRECT`・`IGNOREEOF`・`BASH_COMPAT` が変わるため）。`noexec`・`onecmd` を受け継ぐと c3c は動き出さず、単独なら何も出さずに終了コード 0 で終わる（c3c を呼ぶスクリプトからは、起動に成功したように見える）。ほかの設定と組み合わさると変わる: `noexec` と `verbose` を受け継ぐと、c3c の本体の行が標準エラー出力に出る（終了コードは 0 のまま。`onecmd` と `verbose` では、`BASH_ENV` が無ければ 1 行目の `#!/bin/bash` だけが出る。`BASH_ENV` のファイルがあれば、その行も出て、中身（`set +v` など）によっては 1 行目が出ない）。`onecmd` と `nounset` を受け継ぎ、`BASH_ENV` のファイルが未定義の変数を読むと、bash の `unbound variable` が出て終了コード 1 になる（`noexec` では 1 にならない。c3c の外の bash の動き）。`extdebug` を受け継ぐと c3c が動き出す前に bash が警告を出す。起動するシェルの `BASH_ENV` などで変数 `PWD` に export・trace 以外の属性（`declare -l`・`declare -n`・`readonly` など）が付いていると、c3c は作業ディレクトリやマウント元のパスを正しく扱えないので、通常起動・`--check`・`--clean`・`-b` は最初に `ERROR:` を出して終了コード 1 で止まる（`PWD` を消したうえで、c3c が `cd` で `PWD` を書けるかを確かめられないときも同じく止まる。`--help` と引数の誤りは今までどおり。[`#316`](https://github.com/jj1xgo/c3c/issues/316)）。

| 変数 | デフォルト | 説明 |
|---|---|---|
| `CLAUDE_CONFIG_DIR` | `~` | `.claude.json` と `.claude/` が置かれているディレクトリ。後述「ホストの Claude Code 設定の読み取り専用保護」の基点でもある。絶対パスか `~/` 始まりで指定する（相対パスは起動を中止する）。symlink と `..` は論理 `cd` の後の `pwd -P` で実体にし、実体の名前に制御文字（末尾の改行を含む）があれば起動と `--check` で拒否する（[`#315`](https://github.com/jj1xgo/c3c/issues/315)）。この値へ向かう途中の symlink がコンテナの書ける場所の中にあれば、止まるか `WARNING` が出る（「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「つなぐ場所へ向かう途中の段」） |
| `EXTRA_MOUNT` | `/dev/null` | コンテナ内 `/data` に追加でマウントするホスト側パス。絶対パスか `~/` 始まりで指定する（相対パス、`~` だけ、`~user` は使えない）。symlink と `..` はカーネルと同じ物理解決で実体にしてから渡す。無いパスと、実体の名前にコロンか制御文字（末尾の改行を含む）がある値は、起動と `--check` で拒否する（[`#358`](https://github.com/jj1xgo/c3c/issues/358)）。この値へ向かう途中の symlink がコンテナの書ける場所の中にあれば、止まるか `WARNING` が出る（「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「つなぐ場所へ向かう途中の段」） |
| `SHARED_MOUNT` | `/dev/null` | コンテナ内 `/shared` に追加でマウントするホスト側パス。複数プロジェクトからの共有ディレクトリ参照向け（`EXTRA_MOUNT` と併用可）。絶対パスか `~/` 始まりで指定する（相対パス、`~` だけ、`~user` は使えない）。symlink と `..` はカーネルと同じ物理解決で実体にしてから渡す。無いパスと、実体の名前にコロンか制御文字（末尾の改行を含む）がある値は、起動と `--check` で拒否する（[`#358`](https://github.com/jj1xgo/c3c/issues/358)）。この値へ向かう途中の symlink がコンテナの書ける場所の中にあれば、止まるか `WARNING` が出る（「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「つなぐ場所へ向かう途中の段」） |
| `SHARED_MOUNT_HOME_ALIAS` | `0` | `1` で `SHARED_MOUNT` のディレクトリを、`/shared`（rw）に加えてコンテナ内の `~`（`/home/node`）配下の同じ相対位置と、ホストと同じ絶対パスにも `:ro` で重ねる（後述「ホストの指示ファイルとスキルをコンテナ内で解決する」節）。`SHARED_MOUNT` がホストの `$HOME` 配下で、`$HOME` 直下の項目名が `.` で始まらないことが条件。ホスト絶対パス別名がコンテナの予約領域（下記参照）と重なる場合も拒否する。別名は `SHARED_MOUNT` に書いた綴りから決めるので、`..` を含む綴りも拒否する。未指定・空・`0` は無効。条件を満たさない値と `0`/`1` 以外の値は起動と `--check` で拒否 |
| `AGENTS_DIR` | (unset) | Codex 等のエージェント共通のスキル置き場（通常 `~/.agents`）をコンテナ内 `~/.agents` として `:ro` マウントするホスト側パス。絶対パスか `~/` 始まりで指定する。symlink と `..` はカーネルと同じ物理解決で実体にしてから渡し、実体の名前にコロンか制御文字（末尾の改行を含む）があれば起動と `--check` で拒否する（[`#112`](https://github.com/jj1xgo/c3c/issues/112)）。他の rw マウント（作業ディレクトリ・`EXTRA_MOUNT` 等）と範囲が重なる場合は `WARNING` を出す（`/` を指定した場合を含む。起動は止めない）。ただし `CODEX_DIR` か `HOME_MOUNT` と重なる場合は起動を止める。`~/.claude/agents/`（Claude Code の subagent 定義、後述の `:ro` 保護 13 項目の一つ）とは別物。この値へ向かう途中の symlink がコンテナの書ける場所の中にあれば、止まるか `WARNING` が出る（「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「つなぐ場所へ向かう途中の段」） |
| `HOME_MOUNT` | (unset) | ホストの `$HOME` 配下のディレクトリ 1 つを、コンテナ内の `~`（`/home/node`）配下の同じ相対位置に rw でマウントする（後述「ホストの HOME 配下を `~` の同じ位置につなぐ」節）。絶対パスか `~/` 始まりで指定する。`$HOME` 自体、`$HOME` 直下の `.` で始まる項目の下、`..`・コロン・制御文字、symlink を解決した実体が `$HOME` の外か `.` で始まる項目の下になる値は拒否する。c3c が守っている領域（`~/.claude`・`SECRETS_DIR`・`CODEX_DIR`・ホストの Codex の設定ディレクトリ〈`~/.codex` とシェル環境の `CODEX_HOME`〉・`GITCONFIG_FILE`・`AGENTS_DIR`・c3c の checkout・`~/.local/state/c3c` など。一覧と比べ方は同じ節）を含むか、その中にある値も拒否する。未指定・空は無効。この値へ向かう途中の symlink がコンテナの書ける場所の中にあれば、止まるか `WARNING` が出る（「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「つなぐ場所へ向かう途中の段」） |
| `HOME_MOUNT_RO` | (unset) | `HOME_MOUNT` と同じ値の規則で、ホストの `$HOME` 配下のディレクトリ 1 つを `~` の同じ相対位置に `:ro` でマウントする。秘密と認証の置き場（`SECRETS_DIR`・`CODEX_DIR`・`~/.claude`・`~/.claude.json`〈`CLAUDE_CONFIG_DIR` を設定したらその下と、元の `~/.claude`・`~/.claude.json` の両方〉・ホストの Codex の設定ディレクトリ〈`~/.codex` とシェル環境の `CODEX_HOME`〉と、その中の `auth.json`・`config.toml`。一覧と比べ方は後述「ホストの HOME 配下を `~` の同じ位置につなぐ」節）と重なる値、`HOME_MOUNT` と source かマウント先が重なる（一致・包含）値は拒否する（ほかの守っている領域とは重なりを比べない）。別の rw マウントと範囲が重なる場合は `WARNING` を出す（その経路からは書ける）。未指定・空は無効。この値へ向かう途中の symlink がコンテナの書ける場所の中にあれば、止まるか `WARNING` が出る（「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「つなぐ場所へ向かう途中の段」） |
| `TZ` | ホストから自動検出 | コンテナ内のタイムゾーン |
| `C3C_IPV6` | `0` | `1` で IPv4/IPv6 を併用し両方に許可リストを適用する。未指定・空・0は既存IPv4モード、その他は起動と `--check` で拒否。初回は対応イメージの `-b` が必要（後述） |
| `C3C_NO_FIREWALL` | (unset) | `1` でエグレス制限（後述）を無効化 |
| `GITCONFIG_FILE` | (unset) | コンテナ内 `~/.gitconfig` として read-only マウントするホスト側 git 設定ファイルのパス。未設定なら c3c 同梱の空ファイルを read-only マウントする（後述）。絶対パスか `~/` 始まりで指定する（相対パス、`~` だけ、`~user` は使えない）。symlink と `..` はカーネルと同じ物理解決で実体にしてから渡す。無いパスと、実体の名前にコロンか制御文字（末尾の改行を含む）がある値は、起動と `--check` で拒否する（[`#358`](https://github.com/jj1xgo/c3c/issues/358)）。この値へ向かう途中の symlink がコンテナの書ける場所の中にあれば、止まるか `WARNING` が出る（「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「つなぐ場所へ向かう途中の段」） |
| `SECRETS_DIR` | (unset) | GitHub トークン等のシークレットをコンテナへ持ち込む唯一の機構のホスト側パス（後述「GitHub トークンの配線」節）。絶対パスか `~/` 始まりで指定する（相対パス、`~` だけ、`~user` は使えない）。symlink と `..` はカーネルと同じ物理解決で実体にしてから渡す。無いパスと、実体の名前にコロンか制御文字（末尾の改行を含む）がある値は、起動と `--check` で拒否する（[`#358`](https://github.com/jj1xgo/c3c/issues/358)）。この値へ向かう途中の symlink がコンテナの書ける場所の中にあれば、止まるか `WARNING` が出る（「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「つなぐ場所へ向かう途中の段」） |
| `CODEX_DIR` | (unset) | Codex CLI の認証情報ディレクトリ（`auth.json` 等）をコンテナへ rw マウントするホスト側パス。専用ディレクトリを推奨（後述「Codex CLI をセカンドオピニオンとして使う」節）。絶対パスか `~/` 始まりで指定する（相対パスは起動を中止する）。symlink と `..` はカーネルと同じ物理解決で実体にし、検査もつなぐのもその実体にする。実体の名前に制御文字（末尾の改行を含む）があれば起動と `--check` で拒否する（[`#315`](https://github.com/jj1xgo/c3c/issues/315)）。ホストの Codex の設定ディレクトリ（実ホストの `~/.codex` と、ホストのシェル環境の `CODEX_HOME`）と同じ実体（表記ゆれ・シンボリックリンクを含む）か、重なる（含むか、その中にある）指定は起動を中止する。中の `auth.json`・`config.toml`・`plugins/cache` が `CODEX_DIR` の中への symlink の形、設定ディレクトリへ向かう途中の symlink が `CODEX_DIR` の中にある形、設定ディレクトリかその中の 3 項目が解決できない形も止める（比べ方は後述「ホストの HOME 配下を `~` の同じ位置につなぐ」節の「比べ方」と同じ）。`~/.claude`・`~/.claude.json`・`SECRETS_DIR`・`GITCONFIG_FILE`・`AGENTS_DIR`・c3c の checkout・`~/.local/state/c3c` と重なる指定も、同じ比べ方で起動を中止する（一覧は同じ節の「`CODEX_DIR` の重なり」。[#369](https://github.com/jj1xgo/c3c/issues/369)）。この値へ向かう途中の symlink がコンテナの書ける場所の中にあれば、止まるか `WARNING` が出る（「[ホストの HOME 配下を `~` の同じ位置につなぐ](#ホストの-home-配下を--の同じ位置につなぐ)」の「つなぐ場所へ向かう途中の段」） |

`TZ` は起動スクリプトがホストの `/etc/timezone`（なければ `/etc/localtime` シンボリックリンク）から自動検出する。`.c3c/env` またはシェル環境で明示した場合はそちらが優先される。

c3c 自身を対象プロジェクトとして自己ホスト起動する場合（このリポジトリを直接 `./c3c` の引数に渡す場合）は、`examples/c3c/env.example` をコピーして `.c3c/env` を作成する（サンプルを `.c3c/` 直下に置くと、このリポジトリ自身の設定と混ざるため `examples/` 配下にある）。`SECRETS_DIR` 等ホスト固有のパスを含みうるため `.c3c/env` は gitignore 対象で、リポジトリには example のみをコミットする。同様に、GitHub 公式 MCP サーバー（後述「GitHub トークンの配線」節のレシピ参照）を自己ホスト環境でも使いたい場合は、`.mcp.json.example` をコピーして `.mcp.json` を作成する（`.mcp.json` はメンテナ自身のセッション用実設定のため gitignore 対象）。

## IPv6 を任意で有効にする

既定は IPv4 のみ。IPv6 も使うプロジェクトは `.c3c/env` に次を追加する:

```text
C3C_IPV6=1
```

初回は `./c3c -b /path/to/project` で新しい境界アセットを含むイメージを作る。対応ラベルのない旧イメージでの有効化は、起動と `--check` で再ビルドを案内して停止する。その後の0/1の切り替えはランタイム設定なので、コンテナを終了して起動し直せば反映される。IPv4/IPv6 で `allowed-domains.txt` と `allowed-ports.txt` を共用し、IPv6 でも未許可の宛先・ポートを遮断する。IPv6-only ホストは初期対応の対象外で、IPv4 も使用できることが前提。

有効時は launcher が固定の `compose.ipv6.yml` を追加し、単独 pasta と仮想 IPv6 ゲートウェイ `fe80::1` を使う。Podman/pasta、ホストの IPv6 外向き通信と、ip6tables の hop-limit / REJECT 機能を使えるカーネルが必要。これらが使えない場合は初期化を失敗として停止する。今回確認した環境は rootless Podman 5.8.6 / podman-compose 1.6.0。ホストに IPv6 があっても rootless bridge の外側へ経路が渡らない場合があるため、コンテナ単位に閉じた pasta を使う。ホスト・ルーター・WARP の設定は自動変更しない。起動時には経路、IPv6 有効状態、ip6tables、`api.anthropic.com` の IPv6 HTTPS 接続と禁止先の遮断を検査し、失敗したら起動を止める。このうち経路・IPv6 有効状態・ip6tables と、GitHub meta の IPv6 の範囲・許可ポートは、IPv4 のルールを作り直す前に確かめる（#237）。`--check` は設定値だけを検査し、ネットワーク作成や実疎通は行わない。

既定の IPv4 モードは既存 bridge のまま。有効時は共有 bridge を再利用せず、pasta はコンテナ終了時に片付く。過去の bridge は必要なら既存の `--clean <project>` で整理する。pasta で検出する IPv4 ゲートウェイは物理側ルーターの場合があり、bridge のゲートウェイと同じホストサービスの別名ではない。Podman は既定で `--no-map-gw` を指定し、ゲートウェイからホスト loopback への写像を無効にする（[Podman のネットワーク仕様](https://docs.podman.io/en/v5.8.0/markdown/podman-run.1.html#network-mode-net)）。IPv6 ゲートウェイへの TCP/UDP 全許可は追加しない。ホスト側サービスへの接続があるプロジェクトは切り替え時に確認する。

IPv6 の許可対象は `2000::/3` の global unicast と `fc00::/7` の ULA。未指定・loopback・IPv4-mapped・multicast・link-local などの AAAA 応答は警告して除外する。link-local 宛てサービスや変換用プレフィックスの明示許可は初期対応外。DNS リゾルバへの53番と、近隣探索・Path MTU Discovery 等に必要な ICMPv6 は別ルールで許可する。AAAA がない正常応答と NXDOMAIN はスキップし、一時的な解決失敗は起動時にエラー、定期更新時に警告とする。IPv6 のルールも約15秒ごとに更新し、約3分観測されないものを削除する。

アドレス表記の正規化と IPv6 ルール管理には、イメージに固定導入する `python3` と root 所有の `ipv6-firewall.py` を使う。追加の Python パッケージは不要。`C3C_NO_FIREWALL=1` を明示した場合は、既存の無効化設定として IPv4/IPv6 両方のファイアウォール初期化を省略する。

## ホストの指示ファイルとスキルをコンテナ内で解決する

ホストの `~/.claude/CLAUDE.md` はコンテナへ `:ro` で共有される（後述「ホストの Claude Code 設定の読み取り専用保護」）。その中で `@~/obsidian-vault/knowledge/索引.md` のように `~` 起点で別のディレクトリを参照していると、コンテナ内の `~` は `/home/node` なので参照先が無く、指示が展開されない。同様に Codex 等が共通で読む `~/.agents/skills/` もコンテナ内には無い。グローバル指示をホストとコンテナで二重管理せず、参照先をコンテナ側で解決するための opt-in が 2 つある（[`#99`](https://github.com/jj1xgo/c3c/issues/99)）。

```bash
# .c3c/env
SHARED_MOUNT=~/obsidian-vault
SHARED_MOUNT_HOME_ALIAS=1
AGENTS_DIR=~/.agents
```

- `SHARED_MOUNT_HOME_ALIAS=1`: `SHARED_MOUNT` の実体が、従来の `/shared`（rw）に加えて、コンテナ内の `~` 配下の同じ相対位置（例 `/home/node/obsidian-vault`）と、ホストと同じ絶対パス（例 `/home/<host user>/obsidian-vault`）にも `:ro` で見える。`@~/...` の参照は前者で、ホストの絶対パスを書いた参照は後者で解決する。ホストの `$HOME` が `/home/node` なら両者は同じなので別名は 1 本になる。条件は `SHARED_MOUNT` がホストの `$HOME` 配下（`$HOME` 自身は不可）で、`$HOME` 直下の項目名が `.` で始まらないこと（`~/.claude`・`~/.codex` 等の設定・認証領域は別名にしない）。`..`・コロン・制御文字を含む値、`0`/`1` 以外の値は起動と `--check` で拒否する。ホスト絶対パス別名が `/workspace`・`/data`・`/shared`・`/home/node`・`/bin`・`/sbin`・`/lib`・`/lib64`・`/usr`・`/etc`・`/proc`・`/sys`・`/dev`・`/run`・`/var`・`/opt`・`/root` と一致するか、どちらかが他方を含む場合も、予約領域の内容を隠さないため起動と `--check` で拒否する（2 つの別名が一致する場合を除く）。HOME が `/var/home/<user>` や `/root` の構成もこの制約に該当し、共有別名の opt-in は利用できない。ホスト絶対パス別名とコンテナ HOME 側の別名が互いを含む場合も拒否する。`SHARED_MOUNT` にシンボリックリンクを指定した場合、別名の綴りはリンクのままで、`/shared` を含む 3 箇所の source はリンク先の実体になる。
- `AGENTS_DIR`: 指定したディレクトリをコンテナ内 `/home/node/.agents` に `:ro` で付ける。`~/.claude/agents/` とは別物。指定先が `EXTRA_MOUNT`・`SHARED_MOUNT`・対象プロジェクト・`~/.claude`・`~/.claude.json` の範囲と重なると、別経路からの書き込みの可能性を示す WARNING を出す（起動は止めない）。`CODEX_DIR` か `HOME_MOUNT`（後述）と重なるときは、起動を止める。検出はパスの包含関係のみで、たとえば `~/.claude/agents` のように既存の `:ro` 保護対象そのものを指定した場合も警告されるが、その保護されたマウント経由では書けない。

どちらもランタイムの bind mount なので `-b` なしで効くが、override ファイルが境界アセットのハッシュ対象に入るため、既存イメージでは `-b` するまで起動時にドリフトの WARNING が出る。**別名の `:ro` は境界ではない**: 同じ実体が `/shared` に rw であるため、コンテナ内のコードは `/shared` 経由で書ける。`:ro` は「書き込みは `/shared` 経由で行う」運用の目印で、別名経由の書き込みが Read-only file system で失敗するだけに留まる。`AGENTS_DIR` の override 自体は rw の経路を追加しない（`/shared` のような対になる rw マウントが無い）。ただし上記 WARNING が検出するのは source 同士（`EXTRA_MOUNT` と `~/.claude.json` ではファイルを含む）のパスの包含だけで、ディレクトリ内部の symlink や hard link で別の rw マウントと実体を共有している場合は検出しない。`--check` は有効時に `[OK]   共有別名 (ro): ...` と `[OK]   AGENTS_DIR: ...` を表示する。

### ホストの HOME 配下を `~` の同じ位置につなぐ

ホストの `$HOME` から見た相対位置を、コンテナの `~`（`/home/node`）から見て同じ位置につなぐ opt-in（[#259](https://github.com/jj1xgo/c3c/issues/259)）。規則や記録に `~/...` と書いたパスが、ホストでもコンテナでも同じ実体を指す。ホストの絶対パス（`/home/<host user>/...`）の別名は作らない。書けるキーと読むだけのキーがあり、どちらもディレクトリ 1 つだけを受ける。

```bash
# .c3c/env
# /home/node/work/shared-data に rw、/home/node/work/shared-guard に :ro でつなぐ。
# 値の行に行末のコメントを書かない（# 以降も値として読まれる）。
HOME_MOUNT=~/work/shared-data
HOME_MOUNT_RO=~/work/shared-guard
```

- **使える値**: ホストの `$HOME` 配下の存在するディレクトリ（`$HOME` 自体と、`$HOME` 直下の `.` で始まる項目〈`.claude`・`.ssh`・`.config` など〉の下を除く）。symlink は実体を source にし、綴りからマウント先を決める（`~/link` は `/home/node/link`）。実体にも同じ条件を課すので、`$HOME` の外や `.` で始まる項目の下を指す symlink は使えない。`..`・相対パス・コロン・制御文字（実体の名前を含む）も拒否する。
- **どちらのキーでも止まる重なり（秘密と認証の置き場）**: `SECRETS_DIR`、`CODEX_DIR`（Codex の `auth.json`）、`~/.claude`（`CLAUDE_CONFIG_DIR` 基点。`.credentials.json`）、基点の `.claude.json`（symlink なら実体も）、`CLAUDE_CONFIG_DIR` を設定した起動では元の `~/.claude` と `~/.claude.json`（symlink なら実体も。ホストの Claude Code が読むため）、ホストの Codex の設定ディレクトリ（`~/.codex` と、ホストのシェル環境の `CODEX_HOME` で移した先。ディレクトリと、中の `auth.json`・`config.toml` のそれぞれ。symlink なら実体も）と重なる（含むか、その中にある）値は、`HOME_MOUNT_RO` でも拒否する。秘密と認証の置き場を `~` の別の位置に見せると、パスで隠す仕組み（作り直していない古いイメージに残る Copilot の起動口の sandbox など）から読めるようになり、パスで隠す仕組みを今後足しても効かなくなるため。秘密は決まったマウント先だけに置く。ホストの Codex の設定ディレクトリの中のほかの項目（`skills` など）が別の場所への symlink のとき、その実体は比べない。c3c が見る `CODEX_HOME` は、c3c を起動したシェル環境の値だけで、ホストの Codex を起動するときだけ設定する値（alias・別の端末の設定など）は見えない。相対パスの `CODEX_HOME` は比べられないので止める。
- **`HOME_MOUNT`（rw）だけが止まる重なり**: さらに、`GITCONFIG_FILE`、`AGENTS_DIR`、c3c の checkout（起動スクリプトの置き場）、`~/.local/state/c3c`、ホストの Codex の plugin のキャッシュ（上の Codex の設定ディレクトリの `plugins/cache`。symlink なら実体も。ホストの Codex が plugin の skill・hook を読む）、`HOME_MOUNT_RO`、`CLAUDE_CONFIG_DIR` を設定した起動では元の `~/.claude` の `:ro` 保護 13 項目（symlink なら実体も）と重なる値も拒否する。コンテナから書けると、`:ro` の保護やホストで実行・参照されるものを壊せるため。作業ディレクトリ・`EXTRA_MOUNT`・`SHARED_MOUNT` は、これらと重なっても止まらない。`AGENTS_DIR`・`HOME_MOUNT`・`HOME_MOUNT_RO`・元の 13 項目と重なるときは `WARNING` を出し、`GITCONFIG_FILE`・c3c の checkout・`~/.local/state/c3c`・ホストの Codex の設定（`plugins/cache` を含む）・`SECRETS_DIR` と重なるときは何も出さない。これらを含むディレクトリを `EXTRA_MOUNT` などに指定すると、コンテナから書ける。ただし、checkout の中の `.build-context`（ビルドの材料の置き場）自身か、その中を指すと止まる（対象は「[v26 からの移行](#v26-からの移行ビルドの材料の置き場の中を指す設定)」の表）。
- **比べ方**: 上の領域は、symlink を解決した実体（未作成なら、ある祖先まで解決したもの）、設定に書いた綴り（`~` を展開し、symlink は解決しない）、解決の途中で通るすべての symlink の位置と `..` で出ていくディレクトリで比べる。守っている領域へ向かう symlink が `HOME_MOUNT` の中にあると（`~/.claude → ~/data/mid → ~/real` の `~/data/mid` のような途中の段でも）、コンテナからその symlink を差し替えて、次の起動の参照先を変えられるため。`~/.claude → ~/data/sub/../../real` のように `HOME_MOUNT` の中のディレクトリを `..` で出る経路も、コンテナが `sub` を symlink に差し替えると行き先が変わるので同じに扱う。途中の段（通った symlink の位置と `..` で出るディレクトリ）は、`HOME_MOUNT` の中にある（一致を含む）ときだけ止める。`HOME_MOUNT` の外にある段（`$HOME` やその祖先の symlink、`~/work → ~/mntx` の下に秘密の置き場と `HOME_MOUNT` を兄弟で置いたときの `~/work` など）は、コンテナから差し替えられないので止めない。`HOME_MOUNT` か `HOME_MOUNT_RO` を使うときは、これらの領域を相対パスで書いた値と、解決できない値（symlink のループなど）は、比べられないので拒否する。未作成のパスと、途中が通常ファイルか入れないディレクトリでたどれないパス（`<通常ファイル>/sub` など）は、解決できない値に含めない。たどれない段も名前として扱い、`.` と `..` を処理しながら解決を続けた位置で比べる（`..` で出る段は途中の段として比べる。[`#286`](https://github.com/jj1xgo/c3c/issues/286)）。`SECRETS_DIR`・`CODEX_DIR`・`GITCONFIG_FILE`・`AGENTS_DIR` は、比べる前に、指す先が無いか相対パスなら、それぞれの検査で止まる。指す先が無いか入れない `CLAUDE_CONFIG_DIR` は、比べずに、後の検査で止まる。入れないディレクトリの中に symlink があっても見えないので、その行き先とは比べられない。止まったときのエラー文は、重なった相手の出どころ（キーの名前、`HOME の .codex`、`シェル環境の CODEX_HOME` など）を示す（[`#287`](https://github.com/jj1xgo/c3c/issues/287)）。`/` を指す領域（`AGENTS_DIR=/` など）は、すべてと重なるものとして扱う。比べるのは列挙した領域だけで、たとえば `~/dotfiles` に置いた `~/.bashrc` の実体や、PATH に置いた別のスクリプトは比べない（既存の rw マウントと同じ限界。ホストで実行されるものを含むディレクトリは指定しない）。`CODEX_DIR`（rw）とホストの Codex の設定ディレクトリ（ディレクトリと、中の `auth.json`・`config.toml`・`plugins/cache`）の重なりも、`HOME_MOUNT` を `CODEX_DIR` に読み替えて同じに比べる（`CODEX_DIR` の側は、つなぐ実体だけを比べる）。
- **つなぐ場所へ向かう途中の段**: c3c は、つなぐ場所を、symlink をたどった先の実体でつなぐ。たどる途中の段（通った symlink の位置と `..` で出るディレクトリ）がコンテナの書ける場所の中にあると、コンテナからそれを差し替えて、次の起動で別の場所をつなげる。そこで、`HOME_MOUNT`・`HOME_MOUNT_RO` に限らず、c3c がつなぐ場所の全部（ほかに、`CODEX_DIR`・`SECRETS_DIR`・`AGENTS_DIR`・`GITCONFIG_FILE`・`EXTRA_MOUNT`・`SHARED_MOUNT` の値、作業ディレクトリ、`CLAUDE_CONFIG_DIR` を含む基点の `.claude` と `.claude.json`、`~/.local/state/c3c`）で、途中の段が次のどれかの中にあるか（一致を含む）を見る（[#369](https://github.com/jj1xgo/c3c/issues/369)）。つながない場所でも、ホストの Claude Code と Codex が読む次の場所へ向かう段は、コンテナから差し替えるとホストが読む設定を変えられるので、同じに見る: `CLAUDE_CONFIG_DIR` を設定した起動での元の `~/.claude`・その 13 項目・元の `~/.claude.json`（綴りが `HOME` と同じなら基点と同じ道なので見ない）、`~/.codex` とシェル環境の `CODEX_HOME`、その中の `auth.json`・`config.toml`・`plugins/cache`。`c3c` を呼んだパス（`~/bin/c3c` のような起動用の symlink）へ向かう段も、差し替えると次に `c3c` として走るファイルが変わるので、同じに見る（相対パスの先頭の `./`・`../` は段に数えない）。これらを解決できない（symlink のループなど）か、`CODEX_HOME` が相対パスなら、段を調べられないことを `WARNING` で知らせて進む（`CODEX_DIR`・`HOME_MOUNT`・`HOME_MOUNT_RO` との重なりの検査が止めるときは止まる）。どの組で止まるか警告するかの一覧は [docs/development-invariants.md](docs/development-invariants.md) の「途中の段の表」。見つけ方は `c3c --check <dir>`、直し方は、symlink を書ける場所の外に置くか、設定に実体のパスを書くこと。
  - **止まる**: 基点の `.claude`（`:ro` で守る 13 項目の中を含む。基点と元の `.claude.json` へ向かう段は、ほかの止まる場所の中になければ、次の警告になる）・`CODEX_DIR`・`HOME_MOUNT`・つなぐ先そのもの（書き込みでつなぐ場所だけ）の中。例: `EXTRA_MOUNT=~/link` で `~/link → ~/.claude/step → ~/data`、`HOME_MOUNT=~/work` で `~/work/link → ~/work/proj` の `c3c ~/work/link`、`EXTRA_MOUNT=~/.claude/../data`。終わりが `..` の値（`EXTRA_MOUNT=~/data/sub/..` など）も、`sub` がつなぐ先そのものの中にあるので止まる。
  - **`WARNING` を出して進む**: 作業ディレクトリ・`EXTRA_MOUNT`・`SHARED_MOUNT` の中と、基点か元の `.claude.json` へ向かう段が基点の `.claude` の中にあるとき。コンテナがその段を差し替えた後の起動も、その段のことでは止まらず、差し替えられた先がほかの検査を通れば、それをつなぐ（つながない場所なら、ホストの Claude Code か Codex が次に読む。起動用の symlink は、次の「見ないもの」）。差し替えられたこと自体は知らせない: 差し替えた後も同じ位置が段として残り、同じ条件に当たれば、警告の文は前と同じ。実のディレクトリやファイルに替わって段でなくなれば、その段の警告は消える。同じ場所へ向かう道のどこかに「止まる」に当たる段が 1 つでもあれば（警告に当たる段と同じ段でも、別の段でも）、起動は警告を出さずに止まる（`--check` は止まる所の後も残りを調べるので、同じ道の警告も出ることがある）。
  - **見ないもの**: 比べるのは、1 回の起動の中の値どうしだけで、別のプロジェクトの起動が書ける場所の中に段があっても気づかない。検査の後、つなぐまでの間の差し替えにも気づかない。`~/.claude`・`~/.codex`・`CODEX_HOME` の中の、上に名前を挙げていない項目（`~/.codex/skills`・`AGENTS.md` など）へ向かう段も見ない。例: `~/.codex/skills → ~/work/mid → ~/skills` で `~/work` をつなぐと、コンテナが `mid` を差し替えてホストの Codex に別の skill を読ませても、何も出ない。起動用の symlink の段が差し替えられた後は、c3c 自身が走らないので知らせられない（差し替えられる前の起動の `WARNING` で直す）。今回の起動で通らなかった別の入口（ほかの場所に置いた symlink など）は見ない。`/etc/localtime` と `/dev/null` は、ホストの管理者が決めた配置を信頼し、途中の段も、その場所そのものがコンテナの書ける場所と重なるかも調べない。
- **`CODEX_DIR` の重なり**: `CODEX_DIR`（rw）は、上の 2 つの一覧のうち、`CODEX_DIR` 自身と `HOME_MOUNT_RO` を除く全部と重なれば止まる（`HOME_MOUNT`・`HOME_MOUNT_RO` との重なりは、そちらのキーの検査が止める。[#369](https://github.com/jj1xgo/c3c/issues/369)）。比べる相手を解決できないときも止まる。パスが違う同じディレクトリ（bind mount の別名）かを見る相手は、ホストの `~/.codex`・シェル環境の `CODEX_HOME`・基点の `.claude`・元の `~/.claude` の 4 つだけ。比べるのは、1 回の起動が検査のときに読んだ値どうしだけで、ほかの組の別名、別名を通した親子の関係、ハードリンク、別の起動が使う `CLAUDE_CONFIG_DIR` や設定との重なりには気づかない。
- **2 つのキーとほかのマウントとの重なり**: `HOME_MOUNT` と `HOME_MOUNT_RO` の source かマウント先が重なる（一致・包含）値と、マウント先が `SHARED_MOUNT_HOME_ALIAS` の別名と重なる値は拒否する（入れ子にすると、rw 側から中身を symlink に差し替えて `:ro` を外せる）。作業ディレクトリ・`EXTRA_MOUNT`・`SHARED_MOUNT` と source が重なるときは、別の rw の経路から書けることを `WARNING` で知らせる（起動は止めない）。
- **`HOME_MOUNT_RO` の `:ro` が守るもの**: このマウント経由の誤った書き換えだけ。同じ実体が別の rw マウントからも見えれば書ける（上の `WARNING`）。悪意のある回避までは保証しない。`HOME_MOUNT` 側は `/shared` と同じく、コンテナの中から全面的に書ける。
- **マウント先の親**: `/home/node/<相対>` の親ディレクトリがコンテナに無いと、podman が作る。`/home/node` 直下に新しく作られるディレクトリは root 所有（実測ではモード `1755`）になり、node からは書けない（マウントした実体の中は書ける）。`SHARED_MOUNT_HOME_ALIAS` の `~` 側の別名と同じ挙動。
- **ほかの CLI から見えるか**: Codex の sandbox は `/` を読み取りで見せるので、どちらのマウントも読める。
- ホストの `$HOME` が `/home/node` なら、マウント先とホストのパスは一致する（別名を足さない）。どちらもランタイムの bind mount なので `-b` なしで効くが、override ファイル（`compose.home-mount.yml`・`compose.home-mount-ro.yml`）が境界アセットのハッシュ対象に入るため、既存イメージでは `-b` するまで起動時にドリフトの WARNING が出る。`--check` は有効時に `[OK]   HOME_MOUNT: <source> -> <マウント先> (rw)` と `[OK]   HOME_MOUNT_RO: <source> -> <マウント先> (ro)` を表示する。

## 利用側プロジェクトの設定

bash history はターゲットプロジェクトの `.claude/bash_history` に保存される。誤ってコミットしないよう、ターゲットプロジェクトの `.gitignore` に以下を追加することを推奨する。

```
.claude/bash_history
```

利用側プロジェクトの c3c 向け設定は、起動 checkout 直下の `.c3c/` ディレクトリに一本化されている（c3c 第2b-1段階で旧名 `.claude-container.d/` から改名。旧名は v16 で読み取りを廃止し、存在すると起動を止める。後述「設定ディレクトリの探索」と「旧名 claude-container からの移行（v16）」）。中身は「起動のたび読み込まれるランタイム設定」と「ビルド時にイメージへ焼き込まれる設定」の2種類に分かれる。

```
.c3c/env                  # ランタイム設定（KEY=VALUE、上記「環境変数」参照）。-b 不要、gitignore 対象
.c3c/packages.txt         # apt パッケージ（1行1パッケージ、素のパッケージ名のみの allowlist 検証あり。行頭 # はコメント）。-b 必須、コミット対象
.c3c/requirements.txt     # pip パッケージ（名前＋extras＋バージョン指定子のみの allowlist 検証あり。URL・パス・オプション行・環境マーカー・行内空白は拒否しビルド停止。行内 # 以降はコメントとして剥がされる）。-b 必須、コミット対象
.c3c/allowed-domains.txt  # エグレス制限に追加する許可ドメイン（1行1ホスト名、行頭 # はコメント。起動・更新時の入力検証あり）。-b 必須、コミット対象
.c3c/node-version.txt     # 導入する Node.js のバージョン（例: 22.14.0、1行のみ。置かなければ同梱 default の 24.18.0、空ファイルは導入しない opt-out）。-b 必須、コミット対象
.c3c/codex-version.txt    # 導入する Codex CLI のバージョン（例: 0.156.0、または latest。1行のみ。置かなければ同梱 default の latest、空ファイルは導入しない opt-out）。-b 必須、コミット対象
.c3c/allowed-ports.txt    # エグレス許可を限定するTCPポート（1行1ポートまたはport:port、# はコメント）。-b 必須、コミット対象
.c3c/apt-sources.txt      # 外部の APT 取得元（1行1取得元、鍵の主鍵の指紋で照合。行頭 # はコメント）。置かないか空なら足さない。-b 必須、コミット対象
.c3c/base-image.txt       # ベースイメージ（例: debian:testing、1行のみ）。-b 必須、コミット対象
```

`env` 以外は任意。`packages.txt`/`requirements.txt`/`allowed-domains.txt` を置かなければ c3c 同梱のデフォルト（空のフォールバック）が使われる。置かなかったときの WARNING は、プロジェクト固有の設定の移行漏れ（2026-07-02 の事故）に気づくためのもので、意図的に置かないプロジェクトにも一律に出す（[`#7`](https://github.com/jj1xgo/c3c/issues/7)）。再検討するのは、既存の利用側プロジェクトの移行がおおむね済んだと判断できる時期と、置かないプロジェクトの方が多くなった場合。そのときは #7 を参照して新しい Issue を立てる。`node-version.txt`/`codex-version.txt` も置かなければ同梱のデフォルト（Node.js は固定版、Codex CLI は `latest`。後述）が使われ、こちらは空ファイルが「導入しない」という明示の opt-out になる。`allowed-domains.txt` にはプロジェクトの作業に必要な追加ドメイン（例: pip なら `pypi.org` と、パッケージ本体の実ダウンロード先である `files.pythonhosted.org` の両方— index への到達だけでは `pip install` は完走しない）を書く。ビルド時にイメージへ焼き込まれるため、変更を反映するには `-b` での再ビルドが必要（`env` はこのビルド時焼き込みの対象外 — ホスト固有パスをイメージに含めないため）。

`allowed-domains.txt` は前後のスペース・タブと行末 CR を除き、空行と行頭 `#` のコメント行を無視する。各行は ASCII 英数字・ハイフン・ドットで表すホスト名（各ラベル1〜63文字、ラベルの先頭と末尾は英数字、末尾ドットを除き全長253文字以下）とする。大文字、数字で始まる名前、単一ラベル、末尾ドット、punycode 表記は使える。これは DNS ホスト名の書式上の上限である。世代タグを保存する iptables コメントは255バイト以内のため、UNIX時刻が10桁の現在、実際に許可できる名前は末尾ドット込みで233文字までとなる。タグ長は DNS 解決後に検査し、超過した場合は切り詰めず、該当ルールの適用直前に ERROR で拒否する。行内空白・行内コメント・URL・ワイルドカード・アンダースコア・制御文字・NUL は拒否し、複数の名前を空白削除で結合しない。従来は警告だけで継続していた不正な行も起動エラーになるため、既存設定の行内コメントや複数名を含む行は再ビルド前に修正する。ホスト名の書式は全行を検証してから DNS 解決へ渡すため、書式に反する行があると部分的なリストを使わず ERROR になる。起動時は起動を中止し、更新時は警告して次のサイクルへ進む。ホストの `--check` はこの内容検証を行わないため、変更後は `-b` で再ビルドして起動時の検査結果を確認する。

`allowed-ports.txt` は許可ドメイン（GitHub CIDR・`allowed-domains.txt` 指定分）への到達を許すTCPポートを既定の `443,22` から変更したい場合に使う（`#31`）。置かなければ `443,22` が使われる（他の3ファイルと異なり WARNING は出ない — 同梱ファイルを持たない任意機能で、空の意味は `init-firewall.sh` 自身が解釈する）。この制限は許可ドメイン宛のルールにのみ適用され、DNS（53番）とホストネットワーク宛のルールには適用されない（後述「アーキテクチャ」節参照）。`iptables` の `multiport` マッチは最大15枠で、単一ポートは1枠、範囲指定は両端で2枠として数える（範囲内のポート数にはよらない）。例えば単一1件＋範囲7件は15枠で受理し、範囲8件は16枠のため理由付きの ERROR で拒否する。`443` は必ず含めること（api.anthropic.com・api.github.com への到達と起動時の自己検証に必要）、`80` は許可できない（起動時の自己検証が「api.github.com:80 へ到達できない」ことを遮断のプローブに使う）。どちらも範囲指定（`79:81` 等）で含む場合も同様で、違反するとコンテナ起動時に理由付きの ERROR で停止する（`#49`）。

各番号は1〜5桁の数字で指定し、6桁以上は先頭ゼロ付きでも書式エラーとする。先頭ゼロは十進数として受理し、iptables へ渡す際に除去する（例: `00443` → `443`、`0120` → `120`）。ポート番号は `1〜65535`、範囲は `1 <= 開始 < 終了 <= 65535` とする。`0`、範囲外の番号、逆順・同値の範囲は起動前のファイアウォール初期化で理由付きの ERROR となる。例えば `443:443` は単一値 `443` に直す。更新モードも同じ検査を行う。ホスト側の `--check` はこのファイルの内容検証を行わないため、変更後は `-b` で再ビルドして起動時の検査結果を確認する。

`node-version.txt` は導入する Node.js のバージョンを決める。c3c 同梱の `node-version.txt`（default: `24.18.0`。c3c 第2b-2段階から。Codex CLI の npm 導入に必要なため既定で入る）をプロジェクト側で上書きでき、apt の debian:stable では入手できない版（例: 22.x — trixie は 20.x、testing は 22 を飛ばして 24.x）も指定できる。nodejs.org 公式の Linux tarball を取得し、同梱の `SHASUMS256.txt` でチェックサム検証したうえで展開する。**ビルド時ネットワークは無制限のため、`allowed-domains.txt` に `nodejs.org` を追加する必要はない**（`init-firewall.sh` のエグレス制限はランタイムにのみ適用される）。プロジェクト側に**空ファイル**を置くと Node.js を導入しない（明示の opt-out。欠落と同一視して default で埋めることはしない）。起動時と `--check` は `Node.js 版: 24.18.0（採用元: 同梱 default）` / `（採用元: project <path>）` / `なし（… が空 = opt-out）` のように採用元を表示する。同梱 default は `latest` にせず固定版で、更新は c3c 側の変更（`-b` の再ビルドで反映、既存イメージはドリフト診断で再ビルドを案内）として扱う。

版指定の opt-out には通常の空ファイルを使う。symlink は、空のファイルや `/dev/null` へのものも含めて起動を止める（後述「[設定ディレクトリの探索](#設定ディレクトリの探索)」）。ディレクトリは版指定ファイルとして採用されず、同梱 default が使われる。

`codex-version.txt` は導入する OpenAI の Codex CLI（`@openai/codex`）のバージョンを決める。`node-version.txt` と同じ流儀で、c3c 同梱の `codex-version.txt`（default: `latest`）をプロジェクト側で上書きでき、**空ファイル**を置くと導入しない（明示の opt-out）。npm 経由でグローバルインストールするため **npm が必要** — 同梱 default どうしなら Node.js（npm 同梱）が先に入る。`node-version.txt` を空にして Node.js を導入しない場合は、`packages.txt` に `nodejs`/`npm` を追加するか、`codex-version.txt` も空にすること。ベースイメージや `packages.txt` で npm が入るかはホスト側の launcher では判定しないため、この組合せでは起動時・`--check` にビルド前の `WARNING` を出す（起動は止めない。npm が無ければビルドがエラーで停止する）。既定の `latest` では、Claude Code 本体と同じく `-b` リビルドのたびに npm の `latest` dist-tag を再解決してインストールし直す（このケースだけ専用のキャッシュ破棄が働く）。`node-version.txt` は nodejs.org 公式 tarball の SHA256 照合が前提のため `latest` は使えない（バージョン固定のみ）— この非対称は両ファイルの導入方式の違いによるもの。`latest` では上流の変更（サブコマンドの廃止やフラグの変更）が次の `-b` 再ビルドでそのまま入るため、README の手順や利用側プロジェクトの設定が黙って壊れうる（実例: codex-cli は `codex mcp-server` を rust-v0.149.0 で非推奨にし、rust-v0.154.0 で削除した。[`#100`](https://github.com/jj1xgo/c3c/issues/100)）。この影響は既定値を使う利用者にも及び、上流の同梱ファイル配置の変更でビルドが停止する場合もある。その場合は `.c3c/codex-version.txt` に動作確認済みの固定版を書き、`-b` で再ビルドする。手順の安定を要するプロジェクトは固定版を推奨する。コンテナ内からの呼び出し方は後述「Codex CLI をセカンドオピニオンとして使う」節を参照。

`copilot-version.txt` は、c3c v21 で Copilot CLI の opt-in を廃止したので使わない。プロジェクトの `.c3c/copilot-version.txt` に版が書いてある（または通常のファイルでない）と、起動・`-b`・`--check` が `ERROR: <.c3c のパス>/copilot-version.txt があります。c3c v21 で Copilot CLI の opt-in を廃止したので、Copilot は入りません。このファイルを消してから起動してください（SECRETS_DIR の COPILOT_PAT も不要になりました。失効は GitHub で行います）。` で止まる。止まらないのは、ファイルが無いときと、symlink でない読める通常のファイルで中身が空か ASCII の空白（スペース・タブ・改行など）だけのときで、このときもファイルは消してよい。`.c3c` に探索の権限（x）が無いと、ファイルの有無を確かめられないので、別の `ERROR` で止まる。`SECRETS_DIR` の `COPILOT_PAT` は不要で、失効は GitHub で行う。v20 以前に opt-in して作ったイメージには、作り直すまで Copilot が残る。作り直していないイメージでは、`-b` で作り直すまで資産のずれの `WARNING` が出る。

`apt-sources.txt` は、Debian の外の APT 取得元（Google Chrome・Brave・Mozilla Firefox など）からパッケージを入れたい場合に使う（[#273](https://github.com/jj1xgo/c3c/issues/273)）。置かないか空なら何も足さない（WARNING も出ない）。1 行に 1 つの取得元を、空白で区切って次の形で書く。行頭 `#` はコメントで、行内のコメントは書けない。入れるパッケージ自体は、今までどおり `packages.txt` に名前を書く。

```
<名前> <鍵の URL> <主鍵の指紋>[,<主鍵の指紋>...] <URI> <suite> <component> [<component>...]
```

```
google-chrome https://dl.google.com/linux/linux_signing_key.pub EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://dl.google.com/linux/chrome/deb/ stable main
mozilla https://packages.mozilla.org/apt/repo-signing-key.gpg 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 https://packages.mozilla.org/apt mozilla main
brave-browser https://brave-browser-apt-release.s3.brave.com/brave-browser-archive-keyring.gpg DBF1A116C220B8C7164F98230686B78420038257,47D32A74E9A9E013A4B4926C68D513D36A73CD96,B2A3DCA350E67256740DF904DE4EC67BE4B0DCA0 https://brave-browser-apt-release.s3.brave.com/ stable main
```

（指紋は 2026-11-15 に取得した値。提供元が鍵を替えたら書き直す。）

- 名前は英小文字・数字・ハイフン（63 文字まで、重複不可）。鍵の URL と URI は `https://` だけで、問い合わせ（`?`）や `[ ]` は書けない。apt のオプション（`trusted=yes` など）を書く欄は無く、取得元の行は c3c が `deb [signed-by=/etc/apt/keyrings/c3c-<名前>.gpg] <URI> <suite> <component>...` の形で組み立てる。書式に合わない行があればビルドが止まり、`--check` も `[WARN]` で知らせる。
- 指紋は鍵束の**主鍵**の指紋（英大文字の 40 桁）で、鍵束に主鍵が複数あるときは全部をカンマでつなぐ。ビルド時に鍵を HTTPS で取り、鍵束の主鍵の指紋の集合が書いた集合と**完全に一致**したとき（足りない・余分がある、どちらも止める）だけ、書いた主鍵だけを書き出して置く。指紋は次で調べる: `curl -fsSL <鍵の URL> | gpg --show-keys --with-colons` の出力で、`pub` の行の直後の `fpr` の行の 10 番目の欄。
- 鍵は `-b` のたびに upgrade の層（後述「イメージの変更」）で取り直して照合し直す（`packages.txt` の層が作り直されるときも、その `apt-get update` の前に取り直す）。提供元が鍵を替えたのに指紋を書き直していないとき、または鍵の配信元に届かないときは、`-b` が止まる。照合に `gpg` を使うので、宣言があるときだけ `gnupg` を入れる（入れたものは消さない）。
- 照合するのは宣言した取得元の鍵まで。パッケージがインストールのときに自分で足す取得元と鍵（Google Chrome の `/etc/apt/sources.list.d/google-chrome.sources` と `/usr/share/keyrings/google-chrome.gpg`）は照合の外で、c3c は消さない。
- 既存の取得元（Debian、Dockerfile が固定で足している GitHub CLI）と同じ URI を宣言すると、apt が `Signed-By` の食い違いで止まる。
- Debian 側にも同名のパッケージがあるベース（`debian:sid` の `firefox` など）で、どちらの取得元から入るかを決める優先度（`/etc/apt/preferences.d`）は扱わない。
- Google Chrome の取得元は amd64 だけを提供する。arm64 のホストでの挙動は確かめていない。
- 外部の取得元を足すことは、その提供元にビルド時の root を渡すことと同じである（後述「セキュリティモデル」の残余）。

`base-image.txt` はベースイメージをホスト環境に合わせたい場合に使う（例: `debian:testing`。内部運用issue参照）。置かなければ既定の `debian:stable` が使われる（他の3ファイルと異なり WARNING は出ない）。許容範囲は **docker.io の debian 公式イメージのみ**（タグは自由、`debian:stable@sha256:<64桁hex>` のような digest pin も可）。範囲外の値は起動を拒否する（fail-closed）。この制限は「セキュリティ境界」ではなく「サポート範囲の宣言・互換性ガード」と位置づけている — `.c3c/` を書き換えられる主体は `packages.txt` 経由で apt の maintainer script をビルド時 root で実行でき、`requirements.txt` 経由の任意 PyPI 名指定でも sdist の `setup.py` がビルド時 root で実行される経路が原理的に残る（PyPI は open publishing のため）。いずれもベースイメージ名だけを縛る防御効果は限定的（Codex 諮問による指摘、内部運用issue参照）。実際の互換性は `Dockerfile.claude` 側のビルド時アサーション（`setpriv`/`tini` の存在・`setpriv --ambient-caps`/`--inh-caps` の受理・apt sources の HTTPS 化）が担保する。ただしこのアサーションは「正直な壊れ方」しか検知できず、悪意を持って `setpriv` 等を偽装するベースイメージは検知できない。日付タグ（`debian:trixie-20260701`）や digest pin で固定できるのはベースの版だけである。apt のソースは `deb.debian.org`（その日の最新）を指し、`-b` のたびに upgrade の層（後述「イメージの変更」）も走るので、apt のパッケージは固定の有無によらず `-b` の時点の最新になる（#248）。`debian:testing`/`debian:sid` のような rolling suite では、ベースの版も `-b` のたびに動く。値の検証はホスト側の `c3c` スクリプトが行うため、`podman build` を直接実行する経路では効かない。`c3c` は書いた値を完全名（`docker.io/library/debian:…`。`debian:testing` → `docker.io/library/debian:testing`、digest pin はそのまま保つ）にして、ベースの取り直し（`podman pull`）と `FROM` の両方に渡す（後述「イメージの変更」。short name の解決やローカルの別のイメージで、取り直したものと別のベースを使わないため。#248）。そのため、イメージの label `io.c3c.base-image` にも完全名が入る。`--check` の `[INFO] ベースイメージ:` は書いた値を出す。

### 設定ディレクトリの探索

どの呼出名で起動しても（旧名の symlink を含む）、起動 checkout 直下を次の表で探索する（呼出名で結果は変わらない。`--check` も同じ判定を行う）。

| `.c3c` | `.claude-container.d` | 通常起動 / `--check` |
|---|---|---|
| なし | なし | `.c3c` を参照元として同梱の既定値へ fallback（`packages.txt` 等の WARNING は `.c3c/...` の名前で出る）。ディレクトリは作らない |
| ディレクトリ | なし | `.c3c` を採用 |
| 任意 | 存在（型を問わない） | `ERROR` で起動を中止し、`mv -T` での改名を案内する（v16 で旧名の読み取りを廃止。`--check` は `[FAIL]`） |
| ファイル・リンク先の無い symlink 等 | なし | `ERROR` で起動を中止。ビルドや `env` の読み込みより前に止まる |
| ディレクトリで、中のビルドの設定ファイルが symlink | なし | 同上（symlink のファイルを全部並べる） |

ディレクトリへ解決できる symlink は `.c3c` で使える。存在の判定はリンクそのものにも及ぶため、壊れた symlink も「配置あり」として扱う。中のビルドの設定ファイル（`packages.txt`・`requirements.txt`・`allowed-domains.txt`・`node-version.txt`・`codex-version.txt`・`allowed-ports.txt`・`apt-sources.txt`・`base-image.txt`）は、起動と `--check` の初めに見て、symlink なら、先がどこか、在るかを見ずに止める。ビルドの材料へ写す 7 つ（`base-image.txt` のほか）は、写すために開く時にも見て、symlink なら `ERROR:` で止める（写し元を選ぶ時に通常のファイルへ解決できないものは、置いていないのと同じ扱い）。`.c3c` がディレクトリへの symlink なら、先のディレクトリに在る同じ名前の通常のファイルを、そのまま使う。**自分で symlink にした覚えが無くても、ビルドの前に、ビルドするプロジェクトのディレクトリで `ls -ld .c3c` を実行し、symlink なら `readlink -f .c3c` で向き先を確かめる。覚えの無い symlink なら、ビルドせずに取り除く。**採用したディレクトリは `env` の読み込み・`packages.txt` 等の解決・境界アセットのハッシュ・ビルドコンテキストのステージング・ランチャーのエラー案内先に一貫して使う（`entrypoint.sh` 等の固定アセットは上書きできない）。`--check` は対象ごとに診断し、1 つの対象が不正でも次の対象へ進む。設定の選択に失敗した対象では `env`・ガード・ビルド入力の診断を行わず、対象リポジトリには何も書かない。`--clean <ディレクトリ>` と `--clean` は設定の状態に関わらず既存のイメージ・ネットワーク・ビルドコンテキスト・承認記録を清掃する。

移行の手順は「旧名 claude-container からの移行（v16）」節にまとめている。

MCP の承認記録・イメージ・起動台帳は起動パス単位で管理する。いずれも設定ディレクトリの名前には依存しないため移行で変わらない（設定名の変更だけで MCP を再承認済みにはしない — `.mcp.json` や Codex の MCP 定義が変わっていれば従来どおり確認プロンプトが出る）。

### 旧名 claude-container からの移行（v16）

v16 で、旧製品名 `claude-container` を含む識別子の互換読み取りを削除した（v15.1 系では `WARNING` 付きで読めた）。旧名が残っていると、次のとおり起動が止まるか、案内が出る。`c3c --check` で 4 種をまとめて確かめられる。

| 対象 | 旧名 | 新名 | v16 での扱い |
|---|---|---|---|
| env キー（`.c3c/env`・シェル環境） | `CLAUDE_CONTAINER_NO_FIREWALL`・`CLAUDE_CONTAINER_IPV6` | `C3C_NO_FIREWALL`・`C3C_IPV6` | 空でない値があれば `ERROR`（`--check` は `ERROR` 行と結果 `FAIL`） |
| 設定ディレクトリ | `.claude-container.d/` | `.c3c/` | 存在すれば `ERROR`（`.c3c/` の有無を問わない） |
| state directory | `~/.local/state/claude-container/` | `~/.local/state/c3c/` | 読まない。残っていれば `WARNING`（`--check` は `[WARN]`） |
| イメージ | label `claude-container.*`、コンテナ内の `/etc/claude-container/*`・`~/.config/claude-container/secrets` | label `io.c3c.*`、`/etc/c3c/*`・`~/.config/c3c/secrets` | v15 以前にビルドしたイメージは `ERROR` で `-b` を案内（`--check` は `ERROR` 行と結果 `FAIL`）。由来 label を旧名でだけ持つ v15.0 以前のプロジェクトイメージは `--check` で `[WARN]`（自動清掃しない） |

移行の手順（c3c のセッションをすべて終えてから行う）:

1. **v16 へ上げる前に**（v15.1 系のうちに）`c3c --check --clean-missing` で、削除済みのプロジェクトのイメージを清掃する。v16 は旧 label を読まないので、v15.0 以前のイメージは自動清掃の対象から外れる（`--check` が ID と削除の手順を示す）。
2. **env キー**: `.c3c/env` とシェルの起動ファイル（`export CLAUDE_CONTAINER_...`）の両方を確かめ、新キーに書き換える。
3. **設定ディレクトリ**: プロジェクト直下で `mv -T -- .claude-container.d .c3c`（Git 追跡対象なら `git mv`）。`.gitignore` の `.claude-container.d/env` は `.c3c/env` に書き換える（ホスト固有パスを含む `env` を追跡しないため）。`.c3c/` が既にある場合は、中身を確かめてから旧名をプロジェクトの外へ退避する（直下に両方を並べると起動を拒否する）。
4. **state directory**: v15.1 系で一度でも通常起動していれば、自動で移っている。旧が残っているときは、先に `c3c --check` を実行すると、そのまま打てる `mv -T -- <旧> <新>` が案内に出る（`--check` は何も書かないので新はまだ無い）。v16 で通常起動した後は新が作られているので、案内に従って新を退避（`mv -T -- <新> <新>.v16-new`）してから旧を移す。旧が不要なら、中身を確かめて削除する。移さずに起動すると、MCP 等の承認の確認がもう一度出て、起動台帳は空から始まる。`mv -T` は旧を新の中へ入れ子にしない（新が空でなければ失敗する）。`--clean`（全体）は旧 state を消さない。
5. **イメージ**: 各プロジェクトを `-b` で再ビルドする（`c3c -b <dir>`）。
6. **秘密のパス**: 自分のスクリプトや MCP 設定がコンテナ内の `~/.config/claude-container/secrets` を読んでいれば、`~/.config/c3c/secrets` に直す（v15.1 系は両方に載せていた。v16 は新パスだけ）。
7. `c3c --check` で結果が `FAIL` にならず、旧名の `[WARN]` が無いことを確かめる。

**v15.1 系へ戻したとき**:

- v15.1 系は新名（`C3C_*`・`.c3c/`・`~/.local/state/c3c/`・`io.c3c.*`）を読むので、移行後の設定はそのまま使える。
- v15.0 以前へ戻す場合: `.c3c/env` に書いた `C3C_*` は「解釈しない」`WARNING` 付きで無視され、シェル環境だけで渡した `C3C_*` は何も出さずに無視される。どちらもファイアウォールの無効化と IPv6 は効かない（有効・IPv4 のまま＝安全側）。v15.0 以前は旧 state だけを読むので、承認の確認がもう一度出て起動台帳は空になる。v16 のイメージは旧 label を持たないので、ドリフトの「ハッシュラベルがありません」`WARNING` が出て、`C3C_IPV6` 相当の IPv6 は対応確認で拒否される。また v15.0 以前の compose は秘密と承認記録を旧パス（`~/.config/claude-container/secrets`・`/etc/claude-container/*`）にだけ載せるので、v16 のイメージでは秘密の export と `git push` の askpass が黙って効かず、MCP と project 設定の確認がもう一度出る（漏れる方向ではない）。どれも戻した版で `-b` すれば解消する。
- v16 でビルドしたイメージを v15.1 系の c3c で起動すると、承認記録が新しいパス（`/etc/c3c/*`）に載らないため、MCP と project 設定の確認がもう一度出る。Codex は起動時 MCP 審査の再照合で止まる（いずれも安全側）。戻した版で `-b` すれば解消する。

## GitHub トークンの配線

設計原則（v4〜、`#24`）: **常時使える（export される）権限は最小に、広い権限は明示操作の壁の向こうに、残るリスクは文書で正直に。** GitHub へ書き込む（`gh` CLI・MCP 経由問わず）トークンは、汎用シークレットディレクトリ（`SECRETS_DIR`）1本に集約する。

| スロット | 置き場所 | export | 想定用途・推奨スコープ |
|---|---|---|---|
| メイン PAT | `SECRETS_DIR` 直下（例 `GITHUB_MAIN_PAT`） | されない | push・PR レビュー・Release 作成等。`Contents: write` を含む広い権限を許容する場合はここに置く。gh には後述の明示読み手順で渡す |
| MCP／issues 用 PAT | gh の明示読みだけなら直下（例 `GITHUB_ISSUES_PAT`）。環境変数を必要とする MCP・hook がある場合だけ `export/`（例 `GITHUB_MCP_PAT`） | `export/` 配下のみされる | issue 操作・GitHub 公式 MCP サーバー等。**Issues 限定などスコープを絞ったトークンを推奨**（後述リスク参照） |

2 本目の配置は実際の消費者に合わせて選び、同じトークンを直下と `export/` の両方へ置かない。Issues 用でも常時 export は必須ではない。実装は PAT のパーミッションを検査しないため、「Issues 限定」はファイル名や配置で保証される性質ではなく、GitHub 側で設定・確認する制限である。

**重要**: 「`.c3c/env` を置く場所」と「PATの `Repository access` で選ぶリポジトリ」は別物である。前者はトークンを**使う側**のプロジェクト（例: myproject）、後者は書き込み先リポジトリ（例: c3c）を指す。myproject から c3c の Issue に書き込みたい場合、`.c3c/env` は myproject 側に置き、PATの `Repository access` には `c3c` を選択する — 自分自身（使う側）のリポジトリを登録するわけではない。

fine-grained PAT はトークン単位で、選択した全リポジトリに同一のパーミッションが一律適用される仕様である（リポジトリごとに異なるパーミッションは設定できない）。そのため「自分自身のリポジトリだけ広い権限、他のリポジトリは Issues のみ」としたい場合は、上表のとおりトークンを用途別に分ける。操作系統ごとの可否・パーミッションの全体像は「何ができて何ができないか」節の早見表を参照。

1. GitHub の Settings → Developer settings → Personal access tokens → Fine-grained tokens で新規トークンを作成する。**classic PAT は使わない**（最小の書き込みスコープ `repo` でも全リポジトリのコード読み書きを含んでしまい、漏洩時の被害が過大なため）。設定は用途に応じて選ぶ:
   - Repository access: `Only select repositories` → 書き込み先リポジトリのみ選択（複数選択すると、以下のパーミッションが選択した全リポジトリに一律適用される点に注意）
   - Repository permissions: 必要最小限のみ付与する。MCP／issues 用トークンなら `Issues: Read and write` のみを推奨。メイン PAT に `Pull requests: Read and write` を足すと自リポジトリの PR レビューまで、`Contents: write` を足すと push・PR マージ・Release 作成までコンテナ内から実行可能になる（`Contents: write` を付与しない限り push・マージ・Release作成はホスト側限定のまま維持される）。`Workflows` は付けない（`.github/workflows/` を変える push はホストから行う。後述「git push を使う場合」）。`Actions` は、コンテナ内から workflow を手動で起動するときだけ `Read and write` を付ける（付けると増える操作は後述「workflow の手動起動（`Actions`）」）
   - Expiration: 90日以下を推奨
2. ホストにディレクトリを作り（例: `~/.config/c3c/secrets.d/<project>`）、`chmod 700` する。中に置く各ファイルの**ファイル名がそのままコンテナ内の環境変数名（`export/` 配下のみ）になる**（`^[A-Za-z_][A-Za-z0-9_]*$` に合致しない名前は起動時に WARNING を出してスキップされる）。各ファイルは `chmod 600` し、中身はトークン文字列1行のみ（`export/` では CR・LF が除去されるが、複数行の値は連結されるため非対応。後述の gh 明示読みでは末尾の LF だけが除去されるので、CR や余分な空白を含めない）。各ファイルは実体（通常ファイル）として置くこと — コンテナにはこのディレクトリ単体がマウントされるため、ディレクトリ外を指すシンボリックリンクはコンテナ内でリンク先を解決できず、**警告なしにスキップされる**（既存のトークンファイルを流用したい場合はシンボリックリンクでなく値をコピーする）
3. メイン PAT は `SECRETS_DIR` 直下に置く（例 `SECRETS_DIR/GITHUB_MAIN_PAT`）。Issues 用を gh の明示読みだけで使う場合も直下に置く（例 `SECRETS_DIR/GITHUB_ISSUES_PAT`）。MCP・hook 等が環境変数を必要とする場合だけ `SECRETS_DIR/export/` 配下に置く（例 `export/GITHUB_MCP_PAT`。`export/` ディレクトリ自体も `chmod 700`）
4. ターゲットプロジェクトの `.c3c/env` に `SECRETS_DIR=~/.config/c3c/secrets.d/<project>` のようにパスを書く。`.c3c/env` はホスト固有のパスを含みうるため gitignore 対象であり、そもそもコミットされない
5. ディレクトリが存在しない場合は起動時にエラーで停止する（fail-closed）。ディレクトリが `700` でない、または中のファイルが `600` でない場合は警告が出る

トークンはホスト上のファイルとしてのみ扱われ、コンテナの `environment:` には渡らない（`podman inspect` 等にも露出しない）。メイン PAT はファイルパスのみが `GITHUB_MAIN_PAT_FILE` として export され、値自体は export されない。`export/` 配下のトークンのみ、ファイル名と同名の環境変数として値ごと export される。**既に環境に存在する変数名（`PATH` 等）と衝突する場合は、既存の値を上書きせず警告を出してスキップする**。

これは汎用の環境変数注入機構であり、GitHub トークンに限らず任意のシークレットを持ち込める。持ち込んだ変数はコンテナ内の全プロセス（Claude 本体・hooks・任意の npm スクリプト等）から読めるため、1コンテナに持ち込むのはそのプロジェクトで実際に使う最小本数に留めること。**`export/` に `GH_TOKEN`/`GITHUB_TOKEN` という名前のファイルを置くと `gh` CLI の ambient 認証が復活する**（本設計の意図に反するため非推奨。明示的な opt-in と理解した上でのみ行うこと。同様の理由でコンテナ内での `gh auth login` の実行も推奨しない）。

**PAT を gh CLI に明示的に渡す**: 次はコンテナ内で、直下の `GITHUB_ISSUES_PAT` を使う例。`OWNER/REPO` は対象リポジトリへ置き換える。ホストの `SECRETS_DIR` はコンテナ内では `/home/node/.config/c3c/secrets` にマウントされる（v15.1 系で使えた旧パス `/home/node/.config/claude-container/secrets` は v16 で廃止した）。コンテナの中の `~/.config` には node がディレクトリを作れる（ブラウザや gh などの設定）が、秘密のマウントの親 `~/.config/c3c` は node が改名も削除もできない（`~/.config` は root 所有・`1777`・sticky、`~/.config/c3c` は root 所有・`755`。#275）。`~/.config` そのものは node が改名・移動できる（既知の限界。改名できるのは、秘密をもともと読める node だけで、別のパスに見えても読める者は増えない。作り直していない古いイメージの Copilot の sandbox の中からは `/home/node` が見えない）。#275 より前のイメージでは `~/.config` に node が書けないので、`-b` で作り直す。

```bash
(
  set +x
  github_pat=$(cat /home/node/.config/c3c/secrets/GITHUB_ISSUES_PAT) || exit 1
  [ -n "$github_pat" ] || { echo "ERROR: PAT ファイルが空です" >&2; exit 1; }
  GH_TOKEN="$github_pat" gh issue list --repo OWNER/REPO
)
```

メイン PAT を使う場合は `cat` の引数を `"$GITHUB_MAIN_PAT_FILE"` に、最後の gh コマンドを目的の操作に置き換える。ファイルを読めない場合や値が空の場合は gh を実行しない。サブシェル内でトレースを無効にし、値は対象の gh プロセスとその子プロセスに `GH_TOKEN` として渡す。これは不要な環境継承を減らす手順であり、ファイルを直接読めるプロセスからのアクセス制御ではない。この括弧内で値を表示する `echo`・`env` や `set -x` の再有効化を行わない。

**常時 export をやめる場合**: 移動前に `.mcp.json` の `${GITHUB_MCP_PAT}` と hook 等の参照を確認する。MCP を使い続けるなら export 配置を維持する。MCP をやめるなら対応する MCP 設定を外し、hook は明示読みに変更してから、ファイルを直下へ移す。直下でも `GITHUB_MCP_PAT` という名前のままなら用途確認の WARNING が出るため、gh 専用には `GITHUB_ISSUES_PAT` 等の名前を使う。移動だけでは既存プロセスに継承済みの値は消えないので、対象コンテナを終了して起動し直す。配置変更自体にリビルドは不要。非 export 化は漏洩済みトークンの失効・再発行の代わりにはならない。

**設定済みスコープの確認**: **現時点で fine-grained PAT の対象リポジトリ一覧を機械的に取得する手段は存在しない**。GitHub側にも対象リポジトリを一覧で返すAPIは無く（個人アカウント所有リポジトリ向けの同等APIは存在しない。組織所有リポジトリ限定の `GET /orgs/{org}/personal-access-tokens/{pat_id}/repositories` はGitHub App専用でPATでは使えない）、本プロジェクトもPAT設定変更への追従コストを避けるため対象リポジトリ自体を保持しない。したがって個別リポジトリ単位で疎通確認するしかない: 上記の明示読み手順で確認対象のトークンを渡し、`gh api /repos/<owner>/<repo>` を実行し、**private リポジトリに対してのみ** 200/404 がスコープ判定として機能する（200＝アクセス範囲内、404＝範囲外）。**public リポジトリはこの方法で判定できない**: GitHub は public リポジトリのメタデータ（`GET /repos/{owner}/{repo}` とその `permissions` フィールド）をトークンの `Repository access` 設定に関わらず常に200で返すため、公開リポジトリでは到達可否も `permissions` の値もスコープの証拠にならない（実機検証済み。詳細: `#13`）。public リポジトリの実効スコープを確認したい場合は、PAT設定画面（Web UI）の `Repository access` 一覧を直接確認すること。実際の書き込みの可否は、承認済みの実作業を行った結果で確認し、権限確認だけのために書き込み操作を追加しない。対象範囲の正本は常にPATの `Repository access` 設定側にある。

**トークンの更新**: 期限が近づいたら GitHub 側でトークンを再生成し、対応するファイルの中身を新しい文字列で上書きするだけでよい。ビルド時に焼き込まれる設定ではなくランタイムマウントなので、リビルド（`-b`）は不要 — 次回起動時に読み直される。

**注意**: 起動時のチェックはファイルの存在とパーミッションのみで、トークン自体が期限切れかどうかは検証しない。期限切れのトークンが入っていてもコンテナは正常に起動し、実際に `gh` コマンドで GitHub API を呼んだ時点で初めて認証エラーになる。気づかず放置しないよう、設定した `Expiration` をどこかにメモしておくこと。

**GitHub 公式 MCP サーバーを使う場合のレシピ**: `gh` CLI でなく MCP 経由で GitHub を操作したい場合、次のように設定する。

1. ターゲットプロジェクトの `.c3c/allowed-domains.txt` に `api.githubcopilot.com` を追加する（ビルド時焼き込みのため `-b` での再ビルドが必要）
2. `SECRETS_DIR/export/` に PAT ファイルを置く（例: ファイル名 `GITHUB_MCP_PAT`。**Issues 限定などスコープを絞ったトークンを推奨** — MCP サーバーのツール一覧には push・PR マージ・Release 作成等の書き込みツールも含まれており、広いスコープのトークンを渡すとそれらが実効化してしまうため）
3. ターゲットプロジェクトの `.mcp.json` に以下のように書く（Claude Code は `${VAR}` を環境変数から展開する）:
   ```json
   {
     "mcpServers": {
       "github": {
         "type": "http",
         "url": "https://api.githubcopilot.com/mcp/",
         "headers": {
           "Authorization": "Bearer ${GITHUB_MCP_PAT}"
         }
       }
     }
   }
   ```

GitHub 公式リモート MCP サーバーの既定の認証は OAuth（ブラウザでのログイン）だが、headless なコンテナ内ではブラウザを開けないため、上記のような PAT を `Authorization` ヘッダで渡す方式が現実的な選択肢になる。なお hooks 等のシェルスクリプトによる自動化は MCP サーバーを呼び出せない（MCP は Claude が使うツールであり、shell から直接叩けるものではない）ため、gh CLI の同梱自体は MCP 導入後も維持している。

**二次防御（`permissions.deny`）**: MCP のトークンスコープを絞っていても、将来広いトークンへ差し替えられた場合に備え、対象プロジェクトの `.claude/settings.json` に write 系 MCP ツールの `permissions.deny` を設定することを推奨する:
```json
{
  "permissions": {
    "deny": [
      "mcp__github__push_files",
      "mcp__github__merge_pull_request",
      "mcp__github__pull_request_review_write",
      "mcp__github__create_or_update_file",
      "mcp__github__delete_file"
    ]
  }
}
```
一次防御は PAT スコープ（issues 限定なら書き込みツールはサーバー側で 403 になる）。deny は二次の多層防御であり、MCP サーバー側の将来のツール追加に対しては fail-open（新設ツールは自動では塞がれない）である点に注意。issue 系ツール（`issue_write`・`add_issue_comment`・read/list/search 系）は通常どおり使えるよう deny 対象から外すこと。mod は deny 規則と hook を越えうる（「セキュリティモデル」節）。

**v3 以前からの移行**: `GH_TOKEN_FILE`・`GH_TOKEN_SECONDARY_FILE`・`SECRETS_DIR/noexport/` は v4 で撤廃された（後方互換なし）。

| 旧 | 新 |
|---|---|
| `GH_TOKEN_FILE` | `SECRETS_DIR` 直下（例 `GITHUB_MAIN_PAT`） |
| `GH_TOKEN_SECONDARY_FILE` | gh の明示読みだけなら `SECRETS_DIR` 直下（例 `GITHUB_ISSUES_PAT`）。MCP・hook 等が環境変数を必要とする場合は `export/`（例 `GITHUB_MCP_PAT`） |
| `SECRETS_DIR/noexport/GIT_PUSH_TOKEN` | `SECRETS_DIR/GITHUB_MAIN_PAT`（push・PR用トークンに統合） |

legacy 変数が設定されたまま起動すると fail-closed で停止し、上記の移行手順が起動ログに表示される。実体ファイルを削除・移動する前に、他プロジェクトから同じファイルを参照していないか必ず確認すること（削除は本移行のスコープ外 — 参照確認が済むまで残す）。

**git push を使う場合（`SECRETS_DIR/GITHUB_MAIN_PAT`）**: デフォルトでは git のリモート操作のうち push は不可（後述「何ができて何ができないか」節）。メイン PAT に `Contents: write` を付与すると有効化できる。

1. GitHub の Fine-grained PAT を作成する。Repository access は push 先リポジトリのみに限定し、Repository permissions で `Contents: Read and write` を付与する（push には `Contents: write` が必要）。GitHub 側の branch protection（レビュー必須化・force-push 禁止等）の併用を推奨する
2. トークン文字列を `SECRETS_DIR/GITHUB_MAIN_PAT`（直下、export されない）という名前のファイルに保存し `chmod 600` する
3. ターゲットプロジェクトの `.c3c/env` に `SECRETS_DIR=...` を設定する（他用途で設定済みなら追加設定不要）
4. `Dockerfile.claude` の変更を伴うため `-b` での再ビルドが必要

起動すると `entrypoint.sh` が `SECRETS_DIR/GITHUB_MAIN_PAT` の存在を検知し `GIT_ASKPASS` を自動設定する（トークンの値自体は export されない。パスのみ `GITHUB_MAIN_PAT_FILE` として export される）。以降、対象リポジトリへの `git push`（**HTTPS リモート限定** — SSH リモートには効かない）は、`git-askpass.sh` がトークンをファイルから都度読んで応答するため、追加の手動操作なしに通る。`git-askpass.sh` は github.com 宛の Username/Password プロンプトにのみ応答する fail-closed 設計で、他ホスト・想定外のプロンプトには応答しない。

このトークンは private リポジトリの fetch/pull にも有効になる（`Contents: Read` 相当を含むため）副作用がある点に注意。また `Contents: write` を持つ同じトークンは前述の明示読み手順で `gh pr merge ...` のような gh CLI の操作にも使えてしまうため、push だけでなく PR マージも「できるが、黙ってはできない」（明示読みという一手間を要する）状態になる点を理解した上で運用すること。

`GITHUB_MAIN_PAT` を検知すると、`entrypoint.sh` は `GIT_CONFIG_*` 環境変数で `credential.helper` を空にリセットする。これは、`GITCONFIG_FILE`（後述）でマウントしたホストの gitconfig に `credential.helper = store` 等の設定が含まれていても、`git-askpass.sh` が都度読んだトークンを `~/.git-credentials` へ平文で永続化させないための対策（マウントされる `~/.gitconfig` は read-only のため `git config --global` での上書きはできず、全 config ファイルより後に適用される `GIT_CONFIG_*` 環境変数がこの目的で使える唯一の手段）。

**force push 対策**: `GITHUB_MAIN_PAT` はコンテナ内からの `git push --force` 等の強制上書きも素通しするため、対象プロジェクトの `.claude/settings.json` に `permissions.deny` で `Bash(git push --force:*)` を追加するのが一次防御になる。ただしこの deny はコマンド文字列の前方一致で判定されるため、フラグ後置形（`git push origin master --force`）・`git -C <path> push --force`・`+refspec` 形式（例: `git push origin +feature:main`）は素通しする既知の限界がある。`--force-with-lease` は `--force` で始まらない別オプションのため `Bash(git push --force-with-lease:*)` を別途追加する必要がある。この見逃し範囲を deny ルールの列挙だけで完全に塞ぐのは煩雑なため、「force push はユーザーの明示承認後のみ」という CLAUDE.md 等の文書ルールを二重の防波堤として併用することを推奨する（利用側プロジェクトでの実機検証を踏まえた知見）。

**workflow ファイルを含む push（`.github/workflows/`）**: `.github/workflows/` 配下のファイルを作成・更新する push は、トークンに workflow の権限（fine-grained PAT では Repository permissions の `Workflows`。[公式の権限表](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens#repository-permissions-for-workflows)）が無いと、GitHub に次のエラーで拒否されることがある。拒否されたブランチは更新されない。例外として、同じパスで同じ内容のファイルが同じリポジトリの別のブランチにあれば、この権限が無くても commit できる（[OAuth の `workflow` scope の公式の説明](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps)。fine-grained PAT の `Workflows` に同じ例外があるかは確かめていない）。そのため、別のブランチにある版の workflow を持ち込む push は、この権限が無くても通りうる。

```text
! [remote rejected] <branch> -> <branch> (refusing to allow a Personal Access Token to create or update workflow `.github/workflows/ci.yml` without `workflow` scope)
```

c3c はメイン PAT に `Workflows`（`Read and write`）を付けることを推奨しない。付けると、workflow の定義そのもの（起動の条件、`GITHUB_TOKEN` の権限、参照する secrets）までコンテナ内から書き換えられ、実行の条件と権限によっては、そのリポジトリで使える secrets や `GITHUB_TOKEN` の漏洩につながりうる。ただし付けなくても、`Contents: write` があれば、既存の workflow が実行するスクリプト（テストやビルドのスクリプトなど）や、workflow が呼ぶローカルの action（`.github/workflows/` の外に置く action。例: `uses: ./.github/actions/<name>` で呼ぶ `action.yml`）は書き換えられ、Actions 上で実行されうる。その実行には、workflow が渡す secrets や `GITHUB_TOKEN` も渡りうる。[#224](https://github.com/jj1xgo/c3c/issues/224) では、`Workflows` の無い fine-grained PAT で、composite action の `.github/actions/x/action.yml` を変える push が通り、`.github/workflows/ci.yml` を変える push が拒否されることを実測した（ほかの置き場所や種類の action は実測していない）。`Workflows` を付けないことは CI への影響をすべて防ぐものではなく、workflow の定義の書き換えをコンテナの権限から外すためのものである。

workflow ファイルを変える commit は、コンテナ内では commit までにとどめ、ホストの端末から push する。ホストからの push にはホスト側の認証（workflow を更新できるもの）を使い、コンテナの PAT は変えない。push の前に、ホストで workflow と、同じブランチのローカルの action の変更内容を確かめる（例: 分岐元が `main` で、ローカルの action を `.github/actions/` に置いているなら `git log -p --diff-merges=first-parent origin/main..<branch> -- .github/workflows/ .github/actions/`）（[#195](https://github.com/jj1xgo/c3c/issues/195)）。

**workflow の手動起動（`Actions`）**: コンテナ内から workflow を手動で起動する（例: [実コンテナの手動・定期検証](docs/runtime-ci.md)の `gh workflow run`）には、メイン PAT に `Actions: Read and write`（Repository permissions。[公式の権限表](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens#repository-permissions-for-actions)）が要る。無いと GitHub に HTTP 403 で拒否される。この権限は手動起動だけに絞れず、付けると、実行の取り消し・再実行に加えて、fork からの PR の workflow の実行の承認、workflow の無効化・有効化、実行・ログ・成果物・キャッシュの削除、OIDC の subject claim の設定の変更も、コンテナ内からできるようになる。`.github/workflows/` の workflow の定義の書き換えには `Workflows` の権限が要る（無いと push が拒否されることがある）。ただし workflow が呼ぶローカルの action は `Contents: write` で書き換えられる（「git push を使う場合」参照）。c3c は PAT の権限を検査しないので、付けるかは対象リポジトリの workflow を見て利用者が決める。secrets や OIDC（`id-token: write`）を使う workflow があるリポジトリ、または fork からの PR を受け付けるリポジトリでは、付ける前に次を確かめる: 手動で起動できる workflow が、`Contents: write` で書き換えられるスクリプトやローカルの action を実行するか、その実行に secrets や OIDC のトークンが渡るか。fork からの PR の実行の承認待ちをコンテナ内から外したとき、その実行に何が渡るか。OIDC の subject claim の設定を変えたとき、クラウド側がトークンを受け入れる条件がどう変わるか。コンテナから起動する必要が無ければ付けず、ホストの端末か GitHub の Web 画面から起動する。

**コンテナ内 git commit（`GITCONFIG_FILE`）**: ホストで `git config --global user.name`/`user.email` を設定していても、デフォルトではコンテナ内に反映されず `git commit` が `Author identity unknown` で失敗する。`.c3c/env` に以下を書くと解消する。

```
GITCONFIG_FILE=~/.gitconfig
```

- 未設定なら、c3c 同梱の空ファイル `empty.gitconfig` を `~/.gitconfig` として read-only マウントする（`git commit` が `Author identity unknown` で失敗するだけで、他への影響はない）。以前は `/dev/null` をマウントしており、Codex の sandbox 内では `~/.gitconfig` を読めず `git` が rc 128 で失敗していた（#149）。`empty.gitconfig` が欠けている・中身がある・symlink になっている場合は起動時に停止するので、c3c の checkout を git で復元する。c3c の置き場所のパスと、`GITCONFIG_FILE` の実体（symlink を解決した先）のパスには、コロン・制御文字を含めない（compose の volume 指定を分割するため起動時に停止する）。c3c の置き場所は、コンテナから書ける場所（`EXTRA_MOUNT`・`SHARED_MOUNT` の範囲など）に含めない。`empty.gitconfig` を書き換えられると、同じ置き場所から起動して稼働中のコンテナにも、その内容が即座に及ぶ（次回の起動は停止する）
- 設定した場合、指定ファイルが存在しなければ起動時にエラーで停止する（fail-closed）。存在しないパスをそのまま bind mount すると、ホスト側にその名前の空ディレクトリが誤って作られてしまう問題を避けるため
- read-only マウントのため（未設定時の空ファイルも同じ）、コンテナ内から `git config --global` で書き換えることはできない。編集は常にホスト側で行う（ランタイムマウントなので `-b` 再ビルドは不要、次回起動時に反映される）
- `.gitconfig` に `credential.helper` や `include.path` でホスト固有の別ファイルを参照する記述があっても、`git commit` 自体には影響しない（参照先が無ければ黙って無視される、または認証操作時に警告が出る程度）。気になる場合は `user.name`/`user.email` のみを書いた専用ファイルを別途用意し、そちらのパスを `GITCONFIG_FILE` に指定するとよい
- `GITCONFIG_FILE` を設定しても反映されない場合、`/workspace`（起動時に指定したターゲットプロジェクト）自身の `.git/config` に `user.name`/`user.email` が設定されていないか確認する。git の設定優先順位（local > global）により、マウントした `~/.gitconfig`（global 相当）より対象プロジェクトのローカル設定が優先されてしまう

**venv 等の言語ランタイム成果物は必ずコンテナ内で作成する。** ホスト側で `python3 -m venv` 等を実行してターゲットプロジェクト配下に作った場合、生成されるスクリプトのシェバン（例: `venv/bin/pip` の1行目）にホストの絶対パス・ユーザー名（例: `/home/alice/myproject/venv/bin/python3`）が焼き込まれる。同じディレクトリはコンテナ内では `/workspace` 配下・ユーザー `node` としてマウントされるため、そのパスは解決できずシェバン経由の実行（`./venv/bin/djlint` 等）が失敗する（`venv/bin/python3 -m djlint` のように venv 内の python3 をモジュール起動すれば回避できる。素の `python3` はシステム Python で venv の site-packages を見ないため不可）。venv はコンテナを起動してからその中で作成すること。

## MCP サーバーの追加

`.mcp.json` は c3c が用意する機構ではなく、Claude Code 本体が標準で持つ「プロジェクトルート（`/workspace` 直下）の `.mcp.json` を project-scoped server として自動読み込みする」機能である。そのためタイプ（http／stdio）に応じて、以下の範囲は**c3c 側を一切変更せず利用側プロジェクトの設定だけで追加できる**。

**http／sse タイプ**（リモートエンドポイントに直接接続するサーバー。例: GitHub 公式 MCP サーバー、具体的な設定例は前述「GitHub トークンの配線」節の「GitHub 公式 MCP サーバーを使う場合のレシピ」を参照）:

1. ターゲットプロジェクト直下に `.mcp.json` を置く（Claude Code が自動で読み込む）
2. 認証が必要なら `SECRETS_DIR/export/` に任意の名前でトークンファイルを置き（前述「GitHub トークンの配線」節参照）、`.mcp.json` 側で `${変数名}` として参照する
3. 接続先ドメインを `.c3c/allowed-domains.txt` に追加する（ビルド時焼き込みのため `-b` での再ビルドが必要）

**stdio タイプ**（コンテナ内でコマンドとして起動するサーバー）は、この一存では追加できない。`entrypoint.sh` が起動時に `/workspace/.mcp.json` を監査し、`command` フィールドを持つサーバーを検知するとサーバー名・実行コマンドを表示した上で対話確認（TTY 入力）を求める。確認できない場合（非対話起動、または拒否）は起動を中止する（fail-closed）。

この確認を挟む理由: stdio タイプのサーバーは、`npx` 等によるネットワーク越しの取得を経ずリポジトリに同梱されたコードとして実行できるため、http タイプと違ってファイアウォール・再ビルドという既存の壁を通らない。Claude Code 本来の MCP 承認プロンプトは壁に数えない（従来の既定 `--dangerously-skip-permissions` 下で機能しないことを実機確認済み。auto mode 下と、`--bypass` の bypass mode 下は未計測。後述「セキュリティモデル」節）ため、この対話確認が唯一の壁になる。**環境変数による opt-out は用意していない**: `.c3c/env` はリポジトリ自身が書けるファイルであり、そこで受け付けるキー（前述「環境変数」節の表）に opt-out 変数を加えれば悪意あるリポジトリも同じ行を書けてしまうため、ゲートとして意味を成さない。

stdio タイプのサーバーをどうしても使いたい場合は、`npx` 等の実行時取得（＝セッション開始のたびネットワーク越しに未検証のコードを取得する経路）でなく、`.c3c/packages.txt` 等によるビルド時焼き込み、またはホスト側インストール＋bind mount（`EXTRA_MOUNT` 等）で導入することを推奨する。**`packages.txt` 経路ではバージョン固定ができない**（`pkg=version` 形式のバージョンピンは allowlist 検証で拒否される）ため、バージョン固定が必要な場合は bind mount 経路を採ること。あわせて、npm レジストリ（`registry.npmjs.org` 等）を `allowed-domains.txt` へ追加しないこと — 追加すると `npx` 経由の実行時取得が成立し、上記の対話確認を毎回強制されるだけでなく、取得するコード自体の検証が効かなくなる。

**TOFU（Trust On First Use）による確認の省略**（#28）: 対話確認で `y` と回答すると、`c3c` スクリプトが承認時点の stdio サーバー定義のハッシュを、ホスト側 `~/.local/state/c3c/mcp-approvals/<project>` に記録する（`.mcp.json` 自体やコンテナ内には保存しない — コンテナ側から改変できない場所に置くのが目的）。次回以降の起動では、`.mcp.json` に stdio サーバーの定義が在るとき、使える記録と一致すれば対話確認を自動的にスキップし、一致しなければ（定義が変化した、記録が無い、記録のファイルが symlink などで使えない）再度確認を求める。stdio サーバーの定義が無ければ、記録の状態によらず確認は求めない。記録はプロジェクトごとに独立しており、`--clean <directory>` で当該プロジェクト分のみ、引数なしの `--clean` で全プロジェクト分をまとめて削除できる。新たに承認を記録するときと `--clean <directory>` の、置き場の途中や記録のファイルの symlink の扱い（辿らずに起動を止める・スキップする・記録で置き換える）、記録が symlink なら使わないことと、確かめた後の差し替えを見つけない限界は、後述「リポジトリの Claude 設定の確認」の承認記録と同じ（[#284](https://github.com/jj1xgo/c3c/issues/284)）。

なお `claude mcp add` によるローカル／ユーザースコープの登録（`~/.claude.json` 側）はこのゲートの対象外である。これはリポジトリ側が制御できないファイルへの登録のため「悪意あるリポジトリの初回起動」という脅威モデルには当てはまらず、各プロジェクトの利用者が自己管理する範囲になる。

### リポジトリの Claude 設定の確認（project 設定ゲート）

Claude 経路では、リポジトリの `.claude/settings.json` と `.claude/settings.local.json`（git で追跡していない local も対象）を、Claude Code の起動前に確認する（#163。理由は後述「セキュリティモデル」節）。

- 初回と、前回の承認から内容が変わったときに、ホストの端末へファイルの内容（`env` の値を含む。ASCII 制御文字は除く）が表示され、`[y/N]` の確認が出る。`y` の承認は `~/.local/state/c3c/mcp-approvals/claude-project/` に hash だけを記録し、次回からは内容が同じなら確認を省く。
- 表示するのは各ファイルの先頭 200 行までで、それより後ろは省略した行数だけを出す（hash はファイル全体から計算する）。行は表示のために分けた後の数で、改行のほかに U+2028 などでも分けるので、エディタの行番号とずれることがある。201 行目以降の hook や `env` は確認の画面に出ないので、「（以下 N 行を省略。…）」と出たら、`y` と答える前にそのファイルを直接読む（symlink なら、作業ディレクトリを `/workspace` としてコンテナの中で解決される先のファイルを読む。ホストで開くと、別のファイルになるか、開けないことがある）。
- TTY が無いと、未承認のまま起動しない。ホストで承認した後、本起動の前に内容が変わった場合は、コンテナ内でもう一度確認が出る（TTY が無ければ止まる）。
- 確認を出さずに起動を止める条件: project 設定での plugin の有効化（`enabledPlugins`）、`env` の `CLAUDE_CODE_PLUGIN_*`、`extraKnownMarketplaces`、skills-directory plugin（`.claude/skills/*/.claude-plugin/plugin.json`）、`.mcp.json` の `headersHelper`。判定できないとき（壊れた JSON、`/workspace` の外を指す symlink や解決できない symlink、読めないファイル、1 MiB を超えるファイル）も止まる。
- `.claude/skills/` で確かめるのは、`.claude/skills` 自体と、各項目 `.claude/skills/<name>` から `.claude-plugin/plugin.json` までの各段。どこかの段がリポジトリの外を指す symlink や解決できない symlink なら止まる（権限エラー等で段を確かめられないときも止まる）。それより下にある skill のファイル（例: `.claude/skills/foo/SKILL.md`）がリポジトリの外を指していても止まらない（skills の本文は審査しない。[SECURITY-CLAIMS の C-5](SECURITY-CLAIMS.md#c-5)）。
- 作業ディレクトリが Claude Code の設定ディレクトリの親（既定の `~/.claude` ならホームディレクトリ。`c3c ~` など）だと、user 設定（`~/.claude/settings.json`・`settings.local.json`・`~/.claude/skills/`）が `/workspace/.claude/` の project 設定として見え、表示と確認の対象になる。user 設定が確認の前に止める条件や判定できない条件に当たれば（plugin の有効化、`extraKnownMarketplaces`、`env` の `CLAUDE_CODE_PLUGIN_*`、`~/.claude/skills/` の skills-directory plugin やホームの外を指す symlink など）、起動しない（`--check` も `[FAIL]`）。この構成では、`~/.claude` の読み取り専用保護が `/workspace` 経由の書き込みには効かないので、起動時に WARNING が出る（後述「セキュリティモデル」節の「ホストの Claude Code 設定の読み取り専用保護」の限界 (1)）。
- `.claude` か `.mcp.json` を持つリポジトリは、この確認に対応していない旧イメージでは起動せず、`-b` での再ビルドを案内する。どちらも持たないリポジトリは従来どおり起動する。
- 承認記録は `--clean <ディレクトリ>`（そのプロジェクト分）と引数なしの `--clean`（全件）で消える。環境変数による opt-out は無い。
- 新たに承認を記録するとき（`y` と答えたとき）、承認記録の置き場の途中（`mcp-approvals`・`claude-project`）が symlink かディレクトリでなければ、記録せずに起動を止める。`--clean <ディレクトリ>` はその記録を消さずにスキップする（[#284](https://github.com/jj1xgo/c3c/issues/284)。どちらもリンク先の外のディレクトリを作る・モードを変える・書く・消すことはしない）。この書き込みと `--clean <ディレクトリ>` が保証するのは、起動の身元情報の置き場と同じく、段へ入る前の lstat で symlink かディレクトリでないと判定した段に入らないことと、入るたびの全段の device と inode の照合（[#297](https://github.com/jj1xgo/c3c/issues/297)）まで。段の名前が続いていることと、照合の途中・照合の後の差し替えは確かめない（「[起動の身元情報](#起動の身元情報)」の限界）。`--clean <ディレクトリ>` は、途中の段に安全に入れないとき（入れない、入った先が確かめたディレクトリと違う、置き場の段から state ディレクトリまでの照合が外れた〈[#297](https://github.com/jj1xgo/c3c/issues/297)〉）と、置き場が見つからないか確かめられないときも、消さずにスキップしてその理由を表示する（[#302](https://github.com/jj1xgo/c3c/issues/302)）。記録のファイル自体が symlink なら、リンク先へ書かずに記録で置き換える。記録を書く一瞬の間は Ctrl-C や端末を閉じたときの信号（INT・HUP・TERM）を受け流し、書き込み用の一時ファイルを置き場に残さない（[#301](https://github.com/jj1xgo/c3c/issues/301)。Ctrl-C・端末を閉じたとき・TERM のどれでも、書き込みの途中に届けば記録を書き終えてから起動が止まる〈書き込みに入る前〈置き場に入る間など〉に届けば、書かずに止まる。ただし c3c の PID だけに送った信号〈`kill <PID>` など〉は書き込みの処理に届かないので、その処理が始まった後〈置き場に入る間を含む〉に届けば書き終えてから止まる。終了コードは Ctrl-C で 1、端末を閉じたとき 129、TERM 143。[#309](https://github.com/jj1xgo/c3c/issues/309)〉）。SIGKILL で止められたときは、記録の書き込みが c3c の終了の後に終わりうる（既知の限界）。記録のファイルが symlink（先が無いものも）なら、起動と `--check` は `WARNING:` を出して記録を使わず、未承認として扱う（先は見ない。その設定を使わないプロジェクトでも知らせる。起動が続くかは、確認の結果による。`--check` は、ほかに失敗する検査が無ければ `WARN` で終わる）。記録の置き場の途中（`mcp-approvals`・`claude-project`）が symlink か、ディレクトリでないか、入る権限が無くて中を確かめられなければ、起動は確認の画面より前に `ERROR:` で止まる（その設定を使わないプロジェクトでも同じ。`--check` は初めに 1 回だけ `ERROR:` を出し、終了コード 1 で終わる）。`~/.local/state/c3c` そのものの symlink は許す。限界: 記録を読む処理とコンテナへの bind は置き場のパスで開くので、確かめた後の差し替えは見つけない。また、c3c が動いている間に、置き場に届く rw のマウントを持つ別のコンテナが置き場の中の名前（書き込み中の一時ファイルなど）を差し替える競合は防がない。

**既存の利用者への影響と移行**:

1. `.claude` か `.mcp.json` を持つリポジトリは `-b` で作り直す（`--check` が `[FAIL]` と `-b` の案内を出す）。
2. project の `.claude/settings*.json` で plugin を有効にしているリポジトリは起動しなくなる。plugin は user 設定（`~/.claude/settings.json`）で有効にする（`--check` が `[FAIL]` で知らせる）。
3. 未承認のリポジトリを TTY なし（スクリプト等）で起動していた場合は、一度対話で起動して承認する。
4. `.claude`、`.claude/skills` やその各項目 `.claude/skills/<name>`（と、その `.claude-plugin/plugin.json` までの途中の段）、`.claude/settings*.json`、`.mcp.json` を、リポジトリの外を指す symlink や解決できない symlink にしているリポジトリは起動しなくなる。実体をリポジトリ内へ置くか、user 設定（`~/.claude/skills/`）へ移す（`--check` が `[FAIL]` で知らせる）。それより下にある skill のファイル（`SKILL.md` など）の symlink では止まらない。

## Codex CLI をセカンドオピニオンとして使う

OpenAI の Codex CLI をコンテナ内の Claude Code セッションから諮問・レビュー用のセカンドオピニオンとして呼ぶ場合のレシピ。Codex は `codex exec`（非対話 CLI）として呼び出す。以前はここに Codex を stdio 型 MCP サーバー（`codex mcp-server`）として `.mcp.json` に登録する手順を載せていたが、上流の codex-cli が rust-v0.149.0 で `codex mcp-server` を非推奨にし、rust-v0.154.0（2026-09-09、[openai/codex#42993](https://github.com/openai/codex/pull/42993)）で削除したため、MCP 経路は案内しない（0.153.0 以前に固定すれば動くが非推奨経路のため推奨しない。[`#100`](https://github.com/jj1xgo/c3c/issues/100)）:

1. Codex CLI は同梱 default（`codex-version.txt`＝`latest`、`node-version.txt`＝`24.18.0`）で既定のイメージに入る（前述「利用側プロジェクトの設定」節）。別の版が必要ならターゲットプロジェクトの `.c3c/codex-version.txt` に固定版または `latest` を書く。`node-version.txt` を空にして Node.js を外す場合は `packages.txt` の `nodejs`/`npm` で npm を用意する
2. ターゲットプロジェクトの `.c3c/allowed-domains.txt` に `chatgpt.com` と `auth.openai.com` を追加する。ChatGPT アカウント認証（`auth.json`）を使う Codex は API 呼び出し先を `https://chatgpt.com/backend-api/` にハードコードしており（[openai/codex](https://github.com/openai/codex) `codex-rs/model-provider-info/src/lib.rs` の `CHATGPT_CODEX_BASE_URL` 等）、許可しないとエグレスファイアウォールに阻まれて呼び出しが失敗する。`auth.openai.com` は起動時のアカウント確認（workspace routing discovery）とトークン更新（`https://auth.openai.com/oauth/token`）に使う。許可しないと、TUI の起動時に `account/read failed ... workspace routing discovery failed` で終了する（2026-09-23、Codex 0.156.0 の認証済み対話セッションでの受入で実測。[調査記録](docs/codex-proc-investigation.md)）
3. ホストに Codex 専用の認証情報ディレクトリを用意し、`~/.codex/auth.json`（ホストで `codex login` 済みのもの）を1回だけシードコピーする。**ホストの実 `~/.codex` を `CODEX_DIR` にそのまま指定しないこと**（`~/.codex` を中に含むディレクトリ、`~/.codex` の中のディレクトリ、`~/.codex` の `auth.json`・`config.toml`・`plugins/cache` を `CODEX_DIR` の中への symlink にして共有する形も、c3c が起動を止める） — auth.json の自動リフレッシュ書き戻しのため rw マウントが必須であり、実ディレクトリを共有するとコンテナ側のコードが `config.toml`（`notify` フック等）を書き換えられ、ホストで Codex を起動した際に任意コマンドが実行される経路になる（詳細は `examples/c3c/env.example` の該当コメント参照）:
   ```
   mkdir -p -m 700 ~/.codex-container
   cp ~/.codex/auth.json ~/.codex-container/auth.json
   chmod 600 ~/.codex-container/auth.json
   ```
4. ターゲットプロジェクトの `.c3c/env` に `CODEX_DIR=~/.codex-container` を設定する（`-b` 不要、ランタイムマウント）
5. コンテナ内の Claude Code セッションから、通常のコマンドとして呼ぶ（`.mcp.json` には登録しない）:
   ```bash
   codex exec --sandbox read-only -c 'approval_policy="never"' -C /workspace "<依頼文>" < /dev/null
   ```
   `--sandbox read-only` は省略しない（呼び出し時の `--sandbox` が `config.toml` の値に勝つ。諮問・レビュー用途は読み取り専用で足りる）。`-c 'approval_policy="never"'` も省略しない（諮問・レビュー用途は sandbox の外での実行を要しない。承認の方針は呼び出し時に指定しなければ `config.toml` に従い、`approvals_reviewer = "auto_review"` のように承認要求を自動レビューに回す設定の下では、Codex が求めた sandbox の外での実行が承認されると、read-only の sandbox の外でコマンドが走りうる。`never` に固定すると、外での実行の要求は断られる。これは `never` の仕様に基づく説明で、断られる場面そのものは観測していない）。末尾の `< /dev/null` も省略しない（`codex exec` は、依頼文を引数で渡しても、stdin がパイプならその中身を `<stdin>` のブロックとして依頼文に足す〈`codex exec --help` の `[PROMPT]` の説明、codex-cli 0.163.0〉。呼び出し元の stdin がパイプのままだと、前のコマンドの出力などが依頼文に混ざりうる。オプションを足すときも残す）。`-C /workspace` で作業ルートを明示する（Codex は作業ルートの `AGENTS.md` を指示として読むため、起点を固定する）。最終応答だけをファイルに取りたい場合は `-o <ファイル>` を足す。`/workspace` が git リポジトリでない場合は `--skip-git-repo-check` が必要
6. `-b` での再ビルドが必要（`codex-version.txt`/`allowed-domains.txt` はいずれもビルド時焼き込み設定のため）

**運用上の注意**: Codex が拾う `AGENTS.md` は起点（cwd）とリポジトリの境界で変わる（[openai/codex#12128](https://github.com/openai/codex/issues/12128) は、nested な `.git` が探索の境界になる例）。`codex exec` でも起点が変われば意図しない `AGENTS.md` が拾われうるので、`-C /workspace` を毎回明示する運用を徹底すること。また auth.json のリフレッシュフローには既知の不具合報告（[openai/codex#15502](https://github.com/openai/codex/issues/15502)）があり、この領域は枯れていない可能性がある点に留意する。リフレッシュ先は `auth.openai.com` なので、手順 2 の許可が欠けていると、トークンの期限が切れた時点で呼び出しが失敗しうる。

**専用 home と新規ログイン**: `CODEX_DIR` は認証だけでなく、コンテナ用の `config.toml`・履歴・CLI の状態も保存する rw 領域で、コンテナ内では `/home/node/.codex` に固定される。ホストの実 `~/.codex` の設定・認証は共有しない。ホスト用と同じ設定が必要なら、コンテナ用にも明示的に設定する。専用ディレクトリは mode 0700、認証ファイルは 0600 で管理し、認証の本文をログやリポジトリへ保存しない。

既存認証のコピーを使わず、専用 home をマウントしたコンテナ内で新たに ChatGPT へログインする場合の CLI 操作は次のとおり。

```bash
codex -c 'cli_auth_credentials_store="file"' login --device-auth
codex -c 'cli_auth_credentials_store="file"' login status
```

CLI が表示する公式 HTTPS URL をホストのブラウザで開き、一時コードを利用者自身が入力する。デバイス認証なので localhost callback のポート公開は行わない。URL・コードの表示だけで成功とせず、CLI の成功終了と `login status` の ChatGPT ログイン表示を確認する。この操作は 2026-09-20 に codex-cli 0.155.1 の認証試験で成立したが、その試験は既存イメージと認証用 shim を使っており、今のイメージでの受入とは別である。期限切れ認証の refresh も、この成功だけでは確認できない。

**sandbox の bubblewrap（#145、#152）**: Codex の Linux sandbox は PATH 上で最初に見つかった `bwrap` を調べ、必要な機能があればそれを使う。c3c はビルド時に Codex 同梱の bubblewrap（npm が導入した `@openai/codex` の対応アーキテクチャの `codex-resources/bwrap`）を指す固定 symlink `/usr/local/libexec/c3c/codex-bwrap/bwrap` を作る。さらに npm の symlink `/usr/local/bin/codex` を c3c の起動口 `codex-launcher.sh` に置き換える。起動口はこのディレクトリを PATH の先頭へ加えてから（既に先頭なら何もしない）実体の `codex.js` を exec する。画像ライブラリ等の間接依存でシステム版（`/usr/bin/bwrap`）が入っていても、Codex は同梱版を選ぶ。`/usr/local/bin/codex` に解決される呼び出しなら経路を問わない（Claude Code の Bash ツール、ログインシェル、`podman exec`）。システム版は削除・移動・書換えをしない。Claude Code とイメージ全体の `PATH` は変わらず、Claude 本体や Codex 以外の子プロセスが名前で呼ぶ `bwrap` は従来どおり `/usr/bin/bwrap` になる。

- **直る仕組み**: 同梱版で新しい `/proc` のマウントが失敗すると、Codex はその失敗を認識して外側コンテナの procfs を引き継ぐ方式へ切り替える。システム版 0.12.0 のエラー表記はこの認識に一致しない（[調査記録](docs/codex-proc-investigation.md)）。つまり新しい procfs のマウントを成功させる変更ではない。上流が安全な既定とする新しい procfs とは保護範囲が異なる。実測（x86_64、Codex 0.156.0）では、sandbox 内から外側コンテナのプロセス一覧と `cmdline` が見えた。Codex の node ラッパーと本体の `environ` は open できなかった。詳細は調査記録の「#145 の受入」を参照する。
- **子プロセスへの影響**: 起動口が変えた PATH は、起動口を通った Codex の子プロセスへ継承されるので、Codex から名前で `bwrap` を呼ぶと同梱版になる。MCP stdio の `command = "bwrap"` も同様である（解決される実体は PATH で決まる）。システム版が必要な呼出しは `/usr/bin/bwrap` と絶対パスで書く。起動口を通らない呼び出し（`codex.js` やネイティブ本体を直接実行する場合、PATH で `/usr/local/bin` より前にある `/home/node/.local/bin` 等に別の `codex` を置いた場合）は対象外である。
- **対象外の設定**: Codex は `shell_environment_policy` に従って子プロセスと sandbox helper の環境を作り直す。c3c の保証は、起動口が同梱版のディレクトリを PATH の先頭に置いて Codex を exec するところまでで、既定の policy を前提にする。`set.PATH`・`exclude`・`inherit` 等で PATH を変える設定では、選ばれる bwrap が変わりうる（c3c は設定を強制上書きしない）。
- **信頼の置き方**: 起動口を通る Codex はすべて PATH 経由で同梱版を選ぶ（システム版の無いイメージでも同じ経路にそろえる）。PATH 経由の選択では、上流の同梱版専用の起動経路（ビルド時 digest との照合と `/proc/self/fd` 経由の exec）を通らない。c3c は独自の hash 固定や起動時 checksum を加えず、npm による導入物と root 所有のイメージを信頼する。ビルド時に、help の必須 4 項目（`--as-pid-1`・`--perms`・`--argv0`・`--ro-bind-fd`）を検査する。あわせて、リンク・実体・全親ディレクトリが root 所有で、group/other から書き込めないことも検査する。`test-build.sh` は最終イメージでも node から書き込めないことを確認する。root やイメージ自体の改ざんは防御対象外で、上流の digest 検証と同等の保証ではない。
- **旧イメージ**: 起動口と固定リンクはビルド時にイメージへ焼き込まれるため、#152 より前にビルドしたイメージ（#145 より前を含む）では、Claude Code の Bash ツールなどから名前で呼ぶ `codex` が起動口を通らず、システム版が選ばれて `/proc` のエラーになりうる。`--check` と通常起動は境界アセットのドリフトを WARNING で示す。`c3c -b <ディレクトリ>` で再ビルドする。
- **起動時の検査**: 起動口は、固定リンクが無い・壊れている・実行できない場合に `ERROR: Codex 同梱の bubblewrap がありません。-b で再ビルドしてください。` を出して終了コード 1 になり、Codex を起動しない。上流の PATH 探索は、存在しない・実行できない候補を飛ばして次の候補（`/usr/bin/bwrap`）を選ぶので、この検査はシステム版へ黙って戻ることを防ぐ fail-closed である（help が不適合な先頭候補の場合は、上流は同梱版の経路へ進む）。

## c3c 入口

`c3c` が唯一の入口（通常ファイル）で、呼出名に関わらず次の引数解釈になる（c3c 第2a段階で導入、旧入口 `claude-container` は削除済み。v22 で CLI の選択を外し、起動するのは Claude Code だけになった）。設定ディレクトリは第2b-1段階で `.c3c/` を標準にした（旧名 `.claude-container.d/` は v16 で読み取りを廃止した。移行手順は前述「旧名 claude-container からの移行（v16）」節。入口名で探索結果は変わらない）。

| 入力 | 動作 |
|---|---|
| `c3c [<dir>]` | Claude Code を起動する。dir 省略時は現在のディレクトリ。端末の有無によらず尋ねない |
| `c3c --bypass [<dir>]` | Claude を `--permission-mode bypassPermissions` で起動する（[#278](https://github.com/jj1xgo/c3c/issues/278)）。`--clean`/`--clean-missing` との併用は終了コード 2。次の起動は指定しなければ auto。`.c3c/env`・シェル環境（`CC_CLAUDE_PERMISSION_MODE`・`BYPASS`）では指定できない。この機能より前にビルドしたイメージ（label `io.c3c.claude-permission-mode-support` が 1 でないもの）では起動前に止まるので `-b` で再ビルドする。`--check --bypass <dir>` はこの label も診断する。起動のときは、すべての本起動と同じく、ビルドの後に読んだイメージの ID（`INFO: 起動するイメージを ID … に固定します。`）で検査用コンテナと本起動を起動し（`compose.image-pin.yml`。後述「アーキテクチャ」節の `compose.yml`）、`--bypass` ではその ID と同じ出力から label も確かめて、読めないか合わなければ起動前に止まる（確かめた後に同じプロジェクトを古い c3c で作り直しても、古いイメージで auto に化けない）。扱いは後述「セキュリティモデル」節 |
| `c3c --check [<dir>...]` | 無指定は既存の台帳全件診断。v21 までの CLI の選択の記憶と Codex の MCP 承認記録の置き場が残っていれば、それぞれ `[INFO]` で 1 回知らせる |
| `c3c --clean [<dir>]` / `c3c --check --clean-missing [<dir>...]` | 既存の清掃範囲。全消しの `c3c --clean` は、v21 までの CLI の選択の記憶と Codex の MCP 承認記録の置き場も消す（`c3c --clean <dir>` は消さない） |
| `c3c claude …` / `c3c codex …` / `--agent` / `--agent=<値>` / `--read-only` | v21 までの書き方。ディレクトリの解決・`.c3c/env` の読み込み・ビルド・台帳への記録より前に、案内を出して終了コード 2 で止まる（`--check`・`--clean` と一緒でも同じ）。`c3c <dir>` で Claude Code を起動すること、コンテナの中で Codex を対話で起動する機能は無いこと（Codex の対話はホストで起動する。Claude のセッションから `codex exec` で呼ぶ使い方は前述「[Codex CLI をセカンドオピニオンとして使う](#codex-cli-をセカンドオピニオンとして使う)」）を案内する |

- 止めるのは最初の位置引数の `claude` / `codex` だけ。同名のディレクトリは `./codex` や `-- codex` と書く。`--` 以降はすべて位置引数。通常起動と `--clean` のディレクトリは最大 1 件、未知のオプションは終了コード 2（旧入口の「未知オプションを位置引数として扱う」解釈は削除済みで、旧名の symlink から呼んでも同じ）。
- **終了コード**: 引数の誤りは 2、ガードによる中止は 1、それ以外は本起動の終了コード。
- **c3c の置き場**: symlink を辿った実ファイルの親の実体。その名前に制御文字（末尾の改行を含む）があれば、引数の検査の後、どのモードでも明示のエラーで止まる（終了コード 1。[#315](https://github.com/jj1xgo/c3c/issues/315)。`--help` と引数の誤りは、この検査より前に終わる）。c3c の checkout は制御文字の無い名前のディレクトリに置く。
- **PWD の属性**: 起動の前（`BASH_ENV` など）に変数 `PWD` に export・trace 以外の属性があれば、引数の検査の後、どのモードでも最初の `cd` より前に止まる（終了コード 1。[#316](https://github.com/jj1xgo/c3c/issues/316)）。
- **HOME の形**: 変数 `HOME` が、途中に `..` の段が無い絶対パスでなければ（相対パス・空・未設定を含む）、引数の検査の後、どのモードでも、何も書かず何も消さずに止まる（終了コード 1。[#371](https://github.com/jj1xgo/c3c/issues/371)）。相対パスや `..` は、c3c と podman-compose で読み方が違い、検査した `~/.claude` と違う場所がつながるため。symlink、末尾の `/`、`//` 始まり、`a..b` のような名前は使える。

実 Podman・実認証での対話受入は 2026-09-21 に Claude Code v2.1.278 で実施し、Claude の `/exit`・Ctrl-D ×2（短い間隔で 2 回）で compose と launcher の終了コードが対で 0 になることを確認した（同じ受入で確かめた Codex の起動と CLI の選択の記憶は v22 で外した）。日常利用・認証 refresh・`/resume` はこの確認に含まない。

## アーキテクチャ

主要ファイルが連携して動作する。

- **`c3c`**（bash）— エントリーポイント（唯一の入口。旧 `claude-container` は削除済みで、呼出名に関わらず前述「c3c 入口」節の解釈になる）。絶対パスを解決し、ターゲットプロジェクトのディレクトリ名（basename）をサニタイズした文字列に絶対パスの sha256 先頭8文字を付与した `PROJECT_NAME` を算出する（例: `myproject-3f2a9c1b`）。これによりイメージ名（`localhost/<PROJECT_NAME>_claude-auth-workspace`）とビルドコンテキストのステージング先（`.build-context/<PROJECT_NAME>/`）をプロジェクトごとに分離し、`podman compose -p "$PROJECT_NAME"` でプロジェクト名を明示する。以前は全プロジェクト共通の固定イメージ名・固定ステージング先だったため、異なるプロジェクトを交互にビルドすると後勝ちで上書きされる問題があった。起動 checkout 直下の設定ディレクトリ `.c3c/` を `select_project_conf_dir()` で解決し（旧名 `.claude-container.d/` があれば中止。前述「利用側プロジェクトの設定」節）、その `env` の `KEY=VALUE` 行のうち許可リストのキーだけを読み込み、`TZ` を自動検出した上で `CONTEXT` / `C3C_DIR` を設定して `podman compose run` に委譲する（`--env-file /dev/null` を付け、対象プロジェクト直下の `.env` は補間に使わない）。`-b` 指定時は `podman compose build` を `run` とは別ステップで実行する — `run --build` はビルド失敗時に既存の古いイメージへフォールバックしてしまう（fail-open）ため、分離して失敗時は起動へ進ませない（fail-closed）。ビルド前に、プロジェクト側の `.c3c/packages.txt`・`requirements.txt`・`allowed-domains.txt`・`node-version.txt`・`codex-version.txt`（無ければ c3c 同梱のデフォルト。後 2 者は Node.js 固定版・Codex CLI `latest` の default で、プロジェクト側の空ファイルは opt-out としてそのままステージする）・`allowed-ports.txt`（無ければ空ファイルを都度生成。同梱のデフォルトファイルは持たず、WARNING も出さない）と `entrypoint.sh`・`init-firewall.sh`・`ipv6-firewall.py`・`firewall-refresh.py`・`claude-project-audit.py`・`codex-launcher.sh`・`git-askpass.sh`・`validate-build-input.sh`・GitHub meta スナップショット（後述）をこのプロジェクト専用の `BUILD_CONTEXT_DIR` に集約する（`-b` 指定時、またはイメージ未ビルド時のみ実行）。`--clean <directory>` はそのプロジェクト分のイメージ・ネットワーク・ビルドコンテキストのみを、`--clean`（引数なし）は実在する c3c イメージ全てを走査して全プロジェクト分を削除する（レガシーの単一共有イメージ `localhost/claude-container_claude-auth-workspace` も同じ命名パターンで検出されるため、旧バージョンからの移行時は `--clean` の実行だけで回収できる）。`c3c` と `compose*.yml` が使う checkout 直下の固定のファイル（`compose.yml`・`Dockerfile.claude`・同梱のスクリプトと既定の設定ファイルなど）のどれかが symlink なら、起動・`-b` は、使う前に、symlink になっているファイルの全部を 1 行の `ERROR:` に並べて止まる（先は見ない）。`--check` は初めに 1 回だけ見て、symlink があれば、プロジェクトの診断をせずに終了コード 1 で終わる。`--clean` は見ない。checkout ごと symlink の先に置くことと、`c3c` を起動用の symlink から呼ぶことは、今までどおりできる。
- **`compose.yml`** — サービス `claude-auth-workspace` を定義。ビルドコンテキストは `${BUILD_CONTEXT_DIR}`（上記でステージングされたディレクトリ）、Dockerfile は `${C3C_DIR}/Dockerfile.claude` を参照する。ホストの `~/.claude.json` と `~/.claude/`（認証・設定）、同じ `~/.claude.json` を `/home/node/.claude/.claude.json` にも（コンテナの中の Claude Code は `CLAUDE_CONFIG_DIR=/home/node/.claude` なのでここから読む。マウント先 `~/.claude/.claude.json` は `c3c` が空で作る。[`#241`](https://github.com/jj1xgo/c3c/issues/241)）、対象ワークスペース（`/workspace`）、`/etc/localtime`（タイムゾーン）をマウントする。`userns_mode: keep-id` でコンテナ内ファイルのオーナーをホストユーザーに合わせる。`cap_add` で `NET_ADMIN`/`NET_RAW` を付与し、`init-firewall.sh` がコンテナのネットワーク名前空間に iptables ルールを設定できるようにする（rootless podman + `userns_mode: keep-id` ではこれらが非root ユーザー `node` の ambient set にも入り全子プロセスへ継承されるため、`Dockerfile.claude` の `ENTRYPOINT`（次項）で剥奪する。後述「セキュリティモデル」節参照）。既定の `sysctls` は `net.ipv6.conf.{all,default}.disable_ipv6=1` で IPv6 を無効化する。IPv6 を明示的に有効にした場合は `compose.ipv6.yml` でネットワークと sysctl を切り替える（「IPv6 を任意で有効にする」参照）。ホストで install した plugin をコンテナ内で読み込めるよう、`compose.plugins-alias.yml` でホストの `~/.claude/plugins` をホストと同じ絶対パス（例 `/home/<host user>/.claude/plugins`）にも `:ro` で重ねる（`c3c` の `guard_plugins_alias()` が条件を満たすときだけ追加する固定 override。後述「何ができて何ができないか」節の plugin の項と「セキュリティモデル」節の限界 (7) を参照。[`#98`](https://github.com/jj1xgo/c3c/issues/98)）。`SHARED_MOUNT_HOME_ALIAS=1` のときは `compose.shared-home.yml`（`~` 配下の同じ相対位置）と `compose.shared-host.yml`（ホストと同じ絶対パス）で `SHARED_MOUNT` の実体を `:ro` で重ね、`AGENTS_DIR` のときは `compose.agents.yml` で `/home/node/.agents` に `:ro` で付ける（いずれも `c3c` の `guard_shared_home_alias()`・`guard_agents_dir()` が値を検証したときだけ追加する固定 override。前述「ホストの指示ファイルとスキルをコンテナ内で解決する」節。[`#99`](https://github.com/jj1xgo/c3c/issues/99)）。`HOME_MOUNT`・`HOME_MOUNT_RO` のときは、`guard_home_mounts()` が値を検証したときだけ追加する固定 override `compose.home-mount.yml`（rw）・`compose.home-mount-ro.yml`（`:ro`）で、`~` 配下の同じ相対位置に付ける（前述「ホストの HOME 配下を `~` の同じ位置につなぐ」節。[`#259`](https://github.com/jj1xgo/c3c/issues/259)）。`CODEX_DIR` を設定した場合は Codex CLI の認証情報ディレクトリを rw でマウントする（他のオプトインマウントと異なり `:ro` を付けない — auth.json のトークンリフレッシュ書き戻しのため。前述「Codex CLI をセカンドオピニオンとして使う」節参照）。コンテナの中の Claude Code の記録の置き場の名前は `CLAUDE_CODE_PROJECT_DIR_NAME` の environment で渡し、値は `c3c` が `PROJECT_NAME` から export する `C3C_CLAUDE_PROJECT_DIR_NAME` だけを使う（`.c3c/env` では設定できない。#241）。対になる `CLAUDE_CONFIG_DIR=/home/node/.claude` は `entrypoint.sh` が固定値で設定し、`compose.yml` には書かない（podman-compose はホストに無い変数を service の environment の値で補間するので、書くと `${CLAUDE_CONFIG_DIR:-~}` の bind がすべて化ける）。起動する CLI は `CC_AGENT` の environment に補間しない固定値 `claude` で渡し（v22。シェル環境・`.c3c/env` の値では変わらない）、Claude の検査用コンテナと起動モードは `CC_CLAUDE_START_MODE`（既定 `run`）・`CC_CLAUDE_PERMISSION_MODE`（既定 `auto`、#278）で渡す。すべての本起動（`--bypass` の有無によらない）と検査用コンテナの run には、固定 override `compose.image-pin.yml`（`image: ${C3C_IMAGE_REF:?}`）を重ね、ビルドの後に読んだイメージの ID で起動する（#278・[#281](https://github.com/jj1xgo/c3c/issues/281)。build には重ねない）。`--bypass` でない起動で ID を読めなければ、`WARNING: … 起動するイメージを ID に固定せず、名前で起動します …` を出して名前で起動する（`--bypass` では起動前に止まる）。いずれも `c3c` が CLI 引数と起動の段から導出した値だけを export する（`.c3c/env` では設定できない）。起動の身元情報（[#281](https://github.com/jj1xgo/c3c/issues/281)）は `${C3C_LAUNCH_IDENTITY_FILE:-/dev/null}` を `/etc/c3c/launch-identity.json` に `:ro` で載せる（本起動だけ。後述「[起動の身元情報](#起動の身元情報)」）。project 設定ゲートの検査用コンテナは `compose.preflight.yml`（`tty: false` / `stdin_open: false` だけの固定 override）を重ねて起動する（前述「[リポジトリの Claude 設定の確認（project 設定ゲート）](#リポジトリの-claude-設定の確認project-設定ゲート)」節）。
- **`Dockerfile.claude`** — 既定 `debian:stable`（`.c3c/base-image.txt` で上書き可、前述「利用側プロジェクトの設定」参照。`FROM` は `COPY` より先に評価されるためファイルを直接読めず、`ARG BASE_IMAGE` 経由で受け取る。`c3c` は完全名〈`docker.io/library/debian:…`〉を渡し、label `io.c3c.base-image` にもその値が入る）をベースにビルド。`ca-certificates` を HTTP でインストール後、apt ソースの全 URI を HTTPS に書き換えてから残りのパッケージを取得する（ホスト名リテラルではなく結果ベースで書き換えるため、ミラーが異なっても無言で no-op にならない）。`packages.txt` の層の直前で、`apt-sources.txt` の外部の取得元を検査・照合して足す（#273。空なら何もしない）。root の層の最後（`USER node` の直前）に、`-b` のたびに作り直される Debian パッケージの upgrade の層（`apt-get update --error-on=any` と `upgrade --with-new-pkgs`。#248、後述「イメージの変更」）を置き、その中で、外部の APT 取得元（`apt-sources.txt`、#273）の鍵の取り直しと照合（`install-apt-sources.sh`）を update の前に行い、upgrade の前後で境界のファイルの状態を比べ（`check-boundary-files.sh`。変わっていればビルドを止める）、その直後に、ベースイメージ可変化に伴うビルド時アサーション（`setpriv`/`tini` の存在・`setpriv --ambient-caps`/`--inh-caps` の受理・apt sources に `http://` が残っていないこと）を fail-closed で実行し、境界機構の土台が壊れたまま静かにビルドが成功する事態を防ぐ。アサーションを upgrade の後に置くのは、upgrade で `setpriv` や apt sources が変わっても最終のイメージで気づくためである。apt sources に `http://` が残っていないことは、HTTPS への書き換えの直後にも確かめる。Claude Code は公式 native installer（`curl -fsSL https://claude.ai/install.sh | bash`）でインストール。非 root ユーザー `node`（UID 1000、明示的に作成）で動作し、`CMD ["/usr/local/bin/entrypoint.sh"]`（次項参照。root 所有の `/usr/local/bin` に境界アセットとして配置され、node からは書き換えられない）を実行する。`node:24`（約 1.1 GB）から切り替えた理由: native installer は glibc のみ依存で実行時に Node.js を必要としないため、軽量な Debian ベースで十分。slim ではなく full 版を使う理由: full 版には `ca-certificates` 等の基本パッケージが含まれており apt 周りの初期設定が最小限で済む。`ENTRYPOINT` は `setpriv --ambient-caps=-all --inh-caps=-all /usr/bin/tini --` で、`tini` の起動前に ambient/inheritable capability を全プロセスツリーから剥奪する（`setpriv` は exec するため居残らず、tini は PID1 のまま）。これにより `compose.yml` の `cap_add` が非root ユーザーの ambient set にも入る問題（前項参照）を打ち消し、`NET_ADMIN`/`NET_RAW` の実消費者を `sudo` 経由の `init-firewall.sh`（root、bounding set 由来）のみに限定する。tini を PID1 に据えるのは、claude 自身が PID1 だと、PID1 に再親付けされた子プロセス（ファイアウォール更新ループの sudo 補助プロセス等）が reap されずゾンビとして蓄積し、さらに claude が終了時にハングした場合（2026-07-02 に実障害: ホストカーネルの workqueue Oops により kill 不能な D 状態スレッドが残存）は PID1 自体が reap 不能なゾンビとなり、crun がシグナルを配送できず（`crun kill ... failed` / "No such process"）`podman stop` でもコンテナを回収できなくなる。tini を PID1 に置くことで reap と `podman stop` が機能し続ける（カーネル側のハング自体は tini でも防げない）。`tini` は `packages.txt` に入れず Dockerfile 固定のパッケージ行に含める — プロジェクト側 `.c3c/packages.txt` で上書きされて消えるのを防ぐため。`node-version.txt` ブロックの直後には、同じ宣言的ファイルの流儀で Codex CLI（`@openai/codex`）を npm 経由で導入するレイヤーがある（`codex-version.txt` で指定。両ファイルとも同梱 default を持ち、空ファイルは導入しない opt-out。npm 不在時はビルドをエラーで止める。詳細は内部運用issue参照）。Codex を導入したイメージでは、起動時の更新確認を無効にする要件ファイル `/etc/codex/requirements.toml` を root 所有で置く（後述「イメージの変更」節）。`packages.txt`/`requirements.txt` の取り込みも `validate-build-input.sh` による allowlist 検証を `apt-get`/`pip3` の実行より前に置く同格の fail-closed 検証で、setpriv/tini アサーションと同じく境界機構の土台が壊れたまま静かにビルドが成功する事態を防ぐ（前述「利用側プロジェクトの設定」参照）。
- **`entrypoint.sh`** — コンテナの `CMD`（PID1 は上記 tini、このスクリプトと `exec` 先の claude はその子として動く）。最初に、記録の置き場の名前 `CLAUDE_CODE_PROJECT_DIR_NAME` が 1〜64 字の `[a-z0-9_-]` でなければ firewall の適用より前に停止し、`CLAUDE_CONFIG_DIR=/home/node/.claude` を固定値で確定する（どちらも readonly。[`#241`](https://github.com/jj1xgo/c3c/issues/241)、後述「セキュリティモデル」節）。起動時に `init-firewall.sh` でエグレス制限を適用し（失敗時は起動を中断）、非特権の `firewall-refresh.py` をバックグラウンドで開始（各更新後15秒待機、状態記録とログ上限は下記参照）したうえで `claude --permission-mode auto`（Claude Code の auto mode。引数を受理しない版では起動失敗のまま止め、auto が利用できないセッションでは Claude Code 本体が Manual に戻す。いずれも旧既定の `--dangerously-skip-permissions` で再試行しない）を起動する。launcher の `--bypass`（[#278](https://github.com/jj1xgo/c3c/issues/278)）を指定したときだけ、launcher が渡す `CC_CLAUDE_PERMISSION_MODE=bypass` により `claude --permission-mode bypassPermissions` を起動する。`CC_CLAUDE_PERMISSION_MODE` は未設定なら `auto`、空文字を含む `auto`/`bypass` 以外の値は firewall の適用より前に停止する。あわせて `/workspace/.mcp.json` を監査して stdio タイプの MCP サーバーを検知した場合は対話確認を要求する（fail-closed。詳細は「MCP サーバーの追加」節参照）。`CC_AGENT` は `compose.yml` が固定値 `claude` で渡し、空文字を含む `claude` 以外の値（v21 までの `codex` を含む）は firewall の適用より前に停止し、別 CLI へ fallback しない（v22 で Codex の対話起動の経路と起動時 MCP 審査を外した。Codex CLI は Claude の Bash ツールからセカンドオピニオンとして呼ぶ。前述「Codex CLI をセカンドオピニオンとして使う」節）。`.mcp.json` ゲートの後・秘密の export より前に project 設定ゲート（`claude-project-audit.py` の verify、#163）を通す。`CC_CLAUDE_START_MODE=preflight` の検査用コンテナでは snapshot だけを元の stdout へ出して終了する。
- **`claude-project-audit.py`** — Claude 経路の project 設定ゲート helper（#163）。イメージの `/usr/local/bin/` に root 所有 755 で置き、`entrypoint.sh` が `python3 -I` で呼ぶ。`snapshot` は `/workspace/.claude/settings.json`・`settings.local.json` のファイル全体の hash と表示行を JSON で出し、`verify <記録>` は承認記録と照合する（終了コード 0 = 通す、3 = 確認が要る、1 = 止める）。plugin の有効化・`CLAUDE_CODE_PLUGIN_*` の `env`・`extraKnownMarketplaces`・skills-directory plugin・`.mcp.json` の `headersHelper` は確認の前に止め、判定できない状態（壊れた JSON・`/workspace` の外を指す symlink・読めないファイル等）も止める。
- **`init-firewall.sh`** — コンテナ起動時に root（sudo）で実行されるエグレス制限スクリプト。iptables により「許可したドメイン以外への外向き通信を遮断」する（deny-by-default）。Claude Code に必要なエンドポイント（api.anthropic.com・GitHub 等）とプロジェクト指定の `allowed-domains.txt` のみ許可する。許可ドメイン宛のルール（GitHub CIDR・タグ付きドメインルール）はさらに TCP ポートを `allowed-ports.txt` で指定した範囲（既定 `443,22`）へ限定する（`#31`）。この制限は許可ドメイン宛のルールにのみ適用され、DNS（53番、指定リゾルバ限定）とホストネットワーク宛のルール（ゲートウェイ単一IPのみ許可、`/24` 全体ではない）は対象外（それぞれ別の理由でスコープが絞られているため）。GitHub IP レンジは起動時にライブ取得せず、ビルド時に焼き込まれたスナップショットを読み込むだけ（詳細は下記「GitHub meta スナップショット」参照）。設定後に、example.com へ到達**できない**こと・許可ドメイン上の非許可ポート（api.github.com:80）へ到達**できない**こと・api.github.com:443 と api.anthropic.com へ到達**できる**ことを、この順に自己検証する（GitHub 側は API クォータを消費しない TCP 接続確認）。失敗時はコンテナを起動しない（fail-closed）。ただし、許可ドメイン（`allowed-domains.txt` 指定分を含む）が恒久的に存在しない場合（NXDOMAIN）は警告に留め起動を継続する（一時的な解決失敗は従来どおり fail-closed）。DNS の A 応答が `0.0.0.0/8`・`127.0.0.0/8` の場合も、警告してその IP の追加・更新をスキップし、それだけでは起動を失敗させない。同じ応答内の他の IP や次のドメインは処理を続ける。既存の該当ルールは通常の約3分の猶予期間を経て削除する。DNS が返した private / link-local には、内部ホストの明示的な許可に使うため従来どおり許可ルールを追加する。loopback・ホストゲートウェイの別ルールによる許可も維持する。既定の IPv4 モードでは IPv6 を `compose.yml` の `sysctls` で無効化するのが主対策だが、それが効かない環境向けに本スクリプト自身も `/proc/sys/net/ipv6/conf/*/disable_ipv6` への書き込みをフォールバックとして試みる（失敗しても警告のみで起動は継続する）。いずれの結果にかかわらず、既定モードの `ip6tables` による IPv6 全遮断は最終防衛線として維持する。IPv6 有効時は専用の `ipv6-firewall.py` が AAAA と IPv6 CIDR の許可リストを管理し、この全遮断処理は実行しない。許可ドメインの IP は `entrypoint.sh` が起動する `firewall-refresh.py` により各更新後15秒待機で再解決され（`init-firewall.sh --refresh-domains`）、新しい IP を差分追加・約3分間見つからない IP を個別削除することで、CDN の短い TTL による IP ローテーションに追従する（チェーン全体のフラッシュは行わないため、更新中に新規接続が失敗する窓は作らない）。
- **`validate-build-input.sh`** — `packages.txt`/`requirements.txt`/`apt-sources.txt` の正規化・照合と、GitHub meta スナップショットの検査（後述「GitHub meta スナップショット」）を担う POSIX sh スクリプト。ビルド時（`Dockerfile.claude` の `RUN`）・起動前診断（`--check`）・テスト（`test-build.sh`）の3者が同じスクリプトを呼ぶことで、検証ロジックが複数箇所へ複製されドリフトする事態を防ぐ（`#34`）。責務は正規化と照合のみで、インストール・ネットワークアクセスは行わない。
- **`install-apt-sources.sh`**（POSIX sh）— `apt-sources.txt`（#273）の外部の APT 取得元を足す。`validate-build-input.sh` で正規化した宣言を読み、鍵を HTTPS で取り、鍵束の主鍵の指紋の集合が宣言と完全に一致したときだけ、取得元ごとの空の鍵束に import して宣言した主鍵だけを書き出し、照合し直してから `/etc/apt/keyrings/c3c-<名前>.gpg` と `/etc/apt/sources.list.d/c3c-<名前>.list` を root 所有 0644 で置く。全行の照合が通ってから書く（途中で止めても前回の鍵と取得元を半端に書き換えない）。宣言が空なら何もしない。`Dockerfile.claude` の 3 か所（`packages.txt` の層の直前の導入と、`packages.txt`・upgrade の層の `apt-get update` の前の取り直し）から呼ばれ、イメージには残らない。
- **`check-boundary-files.sh`**（POSIX sh）— upgrade の層の前後で、境界のファイル（`/usr/local/bin`・`/usr/local/libexec/c3c`・`/etc/c3c`・`/etc/sudoers.d/node-firewall`・`/etc/codex`・`/etc/claude-code`）のパス・種類・所有者・mode・symlink の先・内容の sha256 を記録して比べ、違えばビルドを止める（#273）。正直な壊れ方だけを捕まえる（悪意のある差し替えは防げない）。比べるのは upgrade の層の前後だけで、それより前でパッケージを入れる層（外部の取得元の層の gnupg、`packages.txt` の層）が、その層より前に置かれた境界のファイル（`/etc/claude-code/managed-settings.json`）を書き換えても気づけない。イメージには残らない。
- **`packages.txt`** / **`requirements.txt`** / **`allowed-domains.txt`** / **`node-version.txt`** / **`codex-version.txt`** — c3c 同梱のデフォルト apt/pip パッケージ・許可ドメイン一覧（空のフォールバック既定値）と、Node.js（固定版 `24.18.0`）・Codex CLI（`latest`）の default。プロジェクト側で上書きする場合は `.c3c/` を使う（「利用側プロジェクトの設定」参照。`node-version.txt`・`codex-version.txt` は空ファイルが opt-out）。`allowed-ports.txt` にはこの種の同梱デフォルトは無く、プロジェクト側に無ければ `c3c` がビルドコンテキスト内に空ファイルをその場で生成する（`init-firewall.sh` 自身が既定値 `443,22` を適用する、という意味。警告は出さない）。
- **`empty.gitconfig`** — 0 バイトの空ファイル。`GITCONFIG_FILE` 未設定時に `c3c` が `~/.gitconfig` の bind 元にする（read-only。前述「コンテナ内 git commit（`GITCONFIG_FILE`）」）。中身を書かない。

定期 DNS 更新の診断コマンドとログ保持方針は [定期更新の診断とログ](docs/firewall-refresh.md) を参照。

### GitHub meta スナップショット

`init-firewall.sh` の許可リストが使う GitHub IP レンジは `https://api.github.com/meta` から取得する。未認証 GitHub API のレート制限（60 req/h/IP）を避けるため、取得は `c3c` のビルドコンテキスト準備時（`-b` のたび通常1リクエスト、一時エラー時は最大3試行）に1箇所だけで行い、`Dockerfile.claude` がその結果をイメージへ焼き込む。コンテナ起動のたびのライブ取得は行わないため、何度再起動してもレート制限は消費しない。取得か検証に失敗した場合は (1) このプロジェクトの前回ステージング分（`.build-context/<PROJECT_NAME>/` に残っている）、(2) それも無いか検証に通らなければ他プロジェクトのスナップショットの新しいもの（c3c が付ける `<PROJECT_NAME>` の形の名前のディレクトリに在るものだけ。GitHub の IP レンジは変更頻度が低いため実用上問題ない。`github-meta.json` か、その 1 つ上のディレクトリが symlink のものは、`WARNING:` を出して使わない）のうち、検証に通るものを警告付きで再利用し、使えるものが無いか、置き場へ写せなければ、ビルドを中断する。コンテナ起動時の `init-firewall.sh` は、スナップショットが単一の JSON オブジェクトで `web`・`api`・`git` が文字列の配列であること、IPv4 の範囲の値が正しく 1 件以上あることを、既存のルールを消す前に確かめ、満たさなければ起動を止める。`--ipv6` のときは、IPv6 の範囲の値（`2000::/3`・`fc00::/7` の中の CIDR。ゾーン付きは不可）も消す前に確かめる（#237）。ビルド時も同じ規則で、取得したものと再利用するものの両方を `validate-build-input.sh`（kind `github-meta`）が確かめ、`Dockerfile.claude` もビルドの中で同じ検査を行う（#238）。ただし IPv6 の値の検査は `--ipv6` の起動時だけで、ビルド時の `validate-build-input.sh` は IPv6 の値を見ない（#237 の範囲外）。

### 起動・ビルド準備の通信待ち時間

GitHub meta の取得はランチャー・`test-build.sh` ともに、接続10秒、1試行30秒、
再試行2回まで（接続拒否と curl が一時的と判断するエラーが対象）とする。
再試行の開始は最初の試行から60秒まで、`Retry-After` の待機も含めて外側の
`timeout` が90秒で終了させる。終了しなければ5秒後に強制終了する。
通常の小さな JSON 取得には余裕を持たせつつ、通信不調時に数分以上待ち続けない値とした。
`--max-time` は試行ごとにリセットされ、`--retry-max-time` は進行中の試行を止めないため、
[全体を別に制限する](https://curl.se/docs/manpage.html#--retry-max-time)。
部分応答は一時ファイルに受け、取得と JSON 検証が成功した場合だけ保存先を更新する。
Ctrl-C は取得処理にも伝え、中断時も一時ファイルを清掃する。
失敗時は終了コード（curl の28はタイムアウト、timeout の124は全体上限）と上限をログに残し、
上記のスナップショット再利用へ進む。`test-build.sh --build-only` は再利用元もなければ77（not run）。

IPv4 起動時の HTTPS 自己検証は、禁止先 `example.com` が接続5秒・全体10秒、
許可先 `api.anthropic.com` が接続10秒・全体20秒で、再試行しない。
許可先でタイムアウトしても検証失敗として起動を停止する。
禁止先の通信失敗を期待する従来の判定は維持するため、これだけでは相手側の障害と遮断を区別できない。
実コンテナ CI は前後の対照通信でこの区別を補う。
これらの curl 呼び出しは `-q` で利用者の `.curlrc` を読み込まず、上限と再試行を固定する。
ビルド全体（apt 等）や DNS 更新全体の所要時間を制限する設定ではない。

ビルドの前のベースイメージの取り直し（`podman pull`、後述「イメージの変更」）は、podman の既定の再試行に任せ、c3c は時間の上限を足さない。

### 起動の身元情報

コンテナの中のセッションが、自分の動いているイメージと設定を、ホストに頼らずに名乗れるようにするためのファイル（[#281](https://github.com/jj1xgo/c3c/issues/281)）。`c3c` は本起動のたびに、ホストで次の 3 つを取って 1 行の JSON にし、コンテナの `/etc/c3c/launch-identity.json` に読み取り専用（`:ro`）で渡す。検査用コンテナ（Codex と Claude の project 設定ゲート）には渡さない。

```json
{"version":1,"image_id":"<64 桁の小文字 16 進>","project_name":"<PROJECT_NAME>","project_config_sha256":"<64 桁の小文字 16 進>"}
```

- `version`: 形式の版（今は 1）。キーはこの順のちょうど 4 つで、改行 1 つで終わる。
- `image_id`: 本起動のイメージの ID（`sha256:` を付けない）。`c3c` は本起動をビルドの後に読んだイメージの ID に固定する（前述「`compose.yml`」の段落）。固定できなかったとき（`--bypass` でない起動で ID を読めなかったとき）は `null`。
- `project_name`: `PROJECT_NAME`（`<ディレクトリ名を整えたもの>-<絶対パスの sha256 の先頭 8 桁>`）。コンテナ名の先頭と同じ。
- `project_config_sha256`: 起動 checkout 直下の `.c3c` の指紋。`.c3c` の中の symlink の「名前 -> 実体のパス」の一覧と、`find -L` で辿れるファイルの `sha256sum` の一覧を、この順につないだバイト列の sha256。ホストで次の参照のコマンド（`<.c3c のパス>` を置き換える）を実行すると、同じ値が先頭の欄に出る。空の `.c3c` の値は `abcfa6a9d4df344d1781bc2560b5e4cdcae08b39ed303063535e7e1e926a304a`。

  ```bash
  bash -o pipefail -c 'cd "$1" && [ -z "$(find -L . -type l)" ] && { find . -type l -print0 | LC_ALL=C sort -z | xargs -0 -r -I{} sh -c '\''printf "%s -> " "$1"; readlink -f -- "$1"'\'' sh {}; find -L . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum; } | sha256sum' sh <.c3c のパス>
  ```

  `c3c` は参照のコマンドより厳しく、途中の段（`find`・`sort`・`xargs`・`readlink -f`・`sha256sum`）の失敗を段ごとに見る（参照のコマンドは symlink の一覧の段の失敗を、後のファイルの一覧の段の成功で隠す）。そのため参照のコマンドが 0 で終わっても `null` になることがある。

`project_config_sha256` は次のとき `null` になる（理由を 1 行出す）。`.c3c` が無いか入れない。リンク先の無い symlink か symlink のループがある。読めないファイルがあるなど、途中の段が失敗する。起動の途中で `.c3c` が変わった（`WARNING: .c3c が起動の途中で変わりました。…`）。`c3c` は `.c3c/env` を読むかを決める前と本起動の直前の 2 回、指紋と stamp を取り、どちらかで取れないか違えば `null` にする。stamp は、`.c3c` への道筋と、`.c3c` の中で辿れる symlink（symlink にしたディレクトリの中のものを含む）ごとの行き着く先までの道筋と、`.c3c` の中のすべての項目の inode と ctime の一覧の sha256。道筋は、プロジェクトのパスの先頭から 1 段ずつ辿った一覧で（`.c3c` の中の symlink は、`.c3c` を通って行き着く先まで）、途中の symlink（`.c3c` 自体、プロジェクトのパスの途中、`.c3c` の外の段を含む）は inode・ctime・リンク先を、ディレクトリは inode を数える（プロジェクトとその上のディレクトリでないものは ctime も数える。行き着く先のファイルも inode と ctime を数える）。ctime は書き込み・`chmod`・名前の変更で必ず進み、利用者が戻せないので、途中で書き換えて元の中身に戻した変更も、`.c3c` やその途中の symlink を張り替えて元に戻した変更も、`.c3c` の中の symlink の先の途中の段（`.c3c` の外の symlink とディレクトリ）を張り替えて元に戻した変更も見分ける（起動の途中で読んだ `.c3c/env` やビルドの入力と、渡す指紋が食い違わないようにするため）。そのため `.c3c` の中の symlink の先が出入りの多いディレクトリ（`/tmp` の下など）を通ると、起動の途中でそのディレクトリの項目が増えたり減ったりしただけでも `null` になる。

次のときはファイルを渡さない（コンテナには `/dev/null` が載り、読むと 0 バイト）。`INFO: 起動の身元情報を渡しません（<理由>）。` を出し、起動は止めない。

- 置き場（`~/.local/state/c3c/launch-identity/<PROJECT_NAME>/`）が、その起動のコンテナの rw のマウント（`~/.claude` と `~/.claude.json`〈`CLAUDE_CONFIG_DIR` を設定したらその下〉・プロジェクト・`EXTRA_MOUNT`・`SHARED_MOUNT`・`CODEX_DIR`・`HOME_MOUNT`）の source から届くとき（コンテナが自分のファイルを書き換えられるため）。パスの重なり（途中の symlink と `..` の段を含む）と、device と inode（source そのものが、ホストの bind mount の別名で置き場かその祖先に載っている構成）で比べる。比べられないときも渡さない。
- 置き場のパスにコロンか制御文字を含むとき。
- 置き場の途中（`launch-identity` かその下のプロジェクトのディレクトリ）が symlink のとき。
- 置き場やファイルを作れないとき。

ファイルは起動ごとに別のもの（`launch.<launcher の PID>.<乱数>`、mode 600。置き場は 700）で、置き場の `launch-identity` とその下のプロジェクトのディレクトリでは symlink を辿らない（作る・`chmod`・後始末は、state ディレクトリからプロジェクトのディレクトリまで 1 段ずつ、symlink でない実体のディレクトリに入ったことを確かめてから行う。`c3c --clean <dir>` は、state ディレクトリから `launch-identity` まで 1 段ずつ同じ確かめをして入り、その中の `<プロジェクト名>` を `rm -rf` で消す（それが symlink ならリンクだけを消し、リンク先は消さない）。途中が symlink なら、作らずに渡さず、`--clean <dir>` は `launch-identity` までの途中の段が symlink のときに、身元情報の置き場だけを辿らずにスキップする）。辿らないことで保証するのは、段へ入る前の lstat で symlink かディレクトリでないと判定した段には入らないことと、入るたびに、その段から state ディレクトリまでの全段の device と inode を照合すること（[#297](https://github.com/jj1xgo/c3c/issues/297)）まで。段の名前が続いていることと、照合の途中・照合の後の差し替えは確かめない（下の「限界」）。ファイルは本起動が終わると（終了コードによらず、launcher が INT・TERM・HUP で止まったときも）消える。端末のウィンドウを閉じると launcher に SIGHUP が続けて 2 回届くが、そのときも消える。本起動では（ファイルを渡すかどうかによらず）、launcher は INT・TERM・HUP を受けると、本起動のコマンドが終わるのを待ち、自分の本起動の名前で探して見つかったコンテナを止めてから（ファイルを渡したときはファイルを消して）終わる（探した後にできたコンテナは止めない。後述「Podman 固有の注意」）（終了コードは HUP が 129、TERM が 143、INT が 1）。launcher にだけ届いた信号では本起動は止まらないので、そのときは本起動が終わるまで launcher も残る。コンテナの確認と停止には、再確認と猶予を含めて最長およそ 2 分かかる。後始末の間は HUP・INT・TERM・PIPE を無視する。同じプロジェクトを同時に起動しても、互いのファイルを上書きも削除もしない。`c3c --clean <dir>` はそのプロジェクトの置き場を、引数なしの `c3c --clean` は全プロジェクトの置き場を消す。`--check` は作らない。

限界:

- 中身は起動の時点の名乗りで、コンテナの中の状態の検証ではない。起動の後の `.c3c` の変更は表さない（同じプロジェクトのコンテナは `/workspace/.c3c` を書き換えられるが、それは次の起動の指紋に表れる）。
- 指紋と stamp を取る 2 回の間の変更のうち、ファイルの時刻の刻み（数ミリ秒）より短い間に書き換えて元に戻したものは、multigrain timestamps を使わないファイルシステムでは見分けない。ctime を更新しないファイルシステムでの変更も見分けない。
- プロジェクトのディレクトリやその上のディレクトリ（実体）を、名前の変更で別のものと入れ替えて元に戻したものは見分けない（中の項目が増えるだけで ctime が進むため、これらは inode だけを数える）。コンテナの中からは `/workspace` とその上の名前を変えられないが、プロジェクトの上のディレクトリを rw で載せる構成（`EXTRA_MOUNT` など）では、そのコンテナから起こせる。
- 見るのはその起動自身のマウントだけ。置き場に届く rw のマウントを持つ別のコンテナ（その起動では渡さず INFO を出す）が動いている間は、そのコンテナからほかの起動のファイルも書き換えられる。そのコンテナは、ほかの起動がファイルを作る途中に置き場の途中を symlink へ差し替えて、1 行の書き込みや compose が載せるファイルを別の場所へ向けることもできる（作る・`chmod`・後始末・清掃は symlink を辿らないが、1 行の書き込みと compose の bind は置き場のパスで開く）。また、辿らないことの確かめ（置き場の段に入るたびに、その段から state ディレクトリまでの全段の device と inode を照合する。[#297](https://github.com/jj1xgo/c3c/issues/297)）が保証するのは、照合がそれぞれのパスを調べたとき、そのパスが期待どおりのディレクトリだったことまで（照合が通るまで、その段では `chmod` も次の段を作ることもしない）。照合は device と inode だけを見るので、段の名前が続いていることは確かめない（同じ親の下で段を別の名前に変え、元の名前をそこへの symlink にされると、その別の名前のディレクトリの中で作る・消す。そのディレクトリも元と同じ親の下〈state ディレクトリの下〉にある）。照合の途中と照合の後に置き場の途中のディレクトリ自体を外へ動かして元の名前を symlink にされると、動かされた先のそのディレクトリの中で作る・消す（承認記録の置き場も同じ。動かすには置き場の親と移動先に書ける権限が要り、その権限があれば直接書けるので、これで新しくできることは無い）。rw の source の中の別のディレクトリが、置き場の途中にホストの bind mount で載っている構成は見分けない（source そのものが置き場の途中に載っている構成は見分ける）。
- launcher が SIGKILL などで止まるとファイルが残る。後の起動はそれを使わず（起動ごとに新しく作る）、`c3c --clean <dir>` か引数なしの `c3c --clean` で消える。動いているコンテナに載ったファイルは、そのコンテナが終わるまで見える。
- `podman exec` で入ったプロセスにも見える。
- `--bypass` でない起動でイメージの ID を読めないときは、名前で起動して `image_id` を `null` にする。固定した ID のイメージが本起動の前に消されると、起動は止まる。
- このファイルは境界ではなく、読む側（コンテナの中のセッション）が自分の起動を名乗る材料。新しいセキュリティの主張ではない（[SECURITY-CLAIMS.md](SECURITY-CLAIMS.md) には足していない）。

## イメージの変更

プロジェクトの移動・削除後に残るイメージは、前述の「欠落パスのイメージ清掃」で診断・限定清掃できる。

`Dockerfile.claude` を編集して `./c3c -b /path/to/project` でリビルドする。`-b` を付けると GitHub meta スナップショットの再取得（上記）が試みられ、あわせて `CACHEBUST` にその時点のエポック秒が渡されて install レイヤーのキャッシュが必ず破棄される。これにより、`-b` のたびに `install.sh` が再実行されて最新版の Claude Code が取得される。同じ `CACHEBUST` で、その前の Debian パッケージの upgrade の層（下記）も毎回走る。upgrade の層は、`apt-sources.txt` の外部の取得元の鍵を update の前に取り直して照合し直し（鍵の配信元に届かないか、提供元が鍵を替えて指紋が合わなければ `-b` が止まる）、upgrade の前後で境界のファイルを比べる（#273）。固定の apt パッケージや `packages.txt` の層は、ベースが変わらなければキャッシュを流用する（upgrade の層が、その版を更新する）。再現性が必要な場合は `CLAUDE_CODE_VERSION=1.2.3 ./c3c -b /path/to/project` のようにシェル環境で固定する（`.c3c/env` は許可リスト外のため無視される。理由は [`#62`](https://github.com/jj1xgo/c3c/issues/62)）。

**ベースイメージの取り直し**（#248）: `-b` と、イメージが無いときの初回のビルド（Claude・Codex・project 設定ゲートのどの経路でも、`-b` なしで起動したとき）は、compose の build の前に `podman pull docker.io/library/debian:<タグ>`（`base-image.txt` の値の完全名）でベースをレジストリから取り直す。手元のベースが古いままだと、Debian のセキュリティ修正が入らないためである。そのため、ビルドにはレジストリ（docker.io）と、apt の取得先（`deb.debian.org` など）への通信が要る。取り直しに失敗したら（ネットワークの不調、レジストリの障害、Docker Hub の取得の回数の上限〈ログインしていないと IP ごとに 100 回〉など）、`ERROR: ベースイメージ … をレジストリから取り直せませんでした` を出して止まり、ビルドも起動もしない。手元の古いベースで続けることはしない（fail-closed）。既存のイメージは消さずに残る。ビルドの段（apt など）の失敗は、`podman compose build の終了コード` を含む別の ERROR で止まる。どちらの失敗でも、古いイメージでは起動しない。イメージが無いときのビルドも明示のビルドで行い、compose の暗黙のビルド（`run` の中のビルド。ベースを取り直さず、失敗しても既存のイメージで起動しうる）には頼らない。ベースが新しくなった直後の `-b` は、`FROM` から後ろのキャッシュが外れて丸ごとのビルドになる。

**イメージの古さ**（#248）: ビルドの時刻（エポック秒）をイメージの label `io.c3c.build-epoch` に記録する。ビルドから 30 日を過ぎたイメージで起動すると、`WARNING: イメージ … は <N> 日前にビルドされました。Debian のセキュリティ更新を入れるには -b で再ビルドしてください。` を出す。起動は止めず、`-b` のときは出さない。`--check` でも同じ WARNING を出し、結果を WARN にする。判定は label と手元の時刻だけで行い、ネットワークへは問い合わせない。この label を持たない #248 より前のイメージでは、この WARNING は出ないが、境界アセットのドリフトの WARNING（`Dockerfile.claude` の変更）がすでに `-b` を案内する。

`.c3c/` のパッケージ一覧・外部の APT 取得元（`apt-sources.txt`）・許可ドメイン（`allowed-domains.txt`）・許可ポート（`allowed-ports.txt`）・Node バージョン指定（`node-version.txt`）・Codex バージョン指定（`codex-version.txt`）・ベースイメージ指定（`base-image.txt`）を変更した場合も、イメージへ反映するには `-b` での再ビルドが必要。c3c 側の同梱 default（`node-version.txt`・`codex-version.txt`）が変わった場合も同様で、既存イメージには境界アセットのドリフト診断（起動時の `WARNING` と `--check`）が再ビルドを案内する（旧イメージを自動では削除しない）。`entrypoint.sh`・`init-firewall.sh`・`ipv6-firewall.py`・`firewall-refresh.py`・`claude-project-audit.py`・`codex-launcher.sh`・`git-askpass.sh`・`validate-build-input.sh`・`Dockerfile.claude` 自体などビルドコンテキストへステージされるスクリプトの変更も同様（前述「アーキテクチャ」節参照）。

`.build-context/` は c3c リポジトリ直下に生成されるビルドコンテキストの生成物（`.gitignore` 対象）で、プロジェクトごとに `.build-context/<PROJECT_NAME>/` のサブディレクトリへ分離される。`./c3c --clean /path/to/project` でそのプロジェクト分のみ、`./c3c --clean`（引数なし）で全プロジェクト分をまとめて削除できる。どちらも、`.build-context/<PROJECT_NAME>/` の直下の、c3c が置く名前のもの（前の版が置いたものと、途中で止まったときの一時ファイル `github-meta.<英数字 6 字>` を含む）だけを消し、空になればディレクトリも消す。ほかのもの（同じ名前のディレクトリを含む）が在れば、残して場所を知らせる。消せないか、消えたことを確かめられないとき（中か、置き場の在るディレクトリの一覧を、終わりまで読めないときを含む）は、そのことと場所を知らせる（どちらも、それだけでは失敗にしない。引数なしでプロジェクトの一覧を読めないか、形の違う答えが混じれば、`.build-context` の中は 1 つも消さず、イメージや記録などのほかの清掃は行う）。c3c と同じ名前で置いた利用者のファイルは見分けられず、`-b` で置き換わることがあり、`--clean` で消える。引数なしの `--clean` は、`<PROJECT_NAME>` の形でない名前のものにも触れない。つなぐ場所か、ホストで読む c3c の設定（一覧は「[v26 からの移行](#v26-からの移行ビルドの材料の置き場の中を指す設定)」の表）の実体が、`.build-context` 自身かその中なら、起動・`-b` を `ERROR:` で止め、`--check` も失敗にする。`.build-context` を含むディレクトリ（checkout 全体など）をつなぐ形は、この検査では止めないので、コンテナから置き場の中を書ける。そこへ向かう途中の symlink だけが置き場の中に在る形も、この検査では止めない。c3c が自分で書く場所（`~/.local/state/c3c`、`TMPDIR`、`/tmp`）の実体が `.build-context` 自身かその中か、比べるためにどれか（`.build-context` 自身を含む）のパスを解決しようとして、できなければ、`--clean` も含めてどの操作も、初めに `ERROR:` で止める。`TMPDIR` が相対パスか、ほかの変数を指している（`declare -n`）ときも同じ。`-b` は、直下に在るものへ書き込まずに、新しく置き直す（ハードリンクでつながった外のファイルの中身は変わらない）。`.build-context` か `.build-context/<PROJECT_NAME>` が symlink か、ディレクトリでないとき、`.build-context/<PROJECT_NAME>` の直下に通常ファイルでないもの（symlink・ディレクトリなど）が在るか、どちらかの中を確かめられない（入る権限が無いなど）ときは、起動・`-b` を `ERROR:` で止め、`--check` も失敗にする（`.build-context` 自身は、どのプロジェクトを調べるかによらず、`--check` の初めに 1 回だけ見る）。この種類の検査は、symlink の先がどこかを見ない。`--clean <ディレクトリ>` は、`.build-context` が symlink なら辿らずにスキップし、`.build-context/<PROJECT_NAME>` が symlink ならその symlink だけを消す。確かめた後の差し替えは見つけない。

Claude Code の自動アップデートは `compose.yml` の `DISABLE_AUTOUPDATER: "1"` で無効化している。コンテナは `--rm` で起動するためアップデートを取得しても終了時に消えるためで、バージョン更新は `-b` でのリビルドで行う。

Codex CLI の起動時の更新確認は、イメージに焼き込む要件ファイル `/etc/codex/requirements.toml`（root 所有、`check_for_update_on_startup = false`）で無効にしている（[#183](https://github.com/jj1xgo/c3c/issues/183)、[#190](https://github.com/jj1xgo/c3c/issues/190)）。Codex は要件の値で `-c`・user・project の設定値を置き換えるため、Claude の Bash ツールから名前で呼ぶ `codex` にも、ログインシェルや `podman exec` から名前で呼ぶ対話 `codex` にも効く。対応版では、通常の `-c`・user・project の設定では再び有効にできず、node はこのファイルを書き換えられない（Codex の cloud 管理の要件と組み合わせた場合は対象外）。版の更新は `-b` の再ビルドで行う。固定版を指定している場合は `.c3c/codex-version.txt` の版を変更してから再ビルドする。`latest` はビルド時点の最新版を入れる指定で、起動するたびに最新版へ更新するものではない。既存イメージへの反映には再ビルドが必要で、境界アセットのドリフト WARNING が案内する。base image が既に `/etc/codex/requirements.toml` を持っている場合と、`/etc/codex` が root:root 0755 のディレクトリでない場合は、ビルドを止める（base image の管理ポリシーを消さず、配置を直さない）。opt-out（空の `codex-version.txt`）では作らない。確認した版: codex-cli 0.159.3・0.156.0。要件ファイルでこの設定を扱えるのは、上流のソースでは rust-v0.146.0 以降。それより前の版を `.c3c/codex-version.txt` で固定した場合は要件ファイルが効かず、ログインシェルや `podman exec` から名前で呼ぶ対話 `codex` では起動時の更新確認が止まらない（上流のソースを読んだ判断で、実測はしていない）。

## コンテナ間の永続化

コンテナは `--rm` で起動するため終了時に内部の状態は消えるが、以下の常時マウントはホストに bind mount されているため**コンテナを再起動しても保持される**（`EXTRA_MOUNT`/`SHARED_MOUNT`/`SECRETS_DIR` 等の opt-in マウントは、設定した本人がホスト側に同じパスを維持する限り同様に保持されるが、任意設定のためここには含めない — 一覧は「環境変数」節参照）。

| コンテナ内パス | ホスト側 | 内容 |
|---|---|---|
| `/home/node/.claude/` | `~/.claude/` | Claude のメモリ・設定・セッション履歴（transcript と auto memory はプロジェクトごとの `projects/<PROJECT_NAME>/` に置く。[`#241`](https://github.com/jj1xgo/c3c/issues/241)） |
| `/home/node/.claude.json` | `~/.claude.json` | Claude の認証情報 |
| `/home/node/.claude/.claude.json` | `~/.claude.json`（上と同じファイル） | コンテナの中の Claude Code が実際に読む `.claude.json`（`CLAUDE_CONFIG_DIR=/home/node/.claude` のため。#241） |
| `/workspace/` | 起動時に指定したディレクトリ | 作業対象プロジェクト |

## 何ができて何ができないか（git / gh / PAT / hook 早見表）

コンテナ内の `git` と `gh` CLI は認証の渡し方が異なる。`SECRETS_DIR/GITHUB_MAIN_PAT` を配置すると、github.com への HTTPS リモートに対する `git` の認証は `GIT_ASKPASS` 経由で配線される。一方、`gh` は既定で未認証（`GH_TOKEN` 等の ambient export を持たない）であり、同じ PAT を使う場合も「PAT を gh CLI に明示的に渡す」の手順が必要になる。PAT 配置後の `git push` 失敗も、まず接続先と起動中のコンテナへの配線を確認し、その上で PAT の有効期限・対象リポジトリ・権限やブランチ保護等の制約を切り分ける。

**操作系統別の認証経路と可否**

| 操作 | 認証経路 | コンテナ内での可否 |
|---|---|---|
| git ローカル操作（`commit` / `log` / `diff` / `branch` / `merge` 等） | 認証不要（`commit` のみ `GITCONFIG_FILE` で `user.name`/`user.email` が必要。前述） | 可 |
| git リモート操作（`push` / `pull` / `fetch`） | `SECRETS_DIR/GITHUB_MAIN_PAT` 設定時の `GIT_ASKPASS`（credential helper はリセットする） | 既定では **push は不可**。**public リポジトリの fetch/pull は認証不要のため可**（private リポジトリの fetch/pull は不可）。`SECRETS_DIR/GITHUB_MAIN_PAT`（前述）を設定した場合のみ、対象リポジトリへの push（および同トークンでの private リポジトリの fetch/pull）が可能になる。`.github/workflows/` を作成・更新する push は、メイン PAT に `Workflows` が無いと拒否されることがある（「git push を使う場合」参照） |
| `gh` CLI（素） | 認証なし | **既定で未認証・失敗する**（v4〜の正常な既定状態） |
| `gh` CLI（直下の PAT 明示読み） | 「PAT を gh CLI に明示的に渡す」の手順（メイン PAT または `GITHUB_ISSUES_PAT`） | 渡した PAT のパーミッション・対象リポジトリの範囲内で可 |
| `gh` CLI（export 済みの MCP／issues 用 PAT） | `[ -n "${GITHUB_MCP_PAT:-}" ] && GH_TOKEN="$GITHUB_MCP_PAT" gh ...`（空・未設定なら実行しない） | MCP／issues 用 PAT のパーミッション範囲内で可（通常 Issues のみ） |
| MCP（GitHub 公式サーバー） | `${GITHUB_MCP_PAT}`（`.mcp.json` の Authorization ヘッダ、export 経由） | 同上 |

**GitHub 操作が失敗したときの切り分け**

1. 失敗した操作・対象リポジトリ・ツール名・HTTP ステータスを確認する。`git`、PAT を明示した `gh`、プロジェクトの GitHub MCP、エージェントの GitHub 連携（App／Connector）は分けて扱う。連携側の認証が c3c に配置した PAT を使うとは仮定しない。連携の `403 Resource not accessible by integration` や素の `gh` の未認証だけで、配置した PAT の権限不足やコンテナ全体での操作不可とは判断しない。エラー文だけから連携の認証主体・トークン種別を確定しない。
2. `git` の失敗なら、接続先が github.com の HTTPS リモートか確認する（SSH や他ホストは ASKPASS の対象外）。起動中のコンテナで `GIT_ASKPASS` と `GITHUB_MAIN_PAT_FILE` の設定、後者が指すファイルの存在・読み取り可否を、値を表示せず確認する。未配線なら「git push を使う場合」に戻り、`SECRETS_DIR`、PAT 配置後の再起動、ASKPASS 配線に対応したイメージかを確認する。古い実装のイメージには再ビルドが必要だが、PAT の更新だけなら不要。push が `refusing to allow a Personal Access Token to create or update workflow` で拒否された場合は、配線の問題ではなく、トークンに workflow の権限（fine-grained PAT では `Workflows`）が無いことによる拒否である。c3c の推奨ではホストから push する（「git push を使う場合」参照）。
3. PAT の経路を確認する場合は、前述の明示読み手順で、目的に合った PAT を必要な `gh` コマンドにだけ渡す。明示読み手順の最後のコマンドを `GH_TOKEN="$github_pat" gh api --hostname github.com user --jq .login` に置き換えて認証、対象リポジトリの GET で読み取りを確認する。読み取り成功は書き込み権限の証明ではない。特に public リポジトリの GET やリポジトリ応答の `permissions` は、PAT の対象範囲・書き込み権限を証明しない。詳細は「設定済みスコープの確認」を参照。トークン値や環境変数全体を出力しない。
4. GitHub の PAT 設定画面で対象リポジトリと操作に必要な権限を照合する。[PR 作成](https://docs.github.com/en/rest/pulls/pulls#create-a-pull-request)には `Pull requests: write`、[PR マージ](https://docs.github.com/en/rest/pulls/pulls#merge-a-pull-request)には `Contents: write` が必要。実際の操作にはリポジトリのルールや利用側の承認条件も適用される。Issues 用 PAT の権限拡大やメイン PAT への自動切替は行わず、権限確認だけを目的とする PR 作成・マージもしない。

**メイン PAT / MCP・issues 用 PAT 対応表**

| 項目 | メイン PAT | MCP／issues 用 PAT |
|---|---|---|
| 想定用途 | push・PR レビュー・Release 作成等、主対象リポジトリへの広い操作 | issue 連絡・MCP 経由の操作（クロスリポジトリ含む） |
| 配置・export | `SECRETS_DIR` 直下。値は export されず、パスのみ `GITHUB_MAIN_PAT_FILE` として export | gh の明示読みだけなら直下（非 export）。環境変数を必要とする MCP・hook 等がある場合だけ `export/`（値ごと export） |
| 一般的に許可してよいパーミッション | 用途に応じて `Issues`/`Pull requests`/`Contents` を組み合わせる（`Contents: write` を含めると push・PR承認・マージが明示読みで可能になる点を理解した上で）。`Actions: Read and write` は workflow をコンテナ内から手動で起動する場合に限る（「workflow の手動起動（`Actions`）」参照） | `Issues: Read and write` のみ |
| 持たせるべきでないパーミッション | 用途に不要な権限（非 export でも直接読み取りは可能）。`Workflows`（workflow を変える push はホストから。「git push を使う場合」参照） | `Pull requests: write`・`Contents: write`（MCP のツール面に push・マージ等が現れ、スコープを絞らないと実効化するため） |
| 設定手順・スコープ確認 | 「GitHub トークンの配線」節参照 | 同左 |

**ホストの Claude Code 設定（`~/.claude`）の読み書き**

| 対象 | コンテナ内での可否 |
|---|---|
| user scope の設定 13 項目: `hooks/` `skills/` `plugins/` `commands/` `agents/` `workflows/` `rules/` `output-styles/` `dev-mods/` `.git/` `settings.json` `CLAUDE.md` `statusline.sh` | 読める・**書けない**（`:ro` 重ねマウント。作成・更新・削除・`/plugin` の install/update・これらへ保存される設定変更はホスト側で行う。ホスト側で更新した内容はコンテナ再起動で反映される）。**plugin について**: plugin のメタデータ（`plugins/known_marketplaces.json`・`installed_plugins.json`）はホストの絶対パスを記録しているため、`c3c` がホストの `~/.claude/plugins` をホストと同じ絶対パスにも `:ro` で重ねて解決する（`compose.plugins-alias.yml`、[`#98`](https://github.com/jj1xgo/c3c/issues/98)）。対応範囲は `CLAUDE_CONFIG_DIR`（既定 `~`）がホストの `$HOME` と一致するかその配下にある場合で、それ以外（別基点の指定、ホストの `$HOME` がコンテナ内の `/workspace`・`/data`・`/shared`・`/home/node` の配下にある場合）は起動時に `WARNING` を出し、plugin はコンテナ内で読み込めない（起動は止めない）。例外として、ホストの綴りがコンテナ内の `/home/node/.claude/plugins` と一致する場合は既存の `:ro` マウントで解決するため、別名は付けず `WARNING` も出さない。v8.2.0（`:ro` 化）から本修正までの版では、`entrypoint.sh` の旧機構（JSON の書き換え）が読み取り専用で失敗し、メタデータがコンテナ内で解決できないホストの絶対パスを指す場合（通常のホストはこれに当たる）は `cache-miss` になっていた |
| 認証（`.credentials.json`）・transcript（`projects/`）・auto memory（`projects/<p>/memory/`）・`history.jsonl` 等の状態 | 読み書き可（従来どおり） |
| project scope の設定（`/workspace/.claude/` 配下の settings・skills・agents・commands・rules・CLAUDE.md、`.mcp.json`） | 読み書き可（従来どおり。ホスト側での扱いは「セキュリティモデル」節参照） |

**ホストとコンテナをまたぐ git worktree**: 作業ディレクトリはホストとコンテナで絶対パスが違う（コンテナ内は `/workspace`）。git の既定では、linked worktree の `.git` ファイルと、main 側の `.git/worktrees/<name>/gitdir` に絶対パスが書かれる。このため、ホストで `git worktree add` した worktree はコンテナ内で `fatal: not a git repository` になり、コンテナ内で作った worktree はホストで同じように壊れる（[`#184`](https://github.com/jj1xgo/c3c/issues/184)）。両側で使う worktree は、main checkout の配下（例 `.claude/worktrees/<name>`）に相対パスで作る。相対パスは main の `.git` と worktree の相対位置を結ぶだけなので、main checkout 全体を `/workspace` にマウントし、両方がコンテナ内から見えている必要がある（`git worktree add ../feature` のように main checkout の外へ作った worktree は、相対パスにしてもコンテナ内から main の `.git` が見えない）。git 2.48 以降なら、対象 repo で `git config worktree.useRelativePaths true` を設定する。`.git/config` はホストとコンテナで共有されるので、以後どちら側で作る worktree にも効く。作成済みの worktree は、main checkout で `git worktree repair --relative-paths <worktree のパス>` を実行すると相対パスに書き直せる。この設定のもとで worktree を作成した時点、または repair で書き直した時点で、repo の config に `extensions.relativeWorktrees = true` が入り、`core.repositoryformatversion` が 1 になる。以後、git 2.48 より前の git はその repo を扱えなくなるので、ホストとコンテナの git がどちらも 2.48 以降であることを確かめてから使う。**c3c の既定のベースイメージ `debian:stable` では、この方式は使えない**（[`#242`](https://github.com/jj1xgo/c3c/issues/242)）。2026-11 時点で、`debian:stable` の git は 2.47.3 で、2.48 に届いていない。この設定を入れた repo を既定のイメージで開くと、コンテナの中の git は `fatal: unknown repository extension found: relativeworktrees` で repo を開けない。worktree の中だけでなく、main checkout の git 操作も、Claude Code の `EnterWorktree`（内部で `git worktree list` を打つ）もすべて失敗する。使うときは、`.c3c/base-image.txt` で git 2.48 以降が入るベースイメージ（例: `debian:testing`。2026-11-05 の実測で git 2.53.0）を指定して `-b` で作り直し、コンテナの中で `git --version` を打って版を確かめてから設定する（`c3c --check` は git の版を調べない）。rolling suite の再現性については前述「利用側プロジェクトの設定」の `base-image.txt` の項を参照。

**入力待ち・許可待ちの通知（ターミナルベル）**: Claude Code の `preferredNotifChannel` の既定値 `auto` は、Ghostty・Kitty・iTerm2 などの一部の端末でしか通知を出さない。Konsole などその他の端末では何も鳴らない（[公式ドキュメント](https://code.claude.com/docs/en/terminal-config#get-a-terminal-bell-or-notification)）。ベルを鳴らすには、ホストの `~/.claude/settings.json`（`CLAUDE_CONFIG_DIR` を指定している場合はその配下の `.claude/settings.json`）に `"preferredNotifChannel": "terminal_bell"` を書く（コンテナ内からは `:ro` のため書けない。反映の時期は上の表のとおり）。通知は待ちに入った直後ではなく、しばらく操作が無いときに出る（発火条件は[公式ドキュメント](https://code.claude.com/docs/en/hooks#notification)）。コンテナからの BEL（`\a`）は、tty を通してそのままホストの端末に届く（[`#157`](https://github.com/jj1xgo/c3c/issues/157)）。

**hook による追加制限**

この保護は `examples/hooks/block-pr-approve.sh` として本リポジトリに同梱されているが、プロダクト本体には配線されていない。適用するには、対象プロジェクトの `.claude/settings.json` に自分で配線する（設定例・回帰テストは `examples/hooks/README.md` を参照）。フォークにもファイル自体はそのまま同梱されるが、配線しない限り動作しない。

| 機構 | ブロックするもの | 通すもの |
|---|---|---|
| PreToolUse hook `examples/hooks/block-pr-approve.sh` | `gh pr review --approve`（短縮形 `-a`、短オプションクラスタ内の `a`、`--approve=true` / `-a=1` 等の値付き指定も含み、偽値・不正値も拒否）／ `gh api …/pulls/<N>/reviews` への `event=APPROVE`（引用符・ヒアドキュメント本文経由を含む） | `--comment`・`--request-changes` 等その他の PR 操作、および gh コマンド全般 |
| `permissions.deny` | （現状未使用 — この保護の機構は上記 hook のみ） | — |

- **役割分担の基準**: `permissions.deny` はコマンドプレフィックス/glob の静的パターンで丸ごと禁止できる場合に向く。本件は「`gh pr review` のうち `--approve` だけ拒否し `--comment` は通す」「生 API の `event=APPROVE` を JSON 本文・ヒアドキュメント内でも検出する」という文脈依存判定が必要で、deny の glob では過剰ブロックか検出漏れのどちらかになるため hook を採用している
- **既知の誤検知**: 残存 false positive（安全方向・許容）＝ 実行コマンドが `gh api` で、ヒアドキュメント本文に `pulls/N/reviews` と `event=APPROVE` の両方を引用したケース、複数行ダブルクォート文字列内の承認文字列、値付き承認フラグの偽値・不正値（値を評価せず拒否。コメント・変更要求では承認フラグ自体を省く）。残存 false negative（脅威モデル外）＝ 引用文字列内の `<<X` でヒアドキュメント除去を誤爆させる意図的難読化。脅威モデルは「Claude 自身のうっかり自律承認の抑止」であり意図的な難読化は対象外
- **参照**: リスクの詳細は「セキュリティモデル」節、hook の実装詳細・配線例・回帰テストは `examples/hooks/README.md`
- **mod**: mod は deny 規則と hook を越えうる（「セキュリティモデル」節）。

## セキュリティモデル

信頼できるリポジトリだけを扱う運用での評価と、実装未決定の強化候補は [Sandbox の今後の検討候補](docs/sandbox-considerations.md) に記録している。

Claude は既定で `--permission-mode auto`（Claude Code の auto mode）で起動し、launcher の `c3c --bypass` を指定したときだけ `--permission-mode bypassPermissions`（bypass mode）で起動する（[#278](https://github.com/jj1xgo/c3c/issues/278)。後述「bypass mode で起動したとき」）。auto が利用できないセッション（unsupported model、settings の `disableAutoMode`、サーバー側で無効等）では Claude Code 本体が Manual に戻る（[公式 permission modes](https://code.claude.com/docs/en/permission-modes)、2026-09-21 確認）。auto / Manual の判定は Claude Code 本体の機能であり、c3c はそれを境界に数えない。ガードレールはコンテナ境界 — マウントされたワークスペースと `/data`・`/shared`・`HOME_MOUNT` のマウント先への読み書きアクセスを持つ。意図したプロジェクトスコープ外の機密データを含むディレクトリはマウントしないこと。`SHARED_MOUNT`（`/shared`）は同じホストパスを設定した全プロジェクトのコンテナが完全な rw アクセスを持つ共有領域のため、相互に信頼できるプロジェクト間でのみ設定すること。既存のイメージは `-b` で再ビルドするまで旧 entrypoint（従来の既定 `--dangerously-skip-permissions`）のまま動く。起動時と `--check` の境界アセットのドリフト `WARNING` が再ビルドの合図になる（fail-open のため起動は止めない）。`CLAUDE_CODE_VERSION` で `--permission-mode auto` を受理しない版を固定している場合は起動が失敗し、旧フラグへは戻らない。

**bypass mode で起動したとき**（`c3c --bypass`、[#278](https://github.com/jj1xgo/c3c/issues/278)）: 公式の permission modes 文書は bypass mode の用途を「Isolated containers and VMs only」としている。(a) コンテナ境界（firewall、capability の剥奪、`:ro` マウント、MCP の事前審査、project 設定ゲート）は変わらない。c3c はツール使用ごとの確認の画面を境界に数えておらず、MCP の事前審査と project 設定ゲートは `exec claude` より前に走るため、起動モードに左右されない。(b) ただし、auto mode の分類器と保護パスの確認が実際に止めていたものは無くなる。公式の permissions 文書のとおり、bypass mode では `.git` や `.claude` のような保護された場所への書き込みも確認なしで通る（2026-12-06 に文書で確認。実測はしていない）。`/workspace` はホストのフォルダそのものなので、`/workspace/.git/hooks` に書かれた実行可能な hook は、ホストでそのリポジトリの git がその hook を呼ぶ操作（commit など）をしたときにホストの権限で動き、`/workspace/.git/config` の `core.fsmonitor` などに書かれたプログラムは、ホストでそのリポジトリの `git status` を打つだけでもホストの権限で動き、`/workspace/.claude` の設定はホストの Claude Code がそのフォルダを trust していれば読む（後述「ホストの Claude Code 設定の読み取り専用保護」の限界 (2)）。bypass mode は、そのリポジトリでこれらの書き込みが確認なしに起きてよいときだけ使う。(c) deny 規則と ask 規則は bypass mode でも効く（公式 permission modes 文書、2026-12-06 確認）。実機でも、Claude Code 2.1.337 の bypass mode のセッションで、managed settings の `Cd` の deny により `/cd` が拒否されること、ホストの user scope の PreToolUse hook が返した `ask` で確認が出ることを確かめた（2026-12-06）。MCP の事前審査と project 設定ゲートも、`--bypass` で未承認の `.mcp.json` の stdio サーバー・`.claude/settings.json` を置いたとき、それぞれ起動前に確認を出し、拒否で止まった（同日）。(d) 初回の確認画面: bypass mode を初めて有効にしたセッションでは、Claude Code が責任の承諾を求める画面を出し、承諾を `~/.claude/settings.json` の `skipDangerousModePermissionPrompt` に記録する（公式文書）。コンテナはホストの `~/.claude/settings.json` を `:ro` で読むので、ホストで承諾済みなら画面は出ない（2026-12-06 に Claude Code 2.1.337 で確認）。c3c はこの画面を抑えない。未承諾のときにコンテナの中で承諾を記録できるかは未計測で、ホストで一度 `claude --permission-mode bypassPermissions` を起動して承諾しておくことを勧める。`--bypass` は CLI 引数だけで受け、`.c3c/env`（リポジトリ自身が書けるファイル）では受けない。MCP の確認のゲートに env の opt-out を設けない理由（前述「MCP サーバーの追加」）と同じく、悪意あるリポジトリが同じ行を書けてしまうため。

ネットワークは既定で `init-firewall.sh` によるエグレス許可リストで制限される。Claude Code に必要なエンドポイント（Anthropic API・GitHub 等）と `.c3c/allowed-domains.txt` で指定したドメイン以外への外向き通信は遮断されるため、悪意ある pip パッケージやプロンプトインジェクションが認証情報（`~/.claude.json`）やソースコードを任意の外部ホストへ送信することを防ぐ。開放が必要な場合は `.c3c/env` に `C3C_NO_FIREWALL=1` を書いて無効化できる（自己責任）。

このガードレールが機能するのは、Claude（およびその子プロセス）がこの許可リスト自体を書き換えられないことが前提になる。`Dockerfile.claude` の `ENTRYPOINT`（前述「アーキテクチャ」節参照）でコンテナ起動時に関連 capability（`NET_ADMIN`/`NET_RAW`）を剥奪しており、iptables の実消費者は `sudo` 経由で root になった `init-firewall.sh` のみに限定される。file capabilities 付きバイナリの追加導入や `podman exec` 経由には限界が残る（[詳細](SECURITY-CLAIMS.md#c-1)）。

**制限しても残るリスク**: DNS クエリを使ったトンネリング、許可済みサービス（GitHub 等）自体への送信、CDN の共有 IP 経由の到達は原理上防げない。`/etc/resolv.conf` から IPv4 リゾルバを検出できない場合（通常の Podman 環境では稀）、DNS（53番ポート）は宛先無制限で許可される縮退動作になる（起動時に `WARNING: /etc/resolv.conf に IPv4 リゾルバがないため、DNS を任意のホストへ許可します` が出力される）。許可ドメインの IP は約15秒間隔のバックグラウンド再解決で追従するが（上記アーキテクチャ節参照）、ローテーション直後からリフレッシュが反映されるまでの数十秒間は新規接続が失敗しうる（コンテナ再起動が必要だった以前と比べれば大幅に縮小されるが、ゼロにはできない）。SNI を見るプロキシ（nginx の `ssl_preread`）への置き換えは検討したうえで見送った（[`#5`](https://github.com/jj1xgo/c3c/issues/5)）。再検討するのは、ローテーションが原因の接続失敗で作業の中断が月 5 回以上になった場合と、ECH が普及した場合。GitHub IP レンジはビルド時スナップショット固定のため、コンテナ再起動では更新されず `-b` でのリビルドが必要。ビルド時（`pip3 install` 等）のネットワークは制限されない。

**`packages.txt`/`requirements.txt`/`apt-sources.txt` のビルド時インジェクション対策にも残余がある**: これらのファイルは `validate-build-input.sh` による allowlist 検証を経る（前述「利用側プロジェクトの設定」「アーキテクチャ」節）が、PyPI は open publishing のため、`requirements.txt` の名前指定だけで任意パッケージの sdist に含まれる `setup.py` がビルド時 root で実行される経路が原理的に残る（`#34`）。apt 側は、`apt-sources.txt` で外部の取得元を足さない限り、設定済みリポジトリ（Debian と GitHub CLI）内のパッケージに限られる。外部の取得元を足すと、その提供元のパッケージのインストールスクリプトが、初回の導入と `-b` のたびの upgrade の層でビルド時 root で走る（鍵の指紋の照合は、取得元がなりすまされていないことを確かめるだけで、提供元を信頼するかどうかは利用側の判断。#273）。upgrade の層の前後で境界のファイル（`/usr/local/bin` などの root 所有のスクリプトと設定）を比べ、変わっていればビルドを止めるが、これは正直な壊れ方だけを捕まえ、悪意のある差し替え（`setpriv`・`sudo` など）は防げない。また、比べるのは upgrade の層だけで、初回の導入（`packages.txt` の層）が、その層より前に置かれた境界のファイル（`managed-settings.json` など）を書き換えても気づけない。

**claude-in-chrome 連携はファイアウォールでは原理的に遮断できない**（`#32`）: `.mcp.json` を介さないネイティブ機能のため MCP 監査ゲートの対象外で、コンテナ内から到達・実行可能である。ホスト側の通知は事前承認ではなく事後通知＋任意キャンセル（fail-open）で、コンテナ内のコードが人間の事前承認なしにホストの実ブラウザを操作しうる——「ガードレールはコンテナ境界」という前提の外側にある残存リスク（[詳細](SECURITY-CLAIMS.md#c-2)）。

**MCP サーバーの承認プロンプトを壁に数えない**: Claude Code 本来の仕様では project-scoped の `.mcp.json` サーバー利用前に承認プロンプトが表示されるが、従来の既定 `--dangerously-skip-permissions` 下ではこの確認が実行されないことを実機で確認済み（承認記録 `enabledMcpjsonServers` が空のままサーバーが稼働する）。現在の既定 `--permission-mode auto` 下と、`--bypass` の `--permission-mode bypassPermissions` 下の挙動は未計測で、いずれにせよ承認系の設定（`enabledMcpjsonServers` 等）はコンテナ内から書き換え可能なため壁にならない。stdio タイプ（コンテナ内でコマンドを実行するサーバー）は、この確認が無いままセッション開始と同時に人間・モデルどちらの判断も挟まず実行され、コンテナ内のトークン類を読めてしまうため、c3c 側で `entrypoint.sh` による対話確認ゲートを設けている（前述「MCP サーバーの追加」節）。http／sse タイプはこのゲートの対象外だが、接続先はファイアウォールの許可リストが審査する。ただし `headersHelper` を持つサーバーは、project 設定ゲート（前述「リポジトリの Claude 設定の確認」）が起動前に止める。**残存する経路**: `claude mcp add` によるローカル／ユーザースコープの登録（`~/.claude.json` 側）はこのゲートの対象外で、既に侵害されたセッションによる永続化の手段になりうる。

**`.c3c/env` は信頼できないリポジトリでは攻撃面になる**: `env` で受け付けるキー（前述「環境変数」節の表）には `C3C_NO_FIREWALL=1` のようなセキュリティ機構の opt-out 変数や、マウント先を決めるキーが含まれるため、そのプロジェクト自身の `.c3c/env` に書かれていれば有効になってしまう。信頼できないリポジトリを起動する前に `.c3c/env` の中身を確認すること。

**Claude 経路で `.mcp.json` に追加ゲートを設ける理由は、入力の信頼度でなく帰結の重大性で線を引いているため**（`#29`）: リポジトリ同梱の設定（`.c3c/env` と `.mcp.json` の両方）は、いずれも起動前に運用者がレビューする責任範囲にある——同じリポジトリに同梱される以上、どちらか一方だけを「信頼できる」「信頼できない」と区別する根拠は無い。c3c が追加の対話ゲートを設けるのは、レビューを怠った場合の帰結が「セッション開始と同時の任意コード実行」になる場合に限る（＝ `.mcp.json` の stdio 型）。`env` で受け付けるキーは許可リスト（前述「環境変数」節の表）に限られ、`PATH`・`HOME` 等ホスト側の実行や基点に影響するキーは export されない（[`#44`](https://github.com/jj1xgo/c3c/issues/44)）。対象プロジェクト直下の `.env` も compose の補間に使わない（[`#60`](https://github.com/jj1xgo/c3c/issues/60)）。別軸として、境界へ影響するキー（`EXTRA_MOUNT`・`SHARED_MOUNT`・`SECRETS_DIR`・`GITCONFIG_FILE`・`CODEX_DIR` 等）の使用は起動時に一覧して気づけるようにしている（`guard_env_boundary_keys()`）。この可視化は fail-closed ではない——`env` は運用者自身が書く設定という前提は変えていないため。

**`/workspace` の trust は全プロジェクトで共有される**（#163）: Claude Code は workspace trust を `~/.claude.json` の `projects["<repo root>"]` に保存する。c3c はどのプロジェクトも `/workspace` にマウントし `~/.claude.json` を共有するため、一度 trust を受け入れると以降どのリポジトリも trust 済みで開き、リポジトリ同梱の `.claude/settings.json`・`.claude/settings.local.json` の hook・`env`・`apiKeyHelper` 等の helper・`statusLine`・allow 規則が確認なしで効く。これは #29 の基準（セッション開始と同時の任意コード実行）に当たるため、Claude 経路では project 設定ゲートを設けている: この 2 ファイルを検査用コンテナで読み、ファイル全体の hash が初回または前回承認から変わっていればホストで内容（各ファイルの先頭 200 行まで）を表示して確認する。project 設定での plugin の有効化（`enabledPlugins`）・plugin の読み込み先を変える `env`（`CLAUDE_CODE_PLUGIN_*`）・`extraKnownMarketplaces`・skills-directory plugin（`.claude/skills/*/.claude-plugin/plugin.json`）・`.mcp.json` の `headersHelper` は、確認の前に起動を止める。対象外（残る経路）は [SECURITY-CLAIMS の C-5](SECURITY-CLAIMS.md#c-5) を参照（skills・agents・commands の frontmatter と本文、承認後のセッション中の変更、ホスト側の trust など）。

**コンテナの中の Claude の記録はプロジェクトごとに分ける**（[#241](https://github.com/jj1xgo/c3c/issues/241)）: Claude Code は transcript と auto memory を作業ディレクトリごとの `~/.claude/projects/<名前>/` に置くが、c3c はどのプロジェクトも `/workspace` で開くので、そのままでは全プロジェクトが `~/.claude/projects/-workspace/` を共有し、あるプロジェクトのセッションが書いた memory を別のプロジェクトのセッションが指示として読み込む。そこでコンテナの中では `CLAUDE_CONFIG_DIR=/home/node/.claude`（`entrypoint.sh` が固定値で設定）と `CLAUDE_CODE_PROJECT_DIR_NAME=<PROJECT_NAME>` を設定し（Claude Code v2.1.234 以降の機能）、記録をホストの `~/.claude/projects/<PROJECT_NAME>/`（auto memory はその `memory/`）に置く。名前はイメージ名・承認記録と同じ `PROJECT_NAME`（`<小文字に整えた basename 40 字以内>-<checkout の絶対パスの sha256 先頭 8 字>`）で、`c3c --check <dir>` の `[INFO] コンテナの Claude の記録の置き場:` 行で確かめられる。`.c3c/env` やシェル環境では変えられない。ログインと設定（`~/.claude.json`）は今までどおりホストのファイルを使う（`CLAUDE_CONFIG_DIR` を設定した Claude Code は `.claude.json` を `$CLAUDE_CONFIG_DIR/.claude.json` から読むので、同じファイルをそこにも重ねる。前述「ホストの Claude Code 設定の読み取り専用保護」の限界 (3)）。この変更の前にビルドしたイメージ（配置 label `io.c3c.image-layout` が 3 でないもの）は、古い Claude Code では名前が黙って無視されて共有が続くので、`-b` で再ビルドするまで起動と `--check` を止める。**限界**: (1) `~/.claude.json` の `projects["/workspace"]` に入るもの（前段の trust、local scope の MCP サーバー、許可したツールなど）は分かれない。`~/.claude/history.jsonl` のように、ほかにも `/workspace` をキーにして混ざるものがありうる（未確認）。(2) 同じプロジェクトの worktree（`/workspace/.claude/worktrees/...`）の transcript は、変更前は worktree ごとに別の置き場だったが、1 つの置き場にまとまる（auto memory はもともとリポジトリ単位で共有）。(3) 変更前の `-workspace/`（と `-workspace--claude-worktrees-*`）の記録は移さず残す。変更後の `/resume` の一覧には初めは出ない（`Ctrl+A` で全プロジェクトを出せば見える）。残したい memory は、`c3c --check <dir>` の INFO で置き場を確かめ、`-workspace/memory/` から必要なファイルをその置き場の `memory/` へ写し、`memory/MEMORY.md` に行を足す（ほかのプロジェクトの方針が混ざっていないかを確かめてから写す）。(4) シェル環境の `CLAUDE_CODE_VERSION` で v2.1.234 より古い版を固定して `-b` したイメージでは名前が無視され、`-workspace/` に戻る（共有も戻る）。c3c は Claude Code の版を検査しない。(5) ホストの `<基点>/.claude/.claude.json` は c3c が作る空のマウント先。ホストで Claude Code 自身の `CLAUDE_CONFIG_DIR` を `<基点>/.claude` に向けて使う構成では、このファイルが設定として読まれる（c3c の `CLAUDE_CONFIG_DIR` は `.claude.json` と `.claude/` を含む基点を指し、Claude Code の同名の変数とは意味が違う）。(6) 名前は checkout の絶対パスから作るので、フォルダを移す・名前を変える・別の場所に 2 つ目の checkout を作ると別の置き場になり、memory と `/resume` の一覧は空から始まる（古い置き場は残る。続けて使うには手で写す。ホストの Claude Code も別の場所の clone は別の置き場にする。共有するのは同じリポジトリの worktree とサブディレクトリ）。(7) 分けるのは、セッションが自動で読み込む置き場だけ。コンテナには `~/.claude` 全体を rw で載せているので、ほかのプロジェクトの置き場（`~/.claude/projects/<別の名前>/`）の transcript と memory も、コンテナの中から開けば読める（書ける）。変更の前から同じで、読み取りを塞ぐものではない。

**コンテナの中の Claude Code では `/cd` を使えない**（#243）: project 設定ゲートが見るのは起動したディレクトリ（`/workspace`）の設定だけである。コンテナの中で `/cd .claude/worktrees/<name>` のように別の branch の worktree へ移ると、Claude Code は移った先の `.claude/settings.json` の hook を読み込み、確認なしに実行する（worktree は main の trust を使うので、trust の確認も出ない。Claude Code 2.1.318 で実測）。c3c はこの経路を塞ぐため、イメージに managed settings（`/etc/claude-code/managed-settings.json`、root 所有 0644、中身は `{"permissions": {"deny": ["Cd"]}}`）を置いて `/cd` 全体を拒否する。managed settings は user・project・local・`--settings` のどれからも上書きできない（[公式 permissions の「Cd」](https://code.claude.com/docs/en/permissions)、[managed settings](https://code.claude.com/docs/en/managed-settings)）。拒否されると `/cd is turned off by the Cd rule in enterprise managed settings` と出る（2.1.319 では、前に `Can't move to <移動先> — `、後に `. Update the rule in /permissions to move between directories again.` が付く）。Claude Code は、この規則に「当たるツールが無い」という診断の警告を出す（2.1.318 の `/status` は `Permission deny rule "Cd" matches no known tool`〈2026-11-05〉、2.1.319 は `Deny rule Cd matches no tool · check for typos`〈2026-11-09〉）。`Cd` はツール名ではなく `/cd` を止める規則なのでこの警告が出るが、`/cd` は拒否される（2.1.318〈2026-11-05〉と 2.1.319〈2026-11-09〉で実測）。別の worktree で作業するときは、そのディレクトリを指定して c3c を起動し直す（起動した checkout がゲートの対象になる）。この managed settings を持たない既存イメージ（label `io.c3c.claude-managed-settings` が `1` でないもの）では、起動せず `-b` での再ビルドを案内する（未ビルドなら起動の前の明示のビルドが label 付きで作るので止めない。`-b` のときも見ない）。`c3c --check` も旧イメージでは ERROR を出し、結果を FAIL にする。限界（どれもこの対策の外で、文書に書くだけにしている）:

1. `/workspace` で branch を切り替えたときの project 設定の変化（Claude Code は設定ファイルの変更を監視して hook を読み直す）。C-5 の「本起動の再照合の後の変更は検出しない」に当たる。実測はしていない。
2. `EnterWorktree` ツール（2.1.318 では移った先の設定を読み直さなかったが、版で変わりうる）。
3. `/add-dir` で加えたディレクトリのサブディレクトリの skills・commands・subagents は確認なしに読まれる（公式文書の記述、2.1.257 以降）。
4. Team・Enterprise の server-managed settings（claude.ai から配るもの）がある利用者では、既定の `"first-wins"` で server-managed が選ばれ、イメージのファイルは読まれない。
5. `Cd` 規則に対応していない古い Claude Code（`CLAUDE_CODE_VERSION` で固定したとき）では、managed settings の解釈できない項目は読み飛ばされるので、`/cd` が止まらない恐れがある。イメージの label は焼き込みを示すだけで、効いていることは示さない。

起動時の可視化を実際に確認したい場合は `.c3c/env` に `C3C_NO_FIREWALL=1`（または `EXTRA_MOUNT`/`SHARED_MOUNT`/`SHARED_MOUNT_HOME_ALIAS`/`AGENTS_DIR`/`SECRETS_DIR`/`GITCONFIG_FILE`/`CODEX_DIR`/`HOME_MOUNT`/`HOME_MOUNT_RO`/`CLAUDE_CONFIG_DIR`）を書いて起動する。値そのものはログに出さず、キー名のみを一覧する。

**ホストの Claude Code 設定の読み取り専用保護**: ホストの `~/.claude`（`CLAUDE_CONFIG_DIR` 基点）はコンテナへ rw で bind mount される（認証情報・transcript の共有に必要）が、そのうちホスト側で実行・読込される user scope の設定 13 項目（前述「何ができて何ができないか」節の表。`.git/` を含む）は、`compose.yml` が rw マウントの内側に `:ro` の bind mount を重ねることで、**この mount 経由では**コンテナ内から書き換えられない。侵害されたセッションがここへ hook・skill・plugin 等を書くと、ホストの Claude Code がそれを読み込み・実行する（user settings の hooks は file watcher で稼働中セッションにも反映される）ため。マウント先がホストに無いと podman がサブ uid 所有の実体を作って残骸になるので、`c3c` が起動直前（全ガードと MCP 承認の後）に欠けている項目をユーザー権限で空のまま作り、その旨を `INFO:` で表示する（`--check` は作らず `[WARN]` で報告する）。13 項目のいずれかが symlink または型の違う実体（ディレクトリ予定位置にファイル等）だと起動を中止する。この型と symlink の検査は、通常起動では欠けている項目を 1 つも作らないうちに 13 項目すべてについて行うので、不正な項目があれば何も作らずに停止する（作成途中の I/O エラーや並行した置き換えまでは巻き戻さない）。symlink を拒否するのは、`:ro` の子マウントはリンク先に付く一方でリンク自体は rw の親マウント内に残り、コンテナ内で削除して作り直せば書き込み可能な実体に置き換えられる（保護の迂回）ため。**限界**: (1) 保護はこの mount 経由に限る。`/workspace`（作業ディレクトリ）・`EXTRA_MOUNT`・`SHARED_MOUNT` が `~/.claude` か `~/.claude.json` を含む、またはその中の場所を指す場合は別経路から書けるため、起動時に `WARNING` を出す（止めない）。`~/.claude.json` は symlink にできるので、その先が 13 項目か `AGENTS_DIR` の中にあるときも `WARNING` を出す。`CLAUDE_CONFIG_DIR` を設定した起動では、ホストの Claude Code が読む元の `~/.claude`・その 13 項目（symlink ならその先）・`~/.claude.json` が、これらの場所か、基点の `.claude`・`.claude.json` と重なるときも `WARNING` を出す。元の場所が基点の同じ名前の場所と同じなら、2 重に出さないよう、元の場所の分は省く。基点の `.claude` との比較では、元の項目の先が基点の 13 項目と同じか、その中にあるときも、そこは `:ro` で守っているので出さない。比べる組の一覧は [docs/development-invariants.md](docs/development-invariants.md) の重なりの表にある。検出は実体のパスの包含関係だけで、ハードリンク、bind mount の別名、別マウント内部のリンク等は検出しない。(2) project scope の設定（`/workspace/.claude/` 配下と `.mcp.json`）は対象外で、ホストでそのフォルダを trust 済みならホストの Claude Code がそれらを読み込む。作業ディレクトリの `.git/hooks` と `.git/config` も対象外で（`--bypass` でないときも同じ）、コンテナ内から書かれた実行可能な hook は、ホストでそのリポジトリの git がその hook を呼ぶ操作（commit など）をするとホストの権限で動く。`.git/config` の `core.fsmonitor` に書かれたプログラムは、ホストでそのリポジトリの `git status` を打つだけで動く（`core.hooksPath` で hook の置き場を変えることもできる）。シェルのプロンプトやエディタが自動で git を呼ぶ設定なら、フォルダに入るか開くだけでも動きうる。作業ディレクトリの中はコンテナ内から書けるので、ここに挙げたのは例で、すべてではない（`.git/config` が `include.path` で読み込む別のファイル、`.git` がファイルのとき（linked worktree のほか、差し替えられたときも）にそれが指す先、linked worktree が元のリポジトリと共有する `.git` の設定や hook、submodule の設定、`.git` が無くフォルダ自体がリポジトリの形になっている場合なども同じ）。このため、信頼できないリポジトリは、ホストでそのフォルダに入らずに、外から `c3c <ディレクトリ>` で起動する。終わった後も、ホストではそのフォルダに入ったりエディタで開いたりせず、git も使わない（git の操作はコンテナの中で行う）。ホストで使う必要があるなら、その前に、フォルダの外から git を使わずに上のような場所の中身を確かめ、確かめきれなければ使わない。(3) `~/.claude.json`（trust フラグ・user scope の MCP 登録）、auto memory（`projects/<p>/memory/`）、`agent-memory/`、`shell-snapshots/`、`session-env/` は対象外（Claude Code が実行時に書くため）。前 3 者はホスト側セッションへの指示の再注入経路になりうる。`.claude.json` の重ねマウント先 `~/.claude/.claude.json`（[`#241`](https://github.com/jj1xgo/c3c/issues/241)。コンテナの中の Claude Code はここからホストの `~/.claude.json` を読む）も rw で、13 項目に数えない。無ければ `c3c` が通常起動で 13 項目の作成の後に空の通常ファイルとして作り、`INFO:` で示す（`--check` は作らず `[WARN]` で報告する）。symlink・ディレクトリなど通常ファイルでなければ、13 項目と同じく何も作らないうちに起動を中止する（`--check` は失敗として報告する）。(4) 保護された参照元（`settings.json`・`CLAUDE.md` の import・hook や plugin が読む依存ファイル）が `~/.claude` の外や対象外領域を指していれば、その先は保護されない。(5) `.c3c/env` の `HOME`・`PATH` 等でホスト側の実行や基点をずらす経路は、受け付けるキーを許可リストに限定したことで閉じた（`#44`）。許可キーのうち `CLAUDE_CONFIG_DIR` は基点そのものを指定するキーなので、`guard_env_boundary_keys()` の一覧表示の対象にしている。(6) ホスト側で 13 項目のファイルを rename で置換した場合、稼働中のコンテナは旧実体を見続ける（再起動で反映）。(7) plugin の別名マウント（`compose.plugins-alias.yml`、[`#98`](https://github.com/jj1xgo/c3c/issues/98)）は `plugins/` と同じ source を同じ `:ro` でホストと同じ絶対パスにも重ねるもので、保護対象を増やしも減らしもしない。destination はホストの `$HOME` 配下の綴りに限り、コンテナ内の固定マウント先（`/workspace`・`/data`・`/shared`・`/home/node`）と一致または配下になる場合は付けない（対象プロジェクトや他マウントの内容を隠さないため。判定の正本は `c3c` の `plugins_alias_target()`）。destination の親ディレクトリ（例 `/home/<host user>`）は podman がコンテナ作成時に root 所有で作るため、コンテナ内の非特権プロセスからは書けない。(8) `.git/` は `~/.claude` 自体を git リポジトリにしているホスト向け（[`#129`](https://github.com/jj1xgo/c3c/issues/129)）。`.git/hooks/` と `.git/config`（`core.hooksPath` 等）はホストで `git -C ~/.claude` を打った時点でホスト権限で実行・参照されるため、hook と同じ扱いにする。リポジトリでないホストでも空ディレクトリで作って重ねる（空の `.git` は git に無視され、後から `git init` すれば通常どおり初期化される。コンテナが `.git` を植え付けて後日の `git init` で有効化される経路を閉じるため）。空の `.git` は git の通常の探索では無視されるが、`[ -d .git ]` だけでリポジトリかどうかを判定する素朴なスクリプトやエディタ拡張は、`~/.claude` をリポジトリと誤認しうる（[`#132`](https://github.com/jj1xgo/c3c/issues/132)）。`~/.claude` を別リポジトリの worktree や submodule にしていて `.git` がファイル（gitfile）の構成は、型検査により起動を中止する（実ディレクトリの `.git` に置き換える）。コンテナ内からは `git -C ~/.claude log`・`status` は読めるが、commit・config 変更はホストで行う。`.git/config` の `core.hooksPath`・`include.path` が `~/.claude` 内の 13 項目以外（例: 追跡している `.githooks/`）や `~/.claude` の外を指す構成では、その先は限界 (4) のとおり保護されない。hooks は既定の `.git/hooks/` に置くこと。`~/.claude` が git リポジトリでないホストでは別の限界が残る: 空の `.git` は無効なので、コンテナが rw の `~/.claude` 直下に `HEAD`・`objects/`・`refs/`・`config` を置くと、git は `~/.claude` 自体を bare リポジトリとして扱い（`safe.bareRepository` の既定 `all`）、ホストで `git -C ~/.claude` を打った時点でその `config`（`core.pager`・`core.sshCommand`・`core.fsmonitor` 等）を読む（git 2.53.0 で再現）。`hooks/` は `:ro` なので bare 側の hooks は植え付けられない。緩和策はホストで `git config --global safe.bareRepository explicit` を設定すること（自動探索で見つかった bare リポジトリを拒否する）。`~/.claude` を実際に repo にしているホストでは有効な `.git` が先に使われるためこの経路は無い。(9) `dev-mods/` は、セッション中に Claude が書く mod の置き場（[`#201`](https://github.com/jj1xgo/c3c/issues/201)）。書いた mod は、hot reload の確認で「Enable for this session」を選べばその turn の終わりに、「Not now」を選べばそのセッションが次に始まるときに読み込まれる（`claude -p`・`dontAsk`・trust していない workspace・mod を無効にする設定やフラグでは読み込まれない）。この保護で塞ぐのは、コンテナの中から、この mount 経由で `~/.claude/dev-mods/` に mod を保存・変更する経路だけ（ホストでは書ける）。コンテナの中の Claude は、`/workspace` など書ける場所に mod のファイルを作ることはでき、そのディレクトリを `claude --plugin-dir` に指定して起動すれば、その mod は読み込まれる（ホストで指定すればホストで動く。指定するかは起動する人が決める）。逆に、ホストで書いた mod はコンテナから読めるので、そのセッションをコンテナで再開すると、読み込まれる条件を満たせばその mod はコンテナの中で動く。

`SECRETS_DIR`（前述「GitHub トークンの配線」節）を設定した場合、上記「許可済みサービス自体への送信」というリスクが受動的なものから能動的なものに変わる: プロンプトインジェクションや悪意あるパッケージがコンテナ内からトークンを読み取り（直下の PAT はファイルとして、`export/` 配下の PAT は環境変数としても）、そのスコープ内で GitHub 等に書き込める。緩和策は各 fine-grained PAT のスコープ最小化（対象リポジトリ限定・短期限）で、被害を該当リポジトリでの操作に構造的に限定すること。利用者は export するトークンを実際に環境変数を必要とする用途に絞り、権限も最小にする。実装は権限を検査しないため、Issues 限定等の制限は GitHub 側で設定・確認する（「GitHub トークンの配線」節の設計原則参照）。`SECRETS_DIR` は汎用機構であるため、この能動的リスクは GitHub トークンに限らず持ち込んだ全シークレットに及ぶ（1コンテナに持ち込むのは実際に使う最小本数に留めること — 前述）。

`CODEX_DIR`（前述「Codex CLI をセカンドオピニオンとして使う」節）を設定した場合、コンテナ内のコードは Codex の認証情報（`auth.json`、ChatGPT アカウントのアクセストークン）を読める。`SECRETS_DIR` と異なり rw マウントのため、コンテナ側から書き込みも可能 — 専用ディレクトリ（実 `~/.codex` でない）を指定する設計により、汚染がホスト側の Codex 実行環境（`config.toml` の `notify` フック等）へ波及する経路を遮断している。Codex は `codex exec` としてセッション中に Claude が判断して実行する通常のコマンドであり、`.mcp.json` には登録しないため、前述の MCP 監査ゲート（TOFU）の対象外である。同ゲートが対象とするのは「セッション開始と同時に人間・モデルどちらの判断も挟まず実行される」経路であり、`codex exec` はそれに当たらない。c3c が固定で渡す `--sandbox read-only`・`--sandbox workspace-write` は、コンテナ内にマウントされた秘密（`SECRETS_DIR` のマウント先・`~/.claude`・`CODEX_DIR` 自体を含む）を隠す境界としては働かない: Linux では bubblewrap がファイルシステム全体を `--ro-bind / /` で読み取り可能にしたうえで、sandbox モードごとの書き込み可能な root だけを `--bind` で追加する構成のため（[openai/codex `codex-rs/linux-sandbox/README.md`（rust-v0.156.0）](https://github.com/openai/codex/blob/rust-v0.156.0/codex-rs/linux-sandbox/README.md)）。読み取りだけを絞る仕組み（`[permissions]` の deny-read パターン等）は Codex 自身にあるが、c3c は `-c 'projects={"/workspace"={trust_level="trusted"}}'` 以外の permission 設定を渡さないため使っていない。`-C /workspace` で固定する起点の `AGENTS.md` は、Codex 本体が指示として読み込むファイルで、リポジトリ側が内容を書ける（sandbox 内のコマンドの読み取り範囲とは別の経路）。

`SECRETS_DIR/GITHUB_MAIN_PAT`（前述「git push を使う場合」）に `Contents: write` を付与した場合、能動的リスクは push・PRマージにも及ぶ: プロンプトインジェクションや悪意あるパッケージが、明示読み（前述の gh CLI への明示読み手順等）を介して対象リポジトリへの意図しないコミット・push・マージを引き起こしうる。非 export であることは「黙ってはできない」という一手間の壁ではあるが、コンテナ内の任意のプロセスがそのファイルパスを読める以上、確実な壁ではない。緩和策は他のトークン同様スコープ最小化（対象リポジトリ限定）に加え、GitHub 側の branch protection（force-push 禁止・レビュー必須化）を組み合わせること。`Workflows` を付けていなくても、既存の workflow が実行するスクリプトや、workflow が呼ぶローカルの action は `Contents: write` で書き換えられ、Actions 上で実行されうる。`Workflows` を付けると、workflow の定義まで書き換えられる（「git push を使う場合」参照）。`Actions: Read and write` も付けると、`Contents: write` で書き換えたブランチで workflow を手動で起動でき、workflow の無効化、実行の記録の削除、fork からの PR の実行の承認もできる（「workflow の手動起動（`Actions`）」参照）。

自リポジトリ向けのメイン PAT に `Pull requests: Read and write` を付与した場合の追加リスク:

- **攻撃対象面の拡大**: 他者PRのタイトル・本文改変、レビュー依頼スパム、妨害目的のクローズが可能になる。Issue操作と同種だが一段重い
- **`Contents: write` を付与しない限りpush・PRマージには至らない**: PRマージ（`PUT …/pulls/{n}/merge`）に必要な権限は `Contents: write` であり、`Pull requests` 権限だけでは実行できない。ただしメイン PAT に `Contents: write` も付与している場合は、この境界は無い（push 節参照）
- **auto-merge 経由の境界迂回に注意**: PRレビュー承認（`gh pr review --approve`）は `Contents: write` なしで実行できる。対象リポジトリで auto-merge が有効な状態だと、コンテナ内トークンによる承認だけで required review 条件が満たされ GitHub 側が自動マージしてしまう可能性がある。auto-merge を無効に保つこと（1枚目の壁）に加え、同梱の PreToolUse hook（`examples/hooks/block-pr-approve.sh`、配線すれば）が承認操作の自律実行を機構的にブロックできる（2枚目の壁 — 適用範囲と限界は「何ができて何ができないか」節参照）。MCP 経由の承認（`mcp__github__pull_request_review_write` 等）はこの hook の検査対象外のため、MCP へは「GitHub トークンの配線」節の `permissions.deny` を別途の壁として使うこと
- **mod は deny 規則と hook を越えうる**（[`#201`](https://github.com/jj1xgo/c3c/issues/201)）: 読み込まれた mod（Claude Code の plugin の一種で、Claude Code のプロセスの中で動く）は、ツールの呼び出しを承認できる。組織の managed settings か Team・Enterprise のサインインが無い環境では、`permissions.deny` が拒否する呼び出しも承認しうる（c3c のコンテナには `/cd` を止める managed settings のファイルがある〈後述「セキュリティモデル」節、#243〉。それで mod の承認の扱いが変わるかは確かめていない）。managed settings の外に置いた PreToolUse hook（`examples/hooks/block-pr-approve.sh` を含む）が止めた呼び出しは、その条件に関わらず承認しうる。auto mode では、mod が承認した呼び出しは分類器の判定を通らない。guard がある環境でも、deny 規則と managed settings の hook が効くのは Claude のツール呼び出しで、mod 自身のファイルとプロセスの操作（`$.fs`・`$.process`）には効かない（[公式](https://code.claude.com/docs/en/plugins/mods/admin)、2026-10-18 確認）。c3c は、この mount 経由ではコンテナの中から user scope の `plugins/`・`settings.json`・`dev-mods/` に書けないようにしているが、ホストで入れた plugin の mod と、ホストで書いた `dev-mods/` の mod は、読み込まれる条件を満たせばコンテナの中でも動く。project scope の設定のセッション中の変更は、project 設定ゲートの対象外（「ホストの Claude Code 設定の読み取り専用保護」の限界 (2)）。

## Podman 固有の注意

- 本起動のコンテナには `<PROJECT_NAME>_claude-auth-workspace_<16 桁の小文字 16 進>` という名前を付ける（[#282](https://github.com/jj1xgo/c3c/issues/282)）。起動ごとに 64 ビットの乱数を使う。乱数が読めないとき、同名のコンテナがすでにあるとき、`podman ps` で名前を確認できないときは起動を中止する。
  - 端末を閉じたとき、[Podman の信号転送の競合](https://github.com/podman-container-tools/podman/issues/30499)で `podman run` が先に終了し、コンテナが残ることがある。launcher は終了時に自分の本起動の名前を探し、残っていればその ID で `podman stop` を実行する。止めたときは INFO、確認や停止に失敗したときは WARNING を出す。端末を閉じた後は読めないので、気になるときは `podman ps -a` で確かめる。
  - launcher が SIGKILL などで後始末をせずに終了した場合や、`c3c` を通さず `podman compose` を使った場合は、この処理は働かない。確認や停止に失敗した場合もコンテナが残りうる。同時に 2 つの起動が同じ乱数を引き（1 組あたり 2^-64）、両方が起動前の確認を通ると、起動に失敗した側が先に起動したコンテナを止める可能性がある。
  - launcher が止めるのは、終了時に名前で探して見つかったコンテナだけ。起動の途中で端末を閉じ、`podman compose` が先に終わって launcher が探した後にコンテナができる順では、止めも警告もせず、後から現れたコンテナが残りうる（実 Podman でこの順が起きるかは確かめていない）。起動の途中で端末を閉じたときは `podman ps -a` で確かめる。

- Codex で `bwrap: Can't mount proc on /proc: Operation not permitted` が出る場合は、[#140 の調査・診断手順](docs/codex-proc-investigation.md)を参照する。報告環境（Podman 5.8.6）では Codex 0.155.1 とシステム版 bubblewrap 0.12.0 の組合せで失敗し、システム版を外して Codex 同梱版を使う比較では成功した。#145 以降の c3c は、システム版が残っていても同梱版を優先する（v22 では、名前で呼ぶ `codex` を起動口 `codex-launcher.sh` が同梱版へ向ける。前述「[Codex CLI をセカンドオピニオンとして使う](#codex-cli-をセカンドオピニオンとして使う)」節）。依存パッケージを削除する必要はなく、旧イメージは `-b` で再ビルドする。`unmask=/proc/*` の既定追加は行わない。

- ホストから `podman exec` で動いているコンテナに入るプロセスは、`Dockerfile.claude` の `ENTRYPOINT` の `setpriv` を通らない（[SECURITY-CLAIMS.md の C-1](SECURITY-CLAIMS.md#c-1) の限界 2）。そのため、rootless Podman と `userns_mode: keep-id` の下では、`compose.yml` の `cap_add`（`NET_ADMIN`・`NET_RAW`）が、そのプロセスの inheritable・permitted・effective・ambient に残る（ambient にあるので、そのプロセスが起動する子にも受け継がれる）。このままだと、そのプロセスとその子は `sudo` を通さずに iptables を操作できる。また、Codex の sandbox（bubblewrap）が起動を断ることがある（下の確かめた記録）。`podman exec` で入るときは、`ENTRYPOINT` と同じ落とし方を付ける。
  - 対話で入るとき: `podman exec -it <コンテナ> /usr/bin/setpriv --ambient-caps=-all --inh-caps=-all bash -l`
  - 1 回だけ実行するとき: `podman exec <コンテナ> /usr/bin/setpriv --ambient-caps=-all --inh-caps=-all bash -lc '<コマンド>'`

  落ちたことは、対話で入ったシェルで `grep -E '^Cap(Inh|Prm|Eff|Amb):' "/proc/$$/status"` を実行し、4 行とも `0000000000000000` になることで確かめる。`/proc/self/status` は読んでいる `grep` 自身を指すので、シェルを測るには `$$` を使う。`bash -lc '<コマンド>'` の 1 つだけのコマンドは bash を置き換えて動くので、`$$` も置き換わった後のコマンドを指す。`ENTRYPOINT` と同じく bounding set（`CapBnd`）は残るので、file capability 付きのバイナリには C-1 の限界 1 がそのまま当てはまる。この手順がそろえるのは capability の扱いだけで、本起動の前に `entrypoint.sh` が行う検査（前述「[リポジトリの Claude 設定の確認（project 設定ゲート）](#リポジトリの-claude-設定の確認project-設定ゲート)」の照合など）は通らない。

  2026-12-10 に、利用側プロジェクトのコンテナ（Codex CLI 0.175.0）で次の 3 点を確かめた。エラー文はこの環境での観測で、版によって変わりうる。
  - `setpriv` を付けないと、Codex の sandbox（bubblewrap）が `bwrap: Unexpected capabilities but not setuid, old file caps config?` で起動を断る。
  - 付けると、4 行とも 0 になる。
  - 付けると、Codex の sandbox の試験が通る。

- `userns_mode: keep-id` はホストユーザーの UID/GID をコンテナ内にマップする Podman 固有の機能。Docker に移植する場合は削除する。
- `--in-pod false` は Podman Compose がデフォルトでサービスを Pod にラップする挙動を抑制する。Docker Compose はこのフラグを無視する。

## 変更後の確認

c3c 自体を開発する場合は [AGENTS.md](AGENTS.md) と [docs/development-invariants.md](docs/development-invariants.md) を参照する。

通信の回帰テストはローカル HTTP サーバーと実 curl を使う。
Ctrl-C の確認には util-linux の `script` で疑似端末を用意する。

テストは `lint.sh`、`test-build.sh`（ベクタ表・契約テスト・ランチャーテスト・実イメージのビルドと起動確認）、`examples/hooks/tests/test-block-pr-approve.sh`（同梱 hook の回帰テスト）で行う。スクリプトや Compose / Dockerfile を編集した後は以下で確認する。

GitHub Actions（`.github/workflows/ci.yml`）が、PR と `main` への push のたびに `lint.sh`（Compose 検証を含む）、`./test-build.sh --validator-only`（ベクタ表・契約テストと、`Dockerfile.claude` の配線の静的検査〈層 2〉）、`./test-build.sh --launcher-only`、`bash examples/hooks/tests/test-block-pr-approve.sh` を `ubuntu-24.04` の runner で実行する。`test-build.sh` は検査の詳細を `.claude/test-results/` のログにしか書かないので、CI はどれかが失敗したときだけそのログを Actions に出す。ただし unittest の検査で skip になった試験は、名前と理由を検査の行の下に `skip:` で端末にも出す（成功した run でも見える）。試験の出力が混じって理由の行を拾えなかった skip は、分かる範囲で、unittest の集計との件数の差か、集計の行を読めなかったこと（途中で抜けたときなど）を `skip:` の行で知らせる。拾うのは出力の文字なので、取りこぼしや取り違えはありうる（試験自身が結果や集計の行と同じ形の文を出すときなど）。`skip:` の行が無いことは、skip が無かったことの保証にはしない（確かめるときは `.claude/test-results/` の全文のログで見る）。bash で書いた検査の中の飛ばしは対象外。`check()` のこの振る舞いは `tests/test_test_build_check.py` が見る（`--launcher-only` に含む。[#323](https://github.com/jj1xgo/c3c/issues/323)）。時間の長い 7 つの試験（`test_launch_preflight`・`test_claude_project_launch`・`test_c3c_launch`・`test_c3c_config`・`test_overlap_table`・`test_own_places`・`test_runtime_cleanup`）は、`tests/run-unittest-parallel.py` が中の試験をいくつかのプロセスに分けて同時に走らせる（[#384](https://github.com/jj1xgo/c3c/issues/384)）。プロセスの数は、使えるコアの数（最大 8）で、`TEST_JOBS` に 1〜9999 の整数を書いて変えられる（`TEST_JOBS=1` で 1 つずつ。空なら既定。先頭の 0、空白、ほかの値はエラー）。試験の失敗のほか、走った試験が見つけた試験と違うとき、読み込みや試験の途中で抜けたとき、試験が 0 件のとき、`load_tests` が `unittest.TestSuite` の派生クラスや、`run` などを差し替えた束を返したときも失敗にする。`setUpClass` の中で skip するクラスは、走っていない試験として失敗になる（クラスに `@unittest.skip` を付ける形は、ふつうの skip として扱う）。道具の試験は `tests/test_test_build_check.py` にある。Compose 検証は runner 同梱の Docker Compose を `PODMAN_COMPOSE_PROVIDER` で指定し、Podman 経由で実行する。Podman と provider が無ければ CI は失敗し、使用した版をログに残す。shellcheck はホストの開発環境と同じ版を SHA256 固定で取得する。ruff も同じく版と SHA256 を固定して取得し、`LINT_REQUIRE_RUFF=1` で `lint.sh` を回す（ruff が無ければ失敗）。実コンテナ検証は独立した手動・定期 workflow（`.github/workflows/runtime.yml`）で行う。`test-build.sh --build-only` と `--config-ro-only` を再利用し、起動後の権限・IPv4 の許可／禁止通信も確認する。PR の必須チェックは増やさない。実行方法・runner の前提・`not run` の扱いは [実コンテナの手動・定期検証](docs/runtime-ci.md) を参照。追加パッケージ・不正入力のビルド検査を含む `./test-build.sh` の全体実行は引き続きホストで行う。fork からの PR は GitHub の設定により初回の実行が承認待ちになることがあり、その間は赤でも緑でもない。

```bash
./lint.sh
```

`lint.sh` は、リポジトリ内の bash スクリプト（gitignore 対象を除く追跡済み・未追跡ファイルから shebang で自動判定するため、スクリプトを追加・削除しても対象リストの更新は不要）への `bash -n` と `shellcheck`、`podman compose -f compose.yml config`、Python の構文の確認、Python の静的な検査（`ruff check --isolated --no-cache --select F`。F 系だけ。対象は構文の確認と同じ、ルートと `tests/` の `*.py`）、Markdown のリンクのアンカーの検査、公開の文書（`docs/`）の検査（保守者のホストの置き場のパスが無いことと、`docs/superpowers/` にファイルが無いこと）をまとめて実行する（この検査は symlink を親ディレクトリも含めて辿らず、親を検索できずファイルの種類を確かめられないときと、読めないディレクトリがあるなどで `git ls-files` が警告を出したときは失敗にする）。ruff が無いときは WARNING を出してこの検査だけ飛ばし、`LINT_REQUIRE_RUFF=1` では失敗にする（CI が渡す）。ruff の版を表示し、CI（`.github/workflows/ci.yml` の `RUFF_VERSION`）の固定版と違えば WARNING を出す（判定は変えない）。コンテナ内の開発イメージは Debian パッケージの ruff を使うため CI と版が違うことがあり、この WARNING は想定内。アンカーの検査（`tests/md-anchors.py`）は、追跡済み・未追跡の `.md`（gitignore 対象を除く）の `[…](#見出し)` と `[…](相対パス.md#見出し)` が、リンク先の見出しから GitHub と同じ規則で作った id に当たるかを確かめる（外のリンク・`.md` でないファイルへのリンク・コードの中は見ない）。検査しない形・食い違いうる形（既知の制限）: 字下げのコードブロックと複数行のコードスパンの中のリンクは、コードとして除かれず検査される。見出しの id は、リンク先に括弧が付く・HTML・文字参照・単語の中の `_` を含む見出しで、GitHub の id と食い違うことがある（GitHub の id の作り方は推定で、正しいリンクを NG にすることも、切れたリンクを通すこともありうる）ので、そうした見出しへのリンクは、見出しを言い換えてから張る。複数行の段落の setext 見出しは、段落の行を空白なしで繋いで id を作る（GitHub の実物で確認済み。`Hello` / `world` / `---` は `#helloworld`）。段落かどうかは行ごとに判定する近似で、引用の中のリスト（`> - a` / `b` / `> ---`）など、段落の状態を追い切れない形では GitHub と食い違うことがある（#266）。参照形式のリンク（`[x][ref]`）は検査しない。見出しの名前を変えたら、目次や他の文書からのリンクも同じ commit で直す。公開の文書の検査のうち、ホストのパスを調べるのは、`docs/` の追跡済み・未追跡の通常のファイル（gitignore 対象と symlink を除く）。見るのは決め打ちの形（ホームの下のプロジェクトの置き場、ホームの bin の下の起動口、ホームの下の vault）だけで、`$HOME` で書いた形、`/home/<名前>` の形の絶対パス、ほかの名前の置き場、パス以外の非公開の話、`docs/` の外、過去の commit は検査しない。`docs/superpowers` は、保守者の計画・設計・検証の記録の前の置き場で、2026-12 に非公開の開発運用のリポジトリへ移した。この置き場に追跡済みか未追跡のものがあれば、symlink も含めて種類によらず失敗にする（gitignore 対象と、作業ツリーから消したものは数えない）。shellcheck 未インストール時はエラーで失敗する（`sudo apt-get install shellcheck` で導入）。podman が無い環境（コンテナ内での開発時）では Compose 検証のみ警告付きでスキップされる。`LINT_SKIP_COMPOSE=1` を与えると、podman の有無に関わらず Compose 検証だけを警告付きでスキップする（Compose を実行できない環境用。CI では指定しない）。実行時に shellcheck の版を表示し、CI（`.github/workflows/ci.yml` の `SHELLCHECK_VERSION`）の固定版と違えば WARNING を出す（判定は変えない。版差で指摘の有無が変わることがあるため、NG の原因の切り分け用）。コンテナ内の開発イメージは Debian パッケージの shellcheck を使うため CI と版が違うことがあり、この WARNING は想定内。`LC_ALL`・`LC_CTYPE`・`LANG` がすべて未設定のときは `LC_CTYPE=C.UTF-8` を補い、日本語を含む行で shellcheck の出力が途中で切れないようにする（`LC_ALL` は他カテゴリも上書きしてしまうため使わず、利用者が個別に `LC_CTYPE` を設定している場合はそれを優先する）。

`compose.yml` の `:ro` 重ねマウント、または `c3c` の `prepare_claude_config_ro()` を編集した場合は、この checkout でビルド済みのテストイメージ（`./test-build.sh` か `./test-build.sh --build-only` で作られる。名前は次の段落）がある状態で `./test-build.sh --config-ro-only` を実行する。実物の `compose.yml` とイメージで 13 項目への書き込みが拒否されること、実物のランチャーが placeholder 作成・型検査・`--check` の無書き込み・compose への `CLAUDE_CONFIG_DIR` 受け渡しを正しく行うことを、それぞれ別のテストで確認する（両者を通した対話起動は手動で行う）。この試験が使う名前（compose の project のコンテナとネットワーク、compose 用の別名）が先に在るか、空いていることを確かめられないときは（この試験が作らない名前でも、同じ project の印の付いたネットワークか、`<project>_claude-auth-workspace_1` という名前（区切りは、podman-compose の設定で `-` にもなる）のコンテナが在るときも。[#442](https://github.com/jj1xgo/c3c/issues/442)）、何も作らず、何も消さずに失敗にする（前の実行の残りなら、試験と同じ podman の環境で、表示されるコマンドを打って片付ける）。確かめて片付ける名前と、compose が作る名前がずれないように、この試験の compose には、`.env` と、呼び出し元の `PODMAN_COMPOSE_` で始まる環境変数（`PODMAN_COMPOSE_PROVIDER`・`PODMAN_COMPOSE_WARNING_LOGS` のほか）を渡さず、名前の区切りは試験が決めて渡す（`PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=false`）。終わりに、この試験が作ったネットワークと別名だけを、ID で確かめてから片付け（`podman compose down` は、確かめていない名前を消しうるので使わない。[#452](https://github.com/jj1xgo/c3c/issues/452)）、何も残っていないことと、仮の置き場を消せたことも検査に数える。イメージの実体は消さない（[#377](https://github.com/jj1xgo/c3c/issues/377)・[#411](https://github.com/jj1xgo/c3c/issues/411)）。

テストイメージの既定の名前は `localhost/claude-test-<checkout の実体のパスから作る 16 桁>` で、実行の始めに表示する。`TEST_IMAGE` で変えられる。全体実行は、その名前に checkout の 16 桁と語を足した名前（`<テストイメージの名前>-<16 桁>-neg1` など）も途中で作って消すので、その名前に印の無いイメージが先にあれば始めない（`--build-only` はこれらの名前を使わないので、見ない）。イメージの印の照会が失敗するか、その答えが、改行で終わる 1 行で、空か、64 桁の小文字の 16 進数だけのもの、でないときは、そのイメージの上書き・利用・削除をせず、コマンドは失敗で終わる（`--clean` でテストイメージの名前がそうなったときは、ほかのイメージも消さずに終わる）。別の checkout（worktree を含む）とは同時に走らせられるが、同じ checkout で 2 本同時には走らせない。同じ `TEST_IMAGE`（か `TEST_COMPOSE_PROJECT`）を 2 つの checkout で指定して同時に走らせることも、別の checkout が途中で使う名前（上の 16 桁を含む名前と、設定の保護の試験の compose 用の名前 `localhost/<プロジェクト名>_claude-auth-workspace`）と重なる値を `TEST_IMAGE` や `TEST_COMPOSE_PROJECT` に指定して同時に走らせることもしない。互いのイメージを上書きや削除し、相手のイメージを検査して通りうる。`--clean` も、印を見てから消すまでの間に名前の指す先が変わると、相手のイメージを消しうる（[#354](https://github.com/jj1xgo/c3c/issues/354)）。全体実行を、別の checkout の全体実行や `--clean` と同時に走らせると、共有の層のキャッシュの競合で後半のビルドが `image not known` で失敗することがある。誤った成功にはならないので、失敗した側を走らせ直す（[#352](https://github.com/jj1xgo/c3c/issues/352)）。イメージは checkout ごとに約 2 GB 残るので、worktree を消す前に、その中で `./test-build.sh --clean` を走らせる。`--clean` が消すのは、今のテストイメージの名前のものと、この checkout で作ったもの（それを元に作ったイメージにも印が引き継がれるので、含む）だけで、上の同時に走らせる場合を除き、ほかの checkout のものは消さない。checkout がもう無いものは、消すコマンドを表示する。失敗したビルドの途中の層は消えないので、ほかのビルドが走っていないときに `podman image prune -f` で消す。旧名のイメージは `TEST_IMAGE=localhost/claude-test ./test-build.sh --clean` で消せる。試験は `tests/test_test_build_images.py`（`--launcher-only` に含む。[#346](https://github.com/jj1xgo/c3c/issues/346)）。

`c3c` のガード関数（`guard_*`・`prepare_claude_config_ro()`）を編集した場合は `./test-build.sh --launcher-only` を実行する。podman をダミーに置き換えた隔離環境（一時 `HOME`・空の環境変数）で実物のランチャーを起動し、各ガードの通常起動と `--check` の挙動、compose へ渡る環境変数を検証する。実 podman が不要なので、コンテナ内の開発セッションや CI からも回せる。通常の `./test-build.sh` にも含まれる。`compose*.yml` に変数を足したら、`tests/test_c3c_launch.py` の `MOUNT_SETTINGS`（利用者がつなぐ場所を指定する変数。相対パスと無いパスの試験が自動で走る）か `OTHER_COMPOSE_NAMES`（ほかの変数）に分類する（分類しないと試験が落ちる。[#358](https://github.com/jj1xgo/c3c/issues/358)）。マウントか、重なりを比べる場所を足したり変えたりしたら、`docs/development-invariants.md`「重なりの表」「途中の段の表」と、`tests/test_overlap_table.py` の bind の一覧も直す（直さないと試験が落ちる。[#369](https://github.com/jj1xgo/c3c/issues/369)）。

コンテナの中の `/cd` を止める managed settings（`Dockerfile.claude` の `claude-managed-settings` の RUN と label、`c3c` の `check_claude_managed_settings()`、#243）を変えた場合は、`./test-build.sh --build-only`（配置と内容）と `./test-build.sh --launcher-only`（MS 系と `tests/test_c3c_launch.py` の `ClaudeManagedSettingsGateTests`）を実行し、Codex の opt-out のイメージにも置かれることは引数なしの `./test-build.sh` で確かめる。効き目はビルドの検査では確かめられないので、`-b` で作ったイメージで Claude Code を起動し、`/cd <サブディレクトリ>` が拒否されること（作業ディレクトリが変わらない）と、`/status` に managed settings のファイルが出ることを実機で確かめる。

`c3c` 入口（旧名 symlink の同一契約・parser・`resolve_launcher_path()`・`run_main_compose()` 以降の終了コード保持・`check_leftover_state()`）の変更も `--launcher-only` に含む。単独では `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -v` を使う（通常ファイルの `c3c` と外部 symlink を fake Podman・専用 PTY で起動し、起動が端末なしでも Claude になること、v21 までの CLI の選択の書き方（「[v21 からの移行（v22）](#v21-からの移行v22)」節の表）が何も書かずに終了コード 2 で止まること、v21 の記憶の置き場を読まないこと、`--check` の残った記録の案内と全消しの `--clean`、実行中の書き換えへの耐性、symlink 解決を検証する。ハングはタイムアウトで失敗になる）。速く終わらせるときは `PYTHONDONTWRITEBYTECODE=1 python3 tests/run-unittest-parallel.py test_c3c_launch`。`tests/test_launch_preflight.py`（検査用コンテナと起動の身元情報）も `c3c` を起動する。実 Podman と実認証での対話受入は fake Podman の成功で代替しない。`c3c` に変数を足したり消したりしたときは、冒頭の内部の変数の名前の一覧（#292）も直し、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v` で一致を確かめる（`--launcher-only` にも含む）。

本起動のコンテナ名と後始末（[#282](https://github.com/jj1xgo/c3c/issues/282)）を変えた場合は `./test-build.sh --launcher-only`（`tests/test_c3c_launch.py` の `MainRunNameTests` と `StopOwnContainerTests`）を実行する。実機でも同じプロジェクトを 2 つの端末で起動し、一方の端末を閉じる。`podman ps -a` で閉じた側だけが消えたことを確かめ、もう一方は `/exit` で終了コード 0 になることを確かめる。

設定ディレクトリの選択（`select_project_conf_dir()`、`PROJECT_CONF_DIR` を使う resolver・staging・hash・案内文）の変更も `--launcher-only` に含む。単独では `... -p 'test_c3c_config.py' -v` を使う（新名・旧名・なし・二重配置・ファイル/dangling/symlink の各配置を `c3c` 直接・旧名 symlink 経由・`--check` で検証し、`--check` の継続と無書込、`--clean` の独立、入力のステージングと asset hash、固定アセットの上書き不可、案内先の一貫性を含む）。旧設定名 `.claude-container.d/` は、存在すると起動を止める検査の fixture としてだけ使う。旧コマンド名の検査は外部 symlink から `c3c` を呼び出す形にし、通常起動・コピー・関数抽出の参照先は `c3c` に移行している。実移行（backup → 改名 → `--check` → 起動 → 戻し）は fake Podman では代替せず、実 Podman で確認する。

Node/Codex の既定ビルド入力（同梱 `node-version.txt`・`codex-version.txt`、`resolve_asset_source()` の overridable 解決、`guard_build_input_defaults()`）の変更も `--launcher-only` に含む（`tests/test_c3c_config.py` の `BuildInputDefaultTests`: 新旧配置それぞれで欠落→同梱 default・project pin 優先・空ファイル opt-out、pin＝default と欠落の hash 同一、Node 空＋Codex 有効の `WARNING` と `--check` の WARN、残った `copilot-version.txt`〈版・ディレクトリ・symlink・NUL・読めない〉の起動・`-b`・`--check` の停止と空白だけの通過、v20 以前のビルドの文脈に残る Copilot のファイルの削除、`COPILOT_CACHEBUST` を渡さないこと）。実ビルドは `./test-build.sh`（全体）で行う: `--build-only` 経路がイメージ内の `node --version`・`npm --version`・`codex --version`・`claude --version` を検査し、Node は同梱ファイルの固定値との一致、Codex はインストール済み npm パッケージの版と CLI の表示の一致を必須にする。全体実行はさらに、空の `codex-version.txt` で Codex が入らないこと、空の `node-version.txt`＋Codex 有効＋npm の無いベースでビルドが `npm が必要` のエラーで止まること、プロジェクト側の pin（Node 22.14.0）が default より優先されることを実ビルドで確認する。同梱 default を変えたときは `-b` の再ビルドと両 CLI の起動、旧イメージに対する `--check` のドリフト診断を実 Podman で確認する。

旧 state の検出と案内（`c3c` の `resolve_state_dir()`、`run_check_mode()` の旧台帳の案内）の変更も `--launcher-only` に含む。単独では `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_legacy_state.py -v` を使う（旧を読まない・移さない・消さないこと、新の有無と型ごとの案内、`'` を含む HOME でも案内の `mv -T` をそのまま打てること。launcher 経由は `test_c3c_launch.py` の `LegacyStateLaunchTests`）。

c3c がホストで自分のために使う場所（起動台帳・ビルドの材料の置き場・checkout の固定のファイル）の symlink と種類の検査の変更も `--launcher-only` に含む。単独では `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_own_places.py -v` を使う（起動・`-b`・`--check`・`--clean <dir>`・引数なしの `--clean` のそれぞれの動きと、先のファイルの中身と許可が変わらないこと。設定や c3c が自分で書く場所が置き場の中だと止まること、`-b` がハードリンクの先を書き換えないこと、`--clean` が c3c の置く名前のものだけを消すことも見る。承認の記録は `test_claude_project_launch.py` が見る）。

外部の APT 取得元（`apt-sources.txt`、`validate-build-input.sh` の kind `apt-sources`、`install-apt-sources.sh`、`check-boundary-files.sh`、`Dockerfile.claude` の外部の取得元の RUN と upgrade の RUN、#273）を変えた場合は、次を走らせる。`./test-build.sh --validator-only`（ベクタ表の `apt-sources` の行）。`./test-build.sh --launcher-only`（`tests/test_install_apt_sources.py`〈鍵の照合。gnupg が要り、無ければ skip せずに失敗する〉・`tests/test_check_boundary_files.py`・`tests/test_c3c_config.py` の配線と `--check`）。`./test-build.sh --build-only`（宣言が無いイメージに c3c の取得元・鍵・一時ファイルが無いこと）。`--validator-only` と全体実行の層 2 の静的検査 6・7（配線の順と、失敗を握らないこと）。全体実行（指紋の不一致・http の URI・既存の取得元と同じ URI でビルドが止まること、Mozilla の取得元を足したビルドと、`CACHEBUST` だけ変えた再ビルドで upgrade の層が鍵を取り直すこと。外へ通信する）。層 2 は `--validator-only`（CI）と全体実行で走る。

ベースの取り直し・upgrade の層・古さの判定（`c3c` の `run_explicit_build()`・`base_image_pull_ref()`・`guard_asset_drift()`、`Dockerfile.claude` の upgrade の層とアサーションの位置、#248）を変えた場合は、`./test-build.sh --launcher-only` と `./test-build.sh --build-only` を実行し、ホストの実ビルドで次の 2 つを確かめる。`c3c -b` の後に `podman run --rm --user root --entrypoint sh <イメージ> -c 'apt-get update -qq --error-on=any && apt-get -s upgrade --with-new-pkgs | grep -E "^[0-9]+ upgraded"'` が `0 upgraded, 0 newly installed` で始まること（kept back は例外）。`podman image inspect --format '{{index .RootFS.Layers 0}}'` の値が、作ったイメージと `docker.io/library/debian:<タグ>` で一致すること（取り直したベースを使っている）。

`project-images.py` と `--clean-missing` の変更も `--launcher-only` に含む。単独では `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_project_images.py` を使う。参照保護・親保持と JSON 形式は、利用中のストレージから隔離した Podman でも確認する。ラベルの配線を変えた場合は、明示 build と run への受け渡し、実ビルドでのラベル値も確認する。

`claude-project-audit.py` と project 設定ゲート（`entrypoint.sh` のゲート、`c3c` の `run_claude_project_preflight()`・`check_claude_project_approval()`）の変更も `--launcher-only` に含む。承認記録の書き込みと削除（`c3c` の `write_claude_project_record()`・`write_mcp_approval_record()`・`clean_state_entry()`・`state_dir_enter()`）の変更も `--launcher-only`（`tests/test_claude_project_launch.py` の `ApprovalStoreSymlinkTests` と `ApprovalTests`。置き場の途中や記録のファイルの symlink、確かめた後の差し替え、外へ動かした置き場の段（段ごとの全段の照合）、照合の `stat` の失敗、記録の位置のディレクトリ、書き込みの途中の信号で launcher が書き込みを終えてから止まること、書き込みの後は HUP・TERM の trap を戻していること、書き込みの後の子に信号の無視が漏れないこと、`--clean <dir>` のスキップの理由の表示）に含む。`--clean <dir>` の起動台帳の書き換え（`c3c` の `clean_project()`）の変更も `--launcher-only`（`test-build.sh` の `run_clean_ledger_launcher_tests` と、`tests/test_claude_project_launch.py` の `LedgerCleanSignalTests`。書き換えの途中の信号で launcher が書き換えを終えてから止まること、書き換えの後は HUP・TERM の trap を戻していること、起動の前に掛かっていた HUP・TERM の trap を受け継がないこと、その後の `podman image prune` に信号の無視が漏れないこと）に含む。単独では `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_claude_project_*.py'` を使う。改行を含むパスの扱い（`c3c` の `resolve_project_directory()`・`check_one_project()`・`clean_project()`・`record_project_in_ledger()`）の変更も `--launcher-only`（`test-build.sh` の `run_ledger_newline_launcher_tests`。改行を含むパスで台帳に触れないこと、末尾の改行で別のディレクトリと取り違えないこと）に含む（`test-build.sh` にだけあり、上の unittest では回らない）。実体の解決（`c3c` の `resolve_mount_source()`・`resolve_claude_config_base()`・`guard_codex_dir()`・`prepare_claude_config_ro()` の重なりの検査・`guard_agents_dir()`・`RUN_DIR` の決め方）の変更も `--launcher-only`（`test-build.sh` の `run_resolve_newline_launcher_tests`。実体の名前の末尾の改行を落とさないこと、重なりの WARNING、`CLAUDE_CONFIG_DIR`・`CODEX_DIR` の実体の名前の制御文字の拒否。`RUN_DIR` は `tests/test_c3c_launch.py` の `EntryResolutionTests`。#315。`resolve_mount_source()` と起動の直前の確かめ直しは、同じファイルの `MountSourceRuleTests`。#358）に含む。実イメージの helper と label は `test-build.sh` の通常モードで確認する。

IPv6 の変更時は `./test-build.sh --launcher-only` に含む Python テストと設定テストを実行する。`lint.sh` は通常と IPv6 override の両方の Compose 設定を検証する。実 IPv6 の確認は pasta を使うコンテナで別途行う。

plugin の別名マウント（`compose.plugins-alias.yml`・`plugins_alias_target()`・`guard_plugins_alias()`）の変更時も `./test-build.sh --launcher-only` を実行する（判定関数の単体検査、build・run 各呼び出しへの配線、`--check` の不変を含む）。`lint.sh` は override 単独と IPv6 override との 3 ファイル同時の Compose 設定も検証する。plugin が実際に読み込まれるかは `-b` で起動したコンテナ内の `claude plugin list` で確認する（`entrypoint.sh` にはこの境界のマーカーコメントがあり、`tests/test_ipv6_entrypoint.py` が抽出境界として使う — 文言を変えたらテスト側も同時に変える）。

コンテナの中の Claude の記録の置き場の配線（[#241](https://github.com/jj1xgo/c3c/issues/241)。`c3c` の `C3C_CLAUDE_PROJECT_DIR_NAME`・`validate_claude_json_mountpoint()`・`prepare_claude_json_mountpoint()`、`compose.yml` の `CLAUDE_CODE_PROJECT_DIR_NAME` と `/home/node/.claude/.claude.json` の bind、`entrypoint.sh` の名前の検証と `CLAUDE_CONFIG_DIR` の確定）を変えた場合は、`./test-build.sh --launcher-only`（`run_project_dir_launcher_tests` と `tests/test_entrypoint.py` の `ProjectDirEnvTests`・`ComposeContractTests`）、`./test-build.sh --config-ro-only`（重ねマウント経由の書き込みがホストの `.claude.json` に届き、マウント先が空のままか）、`bash tests/test-runtime.sh` を実行する。あわせて `-b` で再ビルドした実機で、使い捨ての 2 つのリポジトリでそれぞれ起動し、ログインし直しを求められないこと、片方で保存させた memory がそのプロジェクトの `~/.claude/projects/<PROJECT_NAME>/memory/` にだけでき、もう片方の置き場に無いこと、transcript が `~/.claude/projects/<PROJECT_NAME>/` に入り `~/.claude/projects/-workspace/` に増えないこと、ホストの `~/.claude.json` が更新され `~/.claude/.claude.json` が空のままで一時ファイルが残らないことを確かめる。

`entrypoint.sh` の Claude 起動引数（`--permission-mode auto`）を変更した場合は `tests/test_entrypoint.py`（`--launcher-only` に含む）に加え、`-b` の再ビルドと実起動で `podman top <container> pid,args` に引数が出ること（実 argv）、セッション内の表示で permission mode を確認すること（実モード。auto が利用できないセッションでは Manual になる）、再ビルド前の旧イメージに対して起動時と `--check` がドリフトの `WARNING: 境界アセット（entrypoint.sh・init-firewall.sh 等）がイメージのビルド後に変更されています。` を出す（`--check` では結果 `WARN` に集計される）ことを実 Podman で確認する。`--bypass`（#278）の経路を変えた場合は、`c3c -b --bypass` の実 argv に `--permission-mode bypassPermissions` が出て表示が bypass になること、再ビルド後のイメージで `-b` なしの `c3c --bypass` が label の検査を通って起動し `c3c --check --bypass <dir>` が `[OK]   Claude bypass mode:` を出すこと、`--bypass` を付けない起動が `--permission-mode auto` のままであること、再ビルド前の旧イメージでは `c3c --bypass` が `io.c3c.claude-permission-mode-support` の ERROR で起動前に止まることも確認する。起動の固定（`compose.image-pin.yml`、`pin_run_image()`）を変えた場合は、`podman events --filter event=start` で検査用コンテナと本起動のイメージが INFO の ID と同じこと、project 設定ゲートの確認で止めている間に別の c3c で `-b` の作り直しをしても固定した ID で起動すること、固定した ID を消すと起動前に止まることも確認する。検査用コンテナはゲートの確認より前に終わるので、検査用コンテナの起動（`compose run -T`）の直前に名前を別のイメージへ付け替える `podman` の shim を `PATH` の先頭に置き、検査用コンテナは `--bypass` の有無によらず固定した ID の label（`io.c3c.build-epoch`）で動くことを `podman events` の label で確かめ、shim が名前を付け替えたことは、検査用コンテナの起動の後に `podman image inspect` がその名前で付け替え先の ID を返すことで確かめる（v21 まで対照にした Codex の検査用コンテナは v22 で無くなった）。`--bypass` でない起動で ID を読めないときは名前で起動すること（単体の試験で確かめる）。

起動の身元情報（[#281](https://github.com/jj1xgo/c3c/issues/281)。`c3c` の `project_config_snapshot()`・`project_config_chain()`・`state_dir_enter()`・`launch_identity_check_dir()`・`launch_identity_rw_sources()`・`prepare_launch_identity()`・`cleanup_launch_identity()`・`clean_project()` の置き場の削除（`clean_state_entry()`）・`RW_MOUNT_SOURCE_KEYS`、`compose.yml` の `/etc/c3c/launch-identity.json` の行）を変えた場合は、`./test-build.sh --launcher-only`（`tests/test_c3c_launch.py` の `LaunchIdentityTests` と `tests/test_launch_preflight.py` の `LaunchIdentityPreflightTests`。rw のマウントの組み合わせ、bind mount の別名〈`unshare` が使えない環境では skip〉、指紋の参照のコマンドとの一致、起動の途中の変更〈`.c3c` の中の symlink の先の途中の段を張り替えて戻すもの、`.c3c/env` を読むかを決める境目でできる env を含む〉、置き場の途中の symlink〈作る・後始末・`--clean <dir>` で辿らない〉、外へ動かした置き場の段、state ディレクトリの symlink、bind mount の載る段〈`unshare` が使えない環境では skip〉、信号と失敗の後の片付け〈信号が間を空けて 2 回届く場合と、片付けの途中に届く場合を含む〉、compose の rw の bind と `RW_MOUNT_SOURCE_KEYS` の突き合わせを含む）と `./lint.sh`（`:ro` の検査）を回す。あわせて実機で起動したコンテナについて、`/etc/c3c/launch-identity.json` が `:ro` で載ること（`/proc/self/mountinfo` の選択肢と、書き込みが `Read-only file system` で失敗すること）、`image_id` が `podman inspect <container> --format '{{.Image}}'` と、`project_name` がコンテナ名の先頭と、`project_config_sha256` がホストで前述「起動の身元情報」の参照のコマンドを実行した値と同じこと、本起動の後に置き場のファイルが消えること（普通に終了したときと、端末のウィンドウを閉じたときの両方）を確かめる。

Codex の要件ファイル（`Dockerfile.claude` の `# >>> c3c codex-requirements` 区切りの RUN）を変更した場合は、`--build-only`（所有者・mode・node から書込不可・固定内容と、`-c`・user 設定の true より要件が優先されることの `codex doctor --json` での確認）と、opt-out のイメージに `/etc/codex` が無いことを確かめる引数なしの全体実行を行う。更新確認の抑止は `doctor` の実効値だけで判断しない。使い捨ての専用 home と同一の更新キャッシュを使い、名前で呼ぶ対話 `codex`（`podman exec` とログインシェル）で更新案内が出ないことを確認する。対照には、要件ファイルの導入前にビルドした同じ版のイメージで、名前で呼んだ対話 `codex` に案内が出ることを確認する。Codex 0.156.0 を固定した fixture でも確認する。base image に既存の要件ファイルがある場合と `/etc/codex` が 0755 でない場合にビルドが止まることは、手動ビルドで確認する。未実施の項目は `not run` と理由を報告する。

Codex 同梱 bubblewrap の固定リンク（`Dockerfile.claude` の `# >>> c3c codex-bwrap` 区切りの RUN）や Codex 起動口（`codex-launcher.sh`、`# >>> c3c codex-launcher` 区切りの RUN）を変更した場合は、`tests/test_codex_launcher.py`（PATH の先頭化・冪等・空 PATH、引数と終了コードの透過、欠落・dangling・実行不能の fail-closed、`Dockerfile.claude` の codex-bwrap の区間との固定値の一致）、`tests/test_codex_bwrap.py`（npm の nested/hoisted/legacy・x64/arm64 の解決、欠落・実行不能・target 外・help 4 項目の拒否。Node.js が必要）と `tests/test_entrypoint.py`（Claude の PATH の不変）を含む `--launcher-only`、最終イメージの所有者・mode・書込不可と起動口の置換を確かめる `--build-only`、opt-out のイメージに起動口が無いことを確かめる引数なしの全体実行を行う。arm64 は fixture の合格であり、実機の合格とは区別する。対応 Codex を更新するときは、上流の [launcher.rs](https://github.com/openai/codex/blob/rust-v0.156.0/codex-rs/linux-sandbox/src/launcher.rs)・[PATH 探索](https://github.com/openai/codex/blob/rust-v0.156.0/codex-rs/sandboxing/src/bwrap.rs)・[npm ラッパー](https://github.com/openai/codex/blob/rust-v0.156.0/codex-cli/bin/codex.js)・[proc fallback](https://github.com/openai/codex/blob/rust-v0.156.0/codex-rs/linux-sandbox/src/linux_run_main.rs) の新版で、PATH 候補の選び方、help の必要オプション、npm の配置、`/newroot/proc` の失敗検出が変わっていないことを確かめる。そのうえで、システム版 bubblewrap のある fixture で通常起動の `pwd`/`git status` と通信・mount の受入をやり直す（[調査記録](docs/codex-proc-investigation.md)の「#145 の受入」）。

`SHARED_MOUNT` の別名マウントと `AGENTS_DIR`（`compose.shared-home.yml`・`compose.shared-host.yml`・`compose.agents.yml`・`guard_shared_home_alias()`・`guard_agents_dir()`）の変更時も `./test-build.sh --launcher-only` を実行する（opt-in の配線、不正値の拒否、`--check` の不変、symlink の実体解決を含む）。このランチャーテストは試験用の仮の置き場を `mktemp` で作り、実体のパスにして先頭の `/` を 1 つにしてから使う（`TMPDIR` の途中の symlink や先頭の `//` の綴りで試験の照合が変わらないようにする）。仮 HOME もこの配下に作るため、`TMPDIR` が `/var/tmp` や `/run/user/<uid>` の配下だと予約領域の拒否条件に当たり、正常系も失敗する。該当する環境では `TMPDIR=/tmp ./test-build.sh --launcher-only` として実行する（全体テストも `TMPDIR=/tmp ./test-build.sh`）。`--launcher-only` と通常実行のランチャーの段は、仮の置き場の実体がコンテナの固定のマウント先（`/workspace`・`/data`・`/shared`・`/home/node`）の配下なら、ランチャーの段の試験をすべて走らせずに FAIL を 1 件数えて止まる（#288）。仮の置き場の実体のパスに、試験が扱えない文字（ASCII の英数字と `/ . _ - + @ % , ~` 以外。空白・`:`・`$`・`=`・引用符・改行など）があるときも、同じく止まる（試験はこのパスを `PATH` や生成するスクリプトに入れるため）。`--config-ro-only` と通常実行の設定の保護の試験も、仮の置き場が同じ条件に当たれば podman を起動せずに FAIL を 1 件数えて止まる（#337）。ランチャーの試験は c3c を使い捨ての写しから起動し、この checkout の `.build-context/` に触れない（#351）。`.c3c/env` がビルドコンテキストに混ざらないことの確認も、この写しで行い、`--launcher-only` に含む。`lint.sh` は override 単独と 8 ファイル同時の Compose 設定、`${VAR:?}` の fail-closed を検証する。実際に別名が読めて別名経由で書けないこと、`/shared` が rw のままであることは `-b` で起動したコンテナ内で確認する（前述「ホストの指示ファイルとスキルをコンテナ内で解決する」節）。

HOME 配下を `~` の同じ位置につなぐ opt-in（`compose.home-mount.yml`・`compose.home-mount-ro.yml`・`guard_home_mounts()`・`home_mount_resolve()`）と、つなぐ場所とホストだけが読む場所へ向かう途中の段の検査（`guard_mount_source_mids()`・`guard_host_read_mids()`・`guard_path_mids()`・`collect_rw_areas()`）の変更時も `TMPDIR=/tmp ./test-build.sh --launcher-only` を実行する（`run_home_mount_launcher_tests`: 配線、`-b` の build と run、不正値・symlink の実体・守っている領域〈`/`、未作成の領域、rw の中の symlink を含む〉・秘密と認証の置き場・2 つのキーと共有別名の重なりの拒否、rw の重なりの WARNING〈作業ディレクトリ・`/`・`~/` を含む〉、内部変数の注入、`--check` の不変を含む。途中の段は `tests/test_c3c_launch.py` の `MountSourceStepTests`）。実マウントの rw・`:ro`・ホストとコンテナの `flock` の排他は `./test-build.sh --config-ro-only`（実 Podman）で確認する。マウント先の親の所有者は、`-b` で起動したコンテナ内で確認する（前述「ホストの HOME 配下を `~` の同じ位置につなぐ」節）。

`init-firewall.sh` の `resolve_allowed_ports()`・`build_domain_list()`・`refresh_domains()`・`add_or_touch_domain_ip()`・`prune_stale_domain_rules()` を編集した場合も `./test-build.sh --launcher-only` を実行する。ポート検証、許可ドメイン入力検証（`tests/test-allowed-domains.sh`）と DNS 応答の回帰テスト（`tests/test-refresh-domains.sh`）、ルールの更新順序・世代非更新・期限切れ削除の回帰テスト（`tests/test-domain-rule-lifecycle.sh`）を含む。init モードのルールの組み立て（`full_init()` とその下の関数。`/proc/sys` の IPv6 の予備の無効化を含む）を変えた場合も同じで、固定入力でルールを変える呼び出しの列を期待値と照合し、IPv6 の予備の無効化の結果（`disable_ipv6`）を期待値ファイルの外で照合する回帰テスト（`tests/test-firewall-init-trace.sh`）を含む。`UPDATE_EXPECTED=1` が書き出すのは呼び出しの列の期待値だけで、`disable_ipv6` の期待は書き換わらない。各テストは `bash tests/<ファイル名>.sh` で単独実行できる。実際の iptables と接続の確認は別途コンテナで行う。

`Dockerfile.claude` の `~/.config` の RUN（`/home/node/.config` を root 所有・`1777`、`/home/node/.config/c3c` を root 所有・`755` で作る RUN。#275）を変えた場合は、`./test-build.sh --validator-only`（層 2 が RUN の位置を見る）、`./test-build.sh --build-only`、`./test-build.sh --config-ro-only`（`SECRETS_DIR` を設定した組と未設定の組）、`bash tests/test-runtime.sh`（runtime userns の構成）を走らせる。

`Dockerfile.claude`（`ENTRYPOINT` の `setpriv` ラップ）を編集した場合は `-b` でのリビルドと実機起動が必須（前述「セキュリティモデル」節参照）。コンテナ内セッションから `sudo` 無しの `iptables` 操作ができないことが正しい状態であり、ファイアウォールルール自体の確認は `podman exec --user root <container> iptables -S`（ホスト側から）で行う——セッション内からの `iptables -S` 単体実行は権限剥奪後には失敗するようになる。

## 表記

この repo の文書・スクリプトのメッセージとコメント・tag メッセージ・Release 本文・Issue と PR は**日本語のみ**で書く。v8.2.1 までは README と tag が日英併記だったが、v8.2.1 を最後に英語版を廃止した（既存の tag と Release は書き換えない）。例外として英語のまま残すのは、`ERROR:` / `WARNING:` / `INFO:` / `[OK]` / `[WARN]` / `[FAIL]` の接頭辞（テストと `--check` の集計が照合する機械可読トークン）、`[y/N]`、環境変数名・関数名・コマンド名・URL、`LICENSE` と後述「ライセンス」節の法文、git や gh が出す文字列と照合する部分。日本語の文中の技術用語（base image、stdio、hash、fail-closed 等）は英語のまま書いてよく、「行にひらがなかカタカナが含まれる」ことを日本語化済みの判定に使う。

## バージョニング

[Semantic Versioning](https://semver.org/lang/ja/) に従い、リリースは annotated git タグ（`vX.Y.Z`）で管理し、タグごとに、タグメッセージを本文にした GitHub Release を作成する（CHANGELOG ファイルは作らない）。`--notes-from-tag` は `-R` と併用できない（gh 2.100.0 で実測）ので、本文はファイル経由で渡す:

```bash
git tag -l --format='%(contents)' vX.Y.Z > /tmp/notes.txt
gh release create vX.Y.Z -R jj1xgo/c3c --verify-tag --title vX.Y.Z --notes-file /tmp/notes.txt
```

番号は利用者から見えるインターフェース（CLI 引数・`.c3c/` の設定形式・デフォルト挙動）を基準に判定する:

- **MAJOR** — 後方互換性が壊れる変更（デフォルト挙動の変更、設定形式の削除・非互換化など、利用者が対応しないと従来どおり動かないもの）
- **MINOR** — 後方互換な機能追加（既存の使い方はそのまま動く）
- **PATCH** — 後方互換なバグ修正のみ

バージョン履歴は GitHub の [Releases ページ](https://github.com/jj1xgo/c3c/releases)で一覧・購読できる（`git tag -n1` でも確認可能）。

## 参考

- [Running Claude Code CLI in a Container (Endpoint Dev Blog)](https://www.endpointdev.com/blog/2026/03/claude-code-cli-in-container/) — フォーク元作者 Seth Jensen によるコンテナ化の解説記事

## ライセンス

GNU General Public License v3.0 以降（GPL-3.0-or-later）。全文は [LICENSE](LICENSE)。

```text
Copyright (C) 2026 JJ1XGO

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program. If not, see <https://www.gnu.org/licenses/>.
```

このリポジトリの git の履歴の初期の版には、フォーク元の [sethjensen1/claude-container](https://github.com/sethjensen1/claude-container)（MIT ライセンス）のコードと、[anthropics/claude-code](https://github.com/anthropics/claude-code) の devcontainer の例を元にしたコードが含まれる。現在の版では書き直されている。
