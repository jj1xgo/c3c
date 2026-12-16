# 起動の前に PWD に付いた属性で止める（#316）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

`BASH_ENV` などで起動の前に変数 `PWD` へ属性が付いていると、c3c の `cd` の後の `$PWD` が実際と違う値になる（`-l`・`-u`・`-c` は綴りが変わり、SHARED_MOUNT・AGENTS_DIR・HOME_MOUNT の実体、`--check` の正規化、`.c3c` の照合に効く）。`-n`（nameref）では本体のシェルの `cd -- "$WORKING_DIR"` が参照先（例 `HOME`）を書き換える。`-i`・`-r` は最初の `cd`（c3c の置き場 `RUN_DIR` の解決）が失敗し、原因の読めない「起動スクリプトの実体を解決できません」で止まる見込み（設計の表の「ディレクトリを開けません」は別の `cd` の文。Task 1 Step 0 で設計を直す）。jj1xgo が 2026-12-16 に「冒頭で調べて止める」方式を選び、設計を承認した。計画レビューの後、判定の置き場所を「引数の解析の後、最初の `cd` の前」に改めた（下の「計画レビューの後に改めた点」）。

**Goal:** 引数の解析の後、最初の `cd` より前に `PWD` の属性を見て、export（`x`）と trace（`t`）以外があれば、理由の分かる `ERROR:` を出して終了コード 1 で止める（通常起動・`--check`・`--clean`・`-b`。`--help` と引数の誤り〈終了コード 2〉は引数の解析の中で終わるので今のまま）。

**Architecture:** `c3c` の引数の検査（#118 の `--clean-missing` の併用の検査）の後、`resolve_launcher_path()` の前のコメントより前に、`declare -p PWD` の出力から属性の欄を切り出して見る数行を足す。切り出しに使う変数 `pwd_attrs` を #292 の内部の変数の一覧に足す。

**Tech Stack:** bash（`c3c`、`set -euo pipefail`）、Python unittest（`tests/test_c3c_launch.py` の `LaunchCase`）、`test-build.sh`（`run_ledger_newline_launcher_tests` の T8）。

**Spec:** `docs/superpowers/specs/2026-12-16-pwd-attributes-316-design.md`（ブランチ `worktree-pwd-attrs-316` の 0685f83。Task 1 Step 0 で追記する）

## 計画レビューの後に改めた点

- 判定の置き場所（jj1xgo が 2026-12-16 に AskUserQuestion で「引数の解析の後」を選んだ）: 設計は「`--help` を含む全モードで止める。置き場の解決の `cd` がすべてのモードの前に走るため」としたが、引数の解析（`parse_cli_args`。`--help` の `exit 0` と引数の誤りの `exit 2` を含む）は最初の `cd` より前に終わる（Claude I1 で分かった。計画者が 293・372 行目で確かめた）。冒頭に置くと、影響を受けていない `--help` を止め、引数の誤りの終了コードを 2 から 1 に変えるので、引数の検査の後に置く。
- 切り出しの形（計画者の判断。Sol C1）: `[[ … =~ … ]]` は `BASH_REMATCH` に書くので、`BASH_ENV` が `readonly BASH_REMATCH` にすると判定が壊れる。変数とパラメータ展開で切り出す。属性の欄が読めない出力は止める側に倒れる（Claude M4）。

## PR 前のレビューの後に改めた点（2026-12-16）

