# 親から受け継いだ allexport を c3c の冒頭で切る（#291）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 親から `SHELLOPTS=allexport` を受け継いでも、c3c の内部の変数（関数の `local` を含む）と `SHELLOPTS` が子のプロセス（`podman`・`podman compose` など）の環境に出ないようにする。

**確かめた事実:** bash 5.3.15 で、ファイルから起動したスクリプトが冒頭で `set +a` と `export -n SHELLOPTS` を打ち、関数の `local name` の中で `env` を出すと、`SHELLOPTS=allexport` を受け継いだときと受け継がないときで出力が同じだった（2026-12-13、`env -i PATH=/usr/bin:/bin` の下で `diff`）。どちらのときも、`export -n SHELLOPTS` は `set -e` の下で終了コード 0 で通る。

**Architecture:** `c3c` の冒頭、`set -euo pipefail` の直後で最初の代入より前に、`set +a` と `export -n SHELLOPTS` を置く。こうすると、allexport を受け継いだ起動が普段の起動と同じ動きになる。#282 で足した、`choose_main_run_name()` の末尾の 2 回目の `export -n MAIN_RUN_CONTAINER_NAME` は要らなくなるので消す。回帰試験は、既存の偽の podman が記録する環境変数に `name` と `SHELLOPTS` を足して作る。

**Tech Stack:** bash（`c3c`）、Python unittest（`tests/test_c3c_launch.py` の偽の podman）、podman 5.8.10・podman-compose 1.6.0（実機）。

**Spec:** `docs/superpowers/specs/2026-12-13-allexport-291-design.md`（ブランチ `worktree-allexport-291` の f73aa75。jj1xgo が 2026-12-13 に承認）

**作業場所:** worktree `<checkout>/.claude/worktrees/allexport-291`（ブランチ `worktree-allexport-291`。origin/main 6f24b29 から作成済み。以下 `<worktree>`）。普段の checkout（以下 `<checkout>`）は main のまま触らない。保守者の環境では、ほかのプロジェクトの起動にも `<checkout>/c3c` を使うため。この計画ファイルは承認の後、`docs/superpowers/plans/2026-12-13-allexport-291.md` に写して commit する。

**単体試験の走らせ方:** `<worktree>` で `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k <クラス名> -v`。2026-12-13 に、`-k MainRunName` で 6 件が選ばれ全部通ることを確かめた（基点）。

## Global Constraints

- コードを変える計画なので、Task 1 の前に **REQUIRED SUB-SKILL:** Use superpowers:test-driven-development を読み込む。
- `c3c` を変える前に、`docs/development-invariants.md` の「本起動のコンテナ名と後始末（#282）」の項（47 行目付近）と、「起動の身元情報（#281）」の項を読む（root `AGENTS.md`）。
- 普段の起動（allexport を受け継がない起動）の動きを変えない。
- c3c が明示して export している変数（`C3C_IMAGE_REF`・`C3C_LAUNCH_IDENTITY_FILE`、`.c3c/env` の許可リストのキーなど）の受け渡しを変えない。
- 冒頭の `MAIN_RUN_CONTAINER_NAME=""` と `export -n MAIN_RUN_CONTAINER_NAME` は残す。環境から同じ名前の変数を受け取ったときのための守りで、allexport とは別件。
- `BASHOPTS`、コンテナの中のスクリプト（`entrypoint.sh` など）、`lint.sh`・`test-build.sh` は変えない。README も変えない（allexport の記述が無い）。
- 編集のたびに `./lint.sh` を走らせる（終了コード 0・警告ゼロ。CI と版が違う WARNING は、root `AGENTS.md` の例外どおり版を書く）。
- 文書は日本語で書く（README「表記」）。公開の文書にホストの絶対パスを書かない。

## Review Focus

