"""K 线周期和「总信号」的做法：一个日期归到哪一周、哪一月，一根 K 线走完没有，各个周期怎么说；
规则的有效期和编辑规则的那几句话跟着做法变；换了做法小猫播报的那一段。"""
import datetime as dt
import types
import unittest

import narrative
import periods
import rules


def at(text):
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M")


class FakeMon:
    """narrative.mode_report / greeting 要的那几样：现在的做法、自选、分档；在不在盯盘、数据更新到几点、下次几点取。"""

    def __init__(self, mode="short", classes=None, watching=True, data_time="", next_fetch=""):
        self.mode, self.classes, self.market, self.last_quotes = mode, classes or {}, {}, {}
        self.watching_, self.data_time_, self.next_fetch_ = watching, data_time, next_fetch
        self.store = types.SimpleNamespace(watchlist=lambda: [{"symbol": "sh600519", "name": "贵州茅台"},
                                                              {"symbol": "sz000001", "name": "平安银行"}])

    def signal_mode(self):
        return self.mode

    def watching(self, now=None):
        return self.watching_

    def data_time(self):
        return self.data_time_

    def next_fetch(self, now=None):
        return self.next_fetch_


class CalendarTests(unittest.TestCase):
    def test_a_date_belongs_to_the_week_of_its_monday(self):
        self.assertEqual(periods.pid("2026-12-10", "week"), "2026-12-07")       # 周四
        self.assertEqual(periods.pid("2026-12-13", "week"), "2026-12-07")       # 周日也算这一周
        self.assertEqual(periods.pid("2026-12-14", "week"), "2026-12-14")
        self.assertEqual(periods.pid("2027-01-01", "week"), "2026-12-28")       # 跨年的那一周归上一年的周一
        self.assertEqual(periods.pid("2026-12-31", "month"), "2026-12-01")
        self.assertEqual(periods.pid("2027-01-04", "month"), "2027-01-01")
        self.assertEqual(periods.pid("2026-12-10"), "2026-12-10")               # 日线原样

    def test_daily_bar_is_forming_until_the_close(self):
        self.assertTrue(periods.forming("2026-12-10", "day", at("2026-12-10 10:00")))
        self.assertFalse(periods.forming("2026-12-10", "day", at("2026-12-10 15:05")))
        self.assertFalse(periods.forming("2026-12-09", "day", at("2026-12-10 10:00")))

    def test_weekly_bar_is_forming_until_friday_close(self):
        """2026-12-07 是周一。周中一直在走，周五 15:05 才走完；周末、下一周都不是“正在走”。"""
        self.assertTrue(periods.forming("2026-12-07", "week", at("2026-12-07 10:00")))
        self.assertTrue(periods.forming("2026-12-07", "week", at("2026-12-11 10:00")))
        self.assertFalse(periods.forming("2026-12-07", "week", at("2026-12-11 15:05")))
        self.assertFalse(periods.forming("2026-12-07", "week", at("2026-12-12 10:00")))
        self.assertFalse(periods.forming("2026-12-07", "week", at("2026-12-14 10:00")))      # 已经是下一周了
        self.assertFalse(periods.forming("2026-11-30", "week", at("2026-12-07 10:00")))      # 数据落后一周：那一根早走完了

    def test_monthly_bar_is_forming_until_the_last_weekday(self):
        """2026-12-31 是周四；2026-05-31 是周日，那一个月算到 5 月 29 日（周五）收盘。"""
        self.assertTrue(periods.forming("2026-12-01", "month", at("2026-12-10 10:00")))
        self.assertTrue(periods.forming("2026-12-01", "month", at("2026-12-31 10:00")))
        self.assertFalse(periods.forming("2026-12-01", "month", at("2026-12-31 15:05")))
        self.assertFalse(periods.forming("2026-12-01", "month", at("2027-01-04 10:00")))
        self.assertFalse(periods.forming("2026-05-01", "month", at("2026-05-29 15:05")))
        self.assertTrue(periods.forming("2026-05-01", "month", at("2026-05-29 10:00")))
        self.assertFalse(periods.forming("2026-05-01", "month", at("2026-05-30 10:00")))

    def test_when_a_bar_is_finished(self):
        """一根周 K 线、月 K 线到哪一天走完：那一周、那一个月的最后一个工作日。"""
        self.assertEqual(periods.end_date("2026-12-07", "week"), "2026-12-11")
        self.assertEqual(periods.end_date("2026-12-01", "month"), "2026-12-31")
        self.assertEqual(periods.end_date("2026-05-01", "month"), "2026-05-29")       # 31 号是周日
        self.assertEqual(periods.end_date("2026-12-07"), "2026-12-07")

    def test_how_a_bar_is_called(self):
        self.assertEqual(periods.bar_text("2026-12-07", "week"), "12-07 当周")
        self.assertEqual(periods.bar_text("2026-12-01", "month"), "2026-12")
        self.assertEqual(periods.bar_text("2026-12-07"), "2026-12-07")
        self.assertEqual([periods.note_date("2026-12-08"), periods.note_date("2026-12-07", "week"), periods.note_date("2026-11-02", "month")],
                         ["12-08", "12-07当周", "2026-11"])
        # 和最新那根不是同一年的带上年份：周线历史有十几年，“12-30当周”分不清是哪一年的
        self.assertEqual(periods.note_date("2025-12-30", "week", "2026-12-07"), "2025-12-30当周")
        self.assertEqual(periods.note_date("2025-12-30", "day", "2026-12-07"), "2025-12-30")
        self.assertEqual(periods.note_date("2026-12-30", "week", "2026-12-07"), "12-30当周")


