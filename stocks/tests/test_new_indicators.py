"""2026-12-11 新加的内置指标（BBI … ATR 十三个）和基本数据指标（换手率、量比、成交额）。
每个都拿独立手写的算法对一遍（这里不借助指标公式，直接按定义用 Python 循环算），
再核对信号在什么情况下出、什么情况下不出。用的是编出来的 K 线，不联网。"""
import unittest

import numpy as np

import indicators
from formula_lang import Bars, FormulaError
from quotes import Bar

N = 320


def series(seed=11):
    """一段像样的行情：带趋势和来回震荡，开高低收不重样。"""
    rng = np.random.default_rng(seed)
    close = 50 + np.cumsum(rng.normal(0.05, 0.9, N)) + 6 * np.sin(np.arange(N) / 17.0)
    open_ = close + rng.normal(0, 0.25, N)
    high = np.maximum(open_, close) + rng.uniform(0.05, 0.8, N)
    low = np.minimum(open_, close) - rng.uniform(0.05, 0.8, N)
    volume = np.round(rng.uniform(2e6, 9e6, N) * (1 + 2 * (close > np.roll(close, 1))))
    return [str(i) for i in range(N)], open_, high, low, close, volume


DATES, O, H, L, C, V = series()
BUILTIN = {ind["name"]: ind for ind in indicators.BUILTIN}


def run(name, bars=None, library=None):
    lib = library or BUILTIN
    return indicators.Evaluator(lib, bars or Bars(DATES, O, H, L, C, V)).result(name)


def window(x, i, n):
    """第 i 根和它前面最多 n-1 根（开头不足的就拿已有的）。"""
    return x[max(0, i - n + 1):i + 1]


def ma(x, n):
    """简单平均：窗口里 n 个都有数才算（有一个无效值，结果就是无效值）。"""
    return np.array([np.nan if i < n - 1 else x[i - n + 1:i + 1].mean() for i in range(len(x))])


def ema(x, n):
    """指数平均：第一个值当起点，之后 y = a*x + (1-a)*y'，a = 2/(n+1)。"""
    out, last, a = [], None, 2.0 / (n + 1)
    for v in x:
        last = v if last is None else a * v + (1 - a) * last
        out.append(last)
    return np.array(out)


def expmema(x, n):
    """指数平均的另一种起点：头 n 个有效值的简单平均；凑不够之前是空的，后面的无效值沿用上一根。"""
    out, last, head, a = [np.nan] * len(x), None, [], 2.0 / (n + 1)
    for i, v in enumerate(x):
        if last is None:
            if v == v:
                head.append(v)
                if len(head) == n:
                    last = float(np.mean(head))
        elif v == v:
            last = a * v + (1 - a) * last
        if last is not None:
            out[i] = last
    return np.array(out, float)


def ref(x, n):
    return np.concatenate([np.full(n, np.nan), x[:-n]]) if n else x


def cross(a, b):
    """a 从下面穿过 b：这一根 a > b，上一根 a <= b（上一根无效不算）。"""
    prev_a, prev_b = ref(a, 1), ref(b, 1)
    return (a > b) & (prev_a <= prev_b) & ~np.isnan(prev_a) & ~np.isnan(prev_b)


