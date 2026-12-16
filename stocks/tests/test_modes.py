"""「总信号」背后的引擎逻辑：按周线、月线算；组合做法要两个周期同时成立，回看的时候不偷看后面的行情；
换了做法只播报一段、不逐条提醒；试算跟着做法走。
用的是临时数据目录和编的 K 线（周线、月线由日线合成），不联网，不碰 data/。"""
import configparser
import datetime as dt
import os
import shutil
import tempfile
import unittest

import indicators
import periods
import quotes
from formula_lang import Bars
from monitor import Monitor
from store import Store

SYMBOL, INDEX = "sh600519", "sh000001"
MINE = "阳线:CLOSE>OPEN,NODRAW;"                                     # 阳线：收盘比开盘高。日线、周线、月线上都是这一个意思
RULE = {"name": "测试规则", "side": "buy", "valid": 3, "expr": '"测试.阳线"', "enabled": True, "combine": "all", "conds": []}
END = dt.date(2026, 12, 31)                                          # 周四，月底最后一个工作日


def weekdays(last, count):
    """以 last（或者它之前最近的工作日）为最后一根，往前数 count 个交易日。"""
    out, day = [], last
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day -= dt.timedelta(days=1)
    return out[::-1]


DATES = weekdays(END, 130)                                           # 2026 年 5 月初到年底


class FakeContext:
    """替掉 Monitor.context：不去联网。日线是编的；周线、月线由它合成（quotes.aggregate，和取数那层用的是同一个）。"""

    def __init__(self, data, library):
        self.data, self.library, self.cache = data, library, {}

    def __call__(self, symbol, now=None, period="day"):
        key = (symbol, period)
        if key not in self.cache:
            daily = self.data[symbol]
            rows = daily if period == "day" else quotes.aggregate(daily, period)
            bench = None if symbol == INDEX else (self.data[INDEX] if period == "day" else quotes.aggregate(self.data[INDEX], period))
            self.cache[key] = (rows, indicators.Evaluator(self.library, Bars.from_rows(rows, bench)))
        return self.cache[key]


class ModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_modes_")
        self.old = (quotes.CACHE_DIR, quotes.STALE, quotes.NOFACTORS, quotes._fetched, quotes.sources.fetch_kline, quotes.sources.fetch_factors)
        quotes.CACHE_DIR, quotes.STALE, quotes.NOFACTORS, quotes._fetched = os.path.join(self.tmp, "bars"), set(), set(), {}
        quotes.sources.fetch_kline = quotes.sources.fetch_factors = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("测试里不该联网"))
        self.store = Store(os.path.join(self.tmp, "data"))
        self.store.add_symbols([(SYMBOL, "贵州茅台")])
        self.store.save_user_indicator("测试", MINE, "")
        self.store.save_settings({"indicators": ["测试"]})
        self.store.save_rules([dict(RULE)])
        self.cfg = configparser.ConfigParser()
        self.got, self.spoken, self.logs = [], [], []

    def tearDown(self):
        quotes.CACHE_DIR, quotes.STALE, quotes.NOFACTORS, quotes._fetched, quotes.sources.fetch_kline, quotes.sources.fetch_factors = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def new_monitor(self, moves=None, last=END):
        """一只自选的日线：默认每天开收都是 100；moves 里 {日期: (开, 收)}。上证指数一路平着。"""
        def build(data):
            return [quotes.Bar(date, o, max(o, c), min(o, c), c, 1000.0)
                    for date in DATES if date <= last.isoformat() for o, c in [data.get(date, (100.0, 100.0))]]
        self.mon = Monitor(self.store, self.cfg, log=self.logs.append)
        self.mon.context = FakeContext({SYMBOL: build(moves or {}), INDEX: build({})}, self.store.library())
        self.mon.on("alerts", self.got.extend)
        self.mon.on("speech", lambda lines, seconds, kind: self.spoken.append((kind, lines)))

    def pick(self, mode):
        data = self.store.settings()
        data["mode"] = mode
        self.store.save_settings(data)

    def at(self, when, **kw):
        now = dt.datetime.strptime(when, "%Y-%m-%d %H:%M")
        self.mon._market_at = 0.0
        return self.mon.evaluate(now, **kw)

    # ---------- 单个周期 ----------
    def test_weekly_mode_reads_the_weekly_bar(self):
        """做中长线：这一周开 99 收 100 是阳线，今天这根日线自己不是。周中算“盘中未确认”，开着盘中提醒才提醒。"""
        self.pick("mid")
        self.new_monitor({"2026-12-07": (99.0, 100.0)}, dt.date(2026, 12, 10))
        self.at("2026-12-10 10:00", live=False)                        # 周四盘中，没开盘中提醒
        self.assertEqual((self.mon.classes[SYMBOL]["side"], self.mon.classes[SYMBOL]["reason"]), ("buy", "测试规则 本周（盘中未确认）"))
        self.assertEqual(self.mon.last_signals[SYMBOL], "测试·阳线 12-07当周")      # 行情卡片上写“指标·信号”，不只是一个光秃秃的信号名
        self.assertEqual(self.got, [])
        self.at("2026-12-10 10:00", live=True)
        self.assertEqual([(a["key"], a["title"], a["scope"], a["when"]) for a in self.got],
                         [([SYMBOL, "测试规则（周线）", "2026-12-07", "盘中"], "贵州茅台：测试规则（周线，盘中未确认）", "周线", "盘中未确认")])
        self.assertIn("12-07 当周这根周 K 线成立。\n规则：\"测试.阳线\"\n最新价 100.0", self.got[0]["body"])
        self.assertEqual(self.store.alerts()["sent"], [[SYMBOL, "测试规则（周线）", "2026-12-07", "盘中"]])

    def test_weekly_signal_is_confirmed_at_the_end_of_the_week(self):
        self.pick("mid")
        self.new_monitor({"2026-12-07": (99.0, 100.0)}, dt.date(2026, 12, 11))
        self.assertEqual(self.at("2026-12-11 14:00", live=False), [])   # 周五盘中还没收盘：不算确认
        alerts = self.at("2026-12-11 16:00")
        self.assertEqual([(a["key"][3], a["title"], a["when"]) for a in alerts], [("收盘", "贵州茅台：测试规则（周线，12-07 当周）", "12-07当周")])
        self.assertIn("12-07 当周这根周 K 线成立。\n规则：\"测试.阳线\"\n收盘 100.0", alerts[0]["body"])
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 本周")

    def test_validity_is_counted_in_bars_of_that_period(self):
        """有效期 3 根：两周前成立的周 K 线还在有效期内，四周前的不在。"""
        self.pick("mid")
        self.new_monitor({"2026-11-23": (99.0, 100.0)}, dt.date(2026, 12, 10))
        self.at("2026-12-10 10:00")
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 2 周前")
        self.new_monitor({"2026-11-09": (99.0, 100.0)}, dt.date(2026, 12, 10))
        self.at("2026-12-10 10:00")
        self.assertEqual(self.mon.classes[SYMBOL]["side"], "watch")

    def test_monthly_mode(self):
        self.pick("long")
        self.new_monitor({"2026-12-01": (99.0, 100.0)})
        self.at("2026-12-10 10:00", live=True)
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 本月（盘中未确认）")
        self.assertEqual(self.got[0]["title"], "贵州茅台：测试规则（月线，盘中未确认）")
        self.got.clear()
        self.assertEqual(self.at("2026-12-31 14:00", live=False), [])   # 月底这天盘中还没收盘：不算确认
        alerts = self.at("2026-12-31 16:00")                            # 月 K 线的日期是 1 号：窗口按它走完的那一天（31 号）算
        self.assertEqual([(a["title"], a["body"].split("\n")[0]) for a in alerts], [("贵州茅台：测试规则（月线，2026-12）", "2026-12这根月 K 线成立。")])
        self.assertEqual(self.mon.last_signals[SYMBOL], "测试·阳线 2026-12")
        self.got.clear()
        self.at("2027-01-06 10:00", live=False)                         # 月初这一周它还在窗口里，但 31 号已经提醒过了：不再发
        self.assertEqual(self.got, [])
        self.new_monitor({"2026-11-02": (99.0, 100.0), "2026-12-01": (100.0, 99.0)}, dt.date(2027, 1, 20))   # 11 月的月 K 线是阳线
        self.at("2027-01-20 10:00", live=False)                         # 更早走完的：出了窗口
        self.assertEqual(self.got, [])
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 上月")   # 档还按有效期算（有效期 3 个月）

    # ---------- 组合：两个周期都要成立 ----------
    def test_combo_needs_both_periods_on_the_current_bar(self):
        """短线 + 中长线：日线今天这根、周线本周这根都成立才算。周一两边也都成立过，所以在提醒窗口里。"""
        self.pick("short+mid")
        self.new_monitor({"2026-12-07": (99.0, 100.0), "2026-12-10": (99.5, 100.5)}, dt.date(2026, 12, 10))
        alerts = self.at("2026-12-10 10:00", live=True)
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 今天（盘中未确认）（日线+周线）")
        self.assertEqual(self.mon.last_signals[SYMBOL], "测试·阳线（日） 12-10、测试·阳线（周） 12-07当周")
        self.assertEqual([(a["key"], a["title"]) for a in alerts], [
            ([SYMBOL, "测试规则（日线+周线）", "2026-12-07", "收盘"], "贵州茅台：测试规则（日线+周线，2026-12-07）"),
            ([SYMBOL, "测试规则（日线+周线）", "2026-12-10", "盘中"], "贵州茅台：测试规则（日线+周线，盘中未确认）")])
        self.assertEqual(alerts[1]["body"], "日线 2026-12-10这根和周线 12-07 当周这根都成立。\n周线要到周五收盘才确认。\n规则：\"测试.阳线\"\n最新价 100.5")
        self.assertEqual(alerts[0]["body"].split("\n")[:2], ["日线 2026-12-07这根和周线 12-07 当周这根都成立。", "周线要到周五收盘才确认。"])

    WEEK_UP_NO_DAILY_UP = {"2026-11-30": (97.0, 96.0), "2026-12-01": (96.0, 95.5), "2026-12-02": (95.5, 95.0),
                           "2026-12-03": (95.0, 94.5), "2026-12-04": (100.0, 99.0)}      # 一周开 97 收 99 是阳线，可日线一根阳线都没有

    def test_combo_does_not_peek_at_the_rest_of_the_week(self):
        """反例：周二日线是阳线，今天（周四）日线是阴线；这一周的周 K 线现在是阳线，可到周二为止它还不是。
        要是拿现在的周 K 线去套周二，就会把周二算成“同时成立”——两个周期各自单独看都有信号，合起来没有。"""
        moves = {"2026-12-07": (101.0, 100.0), "2026-12-08": (99.5, 100.0), "2026-12-10": (102.0, 101.5)}
        self.pick("short+mid")
        self.new_monitor(moves, dt.date(2026, 12, 10))
        self.at("2026-12-10 10:00", live=True)
        self.assertEqual((self.mon.classes[SYMBOL]["side"], self.got), ("watch", []))
        self.pick("short")                                            # 只看日线：周二那根阳线还在有效期内
        self.new_monitor(moves, dt.date(2026, 12, 10))
        self.at("2026-12-10 10:00")
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 2 天前")
        self.pick("mid")                                              # 只看周线：本周这根是阳线
        self.new_monitor(moves, dt.date(2026, 12, 10))
        self.at("2026-12-10 10:00")
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 本周（盘中未确认）")

    def test_combo_ignores_a_signal_on_one_period_only(self):
        self.pick("short+mid")
        self.new_monitor({"2026-12-10": (99.5, 100.0)}, dt.date(2026, 12, 10))       # 只有日线是阳线，周线开收一样
        self.at("2026-12-10 10:00", live=True)
        self.assertEqual((self.mon.classes[SYMBOL]["side"], self.got), ("watch", []))
        self.new_monitor(self.WEEK_UP_NO_DAILY_UP, dt.date(2026, 12, 7))              # 只有上一周的周 K 线是阳线
        self.at("2026-12-07 10:00")
        self.assertEqual((self.mon.classes[SYMBOL]["side"], self.got), ("watch", []))
        self.pick("mid")                                            # 换成只看周线，它就是建议买入
        self.new_monitor(self.WEEK_UP_NO_DAILY_UP, dt.date(2026, 12, 7))
        self.at("2026-12-07 10:00")
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 上周")

    def test_week_and_month_combo(self):
        self.pick("mid+long")
        self.new_monitor({"2026-12-01": (99.0, 100.0), "2026-12-07": (100.0, 101.0), "2026-12-08": (101.0, 100.5),
                          "2026-12-09": (100.0, 100.5), "2026-12-10": (100.5, 100.5)}, dt.date(2026, 12, 10))   # 本周开 100 收 100.5，本月开 99 收 100.5
        alerts = self.at("2026-12-10 10:00", live=True)
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 本周（盘中未确认）（周线+月线）")
        self.assertEqual([(a["key"], a["title"]) for a in alerts],
                         [([SYMBOL, "测试规则（周线+月线）", "2026-12-07", "盘中"], "贵州茅台：测试规则（周线+月线，盘中未确认）")])
        self.assertEqual(alerts[0]["body"].split("\n")[:3],
                         ["周线 12-07 当周这根和月线 2026-12这根都成立。", "月线要到月底收盘才确认。", "规则：\"测试.阳线\""])
        self.assertEqual(self.mon.last_signals[SYMBOL], "测试·阳线（周） 12-07当周、测试·阳线（月） 2026-12")

    # ---------- 换做法 ----------
    def test_switching_announces_once_and_does_not_burst(self):
        """换了做法：存进设置、马上重算。那一遍当前成立的信号只进小猫的汇总，不逐条提醒（先记成“已提醒”）。"""
        self.new_monitor(self.WEEK_UP_NO_DAILY_UP, dt.date(2026, 12, 7))
        self.at("2026-12-07 10:00")                                   # 周一。上一周的周 K 线开 97 收 99 是阳线，日线一根阳线都没有
        self.assertEqual((self.mon.classes[SYMBOL]["side"], self.got, self.spoken), ("watch", [], []))
        self.mon.set_mode("mid")
        self.assertEqual((self.store.settings()["mode"], self.mon.signal_mode()), ("mid", "mid"))
        self.assertTrue(self.mon._once and self.mon._mode_pending)
        self.at("2026-12-07 10:00")
        self.assertEqual(self.got, [])                                # 没有逐条提醒
        self.assertIn([SYMBOL, "测试规则（周线）", "2026-11-30", "收盘"], self.store.alerts()["sent"])    # 记成了“已提醒”
        self.assertEqual(self.store.alerts()["history"], [])
        self.assertEqual(self.spoken, [("mode", [
            "当前我们进入了中长线状态，所有信号按周线算。", "大盘：暂时取不到上证指数",
            "建议买入：贵州茅台（测试规则 上周）", "准备入场、建议减仓：都没有", "技术分析不代表未来收益，股市有风险，入市需谨慎"])])
        self.assertFalse(self.mon._mode_pending)
        self.at("2026-12-07 10:00")                                   # 之后再算：和平常一样，不重复播报
        self.assertEqual(len(self.spoken), 1)
        self.new_monitor({"2026-12-07": (99.0, 100.0)}, dt.date(2026, 12, 11))
        alerts = self.at("2026-12-11 16:00")                          # 之后新出现的周线信号（本周这根走完了）：照常提醒
        self.assertEqual([a["title"] for a in alerts], ["贵州茅台：测试规则（周线，12-07 当周）"])

    def test_bad_mode_is_refused_and_switching_back_works(self):
        self.new_monitor()
        self.pick("long")
        with self.assertRaises(ValueError):
            self.mon.set_mode("nope")
        with self.assertRaises(ValueError):
            self.mon.set_mode(None)
        self.assertEqual(self.mon.signal_mode(), "long")
        self.mon.set_mode("short")
        self.assertEqual((self.mon.signal_mode(), self.mon._mode_pending), ("short", True))
        data = self.store.settings()
        del data["mode"]
        self.store.save_settings(data)
        self.assertEqual(self.mon.signal_mode(), "short")            # 没设过：做短线

    def test_no_announcement_while_monitoring_is_off(self):
        """监控关着（页面替引擎重算）：不播报，也不把“换做法”那一下留到以后。"""
        self.new_monitor({"2026-12-07": (99.0, 100.0)}, dt.date(2026, 12, 10))
        self.mon.set_mode("mid")
        self.mon.evaluate(dt.datetime(2026, 12, 10, 10, 0), announce=False)
        self.assertEqual((self.spoken, self.got, self.mon._mode_pending), ([], [], False))
        self.assertEqual(self.mon.classes[SYMBOL]["reason"], "测试规则 本周（盘中未确认）")

    # ---------- 状态行、试算 ----------
    def test_status_text_names_the_period_and_data_problems(self):
        """这儿的日线只有 130 根，合出来的周线、月线不到 60 根：算过一遍以后状态行要说“历史偏短”
        （没算过以前不现算：状态行不该自己去找 K 线）。"""
        self.new_monitor()
        noon = dt.datetime(2026, 12, 10, 10, 0)           # 周四盘中：在盯盘，状态行写上次检查的时刻
        self.assertEqual(self.mon.status_text(noon), "1 只自选 · 上次检查 10:00:00")
        self.pick("short+mid")
        self.assertEqual(self.mon.status_text(noon), "1 只自选 · 日线+周线 · 上次检查 10:00:00")        # 还没算过：先不说
        self.at("2026-12-10 10:00", announce=False)
        self.assertEqual(self.mon.status_text(noon), "1 只自选 · 日线+周线 · 上次检查 10:00:00 · 周线历史偏短")
        quotes.STALE.add(SYMBOL)
        self.assertEqual(self.mon.status_text(noon), "1 只自选 · 日线+周线 · 上次检查 10:00:00 · K 线没取到最新的 · 周线历史偏短")
        quotes.STALE.clear()
        quotes.NOFACTORS.add(SYMBOL)
        self.assertEqual(self.mon.status_text(noon),
                         "1 只自选 · 日线+周线 · 上次检查 10:00:00 · 复权因子没取到，先按不复权算 · 周线历史偏短")
        quotes.NOFACTORS.clear()
        self.pick("long")
        self.at("2026-12-10 10:00", announce=False)
        self.assertEqual(self.mon.status_text(noon), "1 只自选 · 月线 · 上次检查 10:00:00 · 月线历史偏短")     # 周线不在用，就不提它
        self.pick("short")
        self.at("2026-12-10 10:00", announce=False)
        self.assertEqual(self.mon.status_text(noon), "1 只自选 · 上次检查 10:00:00")                           # 日线不短，什么都不说

    def test_long_history_is_not_short(self):
        """日线够长（1800 根）：周线 360 根、月线 80 多根，不算短。"""
        self.new_monitor()
        days = weekdays(END, 1800)
        self.mon.context = FakeContext({SYMBOL: [quotes.Bar(d, 100.0, 100.0, 100.0, 100.0, 1000.0) for d in days],
                                        INDEX: [quotes.Bar(d, 100.0, 100.0, 100.0, 100.0, 1000.0) for d in days]}, self.store.library())
        self.pick("mid+long")
        self.at("2026-12-10 10:00", announce=False)
        self.assertEqual(self.mon.status_text(dt.datetime(2026, 12, 10, 10, 0)), "1 只自选 · 周线+月线 · 上次检查 10:00:00")

    def test_status_text_outside_the_session_names_the_data_time(self):
        """不盯盘的时候（晚上、周末、「盘中提醒」关着）：状态行写数据更新到什么时候。"""
        self.new_monitor()
        evening = dt.datetime.combine(dt.date.today(), dt.time(20, 0))
        self.assertEqual(self.mon.status_text(evening), "1 只自选 · 数据更新到 还没取过")
        self.mon._data_at = dt.date.today().isoformat() + " 15:10"           # 今天收盘后存的：只说几点（换了日子会说“昨天”）
        self.assertEqual(self.mon.status_text(evening), "1 只自选 · 数据更新到 15:10")

    def test_trial_follows_the_mode(self):
        self.new_monitor({"2026-12-07": (99.0, 100.0), "2026-12-10": (99.5, 100.5)}, dt.date(2026, 12, 10))
        now = dt.datetime(2026, 12, 10, 10, 0)
        self.assertEqual(self.mon.trial_rule(RULE, SYMBOL, now=now)["lines"], [
            "规则：\"测试.阳线\"", "最近成立的日子：12-07  12-10", "最新这根 K 线（2026-12-10，盘中未确认）上：成立"])
        self.pick("mid")
        data = self.mon.trial_rule(RULE, SYMBOL, now=now)
        self.assertEqual((data["dates"], data["latest"]), (["2026-12-07"], True))
        self.assertEqual(data["lines"], ["规则：\"测试.阳线\"", "最近成立的日子：12-07当周", "最新这根 K 线（12-07 当周，盘中未确认）上：成立"])
        self.pick("short+mid")
        data = self.mon.trial_rule(RULE, SYMBOL, now=now)
        self.assertEqual(data["lines"], [
            "日线上：最近成立 12-07  12-10；最新这根上成立", "周线上：最近成立 12-07当周；最新这根上成立",
            "同时成立的日子：12-07  12-10", "最新这几根上：成立（周线要到周五收盘才确认）"])
        self.assertEqual((data["dates"], data["title"]), (["2026-12-07", "2026-12-10"], "试算「测试规则」"))
        self.assertEqual(self.mon.trial_rule(dict(RULE, name=""), SYMBOL, now=now)["title"], "试算「这条规则」")
        self.pick("mid")
        groups = self.mon.trial_indicator("测试", SYMBOL, now=now)["groups"]
        self.assertEqual([(g["scope"], g["outputs"], g["signals"]) for g in groups],
                         [("", [{"name": "阳线", "value": 1.0}], ["阳线：12-07当周"])])
        self.pick("short+mid")
        groups = self.mon.trial_indicator("测试", SYMBOL, now=now)["groups"]
        self.assertEqual([(g["scope"], g["signals"]) for g in groups], [("日线", ["阳线：12-07  12-10"]), ("周线", ["阳线：12-07当周"])])

    def test_trial_says_so_when_the_rule_never_fired(self):
        self.pick("short+mid")
        self.new_monitor({}, dt.date(2026, 12, 10))                       # 天天开收一样：阳线从没成立过
        data = self.mon.trial_rule(RULE, SYMBOL, now=dt.datetime(2026, 12, 10, 10, 0))
        self.assertEqual((data["dates"], data["latest"]), ([], False))
        self.assertEqual(data["lines"], ["日线上：最近没有成立过；最新这根上不成立", "周线上：最近没有成立过；最新这根上不成立",
                                         "同时成立的日子：没有", "最新这几根上：不成立"])


if __name__ == "__main__":
    unittest.main()
