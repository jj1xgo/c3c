計画どおりだと、警告の出力に失敗しただけで清掃が途中で止まります。また、T3 は修正後も直前の起動ログを拾って失敗します。どちらも読み取り専用で切り出して確認しました。

### 指摘

#### Critical

- **C1 — Task 1 Step 3 の WARNING が、台帳以外の処理まで止める。確認済み。** `set -e` の下では、追加する `echo … >&2` が失敗すると、その後の処理へ進みません。現行の `clean_project()` と計画の分岐を加えた版をダミーの Podman で比較しました。標準エラーを閉じると、現行は rc 0 で `image prune` を呼び、計画の版は rc 1 で `prune` まで届きません。通常起動側も同じ書き方では `return 0` に届きません。両方の WARNING を出力失敗で終了しない形にし、この条件でも後続処理へ進むことを確かめてください。[清掃処理](c3c:494) · [起動時の台帳記録](c3c:697)
- **C2 — Task 1 Step 1 の T3 は、修正後も Step 5 の Expected を満たせない。確認済み。** T3 は先に `a` を通常起動します。その際の `podman image exists` や `image inspect` が、直後の清掃試験で「無い」と判定する `localhost/${na}_claude-auth-workspace` を記録します。既存 shim は追記し、`run_launcher` のリセット対象にも `podman-args` は含まれません。この並びの引数を入力して、禁止行の判定が失敗することを確認しました。各呼び出しのログを分け、T1 と T3 は対象イメージへの `rmi` を照合してください。[記録用 shim](test-build.sh:1324) · [ログのリセット](test-build.sh:858) · [イメージの存在確認](c3c:1226)

#### Important

- **I1 — Review Focus と Task 1 Steps 1・3・4 は、最終ディレクトリ名の途中に改行がある場合を取りこぼす。確認済み。** 現行の `compute_project_name()` に `/example/one\ntwo` を渡すと、`PROJECT_NAME` に改行が残り、c3c 自身の起動の身元情報の検査に通りません。T1・T2 の fixture は改行の後に `/` があり、basename は `two` です。T3 の `a\n` は `basename` の出力を受けるコマンド置換で末尾の改行が消えるため、この既存の問題を踏みません。承認済みの範囲で進めるなら、この制約を計画と README に明記してください。この入力まで起動を保証するなら、識別名の生成を変更範囲に加える判断と、最終成分に改行を置く試験が必要です。実 Podman の応答は未確認です。[識別名の計算](c3c:593) · [起動の身元情報の検査](c3c:2521)
- **I2 — Task 1 Step 1 の T1 は、隔離 HOME に台帳を作る手順が欠けている。確認済み。** `launcher_sandbox_init` は `$home/.local/state/c3c` を作りません。最初の `printf > "$ledger"` より前に親ディレクトリを作る手順を入れてください。T3 の `a` の対照起動も、rc 0 と空でない識別名を確認してから承認記録を置くよう明記すると、準備失敗と取り違えを区別できます。[隔離環境の初期化](test-build.sh:769)
- **I3 — Review Focus と T3 では、実際に `/workspace` へ渡すパスを確認できない。確認済み。** T3 が見る `PROJECT:` は、Compose 呼び出しより前に出ます。識別名が正しくても、Compose に渡す `CONTEXT` が `a` に化ける回帰は通ります。既存のダミー Podman で本起動の `CONTEXT` をバイト単位で照合してください。実環境側は、使い捨ての `a` と `a\n` で Compose がどちらを `/workspace` に割り当てるかを確認する手順までなら、Claude の対話起動を伴わずに追加できます。[識別名の表示](c3c:3658) · [Compose への引き渡し](c3c:762) · [ダミーの記録](test-build.sh:820)
- **I4 — Task 2 Step 4 に、PR 作成直前の必須スキル指定が欠けている。確認済み。** Step 1 の検証後に Step 3 でコードと commit が変わりえます。Step 4 の先頭で `verification-before-completion` → `finishing-a-development-branch` の順に指定し、確認限定巡を終えた HEAD に検証結果が対応していることを確かめてください。計画冒頭の実行スキル、Task 1 前の TDD、Task 2 Step 3 のレビュー受領、Step 5 の完了報告の指定は、提示された対応表と一致しています。[グローバル指示](~/.agents/AGENTS.md:41)