class ModeTests(unittest.TestCase):
    def test_the_six_modes(self):
        """三个单个周期、三个两两组合；代号不重复，周期都是从细到粗。"""
        self.assertEqual([m[0] for m in periods.MODES], ["short", "mid", "long", "short+mid", "long+short", "mid+long"])
        self.assertEqual([periods.periods_of(m[0]) for m in periods.MODES],
                         [("day",), ("week",), ("month",), ("day", "week"), ("day", "month"), ("week", "month")])
        self.assertEqual((periods.label("mid"), periods.scope(("week",))), ("做中长线", "周线"))
        self.assertEqual([periods.scope(p) for p in (("day",), ("week",), ("month",), ("day", "week"), ("week", "month"))],
                         ["", "周线", "月线", "日线+周线", "周线+月线"])

    def test_unknown_modes_fall_back_to_short_term(self):
        self.assertEqual(periods.periods_of("nope"), ("day",))
        self.assertEqual(periods.periods_of(None), ("day",))
        self.assertFalse(periods.known(None))
        self.assertFalse(periods.known("短线"))
        self.assertEqual((periods.label("nope"), periods.hint("nope"), periods.announce("nope")),
                         (periods.label("short"), periods.hint("short"), periods.announce("short")))

    def test_every_mode_can_be_announced(self):
        for mode, _, used, hint in periods.MODES:
            self.assertTrue(periods.ANNOUNCE[mode].startswith("当前我们进入了"), mode)
            for period in used:
                self.assertIn(periods.LABEL[period], periods.ANNOUNCE[mode])        # 周线、月线都在那句话里
            self.assertTrue(hint.endswith("。"), mode)
        self.assertEqual(narrative.RISK, "技术分析不代表未来收益，股市有风险，入市需谨慎")     # 风险提示只有这一句，各段话的末尾都用它
        self.assertFalse(hasattr(periods, "DISCLAIMER"))


