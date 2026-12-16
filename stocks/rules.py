"""买卖信号规则。

每条规则是"一句表达式 + 一个方向 + 有效天数"。表达式用同花顺的语法，比如
    EXIST("量能.倍量",5) AND "大盘资金进场.买入股票"
点选界面只是帮忙把这句表达式拼出来；表达式里的 "指标名.信号名" 引用指标广场里的指标。

方向就是行情里的档。内置的是建议买入 / 准备入场 / 建议减仓三个，还能自己建（自定义名称和颜色，见 Directions）；
一只自选最近哪条规则成立过、还在有效期内，在行情里就标成那条规则的方向；哪条都没有就是"先观望"。
所以行情里的档全部来自「信号」页里看得见的规则。
"""
import re

import numpy as np

import formula_lang
import indicators
import periods
from formula_lang import FormulaError
from formula_lang.parser import Assign, Bin, Call, Draw, Ref, Un

SIDES = (("buy", "建议买入"), ("ready", "准备入场"), ("reduce", "建议减仓"))     # 内置的三个方向，代号就是行情里的档；「信号」页上按这个先后排
DEFAULT_VALID = {"buy": 3, "ready": 5, "reduce": 3}      # 规则成立之后，再过几根 K 线（差不多就是几个交易日）之内都算这一档
DEFAULT_COLOR = {"buy": "#ff6c6c", "ready": "#fbbf24", "reduce": "#4ade80"}     # 行情卡片上的标签一直用的颜色
COLORS = ("#ff6c6c", "#fb923c", "#fbbf24", "#4ade80", "#2dd4bf", "#60a5fa",
          "#c084fc", "#f472b6", "#d6a56b", "#94a3b8")     # 自己建方向时能挑的十个颜色：深色底上都看得清
PRIORITY = ("reduce", "buy", "ready")      # 内置的三个同时成立时谁说了算：减仓最优先，其次是买入；自己建的排在它们后面，先建的优先
NAME_MAX = 8                               # 方向的名字最多几个字
VALID_MAX = 120                                          # 有效天数最多设到多少；0 是只在成立那天算
LEGACY_SIDES = {"sell": "reduce", "watch": "ready"}      # 老版本的规则文件里这么叫："关注"就是准备入场，"卖出"就是建议减仓

DEFAULT_RULES = [
    {"name": "大盘资金进场：准备现金", "side": "ready", "enabled": True, "valid": 5,
     "expr": '"大盘资金进场.准备现金"', "combine": "all",
     "conds": [{"indicator": "大盘资金进场", "signal": "准备现金", "days": 1}]},
    {"name": "大盘资金进场：买入股票", "side": "buy", "enabled": True, "valid": 3,
     "expr": '"大盘资金进场.买入股票"', "combine": "all",
     "conds": [{"indicator": "大盘资金进场", "signal": "买入股票", "days": 1}]},
    {"name": "大盘资金进场：见顶清仓", "side": "reduce", "enabled": True, "valid": 3,
     "expr": '"大盘资金进场.见顶清仓"', "combine": "all",
     "conds": [{"indicator": "大盘资金进场", "signal": "见顶清仓", "days": 1}]},
    {"name": "5日两倍量+大盘资金进场", "side": "buy", "enabled": True, "valid": 3,
     "expr": 'EXIST("量能.倍量",5) AND "大盘资金进场.买入股票"', "combine": "all",
     "conds": [{"indicator": "量能", "signal": "倍量", "days": 5},
               {"indicator": "大盘资金进场", "signal": "买入股票", "days": 1}]},
    # 下面两条以前是写死在分档里的（只在成立的那天算），现在也是「信号」页里的规则。store.upgrade_rules 给老用户补上
    {"name": "超跌", "side": "ready", "enabled": True, "valid": 0,
     "expr": '"RSI.超卖" OR "KDJ.超卖" OR "BOLL.跌破下轨"', "combine": "any",
     "conds": [{"indicator": "RSI", "signal": "超卖", "days": 1}, {"indicator": "KDJ", "signal": "超卖", "days": 1},
               {"indicator": "BOLL", "signal": "跌破下轨", "days": 1}]},
    {"name": "站上5日均线", "side": "ready", "enabled": True, "valid": 0,
     "expr": "REF(CLOSE,1)<=REF(MA(CLOSE,5),1) AND CLOSE>MA(CLOSE,5)", "combine": "all", "conds": [],
     "note": "今天的收盘价从下方越过了 5 日均线"},
]
ADDED_LATER = ("超跌", "站上5日均线")                      # 默认规则里，升级时给老用户补上的那几条


def default_sides():
    """没自己建过、也没改过名和颜色时的方向列表。"""
    return [{"id": side, "name": label, "color": DEFAULT_COLOR[side], "valid": DEFAULT_VALID[side], "builtin": True}
            for side, label in SIDES]


