# 親から受け継いだ allexport を c3c の冒頭で切る 設計（#291）

- 作成: 2026-12-13、Claude Opus 5.5（`claude-opus-5-5`）
- jj1xgo が 2026-12-13 にこの設計を承認した（まとめての承認。個々の「計画者の判断」は Claude Opus 5.5 が足したもの）。
- この文書で「jj1xgo が決めた」と書いた項は、2026-12-13 の会話で jj1xgo が選んだもの。「計画者の判断」と書いた項は Claude Opus 5.5 が決めたもので、承認者が直せる。

## 目的と理由

親の環境から `SHELLOPTS=allexport` を受け継いで c3c（bash）が起動すると、関数の `local` を含む c3c の内部の変数に export が付き、子のプロセス（`podman`・`podman compose` など）の環境に出る（#291）。今わかっている例は、`choose_main_run_name()` と `stop_own_main_container()` の `local name` が、本起動のコンテナ名を `name` という変数名で `podman ps`・`podman stop` に渡すこと。値は秘密ではなく実害も見つかっていないが、`docs/development-invariants.md` の #282 の項の趣旨（名前を子に渡さない）から外れる。ほかの内部の変数も、compose の補間や podman-compose が拾う名前と重なると挙動を変えうる。

変数ごとに手当てすると同じ型の漏れが残るので、c3c の冒頭で allexport を切り、受け継いだ起動を普段の起動（allexport なし。試験で確かめている側）と同じ動きにする。

## ゴール

- 親が allexport を export していても、allexport が c3c の内部の変数（関数の `local` を含む）に新たに付ける export を止め、子の環境に出さない。
- 親が `SHELLOPTS` を export していても、c3c の子の環境に `SHELLOPTS` が出ない（子の環境が、親が `SHELLOPTS` を export していない起動と同じになる）。
  - 例外: allexport を受け継いだ起動では、親が自分で export した `POSIXLY_CORRECT`・`HISTSIZE`・`HISTFILESIZE`・`IGNOREEOF`・`BASH_COMPAT` も子に渡らない（下の「PR 後の確認限定巡 1 で足したもの」。jj1xgo が 2026-12-13 に決めた）。

### PR 後のレビューで足したもの（2026-12-13）

PR #293 の PR 後のレビューで、Codex（GPT-6.2 Sol）が、親が `SHELLOPTS=allexport:posix` を export していると、bash が起動時に作る `POSIXLY_CORRECT=y` に `set +a` より前に export が付き、子に残ると指摘した（Important）。直しのセッション（Claude Opus 5.5）が `set -o` の全項目で子の環境を比べ、bash 5.3.15 では `posix` の `POSIXLY_CORRECT`、`history` の `HISTSIZE`・`HISTFILESIZE`、`ignoreeof` の `IGNOREEOF` が同じく残ることを確かめた。jj1xgo が同日、ゴールの 2 項目目を狭めずに、コードでもこれらの export を外すと決めた。外すのは allexport を受け継いだ起動だけにする（普段の起動と、allexport なしで親が自分で export した値を変えないため。Claude Opus 5.5 が足した）。allexport を受け継いだ起動では、親が自分で export した同じ名前も外れる（見分ける手段が Linux の `/proc` に頼る独自の機構になるため採らない。Claude Opus 5.5 の判断）。

### PR 後の確認限定巡 1 で足したもの（2026-12-13）

PR 後の確認限定巡 1 で、2 つの Important が残った。Codex（GPT-6.2 Sol）は、allexport を受け継いだ起動だけ上の 4 つの名前の export を外すため、親が自分で export した `HISTSIZE` などが `SHELLOPTS=allexport` を足しただけで子から消え、ゴールの 2 項目目と食い違うと指摘した。Claude（Opus 5.5）は、親が `SHELLOPTS=allexport` と `BASHOPTS=compat31`〜`compat44` のどれかを export すると、bash が起動時に作る `BASH_COMPAT` に export が付いて子に出ると指摘した（直しは `set -o` だけを調べ、`shopt` を見ていなかった）。jj1xgo が同日、`BASH_COMPAT` も外す名前に足し、ゴールに例外を明記すると決めた（ゴールはこの分だけ狭まる。前の「ゴールの 2 項目目を狭めない」を、この例外に限って改めた）。親が渡した名前を `/proc/$$/environ` で見分けて残す案は、Linux に頼る独自の仕組みが増えるので採らなかった。直しのセッション（Claude Opus 5.5）が、bash 5.3.15 で `shopt` と `set -o` の全項目を比べ、外す 5 つの名前のほかに違いが無いことを確かめた。

## ゴールでないもの

- 親が内部の変数と同じ名前（例: `name`）を自分で export しているときに、その値が子に出ること。bash の `local` が export を受け継ぐので、allexport の有無によらず起き、`set +a` では防げない。計画レビューで Codex が指摘し、2026-12-13 に再現した。jj1xgo が同日、#291 から外して別の Issue（#292）にすると決めた。

