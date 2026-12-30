#!/bin/bash
# 実ビルド・マウント保護・通常 entrypoint の権限と IPv4 通信を検証する。
# --image <ビルド済みイメージ> は検査の反復用。この場合ビルドは明示的に not run。
set -Eeuo pipefail
# 呼び出し元の SHELLOPTS で、ファイル名の展開が止まっていることがある。group_alive が /proc を並べるので、戻す（#444）。
set +f

# 時間の上限（秒）。画面の待ちの合計、段の残りの子を待つとき、podman の 1 回、後始末の podman の合計。
# 画面と podman の上限は、強制終了までの猶予を含む。
SHOW_LIMIT=20
GROUP_LIMIT=10
PODMAN_LIMIT=20
CLEANUP_LIMIT=100
LOG_END='後始末の終わり'  # 後始末のログの、終わりの行

# 結果の置き場を用意し終わるまで、診断は stop_early だけが、元の標準エラー（5）に、時間の上限を付けて書く。そこが
# 詰まっていても止まらないようにするため（上限で止めたことを bash 自身が知らせる先も、詰まらない所にしておく）。
exec 5>&2 || exec 5> /dev/null
exec 2> /dev/null
stop_early() { timeout --signal=KILL "${SHOW_LIMIT}s" printf '%s\n' "$2" >&5 || true; exit "$1"; }

# パス $1 の実体を real に入れる。確かめられなければ rc 1。$(…) は末尾の改行を落とし、cd は symlink の後の「..」を
# mkdir と違う場所に読む。どちらも、別のディレクトリのものを消す・使うことになるので使わない。
real=""
real_path() { IFS= read -r -d '' real < <(realpath -e -z -- "$1"); }
if ! real_path "$0"; then
  stop_early 1 "ERROR: このスクリプトの実体の場所を確かめられません。"
