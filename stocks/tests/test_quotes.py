"""取数层：不复权的日线乘复权因子、今天这根用报价拼、什么时候才联网（取数的闸门）、因子表的缓存，
另外是周线、月线怎么由日线合成。都不联网：数据源那两个函数换成假的，只记下叫过几回。"""
import datetime as dt
import os
import shutil
import tempfile
import time
import unittest

import quotes

TODAY = "2026-12-10"                      # 周四
MORNING, CLOSED = dt.datetime(2026, 12, 10, 10, 0), dt.datetime(2026, 12, 10, 15, 10)
STATE = ("CACHE_DIR", "STALE", "NOFACTORS", "_fetched", "_tried", "_failed", "_allowed", "_until")


def bar(date, close, volume=1000.0, open_=None):
    return quotes.Bar(date, close if open_ is None else open_, close, close, close, volume)


def raw(days):
    """不复权的日线：[(日期, 收盘价), …]，开高低收同价。"""
    return [bar(date, close) for date, close in days]


class FakeSources:
    """替掉 sources.py 里联网的两个函数。self.raw 是日线，self.table 是因子表；down 里放着哪个不通。"""

    def __init__(self):
        self.raw, self.table, self.down = [], [], set()
        self.kline_calls, self.factor_calls = [], []

    def install(self):
        self.old = (quotes.sources.fetch_kline, quotes.sources.fetch_factors)
        quotes.sources.fetch_kline = self.fetch_kline
        quotes.sources.fetch_factors = self.fetch_factors
        return self

    def restore(self):
        quotes.sources.fetch_kline, quotes.sources.fetch_factors = self.old

    def fetch_kline(self, symbol, count=quotes.BAR_COUNT):
        self.kline_calls.append((symbol, count))
        if "kline" in self.down:
            raise RuntimeError("都不通")
        return list(self.raw)

    def fetch_factors(self, symbol):
        self.factor_calls.append(symbol)
        if "factors" in self.down:
            raise RuntimeError("因子表不通")
        return list(self.table)


class Base(unittest.TestCase):
    SYMBOL = "sh600000"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_bars_")
        self.old = {name: getattr(quotes, name) for name in STATE}
        quotes.CACHE_DIR = self.tmp
        quotes.STALE, quotes.NOFACTORS, quotes._fetched, quotes._tried, quotes._failed, quotes._allowed = set(), set(), {}, {}, {}, set()
        quotes._until = 0.0
        self.phase = quotes.market_phase
        quotes.market_phase = lambda now=None: "closed"      # 闸门只看取数窗口开没开
        self.src = FakeSources().install()

    def tearDown(self):
        self.src.restore()
        quotes.market_phase = self.phase
        for name, value in self.old.items():
            setattr(quotes, name, value)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def open_window(self, seconds=60):
        quotes._until = time.time() + seconds

    def get(self, now=MORNING, quote=None, adjust="qfq", symbol=None, **kw):
        return quotes.get_bars(symbol or self.SYMBOL, adjust, now, quote, **kw)

    @staticmethod
    def quote(**kw):
        fields = dict(symbol="sh600000", name="测试", price=10.4, prev_close=10.0, open=10.2, high=10.5, low=10.1,
                      volume=300.0, pct=4.0, date="20261210")
        return quotes.Quote(**dict(fields, **kw))

    def cached(self, bars, symbol=None):
        quotes._save_cache(quotes._raw_path(symbol or self.SYMBOL), bars)


