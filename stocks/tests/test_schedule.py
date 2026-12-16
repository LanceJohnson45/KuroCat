"""一天的安排（schedule.py）和监控引擎按时段走：盘前提醒、盘中、盘后复盘各做什么、什么时候取数、休市怎么办、
添加自选取一次；另外是盘前、复盘那两段话。用的是临时数据目录和编出来的 K 线，不联网，不碰 data/。"""
import configparser
import datetime as dt
import json
import os
import re
import shutil
import tempfile
import time
import unittest

import indicators
import cat_protocol as kurocat
import narrative
import quotes
import schedule
import sources
from bars import Quote
from formula_lang import Bars
from monitor import Monitor
from store import Store

SYMBOL, INDEX = "sh600519", "sh000001"
MINE = {"name": "测试", "source": "阳线:CLOSE>OPEN,NODRAW;\n阴线:CLOSE<OPEN,NODRAW;", "desc": ""}
TODAY, YESTERDAY = dt.date(2026, 12, 10), dt.date(2026, 12, 9)            # 周四、周三
RULES = [{"name": "测买", "side": "buy", "expr": '"测试.阳线"', "conds": []},
         {"name": "测卖", "side": "reduce", "expr": '"测试.阴线"', "valid": 1, "conds": []}]     # 测卖只管 1 天：两天前成立的不算它现在的方向


def weekdays(count, end):
    """以 end 为最后一根，往前数 count 个交易日的日期。"""
    out = []
    while len(out) < count:
        if end.weekday() < 5:
            out.append(end.isoformat())
        end -= dt.timedelta(days=1)
    return out[::-1]


def at(day, clock):
    return dt.datetime.combine(day, dt.time(*clock))


def rows(dates, closes, opens=None):
    """K 线：开价等于收价（不阳不阴），除非另外给了开价。"""
    opens = closes if opens is None else opens
    return [quotes.Bar(date, o, max(o, c), min(o, c), c, 1000.0) for date, o, c in zip(dates, opens, closes)]


def evaluator(store, bars):
    return indicators.Evaluator(store.library(), Bars.from_rows(bars))


def quote(symbol, name, price, prev, when="20261210"):
    return Quote(symbol=symbol, name=name, price=price, prev_close=prev, price_text="%.2f" % price, date=when,
                 pct=(price / prev - 1) * 100, time="09:20:03", open=0.0, high=0.0, low=0.0, volume=0.0)


def no_network(*a, **kw):
    raise AssertionError("测试里不该联网")


class ScheduleTests(unittest.TestCase):
    """schedule.py：设置怎么存、几点做什么。"""

    def test_load_fills_defaults_and_drops_nonsense(self):
        self.assertEqual(schedule.load(None), {"intraday": True, "unconfirmed": True, "pre": True, "preMinutes": 10, "post": True, "postMinutes": 10})
        self.assertEqual(schedule.load("garbage", unconfirmed=False)["unconfirmed"], False)       # 没设过：听 config.ini 的 live_alerts
        out = schedule.load({"intraday": "关", "pre": False, "preMinutes": 99, "postMinutes": True, "unconfirmed": False})
        self.assertEqual(out, {"intraday": True, "unconfirmed": False, "pre": False, "preMinutes": 10, "post": True, "postMinutes": 10})
        self.assertEqual(schedule.load({"preMinutes": 60, "postMinutes": 1})["preMinutes"], 60)

    def test_times_are_clamped(self):
        """盘前提醒再早也早不过 9:15（集合竞价开始了才有今天的行情）；复盘最早 15:06（15:05 以前这根 K 线还没走完）。"""
        plan = schedule.load({"preMinutes": 10, "postMinutes": 10})
        self.assertEqual((schedule.pre_time(plan), schedule.post_time(plan)), (dt.time(9, 20), dt.time(15, 10)))
        plan = schedule.load({"preMinutes": 60, "postMinutes": 1})
        self.assertEqual((schedule.pre_time(plan), schedule.post_time(plan)), (dt.time(9, 15), dt.time(15, 6)))
        plan = schedule.load({"preMinutes": 1, "postMinutes": 60})
        self.assertEqual((schedule.pre_time(plan), schedule.post_time(plan)), (dt.time(9, 29), dt.time(16, 0)))

    def test_next_fetch(self):
        """下一次取数是什么时候：盘前提醒、盘中、盘后复盘，跳过周末。"""
        plan = schedule.load({})
        monday = dt.date(2026, 12, 7)
        self.assertEqual(schedule.next_fetch(plan, at(monday, (8, 0))), (dt.time(9, 20), "今天 09:20 盘前提醒"))
        self.assertEqual(schedule.next_fetch(plan, at(monday, (9, 20, 30))), (dt.time(9, 25), "今天 09:25 盘中"))
        self.assertEqual(schedule.next_fetch(plan, at(monday, (16, 0))), (dt.time(9, 20), "明天 09:20 盘前提醒"))
        self.assertEqual(schedule.next_fetch(plan, at(dt.date(2026, 12, 11), (16, 0)))[1], "周一 09:20 盘前提醒")      # 周五收盘后
        self.assertEqual(schedule.next_fetch(schedule.load({"pre": False}), at(monday, (8, 0))), (dt.time(9, 25), "今天 09:25 盘中"))
        self.assertEqual(schedule.next_fetch(schedule.load({"pre": False, "intraday": False}), at(monday, (8, 0)))[1], "今天 15:10 盘后复盘")
        self.assertEqual(schedule.next_fetch(schedule.load({"pre": False, "intraday": False, "post": False}), at(monday, (8, 0))), None)

    def test_say_when(self):
        today = dt.date.today()
        make = lambda days: (today - dt.timedelta(days=days)).strftime("%Y-%m-%d") + " 15:10"  # noqa: E731
        three = "周" + schedule.WEEKDAYS[(today - dt.timedelta(days=3)).weekday()] + " 15:10"
        self.assertEqual([schedule.say_when(x) for x in (make(0), make(1), make(3), make(8), "", None, "昨天")],
                         ["15:10", "昨天 15:10", three, (today - dt.timedelta(days=8)).isoformat() + " 15:10", "", "", ""])


