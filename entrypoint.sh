#!/bin/bash
# 起動する CLI の検証（v22）。このコンテナが起動する CLI は Claude Code だけで、compose.yml が CC_AGENT=claude を
# 固定値で渡す。未設定のときだけ claude とし、空文字を含む claude 以外の値（v21 までの codex を含む）は firewall の
# 適用より前に止め、別 CLI へ fallback しない（v22 で Codex の対話起動の経路を外した）。続けて
# CC_CLAUDE_START_MODE=run|preflight と CC_CLAUDE_PERMISSION_MODE=auto|bypass を enum として検証する
# （launcher と container の双方で検証する契約）。
case "${CC_AGENT-claude}" in
  claude) CC_AGENT=claude ;;
  *)
    echo "ERROR: CC_AGENT が不正です（claude だけです。v22 で Codex の経路を外しました）: '${CC_AGENT-}'。起動を中止します" >&2
    exit 1
    ;;
esac
readonly CC_AGENT
# コンテナの中の Claude Code の記録の置き場（#241）。Claude Code は CLAUDE_CONFIG_DIR と一緒に設定したときだけ
# CLAUDE_CODE_PROJECT_DIR_NAME を使い、<CLAUDE_CONFIG_DIR>/projects/<名前>/ に transcript と auto memory を書く
# （作業ディレクトリがどれも /workspace なので、無いと全プロジェクトが projects/-workspace/ を共有する）。
# 名前は launcher が PROJECT_NAME から渡す値で、Claude Code が受け付ける形（1〜64 字の [a-z0-9_-]。ほかの値は
# 黙って無視される）でなければ止める。CLAUDE_CONFIG_DIR は入ってきた値を使わず固定値で確定する（compose.yml の
# environment に書くと podman-compose が volumes の補間にその値を使うため、ここで決める）。
# どちらも秘密の export より前に readonly にするので、secrets/export/ の同名の値では差し替えられない。
if ! [[ "${CLAUDE_CODE_PROJECT_DIR_NAME-}" =~ ^[a-z0-9_-]{1,64}$ ]]; then
  echo "ERROR: CLAUDE_CODE_PROJECT_DIR_NAME が不正です（1〜64 字の英小文字・数字・-・_）: '${CLAUDE_CODE_PROJECT_DIR_NAME-}'。c3c で起動してください。起動を中止します" >&2
  exit 1
fi
export CLAUDE_CONFIG_DIR=/home/node/.claude
export CLAUDE_CODE_PROJECT_DIR_NAME
readonly CLAUDE_CONFIG_DIR CLAUDE_CODE_PROJECT_DIR_NAME
# Claude の起動モード（#163）。preflight は project 設定ゲートの検査用コンテナで、stdout を protocol の
# JSON 1 文書専用にする（初期化ログが出る前に元の stdout を fd3 へ確保し、以後のログを stderr へ向ける）。
case "${CC_CLAUDE_START_MODE-run}" in
  run | preflight) CLAUDE_START_MODE="${CC_CLAUDE_START_MODE-run}" ;;
  *)
    echo "ERROR: CC_CLAUDE_START_MODE が不正です（run または preflight）: '${CC_CLAUDE_START_MODE-}'。起動を中止します" >&2
    exit 1
    ;;
esac
if [ "$CLAUDE_START_MODE" = preflight ]; then
  exec 3>&1
  exec 1>&2
fi
readonly CLAUDE_START_MODE
# Claude の permission mode（#278）。launcher の --bypass だけが bypass にする（.c3c/env・シェルの環境では
# 変えられない）。未設定のときだけ auto、空文字を含む不正値は firewall の適用より前に止める。
case "${CC_CLAUDE_PERMISSION_MODE-auto}" in
  auto | bypass) CLAUDE_PERMISSION_MODE="${CC_CLAUDE_PERMISSION_MODE-auto}" ;;
  *)
    echo "ERROR: CC_CLAUDE_PERMISSION_MODE が不正です（auto または bypass）: '${CC_CLAUDE_PERMISSION_MODE-}'。起動を中止します" >&2
    exit 1
    ;;
esac
readonly CLAUDE_PERMISSION_MODE

# エグレス制限（deny-by-default 許可リスト）。失敗時は起動しない（fail-closed）。
# 無効化する場合は利用側プロジェクトの .c3c/env に C3C_NO_FIREWALL=1 を書く。
# 改名 第 2 段（v16）で旧名の env キーの読み取りを削除した（launcher が旧キーを拒否し、compose は新キーだけを
# 渡す）。旧キーだけが渡っても無効化・IPv6 にはしない（ファイアウォール有効・IPv4 のまま＝安全側）。
C3C_IPV6_MODE=${C3C_IPV6:-}
C3C_NO_FIREWALL_MODE=${C3C_NO_FIREWALL:-}
firewall_args=()
case "${C3C_IPV6_MODE:-0}" in
  ''|0) ;;
  1) firewall_args+=(--ipv6) ;;
  *) echo "ERROR: C3C_IPV6 は0または1で指定してください。起動を中止します" >&2; exit 1 ;;