fi
SCRIPT_DIR=${real%/*/*}

build=1
image=""
if [[ "$#" == 2 && "$1" == --image ]]; then
  image="$2"
  build=0
elif [[ "$#" != 0 ]]; then
  stop_early 2 "使い方: $0 [--image <ビルド済みイメージ>]"
fi
nonce=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n') || nonce=""
if [[ ! "$nonce" =~ ^[0-9a-f]{16}$ ]]; then
  stop_early 1 "ERROR: 実行の名前に使う乱数を作れません。"
fi
run_id="claude-runtime-$(date +%s)-$$-$nonce"
mount_project="$run_id-mounts"
alias_image="localhost/${mount_project}_claude-auth-workspace:latest"
if [[ "$build" == 1 ]]; then image="localhost/$run_id"; fi
results="${RUNTIME_RESULTS_DIR:-$SCRIPT_DIR/.claude/test-results/$run_id}"
started=$SECONDS
if ! message=$(mkdir -p -- "$results" 2>&1); then stop_early 1 "ERROR: 結果の置き場を作れません。
$message"; fi
if ! real_path "$results"; then stop_early 1 "ERROR: 結果の置き場の実体を確かめられません。"; fi
results=$real
phases=(environment build mounts control-before protected control-after)
# 置き場は使い回せるので、これから書く名前を先に外して、新しく作る。前の実行の完了印やサマリを読まず、
# リンクの先にも FIFO にも書かないため。外せなければ（ディレクトリが在るなど）、何も作らずにここで止まる。
# 1 回の rm にまとめるのは、外せないものが 1 つ在っても、残り（前のサマリなど）は外すため。
if ! message=$({ cd "$results" && rm -f -- script.log cleanup.log summary.md answer.txt "${phases[@]/%/.log}"; } 2>&1); then
  stop_early 1 "ERROR: 結果の置き場に在る前のファイルを外せません。
$message"
fi
# ここからの標準エラーはファイルに書く。画面が詰まっても、bash 自身の知らせで止まらないようにする。
exec 2> "$results/script.log" || stop_early 1 "ERROR: 結果の置き場にログを作れません: $results/script.log"
exec 5>&-

declare -A outcome
declare -A begun=()   # プロセスを起動した段。後始末で名前に触れてよいかは、合否でなくこれで決める
for phase in "${phases[@]}"; do outcome[$phase]='not run（未到達）'; done
phase=environment
root=""         # 作れたと分かった仮の置き場。空なら、まだ何も作っていない
first_rc=0      # 最初に決まった、0 でない終了コード
stopped=0       # 受けた INT・TERM・HUP の終了コード
child=""        # 走っている段の timeout の PID（プロセスグループの番号も同じ）
lingering=0     # 段のプロセスが、KILL しても残った
image_id=""     # 試験に使うイメージの ID
now=0           # tick() が入れる、機械の起動からの時間（1/100 秒）
deadline=0      # pm() が使う期限（now と同じ単位）
display_left=$((SHOW_LIMIT * 100))  # 画面を待ってよい残り（1/100 秒）
answer=""       # ask() が受けた答え
answer_file="$results/answer.txt"   # その受け場所。仮の置き場を作ったら、その中に移す
busy=()         # check_names() が見つけた、空いていない名前
leftovers=()    # 後始末で残ったもの
compose=()
# C3C_CLAUDE_PROJECT_DIR_NAME: launcher が PROJECT_NAME から渡す記録の置き場の名前の代わり（#241。entrypoint が検証する）
clean_env=(env -i "HOME=$HOME" "PATH=$PATH" "TMPDIR=/tmp"
  "PODMAN_COMPOSE_PROVIDER=${PODMAN_COMPOSE_PROVIDER:-podman-compose}" PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=false
  "C3C_CLAUDE_PROJECT_DIR_NAME=c3c-runtime-test")
if [[ -n "${XDG_RUNTIME_DIR:-}" ]]; then clean_env+=("XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR"); fi

# 待つ時間は /proc/uptime で数える（SECONDS と EPOCHREALTIME は、機械の時計が直されると飛ぶ）。
tick() { local up _; read -r up _ < /proc/uptime; now=$((10#${up/./})); }
# 今から $1 秒を、pm() の期限にする。
allow() { tick; deadline=$((now + $1 * 100)); }

# コマンドの出力を画面に出す。待った時間を残りから引き、使い切るか失敗したら、その後は出さない
# （中身は結果の置き場のファイルにある）。
to_screen() {
  local begin limit
  if ((display_left <= 0)); then return 0; fi
  tick; begin=$now
  printf -v limit '%d.%02d' $((display_left / 100)) $((display_left % 100))
  timeout --signal=KILL "${limit}s" "$@" || display_left=0
  tick; display_left=$((display_left - (now - begin)))
}
say() { to_screen printf '%s\n' "$1"; }
show() { if [[ -f "$1" ]]; then to_screen cat -- "$1"; fi; }

note_rc() { if [[ "$first_rc" == 0 ]]; then first_rc=$1; fi; }

# 合図の処理。抜けずに記録し、走っている段に TERM を送る。抜けるのは stop_if_asked。
# shellcheck disable=SC2317,SC2329 # trap から間接的に呼び出す（0.10.0 は SC2317、0.11.0 は SC2329 を出す）。
on_signal() {
  if [[ "$stopped" == 0 ]]; then stopped=$1; fi
  note_rc "$1"
  if [[ -n "$child" ]]; then kill -TERM "$child" 2>/dev/null || true; fi
}
stop_if_asked() { if [[ "$stopped" != 0 ]]; then exit "$first_rc"; fi; }

# 試験と同じ環境の podman。1 回の上限と、deadline までの残りの、短いほうで打ち切る（強制終了までの猶予を含む）。
pm() {
  local left grace
  tick; left=$(((deadline - now) / 100))
  if ((left <= 0)); then echo "時間切れ: podman $*" >&2; return 124; fi
  if ((left > PODMAN_LIMIT)); then left=$PODMAN_LIMIT; fi
  grace=$((left / 4))
  if ((grace == 0)); then timeout --signal=KILL "${left}s" "${clean_env[@]}" podman "$@"
  else timeout --kill-after="${grace}s" "$((left - grace))s" "${clean_env[@]}" podman "$@"; fi
}
# コマンドの標準出力を、新しく作る answer_file に受ける。$(…) は、コマンドが終わっても、出力をつかんだ
# 子孫が残る間は戻らず、上限を過ぎても待つので使わない。
capture() { rm -f -- "$answer_file"; "$@" > "$answer_file"; }
# answer_file の中身を answer に入れる。外すのは終わりの改行 1 つだけで、NUL は ! に替える（どちらも、$(…) に
# 任せると黙って消え、答えがおかしいことに気づけない）。空になるのは 0 バイトのときだけで、改行 1 つだけか、改行で
# 終わらない答え（途中で切れた一覧など）なら rc 1。
read_answer() {
  answer=$(tr '\000' '!' < "$answer_file" && printf x) || { answer=""; return 1; }
  answer=${answer%x}
  if [[ -z "$answer" ]]; then return 0; fi
  [[ "$answer" == *$'\n' ]] || { answer=""; return 1; }
  answer=${answer%$'\n'}
  [[ -n "$answer" ]]
}
# pm の答えを answer に入れる。失敗したら answer は空で、0 でない終了コードを返す。
ask() {
  answer=""
  capture pm "$@" || return
  read_answer
}

# 種類 $1（container・network・image）の $2 が無いことを確かめる。在るか、確かめられなければ busy に足す。
absent() {
  local rc
  pm "$1" exists "$2" && rc=0 || rc=$?
  if [[ "$rc" == 0 ]]; then busy+=("$1 $2")
  elif [[ "$rc" != 1 ]]; then busy+=("$1 $2（在るかを確かめられない。終了コード $rc）"); fi
}

# この実行が使う名前を全部見て、空いていないものを busy に入れる。1 つでもあれば rc 1。始める前と、消した後に使う。
check_names() {
  local name project
  busy=()
  for name in control-before protected control-after; do absent container "$run_id-$name"; done
  for project in "$run_id" "$mount_project"; do
    absent network "${project}_default"
    if ! ask ps -aq --no-trunc --filter "label=io.podman.compose.project=$project"; then
      busy+=("compose の project $project のコンテナ（一覧を取れない）")
    elif [[ -n "$answer" ]]; then
      busy+=("compose の project $project のコンテナ ${answer//$'\n'/ }")
    fi
  done
  absent image "$alias_image"
  if [[ "$build" == 1 ]]; then absent image "$image"; fi
  [[ "${#busy[@]}" == 0 ]]
}

# $image の指すイメージの ID を image_id に控える。読めないか、形が違えば rc 1。
read_image_id() {
  ask image inspect --format '{{.Id}}' -- "$image" || return 1
  [[ "$answer" =~ ^[0-9a-f]{64}$ ]] || return 1
  image_id=$answer
}

# コンテナ $1（名前か ID）とネットワーク $1 を、project $2 の印が付いているときだけ、読んだ ID で消す。
# shellcheck disable=SC2317,SC2329 # finish() から呼ぶ。
drop_container() {
  if ask container inspect --format '{{.Id}} {{index .Config.Labels "io.podman.compose.project"}}' "$1" \
    && [[ "${answer%% *}" =~ ^[0-9a-f]{64}$ && "${answer#* }" == "$2" ]]; then pm rm -f --ignore "${answer%% *}"; fi
}
# shellcheck disable=SC2317,SC2329 # finish() から呼ぶ。
drop_network() {
  if ask network inspect --format '{{.ID}} {{index .Labels "io.podman.compose.project"}}' "$1" \
    && [[ "${answer%% *}" =~ ^[0-9a-f]{64}$ && "${answer#* }" == "$2" ]]; then pm network rm "${answer%% *}"; fi
}

# この実行が作ったものだけを消す。prune は使わず、イメージは ID で消さない。1 つ失敗しても続ける。
# 名前の無い親の層は、ほかのビルドのものと見分けられないので残す（--no-prune）。
# 起動していない段の名前には触れない。残ったかは、消す操作の終了コードでなく、最後に名前を見直して決める。
# shellcheck disable=SC2317,SC2329 # finish() から呼ぶ。
clean_up() {
  local name id checkout mark built=0
  local -a ids=()
  allow "$CLEANUP_LIMIT"
  # 起動しても、何も作らないうちに 77 で止まれば「not run」になる。
  if [[ -n "${begun[build]:-}" && "${outcome[build]}" != 'not run'* ]]; then built=1; fi
  # ビルドが途中で終わったときは、まだ控えていない。始める前に空いていた名前なので、今指すものを控える。
  if [[ "$built" == 1 && -z "$image_id" ]]; then read_image_id || true; fi
  if [[ -n "${begun[mounts]:-}" ]]; then
    # マウント検査のコンテナの名前は compose が決めるので、project の一覧で探す。
    # 1 行を 1 つの答えとして読む（空白やファイル名に展開しない）。ID でない行が在れば、一覧を信用せず「残った」にする。
    if ! ask ps -aq --no-trunc --filter "label=io.podman.compose.project=$mount_project"; then
      leftovers+=("compose の project $mount_project のコンテナ（消す前の一覧を取れない）")
    elif [[ -n "$answer" ]]; then
      mapfile -t ids <<< "$answer"
    fi
    for id in "${ids[@]}"; do
      if [[ "$id" =~ ^[0-9a-f]{64}$ ]]; then drop_container "$id" "$mount_project"
      else leftovers+=("compose の project $mount_project のコンテナ（消す前の一覧に、ID でない行が在る）"); fi
    done
    drop_network "${mount_project}_default" "$mount_project"
  fi
  # 通常起動の 3 段は project を共有する。一覧で探すと、起動していない段の名前のものまで入るので、段ごとの名前で探す。
  for name in control-before protected control-after; do
    if [[ -n "${begun[$name]:-}" ]]; then drop_container "$run_id-$name" "$run_id"; fi
  done
  if [[ -n "${begun[control-before]:-}" ]]; then drop_network "${run_id}_default" "$run_id"; fi
  # 名前を渡さない untag は、そのイメージの名前を全部外すので使わない。
  if [[ -n "$image_id" && -n "${begun[mounts]:-}" ]] \
    && ask image inspect --format '{{.Id}}' "$alias_image" && [[ "$answer" == "$image_id" ]]; then
    pm untag "$image_id" "$alias_image"
  fi
  if [[ "$built" == 1 && -n "$image_id" ]]; then
    # 印は test-build.sh と同じく、checkout の実体のパスの sha256。
    checkout=$(readlink -f -- "$SCRIPT_DIR/test-build.sh"); checkout=${checkout%/*}
    mark=$(printf '%s' "$checkout" | sha256sum); mark=${mark%% *}
    if ask image inspect --format '{{.Id}} {{index .Labels "io.c3c.test-checkout"}}' "$image" \
      && [[ "$answer" == "$image_id $mark" ]]; then pm rmi --no-prune "$image"; fi
  fi
  if ! check_names; then leftovers+=("${busy[@]}"); fi
  if [[ "$built" == 1 && "${outcome[build]}" != PASS ]]; then
    leftovers+=('終わらなかったビルドの、途中の層、作業用のコンテナ、起動検査のコンテナ（在れば。この実行のものと見分けられないので消さない）')
  fi
}

# 途中で止めたビルドは、読めない権限のディレクトリを TMPDIR に残すので、先に権限を戻す。
# shellcheck disable=SC2317,SC2329 # finish() から呼ぶ。
remove_root() {
  timeout --kill-after=1s 5s chmod -R u+rwX -- "$root"
  if ! timeout --kill-after=1s 13s rm -rf -- "$root" || [[ -e "$root" || -L "$root" ]]; then
    leftovers+=("仮の置き場 $root（消せないか、消えたと確かめられない）")
  fi
}

# 後始末のログ $1 を書く側。終わりの印 $2 まで全部書けたときだけ rc 0。1 度でも書けなければ、そこで書くのをやめ、
# 残りを読み捨てて（消す側を止めない）、rc 1 で終わる。消す側が直接ファイルに書くと、途中の podman だけが書けなかった
# ことに気づけない（#445）。出力をつかんだ子孫が残ると、読む側に終わりが来ないので、印で終わる。
# shellcheck disable=SC2317,SC2329 # finish() から呼ぶ。
write_log() {
  local rc=0
  exec > /dev/null
  LC_ALL=C sed -u "/$2\$/{s//$LOG_END/;q5}" > "$1" || rc=$?
  if [[ "$rc" == 5 ]]; then return 0; fi
  LC_ALL=C sed -n -u "/$2\$/q"
  return 1
}
# 書く側（PID $1）が、終わりの印まで書いて終わったことを、終了コードで確かめる。確かめられなければ rc 1。
# shellcheck disable=SC2317,SC2329 # finish() から呼ぶ。
log_written() {
  local n
  for ((n = 0; n < 25; n++)); do
    if ! kill -0 "$1" 2>/dev/null; then wait "$1"; return; fi
    sleep 0.2
  done
  return 1
}

# $1 は終了コード、$2 は後始末の結果。
# shellcheck disable=SC2317,SC2329 # finish() から呼ぶ。
summary_text() {
  local name
  printf '# 実コンテナ検証\n\n'
  # shellcheck disable=SC2016 # Markdown のバッククォートはリテラル。
  printf -- '- 対象 commit: `%s`\n' "$(git -C "$SCRIPT_DIR" rev-parse HEAD)"
  printf -- '- 終了コード: %s\n- 所要時間: %s 秒\n' "$1" "$((SECONDS - started))"
  printf -- '- 後始末の終了コード: %s\n' "$2"
  for name in "${leftovers[@]}"; do printf '  - 残った: %s\n' "$name"; done
  if [[ -n "${begun[build]:-}" && "${outcome[build]}" != 'not run'* ]]; then
    printf -- '- ビルドの途中の層（名前の無いイメージ）は、ほかのビルドのものと見分けられないので消していない\n'
  fi
  printf '\n| 段階 | 結果 |\n|---|---|\n'
  for name in "${phases[@]}"; do printf '| %s | %s |\n' "$name" "${outcome[$name]}"; done
  printf '| IPv6 | not run（この検証は既定の IPv4 構成。IPv6 対応 runner は別途必要） |\n'
}

# $1 はスクリプトの終了コード。呼ぶ前に INT・TERM・HUP を無視にしておく。
# shellcheck disable=SC2317,SC2329 # EXIT trap から間接的に呼び出す。
finish() {
  local rc=$1 cleanup='not run（何も作っていない）' log_rc=0 name summary writer end_mark
  trap - EXIT
  set +e
  if [[ "$first_rc" != 0 ]]; then rc=$first_rc; fi
  if [[ "$rc" != 0 && "${outcome[$phase]}" == running ]]; then
    if [[ "$rc" == 77 ]]; then outcome[$phase]='not run（環境の前提を満たさない）'
    else outcome[$phase]="FAIL（終了コード $rc）"; fi
  fi
  if [[ -n "$root" ]]; then
    # ログを書けなくても、後始末は最後まで行う。
    # 終わりの印には、この実行の乱数を足す。決まった字だけだと、同じ字が podman の出力に在るとき、途中で終わったとみなす。
    end_mark="$LOG_END $nonce"
    exec 3> >(write_log "$results/cleanup.log" "$end_mark")
    writer=$!
    if [[ "$lingering" == 1 ]]; then
      leftovers+=("段のプロセス（終わったと確かめられない）。動いている間は消せないので、名前が $run_id で始まるコンテナ・ネットワーク・イメージと、$root も消していない")
    else
      clean_up >&3 2>&3
      remove_root >&3 2>&3
    fi
    for name in "${leftovers[@]}"; do printf '残った: %s\n' "$name" >&3 || log_rc=1; done
    printf '%s\n' "$end_mark" >&3 || log_rc=1
    exec 3>&-
    log_written "$writer" || log_rc=1
    cleanup=0
    if [[ "${#leftovers[@]}" != 0 || "$log_rc" != 0 ]]; then
      cleanup=1
      if [[ "$rc" == 0 ]]; then rc=1; fi
      show "$results/cleanup.log"
    fi
    if [[ "$log_rc" != 0 ]]; then say "ERROR: 後始末のログを書けません: $results/cleanup.log"; fi
  fi
  summary=$(summary_text "$rc" "$cleanup")
  if ! printf '%s\n' "$summary" > "$results/summary.md"; then
    rm -f -- "$results/summary.md"
    if [[ "$rc" == 0 ]]; then rc=1; summary=$(summary_text "$rc" "$cleanup"); fi
    say "ERROR: サマリを書けません: $results/summary.md"
  fi
  if [[ "$rc" != 0 && -s "$results/script.log" ]]; then show "$results/script.log"; fi
  say "$summary"
  exit "$rc"
}
trap 'rc=$?; trap "" INT TERM HUP; finish "$rc"' EXIT
trap 'on_signal 130' INT
trap 'on_signal 143' TERM
trap 'on_signal 129' HUP

# プロセスグループ $1 に、終わっていないプロセスが在るか。終わったまま回収されていないもの（Z）は数えない
# （コンテナの中では、PID 1 が回収しないことがある）。グループは在るのに、中のプロセスを 1 つも見つけられないか、
# 読めないものが在れば、調べられていないので、在るとみなす（居ないとみなすと、作る側が動く間に消し始める。#444）。
group_alive() {
  local file stat ended=0
  kill -0 -- "-$1" 2>/dev/null || return 1
  for file in /proc/[0-9]*/stat; do
    stat=""
    { IFS= read -r -d '' stat < "$file"; } 2>/dev/null || true
    # 「番号 (名前) 状態 親 グループ …」。名前に空白や括弧が入りうるので、最後の「) 」より後を見る。
    if [[ "${stat##*) }" =~ ^([^\ ])\ [0-9]+\ $1\  ]]; then
      if [[ "${BASH_REMATCH[1]}" != [ZX] ]]; then return 0; fi
      ended=1
    elif [[ -z "$stat" && -e "$file" ]]; then return 0; fi
  done
  if [[ "$ended" == 1 ]]; then return 1; fi
  kill -0 -- "-$1" 2>/dev/null
}

