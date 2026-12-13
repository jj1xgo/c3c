# 端末を閉じたときに残る本起動のコンテナを launcher が止める（#282）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 本起動を始めた launcher が終わるとき、その launcher が始めた本起動のコンテナがまだあれば止める（podman の信号の転送の競合への安全網）。

**Architecture:** 本起動の直前に、起動ごとに一意のコンテナ名を決めて `podman compose … run --rm --name <名前>` に渡す。launcher の既存の EXIT の trap（`prepare_launch_identity()` が掛ける唯一のもの）から呼ぶ後始末を `cleanup_main_run()` にまとめ、その中で、名前が完全一致するコンテナがあれば ID で `podman stop` してから、今の身元情報の後始末を行う。

**Tech Stack:** bash（`c3c`）、Python unittest（`tests/test_c3c_launch.py` の偽の podman）、podman 5.8.10・podman-compose 1.6.0（実機）。

**Spec:** `docs/superpowers/specs/2026-12-13-stop-own-container-282-design.md`（worktree のブランチ `stop-own-container-282` の 9c0651f。jj1xgo が 2026-12-13 に承認）

**作業場所:** 普段の checkout の隣の worktree `c3c-wt-stop-own-container-282`（ブランチ `stop-own-container-282`、origin/main 14115ac から作成済み。以下 `<worktree>`）。普段の checkout（以下 `<checkout>`）は main のまま触らない（保守者の環境では、ほかのプロジェクトの起動にも `<checkout>/c3c` を使う）。この計画ファイルは承認の後、`docs/superpowers/plans/2026-12-13-stop-own-container-282.md` に写して commit する。

## Global Constraints

- コードを変える計画なので、Task 1 の前に **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development を読み込む。
- `c3c` を変える前に `docs/development-invariants.md` の起動の身元情報（#281）の項を読む（root `AGENTS.md`）。
- launcher の終了コードを変えない（本 run のもの。HUP 129・TERM 143・INT 1 も今のまま）。後始末の関数は常に rc 0。
- EXIT の trap を新しく掛けない・外さない（`prepare_launch_identity()` の `trap '…' EXIT` の中身を `cleanup_main_run` に替えるだけ）。
- 後始末は先頭で `trap '' HUP INT TERM` にしてから外部コマンドを走らせる（後始末の `podman` が無視を受け継ぎ、2 発目の SIGHUP で死なない）。本起動の前に HUP を無視にしない。
- ほかのセッション（同じプロジェクトを含む）のコンテナを止めない。止めるのは、この launcher が決めた名前に完全一致するコンテナだけ。
- 新しい変数は冒頭で無条件に空にし、`ENV_FILE_ALLOWED_KEYS` に加えない（環境・`.c3c/env` から決められない）。決めた後は `readonly`。
- 検査用コンテナ（`run_claude_project_preflight()`）と `--check`・`--clean` には名前を付けない・止める処理を走らせない。
- 編集のたびに `./lint.sh`（終了コード 0・警告ゼロ。CI と版が違う WARNING は root `AGENTS.md` の例外どおり版を書く）。
- 文書は日本語（README「表記」）。公開の文書にホストの絶対パスを書かない。

## Review Focus

1. **端末を閉じた 2 発の SIGHUP が後始末の途中に当たる:** 後始末の `podman ps`・`podman stop` が SIGHUP で死なず、コンテナを止める。→ Task 2 の `test_stop_survives_group_hup`。
2. **同じプロジェクトで並ぶ別のセッション:** 名前の前半（`<PROJECT_NAME>_claude-auth-workspace_`）が同じでも、別の起動のコンテナを止めない。→ Task 2 の `test_other_launch_container_is_not_stopped` と Task 3 の実機。
3. **`podman ps` が失敗する・形の違う出力を返す:** 止めず、WARNING を 1 行出し、終了コードを変えない。→ Task 2 の `test_ps_failure_or_bad_output_warns_without_stop`。
4. **`/exit` でふつうに終わる:** コンテナはもう無いので stop を呼ばず、出力も今と同じ（INFO も出ない）。→ Task 2 の `test_normal_exit_does_not_stop`。
5. **身元情報のファイルとの順序:** 止めるのはファイルを消す前（コンテナに載ったファイルを、動いている間に消さない）。→ Task 2 の `test_stop_runs_before_identity_removal`。

---

