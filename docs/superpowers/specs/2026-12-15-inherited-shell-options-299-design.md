# 親から受け継いだ bash の設定を c3c の冒頭で切る 設計（#299）

- 作成: 2026-12-15、Claude Opus 5.5（`claude-opus-5-5`）
- jj1xgo が 2026-12-15 に方式（下の「方式の検討」の A）を選び、同日この設計を承認した（まとめての承認。個々の「計画者の判断」は Claude Opus 5.5 が足したもの）。
- この文書で「jj1xgo が決めた」と書いた項は、2026-12-15 の会話で jj1xgo が選んだもの。「計画者の判断」と書いた項は Claude Opus 5.5 が決めたもので、承認者が直せる。
- 計画レビューの後、jj1xgo が 2026-12-15 に 2 点を改めた（下の「計画レビューの後に改めた点」）。本文の該当する行には印を付けた。

## 計画レビューの後に改めた点

計画レビュー（Claude・GPT-6.2 Sol・GPT-6.3 Astra）の指摘を受け、jj1xgo が 2026-12-15 に AskUserQuestion で選んだ。

- **CDPATH**: プロジェクトのディレクトリの解決（起動・`--clean`・`--check`）は変えず、今の動き（シェルの `cd` と同じく `CDPATH` を探す）のまま残す。README 98 行目が、`CDPATH` で起動したプロジェクトの清掃を案内していて、今の動きを前提にしているため（この設計はそれを見落としていた）。代わりに、c3c 自身の置き場所の解決（`RUN_DIR` を決める `cd`）だけ `CDPATH` を断つ。`docs/development-invariants.md` の「実ファイルの親を基点にする」に、相対パスで起動したときに反するため（Astra が見つけた）。
- **BASHOPTS**: 親が export した `BASHOPTS` の export を、`SHELLOPTS`（#291）と同じく外し、子に渡さない。外さないと、`shopt -u` で書き換わった値が子に渡り、子の環境が「親が `BASHOPTS` を export していない起動」と違ってしまうため（3 本のレビューがそろって挙げた）。

## 目的と理由

親のシェルが `SHELLOPTS`（`set -o` の設定）か `BASHOPTS`（`shopt` の設定）を export していると、c3c（bash）はその設定を受け継いで動く。#299 は `noclobber` を受け継ぐと、`mktemp` で作った一時ファイルへの `>` が `cannot overwrite existing file` で失敗し、`.claude` か `.mcp.json` を持つプロジェクトの起動が止まるというもの。

2026-12-15 に、bash 5.3.15 の `set -o` と `shopt` の全項目を 1 つずつ受け継がせて、c3c を起動する試験（`tests/test_c3c_launch.py`・`test_claude_project_launch.py`・`test_launch_preflight.py`・`test_legacy_state.py` の 228 件。c3c の起動にだけ設定を渡した）を走らせた。失敗の中身を読み、試験自身が `SHELLOPTS` を扱うための失敗を除いて、次の設定で c3c の動きが変わることを確かめた。

| 設定 | 起きること |
|---|---|
| `noclobber` | Claude の project 設定ゲートの検査用の準備などで、一時ファイルへ書けず起動が止まる（#299） |
| `noglob` | パス名の展開が効かず、多くの起動が失敗する |
| `keyword` | `名前=値` の形の引数がコマンドの環境に回って引数から消え、ほぼすべての起動が壊れる |
| `monitor` | 背景のジョブが別のプロセスグループになり、Ctrl-C・端末を閉じたとき・TERM の後始末の試験が落ちる |
| `physical` | symlink の綴りで起動すると `WORKING_DIR` が実体のパスになり、普段と別のプロジェクトとして扱われ、起動の身元情報の張り替えの検知（`project_config_sha256` を null にする）も外れる |
| `nocasematch` | `--bypass` の本起動の前のイメージ ID の形の検査が、大文字の ID を通す |
| `failglob` | 試験には無いが、`SECRETS_DIR` が空だと `guard_secrets_dir()` の `"$SECRETS_DIR"/*` が `no match` で失敗し、起動が止まることを実測した |

