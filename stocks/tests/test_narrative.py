"""小猫说什么（narrative.py）：档的说法、播报和招呼里不再报先观望、大盘的概况、唠嗑的技术面和轮换。
用的是编出来的 K 线和真的指标计算器，不联网，不碰 data/。"""
import datetime as dt
import unittest

import indicators
import narrative
import quotes
from bars import Quote
from formula_lang import Bars

A, B, C, INDEX = "sh600519", "sz000001", "sz002199", "sh000001"
LIBRARY = {ind["name"]: ind for ind in indicators.BUILTIN + [indicators.DP_SEED]}   # 和装好以后的指标库一样
NOW = dt.datetime(2026, 12, 10, 10, 0)


def weekdays(count, end):
    out = []
    while len(out) < count:
        if end.weekday() < 5:
            out.append(end.isoformat())
        end -= dt.timedelta(days=1)
    return out[::-1]


DATES = weekdays(120, dt.date(2026, 12, 10))
N = len(DATES)


def rows(closes, opens, volumes):
    return [quotes.Bar(date, o, max(o, c), min(o, c), c, v) for date, o, c, v in zip(DATES, opens, closes, volumes)]


def evaluator(bars, library=None):
    return indicators.Evaluator(library if library is not None else LIBRARY, Bars.from_rows(bars))


def quote(symbol, name, price, prev):
    return Quote(symbol=symbol, name=name, price=price, prev_close=prev, price_text="%.2f" % price, date="20261210",
                 pct=(price / prev - 1) * 100, time="10:00:00", open=0.0, high=0.0, low=0.0, volume=0.0)


def watch(*pairs):
    return [{"symbol": s, "name": n} for s, n in pairs]


class FakeMon:
    """给 narrative 用的假引擎：自选、分档、报价、大盘、现在哪种做法、说到第几句了。"""

    def __init__(self, classes=None, quotes=None, market=None, mode="short"):
        self.classes, self.last_quotes, self.market = classes or {}, quotes or {}, market or {}
        self.said, self.chat_turn, self.mode = {}, 0, mode
        self.items, self.store = [], self

    def watchlist(self):
        return self.items

    def signal_mode(self):
        return self.mode

    def watching(self, now=None):
        return True

    def trading_today(self, now=None):
        return True


UP_CLOSES = [100 + 0.3 * i + 0.004 * i * i for i in range(N)]                       # 越涨越快：收盘价在所有均线上方
UP_BARS = rows(UP_CLOSES, [c - 0.2 for c in UP_CLOSES], [1000 + (i % 5) * 300 for i in range(N)])
DOWN_CLOSES = [200 - 0.8 * i for i in range(N)]
DOWN_BARS = rows(DOWN_CLOSES, DOWN_CLOSES, [2000.0] * N)
FLAT_BARS = rows([100.0] * N, [100.0] * N, [1000.0] * N)


class SpeechTests(unittest.TestCase):
    """播报、招呼、汇总：先观望的自选不报。"""

    def test_summary_names_the_three_directions_and_skips_watch(self):
        mon = FakeMon({A: {"side": "buy", "reason": "大盘资金进场·买入股票 今天"},
                       B: {"side": "watch", "reason": "当前没有任何信号"},
                       C: {"side": "reduce", "reason": "大盘资金进场·见顶清仓 昨天"}})
        mon.items = watch((A, "贵州茅台"), (B, "平安银行"), (C, "东晶电子"))
        self.assertEqual(narrative.summary_line(mon), "目前建议买入：贵州茅台；建议减仓：东晶电子。")
        report = narrative.report(mon, NOW)
        self.assertEqual(report[3:-1], [
            "建议买入：贵州茅台（大盘资金进场·买入股票 今天）", "准备入场：暂时没有", "建议减仓：东晶电子（大盘资金进场·见顶清仓 昨天）"])
        self.assertEqual(report[-1], narrative.RISK)
        self.assertNotIn("先观望", " / ".join(report))

    def test_nothing_signalled_is_said_as_nothing(self):
        """三个方向一只都没有：说“没有自选触发信号”，不说“其余先观望”。"""
        mon = FakeMon({A: {"side": "watch", "reason": "当前没有任何信号"}})
        mon.items = watch((A, "贵州茅台"))
        self.assertEqual(narrative.summary_line(mon), "目前没有自选触发信号。")
        self.assertEqual(narrative.greeting(mon), ["我来了，正在盯着 贵州茅台。", "目前没有自选触发信号，有动静我喊你。", narrative.RISK])

    def test_the_same_reason_is_said_once_for_several_stocks(self):
        """播报、复盘里：为什么相同的几只并成一句，免得一句话里同一个原因重复三遍。"""
        reason = "放量突破：量能·放量上涨（2 日内） 今天（盘中未确认）"
        mon = FakeMon({A: {"side": "buy", "reason": reason}, B: {"side": "buy", "reason": reason},
                       C: {"side": "buy", "reason": "大盘资金进场·买入股票 今天"}, INDEX: {"side": "buy", "reason": reason}})
        mon.items = watch((A, "贵州茅台"), (B, "平安银行"), (C, "东晶电子"), (INDEX, "上证指数"))
        self.assertEqual(narrative.report(mon, NOW)[3:-1], [
            "建议买入：贵州茅台、平安银行、上证指数（%s）、东晶电子（大盘资金进场·买入股票 今天）" % reason,
            "准备入场：暂时没有", "建议减仓：暂时没有"])
        self.assertEqual(narrative.mode_report(mon)[2], "建议买入：贵州茅台、平安银行、上证指数（%s）、东晶电子（大盘资金进场·买入股票 今天）" % reason)


