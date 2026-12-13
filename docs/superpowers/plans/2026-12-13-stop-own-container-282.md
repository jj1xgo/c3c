# 端末を閉じたときに残る本起動のコンテナを launcher が止める（#282）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 本起動を始めた launcher が終わるとき、その launcher が始めた本起動のコンテナがまだあれば止める（podman の信号の転送の競合への安全網）。

**Architecture:** 本起動の直前に、起動ごとに一意のコンテナ名を決めて `podman compose … run --rm --name <名前>` に渡す。launcher の既存の EXIT の trap（`prepare_launch_identity()` が掛ける唯一のもの）から呼ぶ後始末を `cleanup_main_run()` にまとめる。その中で、名前が完全一致するコンテナがあれば ID で `podman stop` してから、今の身元情報の後始末を行う。後始末は信号（HUP・INT・TERM・PIPE）を無視にし、出力の失敗では止まらない。

**Tech Stack:** bash（`c3c`）、Python unittest（`tests/test_c3c_launch.py`・`tests/test_launch_preflight.py` の偽の podman）、coreutils `timeout`、podman 5.8.10・podman-compose 1.6.0（実機）。

**Spec:** `docs/superpowers/specs/2026-12-13-stop-own-container-282-design.md`（worktree のブランチ `stop-own-container-282` の 9c0651f。jj1xgo が 2026-12-13 に承認）

**作業場所:** 普段の checkout の隣の worktree `c3c-wt-stop-own-container-282`（ブランチ `stop-own-container-282`、origin/main 14115ac から作成済み。以下 `<worktree>`）。普段の checkout（以下 `<checkout>`）は main のまま触らない（保守者の環境では、ほかのプロジェクトの起動にも `<checkout>/c3c` を使う）。この計画ファイルは承認の後、`docs/superpowers/plans/2026-12-13-stop-own-container-282.md` に写して commit する。

**単体試験の走らせ方（全 Task 共通）:** repo の root で `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル名>' -k <クラス名> -v`（`test-build.sh` と同じ `discover -s tests`。`-k` でクラスを選ぶ。2026-12-13 に `-k LaunchIdentityTests` で 29 件を選べることを確かめた）。

## Global Constraints

- コードを変える計画なので、Task 1 の前に **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development を読み込む。
- `c3c` を変える前に `docs/development-invariants.md` の起動の身元情報（#281）の項を読む（root `AGENTS.md`）。
- launcher の終了コードを変えない（本 run のもの。HUP 129・TERM 143・INT 1 も今のまま）。後始末の関数は常に rc 0。
- EXIT の trap を新しく掛けない・外さない（`prepare_launch_identity()` の `trap '…' EXIT` の中身を `cleanup_main_run` に替えるだけ）。
- 後始末は先頭で `trap '' HUP INT TERM PIPE` にしてから外部コマンドを走らせる（launcher 自身が後始末の途中の 2 発目の SIGHUP で死なない。読み手のいない stderr への書き込みで SIGPIPE で死なない）。本起動の前に HUP を無視にしない。
- 後始末の中で stderr へ書く行は、すべて `|| :` を付ける（端末を閉じた後の書き込みは EIO で失敗し、`set -e` の下では後始末がそこで終わり、終了コードも 1 に変わる。2026-12-13 にホストの bash で、pty の master を閉じた場合と読み手が先に閉じたパイプの場合の両方で再現し、`trap '' … PIPE` と `|| :` で後始末が最後まで進み終了コード 129 が保たれることを確かめた）。止める処理を先に、出力を後にする。
- 後始末の `podman` の呼び出しは `timeout` で上限を付ける（`timeout -k 5 30 podman ps …`、`timeout -k 5 40 podman stop --time 10 -- <ID>`）。`timeout`（`--foreground` を付けない）は自分のプロセスグループを作るので、後始末の `podman` は launcher の前面のグループの外で走り、端末を閉じた 2 発目（前面のジョブのグループ宛て）は届かない。`timeout` が受け継いだ HUP の無視を子へ残すかは coreutils の版に頼らない（ホストの 9.12 では残ったが、CI の ubuntu-24.04 は 9.4 系で確かめていない）。
- ほかのセッション（同じプロジェクトを含む）のコンテナを止めない。止めるのは、この launcher が決めた名前に完全一致するコンテナだけ。
- 新しい変数は冒頭で無条件に空にし（`export -n` も付け、環境から export 付きで来ても子へ渡さない）、`ENV_FILE_ALLOWED_KEYS` に加えない（環境・`.c3c/env` から決められない）。決めた後は `readonly`。
- 検査用コンテナ（`run_claude_project_preflight()`）と `--check`・`--clean` には名前を付けない・止める処理を走らせない。
- 編集のたびに `./lint.sh`（終了コード 0・警告ゼロ。CI と版が違う WARNING は root `AGENTS.md` の例外どおり版を書く）。
- 文書は日本語（README「表記」）。公開の文書にホストの絶対パスを書かない。

## Review Focus

