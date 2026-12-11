# 起動の身元情報をコンテナへ読み取り専用で渡す Implementation Plan（#281）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `c3c` が本起動のたびに、ホストで「起動したイメージの ID・プロジェクト名・`.c3c` の指紋」を取ってファイルにし、コンテナの `/etc/c3c/launch-identity.json` に読み取り専用で渡す。コンテナの中のセッションが、自分の動いているイメージと設定を、ホストに頼らずに名乗れるようにする。

**Architecture:** 承認記録（`/etc/c3c/mcp-approved-hash` など）と同じ型にする。launcher が state directory の下に起動ごとのファイルを作り、`compose.yml` が `${C3C_LAUNCH_IDENTITY_FILE:-/dev/null}` を `:ro` で載せ、本起動の後に launcher が消す。渡すイメージ ID が実際に走るイメージと食い違わないよう、今は `--bypass` だけの「イメージの ID に固定する」仕組み（`compose.image-pin.yml`）を、すべての本起動に広げる（`--bypass` でない起動で ID を読めなければ、今までどおり名前で起動し、ID を `null` にする）。値を取れない項目は `null` にし、置き場がコンテナの rw のマウントから届くときはファイルを渡さない（コンテナには `/dev/null` が載る）。どちらでも起動は止めない。

**Tech Stack:** bash（`c3c`）、Compose（`compose.yml`）、`lint.sh`、Python unittest（`tests/`）、`test-build.sh`。

**Spec:** 保守者の設計メモ（非公開、2026-12-10 に jj1xgo が承認）。c3c に関わる要件は Issue #281 と下の Global Constraints に写した。

**作業場所:** c3c の checkout の隣の worktree `c3c-wt-launch-identity`（ブランチ `launch-identity-281`。以下「worktree」）。普段の c3c の checkout は切り替えない（ほかのプロジェクトの起動に使うため）。別の作業の worktree（`c3c-wt-podman-exec`、PR #280）には触らない。以下のコマンドはすべて worktree の root で実行する。

**この計画の範囲:** c3c だけ。ファイルを読む側（保守者の別の手順）は、この PR のマージ後に別の計画で直す。

**保守者の非公開の手順:** この計画は承認の後に公開のリポジトリへ写すので、保守者の非公開の運用の手順（Task 4 Step 1 で今のホストの取り方と突き合わせるときの取り方、Task 5 のレビューを起動する前の確かめ、記録の置き場）は書かない。計画者が承認の直後に、計画を渡すための非公開の引き継ぎのメモに書く（「承認の直後にすること」の 4）。

**commit の範囲:** この計画の承認は、このブランチの commit を含む（push と PR は Task 5 で jj1xgo に確かめる）。root `AGENTS.md` は「挙動を変えたら README.md の該当節も同じコミットで更新する」と定めるので、Task 1 は試験と挙動と README・不変条件の該当行を 1 つの commit に、Task 2・3 は Task 3 の終わりに 1 つの `feat:` commit にする。

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画なので、Task 1 の前に読み込む）

## Global Constraints

- コンテナの中のパスは `/etc/c3c/launch-identity.json`。`compose.yml` の行は `- ${C3C_LAUNCH_IDENTITY_FILE:-/dev/null}:/etc/c3c/launch-identity.json:ro`（`CLAUDE_PROJECT_APPROVAL_FILE` の行の次）。`:ro` は必須で、`lint.sh` が検査する。
- 中身は改行 1 つで終わる JSON の 1 行で、キーはこの順のちょうど 4 つ: `{"version":1,"image_id":<"64 桁の小文字 16 進" か null>,"project_name":"<PROJECT_NAME>","project_config_sha256":<"64 桁の小文字 16 進" か null>}`。`image_id` は起動を ID に固定できたときだけ値を入れる（`sha256:` を付けない）。`project_name` は `^[a-z0-9_-]+-[0-9a-f]{8}$` に合う `PROJECT_NAME`（合わなければファイルを渡さない）。
- `.c3c` の指紋:
  - 値は、次の参照のコマンドの標準出力の先頭の欄（`$PROJECT_CONF_DIR` は `c3c` が採用した `.c3c` のパス）。`.c3c` の中の symlink の「名前 -> 実体のパス」の一覧と、`find -L` で辿れるファイルの `sha256sum` の一覧を、この順につないだバイト列の sha256 になる。
    ```bash
    bash -o pipefail -c 'cd "$1" && [ -z "$(find -L . -type l)" ] && { find . -type l -print0 | LC_ALL=C sort -z | xargs -0 -r -I{} sh -c '\''printf "%s -> " "$1"; readlink -f -- "$1"'\'' sh {}; find -L . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum; } | sha256sum' sh "$PROJECT_CONF_DIR"
    ```
  - 「取れない」（`null`）のは、`.c3c` が無いか入れない、`find -L . -type l` が何かを出す（リンク先の無い symlink、symlink のループ）、どれかの段（3 つの `find`、`sort`、`xargs`、`sh` の中の `readlink -f`、`sha256sum`）が 0 以外で終わる、のどれか。参照のコマンドは、最初の `find` の終了コードを見ず、symlink の一覧の段の失敗を、後のファイルの一覧の段の成功で隠す（`{ …; …; }` の終了コードは最後のコマンドのもの。計画者が 2026-12-10 に `bash -o pipefail -c '{ false | cat; true | cat; } | cat'` が rc 0 になることを確かめた）。c3c は段ごとに終了コードを確かめる（Task 2 Step 3 の関数）。成功するときの値は参照のコマンドと同じ（計画者が 2026-12-10 に、その関数の形で、symlink を含む 4 つのディレクトリで同じ値になることを確かめた。試験も参照のコマンドと比べる）。
  - 空の `.c3c` の値は `abcfa6a9d4df344d1781bc2560b5e4cdcae08b39ed303063535e7e1e926a304a`（ファイルの一覧の段で `sha256sum` が空の入力を読んで `e3b0…  -` の 1 行を出し、その 1 行の sha256 になる。計画者が 2026-12-10 に参照のコマンドで確かめた）。
- 指紋と stamp を 2 回取る: `load_env_file` の直前（1 回目）と、ファイルを書く直前（2 回目）。stamp は `.c3c` の中のすべての項目の inode と ctime の一覧の sha256（`{ find . -printf '%i %C@ %p\0' && find -L . -printf '%i %C@ %p\0'; } | LC_ALL=C sort -z | sha256sum` の先頭の欄。どの段が失敗しても取れない）。2 回の指紋か stamp が違うとき、どちらかの回で取れないときは `null` にする。両方の回で取れて違ったときは `WARNING: .c3c が起動の途中で変わりました。起動の身元情報の指紋を null にします。` を出す。ctime は書き込み・`chmod`・名前の変更で必ず進み、利用者が戻せないので、途中で書き換えて元の中身に戻した変更も見分ける（起動の途中で読んだ `.c3c/env` やビルドの入力と、渡す指紋が食い違わないため。2 回の stamp が同じなら、その間に読んだ `.c3c` は指紋を取った中身と同じ）。ctime の刻み: カーネルの文書（docs.kernel.org の filesystems/multigrain-ts。計画者が 2026-12-10 に読んだ）によると、multigrain timestamps を使うファイルシステム（`FS_MGTIME` を付けたもの）は、ctime か mtime が読まれた後の更新で、ctime に必ず見える変化を付ける（1 回目の stamp が `find -printf` で ctime を読む）。その文書は、どの版から入ったかと、どのファイルシステムが使うかを書いていない（計画者は未確認）。multigrain timestamps を使わない環境では、刻み（数ミリ秒）より短い間の書き換えと戻しを見分けない（README の限界。版やファイルシステムの名前は書かない。このホストでの振る舞いは Task 4 Step 3c で確かめる）。
- 値は launcher だけが決める。`C3C_LAUNCH_IDENTITY_FILE` は冒頭で無条件に空にして export し、本起動の直前に値を入れてから `readonly` にする（`C3C_IMAGE_REF` と同じ型）。`.c3c/env` の許可リスト（`ENV_FILE_ALLOWED_KEYS`）に加えない。
- 置き場は `$CC_STATE_DIR/launch-identity/$PROJECT_NAME/`（ディレクトリは 700）。ファイルは起動ごとに `mktemp "$LAUNCH_IDENTITY_DIR/launch.$$.XXXXXX"` で作る別のもの（600。`$$` は launcher の PID）で、上書きしない。EXIT の trap はファイルを作る前に掛け、trap は `launch.<自分の PID>.*` を消す（`mktemp` がファイルを作ってから変数に入るまでの間に止まっても残さないため）。本起動の後（rc がどれでも、launcher が INT・TERM・HUP で止まったときも）に消す。SIGKILL などで残ったファイルは、後の起動では使わない（起動ごとに新しく作る）。`c3c --clean <dir>` はそのプロジェクトの置き場を消す。
- 渡さない条件: 置き場（`LAUNCH_IDENTITY_DIR`）が、その起動のコンテナの rw のマウントの source のどれかから届くとき、比べられないとき、パスに `:` か制御文字を含むときは、ファイルを作らず `C3C_LAUNCH_IDENTITY_FILE` を空のまま本起動する（コンテナの中では `/dev/null` が載る。通常のファイルでなく、読むと 0 バイト）。「届く」は次のどちらか。
  - パス: 置き場を `home_mount_forms()` で解決した両端と、source を同じく解決した両端が `home_mount_overlap()` で重なるか、source の両端が置き場の途中の段（`_hm_mids`）を `home_mount_contains()` で含む（`guard_home_mounts()` と同じ比べ方。`home_mount_forms()` の rc が 0 でなければ比べられない）。
  - device と inode: 置き場の実体のパス（`realpath -m`）とその祖先のうち存在するもの（存在する最も深いものから `/` まで）の各ディレクトリの `stat -c '%d:%i'` のどれかが、存在する source の `stat -L -c '%d:%i'` と同じ（ホストの bind mount で、source そのものが置き場か置き場の途中に別名で載っている構成を見分ける）。`stat` が失敗したら比べられない。
  - rw の source と launcher の値の対応（`compose*.yml` の `:ro` でない bind のすべて）:
    - `CLAUDE_CONFIG_DIR` → `${CLAUDE_CONFIG_DIR:-$HOME}/.claude` と `${CLAUDE_CONFIG_DIR:-$HOME}/.claude.json`（compose の `${CLAUDE_CONFIG_DIR:-~}` と同じ。`prepare_claude_config_ro()` の後なので、設定されていれば実体に正規化済み。未設定でも飛ばさない）
    - `CONTEXT` → `WORKING_DIR`（launcher は compose に `CONTEXT="$WORKING_DIR"` を渡す）
    - `EXTRA_MOUNT`・`SHARED_MOUNT`・`CODEX_DIR` → その変数（`guard_shared_mount()`・`guard_codex_dir()` の後の値）。空なら compose の既定が `/dev/null` なので飛ばす
    - `C3C_HOME_MOUNT_SOURCE` → その変数。空なら `compose.home-mount.yml` を積まないので飛ばす
