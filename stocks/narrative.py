"""桌宠说什么：把自选库此刻的样子算成几句人话。

五段：
  盘前提醒  开盘前说一遍：上证指数的集合竞价、按昨天收盘算哪些自选建议买入 / 准备入场、集合竞价里谁动得大；
  定时播报  到点念一遍：大盘怎么样、现在算不算入场时段、哪些自选建议买入 / 准备入场 / 建议减仓；
  盘后复盘  收盘后说一遍：大盘、今天涨跌各几只、收盘确认的信号、三个方向各有哪些；
  唠嗑      盘中每检查一遍、没有新信号就说一句；午休、收盘后、周末隔一阵说一句：盘面、某一只的技术面、闲话；
  换了做法  「总信号」里换了一种做法、点了刷新：现在是哪种做法、三个方向各有哪些。

这里自己不定任何口径。一只自选归到哪一档只看「信号」页里的规则；指标信号、技术面的数字都只引用「指标」页里
指标的输出，哪个指标没有就不说那一句。先观望是“没有规则在有效期内”的默认档，不是信号，小猫不把它当话说。

风险提示（RISK）：前四段每一段的末尾、招呼的末尾都带一句；唠嗑里读指标、下判断的句子后面也带，只报数字的不带。
内置指标此刻说明什么（“DIF 在 DEA 下方，零轴下方，空头走势”）在 explain.py，「设置」页里的“内置解释”管着开不开。
"""
import datetime as dt

import explain
import indicators
import periods
import rules
from formula_lang import FormulaError

INDEX = "sh000001"
LABELS = {"buy": "建议买入", "ready": "准备入场", "watch": "先观望", "reduce": "建议减仓"}     # 内置方向的默认叫法；自己建的、改过名的见 rules.Directions
ORDER = ("buy", "ready", "reduce", "watch")          # 行情卡片、面板里排先后的顺序（内置的）
SPOKEN = ("buy", "ready", "reduce")                  # 小猫嘴里说的三个内置方向；先观望不说。自己建的方向也念，排在后面
NONE_TEXT = {"buy": "暂时没有", "ready": "暂时没有", "reduce": "暂时没有"}     # 内置的方向没有票时说这句；自己建的没有票就不提
NO_SIGNAL_TEXT = "当前没有任何信号"                    # 启用了规则，最近却没有一条在有效期里
NO_RULES_TEXT = "当前没有任何信号，请先添加判断信号"      # 一条启用的规则都没有
AUCTION_MOVE = 2               # 盘前提醒里，集合竞价就涨跌了这么多（%）的，算“动得大”

PRIORITY = rules.PRIORITY      # 内置的三个方向同时有规则成立时谁说了算：减仓最优先，其次是买入；自己建的排在后面


def _dirset(mon):
    """这只引擎现在有哪些方向（自己建的、改过名和颜色的也算）：rules.Directions。测试里的假引擎没有这一项，就是内置的三个。"""
    return getattr(mon, "directions", None) or rules.DEFAULT


def _label(side, dirs):
    return dirs.labels.get(side, LABELS.get(side, side))

RECENT_BARS = 10                # 行情卡片“最新信号”、唠嗑里“最近的信号”：往回看多少根 K 线
OUTPUTS_MAX = 5                 # 唠嗑里报一个指标的数值输出线，最多报几条
LINE_SECONDS = 300              # 同一只的同一个角度（均线、MACD……）、盘面的同一句，多久以内不重复
FILLER_SECONDS = 4 * 3600       # 闲话，同一句多久以内只说一次
FILLER_EVERY = 7                # 每说几句插一句闲话
RISK = "技术分析不代表未来收益，股市有风险，入市需谨慎"      # 风险提示：提醒、播报、解读的末尾都带一句；唠嗑里分析的话也带（见 _facts 的第三项）

TECH = ("均线", "MACD", "KDJ", "RSI", "BOLL", "量能")      # 唠嗑说技术面时，读哪几个内置指标的输出

# 没什么新鲜事时穿插的闲话
FILLERS = [
    "盯了半天没什么大动静，先喝口水。",
    "没有信号的时候，管住手也是一种操作。",
    "别满仓，留点子弹。",
    "行情无聊的时候，看看就好，不一定要动手。",
    "追高容易被套，等回调不丢人。",
    "亏损的票别急着补仓，先看看它破没破位。",
    "我一直在，有动静会喊你。",
    "累了就歇会儿，屏幕我盯着。",
    "有疑问的票，宁可错过，不可做错。",
    "计划好再买，到了位置再动手。",
    "震荡的时候，多看少动。",
    "仓位别一次打满，分批更稳妥。",
    "消息面上的事我看不到，我只认价格和成交量。",
    "进场前先把止损位想好，跌破了就认。",
    "规则随时可以改，改完我马上重算一遍。",
]