class WordingTests(unittest.TestCase):
    """规则的有效期、点选条件里的“几日内”、编辑规则的那几句话，跟着做法变。"""
    CASH, OVERSOLD, DOUBLE = rules.DEFAULT_RULES[0], rules.DEFAULT_RULES[4], rules.DEFAULT_RULES[3]

    def test_effect_by_period(self):
        self.assertEqual(rules.effect(self.CASH), "成立后 5 个交易日内都算「准备入场」")
        self.assertEqual(rules.effect(self.CASH, ("week",)), "成立后 5 根周 K 线内（5 周）都算「准备入场」")
        self.assertEqual(rules.effect(self.CASH, ("month",)), "成立后 5 根月 K 线内（5 个月）都算「准备入场」")
        self.assertEqual(rules.effect(self.CASH, ("day", "week")), "日线和周线同一周都成立后 5 天内都算「准备入场」")
        self.assertEqual(rules.effect(self.CASH, ("week", "month")), "周线和月线同一个月都成立后 5 根周 K 线内都算「准备入场」")

    def test_zero_validity_by_period(self):
        self.assertEqual(rules.effect(self.OVERSOLD), "只在成立的那天算「准备入场」")
        self.assertEqual(rules.effect(self.OVERSOLD, ("week",)), "只在成立的那根周 K 线算「准备入场」")
        self.assertEqual(rules.effect(self.OVERSOLD, ("month",)), "只在成立的那根月 K 线算「准备入场」")
        self.assertEqual(rules.effect(self.OVERSOLD, ("day", "month")), "只在日线和月线同一个月都成立的那一天算「准备入场」")
        self.assertEqual(rules.effect(self.OVERSOLD, ("week", "month")), "只在周线和月线同一个月都成立的那一根周 K 线算「准备入场」")

    def test_describe_counts_in_bars_of_the_base_period(self):
        self.assertEqual(rules.describe(self.DOUBLE), "同时满足：量能·倍量（5 日内）、大盘资金进场·买入股票")
        self.assertEqual(rules.describe(self.DOUBLE, "周"), "同时满足：量能·倍量（5 周内）、大盘资金进场·买入股票")
        self.assertEqual(rules.describe(self.DOUBLE, "月"), "同时满足：量能·倍量（5 月内）、大盘资金进场·买入股票")

    def test_editor_words(self):
        day = {"row": "个交易日内都算", "lead": "规则成立后", "count": "个交易日", "only": "规则成立的那天"}
        self.assertEqual(rules.editor_words(), day)
        self.assertEqual(rules.editor_words(("week",)), {"row": "根周 K 线内都算", "lead": "规则成立后", "count": "根周 K 线",
                                                       "only": "规则成立的那根周 K 线"})
        self.assertEqual(rules.editor_words(("month",)), {"row": "根月 K 线内都算", "lead": "规则成立后", "count": "根月 K 线",
                                                        "only": "规则成立的那根月 K 线"})
        self.assertEqual(rules.editor_words(("day", "week")), {"row": "天内都算", "lead": "日线和周线同一周都成立后",
                                                             "count": "天", "only": "日线和周线同一周都成立的那一天"})
        self.assertEqual(rules.editor_words(("week", "month")), {"row": "根周 K 线内都算", "lead": "周线和月线同一个月都成立后",
                                                                "count": "根周 K 线", "only": "周线和月线同一个月都成立的那一根周 K 线"})
        for used in (("day",), ("week",), ("month",), ("day", "week"), ("day", "month"), ("week", "month")):
            words, rule = rules.editor_words(used), dict(self.CASH, valid=3)
            core = rules.effect(rule, used).split("都算")[0].split("（")[0]      # 卡片上：“成立后 3 根周 K 线内”
            self.assertIn(core, words["lead"] + " 3 " + words["count"] + "内")     # 编辑器里拼出来的那句说的是同一个口径


