"""模拟持仓：限价单到价成交、冻结和撤单、手续费、T+1、翻到第二天、当天的盈亏、登记已有持仓、重置、提醒页的开关和间隔；
行情里的五档和涨跌停价（照 2026-12-14 的真实回包编的）、按板块算涨跌停。用临时数据目录和编出来的报价，不联网，不碰 data/。"""
import datetime as dt
import shutil
import tempfile
import unittest

import portfolio
import quotes
import sources
from bars import Quote
from portfolio import Portfolio
from store import Store

SYMBOL, OTHER = "sh600900", "sz000425"
T0 = dt.datetime(2026, 12, 15, 10, 0)           # 周二盘中
T1 = dt.datetime(2026, 12, 16, 10, 0)           # 第二天


def quote(price, ask=None, bid=None, prev=10.0, name="长江电力", up=11.0, down=9.0, book=True):
    """长江电力的一条报价：默认带一档买卖盘、涨跌停价。book=False 是没有盘口的（东财、指数那种）。"""
    q = Quote(symbol=SYMBOL, name=name, price=price, prev_close=prev, limit_up=up, limit_down=down)
    if book:
        q.bids, q.asks = [[bid if bid is not None else round(price - 0.01, 2), 100.0]], [[ask if ask is not None else round(price + 0.01, 2), 200.0]]
    return q


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_pf_")
        self.store = Store(self.tmp)
        self.store.add_symbols([(OTHER, "徐工机械")])
        self.logs = []
        self.pf = Portfolio(self.store, log=self.logs.append)
        self.now = T0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def place(self, side, price, shares, q=None, symbol=SYMBOL, **kw):
        return self.pf.place(symbol, side, price, shares, q if q is not None else quote(10.0), now=self.now, **kw)

    def feed(self, q, symbol=SYMBOL):
        return self.pf.on_quotes({symbol: q}, now=self.now)

    def v(self, last=None):
        """按测试里的钟点算一遍（不传的话它按真实的时间算，会把“今天”翻篇）。"""
        return self.pf.view(last, self.now)

    def test_fees(self):
        """佣金万 2.5 最低 5 元，过户费万 0.1，卖出再加印花税万 5。"""
        self.assertEqual(portfolio.fee("buy", 10, 200), 5.02)         # 最低佣金 5 + 过户费 0.02
        self.assertEqual(portfolio.fee("sell", 11, 200), 5.13)        # 5 + 0.022 + 0.11
        self.assertEqual(portfolio.fee("buy", 10, 2000), 5.2)         # 5 + 0.2
        self.assertEqual(portfolio.fee("sell", 10, 20000), 62.0)      # 50 + 2 + 10

    def test_a_buy_order_waits_for_the_price_and_freezes_cash(self):
        """一律到价才成交：卖一比委托价高就挂着，占着资金；卖一到了委托价就按委托价成交。"""
        order = self.place("buy", 10.00, 200)
        self.assertEqual((len(self.pf.data["orders"]), self.v()["available"]), (1, 97994.98))    # 2000 + 手续费 5.02 冻结
        self.assertEqual(self.feed(quote(10.02, ask=10.03)), [])                                   # 卖一 10.03 > 10.00：不成交
        self.assertEqual(self.feed(quote(10.00, ask=10.0))[0]["id"], order["id"])                  # 卖一到 10.00 了
        view = self.v({SYMBOL: quote(10.0, ask=10.0)})
        pos = view["positions"][0]
        self.assertEqual((view["orders"], pos["shares"], pos["cost"], pos["available"]), ([], 200, 10.0251, 0))
        self.assertEqual((view["cash"], view["market"], view["total"]), (97994.98, 2000.0, 99994.98))
        trade = view["trades"][0]
        self.assertEqual((trade["side"], trade["price"], trade["shares"], trade["fee"], trade["kind"]), ("buy", 10.0, 200, 5.02, "order"))
        self.assertIn("模拟成交 买入 长江电力 × 200 股，2000.00 元，手续费 5.02 元。", self.logs)
        self.assertEqual(self.pf.view({}, self.now)["positions"][0]["price"], 10.0251)             # 取不到行情：按成本算

    def test_a_pending_order_does_not_inflate_the_totals(self):
        """挂单买入的钱成交时才扣出资金：挂着的单子不能让总资产凭空多出一份钱（2026-12-15 早上用户挂着一张
        16800 股的单子，总盈亏瞬间 +49%，就是这笔账算重了）。"""
        fee = portfolio.fee("buy", 2.97, 16800)
        q = quote(2.97, prev=2.97, up=3.27, down=2.67)
        self.place("buy", 2.97, 16800, q=q)
        view = self.v({SYMBOL: q})
        self.assertEqual((view["frozen"], view["available"]), (round(49896.0 + fee, 2), round(100000.0 - 49896.0 - fee, 2)))
        self.assertEqual(view["total"], 100000.0)                  # 总资产还是十万：冻结的那份钱还在资金里，不能再加一遍
        self.assertEqual((view["pnl"], view["pnlPct"], view["day"]), (0.0, 0.0, 0.0))
        self.place("buy", 2.97, 8400, q=q)
        self.assertEqual(self.v({SYMBOL: q})["total"], 100000.0)     # 两张单子一起挂着也一样

    def test_a_sell_order_fills_when_the_bid_reaches(self):
        """卖出等买一高于或等于委托价；成交后现金加进来，持仓减掉。"""
        self.place("buy", 10.0, 200)
        self.feed(quote(10.0, ask=10.0))
        self.now = T1                                                             # 今天买的明天才能卖
        self.place("sell", 10.50, 200)
        self.assertEqual(self.v()["positions"][0]["available"], 0)          # 卖出挂单占着股数
        self.assertEqual(self.feed(quote(10.52, bid=10.49)), [])                  # 买一 10.49 < 10.50：不成交
        self.feed(quote(10.52, bid=10.50))
        view = self.v()
        self.assertEqual((view["positions"], view["orders"]), ([], []))
        self.assertEqual((view["cash"], view["pnl"]), (100089.85, 89.85))
        self.assertEqual(view["trades"][0]["side"], "sell")

    def test_without_a_book_the_last_price_decides(self):
        """东财这种只有买一卖一、或者根本没有盘口的报价：用最新价判断到没到价。"""
        self.place("buy", 10.0, 200)
        self.assertEqual(self.feed(quote(10.01, book=False)), [])
        self.assertEqual(len(self.feed(quote(10.0, book=False))), 1)

    def test_t_plus_one(self):
        """今天买的今天不能卖；翻到第二天就能卖了。"""
        self.place("buy", 10.0, 200)
        self.feed(quote(10.0, ask=10.0))
        self.assertEqual(self.pf.sellable(SYMBOL), 0)
        with self.assertRaisesRegex(ValueError, "可卖的不够：现在能卖 0 股"):
            self.place("sell", 10.5, 100)
        self.now = T1
        self.assertEqual(self.v()["positions"][0]["available"], 200)
        self.assertEqual(self.pf.sellable(SYMBOL), 200)

    def test_cancel_releases_what_the_order_held(self):
        self.place("buy", 10.0, 200)
        self.assertEqual(self.v()["available"], 97994.98)
        order = self.pf.cancel(self.pf.data["orders"][0]["id"])
        self.assertEqual((order["side"], self.v()["available"], self.pf.data["orders"]), ("buy", 100000.0, []))
        with self.assertRaisesRegex(ValueError, "这张单子不在了"):
            self.pf.cancel(order["id"])

    def test_orders_that_break_the_rules_are_refused(self):
        """整手、两位小数、涨跌停之间、资金够；不对的都是一句人话，而且不留单子。"""
        wide = quote(10.0, up=700.0, down=1.0)                  # 涨跌停范围放宽：这一条专门试资金够不够
        for args, q, words in ((("buy", 10, 150), None, "100 股的整数倍"), (("buy", 10.005, 100), None, "两位小数"),
                               (("buy", 11.5, 100), None, "跌停价 9.00 和涨停价 11.00"), (("buy", 600, 200), wide, "可用资金不够"),
                               (("sell", 10, 100), None, "可卖的不够"), (("buy", -1, 100), None, "正数"), (("buy", 10, 0), None, "整数")):
            with self.assertRaisesRegex(ValueError, words):
                self.place(*args, q=q)
            self.assertEqual(self.pf.data["orders"], [])
        with self.assertRaisesRegex(ValueError, "取不到这只的行情"):
            self.pf.place(SYMBOL, "buy", 10, 100, None, now=self.now)
        with self.assertRaisesRegex(ValueError, "股票代码"):
            self.place("buy", 10, 100, symbol="600900")
        self.assertEqual(self.pf.data["orders"], [])

    def test_etf_prices_keep_three_decimals(self):
        """ETF/基金价格到厘（三位小数）：下单、登记成本价都收三位，四位才拒绝；股票仍只能两位；日志和涨跌停提示同样写三位。"""
        for symbol, expected in (("sh510300", 3), ("sh588000", 3), ("sh501018", 3), ("sz159915", 3),
                                 ("sz161725", 3), ("sh600900", 2), ("sz300750", 2), ("sh000001", 2)):
            self.assertEqual(quotes.price_decimals(symbol), expected, symbol)
        q = Quote(symbol="sh510300", name="沪深300ETF", price=1.234, prev_close=1.230, limit_up=1.353, limit_down=1.107)
        q.bids, q.asks = [[1.233, 100.0]], [[1.234, 200.0]]
        order = self.pf.place("sh510300", "buy", 1.234, 1000, q, now=self.now)
        self.assertEqual((order["price"], order["amount"]), (1.234, 1234.0))
        self.assertIn("模拟挂单：买入 沪深300ETF 1.234 × 1000 股，等到了价成交。", self.logs)
        with self.assertRaisesRegex(ValueError, "三位小数"):
            self.pf.place("sh510300", "buy", 1.2345, 1000, q, now=self.now)
        with self.assertRaisesRegex(ValueError, "两位小数"):
            self.place("buy", 10.005, 100)                            # 股票仍只能写到分
        with self.assertRaisesRegex(ValueError, "跌停价 1.107 和涨停价 1.353"):
            self.pf.place("sh510300", "buy", 1.500, 100, q, now=self.now)
        self.pf.cancel(order["id"])
        self.pf.entry("sh510300", 1.234, 1000, "2026-12-01", q, now=self.now)
        view = self.v({"sh510300": q})
        pos = view["positions"][0]
        self.assertEqual((pos["cost"], pos["price"], pos["market"]), (1.234, 1.234, 1234.0))

    def test_limits_from_the_board_when_the_quote_has_none(self):
        """报价里没带涨跌停价的（新浪、东财）：按板块算。创业板 20%。"""
        q = Quote(symbol="sz300750", name="宁德时代", price=206.34, prev_close=206.34)
        self.assertEqual(quotes.limits(q), (247.61, 165.07))
        with self.assertRaisesRegex(ValueError, "跌停价 165.07 和涨停价 247.61"):
            self.pf.place("sz300750", "buy", 250, 100, q, now=self.now)
        self.assertEqual(len(self.pf.place("sz300750", "buy", 247.61, 100, q, now=self.now)), 8)

    def test_selling_everything_may_include_an_odd_lot(self):
        """卖出要 100 股整数倍，但一次全卖可以带上零股。"""
        self.place("buy", 10.0, 200)
        self.feed(quote(10.0, ask=10.0))
        self.pf.data["positions"][SYMBOL]["shares"] = 250
        self.now = T1
        with self.assertRaisesRegex(ValueError, "100 股的整数倍"):
            self.place("sell", 10.5, 150)
        self.place("sell", 10.5, 250)
        self.assertEqual(self.pf.sellable(SYMBOL), 0)

    def test_day_pnl_counts_holdings_and_todays_trades(self):
        """当日盈亏：手里的相对昨收的涨跌，加上今天买卖相对昨收赚的；合计就是今天总资产的变化。"""
        self.place("buy", 10.0, 200)
        self.feed(quote(10.0, ask=10.0, prev=9.9))
        self.now = T1
        view = self.v({SYMBOL: quote(10.5, ask=10.51, bid=10.49, prev=10.2)})
        self.assertEqual((view["positions"][0]["day"], view["day"]), (60.0, 60.0))       # (10.5 − 10.2) × 200
        base_total = view["total"] - 60.0
        self.place("buy", 10.3, 100, quote(10.3, ask=10.31, bid=10.29, prev=10.2))
        self.feed(quote(10.3, ask=10.3, bid=10.29, prev=10.2))
        view = self.v({SYMBOL: quote(10.5, ask=10.51, bid=10.49, prev=10.2)})
        self.assertEqual(view["day"], 74.99)                                          # 90 + (10.2 × 100 − 1035.01)
        self.assertEqual(round(view["total"] - base_total, 2), 74.99)                 # 总资产今天的变化就是它
        row = view["positions"][0]
        self.assertEqual((row["shares"], row["available"], row["dayPct"]), (300, 200, 3.68))
        self.assertEqual(self.pf.signature(view), (74.99, 1))

    def test_a_position_sold_out_today_still_counts_in_the_day_pnl(self):
        self.place("buy", 10.0, 200)
        self.feed(quote(10.0, ask=10.0))
        self.now = T1
        self.place("sell", 10.4, 200, quote(10.4, bid=10.41, ask=10.42, prev=10.2))
        self.feed(quote(10.4, bid=10.41, ask=10.42, prev=10.2))
        view = self.v({SYMBOL: quote(10.4, bid=10.41, ask=10.42, prev=10.2)})
        self.assertEqual((view["positions"], view["day"]), ([], 34.88))                 # 卖得比昨收高：2074.88 − 10.2 × 200

    def test_an_old_holding_can_be_entered_by_hand(self):
        """登记以前买的：按成本价占资金、不收手续费、全部可卖；登记今天买的今天不能卖。"""
        self.pf.entry(SYMBOL, 9.8, 200, "2026-12-01", quote(10.0), now=self.now)
        view = self.v({SYMBOL: quote(10.0)})
        row = view["positions"][0]
        self.assertEqual((row["cost"], row["available"], view["cash"], view["pnl"]), (9.8, 200, 98040.0, 40.0))
        self.assertEqual((view["trades"][0]["kind"], view["trades"][0]["day_bought"]), ("entry", "2026-12-01"))
        self.assertEqual(view["day"], 0.0)                                             # 以前买的：今天没做买卖，不算今天的
        self.pf.entry(OTHER, 6.3, 100, "2026-12-15", quote(10.0, name="徐工机械"), now=self.now)
        self.assertEqual(self.pf.sellable(OTHER), 0)
        for args, words in ((("2026-12-16", ), "今天或者以前"), (("12/01", ), "年-月-日")):
            with self.assertRaisesRegex(ValueError, words):
                self.pf.entry(SYMBOL, 9.8, 100, args[0], quote(10.0), now=self.now)
        with self.assertRaisesRegex(ValueError, "可用资金不够登记"):
            self.pf.entry(SYMBOL, 600, 200, "2026-12-01", quote(10.0), now=self.now)

    def test_a_bought_stock_joins_the_watchlist(self):
        self.place("buy", 10.0, 200)
        self.assertEqual([w["symbol"] for w in self.store.watchlist()], [OTHER, SYMBOL])
        self.assertTrue(any("替你加进去了" in line for line in self.logs), self.logs)

    def test_reset_starts_over(self):
        self.place("buy", 10.0, 200)
        view = self.pf.reset(500000)
        self.assertEqual((view["capital"], view["cash"], view["positions"], view["orders"], view["trades"]), (500000.0, 500000.0, [], [], []))
        for bad in (0, -5, "abc", 1e12):
            with self.assertRaisesRegex(ValueError, "初始资金"):
                self.pf.reset(bad)

    def test_data_survives_a_restart(self):
        self.place("buy", 10.0, 200)
        again = Portfolio(Store(self.tmp))
        self.assertEqual(([o["id"] for o in again.data["orders"]], again.data["cash"]), ([o["id"] for o in self.pf.data["orders"]], 100000.0))
        self.store.write_json("portfolio.json", {"cash": "坏的"})
        self.assertEqual(Portfolio(Store(self.tmp)).data["capital"], 100000.0)

    def test_symbols_needed_for_quotes(self):
        self.place("buy", 10.0, 200)
        self.assertEqual(self.pf.symbols(), [SYMBOL])

    def test_remind_switch_and_interval(self):
        """提醒页的：默认开着、15 分钟一次；只认档位里的数。"""
        self.assertEqual(self.pf.remind(), {"on": True, "minutes": 15, "steps": [[5, "5 分钟"], [10, "10 分钟"], [15, "15 分钟"], [30, "30 分钟"], [60, "60 分钟"]]})
        self.assertEqual(self.pf.set_remind({"minutes": 30})["minutes"], 30)
        self.assertEqual(self.pf.set_remind({"on": False}), {"on": False, "minutes": 30, "steps": self.pf.remind()["steps"]})
        for bad in ({"minutes": 7}, {"on": "关"}, {}, "x"):
            with self.assertRaises(ValueError):
                self.pf.set_remind(bad)

    def test_affordable_leaves_room_for_fees(self):
        self.assertEqual(self.pf.affordable(10.0), 9900)            # (100000 − 5) / 10.001 左右，算成整手
        self.assertEqual((self.pf.affordable(0), self.pf.affordable(None)), (0, 0))


