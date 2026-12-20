#!/usr/bin/env python3
"""c3c の本文から、代入される名前と export する名前を取り出す（#292）。

親のシェルが c3c の内部の変数と同じ名前を export していると、c3c がその名前に代入した値が子に出る。
c3c は冒頭で内部の変数の名前の export を外す（`export -n \\` で始まる一覧の文）。ここでは、その一覧が
「c3c が代入していて export していない名前」と一致することを確かめるための、bash の字句の小さな読み取りを置く。

取り出しが読み違える形は、読めない形（unsupported_forms）に挙げて試験を落とす（#296）。保証は「c3c に普通に書く形で、本文の字面に
現れるヒアドキュメントの区切りと添字は、境界と中身を字句で確かめられなければ挙げる」。挙げるのは、区切りの語に $・` があるか終わりが
決まらないヒアドキュメント、単純でない添字（引用の中も）、境に引用の欠片や \\ を貼った添字、$'…' の中の \\x などの逃がし。読まずに飛ばすのは、
区切りを引用したヒアドキュメントの本文と、取り出しがコメントとして読んだ # で始まる行だけ（どちらも取り出し（_Parser）の読みに頼る）。
取り出しがヒアドキュメントの本文の範囲を読み違えうる次の形も挙げる: [[ … ]] の中の語の先頭の #、=~ の右辺の括弧の中の改行、
bash が先頭のタブを除くか継続をつないだ本文の中の入れ子のヒアドキュメントとコメント、区切りの行が見つからないまま終わった
ヒアドキュメント（テキストの終わりで保留のまま残ったものも）、区切りの語の単一引用の中の \\<改行>。
コマンドと展開の形では、変数に代入しうるが取り出しが扱わないコマンド（UNSUPPORTED_COMMANDS の let・getopts・select・coproc・eval・
source・.、wait -p）、コマンド名が実行時に決まる形、bash 5.3 の ${ コマンド; }・${| コマンド; }（今のシェルで走る置換）、
語の中の行の継続（\\ の前が空白でない \\<改行>）も挙げる。

次の形は範囲の外で、検出を保証しない（字面が検査に当たれば挙がる）:
- 名前・添字・区切りが展開の値で決まるもの（i='X=0' のときの ${a[i]}、$(printf 'a[X=0]')、nameref、declare -a a=($x)、波括弧の展開など）
- 複数行の "…" の中で行頭が # の行
- 名前・[・]・+・= の隣で、引用（'・"・$'・$"）か \\ が始まるか終わる形（'a'1[X=7]・a\\1[X=7]・unset a'[X=0]' など。
  語全体を引用する unset "a[X=0]" は範囲の中。#334）
- 算術か添字の中の $(…)・バッククォートの、さらに内側の引用符・コメント、ヒアドキュメントを保留した行で改行をまたぐ $(…)、
  extglob のパターン（#334）
- 添字のほかに算術として計算され代入が起きる場所（${x:i++}・[[ 1 -eq X=1 ]]・declare -i の変数への代入など。#333）
- 取り出しが `[[` と見ない位置の `[[`（`time -p [[ … ]]` の `time -p` の後ろなど）。そこでは、上の `[[ … ]]` の中の語の先頭の # の
  読み（#296）が効かず、`[[` の中の # の行は挙がらない（`time [[ … ]]` は `[[` と見るので挙がる）。
- 誤って挙がる形（広めに挙げる側の誤り）: `printf '%s\\n' '['` のように、引用した `[` の 1 語だけの引数も、添字の始まりとして挙がる
"""

import bisect
from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parents[1]

NAME = r'[A-Za-z_][A-Za-z0-9_]*'
# 単独の代入文の語（NAME=・NAME+=・NAME[…]=）。値は空でもよい。
ASSIGNMENT_WORD = re.compile(r'(' + NAME + r')(?:\[[^\]]*\])?\+?=')
# local などの引数の語（NAME、NAME=…、NAME+=…、NAME[…]=…）。
DECLARED_WORD = re.compile(r'(' + NAME + r')(?:$|\+?=|\[)')
# 単純コマンドの先頭で読み飛ばす予約語（その後ろが同じ単純コマンドとして続く）。
RESERVED_AT_START = {'if', 'then', 'else', 'elif', 'fi', 'do', 'done', 'while', 'until', '{', '}', '!', 'time'}
# 取り出しが扱わない、変数に代入しうるコマンドの語（wait は -p のときだけ）。
UNSUPPORTED_COMMANDS = {'let', 'getopts', 'select', 'coproc', 'eval', 'source', '.'}
DECLARE_COMMANDS = {'local', 'declare', 'typeset', 'readonly', 'export'}
OPERATORS = (';;&', ';;', ';&', '&&', '||', '|&', ';', '&', '|', '(', ')')
REDIRECTIONS = ('&>>', '&>', '<<<', '<<-', '<<', '>>', '>&', '<&', '<>', '>|', '<', '>')
# 算術の中の代入（== は除く）と、++・-- の付いた名前。
ARITH_ASSIGNMENT = re.compile(r'(?<![\w$])(' + NAME + r')\s*(?:\[[^\]]*\])?\s*(?:<<=|>>=|[-+*/%&|^]=|(?<![=!<>])=(?!=))')
ARITH_INCREMENT = re.compile(r'(?:\+\+|--)\s*(' + NAME + r')|(?<![\w$])(' + NAME + r')\s*(?:\[[^\]]*\])?\s*(?:\+\+|--)')
PARAM_ASSIGNMENT = re.compile(r'(' + NAME + r')(?:\[[^\]]*\])?:?=')
# ヒアドキュメントの区切りの語として認める形。取り出しの引用の外し方と bash の読みが一致する形だけにする。
HEREDOC_WORD = re.compile(r'''(?:[^\s;&|<>()$`'"\\]|'[^'"$`\\\t]*'|"[^"'$`\\\t]*"|\\[^\n'"\\$`\t])*(?=[ \t;&|()]|[<>](?!\()|$)''')

# 添字の中身として認める単純な形（空も含む）。これ以外は、算術として計算されて中で代入しうるとみなして挙げる。
SIMPLE_SUBSCRIPT = re.compile(r'@|\*|-?\d+|' + NAME + r'|\$' + NAME + r'|\$\{' + NAME + r'\}|\'' + NAME + r'\'|"' + NAME + r'"|-?\d*:-?\d*|')
# 名前と [ の間や ] と = の間に挟まる引用の欠片（'・"・$'・$"・\）の連なり。
QUOTE_PIECES = r'(?:\$?[\'"]|\\)'
# $'…' の中身（閉じる ' までの、\ で逃がした文字を含む並び）。
ANSI_C_QUOTED = re.compile(r"\$'((?:[^'\\]|\\.)*)'")

# 一覧に入れてはいけない名前（利用者の環境から podman・compose に渡る名前）。
# podman・compose のほか、git・gh・ssh・Codex・Claude Code が読む名前も含める。
PARENT_NAMES = frozenset({'PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'TERM', 'TMPDIR', 'LANG', 'LANGUAGE', 'TZ',
                          'IFS', 'CDPATH', 'PWD', 'OLDPWD', 'SHELLOPTS', 'BASHOPTS', 'REGISTRY_AUTH_FILE',
                          'CODEX_HOME', 'CLAUDE_CODE_VERSION'})
PARENT_PREFIXES = ('LC_', 'XDG_', 'CONTAINER_', 'CONTAINERS_', 'DOCKER_', 'PODMAN_', 'COMPOSE_', 'BUILDAH_', 'STORAGE_',
                   'GIT_', 'GH_', 'SSH_')
PARENT_SUFFIXES = ('_proxy', '_PROXY')
# 接頭辞・接尾辞が上に当たるが、c3c の内部の名前（podman・compose は読まない）。一覧に入れる。
# COMPOSE_OVERRIDE_ARGS は compose に渡す -f の引数の配列（2026-12-13 jj1xgo が例外にすると決めた）。
INTERNAL_EXCEPTIONS = frozenset({'COMPOSE_OVERRIDE_ARGS'})


def is_parent_name(name):
    if name in INTERNAL_EXCEPTIONS:
        return False
    return name in PARENT_NAMES or name.startswith(PARENT_PREFIXES) or name.endswith(PARENT_SUFFIXES)


class _Word:
    """単純コマンドの 1 語。clean は引用符の中身を消した字面（引用符だけの語は空文字）、raw は元の字面。"""

    def __init__(self, clean, raw, pos):
        self.clean, self.raw, self.pos = clean, raw, pos

    def dynamic(self):
        return self.raw.startswith(('$', '"$'))

    def literal(self):
        """引用符と \\ を外した字面（'Q1'・"L2"・'-v'・"read" のように引用した名前・オプション・コマンド名を読むため）。"""
        return re.sub(r'[\'"\\]', '', self.raw)

    def expands(self):
        """引用の外か "…" の中に $・` がある（$'…' も含む）か、<(…)・>(…) の語。字面が実行時に決まるので、
        コマンド名やオプションとしては読めない。"""
        s = self.raw
        if s.startswith(('<(', '>(')):
            return True
        i, in_dquote = 0, False
        while i < len(s):
            c = s[i]
            if c == '\\':
                i += 2
                continue
            if c == "'" and not in_dquote:
                end = s.find("'", i + 1)
                i = len(s) if end < 0 else end + 1
                continue
            if c == '"':
                in_dquote = not in_dquote
            elif c in '$`':
                return True
            i += 1
        return False