1. **端末を閉じた後の後始末:** stderr が切れた端末（EIO）か読み手のいないパイプ（SIGPIPE）でも、stop と身元情報の削除が最後まで進み、終了コードが変わらない。→ Task 2 の `test_cleanup_survives_closed_stderr`。
2. **2 発目の SIGHUP が後始末の途中に当たる:** launcher のグループへの SIGHUP で、後始末の launcher も `podman stop` も死なない。→ Task 2 の `test_stop_survives_group_hup`（信号で終わる回とふつうに終わる回）。
3. **同じプロジェクトで並ぶ別のセッション:** 名前の前半（`<PROJECT_NAME>_claude-auth-workspace_`）が同じでも、別の起動のコンテナを止めない。→ Task 2 の `test_other_launch_container_is_not_stopped` と Task 3 の Step 4。
4. **`podman ps` の失敗・形の違う出力・時間切れ、`ps` と `stop` の間にコンテナが消える:** 止めないか、誤った WARNING を出さず、終了コードを変えない。→ Task 2 の `test_ps_failure_or_bad_output_warns_without_stop`・`test_podman_calls_are_time_limited`・`test_vanished_before_stop_is_silent`。
5. **`/exit` でふつうに終わる:** コンテナはもう無いので stop を呼ばず、出力も今と同じ（INFO も出ない）。→ Task 2 の `test_normal_exit_does_not_stop`。

---

### Task 0: 実機の赤を取る（実装の前、ホスト）

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（想定外の結果が出たら、その場で原因を調べる）

- [ ] **Step 1:** Task 3 Step 1 の道具 `e2e282.py` を作る（中身は Task 3 Step 1 のとおり。c3c のファイルは変えない）。
- [ ] **Step 2: 赤を確かめる（main の c3c）**
  Run: `python3 -I e2e282.py <checkout>/c3c <e2e-proj> signal 0.5` を 3 回（順に。前の回が片付いてから次）。
  Expected: 3 回のうち少なくとも 2 回は残る（素の podman の 0.5ms は 3/3 残った）。残らなければ止まって原因を調べる（c3c の層で間がずれる等）。赤が取れるまで Task 1 に進まない。

### Task 1: 本起動に起動ごとに一意のコンテナ名を付ける

**Files:**
- Modify: `c3c`（冒頭の変数の初期化、`run_main_compose()`、本起動の直前〈`prepare_launch_identity` の前〉）
- Test: `tests/test_c3c_launch.py`（新しい class `MainRunNameTests(LaunchCase)`。偽の podman の `ps … --format {{.ID}}` の分岐〈Task 2 Step 1 の形のうち `containers`・`ps_rc`・`ps_output` の部分〉をここで先に足す）
- Modify: `tests/test_launch_preflight.py`（その偽の podman の `ps` 分岐で、`--format` が `{{.ID}}` のときは空を出す。ほかは今どおり `[]`。起動の前の名前の確かめが、どの起動でも走るため）
- Modify: `docs/development-invariants.md`（起動の身元情報の項の後に「本起動のコンテナ名と後始末（#282）」の項を足す。Task 2 で後始末の分を足す）

**Interfaces:**
- Produces: 変数 `MAIN_RUN_CONTAINER_NAME`（`<PROJECT_NAME>_claude-auth-workspace_<16 桁の小文字 16 進>`、readonly）。関数 `choose_main_run_name()`（rc 0、失敗は ERROR を出して `exit 1`）。

- [ ] **Step 1: 失敗する試験を書く**（`MainRunNameTests`）
  - `test_main_run_gets_unique_name`: 通常起動の本起動（`main_runs()` の 1 件）の args に `--name` がちょうど 1 回あり、値が `re.fullmatch(re.escape(self.project_name()) + r'_claude-auth-workspace_[0-9a-f]{16}', v)`。`--name` は `run` の後・`--rm` の後・サービス名 `claude-auth-workspace` の前。2 回起動すると値が違う。
  - `test_preflight_gets_no_name`: `.claude` のあるプロジェクトで検査用コンテナ（`compose.preflight.yml` の run）の args に `--name` が無い（実装前も PASS する回帰の見張り）。
  - `test_name_generation_failure_stops_before_run`: PATH の先頭の偽の `od`（`exit 1`）で起動すると、終了コード 1、stderr に `ERROR: 本起動のコンテナ名を作れません` を含み、本起動の run が 0 件。
  - `test_env_cannot_set_name`: シェル環境（export 付き）と `.c3c/env` に `MAIN_RUN_CONTAINER_NAME=evil` を置いても、本起動の `--name` は上の形で、偽の podman が受け取った環境に `MAIN_RUN_CONTAINER_NAME` が無い（偽の podman が記録する環境のキーの一覧〈`record` の `env`〉に `MAIN_RUN_CONTAINER_NAME` を足す）。
  - `test_existing_name_stops_before_run`: PATH の先頭の偽の `od`（決まった 8 バイトの形 `' 01 23 45 67 89 ab cd ef'` を出す）で、`state['containers']` にその名前（`<PROJECT_NAME>_claude-auth-workspace_0123456789abcdef`）の ID を先に置くと、終了コード 1、stderr に `ERROR: 本起動のコンテナ名がすでに使われています` を含み、本起動の run が 0 件、`stop` が 0 回。`ps_rc` 125 のときも終了コード 1、`ERROR: 本起動のコンテナ名を確かめられません` を含み、本起動の run が 0 件。
