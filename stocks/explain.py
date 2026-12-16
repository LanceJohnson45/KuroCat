"""内置解释：每个内置指标，拿它此刻的数值和成立着的信号，说一句它说明什么。

小猫唠嗑说技术面时用（narrative._facts，「设置」页里的“内置解释”开关管着），发给 AI 解读的数据里也带上。
只讲指标自己的含义——位置、强弱、在哪个区间——不预测涨跌，不给买卖建议；信号成立着的时候说“指标上算……：……”。
自己添加的指标没有内置解释（这儿不认识它，reading 给空串），交给 AI。
"""
import periods


def _n(value, digits=1):
    return ("%." + str(digits) + "f") % value


# 每个内置指标的每个信号说明什么（“指标上算 X：”冒号后面的那句），按公式里的先后。
# {u} 是“日 / 周 / 月”（按周线算时说“周”），{b} 是“这根日线 / 这根周线”
SIGNALS = {
    "量能": {"倍量": "成交量是前一根 5 {u}均量的两倍以上，量能明显放大",
             "缩量": "成交量不到前一根 5 {u}均量的一半，交投清淡",
             "放量上涨": "放量收阳，买盘积极"},
    "均线": {"金叉": "5 {u}线上穿了 10 {u}线，短期的平均成本抬到了长期之上",
             "死叉": "5 {u}线下穿了 10 {u}线，短期的平均成本落到了长期之下",
             "站上20日线": "收盘价从下方穿到了 20 {u}线上面",
             "跌破20日线": "收盘价从上面掉到了 20 {u}线下面"},
    "MACD": {"金叉": "DIF 上穿了 DEA，短线由弱转强",
             "死叉": "DIF 下穿了 DEA，短线由强转弱",
             "零轴上金叉": "在零轴上方金叉，强势里的再度转强"},
    "KDJ": {"金叉": "K 上穿了 D，短线转强",
            "死叉": "K 下穿了 D，短线转弱",
            "超卖": "J 跌破了 0，短期跌幅偏大",
            "超买": "J 超过了 100，短期涨幅偏大"},
    "RSI": {"超卖": "RSI6 跌破 20，近期跌得多，指标进了超卖区",
            "超买": "RSI6 超过 80，近期涨得多，指标进了超买区"},
    "BOLL": {"突破上轨": "收盘价上穿了布林上轨，到了通道上沿之外，短线偏强",
             "跌破下轨": "收盘价跌破了布林下轨，到了通道下沿之外，短线偏弱"},
    "涨跌幅": {"大涨": "{b}涨了 5% 以上，涨幅偏大",
               "大跌": "{b}跌了 5% 以上，跌幅偏大",
               "三连阳": "连着三根收阳，短线偏强",
               "三连阴": "连着三根收阴，短线偏弱"},
    "BBI": {"站上BBI": "收盘价上穿了 BBI，从空方一侧到了多方一侧",
            "跌破BBI": "收盘价跌破了 BBI，从多方一侧到了空方一侧"},
    "EXPMA": {"金叉": "12 {u}指数均线上穿了 50 {u}指数均线，短线转强",
              "死叉": "12 {u}指数均线下穿了 50 {u}指数均线，短线转弱"},
    "DMA": {"金叉": "DDD 上穿了 AMA，短期均价和长期均价的差由负转正，短线转强",
            "死叉": "DDD 下穿了 AMA，短期均价和长期均价的差由正转负，短线转弱"},
    "TRIX": {"金叉": "TRIX 上穿了 MATRIX，中长期趋势转强",
             "死叉": "TRIX 下穿了 MATRIX，中长期趋势转弱"},
    "DMI": {"金叉": "PDI 上穿了 MDI，多方力量占了上风",
            "死叉": "PDI 下穿了 MDI，空方力量占了上风"},
    "MTM": {"上穿零轴": "MTM 由负转正，收盘价从比 6 根 K 线前低变成比它高，动量转正",
            "下穿零轴": "MTM 由正转负，收盘价从比 6 根 K 线前高变成比它低，动量转负"},
    "WR": {"超买": "WR 低于 20，收盘价贴近近期的最高价，短期涨幅偏大",
           "超卖": "WR 高于 80，收盘价贴近近期的最低价，短期跌幅偏大"},
    "CCI": {"进强势区": "CCI 上穿了 +100，价格脱离常态区间向上，进了强势区",
            "进弱势区": "CCI 下穿了 -100，价格脱离常态区间向下，进了弱势区"},
    "ROC": {"上穿零轴": "ROC 由负转正，收盘价从比 12 根 K 线前低变成比它高",
            "下穿零轴": "ROC 由正转负，收盘价从比 12 根 K 线前高变成比它低"},
    "PSY": {"超买": "PSY 高于 75，最近 12 根 K 线里涨的占比过高，短期涨幅偏大",
            "超卖": "PSY 低于 25，最近 12 根 K 线里跌的占比过高，短期跌幅偏大"},
    "ARBR": {"人气过旺": "AR 高于 180，开盘以后多方力量一直强于空方，人气过旺",
             "人气不足": "AR 低于 60，开盘以后空方力量强于多方，人气不足"},
    "换手率": {"换手率过高": "换手率超过了门槛，当天成交的股数占流通盘很大一块，多空分歧大"},
    "量比": {"放量": "量比超过 2.5，今天每分钟的成交量是过去 5 日每分钟平均的 2.5 倍以上",
             "缩量": "量比低于 0.5，今天每分钟的成交量不到过去 5 日每分钟平均的一半"},
    "成交额": {"新高": "成交金额是最近 20 {u}里最高的"},
    "BIAS": {},
    "ATR": {},
}