class LimitPriceTests(unittest.TestCase):
    def test_by_board(self):
        """2026-12-14 腾讯给的真实涨跌停价：主板 10%、创业板 20%；ST 5%、北交所 30%；三位小数的到厘；没有昨收算不出来。"""
        self.assertEqual(quotes.limit_prices("sh600900", "长江电力", 30.64), (33.70, 27.58))
        self.assertEqual(quotes.limit_prices("sz300750", "宁德时代", 206.34), (247.61, 165.07))
        self.assertEqual(quotes.limit_prices("sh600519", "*ST茅台", 10.0), (10.5, 9.5))
        self.assertEqual(quotes.limit_prices("sz300001", "ST龙头", 10.0), (12.0, 8.0))        # 创业板的 ST 也是 20%
        self.assertEqual(quotes.limit_prices("bj830799", "诺思兰德", 10.0), (13.0, 7.0))
        self.assertEqual(quotes.limit_prices("sh510300", "沪深300ETF", 1.234), (1.357, 1.111))
        self.assertEqual(quotes.limit_prices("sh600900", "长江电力", None), (None, None))

    def test_the_quote_wins_over_the_board_rule(self):
        self.assertEqual(quotes.limits(Quote(symbol="sh600900", name="x", prev_close=30.64, limit_up=33.7, limit_down=27.58)), (33.7, 27.58))
        self.assertEqual(quotes.limits(Quote(symbol="sh600900", name="x", prev_close=30.64)), (33.70, 27.58))
        self.assertEqual(quotes.limits(None), (None, None))
        self.assertEqual(quotes.book(Quote()), ([], []))


