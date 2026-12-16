"""求值：把语句跑在 K 线上，得到输出线和信号。"""
import numpy as np

from .funcs import BOOL_FUNCS, FUNCS, NAN, arr, truthy
from .lexer import FormulaError, UnsupportedError
from .parser import DRAW_FUNCS, Assign, Bin, Call, Draw, Num, Ref, Str, Un, Var

# 公式里直接可以用的数据名（不分大小写）→ Bars 上的字段
DATA = {
    "c": "close", "close": "close", "o": "open", "open": "open", "h": "high", "high": "high",
    "l": "low", "low": "low", "v": "volume", "vol": "volume", "volume": "volume",
    "amount": "amount", "amo": "amount", "capital": "capital",
    "hsl": "turnover", "lb": "volume_ratio", "量比": "volume_ratio",       # 换手率（%）、量比：只有记过账的日子和今天有
    "indexc": "index.close", "indexo": "index.open", "indexh": "index.high",
    "indexl": "index.low", "indexv": "index.volume", "indexa": "index.amount",
}


def _col(v):
    return None if v is None else np.asarray(v, float)


class Bars:
    """解释器的输入：一串 K 线。open / high / low / close / volume 必须有，其余可以没有。
    amount / turnover / volume_ratio 是逐根的成交额、换手率（%）、量比：只有记过账的日子和今天有，别的日子是无效值。"""
    def __init__(self, date, open_, high, low, close, volume, amount=None, index=None, capital=None,
                 turnover=None, volume_ratio=None):
        self.date, self.n = list(date), len(close)
        self.open, self.high, self.low, self.close, self.volume = (
            _col(open_), _col(high), _col(low), _col(close), _col(volume))
        self.amount, self.capital = _col(amount), (None if capital is None else float(capital))
        self.turnover, self.volume_ratio = _col(turnover), _col(volume_ratio)
        self.index = index                    # 对应大盘的 Bars；INDEXC 这些取它

    @classmethod
    def from_rows(cls, rows, index_rows=None, extra=None):
        """extra 是 {"amount" | "turnover" | "volume_ratio": {日期: 值}}：按日期对到每根 K 线上，没有的那根是无效值。"""
        dates = [b.date for b in rows]
        col = lambda k: np.array([getattr(b, k) for b in rows], float)
        index = cls._aligned(index_rows, dates) if index_rows else None
        pick = lambda name: np.array([(extra or {}).get(name, {}).get(d, NAN) for d in dates], float)
        return cls(dates, col("open"), col("high"), col("low"), col("close"), col("volume"), index=index,
                   amount=pick("amount") if extra else None, turnover=pick("turnover") if extra else None,
                   volume_ratio=pick("volume_ratio") if extra else None)

    @classmethod
    def _aligned(cls, rows, dates):
        """把"对应大盘"的 K 线对齐到这只标的的交易日上；大盘缺的那一天记为无效值。

        后复权数据的历史往往比指数短，两边根数不一样，不按日期对齐的话一相减就报错。
        """
        pos = {b.date: i for i, b in enumerate(rows)}
        pick = lambda k: np.array([getattr(rows[pos[d]], k) if d in pos else NAN for d in dates], float)
        return cls(dates, pick("open"), pick("high"), pick("low"), pick("close"), pick("volume"))


class Result:
    def __init__(self, n):
        self.n = n
        self.outputs = {}          # 名称保持公式里的写法
        self.signals = {}          # 名称 → bool 数组
        self.warnings = []
        self.value = None          # 整段公式只是一个表达式时（规则），它的结果

    def get(self, name):
        """按名称取信号或输出，不分大小写；没有就返回 None。

        同名的信号优先于输出线：「买入股票:STICKLINE(…)」那条输出线本身没有数值，
        而 "大盘资金进场.买入股票" 想要的是 DRAWTEXT 的那个信号。
        """
        for table in (self.signals, self.outputs):
            for key, value in table.items():
                if key.lower() == name.lower():
                    return value
        return None

    def last_signal(self, lookback=10):
        """最近 lookback 根 K 线里最后一次出现的信号：(下标, 名称)；没有返回 None。"""
        best = None
        for name, hit in self.signals.items():
            start = max(0, len(hit) - lookback)
            idx = np.flatnonzero(hit[start:])
            if len(idx) and (best is None or start + idx[-1] > best[0]):
                best = (start + int(idx[-1]), name)
        return best


def is_bool(node, bool_vars):
    """这个表达式的结果是不是"成立 / 不成立"。"""
    if isinstance(node, Bin):
        return node.op in ("AND", "OR", "==", "!=", "<", ">", "<=", ">=")
    if isinstance(node, Un):
        return node.op == "NOT"
    if isinstance(node, Ref):
        return True
    if isinstance(node, Var):
        return node.name.lower() in bool_vars
    if isinstance(node, Call):
        return node.name.upper() in BOOL_FUNCS
    return False


def _only_0_1(value):
    valid = value[~np.isnan(value)]
    return bool(np.all((valid == 0) | (valid == 1)))