# ---------- 只看数值：此刻在哪个位置、哪个区间（没有数、或者这一段正被成立着的信号说着，就是空串） ----------

def _macd(t, held, unit):
    dif, dea = t.get("MACD.DIF"), t.get("MACD.DEA")
    if dif is None or dea is None:
        return ""
    parts = ["DIF 和 DEA 重合" if dif == dea else "DIF 在 DEA 上方" if dif > dea else "DIF 在 DEA 下方"]
    if dif:
        parts.append("零轴上方" if dif > 0 else "零轴下方")
    if dif == dea:
        parts.append("方向不明")
    elif dif > dea:
        parts.append("多头走势" if dif > 0 else "弱势里的反弹")
    else:
        parts.append("强势里的回调" if dif > 0 else "空头走势")
    return "，".join(parts)


def _kdj(t, held, unit):
    k, d, j = t.get("KDJ.K"), t.get("KDJ.D"), t.get("KDJ.J")
    if None in (k, d, j):
        return ""
    parts = ["K 和 D 重合" if k == d else "K 在 D 上方" if k > d else "K 在 D 下方"]
    if not {"超买", "超卖"} & set(held):
        parts.append("J 在高位区" if j > 80 else "J 在低位区" if j < 20 else "J 在中位区")
    return "，".join(parts)


def _rsi(t, held, period):
    rsi = t.get("RSI.RSI6")
    if rsi is None or {"超买", "超卖"} & set(held):
        return ""
    if rsi >= 50:
        return "在 80 以上的超买区" if rsi > 80 else "在 50 到 80 的偏强区"
    return "在 20 以下的超卖区" if rsi < 20 else "在 20 到 50 的偏弱区"


def _volume(t, held, unit):
    ratio = t.get("量能.比")
    if ratio is None or ratio != ratio:
        return ""
    if {"倍量", "缩量", "放量上涨"} & set(held):
        return ""
    return "比近期的平均量明显大" if ratio >= 1.5 else "和近期的平均量差不多" if ratio > 0.75 else "比近期的平均量小"


def _boll(t, held, unit):
    mid, upper, lower, close = t.get("BOLL.MID"), t.get("BOLL.UPPER"), t.get("BOLL.LOWER"), t.get("close")
    if None in (mid, upper, lower, close):
        return ""
    if close > upper:
        return "收盘价在布林上轨之外，通道上沿的上方，短线偏强"
    if close < lower:
        return "收盘价在布林下轨之外，通道下沿的下方，短线偏弱"
    return "收盘价在布林中轨和上轨之间，通道里偏上的一半" if close >= mid else "收盘价在布林中轨和下轨之间，通道里偏下的一半"


