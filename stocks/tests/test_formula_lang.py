"""公式解释器的测试：python -m unittest discover tests（在项目根目录下运行，用 Anaconda 的 Python）。"""
import unittest

import numpy as np

import formula_lang
import formula
import indicators
import rules
from formula_lang import Bars, FormulaError, UnsupportedError, compile
from formula_lang.funcs import FUNCS, truthy


def run(src, series, index=None, resolver=None):
    """series: {"close": [...], ...}；缺的价格用 close 代替。"""
    close = np.asarray(series["close"], float)
    n = len(close)
    kw = {k: np.asarray(series.get(k, close), float) for k in ("open", "high", "low", "close", "volume")}
    return compile(src).run(Bars([str(i) for i in range(n)], kw["open"], kw["high"], kw["low"], close,
                                  kw["volume"], index=index), resolver)


def vals(src, series, name):
    return run(src, series).get(name)


class ParserTest(unittest.TestCase):
    def test_outputs_and_vars(self):
        p = compile("A:=1;\nB:A+2, COLORRED LINETHICK2;\n")
        self.assertEqual(p.output_names(), ["B"])
        r = p.run(Bars([str(i) for i in range(3)], [1] * 3, [1] * 3, [1] * 3, [1] * 3, [1] * 3))
        self.assertEqual(list(r.outputs["B"]), [3, 3, 3])
        self.assertNotIn("A", r.outputs)

    def test_missing_semicolon_before_new_statement(self):
        r = run("A:=1\nB:A+2;", {"close": [5, 5]})       # 漏了分号，但下一行开头就是新语句
        self.assertEqual(list(r.outputs["B"]), [3, 3])

    def test_missing_semicolon_same_line_is_error(self):
        with self.assertRaises(FormulaError):
            compile("A:=1 B:=2;")

    def test_drawtext_becomes_signal(self):
        src = "AA:=C>1;\nDRAWTEXT (AA,30,'准备现金'),COLORCC9900;\nDRAWICON(C>2,10,1);"
        p = compile(src)
        self.assertEqual(p.signal_names(), ["准备现金", "图标1"])
        r = run(src, {"close": [0, 2, 3]})
        self.assertEqual(r.signals["准备现金"].tolist(), [False, True, True])
        self.assertEqual(r.signals["图标1"].tolist(), [False, False, True])

    def test_boolean_output_is_signal(self):
        src = "金叉:CROSS(MA(C,2),MA(C,3)),NODRAW;\nDIF:EMA(C,12)-EMA(C,26);"
        self.assertEqual(compile(src).signal_names(), ["金叉"])

    def test_cross_indicator_ref(self):
        lib = {"AA": {"name": "AA", "source": "买:C>1,NODRAW;"}}
        bars = Bars([0, 1, 2], [1] * 3, [1] * 3, [1] * 3, [1, 2, 3], [1] * 3)
        ev = indicators.Evaluator(lib, bars)
        rule = compile('"AA.买#DAY"')
        self.assertEqual(ev.evaluate(rule).tolist(), [False, True, True])

    def test_fullwidth_punctuation_and_comments(self):
        src = "A:=1；{注释}\nB：A＋1，COLORRED；// 行注释\n"
        r = run(src, {"close": [1, 2]})
        self.assertEqual(list(r.outputs["B"]), [2, 2])

    def test_errors(self):
        with self.assertRaisesRegex(UnsupportedError, "COST"):
            compile("X:COST(10);").run(Bars([0], [1], [1], [1], [1], [1]))
        with self.assertRaisesRegex(FormulaError, "未知的变量"):
            compile("X:FOO;").run(Bars([0], [1], [1], [1], [1], [1]))
        with self.assertRaises(FormulaError):
            compile("X:C>;")