class AdjustTests(Base):
    """不复权的日线乘上因子：10 送 10（因子 2）之后是 5 元，再除一次（因子 2.5）之后是 4 元。"""
    DAYS = [("2026-12-01", 10.0), ("2026-12-02", 5.0), ("2026-12-03", 5.1), ("2026-12-07", 5.0), ("2026-12-08", 4.0), ("2026-12-09", 4.1)]
    TABLE = [("2026-12-02", 2.0), ("2026-12-08", 2.5)]

    def setUp(self):
        super().setUp()
        self.src.raw, self.src.table = raw(self.DAYS), list(self.TABLE)
        self.open_window()

    def closes(self, out):
        return [round(b.close, 6) for b in out]

    def test_each_bar_is_multiplied_by_its_own_factor(self):
        """后复权：每根乘它那一天的累计因子；除权第一天的涨跌和不复权的一样（10 → 10，5 → 5.1）。"""
        self.assertEqual(self.closes(self.get(adjust="hfq")), [10.0, 10.0, 10.2, 10.0, 10.0, 10.25])
        self.assertEqual(self.src.factor_calls, [self.SYMBOL])

    def test_forward_adjusted_divides_by_the_latest_factor(self):
        """前复权：再除以最新的因子，最近的价格就是真实价格；历史按比例缩回去。"""
        self.assertEqual(self.closes(self.get()), [4.0, 4.0, 4.08, 4.0, 4.0, 4.1])

    def test_bars_before_the_first_ex_date_are_left_alone(self):
        self.src.table = [("2026-12-08", 2.5)]
        self.assertEqual(self.closes(self.get(adjust="hfq")), [10.0, 5.0, 5.1, 5.0, 10.0, 10.25])

    def test_indexes_and_unadjusted_are_never_touched(self):
        """指数没有复权这回事：不去取因子表；设置成不复权的也不取。"""
        self.assertEqual(self.closes(self.get(adjust="hfq", symbol="sh000001")), [c for _, c in self.DAYS])
        self.assertEqual(self.closes(self.get(adjust="none")), [c for _, c in self.DAYS])
        self.assertEqual(self.src.factor_calls, [])

    def test_volumes_are_not_adjusted(self):
        self.assertEqual([b.volume for b in self.get(adjust="hfq")], [1000.0] * len(self.DAYS))

    def test_returns_are_true_returns_except_on_ex_dates(self):
        """复权以后的日涨跌：除了除权那两天，和不复权的逐日一样；除权那天价格对半了，因子正好补回来，看不出跳空。"""
        out = self.get()
        true = [b.close for b in raw(self.DAYS)]
        for i in range(1, len(out)):
            if self.DAYS[i][0] not in ("2026-12-02", "2026-12-08"):
                self.assertAlmostEqual(out[i].close / out[i - 1].close, true[i] / true[i - 1], places=9)
            else:
                self.assertAlmostEqual(out[i].close / out[i - 1].close, 1.0, places=9)


class TodayBarTests(Base):
    """今天这根：历史到昨天为止，用实时报价里的开、高、低、收和成交量拼。今天是除权日（因子 2）。"""

    def setUp(self):
        super().setUp()
        self.src.raw = raw([("2026-12-08", 10.0), ("2026-12-09", 10.0)])
        self.src.table = [("2026-12-10", 2.0)]
        self.open_window()

    def test_today_bar_is_built_from_the_quote(self):
        out = self.get(quote=self.quote())
        self.assertEqual([(b.date, b.open, b.high, b.low, b.close, b.volume) for b in out[-1:]],
                         [("2026-12-10", 10.2, 10.5, 10.1, 10.4, 300.0)])
        self.assertEqual([round(b.close, 6) for b in out[:-1]], [5.0, 5.0])        # 前复权以后昨天收在 5，今天 10.4：真实的涨跌
        self.assertEqual(len(self.src.kline_calls), 1)

    def test_forward_adjusted_quote_keeps_its_real_price(self):
        """前复权：今天的报价就是真实价格，不再乘因子；后复权：乘最新的因子。"""
        self.assertEqual(self.get(quote=self.quote(), adjust="hfq")[-1].close, 20.8)
        self.assertEqual(self.get(quote=self.quote())[-1].close, 10.4)

    def test_quote_from_another_day_is_ignored(self):
        """报价不是今天的（晚上还挂着昨天那条）：不拼，历史到哪儿就到哪儿。"""
        self.assertEqual(self.get(quote=self.quote(date="20261209"))[-1].date, "2026-12-09")
        self.assertEqual(self.get(quote=self.quote(date=""))[-1].date, "2026-12-09")
        self.assertEqual(self.get(quote=self.quote(price=0.0))[-1].date, "2026-12-09")   # 集合竞价里还没价的
        self.assertEqual(self.get(quote=None)[-1].date, "2026-12-09")

    def test_quote_with_no_high_low_open_still_makes_a_bar(self):
        self.assertEqual([(b.open, b.high, b.low, b.close) for b in self.get(quote=self.quote(open=0.0, high=0.0, low=0.0))[-1:]],
                         [(10.4, 10.4, 10.4, 10.4)])

    def test_intraday_row_from_the_source_is_replaced_by_the_quote(self):
        """盘中取的日线带着今天这一根（10 点的价）：不算数，换成最新的报价。"""
        self.src.raw = self.src.raw + [bar("2026-12-10", 10.3)]
        self.assertEqual(self.get(quote=self.quote())[-1].close, 10.4)

    def test_final_row_fetched_after_the_close_is_kept(self):
        """收盘以后取回来的今天这根是最终的 K 线，报价差一点也以它为准（盘后定价交易、接口落地慢）。"""
        self.src.raw = self.src.raw + [bar("2026-12-10", 10.45, 320.0)]
        self.assertEqual(self.get(now=CLOSED, quote=self.quote())[-1].close, 10.45)
        self.assertEqual(self.get(now=CLOSED, quote=self.quote())[-1].volume, 320.0)

    def test_settled_drops_today(self):
        """盘前提醒按昨天收盘算：今天这根（数据源给的、报价拼的）都不要。"""
        self.src.raw = self.src.raw + [bar("2026-12-10", 10.3)]
        out = self.get(now=dt.datetime(2026, 12, 10, 9, 20), quote=self.quote(), settled=True)
        self.assertEqual(out[-1].date, "2026-12-09")

    def test_holiday_quote_next_morning_does_not_extend_history(self):
        """节假日的第二天早上报价还是上一交易日那条：不拼。"""
        self.src.raw = raw([("2026-12-08", 10.0), ("2026-12-09", 10.0)])
        out = self.get(now=dt.datetime(2026, 12, 11, 9, 20), quote=self.quote(date="20261210"))
        self.assertEqual(out[-1].date, "2026-12-09")