- 渡すかどうかで起動を止めない（止まるのは、今の `--bypass` と同じ 2 つだけ: `--bypass` の固定の失敗と、固定した ID のイメージが本起動の前に消えたとき）。渡さないとき・`null` にしたときは、理由を 1 行 stderr に出す。
- イメージの固定: すべての本起動（Claude・Codex、`--bypass` の有無によらず）と Claude の project 設定の検査用コンテナを、ビルドの後に読んだイメージの ID に固定する。`--bypass` は今どおり ID と 3 つの label を 1 回で読み、読めないか label が合わなければ止まる。`--bypass` でない起動は `{{.Id}}` だけを読み、読めない・形が違う・`compose.image-pin.yml` が無いときは WARNING を出して今までどおり名前で起動し、`image_id` を `null` にする（設計の「取れなかった項目は取れなかったと書いて起動を続ける」）。Codex の検査用コンテナ（`run_codex_preflight`）は今どおり名前で起動する。`compose.image-pin.yml` は今どおり build に渡さない。
- `compose.image-pin.yml` は中身（コメントと `:?` の文言を含む）を変えない（`ASSET_HASH_TARGETS` に入っているので、変えると既存のイメージすべてで `-b` するまでドリフトの WARNING が出る。この変更ではイメージを作り直す必要が無い）。そこに残る旧名 `pin_claude_bypass_image()` と `c3c --bypass pins the image ID` の文言は、不変条件に「今の `pin_run_image()` を指す」と書く。過去の計画（`docs/superpowers/plans/`）も書き換えない。
- 置き場のパスは `freeze_project_paths()` で `LAUNCH_IDENTITY_DIR="$CC_STATE_DIR/launch-identity/$PROJECT_NAME"` として決め、`load_env_file()` より前に readonly にする（承認記録のパスと同じ型）。
- EXIT の trap: `prepare_launch_identity()` が掛けるとき、ほかの EXIT の trap は掛かっていない（検査用コンテナの trap は `trap - EXIT` で外れた後。計画者が 2026-12-10 に `c3c` の `trap` をすべて見て確かめた）。この後に EXIT の trap を掛け外しする処理を足さない（不変条件に書く）。`cleanup_launch_identity()` は常に rc 0 で返す（`set -e` の下で、EXIT の trap の失敗が launcher の終了コード〈本 run のもの〉を変えないため）。
- 新しい stderr の文面に「読み取り専用保護」と「が無い（通常起動時に空で作成）」を使わない（既存の試験がこの文字列で 13 項目を数える。不変条件 70 行付近）。
- 検査用コンテナには身元情報を渡さない（`C3C_LAUNCH_IDENTITY_FILE` は本起動の直前まで空）。
- `--check` は今どおり固定もファイルの作成もしない（書き込まない契約）。
- 文書は日本語（README「表記」節）。
- ファイルを編集したら、そのターンで `./lint.sh` を実行し、rc 0・警告ゼロを確かめる（試験を書いただけの赤の段階も含む）。
- 単独の試験の呼び方は `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p '<ファイル名>' -v`。
- 実機の確かめで想定と違う結果が出たら、その場で直さずに止まり、観測（コマンドと出力）を添えて jj1xgo に報告する。
- SemVer は MINOR（既定の挙動が変わる: 新しいマウントと、すべての本起動の ID 固定）。タグはこの計画では作らず、マージ後に提案だけする。
- 公開のリポジトリなので、計画・commit・PR・PR コメント・README に、ホストの絶対パス、非公開のリポジトリの名前、保守者の非公開の手順を書かない。`git add` はファイルを名指しし、`git add -A` を使わない。

## 計画者の判断（承認者の決定ではない。承認はこの計画の承認として及ぶ）

- **すべての本起動を ID に固定する**: #278 の計画の Task 6 は「直す範囲は `--bypass` の起動に限る」とした。範囲を限った理由はその仕様の「避けること」が `--bypass` の黙殺だけだったことで、名前で起動することを守る理由は書かれていない。この計画では、身元情報の `image_id` と実際のイメージが食い違わないことが要件なので、固定を全起動に広げる。`--bypass` でない起動で ID を読めないときは、設計どおり起動を続ける（名前で起動し、`image_id` を `null`）。固定した ID のイメージが本起動の前に消えたときは、今の `--bypass` と同じく止まる（名前で暗黙にビルドする経路は、ベースを取り直さずに古い内容で作りうるので、止まる方が安全側と判断した）。目に見える変化: 起動のたびに INFO の行が 1 つ増える、起動の途中でイメージが消されると止まる（まれな競合）、公開の既定の挙動が変わる（MINOR）。Codex の検査用コンテナは、固定の前（Codex の承認の確認の前）に走るので今どおり名前で起動する（Codex の承認とイメージの対応は、この計画の範囲の外。README の限界に書く）。
- **指紋の参照のコマンドを公開する**: Global Constraints の参照のコマンドを、c3c の README・コード・試験に載せる。ディレクトリの中身と symlink の先を数える一般的なパイプラインで、秘密や環境に固有の値を含まない。c3c の外（ホストのシェル）でも同じ値を出せることが、この機能の使い道の前提になる。c3c は段ごとの失敗も見るので参照のコマンドより厳しく、成功するときの値は同じ。
- **stamp（inode と ctime）で途中の変更を見る**: 2 回の指紋だけでは、途中で書き換えて元の中身に戻した変更を見分けない（計画レビューの Codex C3）。読み込んだ値と指紋を 1 回の読み取りに結びつけるには `.c3c` の読み方を作り直す必要があり大きいので、2 回の間に何も書き換わっていないことを ctime で確かめる。限界: multigrain timestamps を使わないファイルシステムでの、時刻の刻み（数ミリ秒）より短い間の書き換えと戻し、ctime を更新しないファイルシステム（README の限界に書く）。この限界は、計画レビューの確認限定巡で Codex が残りとして挙げ、jj1xgo が 2026-12-10 に受け入れると決めた（承認者の決定）。
- **置き場の重なりを device と inode でも見る**: パスの比べ方だけでは、ホストの bind mount の別名を見分けない（計画レビューの Codex I1）。source そのものが置き場の途中に載る構成は inode で見分ける。rw の source の中の別のディレクトリが、置き場の途中に bind mount で載る構成は見分けない（README の限界に書く。この限界は、計画レビューの確認限定巡で Codex が残りとして挙げ、jj1xgo が 2026-12-10 に受け入れると決めた〈承認者の決定〉）。
- **新しいセキュリティの主張は足さない**: このファイルは境界でなく、コンテナの中の読む側が自分の起動の名乗りに使う材料のため（Task 3 Step 3）。
- **読む側の変更は別の計画**: c3c の PR のマージの後、渡すファイルの形が決まってから立てる。

## Review Focus

1. **rw のマウントから届く置き場**: `EXTRA_MOUNT` や `SHARED_MOUNT` が state directory やその祖先を指す、置き場への途中の段（symlink や `..`）が rw の中にある、rw の source が置き場の祖先の bind mount の別名である、などで、そのコンテナが自分のファイルの中身を書き換えられないこと（Task 2 の `test_identity_withheld_when_reachable_from_rw_mount`・`test_identity_withheld_when_rw_source_is_bind_alias`）。rw の bind を足したときに検査の一覧から漏れないこと（`test_rw_mount_sources_are_all_checked`）。限界（README に書く）: 見るのはその起動自身のマウントだけで、置き場に届く rw のマウントを持つ別のコンテナが動いている間は、そのコンテナからほかの起動のファイルも書き換えられる。rw の source の中の別のディレクトリが置き場の途中に bind mount で載る構成は見分けない。
2. **注入**: `.c3c/env` やシェルの環境の `C3C_LAUNCH_IDENTITY_FILE`・`C3C_IMAGE_REF`・`RUN_IMAGE_PIN_ARGS` で、渡すファイルや固定する ID を選べないこと（Task 1 の `test_shell_value_cannot_choose_pinned_id`、Task 2 の `test_identity_path_cannot_be_injected`）。
3. **同じプロジェクトの同時の起動**: 2 つ目の起動が 1 つ目のファイルを上書きも削除もしないこと（Task 2 の `test_identity_leaves_other_launch_files`）。
4. **起動の途中の `.c3c` の変更**: 1 回目の指紋の後に `.c3c` が変わったとき、途中で書き換えて元に戻したときも、指紋が `null` になること（Task 2 の `test_identity_fingerprint_null_when_c3c_changes_during_launch`・`test_identity_fingerprint_null_when_c3c_changed_and_restored`）。限界: multigrain timestamps を使わないファイルシステムでの、時刻の刻みより短い間の書き換えと戻し（README に書く。jj1xgo が受け入れると決めた）。
5. **失敗と中断の後のファイル**: 本起動が 0 以外で終わっても、launcher が INT・TERM・HUP を受けても、ファイルの作成の途中で失敗しても、作ってから渡すまでの間に信号を受けても、書き込みに失敗しても、ファイルが残らないこと（Task 2 の `test_identity_removed_after_failed_run`・`test_identity_removed_when_launcher_gets_signal`・`test_identity_removed_when_creation_fails_midway`・`test_identity_removed_when_signal_arrives_before_publish`・`test_identity_removed_when_write_fails`。端末を閉じる場合は Task 4 の実機でも見る）。SIGKILL では残るが、後の起動はそれを使わず、`c3c --clean <dir>` で消える（`test_clean_removes_launch_identity_dir`。README の限界に書く）。