- 属性の読み方（計画者の判断。PR 前のレビューの Sol I1・Astra I1）: 下の Global Constraints の判定（`$(declare -p PWD)` から属性の欄を切り出す逐語の形）は、コマンド置換で読むので、`BASH_ENV` が xtrace を標準出力に向けると（`BASH_XTRACEFD=1`、`set -x`）出力にトレースが混ざって欄が `xx` になり、ファイル記述子が足りないと置換が失敗して「属性なし」の枝に入り、どちらも `declare -l PWD` を見落とした（再現した）。「出力が `declare -` で始まらないときは止まる」という説明も、空の出力や `x` だけの語では成り立たなかった。実装（2577dec）はコマンド置換を使わず、`${PWD@a}` で読む。nameref は先に `[[ -R PWD ]]` で見て `n` とし、`PWD` が無く属性も読めないときは subshell の `cd /` で参照先の無い nameref かを見分ける。`${PWD@a}` は `PWD` が無いと `set -u` で止まるので、その 1 行だけ `set +u` にする。止める属性・許す属性（`x`・`t`）・`PWD` が無いときに進むこと・エラーの文は変えない。設計の追記と `docs/development-invariants.md` の #316 の項が今の形の正本で、下の Global Constraints の判定の段落は計画の承認時の記録として残す（→ 改めた）。
- 試験の追加: `test_pwd_attributes_stop_when_trace_goes_to_stdout`（Expected: `declare -l PWD`・`BASH_XTRACEFD=1`・`PS4="x "`・`set -x` の `BASH_ENV` で、rc 1、2 行の文、podman を呼ばず HOME を書かない）、`test_pwd_attributes_stop_without_free_file_descriptors`（Expected: `declare -l PWD` と `ulimit -Sn 5` で同じ。上限 4 では文を出す `echo` も失敗する）。止まる形に `unset PWD` の後の `declare -l PWD`・`readonly PWD`・`declare -n PWD` を足した。R4 の試験は usage の 1 行目と、引数の検査（位置引数 2 つ、`--bypass --clean`、`--clean --check`）の終了コード 2 も見る。

## Global Constraints

**REQUIRED SUB-SKILL:** Use superpowers:test-driven-development（コードを変える計画。Task 1 の前に 1 回読み込む）

- 作業場所: worktree `.claude/worktrees/pwd-attrs-316`（c3c の checkout からの相対。ブランチ `worktree-pwd-attrs-316`、基点 5506ec7）。普段の checkout を切り替えない。実装者は、この計画の承認の範囲でこのブランチに commit してよい。push は jj1xgo に確かめてから。
- `c3c` を変える前に `docs/development-invariants.md` の 17〜20 行目（#291・#299・#292 の受け継いだ状態を断つ項）、30 行目（起動可否を判定するガードは `guard_*` 関数）、31 行目（ディレクトリ解決で `$PWD` を使わない、#308）、38 行目（`c3c` 入口と終了コード）を読む。
- 判定（逐語。→ 改めた: 上の「PR 前のレビューの後に改めた点」）。置き場所は、`c3c` の #118 の併用の検査（`echo "ERROR: --clean-missing は --check と併用してください。…" >&2` と `exit 2` の `fi`）の直後、`# 自身の実体の親ディレクトリ（アセットの基点）。` のコメントより前:

  ```bash
  pwd_attrs=$(declare -p PWD 2>/dev/null) || pwd_attrs='declare -- PWD'
  pwd_attrs=${pwd_attrs#declare -}
  pwd_attrs=${pwd_attrs%% *}
  if [[ $pwd_attrs == *[!xt-]* ]]; then
    echo "<エラーの文の 1 行目>" >&2
    echo "<エラーの文の 2 行目>" >&2
    exit 1
  fi
  ```

  `declare -p` が失敗する（`PWD` が無い）ときは属性なしとして進む。出力が `declare -` で始まらないときは、切り出した欄が `declare` になって止まる。`${PWD@a}` は使わない（nameref のとき参照先の属性を返す）。`guard_fail` は使わない（`--check` の `[FAIL]` の集計より前の、モード共通の前段処理。`RUN_DIR` の解決の失敗と同じ `echo` と `exit 1`）。
- `pwd_attrs` を `c3c` の #292 の `export -n \` の一覧の下の段（小文字始まり）に ABC 順で足す（`protected_mids` の後、`q_new` の前）。
- エラーの文（逐語。2 行。`${pwd_attrs}` は切り出した属性の欄）:
  - `ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています（declare -${pwd_attrs}）。PWD に属性があると、c3c は作業ディレクトリやマウント元のパスを正しく扱えません。`
  - `属性を付けている設定（BASH_ENV のファイルなど）から PWD の declare・readonly を外してから起動してください。`
