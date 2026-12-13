# 計画レビュー（#292 親が export した名前と同じ内部の変数）

## 指摘

### Critical（このまま実装すると目的を外す・壊れる）

**C1. 漏れの判定が、正しく直した c3c でも必ず落ちる**（Task 2 Step 1 の「どの呼び出しの `env_keys` にも `parent` の名前が無い」）
- **何が問題か:** `parent` は一覧の名前全部で作ります。計画どおりなら、一覧には `ASSET_HASH`・`BASE_IMAGE` が入ります（Review Focus 2）。ところが c3c はこの 2 つを、コマンドの前の代入で compose に渡しています（c3c:658 の本起動、1337 の検査用、1478 の build）。偽の podman は `env_keys` に `sorted(os.environ)` を記録します（test_c3c_launch.py:61）。そのため普段の起動でも、compose の呼び出しの `env_keys` にこの 2 つが入ります。結果として `assertEqual(leaks, [])` は落ち、Step 2 の Expected「戻した版では ok」は満たせません。分岐の手当て（Step 2 の 2 つの箇条）もこの場合を扱っていないので、実装者が止まるか、自分の判断で検査を緩めることになります。
- **直し方:** 漏れは「親が export した起動の呼び出しにあり、普段の起動の同じ呼び出しには無い名前」と定める。加えて、`ASSET_HASH`・`BASE_IMAGE` の値を、`-b` に限らず全部の compose 呼び出しで、普段の起動と比べる（設計のゴールは「名前と値」）。
- **根拠:** 確認済み（コードを読んだ。実行はしていない）。

**C2. 変異の確かめが成り立たない。実行時の試験は、一覧の入れ忘れを原理的に見つけられない**（Task 2 Step 1 の `parent = {… internal_names_list(REPO/'c3c')}` と Step 2）
- **何が問題か:** Step 2 では、作業ツリーの c3c の一覧から `name` を消してから試験を走らせます。ところが `parent` もその変異した一覧から作るので、`name` が入りません。親が `name` を export しない以上 `name` は漏れず、試験は ok になります。Expected「`leaks` に `name` が出て FAIL」は起きません。
- 一般に、この作り方の比較試験は「一覧に載っている名前の `export -n` が効くか」しか見ていません。設計のゴール 2（入れ忘れると落ちる）は、Task 1 の取り出しの正しさだけに懸かります。
- **直し方:** `parent` を一覧と独立に作る。たとえば Task 1 の `assigned_names(t) - exported_names(t)` に、固定の見張りの名前（`name`・`BUILD`・`ledger_fd` など）を足す。そうすれば、一覧から名前を消す変異でその名前が漏れ、試験が落ちます。なお、`exported_names` はテストクラスのメソッド名と重なるので、import するときは別名にする。
- **根拠:** 確認済み（計画の文面と試験の仕組みを読んで導いた。実行はしていない）。

### Important（直すべき）

**I1. `exec {ledger_fd}>` が取り出しの規則から漏れ、今まさに漏れている**（Task 1 Interfaces の `assigned_names`、Step 1 の表）
- **何が問題か:** c3c:416 の `exec {ledger_fd}> "$ledger_tmp"` は変数 `ledger_fd` に代入します。Grep で調べると、`ledger_fd` は 416 行と 421 行にしか出てこず、`local` もありません。計画の規則には `{NAME}>` の形が無いので、一覧と取り出しの両方から抜けます。それでも一致の試験は通り、C2 のため比較試験も見逃します。親が `ledger_fd` を export していると、421 行の `grep` などの子に fd の番号が出ます。
- **直し方:** 規則と単体の表に、`{NAME}>`・`{NAME}<`・`{NAME}>>` のリダイレクトの代入を足す（`exec {fd}> f` → `{'fd'}`）。
- **根拠:** 確認済み（Grep）。

**I2. 規則の切れ目と表が、c3c に実在する形を覆っていない**（Task 1 Step 1 の表、Step 4 の切れ目の一覧）

次の形について、規則が無いか、表に行がありません。

| 形 | c3c の行 | 何が起きうるか |
|---|---|---|
| case の腕の `)` の後の代入 | 181–184、2362、3463–3466 | `)` が切れ目の一覧に無い |
| `local -a a=() b=() c=()` | 2108 | `(` を切れ目にすると、`local` の引数の読み取りが途中で切れる恐れ |
| 値が空の前置代入 `IFS= read -r x` | 346、703、824、2290、3356 | 表には `IFS='\|' read` しか無い |
| 語の途中の `#`（`${item#*\|}`、`${1#*=}`） | 引用符の外にもある | 行頭だけでなくここもコメントと誤る恐れ |
| `$'\n'` | 618 | ― |
| 動的な名前（`printf -v "$p"`、`export "$_lef_line"`） | 1787、714 | 無視するのか誤った名前を出すのかが未定 |