esac
if [ "$C3C_NO_FIREWALL_MODE" = "1" ]; then
  echo "WARNING: エグレスファイアウォールは無効です（C3C_NO_FIREWALL=1）。コンテナのネットワークは無制限です" >&2
else
  if ! sudo /usr/local/bin/init-firewall.sh "${firewall_args[@]}"; then
    echo "ERROR: ファイアウォールの設定に失敗しました。起動を中止します（無効化するには C3C_NO_FIREWALL=1）" >&2
    exit 1
  fi
  # 初期化後に非特権の監視ヘルパーを起動する。15秒待機後の差分更新、
  # 容量制限付きログ、最終成功と連続失敗の記録を担当する。
  # sudo は従来と同じ init-firewall.sh のみに使い、シークレットの export より前に起動する。
  # 対話 UI には定期出力しない。状態は firewall-refresh.py --status で確認する。
  /usr/local/bin/firewall-refresh.py "${firewall_args[@]}" >/dev/null 2>&1 &
fi

# --- 起動前半ここまで（tests/test_ipv6_entrypoint.py の抽出境界） ---
# 上の行は tests/test_ipv6_entrypoint.py がファイアウォール適用と更新ループだけを
# 抽出して実行するための境界。文言を変えたらテスト側の BOUNDARY も同時に変える。
# かつてここに plugin メタデータ（~/.claude/plugins/*.json）のホストパスを sed で
# コンテナ内パスへ書き換える処理があったが、plugins/ を :ro で保護した時点で書けなく
# なった（書けてはいけない）。plugin の解決は launcher 側の別名マウント
# （compose.plugins-alias.yml、#98）が担う。

# Claude の project 設定ゲート（#163、設計 docs/superpowers/specs/2026-09-26-claude-project-settings-gate-design.md）。
# /workspace の trust は全プロジェクトで共有されるため、リポジトリ同梱の .claude/settings*.json の hook・env・
# helper 等は確認なしで効く。検査用コンテナ（preflight）で helper の snapshot を fd3 へ出して終了し、
# 本起動（run）では .mcp.json ゲートの後・秘密の export より前に、host が :ro で渡した承認記録と照合する。
# opt-out は設けない（.mcp.json ゲートと同じ理由、#29）。
CLAUDE_PROJECT_AUDIT=/usr/local/bin/claude-project-audit.py
CLAUDE_PROJECT_APPROVED=/etc/c3c/claude-project-approved.json
CLAUDE_PROJECT_ROOT=/workspace
if [ "$CLAUDE_START_MODE" = preflight ]; then
  if ! python3 -I "$CLAUDE_PROJECT_AUDIT" --root "$CLAUDE_PROJECT_ROOT" snapshot >&3; then
    echo "ERROR: Claude project 設定ゲートの検査に失敗しました。起動を中止します" >&2
    exit 1
  fi
  exec 3>&-
  exit 0
fi

