#!/usr/bin/env bash
# lint.sh の公開の文書の検査（ホストのパスと、塞いだ置き場）（check_public_host_paths と、その lint 本体への配線）を、
# 一時の git リポジトリで検証する（#324）。当たりの文字列はここで組み立て、このファイルには書かない形にする。
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'chmod -R u+rwX "$tmp"; rm -rf "$tmp"' EXIT
mkdir -p "$tmp/home" "$tmp/fake"

{
  printf '#!/bin/bash\nset -uo pipefail\n'
  sed -n '/^check_public_host_paths()/,/^}/p' "$ROOT/lint.sh"
  printf 'check_public_host_paths\n'
} > "$tmp/harness"

printf '#!/bin/bash\nexit 2\n' > "$tmp/fake/grep"
chmod +x "$tmp/fake/grep"

# shellcheck disable=SC2088 # 検査する文字列として ~ を展開しないまま組み立てる
p='~/Pro''jects/c3c'
# shellcheck disable=SC2088 # 同上
wt='~/Pro''jects/c3c/.claude/worktrees/x'
# shellcheck disable=SC2088 # 同上
bin='~/bi''n/c3c'
# shellcheck disable=SC2088 # 同上
vault='~/obsidian''-vault'
msg='公開の文書（docs/）に保守者のホストのパスがあります'

fail=0 count=0
RC=0
R=

# new_repo: docs/notes/sub を持つ空のリポジトリを作り、R に入れる。
new_repo() {
  R=$(mktemp -d "$tmp/repo.XXXXXX")
  env -i PATH="$PATH" HOME="$tmp/home" git -C "$R" init -q
  mkdir -p "$R/docs/notes/sub"
}
add_all() { env -i PATH="$PATH" HOME="$tmp/home" git -C "$R" add -A; }
# run_harness [PATH の先頭に足すディレクトリ] [検査の前に読ませるファイル]
run_harness() {
  local path="${1:+$1:}$PATH" prelude="${2:-}"
  RC=0
  (cd "$R" && env -i PATH="$path" HOME="$tmp/home" LC_ALL=C.UTF-8 GIT_CEILING_DIRECTORIES="$tmp" \
    BASH_ENV="$prelude" \
    /bin/bash "$tmp/harness") > "$tmp/out" 2> "$tmp/err" || RC=$?
}
rc_is() { [[ "$RC" -eq "$1" ]]; }
err_has() { grep -qF -- "$1" "$tmp/err"; }
err_empty() { [[ ! -s "$tmp/err" ]]; }
err_line() { grep -aqxF -- "$1" "$tmp/err"; }
# hit・blocked: そのパス（%q で書いた形）を名指しする ERROR の行が、ちょうどその形で出ている。
hit() { err_line "ERROR: $msg: $1"; }
blocked() { err_line "ERROR: 計画・設計・検証の記録は公開側に置きません（docs/superpowers/）: $1"; }
# files_are: 当たったファイルの数。lines_are: 当たった行の番号を、出た順に並べたもの。
files_are() { [[ "$(grep -acF -- "ERROR: $msg: " "$tmp/err")" -eq "$1" ]]; }
lines_are() { [[ "$(grep -aoE '^[0-9]+:' "$tmp/err" | tr -d '\n')" == "$(printf '%s:' "$@")" ]]; }
check() {
  local name="$1" cond="$2"
  count=$((count + 1))
  if eval "$cond"; then
    echo "ok - $name"
  else
    echo "FAIL - $name (rc=$RC)"; cat "$tmp/out" "$tmp/err"; fail=$((fail + 1))
  fi
}
docs_dir() { printf '%s' "$R/docs/notes/sub"; }

new_repo
# shellcheck disable=SC2088,SC2016 # 当たらない形を文字のまま書く
printf '%s\n' '<checkout>' '~/.claude' '~/.agents/skills' '~/Projects/…' '~/bin/…' '~/data/pair' \
  '~/vault' '$home/obsidian-vault' 'obsidian-vault-example' > "$(docs_dir)/a.md"
add_all; run_harness
check clean 'rc_is 0 && err_empty'

new_repo
printf '%s\n' "$p" "$wt" "$bin" "$vault" "$p $vault" > "$(docs_dir)/a.md"
add_all; run_harness
check each_form 'rc_is 1 && files_are 1 && lines_are 1 2 3 4 5 && hit docs/notes/sub/a.md'

new_repo
printf 'ok\n' > "$(docs_dir)/a.md"; printf '%s\n' "$p" > "$(docs_dir)/b.md"
add_all; run_harness
check multi_file 'rc_is 1 && files_are 1 && lines_are 1 && hit docs/notes/sub/b.md'

new_repo
printf '%s\n' "$p" > "$(docs_dir)/new.md"
run_harness
check untracked_hit 'rc_is 1 && files_are 1 && lines_are 1 && hit docs/notes/sub/new.md'