class FuncTest(unittest.TestCase):
    def test_ma_ema_sma(self):
        c = {"close": [1, 2, 3, 4, 5]}
        np.testing.assert_allclose(vals("X:MA(C,3);", c, "X"), [np.nan, np.nan, 2, 3, 4])
        np.testing.assert_allclose(vals("X:EMA(C,3);", c, "X"), [1, 1.5, 2.25, 3.125, 4.0625])
        np.testing.assert_allclose(vals("X:SMA(C,5,1);", c, "X"), [1, 1.2, 1.56, 2.048, 2.6384])

    def test_hhv_llv_ref_sum(self):
        c = {"close": [3, 1, 2, 5, 4], "high": [4, 2, 3, 6, 5], "low": [2, 0, 1, 4, 3]}
        np.testing.assert_allclose(vals("X:HHV(H,3);", c, "X"), [4, 4, 4, 6, 6])
        np.testing.assert_allclose(vals("X:LLV(L,3);", c, "X"), [2, 0, 0, 0, 1])
        np.testing.assert_allclose(vals("X:REF(C,2);", c, "X"), [np.nan, np.nan, 3, 1, 2])
        np.testing.assert_allclose(vals("X:SUM(C,3);", c, "X"), [3, 4, 6, 8, 11])
        np.testing.assert_allclose(vals("X:HHV(H,0);", c, "X"), [4, 4, 4, 6, 6])

    def test_count_every_exist(self):
        c = {"close": [1, 0, 1, 1, 0]}
        np.testing.assert_allclose(vals("X:COUNT(C,3);", c, "X"), [1, 1, 2, 2, 2])
        self.assertEqual(vals("X:EVERY(C,2);", c, "X").tolist(), [0, 0, 0, 1, 0])
        self.assertEqual(vals("X:EXIST(C>0.5,2);", c, "X").tolist(), [1, 1, 1, 1, 1])

    def test_filter_and_cross(self):
        c = {"close": [1, 1, 1, 0, 1, 1, 1, 1, 1, 1]}
        self.assertEqual(vals("X:FILTER(C,2);", c, "X").tolist(), [1, 0, 0, 0, 1, 0, 0, 1, 0, 0])
        self.assertEqual(vals("X:CROSS(C,1.5);", {"close": [1, 2, 1, 2, 2]}, "X").tolist(), [0, 1, 0, 1, 0])
        np.testing.assert_allclose(vals("X:BARSLAST(C>1.5);", {"close": [0, 2, 0, 0, 2, 0]}, "X"),
                                   [np.nan, 0, 1, 2, 0, 1])

    def test_if_logic_and_division(self):
        c = {"close": [1, 2, 3], "open": [2, 2, 2]}
        self.assertEqual(vals("X:IF(C>O,10,-10);", c, "X").tolist(), [-10, -10, 10])
        self.assertEqual(vals("X:C>O AND C>1;", c, "X").tolist(), [0, 0, 1])
        self.assertEqual(vals("X:NOT(C>2);", c, "X").tolist(), [1, 1, 0])
        self.assertTrue(np.isnan(vals("X:C/(O-2);", c, "X")[1]))
        self.assertEqual(vals("X:C/(O-2)>0;", c, "X").tolist(), [0, 0, 0])   # 无效值比较是"不成立"

    def test_bars_index_data(self):
        idx = Bars([0, 1, 2], [1, 1, 1], [1, 1, 1], [1, 1, 1], [5, 5, 5], [1, 1, 1])
        r = run("X:INDEXC/C;", {"close": [1, 2, 4]}, index=idx)
        np.testing.assert_allclose(r.outputs["X"], [5, 2.5, 1.25])
        r = run("X:INDEXC;", {"close": [1]})          # 没有对应大盘：输出为空并给出提示
        self.assertTrue(np.isnan(r.outputs["X"][0]))
        self.assertIn("INDEXC", r.warnings[0])


class IndicatorTest(unittest.TestCase):
    def test_builtins_compile_and_list_signals(self):
        """每个内置指标都编译得过，信号列得出来；BIAS、ATR 没有公认的阈值，不给信号（只看数值）。"""
        names = [ind["name"] for ind in indicators.BUILTIN]
        self.assertEqual(len(names), len(set(names)), "内置指标重名")
        for ind in indicators.BUILTIN:
            sigs = indicators.static_signals(ind["name"], ind["source"])
            if ind["name"] in ("BIAS", "ATR"):
                self.assertEqual(sigs, [], ind["name"])
            else:
                self.assertTrue(sigs, ind["name"])
        self.assertNotIn("大盘资金进场", names)                 # 2026-12-11 起它是“自己添加的”
        self.assertEqual(indicators.static_signals("大盘资金进场", indicators.DP_SOURCE),
                         ["准备现金", "买入股票", "见顶清仓"])

    def test_interpreter_matches_hand_port(self):
        """大盘资金进场：解释器算的要和手工移植的 formula.py 逐根一致。"""
        rng = np.random.default_rng(7)
        close = 100 + np.cumsum(rng.normal(0, 1.5, 600))
        high, low = close + rng.uniform(0, 1, 600), close - rng.uniform(0, 1, 600)
        bars = Bars([str(i) for i in range(600)], close, high, low, close, rng.uniform(1, 9, 600), index=None)
        hand = formula.compute(list(high), list(low), list(close))
        res = indicators.compile_source("大盘资金进场", indicators.DP_SOURCE).run(bars)
        np.testing.assert_allclose(res.outputs["趋势线"], hand["trend"], rtol=1e-9, atol=1e-9)
        for name in ("准备现金", "买入股票", "见顶清仓"):
            self.assertEqual(res.signals[name].tolist(), hand[name], name)

    def test_rule_expression(self):
        rng = np.random.default_rng(3)
        close = 100 + np.cumsum(rng.normal(0, 1, 300))
        volume = np.concatenate([rng.uniform(100, 200, 250), [900.0], rng.uniform(100, 200, 49)])
        lib = {ind["name"]: ind for ind in indicators.BUILTIN + [indicators.DP_SEED]}     # 和装好以后的指标库一样
        ev = indicators.Evaluator(lib, Bars([str(i) for i in range(300)], close, close + 1, close - 1, close, volume))
        rule = {"name": "示例", "side": "buy",
                "expr": rules.expr_from_conditions([{"indicator": "量能", "signal": "倍量", "days": 5},
                                                    {"indicator": "大盘资金进场", "signal": "买入股票", "days": 1}])}
        self.assertEqual(rule["expr"], 'EXIST("量能.倍量",5) AND "大盘资金进场.买入股票"')
        self.assertEqual(rules.validate(rule, lib), [])
        hit = rules.hits(rule, ev)                     # 倍量只出现在第 250 根，所以规则只在 246~250 根内成立
        expected = ev.result("大盘资金进场").signals["买入股票"].copy()
        expected[:246] = expected[251:] = False
        self.assertEqual(hit.tolist(), expected.tolist())
        rule["expr"] = '"不存在的指标.买入股票"'
        self.assertTrue(rules.validate(rule, lib))


if __name__ == "__main__":
    unittest.main()
