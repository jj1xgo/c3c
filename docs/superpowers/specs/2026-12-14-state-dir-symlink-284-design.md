# 承認の記録の置き場で symlink を辿らない（#284）の設計

- 日付: 2026-12-14
- Issue: #284
- 区分: 境界（セキュリティ境界。state ディレクトリの外へ効く作成・`chmod`・削除・上書きを止める）
- 承認: jj1xgo が 2026-12-14 に会話でこの設計を承認した（「それで」）。下の案は Claude Opus 5.5 が出したもの。

## 目的

ホストの state ディレクトリ（`~/.local/state/c3c`、`CC_STATE_DIR`）に書き込める者（ホストの利用者か、そこへ届く rw のマウントを持つコンテナ）が、途中の段やファイルを symlink に差し替えておくと、次にホストで c3c を動かしたときに、作成・`chmod`・削除・上書きが state ディレクトリの外（リンク先）に効く。これを止める。新しく開いている穴は、ホストの利用者の権限の範囲で、リンク先のディレクトリのモードを変える・リンク先のファイルを消す・上書きすることに限られる（Issue の「前提と影響」）。

## 今の main（22fa90f）で当たる処理

Issue の起票（main 5d75d86）の後に、v22 で Codex の承認の記録（`mcp-approvals/codex/<PROJECT_NAME>`）を外した。残る対象は次のとおり。

| 記録 | 処理 | 当たり方 |
|---|---|---|
| MCP の承認の記録 `mcp-approvals/<PROJECT_NAME>`（`MCP_APPROVAL_RECORD`） | `check_mcp_approval()` の承認時の `mkdir -p`・`chmod 700 "$MCP_APPROVAL_STORE"` | `mcp-approvals` が symlink だと、リンク先のディレクトリを 700 にする |
| 同上 | 同じ箇所の `printf … > "$MCP_APPROVAL_RECORD"`・`chmod 600` | `mcp-approvals` が symlink だとリンク先のディレクトリへ書く。記録のファイル自体が symlink だと、リンク先のファイルを中身ごと上書きして 600 にする（Issue に無かった。この設計で見つけた） |
| 同上 | `clean_project()` の `rm -f "$MCP_APPROVAL_RECORD"` | `mcp-approvals` が symlink だと、リンク先の `<PROJECT_NAME>` を消す |
| Claude の project 設定の承認の記録 `mcp-approvals/claude-project/<PROJECT_NAME>.json` | `write_claude_project_record()` の `mkdir -p`・`chmod 700 "$MCP_APPROVAL_STORE" "$CLAUDE_PROJECT_APPROVAL_DIR"`・`mktemp`・`mv` | `mcp-approvals` か `claude-project` が symlink だと、リンク先のディレクトリを作り 700 にし、そこへ書く（記録のファイルは `mv` で置き換えるので、ファイル自体の symlink は辿らない） |
| 同上 | `clean_project()` の `rm -f "$CLAUDE_PROJECT_APPROVAL_RECORD"` | 途中が symlink だと、リンク先の `<PROJECT_NAME>.json` を消す |

当たらないもの: 引数なしの `--clean` の `rm -rf "$CC_STATE_DIR/mcp-approvals"`（最後の段が symlink ならリンクだけを消す）、`CC_STATE_DIR` 自体（symlink を辿ってよいと決めてある）、`report_leftover_place()`（lstat で有無を見るだけ）。

## 案

1. **採る: 身元情報の置き場の入り方を共通にして使う。** PR #283 で入れた `launch_identity_enter()`（`CC_STATE_DIR` から 1 段ずつ、lstat でディレクトリと確かめ、入った先の device と inode が同じことを確かめ、相対パスで操作する）を、state ディレクトリの下の置き場に共通で使える形にする。2 つの承認の記録の作成・`chmod`・書き込み・削除をそれで行う。MCP の承認の記録の書き込みは、Claude の project 設定の記録と同じ「同じディレクトリの一時ファイルを作って `mv` で置き換える」形にする（ファイル自体が symlink でもリンク先を上書きしない）。不変条件（`docs/development-invariants.md` の起動の身元情報の項）がすでにこの形を求めていて、同じ仕組みを 2 か所目に使うだけなので、監査の対象が増えにくい。
2. 採らない: 操作の前に `[[ -L ]]` で確かめるだけの形。簡単だが、確かめた後に差し替えられると防げない。不変条件で身元情報の置き場について「絶対パスに戻さない」と退けた形と同じになる。
3. 採らない: 承認の記録を別の置き場へ移す。移しても置き場の途中の symlink の問題は同じで、移行の手間が増える。

## 決めたこと

- 途中の段（`mcp-approvals`、`claude-project`）が symlink かディレクトリでないとき:
  - 承認の記録を書く場面（MCP の承認、Claude の project 設定の承認）: 今の書き込みの失敗と同じく、理由を出して起動を止める。
  - `--clean <dir>`: 身元情報の置き場と同じく、辿らずにスキップしたと表示して続ける。
- 範囲の外: 記録を読む処理（`cat`・`-f`）と、コンテナへの `:ro` の bind は絶対パスのままにする。身元情報の置き場の「1 行の書き込みと compose の bind は置き場の絶対パスのまま」と同じ限界として扱い、README と不変条件の書き方を揃える。

## 実装者に任せること

- 共通にした入り方の関数の名前と、身元情報の置き場の呼び出しの書き換え方（今の振る舞いと試験を変えない）。
- 止めるときのエラー文と、`--clean` のスキップの文の言い回し。
- 試験の置き場（`tests/test_c3c_launch.py` などの既存の身元情報の試験に倣う）。どの処理も、途中の段か記録のファイルを symlink にしたとき、リンク先が変わらない（モード・中身・有無）ことを確かめる。
- README の該当節と `docs/development-invariants.md` の承認の記録の項の更新。
