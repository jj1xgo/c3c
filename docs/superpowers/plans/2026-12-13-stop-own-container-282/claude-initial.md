### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

**C1. 端末を閉じた後は INFO の書き込みが失敗し、`set -e` のせいで `podman stop` と身元情報の後始末がどちらも飛ぶ**（Task 2 Step 4 の `stop_own_main_container()`「1 行なら INFO を出して `podman stop`」）
- 問題:
  - `c3c` は `set -euo pipefail` で動いています（`c3c:7`）。EXIT の trap から呼ぶ関数の中でも errexit は効きます。
  - ssh のウィンドウを閉じると sshd が pty の master を閉じ、slave は hang up の状態になります。そこへ `echo … >&2` で書くと EIO で rc 1 になります。
  - INFO を先に出す順だと、コンテナが残っている回（目的そのものの場面）で echo が失敗し、shell が trap の中で終わります。`podman stop` は走らず、続く `cleanup_launch_identity` も走らないので、#281 の身元情報のファイルも残ります。
  - WARNING の道でも、身元情報の後始末が同じように飛びます。
  - stderr がパイプで、読む側が先に死んだ場合（`c3c dir 2>&1 | tee …` など）は、EIO ではなく SIGPIPE で launcher が死にます。後始末は PIPE を無視にしていません。
- 今の検証では見つかりません。
  - 単体の試験は stderr がパイプのままです。
  - Task 3 Step 1 は「master は開いたままにする」と書いています。
  - 当たるのは Task 3 Step 5（承認者の手動の受入）だけです。
- 直し方:
  - `podman stop` を先に走らせ、INFO・WARNING はその後に出す。
  - 後始末の中の出力は、すべて失敗を握る（`{ echo …; } 2>/dev/null || :` など）。
  - 不変条件の文書に「後始末の出力の失敗で後始末を止めない」を足す。
  - 試験を 2 つ足す。
    - 単体: stderr を pty の slave にし、本起動の間に試験が master を閉じる。偽の podman の run は、印のファイルを書いてから待つ形にします。そのうえで、stop が 1 回呼ばれ、身元情報のファイルが残らないことを確かめる。
    - Task 3 の e2e: 手で信号を送る代わりに master を閉じる回を足す。
- 根拠: 推測です（実行できません）。ただ、`c3c:7` の `set -euo pipefail` と、計画が書く出力の順は確認済みです。pty の hang up 後の EIO と、bash の echo が書き込みに失敗すると rc 1 を返すことは、一般的な挙動からの推測です。

#### Important（直すべき）

**I1. e2e の 1 発目が launcher だけに届き、競合が再現しない見込み**（Task 3 Step 1「launcher の PID（前面のジョブのプロセスグループ）へ `os.kill(pid, SIGHUP)`」）
- 問題:
  - `os.kill` に正の pid を渡すと、その 1 プロセスにしか届きません。
  - 設計は、1 発目を `podman run` が `crun kill` で転送し、2 発目がその `crun kill` を殺す、という筋です（設計の「目的と理由」）。1 発目が `podman run` に届かなければ、殺される転送役ができません。
  - そうなると Step 2（main の c3c で 3 回とも残る）が赤になりません。
  - また、master を開いたままなので、C1 の hang up の条件も再現しません。
- 直し方:
  - 2 発とも `os.killpg(pgid, SIGHUP)` にする。
  - 加えて、master を閉じてカーネルと `bash -i` に送らせる回を足す。
- 根拠: 推測（設計の文と計画の文の照合による）。

**I2. 後始末の試験が、`cleanup_main_run()` の先頭の `trap ''` を確かめていない。偽の stop の「死んでいない」の記録も判定に使えない**（Task 2 Step 1 の `stop_sends_hup` と Step 2 の `test_stop_survives_group_hup`）
- 問題:
  - `signal_parent` HUP の形では、HUP の trap がすでに `trap "" HUP INT TERM` にしています（`c3c:2443`）。そのため `cleanup_main_run` の先頭の無視が無くても試験は通ります。
  - 偽の podman は、記録を分岐の前の先頭で書きます（`tests/test_c3c_launch.py:54-68`）。「送ってから記録する」を今の構造のまま足すと、死んでも記録が残ります。
- 直し方:
  - 生き残った印は、kill の後に別のファイル（または state）へ書くと明記する。
  - 信号なしでふつうに終わる回の変種を足す（`left_by_run`、`stop_sends_hup`、`signal_parent` なし）。期待は、終了コードが `run_rc`、stop の記録の SIGHUP が無視、`launch_files()` が空。
  - 手本は既存の `test_identity_removed_when_signal_arrives_during_cleanup`（`tests/test_c3c_launch.py:1826-`。偽の `rm` が `kill -s <sig> 0` を送る形）。
- 根拠: 確認済み（コードを読んで）。