# 段の後、同じプロセスグループに残る子（TERM の後の podman run など）が終わるのを待ち、残れば KILL する。
# 作る側が止まる前に後始末を始めないため。conmon・pasta・aardvark-dns は別のグループなので巻き込まない。
wait_group() {
  local n
  for ((n = 0; n < GROUP_LIMIT * 5; n++)); do
    group_alive "$1" || return 0
    sleep 0.2
  done
  kill -KILL -- "-$1" 2>/dev/null || true
  for ((n = 0; n < 25; n++)); do
    group_alive "$1" || return 0
    sleep 0.2
  done
  lingering=1
}

# 段の表示（PID $1）が、書き終わったログを出し切るのを待つ。残りの時間を使い切ったら、表示をやめる。
wait_viewer() {
  local begin left nap
  tick; begin=$now
  while kill -0 "$1" 2>/dev/null; do
    left=$((display_left - (now - begin)))
    if ((left <= 0)); then break; fi
    if ((left > 10)); then left=10; fi
    printf -v nap '0.%02d' "$left"
    sleep "$nap"
    tick
  done
  if kill -KILL "$1" 2>/dev/null; then display_left=0; fi
  tick; display_left=$((display_left - (now - begin)))
}

run_phase() {
  phase="$1"; shift
  local rc=0 log="$results/$phase.log" viewer="" pid
  stop_if_asked
  outcome[$phase]=running
  say ""
  say "## $phase の検査"
  # ログを開けなければ、段を起動しない（set -e は、`||` を付けて呼ぶ段では効かない）。
  if ! exec 4>> "$log"; then
    note_rc 1
    outcome[$phase]='FAIL（段のログを作れない）'
    return 1
  fi
  timeout --signal=TERM --kill-after=30s "$@" >&4 2>&4 4>&- &
  pid=$!
  begun[$phase]=1
  exec 4>&-
  child=$pid
  # child に入る前に届いた合図の分。
  if [[ "$stopped" != 0 ]]; then kill -TERM "$pid" 2>/dev/null || true; fi
  if ((display_left > 0)); then
    tail -n +1 -s 0.2 -f --pid="$pid" -- "$log" &
    viewer=$!
    disown "$viewer"
  fi
  # 合図で wait だけが先に戻ることがあるので、段が終わるまで待ち直す。
  while :; do
    wait "$pid" && rc=0 || rc=$?
    kill -0 "$pid" 2>/dev/null || break
  done
  child=""
  # 終了コードは、待つ間に届く合図より先に記録する。
  if [[ "$rc" != 0 ]]; then note_rc "$rc"; fi
  # 段が 0 で終わっても、作る側の子が残っていることがある。
  wait_group "$pid"
  # 合図を受けた段は、0 で終わっても、通ったことにしない。残った子を待つ間の合図も入れるので、待った後に見る（#446）。
  if [[ "$rc" == 0 && "$stopped" != 0 ]]; then rc=$stopped; fi
  if [[ "$lingering" == 1 ]]; then
    note_rc 1
    outcome[$phase]='FAIL（段のプロセスが残った）'
  elif [[ "$rc" == 0 ]]; then outcome[$phase]=PASS
  elif [[ "$rc" == 77 ]]; then outcome[$phase]='not run（環境の前提を満たさない）'
  else outcome[$phase]="FAIL（終了コード $rc）"; fi
  if [[ -n "$viewer" ]]; then wait_viewer "$viewer"; fi
  if [[ "$lingering" == 1 ]]; then exit "$first_rc"; fi
  stop_if_asked
  return "$rc"
}