---

### Task 1: すべての本起動をイメージの ID に固定する

**Files:**
- 先に読む: `docs/development-invariants.md` の固定 Compose override の項（39 行付近）と `check_claude_permission_mode_support()` の項（81 行付近）、readonly と `load_env_file()` の順の項（31〜34 行付近）
- Modify: `c3c`
  - `pin_claude_bypass_image()` を `pin_run_image()` に改め、dispatch の `if [[ $BYPASS -eq 1 ]]; then pin_claude_bypass_image; fi`（3686 行付近）を無条件の `pin_run_image` にする。
  - 固定を `--bypass` だけのものと書いている説明を直す: 冒頭の `C3C_IMAGE_REF` の 2 行（29〜30 行付近）、`COMPOSE_OVERRIDE_ARGS` の説明の「RUN_IMAGE_PIN_ARGS で --bypass の run にだけ渡す」（73〜74 行付近）、`check_claude_permission_mode_support()` の上の説明の関数名（1245 行付近）、固定の関数の上の説明（1257〜1264 行付近）、`run_claude_project_preflight` の「--bypass（#278）では、pin_claude_bypass_image() が固定した ID で読む」（1570 行付近）、dispatch の固定の説明（3685 行付近）。
- Modify: `lint.sh`（「--bypass の起動の固定（#278）」の説明〈363 行付近〉を、すべての本起動の固定の説明に直す。検査は変えない）
- 変えない: `compose.image-pin.yml`（Global Constraints）、`docs/superpowers/plans/` の過去の計画
- Modify: `test-build.sh`（ダミー podman の `image inspect`〈838 行付近の `launcher_sandbox_init` の中〉の先頭に、format が `{{.Id}}` を含むときの分岐を足す: `--bypass` の label〈`io.c3c.claude-permission-mode-support`〉も含めば `<ID>|1|3|1`、含まなければ `<ID>` の 1 行を出して exit 0。`<ID>` は `TEST_IMAGE_ID`〈既定は 64 桁の `a`〉。今は `{{.Id}}` に答えず、`--bypass` の format では layout と managed の 2 つの分岐が両方当たって 2 行になる）
- Modify: `tests/test_c3c_launch.py` の `BASH_PODMAN`（python 無しの fake。770 行付近の `image inspect` の `case` の先頭に、上と同じ形の `{{.Id}}` の分岐を足す。`<ID>` は `'ab' * 32`。今は layout の分岐に当たって `3` を返す）
- Modify: `docs/development-invariants.md`（固定 override の項、`check_claude_permission_mode_support()` の項、ID の形の項）、`README.md`（620 行付近の `--bypass` の行、640 行付近の `compose.yml` の段落の `compose.image-pin.yml` の文、874 行付近の「変更後の確認」の起動の固定の文）
- Test: `tests/test_c3c_launch.py`、`tests/test_claude_project_launch.py`、`tests/test_codex_launch.py`（`test_claude_project_launch.py` は `test_codex_launch.py` の `LaunchCase` と fake を使う）

**Interfaces:**
- Produces: `pin_run_image()`（引数なし）。
  - `BYPASS` が 1: 今の `pin_claude_bypass_image()` と同じ（1 回の inspect で ID と 3 つの label を読み、形の検査と label の照合。失敗の ERROR の文面と exit 1 も今と同じ）。
  - `BYPASS` が 0: `podman image inspect --format '{{.Id}}' "$IMAGE_NAME"` の 1 回だけ読む（label は読まない）。番兵で改行 1 つで終わる 1 行だけを受け、`^[0-9a-f]{64}$` を確かめる。inspect の失敗・形の違い・`compose.image-pin.yml` が無いときは、`WARNING: イメージ $IMAGE_NAME の ID を読めないため、起動するイメージを ID に固定せず、名前で起動します（起動の身元情報のイメージ ID は null）。` を出し、`C3C_IMAGE_REF` は空のまま readonly、`RUN_IMAGE_PIN_ARGS=()` で rc 0。
  - 固定できたら `C3C_IMAGE_REF=<ID>`（readonly、export）、`RUN_IMAGE_PIN_ARGS=(-f "$RUN_DIR/compose.image-pin.yml")`、stderr に `INFO: 起動するイメージを ID <64 桁> に固定します。`（今の文面）。
  - Task 2 は、`C3C_IMAGE_REF` が空でなければそれを `image_id` に、空なら `null` にする。

- [ ] **Step 1: 失敗する試験を書く**（今の「固定しない」ことを確かめている試験を、固定することを確かめる形に書き換える）
  - `tests/test_c3c_launch.py` の `test_no_bypass_does_not_pin_even_with_shell_value` を `test_shell_value_cannot_choose_pinned_id` に改める: `--bypass` なしで、シェルに `C3C_IMAGE_REF=evil` と `RUN_IMAGE_PIN_ARGS='-f /evil.yml'` を入れて起動すると、本起動の引数に `compose.image-pin.yml` がちょうど 1 つ、`/evil.yml` が無く、env の `C3C_IMAGE_REF` が `state['image_id']`。`--bypass` ありの後半は今のまま。
  - `test_every_main_run_pins_image_id`（`tests/test_c3c_launch.py`）: `claude`（`--bypass` なし）と `codex` のそれぞれで、本起動に `compose.image-pin.yml` と `C3C_IMAGE_REF == state['image_id']`、`{{.Id}}` を含む inspect がちょうど 1 回でその format がちょうど `{{.Id}}`、stderr に INFO の行。`codex` では Codex の検査用コンテナの引数に `compose.image-pin.yml` が無い。
  - `test_non_bypass_pin_failure_runs_by_name`（`tests/test_c3c_launch.py`）: `--bypass` なしで、`pin_inspect_rc=125`、`image_id` が `'abc'`・`'sha256:' + 'ab' * 32`・`'AB' * 32`、`pin_output` が 2 行、の各場合で rc 0、本起動があり、その引数に `compose.image-pin.yml` が無く、env の `C3C_IMAGE_REF` が空、stderr に `起動するイメージを ID に固定せず、名前で起動します`。
  - `test_check_does_not_pin`: `--check <dir>` と `--check --bypass <dir>` のどちらも `{{.Id}}` の inspect も compose の run もしない（今の `test_check_bypass_does_not_pin` を広げる）。
  - `tests/test_claude_project_launch.py` の 281〜282 行付近と `tests/test_codex_launch.py` の 455 行付近の「固定しない」の assert を、固定した ID が渡る assert に改める（ゲートありの Claude では、検査用コンテナと本起動の両方に同じ `C3C_IMAGE_REF`）。
  - 今の `--bypass` の固定の失敗の試験（`tests/test_c3c_launch.py` の 1440〜1460 行付近の表）は変えない（`--bypass` は今どおり止まる）。
- [ ] **Step 2: 失敗を確かめる**
  Run: `bash -c 'for f in test_c3c_launch.py test_codex_launch.py test_claude_project_launch.py; do PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "$f" -v; done'; ./lint.sh`
  Expected: 赤は `test_shell_value_cannot_choose_pinned_id`・`test_every_main_run_pins_image_id`・`test_non_bypass_pin_failure_runs_by_name`（今は WARNING を出さない）と、書き換えた 2 つのファイルの assert。`test_check_does_not_pin` と既存の試験は PASS。lint は rc 0・警告ゼロ。
- [ ] **Step 3: 実装する**（Files と Interfaces のとおり）。不変条件の固定 override の項は「`compose.image-pin.yml` はすべての本起動と Claude の検査用コンテナの run に渡し、build と Codex の検査用コンテナには渡さない。`--bypass` でない起動で ID を読めなければ渡さずに名前で起動する。`compose.image-pin.yml` のコメントの `pin_claude_bypass_image()` と `:?` の文言は旧名のままで、今の `pin_run_image()` を指す（`ASSET_HASH_TARGETS` に入るので変えない）」に、README の `--bypass` の行と `compose.yml` の段落も同じ意味に直す。README「変更後の確認」の起動の固定の文（874 行付近）は、関数名を `pin_run_image()` に、「`--bypass` では検査用コンテナが固定した ID の label で動くこと、`--bypass` 無しの同じ手順では付け替え先で動くこと（対照）」を「Claude の検査用コンテナは `--bypass` の有無によらず固定した ID の label で動くこと、Codex の検査用コンテナ（固定しない）は付け替え先で動くこと（対照）」に改め、「`--bypass` でない起動で ID を読めないときは名前で起動すること（単体の試験で確かめる）」を足す。
- [ ] **Step 4: 通ることを確かめる**

  **REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging

  Run: `bash -c 'set -e; for f in test_c3c_launch.py test_codex_launch.py test_claude_project_launch.py test_c3c_config.py test_container_paths.py test_md_anchors.py; do PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "$f"; done' && ./test-build.sh --launcher-only && ./lint.sh`
  Expected: 全 PASS、`--launcher-only` の `FAIL=0`、`lint OK`・警告ゼロ。既存の試験や `test-build.sh` の検査が、固定の INFO の行や引数の増加で落ちたら、その場で原因を調べ、検査の意味を変えずに直す（直したことを実行の記録〈executing-plans の ledger〉に書く）。
- [ ] **Step 5: commit**: `git add c3c lint.sh test-build.sh tests/test_c3c_launch.py tests/test_claude_project_launch.py tests/test_codex_launch.py README.md docs/development-invariants.md && git commit -m "feat: すべての本起動をイメージの ID に固定する（#281）"`（`git add -A` は使わない。末尾に attribution の 2 行）。`git diff --stat HEAD~1 -- compose.image-pin.yml docs/superpowers/plans/` が空であること。

### Task 2: 起動の身元情報を作って渡す

