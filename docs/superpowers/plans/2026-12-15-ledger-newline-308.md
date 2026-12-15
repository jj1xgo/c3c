# パスに改行があっても起動台帳とほかのプロジェクトを巻き込まない（#308）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

`c3c --clean <dir>` は、起動台帳（`~/.local/state/c3c/projects`。1 行に 1 つのパス）から対象の行を `grep -vxF -- "$WORKING_DIR"` で除く。パスに改行があると grep が改行で区切った複数の語として扱い、別のプロジェクトの行まで消す（#308）。通常起動の記録（`record_project_in_ledger()`）も同じ形で、台帳に 2 行以上に割って書きうる。さらに、実在するディレクトリの解決（`resolve_project_directory()`・`check_one_project()`）は `$(cd … && pwd -L)` で、名前の末尾が改行のディレクトリ `a⏎` を `a` と取り違える（Issue に無い抜け。設計で確かめた）。jj1xgo が 2026-12-15 に「台帳だけ飛ばす」を選び、設計を承認し、`--check` の取り違えも一緒に直すと決めた。

**Goal:** 改行を含むパスで、台帳に触れず（WARNING を出す）、末尾の改行を落として別のディレクトリと取り違えないようにし、直す前の形で落ちる試験で確かめる。

**Architecture:** `c3c` の 4 か所だけを変える。解決の 2 か所は `--check` の既存の番兵（`printf '%s.' "$PWD"` の後で `.` を外す。3537〜3546 行目）と同じ形にする。台帳の 2 か所は、`WORKING_DIR` に改行があれば台帳の読み書きの前に WARNING を出して飛ばす。試験は `test-build.sh` のランチャーの試験（ダミー podman）に関数を 1 つ足し、ダミー podman に compose の環境を NUL 区切りで残す記録を 1 つ足す。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、`test-build.sh` のランチャーの試験（`launcher_sandbox_init`・`run_launcher`・`check`）。

**Spec:** `docs/superpowers/specs/2026-12-15-ledger-newline-308-design.md`（ブランチ `worktree-ledger-newline-308` の ce2110c。`--check` の分は承認の後に追記する〈Task 1 Step 0〉）

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/ledger-newline-308`（c3c の checkout からの相対。ブランチ `worktree-ledger-newline-308`、基点 3f2a434）。`~/Projects/c3c` の checkout を切り替えない（`~/bin/c3c` がそこを指す）。
- `c3c` を変える前に `docs/development-invariants.md` の 28 行目（state directory。通常起動は台帳の記録で新しい state を作る）、30 行目（起動台帳と `clean_project()` の書き換え）、31 行目（ディレクトリ解決。「同じ述語を足すときは両方に足す」）を読む。
- WARNING の文（逐語。どちらも標準エラー出力へ。パスそのものは出さない〈改行で表示が割れるため〉）。`set -e` の下なので、どちらも `echo "…" >&2 || true` の形にする（標準エラー出力が閉じていても後の清掃・起動を止めない）:
  - `--clean`: `WARNING: 対象のパスに改行が含まれるため、起動台帳（1 行に 1 つのパス）には触れずに飛ばします: $CC_LEDGER_FILE`
  - 通常起動: `WARNING: 対象のパスに改行が含まれるため、起動台帳（1 行に 1 つのパス）に記録しません。引数なしの --check の一括診断の対象になりません。`
- `--clean` の WARNING は台帳のファイルがあるときだけ出す（無ければ飛ばすものが無い）。通常起動の WARNING は台帳の有無によらず出す（記録すれば作るため）。
- 台帳を飛ばしても終了コードは変えない（`--clean` は 0、通常起動は止めない）。`clean_project()` の飛ばしの判定は `#309` の `defer_hup_term`・subshell の外に置き、飛ばすときは `defer_hup_term` を呼ばない。
- `record_project_in_ledger()` の改行の判定は、`mkdir -p "$CC_STATE_DIR"` と `chmod 700` の後、`grep` の前に置く（不変条件 28 行目の、通常起動が新しい state を作る前提を崩さない）。
- 解決の 2 か所は、番兵を外した後に今の「絶対パスでなければ止める」判定を置く（#122・#127 の `.`・`..` の扱いを変えない）。`cd` の標準出力を捨てる `>/dev/null` と `2>&1` は今のまま残す（`CDPATH` で出る行を拾わない）。
- 新しい変数を足したら、冒頭の内部の変数の名前の一覧（#292）にも足し、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v` で一致を確かめる（この計画は新しい変数を足さない見込み）。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す（root `AGENTS.md`）。このホストで回すので、Expected は rc 0 で、WARN・SKIP・ERROR の行が無いこと。SKIP が出たら、その検査を `not run` として理由と一緒に報告する。
- 日本語で書く（README「表記」節）。
- 範囲の外（README と PR 本文に書く。直さない）:
  - 古い版が 2 行以上に割って書いた台帳の行を直すこと（ふつうの行と見分けられない）。
  - 改行を含むパスでの起動そのものを断ること（案 B）。
  - 最後の成分の途中に改行がある名前（`…/a⏎b`）: `compute_project_name()` の `sed` が行ごとに処理するのでプロジェクト名に改行が残り、起動の身元情報の検査（`entrypoint.sh` の入口の正規表現）に通らない。今からある制限で、この計画では変えない（Sol I1・Astra M4。Task 2 Step 6 で別の Issue にするかを jj1xgo に聞く）。
  - `--check <dir>` のイメージ診断のヘルパー（`project-images.py`）は改行を含むパスを拒否して非 0 にする（今からの作り。個別のディレクトリの診断は正しい対象で続く）。
  - 重なりを警告する検査 3 か所（`c3c` の 1818 行目付近の `~/.claude` の読み取り専用の保護、2069 行目付近の `AGENTS_DIR`、2344 行目付近の `HOME_MOUNT`〈`home_mount_forms`〉と作業ディレクトリの重なり）は `WORKING_DIR` を `$(cd … && pwd -P)` で取り直すので、直した後も末尾の改行が落ち、改行の無い同名のディレクトリを見る（WARNING を出すかどうかだけで、起動は止めない）。jj1xgo が 2026-12-15 に AskUserQuestion で「範囲の外で別の Issue」を選んだ（承認の前の最後の確認で advisor が見つけた）。この計画では直さず、Task 2 Step 6 で新しい Issue に起こす。