### Task 1: 本起動に起動ごとに一意のコンテナ名を付ける

**Files:**
- Modify: `c3c`（冒頭の変数の初期化、`run_main_compose()`、本起動の直前〈`prepare_launch_identity` の前〉）
- Test: `tests/test_c3c_launch.py`（新しい class `MainRunNameTests(LaunchCase)`）
- Modify: `docs/development-invariants.md`（起動の身元情報の項の後に「本起動のコンテナ名と後始末（#282）」の項を足す。Task 2 で後始末の分を足す）

**Interfaces:**
- Produces: 変数 `MAIN_RUN_CONTAINER_NAME`（`<PROJECT_NAME>_claude-auth-workspace_<16 桁の小文字 16 進>`、readonly）。関数 `choose_main_run_name()`（rc 0、失敗は ERROR を出して `exit 1`）。

- [ ] **Step 1: 失敗する試験を書く**（`MainRunNameTests`）
  - `test_main_run_gets_unique_name`: 通常起動の本起動（`main_runs()` の 1 件）の args に `--name` がちょうど 1 回あり、値が `re.fullmatch(re.escape(self.project_name()) + r'_claude-auth-workspace_[0-9a-f]{16}', v)`。`--name` は `run` の後・`--rm` の後・サービス名 `claude-auth-workspace` の前。2 回起動すると値が違う。
  - `test_preflight_gets_no_name`: `.claude` のあるプロジェクトで検査用コンテナ（`compose.preflight.yml` の run）の args に `--name` が無い。
  - `test_name_generation_failure_stops_before_run`: PATH の先頭の偽の `od`（`exit 1`）で起動すると、終了コード 1、stderr に `ERROR: 本起動のコンテナ名を作れません` を含み、本起動の run が 0 件。
  - `test_env_cannot_set_name`: シェル環境と `.c3c/env` に `MAIN_RUN_CONTAINER_NAME=evil` を置いても、本起動の `--name` は上の形。
- [ ] **Step 2: 試験を走らせて赤を確かめる**
  Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_launch.MainRunNameTests -v`（`tests/` から）
  Expected: 4 件とも FAIL（`--name` が無い）。
- [ ] **Step 3: 実装する**
  - 冒頭（`BYPASS=0` などの並び）で `MAIN_RUN_CONTAINER_NAME=""` と無条件に空にする。
  - `choose_main_run_name()`: `od -An -N8 -tx1 /dev/urandom` の出力から空白と改行を除き、`^[0-9a-f]{16}$` でなければ `ERROR: 本起動のコンテナ名を作れません（乱数を読めません）。起動を中止します。` を stderr に出して `exit 1`。通れば `MAIN_RUN_CONTAINER_NAME="${PROJECT_NAME}_claude-auth-workspace_${rand}"` にして `readonly`。
  - 末尾の本起動の並びを `choose_main_run_name` → `prepare_launch_identity` → `run_main_compose` にする（名前は EXIT の trap より前に決まる）。
  - `run_main_compose()` の `run --rm claude-auth-workspace` を `run --rm --name "$MAIN_RUN_CONTAINER_NAME" claude-auth-workspace` にする。上のコメントに #282（podman-compose 1.6.0 は `run -l` を受け付けてもコンテナに付けないので、印は名前にする）を 1 行足す。
  - 不変条件の文書に、名前の形・決める位置・環境から決められないこと・検査用コンテナに付けないことを書く。
- [ ] **Step 4: 試験を走らせて緑を確かめる**
  Run: Step 2 と同じ。Expected: 4 件 PASS。続けて `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py'` が全件 PASS（既存の試験が `--name` で壊れていない）。
- [ ] **Step 5: `./lint.sh` を走らせる**（終了コード 0・警告ゼロ）
- [ ] **Step 6: commit**
  `git add c3c tests/test_c3c_launch.py docs/development-invariants.md && git commit -m "feat: 本起動に起動ごとに一意のコンテナ名を付ける（#282）"`

### Task 2: launcher の後始末で、残った本起動のコンテナを止める