- [ ] **Step 2: 試験を走らせて赤を確かめる**
  Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k MainRunNameTests -v`
  Expected: `test_preflight_gets_no_name` だけ PASS、ほかの 4 件は FAIL（`--name` が無い・終了コードが 1 でない・本起動が走る）。
- [ ] **Step 3: 実装する**
  - 冒頭（`BYPASS=0` などの並び）で `MAIN_RUN_CONTAINER_NAME=""` と無条件に空にし、`export -n MAIN_RUN_CONTAINER_NAME` を続ける。
  - `choose_main_run_name()`: `od -An -N8 -tx1 /dev/urandom` の出力から空白と改行を除き、`^[0-9a-f]{16}$` でなければ `ERROR: 本起動のコンテナ名を作れません（乱数を読めません）。起動を中止します。` を stderr に出して `exit 1`。通れば名前を `"${PROJECT_NAME}_claude-auth-workspace_${rand}"` にし、Task 2 の `stop_own_main_container()` と同じ形の `ps`（`timeout -k 5 30 podman ps -a --no-trunc --filter "name=^<名前>\$" --format '{{.ID}}'`、`tr -c '0-9a-f\n' '?'` を通す）で、その名前のコンテナがまだ無い（rc 0 で出力が空）ことを確かめる。あれば `ERROR: 本起動のコンテナ名がすでに使われています（<名前>）。起動を中止します。`、確かめられなければ `ERROR: 本起動のコンテナ名を確かめられません。起動を中止します。` で `exit 1`（名前の衝突で本起動が失敗したのに、後始末が先にあった別の起動のコンテナを止めることを防ぐ）。限界として不変条件の文書と README の #282 の項に書く: 同時に起動した 2 つがどちらも確かめを通り、しかも同じ 64 ビットの乱数を引いたとき（1 組あたり 2^-64）は、後から失敗した側の後始末が先の側のコンテナを止めうる。塞ぐには podman-compose が作ったコンテナの ID を launcher が受け取る手段が要り、1.6.0 には無い。通れば `MAIN_RUN_CONTAINER_NAME` に入れて `readonly`。
  - 末尾の本起動の並びを `choose_main_run_name` → `prepare_launch_identity` → `run_main_compose` にする（名前は EXIT の trap より前に決まる）。
  - `run_main_compose()` の `run --rm claude-auth-workspace` を `run --rm --name "$MAIN_RUN_CONTAINER_NAME" claude-auth-workspace` にする。上のコメントに #282（podman-compose 1.6.0 は `run -l` を受け付けてもコンテナに付けないので、印は名前にする）を 1 行足す。
  - 不変条件の文書に、名前の形・決める位置・環境から決められないこと・検査用コンテナに付けないことを書く。
- [ ] **Step 4: 試験を走らせて緑を確かめる**
  Run: Step 2 と同じ。Expected: 5 件 PASS。続けて `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py'` と `./test-build.sh --launcher-only` が全件 PASS（ほかのファイルの試験の本起動の引数も `--name` で変わるため）。
- [ ] **Step 5: `./lint.sh` を走らせる**（終了コード 0・警告ゼロ）
- [ ] **Step 6: commit**
  `git add c3c tests/test_c3c_launch.py tests/test_launch_preflight.py docs/development-invariants.md && git commit -m "feat: 本起動に起動ごとに一意のコンテナ名を付ける（#282）"`

### Task 2: launcher の後始末で、残った本起動のコンテナを止める

**Files:**
- Modify: `c3c`（`cleanup_main_run()` と `stop_own_main_container()` を足し、`prepare_launch_identity()` の `trap 'cleanup_launch_identity' EXIT` を `trap 'cleanup_main_run' EXIT` に替える。`cleanup_launch_identity()` の WARNING の行に `|| :` を足す）
- Modify: `tests/test_c3c_launch.py`（偽の podman に `stop` と `left_by_run` を足す。`launch_files()` と `identity_dir()` を mixin へ移す。新しい class `StopOwnContainerTests(LaunchCase, LaunchFilesMixin)`）
- Modify: `docs/development-invariants.md`（Task 1 の項に後始末の分を足し、起動の身元情報の項の「EXIT の trap の `cleanup_launch_identity()`」の記述を `cleanup_main_run()` から呼ぶ形に合わせる）
- Modify: `README.md`（「Podman 固有の注意」に #282 の項。「起動の身元情報」の、launcher が本起動を待ってから終わる文に、残ったコンテナを止める間〈最長およそ 2 分。初めの `ps`・`stop`・確かめ直しの `ps` の上限と猶予の和〉が足されることを書く。「変更後の確認」に #282 の確認〈`--launcher-only` の該当 class と、実機で端末を閉じる確認〉を足す）

**Interfaces:**
- Consumes: `MAIN_RUN_CONTAINER_NAME`（Task 1）。既存の `cleanup_launch_identity()`。
- Produces: `cleanup_main_run()`（EXIT の trap から呼ぶ。先頭で `trap '' HUP INT TERM PIPE`、`stop_own_main_container` → `cleanup_launch_identity` の順、rc 0）。`stop_own_main_container()`（rc 0）。試験の mixin `LaunchFilesMixin`（`launch_files()` と、それが呼ぶ `identity_dir()` を持つ。`LaunchIdentityTests` もこれを使う形に替える。`LaunchIdentityTests` を継がない〈その試験が全部もう一度走るため〉）。

