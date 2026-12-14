### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

なし。#300・#301・#302 の 3 つの目的は、どれも担当のタスクがあり、`c3c` への変更そのもの（`trap ''` の位置、表示の文、関数の移動）は今のコードと矛盾しません。

#### Important（直すべき）

**I1. 試験の単独実行のコマンドが import で落ちる**
- 該当箇所: Task 2 の Step 2・4、Task 3 の Step 2・4 の `python3 -m unittest tests.test_claude_project_launch -k …`
- 問題: `tests/__init__.py` がなく、`sys.path` を足す処理もありません。`tests/test_claude_project_launch.py:17` は `from test_launch_preflight import LaunchCase` と書いているので、repo root から `tests.test_claude_project_launch` として読み込むと `test_launch_preflight` が見つかりません。その結果、
  - Step 2 の「失敗を確かめる」は、期待と別の理由（ImportError）で失敗します。
  - Step 4 の「すべて OK」はいつまでも満たせません。
- 直し方: 前回の計画（`docs/superpowers/plans/2026-12-14-state-dir-symlink-284.md:275`）と同じ形にします。
  `(cd tests && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_claude_project_launch -k signal -v)`
  Task 3 の `-k clean` も同じ形にします。
- 根拠: ファイル構成と import は確認済み。コマンドは実行していないので、エラーの出方は推測。

**I2. 漏れの試験（Review Focus 1）は、置き場所を誤っても必ず通る**
- 該当箇所: Task 2 の `test_signal_ignore_does_not_leak_to_main_run`、Global Constraints の「本体に `trap ''` を足さない（本起動の子が無視を受け継ぐ）」、Step 5 の不変条件に足す文の「（本起動の子が受け継ぐ）」
- 問題:
  - `c3c:3727` で、本起動の直前に必ず `prepare_launch_identity()` が呼ばれます。この関数は `c3c:2552-2554` で HUP・INT・TERM に trap を掛け直します。trap で捕まえる信号は、exec した子では既定の扱いに戻ります。
  - そのため、`write_*_record()` の subshell の外や `check_mcp_approval()` に誤って `trap '' HUP INT TERM` を置いても、本起動（`main_runs()[-1]`）の SigIgn には現れません。この試験は直す前も後も、誤った実装でも通ります。
  - 誤って置いたときの本当の害は、書き込みから `prepare_launch_identity()` までの間に起きます。その間に動く子（`podman image exists`、`-b` のビルド、Claude の検査用コンテナ〈`c3c:3719`〉、`choose_main_run_name` の podman）が無視を受け継ぎ、launcher 自身も Ctrl-C で止まらなくなります。
- 直し方:
  - 試験は、書いた起動で記録された podman の呼び出しのすべて（少なくとも `preflight_calls()` と、その後の呼び出し）で、HUP・INT・TERM のビットが立っていないことを確かめる形にします。`use_mcp()` の経路なら、`check_mcp_approval`（3662）の後に検査用コンテナ（3719）が走るので、ここで検出できます。
  - 文書と Constraints の理由は「その後のビルド・検査用コンテナ・本起動の前の podman と launcher 自身が受け継ぐ」に直します。
- 根拠: コードの読み取りで確認済み（`c3c:2546-2555, 3662-3727`）。bash の「捕まえた信号は子で既定に戻る」は bash の manual の記述どおりで、実行はしていない。

**I3. README に書く「INT は書き終えてから起動を止める」「HUP と TERM は本体がすぐ止まり、記録だけ書き終える」を、c3c 自体では一度も確かめない**
- 該当箇所: Review Focus 3、Task 2 Step 5 で README に足す文
- 問題:
  - 計画の試験は、信号を subshell だけに送ります。launcher 全体に届いたときの振る舞いは、設計の時点の「模型」の実測にしか根拠がありません。
  - 計画は、全体へ送る試験を足さない理由に「時機に頼り不安定」を挙げています。しかし偽の chmod からプロセスグループへ送れば、時機に頼りません。
- 直し方: 偽の chmod に、プロセスグループ全体へ送る形を足します。例: `trap '' "$sig"; kill -s "$sig" 0` の後に本物の chmod を `exec` する。launcher は `setsid`・`start_new_session` でグループの先頭になるので、届く先は決まります。確かめる中身は次のとおりです。
  - INT: rc 1、`main_runs()` が空、記録が hash・600、`.tmp.*` が無い。
  - HUP・TERM: 記録が書き終わり、`.tmp.*` が無い。`communicate()` は、subshell が stdout と stderr を閉じるまで待つ。
  
  足さないなら、README の文を「設計の時点の実測（模型）による」と弱めます。
- 根拠: 推測（試験は実行していない）。プロセスグループの構成は `tests/test_launch_preflight.py:252-268` で確認済み。

#### Minor（直せばよい）