def _continues_in_single_quotes(raw):
    """区切りの語の字面で、単一引用の中に \\<改行> があるか（bash は単一引用の中の \\<改行> を消さない）。"""
    i, single, double = 0, False, False
    while i < len(raw):
        c = raw[i]
        if single:
            if raw.startswith('\\\n', i):
                return True
            single = c != "'"
        elif c == '\\':
            i += 1
        elif c == '"':
            double = not double
        elif c == "'" and not double:
            single = True
        i += 1
    return False


class _Parser:
    """bash の字句を、単純コマンドの語の列に分ける小さな読み取り。

    行をまたいで引用符・コメント・ヒアドキュメントの状態を追う。`$(…)`・`<(…)`・`` `…` `` の中は再帰して読み、
    算術（`((…))`・`$((…))`・`$[…]`）とパラメータ展開（`${NAME:=…}`）の代入と、リダイレクトの代入（`{NAME}>`）は
    extra に入れる。引用符の中の文字（`"…"` の中の `$(…)` などは除く）は読まない。ヒアドキュメントの本文は、
    区切りを引用していなければ `"…"` の中と同じく `$…` と `` `…` `` を読み、引用していれば読まない。
    読めない形の行（区切りと添字）は _unread_lines が本文の字面から別に調べる。そのために、本文の範囲とコメントの # の位置を記録する。
    本文の範囲を読み違えうる形は、位置を unread に入れる: [[ … ]] の中の語の先頭の #、=~ の右辺の括弧の中の改行、
    bash が先頭のタブを除くか継続をつないだ本文の中の入れ子のヒアドキュメントとコメント、区切りの行が見つからないまま
    終わったヒアドキュメント（テキストの終わりで保留のまま残ったものも）、区切りの語の単一引用の中の \\<改行>。
    読み取った語の列から挙げる形（UNSUPPORTED_COMMANDS・wait -p・`${ コマンド; }`・`${| コマンド; }`・語の中の行の継続）は
    _analyze と unsupported_forms が決める。ファイル冒頭の説明に一覧がある。
    """

    def __init__(self, text):
        self.s = text
        self.i = 0
        self.heredocs = []  # 保留中の (区切り, <<- か, 区切りを引用したか, 演算子の位置)
        self.heredoc_ops = []  # 読んだ <<・<<- の演算子の位置
        self.commands = []
        self.extra = set()
        self.funsubs = []  # ${ コマンド; }・${| コマンド; } の位置（中の代入は読まない）
        self.heredoc_bodies = []  # 読んだ本文ごとの (body_start, body_end, 区切りを引用したか)
        self.comments = []  # コメントとして読み飛ばした # の位置
        self.unread = []  # 読めない形の位置（_analyze がその行を挙げる）

    # --- 字句 -------------------------------------------------------------

    def skip_heredocs(self):
        s = self.s
        for delimiter, strip_tabs, quoted, op_pos in self.heredocs:
            body_start = body_end = self.i
            joined = None  # 区切りを引用していない本文で、行末の \ でつないだ途中の行
            continued = changed = False  # 本文の行で、bash が継続をつないだか、先頭のタブを除いた
            while self.i < len(s):
                end = s.find('\n', self.i)
                end = len(s) if end < 0 else end
                line = s[self.i:end]
                if joined is None:
                    body_end = self.i
                    joined = ''
                self.i = end + 1
                joined += line
                trailing = len(line) - len(line.rstrip('\\'))
                if not quoted and trailing % 2 == 1:
                    # bash は行末の \<改行> を消して次の行とつないでから、区切りと比べる。
                    joined = joined[:-1]
                    continued = True
                    continue
                # <<- の先頭のタブは、行の継続をつないだ後に除く（bash と同じ順）。
                if (joined.lstrip('\t') if strip_tabs else joined) == delimiter:
                    break
                changed = changed or continued or (strip_tabs and joined.startswith('\t'))
                continued = False
                joined = None
                body_end = min(self.i, len(s))
            else:
                self.unread.append(op_pos)  # 区切りの行が見つからない
            if not quoted:
                # 区切りを引用していない本文は展開される。組み込みや関数に渡すと、本文の ${NAME:=…}・$((…))・
                # ${ コマンド; } の代入が今のシェルに残るので、コマンドを区別せずに読む。
                inner = _Parser(s[body_start:body_end])
                inner.expansions()
                self.merge(inner, body_start)
                if changed:
                    # 内側は変わる前の本文で読んだので、入れ子のヒアドキュメントとコメントの範囲が bash と違いうる。
                    self.unread += [pos + body_start for pos in inner.heredoc_ops]
                    self.unread += [pos + body_start for pos in inner.comments]
            self.heredoc_bodies.append((body_start, body_end, quoted))
        self.heredocs = []

    def merge(self, inner, offset):
        """s[offset:] を読んだ別の _Parser の結果を、位置をずらして足す。"""
        for pos, words in inner.commands:
            for word in words:
                word.pos += offset
            self.commands.append((pos + offset, words))
        self.extra |= inner.extra
        self.funsubs += [pos + offset for pos in inner.funsubs]
        self.heredoc_bodies += [(begin + offset, end + offset, quoted) for begin, end, quoted in inner.heredoc_bodies]
        self.comments += [pos + offset for pos in inner.comments]
        self.unread += [pos + offset for pos in inner.unread]
        self.heredoc_ops += [pos + offset for pos in inner.heredoc_ops]
        self.unread += [op_pos + offset for *_, op_pos in inner.heredocs]  # 保留のまま残ったヒアドキュメント

    def next_token(self):
        """('word', _Word)・('op', 演算子)・None（終わり）を返す。リダイレクトは読み捨てる。"""
        s = self.s
        while True:
            if self.i >= len(s):
                return None
            c = s[self.i]
            if c in ' \t':
                self.i += 1
            elif s.startswith('\\\n', self.i):
                self.i += 2
            elif c == '#':
                self.comments.append(self.i)
                end = s.find('\n', self.i)
                self.i = len(s) if end < 0 else end
            elif c == '\n':
                self.i += 1
                self.skip_heredocs()
                return ('op', '\n')
            elif s.startswith(('<(', '>('), self.i):
                return ('word', self.read_word())
            elif s.startswith('((', self.i):
                self.i += 2
                self.arith()
                return ('op', 'arith')
            else:
                op = next((r for r in REDIRECTIONS if s.startswith(r, self.i)), None)
                if op:
                    op_pos = self.i
                    self.i += len(op)
                    # bash は \<改行> を消してから読むので、演算子と対象の間の空白・タブ・継続を飛ばす
                    # （`cat << \<改行>  EOF` の区切りは EOF）。
                    while self.i < len(s) and (s[self.i] in ' \t' or s.startswith('\\\n', self.i)):
                        self.i += 2 if s[self.i] == '\\' else 1
                    target = self.read_word()
                    if op in ('<<', '<<-'):
                        raw = target.raw.replace('\\\n', '')
                        delimiter = re.sub(r'[\'"\\]', '', raw)
                        if _continues_in_single_quotes(target.raw):
                            self.unread.append(target.pos)
                        # 区切りのどこかを引用（'…'・"…"・\）すると、本文は展開されない。
                        self.heredoc_ops.append(op_pos)
                        self.heredocs.append((delimiter, op == '<<-', any(ch in raw for ch in '\'"\\'), op_pos))
                    continue
                op = next((o for o in OPERATORS if s.startswith(o, self.i)), None)
                if op:
                    self.i += len(op)
                    return ('op', op)
                word = self.read_word()
                if self.i < len(s) and s[self.i] in '<>':
                    named = re.fullmatch(r'\{(' + NAME + r')\}', word.clean)
                    if named:
                        self.extra.add(named.group(1))
                        continue
                    if word.clean.isdigit():
                        continue
                return ('word', word)

    def read_word(self, array=True):
        s = self.s
        start = self.i
        clean = []
        if s.startswith(('<(', '>('), self.i):
            self.i += 2
            self.parse_list(until_close=True)
            clean.append('<()')
        while self.i < len(s):
            c = s[self.i]
            if s.startswith('\\\n', self.i):
                self.i += 2
            elif c == '\\':
                clean.append(s[self.i + 1:self.i + 2])
                self.i += 2
            elif c == "'":
                self.single_quote()
            elif s.startswith("$'", self.i):
                self.ansi_quote()
            elif c == '"':
                self.double_quote()
            elif c in '$`':
                read = self.dollar(in_dquote=False)
                if read is None:
                    read = c
                    self.i += 1
                clean.append(read)
            elif array and c == '(' and ''.join(clean).endswith('=') and ASSIGNMENT_WORD.fullmatch(''.join(clean)):
                # 配列の代入（NAME=(…)・NAME+=(…)）。中の語は数えない（$(…) などは読む）。
                self.i += 1
                while (tok := self.next_token()) is not None and tok != ('op', ')'):
                    pass
                clean.append('()')
            elif c in ' \t\n;&|()<>':
                break
            else:
                clean.append(c)
                self.i += 1
        return _Word(''.join(clean), s[start:self.i], start)

    def skip_conditional(self):
        """`[[` の後ろを `]]` まで読み捨てる。中の (・)・<・>・&&・|| は演算子でなく、=~ の正規表現は代入でない。
        語の中の $(…)・${…}・算術は read_word が読む（`[[` の中の NAME=( は配列の代入として読まない）。
        語の先頭の # は、コメントかを決めずに読めない形に挙げる（=~ の正規表現の括弧の中ではコメントでない）。
        改行では保留中のヒアドキュメントの本文を読む（bash と同じ）。=~ の右辺は括弧の深さを数え、括弧の中の改行は
        読めない形に挙げ（bash はそこでヒアドキュメントを読まない）、括弧の中の ]] では閉じない。"""
        s = self.s
        regex = False  # =~ の右辺を読んでいるか
        depth = 0  # その中の ( の深さ
        while self.i < len(s):
            c = s[self.i]
            if c in ' \t':
                self.i += 1
            elif c == '\n':
                if depth:
                    self.unread.append(self.i)
                self.i += 1
                self.skip_heredocs()
            elif c == '#':
                self.unread.append(self.i)
                start = self.i
                self.read_word(array=False)
                if self.i == start:
                    self.i += 1
            elif s.startswith('\\\n', self.i):
                self.i += 2
            elif not depth and s.startswith(']]', self.i) and (self.i + 2 == len(s) or s[self.i + 2] in ' \t\n;&|)<>'):
                self.i += 2
                return
            elif c in '()<>&|;':
                if regex and c == '(':
                    depth += 1
                elif depth and c == ')':
                    depth -= 1
                elif not depth and s.startswith(('&&', '||'), self.i):
                    regex = False
                self.i += 1
            else:
                start = self.i
                word = self.read_word(array=False)
                if word.raw == '=~':
                    regex, depth = True, 0
                if self.i == start:
                    self.i += 1

    def single_quote(self):
        end = self.s.find("'", self.i + 1)
        self.i = len(self.s) if end < 0 else end + 1

    def ansi_quote(self):
        s = self.s
        self.i += 2
        while self.i < len(s) and s[self.i] != "'":
            self.i += 2 if s[self.i] == '\\' else 1
        self.i += 1

    def double_quote(self):
        self.i += 1
        self.expansions(close='"')

    def expansions(self, close=None):
        """"…" の中や、区切りを引用していないヒアドキュメントの本文を、close の字（None なら終わり）まで読む。
        \\ は次の字を消し、$…・`…` だけを読む。"""
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c == '\\':
                self.i += 2
            elif c == close:
                self.i += 1
                return
            elif c in '$`':
                if not self.dollar(in_dquote=True):
                    self.i += 1
            else:
                self.i += 1

    def dollar(self, in_dquote):
        """self.i の `$…` か `` ` `` を読み、読んだら clean に入れる字面を返す（ただの $ なら None で、進めない）。"""
        s = self.s
        if s.startswith('$((', self.i):
            self.i += 3
            self.arith()
            return '$(())'
        if s.startswith('$[', self.i):
            # 古い算術の書き方（$[X=1]）。$((…)) と同じく中の代入が今のシェルに残る。
            self.i += 2
            self.arith(close=']')
            return '$[]'
        if s.startswith('$(', self.i):
            self.i += 2
            self.parse_list(until_close=True)
            return '$()'
        if s.startswith('${', self.i):
            self.i += 2
            self.param(in_dquote)
            return '${}'
        if s[self.i] == '`':
            start = self.i + 1
            self.i = start
            while self.i < len(s) and s[self.i] != '`':
                self.i += 2 if s[self.i] == '\\' else 1
            inner = _Parser(s[start:self.i])
            inner.parse_list()
            self.merge(inner, start)
            self.i += 1
            return '``'
        return None

    def param(self, in_dquote):
        """`${` の後ろ（self.i）から `}` までを読む。"""
        s = self.s
        start = self.i
        if s[start:start + 1] in (' ', '\t', '\n', '|'):
            self.funsubs.append(start - 2)
        while self.i < len(s):
            c = s[self.i]
            if c == '\\':
                self.i += 2
            elif c == '}':
                break
            elif c == '"':
                self.double_quote()
            elif s.startswith("$'", self.i):
                self.ansi_quote()
            elif c == "'" and not in_dquote:
                self.single_quote()
            elif c in '$`':
                if not self.dollar(in_dquote):
                    self.i += 1
            else:
                self.i += 1
        match = PARAM_ASSIGNMENT.match(s, start)
        if match and match.start() == start:
            self.extra.add(match.group(1))
        self.i += 1

    def arith(self, close='))'):
        """算術の本文を close（`))`、$[…] なら `]`）まで読む。"""
        s = self.s
        start = self.i
        depth = 0
        opening = '(' if close == '))' else '['
        while self.i < len(s):
            if s.startswith('${', self.i):
                self.i += 2
                self.param(in_dquote=True)
                continue
            c = s[self.i]
            if c == opening:
                depth += 1
            elif c == close[0]:
                if depth == 0 and s.startswith(close, self.i):
                    break
                depth -= 1
            self.i += 1
        body = s[start:self.i].replace('\\\n', '')  # bash は行の継続を消してから読む（`(( X \<改行>= 1 ))`）。
        self.i += len(close)
        self.extra.update(m.group(1) for m in ARITH_ASSIGNMENT.finditer(body))
        self.extra.update(m.group(1) or m.group(2) for m in ARITH_INCREMENT.finditer(body))

    # --- 単純コマンド -----------------------------------------------------

    def parse_list(self, until_close=False):
        words = []
        depth = 0
        cases = []  # case ごとに 'pattern' か 'body'

        def flush():
            if words:
                self.commands.append((words[0].pos, list(words)))
                words.clear()

        while (tok := self.next_token()) is not None:
            kind, value = tok
            if cases and cases[-1] == 'pattern':
                # case の腕のパターン（`)` まで）は読み捨てる。
                if kind == 'word' and value.raw == 'esac':
                    cases.pop()
                elif tok == ('op', ')'):
                    cases[-1] = 'body'
                continue
            if kind == 'word':
                if not words and value.raw in RESERVED_AT_START:
                    continue
                if not words and value.raw == '[[':
                    self.skip_conditional()
                    continue
                if not words and value.raw == 'esac' and cases:
                    cases.pop()
                    continue
                if len(words) == 2 and words[0].raw == 'case' and value.raw == 'in':
                    words.clear()
                    cases.append('pattern')
                    continue
                if len(words) == 2 and words[0].raw == 'for' and value.raw == 'do':
                    flush()
                    continue
                words.append(value)
            elif value in (';;', ';&', ';;&'):
                flush()
                if cases:
                    cases[-1] = 'pattern'
            elif value == '(':
                flush()
                depth += 1
            elif value == ')':
                flush()
                if depth:
                    depth -= 1
                elif until_close:
                    return
            else:
                flush()
        flush()


