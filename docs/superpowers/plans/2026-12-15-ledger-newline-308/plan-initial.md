# パスに改行があっても起動台帳とほかのプロジェクトを巻き込まない（#308）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

`c3c --clean <dir>` は、起動台帳（`~/.local/state/c3c/projects`。1 行に 1 つのパス）から対象の行を `grep -vxF -- "$WORKING_DIR"` で除く。パスに改行があると grep が改行で区切った複数の語として扱い、別のプロジェクトの行まで消す（#308）。通常起動の記録（`record_project_in_ledger()`）も同じ形で、台帳に 2 行以上に割って書きうる。さらに、実在するディレクトリの解決（`resolve_project_directory()`・`check_one_project()`）は `$(cd … && pwd -L)` で、名前の末尾が改行のディレクトリ `a⏎` を `a` と取り違える（Issue に無い抜け。設計で確かめた）。jj1xgo が 2026-12-15 に「台帳だけ飛ばす」を選び、設計を承認し、`--check` の取り違えも一緒に直すと決めた。

**Goal:** 改行を含むパスで、台帳に触れず（WARNING を出す）、末尾の改行を落として別のディレクトリと取り違えないようにし、直す前の形で落ちる試験で確かめる。

**Architecture:** `c3c` の 4 か所だけを変える。解決の 2 か所は `--check` の既存の番兵（`printf '%s.' "$PWD"` の後で `.` を外す。3537〜3546 行目）と同じ形にする。台帳の 2 か所は、`WORKING_DIR` に改行があれば台帳の読み書きの前に WARNING を出して飛ばす。試験は `test-build.sh` のランチャーの試験（ダミー podman）に関数を 1 つ足す。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、`test-build.sh` のランチャーの試験（`launcher_sandbox_init`・`run_launcher`・`check`）。

**Spec:** `docs/superpowers/specs/2026-12-15-ledger-newline-308-design.md`（ブランチ `worktree-ledger-newline-308` の ce2110c。`--check` の分は承認の後に追記する〈Task 1 Step 0〉）

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/ledger-newline-308`（c3c の checkout からの相対。ブランチ `worktree-ledger-newline-308`、基点 3f2a434）。`~/Projects/c3c` の checkout を切り替えない（`~/bin/c3c` がそこを指す）。
- `c3c` を変える前に `docs/development-invariants.md` の 28 行目（state directory。通常起動は台帳の記録で新しい state を作る）と 30 行目（起動台帳と `clean_project()` の書き換え）を読む。
- WARNING の文（逐語。どちらも標準エラー出力へ。パスそのものは出さない〈改行で表示が割れるため〉）:
  - `--clean`: `WARNING: 対象のパスに改行が含まれるため、起動台帳（1 行に 1 つのパス）には触れずに飛ばします: $CC_LEDGER_FILE`
  - 通常起動: `WARNING: 対象のパスに改行が含まれるため、起動台帳（1 行に 1 つのパス）に記録しません。引数なしの --check の一括診断の対象になりません。`
- 台帳を飛ばしても終了コードは変えない（`--clean` は 0、通常起動は止めない）。台帳の飛ばしは `clean_project()` の `#309` の `defer_hup_term`・subshell の外で判定し、飛ばすときは `defer_hup_term` を呼ばない。
- `record_project_in_ledger()` の改行の判定は、`mkdir -p "$CC_STATE_DIR"` と `chmod 700` の後、`grep` の前に置く（不変条件 28 行目の、通常起動が新しい state を作る前提を崩さない）。
- 解決の 2 か所は、番兵を外した後に今の「絶対パスでなければ止める」判定を置く（#122・#127 の `.`・`..` の扱いを変えない）。`cd` の標準出力を捨てる `>/dev/null` と `2>&1` は今のまま残す（`CDPATH` で出る行を拾わない）。
- 新しい変数を足したら、冒頭の内部の変数の名前の一覧（#292）にも足し、`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_internal_names.py' -v` で一致を確かめる（この計画は新しい変数を足さない見込み）。
- 挙動を変えたら README.md の該当の節を同じ commit で直す。ファイルを編集したら `./lint.sh` を回す（root `AGENTS.md`）。このホストで回すので、Expected は rc 0 で、WARN・SKIP・ERROR の行が無いこと。SKIP が出たら、その検査を `not run` として理由と一緒に報告する。
- 日本語で書く（README「表記」節）。
- 範囲の外: 古い版が 2 行以上に割って書いた台帳の行を直すこと（ふつうの行と見分けられない）、改行を含むパスでの起動そのものを断ること（案 B）、`--check --clean-missing` のヘルパー（改行を既に拒否する）。
- Task 1 Step 2（直す前の失敗の確かめ）の結果が Expected と違ったら（直す前なのに通る、通常起動が rc 0 まで届かない、など）、先へ進まずに止まって jj1xgo に報告する。
- commit: この計画の承認を、計画に書いた commit（設計の追記、計画と計画レビューの資料の保存、Task 1 Step 6、Task 2 Step 3 のレビューの直し）の確認とする（c3c の `.claude/AGENTS.md` の「確認なしに自動コミットしない」）。push は別に jj1xgo に確かめる。
- 計画の置き場: 承認の後、この計画を `docs/superpowers/plans/2026-12-15-ledger-newline-308.md` に、計画レビューの版と生の出力を `docs/superpowers/plans/2026-12-15-ledger-newline-308/` に写し（ホストの絶対パスを外す）、ブランチに commit する（c3c の `.claude/AGENTS.md`）。
- subagent-driven-development で実装するときは、Task 2 の Step 3 以降（レビュー、push、PR、handover）はコントローラが行い、実装担当のサブエージェントに渡さず、外したことを台帳に Ruling で書く（グローバル指示）。