class MarketTests(unittest.TestCase):
    """大盘那几句：站没站在 5 日线上方、均线怎么排，都看「均线」指标的输出。"""

    def test_trend_comes_from_the_ma_indicator(self):
        self.assertEqual(narrative.index_trend(evaluator(UP_BARS)), {"ma5": True, "trend": "up"})
        self.assertEqual(narrative.index_trend(evaluator(DOWN_BARS)), {"ma5": False, "trend": "down"})
        self.assertEqual(narrative.index_trend(evaluator(FLAT_BARS)), {"ma5": False, "trend": ""})   # 平的：收盘价没站上，也不算一路排下去
        without = evaluator(UP_BARS, {k: v for k, v in LIBRARY.items() if k != "均线"})
        self.assertEqual(narrative.index_trend(without), {"ma5": None, "trend": ""})                # 指标库里没有「均线」：不下结论

    def test_market_notes(self):
        """盘面的几句：大盘、自选里几涨几跌、领涨领跌、大盘的均线、三个方向的汇总。休市日说“上一个交易日”。"""
        mon = FakeMon({}, {INDEX: quote(INDEX, "上证指数", 3652.71, 3632.0), A: quote(A, "贵州茅台", 101.0, 100.0),
                           B: quote(B, "平安银行", 9.7, 10.0), C: quote(C, "不涨不跌", 5.0, 5.0)}, {"ma5": True, "trend": "up"})
        mon.items = watch((A, "贵州茅台"), (B, "平安银行"), (C, "不涨不跌"))
        notes = {key: text for key, text, _ in narrative.market_notes(mon)}
        self.assertEqual(notes[("组", "大盘")], "大盘（上证指数）3652.71，涨 0.57%，站在 5 日线上方。")
        self.assertEqual(notes[("组", "涨跌")], "自选里今天 1 只涨、1 只跌、1 只平。")
        self.assertEqual(notes[("组", "领涨领跌")], "今天领涨的是贵州茅台，涨 1.00%；领跌的是平安银行，跌 3.00%。")
        self.assertEqual(notes[("组", "大盘均线")], "上证指数的 5 日线在 10 日线上方，10 日线在 20 日线上方。")
        self.assertEqual(notes[("组", "分档")], "目前没有自选触发信号。")
        self.assertEqual(narrative.market_notes(mon, trading=False)[1][1], "自选里上一个交易日 1 只涨、1 只跌、1 只平。")
        mon.market = {"rest": True}                                                  # 休市：大盘那句不说了
        self.assertNotIn(("组", "大盘"), narrative.market_notes(mon))

    def test_review_counts_flat_stocks_too(self):
        """盘后复盘里“几只涨、几只跌”也把平盘的报出来，加起来才是自选的只数。"""
        mon = FakeMon({}, {INDEX: quote(INDEX, "上证指数", 3652.71, 3632.0), A: quote(A, "贵州茅台", 101.0, 100.0),
                           C: quote(C, "不涨不跌", 5.0, 5.0)}, {"ma5": True, "trend": "up"})
        mon.items = watch((A, "贵州茅台"), (C, "不涨不跌"))
        mon.today_hits, mon.next_fetch = {}, lambda now: None
        self.assertEqual(narrative.review(mon, NOW)[2], "今天 1 只涨、0 只跌、1 只平；领涨 贵州茅台 涨 1.00%。")


