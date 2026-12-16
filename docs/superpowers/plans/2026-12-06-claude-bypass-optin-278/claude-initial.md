レビューが終わりました。結論は **修正後に渡せる** です。

## 計画レビュー（#278 `--bypass` opt-in）

### 指摘

#### Critical（このまま実装すると目的を外す・壊れる）

なし。設計文書の「決めたこと」1〜6 と「実機で確かめること」7 項目には、すべて担うタスクがあります（確認済み）。`.c3c/env` とシェル環境から値を入れる経路も、計画どおりに実装すれば塞がると読みました。理由は 3 つです。
- `.c3c/env` は許可リスト（`c3c:750-765`）にないキーを export しません。
- launcher が `finalize_agent()` で無条件に代入してから readonly にします。
- compose は `--env-file /dev/null` で起動します（`c3c:724` ほか）。

#### Important（直すべき）

**I1. README と不変条件の更新が、挙動を変える commit と別になっている**
- 該当: Task 1 Step 5・Task 2 Step 5・Task 3 Step 4
- 問題: root `AGENTS.md` は「挙動を変えたら README.md の該当節も同じコミットで更新する」と定めています。計画の Global Constraints もこの規則を引いていますが、実際の手順では entrypoint と launcher を Task 1・2 で commit し、README と `--help` に合わせた説明は Task 3 で別の commit にしています。
- 直し方: どちらかにします。
  - Task 1〜3 の commit を、`feat:` の 1 つにまとめる。
  - Task 1 と Task 2 の commit に、それぞれ該当する README と不変条件の差分を入れる。

  実測の結果を書き足す Task 4 Step 8 は、別の commit のままで構いません。
- 根拠: 確認済み（`AGENTS.md`「開発の進め方」の 1 項目め）

**I2. Task 2 の試験コマンドが import エラーで止まる見込み**
- 該当: Task 2 Step 2 と Step 4 の `python3 -m unittest tests.test_c3c_launch tests.test_claude_project_launch tests.test_codex_launch -v`
- 問題: `tests/__init__.py` がありません。また `tests/test_claude_project_launch.py:15` は `from test_codex_launch import LaunchCase` と、同じフォルダのファイルを直接 import しています。リポジトリの root から `tests.xxx` の形で呼ぶと `tests/` が `sys.path` に入らないので、`ModuleNotFoundError: No module named 'test_codex_launch'` になるはずです。そうなると Step 2 の Expected「既存の試験は PASS」と食い違います。
- 直し方: README「変更後の確認」と `test-build.sh:1222` 以降と同じ形にします。`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_c3c_launch.py' -v` を、ファイルごとに（または `-p 'test_c*_launch.py'` で）呼びます。Task 1 も同じ形に揃えると安全です。
- 根拠: import の構造は確認済み。エラーになることは推測（実行はしていません）。

**I3. 再ビルドしたイメージに label があり、`-b` なしの `--bypass` が通ることを、どこでも確かめていない**
- 該当: Task 4 Step 2・Step 3、Task 2 の Dockerfile の変更
- 問題: 該当する検査の状況は次のとおりです。
  - Task 4 Step 2 は `-b` を付けて起動するので、label の検査を通りません（`guard_image_layout()` の `BUILD=1` の分岐）。
  - Step 3 は `--bypass` を付けないので、label を見ません。
  - fake podman の試験は、label の有無を状態で決めているだけです。
  - `test-build.sh --build-only` の label の検査（`test-build.sh:3080-3084`）には、新しい label を足す手順がありません。

  このため、Dockerfile の label の綴りや値を間違えても、どの検証も通ってしまいます。README `:858` も「ラベルの配線を変えた場合は…実ビルドでのラベル値も確認する」と定めています。
- 直し方:
  1. Task 2 で、`test-build.sh` の build-only に `check "Claude bypass 対応 label" … io.c3c.claude-permission-mode-support … = 1` を足す。
  2. Task 4 Step 2 の後に、「`-b` なしの `./c3c claude --bypass <dir>` が label の検査を通って起動し、`./c3c --check --bypass <dir>` が `[OK]   Claude bypass mode:` を出す」手順を足す。
  3. Task 5 Step 1 に `./test-build.sh --build-only` を明記する。
- 根拠: 確認済み

