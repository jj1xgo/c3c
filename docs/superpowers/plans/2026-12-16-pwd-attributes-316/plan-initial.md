# 起動の前に PWD に付いた属性で止める（#316）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

`BASH_ENV` などで起動の前に変数 `PWD` へ属性が付いていると、c3c の `cd` の後の `$PWD` が実際と違う値になる（`-l`・`-u`・`-c` は綴りが変わり、SHARED_MOUNT・AGENTS_DIR・HOME_MOUNT の実体、`--check` の正規化、`.c3c` の照合に効く）。`-n`（nameref）では本体のシェルの `cd -- "$WORKING_DIR"` が参照先（例 `HOME`）を書き換える。`-i`・`-r` は `cd` が失敗し、原因の読めない「ディレクトリを開けません」で止まる。jj1xgo が 2026-12-16 に「冒頭で調べて止める」方式を選び、設計を承認した。

**Goal:** 起動の直後、最初の `cd` より前に `PWD` の属性を見て、export（`x`）と trace（`t`）以外があれば、どのモードでも理由の分かる `ERROR:` を出して終了コード 1 で止める。

**Architecture:** `c3c` の冒頭の受け継いだ状態を断つ処理の最後（#309 の `trap - HUP TERM` の直後）に、`declare -p PWD` の属性の欄を正規表現で読む `if` を 1 つ足す。変数に代入しない（`BASH_REMATCH` だけ使う）ので、#292 の内部の変数の一覧は変えない。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、Python unittest（`tests/test_c3c_launch.py` の `LaunchCase`）、`test-build.sh`（`run_ledger_newline_launcher_tests` の T8）。

**Spec:** `docs/superpowers/specs/2026-12-16-pwd-attributes-316-design.md`（ブランチ `worktree-pwd-attrs-316` の 0685f83）

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/pwd-attrs-316`（c3c の checkout からの相対。ブランチ `worktree-pwd-attrs-316`、基点 5506ec7）。普段の checkout を切り替えない。
- `c3c` を変える前に `docs/development-invariants.md` の 17〜20 行目（#291・#299・#292 の受け継いだ状態を断つ項）と 31 行目（ディレクトリ解決で `$PWD` を使わない、#308）を読む。
- 判定は `declare -p PWD 2>/dev/null` の出力に `^declare\ -([A-Za-z-]+)\ ` を当て、`${BASH_REMATCH[1]}` に `x`・`t`・`-` 以外の文字があれば止める。`${PWD@a}` は使わない（nameref のとき参照先の属性を返す）。`declare -p` が失敗する（`PWD` が無い）ときは進む。新しい変数に代入しない（代入するなら #292 の一覧と `tests/test_c3c_internal_names.py` に足す必要が出る）。
- 置き場所: `c3c` の `trap - HUP TERM`（今の 74 行目）の直後、`defer_hup_term()` の定義のコメントより前。止め方は `RUN_DIR` の解決の失敗（今の 372〜373 行目）と同じ `echo … >&2` と `exit 1`（`guard_fail` を使わない。`--check` でも `[FAIL]` でなく `ERROR:` で終わる）。
- エラーの文（逐語。2 行。`<属性>` は `${BASH_REMATCH[1]}`）:
  - `ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています（declare -<属性>）。PWD に属性があると、c3c は作業ディレクトリやマウント元のパスを正しく扱えません。`
  - `属性を付けている設定（BASH_ENV のファイルなど）から PWD の declare・readonly を外してから起動してください。`
- 公開の文書（計画・レビュー資料・README・不変条件）にホストの絶対パス・private リポジトリの Issue 名を書かない。commit の前に `grep -rn '/home/' docs/superpowers/plans/2026-12-16-pwd-attributes-316*` が 0 件であることを確かめる。

## Review Focus

- R1 `BASH_ENV` で `unset PWD` された起動は、今と同じに進む（止めない）→ Task 1 の `test_pwd_without_value_attributes_launch` に入れる。
- R2 `declare +x PWD`（export を外しただけ。属性の欄が `-`）は進む → 同じ試験に入れる。
- R3 属性の組み合わせ（`declare -la PWD`。`+a` で外せない形）も止まる → `test_pwd_attributes_stop_before_podman` に入れる。
- R4 nameref の先が無い変数（`declare -n PWD=NOPE`）も止まる → 同じ試験に入れる。
- R5 `--help` も止まる（引数の解析より前に `cd` が走るため、設計で全モードと決めた）→ `test_pwd_attributes_stop_every_mode` に入れる。

---

### Task 1: 冒頭の判定と試験・文書

**Files:**
- Modify: `c3c`（`trap - HUP TERM` の直後）
- Modify: `tests/test_c3c_launch.py`（`MainRunNameTests` の後に新しい class）
- Modify: `test-build.sh`（`run_ledger_newline_launcher_tests` の T8、今の 1639〜1656 行目）
- Modify: `docs/development-invariants.md`（#292 の項〈20 行目〉の直後に 1 項）
- Modify: `README.md`（196 行目の受け継いだ設定の段落の末尾に 1 文）

**Interfaces:**
- Produces: エラーの文の 1 行目の先頭 `ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています` を試験が照合する。

- [ ] **Step 1: 落ちる試験を書く（`tests/test_c3c_launch.py`）**

`class InheritedPwdAttributeTests(LaunchCase)` を足す（`MESSAGE` は class の属性にし、試験の中では `self.MESSAGE` で参照する）。`BASH_ENV` は `self.root / 'pwd-attr.sh'` に 1 行を書いて `env_extra={'BASH_ENV': str(path)}` で渡す（補助のメソッド `bash_env(self, line) -> dict`）。

```python
MESSAGE = 'ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています'

