# 未対応の Minor の片付け（試験・コメント・文書）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Issue #328・#330・#332・#340〜#343 のうち、試験・コメント・文書だけで直せる項を 1 つの PR で直す。

**Architecture:** 各 Task は 1 つのファイル群の項をまとめて直す。試験を足す・強める項は、守る対象をわざと壊すと落ちること（変異）を確かめてから commit する。本体の動き（起動を止める条件・終了コード・`test-build.sh` の PASS/FAIL）は変えない。

**Tech Stack:** bash、Python 3 の unittest、`test-build.sh`、`lint.sh`。

**Spec:** `docs/superpowers/specs/2026-12-18-minor-cleanup-light-design.md`（jj1xgo が 2026-12-18 に範囲を承認）

## Context

2026-12-18 に、マージ済みの PR #279〜#336 の本文に残った「未対応の Minor」を棚卸しし、Issue になっていなかったものを #339〜#344 に起票、#332 にコメントを足した。jj1xgo の求めは「今できるものはすべて片付ける」で、まとめ方は「試験・コメント・文書だけのものを 1 PR、本体の動きに触るものは主題ごと」と jj1xgo が選んだ。この計画はその 1 PR 目。範囲は設計の「範囲」節のとおり。

## Global Constraints

- **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（試験のコードを変える計画のため、Task 1 の前に読み込む。試験の試験は、RED を「守る対象を壊した写しで落ちる」で代える）。
- 起動を止める条件・終了コード・`test-build.sh` の PASS/FAIL の判定は変えない（設計の決まり）。`c3c` は コメントだけを変える（Task 7）。
- 変異の確かめは、作業ツリーで一時的に壊し、結果を見たら `git diff` で元に戻ったことを確かめる（壊した状態を commit しない）。
- 公開のファイルにホストのパス（`~/Projects/…` など）と非公開のリポジトリの名前を書かない（`lint.sh` の検査がある）。
- 日本語で書く（README「表記」節）。各 commit の末尾に `Co-Authored-By: <実際のモデル名> <noreply@anthropic.com>`。
- 想定外の結果（Expected と違う）が出たら、期待を緩めずに止まって jj1xgo に報告する。
- この PR では Issue を閉じない（`Closes`・`Fixes` を書かない）。

## Review Focus

- 偽の podman が `/proc/self/status` を読めない環境: 信号に関係の無い試験は通り、信号の試験だけが落ちる（Task 1）。
- Python 3.13 以前（unittest が色を出さない）: 色の試料の試験は、版によらず色を除く処理を見る（Task 4。本物の unittest の色に頼らない）。
- 一時ディレクトリのパスに空白などがある環境: 制御文字のエラーの期待が、パスの綴りに頼らない（Task 2）。
- `test-build.sh` の呼び出しを `\` で継いだ形・コメントにした `-v`・呼び出しの削除: 検査が黙って通らない（Task 4・5）。
- 起動台帳の判定の位置の回帰（判定を `mkdir -p` の前に動かす）: 試験が落ちる（Task 3）。

---

### Task 1: 偽の podman と信号のブロックの試験（#328 の 1・3・4、#340 の 5）

**Files:**
- Modify: `tests/test_launch_preflight.py`（偽の podman の `/proc/self/status` を読む箇所、`unblock_signals()` の docstring）
- Modify: `tests/test_c3c_launch.py`（偽の podman の `/proc/self/status` を読む箇所、stderr を閉じる試験の `Popen` の引数）

- [ ] **Step 1: 直す前の形を見る。** 両ファイルの偽の podman の `'/proc/self/status'` を一時的に `'/proc/self/no-such-status'` に替えて、それぞれのファイルを走らせる。
  Run: `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "test_launch_preflight.py"`（`test_c3c_launch.py` も同じ形）
  Expected: 偽の podman を使う試験の多くが落ちる（信号に関係の無い試験も）。FAIL・ERROR の数を控え、綴りを元に戻す。
- [ ] **Step 2:** 両ファイルの偽の podman で、`with open('/proc/self/status') as handle:` の塊を `try:` / `except OSError: pass` で囲む。読めないときは `sigign`・`sigblk` を記録に入れない（0 として扱わない）。既存の `test_child_blocks_no_signals`（`c.get('sigblk')` を 0 と比べる）が、読めないときに `None` で落ちることを、そのまま「観測できなかった」の表れとして使う。
- [ ] **Step 2b: 変異で確かめる。** Step 1 と同じ綴りの置き換えで、もう一度走らせる。Expected: 落ちるのは `sigblk` を見る試験（`test_child_blocks_no_signals` など）だけで、ほかは通る。Step 1 と Step 2b の数を報告に書く。綴りを元に戻す。
- [ ] **Step 3:** `tests/test_launch_preflight.py` の `unblock_signals()` の docstring の「順を入れ替えても子が受ける信号は同じで、…」を、次の範囲に書き直す（#328 の 1・4）:
  - `setsid()` より前に（子が親のプロセスグループにいる間に）子にも送られた信号は、ブロック中なら保留になり、`setsid()` を経ても外したときに届く。どちらの順でも子は受ける。
  - `setsid()` の後に古いグループへ送った信号は、どちらの順でも子に届かない。
  - 同じ標準の信号がブロック中に 2 回送られると 1 回にまとまるので、届く回数は順で変わりうる。
  - 新しい順（`setsid()`・`TIOCSCTTY` の後に外す）は、#321 の完了の条件のとおりに残している。
- [ ] **Step 4:** `tests/test_c3c_launch.py` の stderr を閉じる試験の `subprocess.Popen(…)` の引数を、`stdin=`・`stdout=`・`stderr=`・`start_new_session=`・`preexec_fn=` の順に並べ替える（#340 の 5。意味は変えない）。
- [ ] **Step 5:** 両ファイルを走らせる。Expected: どちらも `OK`（skip の数は変更前と同じ）。
- [ ] **Step 6:** commit（`test: 偽の podman が procfs を読めないときは記録を省き、信号の順の説明を範囲に合わせる（#328・#340）`）。