class FakeContext:
    """替掉 Monitor.context：K 线和计算器都是现成的；顺手记下调用的时候引擎是不是在“只算走完的 K 线”。"""

    def __init__(self, mon, data):
        self.mon, self.data, self.settled = mon, data, []

    def __call__(self, symbol, now=None, period="day"):
        self.settled.append(self.mon._settled)
        return self.data[symbol]


class FakeMon:
    """给 narrative 用的假引擎：自选、报价、分档、今天收盘成立的信号、下一次取数。"""

    def __init__(self, items, classes=None, today_hits=None, following="明天 09:20 盘前提醒", rest=False, ma5=True):
        self.items, self.classes = items, classes or {}
        self.last_quotes, self.today_hits, self.following = {}, today_hits or {}, following
        self.market = {"rest": rest, "ma5": ma5}
        self.store = self                                                      # narrative 用的是 mon.store.watchlist()

    def watchlist(self):
        return self.items

    def next_fetch(self, now=None):
        return self.following


def watch(*pairs):
    return [{"symbol": s, "name": n} for s, n in pairs]


class SpeechTests(unittest.TestCase):
    """盘前提醒、盘后复盘那两段话。"""

    def test_pre_open(self):
        mon = FakeMon(watch((SYMBOL, "贵州茅台"), ("sz000001", "平安银行"), ("sz002199", "东晶电子")),
                      {SYMBOL: {"side": "buy", "reason": "买入股票 今天"}, "sz000001": {"side": "watch", "reason": "没有明显信号"}})
        mon.last_quotes = {INDEX: quote(INDEX, "上证指数", 3652.71, 3632.0), SYMBOL: quote(SYMBOL, "贵州茅台", 101.0, 100.0),
                           "sz000001": quote("sz000001", "平安银行", 9.70, 10.0), "sz002199": quote("sz002199", "东晶电子", 9.98, 10.0)}
        self.assertEqual(narrative.pre_open(mon, at(TODAY, (9, 20))), [
            "【09:20 盘前提醒】", "上证指数集合竞价 3652.71，涨 0.57%", "按昨天收盘算，目前建议买入：贵州茅台。",
            "集合竞价里：平安银行低开 3.00%", "9:30 开盘，9:35 以后再看走势，不急着追。", narrative.RISK])

    def test_pre_open_with_nothing_moving_and_no_index(self):
        mon = FakeMon(watch((SYMBOL, "贵州茅台")))
        mon.last_quotes = {SYMBOL: quote(SYMBOL, "贵州茅台", 100.5, 100.0)}
        lines = narrative.pre_open(mon, at(TODAY, (9, 15)))
        self.assertEqual(lines[1:4], ["大盘：暂时取不到上证指数", "按昨天收盘算，目前没有自选触发信号。", "集合竞价里：目前没有动得大的"])

    def test_review(self):
        mon = FakeMon(watch((SYMBOL, "贵州茅台"), ("sz000001", "平安银行"), ("sz002199", "东晶电子"), ("sz002515", "金字火腿")),
                      {SYMBOL: {"side": "buy", "reason": "买入股票 今天"}, "sz002199": {"side": "reduce", "reason": "准备现金 今天"}},
                      today_hits={SYMBOL: [("贵州茅台", "买入股票")], "sz002199": [("东晶电子", "KDJ·金叉"), ("东晶电子", "站上20日线")]})
        mon.last_quotes = {INDEX: quote(INDEX, "上证指数", 3652.71, 3632.0), SYMBOL: quote(SYMBOL, "贵州茅台", 105.2, 100.0),
                           "sz000001": quote("sz000001", "平安银行", 9.90, 10.0), "sz002199": quote("sz002199", "东晶电子", 9.49, 10.0),
                           "sz002515": quote("sz002515", "金字火腿", 4.79, 4.79)}
        self.assertEqual(narrative.review(mon, at(TODAY, (15, 10))), [
            "【15:10 盘后复盘】", "大盘（上证指数）3652.71，涨 0.57%，站在 5 日线上方",
            "今天 1 只涨、2 只跌、1 只平；领涨 贵州茅台 涨 5.20%，领跌 东晶电子 跌 5.10%。",
            "收盘确认的信号：贵州茅台：买入股票；东晶电子：KDJ·金叉；东晶电子：站上20日线",
            "建议买入：贵州茅台（买入股票 今天）", "建议减仓：东晶电子（准备现金 今天）", "准备入场：都没有",
            "下次取数：明天 09:20 盘前提醒", narrative.RISK])

    def test_review_with_nothing_confirmed(self):
        mon = FakeMon(watch((SYMBOL, "贵州茅台")), following="", rest=True)
        lines = narrative.review(mon, at(TODAY, (15, 10)))
        self.assertEqual(lines[1:5], ["大盘：今天没有行情（休市）", "今天 0 只涨、0 只跌。", "收盘确认的信号：今天没有新成立的", "建议买入、准备入场、建议减仓：都没有"])
        self.assertNotIn("下次取数：", " / ".join(lines))

    def test_review_starts_with_the_market_on_the_cat(self):
        lines = ["【15:10 盘后复盘】", "大盘（上证指数）3652.71，涨 0.57%", "今天 1 只涨、0 只跌。", "建议买入：贵州茅台（买入股票 今天）"]
        self.assertEqual(kurocat.report_lines(lines, market_first=True)[0], "大盘（上证指数）3652.71，涨 0.57%")
        self.assertEqual(kurocat.report_lines(lines)[-1], "大盘（上证指数）3652.71，涨 0.57%")       # 定时播报还是大盘放后面


