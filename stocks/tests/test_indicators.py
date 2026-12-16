"""指标广场里两处公用的函数：保存公式前的检查，和计算器被两个线程同时用。"""
import threading
import unittest

import indicators
from formula_lang import Bars, FormulaError


def library():
    return {ind["name"]: ind for ind in indicators.BUILTIN}


class CheckSourceTests(unittest.TestCase):
    def test_builtin_formulas_pass(self):
        for ind in indicators.BUILTIN:
            indicators.check_source(ind["name"], ind["source"], library())

    def test_errors_only_seen_when_running_are_caught(self):
        """没实现的函数、不认识的变量、引用别的指标里没有的输出：编译能过，要到运行才报错。"""
        lib = dict(library(), 我的={"name": "我的", "source": "买:CLOSE>OPEN,NODRAW;", "desc": ""})
        indicators.check_source("我的", "买:CLOSE>OPEN,NODRAW;\n线:MA(CLOSE,3);\n参考:\"均线.金叉\";", lib)
        for source, word in [("A:COST(10);", "COST"), ("A:FOO;", "FOO"), ("A:\"均线.没有这个\";", "没有这个"),
                             ("A:\"不存在的指标.金叉\";", "不存在的指标"), ("A:C>;", "")]:
            with self.assertRaises(FormulaError, msg=source) as caught:
                indicators.check_source("X", source, lib)
            self.assertIn(word, str(caught.exception))

    def test_renaming_and_self_reference(self):
        """改名字时旧的那份还在指标库里：公式里引用自己旧的名字，查得出来。"""
        lib = dict(library(), 旧={"name": "旧", "source": "A:CLOSE>OPEN,NODRAW;", "desc": ""})
        with self.assertRaisesRegex(FormulaError, "没有「新」"):
            indicators.check_source("新", 'B:"新.A";', lib)      # 新名字还不在库里


class EvaluatorThreadTests(unittest.TestCase):
    def test_two_threads_one_evaluator(self):
        """后台监控和面板 / 菜单里的试算拿的是同一个计算器（Monitor.context 里缓存的那一个）。
        一个线程算到一半，另一个也要同一个指标：应该等着拿结果，不能报"循环引用"。"""
        lib = library()
        source = lib["MACD"]["source"]
        real = indicators.compile_source
        entered, release = threading.Event(), threading.Event()

        class Blocking:
            def run(self, bars, resolve=None):
                entered.set()
                release.wait(5)                 # 等主线程让第二个线程也进来
                return real("MACD", source).run(bars, resolve)

        bars = Bars([str(i) for i in range(60)], *[list(range(1, 61))] * 5)
        ev = indicators.Evaluator(lib, bars)
        old, indicators.compile_source = indicators.compile_source, lambda name, src: Blocking()
        try:
            results, errors = [], []

            def worker():
                try:
                    results.append(ev.result("MACD"))
                except FormulaError as e:
                    errors.append(str(e))

            first = threading.Thread(target=worker)
            first.start()
            self.assertTrue(entered.wait(5))
            second = threading.Thread(target=worker)
            second.start()
            second.join(0.5)
            waiting = second.is_alive()           # 有锁：它在等。没锁：已经报完"循环引用"退出了
            release.set()
            first.join(5)
            second.join(5)
        finally:
            indicators.compile_source = old
        self.assertEqual(errors, [])
        self.assertTrue(waiting)
        self.assertEqual(len(results), 2)
        self.assertIs(results[0], results[1])     # 第二个线程拿到的是算好的那份


if __name__ == "__main__":
    unittest.main()
