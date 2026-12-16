"""同花顺 / 通达信公式解释器：把公式源码直接跑在 K 线上。

    program = compile("金叉:CROSS(MA(C,5),MA(C,10)),NODRAW;")
    result = program.run(Bars.from_rows(bars))
    result.signals        # {"金叉": bool 数组}
    result.outputs        # {"金叉": 同一条}

支持范围见 funcs.FUNCS；没实现的函数在运行时抛 UnsupportedError。
"""
import numpy as np

from .eval import Bars, Result, is_bool, run
from .funcs import FUNCS  # noqa: F401 - 方便外部查询支持哪些函数
from .lexer import FormulaError, UnsupportedError, tokenize
from .parser import Assign, Draw, Parser, Str

# 公式里大量拿无效值做比较，numpy 会一直告警；这里统一静音，无效值的语义在各处自己处理
np.seterr(all="ignore")

# 中文输入法下容易敲出全角标点，先换成半角
_FULLWIDTH = str.maketrans({ord(a): b for a, b in zip("：（）；，＝＜＞｛｝＋－＊／！＂＇", ":();,=<={}+-*/!\"'")})


def normalize(source):
    return source.translate(_FULLWIDTH).replace("\u3000", " ")


def compile(source):  # noqa: A001 - 公式圈里就叫"编译"
    """把公式源码编译成可运行的 Program；语法有错就抛 FormulaError。"""
    return Program(source)


class Program:
    def __init__(self, source):
        self.source = source
        self.stmts = Parser(tokenize(normalize(source))).parse()

    def run(self, bars, resolver=None):
        return run(self.stmts, bars, resolver)

    def output_names(self):
        return [st.name for st in self.stmts if isinstance(st, Assign) and st.output]

    def signal_names(self):
        """不跑数据也能看出来的信号：DRAWTEXT 的文字、图标、结果为真假的输出线。"""
        names, bool_vars, icons = [], set(), 0

        def add(name):
            if name and name not in names:
                names.append(name)

        for st in self.stmts:
            if isinstance(st, Draw):
                if st.name.upper() in ("DRAWTEXT", "SUPERDRAWTEXT") and len(st.args) >= 3 and isinstance(st.args[2], Str):
                    add(st.args[2].s.strip())
                elif st.name.upper() == "DRAWICON":
                    icons += 1
                    add("图标%d" % icons)
            elif isinstance(st, Assign) and is_bool(st.expr, bool_vars):
                if st.output:
                    add(st.name)
                else:
                    bool_vars.add(st.name.lower())
        return names


__all__ = ["Bars", "FormulaError", "FUNCS", "Program", "Result", "UnsupportedError", "compile", "normalize"]