- [ ] **Step 1: 偽の podman と試験の道具を広げる**
  - `tests/test_c3c_launch.py` の偽の podman の `ps` 分岐（`{{.ID}}` の部分は Task 1 で足した。ここで `run_started` の条件を足す）: args に `--format` の `{{.ID}}` があるときは、`state['ps_rc']`・`state['ps_output']` は `state['ps_fault_after_run']` が真なら本起動の run が始まった後〈`state['run_started']`〉の呼び出しにだけ当てる（起動の前の名前の確かめを通すため）。`state['ps_rc']` があればその rc で終わり、`state['ps_output']`（JSON の文字列。`\u0000` などを含めてよい）があれば、`sys.stdout.buffer.write(s.encode('latin-1'))` でバイト列として出す（state は `json.dumps()` で書くので bytes は置けない）。無ければ `--filter` の値 `name=<re>` の `<re>` で、`state['containers']`（`{名前: ID}`）の名前を `re.search` で当て、当たった ID を 1 行ずつ出す（podman の絞り込みの正規表現をまねる）。本起動の run の時点で `state['left_by_run']` が真なら、その run の `--name` の値 → `'cd' * 32` を `state['containers']` に入れて save する。ほかの `ps` は今どおり `[]`。
  - `stop` の分岐を足す: 記録（calls）に、SIGHUP の扱い（`signal.getsignal(signal.SIGHUP) == signal.SIG_IGN`）と、その時点で本起動の `C3C_LAUNCH_IDENTITY_FILE` がまだあるか（`state['identity_path']` を run の時点で保存しておき、`os.path.lexists` で見る）を足す。`state['stop_sends_hup']` が真なら、launcher のプロセスグループ（本起動の run の時点で自分の pgid〈launcher と同じグループ〉を `state['launcher_pgid']` に保存しておく）へ SIGHUP を送り（実際の 2 発目の宛先。stop 自身のグループへは送らない）、**送った後に** `state['stop_survived'] = True` を save する（自分が死ねば書かれない）。`state['stop_rc']` があればその rc で終わる。`state['stop_removes']` が真なら、終わる前に `state['containers']` からその ID を消す。
  - 本起動の run の始まりで `state['run_started'] = True` を save する。
  - `launch_files()` と `identity_dir()` を `LaunchIdentityTests` から mixin `LaunchFilesMixin` へ移し、`LaunchIdentityTests(LaunchCase, LaunchFilesMixin)` にする。身元情報を渡さない起動は、`.c3c/env` に `EXTRA_MOUNT={home}/.local/state` を書く形（`LaunchIdentityTests` の `test_launcher_waits_for_main_run_on_signal` の中の withheld の作り方）を使う。
- [ ] **Step 2: 失敗する試験を書く**（`StopOwnContainerTests`）
  - `test_left_container_is_stopped_once`: `left_by_run` で、`run_rc` 0・3、`signal_parent` HUP・TERM・INT のそれぞれで、`stop` がちょうど 1 回、引数が `['stop', '--time', '10', '--', 'cd' * 32]`。終了コードは 0・3・129・143・1。stderr に `INFO: 本起動のコンテナが残っていたので止めました（<名前>）。` が 1 行。
  - `test_ps_filter_is_exact_name`: `{{.ID}}` の `ps` の呼び出しが 2 回（起動の前の確かめと後始末）で、どちらも `['ps', '-a', '--no-trunc', '--filter', 'name=^<名前>$', '--format', '{{.ID}}']`。
  - `test_normal_exit_does_not_stop`: `left_by_run` なしの通常起動で、`stop` が 0 回、stderr に `本起動のコンテナ` を含む行が無い、終了コード 0。
  - `test_other_launch_container_is_not_stopped`: 偽の `od`（Task 1 の決まった形）で名前を前もって決めておき、`state['containers']` に、同じ `PROJECT_NAME` で乱数だけ違う名前と、本起動の名前を前方に含む長い名前（`<名前>x`）を置いても、`stop` が 0 回。
  - `test_ps_failure_or_bad_output_warns_without_stop`: `ps_fault_after_run` で、`ps_rc` 125、`ps_output` が `'xyz\n'`・`'cd' * 32 + '\n' + 'ef' * 32 + '\n'`（2 件）・`'cd' * 32`（改行なし）・`'cd' * 32 + '\n\n'`・`'cd' * 32 + '\n\u0000'`（NUL）のそれぞれで、`stop` が 0 回、stderr に `WARNING: 本起動のコンテナが残っていないかを確かめられません` で始まる行が 1 行（`podman ps` で確かめる案内を含む）、終了コードは本 run のもの。
  - `test_stop_failure_warns_and_keeps_exit_code`: `left_by_run` と `stop_rc` 125（`stop_removes` なし）で、stderr に `WARNING: 本起動のコンテナを止められません` で始まり `podman stop <名前>` を含む行が 1 行、終了コードは本 run のもの。
  - `test_vanished_before_stop_is_silent`: `left_by_run`・`stop_rc` 125・`stop_removes`（ps と stop の間に消えた形）で、WARNING も INFO も無く、確かめ直しの `ps` が 1 回増える、終了コードは本 run のもの。
  - `test_podman_calls_are_time_limited`: PATH の先頭の偽の `timeout`（自分の argv を記録して `exec "${@:4}"` 相当で続ける。`state['timeout_rc_for']` が `'ps'` か `'stop'` なら、その podman のサブコマンドのとき〈`ps` は本起動の run が始まった後だけ〉に、`state['timeout_rc']` で何も走らせずに終わる）で、`ps` と `stop` が `timeout -k 5 30` と `timeout -k 5 40` を通る。`left_by_run` で `timeout_rc` 124 を `ps` に当てた回と `stop` に当てた回（確かめ直しの `ps` はコンテナを返すので、止められない WARNING になる）のそれぞれで、WARNING が 1 行、身元情報のファイルが残らない、終了コードは本 run のもの。
  - `test_stop_survives_group_hup`: `left_by_run`・`stop_sends_hup` で、`signal_parent` HUP の回と、信号なしでふつうに終わる回（`run_rc` 0）のそれぞれで、`state['stop_survived']` が真、終了コードは 129 と 0、`launch_files()` が空（stop の記録の SIGHUP の扱いは記録だけで、合否に使わない）。
  - `test_stop_runs_before_identity_removal`: `left_by_run` で、`stop` の記録の「身元情報のファイルがまだある」が真。身元情報を渡さない起動でも `stop` は 1 回呼ばれる。
  - `test_cleanup_survives_closed_stderr`: `left_by_run` で、本起動の run が「始まった」印を state に書いてから、試験が置く `release` のファイルができるまで（上限 10 秒）待つ形（`state['run_wait_release']`）。(a) launcher の stdout・stderr を pty の slave にし（stdin は `/dev/null`。`start_new_session=True` だけで、既存の `run_entry(tty=True)` と違って `TIOCSCTTY` をせず、pty を制御端末にしない。制御端末にすると master を閉じたときにカーネルが SIGHUP を送り、終了コードが 129 になる。HUP と EIO が重なる場面は Task 3 の `close` モードが見る）、試験は 1 つのスレッドの `select` のループで master を読みながら run の始まりを待ち、読み取り待ちの無い状態で同じスレッドから master を閉じてから `release` を作る（別スレッドが `read()` で待っている間に閉じると、切断にならないことを Codex が Linux で再現した）。(b) stderr をパイプにし、試験は run の始まりを待って読み口を閉じてから `release` を作る。どちらも、`stop` が 1 回、`launch_files()` が空、終了コード 0（(b) が -13 でない）。