- 公開の文書（`docs/superpowers/` の計画・レビュー資料・設計、README、不変条件）にホストの絶対パス・private リポジトリの Issue 名を書かない。確かめ方: まず `ls -d docs/superpowers/plans/2026-12-16-pwd-attributes-316.md docs/superpowers/plans/2026-12-16-pwd-attributes-316/ docs/superpowers/specs/2026-12-16-pwd-attributes-316-design.md` で 3 つがあることを確かめ（無ければ grep しない）、次に `grep -rnE '/home/[a-z]|-home-[a-z]' <同じ 3 つ>`（終了コード 1 が「一致なし」、0 は直す、2 以上は検査の失敗）。計画者は承認の直後に、記録節を含む確定版の計画（`2026-12-16-pwd-attributes-316.md`）とレビュー資料（`2026-12-16-pwd-attributes-316/` に `plan-initial.md` と各レビュアーの最終メッセージ。記録節の一時パスは資料の名前に置き換える）を置き、この確かめの後に commit する。Task 1 Step 8・Task 2 の commit の前にも実行する。
- 試験の単独実行は `PYTHONPATH=tests` を付ける（`tests/test_c3c_launch.py` が `import test_c3c_internal_names` するため）。

## Review Focus

- R1 `BASH_ENV` で `unset PWD` された起動は、今と同じに進む → `test_pwd_without_value_attributes_launch`。
- R2 `declare +x PWD`（属性の欄が `-`）と `declare -t +x PWD`（`t` だけ）は進む → 同じ試験。
- R3 属性の組み合わせ（`declare -la PWD`）、nameref の先が無い変数（`declare -n PWD=NOPE`）、`readonly BASH_REMATCH` と `declare -l PWD` の組も止まる → `test_pwd_attributes_stop_before_podman`。
- R4 `--help` は属性があっても終了コード 0 で usage を出し、未知のオプションは終了コード 2 のまま → `test_pwd_attributes_leave_help_and_usage_errors`。
- R5 止まるまでに podman を呼ばず、HOME の下（台帳・記録）を書かない。全モードで → 2 つの止まる試験で `self.calls` と `snapshot(self.home)` を見る。
- R6（PR 前のレビューで足した）xtrace を標準出力に向けた `BASH_ENV` と、ファイル記述子の不足でも見落とさない → `test_pwd_attributes_stop_when_trace_goes_to_stdout`・`test_pwd_attributes_stop_without_free_file_descriptors`。

---

### Task 1: 判定と試験・文書

**Files:**
- Modify: `c3c`（#292 の一覧、#118 の検査の直後）
- Modify: `tests/test_c3c_launch.py`（`MainRunNameTests` の後に新しい class）
- Modify: `test-build.sh`（`run_ledger_newline_launcher_tests` の `local` の行と T8）
- Modify: `docs/development-invariants.md`、`README.md`
- Modify: `docs/superpowers/specs/2026-12-16-pwd-attributes-316-design.md`（追記）

**Interfaces:**
- Produces: エラーの文の 1 行目の先頭 `ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています` と 2 行目の全文を試験が照合する。

- [ ] **Step 0: 設計に追記する**

設計の先頭の承認の行の後に「## 計画レビューの後に改めた点（2026-12-16）」を足し、この計画の「計画レビューの後に改めた点」の 2 項を写す。設計の「決めたこと」の置き場所の項と、表の `-i`・`-r` の行（文は「起動スクリプトの実体を解決できません」の見込み）に「→ 改めた」の印を付ける（元の文は消さない）。

- [ ] **Step 1: 落ちる試験を書く（`tests/test_c3c_launch.py`）**

`class InheritedPwdAttributeTests(LaunchCase)` を足す。class の属性 `MESSAGE = 'ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています'` と `HINT = '属性を付けている設定（BASH_ENV のファイルなど）から PWD の declare・readonly を外してから起動してください。'`。補助のメソッド `bash_env(self, text) -> dict` は `self.root / 'pwd-attr.sh'` に `text + '\n'` を書いて `{'BASH_ENV': str(path)}` を返す。