**I4. 不変条件の更新が 95 行と 157 行だけで、ほかに食い違う行が残る**
- 該当: Task 3 Step 1
- 問題: `docs/development-invariants.md` には、ほかにも変更と食い違う行があります。
  - 34 行と 35 行: launcher が readonly にして export する変数の一覧に `AGENT`/`READ_ONLY`/`CC_CODEX_READ_ONLY` を挙げている。
  - 100 行: entrypoint の Claude 経路の enum の検証は `CC_CLAUDE_START_MODE` だけを書いている。
  - 80 行と 85 行: `check_claude_managed_settings()` と label の置き場の規則が書いてある。新しい label と関数にも同じ規則が要る。

  95 行だけを直すと、ここに `BYPASS`/`CC_CLAUDE_PERMISSION_MODE` が抜けたまま残ります。
- 直し方: Task 3 Step 1 の対象に 34・35・80・85・100 行を加え、何を足すかを書く。たとえば 85 行には「`LABEL io.c3c.claude-permission-mode-support` は `claude-managed-settings` の後、CACHEBUST を使う RUN より後」と書く。
- 根拠: 確認済み

**I5. 赤の段階で、新しい試験の多くが実装前から PASS してしまう**
- 該当: Task 2 Step 1 の `test_bypass_option_errors`、`test_bypass_requires_final_agent_claude` の rc 2 の場合
- 問題: 実装前の `--bypass` は「不明なオプション」として rc 2 になります（`c3c:182-185`）。そのため「rc 2 で podman の呼び出しが無い」とだけ確かめる場合は、実装しなくても通ります。TDD の赤が出ないので、検査の位置や文面を間違えても気づけません。
- 直し方: rc 2 を見る場合には、それぞれ stderr の固有の文面も確かめるようにします（`--bypass は 1 回だけ`、`--bypass は Claude 専用`、clean 系との併用の文面など）。あわせて、`不明なオプション` が出ないことも確かめます。
- 根拠: 確認済み

#### Minor（直せばよい）

- **M1.** Task 2 Step 1: injection の試験の fake は `tests/test_claude_project_launch.py` の中ではなく、`tests/test_codex_launch.py` の `PODMAN` と `LaunchCase` にあります（`:15`、`:46`）。Files にこのファイルを挙げ、記録する env のキーはそこへ足すと書いてください。（確認済み）
- **M2.** `test_bypass_launch_does_not_add_image_exists_calls` は「`--bypass` 無し」で回数を数えています。これでは試験の名前と目的（bypass の検査が `image exists` を呼び直さない）を確かめられません。`claude --bypass` で数えてください。（確認済み）
- **M3.** Task 2 Step 3 の INFO の行は「どこで出すかは実装する人が決める」となっていて、試験もありません。位置を 1 つに決め（例: `guard_image_layout` の後）、`test_bypass_reaches_main_run` で stderr に出ることを確かめてください。
- **M4.** `check_claude_permission_mode_support` を `check_claude_managed_settings || return 1` の後に置くので、`--check` で managed settings が FAIL すると bypass の行は出ません。意図どおりならその旨を計画に 1 行書いてください。
- **M5.** injection の試験に、シェル環境の `BYPASS=1` を足すと手軽に守れます。今はスクリプト冒頭の `BYPASS=0` の初期化で上書きされますが、初期化を消すような回帰を捕まえられます。
- **M6.** Task 3 の「セキュリティモデル」は (a)〜(d) を足すとしか書いていません。769 行冒頭の「Claude は `--permission-mode auto` で起動する」と、781 行の「現在の既定 auto 下の挙動は未計測」の文を書き換えることも明記してください。また (b) は実測しない（公式文書の記述に頼る）ので、「確認日」は文書を確認した日だと書き分けてください。
- **M7.** Task 4 Step 1 は `<checkout>` を「変更前の c3c」として使います。その HEAD に新しい label が無いこと（`grep claude-permission-mode-support "$checkout/Dockerfile.claude"`（`checkout` は c3c の checkout のパス） が 0 件）を、先に確かめる手順を入れてください（ほかのセッションが進めている可能性があるため）。
- **M8.** Task 4 で想定外の結果が出たときの扱いがありません（例: 旧イメージが止まらない、`podman top` が auto を示す）。「止まって jj1xgo に報告する」か、「その場で調べる（`**REQUIRED SUB-SKILL:** Use superpowers:systematic-debugging`）」かを決めて書いてください。
- **M9.** root `AGENTS.md` は「`c3c`・`entrypoint.sh`・`compose.yml`・`Dockerfile.claude` を変える前に不変条件の該当節を読む」と定めていますが、Task 1・2 の先頭にその手順がありません。
- **M10.** Task 5 に、区切りごとに台帳（`knowledge/モデル別の実績-本運用-2026-12.md`）へ書くことと、初回のレビューで `review-data` へ書くことがありません（グローバル指示「モデルと実装者の使い分け」の 2 項目め）。
- **M11.** Global Constraints は「編集したらそのターンで `./lint.sh`」としていますが、Task 1・2 の Step 1（試験を書く）の後の Step 2 では lint を回しません。Step 2 にも `./lint.sh` を足すか、例外である旨を書いてください。