# 一天里各个时段的入场建议：(从几点起, 台词)
WINDOWS = [
    (dt.time(0), "还没开盘，看 9:35 以后的走势再定"),
    (dt.time(9, 30), "刚开盘波动大，再等等"),
    (dt.time(9, 45), "上午 10:00–11:00 可以找买点"),
    (dt.time(11, 0), "临近午盘，下午 13:30 以后再看"),
    (dt.time(13, 0), "下午开盘先观望，等尾盘"),
    (dt.time(14, 15), "尾盘 14:30–14:55 是入场时段，当天走势基本定型"),
    (dt.time(15, 0), "已收盘，入场看明天 09:35–10:00"),
]


def _num(value, digits):
    return ("%." + str(digits) + "f") % value if value == value else ""


def _dec(value):
    """带小数的数：绝对值不到 1 的留三位（几分钱价差的 DIF 两位就看不出来了）。"""
    return _num(value, 2 if abs(value) >= 1 else 3)


def _tidy(value, digits=2):
    """最多两位小数，末尾的 0 去掉（3.20 → 3.2，0.80 → 0.8，2.00 → 2）。"""
    text = _num(value, digits)
    return text.rstrip("0").rstrip(".") if "." in text else text


def _abs(q):
    return "%.2f%%" % abs(q.pct) if q and q.pct == q.pct else ""


def _when(ago, forming, period="day"):
    """最近一次成立离现在多久。日线：今天 / 昨天 / N 天前；周线：本周 / 上周 / N 周前；月线：本月 / 上月 / N 个月前。
    最新这根还在走的时候附一句“盘中未确认”。"""
    if period != "day":
        if ago > 1:
            return "%d %s前" % (ago, "周" if period == "week" else "个月")
        text = {"week": ("本周", "上周"), "month": ("本月", "上月")}[period][ago]
        return text + "（盘中未确认）" if ago == 0 and forming else text
    if ago > 1:
        return "%d 天前" % ago
    text = "今天" if ago == 0 else "昨天"
    return text + "（盘中未确认）" if ago == 0 and forming else text


def classify(recent, forming=False, tag="", period="day", rules_on=True, dirs=None):
    """一只标的归到哪一档：建议买入 / 准备入场 / 建议减仓 / 先观望（自己建的方向也算），外加一句为什么。

    全看「信号」页里的规则。recent: {方向: (最近一次成立是几根 K 线前, 那条规则)}，监控引擎只收还在
    各自有效期内的；几个方向都有时按先后取（dirs.priority：减仓最优先，其次是买入，再准备入场，自己建的排在后面）。
    为什么那句带指标（rules.cause：“大盘资金进场·买入股票 本周”）。
    一条都没有就是先观望——它不是信号，只是默认档：启用了规则、最近却没有一条在有效期里的，说“当前没有任何信号”
    （rules_on=False 是一条启用的规则都没有，那就提醒先去添加）。
    period 是按哪个周期算的（周线就说“本周”“上周”）；组合做法多一个 tag——“买入股票 今天（日线+周线）”。"""
    for side in (dirs or rules.DEFAULT).priority:
        found = recent.get(side)
        if found:
            cause = rules.cause(found[1], periods.MARK[period]) if isinstance(found[1], dict) else found[1]
            return side, "%s %s%s" % (cause, _when(found[0], forming, period), "（%s）" % tag if tag else "")
    return "watch", NO_SIGNAL_TEXT if rules_on else NO_RULES_TEXT


def _volume_ratio(ev):
    """最新这根 K 线的量，是上一根上「量能」指标五日均量的几倍（倍量、缩量两个信号比的就是这个）。算不出来是 nan。"""
    try:
        avg = ev.result("量能").outputs["五日均量"][-2]
    except (FormulaError, KeyError, IndexError):
        return float("nan")
    return float(ev.bars.volume[-1] / avg) if avg > 0 else float("nan")


def tech(ev, inds=(), day_ev=None):
    """唠嗑说技术面要的数：各指标在最新一根 K 线上的数值输出线 {"指标.输出": 值}，外加收盘价（close）和量比（量能.比）。
    结果是真是假的输出线（金叉、超买、大涨……）是指标自己的信号，不在这儿，_facts 只说“指标上算……”。
    读的是 TECH 里的内置指标（指标库里有哪几个读哪几个），再加上 inds 里的（自己添加的指标也在里面）；
    算不出来的就没有那几项。ev 是现在做法那根 K 线上的计算器。
    换手率、量比、成交额只有日线上有数：周线、月线做法里从 day_ev（日线那套的计算器）里读；不说就是 ev 自己。"""
    out = {"close": float(ev.bars.close[-1])}
    for ind in dict.fromkeys(list(TECH) + list(inds)):
        source = (day_ev or ev) if ind in indicators.BASIC_SET else ev
        if ind not in source.library:
            continue
        try:
            signals = source.result(ind).signals
            for name, value in indicators.latest_outputs(source, ind):
                if name not in signals:
                    out["%s.%s" % (ind, name)] = value
        except FormulaError:
            pass
    ratio = _volume_ratio(ev)
    if ratio == ratio:
        out["量能.比"] = ratio
    return out