def _pct(t, held, unit):
    pct = t.get("涨跌幅.涨幅")
    if pct is None or {"大涨", "大跌"} & set(held):
        return ""
    bar = "这根%s" % periods.LABEL[unit]
    return "%s上涨" % bar if pct > 0 else "%s下跌" % bar if pct < 0 else "%s平盘" % bar


def _bbi(t, held, unit):
    value, close = t.get("BBI.BBI"), t.get("close")
    if value is None or close is None:
        return ""
    return "收盘价在 BBI 上方，指标偏多" if close > value else "收盘价在 BBI 下方，指标偏空" if close < value else "收盘价和 BBI 重合"


def _pair(fast, slow, above, below, same):
    if fast is None or slow is None:
        return ""
    return above if fast > slow else below if fast < slow else same


def _expma(t, held, unit):
    return _pair(t.get("EXPMA.EXPMA12"), t.get("EXPMA.EXPMA50"), "快线（12）在慢线（50）上方，短线均价高于长线，偏多",
                 "快线（12）在慢线（50）下方，短线均价低于长线，偏空", "快慢线重合，方向不明")


def _dma(t, held, unit):
    return _pair(t.get("DMA.DDD"), t.get("DMA.AMA"), "DDD 在 AMA 上方，短期均价高于长期均价，偏多",
                 "DDD 在 AMA 下方，短期均价低于长期均价，偏空", "DDD 和 AMA 重合，方向不明")


def _trix(t, held, unit):
    return _pair(t.get("TRIX.TRIX"), t.get("TRIX.MATRIX"), "TRIX 在 MATRIX 上方，中长期趋势偏多",
                 "TRIX 在 MATRIX 下方，中长期趋势偏空", "TRIX 和 MATRIX 重合，方向不明")


def _dmi(t, held, unit):
    pdi, mdi, adx = t.get("DMI.PDI"), t.get("DMI.MDI"), t.get("DMI.ADX")
    if pdi is None or mdi is None:
        return ""
    parts = ["多方力量强于空方" if pdi > mdi else "空方力量强于多方" if pdi < mdi else "多空力量相当"]
    if adx is not None:
        parts.append("ADX 在 25 以上，趋势比较强" if adx >= 25 else "ADX 在 20 以下，趋势比较弱" if adx < 20 else "ADX 在 20 到 25 之间，趋势不强不弱")
    return "，".join(parts)


def _mtm(t, held, unit):
    mtm = t.get("MTM.MTM")
    if mtm is None:
        return ""
    return ("MTM 在零轴上方，收盘价比 6 根 K 线前高，动量为正" if mtm > 0 else
            "MTM 在零轴下方，收盘价比 6 根 K 线前低，动量为负" if mtm < 0 else "MTM 在零轴上")


def _roc(t, held, unit):
    roc = t.get("ROC.ROC")
    if roc is None:
        return ""
    return ("ROC 在零轴上方，收盘价比 12 根 K 线前高" if roc > 0 else
            "ROC 在零轴下方，收盘价比 12 根 K 线前低" if roc < 0 else "ROC 在零轴上")


def _wr(t, held, unit):
    wr = t.get("WR.WR")
    if wr is None or wr != wr:
        return ""
    if {"超买", "超卖"} & set(held):
        return ""
    return "WR 在 20 到 50 之间，收盘价在近期区间的上半部分" if wr < 50 else "WR 在 50 到 80 之间，收盘价在近期区间的下半部分"


def _bias(t, held, period):
    fast, unit = t.get("BIAS.BIAS1"), periods.MARK[period]
    if fast is None:
        return ""
    if fast > 5:
        return "6 %s乖离率在 5%% 以上，收盘价比 6 %s均线高出较多" % (unit, unit)
    if fast < -5:
        return "6 %s乖离率在 -5%% 以下，收盘价比 6 %s均线低出较多" % (unit, unit)
    if fast > 0:
        return "收盘价在 6 %s均线上方，乖离为正" % unit
    return "收盘价在 6 %s均线下方，乖离为负" % unit if fast < 0 else "收盘价贴着 6 %s均线" % unit