1. **allexport の下で、内部の変数が子に出ない:** 本起動の run と、後始末の ps・stop のどれにも、`MAIN_RUN_CONTAINER_NAME`・`name`・`SHELLOPTS` が無い。→ Task 1 の `test_inherited_allexport_does_not_export_name`。
2. **allexport の下でも、明示した export は渡る:** 本起動の run に `C3C_IMAGE_REF` が渡る。→ 同じ試験の `C3C_IMAGE_REF` の確認。
3. **普段の起動で `export -n SHELLOPTS` が失敗しない:** `SHELLOPTS` が export されていないときも `set -e` の下で止まらない。→ `MainRunNameTests` のほかの試験と、`--launcher-only` の全体が通ること（どれも allexport なしの起動）。
4. **2 回目の `export -n` を消しても、名前が子に出ない:** allexport の下で `readonly` の後に export が付き直らない。→ Review Focus 1 と同じ試験（`MAIN_RUN_CONTAINER_NAME` の確認）。
5. **実物の bash と podman で、allexport を受け継いだ起動が普段どおり終わる:** → Task 2 の実機の確認。

---

### Task 1: 冒頭で allexport を切り、SHELLOPTS の export を外す

**Files:**
- Modify: `tests/test_c3c_launch.py`（偽の podman の `record` の `env` のキーの並び〈58 行目付近〉、`MainRunNameTests.test_inherited_allexport_does_not_export_name`〈1579 行目付近〉）
- Modify: `c3c`（冒頭の `set -euo pipefail`〈7 行目〉の直後、`choose_main_run_name()` の末尾〈628〜629 行目〉）
- Modify: `docs/development-invariants.md`（「コアスクリプトの不変条件」の `**c3c**` の下、#282 の項〈47 行目〉）

**Interfaces:**
- Consumes: 偽の podman が呼び出しごとに残す `self.calls[i]['env']`（キーの並びに無い変数は記録されない）、`MainRunNameTests.main_name()`、`self.main_runs()`。
- Produces: なし（後の Task は試験の結果だけを使う）。

- [ ] **Step 1: 試験を直す**

偽の podman の `record` の `env` のキーの並びの末尾（`'TZ'` の前後どちらでもよい）に `'name'` と `'SHELLOPTS'` を足す。`test_inherited_allexport_does_not_export_name` を次にする（注記の 1 行目は、冒頭で allexport を切る形に合わせて書き換える）。

```python
    def test_inherited_allexport_does_not_export_name(self):
        # 親から SHELLOPTS=allexport を受け継いでも、c3c は冒頭で allexport を切り、SHELLOPTS の export も外す（#291）。
        # 本起動の run と終了時の後始末（ps・stop）のどれにも、名前・関数の local・SHELLOPTS が渡らないことを確かめる。
        self.state = {'image_exists': True, 'left_by_run': True, 'image_id': '9c' * 32}
        self.main_name(self.run_c3c(self.proj, env_extra={'SHELLOPTS': 'allexport'}))
        self.assertTrue(any(c['args'][0] == 'stop' for c in self.calls), [c['args'] for c in self.calls])
        leaks = [(key, call['args'][:2]) for call in self.calls
                 for key in ('MAIN_RUN_CONTAINER_NAME', 'name', 'SHELLOPTS') if call['env'][key] is not None]
        self.assertEqual(leaks, [])
        # 明示した export（#278・#281 の固定）は allexport を切っても渡る。
        self.assertEqual(self.main_runs()[0]['env']['C3C_IMAGE_REF'], '9c' * 32)
```