class NewIndicatorTests(unittest.TestCase):
    def same(self, name, output, expected, bars=None):
        got = run(name, bars).outputs[output]
        np.testing.assert_allclose(got, expected, rtol=1e-9, atol=1e-9, equal_nan=True, err_msg="%s.%s" % (name, output))

    def hits(self, name, signal, expected, bars=None):
        self.assertEqual(run(name, bars).signals[signal].tolist(), expected.tolist(), "%s.%s" % (name, signal))

    def test_bbi(self):
        bbi = sum(ma(C, n) for n in (3, 6, 12, 24)) / 4
        self.same("BBI", "BBI", bbi)
        self.hits("BBI", "站上BBI", cross(C, bbi))
        self.hits("BBI", "跌破BBI", cross(bbi, C))

    def test_expma(self):
        fast, slow = ema(C, 12), ema(C, 50)
        self.same("EXPMA", "EXPMA12", fast)
        self.same("EXPMA", "EXPMA50", slow)
        self.hits("EXPMA", "金叉", cross(fast, slow))
        self.hits("EXPMA", "死叉", cross(slow, fast))

    def test_dma(self):
        ddd, ama = ma(C, 10) - ma(C, 50), ma(ma(C, 10) - ma(C, 50), 10)
        self.same("DMA", "DDD", ddd)
        self.same("DMA", "AMA", ama)
        self.hits("DMA", "金叉", cross(ddd, ama))
        self.hits("DMA", "死叉", cross(ama, ddd))

    def test_trix(self):
        tr = ema(ema(ema(C, 12), 12), 12)
        trix = (tr - ref(tr, 1)) / ref(tr, 1) * 100
        self.same("TRIX", "TRIX", trix)
        self.same("TRIX", "MATRIX", ma(trix, 9))
        self.hits("TRIX", "金叉", cross(trix, ma(trix, 9)))
        self.hits("TRIX", "死叉", cross(ma(trix, 9), trix))

    def test_dmi(self):
        prev_c = ref(C, 1)
        tr = expmema(np.maximum(np.maximum(H - L, np.abs(H - prev_c)), np.abs(prev_c - L)), 14)
        hd, ld = H - ref(H, 1), ref(L, 1) - L
        dmp = expmema(np.where((hd > 0) & (hd > ld), hd, 0.0), 14)     # 无效值的比较不成立：当 0
        dmm = expmema(np.where((ld > 0) & (ld > hd), ld, 0.0), 14)
        pdi, mdi = dmp * 100 / tr, dmm * 100 / tr
        adx = expmema(np.abs(mdi - pdi) / (mdi + pdi) * 100, 6)
        self.same("DMI", "PDI", pdi)
        self.same("DMI", "MDI", mdi)
        self.same("DMI", "ADX", adx)
        self.same("DMI", "ADXR", expmema(adx, 6))
        self.hits("DMI", "金叉", cross(pdi, mdi))
        self.hits("DMI", "死叉", cross(mdi, pdi))
        self.assertTrue(((pdi[15:] >= 0) & (pdi[15:] <= 100)).all())

    def test_expmema_on_its_own(self):
        """EXPMEMA：和 EMA 一样平滑，只是起点不同；凑不够 N 个有效值之前是空的；中间的无效值沿用上一根。"""
        lib = {"测": {"name": "测", "source": "X:EXPMEMA(CLOSE,5);\nE:EMA(CLOSE,5);", "desc": ""}}
        res = run("测", library=lib).outputs
        self.assertTrue(np.isnan(res["X"][:4]).all())                    # 头 4 根没有
        self.assertAlmostEqual(res["X"][4], C[:5].mean())               # 第 5 根是头 5 个的平均
        a = 2.0 / 6
        self.assertAlmostEqual(res["X"][5], a * C[5] + (1 - a) * C[:5].mean())
        np.testing.assert_allclose(res["X"][200:], res["E"][200:], rtol=1e-6)     # 起点的影响衰减掉以后，和 EMA 殊途同归
        gappy = np.where(np.isin(np.arange(12), [3, 8]), np.nan, C[:12])          # 第 3 根无效：凑够 5 个有效值要到第 5 根
        out = indicators.Evaluator(lib, Bars(DATES[:12], O[:12], H[:12], L[:12], gappy, V[:12])).result("测").outputs["X"]
        self.assertTrue(np.isnan(out[:5]).all())
        self.assertAlmostEqual(out[5], gappy[[0, 1, 2, 4, 5]].mean())
        self.assertEqual(out[8], out[7])                               # 第 8 根无效：沿用第 7 根；后面照常
        self.assertEqual(out[9], a * gappy[9] + (1 - a) * out[8])
        with self.assertRaisesRegex(FormulaError, "周期要大于 0"):      # 周期不像话：报错，而不是悄悄算
            run("测", library={"测": {"name": "测", "source": "X:EXPMEMA(CLOSE,0);", "desc": ""}})

    def test_mtm(self):
        mtm = C - ref(C, 6)
        self.same("MTM", "MTM", mtm)
        self.same("MTM", "MTMMA", ma(mtm, 5))
        self.hits("MTM", "上穿零轴", cross(mtm, np.zeros(N)))
        self.hits("MTM", "下穿零轴", cross(np.zeros(N), mtm))

    def test_wr(self):
        def hhv(x, n):
            return np.array([window(x, i, n).max() for i in range(len(x))])      # 开头不足 n 根：拿已有的算
        def llv(x, n):
            return np.array([window(x, i, n).min() for i in range(len(x))])
        wr = 100 * (hhv(H, 14) - C) / (hhv(H, 14) - llv(L, 14))
        self.same("WR", "WR", wr)
        self.hits("WR", "超买", wr < 20)
        self.hits("WR", "超卖", wr > 80)

    def test_bias_has_numbers_but_no_signal(self):
        self.same("BIAS", "BIAS1", (C - ma(C, 6)) / ma(C, 6) * 100)
        self.same("BIAS", "BIAS2", (C - ma(C, 12)) / ma(C, 12) * 100)
        self.same("BIAS", "BIAS3", (C - ma(C, 24)) / ma(C, 24) * 100)
        self.assertEqual(run("BIAS").signals, {})
        self.assertEqual(indicators.static_signals("BIAS", BUILTIN["BIAS"]["source"]), [])

    def test_cci(self):
        typ = (H + L + C) / 3
        dev = np.array([np.nan if i < 13 else np.abs(typ[i - 13:i + 1] - typ[i - 13:i + 1].mean()).mean() for i in range(N)])
        cci = (typ - ma(typ, 14)) / (0.015 * dev)
        self.same("CCI", "CCI", cci)
        self.hits("CCI", "进强势区", cross(cci, np.full(N, 100.0)))
        self.hits("CCI", "进弱势区", cross(np.full(N, -100.0), cci))

    def test_roc(self):
        roc = 100 * (C - ref(C, 12)) / ref(C, 12)
        self.same("ROC", "ROC", roc)
        self.same("ROC", "MAROC", ma(roc, 6))
        self.hits("ROC", "上穿零轴", cross(roc, np.zeros(N)))
        self.hits("ROC", "下穿零轴", cross(np.zeros(N), roc))

    def test_psy(self):
        up = np.concatenate([[0.0], (C[1:] > C[:-1]).astype(float)])               # 第一根没有昨天：不算涨
        psy = np.array([window(up, i, 12).sum() for i in range(N)]) / 12 * 100     # 开头不足 12 根时数已有的
        self.same("PSY", "PSY", psy)
        self.same("PSY", "PSYMA", ma(psy, 6))
        self.hits("PSY", "超买", psy > 75)
        self.hits("PSY", "超卖", psy < 25)

    def test_arbr(self):
        def roll_sum(x, n):                                     # SUM 不理无效值：第一根的昨收是空的，不影响后面的和
            return np.array([np.nansum(window(x, i, n)) for i in range(N)])
        prev_c = ref(C, 1)
        ar = roll_sum(H - O, 26) / roll_sum(O - L, 26) * 100
        up, down = roll_sum(np.maximum(0, H - prev_c), 26), roll_sum(np.maximum(0, prev_c - L), 26)
        br = np.where(down == 0, np.nan, up / down * 100)               # 除数是 0（跳空高开、没回踩过昨收）：无效值
        self.same("ARBR", "AR", ar)
        self.same("ARBR", "BR", br)
        self.hits("ARBR", "人气过旺", ar > 180)
        self.hits("ARBR", "人气不足", ar < 60)

    def test_atr(self):
        prev_c = ref(C, 1)
        mtr = np.maximum(np.maximum(H - L, np.abs(H - prev_c)), np.abs(prev_c - L))
        self.same("ATR", "ATR", ma(mtr, 14))
        self.assertEqual(run("ATR").signals, {})

    def test_every_new_builtin_names_its_signals_in_the_formula(self):
        """每个新指标的信号名字在公式里是信号线（NODRAW 的真假线），「指标」页列得出来；BIAS、ATR 没有信号。"""
        want = {"BBI": ["站上BBI", "跌破BBI"], "EXPMA": ["金叉", "死叉"], "DMA": ["金叉", "死叉"], "TRIX": ["金叉", "死叉"],
                "DMI": ["金叉", "死叉"], "MTM": ["上穿零轴", "下穿零轴"], "WR": ["超买", "超卖"], "BIAS": [], "CCI": ["进强势区", "进弱势区"],
                "ROC": ["上穿零轴", "下穿零轴"], "PSY": ["超买", "超卖"], "ARBR": ["人气过旺", "人气不足"], "ATR": [],
                "换手率": ["换手率过高"], "量比": ["放量", "缩量"], "成交额": ["新高"]}
        self.assertEqual(sorted(want), sorted(set(want) & set(BUILTIN)))
        for name, signals in want.items():
            self.assertEqual(indicators.static_signals(name, BUILTIN[name]["source"]), signals, name)
        self.assertEqual(set(indicators.DEFAULT_SHOWN), {"量能", "均线", "MACD", "KDJ", "RSI", "BOLL", "涨跌幅"})   # 新加的默认不勾


