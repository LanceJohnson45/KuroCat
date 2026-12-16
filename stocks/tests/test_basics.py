"""基本数据（换手率、量比、成交额）怎么算、怎么记；分时线什么时候取、取不到怎么办；行情页的置顶。都不联网。"""
import datetime as dt
import os
import shutil
import tempfile
import unittest

import numpy as np

import quotes
import sources
from bars import MinuteChart
from store import BASIC_DAYS, Store

TODAY = "2026-12-11"                          # 周五
MORNING, LUNCH, AFTERNOON, EVENING = (dt.datetime(2026, 12, 11, 10, 30), dt.datetime(2026, 12, 11, 12, 10),
                                      dt.datetime(2026, 12, 11, 14, 0), dt.datetime(2026, 12, 11, 16, 0))


def days(count):
    """往前数 count 个工作日的日期，从早到晚，最后一个是今天。"""
    out, day = [], dt.date(2026, 12, 11)
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day -= dt.timedelta(days=1)
    return out[::-1]


def bars(volumes, dates=None):
    dates = dates or days(len(volumes))
    return [quotes.Bar(d, 10.0, 10.0, 10.0, 10.0, v) for d, v in zip(dates, volumes)]


def quote(**kw):
    fields = dict(symbol="sh600900", name="长江电力", price=10.2, prev_close=10.0, volume=400.0, amount=4.1e8,
                  date="20261211", time="10:30:00")
    return quotes.Quote(**dict(fields, **kw))


class VolumeRatioTests(unittest.TestCase):
    def test_finished_days(self):
        """走完的日子：当天量 ÷ 前 5 日均量；前 5 根里有一根没有数就不算，出了那个窗口又照常。"""
        out = quotes.volume_ratio(days(8), [100.0] * 5 + [200.0, 50.0, 100.0], now=EVENING)
        self.assertTrue(np.isnan(out[:5]).all())
        np.testing.assert_allclose(out[5:], [2.0, 50.0 / 120.0, 100.0 / 110.0])
        out = quotes.volume_ratio(days(7), [np.nan, 100.0, 100.0, 100.0, 100.0, 100.0, 300.0], now=EVENING)
        self.assertTrue(np.isnan(out[5]))
        self.assertAlmostEqual(out[6], 3.0)
        self.assertEqual(quotes.volume_ratio([], []), [])

    def test_todays_bar_is_scaled_by_the_time_traded(self):
        """今天这根还没走完：成交量按已交易的分钟折算（午休不算），所以上午的量比不会因为“才交易了半小时”显得很小。"""
        dates, volumes = days(6), [100.0] * 5 + [50.0]
        out = quotes.volume_ratio(dates, volumes, quote(), MORNING)                    # 10:30：交易了 60 分钟
        self.assertAlmostEqual(out[-1], 0.5 * 240 / 60)
        out = quotes.volume_ratio(dates, volumes, quote(time="12:10:00"), LUNCH)       # 午休：按 120 分钟算
        self.assertAlmostEqual(out[-1], 0.5 * 240 / 120)
        out = quotes.volume_ratio(dates, volumes, quote(time="14:00:00"), AFTERNOON)   # 14:00：120 + 60 = 180 分钟
        self.assertAlmostEqual(out[-1], 0.5 * 240 / 180)
        out = quotes.volume_ratio(dates, volumes, quote(time="15:00:03"), EVENING)     # 收盘后这根算走完了：不折算
        self.assertAlmostEqual(out[-1], 0.5)
        out = quotes.volume_ratio(dates, volumes, quote(date="20261210"), MORNING)     # 报价不是今天的：不折算
        self.assertAlmostEqual(out[-1], 0.5)