```python
def assert_stopped(self, result, before):
    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
    self.assertIn(self.MESSAGE, result.stderr)
    self.assertIn(self.HINT, result.stderr)
    self.assertEqual(self.calls, [])
    self.assertEqual(self.snapshot(self.home), before)

def test_pwd_attributes_stop_before_podman(self):
    for text in ('declare -l PWD', 'declare -u PWD', 'declare -c PWD', 'declare -i PWD',
                 'declare -n PWD=HOME', 'declare -n PWD=NOPE', 'declare -a PWD', 'declare -A PWD',
                 'readonly PWD', 'declare -la PWD', 'readonly BASH_REMATCH\ndeclare -l PWD'):
        with self.subTest(text=text):
            before = self.snapshot(self.home)
            self.assert_stopped(self.run_c3c(self.proj, env_extra=self.bash_env(text)), before)
    self.assertIn('（declare -xl）', self.run_c3c(self.proj, env_extra=self.bash_env('declare -l PWD')).stderr)

def test_pwd_attributes_stop_every_mode(self):
    for args in (('--check', str(self.proj)), ('--clean', str(self.proj)), ('-b', str(self.proj))):
        with self.subTest(args=args):
            before = self.snapshot(self.home)
            self.assert_stopped(self.run_c3c(*args, env_extra=self.bash_env('declare -l PWD')), before)

def test_pwd_attributes_leave_help_and_usage_errors(self):
    help_result = self.run_c3c('--help', env_extra=self.bash_env('declare -l PWD'))
    self.assertEqual(help_result.returncode, 0, help_result.stderr)
    self.assertNotIn(self.MESSAGE, help_result.stderr)
    bad = self.run_c3c('--bogus', env_extra=self.bash_env('declare -l PWD'))
    self.assertEqual(bad.returncode, 2, bad.stderr)
    self.assertNotIn(self.MESSAGE, bad.stderr)
    # BASH_REMATCH を readonly にされても、判定は =~ を使わないので --help は変わらない（Sol C1）。
    rematch = self.run_c3c('--help', env_extra=self.bash_env('readonly BASH_REMATCH'))
    self.assertEqual(rematch.returncode, 0, rematch.stderr)

def test_pwd_without_value_attributes_launch(self):
    for text in ('declare -x PWD', 'declare -t PWD', 'declare -t +x PWD', 'declare +x PWD', 'unset PWD'):
        with self.subTest(text=text):
            result = self.run_c3c(self.proj, env_extra=self.bash_env(text))
            self.assert_single_run(result)
            self.assertNotIn(self.MESSAGE, result.stderr)
```

- [ ] **Step 2: 落ちることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests python3 -m unittest test_c3c_launch.InheritedPwdAttributeTests -v`
Expected: `test_pwd_attributes_stop_before_podman` と `test_pwd_attributes_stop_every_mode` が FAIL（`-l` などで rc 0 か、`-i`・`-r` で `MESSAGE` が無い）。`test_pwd_attributes_leave_help_and_usage_errors` と `test_pwd_without_value_attributes_launch` は PASS（今の動きの確認）。想定と違う結果なら、止まって jj1xgo に報告する。

- [ ] **Step 3: `c3c` に判定を足す**

Global Constraints の判定・置き場所・文と、#292 の一覧への `pwd_attrs` の追加のとおり。コメントに #316、引数の解析の後に置く理由（`--help` と引数の誤りは最初の `cd` より前に終わり、属性の影響を受けない）、`x`・`t` を許す理由（値も `cd` も変えない）、`${PWD@a}` と `=~` を使わない理由、`PWD` が無いときは進むことを書く。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests python3 -m unittest test_c3c_launch.InheritedPwdAttributeTests test_c3c_internal_names -v`
Expected: すべて PASS（`test_c3c_internal_names` が `pwd_attrs` の一覧への追加を確かめる）。

- [ ] **Step 5: `test-build.sh` の T8 を止まる形に書き換える**

T8 のコメントを「起動の前に PWD に属性が付いていたら、最初の cd より前に止まる（#316。#308 の T8 は起動できることを見ていた）」にする。`proj="$root/Mixed"; run_launcher`・その後の `nm`・`printf`・`launcher_sandbox_reset_records` の対照の起動と、`nb` の取り出し、ログの `nm=$nm nb=$nb` を外し、`run_ledger_newline_launcher_tests` の `local` の行から `nm nb` を外す。T8 の後の `launcher_sandbox_cleanup`（関数の最後の行）は残す。2 つの `check` を次に替える（`--check` も `&& rc=0 || rc=$?` で rc を取り、ログに `rc=$rc` を残す）。
- `"BASH_ENV で PWD に小文字の属性が付いていると通常起動は最初の cd より前に止まる（#316）"`: rc が 1、`out` にエラーの文の 1 行目の先頭を含み、`PROJECT: ` で始まる行が無い。
- `"BASH_ENV で PWD に小文字の属性が付いていると check も最初の cd より前に止まる（#316）"`: rc が 1、`out` にエラーの文の 1 行目の先頭を含み、`[INFO] 設定ディレクトリ` を含まない。

- [ ] **Step 6: 文書を足す**

