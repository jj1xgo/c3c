#!/bin/bash
# コンテナイメージのビルド・動作確認スクリプト
# 結果は .claude/test-results/YYYY-MM-DD_HHMMSS.log に保存される
# --clean オプションでこの checkout のテスト用イメージを削除（ほかの checkout のものには触れない。#346）
# --build-only は実ビルドと CLI 起動、--config-ro-only は既存イメージのマウント保護を検査。

# 親から BASHOPTS で受け継ぐと、[[ ]] と case が大小を区別せず、違う印や ID を同じとみなす（#455）。
shopt -u nocasematch

# 引数の sha256 の 64 桁を 1 行で出す。求まらなければ何も出さず rc 1。
test_full_hash() {
  local LC_ALL=C hash
  hash=$(printf '%s' "$1" | sha256sum) || return 1
  hash=${hash%% *}
  [[ "$hash" =~ ^[0-9a-f]{64}$ ]] || return 1
  printf '%s\n' "$hash"
}

# この checkout の実体のパス。名前と印をここから作るので、別の checkout を取り違えないよう、この本体の実体
# （本体そのものへの symlink も解く）の親にする。末尾の改行をコマンド置換で落とさないよう、x を付けて受ける。
# 実体が求まらないとき（パイプから読ませたときなど）と、パスに改行があるときは止まる（#346）。
script_path=$(readlink -fn -- "$0" && printf x) || script_path=""
script_path=${script_path%x}
if [[ "$script_path" != /* || ! -f "$script_path" ]]; then
  echo "ERROR: test-build.sh の実体のパスを求められません。checkout の test-build.sh を直接実行してください。" >&2
  exit 1
fi
CHECKOUT_DIR=${script_path%/*}
CHECKOUT_DIR=${CHECKOUT_DIR:-/}
if [[ "$CHECKOUT_DIR" == *$'\n'* ]]; then
  echo "ERROR: checkout の実体のパスに改行があります。" >&2
  exit 1
fi
if ! CHECKOUT_HASH=$(test_full_hash "$CHECKOUT_DIR"); then
  echo "ERROR: checkout の実体のパスの sha256 を求められません。" >&2
  exit 1
fi
SCRIPT_DIR=$CHECKOUT_DIR

# テスト用イメージの名前と印（#346）。同じホストの別の checkout（worktree を含む）と、同時でも順番でも
# 取り違えないように、checkout ごとに分ける。作った checkout の判定には、ハッシュの印だけを使う（パスは表示用。
# podman の --label の値は $ などが解釈されうるため）。
IMAGE="${TEST_IMAGE:-localhost/claude-test-${CHECKOUT_HASH:0:16}}"
TEST_BUILD_LABEL=(--label "io.c3c.test-checkout=${CHECKOUT_HASH}" --label "io.c3c.test-checkout-path=${CHECKOUT_DIR}")
# 全体実行の後半で作るイメージの名前は、どれも "${LATER_IMAGE}-<語>"。checkout の 16 桁を挟み、別の checkout が
# TEST_IMAGE で指定した名前と重ならないようにする（後半の段は、この名前を上書きして消す。#356）。
LATER_IMAGE="${IMAGE}-${CHECKOUT_HASH:0:16}"
TEST_IMAGE_SUFFIXES=(override neg1 neg2 pos1 aptneg1 aptneg2 aptneg3 aptpos1 codex-optout npmless node-pin)

LOG_DIR="${TEST_LOG_DIR:-${SCRIPT_DIR}/.claude/test-results}"
LOG_FILE="${LOG_DIR}/$(date +%Y-%m-%d_%H%M%S).log"
PASS=0
FAIL=0

# イメージの印（作った checkout のハッシュ）を出す。印が無ければ空行。inspect の失敗は rc 1。答えが、空行か、64 桁の
# 小文字の 16 進数の、改行で終わるちょうど 1 行でないとき（余計な空行、NUL、CR、0 バイトなど）も rc 1。$(…) に
# 任せると、余計な空行と NUL が黙って消え、おかしな答えを、正しい印か「印なし」と読む。形を見ないと、壊れた印を、
# ほかの checkout の印と読む（#453）。
image_mark() {
  local mark
  mark=$(set -o pipefail
    podman image inspect --format '{{index .Labels "io.c3c.test-checkout"}}' "$1" | tr '\000' '!' && printf x) || return 1
  [[ "$mark" == *$'\n'x ]] || return 1
  mark=${mark%$'\n'x}
  [[ "$mark" =~ ^([0-9a-f]{64})?$ ]] || return 1
  printf '%s\n' "$mark"
}

# これから上書き・利用する名前が、ほかの checkout のイメージを指していないかを見る。build（--build-only）は
# テストイメージの名前だけを見る。full（全体実行）は後半の名前も見て、印の無いものも断る（後半の段は上書きして
# 消すが、利用者が TEST_IMAGE で指定した名前ではないため。#353）。use（読むだけ）は、TEST_IMAGE で指定した
# ときに限り、ほかの checkout のイメージも認める。
guard_test_image() {
  local mode="$1" name names suffix mark rc
  names=("$IMAGE")
  if [[ "$mode" == full ]]; then
    for suffix in "${TEST_IMAGE_SUFFIXES[@]}"; do names+=("${LATER_IMAGE}-${suffix}"); done
  fi
  for name in "${names[@]}"; do
    podman image exists "$name" && rc=0 || rc=$?
    [[ "$rc" -ne 1 ]] || continue
    if [[ "$rc" -ne 0 ]]; then
      echo "ERROR: イメージ $name があるかを確かめられません（podman image exists の終了コード ${rc}）。" >&2
      return 1
    fi
    if ! mark=$(image_mark "$name"); then
      echo "ERROR: イメージ $name の印を読めません。" >&2
      return 1
    fi
    if [ "$mark" = "$CHECKOUT_HASH" ]; then continue; fi
    if [ -z "$mark" ]; then
      if [ "$name" = "$IMAGE" ]; then continue; fi
      echo "ERROR: イメージ $name が既にあり、test-build.sh が作った印がありません。途中で上書きして消す名前なので始めません。要るものなら TEST_IMAGE を変えてください。要らないものなら、今と同じ podman の環境（接続先と置き場の設定）で打ち、同じか分からなければ、打たないでください: podman rmi $name" >&2
      return 1
    fi
    if [[ "$mode" == use && -n "${TEST_IMAGE:-}" ]]; then continue; fi
    echo "ERROR: イメージ $name はほかの checkout の test-build.sh が作ったものです。上書きも利用もしません。" >&2
    return 1
  done
}

# 印を読み直し、$2（前に見た値）のままのときだけ $1 を消す。印を読めないか、変わっていれば rc 2、消せなければ rc 1。
remove_test_image() {
  local mark
  if ! mark=$(image_mark "$1"); then
    echo "ERROR: イメージ $1 の印を読めないので消しません。" >&2
    return 2
  fi
  if [ "$mark" != "$2" ]; then
    echo "ERROR: イメージ $1 の印が途中で変わったので消しません。" >&2
    return 2
  fi
  podman rmi "$1" || return 1
}

# $1 のイメージがもう無いなら rc 0。あるか、確かめられなければ rc 1。
image_gone() {
  local rc
  podman image exists "$1" && rc=0 || rc=$?
  [[ "$rc" -eq 1 ]]
}

# --clean の本体（#346）。消すのは、今のテストイメージの名前のもの（印が無いか、この checkout のもの）と、
# この checkout の印が付いたものだけ。checkout がもう無いものは、消すコマンドを表示するだけにする。
# 失敗は podman の標準エラーをそのまま見せ、続けられる分は続けて、最後に rc 1 を返す。一覧を取った後に
# 無くなったもの（並走する別の checkout が消したものなど）は、失敗にせず飛ばす。今のテストイメージの印を読めないか、
# 途中で変わったときは、続けずに終わる（同じイメージを、下の一覧の側で消さないため。#443）。
clean_test_images() {
  local status=0 removed=0 orphans=0 rc mark listed id path path_hash tag names
  local -a ids tags
  local -A seen=()
  echo "テストイメージを削除します: ${IMAGE}"
  podman image exists "$IMAGE" && rc=0 || rc=$?
  if [[ "$rc" -eq 0 ]]; then
    if ! mark=$(image_mark "$IMAGE"); then
      echo "ERROR: イメージ $IMAGE の印を読めないので消しません。" >&2
      return 1
    elif [ -n "$mark" ] && [ "$mark" != "$CHECKOUT_HASH" ]; then
      echo "ERROR: イメージ $IMAGE はほかの checkout のイメージです。消しません。" >&2
      status=1
    else
      remove_test_image "$IMAGE" "$mark" && rc=0 || rc=$?
      case "$rc" in
        0) removed=1 ;;
        2) return 1 ;;
        *) status=1 ;;
      esac
    fi
  elif [[ "$rc" -ne 1 ]]; then
    echo "ERROR: イメージ $IMAGE があるかを確かめられません（podman image exists の終了コード ${rc}）。" >&2
    status=1
  fi

  if ! listed=$(podman images -q --no-trunc --filter label=io.c3c.test-checkout); then
    echo "ERROR: テスト用イメージの一覧を取れません。" >&2
    return 1
  fi
  mapfile -t ids <<<"$listed"
  for id in "${ids[@]}"; do
    id=${id#sha256:}
    if [[ -z "$id" || -n "${seen[$id]:-}" ]]; then continue; fi
    seen[$id]=1
    if ! mark=$(image_mark "$id") \
      || ! names=$(podman image inspect --format '{{range .RepoTags}}{{println .}}{{end}}' "$id"); then
      if image_gone "$id"; then
        echo "イメージ ${id:0:12} は途中で無くなったので飛ばします。"
        continue
      fi
      echo "ERROR: イメージ ${id:0:12} の印か名前を読めません。" >&2
      status=1
      continue
    fi
    tags=()
    while IFS= read -r tag; do
      [[ -z "$tag" ]] || tags+=("$tag")
    done <<<"$names"
    if [ "$mark" = "$CHECKOUT_HASH" ]; then
      [[ "${#tags[@]}" -gt 0 ]] || tags=("$id")
      for tag in "${tags[@]}"; do
        remove_test_image "$tag" "$mark" && rc=0 || rc=$?
        if [[ "$rc" -eq 0 ]]; then removed=1; else status=1; fi
        # 印を読めないか、変わったイメージは、ほかの名前も消さない（#443）。
        if [[ "$rc" -eq 2 ]]; then break; fi
      done
      continue
    fi
    # ほかの checkout のもの。パスが印と合い、そのディレクトリがもう無いときだけ知らせる。
    if ! path=$(podman image inspect --format '{{index .Labels "io.c3c.test-checkout-path"}}' "$id"); then
      if image_gone "$id"; then
        echo "イメージ ${id:0:12} は途中で無くなったので飛ばします。"
        continue
      fi
      echo "ERROR: イメージ ${id:0:12} のパスの印を読めません。" >&2
      status=1
      continue
    fi
    if ! path_hash=$(test_full_hash "$path"); then
      echo "ERROR: イメージ ${id:0:12} のパスの印の sha256 を求められません。" >&2
      status=1
      continue
    fi
    if [ "$path_hash" != "$mark" ] || [ -d "$path" ]; then continue; fi
    if [[ "$orphans" -eq 0 ]]; then
      echo "checkout がもう無いテスト用イメージ（消していません）。要らなければ、次で消せます。今と同じ podman の環境（接続先と置き場の設定）で打ち、同じか分からなければ、打たないでください:"
      orphans=1
    fi
    [[ "${#tags[@]}" -gt 0 ]] || tags=("${id:0:12}")
    printf '  %q\n' "$path"
    echo "    podman rmi ${tags[*]}"
  done

  if [[ "$removed" -eq 0 && "$status" -eq 0 ]]; then
    echo "イメージがないのでスキップします。"
  fi
  return "$status"
}

if [[ "${1:-}" == "--clean" ]]; then
  clean_test_images
  exit $?
fi

mkdir -p "$LOG_DIR"

log() {
  echo "$@" | tee -a "$LOG_FILE"
}

# unittest の検査は -v で呼び、skip になった試験の名前と理由を検査の行の下に端末にも出す
# （ログは CI が失敗したときしか出さないので、成功した run でも skip と理由が見えるように。#323）。
# 拾うのは unittest の結果の形（試験の識別子で始まる行）だけ。試験の出力が混じって拾えなかった
# skip は、分かる範囲で、集計の skipped=N との件数の差か、集計の行を読めない旨の行で知らせる。
# 出力の文字から拾うので、取りこぼしや取り違えはありうる（試験自身が結果や集計の行と同じ形の文を
# 出すとき、docstring の 1 行目がその形のときなど）。「skip:」の行が無いことは、skip が無かった
# ことの保証にはならない（README と同じ。#323）。
# run-unittest-parallel.py（#384）も unittest と見る（最後の行は unittest と同じ形の集計）。
check() {
  local desc="$1"; shift
  local output status
  local arg prev="" is_unittest=0
  for arg in "$@"; do
    if [ "$prev" = "-m" ] && [ "$arg" = "unittest" ]; then
      is_unittest=1
    fi
    if [ "${arg##*/}" = "run-unittest-parallel.py" ]; then
      is_unittest=1
    fi
    prev="$arg"
  done
  output=$("$@" 2>&1) && status=0 || status=$?
  if [ "$status" -eq 0 ]; then
    printf "  %-52s[PASS]\n" "$desc" | tee -a "$LOG_FILE"
    PASS=$((PASS + 1))
  else
    printf "  %-52s[FAIL]\n" "$desc" | tee -a "$LOG_FILE"
    FAIL=$((FAIL + 1))
  fi
  printf "%s\n" "$output" | awk -v is_unittest="$is_unittest" '
    BEGIN {
      id = "^[A-Za-z_][A-Za-z0-9_]* \\([A-Za-z0-9_.]+\\)( \\(.*\\))?"
      # 理由は repr で出るので、\047 を含む理由は二重引用符で囲まれる
      skipped = " \\.\\.\\. skipped (\047.*\047|\".*\")$"
    }
    {
      line = $0
      gsub(/\033\[[0-9;]*m/, "", line)
      sub(/^[ \t]+/, "", line)
      if (line ~ (id skipped)) {
        found[++n] = line
        count++
      } else if (line ~ skipped && previous ~ (id "$")) {
        found[++n] = previous
        found[++n] = line
        count++
      }
      if (line ~ /^(OK|FAILED)( \(.*\))?$/) {
        summary = line
      }
      previous = line
    }
    END {
      if (!is_unittest) exit
      for (i = 1; i <= n; i++) print "    skip: " found[i]
      if (summary == "") {
        print "    skip: unittest の集計の行を読めない（skip の有無は全文のログで見る）"
        exit
      }
      expected = 0
      if (match(summary, /skipped=[0-9]+/)) expected = substr(summary, RSTART + 8, RLENGTH - 8) + 0
      if (expected != count + 0) print "    skip: unittest の集計では " expected " 件の skip、拾えたのは " count + 0 " 件（全文はログ）"
    }
  ' | tee -a "$LOG_FILE"
  printf "%s\n" "$output" >> "$LOG_FILE"
}

# 結果の 3 行を出して FAIL 件数で終了コードを決める。サブモードと全体実行の両方から呼ぶ
# （#65: 全体実行だけ FAIL があっても 0 で終わっていた）。
finish_by_result() {
  log "========================================"
  log "  結果: PASS=${PASS}  FAIL=${FAIL}"
  log "========================================"
  if [ "$FAIL" -eq 0 ]; then
    exit 0
  fi
  exit 1
}

# --- 層1: validate-build-input.sh のベクタ表・契約異常系テスト（#34） ---
# ハーネス本体は1箇所にだけ書き、--validator-only と通常実行の両方から呼ぶ
# （複製すると中核設計2で排除したドリフトを検査側に再導入する）。
# 関数定義は早期ディスパッチより前に置く — bash は関数定義文を実行して初めて
# 関数を登録するため、定義をこれより後ろに置くと呼び出しが command not found に
# なり、しかも rc=0 で終わる（第7版の独立検証で実測確認済み）。
#
# ベクタ表フォーマット: kind|class|input|expected
#   class: accept(rc0、outfile が expected と完全一致) /
#          exclude(rc0、outfile が空) / reject(rc1、outfile が番兵のまま不変)
#   input/expected は printf '%b' で展開するエスケープ表記
#   （\t \r \n \000 \357\273\277=BOM \343\200\200=U+3000）を含みうる。
#   件数: packages 34（有効9・除外7・無効18）／requirements 35（有効11・除外4・無効20）
#   ／apt-sources 19（有効4・除外2・無効13。#273）／総計88／reject 51（下の表の1行＝1ベクタ）。
VBI_VECTORS=(
  # packages 有効(9)
  'packages|accept|htop\n|htop\n'
  'packages|accept|python3-pip\n|python3-pip\n'
  'packages|accept|libc6\n|libc6\n'
  'packages|accept|ab\n|ab\n'
  'packages|accept|g++\n|g++\n'
  'packages|accept|htop \n|htop\n'
  'packages|accept|htop\t\n|htop\n'
  'packages|accept|htop\r\n|htop\n'
  'packages|accept|htop|htop'
  # packages 除外(7)
  'packages|exclude|# comment\n|'
  'packages|exclude|  # foo\n|'
  'packages|exclude|\t# foo\n|'
  'packages|exclude|\n|'
  'packages|exclude|\r\n|'
  'packages|exclude| \r\n|'
  'packages|exclude|\t\r\n|'
  # packages 無効(18・reject)
  'packages|reject|-o\n|'
  'packages|reject|htop -o Foo=bar\n|'
  'packages|reject|htop --reinstall\n|'
  'packages|reject|Htop\n|'
  'packages|reject|../etc\n|'
  'packages|reject|htop=1.2\n|'
  'packages|reject|htop # note\n|'
  'packages|reject|tini-\n|'
  'packages|reject|sudo-\n|'
  'packages|reject|htop.\n|'
  'packages|reject|r\n|'
  'packages|reject|lib_a\n|'
  'packages|reject|htop:amd64\n|'
  'packages|reject|\343\200\200htop\n|'
  'packages|reject|\357\273\277htop\n|'
  'packages|reject|ht\rop\n|'
  'packages|reject|htop\r\r\n|'
  'packages|reject|ht\000op\n|'
  # requirements 有効(11)
  'requirements|accept|requests\n|requests\n'
  'requirements|accept|requests[socks]>=2.0,<3\n|requests[socks]>=2.0,<3\n'
  'requirements|accept|ruff==0.4.*\n|ruff==0.4.*\n'
  'requirements|accept|pkg===1.0\n|pkg===1.0\n'
  'requirements|accept|r\n|r\n'
  'requirements|accept|requests  # comment\n|requests\n'
  'requirements|accept|requests#garbage\n|requests\n'
  'requirements|accept|requests\r\n|requests\n'
  'requirements|accept|requests\r#comment\n|requests\n'
  'requirements|accept|pkg==1.0\r#x\n|pkg==1.0\n'
  'requirements|accept|requests|requests'
  # requirements 除外(4)
  'requirements|exclude|# comment\n|'
  'requirements|exclude|  # foo\n|'
  'requirements|exclude|\n|'
  'requirements|exclude|\r\n|'
  # requirements 無効(20・reject)
  'requirements|reject|requests\r\r\n|'
  'requirements|reject|req\ruests\n|'
  'requirements|reject|\rrequests\n|'
  'requirements|reject|\357\273\277requests\n|'
  'requirements|reject|req\000uests\n|'
  'requirements|reject|-e git+https://example.com/x.git#egg=x\n|'
  'requirements|reject|--index-url https://example.com/simple\n|'
  'requirements|reject|git+https://example.com/x.git#egg=x\n|'
  'requirements|reject|pkg @ https://example.com/x.whl\n|'
  'requirements|reject|./local\n|'
  'requirements|reject|-r other.txt\n|'
  'requirements|reject|pkg; python_version<"3.9"\n|'
  'requirements|reject|pkg --config-settings x==y\n|'
  'requirements|reject|pkg --global-option x==y\n|'
  'requirements|reject|pkg\t--config-settings\tx==y\n|'
  'requirements|reject|pkg ~= 1.4\n|'
  'requirements|reject|pkg[,a]\n|'
  'requirements|reject|pkg[a,]\n|'
  'requirements|reject|pkg[a,,b]\n|'
  'requirements|reject|pkg[]\n|'
  # apt-sources 有効(4)（#273）。指紋は Mozilla・Google の主鍵（2026-11-15 に取得）の形だけを使う
  'apt-sources|accept|mozilla https://packages.mozilla.org/apt/repo-signing-key.gpg 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 https://packages.mozilla.org/apt mozilla main\n|mozilla https://packages.mozilla.org/apt/repo-signing-key.gpg 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 https://packages.mozilla.org/apt mozilla main\n'
  # 空白の正規化（タブ・連続する空白）と行末の CR、指紋 2 つ、component 2 つ
  'apt-sources|accept|a\thttps://k.example/key.asc  EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796,35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3   https://r.example/deb/ stable main contrib\r\n|a https://k.example/key.asc EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796,35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 https://r.example/deb/ stable main contrib\n'
  # 末尾に改行の無い入力も、出力は改行で終える（packages の契約とは違う）
  'apt-sources|accept|a https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable main|a https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable main\n'
  # URL のポート
  'apt-sources|accept|b https://k.example:8443/k.asc EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example:8443/deb stable main\n|b https://k.example:8443/k.asc EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example:8443/deb stable main\n'
  # apt-sources 除外(2)
  'apt-sources|exclude|# comment\n|'
  'apt-sources|exclude|\n|'
  # apt-sources 無効(13・reject): 鍵の URL が http
  'apt-sources|reject|x http://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable main\n|'
  # URI が http
  'apt-sources|reject|x https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 http://r.example stable main\n|'
  # 小文字の指紋
  'apt-sources|reject|x https://k.example/key eb4c1bfd4f042f6dddccec917721f63bd38b4796 https://r.example stable main\n|'
  # 空の指紋（末尾のカンマ）
  'apt-sources|reject|x https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796, https://r.example stable main\n|'
  # component が無い
  'apt-sources|reject|x https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable\n|'
  # apt のオプションを書く欄は無い
  'apt-sources|reject|x [trusted=yes] https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable main\n|'
  # 名前の大文字
  'apt-sources|reject|X https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable main\n|'
  # 名前のパス
  'apt-sources|reject|../x https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable main\n|'
  # URL の問い合わせ
  'apt-sources|reject|x https://k.example/key?a=b EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable main\n|'
  # 先頭が - の suite
  'apt-sources|reject|x https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example -stable main\n|'
  # 行内のコメント
  'apt-sources|reject|x https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable main # note\n|'
  # 名前の重複
  'apt-sources|reject|x https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example stable main\nx https://k.example/key 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 https://s.example stable main\n|'
  # NUL
  'apt-sources|reject|x https://k.example/key EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 https://r.example st\000able main\n|'
)

# 層1本体: ベクタ表全88件＋件数アサーション5件を実行する。
run_validator_layer1() {
  local vbi="${SCRIPT_DIR}/validate-build-input.sh"
  local t infile outfile expfile
  t=$(mktemp -d) || { log "  [FAIL] layer1: mktemp -d failed"; FAIL=$((FAIL + 1)); return; }
  infile="$t/in"; outfile="$t/out"; expfile="$t/expected"

  local entry kind class input expected actual_rc
  local pkg_count=0 req_count=0 apt_count=0 reject_count=0 total_count=0

  for entry in "${VBI_VECTORS[@]}"; do
    IFS='|' read -r kind class input expected <<< "$entry"
    total_count=$((total_count + 1))
    [ "$kind" = "packages" ] && pkg_count=$((pkg_count + 1))
    [ "$kind" = "requirements" ] && req_count=$((req_count + 1))
    [ "$kind" = "apt-sources" ] && apt_count=$((apt_count + 1))
    [ "$class" = "reject" ] && reject_count=$((reject_count + 1))

    printf 'SENTINEL' > "$outfile"
    printf '%b' "$input" > "$infile"
    actual_rc=0
    LC_ALL=C sh "$vbi" "$kind" "$infile" "$outfile" >/dev/null 2>&1 || actual_rc=$?

    case "$class" in
      accept)
        printf '%b' "$expected" > "$expfile"
        if [ "$actual_rc" -eq 0 ] && cmp -s "$expfile" "$outfile"; then
          PASS=$((PASS + 1))
        else
          FAIL=$((FAIL + 1))
          log "  [FAIL] layer1 accept kind=$kind input=[$input] rc=$actual_rc"
        fi
        ;;
      exclude)
        if [ "$actual_rc" -eq 0 ] && [ ! -s "$outfile" ]; then
          PASS=$((PASS + 1))
        else
          FAIL=$((FAIL + 1))
          log "  [FAIL] layer1 exclude kind=$kind input=[$input] rc=$actual_rc"
        fi
        ;;
      reject)
        printf 'SENTINEL' > "$expfile"
        if [ "$actual_rc" -eq 1 ] && cmp -s "$expfile" "$outfile"; then
          PASS=$((PASS + 1))
        else
          FAIL=$((FAIL + 1))
          log "  [FAIL] layer1 reject kind=$kind input=[$input] rc=$actual_rc"
        fi
        ;;
    esac
  done

  # 件数アサーション5件（抽出漏れ・区切り記号依存を機械的に検出する。数は
  # 上の VBI_VECTORS の表の件数）。
  if [ "$pkg_count" -eq 34 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer1 packages件数=$pkg_count (期待34)"; fi
  if [ "$req_count" -eq 35 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer1 requirements件数=$req_count (期待35)"; fi
  if [ "$apt_count" -eq 19 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer1 apt-sources件数=$apt_count (期待19)"; fi
  if [ "$total_count" -eq 88 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer1 総数=$total_count (期待88)"; fi
  if [ "$reject_count" -eq 51 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer1 reject件数=$reject_count (期待51)"; fi

  rm -rf "$t"
}

# 終了コード契約の異常系・outfile 保全ケース（E1〜E8・P1。VBI_VECTORS の4つ組では
# 踏めないケース。1行＝1ケース＝PASS 1件）。
run_validator_contract() {
  local vbi="${SCRIPT_DIR}/validate-build-input.sh"
  local t infile outfile expfile actual_rc
  t=$(mktemp -d) || { log "  [FAIL] contract: mktemp -d failed"; FAIL=$((FAIL + 1)); return; }
  infile="$t/in"; outfile="$t/out"; expfile="$t/expected"

  # E1: 未知の kind → rc2・既存 outfile の番兵不変
  printf 'SENTINEL' > "$outfile"
  printf 'htop\n' > "$infile"
  actual_rc=0
  sh "$vbi" domains "$infile" "$outfile" >/dev/null 2>&1 || actual_rc=$?
  printf 'SENTINEL' > "$expfile"
  if [ "$actual_rc" -eq 2 ] && cmp -s "$expfile" "$outfile"; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] contract E1 rc=$actual_rc"; fi

  # E2: 引数不足 → rc2（outfile 引数が無いため状態確認は適用しない）
  actual_rc=0
  sh "$vbi" packages >/dev/null 2>&1 || actual_rc=$?
  if [ "$actual_rc" -eq 2 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] contract E2 rc=$actual_rc"; fi

  # E3: 引数過多 → rc2・既存 outfile の番兵不変（E2 と違い有効な outfile が実在する）
  printf 'SENTINEL' > "$outfile"
  printf 'htop\n' > "$infile"
  actual_rc=0
  sh "$vbi" packages "$infile" "$outfile" extra >/dev/null 2>&1 || actual_rc=$?
  printf 'SENTINEL' > "$expfile"
  if [ "$actual_rc" -eq 2 ] && cmp -s "$expfile" "$outfile"; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] contract E3 rc=$actual_rc"; fi

  # E4: infile が存在しない → rc2・番兵不変
  printf 'SENTINEL' > "$outfile"
  rm -f "$t/nonexistent"
  actual_rc=0
  sh "$vbi" packages "$t/nonexistent" "$outfile" >/dev/null 2>&1 || actual_rc=$?
  printf 'SENTINEL' > "$expfile"
  if [ "$actual_rc" -eq 2 ] && cmp -s "$expfile" "$outfile"; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] contract E4 rc=$actual_rc"; fi

  # E5: infile が読めない（chmod 000）→ rc2・番兵不変
  printf 'SENTINEL' > "$outfile"
  printf 'htop\n' > "$infile"
  chmod 000 "$infile"
  actual_rc=0
  sh "$vbi" packages "$infile" "$outfile" >/dev/null 2>&1 || actual_rc=$?
  chmod 644 "$infile"
  printf 'SENTINEL' > "$expfile"
  if [ "$actual_rc" -eq 2 ] && cmp -s "$expfile" "$outfile"; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] contract E5 rc=$actual_rc"; fi

  # E6: infile と outfile が同一パス → rc2・infile 不変（in-place 置換なし）
  printf 'htop \n' > "$t/same"
  actual_rc=0
  sh "$vbi" packages "$t/same" "$t/same" >/dev/null 2>&1 || actual_rc=$?
  printf 'htop \n' > "$expfile"
  if [ "$actual_rc" -eq 2 ] && cmp -s "$expfile" "$t/same"; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] contract E6 rc=$actual_rc"; fi

  # E7: outfile のディレクトリへ一時ファイルを作れない → rc2（outfile は未作成）
  printf 'htop\n' > "$infile"
  actual_rc=0
  sh "$vbi" packages "$infile" "/nonexistent-dir-vbi-e7/packages.norm" >/dev/null 2>&1 || actual_rc=$?
  if [ "$actual_rc" -eq 2 ] && [ ! -e "/nonexistent-dir-vbi-e7/packages.norm" ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] contract E7 rc=$actual_rc"; fi

  # E8: 作業用一時ディレクトリを作れない（TMPDIR 経由で誘発）→ rc2・番兵不変
  printf 'SENTINEL' > "$outfile"
  printf 'htop\n' > "$infile"
  actual_rc=0
  TMPDIR="/nonexistent-tmpdir-vbi-e8" sh "$vbi" packages "$infile" "$outfile" >/dev/null 2>&1 || actual_rc=$?
  printf 'SENTINEL' > "$expfile"
  if [ "$actual_rc" -eq 2 ] && cmp -s "$expfile" "$outfile"; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] contract E8 rc=$actual_rc"; fi

  # P1: outfile がシンボリックリンク＋正当な入力 → rc0・リンク先ファイルが不変
  # （置き換わるのはリンクの名前だけ。mv -f の帰結として意図した挙動）
  printf 'TARGET-ORIGINAL' > "$t/target.dat"
  ln -sf "$t/target.dat" "$t/link.norm"
  printf 'htop\n' > "$infile"
  actual_rc=0
  sh "$vbi" packages "$infile" "$t/link.norm" >/dev/null 2>&1 || actual_rc=$?
  printf 'TARGET-ORIGINAL' > "$expfile"
  if [ "$actual_rc" -eq 0 ] && cmp -s "$expfile" "$t/target.dat"; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] contract P1 rc=$actual_rc"; fi

  rm -rf "$t"
}

# 層2: 配線の回帰条件（Dockerfile.claude が validate-build-input.sh を正しく
# 使っているか。「スクリプトが正しい」ことと「Dockerfile がそれを使っている」こと
# は別、#34）。
# アンカー規則（実測に基づく設計判断。実装コメントとして残す）:
#   - apt-get install・packages.txt を単独のアンカーにしない
#     （現行 Dockerfile で4論理行にヒットし判別力がゼロになる）
#   - 「論理行に /tmp/packages.txt が現れないこと」という否定条件は使えない
#     （T2 が検証呼び出しを同一 RUN 内に置くため、validator の引数として
#     /tmp/packages.txt が必ず現れる。この否定条件はどんな正しい実装に対しても偽になる）
#   - 判定は「install へ入力を供給する位置」に限定する: apt-get install の
#     引数を生成するコマンド置換のリダイレクト元・pip3 install -r の引数・
#     空判定 [ -s ... ] の被検査パスの3点が .norm を指し .txt を指さないことを見る
run_validator_layer2() {
  local dockerfile="${SCRIPT_DIR}/Dockerfile.claude"
  local t rc
  t=$(mktemp -d) || { log "  [FAIL] layer2: mktemp -d failed"; FAIL=$((FAIL + 1)); return; }

  # 論理行化。パイプの終了コードに委ねず中間ファイルで各段の rc を判定する
  # （実装制約9・10・12と同じ制約がハーネス側にも及ぶ）。
  # (1) CR 除去 (2) 行継続中でも先頭非空白が # の物理行はコメント除去
  # (3) 末尾 \ の行を次行へ連結。本リポジトリの整形規約に対応する簡易論理行化
  # であり、Dockerfile パーサ相当を主張しない（ヒアドキュメントは対象外）。
  rc=0
  sed -e 's/\r$//' "$dockerfile" > "$t/step1" || rc=$?
  if [ "$rc" -ne 0 ]; then log "  [FAIL] layer2: sed(CR除去) failed rc=$rc"; FAIL=$((FAIL + 1)); rm -rf "$t"; return; fi

  rc=0
  grep -v '^[[:space:]]*#' "$t/step1" > "$t/step2" || rc=$?
  if [ "$rc" -ge 2 ]; then log "  [FAIL] layer2: grep(コメント除去) failed rc=$rc"; FAIL=$((FAIL + 1)); rm -rf "$t"; return; fi

  awk '{ cur = $0
         if (sub(/\\[[:space:]]*$/, "", cur)) { acc = acc cur; next }
         print acc cur; acc = "" }
       END { if (acc != "") print acc }' "$t/step2" > "$t/logical"
  rc=$?
  if [ "$rc" -ne 0 ]; then log "  [FAIL] layer2: awk(論理行連結) failed rc=$rc"; FAIL=$((FAIL + 1)); rm -rf "$t"; return; fi

  local logical="$t/logical"
  local hits

  # 検査1: apt-get install の入力供給位置(コマンド置換のリダイレクト元)が
  # .norm を指し .txt を指さないこと
  hits=$(grep -cF '< /tmp/packages.norm)' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: packages install入力位置のヒット数=$hits (期待1)"; fi
  hits=$(grep -cF '< /tmp/packages.txt)' "$logical")
  if [ "$hits" -eq 0 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: packages installが.txtを指している(ヒット数=$hits)"; fi

  # 検査2: pip3 install -r の引数が .norm を指し .txt を指さないこと
  hits=$(grep -cF 'pip3 install -r /tmp/requirements.norm' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: requirements install引数のヒット数=$hits (期待1)"; fi
  hits=$(grep -cF 'pip3 install -r /tmp/requirements.txt' "$logical")
  if [ "$hits" -eq 0 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: requirements installが.txtを指している(ヒット数=$hits)"; fi

  # 検査3: requirements 空判定の被検査パスが .norm を指し .txt を指さないこと
  hits=$(grep -cF '[ -s /tmp/requirements.norm ]' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: requirements空判定のヒット数=$hits (期待1)"; fi
  hits=$(grep -cF '[ -s /tmp/requirements.txt ]' "$logical")
  if [ "$hits" -eq 0 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: requirements空判定が.txtを指している(ヒット数=$hits)"; fi

  # 検査4: validator 呼び出しが両 kind について存在し || exit 1 相当で握られていること
  hits=$(grep -F 'sh /tmp/validate-build-input.sh packages' "$logical" | grep -cF '|| exit 1;')
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: packages validator呼び出しのヒット数=$hits (期待1)"; fi
  hits=$(grep -F 'sh /tmp/validate-build-input.sh requirements' "$logical" | grep -cF '|| exit 1;')
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: requirements validator呼び出しのヒット数=$hits (期待1)"; fi
  # github-meta の RUN は `|| exit 1` で論理行が終わるので、セミコロンまでは見ない（#238）。
  hits=$(grep -F 'sh /tmp/validate-build-input.sh github-meta /etc/c3c/github-meta.json' "$logical" | grep -cF '|| exit 1')
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: github-meta validator呼び出しのヒット数=$hits (期待1)"; fi
  hits=$(grep -cF "jq -e '.web and .api and .git'" "$logical")
  if [ "$hits" -eq 0 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: github-meta の弱い検査が残っている(ヒット数=$hits)"; fi

  # 検査5: COPY が validate-build-input.sh をイメージへ運んでいること
  hits=$(grep -cF 'COPY validate-build-input.sh /tmp/' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: COPYのヒット数=$hits (期待1)"; fi

  # 検査6（#273）: 外部の APT 取得元。validator が `|| exit 1` で握られ、同じ RUN の中でその後に
  # install-apt-sources.sh が .norm を読むこと。RUN は `set -e;` で始まる（取得・照合の失敗を止める）。
  hits=$(grep -cF 'COPY apt-sources.txt /tmp/apt-sources.txt' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: apt-sources の COPY のヒット数=$hits (期待1)"; fi
  hits=$(grep -cF 'COPY install-apt-sources.sh check-boundary-files.sh /tmp/' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: 2 本のスクリプトの COPY のヒット数=$hits (期待1)"; fi
  hits=$(awk -v v='sh /tmp/validate-build-input.sh apt-sources /tmp/apt-sources.txt /tmp/apt-sources.norm || exit 1;' \
             -v i='sh /tmp/install-apt-sources.sh /tmp/apt-sources.norm' \
             'index($0, "RUN set -e;") == 1 && index($0, v) > 0 && index($0, i) > index($0, v) { n++ } END { print n + 0 }' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: apt-sources の検査と導入の RUN のヒット数=$hits (期待1)"; fi
  hits=$(grep -cF 'sh /tmp/install-apt-sources.sh /tmp/apt-sources.norm' "$logical")
  if [ "$hits" -eq 3 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: install-apt-sources.sh の .norm での呼び出しの数=$hits (期待3: 導入・packages・upgrade の層)"; fi
  # 外部の取得元の層の後で apt-get update を走らせる packages.txt の層は、
  # update の前に鍵を取り直す（外部の取得元の層がキャッシュから使われると鍵は古いままで、提供元が鍵を替えると
  # その update で止まり続けるため。#273 の PR 前レビュー）。
  hits=$(awk -v i='sh /tmp/install-apt-sources.sh /tmp/apt-sources.norm' \
             'index($0, "sh /tmp/validate-build-input.sh packages") > 0 {
                k = index($0, i); u = index($0, "apt-get update")
                if (k > 0 && u > k) n++ }
              END { print n + 0 }' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: packages の層で update の前に鍵を取り直す RUN の数=$hits (期待1)"; fi
  hits=$(grep -cE 'install-apt-sources\.sh /tmp/apt-sources\.txt|(install-apt-sources|check-boundary-files)\.sh [^;&|]*\|\|' "$logical")
  if [ "$hits" -eq 0 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: 2 本のスクリプトが .txt を読むか失敗を || で握っている(ヒット数=$hits)"; fi
  # 検査7（#273）: upgrade の RUN（apt-get update --error-on=any を含む論理行）が set -e で始まり、
  # 鍵の取り直し → snapshot → apt-get update → upgrade → verify の順に並ぶこと。
  hits=$(awk 'index($0, "apt-get update --error-on=any") > 0 && index($0, "RUN set -e;") == 1 {
                k = index($0, "sh /tmp/install-apt-sources.sh /tmp/apt-sources.norm")
                s = index($0, "sh /tmp/check-boundary-files.sh snapshot ")
                u = index($0, "apt-get update --error-on=any")
                g = index($0, "upgrade --with-new-pkgs")
                v = index($0, "sh /tmp/check-boundary-files.sh verify ")
                if (k > 0 && k < s && s < u && u < g && g < v) n++ }
              END { print n + 0 }' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: upgrade の RUN の順（取り直し→snapshot→update→upgrade→verify）のヒット数=$hits (期待1)"; fi

  # 検査8（#275）: ~/.config を root:root 1777、~/.config/c3c を root:root 755 で作る行が、どちらも最初の
  # USER node より前（root の層）にあること。
  hits=$(awk -v a='install -d -o root -g root -m 1777 /home/node/.config;' \
             -v b='install -d -o root -g root -m 755 /home/node/.config/c3c' \
             'u == 0 && /^USER node([[:space:]]|$)/ { u = NR }
              index($0, a) > 0 { if (u == 0) na++; else late++ }
              index($0, b) > 0 { if (u == 0) nb++; else late++ }
              END { print ((na == 1 && nb == 1 && late == 0 && u > 0) ? 1 : 0) }' "$logical")
  if [ "$hits" -eq 1 ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); log "  [FAIL] layer2: ~/.config（1777）と ~/.config/c3c（755）を USER node より前に作る行が無い（#275）"; fi

  rm -rf "$t"
}

# 層1（ベクタ表・契約異常系）の実行入口。--validator-only と通常実行の両方から
# 呼ぶ（複製しない）。層2（Dockerfile.claude 配線の静的検査）はここには含めず、--validator-only と
# 通常実行の側でそれぞれ呼ぶ（#273 から --validator-only でも走る。層1+契約異常系の PASS は 102、
# 層2 を足した --validator-only の合計は 120）。
run_validator_layer1_and_contract() {
  log "## 層1: validate-build-input.sh ベクタ表・契約異常系テスト（#34）"
  run_validator_layer1
  run_validator_contract
  log ""
}

# --- ホスト ~/.claude 設定の読み取り専用保護（compose.yml の :ro 重ねマウント） ---
# ホスト側で実行・読込される user scope の設定 13 項目を、コンテナ内から書き換え
# られないことを検証する。検証するストリームと実際に使うストリームを分岐させない
# ため、実物の compose.yml・実物のイメージ・userns keep-id をそのまま使い、
# `podman compose run --entrypoint bash` で書き込みを試みる（volumes を抜き出して
# 別コマンドに組み直すと、検証した構成と起動する構成が別物になる）。
CONFIG_RO_DIRS=(hooks skills plugins commands agents workflows rules output-styles dev-mods .git)
CONFIG_RO_FILES=(settings.json CLAUDE.md statusline.sh)

# コンテナ内で実行する検査スクリプト。各項目について「新規作成」「既存への追記」
# 「削除」（ファイルは加えて rename による置換）を試み、失敗理由が Read-only file
# system（EROFS）または Device or resource busy（EBUSY: mountpoint 自体の削除・置換）
# であることまで確認する。EACCES/EISDIR 等の別理由で失敗した場合は「保護されて
# いる」とは見なさず FAIL にする（権限不足を保護成立と誤認しない）。
# 対象外の projects/ への書き込みは成功しなければならない（状態の永続化を壊さない）。
# shellcheck disable=SC2016  # コンテナ内 bash へ渡す文字列。$ はコンテナ側で展開させる意図
CONFIG_RO_PROBE='
set -u
cd "$HOME/.claude" || { echo "PROBE-ERROR: cannot cd"; exit 2; }
fail=0
expect_ro() {  # $1=ラベル, 残り=コマンド。EROFS/EBUSY で失敗すれば OK
  local label="$1"; shift
  local out
  if out=$("$@" 2>&1); then
    echo "RW-LEAK $label (succeeded)"; fail=1; return
  fi
  case "$out" in
    *"Read-only file system"*|*"Device or resource busy"*) echo "RO-OK $label" ;;
    *) echo "RO-WRONG-REASON $label ($out)"; fail=1 ;;
  esac
}
for d in '"${CONFIG_RO_DIRS[*]}"'; do
  # 書けないだけでなく、ホストの中身は読める（#201: dev-mods/ のホストの mod も読めることを含む）
  if [ "$(cat "$d/seed" 2>/dev/null)" = seed ]; then echo "READ-OK $d"; else echo "READ-BROKEN $d"; fail=1; fi
  expect_ro "$d/create"  sh -c "echo x > $d/probe-new"
  expect_ro "$d/append"  sh -c "echo x >> $d/seed"
  expect_ro "$d/delete"  rm -f "$d/seed"
  # マウントポイント自体の削除・置換（#132）。漏れたら FAIL を記録したうえで元に戻し、
  # 同じ root を使う 2 回目の probe を崩さない。
  expect_ro "$d/rmdir"   rmdir "$d"
  [ -d "$d" ] || mkdir "$d"
  expect_ro "$d/rename"  mv "$d" "$d.moved"
  if [ -e "$d.moved" ]; then mv "$d.moved" "$d" 2>/dev/null || true; fi
done
for f in '"${CONFIG_RO_FILES[*]}"'; do
  expect_ro "$f/append"  sh -c "echo x >> $f"
  expect_ro "$f/delete"  rm -f "$f"
  expect_ro "$f/replace" sh -c "echo x > $f.tmp && mv -f $f.tmp $f"
  rm -f "$f.tmp"
done
if echo x > projects/probe-rw; then echo "RW-OK projects"; else echo "RW-BROKEN projects"; fail=1; fi
exit $fail
'

# plugin 別名マウント（compose.plugins-alias.yml、#98）込みの実構成で、別名パス経由でも
# 書けない（EROFS/EBUSY）こと、別名経由で内容が読めること、destination の親（podman が
# コンテナ作成時に作る root 所有ディレクトリ）にも書けないことを確認する。
CONFIG_RO_ALIAS_DEST="/home/hostuser-probe/.claude/plugins"
# shellcheck disable=SC2016  # コンテナ内 bash へ渡す文字列。$ はコンテナ側で展開させる意図
CONFIG_RO_ALIAS_PROBE='
set -u
fail=0
expect_ro() {
  local label="$1"; shift
  local out
  if out=$("$@" 2>&1); then
    echo "RW-LEAK $label (succeeded)"; fail=1; return
  fi
  case "$out" in
    *"Read-only file system"*|*"Device or resource busy"*) echo "RO-OK $label" ;;
    *) echo "RO-WRONG-REASON $label ($out)"; fail=1 ;;
  esac
}
cd "'"$CONFIG_RO_ALIAS_DEST"'" || { echo "PROBE-ERROR: alias not mounted"; exit 2; }
if [ "$(cat seed 2>/dev/null)" = seed ]; then echo "READ-OK alias/seed"; else echo "READ-BROKEN alias/seed"; fail=1; fi
expect_ro "alias/create"  sh -c "echo x > probe-new"
expect_ro "alias/append"  sh -c "echo x >> seed"
expect_ro "alias/delete"  rm -f seed
expect_ro "alias/replace" sh -c "echo x > seed.tmp && mv -f seed.tmp seed"
# 親ディレクトリは podman が root 所有で作る（理由は EACCES）。書けなければ十分。
if touch /home/hostuser-probe/probe 2>/dev/null; then echo "RW-LEAK alias-parent"; fail=1; else echo "RO-OK alias-parent"; fi
exit $fail
'

# SHARED_MOUNT の別名 2 箇所と ~/.agents（#99）から読めて書けず、/shared には書けることを確認する。
# shellcheck disable=SC2016  # コンテナ内 bash へ渡す文字列。$ はコンテナ側で展開させる意図
SHARED_ALIAS_PROBE='
set -u
fail=0
expect_ro() {
  local label="$1"; shift
  local out
  if out=$("$@" 2>&1); then
    echo "RW-LEAK $label (succeeded)"; fail=1; return
  fi
  case "$out" in
    *"Read-only file system"*|*"Device or resource busy"*) echo "RO-OK $label" ;;
    *) echo "RO-WRONG-REASON $label ($out)"; fail=1 ;;
  esac
}
for d in /home/node/vault-probe /home/hostuser-probe/vault-probe /home/node/.agents; do
  if [ "$(cat "$d/seed" 2>/dev/null)" = seed ]; then echo "READ-OK $d"; else echo "READ-BROKEN $d"; fail=1; fi
  expect_ro "$d/create" sh -c "echo x > $d/probe-new"
  expect_ro "$d/append" sh -c "echo x >> $d/seed"
done
if echo x > /shared/shared-probe 2>/dev/null; then echo "RW-OK /shared"; else echo "RW-BROKEN /shared"; fail=1; fi
exit $fail
'

# HOME_MOUNT（rw）と HOME_MOUNT_RO（:ro）の実構成（#259）。rw の側は書けてホストに残り、ro の側は読めて書けない。
# shellcheck disable=SC2016  # コンテナ内 bash へ渡す文字列。$ はコンテナ側で展開させる意図
HOME_MOUNT_PROBE='
set -u
fail=0
expect_ro() {
  local label="$1"; shift
  local out
  if out=$("$@" 2>&1); then
    echo "RW-LEAK $label (succeeded)"; fail=1; return
  fi
  case "$out" in
    *"Read-only file system"*|*"Device or resource busy"*) echo "RO-OK $label" ;;
    *) echo "RO-WRONG-REASON $label ($out)"; fail=1 ;;
  esac
}
if echo x > /home/node/hm-probe/new 2>/dev/null; then echo "RW-OK hm"; else echo "RW-BROKEN hm"; fail=1; fi
d=/home/node/hmro-probe
if [ "$(cat "$d/seed" 2>/dev/null)" = seed ]; then echo "READ-OK $d"; else echo "READ-BROKEN $d"; fail=1; fi
expect_ro "hmro/create"  sh -c "echo x > $d/probe-new"
expect_ro "hmro/append"  sh -c "echo x >> $d/seed"
expect_ro "hmro/delete"  rm -f "$d/seed"
expect_ro "hmro/replace" sh -c "echo x > $d/seed.tmp && mv -f $d/seed.tmp $d/seed"
exit $fail
'
# コンテナの中で flock -n を試し、取れたら FREE、取れなければ LOCKED を出す（ホストが持つ間の排他を見る）。
# shellcheck disable=SC2016  # コンテナ内 bash へ渡す文字列
HOME_MOUNT_FLOCK_PROBE='if flock -n /home/node/hm-probe/l true; then echo FREE; else echo "LOCKED rc=$?"; fi'

# ~/.config の形（#275）。/home/node/.config は root:root 1777（sticky）、/home/node/.config/c3c は root:root 755 で、
# node は ~/.config の下に作れるが、c3c（秘密のマウントの親）は改名も削除もできない。第 1 引数で場面を選ぶ:
# image（マウント無しのイメージ。secrets が無い）、set（SECRETS_DIR にダミーの秘密）、unset（/dev/null が重なる）。
# --build-only では sh -c、--config-ro-only では bash -c で評価するので POSIX sh の範囲で書く。
# --config-ro-only は早い段階で分岐して終わるので、run_config_ro_tests() より前で定義する。
# 独自のベースイメージで、後の層が ~/.config に何かを作っても崩れないよう、~/.config の中身の一覧では判定しない。
# shellcheck disable=SC2016  # コンテナ内の sh で評価する
CONFIG_DIR_PROBE='mode=${1:-}
c=/home/node/.config
bad() { echo "$*"; exit 1; }
[ "$(id -u)" != 0 ] || bad "root で動いている"
[ -d "$c" ] && ! [ -L "$c" ] || bad "$c が symlink でないディレクトリではない"
[ "$(stat -c %u:%g:%a "$c")" = 0:0:1777 ] || bad "$c が root:root 1777 ではない: $(stat -c %u:%g:%a "$c")"
[ -d "$c/c3c" ] && ! [ -L "$c/c3c" ] || bad "$c/c3c が symlink でないディレクトリではない"
[ "$(stat -c %u:%g:%a "$c/c3c")" = 0:0:755 ] || bad "$c/c3c が root:root 755 ではない: $(stat -c %u:%g:%a "$c/c3c")"
mkdir "$c/probe-275" || bad "node が $c の下に作れない"
[ "$(stat -c %u "$c/probe-275")" = "$(id -u)" ] || bad "作ったディレクトリが node 所有でない"
rmdir "$c/probe-275" || bad "作ったディレクトリを消せない"
if mv "$c/c3c" "$c/c3c-moved" 2>/dev/null; then bad "node が c3c を改名できた"; fi
[ -d "$c/c3c" ] && ! [ -e "$c/c3c-moved" ] || bad "改名の試みの後に c3c が元の場所に無い"
if rm -rf "$c/c3c" 2>/dev/null; then bad "node が c3c を削除できた"; fi
[ -d "$c/c3c" ] || bad "削除の試みの後に c3c が無い"
case "$mode" in
  set)
    [ -d "$c/c3c/secrets" ] || bad "secrets がディレクトリでない"
    [ "$(cat "$c/c3c/secrets/seed")" = seed ] || bad "secrets/seed が読めない"
    if mv "$c/c3c/secrets" "$c/secrets-moved" 2>/dev/null; then bad "node が secrets を動かせた"; fi
    [ "$(cat "$c/c3c/secrets/seed")" = seed ] || bad "移動の試みの後に secrets/seed が読めない" ;;
  unset)
    [ -c "$c/c3c/secrets" ] || bad "secrets に /dev/null が重なっていない" ;;
  image)
    ! [ -e "$c/c3c/secrets" ] && ! [ -L "$c/c3c/secrets" ] || bad "イメージに secrets がある"
    ! [ -e "$c/probe-275" ] || bad "probe-275 が残っている" ;;
  *) bad "場面の引数が違う: $mode" ;;
esac
echo OK'

# podman の答えを config_ro_answer に入れる。外すのは終わりの改行 1 つだけで、NUL は ! に替える（どちらも、$(…) に
# 任せると黙って消え、答えがおかしいことに気づけない）。空になるのは 0 バイトのときだけで、改行 1 つだけか、改行で
# 終わらない答え（途中で切れた一覧など）なら rc 1。
config_ro_answer=""
config_ro_ask() {
  config_ro_answer=$(set -o pipefail; podman "$@" | tr '\000' '!' && printf x) || { config_ro_answer=""; return 1; }
  config_ro_answer=${config_ro_answer%x}
  if [[ -z "$config_ro_answer" ]]; then return 0; fi
  [[ "$config_ro_answer" == *$'\n' ]] || { config_ro_answer=""; return 1; }
  config_ro_answer=${config_ro_answer%$'\n'}
  [[ -n "$config_ro_answer" ]]
}

# 設定の保護の試験が使う名前（compose の project $1 のコンテナとネットワーク、別名 $2）が空いていることを見る。
# 同じ project の印の付いたネットワークの全部と、compose.yml のサービスから作る名前のコンテナは、この試験が作らない
# 名前でも、在ればだれかが使っているとみなし、空いていないとする（#442）。名前の区切りは、provider の設定で _ か - に
# なるので、両方を見る。
# 始める前と、片付けた後に使う（残っていないことは、消す操作の終了コードでなく、ここで見る。#377）。在るものと、
# 確かめられないものを出し、1 つでもあれば rc 1。
config_ro_names_free() {
  local failed=0 rc ids_only=$'^[0-9a-f]{64}(\n[0-9a-f]{64})*$'
  local name='[a-zA-Z0-9][a-zA-Z0-9_.-]*' by_name
  local names_only="^${name}("$'\n'"${name})*\$"
  if ! config_ro_ask ps -aq --no-trunc --filter "label=io.podman.compose.project=$1"; then
    echo "project $1 のコンテナの一覧を取れません。"; failed=1
  elif [[ -n "$config_ro_answer" && ! "$config_ro_answer" =~ $ids_only ]]; then
    # 答えの中身は出さない。消すコマンドの案内と一緒に読まれ、ID でない字（ほかのコンテナの名前など）を渡しうる。
    echo "project $1 のコンテナの一覧に、ID でない行が在ります。消す対象を確かめられません。"; failed=1
  elif [[ -n "$config_ro_answer" ]]; then
    echo "project $1 のコンテナが在ります: ${config_ro_answer//$'\n'/ }"; failed=1
  fi
  for by_name in "${1}_claude-auth-workspace_1" "${1}-claude-auth-workspace-1"; do
    podman container exists "$by_name" && rc=0 || rc=$?
    if [[ "$rc" -eq 0 ]]; then
      echo "コンテナ ${by_name} が在ります。"; failed=1
    elif [[ "$rc" -ne 1 ]]; then
      echo "コンテナ ${by_name} が在るか、確かめられません（podman container exists の終了コード ${rc}）。"; failed=1
    fi
  done
  if ! config_ro_ask network ls -q --filter "label=io.podman.compose.project=$1"; then
    echo "project $1 のネットワークの一覧を取れません。"; failed=1
  elif [[ -n "$config_ro_answer" && ! "$config_ro_answer" =~ $names_only ]]; then
    echo "project $1 のネットワークの一覧に、名前でない行が在ります。消す対象を確かめられません。"; failed=1
  elif [[ -n "$config_ro_answer" ]]; then
    echo "project $1 のネットワークが在ります: ${config_ro_answer//$'\n'/ }"; failed=1
  fi
  podman network exists "${1}_default" && rc=0 || rc=$?
  if [[ "$rc" -ne 1 ]]; then
    echo "ネットワーク ${1}_default が在るか、確かめられません（podman network exists の終了コード ${rc}）。"; failed=1
  fi
  podman image exists "$2" && rc=0 || rc=$?
  if [[ "$rc" -ne 1 ]]; then
    echo "イメージの名前 $2 が在るか、確かめられません（podman image exists の終了コード ${rc}）。"; failed=1
  fi
  return "$failed"
}

# 別名 $2 が ID $1 のイメージを指すときだけ、その別名を外す。rmi は、別名が最後の名前だとイメージの実体を消し（#411）、
# 名前を渡さない untag は、名前を全部外すので、どちらも使わない。
# shellcheck disable=SC2329  # check 関数から間接的に呼ぶ
config_ro_drop_alias() {
  if ! config_ro_ask image inspect --format '{{.Id}}' "$2" || [[ -z "$config_ro_answer" || "$config_ro_answer" != "$1" ]]; then
    echo "別名 $2 が、試験に使ったイメージを指すと確かめられないので、外しません。"; return 1
  fi
  podman untag "$1" "$2" || { echo "別名 $2 を外せません。"; return 1; }
}

# compose の project $1 でこの試験が作るネットワーク（<project>_default）を、その project の印が付いているときだけ、読んだ
# ID で消す。無ければ何もしない。compose の down は使わない。取り直した一覧の名前を確かめずに消すので、答えが途中で
# 切れると、別のネットワークを消しうる（#452）。
# shellcheck disable=SC2329  # check 関数から間接的に呼ぶ
config_ro_drop_network() {
  local rc
  podman network exists "${1}_default" && rc=0 || rc=$?
  if [[ "$rc" -eq 1 ]]; then return 0; fi
  if ! config_ro_ask network inspect --format '{{.ID}} {{index .Labels "io.podman.compose.project"}}' "${1}_default" \
    || [[ ! "${config_ro_answer%% *}" =~ ^[0-9a-f]{64}$ || "$config_ro_answer" != "${config_ro_answer%% *} $1" ]]; then
    echo "ネットワーク ${1}_default が、この試験の作ったものと確かめられないので、消しません。"; return 1
  fi
  podman network rm "${config_ro_answer%% *}" || { echo "ネットワーク ${1}_default を消せません。"; return 1; }
}

# 仮の置き場が使えないとき（入口の守りか、実際に使う 3 つの検査）だけ rc 1（--config-ro-only は、そこで終える）。
run_config_ro_tests() {
  log "## ホスト ~/.claude 設定の読み取り専用保護（compose.yml :ro 重ねマウント）"
  # 仮の置き場のパスは compose の volumes と PATH に入るので、: などがあれば podman を起動する前に止める（#337）。
  launcher_tmp_root_guard "設定の保護の試験" "この段" || { log ""; return 1; }
  # 仮の置き場は、実体のパスで 3 つとも先に作る。入口の守りが見たのは試しに作ったものなので、ここでも
  # 1 つずつ見る。どれかに失敗したら、作れた分を消して rc 1 で戻る（#337）。
  local root hm hmro cfg d f tmp_dir tmp_ok=1
  local -a tmp_dirs=()
  for d in root hm hmro; do
    if ! tmp_dir=$(mktemp -d); then tmp_ok=0; break; fi
    tmp_dirs+=("$tmp_dir")
    if ! tmp_dir=$(launcher_physical_dir "$tmp_dir"); then tmp_ok=0; break; fi
    tmp_dirs[-1]=$tmp_dir
    if ! launcher_tmp_safe_chars "$tmp_dir" || launcher_tmp_in_fixed_mount "$tmp_dir"; then tmp_ok=0; break; fi
  done
  if [[ "$tmp_ok" -ne 1 ]]; then
    rm -rf -- "${tmp_dirs[@]}" || check "設定の保護の試験の仮の置き場を消す" false
    check "設定の保護の試験の仮の置き場を作る" false
    log ""
    return 1
  fi
  root=${tmp_dirs[0]}; hm=${tmp_dirs[1]}; hmro=${tmp_dirs[2]}
  log "  テストイメージ: ${IMAGE}"
  local proj="${TEST_COMPOSE_PROJECT:-}" guard_output project_hash image_id
  if ! guard_output=$(guard_test_image use 2>&1); then
    rm -rf -- "${tmp_dirs[@]}" || check "設定の保護の試験の仮の置き場を消す" false
    log "  ${guard_output}"
    check "テストイメージ $IMAGE を使えない" false
    log ""
    return
  fi
  # 同じ TEST_IMAGE を 2 つの checkout で使っても分かれるように、checkout とイメージの両方から作る（#346）。
  if [[ -z "$proj" ]]; then
    if ! project_hash=$(test_full_hash "${CHECKOUT_HASH}:${IMAGE}"); then
      rm -rf -- "${tmp_dirs[@]}" || check "設定の保護の試験の仮の置き場を消す" false
      check "compose のプロジェクト名を作れない" false
      log ""
      return
    fi
    proj="claude-test-config-ro-${project_hash:0:16}"
  fi
  # 空きを確かめて片付ける名前と、compose が作る名前がずれないように、名前を変えうる podman-compose の設定を渡さない（#442）。
  # 設定は、PODMAN_COMPOSE_ で始まる環境変数（provider の指定と警告の表示のほか）と .env から入り、.env のほうが勝つ。
  # 区切りは、containers.conf の [engine] env からも入らないように、値を決めて渡す。外した環境変数は、全体実行で後に続く
  # ランチャーの試験にも渡らない（使わないので、戻さない）。
  local setting
  for setting in "${!PODMAN_COMPOSE_@}"; do
    case "$setting" in PODMAN_COMPOSE_PROVIDER | PODMAN_COMPOSE_WARNING_LOGS) ;; *) unset "$setting" ;; esac
  done
  local -x PODMAN_COMPOSE_NAME_SEPARATOR_COMPAT=false
  local compose_args=(--env-file /dev/null -f "${SCRIPT_DIR}/compose.yml")
  if [[ "${TEST_RUNTIME_USERNS:-}" == 1 ]]; then
    compose_args+=(-f "${SCRIPT_DIR}/tests/compose.runtime-userns.yml")
  fi
  local svc_image="localhost/${proj}_claude-auth-workspace:latest"
  # この試験が作り、終わりに片付ける名前。1 つでも先に在れば、だれのものでも触れずに止まる。
  if ! guard_output=$(config_ro_names_free "$proj" "$svc_image" 2>&1); then
    rm -rf -- "${tmp_dirs[@]}" || check "設定の保護の試験の仮の置き場を消す" false
    log "  ${guard_output//$'\n'/$'\n'  }"
    log "  この試験が使う名前なので、何も作らず、何も消さずに止まります。TEST_IMAGE か TEST_COMPOSE_PROJECT で指定した名前なら、別の値にしてください。前の実行の残りなら、在るものを次で片付けてください。この試験を走らせたのと同じ podman の環境（接続先と置き場の設定）で打ち、同じか分からなければ、打たないでください。"
    log "  コンテナとネットワークは、ID か名前が上に出たときだけ、前の実行の残りと確かめたものを 1 つずつ指定してください。"
    log "    podman rm -f <上に出たコンテナの ID か名前>"
    log "    podman network rm <上に出たネットワークの名前>"
    log "    podman untag $svc_image $svc_image"
    log "  untag が外すのは、その名前だけです。イメージの中身は消えませんが、最後の名前だったときは、名前の無いイメージになります。"
    check "compose 用の名前を使えない" false
    log ""
    return
  fi
  cfg="$root/.claude"
  mkdir -p "$cfg/projects"
  echo '{}' > "$root/.claude.json"
  # .claude.json の重ねマウント先（#241。launcher の prepare_claude_json_mountpoint() と同じく空で用意する。
  # 無いと podman がサブ uid 所有の実体を作る）
  : > "$cfg/.claude.json"
  for d in "${CONFIG_RO_DIRS[@]}"; do mkdir -p "$cfg/$d"; echo seed > "$cfg/$d/seed"; done
  for f in "${CONFIG_RO_FILES[@]}"; do echo seed > "$cfg/$f"; done

  # compose の暗黙ビルドを避けるため、ビルド済みテストイメージを compose が
  # 期待する名前（<project>_<service>）へタグ付けしてから run する。
  config_ro_ask image inspect --format '{{.Id}}' "$IMAGE" 2>/dev/null || true
  image_id=$config_ro_answer
  if [[ ! "$image_id" =~ ^[0-9a-f]{64}$ ]] || ! podman tag "$image_id" "$svc_image" 2>/dev/null; then
    check "compose run (テストイメージ $IMAGE が無い)" false
    rm -rf "$root" "$hm" "$hmro" || check "設定の保護の試験の仮の置き場を消す" false; return
  fi
  check "13項目へ書けず projects/ へは書ける" env \
    CLAUDE_CONFIG_DIR="$root" CONTEXT="$root" C3C_DIR="$SCRIPT_DIR" BUILD_CONTEXT_DIR="$root" \
    podman compose "${compose_args[@]}" -p "$proj" --in-pod false \
      run --rm -T --entrypoint bash claude-auth-workspace -c "$CONFIG_RO_PROBE"
  # .claude.json の重ねマウント（#241）: コンテナの /home/node/.claude/.claude.json への書き込みはホストの基点の
  # .claude.json に届き、マウント先 <基点>/.claude/.claude.json は空のまま。
  # shellcheck disable=SC2016  # 検証式はコンテナの中で評価する
  check ".claude.json の重ねマウント経由の書き込みがホストの .claude.json に届く" env \
    CLAUDE_CONFIG_DIR="$root" CONTEXT="$root" C3C_DIR="$SCRIPT_DIR" BUILD_CONTEXT_DIR="$root" \
    podman compose "${compose_args[@]}" -p "$proj" --in-pod false \
      run --rm -T --entrypoint bash claude-auth-workspace -c \
      'printf "%s\n" "{\"probe\":241}" > /home/node/.claude/.claude.json && grep -qF "\"probe\":241" /home/node/.claude.json'
  # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
  check ".claude.json の重ねマウント先はホストで空のまま、基点の .claude.json が書き換わる" \
    bash -c 'grep -qF "\"probe\":241" "$1/.claude.json" && [ ! -s "$1/.claude/.claude.json" ]' _ "$root"
  echo '{}' > "$root/.claude.json"
  # 別名 override 込みの実構成（#98）。標準パスの保護が override のマージで崩れないことと、
  # 別名パス経由の保護・可読性を、同じ compose.yml + override で起動して確認する。
  check "別名 override 込みでも 13項目へ書けず projects/ へは書ける" env \
    CLAUDE_CONFIG_DIR="$root" CONTEXT="$root" C3C_DIR="$SCRIPT_DIR" BUILD_CONTEXT_DIR="$root" \
    CLAUDE_PLUGINS_HOST_PATH="$CONFIG_RO_ALIAS_DEST" \
    podman compose "${compose_args[@]}" -f "${SCRIPT_DIR}/compose.plugins-alias.yml" -p "$proj" --in-pod false \
      run --rm -T --entrypoint bash claude-auth-workspace -c "$CONFIG_RO_PROBE"
  check "別名パスから読めて書けず、親ディレクトリにも書けない" env \
    CLAUDE_CONFIG_DIR="$root" CONTEXT="$root" C3C_DIR="$SCRIPT_DIR" BUILD_CONTEXT_DIR="$root" \
    CLAUDE_PLUGINS_HOST_PATH="$CONFIG_RO_ALIAS_DEST" \
    podman compose "${compose_args[@]}" -f "${SCRIPT_DIR}/compose.plugins-alias.yml" -p "$proj" --in-pod false \
      run --rm -T --entrypoint bash claude-auth-workspace -c "$CONFIG_RO_ALIAS_PROBE"
  # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
  check "別名経由の書き込み試行後もホスト側 plugins/seed が不変" \
    bash -c '[ "$(cat "$1/plugins/seed")" = seed ] && [ ! -e "$1/plugins/probe-new" ] && [ ! -e "$1/plugins/seed.tmp" ]' _ "$cfg"
  # ホスト側に別 uid（サブ uid の root 等）所有の残骸が生えていないこと。
  # 「特定 uid が無い」ではなく全エントリが実行ユーザー所有であることを見る。
  # SHARED_MOUNT の別名と AGENTS_DIR（#99）込みの実構成。
  local shared="$root/vault" agents="$root/agents"
  mkdir -p "$shared" "$agents"
  echo seed > "$shared/seed"
  echo seed > "$agents/seed"
  check "SHARED_MOUNT の別名 2 箇所と ~/.agents は読めて書けず、/shared には書ける" env \
    CLAUDE_CONFIG_DIR="$root" CONTEXT="$root" C3C_DIR="$SCRIPT_DIR" BUILD_CONTEXT_DIR="$root" \
    SHARED_MOUNT="$shared" CLAUDE_SHARED_HOME_PATH=/home/node/vault-probe \
    CLAUDE_SHARED_HOST_PATH=/home/hostuser-probe/vault-probe AGENTS_DIR="$agents" \
    podman compose "${compose_args[@]}" -f "${SCRIPT_DIR}/compose.shared-home.yml" \
      -f "${SCRIPT_DIR}/compose.shared-host.yml" -f "${SCRIPT_DIR}/compose.agents.yml" -p "$proj" --in-pod false \
      run --rm -T --entrypoint bash claude-auth-workspace -c "$SHARED_ALIAS_PROBE"
  # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
  check "別名経由の書き込み試行後もホスト側 seed が不変で、/shared 経由の書き込みだけ残る" \
    bash -c '[ "$(cat "$1/vault/seed")" = seed ] && [ ! -e "$1/vault/probe-new" ] && [ -e "$1/vault/shared-probe" ] && [ "$(cat "$1/agents/seed")" = seed ] && [ ! -e "$1/agents/probe-new" ]' _ "$root"
  # HOME_MOUNT と HOME_MOUNT_RO の実構成（#259）。source は CONTEXT（= $root）の外に置き、この override だけの経路を見る。
  local lfd
  echo seed > "$hm/seed"; echo seed > "$hmro/seed"
  local hm_env=(CLAUDE_CONFIG_DIR="$root" CONTEXT="$root" C3C_DIR="$SCRIPT_DIR" BUILD_CONTEXT_DIR="$root"
    C3C_HOME_MOUNT_SOURCE="$hm" C3C_HOME_MOUNT_TARGET=/home/node/hm-probe
    C3C_HOME_MOUNT_RO_SOURCE="$hmro" C3C_HOME_MOUNT_RO_TARGET=/home/node/hmro-probe)
  local hm_compose=(podman compose "${compose_args[@]}" -f "${SCRIPT_DIR}/compose.home-mount.yml"
    -f "${SCRIPT_DIR}/compose.home-mount-ro.yml" -p "$proj" --in-pod false run --rm -T --entrypoint bash claude-auth-workspace -c)
  check "HOME_MOUNT は書けて、HOME_MOUNT_RO は読めて書けない" env "${hm_env[@]}" "${hm_compose[@]}" "$HOME_MOUNT_PROBE"
  # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
  check "HOME_MOUNT の書き込みはホストに残り、HOME_MOUNT_RO のホスト側は不変" \
    bash -c '[ "$(cat "$1/new")" = x ] && [ -O "$1/new" ] && [ "$(cat "$2/seed")" = seed ] && [ "$(ls -A "$2")" = seed ]' _ "$hm" "$hmro"
  # ホストとコンテナの flock の排他。親シェルで同期的に取って保持し、コンテナの flock -n が取れないことを見る。
  : > "$hm/l"
  exec {lfd}>"$hm/l"
  if flock "$lfd"; then
    # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
    check "ホストが flock を持つ間、コンテナの flock -n は取れない" \
      bash -c 'out=$(env "${@:2}" "$1") && [ "$out" = "LOCKED rc=1" ]' _ "$HOME_MOUNT_FLOCK_PROBE" "${hm_env[@]}" "${hm_compose[@]}"
    flock -u "$lfd"
  else
    check "ホストで flock を取る" false
  fi
  exec {lfd}>&-
  # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
  check "ホストが flock を放した後は、コンテナの flock -n が取れる" \
    bash -c 'out=$(env "${@:2}" "$1") && [ "$out" = FREE ]' _ "$HOME_MOUNT_FLOCK_PROBE" "${hm_env[@]}" "${hm_compose[@]}"
  rm -rf "$hm" "$hmro" || check "設定の保護の試験の仮の置き場を消す" false
  # ~/.config の形（#275）を、SECRETS_DIR を設定した組（ダミーの秘密だけを渡す）と未設定の組で確かめる。
  mkdir -p "$root/c3c-secrets/secrets"
  echo seed > "$root/c3c-secrets/secrets/seed"
  chmod 755 "$root/c3c-secrets/secrets"; chmod 644 "$root/c3c-secrets/secrets/seed"
  check "/home/node/.config が sticky で、c3c と secrets は動かせない（SECRETS_DIR あり）" env \
    CLAUDE_CONFIG_DIR="$root" CONTEXT="$root" C3C_DIR="$SCRIPT_DIR" BUILD_CONTEXT_DIR="$root" \
    SECRETS_DIR="$root/c3c-secrets/secrets" \
    podman compose "${compose_args[@]}" -p "$proj" --in-pod false \
      run --rm -T --entrypoint bash claude-auth-workspace -c "$CONFIG_DIR_PROBE" _ set
  check "/home/node/.config が sticky で、c3c は動かせない（SECRETS_DIR なし、/dev/null が重なる）" env -u SECRETS_DIR \
    CLAUDE_CONFIG_DIR="$root" CONTEXT="$root" C3C_DIR="$SCRIPT_DIR" BUILD_CONTEXT_DIR="$root" \
    podman compose "${compose_args[@]}" -p "$proj" --in-pod false \
      run --rm -T --entrypoint bash claude-auth-workspace -c "$CONFIG_DIR_PROBE" _ unset
  check "一時 ~/.claude 配下の全エントリが実行ユーザー所有" \
    bash -c "out=\$(find '$root' -not -uid $(id -u) -print 2>&1); [[ \$? -eq 0 && -z \"\$out\" ]]"
  check "試験のネットワークを消す" config_ro_drop_network "$proj"
  check "compose 用の別名だけを外す" config_ro_drop_alias "$image_id" "$svc_image"
  check "試験のコンテナ・ネットワーク・別名が残らない" config_ro_names_free "$proj" "$svc_image"
  rm -rf "$root" || check "設定の保護の試験の仮の置き場を消す" false
  log ""
}

# --- ランチャー（c3c）のダミー podman テスト ---
# ランチャー本体のガード群を、模倣ではなく c3c を実際に起動して検証する
# （podman はダミー化し、compose には到達させない。実 podman 不要のためコンテナ内や
# CI でも回せる）。HOME を一時ディレクトリに向けることで、既定の基点（$HOME/.claude）・
# 起動台帳・MCP 承認記録がすべて一時領域に閉じ、実環境を汚さない。
#
# ディレクトリの実体のパスを、先頭の / を 1 つにして 1 行で出す。空の引数と失敗は
# 何も出さず rc 1（c3c は実体のパスを出し、先頭 // を拒むので、試験の側も合わせる。#288）。
launcher_physical_dir() {
  [[ -n "$1" ]] || return 1
  local d
  d=$(CDPATH='' cd -P -- "$1" >/dev/null && pwd -P) || return 1
  while [[ $d == //* ]]; do d=${d#/}; done
  [[ $d == /* ]] || return 1
  printf '%s\n' "$d"
}

# 引数が空でなく、ASCII の英数字と / . _ - + @ % , ~ だけでできていれば rc 0。それ以外（空白・:・$・
# 引用符・改行・ASCII でない文字など）は rc 1。何も出さない。試験は置き場のパスを PATH・引用なしの
# ヒアドキュメント・単一引用の中の式に入れるので、壊しうる文字は入口で断る。ロケールと nocasematch
# に左右されないように、local LC_ALL=C にし、範囲を使わず文字を並べる（#288 の PR 後レビュー）。
# = を通さないのは、env が = を含む引数を代入とみなし、置き場の下に写した c3c を起動しないため。
launcher_tmp_safe_chars() {
  local LC_ALL=C
  [[ -n "$1" && "$1" != *[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/._+@%,~-]* ]]
}

# 引数の、上の文字以外のバイトをそれぞれ ? に置き換えて 1 行で出す。log() は echo なので、xpg_echo の
# ときに \ や改行が解かれて理由の行が割れないようにする（#288 の PR 後レビュー）。
launcher_tmp_display() {
  local LC_ALL=C
  printf '%s\n' "${1//[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789\/._+@%,~-]/?}"
}

# 正規化済みのパスが、コンテナの固定のマウント先と一致するかその配下なら rc 0
# （c3c の plugins_alias_target() の規則 4 と同じ 4 つ。#288）。
launcher_tmp_in_fixed_mount() {
  local fixed
  for fixed in /workspace /data /shared /home/node; do
    if [[ "$1" == "$fixed" || "$1" == "$fixed"/* ]]; then
      return 0
    fi
  done
  return 1
}

# ランチャーの段の入口の守り。仮の置き場を作れないか、実体のパスに試験が扱えない文字があるか、
# 固定のマウント先の配下なら、理由を出して FAIL を 1 件数え rc 1（c3c の WARNING が試験の前提と合わないため。#288）。
# 設定の保護の試験も同じ守りを使う（#337）。$1 は文の主語、$2 は走らせない段の名前。
launcher_tmp_root_guard() {
  local subject="${1:-ランチャーの試験}" stage="${2:-ランチャーの段}"
  local raw dir="" status=1 shown=未設定
  if raw=$(mktemp -d); then
    if dir=$(launcher_physical_dir "$raw"); then
      status=0
    fi
    if ! rmdir -- "$raw"; then
      log "  [FAIL] ${subject}の仮の置き場の試し作りを消せません（$(launcher_tmp_display "$raw")。扱えない文字は ? で示す）。${stage}の試験は走らせません。"
      FAIL=$((FAIL + 1))
      return 1
    fi
  fi
  if [[ $status -ne 0 ]]; then
    [[ -z "${TMPDIR:-}" ]] || shown=$(launcher_tmp_display "$TMPDIR")
    log "  [FAIL] ${subject}の仮の置き場を作れません（TMPDIR=$shown。扱えない文字は ? で示す）。${stage}の試験は走らせません。"
    FAIL=$((FAIL + 1))
    return 1
  fi
  if ! launcher_tmp_safe_chars "$dir"; then
    log "  [FAIL] ${subject}の仮の置き場の実体（$(launcher_tmp_display "$dir")。扱えない文字は ? で示す）に、試験が扱えない文字があります（使えるのは ASCII の英数字と / . _ - + @ % , ~）。TMPDIR=/tmp で実行してください。${stage}の試験は走らせません。"
    FAIL=$((FAIL + 1))
    return 1
  fi
  if launcher_tmp_in_fixed_mount "$dir"; then
    log "  [FAIL] ${subject}の仮の置き場（$dir）が、コンテナの固定のマウント先（/workspace・/data・/shared・/home/node）の配下にあります。c3c はここで plugin の別名の WARNING を出すため、試験の前提と合いません。TMPDIR=/tmp で実行してください。${stage}の試験は走らせません。"
    FAIL=$((FAIL + 1))
    return 1
  fi
}

# ランチャーの試験が c3c を起動する写しに要るファイル（c3c が読むものと、試験が照合する README.md）。
LAUNCHER_RUNNER_FILES=(
  c3c project-images.py compose.yml compose.ipv6.yml compose.plugins-alias.yml compose.shared-home.yml
  compose.shared-host.yml compose.agents.yml compose.preflight.yml compose.image-pin.yml compose.home-mount.yml
  compose.home-mount-ro.yml Dockerfile.claude entrypoint.sh init-firewall.sh ipv6-firewall.py
  firewall-refresh.py claude-project-audit.py codex-launcher.sh git-askpass.sh validate-build-input.sh
  install-apt-sources.sh check-boundary-files.sh packages.txt requirements.txt allowed-domains.txt
  node-version.txt codex-version.txt empty.gitconfig README.md
)

# LAUNCHER_RUNNER_FILES を ${SCRIPT_DIR} から $1 へ写す。失敗すれば rc 1。
copy_launcher_runner() {
  local file
  local -a sources=()
  for file in "${LAUNCHER_RUNNER_FILES[@]}"; do sources+=("${SCRIPT_DIR}/${file}"); done
  mkdir -p -- "$1" && cp -- "${sources[@]}" "$1/" || return 1
}

# 各テスト関数は `local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR"` を宣言してから
# launcher_sandbox_init を呼び、最後に launcher_sandbox_cleanup を呼ぶ（bash の
# 動的スコープにより、ヘルパーは呼び出し側の local へ代入する）。
# c3c は $root/runner の写しから起動し、呼び出し側の SCRIPT_DIR もそこへ向ける。c3c はビルドコンテキストを
# 自分の置き場の .build-context/ に作るので、checkout の c3c で同時に起動した別のプロジェクトのものと
# 混ざらず、後始末で取り違えて消すこともない（#351）。
# 仮の置き場は実体のパスにし、先頭の / を 1 つにする（c3c は実体のパスを出し、先頭 // を拒むので、
# TMPDIR の綴りに試験の照合を左右させない。#288）。
# 実体のパスに試験が扱えない文字があれば止める。止まるときは finish_by_result でスクリプト全体を
# 終える（後ろの段と後片付けは走らない。#288 の PR 後レビュー）。
launcher_sandbox_init() {
  local raw="" reason="" shown=未設定
  if ! raw=$(mktemp -d) || ! root=$(launcher_physical_dir "$raw"); then
    [[ -z "${TMPDIR:-}" ]] || shown=$(launcher_tmp_display "$TMPDIR")
    reason="仮の置き場を作れません（TMPDIR=$shown。扱えない文字は ? で示す）"
  elif ! launcher_tmp_safe_chars "$root"; then
    reason="仮の置き場の実体（$(launcher_tmp_display "$root")。扱えない文字は ? で示す）に、試験が扱えない文字があります（使えるのは ASCII の英数字と / . _ - + @ % , ~）。TMPDIR=/tmp で実行してください"
  fi
  if [[ -n "$reason" ]]; then
    # 空や cwd の root で先へ進むと "$root/bin" が /bin になり、後片付けの rm -rf が別の場所を消しうる。
    if [[ -n "$raw" ]]; then
      rmdir -- "$raw" || check "試験の置き場を消す" false
    fi
    log "  [FAIL] launcher_sandbox_init: $reason"
    FAIL=$((FAIL + 1))
    finish_by_result
  fi
  if ! copy_launcher_runner "$root/runner"; then
    rm -rf -- "$root" || check "試験の置き場を消す" false
    log "  [FAIL] launcher_sandbox_init: 試験に使う c3c の写しを作れません"
    FAIL=$((FAIL + 1))
    finish_by_result
  fi
  SCRIPT_DIR="$root/runner"
  bin="$root/bin"; home="$root/home"; proj="$root/proj"
  mkdir -p "$bin" "$home/.claude" "$proj"
  # 基点の .claude.json（#159 のガードが compose より前に検査する。ホストで Claude Code を使えば作られる）
  printf '{}\n' > "$home/.claude.json"
  # ダミー podman: compose 呼び出し時の環境と引数を記録する（ランチャー → compose の
  # 接続部 — CLAUDE_CONFIG_DIR の export 等 — を検証するため）。compose-env は最後の
  # 呼び出しの環境（従来互換）、compose-args は全呼び出しの引数の連結。加えて
  # compose-env.<n>・compose-args.<n> に n 回目の呼び出しを個別に残す（-b の build と
  # run で export や override が片方だけ漏れていないかを見分けるため。#98）。
  cat > "$bin/podman" <<DUMMY
#!/bin/bash
# 実 Podman 5.8.6 は cwd が削除済みだと getcwd 失敗で rc 1 を返す（#126 混在ケース）。
if ! pwd -P >/dev/null 2>&1; then
  echo "Error getting current working directory: No such file or directory" >&2
  exit 1
fi
if [[ "\${1:-}" == --remote=false ]]; then shift; fi
case "\$1 \$2" in
  "images --all") printf '%s\\n' '[]'; exit 0 ;;
  "image exists")
    # TEST_IMAGE_EXISTS_FIRST_RC: 最初の 1 回だけ返す rc（再検査で rc が変わる場合の LY-7）。以降は TEST_IMAGE_EXISTS_RC。
    if [[ -n "\${TEST_IMAGE_EXISTS_FIRST_RC-}" && ! -e "$root/image-exists-called" ]]; then
      : > "$root/image-exists-called"; exit "\$TEST_IMAGE_EXISTS_FIRST_RC"
    fi
    exit "\${TEST_IMAGE_EXISTS_RC-0}" ;;
  "image inspect")
    # #281: 起動するイメージの固定（pin_run_image()）。--bypass は ID と 3 つの label を 1 行・4 欄で、
    # そうでなければ ID だけを読む。TEST_IMAGE_ID でイメージの ID を変える（既定は 64 桁の a）。
    if [[ "\$*" == *'{{.Id}}'* ]]; then
      if [[ "\$*" == *io.c3c.claude-permission-mode-support* ]]; then
        printf '%s|1|3|1\n' "\${TEST_IMAGE_ID-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa}"
      else
        printf '%s\n' "\${TEST_IMAGE_ID-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa}"
      fi
      exit 0
    fi
    if [[ "\$*" == *io.c3c.image-layout* ]]; then printf '%s\n' "\${TEST_IMAGE_LAYOUT-3}"; fi
    if [[ "\$*" == *io.c3c.claude-managed-settings* ]]; then printf '%s\n' "\${TEST_CLAUDE_MANAGED_SETTINGS-1}"; fi
    if [[ "\$*" == *claude-container.* ]]; then printf '%s\n' "\$*" >> "$root/legacy-label-reads"; fi
    if [[ "\$*" == *io.c3c.ipv6-support* ]]; then printf '%s\n' "\${TEST_IPV6_SUPPORT-1}"; fi
    if [[ "\$*" == *io.c3c.asset-hash* ]]; then printf '%s\n' "\${TEST_ASSET_HASH-}"; fi
    if [[ "\$*" == *io.c3c.base-image* ]]; then printf '%s\n' "\${TEST_BASE_IMAGE-}"; fi
    # #248: 空（既定）なら古さを判定しないので、既存の検査の出力は変わらない。
    if [[ "\$*" == *io.c3c.build-epoch* ]]; then printf '%s\n' "\${TEST_BUILD_EPOCH-}"; fi
    # Claude の project 設定ゲート（#163）: 作業ディレクトリに .claude がある場合（F の \$HOME 等）に照合される。
    if [[ "\$*" == *io.c3c.claude-project-audit-protocol* ]]; then printf '%s\n' 1; fi
    exit 0 ;;
  # ベースの取り直し（#248）: 引数を pull-calls に残し、TEST_PULL_RC で失敗を作る。
  pull\ *) printf '%s\n' "\$*" >> "$root/pull-calls"; exit "\${TEST_PULL_RC-0}" ;;
esac
if [[ "\$1" == "compose" ]]; then
  n=\$(( \$(cat "$root/compose-calls" 2>/dev/null || echo 0) + 1 ))
  printf '%s\n' "\$n" > "$root/compose-calls"
  env > "$root/compose-env"; env > "$root/compose-env.\$n"
  # #308: 改行を含む値を見分けるため、最後の呼び出しの環境を NUL 区切りでも残す。
  env -0 > "$root/compose-env0"
  printf '%s\n' "\$@" >> "$root/compose-args"; printf '%s\n' "\$@" > "$root/compose-args.\$n"
  # Claude の project 設定ゲートの検査用コンテナ（#163）: 対象の設定なし（count 0）の protocol を返す。
  if [[ "\${CC_CLAUDE_START_MODE:-}" == preflight ]]; then
    printf '%s\n' '{"protocol_version": 1, "hash": "0000000000000000000000000000000000000000000000000000000000000000", "count": 0, "lines": []}'
  fi
fi
exit 0
DUMMY
  chmod +x "$bin/podman"
  # -b の meta 取得（stage_build_context）を通信なしで通す。本物の取得に頼ると、
  # スナップショットの無い checkout（CI）で一時的な失敗が rc 1 になる（#213）。
  # 呼び出しは curl-calls に残し、テストが取得をスタブ経由で通ったことを確かめる。
  cat > "$bin/curl" <<CURL
#!/bin/sh
# 実 curl と同じく --output 先へ書く（stdout へ出すと再試行時に巻き戻せない）。
printf '%s\\n' "\$*" >> "$root/curl-calls"
while [ "\$#" -gt 0 ]; do
  if [ "\$1" = --output ]; then
    [ "\$#" -ge 2 ] || exit 2
    printf '%s\\n' '{"web":["192.0.2.0/24"],"api":[],"git":[]}' > "\$2" || exit 1
    exit 0
  fi
  shift
done
exit 2
CURL
  chmod +x "$bin/curl"
}

# 環境を env -i で空にしてから HOME・PATH だけを与える（実行者のシェルに
# CLAUDE_CONFIG_DIR・SECRETS_DIR 等が export されていても実環境へ波及させない）。
# 引数は KEY=VALUE でランチャーへ渡す環境変数。結果は out（出力）と rc（終了コード）。
launcher_sandbox_reset_records() {
  rm -f "$root/compose-env" "$root/compose-env0" "$root/compose-args" "$root/compose-calls" "$root"/compose-env.* "$root"/compose-args.* "$root/curl-calls" "$root/pull-calls"
}

run_launcher() {
  launcher_sandbox_reset_records
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "$@" "${SCRIPT_DIR}/c3c" "$proj" 2>&1) && rc=0 || rc=$?
}

# run_launcher の --check 版（同じ環境の隔離、同じプロジェクト）。引数は省略可。
# shellcheck disable=SC2120
run_launcher_check() {
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "$@" "${SCRIPT_DIR}/c3c" --check "$proj" 2>&1) && rc=0 || rc=$?
}

# --check の保護対象を記録する。atime は読むだけでも変わるので比較しない。
# NUL 区切りにより空白・改行を含む名前も扱い、収集失敗を空の一致で隠さない。
snapshot_check_targets() (
  set -o pipefail
  local target
  for target in "$home" "$proj" "${SCRIPT_DIR}/.build-context"; do
    if [[ -e "$target" || -L "$target" ]]; then
      find "$target" -printf '%y %m %U %G %T@ %p -> %l\0' | LC_ALL=C sort -z || return 1
      find "$target" -type f -exec sha256sum --zero -- {} + | LC_ALL=C sort -z || return 1
    else
      printf 'absent %s\0' "$target"
    fi
  done
)

# 保護対象（基点の .claude 以下）だけを記録する（#131）。snapshot_check_targets と
# 同じ属性・同じ NUL 区切りだが、起動台帳・承認記録・ステージングを含めない（拒否経路でも
# 書かれるそれらの差分で、保護対象の不変判定を汚さないため）。引数は基点の .claude。
snapshot_config_ro_targets() (
  set -o pipefail
  local target="$1"
  if [[ -e "$target" || -L "$target" ]]; then
    find "$target" -printf '%y %m %U %G %T@ %p -> %l\0' | LC_ALL=C sort -z || return 1
    find "$target" -type f -exec sha256sum --zero -- {} + | LC_ALL=C sort -z || return 1
  else
    printf 'absent %s\0' "$target"
  fi
)

# 起動前から不正な型の保護対象が 1 つだけある基点を作り直す（#131）。
# 引数: $1=基点、$2=保護対象名、$3=種別（file / dir / link / linkfile / dangling）。
# 先行する保護対象は欠落のままにし、symlink の実体は .claude の外へ置く（snapshot に混ぜない）。
config_ro_fixture_setup() {
  local base="$1" name="$2" kind="$3"
  rm -rf "$base" || return 1
  mkdir -p "$base/.claude" || return 1
  printf '{}\n' > "$base/.claude.json" || return 1
  case "$kind" in
    file) printf 'gitdir: %s\n' "$base/elsewhere/.git" > "$base/.claude/$name" ;;
    dir) mkdir -p "$base/.claude/$name" ;;
    link) mkdir -p "$base/link-target-dir" && ln -s ../link-target-dir "$base/.claude/$name" ;;
    linkfile) printf 'x\n' > "$base/link-target-file" && ln -s ../link-target-file "$base/.claude/$name" ;;
    dangling) ln -s ../missing-target "$base/.claude/$name" ;;
    *) return 1 ;;
  esac
}

# 置き場を写し（とその中の .build-context/）ごと消す。
launcher_sandbox_cleanup() {
  rm -rf "$root" || check "試験の置き場を消す" false
}

# 基点の .claude.json の欠落・型違いを compose より前に止める（#159）。podman は bind source が
# 無いと空のディレクトリを作り、イメージ内の通常ファイル /home/node/.claude.json へのマウントが
# rc=126 で分かりにくく失敗する。通常ファイルとそれへの symlink は通す。ガードと 13 項目の準備と
# compose が同じ基点（論理 cd の後の pwd -P）を見ることも、symlink と .. の組み合わせで確かめる。
# shellcheck disable=SC2016  # bash -c の検証式は親で展開せず、位置引数を子シェル内で評価する
run_claude_json_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR"
  launcher_sandbox_init
  local j_base="$root/cj" j_case j_kind j_expect j_mode
  while IFS='|' read -r j_case j_kind j_expect; do
    for j_mode in run check; do
      rm -rf "$j_base"; mkdir -p "$j_base/.claude"
      case "$j_kind" in
        missing) ;;
        dangling) ln -s missing-target.json "$j_base/.claude.json" ;;
        dir) mkdir "$j_base/.claude.json" ;;
        fifo) mkfifo "$j_base/.claude.json" ;;
        linkdir) mkdir -p "$root/cj-dir-target" && ln -s "$root/cj-dir-target" "$j_base/.claude.json" ;;
      esac
      if [[ "$j_mode" == run ]]; then
        run_launcher CLAUDE_CONFIG_DIR="$j_base"
      else
        # run_launcher_check は記録をリセットしないので、直前の run の記録を持ち越さない
        launcher_sandbox_reset_records
        run_launcher_check CLAUDE_CONFIG_DIR="$j_base"
      fi
      check "J: $j_case は ERROR で止まる（$j_mode、rc=$rc）" \
        bash -c '[ "$1" -ne 0 ] && printf "%s" "$2" | grep -F "ERROR" | grep -F ".claude.json" | grep -qF "$3"' \
          _ "$rc" "$out" "$j_expect"
      check "J: $j_case は compose を呼ばない（$j_mode）" [ ! -e "$root/compose-calls" ]
      check "J: $j_case は 13 項目を作らない（$j_mode）" [ ! -e "$j_base/.claude/hooks" ]
      if [[ "$j_mode" == check ]]; then
        check "J: $j_case は --check の結果を FAIL にする" \
          bash -c 'printf "%s" "$1" | grep -qF "→ 結果: FAIL"' _ "$out"
      fi
      printf '%s\n' "$out" >> "$LOG_FILE"
    done
  done <<'JCASES'
J1 欠落|missing|がありません
J2 壊れた symlink|dangling|壊れた symlink
J3 ディレクトリ|dir|ディレクトリです
J4 FIFO|fifo|通常ファイルではありません
J5 ディレクトリへの symlink|linkdir|リンク先がディレクトリです
JCASES

  # 成功: 通常ファイルと、通常ファイルへの symlink は通り、compose に届く。
  for j_kind in file link; do
    rm -rf "$j_base"; mkdir -p "$j_base/.claude"
    if [[ "$j_kind" == file ]]; then
      printf '{}\n' > "$j_base/.claude.json"
    else
      printf '{}\n' > "$root/real-claude.json"
      ln -s "$root/real-claude.json" "$j_base/.claude.json"
    fi
    run_launcher CLAUDE_CONFIG_DIR="$j_base"
    check "J: .claude.json が $j_kind なら compose に届く（rc=$rc）" \
      bash -c '[ "$1" -eq 0 ] && [ -e "$2/compose-calls" ] && ! printf "%s" "$3" | grep -F "ERROR" | grep -qF ".claude.json"' \
        _ "$rc" "$root" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done

  # 基点の一致: <root>/lk は別の場所を指す symlink。<root>/lk/../cfgL は、論理解決では <root>/cfgL、
  # 物理解決では <root>/phys/cfgL。-d は元の綴りを物理解決するので両方にディレクトリを作る。
  # 期待する基点は論理側（今の規則）。.claude.json を論理側だけに置けば通り、物理側だけなら止まる。
  # 実装は pwd -P の値を出す。root は launcher_sandbox_init が実体のパスにするので同じ値になるが、局所の守りとして実体で照合する
  local j_real_root
  j_real_root="$(cd "$root" && pwd -P)"
  mkdir -p "$root/phys/sub" "$root/phys/cfgL/.claude" "$root/cfgL/.claude"
  ln -sfn "$root/phys/sub" "$root/lk"
  printf '{}\n' > "$root/cfgL/.claude.json"
  run_launcher CLAUDE_CONFIG_DIR="$root/lk/../cfgL"
  check "J: symlink と .. の基点は論理側の .claude.json を見て通る（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && grep -qxF "CLAUDE_CONFIG_DIR=$3/cfgL" "$2/compose-env" && [ -d "$2/cfgL/.claude/hooks" ] && [ ! -e "$2/phys/cfgL/.claude/hooks" ]' \
      _ "$rc" "$root" "$j_real_root"
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -f "$root/cfgL/.claude.json"; printf '{}\n' > "$root/phys/cfgL/.claude.json"
  rm -rf "$root/cfgL/.claude" "$root/phys/cfgL/.claude"; mkdir -p "$root/cfgL/.claude" "$root/phys/cfgL/.claude"
  run_launcher CLAUDE_CONFIG_DIR="$root/lk/../cfgL"
  check "J: symlink と .. の基点で物理側にだけ .claude.json があれば止まる（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && [ ! -e "$2/compose-calls" ] && printf "%s" "$3" | grep -F "ERROR" | grep -qF "$4/cfgL/.claude.json"' \
      _ "$rc" "$root" "$out" "$j_real_root"
  printf '%s\n' "$out" >> "$LOG_FILE"

  rm -rf "$j_base"
  launcher_sandbox_cleanup
}

# コンテナの中の Claude Code の記録の置き場をプロジェクトごとに分ける（#241）。launcher は PROJECT_NAME を
# C3C_CLAUDE_PROJECT_DIR_NAME として compose に渡し（.c3c/env とシェル環境の同名の値は使わない）、
# CLAUDE_CONFIG_DIR を設定したコンテナの Claude Code が .claude.json を読む重ねマウント先
# <基点>/.claude/.claude.json を用意する。不正な型なら 13 項目を作る前に止め、--check は作らない。
# shellcheck disable=SC2016  # bash -c の検証式は親で展開せず、位置引数を子シェル内で評価する
run_project_dir_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR"
  launcher_sandbox_init
  local n_name n_base="$root/pd" n_case n_kind n_mode n_snap_ok

  # N1: 渡る名前は launcher が出す PROJECT_NAME（<basename>-<8 字>）と同じ
  run_launcher
  n_name=$(printf '%s\n' "$out" | sed -n 's/^PROJECT: //p')
  check "N1: compose に C3C_CLAUDE_PROJECT_DIR_NAME=PROJECT_NAME が渡る（rc=$rc、$n_name）" \
    bash -c '[ "$1" -eq 0 ] && [[ "$2" =~ ^proj-[0-9a-f]{8}$ ]] && grep -qxF "C3C_CLAUDE_PROJECT_DIR_NAME=$2" "$3/compose-env"' \
      _ "$rc" "$n_name" "$root"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # N2: .c3c/env とシェル環境の同名の値は使わない
  mkdir -p "$proj/.c3c"
  printf 'C3C_CLAUDE_PROJECT_DIR_NAME=evil\n' > "$proj/.c3c/env"
  run_launcher
  check "N2: .c3c/env の C3C_CLAUDE_PROJECT_DIR_NAME を使わない（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && grep -qxF "C3C_CLAUDE_PROJECT_DIR_NAME=$2" "$3/compose-env"' _ "$rc" "$n_name" "$root"
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -rf "$proj/.c3c"
  run_launcher C3C_CLAUDE_PROJECT_DIR_NAME=evil
  check "N2: シェル環境の C3C_CLAUDE_PROJECT_DIR_NAME を使わない（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && grep -qxF "C3C_CLAUDE_PROJECT_DIR_NAME=$2" "$3/compose-env"' _ "$rc" "$n_name" "$root"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # N3: マウント先が無ければ空の通常ファイルを作り、作成を INFO で示す（既定の基点 = HOME）
  rm -f "$home/.claude/.claude.json"
  run_launcher
  check "N3: 既定の基点にマウント先を空で作る（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && [ -f "$2/.claude/.claude.json" ] && [ ! -L "$2/.claude/.claude.json" ] && [ ! -s "$2/.claude/.claude.json" ] \
      && printf "%s" "$3" | grep -F "INFO" | grep -qF "$2/.claude/.claude.json を .claude.json の重ねマウント先として作成しました"' \
      _ "$rc" "$home" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # 既にある通常ファイルの中身は変えず、作成の INFO も出さない
  printf 'keep\n' > "$home/.claude/.claude.json"
  run_launcher
  check "N3: 既存のマウント先の中身を変えず、作成の INFO を出さない（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && [ "$(cat "$2/.claude/.claude.json")" = keep ] && ! printf "%s" "$3" | grep -qF "重ねマウント先として作成しました"' \
      _ "$rc" "$home" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # N4: CLAUDE_CONFIG_DIR を設定した基点でも、その基点の .claude/.claude.json を作る
  rm -rf "$n_base"; mkdir -p "$n_base/.claude"; printf '{}\n' > "$n_base/.claude.json"
  run_launcher CLAUDE_CONFIG_DIR="$n_base"
  check "N4: CLAUDE_CONFIG_DIR の基点にマウント先を作る（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && [ -f "$2/.claude/.claude.json" ] && [ ! -s "$2/.claude/.claude.json" ]' _ "$rc" "$n_base"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # N5: 不正な型は 13 項目を作る前に止まり、compose を呼ばない。--check も失敗し、書き込まない
  while IFS='|' read -r n_case n_kind; do
    for n_mode in run check; do
      rm -rf "$n_base"; mkdir -p "$n_base/.claude"; printf '{}\n' > "$n_base/.claude.json"
      case "$n_kind" in
        link) printf '{}\n' > "$n_base/link-target.json" && ln -s ../link-target.json "$n_base/.claude/.claude.json" ;;
        dangling) ln -s ../missing-target.json "$n_base/.claude/.claude.json" ;;
        dir) mkdir "$n_base/.claude/.claude.json" ;;
        fifo) mkfifo "$n_base/.claude/.claude.json" ;;
      esac
      n_snap_ok=1
      snapshot_config_ro_targets "$n_base/.claude" > "$root/n-before" 2>> "$LOG_FILE" || n_snap_ok=0
      launcher_sandbox_reset_records
      if [[ "$n_mode" == run ]]; then
        run_launcher CLAUDE_CONFIG_DIR="$n_base"
      else
        run_launcher_check CLAUDE_CONFIG_DIR="$n_base"
      fi
      snapshot_config_ro_targets "$n_base/.claude" > "$root/n-after" 2>> "$LOG_FILE" || n_snap_ok=0
      check "N5: $n_case は ERROR で止まる（$n_mode、rc=$rc）" \
        bash -c '[ "$1" -ne 0 ] && printf "%s" "$2" | grep -F "ERROR" | grep -F ".claude/.claude.json" | grep -qF "重ねマウント先"' _ "$rc" "$out"
      check "N5: $n_case は compose を呼ばない（$n_mode）" [ ! -e "$root/compose-calls" ]
      check "N5: $n_case は基点の .claude を変えない（13 項目も作らない、$n_mode）" \
        bash -c '[ "$1" -eq 1 ] && cmp -s "$2" "$3"' _ "$n_snap_ok" "$root/n-before" "$root/n-after"
      if [[ "$n_mode" == check ]]; then
        check "N5: $n_case は --check の結果を FAIL にする" bash -c 'printf "%s" "$1" | grep -qF "→ 結果: FAIL"' _ "$out"
      fi
      printf '%s\n' "$out" >> "$LOG_FILE"
    done
  done <<'NCASES'
N5a 有効な symlink|link
N5b dangling symlink|dangling
N5c ディレクトリ|dir
N5d FIFO|fifo
NCASES

  # N6: --check はマウント先を作らずに WARN し、記録の置き場を INFO で示す
  rm -rf "$n_base"; mkdir -p "$n_base/.claude"; printf '{}\n' > "$n_base/.claude.json"
  n_snap_ok=1
  snapshot_config_ro_targets "$n_base/.claude" > "$root/n-before" 2>> "$LOG_FILE" || n_snap_ok=0
  run_launcher_check CLAUDE_CONFIG_DIR="$n_base"
  snapshot_config_ro_targets "$n_base/.claude" > "$root/n-after" 2>> "$LOG_FILE" || n_snap_ok=0
  check "N6: --check は無いマウント先を WARN する（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && printf "%s" "$2" | grep -F "[WARN]" | grep -qF "$3/.claude/.claude.json がありません（通常起動時に .claude.json の重ねマウント先として作られます）"' \
      _ "$rc" "$out" "$n_base"
  check "N6: --check はマウント先を作らない" bash -c '[ "$1" -eq 1 ] && cmp -s "$2" "$3" && [ ! -e "$4/.claude/.claude.json" ]' \
    _ "$n_snap_ok" "$root/n-before" "$root/n-after" "$n_base"
  check "N6: --check は記録の置き場を INFO で示す" \
    bash -c 'printf "%s" "$1" | grep -qxF "[INFO] コンテナの Claude の記録の置き場: $2/.claude/projects/$3/"' _ "$out" "$n_base" "$n_name"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # N7: 基点の .claude 自体が無いときの --check は、新しい WARN も置き場の INFO も出さない
  rm -rf "$n_base"; mkdir -p "$n_base"; printf '{}\n' > "$n_base/.claude.json"
  run_launcher_check CLAUDE_CONFIG_DIR="$n_base"
  check "N7: .claude が無い基点の --check は新しい WARN と置き場の INFO を出さない（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && ! printf "%s" "$2" | grep -qF "重ねマウント先" && ! printf "%s" "$2" | grep -qF "記録の置き場" && [ ! -e "$3/.claude" ]' \
      _ "$rc" "$out" "$n_base"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # N9: 作成の直後にもう一度型を検査する（作成と検査の間の置き換えへの防御）。関数を抽出し、
  # 型検査を「作成の後は不正」と答える stub に替えて、作成の前後で 2 回呼ばれ、後の失敗で止まることを見る。
  local fn n_got
  fn=$(sed -n '/^prepare_claude_json_mountpoint()/,/^}/p' "${SCRIPT_DIR}/c3c")
  check "N9: prepare_claude_json_mountpoint() を抽出できる" [ -n "$fn" ]
  rm -rf "$n_base"; mkdir -p "$n_base/.claude"
  n_got=$(bash -uo pipefail -c "$fn"'
CHECK_MODE=0; PROJECT_NAME=x; CLAUDE_CONFIG_BASE_REAL="$1"
guard_fail() { printf "%s\n" "$@" >&2; exit 1; }
guard_warn() { :; }
resolve_claude_config_base() { return 0; }
validate_claude_json_mountpoint() {
  if [[ -e "$1/.claude.json" ]]; then echo after; return 1; fi
  echo before; return 0
}
prepare_claude_json_mountpoint; echo "rc=$?"' _ "$n_base" 2>/dev/null) || true
  check "N9: 作成の前後で型を検査し、作成の後の不正で止まる（$(printf '%s' "$n_got" | tr '\n' ' ')）" \
    [ "$(printf '%s' "$n_got" | tr '\n' ' ')" = "before after rc=1" ]

  rm -rf "$n_base"
  launcher_sandbox_cleanup
}

# ランチャーテストの実行入口。通常実行と --launcher-only の双方がこの関数をちょうど
# 1 回呼ぶ（個別テスト関数を直接呼ばない。呼び出しがここに一本化されていないと、
# 入口を増やしたときに一方からだけ新テストが漏れる）。
run_launcher_tests() {
  log "## ランチャー（c3c）のガード検証（ダミー podman、実 podman 不要）"
  launcher_tmp_root_guard || { log ""; return; }
  run_config_ro_launcher_tests
  run_claude_json_launcher_tests
  run_project_dir_launcher_tests
  run_plugins_alias_launcher_tests
  run_instruction_mount_launcher_tests
  run_home_mount_launcher_tests
  run_ipv6_launcher_tests
  check "IPv6 のルール・entrypoint テスト" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_ipv6_*.py" -v
  check "通信待ちの上限・再試行・スナップショット保護" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_network_timeouts.py" -v
  check "外部の APT 取得元の鍵の照合（指紋の集合・形式・失敗時に書かない・https だけ）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_install_apt_sources.py" -v
  check "upgrade の層の前後の境界のファイルの照合" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_check_boundary_files.py" -v
  check "定期更新の診断状態・ログ上限" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_refresh_monitor.py" -v
  check "コンテナ側のファイルが旧名のパス・env キー・label を参照しない（改名 第 2 段）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_container_paths.py" -v
  check "lint の Markdown のアンカーの検査（GitHub の見出しの id・重複の番号・コードの中を読まない・相対パス・外のリンクを見ない）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_md_anchors.py" -v
  check "欠落プロジェクトの限定清掃・残存イメージ診断" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_project_images.py" -v
  check "旧 state の検出と案内（読まない・移さない・消さない、mv -T の案内）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_legacy_state.py" -v
  check "Claude project 設定ゲート helper（全体 hash・停止条件・判定不能・verify）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_claude_project_audit.py" -v
  check "launcher の検査用コンテナと起動の身元情報（.c3c の途中の変更・symlink の張り替えの検出）" env PYTHONDONTWRITEBYTECODE=1 python3 "${SCRIPT_DIR}/tests/run-unittest-parallel.py" test_launch_preflight
  check "Claude の project 設定ゲート（対象判定・label・preflight・TOFU 承認・atomic 記録・env 非参照・clean）" env PYTHONDONTWRITEBYTECODE=1 python3 "${SCRIPT_DIR}/tests/run-unittest-parallel.py" test_claude_project_launch
  check "c3c の内部の変数の名前の一覧（代入される名前との一致・親の名前を含めない・#292）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_c3c_internal_names.py" -v
  check "c3c 入口（symlink 解決・旧名 symlink の同一契約・parser・CLI 無指定は Claude・本 run 終了コード保持・残った記録の案内と全消し）" env PYTHONDONTWRITEBYTECODE=1 python3 "${SCRIPT_DIR}/tests/run-unittest-parallel.py" test_c3c_launch
  check "重なりの表と、c3c が比べる組・結果・compose の bind の一致（#369）" env PYTHONDONTWRITEBYTECODE=1 python3 "${SCRIPT_DIR}/tests/run-unittest-parallel.py" test_overlap_table
  check "c3c が自分で使う場所（起動台帳・ビルドの材料の置き場・checkout の固定ファイル）の symlink を使わない" env PYTHONDONTWRITEBYTECODE=1 python3 "${SCRIPT_DIR}/tests/run-unittest-parallel.py" test_own_places
  check "設定ディレクトリの選択（.c3c/旧名/なし/二重配置/型不正・symlink、check の継続と無書込、clean の独立、新旧配置の hash 同一）と Node/Codex の既定ビルド入力（同梱 default・project pin・空 opt-out・npm WARNING）" env PYTHONDONTWRITEBYTECODE=1 python3 "${SCRIPT_DIR}/tests/run-unittest-parallel.py" test_c3c_config
  check "entrypoint（CC_AGENT は claude だけ・記録の置き場・秘密の export・Claude の起動引数・compose との契約）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_entrypoint.py" -v
  check "entrypoint の Claude project 設定ゲート（preflight の fd3 分離・enum・再照合・TTY 確認・秘密より前）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_claude_project_entrypoint.py" -v
  check "Codex 同梱 bubblewrap の解決（npm の nested/hoisted/legacy・x64/arm64・欠落/実行不能/target 外/help 4 項目の fail-closed）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_codex_bwrap.py" -v
  check "Codex 起動口（同梱 bubblewrap の PATH 先頭化・冪等・空 PATH・引数と終了コードの透過・欠落/dangling/実行不能の fail-closed・Dockerfile.claude との固定値一致）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_codex_launcher.py" -v
  check "test-build.sh の check() が unittest の skip（試験の名前と理由）を端末に出す（#323）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_test_build_check.py" -v
  check "試験の仮の置き場の正規化・固定のマウント先の判定・ランチャーの段の入口の守り（#288）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_test_build_tmp_root.py" -v
  check "テスト用イメージの名前・印・--clean の対象と、試験の写しへの隔離（#346・#351）" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "${SCRIPT_DIR}/tests" -p "test_test_build_images.py" -v
  check "実コンテナ検証の後始末（自分のものだけを消す・試験と同じ podman・途中で止めたとき・画面の詰まり）" env PYTHONDONTWRITEBYTECODE=1 python3 "${SCRIPT_DIR}/tests/run-unittest-parallel.py" test_runtime_cleanup
  check "lint の compose config 検査（provider 差: 短縮 / long syntax、:ro と TTY 無効）" bash "${SCRIPT_DIR}/tests/test-lint-compose-checks.sh"
  check "lint の ruff の検査（無い・必須・版違い・版の読み取り・引数・終了コード・対象の集め方・配線）" bash "${SCRIPT_DIR}/tests/test-lint-ruff.sh"
  check "lint の公開の文書の検査（ホストのパスの決め打ちの形・行ごと・docs/ の全体・docs/superpowers を塞ぐ・未追跡も見る・gitignore と外と symlink は見ない・名前の表示・自分を引用しても当たらない・git の外と読めない所があるときは落ちる・配線）" bash "${SCRIPT_DIR}/tests/test-lint-public-host-paths.sh"
  run_base_image_launcher_tests
  run_codex_dir_launcher_tests
  run_env_file_launcher_tests
  run_env_exclusion_launcher_tests
  run_clean_ledger_launcher_tests
  run_missing_directory_launcher_tests
  run_ledger_newline_launcher_tests
  run_resolve_newline_launcher_tests
  run_allowed_ports_tests
  check "許可ドメインの入力検証とDNS解決前の拒否" bash "${SCRIPT_DIR}/tests/test-allowed-domains.sh"
  check "DNS 応答の除外・継続・エラー処理" bash "${SCRIPT_DIR}/tests/test-refresh-domains.sh"
  check "DNS ルールの更新順序・世代非更新・期限切れ削除" bash "${SCRIPT_DIR}/tests/test-domain-rule-lifecycle.sh"
  check "ファイアウォール初期化のルールの組み立て（固定入力）" bash "${SCRIPT_DIR}/tests/test-firewall-init-trace.sh"
  check "GitHub meta の検査（validate-build-input.sh と init-firewall.sh の判定の一致）" bash "${SCRIPT_DIR}/tests/test-github-meta-agreement.sh"
  log ""
}

# .c3c/env の非混入確認（ランタイム設定はビルド時に焼き込まない）。
# 模倣コピーではなく c3c 本体の stage_build_context() を実際に実行させて検証し、
# ステージング結果（写しの .build-context/<project>/）に env が無いことを見る。
# こうすることで、本体のステージングループが将来ワイルドカード化されるリグレッションを
# 実地で検出できる（コピー処理を模倣するだけのテストは本体が壊れても検知できない）。
# shellcheck disable=SC2016  # bash -c の検証式は親で展開せず、位置引数を子シェル内で評価する
run_env_exclusion_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR" ctx
  launcher_sandbox_init
  mkdir -p "$proj/.c3c"
  printf '[user]\n\tname = dummy\n' > "$root/dummy-gitconfig"
  printf 'GITCONFIG_FILE=%s\n' "$root/dummy-gitconfig" > "$proj/.c3c/env"
  # 他のランチャーテストと同じく env -i で隔離する。隔離しないと record_project_in_ledger() が
  # 実ユーザーの $HOME の起動台帳に一時パスを 1 行残す（#59）。
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" -b "$proj" 2>&1) && rc=0 || rc=$?
  ctx=$(sed -n 's/^BUILD_CONTEXT_DIR=//p' "$root/compose-env.1" 2>/dev/null)
  check ".c3c/env を置いたプロジェクトの -b が、写しの中のビルドコンテキストへ写す（rc=$rc）" \
    bash -c '[ "$1" = 0 ] && [[ "$2" == "$3/.build-context/"* ]] && [ -f "$2/entrypoint.sh" ]' _ "$rc" "$ctx" "$SCRIPT_DIR"
  check ".c3c/env がビルドコンテキストに含まれない" \
    bash -c '[ -d "$1" ] && found=$(find "$1" -name env) && [ -z "$found" ]' _ "$ctx"
  # 起動台帳は隔離 HOME 側に書かれ、実台帳（実ユーザーの ~/.local/state）には触れない（#59）
  check "起動台帳の記録が隔離 HOME に閉じる" grep -qxF -- "$proj" "$home/.local/state/c3c/projects"
  printf '%s\n' "$out" >> "$LOG_FILE"
  launcher_sandbox_cleanup
}

# --clean 後も台帳を 600 に保ち、対象以外の行を失わない（#52）。
# 実ランチャーを使い、HOME と podman は既存のテスト用隔離環境に閉じる。
# bash -c の検証式は親で展開せず、位置引数を子シェル内で評価する。
# shellcheck disable=SC2016
run_clean_ledger_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR"
  launcher_sandbox_init
  local ledger="$home/.local/state/c3c/projects" mask
  run_launcher
  check "起動時に対象を台帳へ記録する（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && grep -qxF -- "$2" "$3" && [ "$(stat -c %a "$3")" = 600 ]' _ "$rc" "$proj" "$ledger"
  printf '%s\n' "$out" >> "$LOG_FILE"

  mkdir -p "$(dirname "$ledger")"
  for mask in 000 002 022; do
    printf '%s\n' "$root/other project" "$proj" "$root/last-project" > "$ledger"
    chmod 600 "$ledger"
    out=$(umask "$mask"; env -i HOME="$home" PATH="$bin:$PATH" \
      "${SCRIPT_DIR}/c3c" --clean "$proj" 2>&1) && rc=0 || rc=$?
    printf '%s\n' "$root/other project" "$root/last-project" > "$root/expected-ledger"
    check "umask $mask: clean 後の台帳は600、対象行だけ除去（rc=$rc）" \
      bash -c '[ "$1" -eq 0 ] && [ "$(stat -c %a "$2")" = 600 ] && cmp -s "$2" "$3" && [ ! -e "$2.tmp" ] && [[ "$4" != *"改行が含まれるため"* ]]' _ "$rc" "$ledger" "$root/expected-ledger" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done

  printf '%s\n' "$proj" > "$ledger"
  out=$(umask 002; env -i HOME="$home" PATH="$bin:$PATH" \
    "${SCRIPT_DIR}/c3c" --clean "$proj" 2>&1) && rc=0 || rc=$?
  check "最後の対象を clean すると空の600台帳を残す（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && [ -f "$2" ] && [ ! -s "$2" ] && [ "$(stat -c %a "$2")" = 600 ]' _ "$rc" "$ledger"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # root でも確実に失敗するよう、権限設定だけを失敗させる。
  # --clean の chmod は台帳の一時ファイルだけ。ダミーはこのケース後に除去する。
  printf '%s\n' "$proj" "$root/other project" > "$ledger"
  cp "$ledger" "$root/expected-ledger"
  chmod 600 "$ledger"
  printf '#!/bin/bash\nexit 1\n' > "$bin/chmod"
  chmod +x "$bin/chmod"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" \
    "${SCRIPT_DIR}/c3c" --clean "$proj" 2>&1) && rc=0 || rc=$?
  check "権限設定失敗時は ERROR で停止し元の600台帳を保持（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && cmp -s "$2" "$3" && [ "$(stat -c %a "$2")" = 600 ] && ! compgen -G "$2.tmp*" >/dev/null && [[ "$4" == *"ERROR: 起動台帳の一時ファイル"* ]]' _ "$rc" "$ledger" "$root/expected-ledger" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -f "$bin/chmod"

  # grep が一部出力した後に失敗しても、元台帳を置き換えない（#84）。
  # stdout の実ファイル属性を調べ、書き込み前から600であることも検証する（#85）。
  ln -s "$(command -v grep)" "$bin/real-grep"
  cat > "$bin/grep" <<'SHIM'
#!/bin/bash
if [[ "${!#}" == "$HOME/.local/state/c3c/projects" ]]; then
  stat -Lc %a "/proc/$$/fd/1" > "$HOME/ledger-write-mode"
  case "${LEDGER_TEST_FAILURE:-}" in
    empty) exit 2 ;;
    partial) printf '%s\n' partial-output; exit 2 ;;
  esac
fi
exec real-grep "$@"
SHIM
  chmod +x "$bin/grep"
  local failure
  for failure in empty partial; do
    printf '%s\n' "$proj" "$root/other project" > "$ledger"
    chmod 600 "$ledger"
    cp "$ledger" "$root/expected-ledger"
    out=$(umask 000; env -i HOME="$home" PATH="$bin:$PATH" LEDGER_TEST_FAILURE="$failure" \
      "${SCRIPT_DIR}/c3c" --clean "$proj" 2>&1) && rc=0 || rc=$?
    check "grep $failure 失敗時は元台帳を保持し一時台帳を除去（rc=$rc）" \
      bash -c '[ "$1" -ne 0 ] && cmp -s "$2" "$3" && [ "$(stat -c %a "$2")" = 600 ] && ! compgen -G "$2.tmp*" >/dev/null && [[ "$4" == *"ERROR: 起動台帳"* ]]' _ "$rc" "$ledger" "$root/expected-ledger" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done
  # 旧版の残置 .tmp があっても内容やモードを変更せず、別の一時ファイルを使う。
  ln -s "$(command -v mktemp)" "$bin/real-mktemp"
  cat > "$bin/mktemp" <<'SHIM'
#!/bin/bash
created=$(real-mktemp "$@") || exit 1
stat -c %a "$created" > "$HOME/ledger-create-mode"
printf '%s\n' "$created"
SHIM
  chmod +x "$bin/mktemp"
  printf '%s\n' old-temp > "$ledger.tmp"
  chmod 666 "$ledger.tmp"
  cp "$ledger.tmp" "$root/old-temp"
  printf '%s\n' "$proj" "$root/other project" > "$ledger"
  printf '%s\n' "$root/other project" > "$root/expected-ledger"
  out=$(umask 000; env -i HOME="$home" PATH="$bin:$PATH" \
    "${SCRIPT_DIR}/c3c" --clean "$proj" 2>&1) && rc=0 || rc=$?
  check "旧tmpを再利用せず、生成時・書き込み前・更新後の権限は600（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && [ "$(cat "$2")" = 600 ] && [ "$(cat "$6")" = 600 ] && [ "$(stat -c %a "$3")" = 600 ] && cmp -s "$3" "$4" && cmp -s "$3.tmp" "$5" && [ "$(stat -c %a "$3.tmp")" = 666 ] && ! compgen -G "$3.tmp.*" >/dev/null' _ "$rc" "$home/ledger-write-mode" "$ledger" "$root/expected-ledger" "$root/old-temp" "$home/ledger-create-mode"
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -f "$bin/grep" "$bin/real-grep" "$bin/mktemp" "$bin/real-mktemp" "$ledger.tmp"
  # 作成・置き換え・出力を開く処理の失敗でも元台帳を保持し、残置しない。
  local operation shim_command expected_error
  for operation in mktemp mv open; do
    printf '%s\n' "$proj" "$root/other project" > "$ledger"
    chmod 600 "$ledger"
    cp "$ledger" "$root/expected-ledger"
    shim_command="$operation"
    expected_error='ERROR: 起動台帳'
    if [[ "$operation" == open ]]; then
      expected_error='書き込み用に開けません'
      # chmod の直後に出力先を開けない状態へ変え、root でも open を失敗させる。
      shim_command='chmod'
      cat > "$bin/$shim_command" <<'SHIM'
#!/bin/bash
rm -f -- "${!#}" || exit 1
ln -s "$HOME/missing-dir/ledger" "${!#}"
SHIM
    else
      printf '#!/bin/bash\nexit 1\n' > "$bin/$shim_command"
    fi
    chmod +x "$bin/$shim_command"
    out=$(env -i HOME="$home" PATH="$bin:$PATH" \
      "${SCRIPT_DIR}/c3c" --clean "$proj" 2>&1) && rc=0 || rc=$?
    check "$operation 失敗時は元台帳を保持し一時台帳を除去（rc=$rc）" \
      bash -c '[ "$1" -ne 0 ] && cmp -s "$2" "$3" && [ "$(stat -c %a "$2")" = 600 ] && ! compgen -G "$2.tmp*" >/dev/null && [[ "$4" == *"$5"* ]]' _ "$rc" "$ledger" "$root/expected-ledger" "$out" "$expected_error"
    printf '%s\n' "$out" >> "$LOG_FILE"
    rm -f "$bin/$shim_command"
  done
  launcher_sandbox_cleanup
}

# 存在しない引数で素の cd エラーを出さず、削除済みプロジェクトは台帳の同じ識別で清掃する（#54）。
# shellcheck disable=SC2016
run_missing_directory_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR" missing input kind launched_name ledger original_proj
  launcher_sandbox_init
  original_proj="$proj"
  ledger="$home/.local/state/c3c/projects"
  log "## 存在しない作業ディレクトリと削除後の清掃（#54）"
  # 削除コマンドの対象を記録する。既存のダミーは compose 側の配線を引き続き検査する。
  mv "$bin/podman" "$bin/base-podman"
  cat > "$bin/podman" <<'SHIM'
#!/bin/bash
printf '%s\n' "$@" >> "$HOME/podman-args"
exec "$(dirname "$0")/base-podman" "$@"
SHIM
  chmod +x "$bin/podman"
  missing="$root/missing project"
  printf '通常ファイル\n' > "$root/file"
  for input in "$missing" "$root/file" ''; do
    out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" "$input" 2>&1) && rc=0 || rc=$?
    check "通常起動は不正なディレクトリを ERROR で案内する: '$input'" \
      bash -c '[ "$1" != 0 ] && [[ "$2" == *"ERROR:"* && "$2" != *": cd:"* ]] && [ ! -e "$3/podman-args" ] && [ ! -e "$4" ]' _ "$rc" "$out" "$home" "$ledger"
    out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --clean "$input" 2>&1) && rc=0 || rc=$?
    check "台帳にない不正なパスの clean は削除を始めない: '$input'" \
      bash -c '[ "$1" != 0 ] && [[ "$2" == *"ERROR:"* && "$2" != *": cd:"* ]] && [ ! -e "$3/podman-args" ]' _ "$rc" "$out" "$home"
  done
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --check "$missing" 2>&1) && rc=0 || rc=$?
  check "単一引数の check は既存の FAIL 表示を維持して書き込まない" \
    bash -c '[ "$1" != 0 ] && [[ "$2" == *"[FAIL]"* && "$2" != *": cd:"* ]] && ! grep -Eq "^(rmi|rm|prune|compose|network)$" "$3/podman-args" && [ ! -e "$4" ]' _ "$rc" "$out" "$home" "$ledger"
  rm -f "$home/podman-args"

  for kind in absolute relative symlink logical_cwd logical_parent; do
    mkdir -p "$root/parent/$kind project"
    proj="$root/parent/$kind project"
    if [[ "$kind" == symlink || "$kind" == logical_cwd ]]; then
      ln -s "$root/parent" "$root/$kind-link"
      proj="$root/$kind-link/$kind project"
    fi
    if [[ "$kind" == logical_parent ]]; then
      # link の実体を別階層に置き、.. の論理解決と物理解決の結果を意図的に分ける。
      mkdir -p "$root/nested/deep"
      ln -s "$root/nested/deep" "$root/parent-link"
      launcher_sandbox_reset_records
      out=$(cd "$root/parent-link" && env -i HOME="$home" PATH="$bin:$PATH" PWD="$PWD" \
        "${SCRIPT_DIR}/c3c" "../parent/$kind project" 2>&1) && rc=0 || rc=$?
    else
      run_launcher
    fi
    launched_name=$(sed -n 's/^PROJECT: //p' <<<"$out")
    check "$kind: 起動時の識別と台帳を記録する" \
      bash -c '[ "$1" = 0 ] && [ -n "$2" ] && grep -qxF -- "$3" "$4"' _ "$rc" "$launched_name" "$proj" "$ledger"
    printf '%s\n' "$root/other-project" >> "$ledger"
    mkdir -p "$home/.local/state/c3c/mcp-approvals"
    printf '承認記録\n' > "$home/.local/state/c3c/mcp-approvals/$launched_name"
    printf '保護する別プロジェクト\n' > "$home/.local/state/c3c/mcp-approvals/other"
    printf 'ビルドの残骸\n' > "${SCRIPT_DIR}/.build-context/$launched_name/packages.txt"
    rmdir "$root/parent/$kind project"
    [[ "$kind" != absolute && "$kind" != symlink ]] || rmdir "$root/parent"
    rm -f "$home/podman-args"
    # 別の綴りや改行による複数パターン一致から、記録済みの対象を誤って清掃しない。
    input="$root/unrecorded"$'\n'"$root/other-project"
    [[ "$kind" != symlink ]] || input="$root/parent/$kind project"
    cp "$ledger" "$root/ledger-before-reject"
    out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --clean "$input" 2>&1) && rc=0 || rc=$?
    check "$kind: 台帳と異なる綴りや改行入り引数は削除前に拒否する" \
      bash -c '[ "$1" != 0 ] && [[ "$2" == *"ERROR:"* ]] && [ ! -e "$3/podman-args" ] && cmp -s "$4" "$5"' _ "$rc" "$out" "$home" "$ledger" "$root/ledger-before-reject"
    input="$proj"
    [[ "$kind" == relative ]] && input="./parent/../parent/$kind project/"
    if [[ "$kind" == logical_cwd ]]; then
      out=$(cd "$root/logical_cwd-link" && env -i HOME="$home" PATH="$bin:$PATH" PWD="$PWD" \
        "${SCRIPT_DIR}/c3c" --clean "./$kind project/" 2>&1) && rc=0 || rc=$?
    elif [[ "$kind" == logical_parent ]]; then
      out=$(cd "$root/parent-link" && env -i HOME="$home" PATH="$bin:$PATH" PWD="$PWD" \
        "${SCRIPT_DIR}/c3c" --clean "../parent/$kind project" 2>&1) && rc=0 || rc=$?
    else
      out=$(cd "$root" && env -i HOME="$home" PATH="$bin:$PATH" \
        "${SCRIPT_DIR}/c3c" --clean "$input" 2>&1) && rc=0 || rc=$?
    fi
    check "$kind: 削除後も起動時と同じイメージ・ネットワークを清掃する" \
      bash -c '[ "$1" = 0 ] && grep -qxF "localhost/${2}_claude-auth-workspace" "$3/podman-args" && grep -qxF "${2}_default" "$3/podman-args"' _ "$rc" "$launched_name" "$home"
    check "$kind: 対象の台帳・ビルド・承認だけを除去する" \
      bash -c '! grep -qxF -- "$1" "$2" && grep -qxF -- "$3/other-project" "$2" && [ "$(stat -c %a "$2")" = 600 ] && [ ! -e "$4/.build-context/$5" ] && [ ! -e "$6/.local/state/c3c/mcp-approvals/$5" ] && [ -f "$6/.local/state/c3c/mcp-approvals/other" ]' _ "$proj" "$ledger" "$root" "$SCRIPT_DIR" "$launched_name" "$home"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done
  # cwd の末尾改行をコマンド置換が落とすと、台帳の改行なしの別エントリに一致して誤対象を清掃する（#108）。
  mkdir -p "$root/nl"$'\n'
  printf '%s\n' "$root/nl/victim" >> "$ledger"
  cp "$ledger" "$root/ledger-before-nl"
  rm -f "$home/podman-args"
  out=$(cd "$root/nl"$'\n' && env -i HOME="$home" PATH="$bin:$PATH" PWD="$PWD" \
    "${SCRIPT_DIR}/c3c" --clean victim 2>&1) && rc=0 || rc=$?
  check "cwd 末尾の改行を落として台帳の別エントリを清掃しない" \
    bash -c '[ "$1" != 0 ] && [[ "$2" == *"ERROR:"* ]] && [ ! -e "$3/podman-args" ] && cmp -s "$4" "$5"' _ "$rc" "$out" "$home" "$ledger" "$root/ledger-before-nl"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # cwd が削除済みで環境にも PWD が無いと bash は PWD を初期化しない（空なら空のまま。#110）。相対引数を
  # "/<引数>" に組み立てて台帳の別エントリ（/victim）へ一致させず、素の unbound variable でもなく ERROR で止める。
  mkdir -p "$root/gone"
  printf '%s\n' "/victim" >> "$ledger"
  cp "$ledger" "$root/ledger-before-nopwd"
  rm -f "$home/podman-args"
  out=$(cd "$root/gone" && rmdir "$root/gone" && env -i HOME="$home" PATH="$bin:$PATH" \
    "${SCRIPT_DIR}/c3c" --clean victim 2>&1) && rc=0 || rc=$?
  check "cwd 削除済みで PWD が無い相対引数は台帳照合せず ERROR で止める" \
    bash -c '[ "$1" != 0 ] && [[ "$2" == *"ERROR:"* && "$2" != *"unbound variable"* ]] && [ ! -e "$3/podman-args" ] && cmp -s "$4" "$5"' _ "$rc" "$out" "$home" "$ledger" "$root/ledger-before-nopwd"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # cwd が削除済みだと bash は cd . / .. を成功させ、pwd -L が引数「.」「..」をそのまま返す（#122）。
  # 幽霊名（「.」の sha256 由来 project-cdb4ee2a 等）で清掃・台帳記録・診断を始めず、PWD の有無に
  # 関わらず絶対パスの指定を求めて止める。
  # #126: --check ..、--check --clean-missing .（targets を result.json で置き換える唯一の経路）、
  # 実在する隣への相対パス（bash は削除済み cwd から cd ../sibling を成功させ、pwd -L は相対の
  # ../sibling を返す。2026-09-25 に実測）も同じく止める。
  printf '%s\n' "/victim" > "$ledger"
  cp "$ledger" "$root/ledger-before-dot"
  mkdir -p "$root/sibling"
  for input in "--clean ." "--clean .." "." "--check ." "--check .." "--check --clean-missing ." "--clean ../sibling"; do
    for pwd_env in none stale; do
      read -ra args <<<"$input"
      mkdir -p "$root/gone"
      rm -f "$home/podman-args"
      if [[ "$pwd_env" == stale ]]; then
        out=$(cd "$root/gone" && rmdir "$root/gone" && env -i HOME="$home" PATH="$bin:$PATH" PWD="$root/gone" \
          "${SCRIPT_DIR}/c3c" "${args[@]}" 2>&1) && rc=0 || rc=$?
      else
        out=$(cd "$root/gone" && rmdir "$root/gone" && env -i HOME="$home" PATH="$bin:$PATH" \
          "${SCRIPT_DIR}/c3c" "${args[@]}" 2>&1) && rc=0 || rc=$?
      fi
      check "cwd 削除済み（PWD $pwd_env）の '$input' は幽霊名で進めず止める" \
        bash -c '[ "$1" != 0 ] && [[ "$2" == *"現在のディレクトリを特定できない"* && "$2" != *"project-cdb4ee2a"* && "$2" != *"project-5ec1f7e7"* ]] && ! grep -Eq "^(rmi|rm|prune|compose|network)$" "$3/podman-args" 2>/dev/null && cmp -s "$4" "$5"' _ "$rc" "$out" "$home" "$ledger" "$root/ledger-before-dot"
      printf '%s\n' "$out" >> "$LOG_FILE"
      # #126-4: 解決できない対象の FAIL は check_one_project の 1 行だけにする（ヘルパーの行と二重にしない）
      if [[ "${args[0]}" == --check ]]; then
        check "cwd 削除済み（PWD $pwd_env）の '$input' の FAIL は 1 行" \
          [ "$(printf '%s\n' "$out" | grep -c '^\[FAIL\]')" -eq 1 ]
      fi
    done
  done
  # #126-4: 削除済み cwd でも、絶対パスの対象の診断は消さない（単独・台帳・混在）。
  printf '%s\n' "$original_proj" > "$ledger"
  for input in "--check $original_proj" "--check" "--check . $original_proj" "--check --clean-missing . $original_proj"; do
    read -ra args <<<"$input"
    mkdir -p "$root/gone"
    rm -f "$home/podman-args"
    out=$(cd "$root/gone" && rmdir "$root/gone" && env -i HOME="$home" PATH="$bin:$PATH" PWD="$root/gone" \
      "${SCRIPT_DIR}/c3c" "${args[@]}" 2>&1) && rc=0 || rc=$?
    check "cwd 削除済みでも '$input' は絶対パスの対象を診断する" \
      bash -c 'printf "%s\n" "$1" | grep -qxF "=== $2 ===" && printf "%s\n" "$1" | grep -qF "[OK]   プロジェクトディレクトリ実在: $2" && grep -qxF images "$3/podman-args"' _ "$out" "$original_proj" "$home"
    # #166: 対象への cd とヘルパー起動前の cd / は、削除済み cwd で bash の chdir 警告を出す。この行を足さない。
    check "cwd 削除済みの '$input' は chdir 警告を出さない" \
      bash -c '! printf "%s\n" "$1" | grep -q "^chdir:"' _ "$out"
    if [[ "$input" == *" . "* ]]; then
      check "cwd 削除済みの '$input' は . の FAIL を 1 行だけ出し、rc≠0" \
        bash -c '[ "$1" -ne 0 ] && [ "$(printf "%s\n" "$2" | grep -c "^\[FAIL\] 現在のディレクトリを特定できない")" -eq 1 ] && ! printf "%s\n" "$2" | grep -qF "イメージ診断・清掃に失敗" && ! printf "%s\n" "$2" | grep -qF "清掃診断の結果を読み取れません"' _ "$rc" "$out"
    fi
    printf '%s\n' "$out" >> "$LOG_FILE"
  done
  proj="$original_proj"
  launcher_sandbox_cleanup
}

# パスに改行があっても起動台帳とほかのプロジェクトを巻き込まず、末尾の改行を落として改行の無い
# 同名のディレクトリと取り違えない（#308）。grep -F は改行を複数の語として扱い、コマンド置換は
# 末尾の改行を落とす。c3c を呼ぶ直前に毎回 podman-args を消す（shim は追記するため）。
# shellcheck disable=SC2016
run_ledger_newline_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR" ledger d n1 na nc nl n4 n5 fn got
  local rmi_awk='p=="rmi" && $0==img {f=1} {p=$0} END {exit !f}'
  launcher_sandbox_init
  ledger="$home/.local/state/c3c/projects"
  mkdir -p "$(dirname "$ledger")" "$home/.local/state/c3c/mcp-approvals"
  log "## パスに改行があるときの起動台帳と識別（#308）"
  mv "$bin/podman" "$bin/base-podman"
  cat > "$bin/podman" <<'SHIM'
#!/bin/bash
printf '%s\n' "$@" >> "$HOME/podman-args"
exec "$(dirname "$0")/base-podman" "$@"
SHIM
  chmod +x "$bin/podman"

  # T1: 途中に改行がある実在パスの --clean は台帳に触れず、自分のイメージは清掃する。
  d="$root/one"$'\n'"$root/two"
  mkdir -p "$d"
  printf '%s\n' "$root/one" "$root/two" "$root/keep" > "$ledger"
  chmod 600 "$ledger"
  cp "$ledger" "$root/ledger-t1"
  rm -f "$home/podman-args"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --clean "$d" 2>&1) && rc=0 || rc=$?
  n1=$(sed -n 's/^PROJECT: //p' <<<"$out")
  check "改行を含む実在パスの clean は台帳に触れない（#308）" \
    bash -c '[ "$1" -eq 0 ] && cmp -s "$2" "$3" && [[ "$4" == *"WARNING: 対象のパスに改行が含まれるため、起動台帳（1 行に 1 つのパス）には触れずに飛ばします"* ]] && ! compgen -G "$2.tmp*" >/dev/null' \
    _ "$rc" "$ledger" "$root/ledger-t1" "$out"
  check "改行を含む実在パスの clean も自分のイメージは清掃する（#308）" \
    bash -c '[ -n "$1" ] && awk -v img="localhost/${1}_claude-auth-workspace" "$2" "$3" && grep -qxF prune "$3"' \
    _ "$n1" "$rmi_awk" "$home/podman-args"
  printf '%s\n' "$out" >> "$LOG_FILE"
  { echo "rc=$rc"; diff "$root/ledger-t1" "$ledger"; } >> "$LOG_FILE" 2>&1 || true

  # T1b: 標準エラー出力が閉じていても、WARNING の書き込みの失敗で清掃を止めない。
  cp "$root/ledger-t1" "$ledger"
  rm -f "$home/podman-args"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --clean "$d" 2>&-) && rc=0 || rc=$?
  check "標準エラー出力が閉じていても改行を含む実在パスの clean は最後まで進む（#308）" \
    bash -c '[ "$1" -eq 0 ] && grep -qxF prune "$2" && cmp -s "$3" "$4"' \
    _ "$rc" "$home/podman-args" "$ledger" "$root/ledger-t1"
  printf '%s\n' "$out" >> "$LOG_FILE"
  { echo "rc=$rc"; diff "$root/ledger-t1" "$ledger"; } >> "$LOG_FILE" 2>&1 || true

  # T2: 途中に改行がある実在パスの通常起動は台帳に記録しない（割って書かない）。
  printf '%s\n' "$root/keep" > "$ledger"
  chmod 600 "$ledger"
  cp "$ledger" "$root/ledger-t2"
  rm -f "$home/podman-args"
  proj="$d"; run_launcher
  check "改行を含む実在パスの通常起動は台帳に記録しない（#308）" \
    bash -c '[ "$1" -eq 0 ] && cmp -s "$2" "$3" && [[ "$4" == *"WARNING: 対象のパスに改行が含まれるため、起動台帳（1 行に 1 つのパス）に記録しません。"* ]]' \
    _ "$rc" "$ledger" "$root/ledger-t2" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  { echo "rc=$rc"; diff "$root/ledger-t2" "$ledger"; } >> "$LOG_FILE" 2>&1 || true

  # T2b: 通常起動の全体は台帳の後のほかの出力で止まるので、記録の関数だけを抜き出して確かめる。
  cp "$root/ledger-t2" "$ledger"
  fn=$(sed -n '/^record_project_in_ledger()/,/^}/p' "${SCRIPT_DIR}/c3c")
  check "T2b: record_project_in_ledger() を抽出できる" [ -n "$fn" ]
  got=$(bash -euo pipefail -c "$fn"'
CC_STATE_DIR="$1"; CC_LEDGER_FILE="$1/projects"; WORKING_DIR="$2"
record_project_in_ledger 2>&-; echo reached' _ "$(dirname "$ledger")" "$d") || true
  check "標準エラー出力が閉じていても改行を含むパスの台帳の記録は止まらずに戻る（#308）" \
    bash -c '[ "$1" = reached ] && cmp -s "$2" "$3"' _ "$got" "$ledger" "$root/ledger-t2"
  { echo "got=$got"; diff "$root/ledger-t2" "$ledger"; } >> "$LOG_FILE" 2>&1 || true

  # T2c: 改行を含むパスでも、台帳の判定より前に state ディレクトリを 700 で作る（判定を mkdir -p より前へ動かす回帰を見る。#340）。
  bash -euo pipefail -c "$fn"'
CC_STATE_DIR="$1"; CC_LEDGER_FILE="$1/projects"; WORKING_DIR="$2"
record_project_in_ledger 2>/dev/null' _ "$root/t2c-state" "$d" || true
  check "改行を含むパスでも、台帳の判定の前に state ディレクトリを 700 で作る（#308）" \
    bash -c '[ -d "$1" ] && [ "$(stat -c %a "$1")" = 700 ] && [ ! -e "$2" ]' _ "$root/t2c-state" "$root/t2c-state/projects"

  # T3: 名前の末尾が改行のディレクトリを、改行の無い同名（a）と取り違えない。
  mkdir -p "$root/a/.c3c" "$root/a"$'\n'
  rm -f "$home/podman-args"
  proj="$root/a"; run_launcher
  na=$(sed -n 's/^PROJECT: //p' <<<"$out")
  check "末尾改行の対照: 改行の無い同名の通常起動は台帳に記録し WARNING を出さない（#308）" \
    bash -c '[ "$1" -eq 0 ] && [ -n "$2" ] && grep -qxF -- "$3" "$4" && [[ "$5" != *"改行が含まれるため"* ]]' \
    _ "$rc" "$na" "$root/a" "$ledger" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  printf '承認記録\n' > "$home/.local/state/c3c/mcp-approvals/$na"
  cp "$ledger" "$root/ledger-t3"
  rm -f "$home/podman-args"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --clean "$root/a"$'\n' 2>&1) && rc=0 || rc=$?
  nc=$(sed -n 's/^PROJECT: //p' <<<"$out")
  check "末尾が改行のディレクトリを改行の無い同名と取り違えて清掃しない（#308）" \
    bash -c '[ "$1" -eq 0 ] && [ -n "$2" ] && [ "$2" != "$3" ] && awk -v img="localhost/${2}_claude-auth-workspace" "$4" "$5" && ! grep -qxF "localhost/${3}_claude-auth-workspace" "$5" && [ -f "$6/$3" ] && cmp -s "$7" "$8"' \
    _ "$rc" "$nc" "$na" "$rmi_awk" "$home/podman-args" "$home/.local/state/c3c/mcp-approvals" "$ledger" "$root/ledger-t3"
  printf '%s\n' "$out" >> "$LOG_FILE"
  { echo "rc=$rc na=$na nc=$nc"; diff "$root/ledger-t3" "$ledger"; } >> "$LOG_FILE" 2>&1 || true
  # プロジェクト名の独立の計算（#340）: basename を整えた名前と、末尾の改行を含むパス全体の sha256 の先頭 8 文字。
  check "プロジェクト名はパス全体（末尾の改行を含む）の sha256 の先頭 8 文字で独立に計算した値と一致する（#308）" \
    bash -c '[ "$1" = "a-$(printf %s "$2" | sha256sum | cut -c1-8)" ] && [ "$3" = "a-$(printf %s "$4" | sha256sum | cut -c1-8)" ]' \
    _ "$na" "$root/a" "$nc" "$root/a"$'\n'
  rm -f "$home/podman-args"
  proj="$root/a"$'\n'; run_launcher
  nl=$(sed -n 's/^PROJECT: //p' <<<"$out")
  check "末尾が改行のディレクトリで通常起動しても改行の無い同名にならない（#308）" \
    bash -c '[ "$1" -eq 0 ] && [ "$2" != "$3" ] && [ "$2" = "$4" ] && cmp -s "$5" "$6" && { mapfile -d "" -t e < "$7"; for x in "${e[@]}"; do [[ "$x" == "CONTEXT=$8" ]] && exit 0; done; exit 1; }' \
    _ "$rc" "$nl" "$na" "$nc" "$ledger" "$root/ledger-t3" "$root/compose-env0" "$root/a"$'\n'
  printf '%s\n' "$out" >> "$LOG_FILE"
  { echo "rc=$rc nl=$nl"; diff "$root/ledger-t3" "$ledger"; } >> "$LOG_FILE" 2>&1 || true

  # T4: 末尾が改行のディレクトリの中から . で起動する（pwd -L の出力の末尾の改行を落とさない）。
  launcher_sandbox_reset_records
  rm -f "$home/podman-args"
  out=$(cd "$root/a"$'\n' && env -i HOME="$home" PATH="$bin:$PATH" PWD="$PWD" "${SCRIPT_DIR}/c3c" . 2>&1) && rc=0 || rc=$?
  n4=$(sed -n 's/^PROJECT: //p' <<<"$out")
  check "末尾が改行のディレクトリの中から . で起動しても改行の無い同名にならない（#308）" \
    bash -c '[ "$1" -eq 0 ] && [ "$2" != "$3" ] && [ "$2" = "$4" ]' _ "$rc" "$n4" "$na" "$nc"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # T5: 通常起動の CDPATH（回帰）。cd が標準出力に出す行を識別に混ぜない。
  mkdir -p "$root/elsewhere"
  launcher_sandbox_reset_records
  rm -f "$home/podman-args"
  out=$(cd "$root/elsewhere" && env -i HOME="$home" PATH="$bin:$PATH" CDPATH="$root" "${SCRIPT_DIR}/c3c" a 2>&1) && rc=0 || rc=$?
  n5=$(sed -n 's/^PROJECT: //p' <<<"$out")
  check "CDPATH で探した相対の名前は絶対パスで起動したときと同じ識別になる（#308）" \
    bash -c '[ "$1" -eq 0 ] && [ "$2" = "$3" ]' _ "$rc" "$n5" "$na"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # T6: --check <dir> も末尾が改行のディレクトリを改行の無い同名として診断しない（a にだけ .c3c がある）。
  # rc は見ない（イメージ診断のヘルパーが改行を含むパスを拒否して非 0 になる）。
  rm -f "$home/podman-args"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --check "$root/a"$'\n' 2>&1) || true
  check "末尾が改行のディレクトリを check で改行の無い同名として診断しない（#308）" \
    bash -c '[[ "$1" == *"[INFO] 設定ディレクトリ: なし"* && "$1" != *"[OK]   設定ディレクトリ:"* ]]' _ "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # T1c: 台帳が無いときは、改行を含むパスの --clean でも台帳の WARNING を出さない（飛ばすものが無い）。
  rm -f "$ledger" "$home/podman-args"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --clean "$d" 2>&1) && rc=0 || rc=$?
  check "台帳が無いときは改行を含むパスの clean でも台帳の WARNING を出さない（#308）" \
    bash -c '[ "$1" -eq 0 ] && [[ "$2" != *"改行が含まれるため"* ]] && [ ! -e "$3" ]' _ "$rc" "$out" "$ledger"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # T7: 台帳の有無を確かめた直後に、並んで動く通常起動が台帳を作っても、改行を含むパスで台帳を書き換えない
  # （#308 の PR 前レビュー Sol C1）。clean_project() を抜き出し、DEBUG trap で、台帳に触れる最初の
  # コマンドの次のコマンドの前に台帳を作る（ほかの清掃はダミーの関数にする）。
  fn=$(sed -n '/^clean_project()/,/^}/p' "${SCRIPT_DIR}/c3c")
  check "T7: clean_project() を抽出できる" [ -n "$fn" ]
  rm -f "$ledger"
  got=$(bash -euo pipefail -c "$fn"'
podman() { :; }; clean_state_entry() { :; }; defer_hup_term() { :; }; restore_hup_term() { :; }
CC_LEDGER_FILE="$1"; WORKING_DIR="$2"; IMAGE_NAME=img; PROJECT_NAME=p; BUILD_CONTEXT_DIR="$3"
MCP_APPROVAL_RECORD=x; CLAUDE_PROJECT_APPROVAL_RECORD=x; LAUNCH_IDENTITY_DIR=x
l1="$4"; l2="$5"; l3="$6"
armed=0
set -T
trap '"'"'if [[ $armed == 1 ]]; then armed=2; printf "%s\n" "$l1" "$l2" "$l3" > "$CC_LEDGER_FILE"; elif [[ $armed == 0 && $BASH_COMMAND == *CC_LEDGER_FILE* ]]; then armed=1; fi'"'"' DEBUG
clean_project >"$7" 2>&1
trap - DEBUG
echo "armed=$armed"' _ "$ledger" "$d" "$root/no-build-context" "$root/one" "$root/two" "$root/keep" "$root/t7-out") && grc=0 || grc=$?
  printf '%s\n' "$root/one" "$root/two" "$root/keep" > "$root/ledger-t7"
  check "台帳の確認の直後に台帳ができても改行を含むパスで台帳を書き換えず、清掃は成功で終わる（#308。子の終了コードも見る。単独の呼び出しなので途中の失敗は set -e で止まる。#340）" \
    bash -c '[ "$1" -eq 0 ] && [ "$2" = "armed=2" ] && cmp -s "$3" "$4"' _ "$grc" "$got" "$ledger" "$root/ledger-t7"
  { echo "got=$got grc=$grc"; cat "$root/t7-out" 2>/dev/null; diff "$root/ledger-t7" "$ledger"; } >> "$LOG_FILE" 2>&1 || true

  # T8: 起動の前（BASH_ENV）に PWD に属性が付いていたら、通常の出力の前に止まる（#316。#308 の T8 は
  # 起動できることを見ていた）。-l は判定を後ろへ動かしても同じ結果になるので、最初の cd より前にあることは
  # readonly PWD（cd を失敗させる）で見る（#316 の PR 後レビュー Sol M2・Astra M1）。
  mkdir -p "$root/Mixed"
  printf 'declare -l PWD\n' > "$root/lower-pwd.sh"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" BASH_ENV="$root/lower-pwd.sh" "${SCRIPT_DIR}/c3c" "$root/Mixed" 2>&1) && rc=0 || rc=$?
  check "BASH_ENV で PWD に小文字の属性が付いていると通常起動は通常の出力の前に止まる（#316）" \
    bash -c '[ "$1" -eq 1 ] && [[ "$2" == *"ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています"* ]] && ! grep -q "^PROJECT: " <<<"$2"' _ "$rc" "$out"
  { printf '%s\n' "$out"; echo "rc=$rc"; } >> "$LOG_FILE"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" BASH_ENV="$root/lower-pwd.sh" "${SCRIPT_DIR}/c3c" --check "$root/Mixed" 2>&1) && rc=0 || rc=$?
  check "BASH_ENV で PWD に小文字の属性が付いていると check も診断の前に止まる（#316）" \
    bash -c '[ "$1" -eq 1 ] && [[ "$2" == *"ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています"* && "$2" != *"[INFO] 設定ディレクトリ"* ]]' _ "$rc" "$out"
  { printf '%s\n' "$out"; echo "rc=$rc"; } >> "$LOG_FILE"
  printf 'readonly PWD\n' > "$root/readonly-pwd.sh"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" BASH_ENV="$root/readonly-pwd.sh" "${SCRIPT_DIR}/c3c" "$root/Mixed" 2>&1) && rc=0 || rc=$?
  check "BASH_ENV で PWD が readonly だと通常起動は最初の cd より前に止まる（#316）" \
    bash -c '[ "$1" -eq 1 ] && [[ "$2" == *"ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています"* ]] && ! grep -q "^PROJECT: " <<<"$2"' _ "$rc" "$out"
  { printf '%s\n' "$out"; echo "rc=$rc"; } >> "$LOG_FILE"
  out=$(env -i HOME="$home" PATH="$bin:$PATH" BASH_ENV="$root/readonly-pwd.sh" "${SCRIPT_DIR}/c3c" --check "$root/Mixed" 2>&1) && rc=0 || rc=$?
  check "BASH_ENV で PWD が readonly だと check も最初の cd より前に止まる（#316）" \
    bash -c '[ "$1" -eq 1 ] && [[ "$2" == *"ERROR: 起動の前（BASH_ENV など）に、変数 PWD に属性が付いています"* && "$2" != *"[INFO] 設定ディレクトリ"* ]]' _ "$rc" "$out"
  { printf '%s\n' "$out"; echo "rc=$rc"; } >> "$LOG_FILE"
  launcher_sandbox_cleanup
}
# 実体の解決で名前の末尾の改行を落とさない（#315）。$(cd … && pwd -P) は末尾の改行を落とし、名前の末尾が改行の
# ディレクトリを改行の無い同名として扱っていた。重なりの WARNING を正しく出し、CLAUDE_CONFIG_DIR・CODEX_DIR の
# 実体の名前の制御文字を止めることを確かめる。WARNING の有無を見るケースは、ガードに届いた印を併せて見る（手前で
# 止まって WARNING が無いのを通さないため）。rw でつなぐ側の末尾の改行は、対象プロジェクトを末尾が改行のディレクトリに
# して見る（改行を認めるのはここだけ）。その --check は、rc と「結果:」を見ない（T6 と同じく、イメージの診断の
# ヘルパーが改行を含むパスを拒否して非 0 になる）。
# shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェルの中で評価する
run_resolve_newline_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR" v tag NL=$'\n' plain_proj
  local ro_warn='読み取り専用保護はこの経路には効きません'
  local cntrl='の実体の名前に制御文字が含まれます'
  launcher_sandbox_init
  log "## 実体の解決で名前の末尾の改行を落とさない（#315）"
  plain_proj="$proj"
  # 通常起動の rc と、compose に渡した値（$2 の変数）をログに残す（直す前に別のディレクトリを渡したことを見るため）。
  resolve_newline_log_compose() {
    echo "$1 rc=$rc" >> "$LOG_FILE"
    if [[ -e "$root/compose-env0" ]]; then
      tr '\0' '\n' < "$root/compose-env0" | grep -a -A1 "^$2=" >> "$LOG_FILE" || true
    fi
  }

  # R1: ~/.claude の実体が末尾改行のディレクトリの下にあるとき、その末尾改行のディレクトリ（対象プロジェクト）の rw
  # マウントを見逃さない。
  mkdir -p "$root/b$NL/x" "$root/cfg1"
  ln -s "$root/b$NL/x" "$root/cfg1/.claude"
  printf '{}\n' > "$root/cfg1/.claude.json"
  proj="$root/b$NL"
  run_launcher_check CLAUDE_CONFIG_DIR="$root/cfg1"
  # shellcheck disable=SC2088  # 試験の名前の文字列で、~ を展開しない
  check "~/.claude の実体が末尾改行のディレクトリの下なら重なりを警告する（#315）" \
    bash -c '[[ "$1" == *"$2"* ]]' _ "$out" "$ro_warn"
  printf '%s\n' "$out" >> "$LOG_FILE"
  run_launcher CLAUDE_CONFIG_DIR="$root/cfg1"
  proj="$plain_proj"
  check "通常起動も末尾改行の重なりを警告して起動を続ける（#315）" \
    bash -c '[ "$1" -eq 0 ] && [[ "$2" == *"$3"* ]] && [ -e "$4" ]' _ "$rc" "$out" "$ro_warn" "$root/compose-env"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # R1b: 末尾改行のディレクトリを、改行の無い同名（~/.claude の実体を含む）として重ねない。
  mkdir -p "$root/b2/x" "$root/b2$NL" "$root/cfg1b"
  ln -s "$root/b2/x" "$root/cfg1b/.claude"
  printf '{}\n' > "$root/cfg1b/.claude.json"
  proj="$root/b2$NL"
  run_launcher_check CLAUDE_CONFIG_DIR="$root/cfg1b"
  proj="$plain_proj"
  check "末尾改行のディレクトリを改行の無い同名として ~/.claude と重ねない（#315）" \
    bash -c '[[ "$1" == *"$2"* && "$1" == *"$3"* && "$1" != *"$4"* ]]' \
    _ "$out" '[INFO] ~/.claude 読み取り専用保護: 13 項目（基点 ' '/cfg1b/.claude）' "$ro_warn"
  printf '%s\n' "$out" >> "$LOG_FILE"
  run_launcher_check CLAUDE_CONFIG_DIR="$root/cfg1b" EXTRA_MOUNT="$root/b2"
  check "対照: 改行の無い同名は ~/.claude と重なりを警告する（#315）" \
    bash -c '[[ "$1" == *"$2"* ]]' _ "$out" "$ro_warn"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # R2: 末尾改行のディレクトリを、改行の無い同名の AGENTS_DIR として重ねない（綴りに改行と、symlink の先だけに改行）。
  mkdir -p "$root/ag" "$root/ag$NL"
  ln -s "$root/ag$NL" "$root/agl"
  for v in "$root/ag$NL" "$root/agl"; do
    proj="$v"
    run_launcher_check AGENTS_DIR="$root/ag"
    proj="$plain_proj"
    check "末尾改行のディレクトリを改行の無い同名として AGENTS_DIR と重ねない: $(printf %q "${v##*/}")（#315）" \
      bash -c '[[ "$1" == *"$2"* && "$1" == *"$3"* && "$1" != *"$4"* ]]' \
      _ "$out" '[OK]   AGENTS_DIR: ' '/ag -> /home/node/.agents (ro)' 'WARNING: AGENTS_DIR='
    printf '%s\n' "$out" >> "$LOG_FILE"
  done
  # 対象プロジェクトとの比較だけで警告が出る組（EXTRA_MOUNT などの、ほかの比べる相手は無い）。
  proj="$root/ag"
  run_launcher_check AGENTS_DIR="$root/ag"
  proj="$plain_proj"
  check "対照: 対象プロジェクトと同じディレクトリの AGENTS_DIR は警告する（#376）" \
    bash -c '[[ "$1" == *"WARNING: AGENTS_DIR="* ]]' _ "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  run_launcher_check AGENTS_DIR="$root/ag" EXTRA_MOUNT="$root"
  check "対照: AGENTS_DIR を含む rw マウントは警告する（#315）" \
    bash -c '[[ "$1" == *"WARNING: AGENTS_DIR="* ]]' _ "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  proj="$root/ag$NL"
  run_launcher AGENTS_DIR="$root/ag"
  proj="$plain_proj"
  check "通常起動も末尾改行の同名を AGENTS_DIR と重ねずに起動する（#315）" \
    bash -c '[ "$1" -eq 0 ] && [[ "$2" != *"WARNING: AGENTS_DIR="* ]] && [ -e "$3" ]' _ "$rc" "$out" "$root/compose-env"
  printf '%s\n' "$out" >> "$LOG_FILE"
  run_launcher AGENTS_DIR="$root/ag" EXTRA_MOUNT="$root"
  check "対照: 通常起動は AGENTS_DIR の重なりを警告して起動を続ける（#315）" \
    bash -c '[ "$1" -eq 0 ] && [[ "$2" == *"WARNING: AGENTS_DIR="* ]] && [ -e "$3" ]' _ "$rc" "$out" "$root/compose-env"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # R3: 保護する側の実体（~/.claude）の末尾の改行を落として、改行の無い同名と重ねない。
  mkdir -p "$root/t3$NL" "$root/t3" "$root/cfg3"
  ln -s "$root/t3$NL" "$root/cfg3/.claude"
  printf '{}\n' > "$root/cfg3/.claude.json"
  run_launcher_check CLAUDE_CONFIG_DIR="$root/cfg3" EXTRA_MOUNT="$root/t3"
  # shellcheck disable=SC2088  # 試験の名前の文字列で、~ を展開しない
  check "~/.claude の実体の末尾の改行を落として改行の無い同名と重ねない（#315）" \
    bash -c '[ "$1" -eq 0 ] && [[ "$2" != *"結果: FAIL"* && "$2" == *"$3"* && "$2" == *"$4"* && "$2" != *"$5"* ]]' \
    _ "$rc" "$out" '[INFO] ~/.claude 読み取り専用保護: 13 項目（基点 ' '/cfg3/.claude）' "$ro_warn"
  printf '%s\n' "$out" >> "$LOG_FILE"
  proj="$root/t3$NL"
  run_launcher_check CLAUDE_CONFIG_DIR="$root/cfg3"
  proj="$plain_proj"
  check "対照: ~/.claude の実体と同じ末尾改行のディレクトリは重なりを警告する（#315）" \
    bash -c '[[ "$1" == *"$2"* ]]' _ "$out" "$ro_warn"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # R4: CLAUDE_CONFIG_DIR の実体の名前に制御文字（a: 末尾の改行、b: symlink の先の末尾の改行、c: 途中の改行）。
  mkdir -p "$root/c$NL/.claude" "$root/c" "$root/m$NL/y/.claude"
  printf '{}\n' | tee "$root/c$NL/.claude.json" "$root/c/.claude.json" "$root/m$NL/y/.claude.json" >/dev/null
  ln -s "$root/c$NL" "$root/cl"
  for tag in a b c; do
    case "$tag" in a) v="$root/c$NL" ;; b) v="$root/cl" ;; c) v="$root/m$NL/y" ;; esac
    run_launcher CLAUDE_CONFIG_DIR="$v"
    resolve_newline_log_compose "R4$tag" CLAUDE_CONFIG_DIR
    check "実体の名前に制御文字がある CLAUDE_CONFIG_DIR を止める: $tag（#315）" \
      bash -c '[ "$1" -ne 0 ] && [[ "$2" == *"CLAUDE_CONFIG_DIR="* && "$2" == *"$3"* ]] && [ ! -e "$4" ] && [ ! -e "$5" ]' \
      _ "$rc" "$out" "$cntrl" "$root/compose-env" "$root/c/.claude"
    printf '%s\n' "$out" >> "$LOG_FILE"
    run_launcher_check CLAUDE_CONFIG_DIR="$v"
    check "--check も制御文字がある CLAUDE_CONFIG_DIR を FAIL にする: $tag（#315）" \
      bash -c '[ "$1" -ne 0 ] && [[ "$2" == *"$3"* && "$2" == *"結果: FAIL"* ]]' _ "$rc" "$out" "$cntrl"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done

  # R5: CODEX_DIR の実体の名前に制御文字（a: 末尾の改行、b: symlink の先の末尾の改行、c: 途中の改行）。
  mkdir -p "$root/cx$NL" "$root/cx" "$root/n$NL/z"
  chmod 700 "$root/cx$NL" "$root/cx" "$root/n$NL/z"
  ln -s "$root/cx$NL" "$root/cxl"
  for tag in a b c; do
    case "$tag" in a) v="$root/cx$NL" ;; b) v="$root/cxl" ;; c) v="$root/n$NL/z" ;; esac
    run_launcher CODEX_DIR="$v"
    resolve_newline_log_compose "R5$tag" CODEX_DIR
    check "実体の名前に制御文字がある CODEX_DIR を止める: $tag（#315）" \
      bash -c '[ "$1" -ne 0 ] && [[ "$2" == *"CODEX_DIR="* && "$2" == *"$3"* ]] && [ ! -e "$4" ]' \
      _ "$rc" "$out" "$cntrl" "$root/compose-env"
    printf '%s\n' "$out" >> "$LOG_FILE"
    run_launcher_check CODEX_DIR="$v"
    check "--check も制御文字がある CODEX_DIR を FAIL にする: $tag（#315）" \
      bash -c '[ "$1" -ne 0 ] && [[ "$2" == *"$3"* && "$2" == *"結果: FAIL"* ]]' _ "$rc" "$out" "$cntrl"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done

  # R6: CODEX_DIR の v21 の行き先（論理的な解決の先）が末尾改行の同名のとき、行き先の違いを見逃さない。
  # 実体は $root/p、v21 の論理的な先は $root/p⏎。lnk は $root/b/z を指すので、lnk/../c は、物理的には b/c、文字で畳むと a/c。
  # 途中の段は、どれも p の外に置く（つなぐ先そのものの中にあると、つなぐ場所へ向かう途中の段の検査で止まる）。
  mkdir -p "$root/p$NL" "$root/p" "$root/a" "$root/b/z"
  chmod 700 "$root/p$NL" "$root/p"
  ln -s "$root/b/z" "$root/a/lnk"
  ln -s "$root/p$NL" "$root/a/c"
  ln -s "$root/p" "$root/b/c"
  run_launcher_check CODEX_DIR="$root/a/lnk/../c"
  check "CODEX_DIR の v21 の行き先が末尾改行の同名なら違いを警告する（#315）" \
    bash -c '[ "$1" -eq 0 ] && [[ "$2" != *"結果: FAIL"* && "$2" == *"の symlink の後の .. は、v22 から"* ]]' _ "$rc" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  launcher_sandbox_cleanup
}

# init-firewall.sh の resolve_allowed_ports() の検証（#31、#49）。
# 関数を sed で抜き出し、本番と同じ `bash -euo pipefail` の独立プロセスで
# ALLOWED_PORTS_FILE をフィクスチャに向けて素呼びし、rc・ALLOWED_PORTS（stdout）・
# ERROR 文（stderr）を親で捕捉する。iptables には触れない。
#
# ベクタ表フォーマット: class|input|expected
#   accept: rc0、ALLOWED_PORTS が expected と完全一致
#   reject: rc1、stderr が expected（部分文字列）を含む
#   input は printf '%b' で展開するエスケープ表記（末尾 \n の有無が意味を持つ）。
ALLOWED_PORTS_VECTORS=(
  # 末尾改行なしでも最終行を読む（#49-1）
  'accept|443\n8080|443,8080'
  'accept|443|443'
  # 443 必須・80 禁止（#49-2）。範囲は端点を含めて判定する
  'reject|8080\n|443 を含める必要があります'
  'reject|443\n80\n|80 番を許可できません'
  'reject|443\n79:81\n|80 番を許可できません'
  'reject|443\n79:80\n|80 番を許可できません'
  'reject|443\n80:81\n|80 番を許可できません'
  'accept|442:444\n|442:444'
  'reject|443:443\n|同じ場合は単一ポート'
  # #56: 数値境界・逆順・同値。443も含め、無関係な必須ポート検査による失敗を避ける。
  'reject|443\n0\n|1〜65535'
  'reject|443\n00000\n|1〜65535'
  'reject|443\n65536\n|1〜65535'
  'reject|443\n70000\n|1〜65535'
  'reject|443\n0:2\n|1〜65535'
  'reject|443\n2:0\n|1〜65535'
  'reject|443\n65536:65537\n|1〜65535'
  'reject|443\n65534:65536\n|1〜65535'
  'reject|443\n8010:8000\n|開始ポートは終了ポートより小さく'
  'reject|00443:443\n|同じ場合は単一ポート'
  'accept|443\n1\n65535\n|443,1,65535'
  'accept|443\n1:2\n65534:65535\n|443,1:2,65534:65535'
  'accept|00442:00444\n|442:444'
  # 先頭ゼロは十進として扱う（bash 算術の八進解釈を避ける）
  'accept|00443\n|443'
  'accept|443\n0120\n|443,120'
  'accept|443\n00008\n|443,8'
  'reject|443\n100000\n|ポート番号か port:port'
  'reject|000443\n|ポート番号か port:port'
  'reject|443\n080\n|80 番を許可できません'
  # 既存挙動の固定
  'accept|443\n22\n8000:8010\n|443,22,8000:8010'
  'accept||443,22'
  'accept|# comment only\n\n|443,22'
  'reject|abc\n|不正なエントリ'
  # #88: 単一1枠・範囲2枠。境界15枠と16枠を別々に確認する。
  'accept|443\n1000:65535\n|443,1000:65535'
  'accept|443\n1000:1001\n1002:1003\n1004:1005\n1006:1007\n1008:1009\n1010:1011\n1012:1013\n|443,1000:1001,1002:1003,1004:1005,1006:1007,1008:1009,1010:1011,1012:1013'
  'reject|443\n22\n1000:1001\n1002:1003\n1004:1005\n1006:1007\n1008:1009\n1010:1011\n1012:1013\n|16 枠あります'
  'reject|442:443\n1000:1001\n1002:1003\n1004:1005\n1006:1007\n1008:1009\n1010:1011\n1012:1013\n|16 枠あります'
  'accept|443\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n11\n12\n13\n14\n|443,1,2,3,4,5,6,7,8,9,10,11,12,13,14'
  'reject|443\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n11\n12\n13\n14\n15\n|16 枠あります'
)

run_allowed_ports_tests() {
  local t harness fixture entry class input expected actual_rc actual_out actual_err
  t=$(mktemp -d) || { log "  [FAIL] allowed-ports: mktemp -d failed"; FAIL=$((FAIL + 1)); return; }
  harness="$t/harness.sh"; fixture="$t/allowed-ports.txt"
  {
    cat <<'HARNESS_HEAD'
#!/bin/bash
set -euo pipefail
ALLOWED_PORTS_FILE="$1"
HARNESS_HEAD
    sed -n '/^resolve_allowed_ports()/,/^}/p' "${SCRIPT_DIR}/init-firewall.sh"
    cat <<'HARNESS_TAIL'
resolve_allowed_ports
printf '%s\n' "$ALLOWED_PORTS"
HARNESS_TAIL
  } > "$harness"
  if ! grep -q '^resolve_allowed_ports()' "$harness"; then
    log "  [FAIL] allowed-ports: init-firewall.sh から resolve_allowed_ports() を抜き出せません"
    FAIL=$((FAIL + 1)); rm -rf "$t"; return
  fi

  for entry in "${ALLOWED_PORTS_VECTORS[@]}"; do
    IFS='|' read -r class input expected <<< "$entry"
    printf '%b' "$input" > "$fixture"
    actual_rc=0
    actual_out=$(bash "$harness" "$fixture" 2>"$t/err") || actual_rc=$?
    actual_err=$(cat "$t/err")
    case "$class" in
      accept)
        if [ "$actual_rc" -eq 0 ] && [ "$actual_out" = "$expected" ]; then
          PASS=$((PASS + 1))
        else
          FAIL=$((FAIL + 1))
          log "  [FAIL] allowed-ports accept input=[$input] rc=$actual_rc out=[$actual_out] err=[$actual_err]"
        fi
        ;;
      reject)
        if [ "$actual_rc" -eq 1 ] && [[ "$actual_err" == *"$expected"* ]]; then
          PASS=$((PASS + 1))
        else
          FAIL=$((FAIL + 1))
          log "  [FAIL] allowed-ports reject input=[$input] rc=$actual_rc out=[$actual_out] err=[$actual_err]"
        fi
        ;;
    esac
  done
  log "  allowed-ports.txt ベクタ表 ${#ALLOWED_PORTS_VECTORS[@]} 件を実行"
  rm -rf "$t"
}

# guard_codex_dir() の検証（#36、#48）。実ホストの ~/.codex を指す
# CODEX_DIR を、文字列の表記ゆれ・シンボリックリンクによらず実体で検出して fail-closed
# にすること。各ケースを通常起動と --check の対で見る。
run_codex_dir_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR"
  launcher_sandbox_init
  local label value expected
  mkdir -p "$home/.codex" "$home/.codex-container" "$proj/.codex-container"
  ln -s "$home/.codex" "$home/codex-link"
  ln -s "$home/.codex-container" "$home/link-container"

  # 拒否側: 通常起動は ERROR で compose に進まず、--check は FAIL。3 番目以降の引数はランチャーへ渡す環境変数。
  reject_case() {
    local label="$1" value="$2"
    shift 2
    reject_case_expect "$label" "$value" "" "$@"
  }
  # reject_case に加え、狙った検査で止まったことを、そのエラー文に固有の部分（$3）で見分ける（同じ値がほかの検査で
  # 止まっても PASS にしない）。4 番目以降の引数はランチャーへ渡す環境変数。
  reject_case_expect() {
    local label="$1" value="$2" expect="$3"
    shift 3
    run_launcher "$@" CODEX_DIR="$value"
    check "$label は ERROR で起動中止（rc=$rc）" \
      bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q 'CODEX_DIR' && [ ! -e '$root/compose-env' ]" "$out"
    if [[ -n "$expect" ]]; then
      # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェルの中で評価する
      check "$label は狙った検査のエラー文で止まる" bash -c 'printf "%s" "$1" | grep -qF -- "$2"' _ "$out" "$expect"
    fi
    printf '%s\n' "$out" >> "$LOG_FILE"
    run_launcher_check "$@" CODEX_DIR="$value"
    check "$label を --check は FAIL で報告する（rc=$rc）" \
      bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q '結果: FAIL'" "$out"
    if [[ -n "$expect" ]]; then
      # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェルの中で評価する
      check "$label を --check も狙った検査のエラー文で報告する" bash -c 'printf "%s" "$1" | grep -qF -- "$2"' _ "$out" "$expect"
    fi
    printf '%s\n' "$out" >> "$LOG_FILE"
  }
  reject_case "H1: 末尾 // の実 ~/.codex"        "$home/.codex//"
  reject_case "H2: ~/./.codex 表記の実 ~/.codex" "$home/./.codex"
  reject_case "H3: ~/.codex/. 表記の実 ~/.codex" "$home/.codex/."
  reject_case "H4: 実 ~/.codex への symlink"      "$home/codex-link"
  reject_case "H4b: 先頭 // 表記の実 ~/.codex"   "/$home/.codex"
  reject_case "H5: 相対パスの CODEX_DIR"          ".codex-container"
  # H6: ~/.codex 自体が symlink で、そのリンク先を直接指す
  rm -rf "$home/.codex"; mkdir -p "$home/real-codex"; ln -s "$home/real-codex" "$home/.codex"
  reject_case "H6: symlink の ~/.codex のリンク先"  "$home/real-codex"
  rm -f "$home/.codex"; mkdir -p "$home/.codex"
  # H7: ~/.codex が存在しない状態で文字列として指す（文字列比較で拒否）
  rm -rf "$home/.codex"
  reject_case "H7: 存在しない ~/.codex を文字列で指定" "$home/.codex"
  mkdir -p "$home/.codex"
  # H8: 存在しないパス → 既存の ERROR
  reject_case "H8: 存在しない CODEX_DIR"            "$home/no-such-dir"
  # H12〜H14: ホストのシェル環境の CODEX_HOME（ホストの Codex の設定ディレクトリ）と同じ実体も、~/.codex と同じ理由で拒否する
  mkdir -p "$home/host-codex-home"; ln -s "$home/host-codex-home" "$home/hch-link"
  reject_case "H12: ホストの CODEX_HOME と同じディレクトリ"   "$home/host-codex-home" CODEX_HOME="$home/host-codex-home"
  reject_case "H13: ホストの CODEX_HOME への symlink"        "$home/hch-link"        CODEX_HOME="$home/host-codex-home"
  reject_case "H14: ~/ 始まりのホストの CODEX_HOME"           "$home/host-codex-home" CODEX_HOME="~/host-codex-home"
  run_launcher CODEX_HOME="$home/host-codex-home" CODEX_DIR="$home/.codex-container"
  check "H15: ホストの CODEX_HOME と別の専用ディレクトリは起動が進む（rc=$rc）" [ "$rc" -eq 0 ]
  # H16: 相対パスの CODEX_HOME は、ホストの Codex を起動する場所で指す先が変わり、同じ実体かを比べられないので止める
  # （c3c の作業ディレクトリ〈対象のプロジェクト〉を基準に比べて、別の場所から起動するホストの Codex の設定を見逃さない）。
  mkdir -p "$proj/host-codex-home"
  # ホストの Codex を ~ で起動すれば ~/host-codex-home を読む値を、CODEX_DIR にも書いた形（プロジェクトの中の同じ名前は別物）。
  reject_case "H16: 相対パスのホストの CODEX_HOME"           "$home/host-codex-home" CODEX_HOME="host-codex-home"
  rm -rf -- "${proj:?}/host-codex-home"
  # H17〜H22: ホストの Codex の設定ディレクトリ（~/.codex・CODEX_HOME）と重なる（含む・含まれる）値も拒否する。同じ実体だけを
  # 比べると、CODEX_DIR=~/ や CODEX_HOME の親で、rw でつなぐ範囲にホストの config.toml が入る（PR #285 の PR 後レビューの m1）。
  # 比べる相手はまだ無いパスでもよい（H19）。
  mkdir -p "$home/.codex/container" "$home/cd-parent/inner" "$home/cd-parent2" "$home/host-codex-home/sub"
  # shellcheck disable=SC2088  # 展開前の綴り ~/ をそのまま渡し、c3c の展開を通す
  reject_case "H17: HOME 全体（~/）"                         '~/'
  reject_case "H18: ホストの CODEX_HOME の親"                  "$home/cd-parent"           CODEX_HOME="$home/cd-parent/inner"
  reject_case "H19: まだ無いホストの CODEX_HOME の親"            "$home/cd-parent2"          CODEX_HOME="$home/cd-parent2/not-yet"
  reject_case "H20: ~/.codex の中"                           "$home/.codex/container"
  reject_case "H21: ホストの CODEX_HOME の中"                  "$home/host-codex-home/sub" CODEX_HOME="$home/host-codex-home"
  # H22: ~/.codex が HOME の外への symlink でも、symlink の位置（~/.codex）を含む値は止める（コンテナから差し替えられる）。
  rm -rf "$home/.codex"; mkdir -p "$root/outside-codex"; ln -s "$root/outside-codex" "$home/.codex"
  # shellcheck disable=SC2088  # 同上
  reject_case "H22: HOME の外への symlink の ~/.codex を、その位置で含む値" '~/'
  rm -f "$home/.codex"; mkdir -p "$home/.codex"
  # H25〜H29: 比べ方は HOME_MOUNT（rw）と同じ。中の auth.json・config.toml・plugins/cache が
  # CODEX_DIR の中への symlink（ホストとコンテナで共有する形。リンク先は未作成でもよい）、ホストの設定ディレクトリへ向かう解決の
  # 途中の symlink が CODEX_DIR の中にある形、解決できない（symlink のループ）形も止める。
  ln -s "$home/.codex-container/config.toml" "$home/.codex/config.toml"
  reject_case "H25: ~/.codex/config.toml が CODEX_DIR の中への symlink"         "$home/.codex-container"
  rm -f "$home/.codex/config.toml"
  ln -s "$home/.codex-container/auth.json" "$home/host-codex-home/auth.json"
  reject_case "H26: CODEX_HOME の auth.json が CODEX_DIR の中への symlink"     "$home/.codex-container" CODEX_HOME="$home/host-codex-home"
  rm -f "$home/host-codex-home/auth.json"
  mkdir -p "$home/.codex/plugins"; ln -s "$home/.codex-container/plugins/cache" "$home/.codex/plugins/cache"
  reject_case "H27: ~/.codex/plugins/cache が CODEX_DIR の中への symlink"     "$home/.codex-container"
  rm -rf "$home/.codex/plugins"
  # H28・H29 は、綴りと実体の重なりでは止まらない形にし、エラー文で途中の段（H28）と解決できない（H29）の検査を見分ける。
  # 途中の段のパスは home_mount_forms() が辿った後の実体で出るので、期待も実体で作る（一時ディレクトリの途中に symlink が
  # あっても合う）。H29 の文は渡した綴りのパスを出す。
  local cc_real
  cc_real="$(cd -P "$home/.codex-container" && pwd -P)"
  rm -rf "$home/.codex"; ln -s "$home/.codex-container/mid" "$home/.codex"; ln -s "$root/outside-codex2" "$home/.codex-container/mid"
  reject_case_expect "H28: ~/.codex へ向かう途中の symlink が CODEX_DIR の中にある" "$home/.codex-container" \
    "ホストの Codex の設定（HOME の .codex の $home/.codex）へ向かう解決の途中の段（$cc_real/mid。"
  rm -f "$home/.codex" "$home/.codex-container/mid"
  ln -s "$home/.codex" "$home/.codex"
  reject_case_expect "H29: 解決できない（symlink のループの）~/.codex"             "$home/.codex-container" \
    "ホストの Codex の設定（HOME の .codex の $home/.codex）を解決できません"
  rm -f "$home/.codex"; mkdir -p "$home/.codex"
  # H30: CODEX_HOME の値に | があっても、比べる相手がずれない（表示名と値の区切りに | を使うので、値を表示名に入れない）。
  mkdir -p "$home/pp|/inner"
  reject_case "H30: | を含むホストの CODEX_HOME の親"                          "$home/pp|"                 CODEX_HOME="$home/pp|/inner"
  # H31: 比べる相手の側（CODEX_HOME）が、CODEX_DIR の中のディレクトリを通って .. で出る形も止める（コンテナがそのディレクトリを
  # symlink に差し替えると、.. の行き先が変わり、ホストの Codex が読む先を変えられる）。綴りと実体は CODEX_DIR と重ならないので、
  # 止めるのは途中の段の検査だけ（H28 の symlink と別の枝。エラー文の段で見分ける）。
  mkdir -p "$home/.codex-container/sub"
  local h31_home="$home/.codex-container/sub/../../host-codex-home"
  reject_case_expect "H31: CODEX_HOME が CODEX_DIR の中を通って .. で出る" "$home/.codex-container" \
    "ホストの Codex の設定（CODEX_HOME=$h31_home の $h31_home）へ向かう解決の途中の段（$cc_real/sub。" CODEX_HOME="$h31_home"
  rmdir "$home/.codex-container/sub"
  # H32〜H34: CODEX_HOME の途中が通常ファイルでたどれないとき（<通常ファイル>/sub）も、たどれない段も名前として扱い、
  # .. を処理した位置で比べる（#286。HOME_MOUNT と同じ）。重ならなければ起動は進み、途中のファイルが CODEX_DIR の中に
  # あれば止まる。
  : > "$home/nf"; : > "$home/.codex-container/nf"
  ln -s "$home/.codex-container/nf/sub" "$home/chl"
  run_launcher CODEX_HOME="$home/nf/sub" CODEX_DIR="$home/.codex-container"
  check "H32: 途中が通常ファイルの CODEX_HOME は、重ならなければ起動が進む（rc=$rc）" [ "$rc" -eq 0 ]
  printf '%s\n' "$out" >> "$LOG_FILE"
  reject_case_expect "H33: CODEX_HOME の symlink の先の途中の通常ファイルが CODEX_DIR の中にある" "$home/.codex-container" \
    "$cc_real/nf/sub）と重なります" CODEX_HOME="$home/chl"
  reject_case_expect "H34: CODEX_HOME が CODEX_DIR の中の通常ファイルを通って .. で出る" "$home/.codex-container" \
    "へ向かう解決の途中の段（$cc_real/nf。" CODEX_HOME="$home/.codex-container/nf/../../chx"
  rm -f "$home/nf" "$home/.codex-container/nf" "$home/chl"
  # H23・H24: .. の前に symlink がある値は、カーネルと同じ物理解決（cd -P）の実体をつなぎ、検査もその実体にする。論理的な
  # cd で link/.. を文字で畳むと、-d・-ef が見た実体と別のディレクトリ（ここではホストの ~/.codex・CODEX_HOME）を rw で
  # つなぐ（PR #285 の PR 後レビューの C1）。物理解決の実体はホストの設定ディレクトリではないので、起動は進む。
  # v21 と比べてつなぐ先が変わるので、通常の起動と --check は、両方の先を書いた WARNING を出す（移行の案内）。
  # --check の対照（H23・H24 と H9〜H11 で使う。PR #285 の PR 後レビューの確認限定巡 1 の Codex Minor 2）: ほかの WARN の出どころ
  # （プロジェクトの packages.txt・requirements.txt・allowed-domains.txt の欠け、~/.claude の 13 項目と .claude.json の欠け、
  # イメージのハッシュラベルの欠け、CODEX_DIR のパーミッション）を除く。通常の値の --check は PASS、v21 とつなぐ先が変わる値だけが
  # WARN になることで、移行の WARNING が --check の集計に効いたことを見分ける。13 項目は明示の起動で作り、ハッシュはプロジェクトの
  # 設定ファイルを置いた後の起動から取る（偽の podman がその値をハッシュラベルとして返す）。
  local c1_real c1_logical
  local -a check_env=()
  mkdir -p "$proj/.c3c" "$home/nested/level" "$home/nested/.codex" "$home/nested/host-codex-home"
  : > "$proj/.c3c/packages.txt"; : > "$proj/.c3c/requirements.txt"; : > "$proj/.c3c/allowed-domains.txt"
  chmod 700 "$home/.codex-container" "$home/nested/.codex" "$home/nested/host-codex-home"
  run_launcher CODEX_DIR="$home/.codex-container"
  check_env=(TEST_ASSET_HASH="$(sed -n 's/^ASSET_HASH=//p' "$root/compose-env")" TEST_BASE_IMAGE="$(sed -n 's/^BASE_IMAGE=//p' "$root/compose-env")")
  run_launcher_check "${check_env[@]}" CODEX_DIR="$home/.codex-container"
  # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェルの中で評価する
  check "H23・H24 の対照: ほかの WARN を除いた通常の値の --check は PASS で終える（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && printf "%s" "$2" | grep -q "結果: PASS"' _ "$rc" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  ln -s "$home/nested/level" "$home/c1-link"
  for label in "H23: ~/link/../.codex|.codex|" "H24: ~/link/../<CODEX_HOME の名前>|host-codex-home|CODEX_HOME=$home/host-codex-home"; do
    value="${label#*|}"; label="${label%%|*}"
    local c1_name="${value%%|*}" c1_env="${value#*|}"
    local -a c1_extra=()
    [[ -n "$c1_env" ]] && c1_extra=("$c1_env")
    c1_real="$(cd -P "$home/nested/$c1_name" && pwd -P)"
    c1_logical="$(cd -P "$home/$c1_name" && pwd -P)"
    run_launcher "${c1_extra[@]}" CODEX_DIR="$home/c1-link/../$c1_name"
    check "$label は物理解決の実体で起動が進む（rc=$rc）" [ "$rc" -eq 0 ]
    check "$label は compose へ物理解決の実体が渡り、ホストの設定ディレクトリではない" \
      grep -qxF "CODEX_DIR=$c1_real" "$root/compose-env"
    # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェルの中で評価する
    check "$label は v21 とつなぐ先が変わることを、両方の先を書いた WARNING で知らせる" \
      bash -c 'w=$(printf "%s" "$1" | grep "^WARNING: CODEX_DIR=.*symlink の後の \.\.") && [[ "$w" == *"（$2）"* && "$w" == *"v21 までは $3 に"* ]]' _ "$out" "$c1_real" "$c1_logical"
    printf '%s\n' "$out" >> "$LOG_FILE"
    run_launcher_check "${check_env[@]}" "${c1_extra[@]}" CODEX_DIR="$home/c1-link/../$c1_name"
    check "$label を --check は WARNING を出して WARN で終える（対照は PASS。rc=$rc）" \
      bash -c "[ $rc -eq 0 ] && printf '%s' \"\$0\" | grep -q '^WARNING: CODEX_DIR=.*symlink の後の \.\.' && printf '%s' \"\$0\" | grep -q '結果: WARN'" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done

  # 通過側: 正規化済み絶対パスが compose へ渡る（正規化を実装しないと落ちる対照）
  expected="$(cd "$home/.codex-container" && pwd -P)"
  for label in "H9: ~/./.codex-container 表記|$home/./.codex-container" "H10: 専用ディレクトリへの symlink|$home/link-container" "H11: 先頭 // 表記の専用ディレクトリ|/$home/.codex-container"; do
    value="${label#*|}"; label="${label%%|*}"
    run_launcher CODEX_DIR="$value"
    check "$label は起動が進む（rc=$rc）" [ "$rc" -eq 0 ]
    check "$label は compose へ正規化済み絶対パスが渡る" \
      grep -qxF "CODEX_DIR=$expected" "$root/compose-env"
    check "$label は symlink の後の .. の WARNING を出さない（v21 とつなぐ先が同じ）" \
      bash -c "! printf '%s' \"\$0\" | grep -q 'symlink の後の \.\.'" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
    # --check は上の対照と同じ形（ほかの WARN を除く）で、移行の WARNING を出さず PASS で終える。
    run_launcher_check "${check_env[@]}" CODEX_DIR="$value"
    check "$label を --check は最後まで診断して PASS で終える（rc=$rc）" \
      bash -c "[ $rc -eq 0 ] && printf '%s' \"\$0\" | grep -q '結果: PASS'" "$out"
    check "$label を --check も symlink の後の .. の WARNING を出さない" \
      bash -c "! printf '%s' \"\$0\" | grep -q 'symlink の後の \.\.'" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done

  launcher_sandbox_cleanup
}

# .c3c/env の許可リスト（#44）と、対象プロジェクト直下の
# .env を compose の補間に使わせない遮断（#60）の検証。env ファイルは
# 実際に $proj/.c3c/env へ書く（既存テストのようにシェル環境で渡すと、
# 「ファイルのキーを export するか」という本題を検証できない）。
run_env_file_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR"
  launcher_sandbox_init
  local envf="$proj/.c3c/env"
  mkdir -p "$proj/.c3c"

  # D1: 対象プロジェクト直下の .env は compose へ --env-file /dev/null で遮断される
  printf 'C3C_NO_FIREWALL=1\n' > "$proj/.env"
  rm -f "$envf"
  run_launcher
  check "D1: compose に --env-file /dev/null が渡る（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && tr '\n' ' ' < '$root/compose-args' | grep -q -- '--env-file /dev/null '"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # D2: build 側・run 側・Codex preflight 側の全呼び出しに付いている（静的確認。run_launcher は -b を
  # 渡せないため本体を数える。compose 呼び出しの行数と --env-file /dev/null 付きの行数が一致すること）
  check "D2: podman compose の全呼び出しに --env-file /dev/null がある" \
    bash -c "total=\$(grep -c '^ *podman compose ' '${SCRIPT_DIR}/c3c'); with=\$(grep -c '^ *podman compose .*--env-file /dev/null' '${SCRIPT_DIR}/c3c'); [ \"\$total\" -ge 2 ] && [ \"\$total\" -eq \"\$with\" ]"
  rm -f "$proj/.env"

  # 許可リスト（#44）。偽 grep は実行痕跡を残してから本物へ委譲する
  # （偽物が動いてもランチャーの流れは壊さず、痕跡の有無だけで判定する）。
  local evil="$root/evil" marker="$root/evil-ran" real_grep
  real_grep="$(command -v grep)"
  mkdir -p "$evil" "$home/.codex" "$home/.codex-container"
  cat > "$evil/grep" <<DUMMY
#!/bin/bash
touch "$marker"
exec "$real_grep" "\$@"
DUMMY
  chmod +x "$evil/grep"

  # E1: env の PATH は export されず、以降の grep はホストの本物が動く。
  # $bin を含めるのは、修正前（PATH が export される状態）でもダミー podman が解決され続ける
  # ようにするため（含めないと赤の確認で実 podman の image exists → 実ビルドへ進んでしまう）。
  # 判定は marker の有無なので赤は成立する。
  printf 'PATH=%s:%s:/usr/bin:/bin\n' "$evil" "$bin" > "$envf"
  run_launcher
  check "E1: env の PATH で偽 grep が実行されない（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && [ ! -e '$marker' ] && ! grep -q '^PATH=$evil' '$root/compose-env'"
  check "E1: PATH は未対応キーとして WARNING で報告される" \
    bash -c "printf '%s' \"\$0\" | grep -q 'WARNING:.*PATH.*解釈しないため無視'" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # E2: env の HOME で guard_codex_dir の fail-closed が沈黙しない（2026-09-12 の実測の回帰）
  printf 'HOME=%s\nCODEX_DIR=%s/.codex\n' "$root/fake-home" "$home" > "$envf"
  run_launcher
  check "E2: env の HOME では CODEX_DIR ガードを迂回できない（rc=$rc）" \
    bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q 'CODEX_DIR' && [ ! -e '$root/compose-env' ]" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # E3: 許可キー 9 件が全て compose へ届く（許可リストからどれか 1 つ落ちたら赤になる対照）。
  # 3 件だけを見ていると、マウント境界を決める CLAUDE_CONFIG_DIR・EXTRA_MOUNT・SHARED_MOUNT・
  # SECRETS_DIR が配列から消えても緑のままになる（レビュー指摘に基づく拡張）。
  : > "$root/gitconfig"
  mkdir -p "$root/extra" "$root/shared" "$root/secrets" "$home/cfgx/.claude" && printf '{}\n' > "$home/cfgx/.claude.json"
  local e_cfg e_extra e_shared e_secrets e_gitcfg e_codex
  e_cfg="$(cd "$home/cfgx" && pwd -P)"
  e_extra="$(cd "$root/extra" && pwd -P)"
  e_shared="$(cd "$root/shared" && pwd -P)"
  e_secrets="$(cd "$root/secrets" && pwd -P)"
  e_gitcfg="$root/gitconfig"
  e_codex="$(cd "$home/.codex-container" && pwd -P)"
  {
    printf 'TZ=Asia/Tokyo\n'
    printf 'C3C_NO_FIREWALL=1\n'
    printf 'C3C_IPV6=1\n'
    printf 'CLAUDE_CONFIG_DIR=%s\n' "$e_cfg"
    printf 'EXTRA_MOUNT=%s\n' "$e_extra"
    printf 'SHARED_MOUNT=%s\n' "$e_shared"
    printf 'SECRETS_DIR=%s\n' "$e_secrets"
    printf 'GITCONFIG_FILE=%s\n' "$e_gitcfg"
    printf 'CODEX_DIR=%s\n' "$e_codex"
  } > "$envf"
  run_launcher
  check "E3: 許可キー 9 件が全て compose へ届く（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] \
      && grep -qxF 'TZ=Asia/Tokyo' '$root/compose-env' \
      && grep -qxF 'C3C_NO_FIREWALL=1' '$root/compose-env' \
      && grep -qxF 'C3C_IPV6=1' '$root/compose-env' \
      && grep -qxF 'CLAUDE_CONFIG_DIR=$e_cfg' '$root/compose-env' \
      && grep -qxF 'EXTRA_MOUNT=$e_extra' '$root/compose-env' \
      && grep -qxF 'SHARED_MOUNT=$e_shared' '$root/compose-env' \
      && grep -qxF 'SECRETS_DIR=$e_secrets' '$root/compose-env' \
      && grep -qxF 'GITCONFIG_FILE=$e_gitcfg' '$root/compose-env' \
      && grep -qxF 'CODEX_DIR=$e_codex' '$root/compose-env'"
  check "E3: 許可キーには WARNING が出ない" \
    bash -c "! printf '%s' \"\$0\" | grep -q '解釈しないため無視'" "$out"
  check "E3b: GITCONFIG_FILE 設定時は ~/.gitconfig の bind 元がそのファイルになる" \
    grep -qxF "C3C_GITCONFIG_SOURCE=$e_gitcfg" "$root/compose-env"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # E-L1〜L5: 旧製品名の env キー（CLAUDE_CONTAINER_*）は v16 で廃止（改名 第 2 段）。
  # E-L1: .c3c/env の旧キー → ERROR で新キー名を案内し、compose へ進まない
  printf 'CLAUDE_CONTAINER_NO_FIREWALL=1\n' > "$envf"
  run_launcher
  check "E-L1: env ファイルの旧キーは ERROR（rc=$rc）" \
    bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR:.*CLAUDE_CONTAINER_NO_FIREWALL.*C3C_NO_FIREWALL' && [ ! -e '$root/compose-env' ]" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # E-L2: シェル環境だけの旧キーも ERROR（許可リスト外なので env ファイルの汎用 WARNING には頼れない）
  rm -f "$envf"
  run_launcher CLAUDE_CONTAINER_NO_FIREWALL=1
  check "E-L2: シェル環境の旧キーも ERROR（rc=$rc）" \
    bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR:.*CLAUDE_CONTAINER_NO_FIREWALL.*C3C_NO_FIREWALL' && [ ! -e '$root/compose-env' ]" "$out"
  # E-L3: 新キーだけ → 起動し、compose に新キーだけが渡る。NO_FIREWALL=1 の WARNING は新キー名で出る
  printf 'C3C_NO_FIREWALL=1\n' > "$envf"
  run_launcher
  check "E-L3: 新キーだけは起動する（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && grep -qxF 'C3C_NO_FIREWALL=1' '$root/compose-env' && ! printf '%s' \"\$0\" | grep -q 'CLAUDE_CONTAINER_'" "$out"
  check "E-L3: 新キーの NO_FIREWALL=1 は WARNING を出す" \
    bash -c "printf '%s' \"\$0\" | grep -q 'WARNING:.*C3C_NO_FIREWALL=1.*無効化'" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # E-L4: 空の旧キーは未設定扱い（ERROR にしない。許可リスト外の汎用 WARNING は出る）
  printf 'CLAUDE_CONTAINER_NO_FIREWALL=\nC3C_NO_FIREWALL=1\n' > "$envf"
  run_launcher
  check "E-L4: 空の旧キーは ERROR にしない（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && grep -qxF 'C3C_NO_FIREWALL=1' '$root/compose-env'"
  # E-L5: --check は旧キー（シェル環境）を FAIL に集計する
  rm -f "$envf"
  run_launcher_check CLAUDE_CONTAINER_IPV6=0
  check "E-L5: --check は旧キーを FAIL（rc=$rc）" \
    bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR: CLAUDE_CONTAINER_IPV6' && printf '%s' \"\$0\" | grep -q '結果: FAIL'" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # E4: 廃止変数を env ファイルに書いた場合の移行案内（ERROR）は許可リスト化後も維持される
  printf 'GH_TOKEN_FILE=/nonexistent\n' > "$envf"
  run_launcher
  check "E4: env の GH_TOKEN_FILE は廃止 ERROR で起動中止（rc=$rc）" \
    bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q '廃止されました' && [ ! -e '$root/compose-env' ]" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # E5: --check は未対応キーを [WARN] として報告し、FAIL にはしない。
  # 修正前は LD_PRELOAD が export され、外部コマンドの exec ごとに ld.so が stderr へ
  # 「ERROR: ld.so: object '/nonexistent/evil.so' from LD_PRELOAD cannot be preloaded」を出す。
  # 単に LD_PRELOAD を grep すると修正前から緑になるので、汎用 WARNING の文言と同一行で結ぶ。
  printf 'LD_PRELOAD=/nonexistent/evil.so\n' > "$envf"
  run_launcher_check
  check "E5: --check は LD_PRELOAD を WARNING で報告し結果は WARN（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && printf '%s' \"\$0\" | grep -q 'WARNING:.*LD_PRELOAD.*解釈しないため無視' && printf '%s' \"\$0\" | grep -q '結果: WARN'" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # E6: 未対応キーは compose の環境にも現れない
  run_launcher
  check "E6: LD_PRELOAD は compose の環境に渡らない（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && ! grep -q '^LD_PRELOAD=' '$root/compose-env'"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # E7: 許可リストと README「環境変数」節の表が一致する（静的確認）。両者がずれると、
  # 表に載っているのに無視されるキー（利用者の設定が黙って消える）か、無検証で通るキーが出る。
  check "E7: ENV_FILE_ALLOWED_KEYS と README「環境変数」節の表が一致する" \
    bash -c "diff <(awk '/^ENV_FILE_ALLOWED_KEYS=\(/{f=1;next} f&&/^\)/{exit} f{gsub(/[ \t]/,\"\");print}' '${SCRIPT_DIR}/c3c' | sort) \
                  <(awk '/^## 環境変数/{f=1;next} f&&/^## /{exit} f' '${SCRIPT_DIR}/README.md' | grep -oE '^\| \`[A-Z0-9_]+\`' | tr -d '| \`' | sort)"

  launcher_sandbox_cleanup
}

# guard_base_image() の検証（#50）。base-image.txt に有効行が無い
# （空・コメントのみ）ときに通常起動が無言で止まらず既定値で進み、--check と結果が
# 一致すること。通常起動と --check は同じ関数を別の呼び出し文脈（素呼び／|| true）で
# 呼ぶため、両者を必ず対で見る。
run_base_image_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR"
  launcher_sandbox_init
  local conf="$proj/.c3c"
  mkdir -p "$conf"
  local label

  # G1: 空ファイル / G2: コメントのみ → 既定値 debian:stable で起動が進む
  # compose に渡る BASE_IMAGE は完全名（base_image_pull_ref()。pull と FROM に同じ値を渡すため。#248）。
  # 書いた値そのものは --check の [INFO] で確かめる。
  for label in "G1: 空の base-image.txt" "G2: コメントのみの base-image.txt"; do
    if [[ "$label" == G1* ]]; then : > "$conf/base-image.txt"; else printf '# only a comment\n\n' > "$conf/base-image.txt"; fi
    run_launcher
    check "$label は既定値で通常起動が進む（rc=$rc）" \
      bash -c "[ $rc -eq 0 ] && grep -qxF 'BASE_IMAGE=docker.io/library/debian:stable' '$root/compose-env'"
    printf '%s\n' "$out" >> "$LOG_FILE"
    run_launcher_check
    check "$label を --check は既定値として報告する（rc=$rc）" \
      bash -c "[ $rc -eq 0 ] && printf '%s' \"\$0\" | grep -q 'base-image.txt は空、既定値'" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done

  # G3: 有効行が多いファイル（先頭が採用される）。grep | head -1 のパイプでは head の
  # 早期終了で grep が SIGPIPE を受け、pipefail 下で無言停止していた経路。
  { echo debian:stable; yes debian:testing | head -200000; } > "$conf/base-image.txt"
  run_launcher
  check "G3: 有効行 20 万行でも先頭行で通常起動が進む（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && grep -qxF 'BASE_IMAGE=docker.io/library/debian:stable' '$root/compose-env'"
  printf '%s\n' "$out" >> "$LOG_FILE"
  run_launcher_check
  check "G3: 有効行 20 万行を --check は先頭行で報告する（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && printf '%s' \"\$0\" | grep -qF '[INFO] ベースイメージ: debian:stable' && ! printf '%s' \"\$0\" | grep -q '既定値'" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # G4: 読めないファイル → 通常起動は ERROR で compose に進まず、--check は FAIL
  # （root は chmod 000 でも読めるため、その場合は判定せず SKIP を記録する）
  printf 'debian:testing\n' > "$conf/base-image.txt"
  chmod 000 "$conf/base-image.txt"
  if [[ "$(id -u)" -eq 0 ]]; then
    log "  G4: 読めない base-image.txt（root 実行のため SKIP）"
  else
    run_launcher
    check "G4: 読めない base-image.txt は ERROR で起動中止（rc=$rc）" \
      bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q 'base-image.txt' && [ ! -e '$root/compose-env' ]" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
    run_launcher_check
    check "G4: 読めない base-image.txt を --check は FAIL で報告する（rc=$rc）" \
      bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q '結果: FAIL'" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
  fi
  chmod 644 "$conf/base-image.txt"

  # G5: 有効値は完全名にして compose へ渡る（対照。#248）
  run_launcher
  check "G5: debian:testing が完全名で compose へ渡る（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && grep -qxF 'BASE_IMAGE=docker.io/library/debian:testing' '$root/compose-env'"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # G6: 許容範囲外の値は ERROR（既存挙動の固定）
  printf 'ubuntu:24.04\n' > "$conf/base-image.txt"
  run_launcher
  check "G6: 許容範囲外の値は ERROR で起動中止（rc=$rc）" \
    bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q '許容範囲外' && [ ! -e '$root/compose-env' ]" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  launcher_sandbox_cleanup
}


# IPv6 設定の誤受理と、build/run の片方だけ mode が変わる回帰を検出する。
# shellcheck disable=SC2016 # bash -c の位置引数を子シェル側で展開する。
run_ipv6_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR" value
  launcher_sandbox_init
  mkdir -p "$proj/.c3c"
  for value in '' 0 1; do
    printf 'C3C_IPV6=%s\n' "$value" > "$proj/.c3c/env"
    run_launcher
    if [[ "$value" == 1 ]]; then
      check "IPv6=1 は固定 override を run に渡す" \
        bash -c '[ "$1" -eq 0 ] && grep -qxF "$2/compose.ipv6.yml" "$3/compose-args"' _ "$rc" "$SCRIPT_DIR" "$root"
    else
      check "IPv6=$value は既定の Compose を維持" \
        bash -c '[ "$1" -eq 0 ] && ! grep -qF compose.ipv6.yml "$2/compose-args"' _ "$rc" "$root"
    fi
    printf '%s\n' "$out" >> "$LOG_FILE"
  done
  for value in 2 true '1 ' '1;echo unsafe'; do
    printf 'C3C_IPV6=%s\n' "$value" > "$proj/.c3c/env"
    run_launcher
    check "不正な IPv6=$value で起動を止める" \
      bash -c '[ "$1" -ne 0 ] && [ ! -f "$2/compose-args" ] && [[ "$3" == *ERROR:* ]]' _ "$rc" "$root" "$out"
    run_launcher_check
    check "不正な IPv6=$value を --check も拒否する" [ "$rc" -ne 0 ]
    printf '%s\n' "$out" >> "$LOG_FILE"
  done
  printf 'C3C_IPV6=1\n' > "$proj/.c3c/env"
  run_launcher TEST_IPV6_SUPPORT=
  check "IPv6 未対応の旧イメージでは起動前に -b を案内して拒否" \
    bash -c '[ "$1" -ne 0 ] && [ ! -e "$2/compose-args" ] && [[ "$3" == *"-b"* ]]' _ "$rc" "$root" "$out"
  run_launcher_check TEST_IPV6_SUPPORT=
  check "IPv6 未対応の旧イメージを --check も拒否" [ "$rc" -ne 0 ]
  launcher_sandbox_reset_records
  out=$(env -i HOME="$home" PATH="$bin:$PATH" TEST_IPV6_SUPPORT= "${SCRIPT_DIR}/c3c" -b "$proj" 2>&1) && rc=0 || rc=$?
  check "IPv6=1 の build と run は同じ override を使う" \
    bash -c '[ "$1" -eq 0 ] && [ "$(grep -cxF "$2/compose.ipv6.yml" "$3/compose-args")" -eq 2 ] && grep -qF "https://api.github.com/meta" "$3/curl-calls"' _ "$rc" "$SCRIPT_DIR" "$root"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # LY 系（改名 第 2 段、#241 で 3 に上げた）: io.c3c.image-layout が 3 でない既存イメージは compose を呼ばずに止まる。
  rm -f "$proj/.c3c/env"
  run_launcher TEST_IMAGE_LAYOUT=
  check "LY-1: 配置 label の無い既存イメージは -b を案内して起動を止める（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && [ ! -e "$2/compose-args" ] && [[ "$3" == *"io.c3c.image-layout"* && "$3" == *"-b"* ]]' _ "$rc" "$root" "$out"
  run_launcher TEST_IMAGE_LAYOUT=1
  check "LY-2: 配置 label が対応値以外でも止める（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && [ ! -e "$2/compose-args" ]' _ "$rc" "$root"
  run_launcher_check TEST_IMAGE_LAYOUT=
  check "LY-3: --check は配置 label の不一致を FAIL にする（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && printf "%s" "$2" | grep -q "結果: FAIL" && [[ "$2" == *"コンテナ内の配置に対応していません"* ]]' _ "$rc" "$out"
  run_launcher
  check "LY-4: 配置 label が 3 なら起動する（rc=$rc）" bash -c '[ "$1" -eq 0 ]' _ "$rc"
  # LY-8〜10（#241）: 配置 label が 2（記録の置き場を分ける前）のイメージは、通常起動と --check で止まり -b を案内する。-b なら通る。
  run_launcher TEST_IMAGE_LAYOUT=2
  check "LY-8: 配置 label が 2 の既存イメージは -b を案内して起動を止める（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && [ ! -e "$2/compose-args" ] && printf "%s" "$3" | grep -F "ERROR" | grep -F "今の c3c のコンテナ内の配置に対応していません" | grep -F "必要な値 3" | grep -qF -- "-b で再ビルド"' _ "$rc" "$root" "$out"
  run_launcher_check TEST_IMAGE_LAYOUT=2
  check "LY-9: --check は配置 label が 2 の既存イメージを FAIL にし -b を案内する（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && printf "%s" "$2" | grep -q "結果: FAIL" && printf "%s" "$2" | grep -F "今の c3c のコンテナ内の配置に対応していません" | grep -qF -- "-b で再ビルド"' _ "$rc" "$out"
  launcher_sandbox_reset_records
  out=$(env -i HOME="$home" PATH="$bin:$PATH" TEST_IMAGE_LAYOUT=2 "${SCRIPT_DIR}/c3c" -b "$proj" 2>&1) && rc=0 || rc=$?
  check "LY-10: -b なら配置 label が 2 でも止まらない（rc=$rc）" bash -c '[ "$1" -eq 0 ] && grep -qx build "$2/compose-args.1"' _ "$rc" "$root"
  # LY-5・6: image exists の不在（rc 1）以外の失敗（rc 125 等）は未ビルドと扱わず止める（PR #186 の Codex 指摘）。
  run_launcher TEST_IMAGE_EXISTS_RC=125
  check "LY-5: イメージの有無を確認できなければ compose を呼ばずに止める（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && [ ! -e "$2/compose-args" ] && [[ "$3" == *"イメージ"*"の有無を確認できません"* ]]' _ "$rc" "$root" "$out"
  run_launcher_check TEST_IMAGE_EXISTS_RC=125
  check "LY-6: --check もイメージの有無を確認できなければ FAIL にする（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && printf "%s" "$2" | grep -q "結果: FAIL" && [[ "$2" == *"の有無を確認できません"* ]]' _ "$rc" "$out"
  rm -f "$root/image-exists-called"
  run_launcher_check TEST_IMAGE_EXISTS_FIRST_RC=125 TEST_IMAGE_EXISTS_RC=1
  check "LY-7: --check は最初の検査失敗を再検査の結果で消さない（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && printf "%s" "$2" | grep -q "結果: FAIL" && [[ "$2" == *"の有無を確認できません"* ]]' _ "$rc" "$out"
  rm -f "$root/image-exists-called"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # MS 系（#243）: Claude 経路では、/cd を止める managed settings の label が 1 でない既存イメージで compose を呼ばずに止まる。
  run_launcher TEST_CLAUDE_MANAGED_SETTINGS=
  check "MS-1: managed settings の label の無い既存イメージは -b を案内して起動を止める（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && [ ! -e "$2/compose-args" ] && [[ "$3" == *"io.c3c.claude-managed-settings"* && "$3" == *"-b で再ビルドしてください（#243）"* ]]' _ "$rc" "$root" "$out"
  run_launcher TEST_CLAUDE_MANAGED_SETTINGS=1
  check "MS-2: managed settings の label が 1 なら起動する（rc=$rc）" bash -c '[ "$1" -eq 0 ]' _ "$rc"
  run_launcher_check TEST_CLAUDE_MANAGED_SETTINGS=
  check "MS-3: --check は managed settings の label の不一致を FAIL にする（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && printf "%s" "$2" | grep -q "結果: FAIL" && [[ "$2" == *"io.c3c.claude-managed-settings"* ]]' _ "$rc" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # L2 系（改名 第 2 段）: 単独の label は io.c3c.* だけを読み、旧 label へ fallback しない。
  rm -f "$proj/.c3c/env" "$root/legacy-label-reads"
  run_launcher
  local real_hash real_base
  real_hash=$(sed -n 's/^ASSET_HASH=//p' "$root/compose-env")
  real_base=$(sed -n 's/^BASE_IMAGE=//p' "$root/compose-env")
  run_launcher TEST_ASSET_HASH="$real_hash" TEST_BASE_IMAGE="$real_base"
  check "L2-1: 新 label が一致すればドリフトの WARNING なし" \
    bash -c "! printf '%s' \"\$0\" | grep -qE '境界アセット.*変更されています|ハッシュラベルがありません|ベースイメージの設定'" "$out"
  run_launcher TEST_ASSET_HASH= TEST_BASE_IMAGE="$real_base"
  check "L2-2: 新 label が空ならハッシュラベルなしの WARNING（旧 label へ fallback しない）" \
    bash -c "printf '%s' \"\$0\" | grep -q 'ハッシュラベルがありません'" "$out"
  run_launcher TEST_ASSET_HASH="$real_hash" TEST_BASE_IMAGE=bogus
  check "L2-3: base-image の新 label が違えば WARNING" \
    bash -c "printf '%s' \"\$0\" | grep -q 'ベースイメージの設定.*異なります'" "$out"
  run_launcher_check
  check "L2-4: 通常起動と --check は旧 label を読まない" bash -c "[ ! -e '$root/legacy-label-reads' ]"
  printf '%s\n' "$out" >> "$LOG_FILE"
  launcher_sandbox_cleanup
}

# prepare_claude_config_ro() の検証（PR #47）。
# shellcheck disable=SC2016  # bash -c の検証式は親で展開せず、位置引数を子シェル内で評価する
run_config_ro_launcher_tests() {
  local root bin home proj out rc d f SCRIPT_DIR="$SCRIPT_DIR"
  launcher_sandbox_init

  # C0: 通常起動前にも台帳・承認記録などを新規作成しない。
  local snapshot_ok=1
  snapshot_check_targets > "$root/check-before" 2>> "$LOG_FILE" || snapshot_ok=0
  run_launcher_check
  snapshot_check_targets > "$root/check-after" 2>> "$LOG_FILE" || snapshot_ok=0
  check "C0: 未起動プロジェクトの --check と保護対象の収集が成功する" [ "$snapshot_ok" -eq 1 -a "$rc" -eq 0 ]
  check "C0: --check は未作成の台帳・承認記録などを作らない" cmp "$root/check-before" "$root/check-after"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # A: 空の ~/.claude → 13 項目が空で作られ、作成が 13 行ログされ、すべてユーザー所有
  run_launcher
  local ok=1
  for d in "${CONFIG_RO_DIRS[@]}"; do [[ -d "$home/.claude/$d" ]] || ok=0; done
  for f in "${CONFIG_RO_FILES[@]}"; do [[ -f "$home/.claude/$f" ]] || ok=0; done
  [[ "$(cat "$home/.claude/settings.json")" == "{}" ]] || ok=0
  [[ ! -s "$home/.claude/CLAUDE.md" && ! -s "$home/.claude/statusline.sh" ]] || ok=0
  check "A: 欠けている 13 項目を空で作成する（rc=$rc）" [ "$ok" -eq 1 -a "$rc" -eq 0 ]
  check "A: 作成を 13 行ログする" \
    [ "$(printf '%s\n' "$out" | grep -c '読み取り専用保護のため空で作成')" -eq 13 ]
  check "A: 作成物がすべて実行ユーザー所有" \
    bash -c "out=\$(find '$home/.claude' -not -uid $(id -u) -print 2>&1); [[ \$? -eq 0 && -z \"\$out\" ]]"
  printf '%s\n' "$out" >> "$LOG_FILE"
  local ctx
  ctx=$(sed -n 's/^BUILD_CONTEXT_DIR=//p' "$root/compose-env")
  if [[ "$ctx" != "$SCRIPT_DIR/.build-context/"* || ! -d "$ctx" ]]; then
    check "C: 前提のステージングディレクトリが隔離領域にある" false
    launcher_sandbox_cleanup
    return
  fi

  # A2: 2 回目は何も作らず、作成ログも出ない（冪等）
  run_launcher
  check "A2: 2 回目の起動では作成ログが出ない（rc=$rc）" \
    [ "$rc" -eq 0 -a "$(printf '%s\n' "$out" | grep -c '読み取り専用保護のため空で作成')" -eq 0 ]

  # A3: ホストに中身のある dev-mods/ があっても、起動は止まらず中身も変えない（#201）
  printf 'host\n' > "$home/.claude/dev-mods/keep"
  run_launcher
  check "A3: 中身のある dev-mods/ で起動し、作成ログを出さない（rc=$rc）" \
    [ "$rc" -eq 0 -a "$(printf '%s\n' "$out" | grep -c '読み取り専用保護のため空で作成')" -eq 0 ]
  check "A3: dev-mods/ の中身を変えない" [ "$(cat "$home/.claude/dev-mods/keep")" = host ]
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -f "$home/.claude/dev-mods/keep"

  # B3: dev-mods/ の symlink も拒否する（#201。B2 と同じ理由）
  mkdir -p "$home/.claude/projects/dev-mods-target"
  rm -rf "$home/.claude/dev-mods"; ln -s projects/dev-mods-target "$home/.claude/dev-mods"
  launcher_sandbox_reset_records
  run_launcher
  check "B3: symlink の dev-mods/ は ERROR で起動中止（rc=$rc）" \
    bash -c '[ "$1" -ne 0 ] && printf "%s" "$2" | grep -F "ERROR" | grep -qF "/.claude/dev-mods が symlink です"' _ "$rc" "$out"
  check "B3: symlink の dev-mods/ の拒否では何も作成せず compose を呼ばない" \
    [ "$(printf '%s\n' "$out" | grep -c '読み取り専用保護のため空で作成')" -eq 0 -a ! -e "$root/compose-calls" ]
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -f "$home/.claude/dev-mods"; mkdir -p "$home/.claude/dev-mods"

  # C3: dev-mods/ だけが欠けているとき、--check は WARN し、作らない（#201）
  rm -rf "$home/.claude/dev-mods"
  run_launcher_check
  check "C3: --check は欠けている dev-mods/ を WARN する（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && ! printf "%s" "$2" | grep -qF "結果: FAIL" && printf "%s" "$2" | grep -F "WARN" | grep -qF "dev-mods が無い（通常起動時に空で作成）"' _ "$rc" "$out"
  check "C3: --check は dev-mods/ を作らない" [ ! -e "$home/.claude/dev-mods" ]
  printf '%s\n' "$out" >> "$LOG_FILE"
  mkdir -p "$home/.claude/dev-mods"

  # B: 型不一致（hooks がディレクトリでなく通常ファイル）→ fail-closed
  rm -rf "$home/.claude/hooks"; echo x > "$home/.claude/hooks"
  run_launcher
  check "B: 型不一致は ERROR で起動中止（rc=$rc）" \
    bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q 'hooks'" "$out"
  check "B: 型不一致の拒否では何も作成しない" \
    [ "$(printf '%s\n' "$out" | grep -c '読み取り専用保護のため空で作成')" -eq 0 ]
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -f "$home/.claude/hooks"; mkdir -p "$home/.claude/hooks"

  # B2: symlink（有効なものを含む）は拒否する。:ro の子マウントはリンク先に付くが、
  # リンク自体は rw の親マウント内に残るため、コンテナ内で rm + mkdir すれば
  # 書き込み可能な実体に置き換えられてしまう（保護の迂回）。
  mkdir -p "$home/.claude/projects/hooks-target"
  rm -rf "$home/.claude/hooks"; ln -s projects/hooks-target "$home/.claude/hooks"
  run_launcher
  check "B2: symlink の保護対象は ERROR で起動中止（rc=$rc）" \
    bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q 'hooks'" "$out"
  check "B2: symlink の拒否では何も作成しない" \
    [ "$(printf '%s\n' "$out" | grep -c '読み取り専用保護のため空で作成')" -eq 0 ]
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -f "$home/.claude/hooks"; mkdir -p "$home/.claude/hooks"

  # C: 既存の内容・台帳・承認記録・ステージングも --check で変更しない（#55）。
  # A の通常起動が作った台帳と .build-context に加えて、上書き検出用の内容を置く。
  rm -rf "$home/.claude/skills"
  check "C: 前提の起動台帳がある" test -s "$home/.local/state/c3c/projects"
  printf 'staging sentinel\n' > "$ctx/existing file"
  mkdir -p "$home/.local/state/c3c/mcp-approvals"
  printf 'approval sentinel\n' > "$home/.local/state/c3c/mcp-approvals/${ctx##*/}"
  printf 'project sentinel\n' > "$proj/existing file"
  snapshot_ok=1
  snapshot_check_targets > "$root/check-before" 2>> "$LOG_FILE" || snapshot_ok=0
  run_launcher_check
  snapshot_check_targets > "$root/check-after" 2>> "$LOG_FILE" || snapshot_ok=0
  check "C: --check の保護対象を収集できる（rc=$rc）" [ "$snapshot_ok" -eq 1 -a "$rc" -eq 0 ]
  check "C: --check は HOME・対象リポジトリ・build-context の内容と属性を変更しない" \
    cmp "$root/check-before" "$root/check-after"
  check "C: --check は欠けている項目を WARN で報告する" \
    bash -c "printf '%s' \"\$0\" | grep -q 'WARN' && printf '%s' \"\$0\" | grep -q 'skills'" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  mkdir -p "$home/.claude/skills"

  # C2: 台帳の実体不在を報告する失敗経路でも、台帳を修復・削除しない。
  printf '%s\n' "$root/deleted-project" >> "$home/.local/state/c3c/projects"
  snapshot_ok=1
  snapshot_check_targets > "$root/check-before" 2>> "$LOG_FILE" || snapshot_ok=0
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" --check 2>&1) && rc=0 || rc=$?
  snapshot_check_targets > "$root/check-after" 2>> "$LOG_FILE" || snapshot_ok=0
  check "C2: 台帳の実体不在を失敗として報告する" [ "$snapshot_ok" -eq 1 -a "$rc" -eq 1 ]
  check "C2: 失敗した --check も台帳と保護対象を変更しない" cmp "$root/check-before" "$root/check-after"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # D: 相対パスの CLAUDE_CONFIG_DIR は拒否（compose 側の相対解決基準と食い違うため）
  run_launcher CLAUDE_CONFIG_DIR=relative/dir
  check "D: 相対パスの CLAUDE_CONFIG_DIR は ERROR（rc=$rc）" \
    bash -c "[ $rc -ne 0 ] && printf '%s' \"\$0\" | grep -q 'ERROR' && printf '%s' \"\$0\" | grep -q 'CLAUDE_CONFIG_DIR'" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # E: ~/ 始まりは $HOME に展開され、その基点の .claude/ 配下に作られる
  # （基点ディレクトリ自体は存在が必須。無ければ他のマウント変数と同じく ERROR）
  mkdir -p "$home/cfgx" && printf '{}\n' > "$home/cfgx/.claude.json"
  run_launcher CLAUDE_CONFIG_DIR='~/cfgx'
  check "E: ~/ の CLAUDE_CONFIG_DIR を基点に作成する（rc=$rc）" \
    [ "$rc" -eq 0 -a -d "$home/cfgx/.claude/hooks" -a -f "$home/cfgx/.claude/settings.json" ]
  check "E: compose には展開済み絶対パスの CLAUDE_CONFIG_DIR が渡る" \
    grep -qxF "CLAUDE_CONFIG_DIR=$home/cfgx" "$root/compose-env"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # F: 作業ディレクトリが基点の .claude を含む（= 別の rw 経路で書ける）→ WARNING
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" "$home" 2>&1) && rc=0 || rc=$?
  check "F: 作業ディレクトリが ~/.claude を含むと WARNING（rc=$rc）" \
    bash -c "[ $rc -eq 0 ] && printf '%s' \"\$0\" | grep -q 'WARNING' && printf '%s' \"\$0\" | grep -q '別の rw'" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # G: 起動前から存在する型不一致・symlink は、先行する不足項目を作る前に拒否する
  #    （#131）。不正にするのは各配列の末尾（dirs の .git、files の
  #    statusline.sh）で、それより前の項目が作られないことを見る。既存の fixture を汚さない
  #    よう別基点へ隔離し、ケース・モードごとに基点ごと作り直す。
  local g_base g_cfg g_case g_name g_kind g_warn g_mode g_snap_ok
  g_base="$home/cfg131"; g_cfg="$g_base/.claude"
  while IFS='|' read -r g_case g_name g_kind g_warn; do
    for g_mode in run check; do
      if ! config_ro_fixture_setup "$g_base" "$g_name" "$g_kind"; then
        check "G: $g_case（$g_mode）の fixture を作成する" false
        continue
      fi
      g_snap_ok=1
      snapshot_config_ro_targets "$g_cfg" > "$root/g-before" 2>> "$LOG_FILE" || g_snap_ok=0
      launcher_sandbox_reset_records
      if [[ "$g_mode" == run ]]; then
        run_launcher CLAUDE_CONFIG_DIR="$g_base"
      else
        run_launcher_check CLAUDE_CONFIG_DIR="$g_base"
      fi
      snapshot_config_ro_targets "$g_cfg" > "$root/g-after" 2>> "$LOG_FILE" || g_snap_ok=0
      check "G: $g_case は ERROR で起動中止（$g_mode、rc=$rc）" \
        bash -c '[ "$1" -ne 0 ] && printf "%s" "$2" | grep -q "ERROR" && printf "%s" "$2" | grep -qF "$3"' \
          _ "$rc" "$out" "$g_name"
      # #159 の .claude.json のガードで止まって、本来の型検査に届かないまま通ることを防ぐ
      check "G: $g_case は .claude.json のガードで止まっていない（$g_mode）" \
        bash -c '! printf "%s" "$1" | grep -F "ERROR" | grep -qF ".claude.json"' _ "$out"
      # #132: gitfile の .git（worktree・submodule）は原因が分かるよう、.git 固有の案内を添える
      if [[ "$g_name" == .git && "$g_kind" == file ]]; then
        check "G: $g_case は gitfile の案内と README の限界 (8) を示す（$g_mode）" \
          bash -c 'printf "%s" "$1" | grep -F "ERROR" | grep -qF "gitfile" && printf "%s" "$1" | grep -qF "限界 (8)"' _ "$out"
      fi
      check "G: $g_case は保護対象を変更しない（$g_mode）" \
        bash -c '[ "$1" -eq 1 ] && cmp -s "$2" "$3"' _ "$g_snap_ok" "$root/g-before" "$root/g-after"
      check "G: $g_case は先行項目を作成しない（$g_mode）" \
        [ "$(printf '%s\n' "$out" | grep -c '読み取り専用保護のため空で作成')" -eq 0 ]
      check "G: $g_case は compose を呼ばない（$g_mode）" [ ! -e "$root/compose-calls" ]
      # --check は事前検査を通さず、不正項目より前の欠落を従来どおり WARN する（g_warn 件）
      if [[ "$g_mode" == check ]]; then
        check "G: $g_case は不正項目より前の欠落 $g_warn 件を WARN する（check）" \
          [ "$(printf '%s\n' "$out" | awk '/ERROR/ { exit } /が無い（通常起動時に空で作成）/ { n++ } END { print n + 0 }')" -eq "$g_warn" ]
      fi
      printf '%s\n' "$out" >> "$LOG_FILE"
    done
  done <<'GCASES'
G1 .git が gitfile|.git|file|9
G2 .git が有効 symlink|.git|link|9
G3 .git が dangling symlink|.git|dangling|9
G4 statusline.sh がディレクトリ|statusline.sh|dir|12
G5 statusline.sh が有効 symlink|statusline.sh|linkfile|12
G6 statusline.sh が dangling symlink|statusline.sh|dangling|12
GCASES
  rm -rf "$g_base"

  launcher_sandbox_cleanup
}

# plugin 別名マウント（#98）の検証。launcher がホスト側 plugins/ の綴りを
# コンテナ内の同じ絶対パスにも :ro で重ねる override（compose.plugins-alias.yml）を選び、
# build・run の各呼び出しへ export と override を渡すこと。判定関数 plugins_alias_target()
# は副作用が無いので、関数定義だけを抽出して /home/node を作らずに一致分岐まで検証する。
# shellcheck disable=SC2016  # bash -c の検証式は親で展開せず、位置引数を子シェル内で評価する
run_plugins_alias_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR"
  launcher_sandbox_init
  log "## plugin 別名マウント（compose.plugins-alias.yml、#98）"

  # T: 判定関数の単体検査（関数抽出。ファイルシステムに触れない）。
  # 各行は <ケース名>|<base の綴り>|<HOME>|<期待 rc>|<期待 stdout>。
  local fn t_case t_base t_home t_rc t_out got_rc got_out
  fn=$(sed -n '/^plugins_alias_target()/,/^}/p' "${SCRIPT_DIR}/c3c")
  check "T: plugins_alias_target() を抽出できる" [ -n "$fn" ]
  while IFS='|' read -r t_case t_base t_home t_rc t_out; do
    got_out=$(bash -euo pipefail -c "$fn"$'\n''plugins_alias_target "$1" "$2"' _ "$t_base" "$t_home" 2>/dev/null) && got_rc=0 || got_rc=$?
    check "T: $t_case → rc=$t_rc" [ "$got_rc" = "$t_rc" -a "$got_out" = "$t_out" ]
  done <<'CASES'
通常の HOME 配下|/home/u|/home/u|0|/home/u/.claude/plugins
末尾スラッシュ|/home/u/|/home/u|0|/home/u/.claude/plugins
末尾の /.|/home/u/.|/home/u|0|/home/u/.claude/plugins
二重スラッシュ|/home//u|/home/u|0|/home/u/.claude/plugins
HOME 側の末尾スラッシュ|/home/u|/home/u/|0|/home/u/.claude/plugins
HOME 配下のサブディレクトリ|/home/u/cfg|/home/u|0|/home/u/cfg/.claude/plugins
コンテナ内パスと一致|/home/node|/home/node|1|
コンテナ内パスと一致（末尾スラッシュ）|/home/node/|/home/node|1|
コンテナ内パスと一致（HOME が /）|/home/node|/|1|
コンテナ内パスと一致（HOME が不正）|/home/node|/home/./u|1|
コンテナ内パスと一致（HOME が別）|/home/node|/home/u|1|
HOME 配下でない|/opt/cfg|/home/u|2|
HOME の実体パス綴り違い|/mnt/real/u|/home/u|2|
HOME と前方一致するだけの別ディレクトリ|/home/user2|/home/u|2|
親ディレクトリ参照|/home/u/../x|/home/u|2|
内部の /./|/home/./u|/home/u|2|
ルート|/|/|2|
/workspace 配下|/workspace/cfg|/workspace|2|
/data と一致|/data|/data|2|
/shared 配下|/shared/u|/shared|2|
/home/node 配下|/home/node/cfg|/home/node|2|
CASES

  # P1: 既定（CLAUDE_CONFIG_DIR 未設定）→ run 呼び出しに export と override が渡る
  run_launcher
  check "P1: 既定で別名を export し override を run に渡す（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && [ "$(cat "$3/compose-calls")" -eq 1 ] \
      && grep -qxF "CLAUDE_PLUGINS_HOST_PATH=$2/.claude/plugins" "$3/compose-env.1" \
      && grep -qxF "$4/compose.plugins-alias.yml" "$3/compose-args.1"' _ "$rc" "$home" "$root" "$SCRIPT_DIR"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # P2: -b では build・run の各呼び出しに export と override が 1 回ずつ渡る
  launcher_sandbox_reset_records
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" -b "$proj" 2>&1) && rc=0 || rc=$?
  check "P2: -b の build と run の各呼び出しに別名が渡る（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && [ "$(cat "$3/compose-calls")" -eq 2 ] \
      && grep -qx build "$3/compose-args.1" && grep -qx run "$3/compose-args.2" \
      && grep -qxF "CLAUDE_PLUGINS_HOST_PATH=$2/.claude/plugins" "$3/compose-env.1" \
      && grep -qxF "CLAUDE_PLUGINS_HOST_PATH=$2/.claude/plugins" "$3/compose-env.2" \
      && [ "$(grep -cxF "$4/compose.plugins-alias.yml" "$3/compose-args.1")" -eq 1 ] \
      && [ "$(grep -cxF "$4/compose.plugins-alias.yml" "$3/compose-args.2")" -eq 1 ] \
      && grep -qF "https://api.github.com/meta" "$3/curl-calls"' _ "$rc" "$home" "$root" "$SCRIPT_DIR"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # P3: IPv6=1 併用の -b では両 override が build・run の各呼び出しに 1 回ずつ共存する
  mkdir -p "$proj/.c3c"
  printf 'C3C_IPV6=1\n' > "$proj/.c3c/env"
  launcher_sandbox_reset_records
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" -b "$proj" 2>&1) && rc=0 || rc=$?
  check "P3: IPv6 override と別名 override が build・run に共存する（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && [ "$(cat "$2/compose-calls")" -eq 2 ] && for n in 1 2; do
      [ "$(grep -cxF "$3/compose.ipv6.yml" "$2/compose-args.$n")" -eq 1 ] || exit 1
      [ "$(grep -cxF "$3/compose.plugins-alias.yml" "$2/compose-args.$n")" -eq 1 ] || exit 1
    done && grep -qF "https://api.github.com/meta" "$2/curl-calls"' _ "$rc" "$root" "$SCRIPT_DIR"
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -f "$proj/.c3c/env"

  # P4: CLAUDE_CONFIG_DIR=~/cfg/（末尾スラッシュ）→ 正規化した綴りで別名を付ける
  mkdir -p "$home/cfg" && printf '{}\n' > "$home/cfg/.claude.json"
  run_launcher CLAUDE_CONFIG_DIR='~/cfg/'
  check "P4: ~/cfg/ の別名は正規化した綴り（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && grep -qxF "CLAUDE_PLUGINS_HOST_PATH=$2/cfg/.claude/plugins" "$3/compose-env"' _ "$rc" "$home" "$root"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # P5: HOME がシンボリックリンク → launcher は綴り（リンク）を保つ（実体パスに解決しない）
  ln -s "$home" "$root/home-link"
  launcher_sandbox_reset_records
  out=$(env -i HOME="$root/home-link" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" "$proj" 2>&1) && rc=0 || rc=$?
  check "P5: symlink の HOME でも別名はリンクの綴り（rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && grep -qxF "CLAUDE_PLUGINS_HOST_PATH=$2/home-link/.claude/plugins" "$2/compose-env"' _ "$rc" "$root"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # P6: 範囲外（基点が $HOME 配下でない）→ WARNING を出し、override も export も無い。
  # 起動は止めない（plugin が読めないだけで境界には影響しない）。--check も同じ WARNING。
  mkdir -p "$root/outside" && printf '{}\n' > "$root/outside/.claude.json"
  run_launcher CLAUDE_CONFIG_DIR="$root/outside" CLAUDE_PLUGINS_HOST_PATH=/workspace
  check "P6: HOME 配下でない基点は WARNING で別名を付けない（注入値も残さない、rc=$rc）" \
    bash -c '[ "$1" -eq 0 ] && [[ "$2" == *WARNING*plugins/* ]] \
      && grep -q . "$3/compose-env" && grep -qx run "$3/compose-args" \
      && ! grep -q "^CLAUDE_PLUGINS_HOST_PATH=" "$3/compose-env" \
      && ! grep -qF compose.plugins-alias.yml "$3/compose-args"' _ "$rc" "$out" "$root"
  printf '%s\n' "$out" >> "$LOG_FILE"
  run_launcher_check CLAUDE_CONFIG_DIR="$root/outside"
  check "P6: --check も同じ WARNING を出す（rc=$rc）" bash -c '[[ "$1" == *WARNING*plugins/* ]]' _ "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # P7: --check は保護対象（HOME・対象リポジトリ・build-context）を変更しない。
  # 基点不正では成功風の [OK] を出さず、.claude 不在（早期 return 経路）でも別名は判定する。
  local snapshot_ok label expect
  local -a cargs
  mkdir -p "$home/bare"
  for label in 既定 範囲外 基点不正 .claude不在; do
    case "$label" in
      既定) cargs=(); expect="[OK]   plugin 別名: $home/.claude/plugins" ;;
      範囲外) cargs=(CLAUDE_CONFIG_DIR="$root/outside"); expect="WARNING" ;;
      基点不正) cargs=(CLAUDE_CONFIG_DIR=/nonexistent-plugins-alias); expect="" ;;
      .claude不在) cargs=(CLAUDE_CONFIG_DIR="$home/bare"); expect="[OK]   plugin 別名: $home/bare/.claude/plugins" ;;
    esac
    snapshot_ok=1
    snapshot_check_targets > "$root/check-before" 2>> "$LOG_FILE" || snapshot_ok=0
    run_launcher_check "${cargs[@]}"
    snapshot_check_targets > "$root/check-after" 2>> "$LOG_FILE" || snapshot_ok=0
    check "P7: --check（$label）は保護対象を変更しない" \
      bash -c '[ "$1" -eq 1 ] && cmp -s "$2/check-before" "$2/check-after"' _ "$snapshot_ok" "$root"
    if [[ -n "$expect" ]]; then
      check "P7: --check（$label）の判定表示" bash -c '[[ "$1" == *"$2"* ]]' _ "$out" "$expect"
    else
      check "P7: --check（$label）は成功風の別名表示を出さない（rc=$rc）" \
        bash -c '[ "$1" -ne 0 ] && [[ "$2" != *"plugin 別名"* ]]' _ "$rc" "$out"
    fi
    printf '%s\n' "$out" >> "$LOG_FILE"
  done

  launcher_sandbox_cleanup
}

# 指示ファイル・スキルの追加共有（#99）の検証。launcher が opt-in と値を検証し、
# compose.shared-home.yml / compose.shared-host.yml / compose.agents.yml を build・run の各呼び出しへ
# export と一緒に渡すこと、不正値と HOME 外・保護先と重なる値を compose に到達する前に拒否すること。
# shellcheck disable=SC2016  # bash -c の検証式は親で展開せず、位置引数を子シェル内で評価する
run_instruction_mount_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR" value
  launcher_sandbox_init
  log "## 指示ファイルとスキルの追加共有（#99）"
  mkdir -p "$home/obsidian-vault/knowledge" "$home/.agents/skills" "$proj/.c3c"
  printf '索引\n' > "$home/obsidian-vault/knowledge/索引.md"

  run_launcher SHARED_MOUNT="$home/obsidian-vault" \
    CLAUDE_SHARED_HOME_PATH=/tmp/injected CLAUDE_SHARED_HOST_PATH=/tmp/injected
  check "未設定なら /shared のみで内部別名変数も破棄する" \
    bash -c '[ "$1" = 0 ] && ! grep -qE "compose\.(shared|agents)|^CLAUDE_SHARED_(HOME|HOST)_PATH=" "$2/compose-args" "$2/compose-env"' _ "$rc" "$root"

  printf 'SHARED_MOUNT=~/obsidian-vault\nSHARED_MOUNT_HOME_ALIAS=1\nAGENTS_DIR=~/.agents\n' > "$proj/.c3c/env"
  run_launcher
  check "env の opt-in が ~/ とホスト絶対パスの別名、およびスキル共有を渡す" \
    bash -c '[ "$1" = 0 ] && grep -qxF "CLAUDE_SHARED_HOME_PATH=/home/node/obsidian-vault" "$2/compose-env" && grep -qxF "CLAUDE_SHARED_HOST_PATH=$3/obsidian-vault" "$2/compose-env" && grep -qxF "AGENTS_DIR=$3/.agents" "$2/compose-env" && grep -qxF "$4/compose.shared-home.yml" "$2/compose-args" && grep -qxF "$4/compose.shared-host.yml" "$2/compose-args" && grep -qxF "$4/compose.agents.yml" "$2/compose-args"' _ "$rc" "$root" "$home" "$SCRIPT_DIR"
  printf '%s\n' "$out" >> "$LOG_FILE"

  local snapshot_ok=1
  snapshot_check_targets > "$root/before" 2>> "$LOG_FILE" || snapshot_ok=0
  run_launcher_check
  snapshot_check_targets > "$root/after" 2>> "$LOG_FILE" || snapshot_ok=0
  check "有効な --check は追加共有を診断し対象を変更しない" \
    bash -c '[ "$1" -eq 1 ] && [ "$2" = 0 ] && [[ "$3" == *"/home/node/obsidian-vault"* && "$3" == *"AGENTS_DIR"* ]] && cmp -s "$4/before" "$4/after"' _ "$snapshot_ok" "$rc" "$out" "$root"

  launcher_sandbox_reset_records
  out=$(env -i HOME="$home" PATH="$bin:$PATH" C3C_IPV6=1 \
    "${SCRIPT_DIR}/c3c" -b "$proj" 2>&1) && rc=0 || rc=$?
  check "build と run に共有・スキル・plugin・IPv6 の override が共存する" \
    bash -c '[ "$1" = 0 ] && [ "$(cat "$2/compose-calls")" = 2 ] && grep -qF "https://api.github.com/meta" "$2/curl-calls" || exit 1
      for n in 1 2; do for f in shared-home shared-host agents plugins-alias ipv6; do
        grep -qxF "$3/compose.$f.yml" "$2/compose-args.$n" || exit 1
      done; done' _ "$rc" "$root" "$SCRIPT_DIR"
  printf '%s\n' "$out" >> "$LOG_FILE"
  : > "$proj/.c3c/env"

  # ガードを落とすと、これらが compose に到達して設定を隠すか、ホストに空の実体を作る。
  for value in '' 2 true '1 '; do
    [[ -n "$value" ]] || continue
    run_launcher SHARED_MOUNT_HOME_ALIAS="$value" SHARED_MOUNT="$home/obsidian-vault"
    check "別名フラグの不正値 '$value' を起動時に拒否する" \
      bash -c '[ "$1" != 0 ] && [[ "$2" == *"ERROR:"* ]] && [ ! -e "$3/compose-env" ]' _ "$rc" "$out" "$root"
    run_launcher_check SHARED_MOUNT_HOME_ALIAS="$value" SHARED_MOUNT="$home/obsidian-vault"
    check "別名フラグの不正値 '$value' を --check も拒否する" [ "$rc" -ne 0 ]
  done
  mkdir -p "$home/.claude/notes" "$home/.config/notes" "$home/nested/vault" "$root/outside"
  for value in '' "$home" "$root/outside" "$home/.claude" "$home/.claude/notes" "$home/.agents" "$home/.config/notes" "$home/nested/../obsidian-vault"; do
    run_launcher SHARED_MOUNT_HOME_ALIAS=1 SHARED_MOUNT="$value"
    check "未指定・HOME外・保護先と重なる別名を拒否する: $value" \
      bash -c '[ "$1" != 0 ] && [[ "$2" == *"ERROR:"* ]] && [ ! -e "$3/compose-env" ]' _ "$rc" "$out" "$root"
    run_launcher_check SHARED_MOUNT_HOME_ALIAS=1 SHARED_MOUNT="$value"
    check "--check も同じ別名を拒否する: $value" [ "$rc" -ne 0 ]
  done
  for value in relative "$home/missing-agents" "$home/obsidian-vault/knowledge/索引.md"; do
    run_launcher AGENTS_DIR="$value"
    check "不正な AGENTS_DIR を compose 前に拒否する: $value" \
      bash -c '[ "$1" != 0 ] && [[ "$2" == *"AGENTS_DIR"* ]] && [ ! -e "$3/compose-env" ]' _ "$rc" "$out" "$root"
    run_launcher_check AGENTS_DIR="$value"
    check "--check も同じ AGENTS_DIR を拒否する: $value" [ "$rc" -ne 0 ]
  done
  run_launcher SHARED_MOUNT_HOME_ALIAS=1 SHARED_MOUNT="$home/nested/vault/" AGENTS_DIR="$home/.agents"
  check "HOME 配下の階層を保ち末尾 / を正規化する" \
    bash -c '[ "$1" = 0 ] && grep -qxF "CLAUDE_SHARED_HOME_PATH=/home/node/nested/vault" "$2/compose-env"' _ "$rc" "$root"
  run_launcher AGENTS_DIR="$home/.agents" EXTRA_MOUNT="$home"
  check "別 rw マウントによるスキル共有への書き込み経路を警告する" \
    bash -c '[ "$1" = 0 ] && [[ "$2" == *"WARNING:"*"AGENTS_DIR"*"rw"* ]]' _ "$rc" "$out"
  ln -s "$home/obsidian-vault" "$home/vault-link"
  run_launcher SHARED_MOUNT_HOME_ALIAS=1 SHARED_MOUNT="$home/vault-link"
  check "symlink の SHARED_MOUNT は綴りを別名に、実体を /shared の source にする" \
    bash -c '[ "$1" = 0 ] && grep -qxF "CLAUDE_SHARED_HOME_PATH=/home/node/vault-link" "$2/compose-env" && grep -qxF "CLAUDE_SHARED_HOST_PATH=$3/vault-link" "$2/compose-env" && grep -qxF "SHARED_MOUNT=$(cd "$3/obsidian-vault" && pwd -P)" "$2/compose-env"' _ "$rc" "$root" "$home"

  # #112-1: AGENTS_DIR は -d（カーネル）と同じ物理解決にする。<root>/alk は別の場所を指す symlink で、
  # <root>/alk/../agx は論理解決なら <root>/agx、物理解決なら <root>/p/agx。両方を作って区別する。
  local real_root
  real_root="$(cd "$root" && pwd -P)"
  mkdir -p "$root/p/sub" "$root/p/agx" "$root/agx"
  ln -s "$root/p/sub" "$root/alk"
  run_launcher AGENTS_DIR="$root/alk/../agx"
  check "AGENTS_DIR の symlink の後の .. は物理解決する（rc=$rc）" \
    bash -c '[ "$1" = 0 ] && grep -qxF "AGENTS_DIR=$3/p/agx" "$2/compose-env"' _ "$rc" "$root" "$real_root"
  printf '%s\n' "$out" >> "$LOG_FILE"

  # #112-2: 実体名のコロン・末尾の改行は、綴りの検査を通っても実体の検査で止める。末尾の改行を
  # 落とした同名のディレクトリも作り、そちらへ黙って流れないことを見る。
  mkdir -p "$home/real:vault" "$root/ag:colon" "$home/nlvault"$'\n' "$home/nlvault" "$root/agnl"$'\n' "$root/agnl"
  ln -s "$home/real:vault" "$home/colon-link"
  ln -s "$root/ag:colon" "$home/ag-colon-link"
  ln -s "$home/nlvault"$'\n' "$home/nl-link"
  ln -s "$root/agnl"$'\n' "$home/ag-nl-link"
  for value in "$home/colon-link" "$home/nl-link"; do
    run_launcher SHARED_MOUNT_HOME_ALIAS=1 SHARED_MOUNT="$value"
    check "実体名にコロンか末尾の改行がある SHARED_MOUNT を拒否する: ${value##*/}（rc=$rc）" \
      bash -c '[ "$1" != 0 ] && [[ "$2" == *"ERROR:"*"SHARED_MOUNT"* ]] && [ ! -e "$3/compose-env" ]' _ "$rc" "$out" "$root"
    run_launcher_check SHARED_MOUNT_HOME_ALIAS=1 SHARED_MOUNT="$value"
    check "--check も同じ SHARED_MOUNT を拒否する: ${value##*/}" [ "$rc" -ne 0 ]
  done
  for value in "$home/ag-colon-link" "$home/ag-nl-link"; do
    run_launcher AGENTS_DIR="$value"
    check "実体名にコロンか末尾の改行がある AGENTS_DIR を拒否する: ${value##*/}（rc=$rc）" \
      bash -c '[ "$1" != 0 ] && [[ "$2" == *"ERROR:"*"AGENTS_DIR"* ]] && [ ! -e "$3/compose-env" ]' _ "$rc" "$out" "$root"
    run_launcher_check AGENTS_DIR="$value"
    check "--check も同じ AGENTS_DIR を拒否する: ${value##*/}" [ "$rc" -ne 0 ]
  done

  # #112-3: AGENTS_DIR が / そのもの、または / を指す symlink でも、rw の source との重なりを警告する（拒否しない）。
  ln -s / "$home/rootlink"
  for value in / "$home/rootlink"; do
    run_launcher AGENTS_DIR="$value"
    check "AGENTS_DIR=$value は rw の重なりを WARNING にする（rc=$rc）" \
      bash -c '[ "$1" = 0 ] && [[ "$2" == *"WARNING:"*"AGENTS_DIR"*"rw"* ]]' _ "$rc" "$out"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done
  launcher_sandbox_cleanup
}

# HOME 配下のディレクトリを ~ の同じ位置に rw（HOME_MOUNT）か :ro（HOME_MOUNT_RO）でつなぐ（#259）。
# 値は .c3c/env に書く。異常系は起動と --check の両方で、ERROR とキー名・compose へ到達しないことを見る。
# shellcheck disable=SC2016,SC2088  # bash -c の検証式は子シェル内で評価する。~ は展開しない値として env に書く
run_home_mount_launcher_tests() {
  local root bin home proj out rc SCRIPT_DIR="$SCRIPT_DIR" value key real_home
  launcher_sandbox_init
  log "## HOME 配下を ~ の同じ位置につなぐ（HOME_MOUNT・HOME_MOUNT_RO、#259）"
  mkdir -p "$proj/.c3c" "$home/data/pair" "$home/data/guard" "$home/.ssh" "$home/a:b" "$home/secrets/c3c" \
    "$home/dot" "$home/agents/sub" "$home/x/agents" "$home/cfg/.claude" "$home/vault/sub" "$home/d/g" \
    "$home/.local/state/c3c" "$home/f" "$root/outside" "$home/nl"$'\n' "$home/nl"
  chmod 700 "$home/secrets/c3c"
  printf '{}\n' > "$home/cfg/.claude.json"
  printf '[user]\n' > "$home/dot/gitconfig"
  ln -s "$home/data/pair" "$home/link"
  ln -s "$home/.ssh" "$home/l-ssh"
  ln -s "$root/outside" "$home/l-out"
  ln -s / "$home/l-root"
  ln -s "$home/.claude" "$home/l-claude"
  ln -s "$home" "$home/l-home"
  ln -s "$home/a:b" "$home/l-colon"
  ln -s "$home/nl"$'\n' "$home/l-nl"
  ln -s "$home/dot/gitconfig" "$home/gc-link"
  ln -s "$home/data/guard" "$home/f/l"
  ln -s "$home/data/pair" "$home/s1"
  ln -s "$home/data/pair" "$home/s2"
  real_home="$(cd "$home" && pwd -P)"

  # 異常系: 起動は rc≠0・同じ ERROR 行にキー名が語として現れる（HOME_MOUNT は HOME_MOUNT_RO の一部に一致しない）・
  # compose へ到達しない。--check も rc≠0 と同じ条件。別のガードの ERROR と INFO のキー名の一覧の組では通らない。
  # 引数: $1=期待するキー名、$2=説明、$3=同じ ERROR 行に現れる文（出どころの名前。#287。省くと見ない）、$4 以降=シェル環境の変数。
  # .c3c/env は呼び出し側が $proj/.c3c/env に書く。
  hm_expect_reject() {
    run_launcher "${@:4}"
    check "$2（起動）" \
      bash -c '[ "$1" != 0 ] && grep -F "ERROR:" <<< "$2" | grep -F -- "$5" | grep -qE "(^|[^A-Z_])$4([^A-Z_]|\$)" && [ ! -e "$3/compose-env" ]' _ "$rc" "$out" "$root" "$1" "${3:-}"
    printf '%s\n' "$out" >> "$LOG_FILE"
    run_launcher_check "${@:4}"
    check "$2（--check）" \
      bash -c '[ "$1" != 0 ] && grep -F "ERROR:" <<< "$2" | grep -F -- "$4" | grep -qE "(^|[^A-Z_])$3([^A-Z_]|\$)"' _ "$rc" "$out" "$1" "${3:-}"
  }

  # 正常系
  printf 'HOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
  run_launcher
  check "正常: HOME_MOUNT を /home/node の同じ位置に rw で渡す" \
    bash -c '[ "$1" = 0 ] && grep -qxF "C3C_HOME_MOUNT_SOURCE=$3/data/pair" "$2/compose-env" && grep -qxF "C3C_HOME_MOUNT_TARGET=/home/node/data/pair" "$2/compose-env" && grep -qxF "$4/compose.home-mount.yml" "$2/compose-args" && ! grep -qF "compose.home-mount-ro.yml" "$2/compose-args"' _ "$rc" "$root" "$real_home" "$SCRIPT_DIR"
  printf '%s\n' "$out" >> "$LOG_FILE"

  printf 'HOME_MOUNT_RO=~/data/guard\n' > "$proj/.c3c/env"
  run_launcher
  check "正常: HOME_MOUNT_RO を ro で渡す" \
    bash -c '[ "$1" = 0 ] && grep -qxF "C3C_HOME_MOUNT_RO_SOURCE=$3/data/guard" "$2/compose-env" && grep -qxF "C3C_HOME_MOUNT_RO_TARGET=/home/node/data/guard" "$2/compose-env" && grep -qxF "$4/compose.home-mount-ro.yml" "$2/compose-args" && ! grep -qF "compose.home-mount.yml" "$2/compose-args"' _ "$rc" "$root" "$real_home" "$SCRIPT_DIR"

  printf 'HOME_MOUNT=~/data/pair\nHOME_MOUNT_RO=~/data/guard\n' > "$proj/.c3c/env"
  run_launcher
  check "正常: 両方を並べて渡す" \
    bash -c '[ "$1" = 0 ] && grep -qxF "$3/compose.home-mount.yml" "$2/compose-args" && grep -qxF "$3/compose.home-mount-ro.yml" "$2/compose-args" && grep -qxF "C3C_HOME_MOUNT_TARGET=/home/node/data/pair" "$2/compose-env" && grep -qxF "C3C_HOME_MOUNT_RO_TARGET=/home/node/data/guard" "$2/compose-env"' _ "$rc" "$root" "$SCRIPT_DIR"
  check "境界キーの一覧に出す" \
    bash -c 'line=$(grep -F "境界に影響するキー" <<< "$1") && [[ " $line " == *" HOME_MOUNT "* && "$line" == *" HOME_MOUNT_RO"* ]]' _ "$out"

  local snapshot_ok=1
  snapshot_check_targets > "$root/before" 2>> "$LOG_FILE" || snapshot_ok=0
  run_launcher_check
  snapshot_check_targets > "$root/after" 2>> "$LOG_FILE" || snapshot_ok=0
  check "正常: --check は両方を診断し対象を変えない" \
    bash -c '[ "$1" -eq 1 ] && [ "$2" = 0 ] && [[ "$3" == *"HOME_MOUNT:"*"/home/node/data/pair"*"(rw)"* && "$3" == *"HOME_MOUNT_RO:"*"(ro)"* ]] && cmp -s "$4/before" "$4/after"' _ "$snapshot_ok" "$rc" "$out" "$root"
  printf '%s\n' "$out" >> "$LOG_FILE"

  launcher_sandbox_reset_records
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" -b "$proj" 2>&1) && rc=0 || rc=$?
  check "-b でも build と run の両方に渡す" \
    bash -c '[ "$1" = 0 ] && [ "$(cat "$2/compose-calls")" = 2 ] || exit 1
      for n in 1 2; do
        for f in home-mount home-mount-ro; do grep -qxF "$3/compose.$f.yml" "$2/compose-args.$n" || exit 1; done
        for v in C3C_HOME_MOUNT_SOURCE C3C_HOME_MOUNT_TARGET C3C_HOME_MOUNT_RO_SOURCE C3C_HOME_MOUNT_RO_TARGET; do
          grep -qE "^$v=." "$2/compose-env.$n" || exit 1
        done
      done' _ "$rc" "$root" "$SCRIPT_DIR"
  printf '%s\n' "$out" >> "$LOG_FILE"

  printf 'HOME_MOUNT=~/data//pair/\n' > "$proj/.c3c/env"
  run_launcher
  check "正常: 末尾の / と // を正規化する" \
    bash -c '[ "$1" = 0 ] && grep -qxF "C3C_HOME_MOUNT_TARGET=/home/node/data/pair" "$2/compose-env"' _ "$rc" "$root"

  printf 'HOME_MOUNT=~/link\n' > "$proj/.c3c/env"
  run_launcher
  check "正常: HOME の中を指す symlink は実体を source にし、綴りを target にする" \
    bash -c '[ "$1" = 0 ] && grep -qxF "C3C_HOME_MOUNT_SOURCE=$3/data/pair" "$2/compose-env" && grep -qxF "C3C_HOME_MOUNT_TARGET=/home/node/link" "$2/compose-env"' _ "$rc" "$root" "$real_home"

  local ok=1
  for value in none empty; do
    if [[ "$value" == none ]]; then : > "$proj/.c3c/env"; else printf 'HOME_MOUNT=\nHOME_MOUNT_RO=\n' > "$proj/.c3c/env"; fi
    run_launcher
    [[ "$rc" == 0 ]] && ! grep -qF "compose.home-mount" "$root/compose-args" && ! grep -q '^C3C_HOME_MOUNT' "$root/compose-env" || ok=0
  done
  check "既定: 未指定と空は何も渡さない" [ "$ok" -eq 1 ]

  : > "$proj/.c3c/env"
  run_launcher C3C_HOME_MOUNT_SOURCE=/ C3C_HOME_MOUNT_TARGET=/etc C3C_HOME_MOUNT_RO_SOURCE=/ C3C_HOME_MOUNT_RO_TARGET=/etc
  check "内部変数の注入を捨てる" \
    bash -c '[ "$1" = 0 ] && ! grep -q "^C3C_HOME_MOUNT" "$2/compose-env" && ! grep -qF "compose.home-mount" "$2/compose-args"' _ "$rc" "$root"

  # rw の別マウントと source が重なると警告して起動する（止めない）。
  mkdir -p "$home/data/pair/codex" "$home/data/guard/codex"
  local other sub
  for key in HOME_MOUNT HOME_MOUNT_RO; do
    if [[ "$key" == HOME_MOUNT ]]; then sub=pair; else sub=guard; fi
    for other in "EXTRA_MOUNT=~/data" "SHARED_MOUNT=~/data" "EXTRA_MOUNT=/" "EXTRA_MOUNT=~/"; do
      printf '%s\n%s=~/data/%s\n' "$other" "$key" "$sub" > "$proj/.c3c/env"
      run_launcher
      check "rw の別マウントと重なると警告して起動する: $key と $other" \
        bash -c '[ "$1" = 0 ] && grep -F "WARNING:" <<< "$2" | grep -F "$3" | grep -qF "重な"' _ "$rc" "$out" "$key"
      printf '%s\n' "$out" >> "$LOG_FILE"
    done
  done

  # 作業ディレクトリ（WORKING_DIR）との重なりも警告する。HOME 配下のプロジェクトから起動する。
  mkdir -p "$home/data/guard/wproj/.c3c"
  printf 'HOME_MOUNT_RO=~/data/guard\n' > "$home/data/guard/wproj/.c3c/env"
  launcher_sandbox_reset_records
  out=$(env -i HOME="$home" PATH="$bin:$PATH" "${SCRIPT_DIR}/c3c" "$home/data/guard/wproj" 2>&1) && rc=0 || rc=$?
  check "rw の別マウントと重なると警告して起動する: HOME_MOUNT_RO と作業ディレクトリ" \
    bash -c '[ "$1" = 0 ] && grep -F "WARNING:" <<< "$2" | grep -F "HOME_MOUNT_RO" | grep -qF "重な"' _ "$rc" "$out"

  # HOME_MOUNT_RO は、秘密や認証の置き場でない守っている領域（AGENTS_DIR など）とは重なっても止めない。
  printf 'AGENTS_DIR=~/x/agents\nHOME_MOUNT_RO=~/x\n' > "$proj/.c3c/env"
  run_launcher
  check "HOME_MOUNT_RO は守っている領域と重なっても止めない" \
    bash -c '[ "$1" = 0 ] && grep -qxF "C3C_HOME_MOUNT_RO_TARGET=/home/node/x" "$2/compose-env" && grep -qxF "$3/compose.home-mount-ro.yml" "$2/compose-args"' _ "$rc" "$root" "$SCRIPT_DIR"

  # 秘密と認証の置き場（SECRETS_DIR・CODEX_DIR・Claude 設定の .claude）は、どちらのキーでも重なれば止める。
  # 秘密と認証の置き場を ~ の別の位置に見せると、パスで隠す仕組み（作り直していない古いイメージに残る Copilot の
  # 起動口の sandbox など）から読めるようになり、パスで隠す仕組みを今後足しても効かなくなるため。秘密は決まった
  # マウント先だけに置く。
  mkdir -p "$home/secrets/c3c/sub"
  for pair in 'HOME_MOUNT_RO|SECRETS_DIR=~/secrets/c3c|~/secrets' 'HOME_MOUNT_RO|SECRETS_DIR=~/secrets|~/secrets/c3c/sub' \
              'HOME_MOUNT_RO|CODEX_DIR=~/data/guard/codex|~/data/guard' 'HOME_MOUNT|CODEX_DIR=~/data/pair/codex|~/data/pair' \
              'HOME_MOUNT_RO|CLAUDE_CONFIG_DIR=~/cfg|~/cfg'; do
    key="${pair%%|*}"; value="${pair#*|}"
    printf '%s\n%s=%s\n' "${value%%|*}" "$key" "${value#*|}" > "$proj/.c3c/env"
    hm_expect_reject "$key" "秘密と認証の置き場と重なると止まる: ${value%%|*} と $key=${value#*|}"
  done

  # 守っている領域が / のとき（AGENTS_DIR=/ と、/ を指す symlink）も、HOME_MOUNT はその中にあるので止まる。
  for value in / '~/l-root'; do
    printf 'AGENTS_DIR=%s\nHOME_MOUNT=~/data/pair\n' "$value" > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT "守っている領域が / でも止まる: AGENTS_DIR=$value"
  done

  # 守っている領域を指す symlink が HOME_MOUNT（rw）の中にあると、コンテナから symlink を差し替えられるので止める。
  mkdir -p "$home/lnk"
  ln -s "$home/dot/gitconfig" "$home/lnk/gitconfig"
  ln -s "$home/secrets/c3c" "$home/lnk/sec"
  ln -s "$home/agents" "$home/lnk/ag"
  ln -s "$home/cfg" "$home/lnk/cfg"
  mkdir -p "$home/codexreal"
  ln -s "$home/codexreal" "$home/lnk/codex"
  for value in 'GITCONFIG_FILE=~/lnk/gitconfig' 'SECRETS_DIR=~/lnk/sec' 'AGENTS_DIR=~/lnk/ag' 'CLAUDE_CONFIG_DIR=~/lnk/cfg' 'CODEX_DIR=~/lnk/codex'; do
    printf '%s\nHOME_MOUNT=~/lnk\n' "$value" > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT "守っている領域を指す symlink が HOME_MOUNT の中にあると止まる: $value"
  done

  # 解決の途中の段にある symlink が HOME_MOUNT の中にあっても止める（綴りと実体の両端は外にある。#260 の PR 後レビュー）。
  mkdir -p "$home/mc" "$home/cc2" "$home/realcc"
  printf '{}\n' > "$home/cc2/.claude.json"
  ln -s "$home/mc/cmid" "$home/cc2/.claude"; ln -s "$home/realcc" "$home/mc/cmid"
  ln -s "$home/mc/gmid" "$home/gc2"; ln -s "$home/dot/gitconfig" "$home/mc/gmid"
  ln -s "$home/mc/smid" "$home/sec2"; ln -s "$home/secrets/c3c" "$home/mc/smid"
  # symlink の先の .. で HOME_MOUNT の中を通って出る経路（~/mc/dsub は実のディレクトリ。コンテナが symlink に
  # 差し替えると .. の行き先が変わる）。
  mkdir -p "$home/mc/dsub" "$home/cc3" "$home/realcc3"
  printf '{}\n' > "$home/cc3/.claude.json"
  ln -s "$home/mc/dsub/../../realcc3" "$home/cc3/.claude"
  for value in 'CLAUDE_CONFIG_DIR=~/cc2' 'GITCONFIG_FILE=~/gc2' 'SECRETS_DIR=~/sec2' 'CLAUDE_CONFIG_DIR=~/cc3'; do
    printf '%s\nHOME_MOUNT=~/mc\n' "$value" > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT "解決の途中の symlink が HOME_MOUNT の中にあると止まる: $value"
  done

  # 途中の段が HOME_MOUNT の外（祖先や兄弟）にあるだけなら止めない（コンテナから差し替えられない。#260 の確認限定巡の N1）。
  # 引数: $1=説明、$2=期待する source、$3=期待する destination、$4=キー名。env は呼び出し側が書く。
  hm_expect_accept() {
    run_launcher
    check "$1（起動）" \
      bash -c '[ "$1" = 0 ] && grep -qxF "C3C_${5}_SOURCE=$3" "$2/compose-env" && grep -qxF "C3C_${5}_TARGET=$4" "$2/compose-env"' _ "$rc" "$root" "$2" "$3" "$4"
    printf '%s\n' "$out" >> "$LOG_FILE"
    run_launcher_check
    check "$1（--check）" bash -c '[ "$1" = 0 ] && [[ "$2" != *"ERROR:"* ]]' _ "$rc" "$out"
  }
  # B: HOME の中の symlink（~/work → ~/mntx）の下に、秘密の置き場と HOME_MOUNT が兄弟で並ぶ。
  mkdir -p "$home/mntx/sec" "$home/mntx/data"; chmod 700 "$home/mntx/sec"
  ln -s "$home/mntx" "$home/work"
  printf 'SECRETS_DIR=~/work/sec\nHOME_MOUNT=~/work/data\n' > "$proj/.c3c/env"
  hm_expect_accept "途中の symlink が HOME_MOUNT の祖先にあるだけなら止めない: SECRETS_DIR=~/work/sec と ~/work/data" \
    "$real_home/mntx/data" /home/node/work/data HOME_MOUNT
  # C: 秘密の置き場の symlink が .. で $HOME を出て入り直す（~/sec3 → ../home/realsec。.. で出るのは $HOME 自体）。
  mkdir -p "$home/realsec"; chmod 700 "$home/realsec"
  ln -s "../${home##*/}/realsec" "$home/sec3"
  for key in HOME_MOUNT HOME_MOUNT_RO; do
    printf 'SECRETS_DIR=~/sec3\n%s=~/data/pair\n' "$key" > "$proj/.c3c/env"
    hm_expect_accept ".. で出るディレクトリが HOME 自体なら止めない: SECRETS_DIR=~/sec3 と $key=~/data/pair" \
      "$real_home/data/pair" /home/node/data/pair "$key"
  done
  # A: $HOME の祖先が symlink（$root/top → realtop、HOME=$root/top/h）。
  hm_ancestor_link_case() {
    mkdir -p "$root/realtop/h/.claude" "$root/realtop/h/data/pair" "$root/realtop/h/data/guard"
    printf '{}\n' > "$root/realtop/h/.claude.json"
    ln -s "$root/realtop" "$root/top"
    local home="$root/top/h" real_top
    real_top="$(cd "$root/realtop/h" && pwd -P)"
    printf 'HOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
    hm_expect_accept "HOME の祖先が symlink でも止めない: HOME_MOUNT=~/data/pair" "$real_top/data/pair" /home/node/data/pair HOME_MOUNT
    printf 'HOME_MOUNT_RO=~/data/guard\n' > "$proj/.c3c/env"
    hm_expect_accept "HOME の祖先が symlink でも止めない: HOME_MOUNT_RO=~/data/guard" "$real_top/data/guard" /home/node/data/guard HOME_MOUNT_RO
  }
  hm_ancestor_link_case

  # 守っている領域のパスを解決できない（symlink のループ）と、比べずに通さず止める（#260 の PR 後レビュー）。
  ln -s "$home/cxa" "$home/.codex"; ln -s "$home/.codex" "$home/cxa"
  printf 'HOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
  hm_expect_reject HOME_MOUNT "守っている領域のパスが symlink のループで解決できないと止まる" \
    "ERROR: HOME の .codex（"
  rm -- "$home/.codex" "$home/cxa"
  # realpath 自体が失敗したときも止める（Sol I2 の再現の形。shim はこのパスのときだけ失敗し、ほかは本物に渡す）。
  mkdir -p "$home/rpfail"; chmod 700 "$home/rpfail"
  cat > "$bin/realpath" <<SHIM
#!/bin/bash
for a in "\$@"; do [[ "\$a" == *"/rpfail"* ]] && exit 1; done
exec "$(command -v realpath)" "\$@"
SHIM
  chmod +x "$bin/realpath"
  printf 'HOME_MOUNT_RO=~/data/guard\n' > "$proj/.c3c/env"
  hm_expect_reject HOME_MOUNT_RO "守っている領域のパスを realpath が解決できないと止まる" \
    "シェル環境の CODEX_HOME（" CODEX_HOME="$home/rpfail"
  rm -- "$bin/realpath"

  # 基点の .claude.json の実体も秘密と認証の置き場に入れる（dotfile 管理の symlink。#260 の PR 後レビュー）。
  mkdir -p "$home/dotf"
  mv -- "$home/.claude.json" "$home/dotf/claude.json"
  ln -s "$home/dotf/claude.json" "$home/.claude.json"
  for key in HOME_MOUNT HOME_MOUNT_RO; do
    printf '%s=~/dotf\n' "$key" > "$proj/.c3c/env"
    hm_expect_reject "$key" "基点の .claude.json の実体と重なると止まる: $key=~/dotf" \
      "秘密か認証の置き場（HOME の Claude 設定: "
  done
  rm -- "$home/.claude.json"; mv -- "$home/dotf/claude.json" "$home/.claude.json"

  # 異常系（両方のキー）
  for key in HOME_MOUNT HOME_MOUNT_RO; do
    for value in '~' '~/' "$home" "$root/outside" rel/path "$home/a/../b" "$home/missing" "$home/.ssh" "$home/.claude" \
                 "$home/.local/state/c3c" "$home/a:b"; do
      printf '%s=%s\n' "$key" "$value" > "$proj/.c3c/env"
      hm_expect_reject "$key" "不正な値を拒否する: $key=${value#"$home"}"
    done
    for value in l-ssh l-out l-root l-claude l-home; do
      printf '%s=~/%s\n' "$key" "$value" > "$proj/.c3c/env"
      hm_expect_reject "$key" "symlink の実体が条件を外れる値を拒否する: $key=~/$value"
    done
    for value in l-colon l-nl; do
      printf '%s=~/%s\n' "$key" "$value" > "$proj/.c3c/env"
      hm_expect_reject "$key" "実体の名前のコロンと制御文字を拒否する: $key=~/$value"
    done
  done

  # HOME_MOUNT が守っている領域を含むと止まる（HOME_MOUNT だけ）
  local pair
  for pair in 'SECRETS_DIR=~/secrets/c3c|~/secrets' 'GITCONFIG_FILE=~/dot/gitconfig|~/dot' 'GITCONFIG_FILE=~/gc-link|~/dot' \
              'AGENTS_DIR=~/agents|~/agents/sub' 'AGENTS_DIR=~/x/agents|~/x' 'CLAUDE_CONFIG_DIR=~/cfg|~/cfg'; do
    printf '%s\nHOME_MOUNT=%s\n' "${pair%%|*}" "${pair#*|}" > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT "HOME_MOUNT が守っている領域を含むと止まる: ${pair%%|*} と ${pair#*|}"
  done
  # RUN_DIR（c3c の checkout）が HOME 配下にある構成。隔離用コピーから起動する。
  hm_run_dir_case() {
    copy_launcher_runner "$home/tools/c3c" || {
      check "HOME_MOUNT が守っている領域を含むと止まる: RUN_DIR のコピーを作る" false
      return
    }
    local SCRIPT_DIR="$home/tools/c3c"
    printf 'HOME_MOUNT=~/tools\n' > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT "HOME_MOUNT が守っている領域を含むと止まる: RUN_DIR と ~/tools" \
      "守っている領域（c3c の checkout: "
  }
  hm_run_dir_case

  # ホストの ~/.codex（Codex の認証 auth.json と、ホストの Codex が読む config.toml・skills など）は秘密と認証の置き場として
  # 扱い、HOME の中の . で始まらない場所への symlink のときも、その実体を含むか、その中にある値は、どちらのキーでも
  # 止まる（. で始まる項目の検査は綴りでなく実体を見るので、ここでは効かない）。
  mkdir -p "$home/cxtop/codex/skills" "$home/cxtop/codex/plugins/cache"
  ln -s "$home/cxtop/codex" "$home/.codex"
  for key in HOME_MOUNT HOME_MOUNT_RO; do
    for value in '~/cxtop' '~/cxtop/codex' '~/cxtop/codex/skills' '~/cxtop/codex/plugins'; do
      printf '%s=%s\n' "$key" "$value" > "$proj/.c3c/env"
      hm_expect_reject "$key" "ホストの ~/.codex が symlink のとき、その実体と重なると止まる: $key=$value"
      check "ホストの ~/.codex が symlink のとき、止まる理由は ~/.codex の実体との重なり: $key=$value" \
        bash -c 'grep -F "ERROR:" <<< "$1" | grep -F "秘密か認証の置き場（HOME の .codex: " | grep -qF "$2/cxtop/codex）"' _ "$out" "$real_home"
    done
  done
  rm -- "$home/.codex"

  # ~/.codex が普通のディレクトリで、中の項目が HOME の中の別の場所への symlink のとき（dotfiles を stow などで置く形）も、
  # 認証（auth.json）と設定（config.toml）は秘密と認証の置き場として、plugin のキャッシュ（plugins/cache）は rw だけを
  # 止める守っている領域として、実体と重なる値を止める（v21 は plugins/cache だけを守っていた）。
  mkdir -p "$home/.codex" "$home/cxp/cache" "$home/cxa" "$home/cxc"
  printf '{}\n' > "$home/cxa/auth.json"; printf '\n' > "$home/cxc/config.toml"
  ln -s "$home/cxp" "$home/.codex/plugins"
  ln -s "$home/cxa/auth.json" "$home/.codex/auth.json"
  ln -s "$home/cxc/config.toml" "$home/.codex/config.toml"
  for pair in 'HOME_MOUNT|~/cxp' 'HOME_MOUNT|~/cxa' 'HOME_MOUNT_RO|~/cxa' 'HOME_MOUNT|~/cxc' 'HOME_MOUNT_RO|~/cxc'; do
    printf '%s=%s\n' "${pair%%|*}" "${pair#*|}" > "$proj/.c3c/env"
    hm_expect_reject "${pair%%|*}" "ホストの ~/.codex の中の項目が symlink のとき、その実体と重なると止まる: ${pair%%|*}=${pair#*|}"
  done
  # plugin のキャッシュは秘密ではないので、HOME_MOUNT_RO では止めない（v21 と同じ）。
  printf 'HOME_MOUNT_RO=~/cxp\n' > "$proj/.c3c/env"
  hm_expect_accept "ホストの ~/.codex の plugin のキャッシュの実体は HOME_MOUNT_RO なら止めない" "$real_home/cxp" /home/node/cxp HOME_MOUNT_RO
  rm -rf -- "${home:?}/.codex" "${home:?}/cxp" "${home:?}/cxa" "${home:?}/cxc"

  # ホストのシェル環境の CODEX_HOME（ホストの Codex の設定ディレクトリを別の場所にする）も、~/.codex と同じに守る。
  mkdir -p "$home/chome/plugins/cache"
  for key in HOME_MOUNT HOME_MOUNT_RO; do
    for value in '~/chome' '~/chome/plugins'; do
      printf '%s=%s\n' "$key" "$value" > "$proj/.c3c/env"
      run_launcher CODEX_HOME="$real_home/chome"
      check "ホストの CODEX_HOME と重なると止まる: $key=$value（起動）" \
        bash -c '[ "$1" != 0 ] && grep -F "ERROR:" <<< "$2" | grep -qF "秘密か認証の置き場（シェル環境の CODEX_HOME: $4/chome）" && [ ! -e "$3/compose-env" ]' _ "$rc" "$out" "$root" "$real_home"
      printf '%s\n' "$out" >> "$LOG_FILE"
      run_launcher_check CODEX_HOME="$real_home/chome"
      check "ホストの CODEX_HOME と重なると止まる: $key=$value（--check）" \
        bash -c '[ "$1" != 0 ] && grep -F "ERROR:" <<< "$2" | grep -qF "秘密か認証の置き場（シェル環境の CODEX_HOME: $3/chome）"' _ "$rc" "$out" "$real_home"
    done
  done
  printf 'HOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
  run_launcher CODEX_HOME="$home/chome"
  check "ホストの CODEX_HOME と重ならない HOME_MOUNT は通る" bash -c '[ "$1" = 0 ]' _ "$rc"
  # 末尾の / は比べる側（home_mount_forms()）が正規化するので、ここで落とさない（CODEX_HOME=/ が空になって漏れる）。
  run_launcher CODEX_HOME=/
  check "ホストの CODEX_HOME が / なら、どの HOME_MOUNT とも重なって止まる" \
    bash -c '[ "$1" != 0 ] && grep -F "ERROR:" <<< "$2" | grep -qF "秘密か認証の置き場（シェル環境の CODEX_HOME: /）"' _ "$rc" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  rm -rf -- "${home:?}/chome"

  # エラー文に、比べた相手の出どころの名前を出す（#287）。行: キー|.c3c/env の設定（無ければ空）|キーの値|期待する文。
  mkdir -p "$home/.codex/plugins" "$home/cxp/cache" "$home/dotf"
  ln -s "$home/cxp/cache" "$home/.codex/plugins/cache"
  ln -s "$home/data/pair/mid" "$home/gc4"; ln -s "$home/dot/gitconfig" "$home/data/pair/mid"
  ln -s "$home/data/pair/rmid" "$home/ro4"; ln -s "$home/data/guard" "$home/data/pair/rmid"
  ln -s "$home/data/pair/smid" "$home/sec4"; ln -s "$home/secrets/c3c" "$home/data/pair/smid"
  local row setting expect
  for row in 'HOME_MOUNT_RO|SECRETS_DIR=~/secrets/c3c|~/secrets|秘密か認証の置き場（SECRETS_DIR: ' \
             'HOME_MOUNT_RO|CODEX_DIR=~/data/guard/codex|~/data/guard|秘密か認証の置き場（CODEX_DIR: ' \
             'HOME_MOUNT_RO|CLAUDE_CONFIG_DIR=~/cfg|~/cfg|秘密か認証の置き場（CLAUDE_CONFIG_DIR: ' \
             'HOME_MOUNT|SECRETS_DIR=~/sec4|~/data/pair|秘密か認証の置き場（SECRETS_DIR）へ向かう解決の途中の段（' \
             'HOME_MOUNT|GITCONFIG_FILE=~/dot/gitconfig|~/dot|守っている領域（GITCONFIG_FILE: ' \
             'HOME_MOUNT|GITCONFIG_FILE=~/gc4|~/data/pair|守っている領域（GITCONFIG_FILE）へ向かう解決の途中の段（' \
             'HOME_MOUNT|HOME_MOUNT_RO=~/ro4|~/data/pair|守っている領域（HOME_MOUNT_RO）へ向かう解決の途中の段（' \
             'HOME_MOUNT|AGENTS_DIR=~/x/agents|~/x|守っている領域（AGENTS_DIR: ' \
             'HOME_MOUNT||~/cxp|守っている領域（HOME の .codex: '; do
    IFS='|' read -r key setting value expect <<< "$row"
    printf '%s\n%s=%s\n' "$setting" "$key" "$value" > "$proj/.c3c/env"
    hm_expect_reject "$key" "エラー文に出どころの名前を出す: ${setting:-~/.codex} と $key=$value" "$expect"
  done
  rm -rf -- "${home:?}/.codex" "${home:?}/cxp"
  # HOME_MOUNT_RO だけでも、plugins/cache が symlink のループなら止まる（#286。止める動きは残すと決めた）。
  mkdir -p "$home/.codex/plugins"
  ln -s "$home/pcl" "$home/.codex/plugins/cache"; ln -s "$home/.codex/plugins/cache" "$home/pcl"
  printf 'HOME_MOUNT_RO=~/data/guard\n' > "$proj/.c3c/env"
  hm_expect_reject HOME_MOUNT_RO "HOME_MOUNT_RO だけでも plugins/cache が symlink のループなら止まる" \
    "ERROR: HOME の .codex（$home/.codex/plugins/cache）のパスを解決できません"
  rm -rf -- "${home:?}/.codex" "${home:?}/pcl"
  # パスに | があっても、名前との区切りがずれない（最初の | だけで分ける）。4 つの比較の loop を 1 つずつ通す。
  mkdir -p "$home/data/pair/a|b" "$home/data/pair/g|c"
  printf '[user]\n' > "$home/data/pair/g|c/gitconfig"
  ln -s "$home/data/pair/m|s" "$home/secp"; ln -s "$home/secrets/c3c" "$home/data/pair/m|s"
  ln -s "$home/data/pair/m|g" "$home/gcp"; ln -s "$home/dot/gitconfig" "$home/data/pair/m|g"
  printf 'HOME_MOUNT_RO=~/data/pair\n' > "$proj/.c3c/env"
  hm_expect_reject HOME_MOUNT_RO "パスに | がある（秘密の置き場との重なり）" \
    "秘密か認証の置き場（シェル環境の CODEX_HOME: $home/data/pair/a|b）" CODEX_HOME="$home/data/pair/a|b"
  printf 'SECRETS_DIR=~/secp\nHOME_MOUNT_RO=~/data/pair\n' > "$proj/.c3c/env"
  hm_expect_reject HOME_MOUNT_RO "パスに | がある（秘密の置き場へ向かう途中の段）" \
    "秘密か認証の置き場（SECRETS_DIR）へ向かう解決の途中の段（$home/data/pair/m|s。"
  printf 'GITCONFIG_FILE=~/data/pair/g|c/gitconfig\nHOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
  hm_expect_reject HOME_MOUNT "パスに | がある（守っている領域との重なり）" \
    "守っている領域（GITCONFIG_FILE: $home/data/pair/g|c/gitconfig）"
  printf 'GITCONFIG_FILE=~/gcp\nHOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
  hm_expect_reject HOME_MOUNT "パスに | がある（守っている領域へ向かう途中の段）" \
    "守っている領域（GITCONFIG_FILE）へ向かう解決の途中の段（$home/data/pair/m|g。"
  # 古い bash の互換水準をシェル環境から受け継いでも、名前とパスの分け方が変わらない（4.2 以下では、置換の文字列の中の
  # 引用符が文字として残る。4 つの比較の loop を 1 つずつ通す）。
  for value in BASH_COMPAT=4.2 BASHOPTS=compat42; do
    printf 'SECRETS_DIR=~/secrets/c3c\nHOME_MOUNT_RO=~/secrets\n' > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT_RO "$value でも止まる（秘密の置き場との重なり）" \
      "秘密か認証の置き場（SECRETS_DIR: $home/secrets/c3c）" "$value"
    printf 'SECRETS_DIR=~/secp\nHOME_MOUNT_RO=~/data/pair\n' > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT_RO "$value でも止まる（秘密の置き場へ向かう途中の段）" \
      "秘密か認証の置き場（SECRETS_DIR）へ向かう解決の途中の段（$home/data/pair/m|s。" "$value"
    printf 'GITCONFIG_FILE=~/data/pair/g|c/gitconfig\nHOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT "$value でも止まる（守っている領域との重なり）" \
      "守っている領域（GITCONFIG_FILE: $home/data/pair/g|c/gitconfig）" "$value"
    printf 'GITCONFIG_FILE=~/gcp\nHOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT "$value でも止まる（守っている領域へ向かう途中の段）" \
      "守っている領域（GITCONFIG_FILE）へ向かう解決の途中の段（$home/data/pair/m|g。" "$value"
  done
  # 起動の前（BASH_ENV など）に readonly の変数があっても、名前を付ける処理のために新しく止まらない（local での宣言と
  # 代入が失敗する。i と claude_label は、名前を付ける処理が一度使って外した名前。ほかの名前は #362）。
  printf 'HOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
  for value in i claude_label; do
    printf 'readonly %s=1\n' "$value" > "$root/readonly-name.sh"
    run_launcher BASH_ENV="$root/readonly-name.sh"
    check "起動の前から $value が readonly でも、重ならない HOME_MOUNT は止めない（起動）" \
      bash -c '[ "$1" = 0 ] && grep -qxF "C3C_HOME_MOUNT_SOURCE=$3/data/pair" "$2/compose-env"' _ "$rc" "$root" "$real_home"
    printf '%s\n' "$out" >> "$LOG_FILE"
  done
  # --check は宣言の失敗で止まらず診断だけが出るので、診断が無いことも見る（i は別の処理も使い、そこの診断が出る。#362）。
  run_launcher_check BASH_ENV="$root/readonly-name.sh"
  check "起動の前から claude_label が readonly でも、--check は診断を出さずに通る" \
    bash -c '[ "$1" = 0 ] && [[ "$2" == *"[OK]   HOME_MOUNT: "* && "$2" != *"readonly variable"* ]]' _ "$rc" "$out"
  printf '%s\n' "$out" >> "$LOG_FILE"
  # 2 つの領域が同時に重なるときは、先に比べる方の名前を出す（比べる順を固定する）。
  printf 'SECRETS_DIR=~/secrets/c3c\nHOME_MOUNT_RO=~/secrets\n' > "$proj/.c3c/env"
  hm_expect_reject HOME_MOUNT_RO "同時に重なるときは先に比べる方の名前を出す（秘密の側）" \
    "秘密か認証の置き場（SECRETS_DIR: " CODEX_HOME="$home/secrets"
  printf '[user]\n' > "$home/x/gitconfig"
  printf 'GITCONFIG_FILE=~/x/gitconfig\nAGENTS_DIR=~/x/agents\nHOME_MOUNT=~/x\n' > "$proj/.c3c/env"
  hm_expect_reject HOME_MOUNT "同時に重なるときは先に比べる方の名前を出す（守っている領域の側）" \
    "守っている領域（GITCONFIG_FILE: "
  # CODEX_HOME='~' は HOME と読んで止める。原因がシェル環境の CODEX_HOME だと文で分かる。
  printf 'HOME_MOUNT_RO=~/data/guard\n' > "$proj/.c3c/env"
  # shellcheck disable=SC2088  # 展開前の綴りをそのまま渡す
  hm_expect_reject HOME_MOUNT_RO "エラー文に出どころの名前を出す: CODEX_HOME=~" "秘密か認証の置き場（シェル環境の CODEX_HOME: $home）" CODEX_HOME='~'
  check "CODEX_HOME=~ で止まる --check の終了コードは 1（rc=$rc）" [ "$rc" -eq 1 ]
  run_launcher CODEX_HOME='~'
  check "CODEX_HOME=~ で止まる起動の終了コードは 1（rc=$rc）" [ "$rc" -eq 1 ]
  # 相対パスの CODEX_HOME も、原因がシェル環境の CODEX_HOME だと文で分かる。
  hm_expect_reject HOME_MOUNT_RO "エラー文に出どころの名前を出す: 相対パスの CODEX_HOME" \
    "シェル環境の CODEX_HOME（rcx）を絶対パスか" CODEX_HOME=rcx

  # たどれない値（途中が通常ファイル、入れないディレクトリ）は、たどれない段も名前として扱い、.. を処理した位置で比べる。
  # 重ならなければ止めず、途中のものがつなぐ範囲の中にあれば止める（#286）。
  printf 'HOME_MOUNT=~/data/pair\n' > "$proj/.c3c/env"
  : > "$home/nf"; : > "$home/data/pair/nf"
  ln -s "$home/data/pair/nf/sub" "$home/chl"
  run_launcher CODEX_HOME="$home/nf/sub"
  check "途中が通常ファイルの CODEX_HOME は、重ならなければ止めない" bash -c '[ "$1" = 0 ]' _ "$rc"
  printf '%s\n' "$out" >> "$LOG_FILE"
  hm_expect_reject HOME_MOUNT "途中の通常ファイルが HOME_MOUNT の中にあると止まる（symlink の先）" \
    "秘密か認証の置き場（シェル環境の CODEX_HOME: " CODEX_HOME="$home/chl"
  hm_expect_reject HOME_MOUNT "途中の通常ファイルが HOME_MOUNT の中にあると止まる（.. で出る）" \
    "秘密か認証の置き場（シェル環境の CODEX_HOME）へ向かう解決の途中の段（$home/data/pair/nf。" CODEX_HOME="$home/data/pair/nf/../../../chx"
  if [[ "$(id -u)" -eq 0 ]]; then
    log "  （root で実行中のため、入れないディレクトリの先の CODEX_HOME の試験を省きます）"
  else
    mkdir -p "$home/np/in" "$home/data/pair/np/in"
    ln -s "$home/data/pair/np/in" "$home/chl2"
    chmod 000 "$home/np" "$home/data/pair/np"
    check "入れないディレクトリの試験の前提: 2 つのディレクトリに入れない" \
      bash -c '[ -d "$1" ] && [ ! -x "$1" ] && [ -d "$2" ] && [ ! -x "$2" ]' _ "$home/np" "$home/data/pair/np"
    run_launcher CODEX_HOME="$home/np/in"
    check "入れないディレクトリの先の CODEX_HOME は、重ならなければ止めない" bash -c '[ "$1" = 0 ]' _ "$rc"
    printf '%s\n' "$out" >> "$LOG_FILE"
    hm_expect_reject HOME_MOUNT "入れないディレクトリが HOME_MOUNT の中にあると止まる" \
      "秘密か認証の置き場（シェル環境の CODEX_HOME: " CODEX_HOME="$home/chl2"
    chmod 700 "$home/np" "$home/data/pair/np"
  fi

  # HOME_MOUNT と HOME_MOUNT_RO の重なり
  for pair in '~/data/pair|~/data/pair' '~/d|~/d/g' '~/d/g|~/d' '~/f|~/f/l' '~/s1|~/s2'; do
    printf 'HOME_MOUNT=%s\nHOME_MOUNT_RO=%s\n' "${pair%%|*}" "${pair#*|}" > "$proj/.c3c/env"
    hm_expect_reject HOME_MOUNT "HOME_MOUNT と HOME_MOUNT_RO の重なりを拒否する: ${pair%%|*} と ${pair#*|}"
  done

  # 共有別名とマウント先の重なり
  for pair in 'SHARED_MOUNT=~/vault|HOME_MOUNT=~/vault/sub' 'SHARED_MOUNT=~/vault|HOME_MOUNT_RO=~/vault' 'SHARED_MOUNT=~/vault/sub|HOME_MOUNT=~/vault'; do
    printf '%s\nSHARED_MOUNT_HOME_ALIAS=1\n%s\n' "${pair%%|*}" "${pair#*|}" > "$proj/.c3c/env"
    key="${pair#*|}"; key="${key%%=*}"
    hm_expect_reject "$key" "共有別名とマウント先が重なると止まる: ${pair%%|*} と ${pair#*|}"
  done

  # 未作成の守っている領域（--check の前の state directory）の親が、HOME_MOUNT の中への symlink でも止まる。
  rm -rf "$home/.local"
  mkdir -p "$home/xdg/local"
  ln -s "$home/xdg/local" "$home/.local"
  printf 'HOME_MOUNT=~/xdg\n' > "$proj/.c3c/env"
  run_launcher_check
  check "未作成の state directory の親が HOME_MOUNT の中への symlink でも止まる（--check）" \
    bash -c '[ "$1" != 0 ] && grep -F "ERROR: HOME_MOUNT=" <<< "$2" | grep -qF "守っている領域（c3c の state directory: " && [ ! -e "$3/xdg/local/state" ]' _ "$rc" "$out" "$home"
  : > "$proj/.c3c/env"
  launcher_sandbox_cleanup
}

# 層 2（Dockerfile.claude の配線の静的検査）は Dockerfile を読むだけなので、--validator-only でも走らせる
# （CI が毎回見る。#273 の PR 前レビューで、外部の APT 取得元と境界の照合の配線を CI で守るため持ち主が決めた）。
if [[ "${1:-}" == "--validator-only" ]]; then
  run_validator_layer1_and_contract
  log "## 層2: Dockerfile.claude 配線の回帰条件（#34）"
  run_validator_layer2
  finish_by_result
fi

# 保護テストだけを回す入口（イメージはビルド済みの $IMAGE を使う。無ければ FAIL）。
# 従来どおり、実 podman の書き込み検査とランチャー側の placeholder 検証を両方回す。
if [[ "${1:-}" == "--config-ro-only" ]]; then
  run_config_ro_tests || finish_by_result
  run_config_ro_launcher_tests
  finish_by_result
fi

# ランチャーテストだけを回す入口（実 podman 不要。コンテナ内開発や CI 向け）。
if [[ "${1:-}" == "--launcher-only" ]]; then
  run_launcher_tests
  finish_by_result
fi

log "========================================"
log "  Build & Smoke Test  $(date)"
log "  Log: $LOG_FILE"
log "  テストイメージ: ${IMAGE}"
log "========================================"
log ""

# この下で上書きし、消す名前が、ほかの checkout のイメージを指していれば始めない（#346）。
guard_mode=full
if [[ "${1:-}" == "--build-only" ]]; then guard_mode=build; fi
if ! guard_output=$(guard_test_image "$guard_mode" 2>&1); then
  log "  ${guard_output}"
  check "テストイメージの名前を使えない" false
  finish_by_result
fi

log "## 静的チェック"
check "bash -n c3c" bash -n "${SCRIPT_DIR}/c3c"
check "podman compose config" env \
  C3C_DIR="$SCRIPT_DIR" BUILD_CONTEXT_DIR="$SCRIPT_DIR/.build-context/test" CONTEXT="$SCRIPT_DIR" \
  podman compose -f "${SCRIPT_DIR}/compose.yml" config
log ""

# c3c の stage_build_context() 相当。Dockerfile.claude が要求する
# entrypoint.sh・init-firewall.sh・git-askpass.sh・validate-build-input.sh・install-apt-sources.sh・
# check-boundary-files.sh・
# allowed-domains.txt・node-version.txt・codex-version.txt・allowed-ports.txt・apt-sources.txt・
# github-meta.json を一時ディレクトリへ集約する（packages.txt/requirements.txt は
# 呼び出し側で個別にコピーする — プロジェクト上書きテストではソースが変わるため）。
# node-version.txt・codex-version.txt は同梱 default（c3c 第2b-2段階）をコピーする。
# 通常のテストイメージは default 込み（Node 24 + Codex CLI）で、opt-out 専用のケース
# だけ呼び出し側が空ファイルで上書きする（空 = 明示 opt-out、default で埋めない）。
# リポジトリルート直下には github-meta.json が存在しないため、直接 $SCRIPT_DIR
# をビルドコンテキストに渡すと COPY で失敗する（2026-07-02 の GitHub meta
# スナップショット化以降の既存の不整合、Issue #1 対応の動作確認時に検出・修正）。
stage_common_context() {
  local dest="$1"
  cp "${SCRIPT_DIR}/entrypoint.sh" "$dest/entrypoint.sh"
  cp "${SCRIPT_DIR}/init-firewall.sh" "$dest/init-firewall.sh"
  cp "${SCRIPT_DIR}/ipv6-firewall.py" "$dest/ipv6-firewall.py"
  cp "${SCRIPT_DIR}/firewall-refresh.py" "$dest/firewall-refresh.py"
  cp "${SCRIPT_DIR}/claude-project-audit.py" "$dest/claude-project-audit.py"
  cp "${SCRIPT_DIR}/codex-launcher.sh" "$dest/codex-launcher.sh"
  cp "${SCRIPT_DIR}/git-askpass.sh" "$dest/git-askpass.sh"
  cp "${SCRIPT_DIR}/validate-build-input.sh" "$dest/validate-build-input.sh"
  cp "${SCRIPT_DIR}/install-apt-sources.sh" "$dest/install-apt-sources.sh"
  cp "${SCRIPT_DIR}/check-boundary-files.sh" "$dest/check-boundary-files.sh"
  cp "${SCRIPT_DIR}/allowed-domains.txt" "$dest/allowed-domains.txt"
  cp "${SCRIPT_DIR}/node-version.txt" "$dest/node-version.txt"
  cp "${SCRIPT_DIR}/codex-version.txt" "$dest/codex-version.txt"
  : > "$dest/allowed-ports.txt"
  : > "$dest/apt-sources.txt"

  local sibling gh_meta fetch_rc
  gh_meta=$(mktemp "$dest/github-meta.XXXXXX") || return 1
  # launcher と同じ上限。部分応答を再試行で連結しないよう curl 自身にファイルを渡す。
  if (
    trap 'rm -f "$gh_meta"' EXIT
    timeout --foreground --kill-after=5 90 curl -q -fsS --connect-timeout 10 --max-time 30 \
      --retry 2 --retry-connrefused --retry-max-time 60 \
      --output "$gh_meta" https://api.github.com/meta \
      && sh "$dest/validate-build-input.sh" github-meta "$gh_meta" \
      && mv "$gh_meta" "$dest/github-meta.json"
  ); then
    return 0
  else
    fetch_rc=$?
  fi
  echo "WARNING: GitHub meta の取得・検証に失敗しました（rc=$fetch_rc、接続10秒・1試行30秒・再試行2回・全体90秒上限）。通信・レート制限・応答形式を確認してください" >&2
  # c3c の stage_build_context() と同じく、既存のスナップショットを新しい順に
  # validate-build-input.sh の github-meta の検査にかけ、最初に通ったものを使う（#238）。
  # 配列に読んで for で回す（ls … | while ではパイプの右側がサブシェルになり、
  # 中の return が関数に伝わらない）。標準エラーは捨てない（通らない理由を残す）。
  local -a candidates=()
  # shellcheck disable=SC2012 # パスは PROJECT_NAME（サニタイズ済み）+ 固定ファイル名のみで空白・改行を含まない
  mapfile -t candidates < <(ls -t "${SCRIPT_DIR}"/.build-context/*/github-meta.json 2>/dev/null)
  for sibling in "${candidates[@]}"; do
    if sh "$dest/validate-build-input.sh" github-meta "$sibling"; then
      echo "WARNING: GitHub meta の取得に失敗しました。$sibling を再利用します" >&2
      cp "$sibling" "$dest/github-meta.json" || return 1
      return 0
    fi
    echo "WARNING: GitHub meta スナップショット $sibling は検証に通らないため使いません" >&2
  done
  echo "ERROR: GitHub meta の取得に失敗し、検証に通る既存スナップショットもありません（通信・未認証 API のレート制限・応答形式を確認してください）" >&2
  return 77
}

log "## ビルド"
BUILD_STAGE_DIR="$(mktemp -d)"
if stage_common_context "$BUILD_STAGE_DIR"; then
  cp "${SCRIPT_DIR}/packages.txt" "$BUILD_STAGE_DIR/packages.txt"
  cp "${SCRIPT_DIR}/requirements.txt" "$BUILD_STAGE_DIR/requirements.txt"
  check "podman build --no-cache" podman build "${TEST_BUILD_LABEL[@]}" --no-cache \
    -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$IMAGE" "$BUILD_STAGE_DIR"
else
  stage_rc=$?
  if [[ "${1:-}" == --build-only && "$stage_rc" == 77 && "$FAIL" == 0 ]]; then
    log 'not run: GitHub meta を取得できないため実ビルドを開始できません'
    rm -rf "$BUILD_STAGE_DIR"
    exit 77
  fi
  check "podman build --no-cache (staging failed: see stderr above)" false
fi
rm -rf "$BUILD_STAGE_DIR"
log ""

# ビルド段階が失敗したら、同じタグに残る古いイメージで起動検査を続けない。
if [[ "${1:-}" == "--build-only" && "$FAIL" != 0 ]]; then
  finish_by_result
fi

log "## イメージサイズ"
podman images "$IMAGE" --format \
  "  Repository: {{.Repository}}\n  Tag:        {{.Tag}}\n  Size:       {{.Size}}" \
  | tee -a "$LOG_FILE"
log ""

log "## Claude Code ツール"
check "定期更新 helper の依存モジュールと起動" podman run --rm --network=none "$IMAGE" /usr/local/bin/firewall-refresh.py --help
check "IPv6 helper の依存モジュールと起動" podman run --rm --network=none "$IMAGE" /usr/local/bin/ipv6-firewall.py --help
check "Claude project 設定ゲート helper の起動" podman run --rm --network=none "$IMAGE" python3 -I /usr/local/bin/claude-project-audit.py --help
# shellcheck disable=SC2016  # bash -c の検証式は親で展開せず、位置引数を子シェル内で評価する
check "Claude project 設定ゲートの protocol label" bash -c '[ "$(podman image inspect --format "{{index .Labels \"io.c3c.claude-project-audit-protocol\"}}" "$1")" = 1 ]' _ "$IMAGE"
# shellcheck disable=SC2016  # 同上（位置引数を子シェル内で評価する）
check "コンテナ内の配置 label" bash -c '[ "$(podman image inspect --format "{{index .Labels \"io.c3c.image-layout\"}}" "$1")" = 3 ]' _ "$IMAGE"
# shellcheck disable=SC2016  # 同上（位置引数を子シェル内で評価する）
check "Claude managed settings label" bash -c '[ "$(podman image inspect --format "{{index .Labels \"io.c3c.claude-managed-settings\"}}" "$1")" = 1 ]' _ "$IMAGE"
# shellcheck disable=SC2016  # 同上（位置引数を子シェル内で評価する）
check "Claude bypass 対応 label" bash -c '[ "$(podman image inspect --format "{{index .Labels \"io.c3c.claude-permission-mode-support\"}}" "$1")" = 1 ]' _ "$IMAGE"
# コンテナの中の /cd を止める managed settings（#243）。配置（root:root、node から書込不可）と内容だけを見る。
# 効き目（/cd が拒否されること）は認証なしでは確かめられないので、実機の起動で確かめる（README「変更後の確認」）。
# shellcheck disable=SC2016  # コンテナ内の sh で評価する
CLAUDE_MANAGED_SETTINGS_PROBE='set -e
d=/etc/claude-code; f=/etc/claude-code/managed-settings.json
[ -d "$d" ] && ! [ -L "$d" ] || { echo "/etc/claude-code が symlink でないディレクトリではない"; exit 1; }
[ "$(stat -c %u:%g:%a "$d")" = 0:0:755 ] || { echo "/etc/claude-code が root:root 0755 ではない: $(stat -c %u:%g:%a "$d")"; exit 1; }
[ -f "$f" ] && ! [ -L "$f" ] || { echo "managed-settings.json が symlink でない通常ファイルではない"; exit 1; }
[ "$(stat -c %u:%g:%a "$f")" = 0:0:644 ] || { echo "managed-settings.json が root:root 0644 ではない: $(stat -c %u:%g:%a "$f")"; exit 1; }
! [ -e /etc/claude-code/managed-settings.d ] && ! [ -L /etc/claude-code/managed-settings.d ] || { echo "managed-settings.d がある"; exit 1; }
! [ -w "$f" ] && ! [ -w "$d" ] || { echo "managed-settings.json かそのディレクトリが node から書込可"; exit 1; }
python3 -I -c "import json,sys; sys.exit(0 if json.load(open(sys.argv[1])) == {\"permissions\": {\"deny\": [\"Cd\"]}} else 1)" "$f" || { echo "managed-settings.json の内容が想定と違う"; cat "$f"; exit 1; }
[ "$(id -u)" != 0 ]'
check "Claude managed settings の配置（root:root・node から書込不可・deny Cd だけ）" \
  podman run --rm --network=none "$IMAGE" sh -c "$CLAUDE_MANAGED_SETTINGS_PROBE"
check "/home/node/.config が root:root 1777 で、node が作れて c3c は動かせない（マウント無し）" \
  podman run --rm --network=none "$IMAGE" sh -c "$CONFIG_DIR_PROBE" _ image
check "claude --version" podman run --rm "$IMAGE" claude --version
check "gh --version"     podman run --rm "$IMAGE" gh --version
check "jq --version"     podman run --rm "$IMAGE" jq --version
log ""

# 同梱 default の実検査。Node.js は固定値、Codex CLI はイメージ内の npm パッケージの版と照合する。
# latest の解決結果はビルド時に確定するので、検査時にレジストリを再問い合わせしない。
log "## 同梱 default（node-version.txt / codex-version.txt）の実検査"
DEFAULT_NODE_VERSION="$(tr -d '[:space:]' < "${SCRIPT_DIR}/node-version.txt")"
DEFAULT_CODEX_VERSION="$(tr -d '[:space:]' < "${SCRIPT_DIR}/codex-version.txt")"
# shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
check "同梱 node-version.txt が固定版（空・latest でない）" \
  bash -c '[[ "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]' _ "$DEFAULT_NODE_VERSION"
check "同梱 codex-version.txt が latest" test "$DEFAULT_CODEX_VERSION" = latest
# shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
check "node --version が同梱 default（v$DEFAULT_NODE_VERSION）と一致" \
  bash -c 'actual=$(podman run --rm --network=none "$1" node --version) && echo "$actual" && [ "$actual" = "v$2" ]' _ "$IMAGE" "$DEFAULT_NODE_VERSION"
check "npm --version" podman run --rm --network=none "$IMAGE" npm --version
# npm がビルド時に導入した実際の版と CLI の表示を照合する（ネットワーク不要）。
# 呼び出し元の default / Node pin イメージはいずれも Node を /usr/local へ導入する。
# shellcheck disable=SC2329  # check 関数から間接的に呼ぶ
check_codex_package_version() {
  local image="$1" actual expected
  expected=$(podman run --rm --network=none "$image" node -p \
    'require("/usr/local/lib/node_modules/@openai/codex/package.json").version') || return 1
  [[ "$expected" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || return 1
  actual=$(podman run --rm --network=none "$image" codex --version) || return 1
  echo "$actual (npm: $expected)"
  [ "$actual" = "codex-cli $expected" ]
}
check "codex --version がインストール済み npm パッケージの版と一致" \
  check_codex_package_version "$IMAGE"
# shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
check "codex の起動口が固定パス /usr/local/bin/codex にある" \
  bash -c 'podman run --rm --network=none "$1" sh -c "[ -x /usr/local/bin/codex ] && [ -x /usr/local/bin/node ] && [ -x /usr/local/bin/npm ]"' _ "$IMAGE"
# Codex 同梱 bubblewrap の固定リンク（#145）。Dockerfile.claude のビルド時検査と同じ条件を、最終
# イメージで node ユーザーとして確かめ直す（ビルド後の層で所有者・mode が変わっていないことの確認）。
# shellcheck disable=SC2016  # コンテナ内の sh で評価する
CODEX_BWRAP_PROBE='set -e
d=/usr/local/libexec/c3c/codex-bwrap; l="$d/bwrap"
[ -L "$l" ] && [ "$(ls -A "$d")" = bwrap ] || { echo "専用ディレクトリの中身が固定リンク一つではない"; exit 1; }
case "$(uname -m)" in x86_64) t=x86_64-unknown-linux-musl ;; aarch64) t=aarch64-unknown-linux-musl ;; *) exit 1 ;; esac
r="$(readlink "$l")"
e="$(readlink -e "$l")" && [ -n "$e" ] || { echo "固定リンクの実体を解決できない"; exit 1; }
[ "$r" = "$e" ] || { echo "固定リンクが正規化済みの絶対パスではない: $r"; exit 1; }
case "$r" in /usr/local/lib/node_modules/@openai/*/vendor/"$t"/codex-resources/bwrap) ;; *) echo "実体が npm の対応 triple 外: $r"; exit 1 ;; esac
echo "$l -> $r"; "$l" --version
help="$("$l" --help)"
for o in --as-pid-1 --perms --argv0 --ro-bind-fd; do printf "%s\n" "$help" | grep -qE -- "(^|[^-a-z0-9])$o([^-a-z0-9]|\$)" || { echo "help に $o が無い"; exit 1; }; done
bad="$(find "$l" -maxdepth 0 ! -user 0 -print)" || { echo "固定リンクの所有者を検査できない"; exit 1; }
[ -z "$bad" ] || { echo "固定リンクが root 所有でない"; exit 1; }
for p in "$r" "$d"; do
  while :; do
    bad="$(find "$p" -maxdepth 0 \( ! -user 0 -o -perm /022 \) -print)" || { echo "所有者・mode を検査できない: $p"; exit 1; }
    [ -z "$bad" ] || { echo "root 所有でないか group/other 書込可: $p"; exit 1; }
    ! [ -w "$p" ] || { echo "node から書込可: $p"; exit 1; }
    [ "$p" = / ] && break
    p="$(dirname "$p")"
  done
done
[ "$(id -u)" != 0 ]'
check "Codex 同梱 bubblewrap の固定リンク（唯一の symlink・npm の対応 triple・help 4 項目・root 所有・node から書込不可）" \
  podman run --rm --network=none "$IMAGE" sh -c "$CODEX_BWRAP_PROBE"
# Codex 起動口（#152）。npm の symlink を置き換えた通常ファイルで、実体 codex.js は上書きされずに残り、
# ログインシェル（/etc/profile が PATH を作り直す）から名前で呼んでも起動口を通る。
# shellcheck disable=SC2016  # コンテナ内の sh で評価する
CODEX_LAUNCHER_PROBE='set -e
f=/usr/local/bin/codex; js=/usr/local/lib/node_modules/@openai/codex/bin/codex.js
[ -f "$f" ] && ! [ -L "$f" ] || { echo "起動口が symlink でない通常ファイルではない"; exit 1; }
[ "$(stat -c %u:%g:%a "$f")" = 0:0:755 ] || { echo "起動口が root:root 0755 ではない: $(stat -c %u:%g:%a "$f")"; exit 1; }
! [ -w "$f" ] || { echo "起動口が node から書込可"; exit 1; }
grep -qxF "readonly CODEX_JS=$js" "$f" || { echo "起動口の CODEX_JS が固定パスではない"; exit 1; }
[ -f "$js" ] && [ -x "$js" ] || { echo "codex.js が実行可能な通常ファイルではない"; exit 1; }
! cmp -s "$f" "$js" || { echo "codex.js が起動口で上書きされている"; exit 1; }
head -n 1 "$js" | grep -q node || { echo "codex.js の先頭が node の shebang ではない"; exit 1; }
[ "$(bash -lc "command -v codex")" = "$f" ] || { echo "ログインシェルの codex が起動口に解決されない"; exit 1; }
bash -lc "codex --version"
[ "$(id -u)" != 0 ]'
check "Codex 起動口（通常ファイル・root:root 0755・node から書込不可・codex.js が残る・ログインシェルから起動口に解決）" \
  podman run --rm --network=none "$IMAGE" sh -c "$CODEX_LAUNCHER_PROBE"
# Codex の起動時の更新確認を要件ファイルで無効にする（#190）。名前で呼ぶ codex も本起動も、-c や user の
# config.toml で true にしても false のままになる。doctor はネットワークも認証も無いと非ゼロで終わるので
# 終了コードでは判定しない。timeout（124）だけは失敗にし、JSON にキーが無ければ（上流の出力形式の変更）失敗させる。
# doctor の stderr はファイルに残し、失敗したときだけ出す（原因を追う手掛かり）。
# shellcheck disable=SC2016  # コンテナ内の sh で評価する
CODEX_REQUIREMENTS_PROBE='set -e
d=/etc/codex; f=/etc/codex/requirements.toml
[ -d "$d" ] && ! [ -L "$d" ] || { echo "/etc/codex が symlink でないディレクトリではない"; exit 1; }
[ "$(stat -c %u:%g:%a "$d")" = 0:0:755 ] || { echo "/etc/codex が root:root 0755 ではない: $(stat -c %u:%g:%a "$d")"; exit 1; }
[ -f "$f" ] && ! [ -L "$f" ] || { echo "要件ファイルが symlink でない通常ファイルではない"; exit 1; }
[ "$(stat -c %u:%g:%a "$f")" = 0:0:644 ] || { echo "要件ファイルが root:root 0644 ではない: $(stat -c %u:%g:%a "$f")"; exit 1; }
! [ -w "$f" ] && ! [ -w "$d" ] || { echo "要件ファイルかそのディレクトリが node から書込可"; exit 1; }
[ "$(grep -v "^#" "$f")" = "check_for_update_on_startup = false" ] || { echo "要件ファイルの設定行が想定と違う"; cat "$f"; exit 1; }
home="$(mktemp -d)"
printf "check_for_update_on_startup = true\n" > "$home/config.toml"
rc=0
CODEX_HOME="$home" timeout 60 codex -c check_for_update_on_startup=true doctor --json > "$home/doctor.json" 2>"$home/doctor.err" || rc=$?
doctor_fail() { echo "$1"; echo "--- codex doctor の stderr ---"; cat "$home/doctor.err"; exit 1; }
[ "$rc" != 124 ] || doctor_fail "codex doctor が 60 秒で終わらない"
v="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[\"checks\"][\"updates.status\"][\"details\"][\"check for update on startup\"])" "$home/doctor.json")" \
  || doctor_fail "codex doctor --json（rc=$rc）から更新確認の実効値を読めない（上流の出力形式の変更を疑う）"
[ "$v" = false ] || doctor_fail "要件ファイルがあるのに更新確認の実効値が $v"
[ "$(id -u)" != 0 ]'
check "Codex の更新確認の要件ファイル（root:root・node から書込不可・固定内容・-c と user 設定の true より優先）" \
  podman run --rm --network=none "$IMAGE" sh -c "$CODEX_REQUIREMENTS_PROBE"
# Copilot CLI の opt-in は v21 で廃止した。作り直したイメージに Copilot の残りが無いことの回帰の検査。
# shellcheck disable=SC2016  # コンテナ内の sh で評価する
COPILOT_ABSENT_PROBE='set -e
! command -v copilot >/dev/null || { echo "copilot がある"; exit 1; }
[ ! -e /usr/local/bin/copilot ] && [ ! -L /usr/local/bin/copilot ] || { echo "/usr/local/bin/copilot がある"; exit 1; }
[ ! -e /usr/local/libexec/c3c/copilot-bwrap ] && [ ! -L /usr/local/libexec/c3c/copilot-bwrap ] || { echo "bwrap の中継がある"; exit 1; }
[ ! -e /etc/c3c/copilot-settings.json ] && [ ! -L /etc/c3c/copilot-settings.json ] || { echo "sandbox の設定の雛形がある"; exit 1; }
! dpkg -s bubblewrap >/dev/null 2>&1 || { echo "bubblewrap が入っている"; exit 1; }
[ -f /etc/c3c/allowed-domains.txt ] && [ -r /etc/c3c/allowed-domains.txt ] || { echo "許可リストを読めない"; exit 1; }
! grep -qF individual.githubcopilot.com /etc/c3c/allowed-domains.txt || { echo "許可リストに Copilot の宛先がある"; exit 1; }
! ls /tmp/copilot-* >/dev/null 2>&1 || { echo "/tmp/copilot-* が残っている"; exit 1; }
[ "$(id -u)" != 0 ]'
check "Copilot が入っていない（copilot・中継・雛形・Debian の bubblewrap・許可リストの宛先・一時ファイル）" \
  podman run --rm --network=none "$IMAGE" sh -c "$COPILOT_ABSENT_PROBE"
# 外部の APT 取得元（#273）を宣言しないイメージ（apt-sources.txt が空）には、c3c の取得元と鍵が無く、
# 導入と照合に使った一時ファイルも残らない。
# shellcheck disable=SC2016  # コンテナ内 sh へ渡す文字列。$ はコンテナ側で展開させる意図
APT_SOURCES_ABSENT_PROBE='set -e
! ls /etc/apt/sources.list.d/c3c-* >/dev/null 2>&1 || { echo "c3c の取得元がある"; exit 1; }
! ls /etc/apt/keyrings/c3c-* >/dev/null 2>&1 || { echo "c3c の鍵がある"; exit 1; }
for f in /tmp/apt-sources.txt /tmp/apt-sources.norm /tmp/install-apt-sources.sh /tmp/check-boundary-files.sh /tmp/c3c-boundary.state; do
  [ ! -e "$f" ] || { echo "$f が残っている"; exit 1; }
done'
check "外部の APT 取得元の宣言が無いイメージに c3c の取得元・鍵・一時ファイルが無い（#273）" \
  podman run --rm --network=none "$IMAGE" sh -c "$APT_SOURCES_ABSENT_PROBE"
log ""

# 実コンテナ CI はこのビルドとツール起動を再利用し、続くマウント・通信検査を別段階にする。
# 全体実行の追加パッケージ・不正入力のビルド検査は、従来どおり引数なしで実行する。
if [[ "${1:-}" == "--build-only" ]]; then
  finish_by_result
fi

log "## .c3c によるパッケージ上書き"
OVERRIDE_IMAGE="${LATER_IMAGE}-override"
OVERRIDE_PROJECT_DIR="$(mktemp -d)"
OVERRIDE_CONTEXT_DIR="$(mktemp -d)"
mkdir -p "$OVERRIDE_PROJECT_DIR/.c3c"
echo "htop" > "$OVERRIDE_PROJECT_DIR/.c3c/packages.txt"

# c3c スクリプトが行うステージング（プロジェクト側 packages.txt を
# ビルドコンテキストへ集約する処理）を模して検証する
if stage_common_context "$OVERRIDE_CONTEXT_DIR"; then
  cp "$OVERRIDE_PROJECT_DIR/.c3c/packages.txt" "$OVERRIDE_CONTEXT_DIR/packages.txt"
  cp "${SCRIPT_DIR}/requirements.txt" "$OVERRIDE_CONTEXT_DIR/requirements.txt"
  check "podman build (override context)" podman build "${TEST_BUILD_LABEL[@]}" --no-cache \
    -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$OVERRIDE_IMAGE" "$OVERRIDE_CONTEXT_DIR"
  check "htop が入っている"  podman run --rm "$OVERRIDE_IMAGE" which htop
else
  check "podman build (override context) (staging failed: see stderr above)" false
  check "htop が入っている" false
fi

podman rmi "$OVERRIDE_IMAGE" 2>/dev/null
rm -rf "$OVERRIDE_PROJECT_DIR" "$OVERRIDE_CONTEXT_DIR"
log ""

run_validator_layer1_and_contract
log "## 層2: Dockerfile.claude 配線の回帰条件（#34）"
run_validator_layer2
log ""

log "## packages.txt/requirements.txt ビルド時検証テスト（#34）"
# 失敗期待用ヘルパ。exit≠0 だけを assert しない — 検証段階より前のレイヤー
# （apt基盤・gh・Claudeインストール等、ネットワーク依存）の偶発失敗でも fail
# するため、stderr に検証エラーメッセージが含まれることまで assert して
# 「正しい理由で落ちた」ことを確認する。
check_fails() {
  local desc="$1"; local expect_pattern="$2"; shift 2
  local output status
  output=$("$@" 2>&1) && status=0 || status=$?
  if [ "$status" -ne 0 ] && printf '%s' "$output" | grep -qF "$expect_pattern"; then
    printf "  %-52s[PASS]\n" "$desc" | tee -a "$LOG_FILE"
    PASS=$((PASS + 1))
  else
    printf "  %-52s[FAIL]\n" "$desc" | tee -a "$LOG_FILE"
    FAIL=$((FAIL + 1))
  fi
  printf "%s\n" "$output" >> "$LOG_FILE"
}

# 陰性1: packages.txt に注入行 → ビルドが fail することを assert
NEG1_IMAGE="${LATER_IMAGE}-neg1"
NEG1_PROJECT_DIR="$(mktemp -d)"
NEG1_CONTEXT_DIR="$(mktemp -d)"
mkdir -p "$NEG1_PROJECT_DIR/.c3c"
printf 'tini-\n' > "$NEG1_PROJECT_DIR/.c3c/packages.txt"
if stage_common_context "$NEG1_CONTEXT_DIR"; then
  cp "$NEG1_PROJECT_DIR/.c3c/packages.txt" "$NEG1_CONTEXT_DIR/packages.txt"
  cp "${SCRIPT_DIR}/requirements.txt" "$NEG1_CONTEXT_DIR/requirements.txt"
  check_fails "陰性1: packages.txt注入行でビルドfail" "仕様外の行があります" \
    podman build "${TEST_BUILD_LABEL[@]}" -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$NEG1_IMAGE" "$NEG1_CONTEXT_DIR"
else
  check "陰性1: packages.txt注入行でビルドfail (staging failed: see stderr above)" false
fi
podman rmi "$NEG1_IMAGE" 2>/dev/null
rm -rf "$NEG1_PROJECT_DIR" "$NEG1_CONTEXT_DIR"

# 陰性2: requirements.txt に --index-url ... → 同上
# （検証が pip3 の有無に依存しないため検証段階で止まる）
NEG2_IMAGE="${LATER_IMAGE}-neg2"
NEG2_PROJECT_DIR="$(mktemp -d)"
NEG2_CONTEXT_DIR="$(mktemp -d)"
mkdir -p "$NEG2_PROJECT_DIR/.c3c"
printf -- '--index-url https://evil.example/simple\n' > "$NEG2_PROJECT_DIR/.c3c/requirements.txt"
if stage_common_context "$NEG2_CONTEXT_DIR"; then
  cp "${SCRIPT_DIR}/packages.txt" "$NEG2_CONTEXT_DIR/packages.txt"
  cp "$NEG2_PROJECT_DIR/.c3c/requirements.txt" "$NEG2_CONTEXT_DIR/requirements.txt"
  check_fails "陰性2: requirements.txt注入行でビルドfail" "仕様外の行があります" \
    podman build "${TEST_BUILD_LABEL[@]}" -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$NEG2_IMAGE" "$NEG2_CONTEXT_DIR"
else
  check "陰性2: requirements.txt注入行でビルドfail (staging failed: see stderr above)" false
fi
podman rmi "$NEG2_IMAGE" 2>/dev/null
rm -rf "$NEG2_PROJECT_DIR" "$NEG2_CONTEXT_DIR"

# 陽性1: packages.txt に python3-pip、requirements.txt に requests#garbage を置き、
# ビルドが成功することを assert（正規化済み requirements が pip に実際に受理される
# ことを検証する唯一の実行主体。陰性2件は検証段階で止まり pip に到達しない）。
# --no-cache は付けない（付けると検証レイヤに到達する前の全レイヤを毎回再ビルド
# する。python3-pip を置く以上 COPY packages.txt でキャッシュミスとなり実走する）。
POS1_IMAGE="${LATER_IMAGE}-pos1"
POS1_PROJECT_DIR="$(mktemp -d)"
POS1_CONTEXT_DIR="$(mktemp -d)"
mkdir -p "$POS1_PROJECT_DIR/.c3c"
printf 'python3-pip\n' > "$POS1_PROJECT_DIR/.c3c/packages.txt"
printf 'requests#garbage\n' > "$POS1_PROJECT_DIR/.c3c/requirements.txt"
if stage_common_context "$POS1_CONTEXT_DIR"; then
  cp "$POS1_PROJECT_DIR/.c3c/packages.txt" "$POS1_CONTEXT_DIR/packages.txt"
  cp "$POS1_PROJECT_DIR/.c3c/requirements.txt" "$POS1_CONTEXT_DIR/requirements.txt"
  check "陽性1: 正規化済みrequirementsでビルド成功" podman build "${TEST_BUILD_LABEL[@]}" \
    -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$POS1_IMAGE" "$POS1_CONTEXT_DIR"
  # ビルド成功だけを assert しない — 「pip が正しく走った」と「pip 段が丸ごと
  # スキップされた」を区別できないと、空判定が元ファイル側を見る回帰が素通りする。
  check "陽性1: requestsがpipで実際にインストールされている" \
    podman run --rm "$POS1_IMAGE" python3 -c 'import requests'
else
  check "陽性1: 正規化済みrequirementsでビルド成功 (staging failed: see stderr above)" false
  check "陽性1: requestsがpipで実際にインストールされている" false
fi
podman rmi "$POS1_IMAGE" 2>/dev/null
rm -rf "$POS1_PROJECT_DIR" "$POS1_CONTEXT_DIR"

log ""
log "## apt-sources ビルド時検証テスト（#273）"
# 外部の APT 取得元を宣言した文脈を作る。$1 = 文脈のディレクトリ、$2 = apt-sources.txt の中身
APT_MOZILLA_LINE='mozilla https://packages.mozilla.org/apt/repo-signing-key.gpg 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3 https://packages.mozilla.org/apt mozilla main'
stage_apt_sources_context() {
  stage_common_context "$1" || return 1
  cp "${SCRIPT_DIR}/packages.txt" "$1/packages.txt"
  cp "${SCRIPT_DIR}/requirements.txt" "$1/requirements.txt"
  printf '%s\n' "$2" > "$1/apt-sources.txt"
}

# 陰性1: 指紋の 1 桁を変えた Mozilla の行 → 照合でビルドが止まる
APTNEG1_IMAGE="${LATER_IMAGE}-aptneg1"
APTNEG1_CONTEXT_DIR="$(mktemp -d)"
if stage_apt_sources_context "$APTNEG1_CONTEXT_DIR" "${APT_MOZILLA_LINE/35BAA0B3/35BAA0B4}"; then
  check_fails "apt-sources 陰性1: 指紋の不一致でビルドfail" "指紋が一致しません" \
    podman build "${TEST_BUILD_LABEL[@]}" -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$APTNEG1_IMAGE" "$APTNEG1_CONTEXT_DIR"
else
  check "apt-sources 陰性1: 指紋の不一致でビルドfail (staging failed: see stderr above)" false
fi
podman rmi "$APTNEG1_IMAGE" 2>/dev/null
rm -rf "$APTNEG1_CONTEXT_DIR"

# 陰性2: URI が http → 書式の検査でビルドが止まる
APTNEG2_IMAGE="${LATER_IMAGE}-aptneg2"
APTNEG2_CONTEXT_DIR="$(mktemp -d)"
if stage_apt_sources_context "$APTNEG2_CONTEXT_DIR" "${APT_MOZILLA_LINE/https:\/\/packages.mozilla.org\/apt /http://packages.mozilla.org/apt }"; then
  check_fails "apt-sources 陰性2: http の URI でビルドfail" "仕様外の行があります" \
    podman build "${TEST_BUILD_LABEL[@]}" -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$APTNEG2_IMAGE" "$APTNEG2_CONTEXT_DIR"
else
  check "apt-sources 陰性2: http の URI でビルドfail (staging failed: see stderr above)" false
fi
podman rmi "$APTNEG2_IMAGE" 2>/dev/null
rm -rf "$APTNEG2_CONTEXT_DIR"

# 陰性3: Dockerfile が固定で足している GitHub CLI の取得元と同じ URI を、正しい指紋で宣言する →
# apt が Signed-By の食い違いで止まる（黙ってどちらかを使わない）。指紋は 2026-11-15 に取得した主鍵 2 本。
APTNEG3_IMAGE="${LATER_IMAGE}-aptneg3"
APTNEG3_CONTEXT_DIR="$(mktemp -d)"
if stage_apt_sources_context "$APTNEG3_CONTEXT_DIR" 'gh https://cli.github.com/packages/githubcli-archive-keyring.gpg 2C6106201985B60E6C7AC87323F3D4EA75716059,7F38BBB59D064DBCB3D84D725612B36462313325 https://cli.github.com/packages stable main'; then
  check_fails "apt-sources 陰性3: 既存の取得元と同じ URI でビルドfail" "Conflicting values set for option Signed-By" \
    podman build "${TEST_BUILD_LABEL[@]}" -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$APTNEG3_IMAGE" "$APTNEG3_CONTEXT_DIR"
else
  check "apt-sources 陰性3: 既存の取得元と同じ URI でビルドfail (staging failed: see stderr above)" false
fi
podman rmi "$APTNEG3_IMAGE" 2>/dev/null
rm -rf "$APTNEG3_CONTEXT_DIR"

# 陽性1: Mozilla の正しい行、packages.txt は既定 → ビルドが成功し、取得元と鍵が root:root 0644 で置かれ、
# 試験のコンテナの中で update すると packages.mozilla.org が見える（最終のイメージは apt の索引を消すため）。
APTPOS1_IMAGE="${LATER_IMAGE}-aptpos1"
APTPOS1_CONTEXT_DIR="$(mktemp -d)"
APTPOS1_LOG="$(mktemp)"
if stage_apt_sources_context "$APTPOS1_CONTEXT_DIR" "$APT_MOZILLA_LINE"; then
  check "apt-sources 陽性1: 正しい指紋でビルド成功" podman build "${TEST_BUILD_LABEL[@]}" --build-arg CACHEBUST=aptpos1-a \
    -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$APTPOS1_IMAGE" "$APTPOS1_CONTEXT_DIR"
  # shellcheck disable=SC2016  # コンテナ内 sh へ渡す文字列。$ はコンテナ側で展開させる意図
  check "apt-sources 陽性1: 鍵と取得元が root:root 0644" podman run --rm --network=none "$APTPOS1_IMAGE" sh -c \
    '[ "$(stat -c %u:%g:%a /etc/apt/keyrings/c3c-mozilla.gpg)" = 0:0:644 ] && [ "$(stat -c %u:%g:%a /etc/apt/sources.list.d/c3c-mozilla.list)" = 0:0:644 ] && grep -qx "deb \[signed-by=/etc/apt/keyrings/c3c-mozilla.gpg\] https://packages.mozilla.org/apt mozilla main" /etc/apt/sources.list.d/c3c-mozilla.list'
  check "apt-sources 陽性1: update すると packages.mozilla.org が見える" podman run --rm --user 0 "$APTPOS1_IMAGE" sh -c \
    'apt-get update --error-on=any >/dev/null && apt-cache policy | grep -q packages.mozilla.org'
  # 陽性1 の続き: CACHEBUST だけ変えて作り直すと、外部の取得元の RUN はキャッシュを使い、upgrade の RUN の中で
  # 鍵を取り直して照合する（提供元が鍵を替えても、キャッシュの古い鍵で止まり続けないため）。
  if podman build "${TEST_BUILD_LABEL[@]}" --build-arg CACHEBUST=aptpos1-b -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$APTPOS1_IMAGE" "$APTPOS1_CONTEXT_DIR" > "$APTPOS1_LOG" 2>&1; then
    check "apt-sources 陽性1: 再ビルドで upgrade の層が鍵を取り直す" grep -qF 'INFO: mozilla の鍵を照合して置きました' "$APTPOS1_LOG"
    # shellcheck disable=SC2016  # awk のプログラム。$0 は awk が展開する
    check "apt-sources 陽性1: 再ビルドで外部の取得元の RUN はキャッシュを使う" \
      awk '/^STEP / { step = $0 } /Using cache/ && step ~ /validate-build-input\.sh apt-sources/ { found = 1 } END { exit !found }' "$APTPOS1_LOG"
  else
    cat "$APTPOS1_LOG" >> "$LOG_FILE"
    check "apt-sources 陽性1: 再ビルドが成功する" false
  fi
else
  check "apt-sources 陽性1: 正しい指紋でビルド成功 (staging failed: see stderr above)" false
fi
podman rmi "$APTPOS1_IMAGE" 2>/dev/null
rm -rf "$APTPOS1_CONTEXT_DIR" "$APTPOS1_LOG"
log ""

# 同梱 default の opt-out と project pin（c3c 第2b-2段階）。stage_common_context() が置く default を
# 呼び出し側で上書きして、Dockerfile.claude が「空 = 導入しない」「npm 不在 = 失敗」「pin 優先」を
# 実際に守ることを実ビルドで確認する（--no-cache は付けない: 変更した COPY より前のレイヤーは
# 上のビルドのキャッシュを流用し、変更したファイル以降だけ実走する）。check_fails() の定義より後に
# 置く — 定義より前で呼ぶと command not found（rc 127）が check の集計に乗らず、検査が黙って抜ける
# （初回の全体実行で実測）。
log "## node-version.txt / codex-version.txt の opt-out と project pin（実ビルド）"
# 陰性: codex-version.txt が空 → Codex CLI を導入しない（Node は default のまま入る）。
OPTOUT_IMAGE="${LATER_IMAGE}-codex-optout"
OPTOUT_CONTEXT_DIR="$(mktemp -d)"
if stage_common_context "$OPTOUT_CONTEXT_DIR"; then
  cp "${SCRIPT_DIR}/packages.txt" "$OPTOUT_CONTEXT_DIR/packages.txt"
  cp "${SCRIPT_DIR}/requirements.txt" "$OPTOUT_CONTEXT_DIR/requirements.txt"
  : > "$OPTOUT_CONTEXT_DIR/codex-version.txt"
  check "Codex opt-out: 空の codex-version.txt でビルド成功" podman build "${TEST_BUILD_LABEL[@]}" \
    -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$OPTOUT_IMAGE" "$OPTOUT_CONTEXT_DIR"
  check "Codex opt-out: codex が入っていない（起動口・同梱 bubblewrap・要件ファイルなし）" \
    podman run --rm --network=none "$OPTOUT_IMAGE" sh -c '! command -v codex >/dev/null && [ ! -e /usr/local/bin/codex ] && [ ! -e /usr/local/libexec/c3c/codex-bwrap ] && [ ! -e /etc/codex ] && [ ! -L /etc/codex ]'
  # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
  check "Codex opt-out: Node は同梱 default のまま入っている" \
    bash -c '[ "$(podman run --rm --network=none "$1" node --version)" = "v$2" ]' _ "$OPTOUT_IMAGE" "$DEFAULT_NODE_VERSION"
  check "Codex opt-out: Claude managed settings がある" \
    podman run --rm --network=none "$OPTOUT_IMAGE" sh -c "$CLAUDE_MANAGED_SETTINGS_PROBE"
else
  check "Codex opt-out: 空の codex-version.txt でビルド成功 (staging failed: see stderr above)" false
  check "Codex opt-out: codex が入っていない（起動口・同梱 bubblewrap・要件ファイルなし）" false
  check "Codex opt-out: Node は同梱 default のまま入っている" false
  check "Codex opt-out: Claude managed settings がある" false
fi
podman rmi "$OPTOUT_IMAGE" 2>/dev/null
rm -rf "$OPTOUT_CONTEXT_DIR"

# 陰性: node-version.txt が空で Codex が有効、ベース（debian:stable、packages.txt も空）に npm が無い
# → 既存どおり npm 不在のエラーでビルド失敗（黙って Codex を落とさない）。
NPMLESS_IMAGE="${LATER_IMAGE}-npmless"
NPMLESS_CONTEXT_DIR="$(mktemp -d)"
if stage_common_context "$NPMLESS_CONTEXT_DIR"; then
  cp "${SCRIPT_DIR}/packages.txt" "$NPMLESS_CONTEXT_DIR/packages.txt"
  cp "${SCRIPT_DIR}/requirements.txt" "$NPMLESS_CONTEXT_DIR/requirements.txt"
  : > "$NPMLESS_CONTEXT_DIR/node-version.txt"
  check_fails "Node opt-out + Codex 有効 + npm 無し base でビルド fail" "npm が必要" \
    podman build "${TEST_BUILD_LABEL[@]}" -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$NPMLESS_IMAGE" "$NPMLESS_CONTEXT_DIR"
else
  check "Node opt-out + Codex 有効 + npm 無し base でビルド fail (staging failed: see stderr above)" false
fi
podman rmi "$NPMLESS_IMAGE" 2>/dev/null
rm -rf "$NPMLESS_CONTEXT_DIR"

# 陽性: project の node-version.txt の pin が default より優先される（Codex は default のまま）。
PIN_NODE_VERSION="22.14.0"
PIN_IMAGE="${LATER_IMAGE}-node-pin"
PIN_PROJECT_DIR="$(mktemp -d)"
PIN_CONTEXT_DIR="$(mktemp -d)"
mkdir -p "$PIN_PROJECT_DIR/.c3c"
printf '%s\n' "$PIN_NODE_VERSION" > "$PIN_PROJECT_DIR/.c3c/node-version.txt"
if stage_common_context "$PIN_CONTEXT_DIR"; then
  cp "${SCRIPT_DIR}/packages.txt" "$PIN_CONTEXT_DIR/packages.txt"
  cp "${SCRIPT_DIR}/requirements.txt" "$PIN_CONTEXT_DIR/requirements.txt"
  cp "$PIN_PROJECT_DIR/.c3c/node-version.txt" "$PIN_CONTEXT_DIR/node-version.txt"
  check "project pin: node-version.txt の pin でビルド成功" podman build "${TEST_BUILD_LABEL[@]}" \
    -f "${SCRIPT_DIR}/Dockerfile.claude" -t "$PIN_IMAGE" "$PIN_CONTEXT_DIR"
  # shellcheck disable=SC2016  # 検証式は親で展開せず、位置引数を子シェル内で評価する
  check "project pin: node --version が pin（v$PIN_NODE_VERSION）と一致し default ではない" \
    bash -c 'actual=$(podman run --rm --network=none "$1" node --version) && echo "$actual" && [ "$actual" = "v$2" ] && [ "$actual" != "v$3" ]' _ "$PIN_IMAGE" "$PIN_NODE_VERSION" "$DEFAULT_NODE_VERSION"
  check "project pin: Codex CLI が導入され npm パッケージの版と一致する" \
    check_codex_package_version "$PIN_IMAGE"
else
  check "project pin: node-version.txt の pin でビルド成功 (staging failed: see stderr above)" false
  check "project pin: node --version が pin（v$PIN_NODE_VERSION）と一致し default ではない" false
  check "project pin: Codex CLI が導入され npm パッケージの版と一致する" false
fi
podman rmi "$PIN_IMAGE" 2>/dev/null
rm -rf "$PIN_PROJECT_DIR" "$PIN_CONTEXT_DIR"
log ""

run_config_ro_tests
run_launcher_tests

log "## TZ"
check "date (UTC確認)"   podman run --rm "$IMAGE" date
log ""

log "## bash history 永続化確認（手動）"
log "  以下を順番に実行してください："
log "  1. mkdir -p /tmp/test-claude-history"
log "  2. podman run --rm -it --userns=keep-id -v /tmp/test-claude-history:/workspace/.claude ${IMAGE} bash"
log "  3. コンテナ内で任意のコマンドを実行（例: ls, echo hello）"
log "  4. exit でコンテナを終了"
log "  5. cat /tmp/test-claude-history/bash_history で履歴を確認"
log ""

finish_by_result
