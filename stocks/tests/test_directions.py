"""方向变成数据（2026-12-11）：自己建的方向、改名换色、谁能删；小猫嘴里的说法和分档时的先后；
指标提醒带着数；引用了被删指标的规则先跳过；表情联动认自己建的方向。用的是编出来的 K 线，不联网。"""
import configparser
import datetime as dt
import shutil
import tempfile
import unittest

import indicators
import cat_protocol as kurocat
import narrative
import quotes
import rules
import test_basics
import test_narrative
import test_rules
from bars import Quote
from formula_lang import Bars
from monitor import Monitor
from store import Store

RED, AMBER, BLUE, GRAY = "#ff6c6c", "#fbbf24", "#60a5fa", "#94a3b8"
A, B, C, INDEX = test_narrative.A, test_narrative.B, test_narrative.C, test_narrative.INDEX
NOW = test_narrative.NOW
BUY = {"name": "大盘资金进场：买入股票", "conds": [{"indicator": "大盘资金进场", "signal": "买入股票", "days": 1}]}
LOW = {"name": "回调低吸", "conds": []}
SYMBOL, DATES, FLAT, CLOSED = test_rules.SYMBOL, test_rules.DATES, test_rules.FLAT, test_rules.CLOSED


def sides(*rows):
    return rules.load_sides({"sides": list(rows)})


class SideDataTests(unittest.TestCase):
    def test_defaults_and_loading(self):
        self.assertEqual(rules.load_sides({}), rules.default_sides())
        self.assertEqual(rules.load_sides(None), rules.default_sides())
        self.assertEqual(rules.load_sides({"sides": "乱的"}), rules.default_sides())
        self.assertEqual([(s["id"], s["name"], s["color"], s["builtin"]) for s in rules.default_sides()], [
            ("buy", "建议买入", RED, True), ("ready", "准备入场", AMBER, True), ("reduce", "建议减仓", "#4ade80", True)])
        saved = rules.load_sides({"sides": [{"id": "buy", "name": "做多", "color": BLUE},
                                             {"id": "c1", "name": "回调低吸", "color": GRAY, "valid": 7},
                                             {"id": "nope", "name": "代号不对", "color": RED},
                                             {"id": "c7", "name": "一二三四五六七八九", "color": RED},
                                             {"id": "c8", "name": "颜色不对", "color": "#12345g"},
                                             {"id": "c9", "name": "没有颜色"}, "乱的", None]})
        self.assertEqual([(s["id"], s["name"], s["color"], s["valid"], s["builtin"]) for s in saved], [
            ("buy", "做多", BLUE, 3, True), ("ready", "准备入场", AMBER, 5, True), ("reduce", "建议减仓", "#4ade80", 3, True),
            ("c1", "回调低吸", GRAY, 7, False)])                                      # 存坏了的那几项不要，内置的三个一定在

    def test_add_rename_recolor_and_delete(self):
        start = rules.default_sides()
        sides_ = rules.upsert_side(start, {"name": "回调低吸", "color": BLUE})
        self.assertEqual(sides_[-1], {"id": "c1", "valid": 3, "builtin": False, "name": "回调低吸", "color": BLUE})
        self.assertEqual(start, rules.default_sides())                              # 原来的那份没被改
        sides_ = rules.upsert_side(sides_, {"name": "突破", "color": GRAY})
        self.assertEqual([s["id"] for s in sides_][-1], "c2")                       # 代号接着往下排
        sides_ = rules.upsert_side(sides_, {"id": "buy", "name": "做多", "color": BLUE})       # 内置的：能改名、换色
        self.assertEqual((sides_[0]["name"], sides_[0]["color"], sides_[0]["builtin"]), ("做多", BLUE, True))
        sides_ = rules.upsert_side(sides_, {"id": "c2", "name": "放量突破", "color": RED})     # 自己建的：也能改名、换色
        self.assertEqual((sides_[-1]["id"], sides_[-1]["name"], sides_[-1]["color"]), ("c2", "放量突破", RED))
        with self.assertRaisesRegex(ValueError, "内置的三个方向不能删"):
            rules.remove_side(sides_, "buy")
        with self.assertRaisesRegex(ValueError, "没有这个方向"):
            rules.remove_side(sides_, "c9")
        with self.assertRaisesRegex(ValueError, "还有规则在用它：回调低吸"):
            rules.remove_side(sides_, "c1", [{"name": "别的", "side": "c2", "expr": "1"},
                                             {"name": "回调低吸", "side": "c1", "expr": "1"}])
        left = rules.remove_side(sides_, "c1", [{"name": "别的", "side": "c2", "expr": "1"}])
        self.assertEqual([s["id"] for s in left], ["buy", "ready", "reduce", "c2"])
        self.assertEqual(rules.next_side_id(left), "c1")                            # 删掉以后空出来的代号可以再用

    def test_bad_names_and_colors_are_refused(self):
        for data, word in (({"name": "", "color": RED}, "方向还没有名字"),
                           ({"name": "一二三四五六七八九", "color": RED}, "最多 8 个字"),
                           ({"name": "可以", "color": "#123456"}, "十个里挑"), ({"name": "可以", "color": ""}, "十个里挑"),
                           ({"name": "  建议买入 ", "color": RED}, "已经有一个方向叫"),
                           ({"id": "c9", "name": "可以", "color": RED}, "没有这个方向"),
                           ({"id": "ready", "name": "建议买入", "color": RED}, "已经有一个方向叫")):
            with self.assertRaisesRegex(ValueError, word, msg=str(data)):
                rules.upsert_side(rules.default_sides(), data)
        self.assertEqual(len(rules.COLORS), 10)
        self.assertEqual(set(rules.DEFAULT_COLOR.values()) <= set(rules.COLORS), True)    # 默认的三个颜色也在十个里


