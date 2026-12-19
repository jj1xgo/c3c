#!/bin/bash
# 集約 lint target: bash -n + shellcheck + podman compose config + Python の構文 + Python の静的な検査（ruff の F 系）+ Markdown のアンカー + 公開の文書（ホストのパスと、塞いだ置き場）をまとめて実行する。
# 対象の bash スクリプトは git ls-files（追跡済み + 未追跡。gitignore 対象は除く）+
# shebang 判定で動的に決定する
# （ハードコードのファイルリストを持たない — 追加/削除時のリスト同期漏れを構造的に防ぐ）。
# LINT_SKIP_COMPOSE=1 を与えると podman compose config の検証だけを WARNING 付きで
# スキップする（Compose を実行できない環境での明示的な省略用）。
# ruff が無いときは Python の静的な検査だけを WARNING 付きで飛ばし、LINT_REQUIRE_RUFF=1（CI）では失敗にする。
set -uo pipefail

cd "$(dirname "$0")" || exit 1

if ! command -v shellcheck >/dev/null 2>&1; then
  echo "ERROR: shellcheck が見つかりません。sudo apt-get install shellcheck でインストールしてください。" >&2
  exit 1
fi

# コンテナ内は LANG・LC_ALL とも未設定で、shellcheck が日本語を含む行を出力しようとすると
# "commitBuffer: invalid argument" で途中で切れる（#123）。ロケールが
# 未指定のときだけ UTF-8 を補う。LC_ALL は LC_CTYPE を含む全カテゴリを上書きしてしまうため
# 使わず、文字コードだけに効く LC_CTYPE を補う（利用者の LC_CTYPE 個別指定を上書きしない）。
if [ -z "${LC_ALL:-}" ] && [ -z "${LC_CTYPE:-}" ] && [ -z "${LANG:-}" ]; then
  export LC_CTYPE=C.UTF-8
fi

# 検査ツールの版を表示し、CI（.github/workflows/ci.yml）の固定版と違えば WARNING を出す。
# 版差で指摘の有無が変わる（0.10.0 の SC2317 と 0.11.0 の SC2329 等）ため、NG の原因の
# 切り分けを早くする目的で、失敗にはしない（#123）。
shellcheck_version=$(shellcheck --version | awk '/^version:/ { print $2 }')
ci_shellcheck_version=$(sed -nE 's/^[[:space:]]*SHELLCHECK_VERSION:[[:space:]]*"([^"]+)".*/\1/p' \
  .github/workflows/ci.yml 2>/dev/null | head -n 1)
echo "shellcheck ${shellcheck_version:-不明}"
if [ -n "$ci_shellcheck_version" ] && [ "$shellcheck_version" != "$ci_shellcheck_version" ]; then
  echo "WARNING: shellcheck の版（${shellcheck_version:-不明}）が CI の固定版（$ci_shellcheck_version）と異なります。版差で指摘が増減することがあります（#123）。" >&2
fi

ci_ruff_version=$(sed -nE 's/^[[:space:]]*RUFF_VERSION:[[:space:]]*"([^"]+)".*/\1/p' \
  .github/workflows/ci.yml 2>/dev/null | head -n 1)

# Python の静的な検査（ruff の F 系。使っていない import・変数、未定義の名前など）をかける（#264）。
# 引数: CI の固定版（空なら版は比べない）、対象のファイル。ruff が無いときは WARNING で飛ばし、
# LINT_REQUIRE_RUFF=1 のとき（CI）だけ失敗にする。bash の組み込みと ruff だけを使う（試験が PATH を絞るため）。
run_ruff_check() {
  local ci_version="$1" v=""
  shift
  if ! command -v ruff >/dev/null 2>&1; then
    if [ "${LINT_REQUIRE_RUFF:-}" = "1" ]; then
      printf 'ERROR: ruff が見つかりません（LINT_REQUIRE_RUFF=1 では必須です）。\n' >&2
      return 1
    fi
    printf 'WARNING: ruff が見つからないため Python の静的な検査（ruff の F 系）をスキップしました（CI では LINT_REQUIRE_RUFF=1 で必須）。\n' >&2
    return 0
  fi
  read -r _ v _ <<<"$(ruff --version 2>/dev/null)"
  printf 'ruff %s\n' "${v:-不明}"
  if [ -n "$ci_version" ] && [ "$v" != "$ci_version" ]; then
    printf 'WARNING: ruff の版（%s）が CI の固定版（%s）と異なります。版差で指摘が増減することがあります（#264）。\n' "${v:-不明}" "$ci_version" >&2
  fi
  [ "$#" -gt 0 ] || return 0
  ruff check --isolated --no-cache --select F --output-format concise -- "$@" || return 1
}