new_repo
printf 'ignored.md\n' > "$R/.gitignore"; printf '%s\n' "$p" > "$(docs_dir)/ignored.md"
add_all; run_harness
check ignored_skip 'rc_is 0 && err_empty'

new_repo
printf '%s\n' "$p" > "$R/README.md"
add_all; run_harness
check outside_skip 'rc_is 0 && err_empty'

new_repo
printf '%s\n' "$p" > "$R/README.md"; ln -s ../../../README.md "$(docs_dir)/link.md"
add_all; run_harness
check symlink_skip 'rc_is 0 && err_empty'

new_repo
printf 'ok\n' > "$(docs_dir)/a.md"; add_all
mkdir "$R/outside"; printf '%s\n' "$p" > "$R/outside/a.md"
rm -r "$(docs_dir)"; ln -s ../../outside "$(docs_dir)"
run_harness
check parent_symlink_skip 'rc_is 0 && err_empty'

new_repo
mkdir "$(docs_dir)/sub"; printf 'ok\n' > "$(docs_dir)/sub/a.md"; add_all; rm -r "$(docs_dir)/sub"
printf 'x\n' > "$(docs_dir)/sub"
run_harness
check parent_replaced_by_file 'rc_is 0 && err_empty'

# root は権限の有無に関わらず読めるので、この形は作れない。
if [[ "$(id -u)" -eq 0 ]]; then
  echo "skip - parent_unsearchable（root）"
else
  new_repo
  printf '%s\n' "$p" > "$(docs_dir)/a.md"; add_all
  chmod a-x "$(docs_dir)"
  run_harness
  chmod u+x "$(docs_dir)"
  check parent_unsearchable 'rc_is 1 && err_has "種類を確かめられません"'
fi

new_repo
printf 'ok\n' > "$(docs_dir)/gone.md"; add_all; rm "$(docs_dir)/gone.md"
run_harness
check deleted_tracked 'rc_is 0 && err_empty'

new_repo
printf '%s\n' "$p" > "$(docs_dir)/tail.md "; printf '%s\n' "$p" > "$(docs_dir)/a b.md"
add_all; run_harness
check space_in_name 'rc_is 1 && files_are 2 && lines_are 1 1 && hit "docs/notes/sub/tail.md\\ " && hit "docs/notes/sub/a\\ b.md"'

new_repo
# shellcheck disable=SC2088 # 正規表現の文字列そのもの
printf '%s\n' '~/Projects/[[:alnum:]]|~/bin/[c]3c|~/obsidian[-]vault' > "$(docs_dir)/a.md"
add_all; run_harness
check regex_self_quote 'rc_is 0 && err_empty'

new_repo
printf '%s\0x\n' "$p" > "$(docs_dir)/nul.md"
add_all; run_harness
# shellcheck disable=SC2016 # 条件は check の eval で展開する
check nul_in_file 'rc_is 1 && files_are 1 && lines_are 1 && hit docs/notes/sub/nul.md && ! err_has "Binary file" && od -An -tx1 "$tmp/err" | grep -qw 00'

new_repo
rm -r "$R/docs"; printf 'x\n' > "$R/README.md"
add_all; run_harness
check no_dir 'rc_is 0 && err_empty'

R=$(mktemp -d "$tmp/plain.XXXXXX")
run_harness
check not_git 'rc_is 1 && err_has "git ls-files で集められません"'

new_repo
printf '%s\n' "$p" > "$(docs_dir)/a.md"
add_all; run_harness "$tmp/fake"
check grep_error 'rc_is 1 && err_has "読めません"'

# ここから、見る範囲（docs/ の全体）と、塞いだ置き場（docs/superpowers）と、名前の表示（#364・#341）。
new_repo
printf '%s\n' "$p" > "$R/docs/top.md"
add_all; run_harness
check docs_top_level_hit 'rc_is 1 && files_are 1 && hit docs/top.md'

new_repo
printf 'ok\n%s\n' "$p" > "$(docs_dir)/"$'q\nr:3: z.md'
add_all; run_harness
odd_hit() { hit "\$'docs/notes/sub/q\\nr:3: z.md'"; }
check odd_name 'rc_is 1 && files_are 1 && lines_are 2 && odd_hit'
# echo が \n を解釈する設定でも、名前は 1 行のまま出る。
printf 'shopt -s xpg_echo\n' > "$tmp/xpg"
run_harness '' "$tmp/xpg"
check odd_name_xpg_echo 'rc_is 1 && files_are 1 && lines_are 2 && odd_hit'

if [[ "$(id -u)" -eq 0 ]]; then
  echo "skip - unreadable_dir（root）"
else
  new_repo
  mkdir "$(docs_dir)/closed"; printf '%s\n' "$p" > "$(docs_dir)/closed/a.md"
  chmod 311 "$(docs_dir)/closed"
  run_harness
  chmod 755 "$(docs_dir)/closed"
  check unreadable_dir 'rc_is 1 && err_has "git ls-files が警告を出しました" && files_are 0'