def profile(ev, recent=None, forming=False, tag="", period="day", rules_on=True, notes=(), inds=(), dirs=None, day_ev=None):
    """一只标的此刻的画像：归到哪一档（side 是代号，label 是它现在叫什么）、为什么、此刻成立着哪些指标信号、
    最近出过哪些信号，外加唠嗑要用的几个数。

    notes 是监控引擎算好的：最近 10 根 K 线上出过的指标信号（「指标」页勾了的 + 勾了要提醒的），每一笔
    {label: "KDJ·金叉", mark: 组合做法里带着周期的叫法, text: "KDJ·金叉 12-07当周", holding: 最新这根上成立着,
    fresh: 最新这根上刚出的, period}。states 是此刻成立着的（行情卡片上列出来），flags 是其中按 period 那根算的
    （唠嗑说“指标上算超买”只认它们）；换手率、量比、成交额永远按日线算，它们成立着的也算进 flags。
    ev 是现在做法那根 K 线上的计算器，tech 从它里面读；day_ev 是日线那套的计算器（周线、月线做法里读基本数据用）。
    dirs 是现在有哪些方向（自己建的、改过名的也在）。"""
    dirs = dirs or rules.DEFAULT
    side, reason = classify(recent or {}, forming, tag, period, rules_on, dirs)
    return {"side": side, "label": _label(side, dirs), "reason": reason,
            "states": [row["mark"] for row in notes if row.get("holding")],
            "flags": [row["label"] for row in notes if row.get("holding")
                      and (row.get("period") == period or row["label"].split("·", 1)[0] in indicators.BASIC_SET)],
            "last": list(notes), "tech": tech(ev, inds, day_ev)}


def index_trend(ev):
    """上证指数此刻的概况，只看「均线」指标的输出：收盘价在不在 5 日线上方（ma5），三条均线是不是一路排下去
    （trend："down" 是收盘价在 10 日线下方、5 日线在 10 日线下方、10 日线又在 20 日线下方；"up" 反过来；别的是空）。
    监控引擎用它定小猫平时的神情、说盘面。指标库里没有「均线」、或者算不出来，就都是空的。"""
    out = {"ma5": None, "trend": ""}
    try:
        values = dict(indicators.latest_outputs(ev, "均线"))
    except FormulaError:
        return out
    close, ma5, ma10, ma20 = float(ev.bars.close[-1]), values.get("MA5"), values.get("MA10"), values.get("MA20")
    if ma5 is not None:
        out["ma5"] = bool(close > ma5)
    if None not in (ma5, ma10, ma20):
        if close < ma10 and ma5 < ma10 < ma20:
            out["trend"] = "down"
        elif close > ma10 and ma5 > ma10 > ma20:
            out["trend"] = "up"
    return out


def entry_window(now):
    """按现在的钟点，给一句入场时机的提示。"""
    text = WINDOWS[0][1]
    for start, line in WINDOWS:
        if now.time() >= start:
            text = line
    return text


def market_line(mon):
    """大盘那一句。上证指数的报价和 K 线是监控引擎多拉的一份。"""
    q = mon.last_quotes.get(INDEX)
    if mon.market.get("rest"):
        return "大盘：今天没有行情（休市）"
    if not q or q.pct != q.pct:
        return "大盘：暂时取不到上证指数"
    trend = "涨" if q.pct > 0 else "跌" if q.pct < 0 else "平"
    text = "大盘（上证指数）%s，%s %s" % (q.price_text, trend, _abs(q))
    where = mon.market.get("ma5")
    if where is not None:
        text += "，站在 5 日线上方" if where else "，在 5 日线下方"
    return text


def _names(mon, side):
    return [w.get("name") or w["symbol"] for w in mon.store.watchlist()
            if (mon.classes.get(w["symbol"]) or {}).get("side") == side]


def summary_line(mon):
    """一句汇总：各个方向各有哪些自选，空着的方向不提；一个都没有就说没有信号。先观望的自选不报。自己建的方向也在这里念。"""
    dirs = _dirset(mon)
    names = {side: _names(mon, side) for side in dirs.ids}
    if not any(names.values()):
        return "目前没有自选触发信号。"
    return "目前" + "；".join("%s：%s" % (_label(side, dirs), "、".join(names[side])) for side in dirs.ids if names[side]) + "。"


def _grouped(mon):
    """各个方向各有哪些自选：{方向: [(为什么, [名称, …]), …]}，为什么相同的几只并成一句，按自选库里的先后。"""
    buckets = {side: [] for side in _dirset(mon).ids}
    for item in mon.store.watchlist():
        info = mon.classes.get(item["symbol"])
        if info and info.get("side") in buckets:
            group = next((g for g in buckets[info["side"]] if g[0] == info["reason"]), None)
            if group is None:
                group = (info["reason"], [])
                buckets[info["side"]].append(group)
            group[1].append(item.get("name") or item["symbol"])
    return buckets


