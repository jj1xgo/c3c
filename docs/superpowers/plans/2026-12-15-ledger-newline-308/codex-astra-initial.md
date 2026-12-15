### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

該当なし。`c3c` の変更予定4か所を確認した。番兵で末尾の改行を保持し、台帳の操作前に改行を判定する方針は、承認済みの設計と整合する。ただし、以下の試験手順には実装後の合格を妨げる欠陥がある。

#### Important（直すべき）

**I1. T3 の清掃試験に直前の通常起動の記録が混ざる**

- **箇所**　Task 1 Step 1、74〜75行目
- **問題**　既存の shim は `podman-args` に追記する（`test-build.sh:1334`）。`run_launcher` が呼ぶ `launcher_sandbox_reset_records` はこのファイルを消さない（858〜865行目）。通常起動した `a` の `podman image exists "$IMAGE_NAME"`（`c3c:3744`）などの引数が残るため、修正後に `a⏎` だけを正しく清掃しても、na のイメージ名が無いという判定が失敗する。
- **直し方**　`a` の通常起動後、`a⏎` の清掃直前に `rm -f "$home/podman-args"` を入れる。既存の `test-build.sh:1380` と同じ形にする。さらに簡単なのは、shim が `rmi` の対象だけを専用ファイルに記録する方法。
- **根拠**　確認済み。通常起動と別名の清掃の引数を連結した入力で、na のイメージ名を探す `grep -qxF` が rc 0 になることも確認した。

**I2. T1 の台帳を作る親ディレクトリが無い**

- **箇所**　Task 1 Step 1、57・69〜73行目
- **問題**　`launcher_sandbox_init` が作るのは `$bin`、`$home/.claude`、`$proj` などで、`$home/.local/state/c3c` は作らない（`test-build.sh:769〜773`）。T1 は通常起動より先なので、計画どおりに台帳を書こうとするとリダイレクトが失敗する。T2 の控えも作れない。直す前に予定どおり5件落ちたように見えても、原因が違う可能性がある。
- **直し方**　初期化直後に `local ledger="$home/.local/state/c3c/projects"` と `mkdir -p "$(dirname "$ledger")"` を明記する。T3 の承認記録についても `mkdir -p "$home/.local/state/c3c/mcp-approvals"` を明記する。準備に失敗した場合は試験失敗として扱う。
- **根拠**　確認済み。既存の試験も `test-build.sh:1213・1374` で親を明示的に作っている。

**I3. 直す前の失敗理由をログから判定できない**

- **箇所**　Task 1 Step 1〜2、70〜90行目
- **問題**　T1・T2 は台帳の一致と WARNING の有無を一つの `check` にまとめている。`cmp -s` と条件式は失敗理由を出さず、`$out` にも処理後の台帳の中身はない。既存の `check` は検証コマンドの出力しか追記しない（`test-build.sh:28〜40`）。片付け後のログから「one・two が消えた」「2行が足された」と確かめられず、Step 2 の停止条件を判断できない。
- **直し方**　T1・T2 それぞれで、処理直後の rc と控え・実際の台帳との差分をログに残す。T3 も比較する名前と対象の `rmi` を記録する。試験の `[FAIL]` 件数は、診断対象の `c3c --check` 自身が出す `[FAIL]` と区別し、ハーネスの集計で判定する。
- **根拠**　確認済み。読み取りだけの再現では、T1 の `grep -vxF` は keep だけを残し、T2 の `grep -qxF` は rc 1、続く `printf` は2行を出した。

**I4. PR 作成直前の必須スキル指定が抜けている**

- **箇所**　Task 2 Step 1〜4、121〜141行目
- **問題**　`verification-before-completion` は Step 1 にあるが、その後の Step 3 でレビュー修正と追加 commit がありうる。PR 作成直前の Step 4 は `finishing-a-development-branch` だけで、グローバル指示の「計画に書く場面」を満たさない。
- **直し方**　Step 4 の先頭に次の順で置き、レビュー修正後の最終 SHA と検証結果を照合する。

  ```markdown
  **REQUIRED SUB-SKILL:** Use superpowers:verification-before-completion
  **REQUIRED SUB-SKILL:** Use superpowers:finishing-a-development-branch
  ```

  Step 1 は検証の控えを取る手順にできる。変更が無ければ成功済みの検証を繰り返す必要はない。
- **根拠**　確認済み。グローバル指示「superpowers との関係」の `writing-plans`、`verification-before-completion`、`finishing-a-development-branch` の各行。

#### Minor（直せばよい）

**M1. T3 の通常起動で、実際に渡した作業ディレクトリを確かめたい**