**Files:**
- 先に読む: `docs/development-invariants.md` の承認記録のマウントの項（54〜63 行付近）と state directory の項、`c3c` の `home_mount_forms()`・`home_mount_overlap()`・`home_mount_contains()`（2403〜2482 行付近）、`write_codex_record()`（1352 行付近。umask 077・同じディレクトリの mktemp の型）、`clean_project()`
- Modify: `c3c`（冒頭の初期化〈`C3C_IMAGE_REF` の隣に `C3C_LAUNCH_IDENTITY_FILE=""` と export〉、`freeze_project_paths()`〈`LAUNCH_IDENTITY_DIR`〉、新しい関数、dispatch〈`readonly CHECK_MODE` の後で `load_env_file` の前に 1 回目の snapshot、`run_main_compose` の直前に `prepare_launch_identity`〉、`clean_project()`〈置き場を消す〉）
- Modify: `compose.yml`（Global Constraints の行と、その上のコメント）
- Modify: `lint.sh`（基本の compose.yml の `:ro` の検査〈313〜344 行付近の `for target in /etc/c3c/codex-mcp-approved.json …`〉と、codex-preflight を重ねた `:ro` の検査〈345〜351 行付近〉の一覧に `/etc/c3c/launch-identity.json` を足す）
- Test: `tests/test_c3c_launch.py`（自前の fake `PODMAN`）、`tests/test_codex_launch.py`（自前の fake `PODMAN`。Codex の起動の試験はこちら）。どちらも `test-build.sh --launcher-only` が既に名指しで回すファイルなので、登録の変更は要らない。

**Interfaces:**
- Consumes: Task 1 の `C3C_IMAGE_REF`。既存の `PROJECT_NAME`・`PROJECT_CONF_DIR`・`CC_STATE_DIR`・`WORKING_DIR`・`EXTRA_MOUNT`・`SHARED_MOUNT`・`CODEX_DIR`・`C3C_HOME_MOUNT_SOURCE`・`CLAUDE_CONFIG_DIR`（対応は Global Constraints の「rw の source と launcher の値の対応」）、`home_mount_forms()`・`home_mount_overlap()`・`home_mount_contains()`。
- Produces:
  - 定数 `RW_MOUNT_SOURCE_KEYS=(CLAUDE_CONFIG_DIR CONTEXT EXTRA_MOUNT SHARED_MOUNT CODEX_DIR C3C_HOME_MOUNT_SOURCE)`（compose の rw の bind の source に使う変数名。試験が compose と突き合わせる）。
  - `project_config_snapshot()`: 引数なし。`PROJECT_CONF_DIR` について `<指紋> <stamp>`（どちらも 64 桁の 16 進）を 1 行で出して rc 0、取れなければ何も出さずに rc 1。
  - 変数 `PROJECT_CONFIG_SNAPSHOT_AT_LOAD`（`load_env_file` の直前に取った snapshot。取れなければ空。取った後に readonly）。
  - 変数 `LAUNCH_IDENTITY_DIR`（`freeze_project_paths()` で決める置き場。readonly）。
  - `prepare_launch_identity()`: 引数なし。本起動の直前に 1 回呼ぶ。次の順に行い、どの道でも rc 0（起動を止めない）。
    1. 置き場が rw のマウントから届くかを比べる（Global Constraints の「渡さない条件」）。届く・比べられない・`:` か制御文字を含むときは `INFO: 起動の身元情報を渡しません（<理由。届くときは source のキー名>）。` を出し、`C3C_LAUNCH_IDENTITY_FILE` を空のまま readonly にして戻る。
    2. 2 回目の snapshot を取り、1 回目と比べて指紋を決める（Global Constraints の「指紋と stamp を 2 回取る」）。`image_id` は `C3C_IMAGE_REF`（空なら `null`）。
    3. `trap 'cleanup_launch_identity' EXIT` を掛ける。
    4. umask 077 の subshell で `mkdir -p` と `chmod 700`（置き場とその親の `launch-identity`）。`f=$(umask 077; mktemp "$LAUNCH_IDENTITY_DIR/launch.$$.XXXXXX")` でファイルを作り（mode 600）、1 行の書き込み（`printf '%s\n' "$json" > "$f"`）は launcher の本体のシェルで行う（subshell で書くと、launcher が信号で止まって EXIT の trap が消した後に、残った subshell がファイルを作り直しうるため）。起動ごとの別のファイルなので `mv` での置き換えはしない。どれかが失敗したら `INFO: 起動の身元情報を渡しません（ファイルを作れません）。` を出し、空のまま readonly にして戻る（作りかけは EXIT の trap が消す）。
    5. `C3C_LAUNCH_IDENTITY_FILE` にパスを入れて readonly・export し、`INFO: 起動の身元情報を /etc/c3c/launch-identity.json に読み取り専用で渡します（イメージ ID <先頭 12 桁 か なし>、.c3c の指紋 <先頭 12 桁 か なし>）。` を出す。
  - `cleanup_launch_identity()`: 引数なし。`rm -f -- "$LAUNCH_IDENTITY_DIR"/launch."$$".*` で、この launcher の PID の名前のファイルだけを消す（ほかの起動のファイルは消さない）。失敗は WARNING を出すだけで、常に rc 0。EXIT の trap から呼ぶ。

- [ ] **Step 1: 失敗する試験を書く**

  **REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging（下の組み合わせが既存のガードで先に止まるなど、想定と違う結果が出たら、その場で原因を調べて fixture を替える）

  - fake podman: 記録する env のキーに `C3C_LAUNCH_IDENTITY_FILE` を足す。本起動の run（`compose` の `run` で、検査用の override が無いもの）のとき、そのパスが空でなければ、中身・mode（`oct(st_mode & 0o777)`）・存在を記録に入れる。検査用コンテナの run のときに、`state['modify_on_preflight']` があればそのパスへ 1 行足し、`state['restore_on_preflight']` があればそのパスへ別の中身を書いてから元のバイト列に書き戻す。本起動の run のときに、`state['signal_parent']`（`'INT'`・`'TERM'`・`'HUP'`）があれば親（c3c の bash）へその信号を送ってから終わる。
  - 試験の中の参照値は、Global Constraints の参照のコマンドを `subprocess.run(['bash', '-o', 'pipefail', '-c', <参照のコマンドの '...' の中身>, 'sh', <.c3c のパス>])` で実行して取る（試験と同じ PATH で）。
  - 読めないファイルやリンク先の無い symlink の fixture は、c3c がほかで読まない名前（`fp-` で始まる名前）にする（`env`・`packages.txt` などにすると、起動がそこで先に止まる）。mode 000 で読めないことに頼る試験は、`os.geteuid() == 0` のとき skip する。
  - `test_main_run_gets_launch_identity`: `.c3c` に `packages.txt` だけの fixture で `claude` を起動すると、本起動の env の `C3C_LAUNCH_IDENTITY_FILE` が `<HOME>/.local/state/c3c/launch-identity/<PROJECT_NAME>/launch.` で始まる絶対パス、記録した中身が改行 1 つで終わる 1 行で、`json.loads` の結果のキーの並びが `['version', 'image_id', 'project_name', 'project_config_sha256']`、`version == 1`、`image_id == state['image_id']`、`project_name` が本起動の `-p` の値、`project_config_sha256` が参照値、mode が `0o600`。c3c の終了後にそのファイルが無い。stderr に `INFO: 起動の身元情報を /etc/c3c/launch-identity.json に読み取り専用で渡します` を含む。`codex` でも同じ。
  - `test_identity_image_id_null_when_not_pinned`: `--bypass` なしで `pin_inspect_rc=125` のとき、ファイルは渡り、`image_id` が `null`、ほかのキーは値があり、起動は rc 0。
  - `test_preflights_get_no_identity`: Codex の検査用コンテナと、ゲートありの Claude の検査用コンテナの env の `C3C_LAUNCH_IDENTITY_FILE` が空。
  - `test_identity_fingerprint_matches_reference_with_symlinks`: `.c3c` の中に、外のファイルを指す symlink、ディレクトリを指す symlink、入れ子のディレクトリ、空のファイルがあるとき、`project_config_sha256` が参照値。`.c3c` が空のディレクトリのときも参照値で、それが `abcfa6a9d4df344d1781bc2560b5e4cdcae08b39ed303063535e7e1e926a304a`。
  - `test_identity_fingerprint_null_cases`: `.c3c` が無い、リンク先の無い symlink（`fp-broken`）がある、読めないファイル（`fp-unreadable`、mode 000）がある、の各場合で、参照のコマンドの rc が 0 以外であることを先に確かめたうえで、`project_config_sha256` が `null`、ファイルは渡り、起動は rc 0。
  - `test_identity_fingerprint_null_when_a_scan_fails`: PATH の先頭に、カレントディレクトリが `.c3c` で終わるときだけ rc 1 で終わり、ほかは本物の `readlink`（`shutil.which('readlink')` で先に取った絶対パス）に `exec` する fake の `readlink` を置く。`.c3c` に正しい symlink（`fp-link`）があるとき、同じ PATH の参照のコマンドは rc 0 で 64 桁を出す（失敗が隠れることの再現）が、`project_config_sha256` は `null`。
  - `test_identity_fingerprint_null_when_c3c_changes_during_launch`: `codex` で `state['modify_on_preflight'] = <.c3c/packages.txt>` にすると `project_config_sha256` が `null`、stderr に `WARNING: .c3c が起動の途中で変わりました`。
  - `test_identity_fingerprint_null_when_c3c_changed_and_restored`: `.c3c/env` に `TZ=UTC` の 1 行を書いた fixture を作ってから 0.1 秒待って（ctime の刻みを越えるため）、`codex` を `state['restore_on_preflight'] = <.c3c/env>` で起動すると、終了後の参照値は起動の前と同じだが、`project_config_sha256` が `null`、stderr に `WARNING: .c3c が起動の途中で変わりました`。
  - `test_identity_withheld_when_reachable_from_rw_mount`: 次の各場合で、本起動の env の `C3C_LAUNCH_IDENTITY_FILE` が空、置き場に `launch.` のファイルができていない、stderr に `INFO: 起動の身元情報を渡しません（` とその source のキー名、起動は rc 0。`.c3c/env` に `EXTRA_MOUNT=<HOME>/.local/state`、`SHARED_MOUNT=<HOME>/.local`、`codex` で `CODEX_DIR=<HOME>/.local/state`、`<HOME>/.local` を rw の source の中のディレクトリへの symlink にする（途中の段）、`CLAUDE_CONFIG_DIR` を設定せず `<HOME>/.claude` を `<HOME>/.local/state` への symlink にする。（どの組み合わせが既存のガードで先に止まるかは実装者が確かめ、止まるものは同じ source のキーの別の組み合わせに替える。替えたことは実行の記録〈executing-plans の ledger〉に書く。）
  - `test_identity_withheld_when_rw_source_is_bind_alias`: `unshare --user --map-root-user --mount` の中で、`<HOME>/.local` を別のディレクトリ `<tmp>/alias` に `mount --bind` し、`.c3c/env` に `EXTRA_MOUNT=<tmp>/alias` を書いて起動すると、渡さない（パスは重ならず、device と inode で見分ける）。stderr に `EXTRA_MOUNT`。`unshare` か `mount --bind` が使えない環境では、理由を付けて skip する。
  - `test_identity_path_cannot_be_injected`: `.c3c/env` に `C3C_LAUNCH_IDENTITY_FILE=/evil` を書くと許可リスト外の WARNING が出て、本起動には launcher のパス（`/evil` でない）が渡る。シェルで `C3C_LAUNCH_IDENTITY_FILE=/evil` を export し、上の rw の重なりの 1 つで起動すると、本起動の env は空（`/evil` でない）。
  - `test_identity_leaves_other_launch_files`: 起動の前に置き場に `launch.other`（中身 `x`）を作っておくと、本起動に `launch.other` でないパスが渡り、起動の後も `launch.other` がそのまま残る。
  - `test_identity_removed_after_failed_run`: `run_rc=3` で c3c の rc が 3、渡ったファイルが c3c の終了後に無い。
  - `test_identity_removed_when_launcher_gets_signal`: `signal_parent` の各信号で、c3c が 0 以外で終わり、本起動に渡ったファイルが c3c の終了後に無い（計画者が 2026-12-10 に、`trap 'exit 1' INT` と EXIT の trap を持つ bash が、子の実行中に INT・TERM・HUP を受けても EXIT の trap を走らせることを確かめた）。
  - `test_identity_removed_when_creation_fails_midway`: PATH の先頭に、テンプレートに `/launch-identity/` を含むときだけ、本物の `mktemp` でファイルを作ってから rc 1 で終わる fake の `mktemp` を置く（ほかは本物に `exec`）。stderr に `INFO: 起動の身元情報を渡しません（`、本起動の env は空、起動は rc 0、c3c の終了後に置き場に `launch.` のファイルが無い。
  - `test_identity_removed_when_signal_arrives_before_publish`: PATH の先頭に、テンプレートに `/launch-identity/` を含むときだけ、本物の `mktemp` でファイルを作ってから、テンプレートの `launch.<PID>.` の PID（launcher）へ信号を送り、0.5 秒待ってからそのパスを出して rc 0 で終わる fake の `mktemp` を置く（ほかは本物に `exec`）。信号は `TERM`・`INT`・`HUP` のそれぞれ。各信号で、c3c が 0 以外で終わり、本起動が無く、c3c の終了の 1 秒後に置き場に `launch.` のファイルが無い（ファイルを作ってから変数に入るまでの間の中断）。
  - `test_identity_removed_when_write_fails`: fake の `mktemp` が、テンプレートに `/launch-identity/` を含むときだけ、本物の `mktemp` で作ったファイルを mode 400 にしてからパスを出す。`INFO: 起動の身元情報を渡しません（`、本起動の env は空、起動は rc 0、c3c の終了後に置き場に `launch.` のファイルが無い（`os.geteuid() == 0` のときは skip）。
  - `test_identity_withheld_when_dir_cannot_be_made`: 起動の前に `<HOME>/.local/state/c3c/launch-identity` を通常のファイルとして作っておくと、`INFO: 起動の身元情報を渡しません（`、本起動の env は空、起動は rc 0。
  - `test_rw_mount_sources_are_all_checked`: `compose.yml` と `compose.*.yml` を読み、`:ro` の付かない短い書式の bind と、`read_only: true` の無い長い書式の bind の source から `${` の直後の変数名を集めると、`{CLAUDE_CONFIG_DIR, CONTEXT, EXTRA_MOUNT, SHARED_MOUNT, CODEX_DIR, C3C_HOME_MOUNT_SOURCE}` と一致し、`c3c` の `RW_MOUNT_SOURCE_KEYS` の要素の集合とも一致する。
  - `test_check_writes_no_identity`: `--check <dir>` の後に置き場が無い。
  - `test_clean_removes_launch_identity_dir`: 置き場に `launch.1.x` を、別のプロジェクトの置き場にも 1 つのファイルを作っておくと、`c3c --clean <dir>` の後、そのプロジェクトの置き場が無く、別のプロジェクトの置き場は残る。