def _with_reason(groups):
    return "、".join("%s（%s）" % ("、".join(names), reason) for reason, names in groups)


def report(mon, now):
    """一次定时播报的内容：几行字，最后一句风险提示。先观望的自选不报——那是“没有规则在有效期内”的默认档，不是信号。
    内置的方向没有票的说“暂时没有”；自己建的方向有票才提。"""
    lines = ["【%s 播报】" % now.strftime("%H:%M"), market_line(mon), "入场时间：" + entry_window(now)]
    dirs, buckets = _dirset(mon), _grouped(mon)
    for side in dirs.ids:
        if buckets[side] or side in NONE_TEXT:
            lines.append("%s：%s" % (_label(side, dirs), _with_reason(buckets[side]) or NONE_TEXT.get(side, "")))
    return lines + [RISK]


def greeting(mon):
    """启动后算完第一遍时的招呼。盯盘的时候说“正在盯着”；不在取数的时段，说数据是哪一刻的、下次几点取。
    不是做短线的话，多说一句现在按哪根 K 线算。末尾带一句风险提示。"""
    names = [w.get("name") or w["symbol"] for w in mon.store.watchlist()]
    who = "、".join(names) if len(names) <= 3 else "%d 只自选" % len(names)
    if mon.watching():
        first, tail = "我来了，正在盯着 %s。" % who, []
    else:
        data = mon.data_time()
        first = "我来了。现在不盯盘，先把 %s看了一遍%s。" % (who, "（数据更新到 %s）" % data if data else "")
        tail = ["下次取数：%s。" % mon.next_fetch()] if mon.next_fetch() else []
    used = periods.periods_of(mon.signal_mode())
    if used != ("day",):
        first += "现在按%s算信号。" % "和".join(periods.LABEL[p] for p in used)
    if any(_names(mon, side) for side in _dirset(mon).ids):
        return [first, summary_line(mon)] + tail + [RISK]
    return [first, "目前没有自选触发信号，有动静我喊你。"] + tail + [RISK]


def _directions(mon):
    """各个方向（建议买入、准备入场、建议减仓，和自己建的）各有哪些自选，带着为什么；内置的方向空着的合成一句“……：都没有”
    （和小猫头顶上定时播报的样子一样），自己建的没有票就不提。换了做法的那一段和盘后复盘都用它。"""
    dirs, buckets = _dirset(mon), _grouped(mon)
    lines = ["%s：%s" % (_label(side, dirs), _with_reason(buckets[side])) for side in buckets if buckets[side]]
    empty = [_label(side, dirs) for side in buckets if not buckets[side] and side in NONE_TEXT]
    if empty:
        lines.append("、".join(empty) + "：都没有")
    return lines


# 模拟持仓的盈亏提醒：赚了恭喜、亏了安慰，各备几句轮着说
CHEERS = ("恭喜你，今天是赚的。", "不错，模拟持仓今天是红的。", "今天赚了，盯盘没白盯。")
COMFORT = ("别灰心，行情有涨有跌。", "亏了一点不着急，模拟着来的。", "跌了别灰心，明天再看。")
EVEN = ("今天不赚不亏，稳住。", "今天平平，也算稳当。")


def _comma(value):
    return "{:,.2f}".format(value)


def holdings(view, now, final=False, tick=0):
    """模拟持仓的盈亏提醒（「提醒」页的开关）：今天赚了多少、几个点，哪些股票赚了、哪些亏了；赚了恭喜，亏了安慰。
    view 是 Portfolio.view(…) 的结果。空仓、今天也没做过买卖的返回 None（没什么可说的）。
    final 是收盘后的那一段总结。末尾带一句风险提示。"""
    if not view or (view["empty"] and not view["trades"]):
        return None
    day, pct = view["day"], view["dayPct"]
    if abs(day) < 0.005:
        head = "模拟持仓今天不赚不亏。" if view["positions"] else "模拟持仓今天是空仓。"
    else:
        head = "模拟持仓今天%s了 %s 元%s。" % ("赚" if day > 0 else "亏", _comma(abs(day)),
                                          "，%s 个点" % _tidy(abs(pct)) if pct is not None else "")
        if not view["positions"]:
            head += "现在是空仓。"
    parts = []
    for label, group in (("赚的有", sorted((r for r in view["positions"] if r["day"] > 0.005), key=lambda r: -r["day"])),
                         ("亏的有", sorted((r for r in view["positions"] if r["day"] < -0.005), key=lambda r: r["day"]))):
        if group:
            parts.append("%s：%s%s" % (label, "、".join("%s %s%s" % (r["name"], "+" if label == "赚的有" else "-", _tidy(abs(r["day"])))
                                                     for r in group[:3]), " 等 %d 只" % len(group) if len(group) > 3 else ""))
    pool = CHEERS if day > 0.005 else COMFORT if day < -0.005 else EVEN
    return (["今天的模拟持仓收盘总结。"] if final else []) + [head] + (["；".join(parts) + "。"] if parts else []) + [pool[tick % len(pool)], RISK]