class GateTests(Base):
    """取数的闸门：交易时段里、取数窗口开着、或者这只被点了名，才联网更新日线和因子表。"""

    def setUp(self):
        super().setUp()
        self.src.raw, self.src.table = raw([("2026-12-08", 10.0), ("2026-12-09", 10.0)]), [("2026-12-01", 2.0)]

    def test_cached_history_is_used_without_the_window(self):
        """晚上、周末：缓存里有到昨天为止的日线，就不联网。"""
        self.cached(self.src.raw)
        self.get()
        self.assertEqual((self.src.kline_calls, self.src.factor_calls), ([], []))

    def test_live_session_opens_the_gate(self):
        quotes.market_phase = lambda now=None: "live"
        self.assertEqual(quotes.fetch_allowed("sh600000"), True)
        quotes.market_phase = self.phase

    def test_window_means_one_fetch_then_the_cache(self):
        """开了取数窗口：取一回，存下缓存；窗口还开着也不再取第二回。"""
        self.open_window()
        self.get()
        self.assertEqual((len(self.src.kline_calls), len(self.src.factor_calls)), (1, 1))
        self.assertEqual(os.path.exists(os.path.join(self.tmp, "sh600000.raw.csv")), True)
        self.assertEqual(os.path.exists(os.path.join(self.tmp, "sh600000.factors.json")), True)
        self.get()
        self.get(quote=self.quote())
        self.assertEqual((len(self.src.kline_calls), len(self.src.factor_calls)), (1, 1))

    def test_expired_window_does_not_fetch(self):
        self.cached(self.src.raw)
        quotes._until = time.time() - 1
        self.get()
        self.assertEqual((self.src.kline_calls, self.src.factor_calls), ([], []))

    def test_allow_lists_one_symbol(self):
        """新加的自选：只给它联网；一轮算完 take_allowed 以后就作废。"""
        quotes.allow(["sh600000"])
        self.get()
        self.assertEqual(self.src.kline_calls, [(self.SYMBOL, quotes.BAR_COUNT)])
        self.assertEqual(sorted(quotes.take_allowed()), [self.SYMBOL])
        self.assertEqual(quotes.take_allowed(), set())

    def test_refresh_refetches(self):
        self.cached(self.src.raw)
        self.get()
        self.assertEqual(self.src.kline_calls, [])
        quotes.refresh(60)
        self.src.raw = self.src.raw + [bar("2026-12-10", 10.6)]
        self.assertEqual(self.get(now=CLOSED)[-1].date, "2026-12-10")
        self.assertEqual(len(self.src.kline_calls), 1)

    def test_stale_cache_means_a_fetch_once_the_gate_opens(self):
        """缓存落后了一天（昨天没开机）：开了窗口就重取，补上昨天那根。"""
        self.cached(self.src.raw[:1])
        self.get()
        self.assertEqual(self.get()[-1].date, "2026-12-08")            # 不该取数的时候：旧的先将就
        self.open_window()
        self.assertEqual(self.get()[-1].date, "2026-12-09")

    def test_nothing_cached_still_fetches(self):
        """连缓存都没有（新加的自选、头一回装）：不让取也得取，不然什么都没得算。"""
        self.assertEqual(self.get()[-1].date, "2026-12-09")

    def test_failed_fetch_keeps_the_old_cache_and_says_so(self):
        """哪家都不通：拿旧缓存接着算，记到 STALE 里（状态行说一声）；一分钟里不再重试。"""
        self.cached(self.src.raw[:1])
        self.open_window()
        self.src.down.add("kline")
        out = self.get()
        self.assertEqual((out[-1].date, sorted(quotes.STALE)), ("2026-12-08", [self.SYMBOL]))
        self.get()
        self.assertEqual(len(self.src.kline_calls), 1)                  # 刚失败过：不马上再撞
        quotes._failed[self.SYMBOL] = time.time() - 61
        self.get()
        self.assertEqual(len(self.src.kline_calls), 2)
        self.src.down.clear()
        quotes._failed[self.SYMBOL] = time.time() - 61
        self.get()
        self.assertEqual((quotes.STALE, self.get()[-1].date), (set(), "2026-12-09"))    # 通了：记号消掉

    def test_no_cache_and_nothing_answers_raises(self):
        self.src.down.add("kline")
        with self.assertRaises(RuntimeError):
            self.get()

    def test_source_that_is_behind_never_replaces_the_cache(self):
        """换了一家给的数据落后：别让它把新 K 线盖掉。"""
        self.cached(self.src.raw)
        quotes.refresh(60)
        self.src.raw = self.src.raw[:1]
        self.assertEqual(self.get()[-1].date, "2026-12-09")