# MCP監査ゲート（stdio型サーバーの検知＋TTY確認、内部運用issue参照）。
# .mcp.json（project-scoped、Claude Code標準機能により自動ロードされる）のうち
# command フィールドを持つ stdio 型サーバーは、npx 等のネットワーク取得を経ずに
# リポジトリ同梱コードとして実行できるため、ファイアウォール・再ビルドという
# 既存の人間ゲートの対象外になる。セッション開始と同時に人間・モデルどちらの
# 判断も挟まず実行され、export 済みトークン等を読めてしまうため、ここで TTY
# 確認を挟む（http/sse 型は接続先をファイアウォールが審査するため対象外。ただし headersHelper を持つ
# サーバーは、上の project 設定ゲートの helper が本起動の verify で止める。#163）。
# 環境変数による opt-out は設けない。根拠は「.c3c/env が信頼できない」
# ではなく、このゲートが対象とする帰結（セッション開始と同時の任意コード実行）に
# 対しては opt-out という迂回経路自体を作らない、という設計判断（README「セキュリティ
# モデル」節、`#29`）。env は全キー無条件で export されるため、
# opt-out 変数を設ければそのプロジェクト自身の env に書くだけでゲートが無効化できて
# しまう（C3C_NO_FIREWALL と同じ迂回経路）。env 自体は運用者が書く
# 信頼入力として扱っており（README同節）、この判断は env 全般の信頼性を疑うものではない。
MCP_CONFIG=/workspace/.mcp.json
if [ -f "$MCP_CONFIG" ]; then
  if ! stdio_servers=$(jq -r '
    (.mcpServers // {}) | to_entries[] | select(.value.command != null) |
    "\(.key)\t\(.value.command)\t\((.value.args // []) | join(" "))"
  ' "$MCP_CONFIG" 2>/dev/null); then
    echo "ERROR: $MCP_CONFIG を JSON として解析できません。起動を中止します" >&2
    exit 1
  fi
  if [ -n "$stdio_servers" ]; then
    # TOFU承認記録との照合（#28）。ホスト側 c3c が
    # 事前に対話承認済みなら、その正規化ハッシュが :ro マウントされている
    # （/etc/c3c/mcp-approved-hash、compose.yml参照）。正規化jqフィルタは
    # ホスト側 check_mcp_approval() と同一でなければならない（変更時は両ファイルを同期）。
    approved_hash_file=/etc/c3c/mcp-approved-hash
    current_hash=$(jq -S -c '[(.mcpServers // {}) | to_entries[] | select(.value.command != null)]' "$MCP_CONFIG" 2>/dev/null | sha256sum | cut -c1-64)
    recorded_hash=""
    if [ -f "$approved_hash_file" ]; then
      recorded_hash=$(cat "$approved_hash_file" 2>/dev/null || true)
    fi
    if [ -n "$recorded_hash" ] && [ "$recorded_hash" = "$current_hash" ]; then
      echo "INFO: MCP 監査: stdio 型サーバーは承認済み（ハッシュ一致）。OK" >&2
    else
      echo "WARNING: $MCP_CONFIG に stdio 型の MCP サーバーがあります。そのコードはセッション開始時に即座に実行され（ツール呼び出しごとの確認はなく）、export された全ての秘密を読めます:" >&2
      if [ -n "$recorded_hash" ]; then
        echo "  （注: 前回のホスト側承認から定義が変わっています）" >&2
      fi
      # .mcp.json はプロジェクト側リポジトリの一部で攻撃者が制御しうるため、この確認プロンプトが
      # 唯一の人間ゲートになる。制御文字（ANSIエスケープ等）を除去してからでないと、表示を偽装する
      # 「ターミナル・スプーフィング」に無防備になる（#35）。c3c 側の
      # 同種の表示ロジックと同一のサニタイズ方式（LC_ALL=C tr -d '\000-\037\177'）を使うこと（同期必須）。
      while IFS=$'\t' read -r mcp_name mcp_cmd mcp_args; do
        mcp_name=$(printf '%s' "$mcp_name" | LC_ALL=C tr -d '\000-\037\177')
        mcp_cmd=$(printf '%s' "$mcp_cmd" | LC_ALL=C tr -d '\000-\037\177')
        mcp_args=$(printf '%s' "$mcp_args" | LC_ALL=C tr -d '\000-\037\177')
        echo "  - $mcp_name: $mcp_cmd $mcp_args" >&2
      done <<<"$stdio_servers"
      printf 'これらの MCP サーバーの起動を許可しますか? [y/N] ' >&2
      if ! { read -r mcp_confirm </dev/tty; } 2>/dev/null; then
        echo "ERROR: MCP stdio 型サーバーを確認する対話可能な TTY がありません。起動を中止します" >&2
        exit 1
      fi
      case "$mcp_confirm" in
        y | Y | yes | YES | Yes) ;;
        *)
          echo "ERROR: MCP stdio 型サーバーの確認が拒否されました。起動を中止します" >&2
          exit 1
          ;;
      esac
    fi
  else
    echo "INFO: MCP 監査: $MCP_CONFIG に stdio 型サーバーはありません。OK" >&2
  fi
fi

project_rc=0
python3 -I "$CLAUDE_PROJECT_AUDIT" --root "$CLAUDE_PROJECT_ROOT" verify "$CLAUDE_PROJECT_APPROVED" || project_rc=$?
case "$project_rc" in
  0) ;;
  3)
    echo "WARNING: 上の project 設定（.claude/settings*.json）がホストで承認されていないか、承認後に変わっています。hook・env・helper はセッション開始と同時に実行され、export された全ての秘密を読めます（承認は定義の承認で、スクリプトの中身は保証しません）" >&2
    printf 'この project 設定で Claude Code を起動しますか? [y/N] ' >&2
    if ! { read -r project_confirm </dev/tty; } 2>/dev/null; then
      echo "ERROR: project 設定を確認する対話可能な TTY がありません。起動を中止します" >&2
      exit 1
    fi
    case "$project_confirm" in
      y | Y | yes | YES | Yes) ;;
      *)
        echo "ERROR: project 設定の確認が拒否されました。起動を中止します" >&2
        exit 1
        ;;
    esac
    ;;
  *)
    exit 1
    ;;
esac