def mode_report(mon):
    """换了做法、点了刷新（「总信号」）的那一段播报：现在是哪种做法、大盘怎么样、三个方向各有哪些自选，
    最后一句风险提示。"""
    return [periods.announce(mon.signal_mode()), market_line(mon)] + _directions(mon) + [RISK]


def pre_open(mon, now):
    """盘前提醒（开盘前，按昨天收盘算）：上证指数的集合竞价、昨天收盘后的分档、集合竞价里动得大的自选，
    最后一句别急着追，外加风险提示。
    分档是监控引擎这一遍按走完的 K 线算的（Monitor 的 _settled），今天集合竞价的那点波动不算。"""
    lines = ["【%s 盘前提醒】" % now.strftime("%H:%M")]
    q = mon.last_quotes.get(INDEX)
    if q and q.pct == q.pct:
        lines.append("上证指数集合竞价 %s，%s %s" % (q.price_text, "涨" if q.pct > 0 else "跌" if q.pct < 0 else "平", _abs(q)))
    else:
        lines.append("大盘：暂时取不到上证指数")
    lines.append("按昨天收盘算，" + summary_line(mon))
    moves = []
    for item in mon.store.watchlist():
        quote = mon.last_quotes.get(item["symbol"])
        if quote and quote.pct == quote.pct and abs(quote.pct) >= AUCTION_MOVE:
            moves.append("%s%s %s" % (item.get("name") or item["symbol"], "高开" if quote.pct > 0 else "低开", _abs(quote)))
    lines.append("集合竞价里：" + ("、".join(moves) if moves else "目前没有动得大的"))
    lines.append("9:30 开盘，9:35 以后再看走势，不急着追。")
    lines.append(RISK)
    return lines


def _tally(moves):
    """有涨跌幅的几只报价里，几只涨、几只跌、几只平。平盘的也要报出来，不然加起来对不上自选的只数。"""
    up, down = sum(q.pct > 0 for _, q in moves), sum(q.pct < 0 for _, q in moves)
    return up, down, len(moves) - up - down


def review(mon, now):
    """盘后复盘：大盘、今天涨跌各几只、领涨领跌、收盘确认的信号（监控引擎这一遍记在 today_hits 里的）、
    三个方向各有哪些，最后是下一次取数的时间和风险提示。"""
    lines = ["【%s 盘后复盘】" % now.strftime("%H:%M"), market_line(mon)]
    moves = [(w.get("name") or w["symbol"], mon.last_quotes.get(w["symbol"])) for w in mon.store.watchlist()]
    moves = [(name, q) for name, q in moves if q and q.pct == q.pct]
    up, down, flat = _tally(moves)
    text = "今天 %d 只涨、%d 只跌%s" % (up, down, "、%d 只平" % flat if flat else "")
    if moves:
        top, low = max(moves, key=lambda x: x[1].pct), min(moves, key=lambda x: x[1].pct)
        if top[1].pct > 0:
            text += "；领涨 %s 涨 %s" % (top[0], _abs(top[1]))
        if low[1].pct < 0:
            text += "，领跌 %s 跌 %s" % (low[0], _abs(low[1]))
    lines.append(text + "。")
    hits = ["%s：%s" % (name, label) for symbol in mon.today_hits for name, label in mon.today_hits[symbol]]
    lines.append("收盘确认的信号：" + ("；".join(hits) if hits else "今天没有新成立的"))
    lines += _directions(mon)
    following = mon.next_fetch(now)
    if following:
        lines.append("下次取数：" + following)
    lines.append(RISK)
    return lines


# ---------- 唠嗑 ----------
def _event_line(name, label, period, forming):
    """最新这根 K 线上刚出的一个指标信号怎么说。"""
    if period == "day":
        return "%s今天出了 %s%s。" % (name, label, "（盘中还没收盘）" if forming else "")
    return "%s%s出了 %s%s。" % (name, _when(0, False, period), label, "，" + periods.PENDING[period].rstrip("。") if forming else "")