fi

# 偽の git: 呼ばれた回数を数えて本物を呼ぶ。fakewarn は、一覧を返したうえで警告を出し、終了コード 0 で終わる。
real_git=$(command -v git)
mkdir "$tmp/fakecount" "$tmp/fakewarn" "$tmp/fakemktemp"
printf '#!/bin/bash\necho x >> "%s"\n"%s" "$@"\n' "$tmp/calls" "$real_git" > "$tmp/fakecount/git"
printf '#!/bin/bash\n"%s" "$@" && echo "warning: x" >&2\n' "$real_git" > "$tmp/fakewarn/git"
printf '#!/bin/bash\nexit 1\n' > "$tmp/fakemktemp/mktemp"
chmod +x "$tmp/fakecount/git" "$tmp/fakewarn/git" "$tmp/fakemktemp/mktemp"

new_repo
printf 'ok\n' > "$(docs_dir)/a.md"; add_all
: > "$tmp/calls"; run_harness "$tmp/fakecount"
calls_are() { [[ "$(wc -l < "$tmp/calls")" -eq "$1" ]]; }
check one_listing 'rc_is 0 && err_empty && calls_are 1'
run_harness "$tmp/fakewarn"
check git_warning 'rc_is 1 && err_has "git ls-files が警告を出しました"'
# 警告が改行だけでも見逃さない（$(...) で受けると空に見える）。
mkdir "$tmp/fakeblank"
printf '#!/bin/bash\n"%s" "$@" && echo >&2\n' "$real_git" > "$tmp/fakeblank/git"
chmod +x "$tmp/fakeblank/git"
run_harness "$tmp/fakeblank"
check git_warning_blank 'rc_is 1 && err_has "git ls-files が警告を出しました"'
run_harness "$tmp/fakemktemp"
check mktemp_error 'rc_is 1 && err_has "一時ディレクトリを作れません"'

# mapfile は、読み取りが途中で失敗しても終了コード 0 で返す。一覧の終わりまで届かなかったら失敗にする。
new_repo
printf '%s\n' "$p" > "$(docs_dir)/a.md"; add_all
cat > "$tmp/shortread" <<'EOS'
mapfile() { builtin mapfile "$@"; unset 'listed[-1]'; }
EOS
run_harness '' "$tmp/shortread"
check list_short_read 'rc_is 1 && err_has "git ls-files で集められません"'

new_repo
mkdir -p "$R/docs/superpowers/specs"; printf 'ok\n' > "$R/docs/superpowers/specs/a.md"
run_harness
check blocked_untracked 'rc_is 1 && blocked docs/superpowers/specs/a.md'
add_all; run_harness
check blocked_tracked 'rc_is 1 && blocked docs/superpowers/specs/a.md'
rm "$R/docs/superpowers/specs/a.md"; run_harness
check blocked_deleted 'rc_is 0 && err_empty'

new_repo
ln -s none "$R/docs/superpowers"
run_harness
check blocked_symlink 'rc_is 1 && blocked docs/superpowers'

new_repo
printf 'ok\n' > "$R/docs/superpowers"
run_harness
check blocked_file 'rc_is 1 && blocked docs/superpowers'

new_repo
mkdir "$R/docs/superpowers-notes"; printf 'ok\n' > "$R/docs/superpowers-notes/a.md"
add_all; run_harness
check blocked_similar_name 'rc_is 0 && err_empty'

new_repo
printf 'docs/superpowers/\n' > "$R/.gitignore"; mkdir "$R/docs/superpowers"; printf 'ok\n' > "$R/docs/superpowers/a.md"
add_all; run_harness
check blocked_ignored 'rc_is 0 && err_empty'

# 呼び出しは本体のアンカーの検査の直後の行に 1 つだけ置く（消したり後ろの exit の後へ移したりすると赤にする）。
# shellcheck disable=SC2016,SC2034 # 意図的にリテラル。値は check の eval で使う
wired_at=$(grep -nFx -- 'check_public_host_paths || status=1' "$ROOT/lint.sh" | cut -d: -f1 || true)
# shellcheck disable=SC2034 # 値は check の eval で使う
anchor_at=$(grep -nFx -- 'python3 -I tests/md-anchors.py --git || status=1' "$ROOT/lint.sh" | cut -d: -f1 || true)
RC=0; : > "$tmp/out"; : > "$tmp/err"
# shellcheck disable=SC2016 # 条件は check の eval で展開する
check wired '[[ "$wired_at" =~ ^[0-9]+$ && "$anchor_at" =~ ^[0-9]+$ ]] && (( wired_at == anchor_at + 1 ))'

echo "結果: $count ケース、失敗 $fail"
[[ "$fail" -eq 0 ]]