- Task 1 の Step 2 と Step 5 で結果が Expected と違ったら（直す前なのに通る、直した後に落ちる、通常起動が rc 0 まで届かない、など）、先へ進まずに止まって jj1xgo に報告する。
- commit: この計画の承認を、計画に書いた commit（設計の追記、計画と計画レビューの資料の保存、Task 1 Step 6、Task 2 Step 3 のレビューの直し）の確認とする（c3c の `.claude/AGENTS.md` の「確認なしに自動コミットしない」）。push は別に jj1xgo に確かめる。
- 計画の置き場: 承認の後、この計画を `docs/superpowers/plans/2026-12-15-ledger-newline-308.md` に、計画レビューの版と生の出力を `docs/superpowers/plans/2026-12-15-ledger-newline-308/` に写し（ホストの絶対パスを外す）、ブランチに commit する（c3c の `.claude/AGENTS.md`）。
- subagent-driven-development で実装するときは、Task 2 の Step 3 以降（レビュー、記録、push、PR、handover）はコントローラが行い、実装担当のサブエージェントに渡さず、外したことを台帳に Ruling で書く（グローバル指示）。

## Review Focus

- 末尾が改行のパスが下流に届く: 直した後は `a⏎` がそのまま compose の `CONTEXT`・プロジェクト名の hash に渡る。T3 で compose に渡る `CONTEXT` をバイト単位で照合する（`compose-env0` の NUL 区切り）。実 Podman での起動は `not run`（理由: ダミーで compose に渡る値までを確かめ、実 Podman のマウントは改行を含むディレクトリで実際に起動する場面が無い）として PR 本文に書く。
- 削除済み cwd の `.`・`..`（#122・#127）と `CDPATH`: `pwd -L` を `$PWD` に替える回帰。既存の `run_missing_directory_launcher_tests`（`.`・`..`・`logical_cwd`・`logical_parent`）と `tests/test_project_images.py` の `test_launcher_cdpath_does_not_corrupt_resolved_path`（`--check` の CDPATH）を `--launcher-only` で回し、通常起動の CDPATH は T5 で見る。
- 改行の無いパス: 今までどおり（台帳の記録・削除、WARNING なし）。T3 の対照（`a` の通常起動）と、既存の `run_clean_ledger_launcher_tests` の `--clean` に WARNING が出ないことで見る。
- 標準エラー出力が閉じているとき: `--clean` は WARNING の書き込みの失敗で止まらず `podman image prune` まで進む（T1b）。通常起動は、台帳の記録の関数が止まらずに戻ることを抽出して確かめる（T2b。通常起動の全体は、台帳の後のほかの出力で今も止まる。範囲の外）。
- 通常起動の記録の飛ばしで state directory を作らなくなる回帰: 判定の位置（`mkdir` の後）を PR 前レビューで確かめる項目にする。
- 末尾の改行を下流がもう一度落とす箇所: 重なりの検査 3 か所は範囲の外（Global Constraints）。それ以外に `WORKING_DIR` をコマンド置換で取り直して比べる箇所が無いかを PR 前レビューで確かめる項目にする（計画者が `grep -n 'WORKING_DIR' c3c` で見たコマンド置換は 559・595・599・2396・2398・3243・3405 行目と、`for other in "${WORKING_DIR:-}"` の 3 か所）。

---

### Task 1: 改行を含むパスの解決と台帳（#308）

