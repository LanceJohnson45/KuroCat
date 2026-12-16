"""「提醒」页背后的引擎逻辑：检查间隔、重复提醒的间隔、非盘中唠嗑的间隔、唠嗑的节奏和开关、指标事件提醒、小猫平时的神情。
用的是临时数据目录和编出来的 K 线，不联网，不碰 data/。"""
import configparser
import datetime as dt
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import indicators
import monitor as monitor_mod
import narrative
import portfolio
import quotes
import schedule
import store
from formula_lang import Bars, FormulaError
from monitor import Monitor
from store import Store

SYMBOL, INDEX = "sh600519", "sh000001"
MINE = {"name": "测试", "source": "阳线:CLOSE>OPEN,NODRAW;\n阴线:CLOSE<OPEN,NODRAW;", "desc": ""}
CLOSED = dt.time(15, 30)             # 收市之后：最后一根 K 线已经定了
FORMING = dt.time(10, 0)             # 盘中：最后一根还在走


def weekdays(count, end):
    """以 end（或者它之前最近的工作日）为最后一根，往前数 count 个交易日的日期。"""
    out = []
    while len(out) < count:
        if end.weekday() < 5:
            out.append(end.isoformat())
        end -= dt.timedelta(days=1)
    return out[::-1]


DATES = weekdays(80, dt.date(2026, 12, 9))
FLAT = [100.0] * len(DATES)
UP, DOWN = list(range(1, len(DATES) + 1)), list(range(len(DATES), 0, -1))     # 一路涨 / 一路跌


def rows(closes, dates=DATES, opens=None):
    """K 线：开价等于收价（不阳不阴），除非另外给了开价。quotes.Bar 的顺序是 开、高、低、收。"""
    opens = closes if opens is None else opens
    return [quotes.Bar(date, o, max(o, c), min(o, c), c, 1000.0) for date, o, c in zip(dates, opens, closes)]


def evaluator(store, bars):
    return indicators.Evaluator(store.library(), Bars.from_rows(bars))


class FakeContext:
    """替掉 Monitor.context：不去联网，K 线和计算器都是现成的。"""

    def __init__(self, data):
        self.data = data

    def __call__(self, symbol, now=None):
        return self.data[symbol]


class RemindTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_remind_")
        self.no_network = (quotes.fetch_quotes, quotes.sources.fetch_kline, quotes.sources.fetch_factors)
        quotes.fetch_quotes = lambda symbols: (_ for _ in ()).throw(AssertionError("测试里不该联网"))
        quotes.sources.fetch_kline = quotes.sources.fetch_factors = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("测试里不该联网"))
        self.store = Store(self.tmp)
        self.store.add_symbols([(SYMBOL, "贵州茅台")])
        self.store.save_rules([])
        self.cfg = configparser.ConfigParser()
        self.got, self.moods, self.spoken, self.lines, self.logs = [], [], [], [], []
        self.new_monitor()

    def tearDown(self):
        self.mon.stop()
        monitor_mod.quotes.market_phase = getattr(self, "real_phase", monitor_mod.quotes.market_phase)
        monitor_mod.schedule.is_lunch = getattr(self, "real_lunch", monitor_mod.schedule.is_lunch)
        quotes.fetch_quotes, quotes.sources.fetch_kline, quotes.sources.fetch_factors = self.no_network
        shutil.rmtree(self.tmp, ignore_errors=True)

    def new_monitor(self):
        self.mon = Monitor(self.store, self.cfg, log=self.logs.append)
        self.mon.on("alerts", self.got.extend)
        self.mon.on("mood", self.moods.append)
        self.mon.on("speech", lambda lines, seconds, kind: (self.spoken.append(kind), self.lines.append(list(lines))))

    def at(self, day=None, clock=CLOSED, **kwargs):
        """在 day 这根 K 线定下来之后（或者盘中）算一遍。"""
        day = day or DATES[-1]
        self.mon._market_at = 0.0                       # 不吃上一回的大盘缓存
        return self.mon.evaluate(dt.datetime.combine(dt.date.fromisoformat(day), clock), **kwargs)

    def use(self, symbol_rows, index=FLAT, with_index=True):
        """给引擎两份 K 线：上证指数的和这只自选的。with_index=False 模拟指数取不到。"""
        data = {} if index is None or not with_index else {INDEX: (rows(index), evaluator(self.store, rows(index)))}
        data[SYMBOL] = (symbol_rows, evaluator(self.store, symbol_rows))
        self.mon.context = FakeContext(data)

    def watch(self, names, **settings):
        """「提醒」页勾了 names 这些指标要提醒。「提醒」页只认「指标」页勾着的：默认把它们也在「指标」页勾上；
        想试“那边没勾”的，自己传 indicators。"""
        if "indicators" not in settings:
            settings["indicators"] = list(indicators.DEFAULT_SHOWN) + [n for n in names if isinstance(n, str)]
        data = self.store.settings()
        data.update(settings, alertIndicators=names)
        self.store.save_settings(data)

    def feed(self, last, signal_days=(), **kwargs):
        """K 线到 last 这一天为止，signal_days 里的那几天是阳线（开 99 收 100）。"""
        count = DATES.index(last) + 1
        opens = FLAT[:count]
        for day in signal_days:
            opens[DATES.index(day)] = 99.0
        self.use(rows(FLAT[:count], opens=opens), **kwargs)

    def dates(self, which="all"):
        alerts = self.got if which == "all" else self.got[-1:]
        return [a["date"] for a in alerts]

    # ---------- 指标事件 ----------
    def test_indicator_signal_becomes_an_alert(self):
        """勾了要提醒的指标，它的信号在最近的 K 线上出现：当成一条提醒，方向是 event。"""
        self.store.save_user_indicator("测试", MINE["source"])
        self.use(rows(FLAT, opens=FLAT[:-1] + [99.0]))   # 最后一根：开 99 收 100，阳线
        self.watch([])
        self.assertEqual(self.at(), [])                  # 没勾：出了信号也不提醒
        self.watch(["测试"])
        alerts = self.at()
        self.assertEqual([(a["rule"], a["side"], a["date"], a["stage"]) for a in alerts],
                         [("测试·阳线", "event", DATES[-1], "收盘")])
        self.assertEqual(alerts[0]["title"], "贵州茅台：测试·阳线（%s）" % DATES[-1])
        self.assertIn("指标：测试\n收盘 100.0", alerts[0]["body"])
        self.assertEqual(self.got, alerts)               # 同时发给外面，并且记成"已提醒"
        self.assertEqual(self.store.alerts()["sent"], [[SYMBOL, "测试·阳线", DATES[-1], "收盘"]])
        self.assertIn("测试·阳线 %s" % DATES[-1][5:], self.mon.last_signals[SYMBOL])     # 行情页的"最新信号"里也有，带着指标名
        self.at()
        self.assertEqual(len(self.got), 1)               # 同一条不再报

    def test_indicator_signal_while_trading(self):
        """盘中：今天这根还没走完，信号成立了先报一条"盘中未确认"；关着盘中提醒就不看它。"""
        self.store.save_user_indicator("测试", MINE["source"])
        self.use(rows(FLAT, opens=FLAT[:-1] + [99.0]))
        self.watch(["测试"])
        self.assertEqual(self.at(clock=FORMING, live=False), [])
        alerts = self.at(clock=FORMING, live=True)
        self.assertEqual([(a["stage"], a["title"]) for a in alerts], [("盘中", "贵州茅台：测试·阳线（盘中未确认）")])
        self.assertIn("最新价 100.0", alerts[0]["body"])

    def test_only_recent_signals_alert(self):
        """窗口（7 天）里没有就不报。"""
        self.store.save_user_indicator("测试", MINE["source"])
        opens = FLAT[:]
        opens[-4] = 99.0                                 # 4 个交易日前阳过一次：在窗口里
        self.use(rows(FLAT, opens=opens))
        self.watch(["测试"])
        self.at()
        self.assertEqual(self.dates(), [DATES[-4]])
        opens[-4], opens[-10] = 100.0, 99.0              # 10 个交易日前：出了窗口
        self.use(rows(FLAT, opens=opens))
        self.assertEqual(self.at(), [])

    def test_events_do_not_change_classes(self):
        """指标事件只是提醒，不参与"建议买入 / 减仓"的分档。"""
        self.store.save_user_indicator("测试", MINE["source"])
        self.use(rows(FLAT, opens=FLAT[:-1] + [99.0]))
        self.watch(["测试"])
        self.at()
        self.assertEqual(self.mon.classes[SYMBOL]["side"], "watch")
        self.assertEqual(self.moods, ["state_calm"])

    def test_broken_indicator_is_skipped(self):
        """勾了的指标公式要到真 K 线上才出错：记一条日志，跳过它，别的照常。库里没有的名字直接跳过。"""
        self.store.save_user_indicator("测试", MINE["source"])
        self.store.save_user_indicator("坏", MINE["source"])
        self.use(rows(FLAT, opens=FLAT[:-1] + [99.0]))
        self.watch(["坏", "测试", "指标广场里没有的"])
        real = indicators.Evaluator.result

        def broken(ev, name):
            if name == "坏":
                raise FormulaError("运行时才出错")
            return real(ev, name)

        indicators.Evaluator.result = broken
        try:
            alerts = self.at()
            self.at()                                    # 再算一遍：同一句话不重复记
        finally:
            indicators.Evaluator.result = real
        self.assertEqual([a["rule"] for a in alerts], ["测试·阳线"])
        self.assertEqual(self.logs, ["指标「坏」算不出来，先跳过它：运行时才出错"])

    def test_an_indicator_that_is_not_ticked_on_the_indicator_page_does_not_alert(self):
        """「指标」页没勾的指标，「提醒」页勾了也不算：不出信号提醒，它的信号也不进“最新信号”；两边都勾了才提醒。
        规则用到它不受影响（规则按「信号」页的来）。"""
        self.store.save_user_indicator("测试", MINE["source"])
        self.use(rows(FLAT, opens=FLAT[:-1] + [99.0]))   # 最后一根：开 99 收 100，阳线
        self.watch(["测试"], indicators=list(indicators.DEFAULT_SHOWN))
        self.assertEqual((self.at(), self.mon.alert_indicators()), ([], []))
        self.assertNotIn("测试·阳线", self.mon.last_signals[SYMBOL])
        self.store.save_rules([{"name": "阳线规则", "side": "buy", "valid": 0, "expr": '"测试.阳线"', "enabled": True, "combine": "all",
                                "conds": [{"indicator": "测试", "signal": "阳线", "days": 1}]}])
        self.assertEqual([a["rule"] for a in self.at()], ["阳线规则"])             # 规则用它：照常成立、照常提醒
        os.remove(os.path.join(self.tmp, "alerts.json"))                          # 下面这一遍要它还能提醒：先清掉提醒记录
        self.watch(["测试"])                                                       # 「指标」页也勾上：指标信号才提醒
        self.assertEqual(sorted(a["rule"] for a in self.at()), ["测试·阳线", "阳线规则"])
        self.watch(["测试"], indicators=list(indicators.DEFAULT_SHOWN))           # 「指标」页后来取消了勾选：文件里的勾选还在，也不再提醒
        self.assertEqual(self.mon.alert_indicators(), [])

    def test_changing_the_ticked_indicators_keeps_only_the_old_alert_ticks(self):
        """「指标」页的勾选变了以后，「提醒」页的名单怎么整理：两边一直勾着的才留着；刚取消勾选的、刚勾上的（默认不提醒）都拿掉；
        名单里混着的别的东西顺手扔掉；没存过名单的不动。"""
        data = {"indicators": ["A", "B", "C"], "alertIndicators": ["A", "B", "X", 3]}
        indicators.after_shown_change(data, ["A", "B"])                 # C 刚勾上，X 早就没勾
        self.assertEqual(data["alertIndicators"], ["A", "B"])
        indicators.after_shown_change(data, ["A", "B", "C"])            # 这次没变化
        self.assertEqual(data["alertIndicators"], ["A", "B"])
        data = {"indicators": ["A"], "alertIndicators": ["A", "B"]}
        indicators.after_shown_change(data, ["A", "B"])                 # B 刚取消勾选
        self.assertEqual(data["alertIndicators"], ["A"])
        data = {"indicators": ["A"]}
        indicators.after_shown_change(data, ["A", "B"])                 # 没存过「提醒」页的名单：不替它建一个
        self.assertNotIn("alertIndicators", data)

    # ---------- 重复提醒的间隔 ----------
    def test_same_signal_every_day_by_default(self):
        """不设间隔：同一条信号天天成立就天天提醒（和以前一样）。"""
        self.store.save_user_indicator("测试", MINE["source"])
        self.watch(["测试"])
        days = DATES[-3:]
        for i, day in enumerate(days):
            self.feed(day, days[:i + 1])
            self.at(day)
        self.assertEqual(self.dates(), days)

    def test_repeat_gap_skips_the_next_trading_days(self):
        """隔 1 个交易日：周一提醒过，周二再成立不提醒，周三才提醒；当天的收盘确认照发。"""
        self.store.save_user_indicator("测试", MINE["source"])
        self.watch(["测试"], repeatDays=1)
        d4, d3, d2 = DATES[-4], DATES[-3], DATES[-2]
        self.feed(d4, [d4])
        self.at(d4, clock=FORMING, live=True)            # 盘中先报一条
        self.assertEqual((self.dates("last"), self.got[-1]["stage"]), ([d4], "盘中"))
        self.at(d4)                                      # 收盘确认：同一天，不算重复
        self.assertEqual((self.dates("last"), self.got[-1]["stage"]), ([d4], "收盘"))
        self.feed(d3, [d4, d3])                          # 下一个交易日：还在间隔里，不报
        self.at(d3)
        self.assertEqual(len(self.got), 2)
        self.feed(d2, [d4, d2])                          # 隔了两个交易日：又报
        self.at(d2)
        self.assertEqual((self.dates("last"), len(self.got)), ([d2], 3))
        self.assertEqual(self.store.alerts()["last"]["%s|测试·阳线" % SYMBOL], d2)

    def _friday_to_tuesday(self, with_index):
        friday = next(d for d in reversed(DATES[:-2]) if dt.date.fromisoformat(d).weekday() == 4)
        monday, tuesday = DATES[DATES.index(friday) + 1:DATES.index(friday) + 3]
        self.assertEqual(dt.date.fromisoformat(monday).weekday(), 0)
        self.store.save_user_indicator("测试", MINE["source"])
        self.watch(["测试"], repeatDays=1)
        self.feed(friday, [friday], with_index=with_index)
        self.at(friday)
        self.assertEqual(self.dates(), [friday])
        self.feed(monday, [friday, monday], with_index=with_index)
        self.at(monday)
        self.assertEqual(self.dates(), [friday], "下周一还在间隔里，不该再报")
        self.feed(tuesday, [friday, tuesday], with_index=with_index)
        self.at(tuesday)
        self.assertEqual(self.dates("last"), [tuesday])

    def test_gap_counts_trading_days(self):
        """周五提醒过，隔 1 个交易日：下周一在间隔里，周二才提醒——中间的周末不算交易日。"""
        self._friday_to_tuesday(with_index=True)

    def test_gap_falls_back_to_weekdays_without_the_index(self):
        """上证指数的 K 线拿不到：按工作日数，结果一样。"""
        self._friday_to_tuesday(with_index=False)
        self.assertEqual(self.mon.market, {})

    def test_dry_run_respects_the_gap_but_records_nothing(self):
        """试运行（命令行的 --dry-run）：间隔照样算，但不记"已提醒"。"""
        self.store.save_user_indicator("测试", MINE["source"])
        self.watch(["测试"], repeatDays=2)
        d4, d3, d1 = DATES[-4], DATES[-3], DATES[-1]
        self.feed(d4, [d4])
        self.at(d4)
        self.assertEqual(len(self.got), 1)
        self.mon.dry_run = True
        self.feed(d3, [d4, d3])                          # 隔 1 个交易日：在间隔里
        self.at(d3)
        self.assertEqual(len(self.got), 1)
        self.feed(d1, [d4, d1])                          # 隔了 3 个交易日：试运行也会报
        self.at(d1)
        self.assertEqual(self.dates("last"), [d1])
        self.assertEqual(len(self.got), 2)
        self.assertEqual(len(self.store.alerts()["sent"]), 1)       # 试运行的那条没记下来

    # ---------- 平时的神情 ----------
    def test_mood_follows_the_market_and_the_watchlist(self):
        self.use(rows(FLAT), index=DOWN)
        self.assertEqual(self.at(), [])
        self.assertEqual(self.moods, ["state_down"])           # 大盘在下跌状态：瞌睡
        self.use(rows(FLAT), index=UP)
        self.at()
        self.assertEqual(self.moods, ["state_down", "state_calm"])
        self.at()                                              # 情况没变：不再说
        self.assertEqual(len(self.moods), 2)
        self.store.save_user_indicator("测试", MINE["source"])
        self.store.save_rules([{"name": "测买", "side": "buy", "expr": '"测试.阳线"', "conds": [
            {"indicator": "测试", "signal": "阳线", "days": 1}]}])
        self.use(rows(FLAT, opens=FLAT[:-1] + [99.0]), index=DOWN)
        self.at()
        self.assertEqual(self.moods[-1], "state_buy")          # 有自选建议买入：大盘在跌也开心

    def test_mood_stays_while_quotes_are_missing(self):
        """取不到行情：神情保持原样，免得小猫一会儿睡一会儿醒。监控关着时的那种重算也不动小猫。"""
        self.use(rows(FLAT), index=DOWN)
        self.at()
        self.assertEqual(self.moods, ["state_down"])
        self.mon.context.data.pop(INDEX)                       # 指数取不到了
        self.at()
        self.assertEqual(self.moods, ["state_down"])
        self.use(rows(FLAT), index=UP)
        self.mon.evaluate(dt.datetime.now(), announce=False)
        self.assertEqual((self.moods, self.mon.mood), (["state_down"], "state_down"))
        self.at()                                              # 正常那一遍才算数
        self.assertEqual(self.moods, ["state_down", "state_calm"])

    # ---------- 检查间隔、唠嗑开关 ----------
    def test_steps_come_from_settings(self):
        self.assertEqual((self.mon.check_seconds(), self.mon.repeat_days(), self.mon.chat_on()), (15, 0, True))
        self.watch(["测试", 3, None], checkSeconds=300, repeatDays=5, chat=False)
        self.assertEqual((self.mon.check_seconds(), self.mon.repeat_days(), self.mon.chat_on()), (300, 5, False))
        self.assertEqual(self.mon.alert_indicators(), ["测试"])    # 列表里混进来的别的东西不要
        self.watch([], checkSeconds=7, repeatDays="5", chat="关")
        self.assertEqual((self.mon.check_seconds(), self.mon.repeat_days()), (15, 0))     # 不在档位里的值不当真
        self.assertTrue(self.mon.chat_on())                        # "关"不是 False
        self.cfg.read_dict({"monitor": {"evaluate_seconds": "60"}})
        self.assertEqual(self.mon.check_seconds(), 60)             # 没设过滑条：听 config.ini 的

    def test_closed_chat_minutes(self):
        """非盘中唠嗑的间隔：没设过 30 分钟；滑条上的档位是 1 / 2 / 5 / 10 / 15 / 30 / 60；不在档位里的值不当真。"""
        self.assertEqual(self.mon.closed_chat_minutes(), 30)
        self.assertEqual(monitor_mod.CLOSED_CHAT_STEPS, (1, 2, 5, 10, 15, 30, 60))
        self.watch([], closedChatMinutes=1)
        self.assertEqual(self.mon.closed_chat_minutes(), 1)
        self.watch([], closedChatMinutes=3)                       # 不在档位里的：退回默认
        self.assertEqual(self.mon.closed_chat_minutes(), 30)
        self.cfg.read_dict({"pet": {"closed_chat_minutes": "5"}})
        self.assertEqual(self.mon.closed_chat_minutes(), 5)        # 没设过滑条：听 config.ini 的

    def run_loop(self):
        """把后台循环真跑起来（不拉报价），返回它每回算一遍的时刻。
        循环只在交易时段里按间隔重算，午休时唠嗑走的是「非盘中」那一档：这里把钟点钉在“盘中、不是午休、没有盘前提醒和盘后复盘”，几点跑都一样。"""
        self.polled = []

        def polled(now=None, drop=True):
            self.polled.append(drop)

        self.mon.poll_quotes = polled
        self.cfg.read_dict({"report": {"times": ""}})             # 到点的定时播报关掉，免得撞上真的钟点
        plan = self.store.settings().get("schedule")              # 盘前提醒、盘后复盘也一样关掉：它们按真的钟点各来一遍
        self.store.save_settings(dict(self.store.settings(), schedule=dict(plan if isinstance(plan, dict) else {}, pre=False, post=False)))
        self.real_phase, monitor_mod.quotes.market_phase = monitor_mod.quotes.market_phase, lambda now=None: "live"
        self.real_lunch, monitor_mod.schedule.is_lunch = monitor_mod.schedule.is_lunch, lambda now=None: False
        runs, real = [], self.mon.evaluate

        def counted(now=None, live=None, announce=True, hold=False):
            runs.append(time.time())
            return real(now, live, announce, hold)

        self.mon.evaluate = counted
        self.mon.start()
        return runs

    def test_chat_switch_in_the_loop(self):
        """关掉唠嗑：启动后不打招呼，也不唠嗑；开着照常。"""
        for chat in (True, False):
            with self.subTest(chat=chat):
                self.tearDown()
                self.setUp()
                self.watch([], chat=chat)
                self.use(rows(FLAT))
                self.run_loop()
                deadline = time.time() + 5
                while not self.mon._evaluated_at and time.time() < deadline:
                    time.sleep(0.05)
                time.sleep(0.5)
                self.mon.stop()
                self.mon._thread.join(3)
                if chat:
                    self.assertIn("chat", self.spoken)
                else:
                    self.assertNotIn("chat", self.spoken)         # 定时播报照常，只是不再唠嗑
                    self.assertTrue(self.mon._greeted)

    def test_check_interval_drives_the_loop(self):
        """检查间隔设成多久，后台就多久算一遍。"""
        for seconds, least, most in ((3600, 1, 1), (1, 2, 99)):
            with self.subTest(seconds=seconds):
                self.tearDown()
                self.setUp()
                self.watch([], checkSeconds=seconds)
                self.use(rows(FLAT))
                old, monitor_mod.CHECK_STEPS = monitor_mod.CHECK_STEPS, (1, 3600)
                try:
                    runs = self.run_loop()
                    time.sleep(2.5)
                finally:
                    self.mon.stop()
                    monitor_mod.CHECK_STEPS = old
                self.mon._thread.join(3)
                self.assertTrue(least <= len(runs) <= most, "算过 %d 遍" % len(runs))

    def test_forced_run_does_not_wait_for_the_interval(self):
        """改了自选或规则："马上重算一遍"，不等下一个检查间隔。"""
        self.watch([], checkSeconds=3600)
        self.use(rows(FLAT))
        runs = self.run_loop()
        deadline = time.time() + 5
        while not runs and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.3)
        self.assertEqual(len(runs), 1)
        self.mon.touch()
        deadline = time.time() + 2
        while len(runs) < 2 and time.time() < deadline:
            time.sleep(0.05)
        self.mon.stop()
        self.assertEqual(len(runs), 2)

    # ---------- 唠嗑的节奏 ----------
    SATURDAY = dt.datetime(2026, 12, 12, 10, 0, 0)         # 周六：不会有定时播报来捣乱

    def test_in_session_chat_follows_the_checks(self):
        """盘中唠嗑跟着检查走：按间隔到点的那一遍检查完、没有新信号，才说一句；说过了就等下一遍。"""
        self.watch([])
        self.use(rows(FLAT))
        self.mon.evaluate(announce=False)                       # 先算过一遍，才有词可唠
        self.mon._chat_due = False
        self.mon._speech_due(self.SATURDAY, True)               # 不是刚检查完：不唠
        self.assertEqual(self.spoken, [])
        for _ in range(3):
            self.mon._chat_due = True
            self.mon._speech_due(self.SATURDAY, True)
        self.assertEqual((self.spoken, self.mon.chat_turn, self.mon._chat_due), (["chat"] * 3, 3, False))

    def test_analysis_lines_carry_the_risk_notice(self):
        """唠嗑：读指标、下判断的那句后面带风险提示（当同一句的第二行，就两行）；只报数字的、闲话不带。
        「设置」页的“内置解释”关了，只报数字的指标（MACD 的数、RSI 的数）就不带，读位置的（均线）照样带。"""
        self.watch([])
        self.use(rows(UP))
        self.mon.evaluate(announce=False)
        for _ in range(40):
            self.mon._chat_due = True
            self.mon._speech_due(self.SATURDAY, True)
        self.assertTrue(all(len(lines) <= 2 for lines in self.lines))
        with_notice = [lines[0] for lines in self.lines if len(lines) == 2]
        plain = [lines[0] for lines in self.lines if len(lines) == 1]
        self.assertTrue(all(lines[1] == narrative.RISK for lines in self.lines if len(lines) == 2))
        self.assertTrue(any(text.startswith("贵州茅台最近的信号") or text.startswith("贵州茅台的收盘价") for text in with_notice))
        self.assertTrue(any(text in narrative.FILLERS for text in plain))             # 闲话不带
        data = self.store.settings()
        data["explain"] = False
        self.store.save_settings(data)
        self.lines.clear()
        for _ in range(40):
            self.mon._chat_due = True
            self.mon._speech_due(self.SATURDAY, True)
        numbers = [lines for lines in self.lines if lines[0].startswith(("贵州茅台的 MACD", "贵州茅台的 RSI", "贵州茅台的 KDJ"))]
        self.assertTrue(numbers and all(len(lines) == (2 if "指标上算" in lines[0] else 1) for lines in numbers))   # 解释关着：只报数字；信号成立着才多说一句
        moving = [lines for lines in self.lines if lines[0].startswith("贵州茅台的收盘价")]
        self.assertTrue(moving and all(len(lines) == 2 for lines in moving))          # 均线的位置还是在读指标

    def test_outside_the_session_chat_keeps_the_interval(self):
        """收盘后、周末、午休按「非盘中多久唠嗑一句」：设成 1 分钟就是隔 60 秒一句，不早也不拖。"""
        self.watch([], closedChatMinutes=1)
        self.use(rows(FLAT))
        self.mon.evaluate(announce=False)
        self.mon._speech_due(self.SATURDAY, False)
        self.mon._speech_due(self.SATURDAY + dt.timedelta(seconds=59), False)
        self.assertEqual(self.spoken, ["chat"])
        self.mon._speech_due(self.SATURDAY + dt.timedelta(seconds=60), False)
        self.assertEqual((self.spoken, self.mon._chat_at), (["chat", "chat"], self.SATURDAY.timestamp() + 60))
        self.assertNotEqual(self.lines[0], self.lines[1])                    # 两句说的是两回事
        self.mon._chat_at = 0.0
        lunch = dt.datetime(2026, 12, 11, 11, 30, 5)          # 周五午休：没有成交，也算非盘中
        self.mon._speech_due(lunch, True)
        self.mon._speech_due(lunch + dt.timedelta(seconds=59), True)
        self.assertEqual(len(self.spoken), 3)
        self.mon._speech_due(lunch + dt.timedelta(seconds=60), True)
        self.assertEqual(len(self.spoken), 4)

    def test_moving_the_closed_chat_slider_takes_straight_away(self):
        """非盘中的间隔按滑条现在的档位算：30 分钟下刚说过一句，拖到 1 分钟，满一分钟就接着说，不用等满原来的 30 分钟；
        反过来从 1 分钟拖回 30 分钟，下一句就是半小时以后。"""
        self.watch([], closedChatMinutes=30)
        self.use(rows(FLAT))
        self.mon.evaluate(announce=False)
        self.mon._speech_due(self.SATURDAY, False)
        self.assertEqual(self.spoken, ["chat"])
        self.watch([], closedChatMinutes=1)
        self.mon._speech_due(self.SATURDAY + dt.timedelta(seconds=59), False)
        self.assertEqual(self.spoken, ["chat"])                             # 还没满 1 分钟
        self.mon._speech_due(self.SATURDAY + dt.timedelta(seconds=60), False)
        self.assertEqual(self.spoken, ["chat", "chat"])
        self.watch([], closedChatMinutes=30)
        self.mon._speech_due(self.SATURDAY + dt.timedelta(seconds=120), False)
        self.assertEqual(self.spoken, ["chat", "chat"])                     # 才过 1 分钟：要等满 30 分钟
        self.mon._speech_due(self.SATURDAY + dt.timedelta(seconds=60 + 1800), False)
        self.assertEqual(self.spoken, ["chat"] * 3)

    def test_chat_waits_while_an_alert_or_a_report_is_showing(self):
        """刚弹过提醒的那一会儿不唠嗑，免得把提醒的气泡顶掉；刚说完一段长的播报也一样。
        “到这个时刻为止不唠”是按真的钟点算的，这儿也用真的钟点（定时播报关掉，免得撞上）。"""
        self.cfg.read_dict({"report": {"times": ""}})
        self.store.save_user_indicator("测试", MINE["source"])
        self.watch(["测试"])
        self.use(rows(FLAT, opens=FLAT[:-1] + [99.0]))
        self.mon.evaluate()                                     # 出了信号：提醒
        self.assertEqual(len(self.got), 1)
        self.mon._chat_due = True
        self.mon._speech_due(dt.datetime.now(), False)
        self.assertEqual(self.spoken, [])
        self.mon._quiet_until = 0.0                             # 气泡下去了：接着唠
        self.mon._speech_due(dt.datetime.now(), False)
        self.assertEqual(self.spoken, ["chat"])
        now = dt.datetime.now()
        self.mon._speak(narrative.report(self.mon, now), 120, "report", now)
        self.mon._chat_at = 0.0
        self.mon._speech_due(dt.datetime.now(), False)
        self.assertEqual(self.spoken, ["chat", "report"])                      # 播报那两分钟里不唠

    def test_the_loop_chats_after_each_check(self):
        """后台循环里：按检查间隔到点的那一遍、没有新信号，说一句。检查间隔设成 1 秒，两秒多里就至少两句。"""
        self.watch([], checkSeconds=1)
        self.use(rows(FLAT))
        old, monitor_mod.CHECK_STEPS = monitor_mod.CHECK_STEPS, (1, 3600)
        self.run_loop()
        try:
            deadline = time.time() + 5
            while not self.mon._evaluated_at and time.time() < deadline:
                time.sleep(0.05)
            self.mon._quiet_until = 0.0                        # 招呼那一声不等了，只看后面每检查一遍那一句
            del self.spoken[:]
            time.sleep(2.4)
        finally:
            self.mon.stop()
            monitor_mod.CHECK_STEPS = old
        self.mon._thread.join(3)
        self.assertGreaterEqual(len(self.spoken), 2, self.spoken)
        self.assertEqual(set(self.spoken), {"chat"})

    def test_the_loop_keeps_chatting_while_an_old_signal_still_counts(self):
        """提醒过的信号在提醒窗口里每一遍都会重新算出来（已经提醒过，不再发）：不能因为它一直占着，就不唠嗑了。
        2026-12-11 上午上线时真猫就吃过这个亏——招呼完一句都没说。"""
        self.store.save_user_indicator("测试", MINE["source"])
        self.watch(["测试"], checkSeconds=1)
        self.use(rows(FLAT, opens=FLAT[:-1] + [99.0]))             # 最后一根是阳线：信号提醒一回，之后每遍都还算它在窗口里
        old, monitor_mod.CHECK_STEPS = monitor_mod.CHECK_STEPS, (1, 3600)
        self.run_loop()
        try:
            deadline = time.time() + 5
            while not self.mon._evaluated_at and time.time() < deadline:
                time.sleep(0.05)
            self.mon._quiet_until = 0.0                            # 提醒的气泡不等了
            self.mon._greeted = True                               # 头一遍弹了提醒：招呼本来要等气泡收了才来，这儿当作已经打过
            del self.spoken[:]
            time.sleep(2.4)
        finally:
            self.mon.stop()
            monitor_mod.CHECK_STEPS = old
        self.mon._thread.join(3)
        self.assertEqual(len(self.got), 1)                        # 信号只提醒了一回
        self.assertEqual(self.mon.announced, [])
        self.assertGreaterEqual(len([kind for kind in self.spoken if kind == "chat"]), 2, self.spoken)


class StoreAlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_remind_")
        self.store = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_last_dates_outlive_the_trimmed_list(self):
        tag = "%s|规则甲" % SYMBOL
        self.store.mark_alert([SYMBOL, "规则甲", "2026-12-08", "盘中"])
        self.store.mark_alert([SYMBOL, "规则甲", "2026-12-09", "收盘"])
        self.store.mark_alert([SYMBOL, "规则甲", "2026-12-03", "收盘"])       # 补记一条早的：不覆盖晚的
        self.store.mark_alert([SYMBOL, "规则乙", "2026-12-01", "收盘"])
        self.assertEqual(self.store.alerts()["last"], {tag: "2026-12-09", "%s|规则乙" % SYMBOL: "2026-12-01"})
        for i in range(600):                               # sent 只留最近 500 条
            self.store.mark_alert(["sz%06d" % i, "别的", "2026-01-01", "收盘"])
        data = self.store.alerts()
        self.assertEqual((len(data["sent"]), data["last"][tag]), (500, "2026-12-09"))

    def test_history_keeps_the_last_2000(self):
        """提醒过的信号（“信号历史”翻的那份）留最近 2000 条，旧的挤掉。"""
        with open(os.path.join(self.tmp, "alerts.json"), "w", encoding="utf-8") as f:
            json.dump({"sent": [], "last": {}, "history": [{"rule": "规则", "n": n} for n in range(2004, -1, -1)]}, f)    # 新的在前
        self.store.mark_alert([SYMBOL, "规则", "2026-12-01", "收盘"], {"rule": "规则", "n": 2005})
        history = self.store.alerts()["history"]
        self.assertEqual((len(history), history[0]["n"], history[-1]["n"]), (2000, 2005, 6))

    def test_replacing_waits_for_the_reader(self):
        """改名的那一下正好有别的线程在读这个文件（Windows 上不让覆盖）：等一小会儿再试，这一条不丢。"""
        real, calls = store.os.replace, []

        def busy(src, dst):
            calls.append(src)
            if len(calls) < 3:
                raise PermissionError(13, "另一个程序正在使用此文件")
            return real(src, dst)

        with mock.patch.object(store.os, "replace", busy), mock.patch.object(store.time, "sleep", lambda seconds: None):
            self.store.mark_alert([SYMBOL, "规则", "2026-12-01", "收盘"])
        self.assertEqual((len(calls), self.store.alerts()["sent"]), (3, [[SYMBOL, "规则", "2026-12-01", "收盘"]]))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "alerts.json.tmp")))
        with mock.patch.object(store.os, "replace", side_effect=PermissionError(13, "一直被占着")), \
                mock.patch.object(store.time, "sleep", lambda seconds: None):
            with self.assertRaises(PermissionError):
                self.store.mark_alert([SYMBOL, "规则", "2026-12-02", "收盘"])   # 试了几次还不行：如实报错

    def test_old_file_without_last_is_filled_in(self):
        """老版本的 alerts.json 里只有 sent：最近一次提醒的日期从它里面补出来。"""
        with open(os.path.join(self.tmp, "alerts.json"), "w", encoding="utf-8") as f:
            json.dump({"sent": [["sh600519", "甲", "2026-12-01", "收盘"], ["sh600519", "甲", "2026-12-08", "盘中"],
                                ["sh600519", "乙", "2026-12-03", "收盘"], "坏数据"], "history": [{"x": 1}]}, f)
        data = self.store.alerts()
        self.assertEqual(data["last"], {"sh600519|甲": "2026-12-08", "sh600519|乙": "2026-12-03"})
        self.assertEqual(data["history"], [{"x": 1}])

    def test_missing_or_broken_file(self):
        empty = {"sent": [], "history": [], "last": {}}
        self.assertEqual(self.store.alerts(), empty)
        with open(os.path.join(self.tmp, "alerts.json"), "w", encoding="utf-8") as f:
            f.write("[1, 2")
        self.assertEqual(self.store.alerts(), empty)