- [ ] **Step 2: 直す前の c3c で失敗することを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k MainRunName -v`
Expected: `test_inherited_allexport_does_not_export_name` だけが FAIL し、ほかの 5 件は ok。`leaks` の見込み（Issue #291 の記述からの見込みなので、実際の赤と照合して書き残す）: `SHELLOPTS` はすべての呼び出しに出る。`name` は名前の確かめと後始末の `ps`・`stop` に出て、本起動の run（`compose`）には出ない。`MAIN_RUN_CONTAINER_NAME` はどこにも出ない（#282 の 2 回目の `export -n` が効いている）。見込みと違う形なら、その形を記録して承認者に報告する。`C3C_IMAGE_REF` の確認で落ちたとき（`image_id` の与え方の誤り）は、試験を直してから先へ進む。

- [ ] **Step 3: c3c を直す**

`set -euo pipefail` の次の行（`trap 'exit 1' INT` より前）に、注記と次の 2 行を置く。

```bash
set +a
export -n SHELLOPTS
```

注記に書くこと: 親から allexport（`SHELLOPTS`）を受け継ぐと、関数の `local` を含む内部の変数に export が付いて子に出る（#291）ので、最初の代入より前に切ること。`SHELLOPTS` の export も外して、子の環境を受け継がない起動と同じにすること（外さないと、c3c 自身の `errexit:nounset:pipefail` が子の bash に渡る）。子に渡す値は `export` か、コマンドの前の代入で明示すること。

`choose_main_run_name()` の末尾の 2 行を消す（`readonly MAIN_RUN_CONTAINER_NAME` は残す）。

```bash
  # 親から allexport（SHELLOPTS）を受け継ぐと、上の代入で export が付き直るので、ここでも外す。
  export -n MAIN_RUN_CONTAINER_NAME
```

冒頭の「本起動だけに付ける名前（#282）」の `MAIN_RUN_CONTAINER_NAME=""` と `export -n MAIN_RUN_CONTAINER_NAME` は残す。

- [ ] **Step 4: 試験が通ることを確かめる**

Run: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -k MainRunName -v`
Expected: 6 件とも ok。

- [ ] **Step 5: 不変条件の文書を直す**

`docs/development-invariants.md` の `- **\`c3c\`**（launcher。…）` の下の最初の項（`compute_project_name()` の項）の前に、次の項を足す。

```markdown
  - 受け継いだ allexport を切る（#291）: 冒頭の `set -euo pipefail` の直後、最初の変数の代入より前に `set +a` と `export -n SHELLOPTS` を置く。親から allexport（`SHELLOPTS`）を受け継ぐと、関数の `local` を含む内部の変数に export が付き、子（`podman`・`podman compose` など）の環境に出るため。`SHELLOPTS` の export も外し、子の環境を受け継がない起動と同じにする（外さないと、c3c 自身の `errexit:nounset:pipefail` が子の bash に渡る）。子に渡す値は `export` か、コマンドの前の代入で明示する。
```

#282 の項の「決めた後は readonly にし、その直後にもう一度 export を外す（親から allexport〈`SHELLOPTS`〉を受け継ぐと、冒頭の export -n の後の代入で export が付き直るため）。」を「決めた後は readonly にする（allexport を受け継いでも export が付き直らないのは、冒頭で allexport を切るため〈#291〉）。」に替える。

- [ ] **Step 6: lint と launcher の試験の全体**

Run: `./lint.sh; echo rc=$?`
Expected: `rc=0`、警告ゼロ（CI と版が違う WARNING は版を書いて例外にする）。

Run: `./test-build.sh --launcher-only; echo rc=$?`
Expected: `rc=0`（README「変更後の確認」の `c3c` 入口と #282 の行が求める試験）。

- [ ] **Step 7: commit**

```bash
git add c3c tests/test_c3c_launch.py docs/development-invariants.md
git commit -m "fix: 親から受け継いだ allexport を冒頭で切り、SHELLOPTS の export を外す（#291）"
```

（commit メッセージの末尾には、そのセッションの attribution の行を付ける。）

### Task 2: 実機で確かめる（ホスト）

`<worktree>/c3c` を直接使う。`<checkout>/c3c` は使わない。対象は findsummits（イメージが既にあるプロジェクト）。

- [ ] **Step 1: 前を取る**

Run: `podman ps -a --format '{{.Names}}'`
Expected: findsummits のコンテナが無い（あれば、ほかのセッションのものかを承認者に確かめ、止めずに待つ）。

- [ ] **Step 2: allexport を受け継いだ起動**（承認者が端末で打つ）

承認者に、次の行を端末で打って Claude Code が起動することを確かめ、`/exit` で終え、続けて `echo $?` を打ってもらう。