**Files:**
- Modify: `c3c`（`resolve_project_directory()` 559 行目とその上の注釈 544〜553 行目、`clean_project()` 494〜541 行目、`record_project_in_ledger()` 697〜711 行目、`check_one_project()` 3243 行目と 3250 行目の注釈）
- Modify: `test-build.sh`（ダミー podman の compose の分岐〈820〜823 行目〉、`launcher_sandbox_reset_records`〈858 行目〉、`run_clean_ledger_launcher_tests` の umask ループの `check`、新しい関数 `run_ledger_newline_launcher_tests` と `run_launcher_tests` の呼び出し列〈1190 行目の `run_missing_directory_launcher_tests` の直後〉）
- Modify: `README.md`（96・186・906 行目）、`docs/development-invariants.md`（30・31 行目）
- Modify: `docs/superpowers/specs/2026-12-15-ledger-newline-308-design.md`（Step 0 の追記）

**Interfaces:**
- Produces（`test-build.sh`）:
  - ダミー podman は compose の呼び出しのたびに、今の `compose-env` に加えて `env -0 > "$root/compose-env0"` で最後の呼び出しの環境を NUL 区切りで残す。`launcher_sandbox_reset_records` が `compose-env0` も消す。
  - `run_ledger_newline_launcher_tests()`（引数なし）。上に `# shellcheck disable=SC2016`。`launcher_sandbox_init` で隔離し、`ledger="$home/.local/state/c3c/projects"` を決めて `mkdir -p "$(dirname "$ledger")" "$home/.local/state/c3c/mcp-approvals"` を作り、`run_missing_directory_launcher_tests` と同じ shim（`podman` を `base-podman` に移し、引数を `$HOME/podman-args` に追記してから exec する）で包み、最後に `launcher_sandbox_cleanup` で片付ける。

- [ ] **Step 0: 設計への追記と、直す前の控え**

設計の「決めたこと」に 4 として「`check_one_project()`（`--check <dir>`）も 1 と同じ番兵で解決する。jj1xgo が 2026-12-15 に AskUserQuestion で『一緒に直す』を選んだ（計画づくりの途中に advisor が見つけた）」を足し、「今の作り」に 3243 行目の同じ形を 1 行足し、`pwd -L` の行番号を 559 に直す。続けて「承認の後の追記」の節を足し、計画レビューから Claude Opus 5.5 が足した次の点を、jj1xgo が決めたこととは分けて書く: `--clean` の WARNING は台帳があるときだけ出す、WARNING は `|| true` で出力の失敗で止めない、最後の成分の途中の改行・`--check` のイメージ診断・重なりの検査 3 か所は範囲の外（重なりの検査は jj1xgo が 2026-12-15 に「範囲の外で別の Issue」を選んだ）。`git add -- <設計> && git commit -m "docs: #308 の設計に --check の分と承認の後の追記を足す" -- <設計>`。

直す前の `./lint.sh` と `./test-build.sh --launcher-only` を回し、rc、WARN・SKIP の行、`[FAIL]` の行の一覧（`grep -F '[FAIL]'`。試験の結果の行は `printf "  %-52s[FAIL]"` の形）を控える（Step 2・5 で元からの失敗と区別する）。

- [ ] **Step 1: 試験を書く**

名前の取り出しは既存と同じ `x=$(sed -n 's/^PROJECT: //p' <<<"$out")` の形にする（関数の中に関数を定義しない）。各ケースの後に `printf '%s\n' "$out" >> "$LOG_FILE"` を書き、台帳を比べるケースは続けて `{ echo "rc=$rc"; diff "<控え>" "$ledger"; } >> "$LOG_FILE" 2>&1 || true` で差分も残す（Step 2 で落ちた理由をログで読むため）。c3c を 1 回呼ぶ直前に、毎回 `rm -f "$home/podman-args"` を書く（T3 の中の対照の起動と `--clean` の間も含む。shim は追記するため）。「`rmi` の対象が img」は、`podman-args` で `rmi` の行のすぐ次の行が img であること（`awk -v img="$img" 'p=="rmi" && $0==img {f=1} {p=$0} END {exit !f}' "$home/podman-args"` の形）で見る。新しい `check` の文言は逐語:

- T1 途中の改行の `--clean`: `d="$root/one"$'\n'"$root/two"; mkdir -p "$d"`。台帳を `printf '%s\n' "$root/one" "$root/two" "$root/keep"` で作って 600 にし、`cp` で控える。`out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --clean "$d" 2>&1) && rc=0 || rc=$?`。名前を n1 に取る。
  - `check "改行を含む実在パスの clean は台帳に触れない（#308）"`: rc 0、台帳が控えと `cmp` で同じ、出力に `WARNING: 対象のパスに改行が含まれるため、起動台帳（1 行に 1 つのパス）には触れずに飛ばします` を含む、`compgen -G "$ledger.tmp*"` が無い。
  - `check "改行を含む実在パスの clean も自分のイメージは清掃する（#308）"`: n1 が空でなく、`rmi` の対象が `localhost/${n1}_claude-auth-workspace` で、`podman-args` に `prune` の行がある。
- T1b 標準エラー出力を閉じた `--clean`: 台帳を控えの中身に戻し、`out=$(env -i … "${SCRIPT_DIR}/c3c" --clean "$d" 2>&-) && rc=0 || rc=$?`。
  - `check "標準エラー出力が閉じていても改行を含む実在パスの clean は最後まで進む（#308）"`: rc 0、`podman-args` に `prune` の行がある、台帳が控えと同じ。