outcome[environment]=running
environment_rc=0
(
  # exit の際に親の EXIT trap をリダイレクト内で動かさない。
  trap - EXIT
  printf '対象 commit: %s\n' "$(git -C "$SCRIPT_DIR" rev-parse HEAD)"
  git -C "$SCRIPT_DIR" status --short
  uname -srmo
  id
  for command in podman python3 curl jq timeout; do
    command -v "$command" || { echo "not run: 必要なコマンド $command がありません"; exit 77; }
  done
  timeout --kill-after=5s 30s "${clean_env[@]}" podman info || exit 77
  timeout --kill-after=5s 10s "${clean_env[@]}" podman compose version || exit 77
  # 実マウント検査に必要な --in-pod は podman-compose のオプション。
  capture timeout --kill-after=5s 10s "${clean_env[@]}" "${PODMAN_COMPOSE_PROVIDER:-podman-compose}" --help || exit 77
  grep -q -- --in-pod "$answer_file" || { echo 'not run: provider に --in-pod がありません'; exit 77; }
  { capture timeout --kill-after=5s 10s "${clean_env[@]}" podman info --format '{{.Host.Security.Rootless}}' \
    && read_answer && [[ "$answer" == true ]]; } || { echo 'not run: rootless Podman が必要です'; exit 77; }
) > "$results/environment.log" 2>&1 || environment_rc=$?
if [[ "$environment_rc" != 0 ]]; then note_rc "$environment_rc"; fi
if [[ "$environment_rc" == 0 && "$stopped" == 0 ]]; then
  allow 60
  if ! check_names 2>> "$results/environment.log"; then
    environment_rc=1
    note_rc 1
    {
      printf '使えない: %s\n' "${busy[@]}"
      echo 'ERROR: この実行が使う名前が既に在るか、空いていることを確かめられません。何も作らず、何も消さずに止まります。'
    } >> "$results/environment.log"
  fi
