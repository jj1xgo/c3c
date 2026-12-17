## 計画レビューの結果（#288 の計画）

### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

なし。

#### Important（直すべき）

**I1. `launcher_sandbox_init` の失敗の扱いが曖昧で、書き方によっては `root` がカレントディレクトリになり、後片付けでそこを消すおそれがある**
- 該当箇所: Task 2 Step 3、Task 1 の `launcher_physical_dir` の Interfaces と `test_physical_dir_fails_for_missing`、Review Focus 1。
- 何が問題か:
  - Step 3 は「`mktemp -d` の結果を `launcher_physical_dir` に通した値にする。どちらかが失敗したら」としか書いていません。そのため `root="$(launcher_physical_dir "$(mktemp -d)")" || …` のように入れ子にして書けます。
  - 入れ子にすると `mktemp` の失敗は外に伝わりません。`launcher_physical_dir ""` が走るだけです。
  - bash によっては `cd -P -- ""` が成功してその場に留まり、`pwd -P` がカレントディレクトリを返します（推測。bash 5.2 より前は既定のモードで空の引数を許すと記憶していますが、実行して確かめてはいません）。
  - その場合、`root` は test-build を起動したディレクトリ（多くはリポジトリの checkout）になります。そこに `bin`・`home`・`proj` を作り、最後に `launcher_sandbox_cleanup` が `rm -rf "$root"`（`test-build.sh:978`）でそこを消します。
  - 現実に起きる道があります。`--config-ro-only` は `run_launcher_tests` を通らず `run_config_ro_launcher_tests` を直接呼びます（`test-build.sh:3321-3323`、`:2478`）。このため頭の判定に守られず、存在しない `TMPDIR` で `mktemp` が失敗するとここに来ます。
  - Task 1 の試験は「存在しないパス」しか見ておらず、空の文字列の場合を押さえていません。
- 直し方:
  - (a) `launcher_physical_dir` の先頭に `[[ -n $1 ]] || return 1` を置き、Task 1 に「空の引数で rc 0 以外・stdout が空」の試験を足す。
  - (b) Step 3 に書き方を逐語で示す。例: `local t; t="$(mktemp -d)" && [[ -n $t ]] && root="$(launcher_physical_dir "$t")" && [[ $root == /?* ]] || { log …; FAIL=…; finish_by_result; }`。入れ子の `$( )` を使わないことも明記する。
  - (c) Task 2 Step 2 の頭の判定も同じく分けて書くよう明記する。
- 根拠: 入れ子にできる書き方であることと、cleanup の `rm -rf "$root"` は確認済み。`cd ""` の振る舞いは推測。

#### Minor（直せばよい）

**M1. 頭の判定で戻ると、置き場に関係ない試験も走らなくなる**
- 該当箇所: Task 2 Step 2「以降のランチャーの試験を走らせない」、Step 6 の README の文。
- 何が問題か: `run_launcher_tests` の中には、置き場に依存しない試験も 30 件近くあります。unittest の `check` が 20 件余（IPv6・entrypoint・今回足す `test_test_build_tmp_root` 自身を含む）と、bash の試験です（`test-build.sh:1216-1238`、`:1247-1251`）。頭で `return` すると、これらもまとめて走りません。FAIL は数えるので偽の合格にはなりませんが、範囲が設計の言う「ランチャーの試験」より広くなります。
- 直し方: 次のどちらかを計画に書く。
  - `launcher_sandbox_init` を使う試験の関数だけを飛ばす。
  - まとめて止めることを意図として明記し、README の文も「ランチャーの段の試験すべて」にする。
- 根拠: 確認済み。

**M2. `--config-ro-only` では固定のマウント先の判定が働かない**
- 該当箇所: Goal、Task 3 Step 1 の `not run` の列挙。
- 何が問題か: `--config-ro-only` も変更した `launcher_sandbox_init` を通りますが、頭の判定は無いまま。検証の列挙にも入っていません。
- 直し方:
  - 範囲外（形 2 は `--launcher-only` と全体実行だけで止める）と明記する。
  - Task 3 Step 1 に `--config-ro-only` を加え、`not run` と理由（実イメージが要る。ダミーの podman の部分 `run_config_ro_launcher_tests` は `--launcher-only` に含まれ、そちらで走った）を書く。
- 根拠: 確認済み（`test-build.sh:1209`、`:3321-3325`）。

**M3. commit の逐語のコマンドに Co-Authored-By が無い**
- 該当箇所: Task 1 Step 7、Task 2 Step 8 の `git commit -m`。
- 何が問題か: Global Constraints は末尾に `Co-Authored-By: Claude <実効モデル名> <noreply@anthropic.com>` を付けると定めています。しかし逐語のコマンドにはそれが無く、そのまま打つと付きません。
- 直し方: コマンドに 2 つ目の `-m "Co-Authored-By: …"` を入れる。
- 根拠: 確認済み。

**M4. 緑にならなかったときの扱いが無い**
- 該当箇所: Task 2 Step 7。
- 何が問題か: `FAIL=0` にならなかったとき、どうするかが書かれていません。
- 直し方: どちらかを書く。
  - その場で原因を調べるなら、Step 7 の先頭に `**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging` を置く。
  - 止まって報告するなら、その旨を書く。
- 根拠: 確認済み。