### Task 2: 承認記録のハッシュの値と、制御文字のエラーの期待（#340 の 1・4）

**Files:**
- Modify: `tests/test_claude_project_launch.py`（MCP の承認記録を見る試験）
- Modify: `tests/test_c3c_launch.py`（`test_launcher_dir_with_control_character_is_an_explicit_error`）

**Interfaces:**
- Produces: `tests/test_claude_project_launch.py` のモジュール定数 `MCP_RECORD_HASH = hashlib.sha256(b'[{"key":"s","value":{"command":"x"}}]\n').hexdigest()`（`use_mcp()` が書く `.mcp.json` の stdio の部分を `jq -S -c` した形に、改行を足したもの。c3c の `compute_mcp_state()` と `entrypoint.sh` の照合の約束）。

- [ ] **Step 1:** `MCP_RECORD_HASH` を足し、MCP の記録を読む試験（`test_mcp_record_written_as_private_regular_file`、`test_mcp_record_written_when_noclobber_is_inherited`、`test_mcp_record_leaf_symlink_is_replaced_not_followed`、`test_mcp_record_write_survives_group_signal` と `test_hup_term_restored_after_mcp_record_write` の `check`）の `assertRegex(…, r'\A[0-9a-f]{64}\Z')` を `assertEqual(…, MCP_RECORD_HASH)` に替える。Claude の project 設定の記録の試験は変えない。
- [ ] **Step 2: 変異で確かめる。** `c3c` の `compute_mcp_state()` の `printf '%s\n' "$stdio_json"` を一時的に `printf '%s' "$stdio_json"` にして、`test_claude_project_launch.py` を走らせる。Expected: Step 1 で替えた試験が落ちる（直す前は通っていた）。元に戻す。
- [ ] **Step 3:** `test_launcher_dir_with_control_character_is_an_explicit_error` の期待を、パスの綴りに頼らない形にする: `quoted = subprocess.run(['bash', '-c', 'printf %q "$1"', '_', f'{real}/runner\n'], capture_output=True, text=True, check=True).stdout` を作り、`assertIn(f'c3c の置き場 {quoted} の実体の名前', result.stderr)` にする。`assertNotIn(f'{real}/runner\n', …)` は残す。
- [ ] **Step 4: 変異で確かめる。** `c3c` の置き場の名前の制御文字のエラーの `%q` を一時的に `%s` にして、その試験を走らせる。Expected: 落ちる。元に戻す。
- [ ] **Step 5:** 両ファイルを走らせる。Expected: `OK`。
- [ ] **Step 6:** commit（`test: MCP の承認記録のハッシュの値を比べ、制御文字のエラーの期待をパスの綴りに頼らせない（#340）`）。