## Review Focus

- 末尾が改行のパスが下流に届く: 直した後は `a⏎` がそのまま compose の `CONTEXT`・プロジェクト名の hash に渡る。ダミー podman での通常起動の rc と `PROJECT:` を試験で見る（Task 1 の T3）。実 Podman での起動は `not run`（理由: 改行を含むディレクトリで実際に起動する場面が無く、ダミーで識別が変わることを確かめる）として PR 本文に書く。
- 削除済み cwd の `.`・`..`（#122・#127）と `CDPATH`: `pwd -L` を `$PWD` に替える回帰。既存の `run_missing_directory_launcher_tests`（`.`・`..`・`logical_cwd`・`logical_parent`）と `tests/test_c3c_launch.py` の CDPATH の試験を `--launcher-only` で回して通ることを見る。
- 台帳が無いとき・改行の無いパス: 今までどおり（台帳の記録・削除、WARNING なし）。既存の `run_clean_ledger_launcher_tests` がそのまま通ることで見る。
- `--clean` の台帳の飛ばしで、イメージ・承認の記録などの清掃が止まらない: T1 で自分のイメージの `rmi` が呼ばれることを見る。
- 通常起動の記録の飛ばしで state directory を作らなくなる回帰: 判定の位置（`mkdir` の後）を PR 前レビューで確かめる項目にする。

---

### Task 1: 改行を含むパスの解決と台帳（#308）

**Files:**
- Modify: `c3c`（`resolve_project_directory()` 559 行目、`clean_project()` 494〜541 行目、`record_project_in_ledger()` 697〜711 行目、`check_one_project()` 3243 行目）
- Modify: `test-build.sh`（新しい関数 `run_ledger_newline_launcher_tests` と、`run_launcher_tests` の呼び出し列〈1190 行目の `run_missing_directory_launcher_tests` の直後〉）
- Modify: `README.md`（96・186・906 行目）、`docs/development-invariants.md`（30 行目）
- Modify: `docs/superpowers/specs/2026-12-15-ledger-newline-308-design.md`（Step 0 の追記）

**Interfaces:**
- Produces（`test-build.sh`）: `run_ledger_newline_launcher_tests()`（引数なし）。`run_missing_directory_launcher_tests` と同じく `launcher_sandbox_init` で隔離し、`podman` を引数を `$HOME/podman-args` に記録する shim で包み、最後に `launcher_sandbox_cleanup` で片付ける。

- [ ] **Step 0: 設計への追記と、直す前の控え**

設計の「決めたこと」に 4 として「`check_one_project()`（`--check <dir>`）も 1 と同じ番兵で解決する。jj1xgo が 2026-12-15 に AskUserQuestion で『一緒に直す』を選んだ（計画づくりの途中に advisor が見つけた）」を足し、「今の作り」に 3243 行目の同じ形を 1 行足す。`git add -- <設計> && git commit -m "docs: #308 の設計に --check の分を足す" -- <設計>`。

直す前の `./lint.sh` の結果（rc と WARN・SKIP の行）を控える。

- [ ] **Step 1: 試験を書く**

`run_ledger_newline_launcher_tests` に次の `check` を書く（文言は逐語、判定は位置引数で子シェル内に渡す既存の形）。`name_of() { sed -n 's/^PROJECT: //p' <<<"$1"; }` のような取り出しは関数の中のローカルな式で行う。