class DirectionTests(unittest.TestCase):
    SIDES = sides({"id": "buy", "name": "做多"}, {"id": "c2", "name": "第二", "color": GRAY, "valid": 7},
                  {"id": "c1", "name": "回调低吸", "color": BLUE})

    def test_what_the_engine_knows_about_directions(self):
        dirs = rules.Directions(self.SIDES)
        self.assertEqual(dirs.ids, ("buy", "ready", "reduce", "c2", "c1"))       # 「信号」页上的先后，也是小猫嘴里念的先后
        self.assertEqual(dirs.labels, {"buy": "做多", "ready": "准备入场", "reduce": "建议减仓", "c2": "第二", "c1": "回调低吸"})
        self.assertEqual(dirs.colors, dict(rules.DEFAULT_COLOR, buy=RED, c2=GRAY, c1=BLUE))
        self.assertEqual(dirs.custom, ("c2", "c1"))
        self.assertEqual(dirs.priority, ("reduce", "buy", "ready", "c2", "c1"))  # 减仓 > 买入 > 准备入场 > 自己建的（先建的优先）
        self.assertEqual((dirs.valid["c2"], dirs.valid["c1"], dirs.valid["buy"]), (7, 3, 3))
        self.assertEqual(rules.DEFAULT.ids, ("buy", "ready", "reduce"))
        self.assertEqual(rules.load_directions({"sides": "乱的"}).ids, ("buy", "ready", "reduce"))

    def test_rules_follow_the_directions(self):
        dirs = rules.Directions(self.SIDES)
        rule = {"name": "低吸", "side": "c2", "expr": "CLOSE>OPEN"}
        self.assertEqual((rules.side_of(rule, dirs), rules.side_label("c2", dirs), rules.valid_days(rule, dirs)), ("c2", "第二", 7))
        self.assertEqual(rules.effect(rule, ("day",), dirs), "成立后 7 个交易日内都算「第二」")
        self.assertEqual(rules.effect(dict(rule, side="buy"), ("day",), dirs), "成立后 3 个交易日内都算「做多」")
        self.assertEqual(rules.effect(dict(rule, side="watch", valid=0), ("day",), dirs), "只在成立的那天算「准备入场」")
        self.assertEqual(rules.side_of({"side": "c9"}, dirs), "buy")               # 那个方向后来删了：当建议买入
        self.assertEqual(rules.validate({"name": "可以", "side": "c1", "expr": "CLOSE>OPEN"}, {}, dirs), [])
        self.assertEqual(rules.validate({"name": "x", "side": "c9", "expr": "1"}, {}, dirs),
                         ["方向要选做多 / 准备入场 / 建议减仓 / 第二 / 回调低吸"])
        self.assertEqual(rules.validate({"name": "x", "side": "watch", "expr": "1"}, {}, dirs), [])      # 老代号照认
        self.assertEqual(rules.validate({"name": "x", "side": "buy", "expr": "1"}, {}), [])             # 不说有哪些方向：内置的三个
        self.assertEqual(rules.in_window({"side": "c2"}, 7, dirs), True)              # 没设过天数：按这个方向自己的默认值
        self.assertEqual(rules.in_window({"side": "c2"}, 8, dirs), False)