def test_pwd_attributes_stop_before_podman(self):
    for line in ('declare -l PWD', 'declare -u PWD', 'declare -c PWD', 'declare -i PWD',
                 'declare -n PWD=HOME', 'declare -n PWD=NOPE', 'declare -a PWD', 'declare -A PWD',
                 'readonly PWD', 'declare -la PWD'):
        with self.subTest(line=line):
            before = self.snapshot(self.home)
            result = self.run_c3c(self.proj, env_extra=self.bash_env(line))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(MESSAGE, result.stderr)
            self.assertEqual(self.calls, [])
            self.assertEqual(self.snapshot(self.home), before)
    # 属性の欄をそのまま出す（-l の例）。
    self.assertIn('（declare -xl）', self.run_c3c(self.proj, env_extra=self.bash_env('declare -l PWD')).stderr)

def test_pwd_attributes_stop_every_mode(self):
    for args in (('--check', str(self.proj)), ('--clean', str(self.proj)), ('-b', str(self.proj)), ('--help',)):
        with self.subTest(args=args):
            result = self.run_c3c(*args, env_extra=self.bash_env('declare -l PWD'))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(MESSAGE, result.stderr)
            self.assertEqual(self.calls, [])

def test_pwd_without_value_attributes_launch(self):
    for line in ('declare -x PWD', 'declare -t PWD', 'declare +x PWD', 'unset PWD'):
        with self.subTest(line=line):
            result = self.run_c3c(self.proj, env_extra=self.bash_env(line))
            self.assert_single_run(result)
            self.assertNotIn(MESSAGE, result.stderr)
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_launch.InheritedPwdAttributeTests -v`
Expected: `test_pwd_attributes_stop_before_podman` と `test_pwd_attributes_stop_every_mode` が FAIL（`-l` などで rc 0、`-i` などは文が違う）。`test_pwd_without_value_attributes_launch` は PASS（今の動きの確認）。想定と違う結果なら、止まって jj1xgo に報告する。

- [ ] **Step 3: `c3c` に判定を足す**

Global Constraints の置き場所・判定・文のとおり。コメントに #316、`${PWD@a}` を使わない理由、`x`・`t` を許す理由（値も `cd` も変えない）、`PWD` が無いときは進むことを書く。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_c3c_launch.InheritedPwdAttributeTests tests.test_c3c_internal_names -v`
Expected: すべて PASS。

- [ ] **Step 5: `test-build.sh` の T8 を止まる形に書き換える**

T8 のコメントを「起動の前に PWD に属性が付いていたら冒頭で止まる（#316。#308 の T8 は起動できることを見ていた）」にし、`proj="$root/Mixed"; run_launcher` と `nm` の取得を外す。2 つの `check` を次に替える（`out`・`rc` の取り方は今のまま。`--check` も `&& rc=0 || rc=$?` で rc を取る）。
- `"BASH_ENV で PWD に小文字の属性が付いていると通常起動は冒頭で止まる（#316）"`: rc が 1、`out` にエラーの文の 1 行目の先頭を含み、`PROJECT: ` の行が無い。
- `"BASH_ENV で PWD に小文字の属性が付いていると check も冒頭で止まる（#316）"`: rc が 1、`out` にエラーの文の 1 行目の先頭を含み、`[INFO] 設定ディレクトリ` を含まない。