- [ ] **Step 3: 試験を走らせて赤を確かめる**
  Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k StopOwnContainerTests -v`
  Expected: `test_normal_exit_does_not_stop` と `test_other_launch_container_is_not_stopped` は PASS、ほかは FAIL（後始末が `ps`・`stop` を呼ばない）。
- [ ] **Step 4: 実装する**
  - `stop_own_main_container()`: `MAIN_RUN_CONTAINER_NAME` が空なら return 0。`timeout -k 5 30 podman ps -a --no-trunc --filter "name=^${MAIN_RUN_CONTAINER_NAME}\$" --format '{{.ID}}' </dev/null 2>/dev/null | LC_ALL=C tr -c '0-9a-f\n' '?'` の出力（`pipefail` の下なので rc は podman か `timeout` のもの。NUL などの想定外のバイトは `?` になり、形の検査で落ちる）を、Task 1 の確かめと共通の関数にして、`pin_run_image()` と同じく番兵で末尾の改行を残して取る。rc が 0 でないか、出力が空でも「改行 1 つで終わる `^[0-9a-f]{64}$` のちょうど 1 行」でもなければ `WARNING: 本起動のコンテナが残っていないかを確かめられません（<理由>）。\`podman ps -a --filter name=<名前>\` で確かめてください。`。空なら何もしない。1 行なら `timeout -k 5 40 podman stop --time 10 -- <ID> </dev/null >/dev/null 2>&1`。成功したら `INFO: 本起動のコンテナが残っていたので止めました（<名前>）。`。失敗したら同じ形の `ps` で確かめ直し、空なら何も出さない（消えた後）。空でなければ（確かめ直しの失敗を含む）`WARNING: 本起動のコンテナを止められません。\`podman stop <名前>\` で止めてください。`。stderr への行はすべて `|| :` を付ける。どの道も return 0。
  - `cleanup_main_run()`: 先頭で `trap '' HUP INT TERM PIPE`、`stop_own_main_container`、`cleanup_launch_identity`、`return 0`。`cleanup_launch_identity()` の先頭の `trap ''` は残し、その WARNING の echo に `|| :` を付ける。
  - `prepare_launch_identity()` の EXIT の trap を `cleanup_main_run` に替え、上のコメントの「EXIT の trap」の説明を合わせる。shellcheck の SC2329 の注記を `cleanup_main_run` にも付ける。
  - 不変条件の文書: 止めるのは完全一致の名前のコンテナだけ、ID で止める、ps の失敗・形の違い・時間切れでは止めない、身元情報のファイルを消す前に止める、後始末は HUP・INT・TERM・PIPE を無視してから外部コマンドを走らせる、後始末の出力は失敗を握る、`podman` は `timeout`（`--foreground` なし。別のプロセスグループで走り、端末の 2 発目が届かない）で上限を付ける、rc 0。
  - README「Podman 固有の注意」に 1 項: 端末を閉じると podman の信号の転送の競合（上流 podman-container-tools/podman#30499）で `podman run` が先に死に、コンテナが残ることがある。c3c の launcher は、終わるときに自分が起動した本起動のコンテナ（起動ごとの名前 `<PROJECT_NAME>_claude-auth-workspace_<乱数>`）が残っていれば `podman stop` で止める。限界: launcher が SIGKILL などで後始末なしに止まったとき、止めるのに失敗したとき（WARNING）、c3c を通さずに `podman compose` を使ったときは止まらない。端末を閉じた後は INFO・WARNING は読まれないので、気になるときは `podman ps` で確かめる。
- [ ] **Step 5: 試験を走らせて緑を確かめる**
  Run: Step 3 と同じ → 全件 PASS。続けて `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py'` と `./test-build.sh --launcher-only` が PASS。
- [ ] **Step 6: `./lint.sh`**（終了コード 0・警告ゼロ）
- [ ] **Step 7: commit**
  `git add c3c tests/test_c3c_launch.py tests/test_launch_preflight.py docs/development-invariants.md README.md && git commit -m "feat: launcher の後始末で、残った本起動のコンテナを止める（#282）"`

### Task 3: 実機で確かめる（ホスト）

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（想定外の結果が出たら、その場で原因を調べる）

**Files:**
- Create（git の外。Task 0 で作ったもの）: スクラッチの `e2e282.py`、試験用のプロジェクト `<スクラッチ>/e2e-proj`（空の git でないディレクトリ。`.c3c` なし）
- Modify: なし（結果は PR 本文と Issue #282 のコメントに書く）