def pf_quote(symbol=SYMBOL, name="贵州茅台", price=100.0, prev=99.0):
    """给模拟持仓用的报价：带两档盘口和涨跌停价。"""
    return quotes.Quote(symbol=symbol, name=name, price=price, prev_close=prev, price_text="%.2f" % price,
                        date="20261210", pct=(price / prev - 1) * 100, time="10:00:00", open=0.0, high=0.0, low=0.0,
                        volume=0.0, bids=[[price - 0.01, 5]], asks=[[price + 0.01, 5]],
                        limit_up=round(prev * 1.1, 2), limit_down=round(prev * 0.9, 2))


class HoldingsScheduleTests(unittest.TestCase):
    """模拟持仓的盈亏提醒什么时候说（monitor 的 _holdings_due / say_holdings）：收盘总结跟在盘后复盘后面、半小时内只一回；
    盘中按「提醒」页的间隔、数字没变不重复、空仓和关了开关不说；引擎要行情的代码带上持仓里的。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_holdings_")
        self.no_network = (quotes.fetch_quotes, quotes.sources.fetch_kline, quotes.sources.fetch_factors)
        quotes.fetch_quotes = lambda symbols: (_ for _ in ()).throw(AssertionError("测试里不该联网"))
        quotes.sources.fetch_kline = quotes.sources.fetch_factors = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("测试里不该联网"))
        self.store = Store(self.tmp)
        self.store.add_symbols([(SYMBOL, "贵州茅台")])
        self.store.save_rules([])
        self.cfg = configparser.ConfigParser()
        self.spoken, self.held, self.logs = [], [], []
        self.mon = Monitor(self.store, self.cfg, log=self.logs.append)
        self.mon.on("speech", lambda lines, seconds, kind: self.spoken.append((kind, list(lines))))
        self.mon.on("holdings", lambda final: self.held.append(final))
        self.pf = portfolio.Portfolio(self.store, self.mon, log=self.logs.append)
        self.mon.portfolio = self.pf

    def tearDown(self):
        self.mon.stop()
        quotes.fetch_quotes, quotes.sources.fetch_kline, quotes.sources.fetch_factors = self.no_network
        shutil.rmtree(self.tmp, ignore_errors=True)

    def hold(self, day="2026-12-09", price=101.0):
        """登记一笔持仓（2026-12-10 之前买的：今天全可卖），行情给 101。"""
        self.pf.entry(SYMBOL, 100.0, 100, day, quote=pf_quote(price=100.0, prev=100.0), now=dt.datetime(2026, 12, 10, 9, 0))
        self.mon.last_quotes[SYMBOL] = pf_quote(price=price, prev=100.0)

    def test_the_closing_summary_and_its_half_hour_window(self):
        """收盘后（盘后复盘的钟点之后）说一段今天的总结；半小时内重启不重播，过了就不再说。"""
        self.hold()
        self.mon._closed = ""
        plan = self.mon.schedule()
        at = dt.datetime.combine(dt.date(2026, 12, 10), schedule.post_time(plan))
        self.assertTrue(self.mon._holdings_due(at + dt.timedelta(minutes=2), True, plan))
        self.assertEqual(self.spoken[-1][0], "holdings")
        self.assertTrue(self.spoken[-1][1][0].startswith("今天的模拟持仓收盘总结。"))
        self.assertTrue(any("赚" in line for line in self.spoken[-1][1]))
        self.assertEqual(self.held, [True])                                   # pet.py 听着：总结说完了让 AI 分析一遍
        self.assertFalse(self.mon._holdings_due(at + dt.timedelta(minutes=3), True, plan))     # 这半小时里不重播
        self.assertFalse(self.mon._holdings_due(at + dt.timedelta(minutes=31), True, plan))    # 过了复盘的补播窗口也不再补

    def test_intraday_follows_the_interval_and_skips_repeats(self):
        """盘中按间隔说；间隔没到不说，到了但数字和上回一样也不说，行情变了才说。午休不说。"""
        self.hold()
        plan = self.mon.schedule()
        now = dt.datetime(2026, 12, 10, 10, 30)
        self.mon._holdings_at = 0.0
        self.assertTrue(self.mon._holdings_due(now, True, plan))
        self.assertEqual(self.spoken[-1][0], "holdings")
        self.assertFalse(self.held)                                           # 盘中的不说成总结
        self.assertFalse(self.mon._holdings_due(now + dt.timedelta(minutes=5), True, plan))   # 间隔没到
        later = now + dt.timedelta(minutes=16)
        self.assertFalse(self.mon._holdings_due(later, True, plan))           # 到了间隔，数字没变：不重复
        real_lunch = schedule.is_lunch                                        # 午休（要存下原来的，别把模块改坏了）
        monitor_mod.schedule.is_lunch = lambda now: True
        try:
            self.mon.last_quotes[SYMBOL] = pf_quote(price=103.0, prev=100.0)  # 行情变了
            self.assertFalse(self.mon._holdings_due(later + dt.timedelta(seconds=1), True, plan))
        finally:
            monitor_mod.schedule.is_lunch = real_lunch
        self.assertTrue(self.mon._holdings_due(dt.datetime(2026, 12, 10, 13, 10), True, plan))     # 下午开盘：数字和上回不一样，说

    def test_silent_when_switched_off_or_empty(self):
        plan = self.mon.schedule()
        now = dt.datetime(2026, 12, 10, 10, 30)
        self.mon._holdings_at = 0.0
        self.assertFalse(self.mon._holdings_due(now, True, plan))             # 空仓、今天也没买卖：不说
        self.hold()
        settings = self.store.settings()
        settings["holdings"] = {"on": False, "minutes": 15}
        self.store.save_settings(settings)
        self.assertFalse(self.mon._holdings_due(now, True, plan))             # 「提醒」页的开关关了
        at = dt.datetime.combine(dt.date(2026, 12, 10), schedule.post_time(plan))
        self.assertFalse(self.mon._holdings_due(at + dt.timedelta(minutes=2), True, plan))
        self.assertEqual((self.spoken, self.held), ([], []))

    def test_say_holdings_by_hand(self):
        """板块上的「让小猫说一遍」：空仓返回 None、不说话；有持仓就说一遍今天的盈亏。"""
        self.assertIsNone(self.mon.say_holdings(dt.datetime(2026, 12, 10, 10, 0)))
        self.assertEqual(self.spoken, [])
        self.hold()
        lines = self.mon.say_holdings(dt.datetime(2026, 12, 10, 10, 0))
        self.assertEqual(self.spoken[-1], ("holdings", list(lines)))
        self.assertEqual(lines[-1], narrative.RISK)                           # 末尾照旧是风险提示

    def test_quote_symbols_include_held_stocks(self):
        """持仓里、挂单里的代码也取行情，哪怕它不在自选里。"""
        base = self.mon.quote_symbols()
        self.assertNotIn("sz000425", base)
        self.pf.entry("sz000425", 10.0, 200, "2026-12-08", quote=pf_quote("sz000425", "东晶电子", 10.0, 10.0),
                      now=dt.datetime(2026, 12, 10, 9, 0))
        symbols = self.mon.quote_symbols()
        self.assertIn("sz000425", symbols)
        self.pf.place("sz000425", "buy", 9.9, 100, pf_quote("sz000425", "东晶电子", 10.0, 10.0),
                      now=dt.datetime(2026, 12, 10, 9, 30))
        self.assertEqual(self.mon.quote_symbols(), symbols)                   # 已在持仓里：不重复


if __name__ == "__main__":
    unittest.main()