class FactTests(unittest.TestCase):
    """一只自选的技术面：数字只从指标的输出里拿，“算超买”“算倍量”只看那个指标自己的信号。
    这儿默认按“内置解释关着”算（和 v10 一样只报数字）；开着时长什么样见 ExplainTests。"""

    def facts(self, bars, flags=(), last=(), inds=(), ev=None, period="day", explain_on=False):
        info = {"side": "watch", "reason": "当前没有任何信号", "flags": list(flags), "last": list(last)}
        info["tech"] = narrative.tech(ev or evaluator(bars), inds)
        return {angle: text for (_, angle), text, _ in narrative._facts(A, "贵州茅台", info, period, explain_on)}

    def test_a_rising_stock(self):
        facts, ev = self.facts(UP_BARS), evaluator(UP_BARS)
        self.assertEqual(set(facts), {"均线位置", "均线排列", "MACD", "KDJ", "RSI", "BOLL", "量能", "最近的信号"})
        self.assertEqual(facts["均线位置"], "贵州茅台的收盘价站在 5、10、20、60 日线上方。")
        self.assertEqual(facts["均线排列"], "贵州茅台的 5 日线在 10 日线上方，10 日线又在 20 日线上方，多头排列。")
        macd = ev.result("MACD").outputs
        self.assertEqual(facts["MACD"], "贵州茅台的 MACD：DIF %s、DEA %s。" % (narrative._dec(macd["DIF"][-1]), narrative._dec(macd["DEA"][-1])))
        self.assertEqual(facts["量能"], "贵州茅台这根日线的量是 5 日均量的 %.1f 倍。" % narrative._volume_ratio(ev))
        self.assertEqual(facts["最近的信号"], "贵州茅台最近 10 根日线上没有出过指标信号。")      # 没有信号记录：如实说没有，不自己编

    def test_a_falling_stock(self):
        facts = self.facts(DOWN_BARS)
        self.assertEqual(facts["均线位置"], "贵州茅台的收盘价压在 5、10、20、60 日线下方。")
        self.assertEqual(facts["均线排列"], "贵州茅台的 5 日线在 10 日线下方，10 日线又在 20 日线下方，空头排列。")
        self.assertEqual(facts["BOLL"], "贵州茅台的收盘价在布林中轨（%.2f）和下轨之间。" % evaluator(DOWN_BARS).result("BOLL").outputs["MID"][-1])

    def test_flat_bars(self):
        facts = self.facts(FLAT_BARS)
        self.assertEqual(facts["均线位置"], "贵州茅台的收盘价正好压在 5、10、20、60 日线上。")
        self.assertEqual(facts["均线排列"], "贵州茅台的 5 日线和 10 日线重合，10 日线又和 20 日线重合，均线缠在一起。")
        self.assertEqual(facts["MACD"], "贵州茅台的 MACD：DIF 0.000、DEA 0.000。")
        self.assertNotIn("KDJ", facts)                                               # 平的 K 线上 KDJ 算不出来（0 除以 0）：就没有那一句
        self.assertNotIn("RSI", facts)

    def test_states_come_from_the_indicator_signals_not_thresholds(self):
        """“算超买”“算超卖”“算倍量”只看指标自己的信号，解释关着的时候只说“指标上算……”，不在这里另设阈值读数字。"""
        facts = self.facts(UP_BARS, flags=["KDJ·超买", "RSI·超卖", "量能·倍量"])
        self.assertTrue(facts["KDJ"].endswith("，指标上算超买。"))
        self.assertTrue(facts["RSI"].endswith("，指标上算超卖。"))
        self.assertTrue(facts["量能"].endswith("倍，指标上算倍量。"))
        self.assertNotIn("K 在 D", facts["KDJ"])
        facts = self.facts(UP_BARS, flags=["KDJ·超卖", "量能·缩量", "量能·放量上涨"])
        self.assertTrue(facts["KDJ"].endswith("，指标上算超卖。"))
        self.assertTrue(facts["量能"].endswith("倍，指标上算缩量、放量上涨。"))       # 两个都成立：都说
        self.assertTrue(self.facts(UP_BARS)["KDJ"].endswith("J 100.0。"))              # 没有信号成立：只有数字

    def test_missing_indicators_make_fewer_sentences(self):
        """指标库里没有的指标，就没有那一句；自己添加的指标报它最新的输出值。"""
        library = {k: v for k, v in LIBRARY.items() if k in ("均线", "KDJ")}
        library["主力"] = {"name": "主力", "source": "主力进:EMA(CLOSE,3)-EMA(CLOSE,10),NODRAW;\n主力撤:0.5,NODRAW;\n买:CLOSE>OPEN,NODRAW;"}
        ev = evaluator(UP_BARS, library)
        facts = self.facts(UP_BARS, inds=["主力", "均线", "KDJ"], ev=ev)
        self.assertEqual(set(facts), {"均线位置", "均线排列", "KDJ", "最近的信号", "主力"})
        self.assertTrue(facts["主力"].startswith("贵州茅台的主力：主力进 = %.3g、主力撤 = 0.5" % ev.result("主力").outputs["主力进"][-1]))
        self.assertNotIn("买 = ", facts["主力"])                                   # 结果是真是假的输出线是它自己的信号：不念成 0 / 1
        held = self.facts(UP_BARS, flags=["主力·买"], inds=["主力", "均线", "KDJ"], ev=ev)
        self.assertTrue(held["主力"].endswith("主力撤 = 0.5，指标上算买。"))

    def test_other_indicators_read_their_outputs(self):
        """没有专门句子的指标只念数值输出线；「大盘资金进场」说趋势线、主力进还是撤、大盘资金进还是撤。"""
        ev = evaluator(UP_BARS)
        facts = self.facts(UP_BARS, flags=["涨跌幅·大涨"], inds=["涨跌幅"], ev=ev)
        self.assertEqual(facts["涨跌幅"], "贵州茅台的涨跌幅：涨幅 = %.3g，指标上算大涨。" % ev.result("涨跌幅").outputs["涨幅"][-1])
        self.assertNotIn("大涨 = ", facts["涨跌幅"])                                # 不念“大涨 = 0”
        line = self.facts(UP_BARS, inds=["大盘资金进场"], ev=ev)["大盘资金进场"]   # 测试里没有对应大盘：只说趋势线和主力
        trend = ev.result("大盘资金进场").outputs["趋势线"][-1]
        self.assertTrue(line.startswith("贵州茅台的大盘资金进场：趋势线 %s，主力" % narrative._num(trend, 1)), line)
        self.assertEqual(line.count("大盘资金"), 1)
        rising = [3000.0 + 5 * i for i in range(N)]
        ev = indicators.Evaluator(LIBRARY, Bars.from_rows(UP_BARS, index_rows=rows(rising, rising, [1.0] * N)))
        facts = self.facts(UP_BARS, flags=["大盘资金进场·买入股票"], inds=["大盘资金进场"], ev=ev)
        dp = ev.result("大盘资金进场").outputs
        self.assertTrue(facts["大盘资金进场"].startswith("贵州茅台的大盘资金进场：趋势线 %s，" % narrative._num(dp["趋势线"][-1], 1)))
        for name in ("主力进", "主力撤", "大盘资金进场", "大盘资金撤走"):         # 两半里不是 0 的那半，带着它的值
            if dp[name][-1]:
                self.assertIn("%s %s" % (name, narrative._dec(abs(dp[name][-1]))), facts["大盘资金进场"])
        self.assertTrue(facts["大盘资金进场"].endswith("，指标上算买入股票。"))
        self.assertNotIn(" = ", facts["大盘资金进场"])

    def test_period_and_class_follow_the_mode(self):
        """做中长线按周线说；归在三个方向里的，多说一句为什么；有最近的信号就报出来。"""
        facts = self.facts(UP_BARS, period="week")
        self.assertEqual(facts["均线位置"], "贵州茅台的收盘价站在 5、10、20、60 周线上方。")
        self.assertEqual(facts["最近的信号"], "贵州茅台最近 10 根周线上没有出过指标信号。")
        info = {"side": "buy", "reason": "大盘资金进场·买入股票 本周（盘中未确认）", "flags": [], "tech": {}, "last": [
            {"text": "KDJ·金叉 12-07当周", "fresh": False, "holding": False, "period": "week"}]}
        facts = {angle: text for (_, angle), text, _ in narrative._facts(A, "贵州茅台", info, "week", False)}
        self.assertEqual(facts["分档"], "贵州茅台现在是「建议买入」，因为大盘资金进场·买入股票 本周（盘中未确认）。")
        self.assertEqual(facts["最近的信号"], "贵州茅台最近的信号：KDJ·金叉 12-07当周。")