ほかに、環境変数の `CDPATH` を親が export していると、`c3c proj` のような相対パスの引数が、今のディレクトリに `proj` があっても `CDPATH` の先の `proj` に解決される（`resolve_project_directory()` の `cd -- "$input"`。ほかの `cd` の多くはすでに `CDPATH=''` で断っている）。

`xtrace`・`verbose` は出力が増えるだけで、秘密はファイルのパスで扱う（ただし、`.c3c/env` に値を直接書いた行〈`GH_TOKEN=...` など〉は、`load_env_file()` が読むので trace に値が出る。PR 前レビューの Sol M2 で訂正。`bash -x c3c` でも同じで、#299 の前からある）。`extdebug` は bash が起動時にデバッガを読もうとして警告を出すが、スクリプトの 1 行目より前なので c3c では消せない。

個別に直すと試験に無い設定（`failglob` のように後から見つかるもの）が残るので、c3c の冒頭で、受け継いだ設定をまとめて既定に戻す。

## ゴール

- 親が `SHELLOPTS`・`BASHOPTS` を export していても、下の「切らない設定」を除き、c3c の動きが、親がそれらを export していない起動と同じになる。
- ~~親が `CDPATH` を export していても、プロジェクトのディレクトリの解決が変わらない。~~ → 改めた: 親が `CDPATH` を export していても、c3c の置き場所が実ファイルの親になる。
- 親が `BASHOPTS` を export していても、子に渡る環境が、親がそれを export していない起動と同じになる（改めた点で足した）。

## ゴールでないもの

- 切らない設定（下）を受け継いだときの動き。
- `BASH_ENV`、export された関数（`BASH_FUNC_…`）、`GLOBIGNORE` など、`CDPATH` 以外の環境変数による動きの変化（計画者の判断。`BASH_ENV` は c3c の 1 行目より前に読まれ、c3c では止められない）。
- コンテナの中で動くスクリプトと、`lint.sh`・`test-build.sh` などの開発用スクリプト。
- `noexec`・`onecmd`（c3c 自体が動かない）。

## 切らない設定（計画者の判断）

- `xtrace`・`verbose`: `bash -x c3c` のように調べるための出力で、動きは変わらない。切ると、調べる手段を失う。`verbose` は本体全体を `{ }` で囲んでいるので、切っても読んだ時点の出力は止まらない。
- `posix`・`ignoreeof`: `set +o posix` は `POSIXLY_CORRECT` を、`set +o ignoreeof` は `IGNOREEOF` を消す（bash 5.3.15 で実測）。親が自分で export したこれらの変数が子に渡らなくなり、#291 の不変条件（allexport を受け継がない起動では、親が export した値を落とさない）に反する。試験でも `posix` は動きを変えなかった。`ignoreeof` は対話のシェルでしか効かない。
- `compat31`〜`compat44`: `shopt -u` は `BASH_COMPAT` の値を書き換え（実測で `53` になった）、親が export した値が子に変わって渡る。同じく #291 の不変条件に反する。試験では動きを変えなかった。
- `allexport`・`errexit`・`nounset`・`pipefail`: c3c がすでに扱っている（`set -euo pipefail` と #291 の `set +a`）。
- 既定で入っている設定（`braceexpand`・`hashall`・`interactive-comments`、`shopt` の既定で入っているもの）: `SHELLOPTS`・`BASHOPTS` は設定を入れるだけで、切ることはできないので、受け継いでも変わらない。

## 方式の検討

1. **A. 冒頭で、既定で切れている設定をまとめて切る（採用。jj1xgo が決めた）**: 試験に無い設定も効かなくなる。`set -o`・`shopt` の項目の一覧を c3c に持つので、bash を上げたら比べ直す（#291 と同じ運用）。
2. B. `noclobber` だけ切る（jj1xgo が採らなかった）: Issue の最初の案。ほかの 6 つと `CDPATH` が残る。
3. C. 見つかった 7 つだけを名前で切る（jj1xgo が採らなかった）: 試験に無い設定が残る。
4. D. 冒頭で `SHELLOPTS`・`BASHOPTS` を外した環境で自分を起動し直す（計画者が候補から外した）: 本体全体を `{ }` で囲む読み込みや、起動のパスの解決（`resolve_launcher_path()`）、信号の扱いとの組み合わせを見直すことになり、独自の仕組みが増える。