- [ ] **Step 2: 失敗を確かめる**
  Run: `bash -c 'for f in test_c3c_launch.py test_codex_launch.py; do PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "$f" -v; done'; ./lint.sh`
  Expected: 実装前から PASS してよいのは `test_check_writes_no_identity` と `test_preflights_get_no_identity` だけ（実装前は何も渡さないため）。Step 1 のほかの新しい試験はすべて赤（skip になった試験は理由を控える）。既存の試験は PASS。lint は rc 0・警告ゼロ（`compose.yml` の行はまだ無いので、lint の新しい検査も Step 3 で足す）。
- [ ] **Step 3: 実装する**（Files・Interfaces・Global Constraints のとおり）
  - `project_config_snapshot()` は次の形にする（参照のコマンドと同じバイト列を `sha256sum` に渡すため、`$(...)` が末尾の改行を落とさないよう番兵 `x` を付ける。計画者がこの形で参照のコマンドと同じ値になることを確かめた）。
    ```bash
    project_config_snapshot() {
      (
        set -o pipefail
        local bad links files fp stamp
        CDPATH='' cd -- "$PROJECT_CONF_DIR" >/dev/null 2>&1 || exit 1
        bad=$(find -L . -type l 2>/dev/null && printf x) || exit 1
        [[ "$bad" == x ]] || exit 1
        links=$(find . -type l -print0 2>/dev/null | LC_ALL=C sort -z \
          | xargs -0 -r -I{} sh -c 'printf "%s -> " "$1"; readlink -f -- "$1"' sh {} && printf x) || exit 1
        files=$(find -L . -type f -print0 2>/dev/null | LC_ALL=C sort -z | xargs -0 sha256sum 2>/dev/null && printf x) || exit 1
        fp=$(printf '%s%s' "${links%x}" "${files%x}" | sha256sum) || exit 1
        stamp=$({ find . -printf '%i %C@ %p\0' && find -L . -printf '%i %C@ %p\0'; } 2>/dev/null | LC_ALL=C sort -z | sha256sum) || exit 1
        fp=${fp%% *}; stamp=${stamp%% *}
        [[ "$fp" =~ ^[0-9a-f]{64}$ && "$stamp" =~ ^[0-9a-f]{64}$ ]] || exit 1
        printf '%s %s\n' "$fp" "$stamp"
      )
    }
    ```
  - dispatch の 1 回目は `PROJECT_CONFIG_SNAPSHOT_AT_LOAD=$(project_config_snapshot) || PROJECT_CONFIG_SNAPSHOT_AT_LOAD=""` の後に readonly。
  - 置き場の重なりは、置き場について `home_mount_forms()` を 1 回呼び、`RW_MOUNT_SOURCE_KEYS` の各 source（対応は Global Constraints）を `home_mount_forms()` で解決して、両端どうしを `home_mount_overlap()`、source の両端が置き場の途中の段を含むかを `home_mount_contains()` で比べる（`guard_home_mounts()` と同じ比べ方）。続けて device と inode を比べる。`home_mount_collect()` は使わない（`HOME_MOUNT` 専用の ERROR で止めるため）。
  - JSON は、検査を通した値（16 進・`PROJECT_NAME` の形）だけを `printf` で組む（引用符の扱いが要らない）。
  - `clean_project()` には、承認記録と同じ書き方で `起動の身元情報の置き場を削除します: $LAUNCH_IDENTITY_DIR` と `rm -rf -- "$LAUNCH_IDENTITY_DIR"` を足す。
  - `lint.sh` の承認記録の `:ro` の検査に、この行を足す。
- [ ] **Step 4: 通ることを確かめる**
  Run: Task 1 の Step 4 と同じ。
  Expected: 全 PASS（skip は `unshare` が使えない環境の `test_identity_withheld_when_rw_source_is_bind_alias` と、root で走らせたときの mode 000・mode 400 に頼る場合〈`test_identity_fingerprint_null_cases` の読めないファイル、`test_identity_removed_when_write_fails`〉だけ）、`FAIL=0`、`lint OK`・警告ゼロ。commit は Task 3 の終わりにまとめる。

### Task 3: 不変条件・README・主張の確かめ、commit

**Files:**
- Modify: `docs/development-invariants.md`、`README.md`
- 確かめる: `SECURITY-CLAIMS.md`（`/etc/c3c` と承認記録を前提にした主張の書き方。新しい主張を足すかは下の Step 3）