class ExplainTests(unittest.TestCase):
    """「设置」页里的“内置解释”开着：每个内置指标报完数字，再接一句它此刻说明什么（explain.py）。"""

    def lines(self, bars, flags=(), inds=(), ev=None, period="day"):
        info = {"side": "watch", "reason": "当前没有任何信号", "flags": list(flags), "last": []}
        info["tech"] = narrative.tech(ev or evaluator(bars), inds)
        return {angle: (text, analysis) for (_, angle), text, analysis in narrative._facts(A, "贵州茅台", info, period, True)}

    def test_a_rising_stock_gets_a_reading_after_the_numbers(self):
        lines = self.lines(UP_BARS)
        self.assertTrue(lines["MACD"][0].startswith("贵州茅台的 MACD：DIF "), lines["MACD"])
        self.assertTrue(lines["MACD"][0].endswith("，DIF 在 DEA 上方，零轴上方，多头走势。"))     # 越涨越快的行情：多头走势
        self.assertEqual(lines["RSI"][0], "贵州茅台的 RSI6 是 100.0，在 80 以上的超买区。")
        self.assertEqual(lines["KDJ"][0], "贵州茅台的 KDJ：K 100.0、D 100.0、J 100.0，K 和 D 重合，J 在高位区。")
        self.assertEqual(lines["量能"][0], "贵州茅台这根日线的量是 5 日均量的 %.1f 倍，和近期的平均量差不多。" % narrative._volume_ratio(evaluator(UP_BARS)))
        self.assertEqual(lines["BOLL"][0], "贵州茅台的收盘价在布林中轨（180.94）和上轨之间。")     # 位置自己的句子里说了，不再重复

    def test_a_falling_stock_and_flat_bars(self):
        lines = self.lines(DOWN_BARS)
        self.assertTrue(lines["MACD"][0].endswith("，DIF 在 DEA 下方，零轴下方，空头走势。"))
        flat = self.lines(FLAT_BARS)
        self.assertEqual(flat["MACD"][0], "贵州茅台的 MACD：DIF 0.000、DEA 0.000，DIF 和 DEA 重合，方向不明。")
        self.assertEqual(flat["量能"][0], "贵州茅台这根日线的量是 5 日均量的 1.0 倍，和近期的平均量差不多。")

    def test_held_signals_say_what_they_mean(self):
        """信号成立着：“指标上算超买：J 超过了 100，短期涨幅偏大”；信号自己说清了，同一件事的区间那句就不再说。"""
        lines = self.lines(UP_BARS, flags=["KDJ·超买", "RSI·超买", "量能·倍量", "均线·金叉", "BOLL·突破上轨"])
        self.assertEqual(lines["KDJ"][0], "贵州茅台的 KDJ：K 100.0、D 100.0、J 100.0，K 和 D 重合，指标上算超买：J 超过了 100，短期涨幅偏大。")
        self.assertEqual(lines["RSI"][0], "贵州茅台的 RSI6 是 100.0，指标上算超买：RSI6 超过 80，近期涨得多，指标进了超买区。")
        self.assertTrue(lines["量能"][0].endswith("倍，指标上算倍量：成交量是前一根 5 日均量的两倍以上，量能明显放大。"))
        self.assertTrue(lines["均线位置"][0].endswith("日线上方，指标上算金叉：5 日线上穿了 10 日线，短期的平均成本抬到了长期之上。"),
                        lines["均线位置"])                                            # 均线、布林也补上成立着的信号
        self.assertTrue(lines["BOLL"][0].endswith("和上轨之间，指标上算突破上轨：收盘价上穿了布林上轨，到了通道上沿之外，短线偏强。"))

    def test_weekly_words(self):
        """做中长线：解释里的“日”说成“周”。"""
        lines = self.lines(UP_BARS, flags=["均线·金叉", "量能·倍量"], period="week")
        self.assertIn("指标上算金叉：5 周线上穿了 10 周线", lines["均线位置"][0])
        self.assertIn("前一根 5 周均量的两倍以上", lines["量能"][0])

    def test_other_builtins_and_the_basic_data(self):
        """没有专门句子的内置指标也接一句；基本数据三项按日线解释；自己添加的指标没有内置解释。"""
        ev = evaluator(UP_BARS)
        lines = self.lines(UP_BARS, inds=["涨跌幅", "BBI", "ATR", "BIAS"], ev=ev)
        self.assertTrue(lines["涨跌幅"][0].endswith("涨幅 = %.3g，这根日线上涨。" % ev.result("涨跌幅").outputs["涨幅"][-1]), lines["涨跌幅"])
        self.assertTrue(lines["BBI"][0].endswith("，收盘价在 BBI 上方，指标偏多。"), lines["BBI"])
        self.assertTrue(lines["BIAS"][0].endswith("，收盘价在 6 日均线上方，乖离为正。"), lines["BIAS"])
        self.assertRegex(lines["ATR"][0], r"，近 14 根 K 线的平均波幅约是股价的 \d+(\.\d)?%，波动(很小|不大|中等|大)。$")
        t = {"close": 10.0, "换手率.换手率": 0.8, "量比.量比": 1.1, "成交额.成交额": 1.2}
        self.assertEqual(narrative._facts(A, "贵州茅台", {"side": "watch", "flags": [], "tech": t, "last": []}, "day", True)[-1][1],
                         "贵州茅台最新一天成交 1.2 亿，换手率 0.8%，量比 1.1，换手率在 3% 以下，交投平稳，和过去 5 日同时段的平均差不多。")
        self.assertEqual(narrative._facts(A, "贵州茅台", {"side": "watch", "flags": [], "tech": t, "last": []}, "week", True)[-1][1],
                         "贵州茅台最新一天成交 1.2 亿，换手率 0.8%，量比 1.1，换手率在 3% 以下，交投平稳，和过去 5 日同时段的平均差不多。")   # 周线做法下，这三项还是按日线解释
        mine = {"主力": {"name": "主力", "source": "主力进:EMA(CLOSE,3)-EMA(CLOSE,10),NODRAW;\n买:CLOSE>OPEN,NODRAW;", "desc": ""}}
        ev = indicators.Evaluator(mine, Bars.from_rows(UP_BARS))
        self.assertTrue(self.lines(UP_BARS, flags=["主力·买"], inds=["主力"], ev=ev)["主力"][0].endswith("，指标上算买。"))   # 自己添加的：没有内置解释

    def test_analysis_lines_are_marked(self):
        """哪些话算分析（说完要带风险提示）：读位置、强弱、分档、信号的算；只报数字的不算。解释关着时只报数字的指标不算。"""
        lines = self.lines(UP_BARS)
        self.assertEqual({angle for angle, (_, analysis) in lines.items() if analysis},
                         {"均线位置", "均线排列", "MACD", "KDJ", "RSI", "BOLL", "量能", "最近的信号"})
        info = {"side": "buy", "reason": "大盘资金进场·买入股票 今天", "flags": [], "last": [], "tech": narrative.tech(evaluator(UP_BARS))}
        off = {angle: analysis for (_, angle), _, analysis in narrative._facts(A, "贵州茅台", info, "day", False)}
        self.assertEqual({angle for angle, analysis in off.items() if analysis}, {"均线位置", "均线排列", "BOLL", "最近的信号", "分档"})
        on = {angle: analysis for (_, angle), _, analysis in narrative._facts(A, "贵州茅台", info, "day", True)}
        self.assertTrue(all(on.values()), on)                    # 解释开着：每一句都在读指标、下判断