def market_notes(mon, trading=True):
    """盘面的几句候选话：(key, 这句话, 是不是分析)。大盘、自选里几涨几跌、领涨领跌、大盘的均线、三个方向的汇总；
    取不到行情的那几句就没有。trading 是今天开不开市：不开市时涨跌是上一个交易日的。
    大盘的均线怎么排、各方向各有哪些，是在读走势，算分析；只报涨跌家数的不算。"""
    out = []
    line = market_line(mon)
    if "暂时" not in line and "休市" not in line:
        out.append((("组", "大盘"), line + "。", False))
    moves = [(w.get("name") or w["symbol"], mon.last_quotes.get(w["symbol"])) for w in mon.store.watchlist()]
    moves = [(name, q) for name, q in moves if q and q.pct == q.pct]
    when = "今天" if trading else "上一个交易日"
    if moves:
        up, down, flat = _tally(moves)
        out.append((("组", "涨跌"), "自选里%s %d 只涨、%d 只跌%s。" % (
            when, up, down, "、%d 只平" % flat if flat else ""), False))
        top, low = max(moves, key=lambda x: x[1].pct), min(moves, key=lambda x: x[1].pct)
        if top[0] != low[0] and top[1].pct > 0 and low[1].pct < 0:
            out.append((("组", "领涨领跌"), "%s领涨的是%s，涨 %s；领跌的是%s，跌 %s。" % (when, top[0], _abs(top[1]), low[0], _abs(low[1])), False))
    trend = (mon.market or {}).get("trend")
    if trend in ("up", "down"):
        word = "上方" if trend == "up" else "下方"
        out.append((("组", "大盘均线"), "上证指数的 5 日线在 10 日线%s，10 日线在 20 日线%s。" % (word, word), True))
    out.append((("组", "分档"), summary_line(mon), True))
    return out