- T2 途中の改行の通常起動: 台帳を `printf '%s\n' "$root/keep"` にして控え、`proj="$d"; run_launcher`。
  - `check "改行を含む実在パスの通常起動は台帳に記録しない（#308）"`: rc 0、台帳が控えと同じ、出力に `WARNING: 対象のパスに改行が含まれるため、起動台帳（1 行に 1 つのパス）に記録しません。` を含む。
- T2b 標準エラー出力を閉じた記録の関数: 通常起動そのものは、台帳の後のほかの出力（`prepare_launch_identity()` の `INFO` など）で標準エラー出力が閉じていれば止まる（今からの作り。Sol の確認限定巡 2）ので、`record_project_in_ledger()` だけを抽出して確かめる（既存の `run_project_dir_launcher_tests` の N9 と同じ形）。台帳を控えの中身に戻し、`fn=$(sed -n '/^record_project_in_ledger()/,/^}/p' "${SCRIPT_DIR}/c3c")`、`check "T2b: record_project_in_ledger() を抽出できる" [ -n "$fn" ]`、`got=$(bash -euo pipefail -c "$fn"'
CC_STATE_DIR="$1"; CC_LEDGER_FILE="$1/projects"; WORKING_DIR="$2"
record_project_in_ledger 2>&-; echo reached' _ "$(dirname "$ledger")" "$d") || true`。
  - `check "標準エラー出力が閉じていても改行を含むパスの台帳の記録は止まらずに戻る（#308）"`: `got` が `reached`、台帳が控えと同じ。
- T3 末尾の改行の取り違え: `mkdir -p "$root/a/.c3c" "$root/a"$'\n'`。`proj="$root/a"; run_launcher` で名前を na に取る。
  - `check "末尾改行の対照: 改行の無い同名の通常起動は台帳に記録し WARNING を出さない（#308）"`: rc 0、na が空でない、台帳に `$root/a` の行がある（`grep -qxF`）、出力に `改行が含まれるため` を含まない。
  - `$home/.local/state/c3c/mcp-approvals/$na` にダミーの承認の記録を置き、台帳を控える。`--clean "$root/a"$'\n'` を実行し、名前を nc に取る。`check "末尾が改行のディレクトリを改行の無い同名と取り違えて清掃しない（#308）"`: rc 0、nc が空でなく na と違う、`rmi` の対象が `localhost/${nc}_claude-auth-workspace` で、`podman-args` に `localhost/${na}_claude-auth-workspace` の行が無い（直前に `podman-args` を消している）、na の承認の記録が残る、台帳が控えと同じ。
  - `proj="$root/a"$'\n'; run_launcher` で名前を nl に取る。`check "末尾が改行のディレクトリで通常起動しても改行の無い同名にならない（#308）"`: rc 0、nl が na と違い nc と同じ、`compose-env0` の NUL 区切りの項目のどれかがちょうど `CONTEXT=$root/a⏎`（`bash -c 'mapfile -d "" -t e < "$1"; for x in "${e[@]}"; do [[ "$x" == "CONTEXT=$2" ]] && exit 0; done; exit 1' _ "$root/compose-env0" "$root/a"$'\n'` の形）、台帳が控えと同じ。
- T4 末尾が改行のディレクトリの中から `.`: `out=$(cd "$root/a"$'\n' && env -i HOME="$home" PATH="$bin:$PATH" PWD="$PWD" "${SCRIPT_DIR}/c3c" . 2>&1) && rc=0 || rc=$?`（`launcher_sandbox_reset_records` を先に呼ぶ）。
  - `check "末尾が改行のディレクトリの中から . で起動しても改行の無い同名にならない（#308）"`: rc 0、名前が na と違い nc と同じ（直す前は nc も na になるので、na と違うことで落ちる）。
- T5 通常起動の CDPATH（回帰）: `mkdir -p "$root/elsewhere"`、`out=$(cd "$root/elsewhere" && env -i HOME="$home" PATH="$bin:$PATH" CDPATH="$root" "${SCRIPT_DIR}/c3c" a 2>&1) && rc=0 || rc=$?`（同じく先に reset）。
  - `check "CDPATH で探した相対の名前は絶対パスで起動したときと同じ識別になる（#308）"`: rc 0、名前が na と同じ。
- T6 `--check` の取り違え: `out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --check "$root/a"$'\n' 2>&1) || true`。
  - `check "末尾が改行のディレクトリを check で改行の無い同名として診断しない（#308）"`: 出力に `[INFO] 設定ディレクトリ: なし` を含み、`[OK]   設定ディレクトリ:` を含まない（`a` にだけ `.c3c` がある）。rc は見ない（イメージ診断のヘルパーが改行を拒否して非 0 になるため）。
- 既存の `run_clean_ledger_launcher_tests` の umask ループの `check` に、出力に `改行が含まれるため` を含まないことを足す（`$out` を位置引数で渡す）。

- [ ] **Step 2: 直す前に落ちることを確かめる**