class RiskTests(unittest.TestCase):
    """风险提示：每一段话的末尾都有；唠嗑里分析的话带、只报数字的不带。"""

    def test_the_line(self):
        self.assertEqual(narrative.RISK, "技术分析不代表未来收益，股市有风险，入市需谨慎")
        self.assertEqual(len(narrative.RISK), 23)                # 一条气泡放得下（24 个字）

    def test_every_speech_ends_with_it(self):
        mon = FakeMon({A: {"side": "buy", "reason": "大盘资金进场·买入股票 今天"}})
        mon.items, mon.today_hits, mon.next_fetch = watch((A, "贵州茅台")), {}, lambda now: None
        for lines in (narrative.report(mon, NOW), narrative.greeting(mon), narrative.mode_report(mon),
                      narrative.pre_open(mon, NOW), narrative.review(mon, NOW)):
            self.assertEqual(lines[-1], narrative.RISK)
            self.assertEqual(lines.count(narrative.RISK), 1)

    def test_chat_says_whether_the_line_is_analysis(self):
        mon = FakeMon({A: {"side": "watch", "reason": "当前没有任何信号", "flags": [], "last": [],
                           "tech": narrative.tech(evaluator(UP_BARS))}}, {INDEX: quote(INDEX, "上证指数", 3652.71, 3632.0)},
                      {"ma5": True, "trend": "up"})
        mon.items = watch((A, "贵州茅台"))
        seen = {}
        for turn in range(30):
            mon.chat_turn = turn
            found = narrative.chat(mon, NOW)
            seen[found[1]] = found[2]
        self.assertTrue(seen["大盘（上证指数）3652.71，涨 0.57%，站在 5 日线上方。"] is False)     # 只报盘面的数：不带
        self.assertTrue(seen["上证指数的 5 日线在 10 日线上方，10 日线在 20 日线上方。"])            # 读大盘的走势：带
        macd = next(line for line in seen if line.startswith("贵州茅台的 MACD"))
        self.assertTrue(seen[macd])                                                               # 内置解释开着：MACD 那句在读位置、强弱
        self.assertTrue(seen["贵州茅台最近 10 根日线上没有出过指标信号。"])
        self.assertTrue(all(flag is False for line, flag in seen.items() if line in narrative.FILLERS))