def _analyze(text):
    """本文を読み、(代入される名前, export する名前, 動的な代入先の行, 扱わない形の行, コマンドの前の代入の名前) を返す。"""
    parser = _Parser(text)
    parser.parse_list()
    parser.unread += [op_pos for *_, op_pos in parser.heredocs]  # テキストの終わりで保留のまま残ったヒアドキュメント
    assigned = set(parser.extra)
    exported = set()
    dynamic, unsupported = [], []
    prefixed = set()
    line_starts = [0] + [m.end() for m in re.finditer('\n', text)]
    lines = text.split('\n')

    def line_of(pos):
        return lines[bisect.bisect_right(line_starts, pos) - 1].strip()

    for pos, words in sorted(parser.commands, key=lambda item: item[0]):
        targets = []
        i = 0
        while i < len(words) and ASSIGNMENT_WORD.match(words[i].clean):
            i += 1
        if i == len(words):
            assigned.update(ASSIGNMENT_WORD.match(w.clean).group(1) for w in words)
            continue
        # 後ろにコマンドの語がある代入は、コマンドの前の代入（子に渡す値）なので数えない。
        prefixed.update(ASSIGNMENT_WORD.match(w.clean).group(1) for w in words[:i])
        words = words[i:]
        # コマンド名とオプションは、bash と同じく引用と \\ を外した字面（literal）で比べる（'-v'・"read" も読む）。
        while words and words[0].literal() in ('builtin', 'command', 'exec'):
            wrapper, words = words[0].literal(), words[1:]
            while words and words[0].literal().startswith('-'):
                if wrapper == 'command' and words[0].literal() in ('-v', '-V'):
                    words = []
                    break
                words = words[2:] if wrapper == 'exec' and words[0].literal() == '-a' else words[1:]
        if not words:
            continue
        if words[0].expands():
            # コマンド名が実行時に決まる（"$cmd"・$'printf'・$(…)）と、代入するコマンドかを読めない。
            unsupported.append(line_of(pos))
            continue
        name, args = words[0].literal(), words[1:]
        if name in UNSUPPORTED_COMMANDS or (name == 'wait' and any(
                a.literal().startswith('-') and 'p' in a.literal() for a in args)):
            unsupported.append(line_of(pos))
            continue
        if name in DECLARE_COMMANDS:
            into = exported if name == 'export' else assigned
            skip = False
            options = True
            for arg in args:
                lit = arg.literal()
                if options and not arg.expands() and lit.startswith(('-', '+')) and len(lit) > 1:
                    if lit == '--':
                        options = False
                    elif lit.startswith('-'):
                        letters = lit[1:]
                        skip |= any(ch in letters for ch in 'fFp') or (name == 'export' and 'n' in letters)
                        if 'x' in letters:
                            into = exported
                    continue
                options = False
                targets.append(arg)
            if skip:
                continue
            for arg in targets:
                if arg.dynamic():
                    dynamic.append(line_of(pos))
                else:
                    match = DECLARED_WORD.match(arg.literal())
                    if match:
                        into.add(match.group(1))
                    else:
                        # 名前として読めない代入先は、取り出しが扱わない形として挙げる（黙って落とさない）。
                        unsupported.append(line_of(pos))
            continue
        if name == 'read':
            targets = _option_targets(args, valued='adinNptu', target_option='a')
            if targets == []:
                assigned.add('REPLY')
        elif name in ('mapfile', 'readarray'):
            rest = _option_targets(args, valued='dnOsuCc', target_option=None)
            targets = None if rest is None else rest[:1]
            if targets == []:
                assigned.add('MAPFILE')
        elif name == 'printf' and args:
            first = args[0].literal()
            if args[0].expands():
                targets = None  # 最初の引数が "$o" だと、-v かどうかを読めない。
            elif first.startswith('-v') and len(first) > 2:
                targets = [_Word(first[2:], first[2:], args[0].pos)]  # printf -vNAME
            elif first == '-v' and len(args) >= 2:
                targets = [args[1]]
        elif words[0].raw == 'for' and args:
            targets = [args[0]]
        if targets is None:
            unsupported.append(line_of(pos))
            continue
        for arg in targets:
            if arg.dynamic():
                dynamic.append(line_of(pos))
            elif re.fullmatch(NAME, arg.literal()):
                assigned.add(arg.literal())
            else:
                unsupported.append(line_of(pos))
    unsupported.extend(line_of(pos) for pos in _in_word_continuations(text))
    # bash 5.3 の ${ コマンド; }・${| コマンド; } は今のシェルで走るので、中の代入が残る。取り出しは中を読まない。
    unsupported.extend(line_of(pos) for pos in parser.funsubs)
    unsupported.extend(line_of(pos) for pos in parser.unread)
    unsupported.extend(_unread_lines(text, parser.heredoc_bodies, parser.comments))
    return assigned, exported, dynamic, unsupported, prefixed