Run: `git rev-parse --short HEAD`（控える）、`./test-build.sh --launcher-only; echo rc=$?`
Expected: rc が非 0。新しい 12 の `check` のうち、次の 8 つが `[FAIL]` になり、それ以外の `[FAIL]` は Step 0 の控えと同じ（増えない）。
- 「台帳に触れない」（ログの diff で one・two の行が消える、WARNING が無い）
- 「標準エラー出力が閉じていても…clean は最後まで進む」（rc 0 で `prune` はあるが、ログの diff で one・two の行が消える）
- 「台帳に記録しない」（ログの diff で one・two の 2 行が足される、WARNING が無い）
- 「標準エラー出力が閉じていても…台帳の記録は止まらずに戻る」（`reached` は出るが、ログの diff で one・two の 2 行が足される）
- 「取り違えて清掃しない」（nc が na と同じ）
- 「同名にならない」（nl が na と同じ、`CONTEXT` が `$root/a`）
- 「. で起動しても…」（名前が na）
- 「check で…診断しない」（`[OK]   設定ディレクトリ:` が出る）

「自分のイメージは清掃する」「T2b: …抽出できる」「末尾改行の対照」「CDPATH…」と、既存の umask ループは直す前も通る。標準エラー出力が閉じた 2 つで、直す前に T1b が rc 0 にならない・`prune` まで届かない、T2b が `reached` を出さない（WARNING 以外の書き込みで止まる）ときは、Expected と違うので止まって報告する。ログ（`.claude/test-results/` の最新）で各 FAIL の理由が上と合うことを見る。

- [ ] **Step 3: `c3c` を直す**

- `resolve_project_directory()` と `check_one_project()`: `WORKING_DIR=$(cd -- "<引数>" >/dev/null 2>&1 && printf '%s.' "$PWD")` で取り、成功の分岐の最初で `WORKING_DIR=${WORKING_DIR%.}`。`check_one_project()` は `if ! …; then` の形なので、外すのは `if` の後（`/*` の判定の前）に置く。注釈に「末尾の改行を落とさない（#308。--check の正規化と同じ番兵。`$PWD` は cd の後の論理パスで pwd -L と同じ値）」と書く。544〜553 行目と 3250 行目の注釈の「pwd -L が『.』『..』を返す」は、`$PWD`（pwd -L と同じ値）が返す旨に直す。
- `clean_project()`: `if [[ -f "$CC_LEDGER_FILE" && "$WORKING_DIR" == *$'\n'* ]]; then echo "<上の WARNING>" >&2 || true; elif [[ -f "$CC_LEDGER_FILE" ]]; then <今の中身> fi`。注釈に #308 と「grep -F は改行を複数の語として扱う」を書く。
- `record_project_in_ledger()`: `chmod 700` の直後に `if [[ "$WORKING_DIR" == *$'\n'* ]]; then echo "<上の WARNING>" >&2 || true; return 0; fi`。関数の上の注釈に 1 行足す。

- [ ] **Step 4: 文書を直す**

- README 96 行目の段落の「台帳にない削除済みパスや、改行を含む削除済みパスからは…」の後に、#308 のリンク付きで次を足す: 実在するディレクトリのパスの改行は（末尾の改行も）そのまま対象にする（末尾の改行を落として改行の無い同名のディレクトリと取り違えない）、起動台帳には記録せず `--clean <dir>` も台帳の段だけを WARNING を出して飛ばす（ほかの清掃は行う）、最後の成分の途中に改行がある名前では起動できない（今からの制限）、`--check <dir>` のイメージ診断は改行を含むパスで失敗する。「`pwd -L` が `.` をそのまま返す」の文は bash の振る舞いの説明なので残す。
- README 186 行目の起動台帳の項に、改行を含むパスは記録しない（WARNING。引数なしの `--check` の対象外）こと、`--clean <directory>` もその台帳の段を飛ばすことを #308 の番号付きで足す。
- README 906 行目の `run_clean_ledger_launcher_tests` の説明の後に `run_ledger_newline_launcher_tests`（改行を含むパスで台帳に触れないこと、末尾の改行で別のディレクトリと取り違えないこと）を足す。
- 不変条件 30 行目に、台帳の読み書き（`clean_project()`・`record_project_in_ledger()`）は改行を含む `WORKING_DIR` で台帳に触れない（`grep -F` が改行を複数の語として扱う。記録の判定は state directory を作った後、WARNING は `|| true`）ことを #308 の番号付きで足す。
- 不変条件 31 行目の「`cd -- && pwd -L`」を「`cd --` の後の `$PWD` に番兵を付けて取る（末尾の改行を落とさない。#308）」に直す。

- [ ] **Step 5: 通ることを確かめる**

Run: `./test-build.sh --launcher-only; echo rc=$?` と `./lint.sh; echo rc=$?`
Expected: どちらも rc 0。`--launcher-only` は `[FAIL]` が 0 で、新しい 12 の `check` が `[PASS]`。`lint.sh` は WARN・SKIP・ERROR の行が無い（Step 0 の控えと比べる）。`grep -n '#308' README.md docs/development-invariants.md` で README の 96・186 行目付近と不変条件の 30・31 行目に当たる。`grep -n 'run_ledger_newline_launcher_tests' README.md` が 906 行目付近に当たる。