**Files:**
- Modify: `c3c`（`cleanup_main_run()` と `stop_own_main_container()` を足し、`prepare_launch_identity()` の `trap 'cleanup_launch_identity' EXIT` を `trap 'cleanup_main_run' EXIT` に替える）
- Modify: `tests/test_c3c_launch.py`（偽の podman に `ps … --format {{.ID}}` と `stop` を足す。新しい class `StopOwnContainerTests(LaunchCase)`）
- Modify: `docs/development-invariants.md`（Task 1 の項に後始末の分を足し、起動の身元情報の項の「EXIT の trap の `cleanup_launch_identity()`」の記述を `cleanup_main_run()` から呼ぶ形に合わせる）
- Modify: `README.md`（「Podman 固有の注意」に #282 の項を足す。「起動の身元情報」の、ファイルが消える条件の文は変えない）

**Interfaces:**
- Consumes: `MAIN_RUN_CONTAINER_NAME`（Task 1）。既存の `cleanup_launch_identity()`。
- Produces: `cleanup_main_run()`（EXIT の trap から呼ぶ。先頭で `trap '' HUP INT TERM`、`stop_own_main_container` → `cleanup_launch_identity` の順、rc 0）。`stop_own_main_container()`（rc 0）。

- [ ] **Step 1: 偽の podman を広げる**
  - `ps` の分岐で、args に `--format` の `{{.ID}}` があるときは、`--filter` の値をそのまま記録（calls に残る）し、`state['ps_rc']` があればその rc で終わり、`state['ps_output']` があればそれを出し、無ければ `state['left'].get(<filter の値>, '')` を出す（`left` は `{'name=^<名前>$': '<64 桁の ID>\n'}` の形。試験が本起動の名前を知った後に置けるよう、本起動の run の時点で `state['left_by_run']` が真なら、その run の `--name` の値から `name=^<値>$` → `'cd' * 32 + '\n'` を `state['left']` に入れて save する）。ほかの `ps` は今どおり `[]`。
  - `stop` の分岐を足す: 記録に、SIGHUP の扱い（`signal.getsignal(signal.SIGHUP) == signal.SIG_IGN`）と、その時点で本起動の `C3C_LAUNCH_IDENTITY_FILE` がまだあるか（`state['identity_path']` を run の時点で保存しておき、`os.path.lexists` で見る）を足す。`state['stop_rc']` があればその rc で終わる。`state['stop_sends_hup']` が真なら、自分のプロセスグループへ SIGHUP を送ってから記録する（無視していなければここで死ぬ）。
- [ ] **Step 2: 失敗する試験を書く**（`StopOwnContainerTests`）
  - `test_left_container_is_stopped_once`: `left_by_run` で、`run_rc` 0・3、`signal_parent` HUP・TERM・INT のそれぞれで、`podman stop` がちょうど 1 回、引数が `['stop', '--', 'cd' * 32]`。終了コードは 0・3・129・143・1。stderr に `INFO: 本起動のコンテナが残っていたので止めます（<名前>）。` が 1 行。
  - `test_ps_filter_is_exact_name`: 後始末の `ps` の呼び出しが `['ps', '-a', '--no-trunc', '--filter', 'name=^<名前>$', '--format', '{{.ID}}']` の 1 回。
  - `test_normal_exit_does_not_stop`: `left` を置かない通常起動で、`stop` が 0 回、stderr に `本起動のコンテナ` を含む行が無い、終了コード 0。
  - `test_other_launch_container_is_not_stopped`: `state['left']` に、同じ `PROJECT_NAME` で乱数だけ違う名前の ID を置いても、`stop` が 0 回。
  - `test_ps_failure_or_bad_output_warns_without_stop`: `ps_rc` 125、`ps_output` が `'xyz\n'`・`'cd' * 32 + '\n' + 'ef' * 32 + '\n'`（2 件）のそれぞれで、`stop` が 0 回、stderr に `WARNING: 本起動のコンテナが残っていないかを確かめられません` で始まる行が 1 行（`podman ps` で確かめる案内を含む）、終了コードは本 run のもの。
  - `test_stop_failure_warns_and_keeps_exit_code`: `left_by_run` と `stop_rc` 125 で、stderr に `WARNING: 本起動のコンテナを止められません` で始まり `podman stop <名前>` を含む行が 1 行、終了コードは本 run のもの。
  - `test_stop_survives_group_hup`: `left_by_run`・`stop_sends_hup`・`signal_parent` HUP で、`stop` の記録があり（死んでいない）、記録の SIGHUP が無視、終了コード 129、身元情報のファイルが残らない（既存の `launch_files()` が空）。
  - `test_stop_runs_before_identity_removal`: `left_by_run` で、`stop` の記録の「身元情報のファイルがまだある」が真。身元情報を渡さない起動（既存の `withheld` の形）でも `stop` は 1 回呼ばれる。