### Task 3: 起動台帳の改行の試験（#340 の 3）

**Files:**
- Modify: `test-build.sh`（`run_ledger_newline_launcher_tests` の T2b の後、T3、T7）

- [ ] **Step 1: T2c を足す（T2b の直後）。** 抜き出した `record_project_in_ledger()`（T2b と同じ `$fn`）を、まだ無い state ディレクトリ（`$root/t2c-state`）と改行を含むパス（`$d`）で呼ぶ。check の名前は「改行を含むパスでも、台帳の判定の前に state ディレクトリを 700 で作る（#308）」。条件: ディレクトリがあり、`stat -c %a` が `700`、`$root/t2c-state/projects` が無い。
- [ ] **Step 2: T3 に独立の名前の計算を足す。** `na` が `a-$(printf '%s' "$root/a" | sha256sum | cut -c1-8)` と等しく、`nc` が `a-$(printf '%s' "$root/a"$'\n' | sha256sum | cut -c1-8)` と等しいことを、既存の check の条件に足す（名前の規則は c3c の `compute_project_name()` の説明: サニタイズした basename と、パス全体の sha256 の先頭 8 文字）。
- [ ] **Step 3: T7 の出力と終了コードを捨てない。** 子の bash の中の `clean_project >/dev/null 2>&1` を、出力を `$root/t7-out` に書き、`&& crc=0 || crc=$?` で終了コードを取る形にする。最後の `echo` を `echo "armed=$armed crc=$crc"` にする。外側の `got=$(…) || true` を `got=$(…) && grc=0 || grc=$?` にし、check の条件を「`grc` が 0 で、`got` が `armed=2 crc=0`」にする。`$root/t7-out` の中身をログ（`$LOG_FILE`）に足す。
- [ ] **Step 4: 変異で確かめる（1 つずつ、そのたびに元に戻す）。**
  - (a) `c3c` の `record_project_in_ledger()` の改行の判定（`if [[ "$WORKING_DIR" == *$'\n'* ]]` の塊）を、`mkdir -p "$CC_STATE_DIR"` の塊より前に動かす。Expected: T2c だけが落ちる。
  - (b) `c3c` の `compute_project_name()` の `printf '%s' "$WORKING_DIR"` を `printf '%s\n' "$WORKING_DIR"` にする。Expected: T3 の足した条件で落ちる。
  - (c) `c3c` の `clean_project()` の最後（閉じる `}` の前）に `return 1` を足す。Expected: T7 の check が落ちる（ほかの `--clean` の試験が一緒に落ちてもよい）。直す前の T7（出力と終了コードを捨てる形）では、この変異で T7 が落ちないことも確かめ、報告に書く。
  Run: `./test-build.sh --launcher-only`（各変異で）。Expected の「だけ」は、`FAIL=` の数と `[FAIL]` の行で確かめる。
- [ ] **Step 5:** `./test-build.sh --launcher-only` を走らせる。Expected: `FAIL=0`（PASS の数は変更前より、足した check の数だけ増える）。
- [ ] **Step 6:** commit（`test-build: 起動台帳の改行の試験で、state の作成の順・名前の独立の計算・清掃の出力を見る（#340）`）。

### Task 4: `check()` の試験（#332 の 1・2・6）

**Files:**
- Modify: `tests/test_test_build_check.py`

**Interfaces:**
- Produces: `CheckSkipLinesTests.run_fake_unittest(self, text)`: `self.tmp / 'fake'` の下に `unittest/__init__.py`（空）と `unittest/__main__.py`（`text` をそのまま標準エラー出力に書いて終了コード 0）を作り、`self.run_check_command('env', f'PYTHONPATH={fake}', 'python3', '-m', 'unittest', 'discover')` の結果を返す。標準ライブラリの unittest を PYTHONPATH の同名のパッケージで隠し、check() に渡る出力を試験が決める（Python の版で色が出るかどうかに頼らない）。