- [ ] **Step 6: commit**

```bash
git add -- c3c test-build.sh README.md docs/development-invariants.md
git commit -m "fix: #308 パスに改行があっても起動台帳とほかのプロジェクトを巻き込まない" -- c3c test-build.sh README.md docs/development-invariants.md
```

### Task 2: 実装完了時の二重レビュー、PR

**Files:** なし（レビューの直しがあれば Task 1 の Files）

- [ ] **Step 1: 全体の検証と控え**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

`./test-build.sh --launcher-only` と `./lint.sh` を回し直して rc 0 を控える（Task 1 Step 5 の後に変更が無ければ繰り返さない）。`git rev-parse HEAD` を控える。走らなかった検査（実 Podman での起動、`./test-build.sh` の全体）を `not run` と理由（実 Podman で改行を含むディレクトリを起動する場面が無い・全体はビルドが要るが今回の変更はビルドに触れない）とともに控える。

- [ ] **Step 2: PR 前の二重レビュー（区分が境界のため）**

Claude 側は `claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）、Codex 側は `codex-review` skill（`~/.agents/skills/codex-review/SKILL.md`。`--provider openai -m gpt-6.2-sol`）で、基点 3f2a434 から Step 1 で控えた SHA までの差分を見てもらう。起動の順は Claude → Codex で続けて background で起動する。依頼文に Review Focus の 6 つを入れる。

- [ ] **Step 3: レビューの受け取りと直し**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

Critical・Important を直し（Task 1 の Step 3〜5 と同じ確かめ）、`fix: #308 の PR 前レビューの指摘を直す（…）` で commit し、指摘を出したレビュアーに確認限定巡を頼む。初回で Critical・Important の当否を付ける（`review-data` の SKILL.md）。

- [ ] **Step 4: 記録**

PR 前レビューの初回の結果を `~/.agents/skills/review-data/SKILL.md` の手順で表に書き、台帳 `~/obsidian-vault/knowledge/モデル別の実績-本運用-2026-12.md` に所要（秒）・巡数・有効な指摘・見落としを事実だけ書く（グローバル指示「モデルと実装者の使い分け」）。

- [ ] **Step 5: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion
**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch

確認限定巡を終えた HEAD で検証の結果が成り立つことを確かめる（Step 3 で変わっていなければ Step 1 の控えを使う）。「push して PR を作る」選択肢を名前で選ぶ。push の前に jj1xgo に確かめる。PR 本文に、変更の要約、Task 1 Step 2 の直す前の失敗（SHA 付き）、検証の結果、`not run`、範囲の外（Global Constraints の 5 つ）、二重レビューの判定と未対応の Minor を書き、`Closes #308` を入れ、末尾に `— <実効モデル名> (c3c)` の署名を書く。Claude と Codex のレビューの全文を PR コメントに投稿する（ホストの絶対パスを外す）。

- [ ] **Step 6: 完了の報告とタグの判断**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

完了の報告の前に、初回のレビューで未確認の当否を 1 回見直す（`review-data` の SKILL.md）。WARNING が足され、末尾の改行のパスの識別が変わるので、README「バージョニング」節で番号を判定し（見込みは PATCH）、マージの後にタグを提案するかを根拠と一緒に報告に書く（root `AGENTS.md`。タグは承認後に作る）。重なりの検査 3 か所が末尾の改行を落とす件を新しい Issue に起こす（jj1xgo が 2026-12-15 に決めた。本文の末尾に `— <実効モデル名> (c3c)` の署名、優先度のラベルは jj1xgo に聞く）。最後の成分の途中に改行がある名前で起動できない件を別の Issue にするかを jj1xgo に聞く。handover を書き、PR 後の二重レビューは作成に関わっていない対話セッションに渡す。

## Verification

- Task 1 Step 2 で、直す前に新しい 12 の `check` のうち 8 つが Expected の理由で落ち、ほかの `[FAIL]` が Step 0 の控えから増えないこと（基点 3f2a434 の `c3c`）。
- `./test-build.sh --launcher-only` と `./lint.sh` が rc 0、`[FAIL]` 0、WARN・SKIP 無し。
- 既存の `run_clean_ledger_launcher_tests`・`run_missing_directory_launcher_tests`・`tests/test_project_images.py`・`tests/test_c3c_launch.py` が通ること（回帰）。

## 計画レビューの記録