- **M1**（Task 2 Step 5、README 906 行目）: 「書き込みの途中の信号」を `ApprovalStoreSymlinkTests` の括弧に足すと書いていますが、Claude 側の試験は `ApprovalTests` に置く計画です。どちらのクラスかを正しく書いてください。また、Task 3 の新しい試験（置き場が無いか入れないときの表示）が 906 行目の列挙に入っていません。確認済み。
- **M2**（Task 1 Step 2）: `--color=always` の色を読んで「すべて移動」と判断する手順は、エージェントには判定しにくいです。機械的に確かめる形を足すとよいです。例: 削除行と追加行をそれぞれ並べ替えて `diff` し、空であること（`git diff -U0 -- c3c` の `^-[^-]` と `^+[^+]` を `cut -c2- | sort` して比べる）。推測。
- **M3**（Task 3 の mode 000 の試験）: 記録が残ったことは、mode を 700 に戻してから確かめる、と順序を書いてください。000 のままだと `exists()` が False を返すか、PermissionError を出します。推測（Python の版による）。
- **M4**（漏れの試験）:
  - 「記録が既にある起動（同じ hash を先に書いておく）」と書いていますが、MCP の hash を試験側でどう得るかが書かれていません。書いた起動の後に、もう一度起動すれば足ります。
  - 「書いた起動の方でビットが立っていない」の部分は、試験を `nohup` の下で回すと HUP が最初から無視になり、誤って失敗します。比べる相手を、試験のプロセス自身の SigIgn にすると安定します。推測。
- **M5**（Task 2 の Verification と PR 本文）: 直す前の失敗は、rc 1 の assert（先に評価される）だけで止まり、`.tmp.*` の残りまでは試験の出力に出ないことがあります。PR に「HUP と TERM で残っていた」と書く根拠として、Step 2 でどちらの assert が落ちたか、`.tmp.*` が実際に残ったかを記録するよう書いてください。推測。
- **M6**（Task 4 Step 1）: 「README 906・916 行目を見て、当たれば行う」は判断を実装者に委ねています。916 行目は `clean_state_entry()` の変更を身元情報の項の対象に含めています（確認済み）。表示の変更で実機の確認が要るかどうかを、計画者が決めて書いてください。
- **M7**（不変条件）: 48 行目の「本起動の前に HUP を無視にしない」と、新しい subshell での無視は、後から読む人には食い違って見えます。26・28 行目に足す文に「48 行目の規則は本体のシェルについてで、書き込みの subshell の中の無視はこれに当たらない」と書いておくとよいです。
- **M8**（Task 2 Step 3）: `trap ''` を「`umask 077` の前」に置くと、`mkdir -p` と `state_dir_enter()` の間も Ctrl-C を受け付けません。置き場が固まったときに止められなくなる範囲を狭めるなら、`state_dir_enter` の後、`mktemp` の直前に置いても設計の「`mktemp` より前」を満たします。どちらにするかを決めて、残る限界（書き込みが固まると INT で止まらない）を README の限界に書くかも決めてください。推測。
- **M9**（Task 2 Step 1）: fake podman の `PODMAN` は `% str(state_path)` で値を差し込む文字列なので、足すコードに `%` を使うと `%%` が要ります。改行も `\\n` で書く必要があります。補足として書いておくと迷いません。確認済み（`tests/test_launch_preflight.py:30,226`）。
- **M10**（Task 2 Step 6）: 共有の fake podman を変えるので、`test_c3c_launch.py` も影響を受けます。この Step では回さず、Task 4 の `--launcher-only` でやっと回ります。Step 6 に足しておくと、壊れたときに早く気づけます。
- **M11**（プロセス）:
  - subagent-driven-development を選んだときは、Task 4 Step 2 から Task 5（push・PR）をコントローラが行う、という注記がありません（グローバル指示の executing-plans / subagent-driven-development の行）。
  - 実装の完了の区切りで台帳に記録する Step もありません。
  - 承認後に計画を置く場所（c3c の `.claude/AGENTS.md` では、product の計画は `docs/superpowers/plans/`）が計画に書かれていません。

### 判定
**修正後に渡せる**。I1 のコマンドは、そのままでは Step 2 と Step 4 が期待どおりに動きません。I2 の漏れの試験は、守ると書いた条件を検出できません。どちらも直し方ははっきりしていて、範囲や設計は変わりません。

### 見なかったこと
- 試験・`./lint.sh`・`git diff` は、どれも実行していません（コマンドを実行できないため）。I1 のエラーの出方と、直す前に HUP・TERM で `.tmp.*` が残るかどうか（bash が subshell で、致命的な信号を受けたときに EXIT の trap を走らせるか）は、実測していません。
- `tests/test_c3c_launch.py` の全文と、そこでの `LaunchCase` の使い方（`sigign` を足した影響）は読んでいません。
- `~/.agents/skills/` の claude-review・codex-review・review-data・plan-review の SKILL.md と、superpowers の各スキルの description は読んでいません。`REQUIRED SUB-SKILL` の指定は、`~/.agents/AGENTS.md` の表の「計画に書く場面」の列だけで照らしました。その範囲では、漏れも誤った指定もありませんでした。
- handover（`2026-12-14_095304_d4658bfb.md`）は読んでいません。
- 区分（境界）と推奨実装（Opus）は、グローバル指示の基準（セキュリティ境界の不変条件の文書を変える）に照らして妥当と判断しました。それ以上の比較はしていません。
