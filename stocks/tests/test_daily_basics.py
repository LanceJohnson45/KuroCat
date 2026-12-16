"""换手率、量比、成交额这三项基本数据：只有日线上有数，所以不管「总信号」里选的是哪种做法，它们都按日线算。
用临时数据目录和编的日线（周线、月线由真的 context 合成），不联网，不碰 data/。"""
import configparser
import datetime as dt
import os
import shutil
import tempfile
import unittest

import indicators
import quotes
from monitor import Monitor
from store import Store

SYMBOL, INDEX = "sh600519", "sh000001"
END = dt.date(2026, 12, 11)                      # 周五：这一周的周 K 线收盘后就算走完
AFTER_CLOSE = dt.datetime(2026, 12, 11, 15, 30)
HOT = "2026-12-09"                               # 周三：这一天成交 3000 手，是平时（1000 手）的三倍
SHARES = 1.0e7                                   # 流通 1000 万股：成交 1000 手 = 100 万股 = 换手 1%，3000 手 = 3%
RULE = {"name": "放量换手", "side": "buy", "valid": 3, "expr": '"量比.放量"', "enabled": True, "combine": "all",
        "conds": [{"indicator": "量比", "signal": "放量", "days": 1}]}


def weekdays(last, count):
    out, day = [], last
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day -= dt.timedelta(days=1)
    return out[::-1]


DATES = weekdays(END, 130)


def daily(loud=(), close=10.0):
    """平着走的日线：开高低收都一样，每天 1000 手；loud 里的那几天 3000 手。"""
    return [quotes.Bar(date, close, close, close, close, 3000.0 if date in loud else 1000.0) for date in DATES]


class DailyBasicsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_daily_")
        self.old_get_bars, self.old_network = quotes.get_bars, (quotes.fetch_quotes, quotes.sources.fetch_kline, quotes.sources.fetch_factors)
        quotes.fetch_quotes = lambda symbols: (_ for _ in ()).throw(AssertionError("测试里不该联网"))
        quotes.sources.fetch_kline = quotes.sources.fetch_factors = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("测试里不该联网"))
        self.store = Store(self.tmp)
        self.store.add_symbols([(SYMBOL, "贵州茅台")])
        self.store.save_rules([])
        self.store.set_float_cap(SYMBOL, SHARES)
        self.got, self.logs = [], []
        self.mon = Monitor(self.store, configparser.ConfigParser(), log=self.logs.append)
        self.mon.on("alerts", self.got.extend)
        self.use()

    def tearDown(self):
        self.mon.stop()
        quotes.get_bars = self.old_get_bars
        quotes.fetch_quotes, quotes.sources.fetch_kline, quotes.sources.fetch_factors = self.old_network
        shutil.rmtree(self.tmp, ignore_errors=True)

    def use(self, loud=()):
        """给引擎两份日线：上证指数的（平的）和这只自选的。context 是真的：基本数据那一列由它自己拼。"""
        data = {INDEX: daily(), SYMBOL: daily(loud)}
        quotes.get_bars = lambda symbol, *a, **kw: data[symbol]

    def set(self, **settings):
        data = self.store.settings()
        if "alertIndicators" in settings and "indicators" not in settings:     # 「提醒」页只认「指标」页勾着的：要提醒的在「指标」页也勾上
            settings["indicators"] = list(indicators.DEFAULT_SHOWN) + list(settings["alertIndicators"])
        data.update(settings)
        self.store.save_settings(data)

    def run_mode(self, **settings):
        self.set(**settings)
        return self.mon.evaluate(AFTER_CLOSE, live=False)

    def names(self, alerts):
        return [(a["rule"], a["side"], a["date"], a["stage"], a["scope"]) for a in alerts]

    # ---------- 默认门槛、改门槛 ----------
    def test_threshold_defaults_to_15_and_can_be_changed(self):
        self.assertEqual((self.mon.turnover_alert(), self.mon._library()["换手率"]["source"]), (15.0, indicators.hsl_source()))
        self.assertEqual(self.run_mode(mode="mid", alertIndicators=["换手率"], turnoverAlert=2), [])        # 没有哪一天超过 2%
        self.assertEqual(self.mon.set_turnover_alert(2), 2.0)
        self.assertEqual((self.store.settings()["turnoverAlert"], self.mon.turnover_alert()), (2.0, 2.0))
        self.assertIn("HSL>2,NODRAW;", self.mon._library()["换手率"]["source"])
        self.assertEqual(self.mon.set_turnover_alert("3.346"), 3.35)            # 存的数和公式里的写法一致（两位小数）
        for bad in (0, 101, "abc", None, True):
            with self.assertRaises(ValueError):
                self.mon.set_turnover_alert(bad)
        self.assertEqual((self.store.settings()["turnoverAlert"], self.mon.turnover_alert()), (3.35, 3.35))

    # ---------- 周线做法：照样按日线算 ----------
    def test_weekly_mode_alerts_on_the_daily_turnover(self):
        self.use(loud=[HOT])
        self.assertEqual(self.run_mode(mode="mid", alertIndicators=["换手率"]), [])           # 默认 15%：3% 够不着
        self.mon.set_turnover_alert(2)                                                      # 「提醒」页里把门槛改成 2%
        alerts = self.run_mode(mode="mid", alertIndicators=["换手率"])
        self.assertEqual(self.names(alerts), [("换手率·换手率过高", "event", HOT, "收盘", "日线")])
        self.assertEqual(alerts[0]["title"], "贵州茅台：换手率·换手率过高（日线，2026-12-09）")
        self.assertIn("指标：换手率  换手率 3", alerts[0]["body"])
        self.assertEqual(self.store.alerts()["sent"], [[SYMBOL, "换手率·换手率过高（日线）", HOT, "收盘"]])
        self.assertIn("换手率·换手率过高（日） 12-09", self.mon.last_signals[SYMBOL])         # 行情卡片的“最新信号”里也有
        self.assertEqual(self.mon.trial_indicator("换手率", SYMBOL, AFTER_CLOSE)["groups"][0]["scope"], "日线")
        self.assertEqual(self.mon._library()["换手率"]["source"], indicators.hsl_source(2))  # 设的门槛进了公式
        self.mon.set_turnover_alert(3)
        self.assertEqual(self.run_mode(mode="mid", alertIndicators=["换手率"]), [])           # 3% 不高于 3：不成立，也就不在“最新信号”里
        self.assertNotIn("换手率", self.mon.last_signals[SYMBOL])

    def test_weekly_mode_reads_the_daily_numbers_for_the_cat(self):
        self.use(loud=[DATES[-1]])                  # 今天这一天换手 3%：此刻成立着，小猫说技术面要读得到
        self.mon.set_turnover_alert(2)
        self.run_mode(mode="mid", alertIndicators=["换手率"], indicators=["换手率", "量比"])
        info = self.mon.classes[SYMBOL]
        self.assertEqual(info["tech"]["换手率.换手率"], 3.0)
        self.assertEqual(info["tech"]["量比.量比"], 3.0)         # 量比也从日线那套读（周线上没有这一列）
        self.assertEqual((info["flags"], info["states"]), (["换手率·换手率过高", "量比·放量"], ["换手率·换手率过高（日）", "量比·放量（日）"]))

    def test_monthly_and_combo_modes_count_the_daily_signal_once(self):
        self.use(loud=[HOT])
        self.mon.set_turnover_alert(2)
        for mode, scope in (("long", "日线"), ("mid+long", "日线"), ("short+mid", ""), ("long+short", "")):
            sent = os.path.join(self.tmp, "alerts.json")        # 每种做法各算各的：提醒记录先清掉，不然第二种算“已经提醒过”
            if os.path.exists(sent):
                os.remove(sent)
            alerts = self.run_mode(mode=mode, alertIndicators=["换手率"])
            self.assertEqual(self.names(alerts), [("换手率·换手率过高", "event", HOT, "收盘", scope)], mode)   # 组合做法里也只报一回

    def test_short_mode_is_unchanged(self):
        self.use(loud=[HOT])
        self.mon.set_turnover_alert(2)
        alerts = self.run_mode(alertIndicators=["换手率"])
        self.assertEqual(self.names(alerts), [("换手率·换手率过高", "event", HOT, "收盘", "")])
        self.assertEqual(alerts[0]["title"], "贵州茅台：换手率·换手率过高（2026-12-09）")
        self.assertEqual(self.store.alerts()["sent"], [[SYMBOL, "换手率·换手率过高", HOT, "收盘"]])

    # ---------- 规则里用到基本数据：整条按日线算 ----------
    def test_a_rule_on_basics_is_evaluated_on_daily_bars(self):
        self.use(loud=[HOT])
        self.store.save_rules([dict(RULE)])
        alerts = self.run_mode(mode="mid")
        self.assertEqual(self.names(alerts), [("放量换手", "buy", HOT, "收盘", "日线")])
        self.assertEqual(alerts[0]["title"], "贵州茅台：放量换手（日线，2026-12-09）")
        self.assertIn("规则：同时满足：量比·放量\n收盘 10.0", alerts[0]["body"])
        info = self.mon.classes[SYMBOL]              # 有效期按做法那根 K 线数：周三成立，算在这一周里
        self.assertEqual((info["side"], info["reason"]), ("buy", "放量换手：量比·放量 本周"))
        trial = self.mon.trial_rule(RULE, SYMBOL, now=AFTER_CLOSE)
        self.assertEqual((trial["daily"], trial["dates"], trial["latest"]), (True, [HOT], False))
        self.assertTrue(trial["lines"][0].startswith("规则："))

    def test_validity_of_a_daily_rule_is_counted_in_bars_of_the_mode(self):
        """按日线算的规则，有效期还是按做法那根 K 线数：上周五成立的，这一周算是 1 根周 K 线前。"""
        self.use(loud=["2026-12-04"])                # 上周五
        self.store.save_rules([dict(RULE, valid=1)])
        self.run_mode(mode="mid")
        self.assertEqual([(a["rule"], a["date"]) for a in self.got], [("放量换手", "2026-12-04")])   # 还在提醒窗口里
        self.assertEqual((self.mon.classes[SYMBOL]["side"], self.mon.classes[SYMBOL]["reason"]), ("buy", "放量换手：量比·放量 上周"))
        self.store.save_rules([dict(RULE, valid=0)])
        self.run_mode(mode="mid")
        self.assertEqual(self.mon.classes[SYMBOL]["side"], "watch")      # 有效期 0：只在成立的那一周算

    def test_day_mode_rule_keeps_its_old_name(self):
        self.use(loud=[HOT])
        self.store.save_rules([dict(RULE)])
        alerts = self.run_mode()
        self.assertEqual(self.names(alerts), [("放量换手", "buy", HOT, "收盘", "")])
        self.assertEqual(self.store.alerts()["sent"], [[SYMBOL, "放量换手", HOT, "收盘"]])
        self.assertEqual(self.mon.trial_rule(RULE, SYMBOL, now=AFTER_CLOSE)["daily"], False)


if __name__ == "__main__":
    unittest.main()