class BasicSeriesTests(unittest.TestCase):
    def test_recorded_days_and_today(self):
        """记过账的日子有换手率、成交额；没记过账的日子换手率按成交量 ÷ 流通股本估；量比整天都能算；
        今天这根用实时报价里的，报价没给换手率就用成交量 ÷ 流通股本。"""
        dates = days(6)
        store = Store(tempfile.mkdtemp(prefix="ths_basics_"))
        try:
            rows = bars([100.0] * 5 + [400.0], dates)
            store.set_float_cap("sh600900", 4.0e8)                       # 流通 4 亿股
            store.record_basics("sh600900", dates[3], 1.25, 1.3e8, 1.1)
            store.record_basics("sh600900", dates[3], 9.9, 9.9e9, 9.9)    # 一天只记一回
            store.record_basics("sh600900", dates[4], float("nan"), None, 0.8)
            saved = store.basics()["sh600900"]
            self.assertEqual((saved["shares"], saved["days"][dates[3]]), (4.0e8, {"turnover": 1.25, "amount": 1.3e8, "ratio": 1.1}))
            self.assertEqual(saved["days"][dates[4]], {"turnover": None, "amount": None, "ratio": 0.8})   # 文件里不放 NaN
            with open(os.path.join(store.root, "basics.json"), encoding="utf-8") as f:
                self.assertNotIn("NaN", f.read())
            self.assertEqual(list(store.basics()), ["sh600900"])
            extra = quotes.basic_series("sh600900", rows, quote(turnover=0.1, amount=4.1e8), MORNING, store.basics().get("sh600900"))
            self.assertEqual(extra["amount"], {dates[3]: 1.3e8, dates[5]: 4.1e8})
            estimate = 100.0 * 10000.0 / 4.0e8                       # 没记过账的日子：成交量 100 手 ÷ 流通 4 亿股，估出来 0.0025%
            self.assertEqual(extra["turnover"], {dates[0]: estimate, dates[1]: estimate, dates[2]: estimate, dates[3]: 1.25,
                                                 dates[4]: estimate, dates[5]: 0.1})   # 记过账的用记账的数（那天没记下数的也估），今天用报价的
            self.assertAlmostEqual(extra["volume_ratio"][dates[5]], 4.0 * 240 / 60)
            sina = quote(turnover=None, volume=24000.0)                    # 新浪的报价没有换手率：240 万股 ÷ 4 亿股 = 0.6%
            extra = quotes.basic_series("sh600900", rows, sina, MORNING, store.basics().get("sh600900"))
            self.assertAlmostEqual(extra["turnover"][dates[5]], 0.6)
        finally:
            shutil.rmtree(store.root, ignore_errors=True)
        store = Store(tempfile.mkdtemp(prefix="ths_basics_"))
        try:
            extra = quotes.basic_series("sh600900", rows, quote(turnover=None), MORNING, store.basics().get("sh600900"))
            self.assertEqual(extra["turnover"], {})                          # 不知道流通股本：今天的换手率没有
            self.assertEqual(sorted(extra["volume_ratio"]), dates[5:])       # 量比不靠记录，整天都能算
            empty = quotes.basic_series("sh600900", [], quote(), MORNING, {"days": {dates[3]: {}}})
            self.assertEqual(empty, {"amount": {}, "turnover": {}, "volume_ratio": {}})
        finally:
            shutil.rmtree(store.root, ignore_errors=True)

    def test_only_the_latest_days_are_kept(self):
        store = Store(tempfile.mkdtemp(prefix="ths_basics_"))
        try:
            for date in days(BASIC_DAYS + 10):
                store.record_basics("sh600900", date, 1.0, 1.0, 1.0)
            kept = list(store.basics()["sh600900"]["days"])
            self.assertEqual((len(kept), kept[-1]), (BASIC_DAYS, TODAY))
        finally:
            shutil.rmtree(store.root, ignore_errors=True)


