#!/usr/bin/env bash
# lint.sh の公開の文書のホストのパスの検査（check_public_host_paths と、その lint 本体への配線）を、
# 一時の git リポジトリで検証する（#324）。当たりの文字列はここで組み立て、このファイルには書かない形にする。
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'chmod -R u+rwX "$tmp"; rm -rf "$tmp"' EXIT
mkdir -p "$tmp/home" "$tmp/fake" "$tmp/fakesed"

{
  printf '#!/bin/bash\nset -uo pipefail\n'
  sed -n '/^check_public_host_paths()/,/^}/p' "$ROOT/lint.sh"
  printf 'check_public_host_paths\n'
} > "$tmp/harness"

printf '#!/bin/bash\nexit 2\n' > "$tmp/fake/grep"
chmod +x "$tmp/fake/grep"
printf '#!/bin/bash\nexit 2\n' > "$tmp/fakesed/sed"
chmod +x "$tmp/fakesed/sed"

# shellcheck disable=SC2088 # 検査する文字列として ~ を展開しないまま組み立てる
p='~/Pro''jects/c3c'
# shellcheck disable=SC2088 # 同上
wt='~/Pro''jects/c3c/.claude/worktrees/x'
# shellcheck disable=SC2088 # 同上
bin='~/bi''n/c3c'
# shellcheck disable=SC2088 # 同上
vault='~/obsidian''-vault'
msg='公開の文書（docs/superpowers/）に保守者のホストのパスがあります'

fail=0 count=0
RC=0
R=

# new_repo: docs/superpowers/plans を持つ空のリポジトリを作り、R に入れる。
new_repo() {
  R=$(mktemp -d "$tmp/repo.XXXXXX")
  env -i PATH="$PATH" HOME="$tmp/home" git -C "$R" init -q
  mkdir -p "$R/docs/superpowers/plans"
}
add_all() { env -i PATH="$PATH" HOME="$tmp/home" git -C "$R" add -A; }
# run_harness [PATH の先頭に足すディレクトリ]
run_harness() {
  local path="${1:+$1:}$PATH"
  RC=0
  (cd "$R" && env -i PATH="$path" HOME="$tmp/home" LC_ALL=C.UTF-8 GIT_CEILING_DIRECTORIES="$tmp" \
    /bin/bash "$tmp/harness") > "$tmp/out" 2> "$tmp/err" || RC=$?
}
rc_is() { [[ "$RC" -eq "$1" ]]; }
err_has() { grep -qF -- "$1" "$tmp/err"; }
err_empty() { [[ ! -s "$tmp/err" ]]; }
hits_are() { [[ "$(grep -acF -- "$msg" "$tmp/err")" -eq "$1" ]]; }
check() {
  local name="$1" cond="$2"
  count=$((count + 1))
  if eval "$cond"; then
    echo "ok - $name"
  else
    echo "FAIL - $name (rc=$RC)"; cat "$tmp/out" "$tmp/err"; fail=$((fail + 1))
  fi
}
plans() { printf '%s' "$R/docs/superpowers/plans"; }

new_repo
# shellcheck disable=SC2088,SC2016 # 当たらない形を文字のまま書く
printf '%s\n' '<checkout>' '~/.claude' '~/.agents/skills' '~/Projects/…' '~/bin/…' '~/data/pair' \
  '~/vault' '$home/obsidian-vault' 'obsidian-vault-example' > "$(plans)/a.md"
add_all; run_harness
check clean 'rc_is 0 && err_empty'

new_repo
printf '%s\n' "$p" "$wt" "$bin" "$vault" "$p $vault" > "$(plans)/a.md"
add_all; run_harness
check each_form 'rc_is 1 && hits_are 5 && err_has a.md:1: && err_has a.md:2: && err_has a.md:3: && err_has a.md:4: && err_has a.md:5:'