#### Minor

- **M1 — Task 1 Step 4 で、`--check` の修正範囲と残る制約を説明する。確認済み。** `check_one_project()` が正しいディレクトリを診断しても、通常の `--check` も使うイメージ診断ヘルパーは、明示したパスに改行があると rc 1 を返します。ヘルパー単体で確認しました。README に個別のディレクトリ診断は正しい対象へ進み、イメージ診断は失敗しうることを記載してください。起動台帳の項にも、改行を含むパスでは `--clean <dir>` の台帳操作を飛ばす例外を入れると、同じ段落の削除契約と整合します。[診断の集計](c3c:3598) · [ヘルパーの入力検査](project-images.py:241) · [README の台帳契約](README.md:184)
- **M2 — Review Focus の `CDPATH` 試験の参照先が違う。確認済み。** `tests/test_c3c_launch.py` の該当試験は、相対パスで呼んだ *ランチャー自身* の位置を検証します。対象プロジェクトの `CDPATH` 解決は `tests/test_project_images.py` に既存の試験があり、これも `--launcher-only` に含まれます。参照先を直してください。[ランチャー自身の試験](tests/test_c3c_launch.py:466) · [対象プロジェクトの試験](tests/test_project_images.py:561)
- **M3 — Task 1 Steps 4・5 で、文書の編集指示と `grep` の Expected をそろえる。確認済み。** Step 5 は README の 96・186・906 行目付近すべてで `#308` が当たるとしていますが、Step 4 が番号を要求するのは README の 96 行目だけです。186・906 行目にも番号を書くか、該当節の追記内容を直接確認する手順にしてください。現 checkout の `grep -n '#308' README.md docs/development-invariants.md` は該当なしで rc 1 でした。[変更後の確認](README.md:906)

### 照合結果

- 台帳の削除・記録は Task 1 の T1・T2 と Step 3、末尾改行の識別は T3 と Step 3 に対応しています。`grep -vxF` が改行で分かれた両方の行を除くことと、番兵が末尾の改行を 2 個とも保持することを確認しました。既存の番兵とランチャー試験を使う構成で進められます。
- `c3c`・`test-build.sh` の主要な関数名と試験の挿入位置は記載どおりです。設計文書の `pwd -L` の参照は 560 行目から 559 行目に直せます。state directory の作成を残し、台帳を書き換える場合だけ既存の信号処理を通す配置は不変条件と整合します。削除対象とプロジェクト識別に触れるため、区分「境界」と Opus の推奨は妥当です。[設計](docs/superpowers/specs/2026-12-15-ledger-newline-308-design.md:12) · [不変条件](docs/development-invariants.md:28)
- 現 checkout の `bash -n` と `shellcheck` は `c3c`・`test-build.sh` ともに成功し、`test_c3c_internal_names.py` は 13 件すべて成功しました。

### 判定

**修正後に渡せる。** 台帳だけを飛ばす設計で進められますが、警告で後続処理が止まる経路と、修正後も落ちる T3 を計画上で直し、起動の保証範囲と PR 直前の検証を明記する必要があります。

### 見なかったこと

- `./test-build.sh --launcher-only` と全体実行は `not run`。ログ・一時 HOME・ビルドコンテキストへの書き込みが必要なため、Step 2 の 5 件失敗と Step 5 の 6 件成功は通しで確認していません。
- `./lint.sh` は実行しましたが、worktree 外の Git メタデータを参照できず、対象ファイル列挙で rc 1 でした。Compose・ruff・Markdown アンカーの検証は `not run`。同じ制約で branch・HEAD・差分・worktree 一覧も取得できませんでした。
- 実 Podman と Compose provider でのマウント・起動は `not run`。superpowers の個別 `SKILL.md` の description は参照できなかったため、スキル指定は提示された対応表とグローバル指示で照合しました。