class BookTests(unittest.TestCase):
    """五档在三家回包里的位置（照 2026-12-14 收盘的真实回包）。"""

    def test_tencent(self):
        f = [""] * 88
        f[1], f[2], f[3], f[4] = "长江电力", "600900", "30.60", "30.64"
        for i in range(5):                                        # 买一…买五：价、量（手）
            f[9 + 2 * i], f[10 + 2 * i] = "%.2f" % (30.60 - 0.01 * i), str(765 + i)
        for i in range(5):                                        # 卖一…卖五
            f[19 + 2 * i], f[20 + 2 * i] = "%.2f" % (30.61 + 0.01 * i), str(1877 + i)
        f[30], f[47], f[48] = "20261214161459", "33.70", "27.58"
        g = ["0"] * 50                                            # 指数那一行：盘口全是 0，涨跌停价是 -1
        g[1], g[2], g[3], g[30], g[47], g[48] = "上证指数", "000001", "3632.59", "20261214161427", "-1", "-1"
        got = sources._tencent_parse('v_sh600900="%s";\nv_sh000001="%s";' % ("~".join(f), "~".join(g)))
        q, index = got["sh600900"], got["sh000001"]
        self.assertEqual((q.bids[0], q.asks[0], len(q.bids), len(q.asks)), ([30.60, 765.0], [30.61, 1877.0], 5, 5))
        self.assertEqual((q.bids[4], q.asks[4]), ([30.56, 769.0], [30.65, 1881.0]))
        self.assertEqual((q.limit_up, q.limit_down), (33.70, 27.58))
        self.assertEqual((index.bids, index.asks, index.limit_up, index.limit_down), ([], [], None, None))

    def test_sina(self):
        f = ["0"] * 34
        f[0], f[1], f[2], f[3] = "长江电力", "30.410", "30.640", "30.600"
        f[6], f[7] = "30.600", "30.610"
        for i in range(5):                                        # 买一量、买一价 … 买五量、买五价（量是股）
            f[10 + 2 * i], f[11 + 2 * i] = str(76500 + 100 * i), "%.3f" % (30.60 - 0.01 * i)
        for i in range(5):                                        # 卖一量、卖一价 …
            f[20 + 2 * i], f[21 + 2 * i] = str(187700 + 100 * i), "%.3f" % (30.61 + 0.01 * i)
        f[8], f[9], f[30], f[31] = "79104228", "2418420448.000", "2026-12-14", "15:34:58"
        g = ["上证指数", "3630.0644", "3629.0979", "3632.5850"] + ["0"] * 26 + ["2026-12-14", "15:35:57", "00", ""]
        got = sources._sina_parse("var hq_str_sh600900=%s;\nvar hq_str_sh000001=%s;\n" % ('"' + ",".join(f) + '"', '"' + ",".join(g) + '"'))
        q = got["sh600900"]
        self.assertEqual((q.bids[0], q.asks[0], len(q.bids), len(q.asks)), ([30.60, 765.0], [30.61, 1877.0], 5, 5))
        self.assertEqual((q.limit_up, quotes.limits(q)), (None, (33.70, 27.58)))            # 新浪不带涨跌停价：按昨收算
        self.assertEqual((got["sh000001"].bids, got["sh000001"].asks), ([], []))

    def test_eastmoney(self):
        """东财的批量报价只带买一价（f31）、卖一价（f32），没有量；地址里要多要这两个字段。"""
        self.assertIn("f31,f32", dict((b["id"], b["quote"]) for b in sources.BUILTIN)["eastmoney"])
        text = '{"rc":0,"data":{"diff":[{"f2":30.6,"f12":"600900","f14":"长江电力","f18":30.64,"f31":30.6,"f32":30.61,"f124":1797235905}]}}'
        q = sources._eastmoney_parse(text, ["sh600900"])["sh600900"]
        self.assertEqual((q.bids, q.asks), ([[30.6, None]], [[30.61, None]]))
        self.assertEqual(quotes.limits(q), (33.70, 27.58))
        text = '{"rc":0,"data":{"diff":[{"f2":30.6,"f12":"600900","f14":"长江电力","f18":30.64,"f31":"-","f32":"-","f124":1797235905}]}}'
        self.assertEqual(sources._eastmoney_parse(text, ["sh600900"])["sh600900"].bids, [])


if __name__ == "__main__":
    unittest.main()