def _cci(t, held, unit):
    cci = t.get("CCI.CCI")
    if cci is None:
        return ""
    if {"进强势区", "进弱势区"} & set(held):
        return ""
    if cci > 100:
        return "CCI 在 +100 以上，强势区"
    return "CCI 在 -100 以下，弱势区" if cci < -100 else "CCI 在 -100 到 +100 之间，常态区"


def _psy(t, held, unit):
    psy = t.get("PSY.PSY")
    if psy is None or {"超买", "超卖"} & set(held):
        return ""
    return "最近 12 根 K 线里涨的比跌的多，多方占优" if psy >= 50 else "最近 12 根 K 线里跌的比涨的多，空方占优"


def _arbr(t, held, unit):
    ar = t.get("ARBR.AR")
    if ar is None or {"人气过旺", "人气不足"} & set(held):
        return ""
    return "AR 在 100 以上，人气偏旺" if ar >= 100 else "AR 在 100 以下，人气偏淡"


def _atr(t, held, unit):
    atr, close = t.get("ATR.ATR"), t.get("close")
    if not atr or not close:
        return ""
    share = atr / close * 100
    text = "波动大" if share >= 4 else "波动中等" if share >= 2 else "波动不大" if share >= 1 else "波动很小"
    return "近 14 根 K 线的平均波幅约是股价的 %s%%，%s" % (_n(share), text)


def _turnover(t, held, unit):
    value = t.get("换手率.换手率")
    if value is None or "换手率过高" in held:
        return ""
    if value >= 7:
        return "换手率在 7% 以上，交投活跃"
    return "换手率在 3% 以上，交投比较活跃" if value >= 3 else "换手率在 3% 以下，交投平稳"


def _ratio(t, held, unit):
    value = t.get("量比.量比")
    if value is None or value != value or {"放量", "缩量"} & set(held):
        return ""
    if value >= 1.5:
        return "今天的量比过去 5 日同时段的平均明显大"
    return "和过去 5 日同时段的平均差不多" if value > 0.67 else "比过去 5 日同时段的平均小"


STATE = {"MACD": _macd, "KDJ": _kdj, "RSI": _rsi, "量能": _volume, "BOLL": _boll, "涨跌幅": _pct, "BBI": _bbi,
         "EXPMA": _expma, "DMA": _dma, "TRIX": _trix, "DMI": _dmi, "MTM": _mtm, "ROC": _roc, "WR": _wr,
         "BIAS": _bias, "CCI": _cci, "PSY": _psy, "ARBR": _arbr, "ATR": _atr, "换手率": _turnover, "量比": _ratio}
# 没有只看数值的那一句的：均线（位置和排列由 narrative 自己的句子说着）、成交额（只有一个“新高”信号）


def held_signals(name, flags):
    """flags（“指标·信号”的名单）里属于这个指标的信号，按公式里的先后。"""
    return [signal for signal in SIGNALS.get(name, ()) if "%s·%s" % (name, signal) in flags]


def state(name, t, flags=(), period="day"):
    """只看数值：这个内置指标此刻在哪个位置、哪个区间，一句话；说不出（没有数、不是内置指标）就是空串。"""
    if name not in SIGNALS or name not in STATE:
        return ""
    return STATE[name](t or {}, held_signals(name, flags or ()), period)


def meanings(name, flags=(), period="day"):
    """这个内置指标此刻成立着的信号各说明什么：“指标上算超买：J 超过了 100，短期涨幅偏大”。没有就是空串。"""
    words = {"u": periods.MARK[period], "b": "这根%s" % periods.LABEL[period]}
    held = ["指标上算%s：%s" % (signal, SIGNALS[name][signal].format(**words)) for signal in held_signals(name, flags)]
    return "、".join(held)


def reading(name, t, flags=(), period="day"):
    """这个内置指标此刻说明什么：先说数值上的位置、区间，再说成立着的信号各是什么意思；两句用逗号连着。"""
    return "，".join(x for x in (state(name, t, flags, period), meanings(name, flags, period)) if x)