- [ ] **Step 1: 不変条件を書く**（`docs/development-invariants.md` の承認記録のマウントの項の隣）: `/etc/c3c/launch-identity.json` は `:ro` 必須・launcher だけが値を決める（許可リストに入れない、冒頭で空、値を入れた後に readonly）・本起動だけに渡す・置き場が rw のマウントから届くときは渡さない（パスと device・inode で比べる。`RW_MOUNT_SOURCE_KEYS` は compose の rw の bind と一致させ、試験が突き合わせる）・起動ごとの別のファイル（`launch.<PID>.*`）で本起動の後に消す・EXIT の trap はファイルを作る前に掛け、この後に EXIT の trap を掛け外ししない・`cleanup_launch_identity()` は常に rc 0・指紋の参照のコマンドと段ごとの失敗・指紋と stamp を 2 回取ること・`image_id` は固定できたときだけ・渡すかどうかで起動を止めない・`--clean` が置き場を消す。
- [ ] **Step 2: README を書く**: 「アーキテクチャ」の節（635 行付近）の中に新しい小節「起動の身元情報」を足す。中身は、何のためか、パス、形式、各キー、指紋の参照のコマンド（ホストで同じ値を出せる。c3c は段ごとの失敗も見るので、参照のコマンドが 0 で終わっても `null` になることがある）、stamp、空のファイルと `null` になる場合、限界。限界は次のとおり。
  - 指紋と stamp を取る 2 回の間の変更のうち、multigrain timestamps を使わないファイルシステムで、ファイルの時刻の刻み（数ミリ秒）より短い間に書き換えて戻したものと、ctime を更新しないファイルシステムでの変更は見分けない（Global Constraints の「ctime の刻み」。版やファイルシステムの名前は書かない）。
  - 中身は起動の時点の名乗りで、コンテナの中の状態の検証ではない。起動の後の `.c3c` の変更は表さない（同じプロジェクトのコンテナは `/workspace/.c3c` を書き換えられるが、それは次の起動の指紋に表れる）。
  - 見るのはその起動自身のマウントだけ。置き場に届く rw のマウントを持つ別のコンテナ（その起動では渡さず INFO を出す）が動いている間は、そのコンテナからほかの起動のファイルも書き換えられる。rw の source の中の別のディレクトリが、置き場の途中にホストの bind mount で載っている構成は見分けない（source そのものが置き場の途中に載っている構成は見分ける）。
  - launcher が SIGKILL などで止まるとファイルが残る。後の起動はそれを使わず（起動ごとに新しく作る）、`c3c --clean <dir>` で消える。動いているコンテナに載ったファイルは、そのコンテナが終わるまで見える。
  - `podman exec` で入ったプロセスにも見える。
  - Codex の検査用コンテナは固定の前に名前で起動するので、Codex の承認の確認の間に別の `c3c -b` で作り直すと、検査用コンテナと本起動のイメージが食い違うことがある（今までと同じ。`image_id` は本起動のイメージ）。
  - `--bypass` でない起動でイメージの ID を読めないときは、名前で起動して `image_id` を `null` にする。固定した ID のイメージが本起動の前に消されると、起動は止まる。
  - 新しいセキュリティの主張ではない（`SECURITY-CLAIMS.md` には足さない）。

  `compose.yml` の段落（640 行付近）にこの行を足す。「変更後の確認」（829 行付近）に、`c3c` の身元情報の関数か `compose.yml` のこの行を変えたら、`./test-build.sh --launcher-only` と `./lint.sh` を回し、実機で起動したコンテナの `/etc/c3c/launch-identity.json` が `:ro` で載り、`image_id` が `podman inspect <container> --format '{{.Image}}'`、`project_name` がコンテナ名、指紋がホストで参照のコマンドを実行した値と同じことを確かめる、を 1 段落で足す。
- [ ] **Step 3: 主張を確かめる**: `grep -n "/etc/c3c\|image-pin\|C3C_IMAGE_REF\|:ro\` で渡す" SECURITY-CLAIMS.md` で、承認記録を `:ro` で渡す主張（C-3 の 79〜80 行付近、C-5 の 156〜157 行付近）と、イメージの固定に触れる主張を確かめる。どれもこのファイルとイメージの固定の広がりで文が偽にならなければ直さない（偽になれば同じ commit で直す）。新しい主張は足さない（このファイルは境界でなく、読む側の名乗りの材料のため。README の限界にそう書く）。
- [ ] **Step 4: 確かめる**: `./lint.sh`（Markdown のアンカー検査を含む）で rc 0・警告ゼロ。Task 1 の Step 4 の試験をもう一度すべて通す。
- [ ] **Step 5: commit**: `git add c3c compose.yml lint.sh tests/test_c3c_launch.py tests/test_codex_launch.py README.md docs/development-invariants.md && git commit -m "feat: 起動の身元情報をコンテナへ読み取り専用で渡す（#281）"`（`git add -A` は使わない。`SECURITY-CLAIMS.md` を変えたら add に足す。末尾に attribution の 2 行）。

### Task 4: 実機で確かめる

worktree の `./c3c` で、試験用の小さなプロジェクト（scratchpad に `git init` し、`.c3c/packages.txt` に 1 行を書いたフォルダ。以下 `<dir>`）を使う。起動は jj1xgo に端末で頼み、確かめはホストの `podman` で行う。確かめられなかったものは `not run` と理由を書く。想定と違えば止まって報告する。

- [ ] **Step 1: 渡ること**: jj1xgo が `./c3c claude <dir>` で起動する。ホストで `podman ps --format '{{.ID}} {{.Names}} {{.Image}}'` から本起動のコンテナを特定し、次を確かめる。
  - `podman exec <id> cat /etc/c3c/launch-identity.json` が Global Constraints の形の 1 行。
  - `image_id` が `podman inspect <id> --format '{{.Image}}'` と同じ。
  - `project_name` が、コンテナ名から末尾の `_claude-auth-workspace_tmp<数>` を除いた部分と同じ。
  - `project_config_sha256` が、ホストで Global Constraints の参照のコマンドを `<dir>/.c3c` に実行した値と同じ。
  - 上の 3 つの値を、保守者がホストで今使っている取り方（非公開の引き継ぎのメモにある）でも同じコンテナについて取り、一致する。記録には一致したかだけを書く。
  - `podman exec <id> grep ' /etc/c3c/launch-identity.json ' /proc/self/mountinfo` の行のマウントの選択肢に `ro` がある。
  - `podman exec <id> sh -c 'echo x >> /etc/c3c/launch-identity.json'` が失敗する（`Read-only file system`）。
  - ホストの置き場にファイルが 1 つあり、名前が `launch.<launcher の PID>.` で始まり、mode が 600。
- [ ] **Step 2: 同時の起動**: 1 つ目を動かしたまま、jj1xgo が 2 つ目の `./c3c claude <dir>` を起動する。置き場にファイルが 2 つあり、2 つのコンテナの中身の `image_id` と `project_name` が同じ。2 つ目を終了すると、1 つ目のファイルは残り、1 つ目のコンテナから今までどおり読める。
- [ ] **Step 3: 片付け**: 1 つ目を普通に終了した後、置き場にファイルが無い。もう一度起動し、本起動の中で jj1xgo が端末（ウィンドウ）を閉じたとき（launcher に HUP が届く）にも、少し待ってからファイルが無い（Ctrl-C は本起動の中ではコンテナの中に届くので、ここでは見ない。INT は Task 2 の試験で見る）。
- [ ] **Step 3b: 固定が効いていること**（Step 1 は名前と ID が同じイメージを指すので、固定が無くても通る）: README「変更後の確認」の起動の固定の文（Task 1 で直した後のもの）の手順を、`--bypass` なしで行う。準備として、別の端末で `podman events --filter event=start --format '{{.Name}} {{.Image}}'` を確かめの間だけ流す（止めるときは自分で起動した PID だけを止める）。`<dir>` に未承認の `.claude/settings.json` を置く（ゲートを出すため）。
  - (a) ゲートありの `./c3c claude <dir>` で、events の検査用コンテナと本起動のイメージが、INFO の固定した ID と同じ。
  - (b) ゲートの `[y/N]` で止めている間に、別の端末で普段の c3c の checkout の `c3c -b claude <dir>` を実行して名前を付け替え、すぐ終了する。`podman image inspect --format '{{.Id}}' localhost/<PROJECT_NAME>_claude-auth-workspace` が固定した ID と違うことを控えてから `y` を押す。本起動のイメージが固定した ID（付け替え前）で、`podman exec <本起動> cat /etc/c3c/launch-identity.json` の `image_id` もその ID。
  - (c) 検査用コンテナの起動（`compose run -T`）の直前に名前を別のイメージへ付け替える `podman` の shim（scratchpad に書く）を `PATH` の先頭に置くと、Claude の検査用コンテナは固定した ID の `io.c3c.build-epoch` で動き、対照の `./c3c codex <dir>`（Step 5 の `CODEX_DIR` の行を先に `.c3c/env` に書く）の検査用コンテナは付け替え先の `io.c3c.build-epoch` で動く（どちらも events と `podman image inspect` の label で確かめる）。
  - (d) `.claude/settings.json` の中身を変えて未承認に戻し、(b) と同じく `[y/N]` で止めて名前を付け替え、続けて jj1xgo が `podman rmi <固定した ID>` を実行してから `y` を押すと、`image not known` などのエラーで止まり、launcher が 0 以外で終わり、events に本起動のコンテナが出ない（消せなければ理由を書いて `not run`）。
  - 取り終えたら `.claude/settings.json` を消し、承認記録は `./c3c --clean <dir>` で消す（置き場も消えることを確かめる）。
- [ ] **Step 3c: ctime の刻み**: 試験用のプロジェクト `<dir>` と、普段のプロジェクトと同じファイルシステムの一時ディレクトリ（`mktemp -d -p <HOME>`。終わったら消す）のそれぞれで、ファイルを作り、`stat -c %z` で ctime を読んだ直後に同じバイト列を書き戻して、もう一度 `stat -c %z` を読む、を間を置かずに 20 回続ける。どの回も ctime が変わる（Global Constraints の「ctime の刻み」）。変わらない回があれば、観測を添えて jj1xgo に報告する（README の限界の書き方を決め直すため）。
- [ ] **Step 4: 渡さないとき**: `<dir>/.c3c/env` に `EXTRA_MOUNT=<HOME>/.local/state/c3c/launch-identity/<PROJECT_NAME>`（そのプロジェクトの置き場だけ。Step 1〜3 の後なのでディレクトリはある）を書いて起動すると、stderr に `INFO: 起動の身元情報を渡しません（` と `EXTRA_MOUNT` が出て、`podman exec <id> wc -c /etc/c3c/launch-identity.json` が 0。書いた行は後で消す。
- [ ] **Step 5: Codex と `--bypass`**: `<dir>/.c3c/env` に `CODEX_DIR=<scratchpad の空のディレクトリ（mode 700）>` を書き（認証が無いので Codex 自体は使えないが、コンテナが動けば確かめられる）、`./c3c codex <dir>` と `./c3c claude --bypass <dir>` でも、Step 1 の 1〜3 点目が成り立つ（起動できなければ `not run` と理由）。