def _facts(symbol, name, info, period, explain_on=True):
    """一只自选技术面的几句候选话：[(角度, 这句话, 是不是分析)]。均线位置、均线排列、MACD、KDJ、RSI、布林、量能、最近的信号、分档，
    自己添加的指标报它最新的输出值。数字全从 tech（各指标在最新一根 K 线上的输出）里拿；“算超买”“算倍量”这类话
    只看那个指标自己的信号（flags）。哪个指标没有就少那一句。

    explain_on 是「设置」页里的“内置解释”：开着时，每个内置指标报完数字再接一句它此刻说明什么（explain.reading：
    在哪个位置、哪个区间，成立着的信号各是什么意思）；关着时只报数字，信号成立着才说“指标上算……”。
    第三项说的是这句话在不在分析：读位置强弱、说分档和信号的算分析，小猫说完要带风险提示；只报数字的不带（monitor._speech_due）。"""
    t, flags = info.get("tech") or {}, info.get("flags") or []
    word, unit = periods.LABEL[period], periods.MARK[period]            # 日线 / 周 / 月线；日 / 周 / 月
    line = lambda n: "%d %s" % (n, word)                                # noqa: E731  “5 日线”“10 周线”
    listed = lambda ns: "、".join(str(n) for n in ns)                    # noqa: E731
    close = t.get("close")
    out = []

    def add(angle, text, analysis):
        out.append(((symbol, angle), text, analysis))

    def held_of(ind):
        return [label.rsplit("·", 1)[1] for label in flags if label.rsplit("·", 1)[0] == ind]

    def notes_of(ind):
        """这个指标此刻成立着的信号各说明什么（内置解释开着才有），前面带逗号；没有就是空串。均线、布林的位置
        上面自己的句子里已经说了，只补这一截。"""
        text = explain.meanings(ind, flags, period) if explain_on else ""
        return "，" + text if text else ""

    def tail(ind):
        """接在数字后面的话：(“, ……”或者空串, 是不是分析)。内置解释开着是 explain.reading；它说不出、或者解释关着，
        有这个指标的信号成立着才说“指标上算……”。解释和“指标上算”都算分析，只报数字不算。"""
        text = explain.reading(ind, t, flags, period) if explain_on else ""
        if not text and held_of(ind):
            text = "指标上算" + "、".join(held_of(ind))
        return ("，" + text if text else ""), bool(text)

    mas = [(n, t.get("均线.MA%d" % n)) for n in (5, 10, 20, 60)]
    mas = [(n, v) for n, v in mas if v is not None]
    extra = notes_of("均线")                         # 金叉、死叉、站上 / 跌破 20 日线此刻成立着的
    if close is not None and len(mas) >= 2:
        above, below = [n for n, v in mas if close > v], [n for n, v in mas if close < v]
        if above and not below:
            add("均线位置", "%s的收盘价站在 %s %s上方%s。" % (name, listed(above), word, extra), True)
        elif below and not above:
            add("均线位置", "%s的收盘价压在 %s %s下方%s。" % (name, listed(below), word, extra), True)
        elif above and below:
            add("均线位置", "%s的收盘价站在 %s %s上方，%s %s还在上面压着%s。" % (name, listed(above), word, listed(below), word, extra), True)
        else:
            add("均线位置", "%s的收盘价正好压在 %s %s上%s。" % (name, listed(n for n, _ in mas), word, extra), True)

    a, b, c = (t.get("均线.MA%d" % n) for n in (5, 10, 20))
    if None not in (a, b, c):
        first = "在 %s上方" % line(10) if a > b else "在 %s下方" % line(10) if a < b else "和 %s重合" % line(10)
        second = "又在 %s上方" % line(20) if b > c else "又在 %s下方" % line(20) if b < c else "又和 %s重合" % line(20)
        if a > b > c or a < b < c:
            add("均线排列", "%s的 %s%s，%s%s，%s%s。" % (name, line(5), first, line(10), second, "多头排列" if a > b else "空头排列", extra), True)
        else:
            add("均线排列", "%s的 %s%s，%s%s，均线缠在一起%s。" % (name, line(5), first, line(10), second, extra), True)

    dif, dea = t.get("MACD.DIF"), t.get("MACD.DEA")
    if dif is not None and dea is not None:
        extra, analysis = tail("MACD")
        add("MACD", "%s的 MACD：DIF %s、DEA %s%s。" % (name, _dec(dif), _dec(dea), extra), analysis)

    k, d, j = t.get("KDJ.K"), t.get("KDJ.D"), t.get("KDJ.J")
    if None not in (k, d, j):
        extra, analysis = tail("KDJ")
        add("KDJ", "%s的 KDJ：K %s、D %s、J %s%s。" % (name, _num(k, 1), _num(d, 1), _num(j, 1), extra), analysis)

    rsi = t.get("RSI.RSI6")
    if rsi is not None:
        extra, analysis = tail("RSI")
        add("RSI", "%s的 RSI6 是 %s%s。" % (name, _num(rsi, 1), extra), analysis)

    mid, upper, lower = t.get("BOLL.MID"), t.get("BOLL.UPPER"), t.get("BOLL.LOWER")
    if None not in (mid, upper, lower, close):
        if close > upper:
            where = "收盘价在布林上轨（%s）的上方" % _num(upper, 2)
        elif close < lower:
            where = "收盘价在布林下轨（%s）的下方" % _num(lower, 2)
        elif close >= mid:
            where = "收盘价在布林中轨（%s）和上轨之间" % _num(mid, 2)
        else:
            where = "收盘价在布林中轨（%s）和下轨之间" % _num(mid, 2)
        add("BOLL", "%s的%s%s。" % (name, where, notes_of("BOLL")), True)     # 位置上面已经说了，只补成立着的信号

    ratio = t.get("量能.比")
    if ratio is not None:
        extra, analysis = tail("量能")
        add("量能", "%s这根%s的量是 5 %s均量的 %s 倍%s。" % (name, word, unit, _num(ratio, 1), extra), analysis)

    last = [row["text"] for row in info.get("last") or []]
    if last:
        add("最近的信号", "%s最近的信号：%s。" % (name, "、".join(last[:3])), True)
    else:
        add("最近的信号", "%s最近 %d 根%s上没有出过指标信号。" % (name, RECENT_BARS, word), True)

    if info.get("side") != "watch" and (info.get("side") in SPOKEN or info.get("label")):
        add("分档", "%s现在是「%s」，因为%s。" % (
            name, info.get("label") or LABELS.get(info["side"], info["side"]), info["reason"]), True)

    # 「大盘资金进场」：趋势线是多少，主力是在进还是在撤，大盘资金是在进还是在撤（两半总有一半是 0，只说不是 0 的那半）；
    # 它自己的信号（准备现金、买入股票、见顶清仓）此刻成立着的说“指标上算……”
    dp = {key: t.get("大盘资金进场.%s" % key) for key in ("趋势线", "主力进", "主力撤", "大盘资金进场", "大盘资金撤走")}
    if dp["趋势线"] is not None:
        parts = ["趋势线 %s" % _num(dp["趋势线"], 1)]
        for plus, minus in (("主力进", "主力撤"), ("大盘资金进场", "大盘资金撤走")):
            side = plus if dp[plus] else minus if dp[minus] else ""
            if side:
                parts.append("%s %s" % (side, _dec(abs(dp[side]))))
        held = held_of("大盘资金进场")
        add("大盘资金进场", "%s的大盘资金进场：%s%s。" % (
            name, "，".join(parts), "，指标上算" + "、".join(held) if held else ""), bool(held))

    # 基本数据（换手率、成交额、量比）：最新一天的数，有哪个说哪个；换手率和量比在哪个区间、它们的信号此刻成立着的也说
    # （成交额的“新高”也是）。这三项永远按日线算，解释也按日线说
    parts = []
    if t.get("成交额.成交额") is not None:
        amount = t["成交额.成交额"]
        parts.append("成交 %s 亿" % _tidy(amount) if amount >= 1 else "成交 %s 万" % _num(amount * 10000, 0))
    if t.get("换手率.换手率") is not None:
        parts.append("换手率 %s%%" % _tidy(t["换手率.换手率"]))
    if t.get("量比.量比") is not None:
        parts.append("量比 %s" % _tidy(t["量比.量比"]))
    if parts:
        notes = [text for text in (explain.reading(ind, t, flags, "day") for ind in indicators.BASIC) if text] if explain_on else []
        if not notes and any(label.rsplit("·", 1)[0] in indicators.BASIC for label in flags):
            notes = ["指标上算" + "、".join(label.rsplit("·", 1)[1] for label in flags if label.rsplit("·", 1)[0] in indicators.BASIC)]
        add("基本数据", "%s最新一天%s%s。" % (
            name, "，".join(parts), "，" + "，".join(notes) if notes else ""), bool(notes))

    # 其余的指标（涨跌幅、自己添加的……）没有专门的句子：报它最新的数值输出线，内置指标再接一句它此刻说明什么，
    # 自己添加的、解释关着的只在信号成立着时说“指标上算……”
    mine = [key.split(".", 1)[0] for key in t
            if key not in ("close", "量能.比") and key.split(".", 1)[0] not in TECH + ("大盘资金进场",) + indicators.BASIC]
    for ind in dict.fromkeys(mine):
        pairs = ["%s = %.3g" % (key.split(".", 1)[1], value) for key, value in t.items() if key.startswith(ind + ".")]
        extra, analysis = tail(ind)
        gap = " " if ind[:1].isascii() else ""            # “贵州茅台的 MACD”“贵州茅台的 ATR”：英文名的前面空一格，中文名的不空
        add(ind, "%s的%s%s：%s%s。" % (name, gap, ind, "、".join(pairs[:OUTPUTS_MAX]), extra), analysis)
    return out