**I3. 推奨実装が Codex なのに、`/goal` の文面と sandbox・ネットワークの条件が無い**（計画の末尾「推奨実装」）
- 問題: グローバル指示「モデルと実装者の使い分け」は、「Codex なら、`/goal` に渡す文面と、実行に必要な sandbox モードとネットワークを計画に含める」と定めています。Task 3 はホストの podman・pty・ssh を使うので、read-only や workspace-write の sandbox では進められない見込みです。
- 直し方: `/goal` の文面と、必要な sandbox モード（ホストの podman を触れること）とネットワークの要否を足す。代案の host の Claude（Opus）を選んだ場合は不要、とも書く。
- 根拠: 確認済み（`~/.agents/AGENTS.md`）。

**I4. `ps` と `stop` の間にコンテナが消えると、偽の WARNING「止められません」が出る**（Task 2 Step 4 の stop が失敗したときの扱い）
- 反例:
  - 競合が起きない、ふつうの端末の閉じ方を考えます。前面の `podman compose`（python）は 1 発目の HUP で先に死ぬ見込みで、その時点ではまだ `podman run` か conmon の cleanup が `--rm` の削除をしている途中です。
  - launcher の後始末の `podman ps -a` は、その途中のコンテナを拾います。続く `podman stop` の時点では消えていて `no such container` で失敗し、「`podman stop <名前>` で止めてください」という誤った WARNING が出ます。
  - INFO「残っていたので止めます」も、実際には残っていない回に出ます。TERM や INT で端末が生きているときは、利用者に見えます。
- 直し方:
  - stop が失敗したら `podman ps` で見直し、無ければ WARNING を出さない。または `podman stop --ignore` を使う。
  - 試験を足す（`stop_rc` 125 の後の ps が空のときは WARNING が無い）。
  - Task 3 に、競合しない間隔（例: 50ms）の回を足し、出力を確かめる。
- 根拠: 推測（podman と podman-compose の終わり方は実測していません）。

**I5. Task 1 Step 2 の Expected「4 件とも FAIL」が誤り**
- 問題: `test_preflight_gets_no_name` は実装前でも PASS します。今の検査用 run は `run --rm -T claude-auth-workspace` で、`--name` がありません（`c3c:1288`）。計画どおりに進める実装者は、ここで食い違いに当たって止まります。
- 直し方: Expected を「`test_preflight_gets_no_name` 以外の 3 件が FAIL」にする（または、その試験に本起動の `--name` の確認を足して FAIL にする）。
- 根拠: 確認済み。

#### Minor（直せばよい）

**M1. ほかの偽の podman が新しい `ps` を知らない**（Task 2 の Files）
- `tests/test_launch_preflight.py:141` の偽の podman は、どの `ps` にも `[]` を返します。Task 2 の後は、このファイルと、その `LaunchCase` を使う `tests/test_claude_project_launch.py` の本起動が、すべて「形の違う出力」の WARNING の道を黙って通ります。
- stderr の WARNING の有無を見る試験は grep で見つからなかったので、落ちはしない見込みです。ただ、それらの試験は異常の道を通るようになります。
- 直し方: Files に足し、`{{.ID}}` の形式のときは空を返すようにする。
- `test-build.sh:779` のダミーと `BASH_PODMAN` は空の出力なので、問題ありません。
- 根拠: 確認済み。

**M2. 計画が「既存」と呼ぶ道具は、`LaunchCase` には無い**（Task 2 Step 2 の「既存の `launch_files()`」「既存の `withheld` の形」）
- 問題: `launch_files()` と `assert_withheld()` は `LaunchIdentityTests` のメソッドです（`tests/test_c3c_launch.py:1504`、`:1522`）。`withheld` の形は `test_launcher_waits_for_main_run_on_signal` の中の局所的な辞書です（`:1810`）。`StopOwnContainerTests(LaunchCase)` からは呼べません。
- 直し方:
  - 補助を `LaunchCase` か mixin へ移すと明記する。
  - `LaunchIdentityTests` を継ぐと、その試験が全部もう一度走るので避ける、と書く。
  - 渡さない起動の作り方（`EXTRA_MOUNT={home}/.local/state` を `.c3c/env` に書く）を具体的に書く。
- 根拠: 確認済み。

**M3. 偽の `ps` が辞書の完全一致で、podman の正規表現の絞り込みを真似ていない**
- `test_other_launch_container_is_not_stopped` は、前方一致の誤った実装でも通ります。誤りを止めるのは `test_ps_filter_is_exact_name`（引数の固定）だけです。
- 直し方: 偽の podman に `{名前: ID}` を持たせ、`--filter name=<re>` を `re.search` で当てる。
- 根拠: 確認済み（計画の文から）。

**M4. README の更新の漏れ**
- 「変更後の確認」節（`README.md:859-`）に、#282 の確認の項（`--launcher-only` の該当 class と、実機で端末を閉じる確認）がありません。
- `README.md:688` の「launcher は…本起動のコマンドが終わるのを待ってから…終わる」に、残ったコンテナを止める時間（最大で `podman stop` の待ち時間）が足されることが反映されません。
- root `AGENTS.md` の「挙動を変えたら README.md の該当節も同じコミットで更新」に当たります。
- 根拠: 確認済み。