### Task 5: 完了の確認と PR

- [ ] **Step 1: rebase と、実装完了時の二重レビュー**（区分が境界のため）: 先に `git fetch origin` し、`origin/main` が進んでいれば rebase して競合（PR #280 の README など）を直し、Task 1 の Step 4 の試験と `./lint.sh` を通し直す。レビューの対象の base（`origin/main` の SHA）と HEAD を記録する。そのうえで、保守者の実装完了時の二重レビューの手順で、Claude → Codex の順に続けて background で起動し、base からの差分を見せる。
- [ ] **Step 2: レビュー結果を受け取って反映する**

  **REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

  初回は Critical・Important の当否も付ける。Critical・Important を直して commit し、確認限定巡を終える。初回の結果は保守者の記録の手順で残す。
- [ ] **Step 3: 完了の確認と取り込みの準備**（Step 2 の修正の後の最新の差分で行う）

  **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

  `./lint.sh`、`./test-build.sh --launcher-only`、README「変更後の確認」節が `c3c`・`compose.yml`・`lint.sh` の変更に求める検証を実行し、結果を記録する（実行できないものは `not run` と理由）。レビューの後に `origin/main` が進んでいたら rebase し、レビューの後に増えた差分（競合の解消を含む）を確認限定巡で確かめる。finishing では「push して PR を作る」を選ぶ。
- [ ] **Step 4: PR**: push は jj1xgo に確かめてから行う。PR の本文の末尾に `— <実効モデル名> (c3c)` の署名と attribution を書き、`Closes #281`。Claude と Codex のレビューの全文を PR コメントに、判定と未対応の Minor を PR 本文に書く。PR コメントに載せる前に、全文からホストの絶対パス・非公開のリポジトリの名前・保守者の非公開の手順の中身を外す（外したことを 1 行添える）。
- [ ] **Step 5: 記録と引き継ぎ**: 計画と実装完了時のレビューの所要・見落とし・巡数・枠の残量を、保守者の記録に事実だけ書く（置き場は非公開の引き継ぎのメモ）。PR 後の二重レビューは、作成に関わっていない対話セッションに引き継ぎで渡す。マージ後に MINOR のタグを提案する（`release-tag` skill）。

---

## 付録 A: Issue の本文

```markdown
## 何をするか

`c3c` が本起動のたびに、ホストで次の 3 つを取ってファイルにし、コンテナの `/etc/c3c/launch-identity.json` に読み取り専用で渡す。

- 起動したイメージの ID（64 桁。起動をその ID に固定できなかったときは `null`）
- プロジェクト名（`PROJECT_NAME`）
- `.c3c` の指紋（中身と symlink の先から取る sha256。取れないとき、起動の途中で変わったときは `null`）

## なぜ

コンテナの中のセッションが、自分の動いているイメージと設定を、ホストに頼らずに名乗れるようにする。今はコンテナの中からイメージの ID と `.c3c` の中身の指紋を確かめる手段がなく、ホストの別の作業で取って突き合わせている。

## 決めたこと

- 承認記録と同じ型（state directory の下のファイルを `/etc/c3c/` に `:ro` で載せる）。値は launcher だけが決め、`.c3c/env` やシェルの環境からは選べない。
- 渡すイメージ ID と実際のイメージが食い違わないよう、`--bypass` だけだったイメージの ID への固定を、すべての本起動に広げる。`--bypass` でない起動で ID を読めなければ、今までどおり名前で起動し、ID を `null` にする。
- 置き場がコンテナの rw のマウントから届くときは渡さない（空のファイル）。渡すかどうかで起動は止めない。
- ファイルは起動ごとに別のもので、本起動の後に消す。検査用コンテナには渡さない。

— <実効モデル名> (c3c)
```

## 承認の直後にすること（計画者）

実装者の指定より前に、計画者が次の順で行う（実装の対象は編集しない）。

1. **Issue を起票する**（jj1xgo が計画を承認したことで、付録 A の本文での起票は承認済み）: `gh issue create -R jj1xgo/c3c --title "起動の身元情報（イメージ ID・プロジェクト名・.c3c の指紋）をコンテナへ読み取り専用で渡す" --label priority-medium --body-file <付録 A の本文を書いた一時ファイル>`。本文の末尾の署名 `— <実効モデル名> (c3c)` は、実効モデルを transcript で確かめて入れる。返ってきた番号（#281）を計画に入れた。
2. **worktree を作る**

   **REQUIRED SUB-SKILL:** Use superpowers:using-git-worktrees

   c3c の checkout で `git fetch origin && git worktree add ../c3c-wt-launch-identity -b launch-identity-281 origin/main`。`git -C ../c3c-wt-launch-identity status --short --branch` が `## launch-identity-281...origin/main` だけであること。
3. **計画を写して commit する**: Issue の番号が決まった後、計画を worktree の `docs/superpowers/plans/2026-12-10-launch-identity-281.md` に写し（番号を入れる）、commit する。公開のリポジトリなので、写すときにホストの絶対パス（ホームの下のパスや一時パス）を `<一時パス>` や worktree の相対パスに置き換え、記録節の一時パスの実体の行を消し、保守者の非公開のリポジトリの名前、非公開の設計メモのパス、保守者の非公開の運用（別の手順・記録・ノート）に触れる文言を外す。レビューの生の出力と版 `plan-initial.md` は、非公開の設計と運用に触れる文言を多く含み、掃除しきれないので公開側には写さず、保守者の非公開の置き場に置く（公開の記録節には `<一時パス>` だけを残す）。
4. **非公開の引き継ぎのメモを書く**: この計画に書かない保守者の非公開の手順（Task 4 Step 1 の今の取り方、Task 5 のレビューを起動する前の確かめ、記録の置き場）を、計画を渡すための非公開の引き継ぎのメモに書く。

## 計画レビューの記録

- Self-Review: Task 2 の Interfaces に `cleanup_launch_identity()` が無かったのを足した。advisor の指摘で、Task 0 を「承認の直後にすること」へ移し、固定が効いていることの実機の確かめ（Task 4 Step 3b）、信号の試験、別のコンテナの rw のマウントの限界、`/dev/null` が載ること、計画者の判断の節を足した
- 版: `plan-initial.md` `<一時パス>`
- Claude（claude-opus-5-5、session `9fccfe9d-416d-462d-a257-d3d287bce9a5`、所要 444 秒）: 修正後に渡せる。生の出力 `<一時パス>`
  - I1 関数名の一括置換の指示が、変えない `compose.image-pin.yml` と過去の計画に当たり、古い説明が Files に無い → 採用（直す場所を名指しし、`compose.image-pin.yml` の旧名は不変条件に注記。Codex M2 と同じ指摘）
  - I2 python 無しの fake（`BASH_PODMAN`）と `test-build.sh` のダミーが `{{.Id}}` に正しく答えず、既存の試験が落ちる → 採用（両方に `{{.Id}}` の分岐を先に足す。Task 1 Step 4 に既存の試験が落ちたときの扱いと systematic-debugging）
  - I3 rw の source の変数の対応が曖昧で、`CLAUDE_CONFIG_DIR` が未設定のとき `~/.claude` が比較から落ちうる → 採用（Global Constraints に対応を書き、`~/.claude` の symlink の場合の試験を足した）
  - M1 EXIT の trap の中の失敗で終了コードが変わりうる → 採用（`cleanup_launch_identity()` は常に rc 0）
  - M2 systematic-debugging の指定が無い → 採用（Task 1 Step 4、Task 2 Step 1）
  - M3 `test_preflights_get_no_identity` は実装前も通る → 採用（Task 2 Step 2 の Expected を直した）
  - M4 `--clean` が置き場を消さない → 採用（`clean_project()` に足し、試験を足した）
  - M5 Task 4 Step 4 のマウントがほかのプロジェクトのファイルまで見せる → 採用（そのプロジェクトの置き場だけにした）
  - M6 Task 4 Step 5 の Codex が `CODEX_DIR` 無しで止まる → 採用（専用の空のディレクトリを書く）
  - M7 root では mode 000 が読める、fixture の名前が c3c の読むものと重なりうる → 採用（euid 0 では skip、名前を `fp-` で始める）
  - M8 PR コメントのレビュー全文にホストのパスが入りうる → 採用（Task 5 Step 4 で外す）
  - M9 Codex の検査用コンテナは固定の前に名前で起動する → 採用（範囲は変えず、README の限界に書く）
- Codex（gpt-6.2-sol、所要 176 秒）: 見直しが必要。生の出力 `<一時パス>`
  - C1 `--bypass` でない起動が、ID を読めないだけで止まる（設計は「取れなかった項目は取れなかったと書いて起動を続ける」）→ 採用（`--bypass` でない起動は WARNING を出して名前で起動し、`image_id` を `null`。`--bypass` は今どおり止まる）
  - C2 参照のコマンドは途中の走査の失敗を隠し、有効なハッシュとして渡る → 採用（c3c は段ごとに終了コードを確かめる。成功時の値が同じことを計画者が 4 つのディレクトリで確かめた。`readlink` を失敗させる試験を足した）
  - C3 2 回の指紋が同じでも、途中で書き換えて戻した変更を見分けない → 採用（inode と ctime の stamp も 2 回比べる。残る限界を README に書く）
  - I1 パスの比べ方はホストの bind mount の別名を見分けない、別のコンテナの限界が README の Step に無い → 採用（device と inode の比べ方と、`unshare` の試験を足した。見分けない構成と別のコンテナを README の限界に書く）
  - I2 `mktemp` から trap までの間の中断でファイルが残る、「どのコンテナにも載らない」は誤り → 採用（trap を先に掛け、`launch.<PID>.*` を消す。README の文を直した。作成の途中の失敗と、置き場を作れないときの試験を足した）
  - I3 実機の手順で検査用コンテナの固定を確かめられず、固定した ID を消したときの確かめが無い → 採用（README「変更後の確認」の shim と削除の手順を `--bypass` なしで行う Step 3b に改めた）
  - I4 空の `.c3c` の期待値と Task 2 Step 2 の Expected が誤り、今の取り方との突き合わせが無い → 採用（値を書き、試験を分け、Expected を直し、Task 4 Step 1 に突き合わせを書いた）
  - I5 PR 前のレビューの後の rebase で、レビューした差分と PR の差分が食い違いうる → 採用（rebase をレビューの前へ移し、base と HEAD を記録する。後で変わったら確認限定巡で確かめる）
  - I6 公開へ写す計画に、非公開の手順との対応、レビューの前の内部の照合、非公開の記録先が残る → 採用（計画から外し、非公開の引き継ぎのメモに書く手順を足した）
  - M1 `--bypass` でない起動は `{{.Id}}` だけを読めばよい → 採用
  - M2 関数名の一括置換の指示が、変えないファイルにも当たる → 採用（Claude I1 と同じ）
  - M3 `using-git-worktrees` を worktree を作る Step へ、systematic-debugging を Task 1・2 へ → 採用