def _pick(mon, stamp, candidates, window):
    """candidates: [(key, 这句话)]，排在前面的优先。window 秒内说过的先不挑；都说过就挑最久没说的那句。"""
    fresh = [x for x in candidates if stamp - mon.said.get(x[0], 0) > window]
    best = min(fresh or candidates, key=lambda x: mon.said.get(x[0], 0))
    mon.said[best[0]] = stamp
    return best


def chat(mon, now):
    """挑一句现在说的话，返回 (key, 这句话, 是不是分析)；自选库里一只都算不出来才是 None。分析的那句小猫说完要带风险提示。

    轮着来：盘面 → 一只自选的技术面 → 下一只 → ……转完一圈再从盘面说起；同一只每轮换一个角度（均线、MACD、KDJ……），
    盘面也每轮换一句。最新这根 K 线上刚出的指标信号先说，和别的话隔句穿插，同一个信号只提一次，也不占盘面那一句。
    盘中、午休、收盘后、周末都是这一套，数字都取自最新那根 K 线。内置解释开不开看引擎的 explain_on（「设置」页）。
    同一句话短时间内不重复；都说过的时候就挑最久没说的那句——到点必有词。"""
    stamp = now.timestamp()
    watch = [w for w in mon.store.watchlist() if mon.classes.get(w["symbol"])]
    if not watch:
        return None
    turn = getattr(mon, "chat_turn", 0)
    market = market_notes(mon, getattr(mon, "trading_today", lambda now: True)(now))
    round_no, pos = divmod(turn, len(watch) + 1)

    if pos and turn % 2 == 1:                       # 单数句、又轮不到盘面：这一句先说最新 K 线上刚出的指标信号
        events = []
        for item in watch:
            name = item.get("name") or item["symbol"]
            for row in mon.classes[item["symbol"]].get("last") or []:
                key = (item["symbol"], row["text"])     # 文字里带着日期：同一只的同一天出的信号，说过就不再提
                if row.get("fresh") and key not in mon.said:
                    events.append((key, _event_line(name, row.get("mark") or row["label"], row.get("period", "day"), row.get("forming")), True))
        if events:
            return _pick(mon, stamp, events, 0)

    fillers = [(("闲话", i), text, False) for i, text in enumerate(FILLERS)]
    if turn % FILLER_EVERY == FILLER_EVERY - 1:
        unsaid = [x for x in fillers if stamp - mon.said.get(x[0], 0) > FILLER_SECONDS]
        if unsaid:
            return _pick(mon, stamp, unsaid, FILLER_SECONDS)

    if not pos and market:                           # 每一圈的头一句说盘面，一圈换一句
        at = round_no % len(market)
        return _pick(mon, stamp, market[at:] + market[:at], LINE_SECONDS)
    item = watch[pos - 1]
    explain_on = getattr(mon, "explain_on", lambda: True)()
    facts = _facts(item["symbol"], item.get("name") or item["symbol"], mon.classes[item["symbol"]],
                   periods.periods_of(mon.signal_mode())[0], explain_on)
    if facts:
        at = round_no % len(facts)
        return _pick(mon, stamp, facts[at:] + facts[:at], LINE_SECONDS)
    if market:
        return _pick(mon, stamp, market, LINE_SECONDS)
    return _pick(mon, stamp, fillers, FILLER_SECONDS)