- case の腕の名前は、今は全部ほかの行でも代入されています（`BUILD`:26、`_li_sources`:2357、`pass`/`warn`/`fail`:3451）。なので今の一致の試験は通りますが、今後 case の腕だけで足された名前は漏れます。
- Step 4 の「引用符の中を空白に置き換えて」も問題です。`''` が語ごと消えると、`read -r -d '' item` の `item` が `-d` の値と読まれ、表の期待 `{'item'}` と矛盾します。
- **直し方:** 切れ目に case の `)` を足す（`;;` は `;` で足りる）。引用符は、中身を消しても語としては残すと明記する。上の表の形を単体の表の行に足す。
- **根拠:** 行の存在は確認済み。素朴に実装したときの誤り方は推測。

**I3. c3c の挙動の変更と README・不変条件の更新が、別の commit に分かれている**（Task 1 Step 7 と Task 2 Step 5）
- **何が問題か:** root AGENTS.md は「挙動を変えたら README.md の該当節も同じコミットで更新する」と定めています。計画者自身も「承認直後」の 1 でこの規則を引いています。Task 1 の commit の時点では、`docs/development-invariants.md:18` が「この対策では外れない（#292）」のままで、c3c の注記と食い違います。
- Task 1 は `./test-build.sh --launcher-only` を回さずに c3c を commit します。README:889 は、`c3c` 入口を変えたら `--launcher-only` を回すよう求めています。
- **直し方:** README・invariants の更新を Task 1 の commit に入れる（または Task 1 と 2 を 1 つの commit にまとめる）。c3c を commit する前に `--launcher-only` を回す。
- **根拠:** 確認済み。

**I4. 試験と修正の順が設計と逆**（設計の「作り方」の「漏れの検出」）
- **何が問題か:** 設計は「先に試験を足して、直す前の c3c で落ちることを確かめてから c3c を直す」としています。計画は直して commit した後に、`name` 1 つの変異で確かめます（しかも C2 のとおり、その変異では落ちません）。グローバル変数の経路（`BUILD` など）が落ちるところは一度も見ません。この食い違いは「承認直後に直す 2 点」にも入っていません。
- **直し方:** C2 の直しで `parent` を一覧から切り離す。そのうえで、比較試験を Task 1 Step 5 の前に書き、直す前の c3c で `name`・`BUILD` などが漏れて落ちることを確かめる。
- **根拠:** 確認済み（設計 43 行と計画の順を照らした）。

**I5. `-b` の起動の比較で、引数の列全体を比べると乱数の名前で落ちる**（Task 2 Step 1 の 3 つ目の箇条）
- **何が問題か:** 本起動の名前は `od -An -N8 -tx1 /dev/urandom` から作ります（c3c:626）。この名前は本起動の `--name` と、名前を確かめる `podman ps --filter name=^…$` の引数に入ります。`-b` の起動も本起動まで進みます（1061–1065 行の試験の注記）。したがって、2 回の起動の「呼び出しの引数の列」は等しくなりません。
- **直し方:** 両方の起動の前に `self.fake_od()` を呼ぶ（1635 行と同じ型）。または、引数を `args[:2]` に限って比べる。
- **根拠:** 確認済み（コードを読んだ）。

### Minor（直せばよい）

- **M1**（Task 1 Step 3 の Expected）: Step 3 の時点ではまだ取り出しの関数を書いていないので、`C3cInternalNamesTests` の ERROR は `ValueError` でなく `NameError` になります。スタブを置くと書くか、Expected を直す。あわせて、Step 4 の後に `C3cInternalNamesTests` が `ValueError` で落ちることを見る手順を足す。推測。
- **M2**（Task 2 Step 2 の Expected）:
  - `git status --short` は空になりません。Step 1 で直した `tests/test_c3c_launch.py` が未 commit のためです。正しくは「c3c に差分が無い」。
  - 括弧の「`C3cInternalNamesTests` も一致の試験で落ちる」は、その Run（`-p test_c3c_launch.py -k …`）では走りません。
  - 確認済み。