class Context:
    def __init__(self, bars, resolver=None):
        self.bars, self.n, self.resolver = bars, bars.n, resolver
        self.vars = {}            # 小写名 → 值（中间变量和输出线）
        self.bool_vars = set()    # 结果是"成立 / 不成立"的变量
        self.icons = 0
        self.result = Result(bars.n)
        self._data = {}

    def data(self, key, label=None):
        if key not in self._data:
            target, _, name = key.rpartition(".")
            col = getattr(self.bars.index if target == "index" else self.bars, name, None)
            if col is None:
                col = np.full(self.n, NAN)
                self.result.warnings.append("公式用到了 %s，但没有这项数据，相关的输出是空的" % (label or key).upper())
            self._data[key] = col
        return self._data[key]

    def run(self, stmts):
        for st in stmts:
            if isinstance(st, Assign):
                value = self.ev(st.expr)
                key = st.name.lower()
                self.vars[key] = value
                flag = is_bool(st.expr, self.bool_vars) and _only_0_1(value)
                if flag:
                    self.bool_vars.add(key)
                if st.output:
                    self.result.outputs[st.name] = value
                    if flag:
                        self.add_signal(st.name, truthy(value))
            elif isinstance(st, Draw):
                self.draw(st)
            else:
                self.result.value = self.ev(st)      # 规则就是一个单独的表达式
        return self.result

    def add_signal(self, name, hit):
        if name:
            known = self.result.signals.get(name)
            self.result.signals[name] = hit if known is None else (known | hit)

    def draw(self, st):
        self.call_draw(st.name, [self.ev(a) for a in st.args])

    def call_draw(self, name, args):
        """绘图语句：DRAWTEXT / DRAWICON 的条件成为信号，其余只求值。返回值一律无效。"""
        name = name.upper()
        if name in ("DRAWTEXT", "SUPERDRAWTEXT") and len(args) >= 3 and isinstance(args[2], str):
            self.add_signal(args[2].strip(), truthy(arr(self, args[0])))
        elif name == "DRAWICON" and args:        # 图标没有文字，按出现顺序起名
            self.icons += 1
            self.add_signal("图标%d" % self.icons, truthy(arr(self, args[0])))
        return np.full(self.n, NAN)

    def ev(self, node):
        if isinstance(node, Num):
            return np.full(self.n, node.v)
        if isinstance(node, Str):
            return node.s
        if isinstance(node, Var):
            key = node.name.lower()
            if key in self.vars:
                return self.vars[key]
            if key in DATA:
                return self.data(DATA[key], node.name)
            if key in FUNCS:
                raise FormulaError("函数 %s 后面要加括号" % node.name.upper())
            raise FormulaError("未知的变量 %s" % node.name)
        if isinstance(node, Ref):
            if self.resolver is None:
                raise UnsupportedError("公式引用了别的指标 %s.%s，但这里没有指标库" % (node.indicator, node.output))
            value = self.resolver(node.indicator, node.output)
            return value if isinstance(value, np.ndarray) else np.full(self.n, float(value))
        if isinstance(node, Un):
            if node.op == "NOT":
                return (~truthy(arr(self, self.ev(node.operand)))).astype(float)
            value = arr(self, self.ev(node.operand))
            return -value if node.op == "-" else value
        if isinstance(node, Bin):
            return self.binary(node)
        if isinstance(node, Call):
            name = node.name.upper()
            if name in DRAW_FUNCS:               # "准备现金:STICKLINE(…)" 这种把绘图语句当输出线的写法
                return self.call_draw(name, [self.ev(a) for a in node.args])
            fn = FUNCS.get(name)
            if fn is None:
                raise UnsupportedError("不支持的函数 %s" % name)
            args = [self.ev(a) for a in node.args]
            try:
                return fn(self, *args)
            except TypeError:
                raise FormulaError("函数 %s 的参数个数不对" % name)
        raise FormulaError("无法计算的表达式")

    def binary(self, node):
        op = node.op
        if op in ("AND", "OR"):
            left, right = truthy(arr(self, self.ev(node.left))), truthy(arr(self, self.ev(node.right)))
            return ((left & right) if op == "AND" else (left | right)).astype(float)
        left, right = arr(self, self.ev(node.left)), arr(self, self.ev(node.right))
        if left.shape != right.shape:
            raise FormulaError("两条数据的长度不一样（%d 和 %d）" % (len(left), len(right)))
        if op == "/":
            out = np.full(self.n, NAN)
            np.divide(left, right, out=out, where=right != 0)
            return out
        with np.errstate(all="ignore"):
            if op == "+":
                return left + right
            if op == "-":
                return left - right
            if op == "*":
                return left * right
            hit = {"==": left == right, "!=": left != right, "<": left < right,
                   ">": left > right, "<=": left <= right, ">=": left >= right}[op]
        return (hit & ~(np.isnan(left) | np.isnan(right))).astype(float)


def run(stmts, bars, resolver=None):
    """在 K 线上跑一遍语句，返回 Result。resolver(指标名, 输出名) 用来引用别的指标。"""
    return Context(bars, resolver).run(stmts)