- [ ] **Step 3: 試験を走らせて赤を確かめる**
  Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_launch.StopOwnContainerTests -v`
  Expected: `test_normal_exit_does_not_stop` と `test_other_launch_container_is_not_stopped` 以外が FAIL（`stop` が呼ばれない）。
- [ ] **Step 4: 実装する**
  - `stop_own_main_container()`: `MAIN_RUN_CONTAINER_NAME` が空なら return 0。`podman ps -a --no-trunc --filter "name=^${MAIN_RUN_CONTAINER_NAME}\$" --format '{{.ID}}' </dev/null 2>/dev/null` の出力を取り、rc が 0 でないか、出力が空でも「改行 1 つで終わる `^[0-9a-f]{64}$` のちょうど 1 行」でもなければ WARNING（`WARNING: 本起動のコンテナが残っていないかを確かめられません（<理由>）。\`podman ps -a --filter name=<名前>\` で確かめてください。`）。空なら何もしない。1 行なら INFO を出して `podman stop -- <ID> </dev/null >/dev/null 2>&1`。失敗したら `WARNING: 本起動のコンテナを止められません。\`podman stop <名前>\` で止めてください。`。どの道も return 0。出力の取り方は `pin_run_image()` と同じく番兵で末尾の改行を残す。
  - `cleanup_main_run()`: 先頭で `trap '' HUP INT TERM`、`stop_own_main_container`、`cleanup_launch_identity`、`return 0`。`cleanup_launch_identity()` の先頭の `trap ''` は残す（単独で呼ばれる経路が無くても害が無い）。
  - `prepare_launch_identity()` の EXIT の trap を `cleanup_main_run` に替え、上のコメントの「EXIT の trap」の説明を合わせる。shellcheck の SC2329 の注記を `cleanup_main_run` にも付ける。
  - 不変条件の文書: 止めるのは完全一致の名前のコンテナだけ、ID で止める、ps の失敗・形の違いでは止めない、身元情報のファイルを消す前に止める、後始末は信号を無視してから外部コマンドを走らせる、rc 0。
  - README「Podman 固有の注意」に 1 項: 端末を閉じると podman の信号の転送の競合（上流 podman-container-tools/podman#30499）で `podman run` が先に死に、コンテナが残ることがある。c3c の launcher は、終わるときに自分が起動した本起動のコンテナ（起動ごとの名前 `<PROJECT_NAME>_claude-auth-workspace_<乱数>`）が残っていれば `podman stop` で止める。限界: launcher が SIGKILL などで後始末なしに止まったとき、止めるのに失敗したとき（WARNING）、c3c を通さずに `podman compose` を使ったときは止まらない。端末を閉じた後は INFO・WARNING は読まれないので、気になるときは `podman ps` で確かめる。
- [ ] **Step 5: 試験を走らせて緑を確かめる**
  Run: Step 3 と同じ → 全件 PASS。続けて `tests/test_c3c_launch.py` 全体と `./test-build.sh --launcher-only` が PASS。
- [ ] **Step 6: `./lint.sh`**（終了コード 0・警告ゼロ）
- [ ] **Step 7: commit**
  `git add c3c tests/test_c3c_launch.py docs/development-invariants.md README.md && git commit -m "feat: launcher の後始末で、残った本起動のコンテナを止める（#282）"`

### Task 3: 実機で確かめる（ホスト）

**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（想定外の結果が出たら、その場で原因を調べる）

**Files:**
- Create（git の外）: スクラッチの `e2e282.py`、試験用のプロジェクト `<スクラッチ>/e2e-proj`（空の git でないディレクトリ。`.c3c` なし）
- Modify: なし（結果は PR 本文と Issue #282 のコメントに書く）

- [ ] **Step 1: 実機の再現の道具を作る**
  `e2e282.py <c3c のパス> <プロジェクト> <間隔 ms>`: `pty.fork()` の子でセッションのリーダーの `bash --norc --noprofile -i` を起動し（HISTFILE はスクラッチ）、前面で `<c3c のパス> <プロジェクト>` を打つ。本起動のコンテナ（`podman ps --filter label=io.podman.compose.project=<PROJECT_NAME>` で、起動前に無かったもの）が running になってから 3 秒待ち、launcher の PID（前面のジョブのプロセスグループ）へ `os.kill(pid, SIGHUP)`、`<間隔>` 後に `os.killpg(pgid, SIGHUP)` を送り、master は開いたままにする。15 秒後にそのコンテナが残っているか、`podman events` の kill・died・remove を記録する。残ったら、その ID だけを `podman stop` する。送る前に、宛先のプロセスグループがスクリプト自身のものでないことを確かめる。