class ChatTests(unittest.TestCase):
    """唠嗑：盘面 → 一只 → 下一只 → ……转完一圈再从盘面说起；每句都有词；新出的指标信号先说。"""

    def mon(self, classes=None):
        mon = FakeMon(classes if classes is not None else {
            A: {"side": "buy", "reason": "大盘资金进场·买入股票 今天", "flags": [], "last": [], "tech": narrative.tech(evaluator(UP_BARS))},
            B: {"side": "watch", "reason": "当前没有任何信号", "flags": [], "last": [], "tech": narrative.tech(evaluator(DOWN_BARS))}},
            {INDEX: quote(INDEX, "上证指数", 3652.71, 3632.0), A: quote(A, "贵州茅台", 190.0, 180.0), B: quote(B, "平安银行", 104.8, 110.0)},
            {"ma5": True, "trend": "up"})
        mon.items = watch((A, "贵州茅台"), (B, "平安银行"))
        return mon

    def test_rotation(self):
        mon, lines = self.mon(), []
        for _ in range(40):
            lines.append(narrative.chat(mon, NOW)[1])
            mon.chat_turn += 1
        self.assertEqual(len(lines), 40)
        self.assertTrue(all(lines))
        self.assertGreater(len(set(lines)), 20)                                      # 不是翻来覆去那几句
        self.assertTrue(lines[0].startswith("大盘（上证指数）3652.71"))              # 每一圈的头一句说盘面，一圈换一句
        self.assertTrue(lines[1].startswith("贵州茅台") and lines[2].startswith("平安银行"))   # 然后一只一句技术面
        self.assertTrue(lines[3].startswith("自选里今天 1 只涨、1 只跌"))              # 第二圈的盘面换了说法
        self.assertTrue(lines[4].startswith("贵州茅台") and lines[4] != lines[1])      # 同一只换一个角度
        self.assertTrue(any(x in narrative.FILLERS for x in lines))                   # 隔几句插一句闲话

    def test_a_fresh_signal_is_mentioned_once_between_other_lines(self):
        """最新这根 K 线上刚出的指标信号先说；同一个信号（这只、这天的）只提一次，和盘面、技术面隔句穿插，不占盘面那一句。"""
        mon = self.mon()
        mon.classes[A]["last"] = [{"label": "KDJ·金叉", "mark": "KDJ·金叉", "text": "KDJ·金叉 12-10", "fresh": True, "holding": True,
                                   "forming": True, "period": "day"}]
        self.assertTrue(narrative.chat(mon, NOW)[1].startswith("大盘（上证指数）"))     # 每一圈的头一句还是盘面
        mon.chat_turn = 1
        self.assertEqual(narrative.chat(mon, NOW), ((A, "KDJ·金叉 12-10"), "贵州茅台今天出了 KDJ·金叉（盘中还没收盘）。", True))
        mon.chat_turn = 4
        self.assertTrue(narrative.chat(mon, NOW)[1].startswith("贵州茅台"))             # 提过了：不再提，回到轮换
        mon.classes[A]["last"].append({"label": "RSI·超卖", "mark": "RSI·超卖", "text": "RSI·超卖 12-10", "fresh": True,
                                       "holding": True, "forming": False, "period": "day"})
        mon.chat_turn = 5
        self.assertEqual(narrative.chat(mon, NOW)[1], "贵州茅台今天出了 RSI·超卖。")     # 换了一个信号：再提
        mon.classes[A]["last"] = [{"label": "KDJ·金叉", "mark": "KDJ·金叉（周）", "text": "KDJ·金叉（周） 12-07当周", "fresh": True,
                                   "holding": True, "forming": True, "period": "week"}]
        mon.chat_turn = 7
        self.assertEqual(narrative.chat(mon, NOW)[1], "贵州茅台本周出了 KDJ·金叉（周），周线要到周五收盘才确认。")

    def test_always_has_words(self):
        """指标一个都没有、行情也取不到：照样有词（最近的信号、分档、闲话）。自选库里一只都没算过才是没词。"""
        mon = self.mon({A: {"side": "ready", "reason": "大盘资金进场·准备现金 今天", "flags": [], "last": [], "tech": {}}})
        mon.items, mon.last_quotes, mon.market = watch((A, "贵州茅台")), {}, {}
        lines = []
        for _ in range(20):
            lines.append(narrative.chat(mon, NOW)[1])
            mon.chat_turn += 1
        self.assertTrue(all(lines))
        self.assertIn("贵州茅台现在是「准备入场」，因为大盘资金进场·准备现金 今天。", lines)
        self.assertIn("贵州茅台最近 10 根日线上没有出过指标信号。", lines)
        mon.items = []
        self.assertIsNone(narrative.chat(mon, NOW))

    def test_words_follow_the_mode(self):
        """做中长线：技术面按周线说。"""
        mon = self.mon()
        mon.mode, mon.chat_turn = "mid", 1
        self.assertIn("周线", narrative.chat(mon, NOW)[1])