def _has_unread_heredoc(line):
    """論理行に、区切りの語を字句で確かめられないヒアドキュメントがあるか。"""
    for match in re.finditer(r'<<(?!<)-?', line):
        if line[match.start() - 1:match.start()] == '<':
            # ヒアストリングの <<< の後ろの 2 字。\<<< は \< と << に分かれるので挙げる。
            before = line[:match.start() - 1]
            if (len(before) - len(before.rstrip('\\'))) % 2:
                return True
            continue
        pos = match.end()
        while pos < len(line) and line[pos] in ' \t':
            pos += 1
        if not HEREDOC_WORD.match(line, pos):
            return True
    return False


def _closing_bracket(line, start):
    """line[start] の [ に対応する ] の位置（[ と ] だけを数える）。無ければ None。"""
    depth = 0
    for k in range(start + 1, len(line)):
        if line[k] == '[':
            depth += 1
        elif line[k] == ']':
            if depth == 0:
                return k
            depth -= 1
    return None


def _is_subscript_target(prefix):
    """[ の前の字面が、添字を取る語の終わり（名前・}・)・`・$1 など）か。間の引用の欠片は除いて見る。"""
    head = re.sub(QUOTE_PIECES + r'+\Z', '', prefix)
    return bool(re.search(r'(?<![A-Za-z0-9_])' + NAME + r'\Z', head) or head.endswith(('}', ')', '`'))
                or re.search(r'\$[0-9@*#?$!-]\Z', head))


def _has_unread_subscript(line):
    """論理行に、境界と中身を字句で確かめられない添字があるか（#296 の (c)。規則 A〜D）。"""
    depth = 0
    for i, c in enumerate(line):
        if c == '[':
            depth += 1
        elif c == ']':
            # 対応する [ の無い ]= は、行をまたいだ配列の要素の終わりになりうる（規則 D）。
            if depth == 0 and re.match(r'\+?=', line[i + 1:]):
                return True
            depth = max(depth - 1, 0)
        if c != '[':
            continue
        prefix = line[:i]
        close = _closing_bracket(line, i)
        simple = close is not None and SIMPLE_SUBSCRIPT.fullmatch(line, i + 1, close) is not None
        if _is_subscript_target(prefix):
            # 規則 A: 名前などの直後の添字。
            if not simple:
                return True
            continue
        if (not prefix or prefix[-1] in '( \t') and line[i + 1:i + 2] != '[':
            # 規則 B: 配列の書き方 […]=。境界が決まらなければ挙げる。
            if close is None:
                return True
            assigns = re.match(r'\+?=', line[close + 1:])
            if re.search(r'\]\+?=', line[i + 1:]) and not (simple and assigns):
                return True
        if prefix.endswith(("'", '"', '\\')):
            # 規則 D: 境に貼った引用の欠片。
            if close is None or re.match(QUOTE_PIECES + r'*\+?=', line[close + 1:]):
                return True
    # 規則 D の 2 つ目: ] の後に引用の欠片を貼った代入（a[0]'='1 など。= が引用の中に隠れて、代入と読めない）。
    if re.search(r'\]' + QUOTE_PIECES + r'+\+?=', line):
        return True
    # 規則 C: $'…' の中の \x・\u・\U・8 進数は、字面と違う字になる。閉じなければ論理行の残りを見る。
    for match in re.finditer(r"(?=\$')", line):
        quoted = ANSI_C_QUOTED.match(line, match.start())
        body = quoted.group(1) if quoted else line[match.start() + 2:]
        if re.search(r'\\[xuU0-7]', body):
            return True
    return False


def _unread_lines(text, heredoc_bodies, comments):
    """論理行の字面を見て、読めない形を含む行（最初の物理行）を本文の順に返す。

    飛ばすのは、区切りを引用したヒアドキュメントの本文と、取り出しがコメントとして読んだ # で始まる行だけ。
    行末の \\ が奇数個の行は次の行とつなぐ。ただし、コメントのある行と、次の行が飛ばす行のときはつながない。"""
    lines = text.split('\n')
    starts = [0] + [m.end() for m in re.finditer('\n', text)]
    positions = sorted(comments)
    comment_set = set(positions)

    def skipped(n):
        line, start = lines[n], starts[n]
        if any(quoted and begin <= start < end for begin, end, quoted in heredoc_bodies):
            return True
        stripped = line.lstrip(' \t')
        return stripped.startswith('#') and start + len(line) - len(stripped) in comment_set

    def has_comment(n):
        k = bisect.bisect_left(positions, starts[n])
        return k < len(positions) and positions[k] < starts[n] + len(lines[n])

    found = []
    n = 0
    while n < len(lines):
        if skipped(n):
            n += 1
            continue
        first, logical = n, lines[n]
        while ((len(lines[n]) - len(lines[n].rstrip('\\'))) % 2 and not has_comment(n)
               and n + 1 < len(lines) and not skipped(n + 1)):
            n += 1
            logical = logical[:-1] + lines[n]
        n += 1
        if _has_unread_heredoc(logical) or _has_unread_subscript(logical):
            found.append(lines[first].strip())
    return found


def _in_word_continuations(text):
    """語の中の行の継続（\\ の前が空白でない `\\<改行>`）の位置を返す。

    bash は単一引用・$'…'・コメントの外の `\\<改行>` を語に分ける前に消すので、`pr\\<改行>intf`・`"-\\<改行>v"`・
    `(( A\\<改行>=1 ))` は printf・-v・A= として読まれる。取り出しは語の中の継続を読まないので、扱わない形として挙げる
    （単一引用などの中かは区別しない。c3c の継続はどれも語の間）。\\ の連なりが偶数なら、\\ の字そのものの後ろの改行。"""
    for match in re.finditer(r'\\+\n', text):
        run = len(match.group()) - 1
        if run % 2 == 0:
            continue
        start = match.start()
        if run > 1 or (start > 0 and text[start - 1] not in ' \t\n'):
            yield start


def _option_targets(args, valued, target_option):
    """選択肢（値を取る文字は valued）を飛ばした残りの語と、target_option の値の語を返す。
    選択肢の位置の語が展開を含む（"$opts"・-r"$x"）と、どれが選択肢かを読めないので None を返す。"""
    targets = []
    i = 0
    while i < len(args):
        if args[i].expands():
            return None
        raw = args[i].literal()
        if raw == '--':
            i += 1
            break
        if not raw.startswith('-') or raw == '-':
            break
        for j, ch in enumerate(raw[1:], start=1):
            if ch in valued:
                if j + 1 < len(raw):
                    value = _Word(raw[j + 1:], raw[j + 1:], args[i].pos)
                else:
                    i += 1
                    value = args[i] if i < len(args) else None
                if ch == target_option and value is not None:
                    targets.append(value)
                break
        i += 1
    return targets + list(args[i:])


def assigned_names(text):
    return _analyze(text)[0]


def exported_names(text):
    return _analyze(text)[1]


def dynamic_targets(text):
    return _analyze(text)[2]


def unsupported_forms(text):
    return _analyze(text)[3]


def prefix_assignment_names(text):
    """コマンドの前の代入（`NAME=値 コマンド`）で子に渡す名前。"""
    return _analyze(text)[4]


def internal_names_list(text):
    """c3c の一覧の文（1 行目がちょうど `export -n \\`）の名前を、書かれた順に返す。"""
    lines = text.split('\n')
    starts = [i for i, line in enumerate(lines) if line.strip() == 'export -n \\']
    if len(starts) != 1:
        raise ValueError(f'`export -n \\` で始まる一覧の文が {len(starts)} 個あります（1 つのはず）')
    names = []
    i = starts[0] + 1
    while i < len(lines):
        line = lines[i].rstrip()
        continued = line.endswith('\\')
        names.extend(line.rstrip('\\').split())
        if not continued:
            break
        i += 1
    return names