- T1 `--clean` の途中の改行: `d="$root/one"$'\n'"$root/two"; mkdir -p "$d"`。台帳を `printf '%s\n' "$root/one" "$root/two" "$root/keep"` で作って 600 にし、`cp` で控える。`env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --clean "$d"`。
  - `check "改行を含む実在パスの clean は台帳に触れない（#308）"`: rc 0、台帳が控えと `cmp` で同じ、出力に `WARNING: 対象のパスに改行が含まれるため、起動台帳` を含む、`compgen -G "$ledger.tmp*"` が無い。
  - `check "改行を含む実在パスの clean も自分のイメージは清掃する（#308）"`: 出力の `PROJECT:` の名前 n について、`podman-args` に `localhost/${n}_claude-auth-workspace` の行がある。
- T2 通常起動の途中の改行: 台帳を `printf '%s\n' "$root/keep"` にして控え、`proj="$d"; run_launcher`。
  - `check "改行を含む実在パスの通常起動は台帳に記録しない（#308）"`: rc 0、台帳が控えと同じ、出力に `WARNING: 対象のパスに改行が含まれるため、起動台帳（1 行に 1 つのパス）に記録しません。` を含む。
- T3 末尾の改行の取り違え: `mkdir -p "$root/a/.c3c" "$root/a"$'\n'`。`proj="$root/a"; run_launcher` で `a` の名前 na を取り、`$home/.local/state/c3c/mcp-approvals/$na` に承認の記録のダミーを置く。台帳を控える。
  - `--clean "$root/a"$'\n'` の後: `check "末尾が改行のディレクトリを改行の無い同名と取り違えて清掃しない（#308）"`: rc 0、`PROJECT:` の名前が na と違う、`podman-args` に `localhost/${na}_claude-auth-workspace` が無い、na の承認の記録が残る、台帳が控えと同じ。
  - `proj="$root/a"$'\n'; run_launcher` の後: `check "末尾が改行のディレクトリで通常起動しても改行の無い同名にならない（#308）"`: rc 0、`PROJECT:` の名前が na と違う、台帳が控えと同じ。
  - `env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --check "$root/a"$'\n'` の後: `check "末尾が改行のディレクトリを check で改行の無い同名として診断しない（#308）"`: 出力に `[INFO] 設定ディレクトリ: なし` を含み、`[OK]   設定ディレクトリ:` を含まない（`a` にだけ `.c3c` がある）。rc は見ない（イメージ診断のヘルパーが改行を拒否して非 0 になりうるため）。
- 各 `out` は `printf '%s\n' "$out" >> "$LOG_FILE"` でログに残す。

- [ ] **Step 2: 直す前に落ちることを確かめる**

Run: `git rev-parse --short HEAD`（控える）、`./test-build.sh --launcher-only; echo rc=$?`
Expected: rc が非 0。`[FAIL]` は新しい 6 つのうち次の 5 つで、それ以外の `[FAIL]` は無い。
- 「台帳に触れない」（台帳から one・two が消える、WARNING が無い）
- 「台帳に記録しない」（台帳に one・two の 2 行が足される、WARNING が無い）
- 「取り違えて清掃しない」（名前が na と同じ）
- 「同名にならない」（名前が na と同じ）
- 「同名として診断しない」（`[OK]   設定ディレクトリ:` が出る）

「自分のイメージは清掃する」は直す前も通る（清掃自体は今も行う）。ログ（`.claude/test-results/` の最新）で各 FAIL の出力が上の理由と合うことを見る。

- [ ] **Step 3: `c3c` を直す**

- `resolve_project_directory()` と `check_one_project()`: `WORKING_DIR=$(cd -- "<引数>" >/dev/null 2>&1 && printf '%s.' "$PWD")` で取り、成功の分岐の最初で `WORKING_DIR=${WORKING_DIR%.}`。注釈に「末尾の改行を落とさない（#308。--check の正規化と同じ番兵）」と書く。`check_one_project()` は `if ! …; then` の形なので、外すのは `if` の後（`/*` の判定の前）に置く。
- `clean_project()`: `if [[ "$WORKING_DIR" == *$'\n'* ]]; then echo "<上の WARNING>" >&2; elif [[ -f "$CC_LEDGER_FILE" ]]; then <今の中身> fi`。注釈に #308 と「grep -F は改行を複数の語として扱う」を書く。
- `record_project_in_ledger()`: `chmod 700` の直後に `if [[ "$WORKING_DIR" == *$'\n'* ]]; then echo "<上の WARNING>" >&2; return 0; fi`。関数の上の注釈に 1 行足す。