class PinTests(unittest.TestCase):
    def test_pin_comes_first_and_unpin_restores_the_old_place(self):
        store = Store(tempfile.mkdtemp(prefix="ths_pin_"))
        try:
            store.add_symbols([("sh600900", "长江电力"), ("sz000425", "徐工机械"), ("sz002199", "东晶电子")])
            store.pin_symbol("sz002199")
            self.assertEqual([w["symbol"] for w in store.shown_first(store.watchlist())], ["sz002199", "sh600900", "sz000425"])
            store.pin_symbol("sz000425")
            self.assertEqual([w["symbol"] for w in store.shown_first(store.watchlist())], ["sz000425", "sz002199", "sh600900"])
            self.assertEqual([w["symbol"] for w in store.watchlist()], ["sh600900", "sz000425", "sz002199"])   # 自选库里的先后没动
            store.pin_symbol("sz000425", False)
            self.assertEqual([w["symbol"] for w in store.shown_first(store.watchlist())], ["sz002199", "sh600900", "sz000425"])
            self.assertNotIn("pin", next(w for w in store.watchlist() if w["symbol"] == "sz000425"))
            store.pin_symbol("sh999999")                               # 没有这一只：什么都不变
            self.assertEqual(len(store.watchlist()), 3)
        finally:
            shutil.rmtree(store.root, ignore_errors=True)


class MinuteCacheTests(unittest.TestCase):
    """分时线一分钟里同一只只真取一回；不盯盘的时候取过一回就不再联网；三家都不通就先用上回那份。"""

    def setUp(self):
        self.calls, self.answer = [], MinuteChart("sh600900", TODAY, 10.0, [(0, 10.1, 10.1), (1, 10.2, 10.15)])
        self.old = (quotes._minute_cache, quotes._until, quotes._allowed)
        quotes._minute_cache, quotes._until, quotes._allowed = {}, 0.0, set()
        self.phase, self.fetch = quotes.market_phase, sources.fetch_minute
        quotes.market_phase = lambda now=None: "closed"
        sources.fetch_minute = self.fake

    def tearDown(self):
        quotes._minute_cache, quotes._until, quotes._allowed = self.old
        quotes.market_phase, sources.fetch_minute = self.phase, self.fetch

    def fake(self, symbol):
        self.calls.append(symbol)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def test_cache_and_gate(self):
        self.assertIsNone(quotes.get_minute("sh600900"))                    # 闸门关着、从来没有过：None，也不联网
        self.assertEqual(self.calls, [])
        quotes.open_window(60)
        self.assertIs(quotes.get_minute("sh600900"), self.answer)
        self.assertIs(quotes.get_minute("sh600900"), self.answer)          # 一分钟里再要：还是那份
        self.assertEqual(self.calls, ["sh600900"])
        quotes._until = 0.0
        quotes._minute_cache["sh600900"] = (0.0, self.answer)                # 假装是一分钟以前取的；窗口也关了
        self.assertIs(quotes.get_minute("sh600900", max_age=30), self.answer)   # 闸门关着、也没有点名：有上回的就给上回的，不联网
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(quotes.get_minute("sh600519", max_age=30))      # 从来没取过的：None，也不联网
        self.assertIs(quotes.get_minute("sh600900", max_age=30, permit=True), self.answer)   # 页面单独为分时取这一回
        self.assertEqual(len(self.calls), 2)

    def test_failure_keeps_the_last_good_one(self):
        quotes.open_window(60)
        good = quotes.get_minute("sh600900")
        quotes._minute_cache["sh600900"] = (0.0, good)
        self.answer = sources.SourceError("都不通")                         # 这一回三家都不通：先用上回那份
        self.assertIs(quotes.get_minute("sh600900", max_age=30), good)
        quotes._minute_cache.clear()
        self.assertIsNone(quotes.get_minute("sh600900", max_age=30))      # 从来没取到过：None
        self.answer = RuntimeError("断网")
        self.assertIsNone(quotes.get_minute("sh600900", max_age=30))
        self.assertEqual(self.calls, ["sh600900"] * 4)


if __name__ == "__main__":
    unittest.main()