class SpeechTests(unittest.TestCase):
    """小猫嘴里：每个有票的方向都说“名称：哪几只”，自己建的方向排在后面。"""
    DIRS = rules.load_directions({"sides": [{"id": "buy", "name": "做多"}, {"id": "c1", "name": "回调低吸", "color": BLUE, "valid": 4},
                                             {"id": "c2", "name": "第二", "color": GRAY}]})

    def mon(self, classes):
        mon = test_narrative.FakeMon(classes, {INDEX: test_narrative.quote(INDEX, "上证指数", 3652.71, 3632.0)}, {"ma5": True})
        mon.directions = self.DIRS
        mon.items = test_narrative.watch((A, "贵州茅台"), (B, "平安银行"), (C, "东晶电子"))
        return mon

    def test_the_builtin_direction_wins_and_customs_go_by_age(self):
        custom = {"name": "回调低吸", "conds": []}
        self.assertEqual(narrative.classify({"c1": (0, custom), "buy": (2, BUY)}, dirs=self.DIRS)[0], "buy")
        self.assertEqual(narrative.classify({"c1": (3, custom), "c2": (0, custom)}, dirs=self.DIRS)[0], "c1")    # 先建的优先，不管谁更新
        self.assertEqual(narrative.classify({"c2": (0, custom), "ready": (4, LOW)}, dirs=self.DIRS)[0], "ready")
        self.assertEqual(narrative.classify({"c1": (1, custom)}, dirs=self.DIRS), ("c1", "回调低吸 昨天"))
        self.assertEqual(narrative.classify({"c1": (1, custom)}), ("watch", "当前没有任何信号"))       # 不认这个方向：就是没有信号

    def test_profile_carries_the_name(self):
        ev = test_narrative.evaluator(test_narrative.UP_BARS, library=test_narrative.LIBRARY)
        info = narrative.profile(ev, {"c2": (0, LOW)}, dirs=self.DIRS)
        self.assertEqual((info["side"], info["label"], info["reason"]), ("c2", "第二", "回调低吸 今天"))
        self.assertIn(((A, "分档"), "贵州茅台现在是「第二」，因为回调低吸 今天。", True), narrative._facts(A, "贵州茅台", info, "day"))
        plain = narrative.profile(ev, {"c2": (0, LOW)})                             # 不认这个方向：就是没有规则在有效期里
        self.assertEqual((plain["side"], plain["label"]), ("watch", "先观望"))

    def test_summary_report_and_greeting(self):
        mon = self.mon({A: {"side": "buy", "reason": "大盘资金进场·买入股票 今天"},
                        B: {"side": "c1", "reason": "回调低吸的规则 今天"},
                        C: {"side": "watch", "reason": "当前没有任何信号"}})
        self.assertEqual(narrative.summary_line(mon), "目前做多：贵州茅台；回调低吸：平安银行。")
        report = narrative.report(mon, NOW)
        self.assertEqual(report[3:-1], [
            "做多：贵州茅台（大盘资金进场·买入股票 今天）", "准备入场：暂时没有", "建议减仓：暂时没有",
            "回调低吸：平安银行（回调低吸的规则 今天）"])                                  # 内置的空着也说“暂时没有”，自己建的没有票就不提
        self.assertNotIn("第二：", " / ".join(report))
        self.assertEqual(narrative.greeting(mon), ["我来了，正在盯着 贵州茅台、平安银行、东晶电子。", "目前做多：贵州茅台；回调低吸：平安银行。",
                                                   narrative.RISK])
        self.assertEqual(narrative._directions(mon), [
            "做多：贵州茅台（大盘资金进场·买入股票 今天）", "回调低吸：平安银行（回调低吸的规则 今天）", "准备入场、建议减仓：都没有"])

    @staticmethod
    def facts(info, explain_on=False):
        return {angle: text for (_, angle), text, _ in narrative._facts(A, "贵州茅台", info, "day", explain_on)}

    def test_basic_data_line(self):
        """唠嗑技术面多一句：最新一天成交多少、换手率、量比；这三个指标不走“输出 = 值”的通用念法。"""
        info = {"side": "watch", "reason": "", "flags": [], "last": [],
                "tech": {"成交额.成交额": 3.2, "换手率.换手率": 0.64, "量比.量比": 0.8, "涨跌幅.涨幅": 1.2}}
        facts = self.facts(info)
        self.assertEqual(facts["基本数据"], "贵州茅台最新一天成交 3.2 亿，换手率 0.64%，量比 0.8。")
        self.assertEqual(facts["涨跌幅"], "贵州茅台的涨跌幅：涨幅 = 1.2。")
        self.assertNotIn("成交额", facts)                                              # 不当成一般的指标再念一遍
        self.assertEqual(self.facts(info, True)["基本数据"],
                         "贵州茅台最新一天成交 3.2 亿，换手率 0.64%，量比 0.8，换手率在 3% 以下，交投平稳，和过去 5 日同时段的平均差不多。")
        info["tech"]["成交额.成交额"] = 41000000.0 / 100000000
        info["flags"] = ["换手率·换手率过高", "KDJ·超买"]
        self.assertEqual(self.facts(info)["基本数据"], "贵州茅台最新一天成交 4100 万，换手率 0.64%，量比 0.8，指标上算换手率过高。")
        self.assertEqual(self.facts(info, True)["基本数据"],
                         "贵州茅台最新一天成交 4100 万，换手率 0.64%，量比 0.8，指标上算换手率过高：换手率超过了门槛，当天成交的股数占流通盘很大一块，"
                         "多空分歧大，和过去 5 日同时段的平均差不多。")
        info["tech"] = {}
        self.assertNotIn("基本数据", self.facts(info))                                 # 没有数就不说