new_repo
printf 'ok\n' > "$(plans)/a.md"; printf '%s\n' "$p" > "$(plans)/b.md"
add_all; run_harness
check multi_file 'rc_is 1 && hits_are 1 && err_has b.md:1:'

new_repo
printf '%s\n' "$p" > "$(plans)/new.md"
run_harness
check untracked_hit 'rc_is 1 && hits_are 1 && err_has new.md:1:'

new_repo
printf 'ignored.md\n' > "$R/.gitignore"; printf '%s\n' "$p" > "$(plans)/ignored.md"
add_all; run_harness
check ignored_skip 'rc_is 0 && err_empty'

new_repo
printf '%s\n' "$p" > "$R/README.md"
add_all; run_harness
check outside_skip 'rc_is 0 && err_empty'

new_repo
printf '%s\n' "$p" > "$R/README.md"; ln -s ../../../README.md "$(plans)/link.md"
add_all; run_harness
check symlink_skip 'rc_is 0 && err_empty'

new_repo
printf 'ok\n' > "$(plans)/a.md"; add_all
mkdir "$R/outside"; printf '%s\n' "$p" > "$R/outside/a.md"
rm -r "$(plans)"; ln -s ../../outside "$(plans)"
run_harness
check parent_symlink_skip 'rc_is 0 && err_empty'

new_repo
mkdir "$(plans)/sub"; printf 'ok\n' > "$(plans)/sub/a.md"; add_all; rm -r "$(plans)/sub"
printf 'x\n' > "$(plans)/sub"
run_harness
check parent_replaced_by_file 'rc_is 0 && err_empty'

# root は権限の有無に関わらず読めるので、この形は作れない。
if [[ "$(id -u)" -eq 0 ]]; then
  echo "skip - parent_unsearchable（root）"
else
  new_repo
  printf '%s\n' "$p" > "$(plans)/a.md"; add_all
  chmod a-x "$(plans)"
  run_harness
  chmod u+x "$(plans)"
  check parent_unsearchable 'rc_is 1 && err_has "種類を確かめられません"'
fi

new_repo
printf 'ok\n' > "$(plans)/a.md"; add_all; run_harness "$tmp/fakesed"
check sed_error 'rc_is 1 && err_has "整形に失敗"'

new_repo
printf 'ok\n' > "$(plans)/gone.md"; add_all; rm "$(plans)/gone.md"
run_harness
check deleted_tracked 'rc_is 0 && err_empty'

new_repo
printf '%s\n' "$p" > "$(plans)/tail.md "; printf '%s\n' "$p" > "$(plans)/a b.md"
add_all; run_harness
check space_in_name 'rc_is 1 && hits_are 2 && err_has "tail.md :1:" && err_has "a b.md:1:"'

new_repo
# shellcheck disable=SC2088 # 正規表現の文字列そのもの
printf '%s\n' '~/Projects/[[:alnum:]]|~/bin/[c]3c|~/obsidian[-]vault' > "$(plans)/a.md"
add_all; run_harness
check regex_self_quote 'rc_is 0 && err_empty'

new_repo
printf '%s\0x\n' "$p" > "$(plans)/nul.md"
add_all; run_harness
# shellcheck disable=SC2016 # 条件は check の eval で展開する
check nul_in_file 'rc_is 1 && hits_are 1 && err_has nul.md:1: && ! err_has "Binary file" && od -An -tx1 "$tmp/err" | grep -qw 00'

new_repo
rm -r "$R/docs"; printf 'x\n' > "$R/README.md"
add_all; run_harness
check no_dir 'rc_is 0 && err_empty'

R=$(mktemp -d "$tmp/plain.XXXXXX")
run_harness
check not_git 'rc_is 1 && err_has "git ls-files で集められません"'

new_repo
printf '%s\n' "$p" > "$(plans)/a.md"
add_all; run_harness "$tmp/fake"
check grep_error 'rc_is 1 && err_has "読めません"'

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
