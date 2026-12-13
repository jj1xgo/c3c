前回の N1・N2・Minor 2 件はすべて直っていました。今回変えた箇所からは Important を 1 件（N3）挙げます。

### 直った項目

- **N1（`timeout` が受け継いだ HUP の無視を子へ残すかが、coreutils の版で変わる）: 直った。**
  - Global Constraints の 25 行で、版の挙動に頼らない形にしました。根拠は、`timeout`（`--foreground` なし）が別のプロセスグループを作るので、端末の 2 発目が後始末の `podman` に届かないことです。
  - 偽の stop が SIGHUP を送る先は launcher のグループだけになりました（97 行）。
  - `test_stop_survives_group_hup` は、stop の記録の SIGHUP の扱いを合否に使わなくなりました（109 行）。
  - 不変条件の文書にも、同じ根拠が書かれます（119 行）。
- **N2（pty を制御端末にすると、終了コードが 129 になる）: 直った。**
  - `test_cleanup_survives_closed_stderr` の (a) は、`start_new_session=True` だけにして `TIOCSCTTY` をしない形になりました（111 行）。HUP と EIO が重なる場面は Task 3 の `close` モードに任せる、とも書いてあります。
- **Minor 1（README の上限の秒数）: 直った。** 89 行が「最長およそ 2 分」になり、内訳（初めの `ps`、`stop`、確かめ直しの `ps` の上限と猶予の和）も書いてあります。
- **Minor 2（偽の podman が記録する環境のキー）: 直った。** 66 行で、`record` の `env` に `MAIN_RUN_CONTAINER_NAME` を足すことが明記されました。

### 今回変えた箇所の確認

- **Task 0 の新設（実装の前に赤を取る）:** 問題なし（N3 を除く）。赤が取れるまで Task 1 に進まない、と書いてあります。`/goal` の文面も Task 0 からになっています（164 行）。
- **Task 1 の起動の前の名前の確かめと `test_existing_name_stops_before_run`:** 問題なし。
  - 確かめの `ps` が増えても、ほかの偽の podman は困りません。`tests/test_launch_preflight.py` は Task 1 で直します。`BASH_PODMAN`・`test-build.sh` のダミー・`ENV_TESTROOT` のダミーは、どれも空の出力を返します。
  - EXIT の trap を掛ける前の処理なので、失敗しても `exit 1` で後始末は要りません。
  - Step 2 の Expected（1 件 PASS、4 件 FAIL）は、試験の中身と合っています。
- **`tr -c` による NUL の扱い:** 問題なし。`pipefail` の下なので、パイプの rc は podman か `timeout` のものになります。想定外のバイトは `?` になり、形の検査で落ちます。
- **`LaunchFilesMixin` への `identity_dir()` の移動:** 問題なし。使うのは `LaunchCase` にある `state_dir` と `project_name()` だけです。
- **pty を 1 つのスレッドの `select` で読んで閉じる形:** 問題なし（単体の試験の (a) と e2e の両方）。
- **`ps_fault_after_run`・`timeout_rc_for`:** 問題なし。
  - 起動の前の確かめを通してから、後始末だけに失敗を当てる形になっています。
  - `test_other_launch_container_is_not_stopped` の `<名前>x` は、`name=^<名前>$` には当たりません。そのため、起動の前の確かめでは止まりません。

### 新しい指摘

**N3（Important、推測）: e2e の「名前付きの `podman run` が 1 つある」という確かめが、rootless の podman ではいつも合わず、Task 0 で止まりうる**（Task 3 Step 1 の 139 行。Task 0 もこの道具を使う）

- 問題:
  - 私の記憶では、rootless の podman は user namespace に入るために自分を同じ引数で起動し直します。元のプロセスは残って子を待ち、信号を子へ渡します（`pkg/rootless` の `waitAndProxySignalsToChild`）。
  - そうだとすると、前面のグループの中に、同じ `--name` を持つ `podman run` が 2 つ並びます。
  - 「1 つあること」をちょうど 1 つと読んで実装すると、Task 0 の赤の段階から毎回「合わない」で終わり、信号を送れません。
- 直し方:
  - 条件を「同じ名前を引数に持つ `podman run` が 1 つ以上あり、どれもそのグループにいる」に変える。
  - 0 のときだけ失敗にする。
- 根拠: 推測です（podman のソースは今回読んでいません。実機でも確かめていません）。Task 0 には systematic-debugging が付いているので、間違った結果は出さず、手戻りで済みます。それでも、計画の文を 1 語直せば避けられます。

### 判定
**修正後に渡せる。** 前回の Important と Minor はすべて直っています。新しい Critical はありません。N3 の「1 つ」を「1 つ以上」に直せば、実装に渡せます。