- [ ] **Step 4: 文書を直す**

- README 96 行目の段落の「台帳にない削除済みパスや、改行を含む削除済みパスからは…」の後に、実在するディレクトリのパスの改行は（末尾の改行も）そのまま対象にし、起動台帳には記録せず、`--clean <dir>` は台帳の段だけを WARNING を出して飛ばす（ほかの清掃は行う）ことを #308 のリンク付きで足す。
- README 186 行目の起動台帳の項に、改行を含むパスは記録しない（WARNING。引数なしの `--check` の対象外）ことを足す。
- README 906 行目の `run_clean_ledger_launcher_tests` の説明の後に `run_ledger_newline_launcher_tests`（改行を含むパスで台帳に触れないこと、末尾の改行で別のディレクトリと取り違えないこと）を足す。
- 不変条件 30 行目に、台帳の読み書き（`clean_project()`・`record_project_in_ledger()`）は改行を含む `WORKING_DIR` で台帳に触れない（`grep -F` が改行を複数の語として扱う。記録の判定は state directory を作った後）こと、実在するディレクトリの解決（`resolve_project_directory()`・`check_one_project()`）は番兵で末尾の改行を残すこと（#308）を足す。

- [ ] **Step 5: 通ることを確かめる**

Run: `./test-build.sh --launcher-only; echo rc=$?` と `./lint.sh; echo rc=$?`
Expected: どちらも rc 0。`--launcher-only` は `[FAIL]` が 0 で、新しい 6 つが `[PASS]`。`lint.sh` は WARN・SKIP・ERROR の行が無い（Step 0 の控えと比べる）。`grep -n '#308' README.md docs/development-invariants.md` で 96・186・906 行目付近と 30 行目に当たる。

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

Claude 側は `claude-review` skill（`~/.agents/skills/claude-review/SKILL.md`）、Codex 側は `codex-review` skill（`~/.agents/skills/codex-review/SKILL.md`。`--provider openai -m gpt-6.2-sol`）で、基点 3f2a434 からの差分を見てもらう。起動の順は Claude → Codex で続けて background で起動する。依頼文に Review Focus の 5 つを入れる。

- [ ] **Step 3: レビューの受け取りと直し**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

Critical・Important を直し（Task 1 の Step 3〜5 と同じ確かめ）、`fix: #308 の PR 前レビューの指摘を直す（…）` で commit し、指摘を出したレビュアーに確認限定巡を頼む。初回で Critical・Important の当否を付ける（`review-data` の SKILL.md）。

- [ ] **Step 4: push と PR**

**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch

「push して PR を作る」選択肢を名前で選ぶ。push の前に jj1xgo に確かめる。PR 本文に、変更の要約、Task 1 Step 2 の直す前の失敗（SHA 付き）、検証の結果、`not run`、二重レビューの判定と未対応の Minor を書き、`Closes #308` を入れ、末尾に `— <実効モデル名> (c3c)` の署名を書く。Claude と Codex のレビューの全文を PR コメントに投稿する（ホストの絶対パスを外す）。

- [ ] **Step 5: 完了の報告とタグの判断**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

WARNING が足され、末尾の改行のパスの識別が変わるので、README「バージョニング」節で番号を判定し（見込みは PATCH）、マージの後にタグを提案するかを根拠と一緒に報告に書く（root `AGENTS.md`。タグは承認後に作る）。handover を書き、PR 後の二重レビューは作成に関わっていない対話セッションに渡す。

## Verification

- Task 1 Step 2 で、直す前に新しい 6 つのうち 5 つが Expected の理由で落ちること（基点 3f2a434 の `c3c`）。
- `./test-build.sh --launcher-only` と `./lint.sh` が rc 0、`[FAIL]` 0、WARN・SKIP 無し。
- 既存の `run_clean_ledger_launcher_tests`・`run_missing_directory_launcher_tests`・`tests/test_c3c_launch.py` が通ること（回帰）。

## 計画レビューの記録

（plan-review の手順で書く）

区分: 境界（`docs/development-invariants.md` 30 行目の起動台帳の書き換え〈`clean_project()`〉を変え、プロジェクトの識別〈承認の記録・イメージ・清掃の対象の鍵〉を決める解決を変える。`--clean` の削除の対象に関わる）
推奨実装: Opus（セキュリティ境界の不変条件と、取り返しのつかない削除の対象に触れるため、グローバル指示の「Opus を推す条件」に当たる。Sonnet は手順が具体的なので実装はできる見込みだが、境界の条件で外した。Codex は c3c の運用で専らレビュアー）