- [ ] **Step 1: 実機の再現の道具を作る**
  `e2e282.py <c3c のパス> <プロジェクト> <モード> [<間隔 ms>]`:
  - `pty.fork()` の子でセッションのリーダーの `bash --norc --noprofile -i` を起動し（HISTFILE はスクラッチ）、前面で `<c3c のパス> <プロジェクト>` を打つ。pty の出力は、1 つのスレッドの `select` のループ（待ちは 0.2 秒ごと）で読み続け、待ち・信号・master を閉じる操作も同じループから行う（別スレッドが `read()` で待っている間に閉じると切断にならない）。
  - `podman` の呼び出しはすべて `subprocess.run(..., timeout=t)` で、`t` はその段の期限（起動を待つ 600 秒、消えるのを見る 30 秒など）までの残りと 30 秒の小さい方（残りが 0 以下なら呼ばずに時間切れ）。時間切れは失敗として片付けへ進む（片付けの `podman stop` は別に 30 秒）。
  - 対象の確定: 起動の前に `podman ps -a --format '{{.ID}} {{.Names}}'` を取り、起動の後、`<PROJECT_NAME>_claude-auth-workspace_` で始まる名前の新しいコンテナが **ちょうど 1 つ** running になるのを待つ（上限 600 秒。初回はイメージのビルドがある）。0 か 2 つ以上なら、信号を送らず、止めもせず、失敗として終える。pty の前面のプロセスグループ（`os.tcgetpgrp(master)`）を取り、それが子の bash 自身のグループでもスクリプト自身のグループでもないことを確かめる。さらに、そのグループの中に、引数にそのコンテナの名前（`--name=<名前>` か `--name <名前>`。podman-compose は main の c3c でも `podman run` に名前を付ける）を持つ `podman run` のプロセスが 1 つ以上あり、それらがどれもそのグループにいることを `/proc/<pid>/stat` の pgrp と `/proc/<pid>/cmdline` で確かめる（rootless の podman は自分を同じ引数で起動し直すので、2 つ並ぶことがある）。0 か、ほかのグループにいるものがあれば、信号を送らず失敗として終える。
  - running になってから 3 秒待ち、モード `signal` では、その前面のグループへ `os.killpg(pgid, SIGHUP)` を送り、`<間隔>` 後にもう 1 回 `os.killpg(pgid, SIGHUP)` を送る（実際の閉じ方の 2 発は、どちらも前面のジョブのグループへ届く）。モード `close` では master を閉じる（カーネルと bash に送らせる）。
  - 30 秒（上限）の間に、そのコンテナが消えるかを見る。`podman events --since <起動の時刻> --until <今> --filter container=<ID> --format '{{.Status}}'`（上限 30 秒）で kill・died・remove を記録する。launcher の stderr（pty の出力）に INFO `本起動のコンテナが残っていたので止めました` が出たかも記録する（`signal` モードだけ。`close` では読めない）。
  - 片付け: 残ったら、確定した ID だけを `podman stop` する。子の bash が残っていれば、その PID だけへ SIGKILL を送る。途中の例外でも、確定済みの対象と自分の子だけを片付ける（`try/finally`）。
- [ ] **Step 2:** 赤は Task 0 で実装の前に取った（ここでは走らせ直さない）。
- [ ] **Step 3: 緑を確かめる（worktree の c3c）**
  Run: `python3 -I e2e282.py <worktree>/c3c <e2e-proj> signal 0.5` を 3 回、間隔 0 と 1 を各 1 回、`close` モードを 2 回（順に）。
  Expected: どの回もコンテナが 30 秒以内に消える。`signal` 0.5 の回のうち少なくとも 1 回は INFO が出る（launcher の後始末が止めたことの確かめ。podman 自身の転送で止まった回は INFO が出ない）。出なければ止まって原因を調べる。
- [ ] **Step 4: 並ぶセッションを巻き込まないことを確かめる**
  worktree の c3c で同じ `<e2e-proj>` を順に 2 つ起動する（1 つ目の ID と前面のグループを確定してから 2 つ目を起動し、2 つ目も確定する）。1 つ目にだけ Step 1 の 2 発を送る。Expected: 1 つ目だけが消え、2 つ目は running のまま。確かめた後、2 つ目は pty に Ctrl-D を 2 回送るか、その ID を `podman stop` する。
- [ ] **Step 5: jj1xgo に実機の受入を頼む**（1 回の質問）
  ssh で入り、worktree の c3c で `<e2e-proj>` を起動し、ウィンドウを閉じる（3 回）と、`/exit` で終える（1 回）。照合はこちらで行う: 閉じた回はコンテナが残らない（`podman ps -a` と events）、`/exit` の回は今と同じ出力で終了コード 0、どの回も身元情報のファイル（`launch-identity/<PROJECT_NAME>/launch.*`）が残らない。
- [ ] **Step 6: 試験用のイメージを片付ける**
  `c3c --clean <e2e-proj>`（worktree の c3c）。`podman rm`・`podman system prune` は使わない。

### Task 4: 完了の確認・PR 前の二重レビュー・PR