- `docs/development-invariants.md`: #292 の項の直後に「受け継いだ `PWD` の属性で止める（#316）」の項。置き場所（引数の検査の後、最初の `cd`〈`RUN_DIR` の解決〉より前。`--help` と引数の誤りは今のまま）、判定（`declare -p` の属性の欄、`x`・`t` 以外で止める、読めない出力は止める、`${PWD@a}` と `=~` を使わない理由）、止め方（`ERROR:` と exit 1、`guard_*` でないモード共通の前段処理で、30 行目のガードの共用の対象外）、`PWD` が無いときは進むこと、`pwd_attrs` が #292 の一覧にあること、試験の名前（`InheritedPwdAttributeTests` と T8）。30 行目（起動可否を判定するガードは `guard_*`）の項の末尾にも「モード共通の前段処理（#316 の `PWD` の属性の判定）はこの対象外で、`guard_*` にしない」と、新しい項を指す 1 文を足す。31 行目は変えない。
- `README.md`:
  - 196 行目の段落の末尾に 1 文: 「起動するシェルの `BASH_ENV` などで変数 `PWD` に export・trace 以外の属性（`declare -l`・`declare -n`・`readonly` など）が付いていると、c3c は作業ディレクトリやマウント元のパスを正しく扱えないので、通常起動・`--check`・`--clean`・`-b` は最初に `ERROR:` を出して終了コード 1 で止まる（`--help` と引数の誤りは今までどおり。[`#316`](https://github.com/jj1xgo/c3c/issues/316)）。」
  - 190 行目の `--check` の終了コードの項の末尾に: 「診断の前に `PWD` の属性で止まったとき（[`#316`](https://github.com/jj1xgo/c3c/issues/316)）は、診断を出さずに `ERROR:` と終了コード 1 で終わる。」
  - 614 行目（c3c の置き場の項）の後に「**PWD の属性**」の項: 起動の前に `PWD` に export・trace 以外の属性があれば、引数の検査の後、どのモードでも最初の `cd` より前に止まる（終了コード 1。#316）。

- [ ] **Step 7: lint と launcher の試験**

Run: `./lint.sh` → Expected: 終了コード 0・警告ゼロ（Compose 検証を飛ばしたら理由と `not run`）。
Run: `./test-build.sh --launcher-only` → Expected: 終了コード 0、T8 の 2 つの新しい名前の `check` が `[PASS]`、失敗 0。

- [ ] **Step 8: Commit**

公開の文書の grep（Global Constraints）を実行して一致なしを確かめてから:

```bash
git add -- c3c tests/test_c3c_launch.py test-build.sh docs/development-invariants.md README.md docs/superpowers/specs/2026-12-16-pwd-attributes-316-design.md
git commit -m "fix: #316 起動の前に PWD に付いた属性で止める"
```

### Task 2: 実機の確かめ、PR 前のレビュー、PR

**Files:** なし（記録は vault の台帳・review-data・PR）

- [ ] **Step 1: 実機で確かめる**

worktree の `./c3c` を直接呼ぶ（普段の checkout の `c3c` は使わない）。対象は `.c3c` を持つ c3c 自身の checkout（`$checkout`。c3c 自身の checkout のパス）。
- `BASH_ENV=<(echo 'declare -l PWD') ./c3c --check "$checkout"` → 2 行のエラーの文、終了コード 1。
- `./c3c --check "$checkout"` → 診断の行（`[INFO] 設定ディレクトリ:` など）が出て、#316 の文が無い。終了コードと診断の行をログに残す。
- `BASH_ENV=<(echo 'declare -l PWD') ./c3c --help` → usage、終了コード 0。

- [ ] **Step 2: PR 前の二重レビュー**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review
区分が境界なので、`~/.agents/skills/claude-review/SKILL.md` と `~/.agents/skills/codex-review/SKILL.md`（Sol と Astra。グローバル指示の『ホストのレビューの Codex 側に Astra（6.3）も加える』）の手順で、`5506ec7..<Task 1 の HEAD>` の差分をレビューする。Critical・Important を直して確認限定巡を終え、直した commit を足したら、Task 1 Step 7 の 2 つと Step 1 を最終の HEAD でやり直す。初回の結果は `~/.agents/skills/review-data/SKILL.md` の表と月次台帳（`knowledge/モデル別の実績-本運用-2026-12.md`）に、当否と所要・枠の残量を付けて書く。

- [ ] **Step 3: 完了の確かめ**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion
最終の HEAD の SHA と、Step 2 でやり直した検証の結果（lint・`--launcher-only`・実機）を対応づけて確かめる。完了の報告の前に、初回のレビューで未確認の当否を見直す（review-data の SKILL.md）。

- [ ] **Step 4: PR を作る**

**REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch
push は jj1xgo に確かめてから。PR 本文に判定・未対応の Minor・`not run` の理由を書き、末尾に `— Opus 5.5 (c3c)` の形で実効モデルの署名を付ける。Claude・Sol・Astra のレビューの全文を、それぞれ別の PR コメントに載せる（投稿の前にホストの絶対パスを外す）。PR 後のレビューとマージは、作成に関わっていない対話セッションに handover で渡す。

- [ ] **Step 5: SemVer の判定を handover に書く**

README の「バージョニング」節（946〜950 行目）の基準に照らして番号案と根拠を書く。見込みは MAJOR（`declare -l PWD`〈パスが小文字だけなら今は起動できる〉や `declare -a PWD`〈値が変わらない〉の起動が止まるようになり、利用者が設定を直す必要があるため。決めるのは jj1xgo）。PATCH とするなら、その起動を互換の対象外とする根拠を書く。`--check` も同じ文で止まることを Step 1 で確かめているので、移行の検出は満たす。タグの提案はマージの後に、マージしたセッションが `.claude/skills/release-tag/SKILL.md` の手順で jj1xgo に出す。

区分: 境界（SHARED_MOUNT・AGENTS_DIR・HOME_MOUNT のマウント元の解決と `.c3c` の照合の前提を変え、`docs/development-invariants.md` の不変条件に項を足すため。計画・PR 前・PR 後の 3 段で二重レビュー）
推奨実装: Opus（判定順の 1〜5 には当たらず 6 の既定は Sonnet だが、マウント元の解決の前提というセキュリティ境界を含むので Opus を推す条件に当たる。Codex は c3c では専らレビュアー〈2026-11-06 jj1xgo の方針〉。手順は具体的なので Sonnet でも書ける見込みだが、境界の条件で外した）。実行方法は executing-plans（Task が 2 つで直列、1 セッションに収まる）。
実装: Opus（jj1xgo 指定、2026-12-16。計画を書いたこのセッションの claude-opus-5-5 が executing-plans で続ける）

## 計画レビューの記録

- Self-Review: 試験の `MESSAGE` の置き場所が決まっていなかったのを、class の属性にすると書いた（コード例の参照は直し漏れ。Claude M1・Sol I1・Astra I2）。仕様の網羅（設計の決めたことの 6 項）、仮置き、名前、スキルの指定は指摘なし
- 版: `plan-initial.md` `2026-12-16-pwd-attributes-316/plan-initial.md`
- 照合: ホストの Sol と Astra は、認定のキー（機械名、codex-cli 0.178.0、ハッシュ 6 つ、model、codex_home、普段の経路）と一致。後に同じキーの開始の行・補記の行・rc 1 の結果の行は無い
- Claude（claude-opus-5-5、所要 352 秒）: 修正後に渡せる。生の出力 `2026-12-16-pwd-attributes-316/claude-initial.md`
  - I1 `--help` を止める理由が誤り（引数の解析が最初の cd より前）、引数の誤りの終了コードが 2 から 1 に変わる → 採用（293・372 行目を確かめた。jj1xgo が「引数の解析の後」を選んだ。置き場所・R4・試験・文書を改めた）
  - I2 公開の文書の grep が計画自身の行に当たる、どの commit の前か不明 → 採用（`/home/[a-z]` の形と、実行する時点）
  - M1 コード例の `MESSAGE` → 採用
  - M2 行番号と消さない行 → 採用（置き場所を文字列の目印にし、`launcher_sandbox_cleanup` を残すと書いた）
  - M3 T8 の後片付け → 採用
  - M4 属性の欄が読めないときに進む → 採用（切り出しの形で止める側に倒れる）
  - M5 `-i`・`-r` の文 → 採用（Context と設計の追記）
  - M6 スキルのパスと Step 4 の担い手 → 採用
  - M7 SemVer の根拠 → 採用（Task 2 Step 5）
  - M8 README の `--check` と入口の項 → 採用（190・614 行目）
  - M9 2 行目の試験 → 採用（`HINT`）
- Codex（gpt-6.2-sol、所要 243 秒）: 修正後に渡せる。生の出力 `2026-12-16-pwd-attributes-316/codex-sol-initial.md`
  - C1 `readonly BASH_REMATCH` で判定が壊れる → 採用（変数とパラメータ展開で切り出す。試験の組を足した）
  - I1 unittest のコマンドが import エラー、`MESSAGE` の参照 → 採用（`PYTHONPATH=tests`）
  - I2 README の `--check` の終了コード、不変条件 30 行目との関係 → 採用
  - I3 PATCH の見込みが README の基準と合わない → 採用（Task 2 Step 5 で基準に照らす。MAJOR に当たりうると書いた）
  - I4 公開の計画を置く手順が無い、grep の対象が無い → 採用（計画者が承認の直後に置くと Global Constraints に書いた）
  - I5 直した後の検証のやり直し、review-data・台帳・署名、スキルの指定を分ける → 採用（Task 2 Step 2〜4）
  - M1 `--help` の理由 → 採用（Claude I1 と同じ。置き場所は jj1xgo の選択のとおり引数の解析の後）
  - M2 xtrace で `declare -p` の出力が出る → 不採用（xtrace は調べるための出力で、ほかの箇所でもパスを出す。`PWD` の値は秘密でない）
  - M3 T8 の整理と `[PASS]`、実機の対照の確かめ方 → 採用
- Codex（gpt-6.3-astra、所要 278 秒）: 修正後に渡せる。生の出力 `2026-12-16-pwd-attributes-316/codex-astra-initial.md`
  - I1 unittest のコマンドが import エラー → 採用（Sol I1 と同じ）
  - I2 `MESSAGE` の参照 → 採用
  - I3 grep が計画自身に一致、対象が無い → 採用（Claude I2・Sol I4 と同じ）
  - I4 PATCH の見込み → 採用（Sol I3 と同じ）
  - I5 `--check` の終了コードの例外、不変条件 30 行目 → 採用（Sol I2 と同じ）
  - M1 2 つ目の `=~` で `BASH_REMATCH` が上書きされる → 採用（`=~` を使わない形にしたので当たらない）
  - M2 `--help` の理由と行番号 → 採用（Claude I1 と同じ）
  - M3 T8 の整理と `[PASS]` → 採用
  - M4 2 行目の照合、全モードの試験の snapshot、`declare -t +x PWD` → 採用
  - M5 commit の承認、スキルのパス、レビューごとの PR コメント → 採用（Global Constraints と Task 2 Step 2・4）
- 確認限定巡 1: Codex（gpt-6.3-astra、I1〜I5、所要 33 秒）→ 5 件とも直った。実装に渡せる。生の出力 `2026-12-16-pwd-attributes-316/codex-astra-confirm1.md`
- 確認限定巡 1: Claude（claude-opus-5-5、I1・I2、所要 21 秒）→ 2 件とも直った。実装に渡せる。参考に挙げた記録節の一時パス（`-home-<名前>` の形）は、公開の grep の式に足した。生の出力 `2026-12-16-pwd-attributes-316/claude-confirm1.md`
- 確認限定巡 1: Codex（gpt-6.2-sol、C1・I1〜I5、所要 66 秒）→ I1・I5 は直った。C1（`readonly BASH_REMATCH` だけの試験）・I2（不変条件 30 行目の側からの参照）・I3（見込みを MAJOR と書く）・I4（確定版を置くこと、grep の前の存在の確かめ）が残る → 反映（`--help` の試験に組を足した。c3c は `RUN_DIR` の検査などで前から `=~` を使うので、通常起動の組は #316 の範囲外。30 行目の 1 文、Task 2 Step 5、Global Constraints の公開の確かめ）。生の出力 `2026-12-16-pwd-attributes-316/codex-sol-confirm1.md`
- 確認限定巡 2: Codex（gpt-6.2-sol、C1・I2・I3・I4、所要 42 秒）→ 4 件とも直った。実装に渡せる。生の出力 `2026-12-16-pwd-attributes-316/codex-sol-confirm2.md`
- 未対応の Minor: Sol M2（xtrace で `declare -p` の出力が出る）は不採用（理由は上）。ほかの Minor はすべて採用した