- **箇所**　Review Focus 40行目、Task 1 Step 1 の74〜77行目
- **問題**　`PROJECT:` が na と違うだけでは、空の名前や別の誤った名前でも通る。`CONTEXT` に末尾の改行が残ったことも分からない。
- **直し方**　na と清掃・通常起動の名前が空でなく、後者二つが一致して na と異なることを確認する。shim で `compose run` 時の `CONTEXT` を `printf '%s'` で専用ファイルに保存し、期待するパスと `cmp` で比較すると、末尾の改行まで確認できる。
- **根拠**　確認済み。`c3c:599・762〜763`、`compose.yml:100`。既存の `compose-env` は行単位なので、末尾の改行の照合には向かない。

**M2. CDPATH と WARNING の既存試験の説明が実際の確認範囲と違う**

- **箇所**　Review Focus 41〜42行目、Verification 153行目
- **問題**　`tests/test_c3c_launch.py:466` はランチャー自身の所在を確認する試験で、プロジェクトの相対パスを `CDPATH` で探す試験は `tests/test_project_images.py:561` にある。また `run_clean_ledger_launcher_tests` は正常系で今回の WARNING が出ないことを判定していない。
- **直し方**　参照する試験名を訂正し、通常のパスでは今回の WARNING が出ないことを既存の正常系に足す。「台帳が無いとき」も改行入りなら警告するのかを明記する。Step 3 の案では警告する。
- **根拠**　確認済み。両方の Python 試験は `test-build.sh:1172・1178` で実行される。

**M3. README の追記指示と Expected が一致しない**

- **箇所**　Task 1 Step 4〜5、100〜108行目
- **問題**　`#308` の明記を求めているのは README 96行目と不変条件30行目だけだが、Expected は README 186・906行目付近にも `#308` を要求する。また README 96行目と `c3c:544・552・3250` の `pwd -L` に依存する説明が残る。
- **直し方**　各箇所に `#308` を入れるか、検証を追記内容ごとの検索に替える。解決方法の説明も `$PWD` と番兵に合わせる。
- **根拠**　確認済み。現時点の `grep -n '#308' README.md docs/development-invariants.md` は該当なしで rc 1。変更後の結果は未確認。

**M4. 改行入りパスでの起動について、既存の制限を区別したい**

- **箇所**　Goal 9行目、Review Focus 40行目、Task 1 Step 4 の100〜101行目
- **問題**　反例は最終成分が `a⏎b` のパス。`compute_project_name()` の `sed` は行ごとに処理するため、名前の途中の改行が残る。`entrypoint.sh:22` はその名前を拒否する。T1・T2 の改行は親の成分にあり、この条件を通らない。また `--check <dir>` のイメージ診断は改行を拒否する。
- **直し方**　今回の修正範囲は台帳と対象の取り違えに限定したまま、README と検証報告では、改行入りパス全般の実起動成功を保証しないこと、個別の `--check` は設定診断を続けてもイメージ診断で非0になりうることを明記する。
- **根拠**　確認済み。`c3c:595〜600` の式で `/fixture/a⏎b` は改行を含む `a⏎b-773c72e6` になり、入口の正規表現に不一致。`project-images.py` の改行入り引数も実行して rc 1 を確認した。実コンテナの結果は未確認。

### 判定

**修正後に渡せる。** 解決2か所と台帳2か所の変更で承認済みの目的を満たせる見込みで、状態ディレクトリの作成順、信号処理の範囲、区分「境界」と推奨実装「Opus」も妥当。I1〜I4 を直し、回帰試験の成否と失敗理由を確実に判定できるようにしてから渡したい。

### 見なかったこと

- `git status`、`git diff`、`git worktree list`、`git rev-parse` は実行したが、worktree 外の Git 管理領域を読めず失敗。ブランチ・SHA・差分は独立に確認できなかった。
- `./lint.sh` は実行したが、`git ls-files` が失敗し、対象スクリプト0件で rc 1。後続の検査は `not run`。別途、現行の `c3c` と `test-build.sh` の `bash -n`、ShellCheck 0.11.0 は成功。内部変数名の単体試験は13件成功。
- `./test-build.sh --launcher-only`、ランチャー経由の `--check`、実 Podman 起動、変更後の検証は `not run`。ログ・一時ディレクトリ等への書き込みが必要で、変更後のコードもまだ存在しないため。新しい6件の実際の成否は未確認。
- superpowers 各スキルの `SKILL.md` は提供範囲に無く、description は未確認。必須指定は渡されたグローバル指示の表と照合した。計画冒頭の定型、TDD、レビュー受け取り、完了報告の指定は表と一致している。