- [ ] **Step 1: 色の試料（#332 の 2）。** `test_colored_output_is_read_independent_of_python` を足す。`run_fake_unittest` に、SGR で色を付けた結果の行と集計の行を渡す: `"\x1b[33mtest_c (m.C)\x1b[0m ... \x1b[33mskipped 'reason-color'\x1b[0m\n\n\x1b[32mOK\x1b[0m (skipped=1)\n"`。assert: 出力にちょうど 1 行 `    skip: test_c (m.C) ... skipped 'reason-color'` があり、`\x1b` を含む `    skip: ` の行が無く、`unittest の集計` を含まない。既存の `test_colored_output_is_read` は残す。
- [ ] **Step 2: 最後の集計の行（#332 の 6）。** `test_last_summary_line_is_used` を足す。`run_fake_unittest` に `"OK (skipped=3)\ntest_c (m.C) ... skipped 'r'\nOK (skipped=1)\n"` を渡す。assert: `count_line(…)` の行が無く、`    skip: test_c (m.C) ... skipped 'r'` が 1 行ある。
- [ ] **Step 3: `-v` の漏れの集め方（#332 の 1）。** `test_every_unittest_call_is_verbose` を書き直す。`test-build.sh` の本文で、行末の `\` と改行を取り除いて論理行にし、`re.match(r'\s*check "', 行)` で `unittest` を含む論理行を集める。各行を `shlex.split(行, comments=True)` で語に分け、`'-m', 'unittest'` の並びの後ろの語に `-v` があることを確かめる。件数は 19 以上のまま。`-p "test_c3c_launch.py"` と `-p "test_test_build_check.py"` の呼び出しがそれぞれ 1 つ以上あることを、語の並び（`'-p'` の次の語）で名指しで確かめる。
- [ ] **Step 4: 変異で確かめる（1 つずつ、そのたびに元に戻す）。**
  - (a) `test-build.sh` の `check()` の `gsub(/\033\[[0-9;]*m/, "", line)` の行を消す。Expected: Step 1 の試験が落ちる（この環境の Python の版によらず）。
  - (b) `summary = line` を `if (summary == "") summary = line` にする。Expected: Step 2 の試験が落ちる。
  - (c) `test-build.sh` の `test_md_anchors.py` の呼び出しを `\` で 2 行に継ぎ、`-v` を消す。Expected: Step 3 の試験が落ちる。
  - (d) 同じ呼び出しの `-v` を `# -v` にする。Expected: Step 3 の試験が落ちる。
  - (e) `test_c3c_launch.py` の呼び出しの行を消す。Expected: Step 3 の試験が落ちる。
  Run: `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "test_test_build_check.py" -v`
- [ ] **Step 5:** 同じコマンドで、変更後の全件が通ることを確かめる。Expected: `OK`。
- [ ] **Step 6:** commit（`test: check() の色と集計の行を版によらず確かめ、-v の漏れを継いだ行とコメントでも見る（#332）`）。

### Task 5: 正常経路の配線の試験の取りこぼし（#332 の 9）

**Files:**
- Modify: `tests/test_test_build_tmp_root.py`

**Interfaces:**
- Produces: `unknown_launcher_lines() -> list[str]`: `run_launcher_tests` の本体を、行末の `\` と改行を取り除いて論理行にし、空行と、`log ` で始まる行と、`launcher_tmp_root_guard ` で始まる行と、`launcher_calls()` が拾う形（`run_\w+` だけの行、`check ` で始まる行）を除いた残りを返す。

- [ ] **Step 1:** `unknown_launcher_lines()` を足し、`TmpRootGuardWiringTests` に `test_launcher_body_has_only_known_line_forms`（`self.assertEqual(unknown_launcher_lines(), [])`）を足す。`launcher_calls()` も同じ論理行から集める形にする（今の結果は変わらない）。
- [ ] **Step 2: 変異で確かめる（1 つずつ、そのたびに元に戻す）。** `run_launcher_tests` の本体に、(a) `run_ipv6_launcher_tests extra` のように引数を付けた行、(b) `[ -n "$x" ] && run_ipv6_launcher_tests`、を足す。Run: `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "test_test_build_tmp_root.py" -v`。Expected: どちらも新しい試験が落ちる。
- [ ] **Step 3:** 同じコマンドで全件が通ることを確かめる。Expected: `OK`。
- [ ] **Step 4:** commit（`test: ランチャーの段の本体に知らない形の行があれば落とす（#332）`）。

### Task 6: 内部の変数の名前の取り出しの試験と説明（#342。許可リストの項を除く）

**Files:**
- Modify: `tests/test_c3c_internal_names.py`

