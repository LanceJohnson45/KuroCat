"""语法分析：Token 流变成语句和表达式。"""
from .lexer import FormulaError

# 画在图上的语句。DRAWTEXT / DRAWICON 的条件会变成"信号"，其余只求值不产生输出
DRAW_FUNCS = {
    "DRAWTEXT", "SUPERDRAWTEXT", "DRAWICON", "DRAWNUMBER", "DRAWNUMBER_FIX", "DRAWTEXT_FIX",
    "STICKLINE", "DRAWLINE", "DRAWBAND", "DRAWGBK", "DRAWKLINE", "DRAWCOLORLINE", "PLOYLINE",
    "PARTLINE", "FILLRGN", "DRAWSL", "DRAWHLINE", "DRAWVLINE", "DRAWRECTREL", "DRAWTEXTABS",
    "DRAWTEXTREL", "DRAWBKBMP", "DRAWCHANNEL",
}


class Num:
    __slots__ = ("v",)

    def __init__(self, v):
        self.v = v


class Str:
    __slots__ = ("s",)

    def __init__(self, s):
        self.s = s


class Var:
    __slots__ = ("name",)

    def __init__(self, name):
        self.name = name


class Ref:
    """引用别的指标的输出："大盘资金进场.买入股票"。"""
    __slots__ = ("indicator", "output")

    def __init__(self, indicator, output):
        self.indicator, self.output = indicator, output


class Bin:
    __slots__ = ("op", "left", "right")

    def __init__(self, op, left, right):
        self.op, self.left, self.right = op, left, right


class Un:
    __slots__ = ("op", "operand")

    def __init__(self, op, operand):
        self.op, self.operand = op, operand


class Call:
    __slots__ = ("name", "args")

    def __init__(self, name, args):
        self.name, self.args = name, args


class Assign:
    """NAME:=expr 是中间变量，NAME:expr 是输出线。"""
    __slots__ = ("name", "expr", "output")

    def __init__(self, name, expr, output):
        self.name, self.expr, self.output = name, expr, output


class Draw:
    __slots__ = ("name", "args")

    def __init__(self, name, args):
        self.name, self.args = name, args


# 优先级从低到高；AND / OR 既是运算符也是关键字
_LEVELS = (("OR", "|", "||"), ("AND", "&", "&&"), ("=", "<>", "!=", "<", ">", "<=", ">="),
           ("+", "-"), ("*", "/"))


class Parser:
    def __init__(self, tokens):
        self.toks, self.i = tokens, 0

    def peek(self, k=0):
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else None

    def next(self):
        tok = self.peek()
        if tok is None:
            raise FormulaError("公式在这里意外结束")
        self.i += 1
        return tok

    def accept_op(self, *values):
        tok = self.peek()
        if tok and tok.kind == "op" and tok.value in values:
            self.i += 1
            return tok
        return None

    def accept_word(self, *words):
        tok = self.peek()
        if tok and tok.kind == "name" and tok.value.upper() in words:
            self.i += 1
            return tok
        return None

    def expect_op(self, value):
        tok = self.next()
        if tok.kind != "op" or tok.value != value:
            raise FormulaError("这里应该是一个 %s" % value, tok.pos)

    def parse(self):
        stmts = []
        while self.peek():
            stmts.append(self.statement())
        return stmts

    def statement(self):
        name, colon = self.peek(), self.peek(1)
        if name.kind == "name" and colon and colon.kind == "op" and colon.value in (":=", ":"):
            self.i += 2
            stmt = Assign(name.value, self.expr(), colon.value == ":")
        else:
            expr = self.expr()
            if isinstance(expr, Call) and expr.name.upper() in DRAW_FUNCS:
                stmt = Draw(expr.name, expr.args)
            else:
                stmt = expr
        while True:                                # 颜色、线型的修饰词：COLORRED、LINETHICK2 …
            if self.accept_op(","):
                tok = self.next()
                if tok.kind != "name":
                    raise FormulaError("逗号后面应该是指定颜色或线型的修饰词，比如 COLORRED", tok.pos)
            elif self.peek() and self.peek().kind == "name" and not self.peek().bol:
                self.i += 1                       # 不带逗号的写法：COLORRED LINETHICK2
            else:
                break
        # 正常以分号结束；漏写分号时，只要下一行开头就是新语句也认
        if not self.accept_op(";") and self.peek() and not self.peek().bol:
            raise FormulaError("这里缺少分号 ;", self.peek().pos)
        return stmt

    def expr(self):
        return self.binary(0)

    def binary(self, level):
        if level == len(_LEVELS):
            return self.unary()
        ops = _LEVELS[level]
        node = self.binary(level + 1)
        while True:
            tok = (self.accept_word(*[o for o in ops if o.isalpha()])
                   or self.accept_op(*[o for o in ops if not o.isalpha()]))
            if not tok:
                return node
            node = Bin(tok.value.upper(), node, self.binary(level + 1))

    def unary(self):
        tok = self.accept_op("-", "+") or self.accept_word("NOT")
        if tok:
            return Un(tok.value.upper(), self.unary())
        return self.primary()

    def primary(self):
        tok = self.next()
        if tok.kind == "num":
            return Num(float(tok.value))
        if tok.kind == "str":
            text = tok.value[1:-1]
            if "." in text:                        # "指标名.输出名"，可能还带着 #DAY 这类周期后缀
                indicator, _, output = text.rpartition(".")
                return Ref(indicator.strip(), output.split("#")[0].strip())
            return Str(text)
        if tok.kind == "op" and tok.value == "(":
            node = self.expr()
            self.expect_op(")")
            return node
        if tok.kind == "name":
            if self.accept_op("("):
                args = []
                if not self.accept_op(")"):
                    while True:
                        args.append(self.expr())
                        if self.accept_op(")"):
                            break
                        self.expect_op(",")
                return Call(tok.value, args)
            return Var(tok.value)
        raise FormulaError("这里不该出现 %s" % tok.value, tok.pos)