- [ ] **Step 1:** **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion — `./lint.sh`、`./test-build.sh --launcher-only`、`./test-build.sh --validator-only` を走らせ、実機（Task 3）の結果とあわせて、実行した・`not run` を分けて書く。
- [ ] **Step 2: PR 前の二重レビュー**（区分が境界）。グローバル指示の手順で、作成に関わっていない Claude と Codex（`codex-review` skill の `codex-review.sh --provider openai -m gpt-6.2-sol`）に頼む。実装者が Claude なら、Claude 側は `claude-review` skill の headless で、Claude → Codex の順に background で起動する。実装者が Codex なら、Claude 側は作成に関わっていない対話セッションを既定とし（グローバル指示「モデルと実装者の使い分け」）、Codex は自分の側を起動したら対象の commit と計画の場所を handover に書いて止まる。Claude 側の結果が出るまで、Codex の結果は一時ファイルに置く。対象は `origin/main..<HEAD の SHA>`。
- [ ] **Step 3:** **REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review — 指摘を受け取り、Critical・Important を直し、確認限定巡（Codex → Claude）を終える。初回は review-data の表と台帳に残す。
- [ ] **Step 4:** **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → **REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch — push して PR を作る選択肢を選ぶ（push は jj1xgo に確認する）。PR 本文に判定・未対応の Minor・`not run` を書き、Claude と Codex のレビューの全文をホストのパスを外して PR コメントに載せる。PR 後の二重レビューとマージは、作成に関わっていないセッションに handover で渡す。handover には、マージの後にすること（Step 5）も書く。
- [ ] **Step 5:**（マージした後、PR 後を担ったセッションか、handover を受けた次のセッションが行う）SemVer の番号案を出す（`release-tag` skill。既定の振る舞いの修正なので PATCH の見込み。承認の後に作る）。worktree とブランチを片付ける。最後の報告の前に **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion。

### Codex が実装する場合（推奨実装が採られたとき）

- `/goal` に渡す文面: 「c3c の Issue #282 の計画 `docs/superpowers/plans/2026-12-13-stop-own-container-282.md`（worktree `c3c-wt-stop-own-container-282`、ブランチ `stop-own-container-282`）を Task 0 から Task 4 の Step 2 まで実行する。Task 4 Step 2 では Codex 側のレビューを起動して handover に書いて止まる。push・PR 作成はしない。」
- 実行条件: sandbox はホストの podman・pty を使うので `danger-full-access`（または承認者がその場で許すコマンドごとの昇格）。ネットワークは要る（Task 3 の初回のイメージのビルド）。ホストの Codex のセッションで行う。
- commit は worktree のブランチへの Task 1・2 の 2 つ（と計画の写し）に限り、この計画の承認と実装者の指定で承認済みとする。push は含まない。

---

## 計画レビューの記録

計画者は Claude Opus 5.5。生の出力と初回の版は、この計画と同じ名前のディレクトリに置いた（Codex は最終メッセージだけ。ホストのパスは外した）。jj1xgo が 2026-12-13 に計画を承認した。

- Self-Review: 指摘なし（設計の網羅・各 Step の具体さ・名前の一致・Review Focus の 4 観点）
- 版: `plan-initial.md`（この計画と同じ名前のディレクトリ）。確認限定巡 1 が読んだ版（r1）は保守者の手元にだけ残す
- Claude（`--model opus` の headless。`modelUsage` に claude-opus-5-5〈出力 36,356、$2.71〉と claude-fable-5-2〈入力 142,065・出力 12,814、$1.65〉の両方が出た。途中で上位のモデルへの相談が働いたとみられる〈推測〉。session `65cf4571-8b3a-47c8-9cce-fd6046a3517a`、所要 487 秒）: 修正後に渡せる。生の出力 `claude-initial.md`
  - C1 端末を閉じた後の INFO の書き込みの失敗で後始末が止まる → 採用（Codex C1 と同じ。ホストで再現: pty を閉じた後の `echo >&2` で後始末が止まり終了コード 1、パイプでは SIGPIPE で -13。PIPE も無視、出力に `|| :`、止める処理を先に、`test_cleanup_survives_closed_stderr`）
  - I1 e2e の 1 発目が launcher だけに届く → 採用（Codex I1 と同じ。2 発とも前面のグループへ、`close` モード）
  - I2 後始末の `trap ''` を試験が確かめない・偽の stop の記録の順 → 採用（送った後に `stop_survived`、ふつうに終わる回）
  - I3 Codex の実装の `/goal` と条件が無い → 採用（Codex I6 と同じ。「Codex が実装する場合」の節）
  - I4 `ps` と `stop` の間に消えると偽の WARNING → 採用（確かめ直し、INFO を「止めました」にして後に出す、`test_vanished_before_stop_is_silent`）
  - I5 Task 1 の赤の Expected → 採用（Codex I3 と同じ）
  - M1 ほかの偽の podman の `ps` → 採用（`tests/test_launch_preflight.py`。Task 1 へ前倒し）
  - M2 `launch_files()` などは `LaunchCase` に無い → 採用（`LaunchFilesMixin`）
  - M3 偽の `ps` が完全一致 → 採用（`re.search`、前方一致の名前の試験）
  - M4 README の漏れ → 採用（3 か所）
  - M5 `ps` に上限が無い → 採用（Codex I5 と同じで、深刻度が割れたので重い方の Important として扱う。`timeout`）
  - M6 export 付きで来る変数 → 採用（`export -n`、子の環境を見る）
  - M7 Task 4 Step 5 の担い手 → 採用
  - M8 Task 1 の後の `--launcher-only` → 採用