class DayTests(unittest.TestCase):
    """监控引擎按时段走。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_day_")
        self.old = (quotes.fetch_quotes, sources.fetch_kline, sources.fetch_factors, sources._entries, quotes._until, quotes._allowed,
                    quotes.STALE, quotes.NOFACTORS)
        quotes.fetch_quotes = sources.fetch_kline = sources.fetch_factors = no_network
        quotes._until, quotes._allowed, quotes.STALE, quotes.NOFACTORS = 0.0, set(), set(), set()
        self.store = Store(self.tmp)
        self.store.add_symbols([(SYMBOL, "贵州茅台")])
        self.store.save_user_indicator(MINE["name"], MINE["source"])
        self.store.save_rules([dict(r) for r in RULES])
        self.cfg = configparser.ConfigParser()
        self.cfg.read_dict({"report": {"times": "09:35, 15:06"}})
        self.got, self.spoken, self.logs, self.polled = [], [], [], []
        self.mon = Monitor(self.store, self.cfg, log=self.logs.append)
        self.mon.on("alerts", lambda alerts: self.got.extend(alerts))
        self.mon.on("speech", lambda lines, seconds, kind: self.spoken.append((kind, lines)))
        self.mon.poll_quotes = self.poll
        self.tape = {INDEX: quote(INDEX, "上证指数", 3652.71, 3632.0), SYMBOL: quote(SYMBOL, "贵州茅台", 100.0, 99.0)}

    def tearDown(self):
        (quotes.fetch_quotes, sources.fetch_kline, sources.fetch_factors, sources._entries, quotes._until, quotes._allowed,
         quotes.STALE, quotes.NOFACTORS) = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def poll(self, now=None, drop=True):
        """替掉 poll_quotes：不联网，把编好的报价交给引擎（照真的一样把它返回）；“数据更新到”也照真的一样记。"""
        now = now or dt.datetime.now()
        self.polled.append(drop)
        self.mon.last_quotes.update(self.tape)
        if not self.mon._resting(now):
            self.mon._data_at = now.strftime("%Y-%m-%d %H:%M")
        return {s: self.tape[s] for s in self.mon.quote_symbols() if s in self.tape}     # 自选，加上证指数（真的一样带着）

    def use(self, dates, opens):
        """给引擎两份 K 线：上证指数一路涨 1 块；这只自选收盘都是 100、按 opens 给开价（开 99 收 100 是阳线，开 101 收 100 是阴线）。"""
        n = len(opens)
        mine, index = rows(dates, [100.0] * n, opens), rows(dates, [100.0 + i for i in range(n)])
        self.mon.context = FakeContext(self.mon, {SYMBOL: (mine, evaluator(self.store, mine)), INDEX: (index, evaluator(self.store, index))})

    def kinds(self):
        return [kind for kind, _ in self.spoken]

    def plan(self, **fields):
        return self.mon.set_schedule(fields)

    # ---------- 设置 ----------
    def test_schedule_settings(self):
        self.assertEqual(self.mon.schedule(), dict(schedule.DEFAULTS, unconfirmed=True))
        self.cfg.read_dict({"monitor": {"live_alerts": "false"}})
        self.assertEqual(self.mon.schedule()["unconfirmed"], False)                # 没在页面上设过：听 config.ini 的
        self.assertEqual(self.plan(preMinutes=5, post=False), dict(schedule.DEFAULTS, preMinutes=5, post=False, unconfirmed=False))
        self.assertEqual(self.store.settings()["schedule"], {"intraday": True, "unconfirmed": False, "pre": True, "preMinutes": 5, "post": False, "postMinutes": 10})
        self.assertTrue(self.mon._once)
        for fields in ({"pre": "关"}, {"preMinutes": 0}, {"postMinutes": 61}, {"postMinutes": "10"}, {}):
            with self.assertRaises(ValueError):
                self.plan(**fields)

    def test_status_line_outside_the_session(self):
        self.use(weekdays(3, YESTERDAY), [100.0] * 3)
        self.assertEqual(self.mon.status_text(at(TODAY, (20, 0))), "1 只自选 · 数据更新到 还没取过")
        self.mon._data_at = dt.date.today().strftime("%Y-%m-%d") + " 15:10"
        self.assertEqual(self.mon.status_text(at(TODAY, (20, 0))), "1 只自选 · 数据更新到 15:10")
        self.assertEqual(self.mon.next_fetch(at(TODAY, (20, 0))), "明天 09:20 盘前提醒")

    # ---------- 休市 ----------
    def test_a_quote_from_an_earlier_day_means_resting(self):
        self.tape[INDEX] = quote(INDEX, "上证指数", 3652.71, 3632.0, when="20261209")
        self.mon.last_quotes.update(self.tape)
        self.assertTrue(self.mon._resting(at(TODAY, (10, 0))))
        self.assertFalse(self.mon.trading_today(at(TODAY, (10, 0))))
        for bad in ("", "20261", None, "20261211"):
            self.tape[INDEX].date = bad
            self.assertFalse(self.mon._resting(at(TODAY, (10, 0))))                # 报价上没有日期的、看不懂的：分不清就按开市算
        self.assertFalse(Monitor(self.store, self.cfg)._resting(at(TODAY, (10, 0))))   # 还没有报价

    # ---------- 盘前提醒 ----------
    def test_pre_open_event(self):
        self.use(weekdays(3, YESTERDAY), [100.0, 100.0, 99.0])                     # 昨天那根是阳线
        self.mon._run_event("pre", at(TODAY, (9, 20)))
        self.assertEqual(self.kinds(), ["pre"])
        self.assertEqual(self.spoken[0][1][:2], ["【09:20 盘前提醒】", "上证指数集合竞价 3652.71，涨 0.57%"])
        self.assertEqual(self.polled, [False])                                    # 盘里的涨跌不算大跌
        self.assertEqual((self.mon._fired, self.mon._due(at(TODAY, (9, 21)))), ({(TODAY.isoformat(), "pre")}, None))   # 一天只来一回
        self.assertTrue(self.mon.context.settled and all(self.mon.context.settled))   # 整遍都只算走完的 K 线
        self.assertFalse(self.mon._settled)
        self.assertEqual([a["rule"] for a in self.got], ["测买"])                  # 昨天收盘成立、一直没提醒过的：照常提醒
        self.assertEqual((self.mon._data_at, self.store.settings()["dataAt"]), ("2026-12-10 09:20", "2026-12-10 09:20"))
        self.assertTrue(quotes.window_open())                                    # 取数窗口还开着，马上要算的就用得上
        self.assertTrue(any(re.search(r"盘前提醒：这一轮取数用了 \d+ 个请求", line) for line in self.logs))

    def test_pre_open_waits_for_todays_index_quote(self):
        """开盘前上证指数还是昨天收盘那条（或者今天根本是休市）：不下结论，过一会儿再看。"""
        self.tape[INDEX] = quote(INDEX, "上证指数", 3652.71, 3632.0, when="20261209")
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        self.mon._run_event("pre", at(TODAY, (9, 20)))
        self.assertEqual((self.kinds(), self.mon._fired, self.mon._closed), ([], set(), ""))
        self.assertIsNone(self.mon._due(at(TODAY, (9, 20, 5))))                    # 刚问过：先等半分钟
        self.mon._retry_at = 0.0
        self.assertEqual(self.mon._due(at(TODAY, (9, 20, 31))), "pre")
        self.tape[INDEX] = quote(INDEX, "上证指数", 3610.0, 3632.0)               # 今天的价出来了
        self.mon._run_event("pre", at(TODAY, (9, 20, 32)))
        self.assertEqual(self.spoken[0][1][1], "上证指数集合竞价 3610.00，跌 0.61%")

    def test_pre_open_drops_off_at_the_open(self):
        self.assertEqual(self.mon._due(at(TODAY, (9, 29))), "pre")
        self.assertIsNone(self.mon._due(at(TODAY, (9, 30))))                      # 开盘了就归盯盘管

    # ---------- 盘后复盘 ----------
    def test_review_event(self):
        dates = weekdays(5, TODAY)
        self.use(dates, [100.0, 100.0, 101.0, 100.0, 99.0])                      # 前天阴线、今天阳线
        self.mon._run_event("post", at(TODAY, (15, 10)))
        self.assertEqual(self.kinds(), ["post"])
        self.assertEqual(self.spoken[0][1][:5], [
            "【15:10 盘后复盘】", "大盘（上证指数）3652.71，涨 0.57%，站在 5 日线上方", "今天 1 只涨、0 只跌；领涨 贵州茅台 涨 1.01%。",
            "收盘确认的信号：贵州茅台：测买", "建议买入：贵州茅台（测买 今天）"])
        self.assertEqual([a["rule"] for a in self.got], ["测卖"])                  # 前天那条没人替它说：照常提醒
        data = self.store.alerts()
        sent = {tuple(k) for k in data["sent"]}
        self.assertIn((SYMBOL, "测买", TODAY.isoformat(), "收盘"), sent)           # 今天收盘成立的那条：记了、不另外弹（复盘里说了）
        self.assertIn((SYMBOL, "测卖", dates[-3], "收盘"), sent)
        self.assertEqual([h["rule"] for h in data["history"]], ["测买", "测卖"])
        self.assertEqual(self.mon._fired, {(TODAY.isoformat(), "post")})
        self.assertTrue(self.mon.context.settled and not any(self.mon.context.settled))
        self.assertEqual((self.mon._data_at, self.mon.next_fetch(at(TODAY, (15, 10)))), ("2026-12-10 15:10", "明天 09:20 盘前提醒"))
        self.assertTrue(any(re.search(r"盘后复盘：这一轮取数用了 \d+ 个请求", line) for line in self.logs))

    def test_review_on_a_holiday(self):
        """盘后那一下发现上证指数还是上一交易日的那一条：今天休市，说一句就不盯了，往后今天不再取数。"""
        self.tape[INDEX] = quote(INDEX, "上证指数", 3652.71, 3632.0, when="20261209")
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        self.mon._run_event("post", at(TODAY, (15, 10)))
        self.assertEqual((self.kinds(), self.mon._closed), (["chat"], TODAY.isoformat()))
        self.assertEqual(self.spoken[0][1], ["今天上证指数没有行情，休市。我就不盯盘了。"])
        self.assertEqual(self.mon._data_at, "")                                   # 休市时接口给的是旧数据：不算更新过
        self.assertEqual((self.mon._due(at(TODAY, (15, 12))), self.mon.watching(at(TODAY, (15, 12)))), (None, False))

    # ---------- 这一秒做什么 ----------
    def test_what_is_due_when(self):
        self.assertIsNone(self.mon._due(at(TODAY, (9, 19, 59))))
        self.assertEqual(self.mon._due(at(TODAY, (9, 20))), "pre")
        self.assertIsNone(self.mon._due(at(TODAY, (15, 9, 59))))
        self.assertEqual(self.mon._due(at(TODAY, (15, 10))), "post")
        self.assertEqual(self.mon._due(at(TODAY, (15, 40))), "post")               # 过了点半小时之内开机还补
        self.assertIsNone(self.mon._due(at(TODAY, (15, 41))))                      # 再晚就只剩唠嗑了
        self.assertIsNone(self.mon._due(at(dt.date(2026, 12, 12), (15, 10))))      # 周六
        data = self.store.settings()
        self.store.save_settings(dict(data, monitoring=False))
        self.assertIsNone(self.mon._due(at(TODAY, (15, 10))))
        self.store.save_settings(dict(data, monitoring=True))
        self.plan(post=False)
        self.assertIsNone(self.mon._due(at(TODAY, (15, 10))))
        self.plan(post=True, pre=False)
        self.assertIsNone(self.mon._due(at(TODAY, (9, 20))))
        self.mon._closed = TODAY.isoformat()
        self.assertIsNone(self.mon._due(at(TODAY, (15, 10))))
        self.mon._closed = ""
        self.mon._retry_at = float("inf")                                         # 上一轮出了错，还在歇着
        self.assertIsNone(self.mon._due(at(TODAY, (15, 10))))

    def test_quotes_are_polled_only_while_watching(self):
        """只有交易时段里、盘中提醒开着才拉行情。晚上页面开着也不拉；改了设置照旧马上算一遍（用缓存）。"""
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        self.mon._data_at = dt.date.today().isoformat() + " 15:10"      # 手上有数据：晚上不为页面联网（今天的，状态行上才不带日子）
        self.mon.web_focus_until, self.mon.need_quotes = float("inf"), True
        self.mon._once = False
        self.mon._tick(at(TODAY, (20, 0)), False, False, 0.0, 0.0)
        self.assertEqual((self.polled, self.mon.classes), ([], {}))
        self.mon.touch()
        self.mon._tick(at(TODAY, (20, 0)), False, False, 0.0, 0.0)
        self.assertEqual((self.polled, len(self.mon.classes)), ([], 1))           # 算了，但没联网
        self.assertEqual(self.mon.status_text(at(TODAY, (20, 0))), "1 只自选 · 数据更新到 15:10 · 日线历史偏短")   # 编的 K 线只有两根
        self.mon._once = False
        self.mon._tick(at(TODAY, (10, 0)), True, False, 0.0, 0.0)
        self.assertEqual(self.polled, [True])

    def test_first_run_fetches_once(self):
        """手上还没有过数据（刚装好，或者升级到按时段取数的头一回）：启动后先取一回，哪怕现在是晚上。
        “数据更新到”记报价自己带的时刻；取过了就不再取；紧接着的那一遍算，取数窗口还开着。"""
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        today = dt.date.today().isoformat()
        self.tape[INDEX] = quote(INDEX, "上证指数", 3652.71, 3632.0, when=today.replace("-", ""))
        self.tape[INDEX].time = "15:00:03"
        self.mon._tick(at(TODAY, (20, 0)), False, False, 0.0, 0.0)
        self.assertEqual((self.polled, quotes.window_open(), len(self.mon.classes)), ([False], True, 1))     # 拉了（不弹大跌提醒），马上算了一遍
        self.assertEqual((self.mon._data_at, self.store.settings()["dataAt"]), (today + " 15:00",) * 2)      # 不是现在，是收盘那条报价的时刻
        self.assertEqual(self.mon.status_text(at(TODAY, (20, 0))), "1 只自选 · 数据更新到 15:00 · 日线历史偏短")
        self.assertTrue(any(re.search(r"先取了一回（数据更新到 15:00），用了 \d+ 个请求", line) for line in self.logs))
        quotes._until = 0.0
        self.mon._once = False
        self.mon._tick(at(TODAY, (20, 0, 5)), False, False, 0.0, 0.0)
        self.assertEqual((self.polled, quotes.window_open()), ([False], False))   # 有数据了：晚上不再取
        with open(os.path.join(self.tmp, "last_quotes.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["at"], today + " 15:00")                # 存了一份，重启以后页面上还有的看

    def test_first_run_retries_later_and_waits_for_monitoring(self):
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        self.mon.poll_quotes = lambda now=None, drop=True: (_ for _ in ()).throw(OSError("断网了"))
        self.mon._tick(at(TODAY, (20, 0)), False, False, 0.0, 0.0)
        self.assertEqual((self.mon._data_at, self.mon._first_at > time.time()), ("", True))       # 没取到：五分钟内不再试
        self.assertTrue(any("想先取一回，没取到：断网了" in line for line in self.logs))
        self.mon._first_at = 0.0
        data = self.store.settings()
        self.store.save_settings(dict(data, monitoring=False))
        self.mon._tick(at(TODAY, (20, 0)), False, False, 0.0, 0.0)                # 监控关着：不取
        self.assertFalse(self.mon._first_at)
        self.store.save_settings(data)
        self.tape[INDEX] = quote(INDEX, "上证指数", 3652.71, 3632.0, when="20261209")   # 今天休市：报价是昨天收盘的那一条
        self.mon.poll_quotes = self.poll
        self.mon._tick(at(TODAY, (20, 0)), False, False, 0.0, 0.0)
        self.assertEqual(self.mon._data_at, "2026-12-09 09:20")                    # 记的也是报价自己带的（上一交易日的）时刻
        self.assertEqual(Monitor._quote_time({INDEX: quote(INDEX, "上证指数", 1.0, 1.0, when="x"), "a": None}), "")   # 看不懂的日期
        self.assertEqual(Monitor._quote_time({INDEX: quote(INDEX, "上证指数", 1.0, 1.0, when="20261210")}), "2026-12-10 09:20")
        late = quote(INDEX, "上证指数", 1.0, 1.0, when="20261210")               # 收盘以后接口盖的时间戳是它后台的：最晚算到 15:00
        late.time = "16:14:51"
        self.assertEqual(Monitor._quote_time({INDEX: late}), "2026-12-10 15:00")
        late.time = None
        self.assertEqual(Monitor._quote_time({INDEX: late}), "2026-12-10 00:00")

    def test_intraday_off_means_no_fetching_in_the_session(self):
        self.plan(intraday=False)
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        self.mon._data_at = "2026-12-10 09:20"      # 手上有数据：这一段只看盘中取不取
        self.mon._once = False
        self.mon._tick(at(TODAY, (10, 0)), True, False, 0.0, 0.0)
        self.assertEqual((self.polled, self.mon.classes), ([], {}))
        self.assertFalse(self.mon.watching(at(TODAY, (10, 0))))
        self.mon.classes[SYMBOL] = {}
        self.mon._chat_at = 0.0
        self.mon._speech_due(at(TODAY, (10, 0)), True)                            # 没取数，也没什么可聊的
        self.assertEqual(self.kinds(), [])

    def test_a_stale_index_quote_in_the_session_stops_the_day(self):
        """开盘后拉回来的上证指数还是上一交易日那条：今天休市，说一句，不再拉。"""
        self.tape[INDEX] = quote(INDEX, "上证指数", 3652.71, 3632.0, when="20261209")
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        self.mon._data_at = "2026-12-10 09:20"      # 手上有数据（不然头一回启动会先取一回）
        self.mon._once = False
        self.mon._tick(at(TODAY, (9, 26)), True, False, 0.0, 0.0)
        self.assertEqual((self.mon._closed, self.kinds(), self.polled), (TODAY.isoformat(), ["chat"], [True]))
        self.mon._tick(at(TODAY, (9, 26, 5)), True, False, 0.0, 0.0)
        self.assertEqual((self.polled, self.mon._data_at), ([True], "2026-12-10 09:20"))    # 休市时接口给的是旧数据：不算更新过

    def test_closing_with_a_review_pending_holds_the_alerts(self):
        """刚收市那一下：按收盘价算一遍，但盘后复盘还排着，今天收盘成立的信号先不逐条提醒，留给复盘那一并说。"""
        self.use(weekdays(3, TODAY), [100.0, 100.0, 99.0])
        self.assertTrue(self.mon._review_pending(at(TODAY, (15, 5))))
        self.mon._once, self.mon._data_at = True, "2026-12-10 14:59"
        self.mon._tick(at(TODAY, (15, 5)), False, True, 0.0, 0.0)
        self.assertEqual((self.got, self.store.alerts()["sent"]), ([], []))       # 没发、也没记
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测买 今天")
        self.assertEqual((self.mon._data_at, self.store.settings()["dataAt"]), ("2026-12-10 14:59", "2026-12-10 14:59"))   # 收市了：记下来
        self.assertFalse(self.mon._review_pending(at(TODAY, (15, 41))))            # 过了点太久，复盘赶不上了

    def test_closing_without_a_review_tells_straight_away(self):
        self.plan(post=False)
        self.use(weekdays(3, TODAY), [100.0, 100.0, 99.0])
        self.assertFalse(self.mon._review_pending(at(TODAY, (15, 5))))
        self.mon._data_at = "2026-12-10 14:59"
        self.mon._once = True
        self.mon._tick(at(TODAY, (15, 5)), False, True, 0.0, 0.0)
        self.assertEqual([a["rule"] for a in self.got], ["测买"])

    def test_a_missed_review_falls_back_to_single_alerts(self):
        """复盘那一段过了点没做成：一天只认这一回，让引擎像以前那样逐条提醒。"""
        self.assertFalse(self.mon._post_missed(at(TODAY, (15, 20))))
        self.assertTrue(self.mon._post_missed(at(TODAY, (15, 41))))
        self.assertFalse(self.mon._post_missed(at(TODAY, (15, 42))))
        self.plan(post=False)
        self.assertFalse(self.mon._post_missed(at(dt.date(2026, 12, 11), (16, 0))))
        self.plan(post=True)
        self.mon._fired.add(("2026-12-11", "post"))
        self.assertFalse(self.mon._post_missed(at(dt.date(2026, 12, 11), (16, 0))))

    # ---------- 定时播报、唠嗑 ----------
    def test_reports_after_the_close_give_way_to_the_review(self):
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        self.mon.evaluate(at(TODAY, (9, 34)), announce=False)
        self.mon._chat_at = float("inf")                                           # 这儿只看播报，不让它唠嗑
        self.mon._speech_due(at(TODAY, (9, 35)), True)
        self.assertEqual(self.kinds(), ["report"])
        self.mon._speech_due(at(TODAY, (15, 6)), False)
        self.assertEqual(self.kinds(), ["report"])                                 # 15:06 那一次播报换成了盘后复盘
        self.plan(post=False)
        self.mon._reported.clear()
        self.mon._quiet_until = 0.0                                               # 上一段播报说完了
        self.mon._speech_due(at(TODAY, (15, 6)), False)
        self.assertEqual(self.kinds(), ["report", "report"])                      # 复盘关着：照旧播报

    def test_startup_alerts_are_not_cut_off_by_the_greeting_or_a_due_report(self):
        """启动后头一遍就出了提醒：招呼和到点的定时播报都等提醒的气泡收了再说——以前提醒只闪一下就被招呼顶掉，
        紧接着又被到点的播报顶掉（2026-12-14 换装前彩排时看到的）。"""
        self.plan(post=False)
        self.cfg.read_dict({"report": {"times": "15:00"}})                        # 15:05 启动：这一档播报还在半小时的补播时间里
        self.use(weekdays(3, TODAY), [100.0, 100.0, 99.0])
        self.mon._data_at = "2026-12-10 14:59"
        self.mon._once = True
        self.mon._tick(at(TODAY, (15, 5)), False, False, 0.0, 0.0)
        self.assertEqual(([a["rule"] for a in self.got], self.kinds(), self.mon._greeted), (["测买"], [], False))   # 头顶上只有提醒
        self.assertGreater(self.mon._quiet_until, time.time())                    # 提醒的气泡停多久，就等多久
        self.mon._tick(at(TODAY, (15, 6)), False, False, 0.0, 0.0)
        self.assertEqual((self.kinds(), self.mon._greeted, len(self.got)), ([], False, 1))
        self.mon._quiet_until = 0.0                                               # 提醒的气泡收了
        self.mon._tick(at(TODAY, (15, 6)), False, False, 0.0, 0.0)
        self.assertEqual((self.kinds(), self.mon._greeted), (["chat"], True))     # 先打招呼
        self.mon._tick(at(TODAY, (15, 6)), False, False, 0.0, 0.0)
        self.assertEqual(self.kinds(), ["chat"])                                  # 招呼那一段没说完，播报再等一等
        self.mon._quiet_until = 0.0
        self.mon._tick(at(TODAY, (15, 7)), False, False, 0.0, 0.0)
        self.assertEqual(self.kinds(), ["chat", "report"])

    def test_nothing_is_spoken_when_intraday_is_off(self):
        self.plan(intraday=False, chat=True)
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        self.mon.evaluate(at(TODAY, (9, 34)), announce=False)
        self.mon._chat_at = 0.0
        self.mon._speech_due(at(TODAY, (9, 35)), True)
        self.assertEqual(self.kinds(), [])                                         # 交易时段里不取数：不播报

    # ---------- 添加自选 ----------
    def test_adding_a_symbol_fetches_once_for_it(self):
        self.use(weekdays(2, YESTERDAY), [100.0, 100.0])
        self.mon._data_at = "2026-12-10 15:10"
        quotes.fetch_quotes = lambda symbols: {s: quote(s, s, 9.9, 9.9) for s in symbols}
        found = self.mon.fetch_new(["sh600000", ""])
        self.assertEqual((list(found), found["sh600000"] is self.mon.last_quotes["sh600000"]), (["sh600000"], True))
        self.assertEqual((self.mon._data_at, quotes._allowed), ("2026-12-10 15:10", {"sh600000"}))   # “数据更新到”不动，只为它联网
        self.mon.evaluate(at(TODAY, (20, 0)), announce=False)
        self.assertEqual(quotes._allowed, set())                                   # 一轮算完，点名作废
        self.mon._data_at = ""
        self.mon.fetch_new(["sh600000"])
        self.assertRegex(self.mon._data_at, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")    # 从没取过（刚装好）：记下这一回

    def test_quotes_and_their_time_survive_a_restart(self):
        self.mon.last_quotes[SYMBOL] = quote(SYMBOL, "贵州茅台", 100.0, 99.0)
        self.mon._data_at = dt.date.today().strftime("%Y-%m-%d") + " 15:10"
        self.mon._save_quotes()
        again = Monitor(self.store, self.cfg)
        self.assertEqual((again.last_quotes[SYMBOL].price, again._data_at), (100.0, self.mon._data_at))
        self.assertEqual(again.status_text(at(TODAY, (20, 0))), "1 只自选 · 数据更新到 15:10")
        with open(os.path.join(self.tmp, "last_quotes.json"), "w", encoding="utf-8") as f:      # 老版本存的：不带时刻的一张表
            f.write('{"sh600519": {"symbol": "sh600519", "name": "贵州茅台", "price": 99.0}}')
        old = Monitor(self.store, self.cfg)
        self.assertEqual((old.last_quotes[SYMBOL].price, old._data_at), (99.0, ""))


if __name__ == "__main__":
    unittest.main()