**M5. Step 7 の Expected に PASS の絶対数が無い**
- 該当箇所: Task 2 Step 7「PASS の数は 3 つで同じ」。
- 何が問題か: 3 つが同じであることしか見ていません。
  - 設計の再現値では、形 1 は合計 717 件、形 3 は 805 件で、置き場によって走る件数が変わります。3 つで同じかを見るのは良い検出です。
  - ただし 3 つとも同じだけ減った場合（例: 頭の判定が誤って戻った）を見分けられません。
- 直し方: Task 2 Step 1 で `TMPDIR=/tmp` の走行も控え、Step 7 の期待を「Step 1 の `/tmp` の PASS と同じ（Task 1 の 1 件は込み）」にする。
- 根拠: 件数は設計の値から算出。実行はしていない。

**M6. 細部の指定**
- 頭の判定で `launcher_physical_dir` だけが失敗したときも、`mktemp` で作ったディレクトリを `rmdir` で消すと明記する（残さない）。
- `launcher_physical_dir` の「何も出さず」は stdout のことだと明記する（`cd` の失敗の文は stderr に出る）。
- 関数の定義は列 0 から `name() {` で始め、列 0 の `}` で閉じる、と明記する。Task 1 の試験の取り出しの正規表現がこの形を前提にしているため。
- `$( … )` の中は `CDPATH=` を付けて `cd` する（`TMPDIR` が相対パスで、`CDPATH` が設定されていると、`cd` がパスを stdout に出して結果に混ざる。推測）。

### 判定

**修正後に渡せる**。目的（形 1・3 を入口で消す、形 2 を FAIL で止める、H28・H31 の照合の文を固有にする）を担うタスクと検証はそろっています。ただ、I1 の失敗の道は書き方しだいで checkout を消しうるので、逐語の書き方と試験を足してから渡すのがよいと考えます。

### 確認したこと（「問題なし」の根拠）

- **呼び出し箇所と行番号**: `launcher_sandbox_init` の呼び出しは 14 箇所で、設計と一致。`launcher_sandbox_cleanup` の `rm -rf "$root"` も確認。計画が挙げる行（1045 の `j_real_root` のコメント、236 の前例、1235 の #323 の check、README の 924・926）はどれも実物と合っていました。
- **H28・H31 の期待の文**: `c3c:1201` の文は「ホストの Codex の設定（$label の $path）へ向かう解決の途中の段（$form。」です。
  - `label` は「HOME の .codex」または `CODEX_HOME=$CODEX_HOME`（`:1185`）。
  - `path` は最初の繰り返しでは `$HOME/.codex` または `host_codex_home` です。`host_codex_home` は絶対パスの値ならそのまま（`:1142-1143`）。
  - H29 が今 `HOME の .codex の $home/.codex` で通っていることからも、H28 の期待の形は妥当です。H31 は実物合わせの逃げ道があります。
- **固定のマウント先の判定**: 4 つの固定先は `plugins_alias_target()` の規則 4（`c3c:2004-2006`）と一致。c3c は HOME の綴りで判定しますが、変更後は綴りも実体のパスになるので、判定する値が c3c と一致します。
- **新しい check 行**: `-v` が付くので、`test_every_unittest_call_is_verbose` の条件を満たします。
- **Python の期待の正規化**: `TMPDIR=//tmp` で Python の `tempfile` が `//tmp/...` を返しても、期待の側で先頭の `/` を 1 つにするので、試験が自分で偽の赤になりません（Review Focus 4）。
- **プロセス規則**:
  - 先頭に `For agentic workers` の行があります。
  - 計画の先頭で TDD を指定しています。
  - Task 3 は verification-before-completion → finishing-a-development-branch の順に指定しています。
  - 区分と推奨実装の行があり、理由も付いています。
  - push と PR の前に承認者に確かめる、と書いてあります。
  - PR 後のレビューの handover で Sol と Astra を挙げています。
  - worktree を作る Step は無いので、using-git-worktrees の指定は要りません。
- **区分と推奨実装**: 「通常」は、試験・README だけで境界の項目に当たらないので妥当です。推奨の「Sonnet」は判定順の 6 に当たるので妥当です。
- **ホストの絶対パス**: 計画の本文には含まれていません（`<d>` と相対パスだけ）。

### 見なかったこと

- コマンドは何も実行していません（実行できないため）。`./lint.sh`、`python3 -B -m unittest tests.test_test_build_tmp_root`（`tests/__init__.py` は無く、名前空間パッケージとして読み込まれる前提）、`--launcher-only` の 3 つの走行の Expected は、読んで照合しただけです。
- bash の `cd -P -- ""` の振る舞い（I1）は、版ごとに確かめていません。
- `c3c` の `home_mount_forms()`・`home_mount_contains()` の中身は読んでいません。H28・H31 で最初に当たる途中の段の形は、今の試験が通っていることからの推測です。
- 14 の試験の関数の全文は読んでいません。2 つ（`run_claude_json_launcher_tests`、`run_codex_dir_launcher_tests`）だけ読みました。ほかの関数が `$root` の綴りに依存していないかは確かめていません。
- superpowers の各スキルの SKILL.md は読んでいません。指定の当否は `~/.agents/AGENTS.md` の表で判定しました。
- 設計の承認の記録と、handover は読んでいません。