- [ ] **Step 2: 赤を確かめる（main の c3c）**
  Run: `python3 -I e2e282.py <checkout>/c3c <e2e-proj> 0.5` を 3 回（初回はイメージのビルドで時間がかかる）。
  Expected: 3 回とも残る（`#282` の実験では素の podman で 0.5ms は 3/3 残った）。残らなければ止まって原因を調べる（c3c の層で間がずれる等）。
- [ ] **Step 3: 緑を確かめる（worktree の c3c）**
  Run: `python3 -I e2e282.py <worktree>/c3c <e2e-proj> 0.5` を 3 回、間隔 0（0 ms）と 1 を各 1 回。
  Expected: どの回もコンテナが 15 秒以内に消える。events に kill か died・remove がある。
- [ ] **Step 4: 並ぶセッションを巻き込まないことを確かめる**
  worktree の c3c で同じ `<e2e-proj>` を 2 つ起動し（2 つの pty）、片方だけに Step 1 の 2 発を送る。Expected: 送った側だけが消え、もう片方は動いている（確かめた後、もう片方は pty に Ctrl-D を 2 回送るか、その ID を `podman stop` する）。
- [ ] **Step 5: jj1xgo に実機の受入を頼む**（1 回の質問）
  ssh で入り、worktree の c3c で `<e2e-proj>` を起動し、ウィンドウを閉じる（3 回）と、`/exit` で終える（1 回）。照合はこちらで行う: 閉じた回はコンテナが残らない、`/exit` の回は今と同じ出力で終了コード 0。
- [ ] **Step 6: 試験用のイメージを片付ける**
  `c3c --clean <e2e-proj>`（worktree の c3c）。`podman rm`・`podman system prune` は使わない。

### Task 4: 完了の確認・PR 前の二重レビュー・PR

- [ ] **Step 1:** **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion — `./lint.sh`、`./test-build.sh --launcher-only`、`./test-build.sh --validator-only` を走らせ、実機（Task 3）の結果とあわせて、実行した・`not run` を分けて書く。
- [ ] **Step 2: PR 前の二重レビュー**（区分が境界）。グローバル指示の手順で、作成に関わっていない Claude（`claude-review` skill の headless）と Codex（`codex-review` skill の `codex-review.sh --provider openai -m gpt-6.2-sol`）を、Claude → Codex の順に background で起動する。対象は `origin/main..HEAD`。
- [ ] **Step 3:** **REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review — 指摘を受け取り、Critical・Important を直し、確認限定巡（Codex → Claude）を終える。初回は review-data の表と台帳に残す。
- [ ] **Step 4:** **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → **REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch — push して PR を作る選択肢を選ぶ（push は jj1xgo に確認する）。PR 本文に判定・未対応の Minor・`not run` を書き、Claude と Codex のレビューの全文をホストのパスを外して PR コメントに載せる。PR 後の二重レビューとマージは、作成に関わっていないセッションに handover で渡す。
- [ ] **Step 5:** マージの後、SemVer の番号案を出す（`release-tag` skill。既定の振る舞いの修正なので PATCH の見込み。承認の後に作る）。worktree とブランチを片付ける。

---

区分: 境界（`c3c` 本体の信号の扱いと後始末を変え、確認なしのセッションが端末を閉じた後に残るかという境界の振る舞いにかかわる。計画・実装完了時・PR 後の 3 段の二重レビュー）

推奨実装: Codex（判定順 4。Task 3 の実機の確かめにホストの podman・pty・ssh が要り、コンテナの中の Claude では進められない）。ただし c3c では「Codex は専らレビュアーとして使う」（2026-11-06 jj1xgo の方針）ので、代案として **ホストの Claude のセッション（Opus）** を示す（境界の変更なので Sonnet でなく Opus。Task 1・2 はコンテナの中でも進められるが、Task 3 と同じセッションで続けるほうが手戻りが少ない）。選ぶのは承認者。