- [ ] **Step 6: 文書を足す**

- `docs/development-invariants.md`: #292 の項の直後に「受け継いだ `PWD` の属性で止める（#316）」の項。置き場所（#309 の `trap - HUP TERM` の直後、最初の `cd` より前）、判定（`declare -p` の属性の欄、`x`・`t` 以外で止める、`${PWD@a}` を使わない理由）、止め方（`ERROR:` と exit 1、どのモードでも、podman を呼ぶ前・記録を書く前）、`PWD` が無いときは進むこと、試験の名前（`InheritedPwdAttributeTests`）。31 行目は変えない。
- `README.md` 196 行目の段落の末尾: 「起動するシェルの `BASH_ENV` などで変数 `PWD` に export・trace 以外の属性（`declare -l`・`declare -n`・`readonly` など）が付いていると、c3c は作業ディレクトリやマウント元のパスを正しく扱えないので、どのモードでも最初に `ERROR:` を出して終了コード 1 で止まる（[`#316`](https://github.com/jj1xgo/c3c/issues/316)）。」

- [ ] **Step 7: lint と launcher の試験**

Run: `./lint.sh` → Expected: 終了コード 0・警告ゼロ（Compose 検証を飛ばしたら理由と `not run`）。
Run: `./test-build.sh --launcher-only` → Expected: 失敗 0（T8 の 2 つの新しい名前の `check` が OK）。

- [ ] **Step 8: Commit**

```bash
git add -- c3c tests/test_c3c_launch.py test-build.sh docs/development-invariants.md README.md
git commit -m "fix: #316 起動の前に PWD に付いた属性で止める"
```

### Task 2: 実機の確かめと取り込み

**Files:** なし（記録は vault の台帳と PR）

- [ ] **Step 1: 実機で確かめる**

worktree の `./c3c` を直接呼ぶ（普段の checkout の `c3c` は使わない）。
- `BASH_ENV=<(echo 'declare -l PWD') ./c3c --check <実在するプロジェクト>` → 2 行のエラーの文、終了コード 1。
- `./c3c --check <同じプロジェクト>` → 今までどおりの診断（`ERROR:` の #316 の文が無い）。

- [ ] **Step 2: PR 前の二重レビュー**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review
区分が境界なので、`claude-review`・`codex-review`（Sol と Astra。グローバル指示の『ホストのレビューの Codex 側に Astra（6.3）も加える』）で PR 前の二重レビューを行い、Critical・Important を直して確認限定巡を終える。

- [ ] **Step 3: 完了の確かめと PR**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch
push は jj1xgo に確かめてから。PR 本文に判定・未対応の Minor・`not run` の理由を書き、レビューの全文を PR コメントに載せる（ホストの絶対パスを外す）。PR 後のレビューとマージは、作成に関わっていない対話セッションに handover で渡す。

- [ ] **Step 4: SemVer の判定**

既定の挙動（`PWD` に属性が付いた起動が止まる）が変わるので、マージ後に `release-tag` skill の手順で番号案（見込みは PATCH。誤った値で進んでいた起動を止める不具合の修正）と根拠を示す。`--check` も同じ文で止まることを Step 1 で確かめているので、移行の検出は満たす。

区分: 境界（SHARED_MOUNT・AGENTS_DIR・HOME_MOUNT のマウント元の解決と `.c3c` の照合の前提を変え、`docs/development-invariants.md` の不変条件に項を足すため。計画・PR 前・PR 後の 3 段で二重レビュー）
推奨実装: Opus（判定順の 1〜5 には当たらず 6 の既定は Sonnet だが、マウント元の解決の前提というセキュリティ境界を含むので Opus を推す条件に当たる。Codex は c3c では専らレビュアー〈2026-11-06 jj1xgo の方針〉。手順は具体的なので Sonnet でも書ける見込みだが、境界の条件で外した）。実行方法は executing-plans（Task が 2 つで直列、1 セッションに収まる）。