class ShellNameExtractionTests(unittest.TestCase):
    def test_assigned_names(self):
        cases = [
            ('FOO=1', {'FOO'}),
            ('FOO=', {'FOO'}),
            ('FOO=1 BAR=2', {'FOO', 'BAR'}),
            ('LC_ALL=C sort file', set()),
            ('IFS= read -r x', {'x'}),
            ('CONTEXT="$x" C3C_DIR="$y" \\\n  podman compose up', set()),
            ("x=$(CDPATH='' cd -P -- \"$d\" && pwd -P)", {'x'}),
            ('y="$(z=1; echo "$z")"', {'y', 'z'}),
            ('local a b=1 c', {'a', 'b', 'c'}),
            ('local -a arr', {'arr'}),
            ('local -a p=() q=()', {'p', 'q'}),
            ('readonly R=1', {'R'}),
            ('declare -g G', {'G'}),
            ("IFS='|' read -r id v rest <<<\"$s\"", {'id', 'v', 'rest'}),
            ("read -r -d '' item", {'item'}),
            ('for f in a b; do :; done', {'f'}),
            ('for g; do :; done', {'g'}),
            ('for h do :; done', {'h'}),
            ("printf -v q '%q' \"$s\"", {'q'}),
            ('mapfile -t lines < f', {'lines'}),
            ('exec {fd}> "$f"', {'fd'}),
            ('exec {fd2}<"$f"', {'fd2'}),
            ('if t; then A=1; fi', {'A'}),
            ('[[ -n x ]] && B=1', {'B'}),
            ('arr+=(x)', {'arr'}),
            ('m[k]=v', {'m'}),
            ('case $a in\n  -b) C=1 ;;\n  -c) D=1; E=2 ;;\nesac', {'C', 'D', 'E'}),
            ("cat <<'EOF'\nZZ=1\nEOF", set()),
            ('cat <<-EOF\n\tZY=1\n\tEOF', set()),
            ("python3 -c '\nobj=1\n'", set()),
            ('# Y=1', set()),
            ('echo "W=1"', set()),
            ('echo X=1', set()),
            ('v=${w#*=}', {'v'}),
            ("nl=$'\\n'", {'nl'}),
            ('(( ++hops <= 40 ))', {'hops'}),
            ('(( z += 2 ))', {'z'}),
            ('x=$(( y + 1 ))', {'x'}),
            ('(( a == b ))', set()),
            ('echo $(( k = 3 ))', {'k'}),
            ('echo "${v:=1}"', {'v'}),
            (': ${w=2}', {'w'}),
            ('echo "${u:-3}"', set()),
            ('echo "${t#*=}"', set()),
            # 引用した代入先、配列の要素の算術とパラメータ展開（PR 前のレビューで Codex が挙げた形）。
            ("printf -v 'Q1' %s x", {'Q1'}),
            ('read -r "R1"', {'R1'}),
            ("local 'L1=1' \"L2\"", {'L1', 'L2'}),
            ('(( a1[0]++ ))', {'a1'}),
            ('(( ++a2[i] ))', {'a2'}),
            (': "${a3[0]:=x}"', {'a3'}),
            ('[[ review= =~ (review=) ]]', set()),
            ('[[ $a == b && $c ]] && Z=1', {'Z'}),
            ('if [[ ! "$x" =~ ^(a|b)$ || -n y ]]; then W2=1; fi', {'W2'}),
            # 引用したコマンド名・オプション（PR 後のレビューで Codex が挙げた形）。bash は引用を外して読む。
            ("printf '-v' RV %s x", {'RV'}),
            ('printf "-v" RV2 %s x', {'RV2'}),
            ("'local' LQ=1", {'LQ'}),
            ('"read" -r RQ', {'RQ'}),
            ("read '-a' RA", {'RA'}),
            ("read -r '-d' '' RD", {'RD'}),
            ('\\printf \\-v BQ %s z', {'BQ'}),
            ("'command' '-p' printf -v CP %s x", {'CP'}),
            ("declare '-g' DG=1", {'DG'}),
            # -v に値を付けた形（printf -vNAME）と、-- の後ろの -v（オプションでない）。
            ('printf -vPV %s x', {'PV'}),
            ('printf -- -v NV', set()),
            # 前が空白の行の継続（語の間）。bash は \<改行> を消して読むので、算術の中やヒアドキュメントの区切りでも
            # 同じ文として読む（確認限定巡 1 の I1 の残り）。コメントの中の \ は継続にならない。
            ('(( A2 \\\n= 2 ))', {'A2'}),
            ('(( ++ \\\nA4 ))', {'A4'}),
            ('cat << \\\nEOF\nH=1\nEOF\nE1=after', {'E1'}),
            ('cat <<"EO \\\nF"\nH=1\nEO F\nE2=after', {'E2'}),
            # 区切りの前の継続の後を字下げした形。bash は \<改行> と空白・タブを飛ばして EOF を区切りに読む
            # （確認限定巡 2 の I1 の残り 1）。
            ('cat << \\\n  EOF\nH=1\nEOF\nE3=after', {'E3'}),
            ('cat << \\\n\tEOF\nH=1\nEOF\nE4=after', {'E4'}),
            ('cat <<- \\\n\tEOF\nH=1\n\tEOF\nE5=after', {'E5'}),
            ('cat << \\\n \\\n EOF\nH=1\nEOF\nE6=after', {'E6'}),
            # 引用していない区切りの本文は "…" の中と同じく展開され、組み込みや関数に渡すと今のシェルに代入が残る
            # （確認限定巡 2 の I1 の残り 2）。取り出しはコマンドを区別せず、引用していない区切りの本文の $… を読む。
            # 区切りのどこかを引用した本文（'EOF'・\EOF・E"O"F）と、\$ は展開されない。
            (': <<EOF\n${B1:=v}\nEOF', {'B1'}),
            (': <<EOF\n$((B2=1))\nEOF', {'B2'}),
            ('f <<EOF\na ${B3=v} b\nEOF', {'B3'}),
            (': <<EOF\nit\'s "${B4:=v}"\nEOF', {'B4'}),
            (': << \\\nEOF\n${B5:=v}\nEOF', {'B5'}),
            (': <<-EOF\n\t${B6:=v}\n\tEOF', {'B6'}),
            (': <<A <<\'B\'\n${B7:=a}\nA\n${Q1:=b}\nB', {'B7'}),
            # B8 は $(…) の中なので bash には残らないが、$(…) の中の代入は多めに数える（y="$(z=1; …)" と同じ）。
            ('v=$(: <<EOF\n${B8:=a}\nEOF\n)', {'v', 'B8'}),
            (": <<'EOF'\n${Q2:=v}\nEOF", set()),
            (': <<\\EOF\n${Q3:=v}\nEOF', set()),
            (': <<E"O"F\n${Q4:=v}\nEOF', set()),
            (': <<EOF\n\\${Q5:=v} \\$((Q6=1))\nEOF', set()),
            # 区切りを引用していない本文では、行末の \ が次の行とつながってから区切りと比べられる（`foo \` の次の EOF は
            # 区切りでない。\ だけの行の次の EOF はつないでも EOF なので区切り）。引用した区切りと、\ の字そのもの（\\）は
            # つながない（確認限定巡 2 の後に見つけた形。2026-12-13 jj1xgo が今回一緒に直すと決めた）。
            (': <<EOF\nfoo \\\nEOF\nC9=1\nEOF\nC10=after', {'C10'}),
            (': <<EOF\n\\\nEOF\nC11=1', {'C11'}),
            (": <<'EOF'\nfoo \\\nEOF\nC12=1", {'C12'}),
            (': <<EOF\nfoo \\\\\nEOF\nC13=1', {'C13'}),
            (': <<-EOF\n\tfoo \\\n\tEOF\nC14=1\n\tEOF\nC15=after', {'C15'}),
            (': <<EOF\na \\\nb \\\nEOF\nC16=1\nEOF\nC17=after', {'C17'}),
            # 古い算術の書き方 $[…] も、中の代入が今のシェルに残る（確認限定巡 2 の後に見つけた形。2026-12-13 jj1xgo が
            # 今回一緒に直すと決めた）。
            ('echo $[D1=1]', {'D1'}),
            ('x=$[ D2 += 2 ]', {'x', 'D2'}),
            ('echo "$[D3++]"', {'D3'}),
            (': <<EOF\n$[D5=1]\nEOF', {'D5'}),
            ('echo $[ a == b ]', set()),
            ('# c \\\nC1=1', {'C1'}),
            (': <<-EOF\n\t\\\n\tEOF\nX6=a', {'X6'}),
            (': <<-EOF\n\\\n\t\tEOF\nX7=a', {'X7'}),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(assigned_names(text), expected)
                self.assertEqual(unsupported_forms(text), [])

    def test_exported_names(self):
        self.assertEqual(exported_names('export A B=1'), {'A', 'B'})
        self.assertEqual(exported_names('export -n C'), set())
        self.assertEqual(exported_names("'export' D=1; \"declare\" '-x' E=1"), {'D', 'E'})
        self.assertEqual(exported_names("export '-n' F"), set())

    def test_dynamic_targets(self):
        line = 'printf -v "$p" \'%s\' "$v"'
        self.assertEqual(dynamic_targets(line), [line])
        self.assertEqual(dynamic_targets('FOO=1'), [])

    def test_unsupported_forms(self):
        for line in ('let n=1', 'getopts ab opt', 'eval "$x"', 'source f', '. f', 'wait -p pid'):
            with self.subTest(line=line):
                self.assertEqual(unsupported_forms(line), [line])
        # 名前として読めない代入先（引用の中に $ を含むなど）も、取り出しが扱わない形として挙げる。
        for line in ('printf -v "p_$k" %s v', "read -r 'a b'"):
            with self.subTest(line=line):
                self.assertEqual(unsupported_forms(line), [line])
        # コマンド名や printf の最初の引数が展開だと、代入するかどうかを読めない（"$o" が -v のことがある）。
        for line in ('"$cmd" -v x', "$'printf' -v x %s y", 'printf "$o" RV %s x', '$(echo printf) -v x %s y',
                     "command \"$c\" printf -v x %s y"):
            with self.subTest(line=line):
                self.assertEqual(unsupported_forms(line), [line])
        # 語の中の行の継続（\ の前が空白でない）。bash は \<改行> を消してから語に分けるので、どれも代入される
        # （単一引用・$'…'・コメントの中は継続にならないが、区別せずに挙げる）。取り出しは語の中の継続を読まず、
        # 扱わない形として挙げる（確認限定巡 1 の I1 の残り。c3c の継続はどれも語の間）。
        for text in ('printf "-\\\nv" X1 %s child', 'printf -\\\nv X2 %s child', 'pr\\\nintf -v X3 %s child',
                     'printf -v X\\\n4 %s child', 'f\\\nor V in a; do :; done', ': "${P\\\n1:=v}"', '(( A1\\\n=1 ))',
                     '(( ++\\\nA3 ))', '$\\\n{P2:=v}', 'X5\\\n=1', "printf '-\\\nv' X6 %s y", 'echo a\\\\\\\nb'):
            with self.subTest(text=text):
                self.assertIn(text.split('\n')[0].strip(), unsupported_forms(text))
        # bash 5.3 の ${ コマンド; }・${| コマンド; }（今のシェルで走らせる置換）は、中の代入が今のシェルに残る。
        # 取り出しは中を読まないので、扱わない形として挙げる（${ の次が空白・タブ・改行・|）。
        for text in ('v=${ F1=1; echo x; }', 'echo "${ F2=1; }"', 'echo ${| F3=1; REPLY=y; }', 'w="${| F4=1; }"',
                     'v=${\tF5=1; }', 'w="${\nF6=1; }"', 'read -r "${ F7=1; echo x; }"', '(( z = ${ F8=1; echo 2; } ))',
                     'x=$(( ${| F9=1; REPLY=1; } ))'):
            with self.subTest(text=text):
                self.assertIn(text.split('\n')[0].strip(), unsupported_forms(text))
        # 引用していない区切りの本文の ${ コマンド; }・${| コマンド; } も、組み込みや関数に渡すと今のシェルで走る
        # （確認限定巡 2 の I1 の残り 2）。区切りを引用した本文は展開されないので挙げない。
        for text, line in ((': <<EOF\n${ F10=1; }\nEOF', '${ F10=1; }'),
                           ('while read -r l; do :; done <<EOF\nx ${| F11=1; }\nEOF', 'x ${| F11=1; }')):
            with self.subTest(text=text):
                self.assertIn(line, unsupported_forms(text))
        for text in (": <<'EOF'\n${ F12=1; }\nEOF", ': <<EOF\n\\${ F13=1; }\nEOF'):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), [])
        # \ の字そのもの（\ が 2 つ）の後ろの改行は継続でなく、前が空白の継続は語の間なので、どちらも挙げない。
        for text in ('echo a\\\\\nX7=1', 'echo \\\n  b'):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), [])
        for line in ('echo let', '# eval x', "jq 'select(.a)'", 'printf "%s" "$x"', 'echo "$x" -v y', 'exec'):
            with self.subTest(line=line):
                self.assertEqual(unsupported_forms(line), [])

    def test_internal_names_list(self):
        self.assertEqual(internal_names_list('export -n \\\n  A B \\\n  C\n'), ['A', 'B', 'C'])
        with self.assertRaises(ValueError):
            internal_names_list('FOO=1\n')
        with self.assertRaises(ValueError):
            internal_names_list('export -n \\\n  A\nexport -n \\\n  B\n')

    def test_is_parent_name(self):
        for name in ('LC_ALL', 'http_proxy', 'XDG_RUNTIME_DIR', 'COMPOSE_FILE', 'REGISTRY_AUTH_FILE', 'BUILDAH_FORMAT',
                     'STORAGE_DRIVER', 'GIT_DIR', 'GH_TOKEN', 'SSH_AUTH_SOCK', 'CODEX_HOME', 'CLAUDE_CODE_VERSION'):
            with self.subTest(name=name):
                self.assertTrue(is_parent_name(name))
        # COMPOSE_OVERRIDE_ARGS は接頭辞が COMPOSE_ だが c3c の内部の配列（compose はこの名前を読まない）。
        for name in ('name', 'BUILD', 'COMPOSE_OVERRIDE_ARGS'):
            with self.subTest(name=name):
                self.assertFalse(is_parent_name(name))

    def test_heredoc_tab_strip_after_joining(self):
        # bash は <<- の本文で、行末の \ でつないでから先頭のタブを除く（<タブ>E\<改行><タブ>OF は E<タブ>OF で区切りでない）。
        text = ': <<-EOF\n\tE\\\n\tOF\nX3=after\nEOF'
        self.assertEqual(assigned_names(text), set())
        self.assertIn('E\\', unsupported_forms(text))  # 語の中の継続としては今までどおり挙がる
        self.assertEqual(assigned_names(': <<EOF\n\tEOF\nX=1\nEOF'), set())

    def test_heredoc_delimiters_with_expansions_are_reported(self):
        # 区切りの語に $ か ` があるか、語の終わりが決まらないと、取り出しは区切りを正しく読めない（${P:-"E"} は字面のまま
        # 区切りになり本文は展開される。$'EOF' の区切りは EOF）。論理行の字面で探して挙げる（算術や $(…) の中も）。
        for text, line in ((': <<${P:-"E"}\n${ X1=1; } ${X2:=v}\n${P:-"E"}\nX3=after', ': <<${P:-"E"}'),
                           (": <<$'EOF'\n${Q1:=v}\nEOF\nX3=after", ": <<$'EOF'"),
                           (': <<-"$D"\n\tx\n\t$D', ': <<-"$D"'),
                           (": <<- $'EOF'\ntext\n$EOF\nX=1", ": <<- $'EOF'"),
                           (': <<`echo E`\nx\n`echo E`', ': <<`echo E`'),
                           ('cat <<$E >f\nx\n$E', 'cat <<$E >f'),
                           ("echo $(( $(cat <<$'EOF'\n1\nEOF\n) ))", "echo $(( $(cat <<$'EOF'"),
                           ('cat << \\\n$E\nx\n$E', 'cat << \\'),
                           (": <<'A '$'B'\nfoo\nA B\nY=1", ": <<'A '$'B'"),
                           (": <<=$'B'\nfoo\n=B\nY=1", ": <<=$'B'"),
                           (": <<A\\ $'B'\nfoo\nA B\nY=1", ": <<A\\ $'B'"),
                           (": <<'EO\nF'\nx", ": <<'EO"),
                           # 取り出しは引用符と \ をすべて消して区切りにするので、bash と読みが食い違う（後ろの X=1 を本文とみなす）。
                           (': <<\'A"B\'\nA"B\nX=1', ': <<\'A"B\''), (": <<\"a'b\"\na'b\nX=1", ": <<\"a'b\""),
                           (': <<A\\\\B\nA\\B\nX=1', ': <<A\\\\B'), (': <<\\\\\nbody\n\\\nX=1', ': <<\\\\'),
                           (': <<\\$E\n$E\nX=1', ': <<\\$E'), (": <<-'\tE'\n\tE\nX=1", ": <<-'\tE'"),
                           # 語の途中の <( は語の終わりでない。\< の後ろの << はヒアドキュメント。
                           (': <<E<(printf F)\nbody\nE<(printf F)\nX=1', ': <<E<(printf F)'),
                           (": <<A<(true)$'B'\nA<(true)B\nX=1", ": <<A<(true)$'B'"), (": \\<<<$'E'\nE\nX=1", ": \\<<<$'E'"),
                           # 誤って挙がるが、止める側に倒す形（算術のシフト）。
                           ('(( x <<=$y ))', '(( x <<=$y ))'),
                           ('echo $(( 1 << $n ))', 'echo $(( 1 << $n ))')):
            with self.subTest(text=text):
                self.assertIn(line, unsupported_forms(text))

    def test_heredoc_delimiters_not_reported(self):
        for text in ('cat <<<"$x"', "cat <<< $'a'", 'cat <<EOF\n$x\nEOF', "cat <<'EOF'\n$x\nEOF", 'cat <<-EOF\n\t$x\n\tEOF',
                     '(( x <<= 2 ))', '(( x <<= $y ))', '# cat <<$E', 'f() {\n  # cat <<$E\n  :\n}', 'cat <<"E F"\nx\nE F',
                     # コメントの中の \ ではつながず、飛ばす行（引用した本文・コメントの行）にもつながない。
                     ": <<'EOF' # comment \\\ncat <<$E\nEOF", ': \\\n# cat <<$E',
                     'cat <<EOF>f\nx\nEOF', 'cat <<\\EOF\nx\nEOF', 'cat <<E"O"F\nx\nEOF'):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), [])

    def test_unread_lines_report_each_logical_line_once(self):
        # 1 つの論理行は最初の物理行で 1 回だけ。同じ字面の行が 2 か所にあれば 2 回。
        self.assertEqual(unsupported_forms('cat <<$A <<$B\nx\n$A\ny\n$B'), ['cat <<$A <<$B'])
        self.assertEqual(unsupported_forms('x=1 \\\n  cat <<$E\nb\n$E'), ['x=1 \\'])
        self.assertEqual(unsupported_forms('cat <<$E\n$E\ncat <<$E\n$E'), ['cat <<$E', 'cat <<$E'])

    def test_comment_line_does_not_join_continuation(self):
        # コメントのある行の末尾の \\ は次の行につながない（bash も継続にしない）。つなぐと次の行の区切りを見落とす。
        self.assertEqual(unsupported_forms('x=1 # c \\\ncat <<$E\nb\n$E'), ['cat <<$E'])

    def test_heredoc_op_inside_substitution_in_changed_body_is_reported(self):
        # <<- の本文（先頭のタブを除く）の中のバッククォートにあるヒアドキュメントは、内側を変わる前の本文で読むので、
        # 範囲が bash と違いうる。merge が内側の演算子の位置を足さないと、その行が挙がらず見落とす。
        self.assertEqual(unsupported_forms('cat <<-E\n\t`cat <<F\nx\nF\n`\nE'), ['`cat <<F'])

    def test_continued_closing_delimiter_line_is_not_nested(self):
        # 閉じる区切りの行を \ で継いでも、その行は本文の「変わった行」に数えない。数えると、本文の中の正当な
        # 入れ子のヒアドキュメントまで見落とし扱いで挙げる。挙げるのは継いだ行（E\）だけ。
        self.assertEqual(unsupported_forms('cat <<E\n`cat <<F\nF\n`\nE\\\n\nx=1'), ['E\\'])

    def test_complex_subscripts_are_reported(self):
        # 添字は算術として計算され、中で代入しうる（連想配列ではしない）。添字の終わりも字句からは決められない（空白・<<・
        # 展開の中の ]・$'\x3d'）。止める側に倒し、許可した単純な形でない添字をすべて挙げる（2026-12-17 jj1xgo 決定）。
        for text in (': ${a[X=0]:=v}', 'echo $((a[X=0]=1))', '(( a[X=0]=1 ))', 'echo $[a[X=0]=1]', 'echo $[ a1[D4=0] ]',
                     'a[X=0]=v', 'echo ${a[X=0]}', 'echo "${a[X=0]}"', 'echo ${#a[X=0]}', 'local a[X=0]=1',
                     "local 'a[X=0]=1'", 'read a[X=0]', 'printf -v a[X=0] %s v', '[[ -v a[X=0] ]]', '[[ -v "a[X=0]" ]]',
                     'unset "a[X=0]"', "test -v 'a[X=0]'", "unset $'a[X\\x3d0]'", 'b=([X=0]=v)', 'a+=([i++]=v)',
                     'x=${a[i++]}', '(( a[i++] ))', '(( a[--i] ))', 'a[X = 0]=v', 'a[X<<=1]=v', 'a[X&=1]=v',
                     'b=([X = 0]=v)', 'b=([ X=0 ]=v)', 'a[X=!i]=v', 'echo ${a[X=!i]}', '(( a[X!=i] ))',
                     ': "${a[${y:-]}+(X=0)]}"', "(( a[$(printf 0 ']')+(X=0)] ))", '(( a[b[0]+(X=1)] ))',
                     '(( a[b[0],X=1] ))', 'echo $a[X=0]', 'unset $x[X=0]', 'test -v ${a}[X=0]', 'echo a$(printf 0)[X=0]',
                     'x=$(f a[X=0])', 'a["X=0"]=v', ': ${a["X=0"]}', 'a["i++"]=v', 'a=(["X=0"]=v)', "unset a['X=0']",
                     'y=0; b=([${y:-]}+(X=0)]=v)', "a=([$(printf 0 ']')+(X=0)]=v)", 'unset `printf a`[X=0]',
                     'unset "$1[X=0]"', "unset $'a\\x5bX=0]'", "unset a'[X=0]'", 'unset "a"[X=0]', 'unset a\\[X=0\\]',
                     "unset 'a'[X=0]", 'unset a"["X=0]', "unset a$'[X=1]'", "unset a$''[X=1]", 'local a$"[X=0]"=1',
                     "[[ -v a$'[X=1]' ]]", "declare -a 'b=(''[X=1]=v)'", "declare -a 'b=([X=1]''=v)'", "b=(\\[X=1]=v)",
                     ": 'x$'; unset $'a\\x5bX=1]'",
                     # 誤って挙がるが、止める側に倒す形（どれも bash は代入しない）。
                     "awk '{ a[i++] }'", 'echo "a[X=0]"', 'echo ${x:-a[X=0]}', 'x=1 # a[X=0]', "[[ $s =~ x[a-z] ]]",
                     '[ -n "$x" ] && a[0]=1', "b=(''[X=1]=v)"):
            with self.subTest(text=text):
                self.assertIn(text, unsupported_forms(text))
        for text, line in (('a[X<<=1]=v\nY=2', 'a[X<<=1]=v'), (': ${a[\nX=0]}', ': ${a['),
                           ('echo ${a[$(echo 0 # ]\n)+ (X=0)]}', 'echo ${a[$(echo 0 # ]'),
                           (': <<EOF\n${a[X=0]}\nEOF', '${a[X=0]}'), ('a=(\n[X=0]=v\n)', '[X=0]=v'),
                           ('a=([X=0\n]=v)', 'a=([X=0'), (': <<EOF\n# ${a[X=0]}\nEOF', '# ${a[X=0]}'),
                           (': <<EOF\n  # ${a[X=0]}\nEOF', '# ${a[X=0]}'),
                           # コメントとして読まれない # の行（${…} の中、複数行の "…" の中）は読む。
                           (': ${v:-\n# ${a[X=1]}\n}', '# ${a[X=1]}'), (': ${x:-\n#${a[X=0]}\n}', '#${a[X=0]}'),
                           ('echo "x\n# ${a[X=0]}\n"', '# ${a[X=0]}'),
                           # 内側の ] や、コメントの中の ] で閉じて見える配列の要素と、行をまたぐ $'…'。
                           ('c=([b[0]+(X=7)\n]=v)', 'c=([b[0]+(X=7)'), ('b=([0$( : # ]\n)+(X=1)]=v)', ')+(X=1)]=v)'),
                           ("unset $'a\\x5bX=\n7]'", "unset $'a\\x5bX=")):
            with self.subTest(text=text):
                self.assertIn(line, unsupported_forms(text))
        self.assertEqual(unsupported_forms('a[i++]=1; b[j++]=2'), ['a[i++]=1; b[j++]=2'])
        self.assertEqual(assigned_names('echo $[ a1[D4=0] ]'), {'D4'})

    def test_simple_subscripts_not_reported(self):
        for text in ('a[i]=1', 'm[k]=v', 'a[-1]=v', 'echo ${a[0]} ${a[@]} ${#a[*]} ${a[-1]} ${a[$i]} ${a[${i}]} ${!t[@]}',
                     'arr=([0]=a [1]=b)', 'arr+=([k]=v)', 'b=([X=0])', 'b=("[X=0]")', 'arr=(a b)', '(( a[0] == 1 ))',
                     '(( a[i] <= 2 ))', '(( a1[0]++ ))', '# a[i++]', '  # ${a[X=0]}', '# c \\\na[i]=1', '[ "$a" = b ]',
                     '[[ -n x ]] && a[0]=1', '[[ $x =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]', "grep -E '^C=1[[:space:]]*$'",
                     "grep 'x$' f", "jq '.[] | to_entries[]'", "python3 -c 'print(d[\"hash\"], sys.argv[1:4])'",
                     "x=${v//[^a-z]/}", 'echo $[D5=1]', "printf '... [y/N] '", 'echo "[INFO] x"', "nl=$'\\n' tab=$'\\t'",
                     "cat <<'PY'\nre.fullmatch(r'[0-9a-f]{64}', d['h'])\nx[i+1]\nPY", ": <<'EOF'\na[i++]\nEOF",
                     'cat <<\\EOF\n${a[X=0]}\nEOF', ": <<OUT\n$(: <<'IN'\na[i++]\nIN\n)\nOUT", 'f() {\n  # ${a[X=0]}\n  :\n}',
                     'x=$(\n  # a[i++]\n  :)', 'echo "[OK] x"', "tr '[:upper:]' '[:lower:]'",
                     ': <<OUT\n$(\n  # a[i++]\n  :\n)\nOUT', ": <<'EOF' # comment \\\na[i++]\nEOF", ': \\\n# a[i++]'):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), [])

    def test_conditional_hash_and_pending_heredocs(self):
        # [[ の中の語の先頭の # は、コメントかを決めずに挙げる（=~ の正規表現の括弧の中ではコメントでない。2026-12-17 jj1xgo 決定）。
        self.assertEqual(unsupported_forms('[[ -n x\n # c\n]]'), ['# c'])
        self.assertIn("# Example: $(cat <<'EOF')",
                      unsupported_forms("a=(0 0)\n[[ -n text\n   # Example: $(cat <<'EOF')\n]]\nunset \"a[X=1]\""))
        for text in ('[[ "a#" =~ (a|#) ]] && Y=1', '[[ "a#b" =~ a(#)b ]] && Y=1'):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), [text])
        # [[ の中の改行で、保留中のヒアドキュメントの本文を読む（bash 5.3.15 はどちらも X=1。2 つ目は command substitution の
        # 閉じないヒアドキュメントの警告を出す）。]] の直後のリダイレクトでも [[ を閉じ、=~ の右辺の括弧の中の ]] では閉じない
        # （bash 5.3.15 はどちらも X=1）。
        for text in ("a=(0 0)\n: <<'EOF' && [[ -n x\nbody\nEOF\n]]\nunset \"a[X=1]\"",
                     "a=(0 0)\n[[ -n $(cat <<'EOF') &&\nbody\nEOF\n-n y ]]\nunset \"a[X=1]\"",
                     "a=(0 0)\n[[ x ]]>/dev/null\n: <<'OUT'\n$(cat <<'EOF')\nOUT\nunset \"a[X=1]\"\n: <<'EOF'\nfoo\nEOF",
                     "a=(0 0)\n[[ x =~ (]]|<<'true') ]]\nunset \"a[X=1]\"\ntrue"):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), ['unset "a[X=1]"'])
        # =~ の右辺の括弧の中の改行は挙げる（bash はそこで保留中のヒアドキュメントを読まない。bash 5.3.15 は X=1）。
        self.assertIn(": <<'EOF' && [[ x =~ (x|foo",
                      unsupported_forms("a=(0 0)\n: <<'EOF' && [[ x =~ (x|foo\n${a[X=1]}\nbar) ]]\nbody\nEOF"))
        # [[ の中では NAME=( を配列の代入として読まない（読むと中の # をコメントとして飛ばす）。
        self.assertEqual(unsupported_forms('[[ "a=#" =~ a=(#) ]] && Y=1'), ['[[ "a=#" =~ a=(#) ]] && Y=1'])
        # 語の先頭でない #、]] の後ろのコメント、深さ 0 の && の後ろの組み分けの括弧、=~ の右辺の 1 行で閉じる括弧、
        # ]] の直後のリダイレクトは挙げない。
        for text in ('[[ $# -gt 0 && ${#a[@]} -gt 0 && x == a#b && ${x#y} ]]\nY=1', '[[ -n x ]] # c\nY=1',
                     '[[ $x =~ a && ( -n x\n) ]] && Y=1', '[[ $x =~ ^(a|b)$ || ( -n y ) ]] && Y=1',
                     '[[ "a" =~ a=(x|y) ]] && Y=1', '[[ -n x ]]>/dev/null\nY=1'):
            with self.subTest(text=text):
                self.assertEqual(unsupported_forms(text), [])
                self.assertEqual(assigned_names(text), {'Y'})
        # 本文の中の $(…) などを読む内側のパーサが挙げる形も、外へ伝える（bash 5.3.15 は X=7）。
        self.assertIn("# $(cat <<'EOF')",
                      unsupported_forms("a=(0 0)\n: <<OUT\n$([[ -n x\n# $(cat <<'EOF')\n]])\n${a[X=7]}\nOUT"))

    def test_nested_heredocs_in_changed_bodies_are_reported(self):
        # 区切りを引用していない本文で bash がタブを除くか継続をつなぐと、内側の区切りの読みが変わる（Astra I1。
        # 2026-12-17 jj1xgo 決定: その本文の中の入れ子のヒアドキュメントを挙げる）。bash 5.3.15 は 1 つ目と 2 つ目で X=7。
        self.assertIn(": <<'IN'", unsupported_forms(": <<-OUT\n\t$(\n\t: <<'IN'\n\tIN\n\t)\n\t${a[X=7]}\nOUT"))
        self.assertEqual(unsupported_forms(": <<-OUT\n\t$(\n\t: <<'IN'\n\tIN\n\t)\n\t${a[X=7]}\nIN\nOUT"), [": <<'IN'"])
        self.assertIn(": <<'IN'", unsupported_forms(": <<OUT\n$(\n: <<'IN'\ntext \\\nIN\n${a[X=7]}\nIN\n)\nOUT"))
        # 継続で内側のコメントの範囲も変わる（Astra の計画レビュー I1。bash 5.3.15 は X=7）。内側のコメントも挙げる。
        self.assertEqual(unsupported_forms(": <<OUT\n$(\n# n \\\n(\n)\n# ${a[X=7]}\nOUT"), ['# n \\', '# ${a[X=7]}'])
        # 本文が変わらなければ挙げない（閉じる区切りの行のタブは数えない）。
        self.assertEqual(unsupported_forms(": <<-OUT\n$(: <<'IN'\nx\nIN\n)\n\tOUT"), [])
        self.assertEqual(unsupported_forms(": <<OUT\n$(\n# c\n)\nOUT"), [])

    def test_unterminated_heredocs_are_reported(self):
        # 網: 区切りの行が見つからないまま終わったヒアドキュメントは挙げる（読み違いで本文の範囲がずれた形を拾う）。
        # テキストの終わりで保留のまま残ったもの（改行で終わらない）も挙げる（Sol・Astra の計画レビュー）。
        for text, line in (("cat <<'EOF'\nx", "cat <<'EOF'"), ('cat <<EOF\nx', 'cat <<EOF'), (": <<'EOF'", ": <<'EOF'"),
                           ("cat <<'EOF' <<'END'", "cat <<'EOF' <<'END'")):
            with self.subTest(text=text):
                self.assertIn(line, unsupported_forms(text))
        self.assertEqual(unsupported_forms("cat <<'EOF'\nEOF"), [])
        # 内側のパーサ（本文の中の $(…) など）で保留のまま残ったものも挙げる（bash 5.3.15 は閉じないヒアドキュメントの警告を出す）。
        self.assertIn("$(cat <<'IN')", unsupported_forms(": <<EOF\n$(cat <<'IN')\nEOF"))
        # Sol M2: bash は単一引用の中の \<改行> を消さない（区切りは見つからず、後ろは本文）。取り出しは E OF の行で閉じる。
        self.assertIn(": <<'E \\", unsupported_forms(": <<'E \\\nOF'\nE OF\nY=1"))