- `BASHOPTS`（`shopt` の設定）の受け継ぎそのもの（親が export した `BASHOPTS` は、allexport の有無によらず子に渡る）。受け継いだ `compat31`〜`compat44` から bash が作る `BASH_COMPAT` は、上の例外のとおり外す。
- コンテナの中で動くスクリプト（`entrypoint.sh`・`init-firewall.sh` など）と、`lint.sh`・`test-build.sh` などの開発用スクリプト。
- README の変更（README に allexport の記述は無い。計画者の判断）。PR 後の確認限定巡 1 で Codex が、README の「シェル環境から渡した変数は従来どおり有効」と食い違うと指摘した（Minor）ので、直しのセッション（Claude Opus 5.5）が「環境変数」節に allexport を受け継いだ起動の扱いと 5 つの名前の例外を足した。

## 避けること

- 普段の起動（allexport を受け継がない起動）の動きを変えること。
- c3c が意図して export している変数（`C3C_IMAGE_REF`・`C3C_LAUNCH_IDENTITY_FILE`、`.c3c/env` の許可リストのキーなど）の受け渡しを変えること。これらは `export` で明示しているので、allexport を切っても変わらない。

## 方式の検討

1. **A. 冒頭で `set +a` と `export -n SHELLOPTS`（採用。jj1xgo が決めた）**: ほかの内部の変数にもまとめて効き、子の環境が普段の起動と同じになる。
2. B. 冒頭で `set +a` だけ（jj1xgo が採らなかった）: 親が export した `SHELLOPTS` は export されたまま残り、値が c3c 自身の `errexit:nounset:pipefail` に変わる。子に bash があれば、それを受け継いで動きが変わりうる。
3. C. 当たる関数で `export -n name` する、または変数名を変える（jj1xgo が採らなかった）: 変更は小さいが、同じ型のほかの箇所が残り、探し続ける必要がある。

## 作り方

- **c3c**: `set -euo pipefail` の直後、最初の変数の代入より前に、`set +a` と `export -n SHELLOPTS` を置き、理由を注記に書く。bash 5.3.15 で、`SHELLOPTS` を受け継いだときと受け継がないときのどちらでも `export -n SHELLOPTS` が終了コード 0 で通り、その後 `local name` が子に出ないことを確かめた。
- **c3c**（PR 後のレビューで足した）: `set +a` の前で `$-` に `a` があるとき、`export -n POSIXLY_CORRECT HISTSIZE HISTFILESIZE IGNOREEOF` を打つ。判定に変数を使わない（代入にも export が付く）。試験 `test_inherited_shell_options_add_no_exports` で、`SHELLOPTS=allexport:posix:history:ignoreeof` の起動と普段の起動の、偽の podman の呼び出しごとの環境の名前の一覧を比べる。先に試験を足して直す前の c3c で失敗することを確かめた。
- **c3c**（PR 後の確認限定巡 1 で足した）: 外す名前に `BASH_COMPAT` を足す。`test_inherited_shell_options_add_no_exports` に、両方の起動へ `BASHOPTS=compat44` を渡す比較を足し、直す前の c3c で落ちることを確かめた。新しい試験 `test_parent_exports_of_startup_names_follow_allexport` で、親が自分で export した `HISTSIZE`・`HISTFILESIZE`・`IGNOREEOF` が、普段の起動では子に渡り、allexport を受け継いだ起動では渡らず、ほかの名前の親の export は渡ることを確かめる（`if` を外して無条件に外す変異と、`export -n` を消す変異で落ちる）。
- **試験**（PR 後の確認限定巡 2 で足した）: `test_parent_exports_of_startup_names_follow_allexport` で、名前の有無だけでなく、偽の podman の呼び出しごとの値を比べる（普段の起動では `123`・`234`・`34`・`kept`、allexport を受け継いだ起動では 3 つの名前が無く `kept` は残る）。偽の podman が値を記録する変数に `HISTSIZE`・`HISTFILESIZE`・`IGNOREEOF`・`C3C_TEST_PARENT_EXPORT` を足す。`set +a` の後で `HISTSIZE=999` か `C3C_TEST_PARENT_EXPORT=other` を代入する変異で、直した試験は落ち、直す前の試験は通ることを確かめた。
- **c3c**: `choose_main_run_name()` の末尾の `export -n MAIN_RUN_CONTAINER_NAME` とその注記（#282 の PR 後のレビューで足した、allexport の下で export が付き直るのを外すもの）は、冒頭で allexport を切ると要らなくなるので消す（計画者の判断）。冒頭の `MAIN_RUN_CONTAINER_NAME=""` と `export -n MAIN_RUN_CONTAINER_NAME` は、環境から同じ名前の変数を受け取ったときのために残す。
- **docs/development-invariants.md**: #282 の項の「その直後にもう一度 export を外す（…）」を外し、冒頭で allexport を切って `SHELLOPTS` の export を外すことを不変条件として書く（置く節は計画で決める）。
- **試験**: `tests/test_c3c_launch.py` の偽の podman が記録する変数に `name` と `SHELLOPTS` を足す。`MainRunNameTests.test_inherited_allexport_does_not_export_name` で、本起動の run と後始末（ps・stop）のどの呼び出しにも `MAIN_RUN_CONTAINER_NAME`・`name`・`SHELLOPTS` が無いことを確かめる。先に試験を直して、直す前の c3c で失敗することを確かめてから c3c を直す。

## 区分

境界の見込み（計画者の判断）。c3c 本体が子に渡す環境を変え、`docs/development-invariants.md` の不変条件を変えるため。計画・実装完了時（PR 前）・PR 後の二重レビューを行う。

## 実装者に任せること

- 注記の文面。
- 試験の名前と、確かめる変数の並べ方。