- Self-Review: 指摘なし（設計の決めたこと 1〜4 にそれぞれ Step があること、仮置きは記録の節だけ、名前〈`run_ledger_newline_launcher_tests`・WARNING の文〉の一致、スキルの指定〈TDD・verification-before-completion・receiving-code-review・finishing-a-development-branch〉を確かめた）
- 版: `2026-12-15-ledger-newline-308/plan-initial.md`
- 照合: ホストの Sol は印 canary-20261213T123650Z、Astra は印 canary-20261213T124629Z のキーと一致（機械名 aka、codex-cli 0.177.4、ハッシュ 6 つ、model、codex_home `~/.codex`、起動の経路。同じキーの開始の行は各 1 行で補記なし、判定: 使える）
- Claude（claude-opus-5-5・claude-fable-5-2、session `9ba9e38d-2ed6-4b89-b424-dd47c5f52a11`、所要 417 秒）: 修正後に渡せる。生の出力 `2026-12-15-ledger-newline-308/claude-initial.md`
  - I1 T3 の「`podman-args` に na のイメージ名が無い」は、最初の通常起動の `podman image exists` の行が残るので直した後も落ちる → 採用（各ケースの前に `podman-args` を消す。shim が追記で、`run_launcher` が消さないことを確かめた）。深刻度は Sol の C2 に合わせて暫定 Critical
  - I2 不変条件 31 行目の「`cd -- && pwd -L`」が直した後に食い違う → 採用（31 行目を読む対象に足し、Step 4 で 31 行目を直す。c3c の注釈の直しと README 96 行目を残すことを Step 3・4 に書いた。31 行目の文を確かめた）
  - M1 CDPATH の回帰の参照先が違う → 採用（参照を `tests/test_project_images.py` に直し、通常起動の CDPATH の T5 を足した）
  - M2 PR 作成の Step のスキルの指定 → 採用（Task 2 Step 5 に 2 つ。Sol I4・Astra I4 と同じで、深刻度は暫定 Important）
  - M3 review-data と台帳の Step が無い → 採用（Task 2 Step 4、Step 6 に当否の見直し）
  - M4 Step 5 の想定外の扱い → 採用（Global Constraints で Step 2・5 とも止まって報告する）
  - M5 曖昧な言葉と書き落とし（取り出しの式、SC2016、`mkdir -p`）→ 採用（Interfaces と Step 1）
  - M6 台帳が無いときも WARNING が出る → 採用（`--clean` は台帳があるときだけ WARNING）
  - M7 末尾が改行のディレクトリの中から `.` で起動する場面 → 採用（T4）
  - M8 直す前の `--launcher-only` の控え → 採用（Step 0）
- Codex（gpt-6.2-sol、所要 286 秒、141,424 tokens）: 修正後に渡せる。生の出力 `2026-12-15-ledger-newline-308/codex-sol-initial.md`
  - C1 WARNING の `echo >&2` が `set -e` の下で、標準エラー出力が閉じていると清掃・記録を止める → 採用（`|| true` を Global Constraints と Step 3 に書き、T1b を足した。bash の `echo` が閉じた fd で rc 1 を返すことはレビュアーがダミーで確かめた）
  - C2 T3 は直した後も落ちる → 採用（Claude I1 と同じ）
  - I1 最後の成分の途中の改行はプロジェクト名に改行が残り起動できない → 採用（今からの制限として範囲の外に書き、README に書き、Task 2 Step 6 で別の Issue にするかを聞く。`compute_project_name()` の `sed` が行ごとに処理することを確かめた）
  - I2 T1 の台帳の親ディレクトリが無い、T3 の対照を確かめる → 採用（Interfaces で `mkdir -p`、T3 の対照の `check`）
  - I3 `PROJECT:` だけでは compose に渡るパスを確かめられない → 採用（ダミー podman に `compose-env0` を足し、T3 で `CONTEXT` をバイト単位で照合。既存の `compose-env` は `env` の改行区切りで見分けられないことを確かめた）
  - I4 PR 作成の直前のスキルの指定 → 採用（Claude M2 と同じ）
  - M1 `--check` のイメージ診断の失敗と、README 186 行目の台帳の項の例外 → 採用（Step 4）
  - M2 CDPATH の参照先 → 採用（Claude M1 と同じ）
  - M3 Step 4 と Step 5 の grep の Expected の食い違い → 採用（Step 4 で 186 行目と不変条件 31 行目にも番号を入れ、906 行目は関数名で確かめる）
- Codex（gpt-6.3-astra、所要 214 秒、146,174 tokens）: 修正後に渡せる。生の出力 `2026-12-15-ledger-newline-308/codex-astra-initial.md`
  - I1 T3 に直前の通常起動の記録が混ざる → 採用（Claude I1・Sol C2 と同じ。深刻度は暫定 Critical）
  - I2 T1 の台帳の親ディレクトリが無い → 採用（Sol I2 と同じ）
  - I3 直す前に落ちた理由をログから読めない → 採用（台帳の diff と rc をログに残し、Step 2 の Expected に理由を書き、元からの `[FAIL]` は Step 0 の控えと比べる）
  - I4 PR 作成の直前のスキルの指定 → 採用（Claude M2 と同じ）
  - M1 名前が空でないこと、`CONTEXT` の照合 → 採用（Sol I3 と同じ。n1・nc・na が空でないことも見る）
  - M2 CDPATH の参照先、改行の無いパスで WARNING が出ないこと、台帳が無いときの WARNING → 採用（T3 の対照と既存の umask ループで見る。台帳が無いときの扱いは Global Constraints に書いた）
  - M3 grep の Expected、`pwd -L` の説明 → 採用（Sol M3・Claude I2 と同じ）
  - M4 最後の成分の途中の改行と `--check` のイメージ診断 → 採用（Sol I1・M1 と同じ）
