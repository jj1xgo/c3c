### 確認

前回の Critical・Important がそれぞれ解消したかを、直した計画の箇所で確かめました。

| 前回 | 記録の番号 | 判定 | 根拠の箇所 |
| --- | --- | --- | --- |
| C1（端末を閉じた後の出力の失敗で、`set -e` により後始末が止まる） | C1 | 解消（ただし試験の書き方に新しい指摘 N2） | Global Constraints の 23・24 行（`trap '' HUP INT TERM PIPE`、出力に `|| :`、止める処理を先にして出力を後に）。Task 2 Step 4 の 106〜107 行（INFO を「止めました」にして stop の後に出す、`cleanup_launch_identity()` の WARNING にも `|| :`）。Task 2 Step 2 の `test_cleanup_survives_closed_stderr`（pty とパイプの 2 形）。Task 3 の `close` モード |
| I1（e2e の 1 発目が launcher だけに届く） | I1 | 解消 | Task 3 Step 1 の 129 行（2 発とも前面のグループへ `os.killpg`、`close` モード）。Step 3 の INFO で、launcher が止めたことを確かめる |
| I2（偽の stop の記録が「死んでいない」を示さず、後始末の先頭の無視も確かめていない） | I7 | 解消（ただし `timeout` が入ったことで新しい指摘 N1） | Task 2 Step 1 の 87 行（送った後に `stop_survived` を save する）。Step 2 の `test_stop_survives_group_hup`（ふつうに終わる回 `run_rc` 0 も足した） |
| I3（`/goal` の文面と sandbox・ネットワークの条件が無い） | I6 | 解消 | 「Codex が実装する場合」の節（`/goal` の文面、`danger-full-access`、ネットワークが要ること）。Task 4 Step 2 の実装者ごとの分岐 |
| I4（`ps` と `stop` の間にコンテナが消えると偽の WARNING） | I8 | 解消 | Task 2 Step 4 の 106 行（stop が失敗したら `ps` で確かめ直し、空なら何も出さない）。`test_vanished_before_stop_is_silent` |
| I5（Task 1 Step 2 の Expected） | I3 | 解消 | Task 1 Step 2 の 59 行（`test_preflight_gets_no_name` だけ PASS）。走らせ方は 15 行の `discover -s tests -k` |

採らなかった指摘の理由について:
- **Codex I2（名前の衝突）: 異論なし。** 乱数は 64 ビットで、偶然重なることは実際には起きません。わざと同じ名前のコンテナを先に作れるのは同じユーザーだけで、その人はもともとそのコンテナを止められます。境界をまたがないので、理由は妥当です。
- **Codex M1（NUL）: 異論なし。** 取り出す ID は、自分の名前で完全一致に絞り込んだ結果です。形の検査も 64 桁の 16 進にしているので、止める相手は変わりません。

### 新しい指摘

**N1（Important、推測）: 後始末の試験と不変条件が、`timeout` が受け継いだ HUP の無視を守ることを前提にしている。確かめたのはホストの版だけ**（23・25 行、Task 2 Step 1 の 87 行、`test_stop_survives_group_hup`）
- 問題:
  - 私の記憶では、GNU coreutils の `timeout` は fork の前に SIGHUP・SIGINT・SIGTERM などへ自分の handler を掛けます（`install_cleanup()`）。そうだとすると、次の 2 つが起きます。
    - exec した子（`podman stop`）の SIGHUP は、無視ではなく既定の扱いに戻る。
    - `timeout` が HUP を受けると、子に TERM を送る。
  - 計画は「2026-12-13 にホストで確かめた」と書いています。ホストの coreutils がこの点で新しい挙動なら、ホストでは成り立ちます。ただ、CI（`.github/workflows/ci.yml` の `runs-on: ubuntu-24.04`）の coreutils の版で同じかは確かめていません。
  - 違う場合、偽の stop が自分のグループ（`timeout` を含む）へ送る HUP で、`timeout` が stop に TERM を送ります。すると `stop_survived` が書かれず、「stop の記録の SIGHUP が無視」も偽になり、CI だけで赤になります。
  - 実際の端末の閉じ方では、`timeout` は自分のプロセスグループにいて前面のグループではないので、2 発目は届きません。製品の挙動への害は小さいと見ています。問題は、試験と不変条件の文（「`timeout` は受け継いだ HUP の無視を守る」）が版に依存することです。
- 直し方:
  - 計画に、確かめた coreutils の版を書く。
  - CI の版でも、`timeout` の下の子の SIGHUP の扱いを確かめる Step を足す（たとえば Task 2 Step 5 の後に、PR の CI の結果で確かめると明記する）。
  - 版で違うなら、どちらかにする。
    - 偽の stop が送る先を launcher のグループだけにし、`timeout` のグループで守られることは不変条件の根拠として別に書く。
    - `timeout` の HUP の扱いに依存しない形にする（例: `timeout` の中で `trap '' HUP` してから exec する薄い包み）。

**N2（Important、確認済みの読みにもとづく）: `test_cleanup_survives_closed_stderr` の (a) で、pty を launcher の制御端末にすると、期待の終了コード 0 と食い違う**（Task 2 Step 2 の 101 行）
- 問題:
  - 既存の `run_entry(tty=True)` は `os.setsid()` と `TIOCSCTTY` で pty を制御端末にします（`tests/test_c3c_launch.py:335-337`）。
  - この形を流用すると、master を閉じた時点でカーネルがセッションのリーダー（launcher）に SIGHUP を送ります。launcher は HUP の道に入り、終了コードは 129 になり、計画の「終了コード 0」と食い違います。
  - 制御端末にしない形（`start_new_session=True` だけで、slave を stdout・stderr に渡すだけ）なら、SIGHUP は来ず、書き込みが EIO になる場面だけを見られます。計画の意図はこちらと読めます。
- 直し方:
  - (a) は pty を制御端末にしない（`TIOCSCTTY` をしない）と明記する。
  - master を閉じるまでは、試験が master を読み続けるとも書く（launcher の前置きの出力で詰まらせないため）。
  - HUP の道と EIO が重なる場面は Task 3 の `close` モードが見る、と書き分ける。

参考（Minor。今回の範囲の外として扱ってかまいません）:
- 79 行の README の「最長およそ 1 分半」は、上限を足すと約 115 秒になります（`ps` 35 + `stop` 45 + 確かめ直しの `ps` 35）。
- `test_env_cannot_set_name` が見る「偽の podman が受け取った環境」は、偽の podman が記録する環境のキーの一覧（`tests/test_c3c_launch.py:55-57`）に `MAIN_RUN_CONTAINER_NAME` を足さないと見られません。

### 判定
**修正後に渡せる。** 前回の Critical・Important はすべて計画の上で解消しています。新しく入った `timeout` の前提（N1）と、pty の試験の形（N2）を明記すれば、実装に渡せます。