### 判定

**修正後に渡せる。** 方式、境界の扱い、試験の網羅は設計文書と整合しています。ただ、commit の分け方が規則に反していること（I1）と、試験コマンドと label の検証に欠けがあること（I2・I3）は、実装の途中で必ずつまずくか、誤った合格を出します。これらを直してから渡してください。

### 確認したこと（問題なしの根拠）

- **superpowers のスキルの指定**:
  - 計画の先頭に `For agentic workers` の行がある。
  - TDD を Task 1 の前に読み込む指定がある。
  - Task 5 は verification-before-completion → finishing-a-development-branch、Step 2 は receiving-code-review を指定している。
  - worktree は作成済みなので、using-git-worktrees の Step は不要。
  - 欠けているのは M8 の systematic-debugging だけ。
- **区分と推奨実装**: 区分を「境界」にしたのは妥当です（セキュリティモデルと、launcher が env を受ける経路が変わるため）。推奨実装の Opus も、c3c の既定（Sonnet）を置き換えるグローバル指示の Opus を推す条件（セキュリティ境界）に当たるので妥当です。
- **entrypoint**: 秘密の export のループは、すでに設定されている名前を飛ばします（`entrypoint.sh:266`）。そのため secrets/export に `CC_CLAUDE_PERMISSION_MODE` や `CLAUDE_PERMISSION_MODE` を置いても差し替えられません。検証を `CLAUDE_START_MODE` の隣に置くと、firewall より前で止まります（`:32-45`）。
- **compose の試験**: `ComposeContractTests` は KEYS の集合が一致することを確かめているので、計画の追加で足ります。
- **既存の試験への影響**: `test_ipv6_entrypoint.py` は entrypoint の前半を取り出して試しますが、追加する検証は未設定なら `auto` なので、影響はありません（推測。実行はしていません）。
- **CLI 選択の記憶**: 中身は `{"schema":1,"agent":…}` だけです（`agent-preference.py:312`）。「`--bypass` の後も記憶の中身が変わらない」という試験は成り立ちます。
- **Task 4 の前提**: ホストの `~/.claude/settings.json` には `skipDangerousModePermissionPrompt: true` があります（54 行）。`guard-pattern-kill` は `permissionDecision: ask` を返します。Step 6(b) と 7(a) の前提は成り立ちます。
- **`SECURITY-CLAIMS.md`**: `permission-mode`・auto mode・`--dangerously` の記述はありません。Task 3 の grep で直す対象は出ない見込みです。
- **境目での反例探し**: 次の入力で、計画どおりに実装したときの挙動を追いました。M4 以外に、誤る反例は見つかりませんでした。
  - `--bypass` を 2 回
  - `--bypass` と clean 系の併用
  - `--check --bypass`（イメージあり・なし・label 欠落）
  - `-b --bypass`
  - 記憶が codex か claude のとき
  - 初回選択で 2 を選んだとき
  - `.c3c/env` とシェル環境から値を入れたとき
  - compose で値を空文字・`yes`・`BYPASS` にしたとき
  - Codex 経路に `garbage` が来たとき

### 見なかったこと

- 計画の検証コマンドは、どれも実行していません（コマンドを実行できないため）。I2 は推測です。
- README の「使い方」節と `entrypoint.sh` の説明（638 行付近）の本文。
- `docs/development-invariants.md` の 61 行と 98 行の全文。
- `test-build.sh` の launcher-only の fake（840 行付近）が、新しい label を問われたときにどう振る舞うか。
- 公式の permissions と permission-modes の文書（保護パスの扱い、bypass でも deny と ask が効くこと）。Review Focus 5 の主張の当否は確かめていません。
- `guard-pattern-kill` の shebang が、コンテナの中で動くか。