- **M3**（`PARENT_NAMES`）: 将来 c3c に `local IFS=…` を書くと、一致の試験（IFS を一覧に入れよ）と除外の試験（入れるな）が両立しません。どちらを優先するかを決めておく。たとえば、一致の左辺を `assigned − exported − PARENT_NAMES` にし、親の名前を代入したら別の試験で落とす。接頭辞に `COMPOSE_` を足すことも検討の余地があります（podman-compose が `COMPOSE_*` を読むというのは推測）。
- **M4**（README の追記の文）:
  - 「`... -p 'test_c3c_internal_names.py' -v`」は省略のまま README に入ります。889 行と同じく全体のコマンドを書く。
  - 「環境変数」節の文には、内部の名前がどこに並んでいるか（c3c の冒頭の一覧）を添えると、利用者が確かめられます。
- **M5**（Task 3）: `BUILD=1` は直す前から 26 行目の代入で上書きされます。そのため Task 3 で確かめられるのは「普段どおり起動する」までで、#292 が直ったことは確かめられません（Review Focus 5 の範囲としてはそれで足ります）。実機で直ったことまで見るなら、承認者に `podman` の子の `/proc/<pid>/environ` に `name`・`BUILD` が無いことを見てもらう手があります。推測。
- **M6**（範囲の注記）: 一覧から外れる「どこかで `export` する名前」は、代入から `export` までの間、または `export` しない経路で子を起動すると、親が export していた場合に c3c の値が出ます。例は `BUILD_CONTEXT_DIR`（518 行で代入、525 行で export）です。設計で受け入れた範囲ですが、ゴールの「同じになる」とは厳密には合わないので、不変条件の文に範囲外として 1 文書いておくとよいです。該当する子の起動が実際にあるかは推測。
- **M7**（Task 4 Step 1）: グローバル指示の verification-before-completion の行にある「完了の報告の前に、初回のレビューで未確認の当否を 1 回見直す（review-data）」が書かれていません。確認済み。

## 判定

**修正後に渡せる**: 方式と範囲は設計と合っています。ただし C1 と C2 のとおり、Task 2 の比較試験は、正しい実装でも落ち、変異では落ちません。I1 の `ledger_fd` も、今すでに漏れています。この 3 点と、commit の分け方（I3）を直せば実装に渡せます。

## 確認したこと（問題なし）

- **行番号・見出しの前提:** c3c:20・36、README:196・889、test-build.sh:1177、test_c3c_launch.py:1595・319・1065、invariants:18 は、計画の記述どおりの内容でした。置き換える文（c3c:9、invariants:18 の末尾、README:196 の「ほかの export した変数は従来どおり渡る。」、試験:1585）も実在します。
- **子に渡す名前の扱い:** `ENV_FILE_ALLOWED_KEYS` のうち c3c が代入する名前は、どれもどこかで `export` しているので、一覧には入りません。`TZ` は 3620 行で export、`IFS`・`LC_ALL`・`CDPATH` はコマンドの前の代入だけで、親の名前と一覧は重なりません。`CONTEXT`・`C3C_DIR`・`CACHEBUST`・`CODEX_CACHEBUST` は、コマンドの前の代入だけです。
- **既存の試験と lint:** c3c の冒頭の形（`export -n`・`set +a`）に依存する静的な検査は、tests・test-build.sh・lint.sh に見当たりません。
- **REQUIRED SUB-SKILL:** 計画の先頭の `For agentic workers`、Global Constraints の TDD、Task 2 Step 2 の systematic-debugging、Task 4 の verification-before-completion・receiving-code-review・finishing-a-development-branch がそろっています。漏れも誤った指定もありません。Task 3 は原因を調べないので、systematic-debugging は不要です。
- **区分と推奨実装:** 区分「境界」と推奨「Opus」は妥当です。c3c が子に渡す環境と不変条件を変えるため、グローバル指示の Opus を推す条件に当たります。
- **レビューの手順と版:** レビューの起動の順（初回は Claude → Codex、確認限定巡は Codex → Claude）、`-r` を root の外に置くこと、全文を PR コメントに載せる前にパスを外すことは、規則と合っています。最新のタグは `v22.0.2` なので、PATCH の案 `v22.0.3` と合います。

## 見なかったこと

- 書かれた検証コマンドは、どれも実行していません（`./lint.sh`、unittest、`./test-build.sh --launcher-only`、bash の挙動の確かめ）。計画の「確かめた事実」（bash 5.3.15 での `export -n` の効き方、`local +x` の結果）は、確かめていません。
- c3c 本体（約 3600 行）は通読していません。Grep で代入・export・特殊な形を探し、該当する行の近くだけを読みました。
- plan-review・claude-review・codex-review・review-data の各 SKILL.md と、#291 の計画は読んでいません。
- podman-compose が読む環境変数の範囲、findsummits のイメージの有無、worktree の c3c からの実機起動で ASSET_HASH の照合が通るかは、確かめていません。
- CI の設定（必須の検査に `--launcher-only` が入っているか）は読んでいません。