## 作り方

- **c3c**: `set +a` と `export -n SHELLOPTS` の近く、最初の変数の代入より前に、次を置き、理由を注記に書く（置く位置は計画で決める）。
  - `set +o` で: `emacs`・`errtrace`・`functrace`・`histexpand`・`history`・`keyword`・`monitor`・`noclobber`・`noglob`・`nolog`・`notify`・`physical`・`privileged`・`vi`。
  - `shopt -u` で、bash 5.3.15 の既定で切れている項目のうち、`compat31`〜`compat44` と読み取り専用の `login_shell`・`restricted_shell` を除く全部（`array_expand_once`・`assoc_expand_once`・`autocd`・`bash_source_fullpath`・`cdable_vars`・`cdspell`・`checkhash`・`checkjobs`・`direxpand`・`dirspell`・`dotglob`・`execfail`・`expand_aliases`・`extdebug`・`extglob`・`failglob`・`globstar`・`gnu_errfmt`・`histappend`・`histreedit`・`histverify`・`huponexit`・`inherit_errexit`・`lastpipe`・`lithist`・`localvar_inherit`・`localvar_unset`・`mailwarn`・`no_empty_cmd_completion`・`nocaseglob`・`nocasematch`・`noexpand_translation`・`nullglob`・`progcomp_alias`・`shift_verbose`・`varredir_close`・`xpg_echo`）。
  - 一時的な写しの c3c で、この 2 つの文を `set +a` の直後に置き、上の表の 7 つと `compat44` を受け継がせた起動の試験（228 件）がすべて通り、空の `SECRETS_DIR` と `failglob` の `--check` も止まらないことを確かめた（2026-12-15）。
- ~~**c3c**: `resolve_project_directory()` の `cd -- "$input"` を `CDPATH='' cd -- "$input"` にする（ほかの `cd` と同じ形）。~~ → 改めた: `RUN_DIR` を決める `cd` に `CDPATH=''` を付ける。
- **c3c**: `export -n SHELLOPTS` の直後に `export -n BASHOPTS` を置く（改めた点で足した）。
- **c3c**: #298 で `>|` にした 2 箇所（承認の記録の一時ファイル）はそのまま残す（計画者の判断。冒頭で切れば要らないが、変えると #298 のレビューの範囲を開き直すため。残すかは計画レビューで決め直してよい）。
- **試験**:
  - 一覧の一致: c3c の 2 つの文に並ぶ項目と、試験を走らせる bash の既定で切れている項目（`env -i bash --norc --noprofile -c 'set -o; shopt'` から作る）から「切らない設定」を除いたものが、一致することを確かめる。bash を上げて項目が増えると落ち、足すか切らない設定に入れるかを決め直す。
  - 動き: 受け継いだ設定ごとに起動し、偽の podman の呼び出し（引数と環境）が普段の起動と同じことを確かめる。少なくとも上の表の 7 つと `CDPATH` を含める。先に試験を足して、直す前の c3c で落ちることを確かめる。
  - #298 の `test_mcp_record_written_when_noclobber_is_inherited` は、「rc は見ない」をやめて、起動が最後まで通る（rc 0 で本起動に進む）ことも確かめる形にする。
- **docs/development-invariants.md**: #291 の項の近くに、受け継いだ設定を切る項を足す（切る一覧の正本は c3c、切らない設定と理由、bash を上げたら比べ直すこと）。#291 の項の「bash を上げたら…比べ直す」とまとめるかは計画で決める。
- **README.md**: 196 行目付近の allexport の段落に、受け継いだ `set -o`・`shopt` の設定を切ること、切らない設定、`CDPATH` を足す。

## 区分

境界（計画者の判断）。c3c 本体の冒頭の起動の流れと `docs/development-invariants.md` の不変条件を変え、`--bypass` の ID の検査と `SECRETS_DIR` の検査の動きに関わるため。計画・実装完了時（PR 前）・PR 後の二重レビューを行う。

## 実装者に任せること

- 注記の文面と、項目の並べ方（ABC 順を既定にする）。
- 試験の名前と、動きの試験で比べる起動の組み合わせ（`-b`・本起動・`--check` など）。