# GitHub トークン配線（v4〜、#24）。SECRETS_DIR は exposure 軸で設計する:
# 「常時使える（export される）権限は最小に、広い権限は明示操作の壁の向こうに」。
#   - SECRETS_DIR/export/<NAME> ... コンテナ内で環境変数として export される（issues 限定PAT等）
#   - SECRETS_DIR/<NAME>（直下）  ... export されない。ファイルとしてのみ読める（メインPAT等）
# v3 以前とは直下/export の意味が逆転している（旧: 直下=export、noexport/=非export）。
# 後方互換エイリアスは持たない（c3c 側の fail-closed ガードが旧レイアウト
# 残存を検出する）。GH_TOKEN の ambient export は撤廃済み — gh は既定で未認証になる。
SECRETS_MOUNT=/home/node/.config/c3c/secrets

# SECRETS_DIR/export/ 配下の各ファイルを「ファイル名＝環境変数名」として export する。
# 未設定時は compose.yml の /dev/null フォールバックによりマウント先がキャラクタ
# デバイスになるため、[ -d ] で確実に偽判定できる。
EXPORT_MOUNT="$SECRETS_MOUNT/export"
if [ -d "$EXPORT_MOUNT" ]; then
  for secret_file in "$EXPORT_MOUNT"/*; do
    # 空ディレクトリ時はグロブがリテラル文字列のまま残るため [ -f ] で弾く
    # （サブディレクトリ・壊れた symlink も同時に除外できる）。
    [ -f "$secret_file" ] || continue
    secret_name=$(basename "$secret_file")
    if ! [[ "$secret_name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
      echo "WARNING: secrets/export: '$secret_name' は環境変数名として不正です。スキップします" >&2
      continue
    fi
    # ${!name+x} は set 判定（値でなく「存在するか」）。set-but-empty な compose
    # 変数（例: C3C_NO_FIREWALL）や bash の readonly シェル変数
    # （UID 等）も捕捉できるため、非空判定（${!name:-}）より安全側に倒せる。
    if [ -n "${!secret_name+x}" ]; then
      echo "WARNING: secrets/export: '$secret_name' は既に環境変数に設定されています。スキップします" >&2
      continue
    fi
    secret_value=$(tr -d '\n\r' <"$secret_file")
    export "$secret_name=$secret_value"
  done
fi

# メインPAT（Contents RW 等を含む広い権限）の配線。SECRETS_DIR 直下に置かれ export
# されないため、GH_TOKEN 等の環境変数としては値が現れない。entrypoint はパスだけを
# GITHUB_MAIN_PAT_FILE として export し、利用者（gh CLI 呼び出し・git-askpass.sh）が
# 都度明示的にファイルを読む。配置は export 走査ループの後（SECRETS_DIR/export/ 配下に
# 同名ファイルを置かれても本体設定に乗っ取られないようにするため）。
if [ -f "$SECRETS_MOUNT/GITHUB_MAIN_PAT" ]; then
  export GITHUB_MAIN_PAT_FILE="$SECRETS_MOUNT/GITHUB_MAIN_PAT"

  # git push の opt-in 配線（README「git push を使う場合」節参照）。トークン自体は
  # export しない（git-askpass.sh が上記ファイルから都度読む）ため、GITHUB_MAIN_PAT
  # という環境変数は Claude 本体やその子プロセスの環境には現れない。
  export GIT_ASKPASS=/usr/local/bin/git-askpass.sh
  # GITCONFIG_FILE 経由で持ち込まれた credential.helper（例: store）が askpass で
  # 得たトークンを ~/.git-credentials へ平文保存してしまうのを防ぐ（issue #25）。
  # GIT_CONFIG_* 環境変数は全 config ファイル（system/XDG/global 含む）より後に
  # 適用され、空文字列は helper リストのリセットという公式仕様（git help
  # gitcredentials）。マウントされた ~/.gitconfig は read-only のため
  # `git config --global` での上書きはできず、この手段が唯一の書き換え方法。
  export GIT_CONFIG_COUNT=1
  export GIT_CONFIG_KEY_0=credential.helper
  export GIT_CONFIG_VALUE_0=""
fi

# Claude Code の起動引数。既定は Claude Code の auto mode で、launcher の --bypass（#278）だけが
# bypassPermissions にする。引数を受理しない版ではそのまま非ゼロで終了し、auto が利用できないセッションでは
# Claude Code 本体が Manual に戻す（公式 permission-modes 文書）。いずれの場合も旧既定の
# --dangerously-skip-permissions で再試行しない（.c3c/env・シェルの環境による切替も設けない）。確認の有無は
# Claude Code 本体の機能で、この container の境界には数えない（README「セキュリティモデル」節）。
if [ "$CLAUDE_PERMISSION_MODE" = bypass ]; then
  exec claude --permission-mode bypassPermissions
fi
exec claude --permission-mode auto