`env SHELLOPTS=allexport <worktree>/c3c <findsummits の checkout>`

Expected: 普段どおり起動して `/exit` で終わり、`echo $?` が `0`。起動の途中に、普段は出ない ERROR・WARNING が出ない。

- [ ] **Step 3: 後を取る**

Run: `podman ps -a --format '{{.Names}}'`
Expected: findsummits のコンテナが無い。

起動に失敗したり、普段と違う出力が出たときは、その場で原因を調べず、出力を記録して承認者に報告する（直す範囲が計画の外に出うるため）。

### Task 3: 完了の確認・PR 前の二重レビュー・PR

- [ ] **Step 1: 完了の確認**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion

Task 1 の Step 4・6 の結果と Task 2 の結果を、実行したもの・`not run`（理由付き）に分けて書き出す。

- [ ] **Step 2: PR 前の二重レビュー**（区分が境界）

グローバル指示の手順で、作成に関わっていない Claude（`claude-review` skill の headless）と Codex（`codex-review` skill の `codex-review.sh --provider openai -m gpt-6.2-sol`）に頼み、Claude → Codex の順に background で続けて起動する。対象は `origin/main..<HEAD の SHA>`。

- [ ] **Step 3: レビュー結果の反映**

**REQUIRED SUB-SKILL:** Use superpowers:receiving-code-review

Critical・Important を直し、出したレビュアーに確認限定巡を頼む。初回の結果は `~/.agents/skills/review-data/SKILL.md` の手順で表に書く。

- [ ] **Step 4: PR を作る**

**REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion → superpowers:finishing-a-development-branch

push して PR を作る選択肢を選ぶ。push の前に承認者に確かめる（ops の AGENTS.md）。PR 本文には、`Closes #291`、検証の結果（実行したもの・`not run`）、判定と未対応の Minor を書く。Claude と Codex のレビューの全文は、ホストの絶対パスを外してから PR コメントに載せる。SemVer は、利用者から見えるインターフェースは変わらないので、タグの提案はしない見込み。PR 後の判断で変わればそのときに提案する。

- [ ] **Step 5: PR 後のレビューへ渡す**

PR 後の二重レビューとマージは、作成に関わっていない対話セッションが担う。handover に PR 番号・対象 commit・PR 前のレビューの結果の場所を書く。

### Codex が実装する場合（推奨実装が採られたとき）

- `/goal` に渡す文面: 「c3c の Issue #291 の計画 `docs/superpowers/plans/2026-12-13-allexport-291.md`（worktree `<checkout>/.claude/worktrees/allexport-291`、ブランチ `worktree-allexport-291`）を Task 1 から Task 3 の Step 2 まで実行する。Task 3 Step 2 では Codex 側のレビューを起動したら、対象の commit と計画の場所を handover に書いて止まる。push・PR 作成はしない。」
- 実行条件: sandbox はホストの podman を使うので `danger-full-access`（または承認者がその場で許すコマンドごとの昇格）。ネットワークは要らない（イメージは既にあり、単体試験は偽の podman を使う）。ホストの Codex のセッションで行う。
- commit は worktree のブランチへの Task 1 の 1 つに限り、この計画の承認と実装者の指定で承認済みとする。push は含まない。

---

## 計画レビューの記録

（未記入）

区分: 境界（`c3c` 本体が子のプロセスに渡す環境を変え、`docs/development-invariants.md` の不変条件を変えるため。計画・実装完了時・PR 後の 3 段の二重レビュー）

推奨実装: Codex（判定順 4。Task 2 の実機の確かめにホストの podman と承認者の端末が要り、コンテナの中の Claude では進められない）。ただし c3c では「Codex は専らレビュアーとして使う」（2026-11-06 jj1xgo の方針）ので、代案として **ホストの Claude のセッション（Opus）** を示す。Sonnet でなく Opus にするのは、c3c の launcher が子に渡す環境という、セキュリティ境界にかかわる変更で、グローバル指示の「Opus を推す条件」に当たるため。選ぶのは承認者。

[exited with code 0]