def _name(text):
    text = str(text or "").strip()
    return text if 0 < len(text) <= NAME_MAX else ""


def _color(text):
    text = str(text or "").strip().lower()
    return text if text in COLORS else ""


def _valid(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= VALID_MAX else 3


def load_sides(settings):
    """所有的方向，按「信号」页上的先后：[{"id", "name", "color", "valid", "builtin"}]。内置的三个一定在（名字、颜色可以是改过的），
    自己建的排在后面。存在 data/settings.json 的 sides 里；没存过、存坏了，就是默认的。"""
    saved = settings.get("sides") if isinstance(settings, dict) else None
    saved = [s for s in saved if isinstance(s, dict) and isinstance(s.get("id"), str)] if isinstance(saved, list) else []
    by_id = {s["id"]: s for s in saved}
    out = []
    for side in default_sides():
        found = by_id.get(side["id"]) or {}
        out.append(dict(side, name=_name(found.get("name")) or side["name"], color=_color(found.get("color")) or side["color"]))
    for s in saved:
        if s["id"] not in {o["id"] for o in out} and re.fullmatch(r"c\d{1,4}", s["id"]) \
                and _name(s.get("name")) and _color(s.get("color")):
            out.append({"id": s["id"], "name": _name(s.get("name")), "color": _color(s.get("color")),
                        "valid": _valid(s.get("valid")), "builtin": False})
    return out


class Directions:
    """这一刻有哪些方向：各叫什么、什么颜色、默认管几天，同时成立时谁说了算（priority）。ids 是「信号」页上的先后，
    也是小猫嘴里念的先后；内置的三个之外还有自己建的。"""

    def __init__(self, sides=None):
        self.sides = default_sides() if sides is None else sides
        self.ids = tuple(s["id"] for s in self.sides)
        self.labels = {s["id"]: s["name"] for s in self.sides}
        self.colors = {s["id"]: s["color"] for s in self.sides}
        self.valid = {s["id"]: _valid(s.get("valid")) for s in self.sides}
        self.priority = tuple(s for s in PRIORITY if s in self.ids) + tuple(s["id"] for s in self.sides if not s.get("builtin"))

    @property
    def custom(self):
        """自己建的方向的代号。"""
        return tuple(s["id"] for s in self.sides if not s.get("builtin"))


DEFAULT = Directions()


def load_directions(settings):
    return Directions(load_sides(settings))


def next_side_id(sides):
    """自己建的方向的代号：c1、c2……挑一个没用过的。"""
    used = {s["id"] for s in sides}
    n = 1
    while "c%d" % n in used:
        n += 1
    return "c%d" % n


def upsert_side(sides, data):
    """新建一个方向（没有 id），或者给已有的改名、换色（有 id）。返回新的方向列表；名字、颜色不像话抛 ValueError（页面原样显示）。"""
    name, color, sid = _name(data.get("name")), _color(data.get("color")), data.get("id")
    if not name:
        raise ValueError("方向还没有名字（最多 %d 个字）" % NAME_MAX if str(data.get("name") or "").strip() else "方向还没有名字")
    if not color:
        raise ValueError("颜色要从给的那十个里挑")
    out = [dict(s) for s in sides]
    if sid:
        side = next((s for s in out if s["id"] == sid), None)
        if side is None:
            raise ValueError("没有这个方向：%s" % sid)
    else:
        side = {"id": next_side_id(out), "valid": 3, "builtin": False}
        out.append(side)
    if any(s["id"] != side["id"] and s["name"] == name for s in out):
        raise ValueError("已经有一个方向叫「%s」了" % name)
    side.update(name=name, color=color)
    return out


def remove_side(sides, sid, rule_list=()):
    """删掉一个自己建的方向，返回新的方向列表。内置的三个不能删；还有规则在用它的时候也不能。"""
    if sid not in {s["id"] for s in sides}:
        raise ValueError("没有这个方向：%s" % sid)
    if any(s["id"] == sid and s.get("builtin") for s in sides):
        raise ValueError("内置的三个方向不能删，可以改名、换色")
    dirs = Directions(sides)
    used = sorted({str(r.get("name") or "") for r in rule_list or [] if isinstance(r, dict) and side_of(r, dirs) == sid})
    if used:
        raise ValueError("还有规则在用它：%s。先把它们改到别的方向" % "、".join(used))
    return [s for s in sides if s["id"] != sid]


def side_of(rule, dirs=None):
    """规则的方向（档的代号）。老文件里的叫法在这儿换成新的；不认识的（那个方向被删了）一律当建议买入。"""
    dirs = dirs or DEFAULT
    side = LEGACY_SIDES.get((rule or {}).get("side"), (rule or {}).get("side"))
    return side if side in dirs.ids else "buy"


def side_label(side, dirs=None):
    dirs = dirs or DEFAULT
    return dirs.labels.get(side, side)


def valid_days(rule, dirs=None):
    """规则成立之后，再过多少根 K 线之内都算数（0 是只在成立的那天）。没设过、或者设得不对，用这个方向的默认值。"""
    value = (rule or {}).get("valid")
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= VALID_MAX:
        return value
    return (dirs or DEFAULT).valid[side_of(rule, dirs)]


def in_window(rule, ago, dirs=None):
    """规则最近一次成立在 ago 根 K 线前：还在不在有效期内。dirs 是现在有哪些方向（没设过天数的规则用它的方向自己的默认值）。"""
    return ago <= valid_days(rule, dirs)


COUNT_UNIT = {"day": "交易日", "week": "根周 K 线", "month": "根月 K 线"}     # 有效期是几根 K 线，按哪个周期算就按哪个周期数
BAR_UNIT = periods.MARK                                                  # “5 日内”“5 周内”里的那个字


def _together(used):
    """组合做法里“怎么才算成立”的半句：日线和周线同一周都成立。"""
    return "%s同一%s都成立" % ("和".join(periods.LABEL[p] for p in used), "个月" if used[-1] == "month" else "周")


def _pair_piece(used):
    """组合做法里按细周期数的那一把尺子：基准是日线就是“天”，是周线就是“根周 K 线”。"""
    return "天" if used[0] == "day" else "根周 K 线"


def effect(rule, used=("day",), dirs=None):
    """一句话说清这条规则管什么："成立后 5 个交易日内都算「准备入场」"。
    used 是现在按哪几根 K 线算（细的在前）：做中长线就是"成立后 5 根周 K 线内（5 周）"；
    组合做法是两个周期都成立之后，再按细周期的根数算——"日线和周线同一周都成立后 3 天内"。"""
    days, label = valid_days(rule, dirs), side_label(side_of(rule, dirs), dirs)
    if len(used) > 1:
        piece = _pair_piece(used)
        if not days:
            return "只在%s的那一%s算「%s」" % (_together(used), piece, label)
        return "%s后 %d %s内都算「%s」" % (_together(used), days, piece, label)
    if not days:
        return "只在成立的那天算「%s」" % label if used[0] == "day" else "只在成立的那%s算「%s」" % (COUNT_UNIT[used[0]], label)
    if used[0] == "day":
        return "成立后 %d 个交易日内都算「%s」" % (days, label)
    return "成立后 %d %s内（%d %s）都算「%s」" % (days, COUNT_UNIT[used[0]], days, "周" if used[0] == "week" else "个月", label)


def editor_words(used=("day",)):
    """编辑规则那一行的几个零件，跟着现在的做法变：
    row 是“成立后 [3] 个交易日内都算”的后半句；lead、count、only 拼出“规则成立后 3 个交易日内，这只股票在行情里都标成…”。"""
    if len(used) > 1:
        piece = _pair_piece(used)
        return {"row": "天内都算" if used[0] == "day" else "根周 K 线内都算", "lead": _together(used) + "后",
                "count": piece, "only": _together(used) + "的那一" + piece}
    if used[0] == "day":
        return {"row": "个交易日内都算", "lead": "规则成立后", "count": "个交易日", "only": "规则成立的那天"}
    return {"row": "%s内都算" % COUNT_UNIT[used[0]], "lead": "规则成立后", "count": COUNT_UNIT[used[0]],
            "only": "规则成立的那%s" % COUNT_UNIT[used[0]]}


def expr_from_conditions(conds, combine="all"):
    """点选的条件 → 表达式。每个条件是 {"indicator", "signal", "days"}，days 是"最近几日内出现"。"""
    parts = []
    for c in conds:
        ref = '"%s.%s"' % (c["indicator"], c["signal"])
        days = int(c.get("days", 1))
        parts.append(ref if days <= 1 else "EXIST(%s,%d)" % (ref, days))
    return (" AND " if combine != "any" else " OR ").join(parts)


def _walk(node):
    yield node
    if isinstance(node, (Bin,)):
        yield from _walk(node.left)
        yield from _walk(node.right)
    elif isinstance(node, Un):
        yield from _walk(node.operand)
    elif isinstance(node, Call):
        for a in node.args:
            yield from _walk(a)
    elif isinstance(node, Assign):
        yield from _walk(node.expr)
    elif isinstance(node, Draw):
        for a in node.args:
            yield from _walk(a)


def indicators_of(rule):
    """这条规则的条件里引用了哪些指标（"指标名.信号名" 里的指标名）。公式写错了、还没有条件的，是空集。"""
    try:
        program = formula_lang.compile(rule.get("expr", "") if isinstance(rule, dict) else "")
    except (FormulaError, TypeError, AttributeError):
        return frozenset()
    return frozenset(node.indicator for st in program.stmts for node in _walk(st) if isinstance(node, Ref))


def uses_basics(rule):
    """这条规则的条件里有没有换手率、量比、成交额：有的话它只有日线上有数，不管什么做法都按日线算。"""
    return bool(indicators.BASIC_SET & indicators_of(rule))


def validate(rule, library, dirs=None):
    """返回这条规则的问题列表，空列表表示没问题。dirs 是现在有哪些方向（自己建的也算）；不说就是内置的三个。"""
    errors = []
    if not rule.get("name", "").strip():
        errors.append("规则还没有名字")
    dirs = dirs or DEFAULT
    if rule.get("side") not in dirs.labels and rule.get("side") not in LEGACY_SIDES:
        errors.append("方向要选" + " / ".join(dirs.labels[s] for s in dirs.ids))
    valid = rule.get("valid")
    if valid is not None and (not isinstance(valid, int) or isinstance(valid, bool) or not 0 <= valid <= VALID_MAX):
        errors.append("有效天数要是 0 到 %d 之间的整数" % VALID_MAX)
    if not rule.get("expr", "").strip():
        errors.append("规则还没有条件")
        return errors
    try:
        program = formula_lang.compile(rule["expr"])
    except FormulaError as e:
        return errors + ["公式写错了：%s" % e]
    for st in program.stmts:
        for node in _walk(st):
            if isinstance(node, Ref):
                name = node.indicator
                if name not in library:
                    errors.append("指标广场里没有「%s」" % name)
                    continue
                try:
                    ind = formula_lang.Program(library[name]["source"])
                    known = ind.signal_names() + ind.output_names()
                except FormulaError as e:
                    errors.append("指标「%s」有问题：%s" % (name, e))
                    continue
                if node.output not in known:
                    errors.append("指标「%s」里没有「%s」，它有：%s" % (name, node.output, "、".join(known)))
    return errors


def describe(rule, unit="日"):
    """把条件写成人话："同时满足：量能·倍量（5 日内）、大盘资金进场·买入股票"。
    unit 是“最近几日内”的日、周、月：按周线算的规则，5 日内其实是 5 根周 K 线内。
    手写表达式的规则没有点选条件：有说明就用说明，没有就把表达式原样写出来。"""
    conds = rule.get("conds") or []
    if not conds:
        return rule.get("note") or rule["expr"]
    parts = ["%s·%s" % (c["indicator"], c["signal"]) + ("" if int(c.get("days", 1)) <= 1 else "（%d %s内）" % (int(c["days"]), unit))
             for c in conds]
    return ("同时满足：" if rule.get("combine") != "any" else "任一满足：") + "、".join(parts)


def cause(rule, unit="日"):
    """一只自选为什么归在这一档，一句话。
    规则名本来就是“指标 信号”的（默认那几条：大盘资金进场：买入股票）：只写指标信号，“大盘资金进场·买入股票”；
    自己起了名的（放量突破）：名字留着，“放量突破：量能·放量上涨（2 日内）”；
    两个条件以上的：“5日两倍量+大盘资金进场（量能·倍量、大盘资金进场·买入股票）”；
    手写表达式的规则没有点选条件，只有规则名。行情卡片上的“为什么”、播报、唠嗑里说的都是这一句。
    unit 是“最近几日内”的日、周、月。"""
    conds = rule.get("conds") or []
    name = (rule.get("name") or "").strip()
    parts = ["%s·%s" % (c["indicator"], c["signal"]) + ("" if int(c.get("days", 1)) <= 1 else "（%d %s内）" % (int(c["days"]), unit))
             for c in conds]
    if not parts:
        return name
    if len(parts) > 1:
        return "%s（%s）" % (name, "、".join(parts))
    bare = lambda text: re.sub(r"[\s：:·.]", "", text)   # noqa: E731  去掉分隔符再比：名字就是“指标加信号”的不重复写
    return parts[0] if not name or bare(name) == bare("%s%s" % (conds[0]["indicator"], conds[0]["signal"])) else "%s：%s" % (name, parts[0])


def hits(rule, evaluator):
    """算出这条规则在每一根 K 线上是否成立，返回 bool 数组。"""
    return evaluator.evaluate(formula_lang.compile(rule["expr"]))


def recent_dates(rule, evaluator, count):
    """这条规则最近 count 次成立是在哪几根 K 线上：[(日期, 下标)]，从早到晚。"""
    series = hits(rule, evaluator)
    idx = np.flatnonzero(series)[-count:]
    return [(evaluator.bars.date[i], int(i)) for i in idx]
