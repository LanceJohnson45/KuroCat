"""词法分析：把公式源码切成一个个 Token。"""
import re


class FormulaError(Exception):
    def __init__(self, message, pos=None):
        super().__init__(message)
        self.pos = pos


class UnsupportedError(FormulaError):
    """用到了没有实现的函数或数据。"""


class Token:
    __slots__ = ("kind", "value", "pos", "bol")

    def __init__(self, kind, value, pos, bol):
        self.kind, self.value, self.pos, self.bol = kind, value, pos, bol

    def __repr__(self):
        return "Token(%s, %r)" % (self.kind, self.value)


# 顺序不能变：注释、数字、字符串要先于普通符号被识别
_PATTERN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<comment>\{[^{}]*\}|//[^\n]*)
  | (?P<num>\d+\.\d*|\.\d+|\d+)
  | (?P<str>'[^'\n]*'|"[^"\n]*")
  | (?P<name>[^\W\d][\w]*)
  | (?P<op><>|<=|>=|!=|:=|&&|\|\||[-+*/(),:;=<>])
""", re.VERBOSE)


def tokenize(source):
    """返回 Token 列表。bol=True 表示这个 Token 在一行的开头，用来兼容漏写分号的公式。"""
    tokens, pos, bol = [], 0, True
    while pos < len(source):
        m = _PATTERN.match(source, pos)
        if not m:
            ch = source[pos]
            if ch == "{":
                raise FormulaError("注释缺少右花括号 }", pos)
            if ch in "'\"":
                raise FormulaError("字符串缺少结尾的引号", pos)
            raise FormulaError("无法识别的字符 %r" % ch, pos)
        kind = m.lastgroup
        if kind == "ws":
            bol = bol or "\n" in m.group()
        elif kind != "comment":
            tokens.append(Token(kind, m.group(), pos, bol))
            bol = False
        pos = m.end()
    return tokens