class C3cInternalNamesTests(unittest.TestCase):
    """c3c の冒頭の一覧（export -n \\ の文）が、c3c が代入していて export していない名前と一致する（#292）。"""

    @classmethod
    def setUpClass(cls):
        cls.text = (REPO / 'c3c').read_text()
        cls.assigned = assigned_names(cls.text)
        cls.exported = exported_names(cls.text)

    def test_internal_names_list_matches_assignments(self):
        expected = {n for n in self.assigned - self.exported if not is_parent_name(n)}
        listed = set(internal_names_list(self.text))
        self.assertEqual((sorted(expected - listed), sorted(listed - expected)), ([], []),
                         '(一覧に足りない名前, 一覧の余分な名前)。c3c に変数を足したら冒頭の export -n の一覧にも足す')

    def test_no_parent_name_is_assigned_unexported(self):
        # PATH・IFS・LC_ALL などを c3c が単独で代入して export しないなら、一覧に入れるか（子に渡らなくなる）を決め直す。
        self.assertEqual({n for n in self.assigned - self.exported if is_parent_name(n)}, set())

    def test_internal_names_list_has_no_duplicates(self):
        listed = internal_names_list(self.text)
        self.assertEqual(sorted({n for n in listed if listed.count(n) > 1}), [])

    def test_list_excludes_parent_names(self):
        # 利用者の環境（PATH・LC_ALL・proxy など）と .c3c/env の許可リストの名前は、一覧に入れると子に渡らなくなる。
        block = re.search(r'^ENV_FILE_ALLOWED_KEYS=\(\n(.*?)^\)', self.text, re.M | re.S)
        self.assertIsNotNone(block)
        allowed = set(block.group(1).split())
        self.assertIn('TZ', allowed)
        listed = internal_names_list(self.text)
        self.assertEqual([n for n in listed if is_parent_name(n) or n in allowed], [])

    def test_compose_names_in_list_are_passed_by_prefix(self):
        # compose が読む名前のうち一覧にあるもの（ASSET_HASH・BASE_IMAGE）は、export を外しても、コマンドの前の代入で
        # compose に届く。ここで見るのは、c3c のどこかにその名前の前の代入があることだけで、compose のどの呼び出しに
        # 付いているかは見ない（build・検査用・本起動の呼び出しに届くことは、test_c3c_launch.py の
        # test_parent_exports_of_internal_names_do_not_reach_children が偽の podman で確かめる）。
        compose_names = set()
        for path in REPO.glob('compose*.yml'):
            compose_names |= set(re.findall(r'\$\{(' + NAME + r')', path.read_text()))
        listed = compose_names & set(internal_names_list(self.text))
        self.assertEqual(sorted(listed - prefix_assignment_names(self.text)), [])

    def test_dynamic_targets_are_known(self):
        # 代入先が $ で始まる形は、取り出しが名前を読めない。今あるのは次の 3 つだけ（本文に出てくる順）。
        # - export "$_lef_line": .c3c/env の許可リストのキーを export する（子に渡す名前なので一覧に入れない）。
        # - printf -v "$1": expand_home_prefix() に渡す名前。export する CODEX_DIR と、一覧にある host_codex_home・base・
        #   other・agents_path・value・path だけなので、一覧に足す名前は無い。
        # - printf -v "$p": p は local の base・home（一覧に入る）。
        # 新しい動的な代入先を足したら、ここで落ちる。一覧に入れるかを人が決めて、ここを直す。
        self.assertEqual(dynamic_targets(self.text), [
            'export "$_lef_line"', 'printf -v "$1" \'%s\' "$HOME/${!1:2}"', 'printf -v "$p" \'%s\' "$v"'])

    def test_no_unsupported_forms(self):
        # 挙げる形はファイル冒頭の説明を見る。
        # c3c に足したら、取り出しを広げるか、一覧に手で足すかを人が決める。
        self.assertEqual(unsupported_forms(self.text), [])


if __name__ == '__main__':
    unittest.main()