# ruff の検査の対象を py_files に集める（#264）。構文の確認（Path.glob）と同じく、ルートと tests/ の *.py を
# `.` で始まる名前も含めて集め、0 本なら空にする。nullglob・dotglob は終わったら無効に戻す。
# 試験（tests/test-lint-ruff.sh）が関数を抜き出して fixture のディレクトリで確かめる。
collect_py_files() {
  shopt -s nullglob dotglob
  py_files=(./*.py tests/*.py)
  shopt -u nullglob dotglob
}

# 公開の文書（docs/）を 2 つの点で確かめる。追跡済み・未追跡の通常のファイルに、保守者のホストの置き場の
# パスが無いこと（#324）。計画・設計・検証の記録の前の置き場（docs/superpowers）に何も無いこと（#364）。試験（tests/test-lint-public-host-paths.sh）が `sed` で
# `^check_public_host_paths()` から行頭の `}` までを抜き出すので、開始と終了の行の形を変えず、
# 中に行頭の `}` を置かない。
check_public_host_paths() {
  # [c] と [-] は、この式を公開の文書に引用しても自分に当たらないようにするため。意味は変わらない。
  # shellcheck disable=SC2088 # 検査する式なので ~ を展開しない
  local re='~/Projects/[[:alnum:]]|~/bin/[c]3c|~/obsidian[-]vault'
  local work rc=0 warned=0 f shown dir rest bad=0
  local -a listed=() files=()
  if ! work=$(mktemp -d); then
    echo "ERROR: docs/ の一覧を置く一時ディレクトリを作れません" >&2
    return 1
  fi
  # 一覧・警告・終了コードは、同じ 1 回の git から取る。読めないディレクトリがあると、git は警告を出すだけで
  # 終了コード 0 になり、その中の未追跡のファイルを黙って外すので、何か出たら止める（#341）。
  # 一覧は NUL 区切りなので、$(...) でなくファイルで受ける。mapfile は読み取りが途中で失敗しても終了コード 0 で
  # 返すので、終わりの印（docs/ で始まらない "."）を足しておき、そこまで読めたことを確かめる。
  { git ls-files -z -co --exclude-standard --deduplicate -- docs/ 2> "$work/warn" && printf '.\0'; } > "$work/list" || rc=1
  mapfile -d '' -t listed < "$work/list" || rc=1
  if ((${#listed[@]})) && [[ "${listed[-1]}" == . ]]; then
    unset 'listed[-1]'
  else
    rc=1
  fi
  if [[ -s "$work/warn" ]]; then
    warned=1
    cat -- "$work/warn" >&2 || rc=1
  fi
  rm -rf -- "$work"
  if ((rc != 0)); then
    echo "ERROR: docs/ のファイルを git ls-files で集められません" >&2
    return 1
  fi
  if ((warned)); then
    echo "ERROR: git ls-files が警告を出しました（上の行）。docs/ に見られていない所があるかもしれません" >&2
    return 1
  fi
  # 名前を出すのは printf にする。echo は、xpg_echo の設定があると %q の中の \n を改行に戻す。
  for f in "${listed[@]}"; do
    printf -v shown '%q' "$f"
    # 親を上から 1 つずつ見る。[[ -L ]] は末尾しか見ないので、symlink の親を辿らないためと、
    # 検索できない親の下を「消えた」と取り違えないため。
    dir="" rest=$f
    while [[ "$rest" == */* ]]; do
      dir+=${rest%%/*}
      rest=${rest#*/}
      [[ ! -L "$dir" && -d "$dir" ]] || continue 2
      if [[ ! -x "$dir" ]]; then
        printf 'ERROR: ファイルの種類を確かめられません（親を検索できません）: %s\n' "$shown" >&2
        bad=1
        continue 2
      fi
      dir+=/
    done
    # 種類によらず止める。作業ツリーから消しただけ（まだ git rm していない）のものは数えない。
    if [[ "$f" == docs/superpowers || "$f" == docs/superpowers/* ]] && [[ -e "$f" || -L "$f" ]]; then
      printf 'ERROR: 計画・設計・検証の記録は公開側に置きません（docs/superpowers/）: %s\n' "$shown" >&2
      bad=1
    fi
    if [[ -f "$f" && ! -L "$f" ]]; then
      files+=("$f")
    fi
  done
  for f in "${files[@]}"; do
    printf -v shown '%q' "$f"
    # 当たった行は変数に取らない（行の中の NUL が落ちる）。名前は別の行に出し、行番号と混ざらないようにする（#341）。
    grep -aqE -- "$re" "$f"
    case $? in
      0)
        printf 'ERROR: 公開の文書（docs/）に保守者のホストのパスがあります: %s\n' "$shown" >&2
        grep -anE -- "$re" "$f" >&2
        bad=1
        ;;
      1) ;;
      *)
        printf 'ERROR: docs/ のファイルを読めません: %s\n' "$shown" >&2
        bad=1
        ;;
    esac
  done
  ((bad == 0))
}

status=0

bash_scripts=()
sh_scripts=()
while IFS= read -r f; do
  [ -f "$f" ] || continue
  first_line=$(head -n1 "$f" 2>/dev/null)
  if printf '%s' "$first_line" | grep -qE '^#!/bin/bash|^#!/usr/bin/env bash'; then
    bash_scripts+=("$f")
  elif printf '%s' "$first_line" | grep -qE '^#!/bin/sh'; then
    sh_scripts+=("$f")
  fi
done < <(git ls-files -co --exclude-standard)

# .claude/ は別途管理される場合がある
# （メンテナのローカル環境限定。第三者のクローンには存在せず何もしない）。
if [ -d .claude/.git ]; then
  while IFS= read -r f; do
    [ -f ".claude/$f" ] || continue
    first_line=$(head -n1 ".claude/$f" 2>/dev/null)
    if printf '%s' "$first_line" | grep -qE '^#!/bin/bash|^#!/usr/bin/env bash'; then
      bash_scripts+=(".claude/$f")
    elif printf '%s' "$first_line" | grep -qE '^#!/bin/sh'; then
      sh_scripts+=(".claude/$f")
    fi
  done < <(git -C .claude ls-files -co --exclude-standard)
fi

scripts=("${bash_scripts[@]}" "${sh_scripts[@]}")

# compose config の provider 差を扱う検査（c3c 第1段階）。podman-compose は volume を短縮表記
# （`- src:target:ro`）のまま出し、docker compose は long syntax（`type/source/target/read_only`）へ
# 正規化する。tty/stdin_open も provider により false が省略される。文字列一致ではなく
# 「対象 mount が読み取り専用」「TTY と stdin が無効」という意味で検査する。stdin に config を渡す。
# python3 標準ライブラリだけを使う（PyYAML 等は CI に無い）。tests/test-lint-compose-checks.sh が
# `sed -n '/^compose_mount_is_ro()/,/^}/p'` 等で関数定義だけを抽出して検証する（開始行と終了行の形を変えない）。
compose_mount_is_ro() {
  # config は stdin から受けるので、script は -c で渡す（stdin を heredoc に取られない）。
  local script
  script=$(cat <<'PYTHON'
import re
import sys

target = re.escape(sys.argv[1])
# 2 つ目の引数が rw なら「mount があって読み取り専用ではない」ことを確かめる（compose_mount_is_rw）。
want_rw = len(sys.argv) > 2 and sys.argv[2] == 'rw'
lines = sys.stdin.read().splitlines()
found = False
ro = False


def indent_of(line):
    return len(line) - len(line.lstrip(' '))


for index, line in enumerate(lines):
    short = re.match(r'^\s*-\s*[^\s]+?:' + target + r'(?::([^\s]+))?\s*$', line)
    if short:
        found = True
        options = (short.group(1) or '').split(',')
        if 'ro' in options:
            ro = True
        continue
    long_form = re.match(r'^(\s*)(-\s*)?target:\s*' + target + r'\s*$', line)
    if not long_form:
        continue
    found = True
    key_indent = indent_of(line) + (len(long_form.group(2)) if long_form.group(2) else 0)
    # 同じ list 要素の範囲: 上は要素の先頭（`- ` で始まり dash の indent が key より浅い行）まで、
    # 下は次の要素の先頭か、より浅い indent の行まで。
    start = index
    while start > 0:
        current = lines[start]
        if current.lstrip(' ').startswith('- ') and indent_of(current) < key_indent:
            break
        if current.strip() and indent_of(current) < key_indent:
            break
        start -= 1
    end = index + 1
    while end < len(lines):
        current = lines[end]
        if current.strip() and (indent_of(current) < key_indent
                                or (current.lstrip(' ').startswith('- ') and indent_of(current) < key_indent + 1)):
            break
        end += 1
    block = lines[start:end]
    if any(re.match(r'^\s*(-\s*)?read_only:\s*[\'"]?true[\'"]?\s*$', item) for item in block):
        ro = True
if not found:
    print('ERROR: compose config に対象の mount がありません: ' + sys.argv[1], file=sys.stderr)
    sys.exit(1)
if want_rw and ro:
    print('ERROR: compose config で対象の mount が読み取り専用になっています（rw のはず）: ' + sys.argv[1], file=sys.stderr)
    sys.exit(1)
if not want_rw and not ro:
    print('ERROR: compose config で対象の mount が読み取り専用ではありません: ' + sys.argv[1], file=sys.stderr)
    sys.exit(1)
PYTHON
  )
  python3 -I -c "$script" "$1" "${2:-ro}"
}

# 対象の mount が残っていて、読み取り専用ではないこと（rw の HOME_MOUNT、#259）。判定は compose_mount_is_ro と共有する。
compose_mount_is_rw() {
  compose_mount_is_ro "$1" rw
}

# 検査用 override のマージ結果で TTY と stdin が無効であること。provider が false を省略しても
# 「true が無い」ことで判定する。基本 compose.yml 単体には tty: true があるので、対照として
# 同じ関数が失敗することを lint 本体で確認する。
compose_tty_disabled() {
  local violations
  violations=$(grep -nE '^\s*(tty|stdin_open):\s*['"'"'"]?true['"'"'"]?\s*$' || true)
  if [ -n "$violations" ]; then
    printf 'ERROR: compose config に TTY/stdin の有効化が残っています:\n%s\n' "$violations" >&2
    return 1
  fi
  return 0
}

# 8 ファイル同時の compose config（stdin）に、plugin 別名・指示ファイルの共有・AGENTS_DIR・
# HOME_MOUNT_RO の :ro mount、HOME_MOUNT の rw mount と IPv6 の network_mode が残っていることを確かめる
# （override のマージで消えていないこと）。
# 部分一致だと /home/node/.agents-x のような別の target でも通るので、mount は target の完全一致で
# 意味を見る（compose_mount_is_ro）。IPv6 は mount ではないので network_mode の行を行頭と行末で照合する（#112）。
# tests/test-lint-compose-checks.sh が関数定義だけを抽出して fixture で検証する（#174）。
compose_merged_overrides_ok() {
  local merged target rc=0
  merged=$(cat)
  for target in /tmp/lint-plugins-alias /home/node/lint-shared-home /tmp/lint-shared-host /home/node/.agents /home/node/lint-home-mount-ro; do
    compose_mount_is_ro "$target" <<<"$merged" \
      || { echo "ERROR: compose の 8 ファイル同時 config に :ro の '$target' がありません（override のマージで消えています）" >&2; rc=1; }
  done
  compose_mount_is_rw /home/node/lint-home-mount <<<"$merged" \
    || { echo "ERROR: compose の 8 ファイル同時 config に rw の '/home/node/lint-home-mount' がありません（override のマージで消えたか :ro になっています）" >&2; rc=1; }
  grep -qE -- "^[[:space:]]*network_mode:[[:space:]]*['\"]?pasta:-g,fe80::1['\"]?[[:space:]]*\$" <<<"$merged" \
    || { echo "ERROR: compose の 8 ファイル同時 config に IPv6 の network_mode がありません（override のマージで消えています）" >&2; rc=1; }
  return "$rc"
}

if [ "${#scripts[@]}" -eq 0 ]; then
  echo "ERROR: 対象のスクリプトが1つも見つかりません（git ls-files + shebang 判定）。" >&2
  exit 1
fi

echo "対象スクリプト (${#scripts[@]}):"
printf '  %s\n' "${scripts[@]}"

for f in "${bash_scripts[@]}"; do
  bash -n "$f" || status=1
done
for f in "${sh_scripts[@]}"; do
  sh -n "$f" || status=1
done

shellcheck "${scripts[@]}" || status=1

if [ "${LINT_SKIP_COMPOSE:-}" = "1" ]; then
  echo "WARNING: LINT_SKIP_COMPOSE=1 のため compose config 検証をスキップしました。" >&2
elif command -v podman >/dev/null 2>&1; then
  podman compose -f compose.yml config >/dev/null || status=1
  # 改名 第 2 段（C-1）: コンテナ側の C3C_NO_FIREWALL がホスト側の C3C_NO_FIREWALL から補間され、旧名
  # CLAUDE_CONTAINER_* がコンテナへ渡らないこと。値の引用符は provider 依存なので両方を許す。
  q="['\"]?"
  if nf_on=$(C3C_NO_FIREWALL=1 podman compose -f compose.yml config); then
    grep -qE -- "^[[:space:]]*C3C_NO_FIREWALL: ${q}1${q}[[:space:]]*\$" <<<"$nf_on" \
      || { echo "ERROR: C3C_NO_FIREWALL=1 のとき compose のコンテナ側 C3C_NO_FIREWALL が 1 になりません" >&2; status=1; }
    if grep -q 'CLAUDE_CONTAINER_' <<<"$nf_on"; then
      echo "ERROR: compose.yml に旧名の env キー CLAUDE_CONTAINER_* が残っています" >&2; status=1
    fi
  else
    status=1
  fi
  podman compose -f compose.yml -f compose.ipv6.yml config >/dev/null || status=1
  # plugin 別名 override（#98）。destination は launcher が export するので
  # lint ではダミー値を与える。3 ファイル同時のマージで別名 volume と IPv6 の network・
  # sysctls・environment が消えないことも見る（override 同士の上書きの検出）。
  CLAUDE_PLUGINS_HOST_PATH=/tmp/lint-plugins-alias \
    podman compose -f compose.yml -f compose.plugins-alias.yml config >/dev/null || status=1
  if merged=$(CLAUDE_PLUGINS_HOST_PATH=/tmp/lint-plugins-alias \
      podman compose -f compose.yml -f compose.ipv6.yml -f compose.plugins-alias.yml config); then
    # q は上の C-1 で定義済み（値の引用符の provider 差を許す）。
    for needle in '/tmp/lint-plugins-alias' 'fe80::1' \
        "net\.ipv6\.conf\.all\.disable_ipv6: ${q}0${q}" "C3C_IPV6: ${q}1${q}"; do
      grep -qE -- "$needle" <<<"$merged" \
        || { echo "ERROR: compose の 3 ファイル同時 config に '$needle' がありません（override のマージで消えています）" >&2; status=1; }
    done
  else
    status=1
  fi
  # ${CLAUDE_PLUGINS_HOST_PATH:?} の fail-closed 検査（#98）。launcher は
  # 別名 override を選ぶとき必ず export するが、compose provider によっては :? が空文字を
  # 通す可能性があるため、未設定・空文字の両方で config が失敗することを直接確認する。
  # ホスト実測（podman-compose 1.6.0）ではどちらも rc=1。provider が通してしまう場合は
  # override のコメントどおり launcher の無条件 export が唯一のガードになるため、この
  # 検査は WARNING へ格下げすべき変更点として扱う（現時点では ERROR のまま fail-closed）。
  # shellcheck disable=SC2016 # 意図的にリテラル表示（変数展開ではなく compose 変数名の文字列）
  compose_var_literal='${CLAUDE_PLUGINS_HOST_PATH:?}'
  if env -u CLAUDE_PLUGINS_HOST_PATH \
      podman compose -f compose.yml -f compose.plugins-alias.yml config >/dev/null 2>&1; then
    printf 'ERROR: compose.plugins-alias.yml の %s が未設定を通しています（provider が :? を強制していません）\n' \
      "$compose_var_literal" >&2
    status=1
  fi
  if CLAUDE_PLUGINS_HOST_PATH="" \
      podman compose -f compose.yml -f compose.plugins-alias.yml config >/dev/null 2>&1; then
    printf 'ERROR: compose.plugins-alias.yml の %s が空文字を通しています（provider が :? を強制していません）\n' \
      "$compose_var_literal" >&2
    status=1
  fi
  # 指示ファイル・スキルの追加共有 override（#99）と HOME_MOUNT（#259）。source と destination は
  # launcher が export するので lint ではダミー値を与える。8 ファイル同時のマージで plugin 別名・
  # IPv6・3 本の指示ファイル別名 volume・2 本の HOME_MOUNT が消えないことも見る。
  SHARED_MOUNT=/tmp CLAUDE_SHARED_HOME_PATH=/home/node/lint-shared-home \
    podman compose -f compose.yml -f compose.shared-home.yml config >/dev/null || status=1
  SHARED_MOUNT=/tmp CLAUDE_SHARED_HOST_PATH=/tmp/lint-shared-host \
    podman compose -f compose.yml -f compose.shared-host.yml config >/dev/null || status=1
  AGENTS_DIR=/tmp \
    podman compose -f compose.yml -f compose.agents.yml config >/dev/null || status=1
  # HOME_MOUNT（rw）と HOME_MOUNT_RO（:ro）を単独で。rw の側に :ro が付かないことも意味で検査する。
  if merged=$(C3C_HOME_MOUNT_SOURCE=/tmp C3C_HOME_MOUNT_TARGET=/home/node/lint-home-mount \
      podman compose -f compose.yml -f compose.home-mount.yml config); then
    compose_mount_is_rw /home/node/lint-home-mount <<<"$merged" || status=1
  else
    status=1
  fi
  if merged=$(C3C_HOME_MOUNT_RO_SOURCE=/tmp C3C_HOME_MOUNT_RO_TARGET=/home/node/lint-home-mount-ro \
      podman compose -f compose.yml -f compose.home-mount-ro.yml config); then
    compose_mount_is_ro /home/node/lint-home-mount-ro <<<"$merged" || status=1
  else
    status=1
  fi
  # 検査用コンテナの override（compose.preflight.yml、#163）。tty / stdin_open だけを false にし、他は本起動と同じ。
  # 承認記録の :ro と TTY/stdin 無効は provider の出力形式（短縮 / long syntax、false の省略）に
  # 依らず意味で検査する（compose_mount_is_ro / compose_tty_disabled）。
  if base=$(podman compose -f compose.yml config); then
    for target in /etc/c3c/mcp-approved-hash /etc/c3c/claude-project-approved.json /etc/c3c/launch-identity.json /home/node/.gitconfig /home/node/.config/c3c/secrets; do
      compose_mount_is_ro "$target" <<<"$base" || status=1
    done
    # 改名 第 2 段: 旧名のパスへのマウントが残っていないこと（v16 のイメージは旧パスを読まない）。
    if grep -qE '/etc/claude-container/|/home/node/\.config/claude-container/' <<<"$base"; then
      echo "ERROR: compose.yml に旧名のコンテナ内パス（/etc/claude-container・~/.config/claude-container）へのマウントが残っています" >&2
      status=1
    fi
    grep -qE '^\s*CC_CLAUDE_START_MODE:' <<<"$base" \
      || { echo "ERROR: compose.yml の environment に CC_CLAUDE_START_MODE がありません" >&2; status=1; }
    grep -qE '^\s*CC_CLAUDE_PERMISSION_MODE:' <<<"$base" \
      || { echo "ERROR: compose.yml の environment に CC_CLAUDE_PERMISSION_MODE がありません" >&2; status=1; }
    # #241: コンテナの Claude Code の記録の置き場をプロジェクトごとに分ける 2 つの値。
    # CLAUDE_CONFIG_DIR は entrypoint.sh が確定する。environment に書くと podman-compose が volumes の
    # ${CLAUDE_CONFIG_DIR:-~} をその値で補間し、ホストの基点が化ける（Docker Compose では起きない）。
    if grep -qE '^\s*CLAUDE_CONFIG_DIR:' <<<"$base"; then
      echo "ERROR: compose.yml の environment に CLAUDE_CONFIG_DIR があります（volumes の補間が化けるため、entrypoint.sh で確定してください）" >&2
      status=1
    fi
    grep -qE '^\s*CLAUDE_CODE_PROJECT_DIR_NAME:' <<<"$base" \
      || { echo "ERROR: compose.yml の environment に CLAUDE_CODE_PROJECT_DIR_NAME がありません" >&2; status=1; }
    # 対照: 基本構成は TTY 有効なので、同じ検査が失敗しなければ検査自体が空振りしている。
    if compose_tty_disabled <<<"$base" 2>/dev/null; then
      echo "ERROR: compose.yml 単体の config に tty: true が無く、compose_tty_disabled の検査が空振りしています" >&2
      status=1
    fi
  else
    status=1
  fi
  if merged=$(podman compose -f compose.yml -f compose.preflight.yml config); then
    compose_tty_disabled <<<"$merged" || status=1
    compose_mount_is_ro /etc/c3c/claude-project-approved.json <<<"$merged" || status=1
    compose_mount_is_ro /etc/c3c/launch-identity.json <<<"$merged" || status=1
  else
    status=1
  fi
  if merged=$(CLAUDE_PLUGINS_HOST_PATH=/tmp/lint-plugins-alias SHARED_MOUNT=/tmp \
      CLAUDE_SHARED_HOME_PATH=/home/node/lint-shared-home CLAUDE_SHARED_HOST_PATH=/tmp/lint-shared-host AGENTS_DIR=/tmp \
      C3C_HOME_MOUNT_SOURCE=/tmp C3C_HOME_MOUNT_TARGET=/home/node/lint-home-mount \
      C3C_HOME_MOUNT_RO_SOURCE=/tmp C3C_HOME_MOUNT_RO_TARGET=/home/node/lint-home-mount-ro \
      podman compose -f compose.yml -f compose.ipv6.yml -f compose.plugins-alias.yml \
        -f compose.shared-home.yml -f compose.shared-host.yml -f compose.agents.yml \
        -f compose.home-mount.yml -f compose.home-mount-ro.yml config); then
    compose_merged_overrides_ok <<<"$merged" || status=1
  else
    status=1
  fi
  # 本起動の固定（#278 で --bypass に入れ、#281 ですべての本起動に広げた。pin_run_image()）: compose.image-pin.yml を
  # 重ねた config の image が C3C_IMAGE_REF の値になり、検査用の override（tty: false）と重ねても image が残ること。
  lint_pin_id=$(printf '0%.0s' {1..64})
  for pin_stack in "compose.image-pin.yml" "compose.image-pin.yml compose.preflight.yml"; do
    pin_files=()
    for pin_f in $pin_stack; do pin_files+=(-f "$pin_f"); done
    if merged=$(C3C_IMAGE_REF="$lint_pin_id" podman compose -f compose.yml "${pin_files[@]}" config); then
      if ! grep -Eq "^[[:space:]]+image: ['\"]?${lint_pin_id}['\"]?\$" <<<"$merged"; then
        echo "ERROR: compose.yml に $pin_stack を重ねた config の image が C3C_IMAGE_REF の値になっていません" >&2
        status=1
      fi
    else
      status=1
    fi
  done
  # ${VAR:?} の fail-closed 検査（#98 の CLAUDE_PLUGINS_HOST_PATH と同じ理由）。
  # HOME_MOUNT の 2 本は 1 ファイル 2 変数なので、検査する変数だけを欠き、もう片方にはダミー値を与える。
  for pair in compose.shared-home.yml:CLAUDE_SHARED_HOME_PATH compose.shared-host.yml:CLAUDE_SHARED_HOST_PATH compose.agents.yml:AGENTS_DIR \
              compose.home-mount.yml:C3C_HOME_MOUNT_SOURCE compose.home-mount.yml:C3C_HOME_MOUNT_TARGET \
              compose.home-mount-ro.yml:C3C_HOME_MOUNT_RO_SOURCE compose.home-mount-ro.yml:C3C_HOME_MOUNT_RO_TARGET \
              compose.image-pin.yml:C3C_IMAGE_REF; do
    file="${pair%%:*}"
    var="${pair#*:}"
    # shellcheck disable=SC2016 # 意図的にリテラル表示（変数展開ではなく compose 変数名の文字列）
    var_literal='${'"$var"':?}'
    # 検査する変数以外にダミー値を与える（env -u の後に同名の代入があると未設定にならないため除く）。
    dummies=()
    for dummy in SHARED_MOUNT=/tmp C3C_HOME_MOUNT_SOURCE=/tmp C3C_HOME_MOUNT_TARGET=/home/node/lint-home-mount \
                 C3C_HOME_MOUNT_RO_SOURCE=/tmp C3C_HOME_MOUNT_RO_TARGET=/home/node/lint-home-mount-ro; do
      [[ "${dummy%%=*}" == "$var" ]] || dummies+=("$dummy")
    done
    if env -u "$var" "${dummies[@]}" podman compose -f compose.yml -f "$file" config >/dev/null 2>&1; then
      printf 'ERROR: %s の %s が未設定を通しています（provider が :? を強制していません）\n' "$file" "$var_literal" >&2
      status=1
    fi
    if env "${dummies[@]}" "$var=" podman compose -f compose.yml -f "$file" config >/dev/null 2>&1; then
      printf 'ERROR: %s の %s が空文字を通しています（provider が :? を強制していません）\n' "$file" "$var_literal" >&2
      status=1
    fi
  done
else
  echo "WARNING: podman が見つからないため compose config 検証をスキップしました（コンテナ内開発時は想定内）。" >&2
fi

# bytecode を生成せず Python の構文を確認する。
python3 - <<'PYTHON' || status=1
from pathlib import Path
for path in [*Path('.').glob('*.py'), *Path('tests').glob('*.py')]:
    compile(path.read_text(), str(path), 'exec')
PYTHON

# 構文の確認と同じ対象（ルートと tests/ の *.py。`.` で始まる名前も含む）に ruff の F 系をかける。
collect_py_files
run_ruff_check "$ci_ruff_version" "${py_files[@]}" || status=1

# Markdown のリンクのアンカー（#見出し）が、リンク先の見出しに当たるか確かめる（tests/md-anchors.py）。
python3 -I tests/md-anchors.py --git || status=1
check_public_host_paths || status=1

if [ "$status" -eq 0 ]; then
  echo "lint OK"
else
  echo "lint NG: 上記の違反を解消してください。" >&2
fi
exit "$status"