class HoldingsTests(unittest.TestCase):
    """模拟持仓的盈亏提醒（narrative.holdings）：赚了、亏了、不赚不亏、空仓不说、收盘的总结、赚亏各有前三只。"""

    @staticmethod
    def view(**fields):
        base = {"capital": 100000.0, "cash": 50000.0, "frozen": 0.0, "available": 50000.0, "market": 50000.0,
                "total": 100045.67, "pnl": 45.67, "pnlPct": 0.05, "day": 0.0, "dayPct": 0.0,
                "positions": [], "empty": True, "orders": [], "trades": [], "remind": None}
        base.update(fields)
        return base

    @staticmethod
    def row(name, day):
        return {"symbol": "sh600900", "name": name, "shares": 200, "available": 200, "cost": 30.0, "price": 30.6,
                "pct": 2.0, "market": 6120.0, "pnl": 120.0, "pnlPct": 2.0, "day": day, "dayPct": 1.0}

    def test_empty_says_nothing(self):
        self.assertIsNone(narrative.holdings(None, NOW))
        self.assertIsNone(narrative.holdings(self.view(), NOW))                    # 空仓、今天也没做过买卖

    def test_a_day_of_profit(self):
        lines = narrative.holdings(self.view(day=123.45, dayPct=0.62, empty=False,
                                             positions=[self.row("长江电力", 80.0), self.row("凯撒文化", 43.5)]), NOW)
        self.assertEqual(lines, ["模拟持仓今天赚了 123.45 元，0.62 个点。",
                                 "赚的有：长江电力 +80、凯撒文化 +43.5。",
                                 narrative.CHEERS[0], narrative.RISK])

    def test_a_day_of_loss(self):
        lines = narrative.holdings(self.view(day=-12.0, dayPct=-0.06, empty=False,
                                             positions=[self.row("东晶电子", -12.0)]), NOW, tick=1)
        self.assertEqual(lines, ["模拟持仓今天亏了 12.00 元，0.06 个点。",
                                 "亏的有：东晶电子 -12。",
                                 narrative.COMFORT[1], narrative.RISK])

    def test_a_flat_day_and_a_sold_out_day(self):
        self.assertEqual(narrative.holdings(self.view(day=0.0, empty=False, positions=[self.row("长江电力", 0.0)]), NOW),
                         ["模拟持仓今天不赚不亏。", narrative.EVEN[0], narrative.RISK])
        # 今天全卖了（没有持仓、有成交）：说赚了多少，再交代一句现在是空仓
        self.assertEqual(narrative.holdings(self.view(day=34.88, dayPct=0.03, trades=[{"symbol": "sz002199"}]), NOW, tick=2),
                         ["模拟持仓今天赚了 34.88 元，0.03 个点。现在是空仓。", narrative.CHEERS[2], narrative.RISK])
        # 涨跌幅算不出来（昨天就没有基准）：不带“几个点”
        self.assertEqual(narrative.holdings(self.view(day=5.0, dayPct=None, empty=False,
                                                     positions=[self.row("长江电力", 5.0)]), NOW),
                         ["模拟持仓今天赚了 5.00 元。", "赚的有：长江电力 +5。", narrative.CHEERS[0], narrative.RISK])

    def test_the_closing_summary_and_the_top_three(self):
        rows = [self.row("长江电力", 80.0), self.row("凯撒文化", 43.5), self.row("一鸣食品", 12.0),
                self.row("东晶电子", -3.0), self.row("大理药业", 1.0)]
        lines = narrative.holdings(self.view(day=133.5, dayPct=0.7, empty=False, positions=rows), NOW, final=True)
        self.assertEqual(lines[0], "今天的模拟持仓收盘总结。")
        self.assertEqual(lines[1], "模拟持仓今天赚了 133.50 元，0.7 个点。")
        self.assertEqual(lines[2], "赚的有：长江电力 +80、凯撒文化 +43.5、一鸣食品 +12 等 4 只；亏的有：东晶电子 -3。")   # 各说前三只，多了说“等 N 只”
        self.assertEqual(lines[3:], [narrative.CHEERS[0], narrative.RISK])


if __name__ == "__main__":
    unittest.main()