- [ ] **Step 1: `not has_comment(n)` の試験。** `test_comment_line_does_not_join_continuation` を足す: `self.assertEqual(unsupported_forms('x=1 # c \\\ncat <<$E\nb\n$E'), ['cat <<$E'])`。変異: `_unread_lines` の `and not has_comment(n)` を消すと落ちることを確かめ、元に戻す。Expected の値が違えば、期待を合わせずに止まって報告する。
- [ ] **Step 2: `merge` の `heredoc_ops` の試験。** `merge()` の `self.heredoc_ops += …` の行を消すと落ちる入力（バッククォートか `$(…)` の中のヒアドキュメントの演算子が、`<<-` か継続をつないだ本文の中にある形）で、`unsupported_forms` が挙げることを見る試験 `test_heredoc_op_inside_substitution_in_changed_body_is_reported` を足す。その行を消して落ちることを確かめ、元に戻す。落ちる入力を作れなかったら、試験を足さず、試した入力を PR 本文の「残した項」に書く。
- [ ] **Step 3: 継続でつないだ閉じる区切りの行の試験。** 閉じる区切りの行を `\` で継いでも入れ子を挙げない（誤って挙げない）ことを見る試験 `test_continued_closing_delimiter_line_is_not_nested` を足す。区切りの行の継続の扱いを壊す変異（`_unread_lines` の継続のつなぎ方か、`_Parser` の区切りの行の照合）で落ちることを確かめる。落ちる変異が無ければ、Step 2 と同じく PR 本文に書く。
- [ ] **Step 4: 説明を実際の範囲に合わせる。** ファイル冒頭の説明と `_Parser` の docstring に、実際に挙げる形のうち書かれていないもの（`UNSUPPORTED_COMMANDS` の `let`・`getopts`・`select`・`coproc`・`eval`・`source`・`.`、語の中の行の継続、`${ コマンド; }`・`${| コマンド; }`、`wait -p` など、`unsupported_forms` が見るもの）を足す。冒頭の説明の「範囲の外」に、`time -p [[ … ]]` のように取り出しが `[[` と見ない位置の `[[` には #296 の `[[` の読みの直しが効かないこと、`printf '%s\n' '['` が誤って挙がること、を足す。`test_no_unsupported_forms` の上のコメントは、冒頭の説明が挙げる形を網羅していると読める形のまま残す。規則 D の 2 つ目（`re.search(r'\]' + QUOTE_PIECES + r'+\+?=', line)`）の上に注釈（`]` の後に引用の欠片を貼った代入〈`a[0]'='1` など〉を挙げる）を足す。
- [ ] **Step 5: 小さな効率。** 規則 C の `re.compile(r"\$'((?:[^'\\]|\\.)*)'")` をモジュールの定数（`ANSI_C_QUOTED`）にする。`prefix = line[:i]` は、`_is_subscript_target(prefix)` などが要る位置だけで切る形にする（結果は変えない）。
- [ ] **Step 6:** ファイルを走らせる。Run: `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "test_c3c_internal_names.py" -v`。Expected: `OK`。
- [ ] **Step 7:** commit（`test: 内部の変数の名前の取り出しの試験を足し、説明を実際の範囲に合わせる（#342）`）。

### Task 7: コメントと文書（#330 の 2・3、#332 の 7、#341 の 3、#343 の 1・2）

**Files:**
- Modify: `c3c`（コメント 2 か所だけ）
- Modify: `README.md`、`SECURITY-CLAIMS.md`
- Modify: `docs/superpowers/plans/2026-12-06-claude-bypass-optin-278/claude-initial.md`、`docs/superpowers/plans/2026-09-27-rename-legacy-identifiers-stage1.md`（全角の「）」の後の半角空白を消すだけ）

- [ ] **Step 1: `c3c` のコメント（#330 の 2・3）。** `resolve_claude_config_base()` の上の「`CLAUDE_CONFIG_DIR`（未設定なら HOME）」を「（未設定か空なら HOME）」にする。`resolve_launcher_path()` の上の「エラーはパスを %q で見せる（#322）。」を「置き場の名前の制御文字のエラーは、パスを %q で見せる（#322）。」にする。コメント以外は変えない（`git diff c3c` が `#` で始まる行だけであることを確かめる）。
- [ ] **Step 2: README の `noexec`・`onecmd`（#343 の 1）。** 「`noexec`・`onecmd` を受け継ぐと c3c は動き出さず、何も出さずに終了コード 0 で終わる」を、単独で受け継いだときの話に限り、`verbose` と一緒なら行が出ること、`nounset` と未定義の変数を読む `BASH_ENV` があれば終了コード 1 になることを書き足す。
- [ ] **Step 3: README の起動の身元情報の段の `--clean <dir>`（#332 の 7）。** 「作る・`chmod`・後始末・`c3c --clean <dir>` は、state ディレクトリから 1 段ずつ…」の文を、作る・`chmod`・後始末はプロジェクトのディレクトリまで 1 段ずつ入ること、`--clean <dir>` は `launch-identity` まで 1 段ずつ入って照合し、その中の `<プロジェクト名>` を `rm -rf` で消す（symlink ならリンクだけを消す）ことに分けて書く。書く前に `c3c` の `clean_project()` の `clean_state_entry` の呼び出し（`tree` と段の引数）で、入る段と消す名前を確かめる。
- [ ] **Step 4: SECURITY-CLAIMS の C-5（#343 の 2）。** 承認記録の「置き場の途中の symlink を辿らずに atomic に書き（#284。…）」の括弧に、保証が段へ入る前の lstat の判定と入るたびの全段の device と inode の照合（#297）までで、段の名前が続いていることと照合の途中・後の差し替えは確かめないこと（README の限界）を足す。
- [ ] **Step 5: 全角の「）」の後の半角空白（#341 の 3）。** 2 つの計画の「パス） が 0 件」と「パス） が PASS」を「パス）が 0 件」「パス）が PASS」にする。
- [ ] **Step 6:** `./lint.sh` を走らせる。Expected: rc 0、WARNING 0、`lint OK`（Markdown のアンカーと公開のホストのパスの検査を含む）。
- [ ] **Step 7:** commit（`docs: c3c のコメントと README・SECURITY-CLAIMS の文の範囲を実際に合わせる（#330・#332・#341・#343）`）。

### Task 8: 全体の確認と PR

- [ ] **Step 1:** **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → **REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch。次を走らせ、結果を記録する。
  - `./lint.sh`: rc 0、WARNING 0、`lint OK`。
  - 変えた試験のファイル 6 つ（`test_launch_preflight.py`・`test_c3c_launch.py`・`test_claude_project_launch.py`・`test_test_build_check.py`・`test_test_build_tmp_root.py`・`test_c3c_internal_names.py`）: すべて `OK`。
  - `./test-build.sh --launcher-only`: `FAIL=0`。
  - not run: コンテナのビルドなど、ほかの `test-build.sh` のモード（試験・コメント・文書だけの変更のため）。
- [ ] **Step 2:** push の前に jj1xgo に確かめる（`.claude/AGENTS.md` の決まり）。承認を受けたら push して PR を作る。PR 本文に、直した項（Issue と項の番号）、変異の確かめの結果、残した項（Task 6 の Step 2・3 で試験を足せなかったものがあれば）、検証、区分（軽量。計画レビューと PR 前のレビューなし）を書く。署名は `— <実際のモデル名> (c3c)`。
- [ ] **Step 3:** 各 Issue（#328・#330・#332・#340・#341・#342・#343）に、この PR で直した項と残る項をコメントする（マージの後でなく、PR を作った時点で「この PR で直す予定」として書く）。
- [ ] **Step 4:** handover に、PR 後の二重レビュー（作成に関わっていないセッション。Claude・Sol・Astra）とマージが残ることを書く。

---

計画レビュー: 区分が軽量なので行わない（グローバル指示「レビューの段階」）。承認の後、この計画を `docs/superpowers/plans/2026-12-18-minor-cleanup-light.md` に置いて commit する。

区分: 軽量（試験・コメント・文書だけで、起動を止める条件・終了コード・`test-build.sh` の判定を変えない。前例は #320・#327。jj1xgo が範囲の案の選択で「軽量、PR 後レビュー 1 回」を選んだ）
推奨実装: Sonnet（判定順の 6。計画が手順と Expected まで決めていて、`~/.claude`・秘密・セキュリティ境界に触れない。計画者と同じ Opus にしない理由は、設計判断が残らず、変異の確かめも手順で決まっているため）
実装: Sonnet（jj1xgo 指定、2026-12-18）。実行方法は executing-plans。