- Codex（gpt-6.2-sol、ホストの普段の経路。codex-cli 0.177.4 で canary 印 canary-20261212T233907Z により認定し直した。所要 165 秒）: 修正後に渡せる。生の出力 `codex-initial.md`
  - C1 INFO の出力で後始末が中断する → 採用（上の Claude C1）
  - I1 実機の赤で SIGHUP が 1 発しか届かない → 採用（上の Claude I1。赤は確認限定巡 1 の指摘で Task 0 へ）
  - I2 名前が衝突すると先にあった起動のコンテナを止める → 初回は不採用（64 ビットの乱数）としたが、確認限定巡 1 で異論が出たので採用（Task 1 で起動の前に同じ名前が無いことを確かめ、あれば ERROR、`test_existing_name_stops_before_run`）
  - I3 単体試験のコマンドと赤の期待 → 採用（`discover -s tests -k`。2026-12-13 に実行して確かめた）
  - I4 実機試験の対象の確定と後始末 → 採用（ちょうど 1 つ、前面のグループ、上限、片付けの範囲、`/exit` の後の身元情報）
  - I5 後始末の待ちに上限が無い → 採用（`timeout -k 5 30`／`40` と `--time 10`、`test_podman_calls_are_time_limited`）
  - I6 Codex を選んだ場合の引き継ぎと commit の承認 → 採用（上の Claude I3。Task 4 Step 2 の分岐）
  - M1 NUL が落ちて形の検査を通る → 初回は不採用としたが、確認限定巡 1 で異論が出たので採用（`tr -c '0-9a-f\n' '?'`、NUL の試験）
  - M2 最後の報告の前の verification-before-completion → 採用（Task 4 Step 5）
- 確認限定巡 1: Claude（`--resume`、所要 81 秒。`modelUsage` の Fable の値は初回と同じで、この巡では Fable は増えていない）→ 前回の C1・I1〜I5 は解消、I2・M1 の不採用に異論なし。新しく N1（Important。`timeout` が受け継いだ HUP の無視を残すかは版に依存）→ 採用（ホストは coreutils 9.12、CI の ubuntu-24.04 は 9.4 系なので頼らない。後始末の `podman` は `timeout` の別のプロセスグループで走ることを根拠にし、偽の stop は launcher のグループだけへ送る）、N2（Important。pty を制御端末にすると終了コードが 129）→ 採用（`TIOCSCTTY` をしない）、Minor 2 件（README の上限の秒数、偽の podman の環境のキー）→ 採用。生の出力 `claude-confirm1.md`
- 確認限定巡 1: Codex（所要 130 秒）→ C1・I6 は解消、I1・I3・I4・I5 は一部、I2 は未解消（異論あり）、M1 に異論あり。新しく、pty の読み取りスレッドが切断を妨げる（Important）、`identity_dir()` も mixin へ（Important）、README の上限の秒数（Important）→ すべて採用（赤を Task 0 へ前倒し、1 つのスレッドの `select` で読んで閉じる、`identity_dir()` も移す、上限は「およそ 2 分」、e2e で前面のグループに `--name <名前>` の `podman run` がいることを確かめ、e2e の `podman` の呼び出しに上限、時間切れの試験を `ps` と `stop` に分ける）。生の出力 `codex-confirm1.md`
- 確認限定巡 2: Claude（`--resume`、所要 58 秒。Fable は増えていない）→ N1・N2・Minor 2 件は解消、今回変えた箇所は N3 を除き問題なし。新しく N3（Important、推測。rootless の podman は自分を起動し直すので、`--name` を持つ `podman run` が 2 つ並び、「1 つ」の照合で Task 0 が止まりうる）→ 採用（「1 つ以上あり、どれもそのグループにいる」）。生の出力 `claude-confirm2.md`
- 確認限定巡 2: Codex（所要 75 秒）→ I1・I3・I5・追加の 3 件は解消。一部: I2（2 つの起動がどちらも事前の確かめを通り同じ乱数を引くと、先の側を止める経路が残る）→ 2 巡続いた同型の指摘。残る経路は同時かつ 64 ビットの乱数の一致（2^-64）に限られ、塞ぐには podman-compose 1.6.0 に無い手段が要るので、限界として不変条件の文書と README に書く形にし、**深刻度（Important）を下げるかを含めて承認者の判断を仰ぐ**。I4（待つ間の `ps` が期限を超えうる）→ 採用（呼び出しの上限を残りの時間と 30 秒の小さい方に）。M1（state は JSON なので bytes を置けない）→ 採用（`\u0000` を含む文字列を latin-1 でバイト列として出す）。生の出力 `codex-confirm2.md`
- 確認限定巡 3: Codex（I4・M1、所要 27 秒）→ どちらも解消、実装に渡せる。生の出力 `codex-confirm3.md`
- 確認限定巡 3: Claude（N3、`--resume`、所要 10 秒）→ 解消、実装に渡せる。生の出力 `claude-confirm3.md`
- Codex I2 の残る経路（同時の起動が同じ 64 ビットの乱数を引く場合）: 限界として不変条件の文書と README に書く。深刻度: Important → Minor（jj1xgo の判断、2026-12-13。理由: 残る経路は同時の起動で 64 ビットの乱数が一致する場合〈2^-64〉に限られ、塞ぐには podman-compose 1.6.0 に無い手段が要る）
- ほかに未解消の Critical・Important は無い。巡は初回と確認限定巡 3 回の計 4 巡

---

区分: 境界（`c3c` 本体の信号の扱いと後始末を変え、確認なしのセッションが端末を閉じた後に残るかという境界の振る舞いにかかわる。計画・実装完了時・PR 後の 3 段の二重レビュー）

推奨実装: Codex（判定順 4。Task 3 の実機の確かめにホストの podman・pty・ssh が要り、コンテナの中の Claude では進められない）。ただし c3c では「Codex は専らレビュアーとして使う」（2026-11-06 jj1xgo の方針）ので、代案として **ホストの Claude のセッション（Opus）** を示す（境界の変更なので Sonnet でなく Opus。Task 1・2 はコンテナの中でも進められるが、Task 3 と同じセッションで続けるほうが手戻りが少ない）。選ぶのは承認者。

実装: Codex（jj1xgo 指定、2026-12-13。推奨と同じ）