- 確認限定巡 1: Codex（C1〜C3・I1〜I6、所要 71 秒）→ C1・C2・I3・I4・I5 は直った。C3・I1・I2・I6 は直っていない、見直しが必要。生の出力 `<一時パス>`
  - C3 multigrain timestamps の無い環境では、時刻の刻みの中の書き換えと戻しが残り、`.c3c/env` の読み込みと指紋が同じ取得に結びついていない。受け入れる判断も無い → 限界として受け入れる（jj1xgo が 2026-12-10 に決定。深刻度: Critical → 受け入れた限界（jj1xgo の判断、2026-12-10。理由: 選んだ選択肢の説明のとおり、起きるには刻みの粗い環境で別のプロセスが数ミリ秒のうちに書き換えて戻す必要があり、読む側はもともとコンテナの中のセッションを信頼しているので、失うものは小さい）。`.c3c/env` を 1 回だけ読む形への作り直しはしない）。計画者は、試験の対象を `.c3c/env` に替え、刻みの振る舞いを Global Constraints に書き、このホストで確かめる Task 4 Step 3c を足した
  - I1 rw の source の配下の別名（bind mount）から置き場へ届く構成で渡しうる → 限界として受け入れる（jj1xgo が 2026-12-10 に決定。深刻度: Important → 受け入れた限界（jj1xgo の判断、2026-12-10。理由: 選んだ選択肢の説明のとおり、ホストの利用者が自分で作る珍しい構成でしか起きず、コンテナの中からは作れず、読む側はもともとコンテナの中のセッションを信頼しているので、失うものは小さい）。マウント表で比べる処理は足さない。README の限界に書く）
  - I2 作ってから渡すまでの間の信号と、書き込みの失敗の試験が無い → 採用（2 つの試験を足した。確かめる途中で、subshell で書くと信号で止まった後に作り直しうることに計画者が気づき、書き込みを本体のシェルへ移した）
  - I6 記録節に、保守者の非公開の記録の手順が残る。写すときに非公開の運用の文言まで外す条件が無い → 採用（記録節の行を一般の書き方にし、生の出力と版は公開側に写さないことにした）
- 確認限定巡 1: Claude（I1・I2・I3、`--resume`、所要 23 秒）→ すべて直った、実装に渡せる。生の出力 `<一時パス>`
- 確認限定巡 2: Codex（I2・I6、所要 29 秒。C3・I1 は jj1xgo の決定で対象外）→ どちらも直った、実装に渡せる。生の出力 `<一時パス>`
- 確認限定巡 2 の後の計画者の直し（advisor の指摘。設計は変えていない）: multigrain timestamps の文を、計画者がカーネルの文書を読んで確かめた範囲に狭めた（版とファイルシステムの名前を外した）。README の限界と Review Focus 4 をその書き方にそろえた。Task 2 Step 4 の skip の一覧に `test_identity_removed_when_write_fails` を足した。実効モデルを transcript で確かめた（claude-opus-5-5）
- 初回の結果は、承認の直後に保守者の記録の手順で残す（Plan Mode の中では計画ファイルにしか書けないため）。

区分: 境界（コンテナへ新しいマウントを足し、すべての本起動の起動の仕方〈イメージの ID への固定〉を変える。読む側がこのファイルを名乗りの根拠に使う）
推奨実装: Opus（判定順の 3 に当たる: 置き場の重なりの判定〈symlink と `..` の途中の段、device と inode〉、同じプロジェクトの同時の起動、起動の途中の `.c3c` の変更など、境界の場合が多い。セキュリティ境界を含むので Sonnet でなく Opus。判定順の 4〈host でしか成立しない〉にも当たるが 3 が先。Codex にしない理由は、Task 4 の実機の確かめで jj1xgo に起動を頼みながら進めるため）
実装: Opus（jj1xgo 指定、2026-12-10）

## 実装の記録

計画からの逸脱と、実装完了時の二重レビューで変えた点。

- 信号の trap（commit 3fd9d6d）: 計画は EXIT の trap だけだったが、Task 4 Step 3 の実機で、端末を閉じると launcher に SIGHUP が続けて 2 回届き、bash の既定の処理では 2 回目で EXIT の trap を走らせずに死んでファイルが残った。HUP・INT・TERM の trap（先頭で信号を無視にしてから exit）と、後始末の先頭での無視を足した。試験は、間隔をずらして 2 回送るものと、後始末の途中に送るもの。端末を閉じてもコンテナが残ることがある件は #281 より前からあるもので、#282 に分けた。
- stamp に `.c3c` への道筋を足した（Codex I1）: Global Constraints の「2 回の stamp が同じなら、その間に読んだ `.c3c` は指紋を取った中身と同じ」は、`.c3c` 自体やその途中の symlink を張り替えて戻す変更を見ていなかった。`project_config_chain()` が、プロジェクトのパスの先頭から `.c3c` の実体まで 1 段ずつ辿り、symlink は inode・ctime・リンク先を、ディレクトリは inode（プロジェクトとその上でないものは ctime も）を出す。stamp はその一覧と中の項目の一覧をつないだもの。入る前と後の道筋と、`cd -P` で入った先を照らす。指紋のバイト列は変えていない。残る限界（プロジェクトとその上の実体のディレクトリを名前の変更で入れ替えて戻すもの）は README に書いた。
- 信号を受けたときの振る舞いをそろえた（Codex I2・Claude M1）: launcher にだけ信号が届いたとき、本起動のコマンドが終わるまで launcher が待つ。2026-12-11 に jj1xgo がこの振る舞いを残すと決めた。信号の trap を、渡すかどうかによらず最初に掛け、ファイルを作る段に入った起動だけが消す（`LAUNCH_IDENTITY_CREATING`）。終了コード（HUP 129・TERM 143・INT 1）と、子が残る形を試験で固定した。
- 引数なしの `--clean` も置き場を消す（Claude M4）。
- `compose.image-pin.yml` が無いときは、Task 1 の Interfaces の「名前で起動」の道には届かず、境界アセットのハッシュの段で起動が止まる（Claude M6 の試験を書いて分かった。試験はこの振る舞いを確かめる形にした）。

PR 後の二重レビューで変えた点（5822f7a の後）。

- stamp に `.c3c` の中の symlink の先の道筋を足した（Codex I1）: `.c3c/env -> ../hop` の `hop` や、`.c3c/env -> ../conf/env` の `conf` のように、`.c3c` の中の symlink が `.c3c` の外を通るとき、その途中の段を張り替えて戻す変更を見ていなかった。`.c3c` の中で辿れる symlink（`find -L . -xtype l`。symlink にしたディレクトリの中のものを含む）ごとに、`project_config_chain()` でプロジェクトのパスから行き着く先まで辿った一覧を stamp に足した（`project_config_chain()` は、最後の段に限りファイルなども受け付ける）。指紋のバイト列は変えていない。symlink の先が出入りの多いディレクトリを通ると、`.c3c` が同じでも `null` になりうる（README に書いた）。
- 1 回目の snapshot を、`.c3c/env` を読むかの判定（`ENV_FILE`）の前へ動かした（Codex I2）。判定と 1 回目の間にできた env を、読まないのに指紋に含めていた。
- 置き場の `launch-identity` と `<PROJECT_NAME>` の段で symlink を辿らない（Codex I3。jj1xgo が 2026-12-11 にこの PR で直すと決めた）: 作る・`chmod`・後始末・`--clean <dir>` を、`launch_identity_enter()` で state ディレクトリから 1 段ずつ、lstat でディレクトリと確かめた段に入り、入った先の device と inode を照らしてから相対パスで行う。bash 5.3 の `cd -P` は、パスを文字列で解決してから元の名前で `chdir` し、`$PWD` にはその文字列を入れる（strace で確かめた）ので、`$PWD` は照合に使わない。`launch_identity_check_dir()` は 2 つの段が symlink なら理由を付けて渡さない。1 行の書き込みと compose の bind は絶対パスのままで、置き場に届く rw のマウントを持つ別のコンテナが動いている間の向け替えは README の限界に足した。main の MCP 承認の置き場の同じ型は #284 に分けた。
- rw の bind のパーサー（試験の側）が、`volumes:` と同じインデントのリストと行末のコメントを読み、流れの書式と引用した `type` を止めるようにした（Codex M1）。
- 不変条件の文書を、PR 前の直し（道筋、引数なしの `--clean`、trap の位置と `LAUNCH_IDENTITY_CREATING`）と上の直しに合わせた（Claude M1・Codex M2）。

PR 後の確認限定巡で変えた点（4549074 の後。直したのは PR 後の Claude 側の対話セッションで、どちらも Minor。jj1xgo が 2026-12-11 にマージ前に直すと決めた）。

- rw の bind のパーサー（試験の側）が、`volumes:` と同じインデントで項目の `-` だけを 1 行に置く書き方を、volumes の中として読んで止めるようにした（Codex M1 の残り。同じインデントの項目を `- ` で始まる行だけで見分けていて、`-` だけの行で volumes を抜けて黙って読み落としていた）。
- 不変条件の文書の、直す前の絶対パスの `mktemp` の形を、`launch_identity_enter()` で入った先の相対の名前に直した（Claude m1）。