class BasicDataTests(unittest.TestCase):
    """HSL（换手率）、LB（量比）、AMOUNT（成交额）：只有今天和记过账的日子有数；信号按写在公式里的阈值判。"""

    def bars(self, amount=None, turnover=None, ratio=None):
        return Bars(DATES, O, H, L, C, V, amount=amount, turnover=turnover, volume_ratio=ratio)

    def test_names_and_columns(self):
        np.testing.assert_allclose(run("成交额", self.bars(amount=np.full(N, 5e8))).outputs["成交额"], np.full(N, 5.0))
        self.assertTrue(np.isnan(run("换手率", self.bars()).outputs["换手率"]).all())          # 没有这列数据：输出是空的，不报错
        lib = {"测": {"name": "测", "source": "A:AMOUNT;B:HSL;C:LB;D:量比;", "desc": ""}}
        result = indicators.Evaluator(lib, self.bars(np.full(N, 1e8), np.full(N, 3.5), np.full(N, 1.2))).result("测")
        for got, value in zip((result.outputs[k] for k in "ABCD"), (1e8, 3.5, 1.2, 1.2)):
            np.testing.assert_allclose(got, np.full(N, value))
        self.assertTrue(any("HSL" in w for w in indicators.Evaluator(lib, self.bars()).result("测").warnings))

    def test_from_rows_aligns_by_date(self):
        extra = {"amount": {DATES[1]: 1e8, "nope": 2e8}, "turnover": {DATES[2]: 2.5}, "volume_ratio": {DATES[3]: 0.4}}
        rows = [Bar(DATES[i], O[i], H[i], L[i], C[i], V[i]) for i in range(N)]
        bars = Bars.from_rows(rows, extra=extra)
        self.assertEqual((bars.amount[1], bars.turnover[2], bars.volume_ratio[3]), (1e8, 2.5, 0.4))
        self.assertTrue(np.isnan(bars.amount[0]) and np.isnan(bars.turnover[0]) and np.isnan(bars.volume_ratio[0]))
        self.assertIsNone(Bars.from_rows(rows).amount)                          # 没给就是没有这列

    def test_turnover_signal(self):
        hsl = np.full(N, 3.0)
        hsl[100], hsl[101] = 15.0, 15.2
        res = run("换手率", self.bars(turnover=hsl))
        np.testing.assert_allclose(res.outputs["换手率"], hsl)
        self.assertEqual(np.flatnonzero(res.signals["换手率过高"]).tolist(), [101])     # 15 不算高，高于门槛才算

    def test_turnover_threshold_is_written_into_the_formula(self):
        """门槛能改：hsl_source 把它写进公式；不像话的门槛（不是数、0、超过 100）都用默认的 15。"""
        self.assertEqual(BUILTIN["换手率"]["source"], indicators.hsl_source())
        self.assertIn("换手率过高:HSL>15,NODRAW;", indicators.hsl_source())
        self.assertIn("HSL>2.5,NODRAW;", indicators.hsl_source(2.5))
        self.assertIn("HSL>12.35,NODRAW;", indicators.hsl_source("12.345"))            # 公式里写两位小数
        self.assertEqual(indicators.hsl_limit(None), 15.0)
        for bad in ("abc", 0, -1, 100.5, float("nan"), True):
            self.assertEqual(indicators.hsl_limit(bad), 15.0, bad)
        self.assertEqual((indicators.hsl_limit(8), indicators.hsl_limit("8"), indicators.hsl_limit(100)), (8.0, 8.0, 100.0))
        self.assertEqual(indicators.static_signals("换手率", indicators.hsl_source(2)), ["换手率过高"])

    def test_volume_ratio_signals(self):
        lb = np.full(N, 1.0)
        lb[50], lb[120] = 2.5, 2.6
        lb[200], lb[201] = 0.5, 0.49
        res = run("量比", self.bars(ratio=lb))
        self.assertEqual(res.signals["放量"].dtype, bool)
        self.assertEqual(np.flatnonzero(res.signals["放量"]).tolist(), [120])
        self.assertEqual(np.flatnonzero(res.signals["缩量"]).tolist(), [201])

    def test_amount_new_high_needs_twenty_recorded_days(self):
        amount = np.full(N, np.nan)
        amount[200:230] = np.linspace(1e8, 1.19e8, 30)       # 逐日放大：每天都是新高
        amount[300] = 3e8                                     # 中间断了的以后再来一笔：不满 20 天，不算
        res = run("成交额", self.bars(amount=amount))
        self.assertAlmostEqual(res.outputs["成交额"][205], amount[205] / 1e8)
        self.assertTrue(np.isnan(res.outputs["成交额"][100]))
        self.assertEqual(np.flatnonzero(res.signals["新高"]).tolist(), list(range(219, 230)))   # 攒够 20 天才开始判
        res = run("成交额", self.bars(amount=np.full(N, 2e8)))
        self.assertEqual(np.flatnonzero(res.signals["新高"]).tolist(), list(range(19, N)))     # 天天一样高：天天都算新高


if __name__ == "__main__":
    unittest.main()