fi
show "$results/environment.log"
stop_if_asked
if [[ "$environment_rc" != 0 ]]; then exit "$environment_rc"; fi
outcome[environment]=PASS

# 名前を先に決め、作れたと分かってから、消してよいものに入れる。
candidate="/tmp/claude-runtime.$nonce"
mkdir -m 700 -- "$candidate"
root=$candidate
rm -f -- "$answer_file"
answer_file="$root/answer"
# 中の段のログの置き場。先に在れば（リンクでも）失敗する。
details="$results/details-$nonce"
mkdir -- "$details"
mkdir -p "$root/config/.claude" "$root/project" "$root/probe/bin" "$root/build-tmp" "$root/mount-tmp"
for directory in hooks skills plugins commands agents workflows rules output-styles dev-mods .git projects; do
  mkdir -p "$root/config/.claude/$directory"
done
for file in settings.json CLAUDE.md statusline.sh; do : > "$root/config/.claude/$file"; done
echo '{}' > "$root/config/.claude.json"
# .claude.json の重ねマウント先（#241。launcher の prepare_claude_json_mountpoint() の代わり）
: > "$root/config/.claude/.claude.json"
cp "$SCRIPT_DIR/tests/runtime-probe.py" "$root/probe/bin/claude"
chmod 755 "$root/probe/bin/claude"
clean_env+=("CLAUDE_CONFIG_DIR=$root/config" "CONTEXT=$root/project"
  "C3C_DIR=$SCRIPT_DIR" "BUILD_CONTEXT_DIR=$root"
  "TEST_IMAGE=$image" "TEST_LOG_DIR=$details" "TEST_RUNTIME_USERNS=1")