- 依頼文の誤り: Codex（Sol・Astra）への依頼文で、追加の観点と plan-review の 2 問の番号が「9」で重なった（中身は同じに渡した）
- 確認限定巡 1: Codex（gpt-6.2-sol、C1・C2・I1〜I4、所要 59 秒、61,585 tokens）→ I1〜I4 は直った。C1 が一部残る（通常起動の標準エラー出力を閉じた確かめが無い）、C2 が残る（T3 の対照の起動と `--clean` の間に `podman-args` を消していない、`rmi` の引数として照合していない）。修正後に渡せる。生の出力 `2026-12-15-ledger-newline-308/codex-sol-confirm1.md`。反映: T2b を足し、c3c を呼ぶ直前に毎回消すこと、`rmi` の次の行で照合することを Step 1 に書いた
- 確認限定巡 1: Codex（gpt-6.3-astra、I1〜I4、所要 33 秒、41,444 tokens）→ I1・I2・I4 は直った。I3 が残る（T1b は直す前も台帳が変わるので落ちる、T4 は直す前も nc が na になるので通る）。修正後に渡せる。生の出力 `2026-12-15-ledger-newline-308/codex-astra-confirm1.md`。反映: T4 に na と違うことを足し、Step 2 の Expected を 11 のうち 8 つが落ちる形に直した
- 確認限定巡 1: Claude（I1・I2、session `9ba9e38d-2ed6-4b89-b424-dd47c5f52a11`、所要 20 秒）→ 直った。実装に渡せる（T3 の `--clean` の直前に `podman-args` を消す 1 行を明記するよう勧めた → 反映）。生の出力 `2026-12-15-ledger-newline-308/claude-confirm1.md`
- 確認限定巡 2: Codex（gpt-6.3-astra、I3、所要 26 秒、29,571 tokens）→ 直った。実装に渡せる。生の出力 `2026-12-15-ledger-newline-308/codex-astra-confirm2.md`
- 確認限定巡 2: Codex（gpt-6.2-sol、C1・C2、所要 48 秒、57,929 tokens）→ C2 は直った。C1 が残る（T2b は通常起動の全体の標準エラー出力を閉じるので、台帳の後の `prepare_launch_identity()` の `INFO` で止まり、Expected に届かない）。修正後に渡せる。生の出力 `2026-12-15-ledger-newline-308/codex-sol-confirm2.md`。反映: T2b を、`record_project_in_ledger()` を抽出して標準エラー出力を閉じて呼ぶ形（既存の N9 と同じ）に替え、通常起動の全体が止まることは今からの作りとして範囲の外にした
- 確認限定巡 3: Codex（gpt-6.2-sol、C1、所要 44 秒、45,987 tokens）→ 直った。実装に渡せる。生の出力 `2026-12-15-ledger-newline-308/codex-sol-confirm3.md`。計 4 巡（初回と確認限定巡 3 回）で収束
- 計画者: claude-opus-5-5（このセッションの transcript の `.message.model` が 184 応答すべて claude-opus-5-5）。advisor に 2 回諮った。1 回目（計画を書く前）: `--check` の同じ抜け、区分、判定の位置、試験の形（`--check` の範囲は jj1xgo に聞いて決めた）。2 回目（承認の前）: 下流が末尾の改行をもう一度落とす箇所を読み取りで確かめ、重なりの検査 3 か所が当たった（jj1xgo に聞いて範囲の外・別の Issue にし、Global Constraints・Review Focus・Task 2 Step 6 に書いた。レビュアーには見せていない追記）。設計への承認の後の追記を Step 0 に足した
- 承認の後の最初の作業（plan-review の手順 7）: この計画を `docs/superpowers/plans/2026-12-15-ledger-newline-308.md` に、版と生の出力（Codex は最終メッセージだけ、Claude は `.result` だけ。ホストの絶対パスを外す）を `docs/superpowers/plans/2026-12-15-ledger-newline-308/` に写し、記録の節のパスをそこへの相対パスに直して、ブランチに commit する。review-data の表に初回の結果（Claude・Sol・Astra。Astra も `role=formal`）を写して Astra の見直しの件数を数え、台帳 `knowledge/モデル別の実績-本運用-2026-12.md` に所要を書く

区分: 境界（`docs/development-invariants.md` 30 行目の起動台帳の書き換え〈`clean_project()`〉と 31 行目のディレクトリ解決を変え、プロジェクトの識別〈承認の記録・イメージ・清掃の対象の鍵〉を変える。`--clean` の削除の対象に関わる）
推奨実装: Opus（セキュリティ境界の不変条件と、取り返しのつかない削除の対象に触れるため、グローバル指示の「Opus を推す条件」に当たる。Sonnet は手順が具体的なので実装はできる見込みだが、境界の条件で外した。Codex は c3c の運用で専らレビュアー）
実装: Opus（claude-opus-5-5、計画を書いたこのセッションがそのまま、executing-plans で。jj1xgo 指定、2026-12-15 AskUserQuestion）