class FactorTableTests(Base):
    """因子表缓存在 data/bars/<代码>.factors.json，三天刷新一次；一天里失败只试一回；取不到先按不复权算。"""

    def setUp(self):
        super().setUp()
        self.src.raw, self.src.table = raw([("2026-12-08", 10.0), ("2026-12-09", 10.0)]), [("2026-12-01", 2.0)]
        self.cached(self.src.raw)                                           # 日线是新的，只剩因子表的事

    def test_fetched_once_then_served_from_disk(self):
        self.open_window()
        self.get()
        self.get()
        self.assertEqual(self.src.factor_calls, [self.SYMBOL])
        self.assertEqual(os.path.exists(os.path.join(self.tmp, "sh600000.factors.json")), True)
        quotes.refresh(60)
        self.get()                                                         # 表还是三天内的：不重取
        self.assertEqual(self.src.factor_calls, [self.SYMBOL])

    def test_refreshed_after_three_days_when_the_gate_is_open(self):
        self.open_window()
        self.get(dt.datetime(2026, 12, 10, 16, 0))
        self.get(dt.datetime(2026, 12, 13, 16, 0))                          # 第 3 天，窗口还开着：重取
        self.assertEqual(len(self.src.factor_calls), 2)

    def test_not_refreshed_when_the_gate_is_closed(self):
        self.open_window()
        self.get(dt.datetime(2026, 12, 10, 16, 0))
        quotes._until = 0.0
        self.get(dt.datetime(2026, 12, 20, 16, 0))
        self.assertEqual(len(self.src.factor_calls), 1)

    def test_a_failed_table_is_tried_once_a_day(self):
        self.open_window()
        self.src.down.add("factors")
        self.get()
        self.get()
        self.assertEqual(len(self.src.factor_calls), 1)
        self.src.down.clear()
        self.get(dt.datetime(2026, 12, 11, 16, 0))
        self.assertEqual(len(self.src.factor_calls), 2)

    def test_no_table_means_unadjusted_and_a_note(self):
        """取不到因子表、又没有缓存：先按不复权算，记到 NOFACTORS 里；指数永远不算。"""
        self.open_window()
        self.src.down.add("factors")
        out = self.get()
        self.assertEqual((out[-1].close, sorted(quotes.NOFACTORS)), (10.0, [self.SYMBOL]))
        self.get(symbol="sh000001")
        self.assertEqual(sorted(quotes.NOFACTORS), [self.SYMBOL])

    def test_an_empty_table_is_not_a_problem(self):
        """取到了、只是从来没除权过：不算“没取到”。"""
        self.open_window()
        self.src.table = []
        self.get()
        self.assertEqual((quotes.NOFACTORS, self.src.factor_calls), (set(), [self.SYMBOL]))