**M5. `podman ps` に時間の上限が無い**
- 設計の「避けること」は「launcher がいつまでも終わらないこと」です。上限を決めているのは `podman stop` の時間だけで、その前の `ps` は podman のロックの待ちで止まりえます。
- 直し方: `timeout` を付けるか、付けない理由を不変条件の文書に書く。
- 根拠: 推測。

**M6. シェル環境から `MAIN_RUN_CONTAINER_NAME` が export 付きで来ると、export のまま compose に渡る**
- 冒頭の `MAIN_RUN_CONTAINER_NAME=""` は export の属性を外しません。今の `compose.yml` はこの変数を使わないので害はありませんが、「環境から決められない」の意図に合わせるなら、`unset` してから代入するか `export -n` にします。
- 根拠: 推測（bash の一般的な挙動）。

**M7. Task 4 Step 5 をだれが行うかが不明**
- マージは、PR 後のレビューを担う別のセッションが行います（Step 4）。「マージの後」の SemVer の提案と、worktree とブランチの片付けを、どのセッションが行うのか（handover に書くのか）を明記してください。

**M8. Task 1 の commit の前に `--launcher-only` を回さない**
- `--name` が入ると、`test_launch_preflight.py`・`test_c3c_config.py`・`test_claude_project_launch.py` の本起動の引数も変わります。`run --rm claude-auth-workspace` の並びに頼る検査は grep で見つかりませんでしたが、Task 1 Step 4 で `./test-build.sh --launcher-only` も回すほうが確かです。

#### 問題なしと確認したもの

- **REQUIRED SUB-SKILL の指定**: 次の 6 つが「計画に書く場面」の列と合っています。worktree は作成済みなので、using-git-worktrees は不要です。外部の CLI のレビュアーの起動に dispatching-parallel-agents は当たらないので、漏れも誤指定もありません。
  - 先頭の `For agentic workers`
  - Global Constraints の test-driven-development
  - Task 3 の systematic-debugging（想定外の結果をその場で調べる）
  - Task 4 Step 1・4 の verification-before-completion
  - Task 4 Step 3 の receiving-code-review
  - Task 4 Step 4 の finishing-a-development-branch
- **区分**: 境界とした理由（確認なしのセッションが残るかという振る舞いと、信号の扱い）は、グローバル指示の基準と設計の暫定の判定に合っています。
- **推奨実装**: 判定順 4（Codex）に「Codex は専らレビュアー」と、host の Claude（Opus）の代案を添える形は、`.claude/AGENTS.md` の「判定順の 4・5 で Codex になるとき」どおりです（欠けている点は I3）。
- **`PROJECT_NAME` を正規表現に入れること**: `compute_project_name()`（`c3c:473-483`）が `[a-z0-9_-]` だけにそろえるので、`^…$` の中で特別な意味を持つ文字は入りません。
- **EXIT の trap が 1 つだけであること**: `prepare_launch_identity()` が掛けるもの（`c3c:2446`）だけで、`choose_main_run_name` をその前に置いても、ファイルを作る前に止まる道は後始末が要りません。
- **既存の試験で使える形**: `signal_parent`・`run_rc` の値と終了コード（`SIGNAL_EXIT`）は実在し、計画の期待（0・3・129・143・1）と合っています。

### 判定
**修正後に渡せる。** 方式と範囲は設計どおりで、タスクの切り方も妥当です。ただ C1 が成り立つと、目的の場面（ウィンドウを閉じた回）でだけ止められず、#281 の後始末も壊れます。そのため C1 と I1〜I5 を直してから渡すのがよいです。

### 見なかったこと
- コマンドは一切実行していません（`./lint.sh`、unittest、`test-build.sh`、podman）。計画の検証コマンドは読んで照合しただけです（食い違いは I5）。
- Issue #282 のコメントと上流の podman#30499 は読んでいません。ここで実測した間隔や、`os.kill` を使う意図があったかは確かめていません。
- 次の podman と podman-compose の実際の挙動は確かめていません。
  - `ps --filter name=` が正規表現として働くか。
  - 消えたコンテナに `stop` したときの rc。
  - SIGHUP を無視にしたまま起動した podman（Go）が、無視を保つか。
  - podman-compose の python が HUP で先に死ぬか。
  - `run --name` が効くこと（既決事項として扱いました）。
- `tests/test_c3c_config.py`・`tests/test_claude_project_launch.py`・`tests/test_legacy_state.py` は grep で見ただけで、全文は読んでいません。
- `SECURITY-CLAIMS.md` は読んでいません（#282 で直す要があるかは見ていません）。
- `docs/development-invariants.md` は #281 の項（46 行）とその周りしか読んでいません。