class EngineTests(unittest.TestCase):
    """真的监控引擎 + 编的 K 线：规则的方向是自己建的、引用的指标被删了、指标提醒带着数。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_dirs_")
        self.store = Store(self.tmp)
        self.store.add_symbols([(SYMBOL, "贵州茅台")])
        self.store.save_user_indicator("测试", "阳线:CLOSE>OPEN,NODRAW;\n阴线:CLOSE<OPEN,NODRAW;")
        self.lines = []
        self.mon = Monitor(self.store, configparser.ConfigParser(), dry_run=True, log=self.lines.append)

    def tearDown(self):
        self.mon.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def feed(self, signals=()):
        opens = FLAT[:]
        for day, kind in signals:
            opens[DATES.index(day)] = 99.0 if kind == "阳线" else 101.0
        rows = test_rules.rows(FLAT, opens)
        self.mon.context = test_rules.FakeContext({
            SYMBOL: (rows, indicators.Evaluator(self.store.library(), Bars.from_rows(rows))),
            test_rules.INDEX: (rows, indicators.Evaluator(self.store.library(), Bars.from_rows(rows)))})

    def classes(self):
        self.mon.evaluate(dt.datetime.combine(dt.date.fromisoformat(DATES[-1]), CLOSED), announce=False)
        info = self.mon.classes[SYMBOL]
        return info["side"], info.get("label"), info["reason"]

    @staticmethod
    def rule(name, side, signal, **extra):
        return dict({"name": name, "side": side, "expr": '"测试.%s"' % signal, "conds": []}, **extra)

    def test_a_rule_can_point_at_a_custom_direction(self):
        day = test_rules.EngineTests.day
        self.store.save_settings({"sides": [{"id": "c1", "name": "回调低吸", "color": BLUE, "valid": 4}]})
        self.feed([(day(0), "阳线"), (day(2), "阴线")])
        self.store.save_rules([self.rule("低吸", "c1", "阳线"), self.rule("上车", "buy", "阴线")])
        self.assertEqual(self.classes(), ("buy", "建议买入", "上车 2 天前"))             # 内置的方向优先
        self.assertEqual(self.mon.directions.colors["c1"], BLUE)
        self.store.save_rules([self.rule("低吸", "c1", "阳线")])
        self.assertEqual(self.classes(), ("c1", "回调低吸", "低吸 今天"))
        self.feed([(day(4), "阳线")])                                                  # 这条规则没设过天数：用这个方向自己的默认值（4 天）
        self.assertEqual(self.classes()[0], "c1")
        self.feed([(day(5), "阳线")])
        self.assertEqual(self.classes(), ("watch", "先观望", "当前没有任何信号"))
        self.feed([(day(0), "阳线")])
        alerts = self.mon.evaluate(dt.datetime.combine(dt.date.fromisoformat(DATES[-1]), CLOSED))
        self.assertEqual([(a["rule"], a["side"]) for a in alerts], [("低吸", "c1")])   # 提醒里带着方向的代号

    def test_a_rule_whose_indicator_was_deleted_is_skipped(self):
        """「大盘资金进场」能删了：删掉以后引用它的规则算不出来——只跳过这一条、日志记一次，别的规则和分档照常。"""
        self.feed([(test_rules.EngineTests.day(0), "阳线")])
        broken = {"name": "没指标了", "side": "reduce", "valid": 9, "expr": '"没有的指标.信号"', "conds": []}
        self.store.save_rules([broken, self.rule("好的", "ready", "阳线")])
        self.assertEqual(self.classes(), ("ready", "准备入场", "好的 今天"))
        self.classes()
        self.assertEqual(len(self.lines), 1)
        self.assertIn("规则「没指标了」算不出来，先跳过它", self.lines[0])
        self.assertEqual(self.mon.last_signals[SYMBOL], "")                            # 规则不往“最新信号”里写

    def test_indicator_alerts_carry_the_latest_numbers(self):
        """勾了要提醒的指标，提醒里那一行“指标：X”后面带上它最新的数；结果只有真假的信号（金叉）不带。"""
        self.store.save_settings({"alertIndicators": ["量能"]})
        closes = [100.0 + 0.5 * i for i in range(len(DATES))]                       # 一路涨：KDJ 在高位，最后一根上出金叉
        rows = [quotes.Bar(d, o, max(o, c), min(o, c), c, v)
                for d, o, c, v in zip(DATES, [c - 0.2 for c in closes], closes, [1000.0] * (len(DATES) - 1) + [3000.0])]
        library = self.store.library()
        self.mon.context = test_rules.FakeContext({SYMBOL: (rows, indicators.Evaluator(library, Bars.from_rows(rows))),
                                                   test_rules.INDEX: (rows, indicators.Evaluator(library, Bars.from_rows(rows)))})
        ev = self.mon.context(SYMBOL)[1]
        self.assertTrue(bool(ev.result("量能").signals["倍量"][-1]))
        detail = Monitor._event_detail(ev, "量能")
        self.assertEqual(detail, "指标：量能  五日均量 %.3g" % ev.result("量能").outputs["五日均量"][-1])
        kdj = ev.result("KDJ").outputs
        detail = Monitor._event_detail(ev, "KDJ")                                    # 金叉、死叉是真假线：只报 K、D、J
        self.assertEqual(detail, "指标：KDJ  " + "、".join("%s %.3g" % (k, kdj[k][-1]) for k in ("K", "D", "J")))
        self.assertNotIn("金叉", detail)
        self.assertEqual(Monitor._event_detail(ev, "没有这个指标"), "指标：没有这个指标")   # 指标有问题：这一行照旧，不带数
        self.store.save_settings({"alertIndicators": ["量能"]})
        alerts = self.mon.evaluate(dt.datetime.combine(dt.date.fromisoformat(DATES[-1]), CLOSED))
        self.assertEqual([(a["rule"], a["side"]) for a in alerts], [("量能·倍量", "event"), ("量能·放量上涨", "event")])
        self.assertTrue(all("指标：量能  五日均量 " in a["body"] for a in alerts))

    def test_basics_are_recorded_once_after_the_close(self):
        """收盘以后第一遍计算时把当天的换手率、成交额、量比记进 basics.json；一天只记一回，没到收盘价的先不记。"""
        today = dt.date.today()
        dates = test_basics.days(7)
        rows = [quotes.Bar(d, 10.0, 10.0, 10.0, 10.0, 1000.0) for d in dates[:-1]] + \
               [quotes.Bar(today.isoformat(), 10.4, 10.5, 10.1, 10.4, 400.0)]
        self.mon.context = test_rules.FakeContext({SYMBOL: (rows, None)})
        self.store.set_float_cap(SYMBOL, 4.0e8)
        self.mon.last_quotes[SYMBOL] = Quote(symbol=SYMBOL, price=10.4, prev_close=10.0, volume=25600.0, amount=1.06e8,
                                             date=today.strftime("%Y%m%d"), time="14:59:30", turnover=None)
        self.mon._record_basics(dt.datetime.combine(today, dt.time(14, 59)))           # 还没收盘：不记
        self.mon._record_basics(dt.datetime.combine(today, dt.time(15, 30)))          # 报价还不是收盘后的：先不记，下一遍再试
        self.assertEqual(self.store.basics(), {SYMBOL: {"shares": 4.0e8}})
        self.mon.last_quotes[SYMBOL].time = "15:00:03"
        self.mon._record_basics(dt.datetime.combine(today, dt.time(15, 31)))
        saved = self.store.basics()[SYMBOL]["days"]
        self.assertEqual(list(saved), [today.isoformat()])                             # 今天之前的日子没有历史：不编
        self.assertAlmostEqual(saved[today.isoformat()]["turnover"], 0.64)            # 报价没给换手率：256 万股 ÷ 4 亿股
        self.assertAlmostEqual(saved[today.isoformat()]["ratio"], 0.4)                # 收盘后这根算走完了：不折算
        self.assertEqual(saved[today.isoformat()]["amount"], 1.06e8)
        self.mon.last_quotes[SYMBOL].turnover = 9.9
        self.mon._record_basics(dt.datetime.combine(today, dt.time(15, 32)))
        self.assertAlmostEqual(self.store.basics()[SYMBOL]["days"][today.isoformat()]["turnover"], 0.64)   # 一天只记一回


class FaceTests(unittest.TestCase):
    DIRS = rules.load_directions({"sides": [{"id": "c1", "name": "回调低吸", "color": BLUE}]})

    def test_alerts_from_a_custom_direction(self):
        alert = lambda side: {"side": side}                                             # noqa: E731
        self.assertEqual(kurocat.alert_face([alert("c1")], self.DIRS.custom), ("c1", ""))          # 自己建的方向：气泡是白的
        self.assertEqual(kurocat.alert_face([alert("c1"), alert("event")], self.DIRS.custom), ("event", ""))
        self.assertEqual(kurocat.alert_face([alert("c1"), alert("buy")], self.DIRS.custom), ("buy", "error"))     # 建议买入：红
        self.assertEqual(kurocat.alert_face([alert("c1")]), ("ready", "error"))       # 不认这个方向：按准备入场说，红的
        self.assertEqual(kurocat.bubbles_from({"c1": "done", "c2": "error", "buy": ""}, self.DIRS.custom),
                         dict(kurocat.BUBBLES, c1="done", buy=""))                       # c2 没建：不收
        self.assertEqual(kurocat.bubbles_from({"c1": "乱写的", "reduce": "紫的"}, self.DIRS.custom), dict(kurocat.BUBBLES))
        self.assertEqual(kurocat.faces_from({"c1": "happy", "c2": "angry", "buy": "boop"}, self.DIRS.custom),
                         dict(kurocat.FACES, c1="happy", buy="boop"))                    # c2 没建：不收
        self.assertEqual(kurocat.faces_from({"c1": "happy"}), dict(kurocat.FACES))
        self.assertEqual(kurocat.faces_from({"c1": "乱写的"}, self.DIRS.custom), dict(kurocat.FACES))

    def test_rows_follow_the_names(self):
        self.assertEqual(kurocat.alert_kinds(self.DIRS), [
            ("buy", "建议买入信号"), ("ready", "准备入场信号"), ("reduce", "建议减仓信号"), ("drop", "当日大跌"), ("event", "指标事件"),
            ("c1", "「回调低吸」信号")])
        renamed = rules.load_directions({"sides": [{"id": "buy", "name": "做多"}]})
        self.assertEqual(kurocat.alert_kinds(renamed)[:1], [("buy", "做多信号")])
        self.assertEqual(kurocat.rest_kinds(renamed)[0], ("state_buy", "有自选做多"))
        self.assertEqual(kurocat.alert_kinds(), [("buy", "建议买入信号"), ("ready", "准备入场信号"), ("reduce", "建议减仓信号"),
                                                 ("drop", "当日大跌"), ("event", "指标事件")])


if __name__ == "__main__":
    unittest.main()