class PeriodBarsTests(unittest.TestCase):
    """周线、月线由日线合成。日线是一天涨一块钱、每天 100 手。"""

    @staticmethod
    def row(date, price, volume=100.0):
        return quotes.Bar(date, price, price, price, price, volume)

    def daily(self, first, last):
        """first 到 last 的工作日，一天涨一块钱。"""
        day, out = dt.date.fromisoformat(first), []
        while day.isoformat() <= last:
            if day.weekday() < 5:
                out.append(self.row(day.isoformat(), 100.0 + len(out)))
            day += dt.timedelta(days=1)
        return out

    @staticmethod
    def shape(out):
        return [(b.date, b.close, b.volume) for b in out]

    def test_aggregate_makes_one_bar_per_week_and_month(self):
        """开取第一根、高取最高、低取最低、收取最后一根、量相加；日期是周一、1 号。"""
        daily = self.daily("2026-11-30", "2026-12-11")                       # 两整周
        week = quotes.aggregate(daily, "week")
        self.assertEqual([(b.date, b.open, b.close, b.volume) for b in week],
                         [("2026-11-30", 100.0, 104.0, 500.0), ("2026-12-07", 105.0, 109.0, 500.0)])
        month = quotes.aggregate(daily, "month")
        self.assertEqual([(b.date, b.open, b.close, b.volume) for b in month],
                         [("2026-11-01", 100.0, 100.0, 100.0), ("2026-12-01", 101.0, 109.0, 900.0)])

    def test_high_and_low_come_from_the_days_inside(self):
        days = [quotes.Bar("2026-12-07", 10.0, 11.0, 9.0, 10.5, 1.0), quotes.Bar("2026-12-08", 10.6, 10.9, 8.8, 9.0, 2.0),
                quotes.Bar("2026-12-09", 9.1, 9.7, 9.0, 9.6, 3.0)]
        self.assertEqual([(b.open, b.high, b.low, b.close, b.volume) for b in quotes.aggregate(days, "week")],
                         [(10.0, 11.0, 8.8, 9.6, 6.0)])

    def test_period_series_drops_the_first_partial_bar(self):
        """合出来的第一根往往只有半周、半个月，不要；只有一根的话留着。"""
        out = quotes.period_series(self.daily("2026-12-03", "2026-12-11"), "week")      # 头一根只有周三到周五
        self.assertEqual([b.date for b in out], ["2026-12-07"])
        self.assertEqual([b.date for b in quotes.period_series(self.daily("2026-12-03", "2026-12-04"), "week")], ["2026-11-30"])

    def test_partial_is_the_period_up_to_that_day(self):
        """到周三为止的周 K 线：只算周一到周三。"""
        daily = self.daily("2026-11-30", "2026-12-09")
        bar = quotes.partial(daily, "week", "2026-12-02")
        self.assertEqual((bar.date, bar.open, bar.close, bar.volume), ("2026-11-30", 100.0, 102.0, 300.0))
        self.assertEqual(quotes.partial(daily, "month", "2026-12-02").volume, 200.0)      # 这个月才过两天

    def test_partial_before_the_first_day_is_none(self):
        daily = self.daily("2026-11-30", "2026-12-09")
        self.assertEqual(quotes.partial(daily, "week", "2026-11-27"), None)


if __name__ == "__main__":
    unittest.main()