class SpeechTests(unittest.TestCase):
    def test_when_by_period(self):
        self.assertEqual(narrative._when(0, True), "今天（盘中未确认）")
        self.assertEqual([narrative._when(ago, False) for ago in (1, 3)], ["昨天", "3 天前"])
        self.assertEqual(narrative._when(0, True, "week"), "本周（盘中未确认）")
        self.assertEqual([narrative._when(ago, False, "week") for ago in (1, 3)], ["上周", "3 周前"])
        self.assertEqual(narrative._when(0, True, "month"), "本月（盘中未确认）")
        self.assertEqual([narrative._when(ago, False, "month") for ago in (1, 4)], ["上月", "4 个月前"])

    def test_reason_carries_the_tag_only_for_combos(self):
        recent = {"buy": (0, rules.DEFAULT_RULES[1])}
        self.assertEqual(narrative.classify(recent, True), ("buy", "大盘资金进场·买入股票 今天（盘中未确认）"))
        self.assertEqual(narrative.classify(recent, True, "", "week"), ("buy", "大盘资金进场·买入股票 本周（盘中未确认）"))
        self.assertEqual(narrative.classify(recent, True, "日线+周线"), ("buy", "大盘资金进场·买入股票 今天（盘中未确认）（日线+周线）"))

    def test_mode_report(self):
        """换了做法那一段：现在是哪种做法、大盘、三个方向各有哪些（空着的合成一句）、风险提示。"""
        classes = {"sh600519": {"side": "buy", "reason": "买入股票 今天（日线+周线）"}}
        self.assertEqual(narrative.mode_report(FakeMon("short+mid", classes)), [
            "当前我们进入了短线加中长线状态，日线和周线同一周都成立才算信号。", "大盘：暂时取不到上证指数",
            "建议买入：贵州茅台（买入股票 今天（日线+周线））", "准备入场、建议减仓：都没有",
            "技术分析不代表未来收益，股市有风险，入市需谨慎"])
        self.assertEqual(narrative.mode_report(FakeMon("mid"))[2:], ["建议买入、准备入场、建议减仓：都没有", narrative.RISK])
        self.assertEqual(narrative.mode_report(FakeMon())[:1], ["当前我们进入了短线状态，所有信号按日线算。"])

    def test_greeting_mentions_the_period(self):
        self.assertEqual(narrative.greeting(FakeMon())[0], "我来了，正在盯着 贵州茅台、平安银行。")
        self.assertEqual(narrative.greeting(FakeMon("mid"))[0], "我来了，正在盯着 贵州茅台、平安银行。现在按周线算信号。")
        self.assertEqual(narrative.greeting(FakeMon("mid+long"))[0], "我来了，正在盯着 贵州茅台、平安银行。现在按周线和月线算信号。")

    def test_greeting_outside_the_session(self):
        """不在取数的时段不说“正在盯着”：说数据是哪一刻的、下次几点取。"""
        idle = FakeMon(data_time="15:00", next_fetch="明天 09:20 盘前提醒", watching=False)
        self.assertEqual(narrative.greeting(idle), ["我来了。现在不盯盘，先把 贵州茅台、平安银行看了一遍（数据更新到 15:00）。",
                                                    "目前没有自选触发信号，有动静我喊你。", "下次取数：明天 09:20 盘前提醒。", narrative.RISK])
        idle.classes = {"sh600519": {"side": "ready"}, "sz000001": {"side": "watch"}}
        self.assertEqual(narrative.greeting(idle)[1], "目前准备入场：贵州茅台。")      # 先观望的自选不报
        self.assertEqual(narrative.greeting(FakeMon(watching=False))[0], "我来了。现在不盯盘，先把 贵州茅台、平安银行看了一遍。")   # 都关着：没有下次
        many = FakeMon(watching=False, data_time="15:00")
        many.store.watchlist = lambda: [{"symbol": "sh%d" % i, "name": "股票%d" % i} for i in range(7)]
        self.assertTrue(narrative.greeting(many)[0].startswith("我来了。现在不盯盘，先把 7 只自选看了一遍"))


if __name__ == "__main__":
    unittest.main()