if [[ "$build" == 1 ]]; then
  run_phase build 25m "${clean_env[@]}" "TMPDIR=$root/build-tmp" bash "$SCRIPT_DIR/test-build.sh" --build-only
fi
# 使うイメージの ID を控え、後の段には名前でなく ID を渡す（途中で名前が付け替えられても、同じものを試す）。
stop_if_asked
phase=build
if [[ "$build" == 0 ]]; then outcome[build]=running; fi
allow "$PODMAN_LIMIT"
if ! read_image_id; then
  note_rc 1
  outcome[build]='FAIL（イメージの ID を読めない）'
  echo "ERROR: イメージが無いか、ID を読めません: $image" >&2
  exit 1
fi
if [[ "$build" == 0 ]]; then outcome[build]='not run（--image で既存イメージを指定）'; fi
run_phase mounts 5m "${clean_env[@]}" "TMPDIR=$root/mount-tmp" "TEST_IMAGE=$image_id" "TEST_COMPOSE_PROJECT=$mount_project" \
  bash "$SCRIPT_DIR/test-build.sh" --config-ro-only

# UID の対応付け・image・検査用マウントを追加し、製品の ENTRYPOINT・CMD・cap_add は維持。
# Claude のバイナリ自体は --build-only で確認済み。ここでは対話・API 課金を発生させない。
python3 - "$image_id" "$root" <<'PYTHON'
import json
from pathlib import Path
import sys
image, root = sys.argv[1:]
config = {"services": {"claude-auth-workspace": {
    "image": image,
    "environment": {"PATH": "/runtime-probe/bin:/home/node/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"},
    "volumes": [f"{root}/probe:/runtime-probe:ro"],
}}}
Path(root, "compose.runtime.json").write_text(json.dumps(config))
PYTHON
# .env は環境変数より優先され、compose が作る名前を変えうるので、読ませない（後始末は、決まった名前を見る。#442）。
compose=("${clean_env[@]}" podman compose -f "$SCRIPT_DIR/compose.yml" -f "$SCRIPT_DIR/tests/compose.runtime-userns.yml"
  -f "$root/compose.runtime.json" -p "$run_id" --in-pod false --env-file /dev/null)
run_phase control-before 2m "${compose[@]}" run --rm -T --name "$run_id-control-before" \
  claude-auth-workspace python3 /runtime-probe/bin/claude --control-before
protected_rc=0
run_phase protected 5m "${compose[@]}" run --rm -T --name "$run_id-protected" claude-auth-workspace || protected_rc=$?
# entrypoint が検査プログラムを実行せず 0 で終わる回帰も成功にしない。
if [[ "$protected_rc" == 0 ]] && ! grep -qx 'RUNTIME_PROBE_OK' "$results/protected.log"; then
  note_rc 1
  outcome[protected]='FAIL（検査プログラムの完了印なし）'
  echo 'ERROR: entrypoint から検査プログラムの完了まで到達していません' >> "$results/protected.log"
  say 'ERROR: entrypoint から検査プログラムの完了まで到達していません'
fi
# 保護検査の失敗時も対照を記録する。最初の失敗の終了コードは維持する。
run_phase control-after 2m "${compose[@]}" run --rm -T --name "$run_id-control-after" \
  claude-auth-workspace python3 /runtime-probe/bin/claude --control-after || true
stop_if_asked
exit "$first_rc"
