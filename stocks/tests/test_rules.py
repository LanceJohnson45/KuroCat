"""规则这一层和分档：方向就是行情里的档、有效天数、老代号、一次性升级；每只自选归到哪一档只看「信号」页里的规则。
用的是临时数据目录和编出来的 K 线，不联网，不碰 data/。"""
import configparser
import datetime as dt
import os
import shutil
import tempfile
import unittest

import indicators
import narrative
import quotes
import rules
from formula_lang import Bars
from monitor import Monitor
from store import LIBRARY_VERSION, RULES_VERSION, Store, first_run, upgrade_rules

SYMBOL, INDEX = "sh600519", "sh000001"
CLOSED = dt.time(15, 30)             # 收市之后：最后一根 K 线已经定了
LIBRARY = {ind["name"]: ind for ind in indicators.BUILTIN + [indicators.DP_SEED]}   # 和装好以后的指标库一样：内置的 + 种子里的「大盘资金进场」
OLD_NAMES = {"buy": "buy", "ready": "watch", "reduce": "sell"}      # 第 1 版的规则文件里的叫法


def weekdays(count, end):
    """以 end（或者它之前最近的工作日）为最后一根，往前数 count 个交易日的日期。"""
    out = []
    while len(out) < count:
        if end.weekday() < 5:
            out.append(end.isoformat())
        end -= dt.timedelta(days=1)
    return out[::-1]


DATES = weekdays(80, dt.date(2026, 12, 9))
FLAT = [100.0] * len(DATES)          # 收盘价一直是 100


def rows(closes, opens):
    """K 线：开、收同价是不阳不阴；开 99 收 100 是阳线，开 101 收 100 是阴线。quotes.Bar 的顺序是 开、高、低、收。"""
    return [quotes.Bar(date, o, max(o, c), min(o, c), c, 1000.0) for date, o, c in zip(DATES, opens, closes)]


class FakeContext:
    """替掉 Monitor.context：不去联网，K 线和计算器都是现成的。"""

    def __init__(self, data):
        self.data = data

    def __call__(self, symbol, now=None):
        return self.data[symbol]


def old_rule(rule):
    """一条第 1 版写法的规则：老代号，没有有效天数。"""
    data = {key: value for key, value in rule.items() if key != "valid"}
    data["side"] = OLD_NAMES[rule["side"]]
    return data


class SideTests(unittest.TestCase):
    def test_direction_ids_are_the_class_names(self):
        self.assertEqual([side for side, _ in rules.SIDES], ["buy", "ready", "reduce"])
        for side, label in rules.SIDES:
            self.assertEqual(narrative.LABELS[side], label)        # 「信号」页里的方向，叫法和颜色就是行情里的档
        self.assertEqual(rules.side_label("reduce"), "建议减仓")
        self.assertEqual(rules.side_label("没有这个"), "没有这个")

    def test_old_names_are_understood(self):
        self.assertEqual(rules.side_of({"side": "sell"}), "reduce")
        self.assertEqual(rules.side_of({"side": "watch"}), "ready")
        self.assertEqual(rules.side_of({"side": "buy"}), "buy")
        self.assertEqual(rules.side_of({}), "buy")
        self.assertEqual(rules.side_of({"side": "不认识"}), "buy")
        self.assertEqual(rules.side_of(None), "buy")

    def test_valid_days(self):
        self.assertEqual(rules.DEFAULT_VALID, {"buy": 3, "ready": 5, "reduce": 3})
        for side in ("buy", "ready", "reduce"):
            self.assertEqual(rules.valid_days({"side": side}), rules.DEFAULT_VALID[side])      # 没设过：这个方向的默认值
        self.assertEqual(rules.valid_days({"side": "ready", "valid": 0}), 0)                   # 0 是只在成立那天
        self.assertEqual(rules.valid_days({"side": "ready", "valid": 120}), 120)
        self.assertEqual(rules.valid_days({"side": "watch"}), 5)                               # 老代号也按方向给
        for bad in ("5", True, None, -1, 121, 1.5):
            self.assertEqual(rules.valid_days({"side": "buy", "valid": bad}), 3, bad)

    def test_window_is_the_day_itself_and_n_more_days(self):
        rule = {"side": "buy", "valid": 3}
        self.assertEqual([rules.in_window(rule, ago) for ago in (0, 1, 2, 3, 4, 10)],
                         [True, True, True, True, False, False])
        self.assertEqual([rules.in_window({"side": "ready", "valid": 0}, ago) for ago in (0, 1)], [True, False])
        self.assertTrue(rules.in_window({"side": "ready"}, 5))            # 准备入场默认管 5 天
        self.assertFalse(rules.in_window({"side": "ready"}, 6))

    def test_effect_sentence(self):
        self.assertEqual(rules.effect({"side": "ready", "valid": 5}), "成立后 5 个交易日内都算「准备入场」")
        self.assertEqual(rules.effect({"side": "reduce"}), "成立后 3 个交易日内都算「建议减仓」")
        self.assertEqual(rules.effect({"side": "ready", "valid": 0}), "只在成立的那天算「准备入场」")

    def test_default_rules(self):
        for rule in rules.DEFAULT_RULES:
            self.assertEqual(rules.validate(rule, LIBRARY), [], rule["name"])
        self.assertEqual([(r["name"], r["side"], r["valid"]) for r in rules.DEFAULT_RULES], [
            ("大盘资金进场：准备现金", "ready", 5), ("大盘资金进场：买入股票", "buy", 3),
            ("大盘资金进场：见顶清仓", "reduce", 3), ("5日两倍量+大盘资金进场", "buy", 3),
            ("超跌", "ready", 0), ("站上5日均线", "ready", 0)])
        self.assertEqual(tuple(r["name"] for r in rules.DEFAULT_RULES[-2:]), rules.ADDED_LATER)
        oversold, cross = rules.DEFAULT_RULES[4:]
        self.assertEqual(oversold["expr"], '"RSI.超卖" OR "KDJ.超卖" OR "BOLL.跌破下轨"')     # 用的都是指标页里的信号
        self.assertEqual(cross["expr"], "REF(CLOSE,1)<=REF(MA(CLOSE,5),1) AND CLOSE>MA(CLOSE,5)")   # 手写的表达式，不是哪个指标的信号

    def test_cause_names_the_indicator_and_its_signal(self):
        """为什么归在这一档：默认规则的名称本来就是“指标 信号”，只写指标·信号；自己起了名的把名字留着；
        两个条件以上的带上规则名；手写的只有规则名。"""
        self.assertEqual(rules.cause(rules.DEFAULT_RULES[0]), "大盘资金进场·准备现金")
        self.assertEqual(rules.cause(rules.DEFAULT_RULES[3]), "5日两倍量+大盘资金进场（量能·倍量（5 日内）、大盘资金进场·买入股票）")
        self.assertEqual(rules.cause(rules.DEFAULT_RULES[3], "周"), "5日两倍量+大盘资金进场（量能·倍量（5 周内）、大盘资金进场·买入股票）")
        self.assertEqual(rules.cause(rules.DEFAULT_RULES[4]), "超跌（RSI·超卖、KDJ·超卖、BOLL·跌破下轨）")
        self.assertEqual(rules.cause(rules.DEFAULT_RULES[5]), "站上5日均线")
        mine = {"name": "放量突破", "conds": [{"indicator": "量能", "signal": "放量上涨", "days": 2}]}
        self.assertEqual(rules.cause(mine), "放量突破：量能·放量上涨（2 日内）")
        self.assertEqual(rules.cause(dict(mine, name=" 量能 放量上涨 ")), "量能·放量上涨（2 日内）")     # 名字只是“指标加信号”：不重复写

    def test_describe(self):
        self.assertEqual(rules.describe(rules.DEFAULT_RULES[4]), "任一满足：RSI·超卖、KDJ·超卖、BOLL·跌破下轨")
        self.assertEqual(rules.describe(rules.DEFAULT_RULES[5]), "今天的收盘价从下方越过了 5 日均线")
        self.assertEqual(rules.describe(rules.DEFAULT_RULES[3]), "同时满足：量能·倍量（5 日内）、大盘资金进场·买入股票")
        self.assertEqual(rules.describe({"expr": "CLOSE>OPEN", "conds": []}), "CLOSE>OPEN")   # 手写的、没写说明：原样写出来

    def test_validate_checks_direction_and_days(self):
        rule = {"name": "放量", "side": "buy", "expr": '"量能.倍量"'}
        self.assertEqual(rules.validate(rule, LIBRARY), [])
        self.assertEqual(rules.validate(dict(rule, side="不认识"), LIBRARY), ["方向要选建议买入 / 准备入场 / 建议减仓"])
        self.assertEqual(rules.validate(dict(rule, valid=121), LIBRARY), ["有效天数要是 0 到 120 之间的整数"])
        self.assertEqual(rules.validate(dict(rule, valid="5"), LIBRARY), ["有效天数要是 0 到 120 之间的整数"])
        self.assertEqual(rules.validate(dict(rule, side="watch", valid=0), LIBRARY), [])     # 老代号、只在成立那天：都认


class ClassifyTests(unittest.TestCase):
    """分档只看规则的结果：recent 是每个方向最近一次成立的那条规则（监控引擎只收还在有效期内的）。"""
    CASH = {"name": "大盘资金进场：准备现金", "conds": [{"indicator": "大盘资金进场", "signal": "准备现金", "days": 1}]}
    BUY = {"name": "大盘资金进场：买入股票", "conds": [{"indicator": "大盘资金进场", "signal": "买入股票", "days": 1}]}
    SELL = {"name": "大盘资金进场：见顶清仓", "conds": [{"indicator": "大盘资金进场", "signal": "见顶清仓", "days": 1}]}

    def test_the_most_urgent_direction_wins(self):
        recent = {"buy": (0, self.BUY), "ready": (0, self.CASH), "reduce": (2, self.SELL)}
        self.assertEqual(narrative.classify(recent), ("reduce", "大盘资金进场·见顶清仓 2 天前"))
        recent.pop("reduce")
        self.assertEqual(narrative.classify(recent), ("buy", "大盘资金进场·买入股票 今天"))
        recent.pop("buy")
        self.assertEqual(narrative.classify(recent), ("ready", "大盘资金进场·准备现金 今天"))

    def test_reason_names_the_indicator_and_its_signal(self):
        """为什么那句说清哪个指标、哪个信号、什么时候成立的；手写表达式的规则只有规则名。"""
        self.assertEqual(narrative.classify({"buy": (2, self.BUY)}), ("buy", "大盘资金进场·买入股票 2 天前"))
        self.assertEqual(narrative.classify({"buy": (1, self.BUY)}), ("buy", "大盘资金进场·买入股票 昨天"))
        self.assertEqual(narrative.classify({"buy": (0, self.BUY)}, forming=True), ("buy", "大盘资金进场·买入股票 今天（盘中未确认）"))
        self.assertEqual(narrative.classify({"ready": (0, rules.DEFAULT_RULES[5])}), ("ready", "站上5日均线 今天"))

    def test_no_rule_in_its_window_is_watch_and_says_so(self):
        """先观望不是信号，是默认档：启用了规则、最近却没有一条在有效期里的，说“当前没有任何信号”；
        一条启用的规则都没有，就提醒先去添加。"""
        self.assertEqual(narrative.classify({}), ("watch", "当前没有任何信号"))
        self.assertEqual(narrative.classify({}, rules_on=False), ("watch", "当前没有任何信号，请先添加判断信号"))

    def test_nothing_counts_that_is_not_a_rule(self):
        """以前写死在分档、唠嗑里的走势状态（上升阶段、下跌状态、超跌、20 日新高……）都没有了：这儿不认规则和指标以外的任何东西。"""
        for name in ("STATES", "EVENT_LINES", "CLOSED_LINES", "_STATE_EXPR", "downtrend", "closed_line", "holds"):
            self.assertFalse(hasattr(narrative, name), name)
        self.assertEqual([k for k in ("BUY_VALID", "SELL_VALID", "WATCH_VALID", "READY_VALID") if hasattr(narrative, k)], [])
        self.assertEqual(narrative.SPOKEN, ("buy", "ready", "reduce"))      # 小猫嘴里只说这三个方向
        self.assertEqual(narrative.ORDER, ("buy", "ready", "reduce", "watch"))   # 行情卡片、面板上的先后照旧带着先观望


class EngineTests(unittest.TestCase):
    """真的监控引擎 + 编的 K 线：规则成立之后几天之内算数、几个方向都有时谁说了算、不在「信号」页里的条件不算。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_rules_")
        self.store = Store(self.tmp)
        self.store.add_symbols([(SYMBOL, "贵州茅台")])
        self.store.save_user_indicator("测试", "阳线:CLOSE>OPEN,NODRAW;\n阴线:CLOSE<OPEN,NODRAW;")
        self.mon = Monitor(self.store, configparser.ConfigParser(), dry_run=True, log=lambda text: None)

    def tearDown(self):
        self.mon.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def day(ago):
        return DATES[-1 - ago]                        # ago 根 K 线前是哪一天

    def feed(self, signals=(), closes=None, index=FLAT):
        """K 线到最后一根为止。signals: [(哪天, 阳线 / 阴线), ...]。"""
        closes = FLAT if closes is None else closes
        opens = closes[:]
        for day, kind in signals:
            opens[DATES.index(day)] = 99.0 if kind == "阳线" else 101.0
        self.mon.context = FakeContext({
            SYMBOL: (rows(closes, opens), indicators.Evaluator(self.store.library(), Bars.from_rows(rows(closes, opens)))),
            INDEX: (rows(index, index), indicators.Evaluator(self.store.library(), Bars.from_rows(rows(index, index))))})

    def classes(self):
        self.mon.evaluate(dt.datetime.combine(dt.date.fromisoformat(DATES[-1]), CLOSED), announce=False)
        info = self.mon.classes[SYMBOL]
        return info["side"], info["reason"]

    @staticmethod
    def rule(name, side, signal, **extra):
        return dict({"name": name, "side": side, "valid": 9, "expr": '"测试.%s"' % signal, "conds": []}, **extra)

    def test_a_rule_counts_for_n_days_after_it_holds(self):
        self.store.save_rules([self.rule("测买", "buy", "阳线", valid=3)])
        self.feed([(self.day(3), "阳线")])                        # 3 个交易日前成立：还在有效期里
        self.assertEqual(self.classes(), ("buy", "测买 3 天前"))
        self.feed([(self.day(4), "阳线")])                        # 第 4 个交易日：出了有效期
        self.assertEqual(self.classes(), ("watch", "当前没有任何信号"))

    def test_validity_defaults_to_the_direction(self):
        rule = self.rule("测", "ready", "阳线")
        del rule["valid"]
        self.store.save_rules([rule])
        self.feed([(self.day(5), "阳线")])                        # 准备入场默认管 5 天
        self.assertEqual(self.classes(), ("ready", "测 5 天前"))
        self.feed([(self.day(6), "阳线")])
        self.assertEqual(self.classes()[0], "watch")
        self.store.save_rules([dict(rule, side="buy")])           # 建议买入默认管 3 天
        self.feed([(self.day(4), "阳线")])
        self.assertEqual(self.classes()[0], "watch")
        self.feed([(self.day(3), "阳线")])
        self.assertEqual(self.classes()[0], "buy")
        self.store.save_rules([dict(rule, valid=0)])              # 0：只在成立的那天
        self.feed([(self.day(1), "阳线")])
        self.assertEqual(self.classes()[0], "watch")
        self.feed([(self.day(0), "阳线")])
        self.assertEqual(self.classes(), ("ready", "测 今天"))

    def test_the_most_urgent_direction_wins_and_the_nearest_rule_is_named(self):
        self.store.save_rules([self.rule("留意", "ready", "阳线"), self.rule("危险", "reduce", "阴线")])
        self.feed([(self.day(0), "阳线"), (self.day(2), "阴线")])
        self.assertEqual(self.classes(), ("reduce", "危险 2 天前"))       # 减仓最优先，哪怕别的信号更新
        self.store.save_rules([self.rule("留意", "ready", "阳线"), self.rule("上车", "buy", "阴线")])
        self.assertEqual(self.classes(), ("buy", "上车 2 天前"))
        self.store.save_rules([self.rule("旧的", "ready", "阴线"), self.rule("新的", "ready", "阳线")])
        self.assertEqual(self.classes(), ("ready", "新的 今天"))         # 同一个方向：最近成立的那条说了算

    def test_a_switched_off_rule_counts_for_nothing(self):
        self.store.save_rules([self.rule("留意", "ready", "阳线", enabled=False)])
        self.feed([(self.day(0), "阳线")])
        self.assertEqual(self.classes()[0], "watch")

    def test_an_old_buy_signal_no_longer_means_ready(self):
        """以前买入信号 10 日内"还没走坏"也算准备入场；现在买入规则只在它的有效期里算数，过了就是先观望。"""
        self.store.save_rules([self.rule("测买", "buy", "阳线", valid=3)])
        self.feed([(self.day(5), "阳线")])
        self.assertEqual(self.classes(), ("watch", "当前没有任何信号"))

    def test_oversold_is_a_rule_now(self):
        """以前"超跌"写死在分档里；现在它是「信号」页里的一条规则：没有就不算，有也只在成立那天算。"""
        down = [float(100 - i) for i in range(len(DATES))]        # 一路跌：RSI6 是 0，超卖
        self.feed(closes=down, index=down)
        self.store.save_rules([])
        self.assertEqual(self.classes(), ("watch", "当前没有任何信号，请先添加判断信号"))
        self.store.save_rules([rules.DEFAULT_RULES[4]])
        self.assertEqual(self.classes(), ("ready", "超跌（RSI·超卖、KDJ·超卖、BOLL·跌破下轨） 今天"))
        self.feed(closes=down[:-1] + [down[-1] + 5], index=down)  # 今天弹了一下：不再超卖
        self.assertEqual(self.classes()[0], "watch")

    def test_card_signals_come_from_indicators_only(self):
        """行情卡片上的“最新信号”“此刻成立”只列指标的信号，写成“指标·信号 日期”；规则不往这儿写。"""
        self.store.save_settings({"indicators": ["测试"]})
        self.store.save_rules([self.rule("测买", "buy", "阳线", valid=3)])
        self.feed([(self.day(0), "阳线")])
        self.classes()
        info = self.mon.classes[SYMBOL]
        self.assertEqual(self.mon.last_signals[SYMBOL], "测试·阳线 %s" % DATES[-1][5:])
        self.assertEqual((info["side"], info["reason"]), ("buy", "测买 今天"))        # 手写的规则：为什么只有规则名
        self.assertEqual((info["states"], info["flags"]), (["测试·阳线"], ["测试·阳线"]))
        self.assertEqual([(row["fresh"], row["holding"], row["period"]) for row in info["last"]], [(True, True, "day")])
        self.assertNotIn(INDEX, self.mon.last_signals)                             # 指数不在自选库里：不算它的
        self.feed([(self.day(4), "阳线")])                 # 四天前出过一次：列的还是它，日期是它出的那天；出了有效期，此刻什么都不成立
        self.classes()
        self.assertEqual((self.mon.last_signals[SYMBOL], self.mon.classes[SYMBOL]["states"], self.mon.classes[SYMBOL]["side"]),
                         ("测试·阳线 %s" % DATES[-5][5:], [], "watch"))

    def test_a_state_counts_from_the_bar_it_started_on(self):
        """连着成立的信号（超买、缩量这种状态）：按它最早成立的那一根算日子，不是天天都算“今天出的”。"""
        self.store.save_settings({"indicators": ["测试"]})
        self.store.save_rules([])
        self.feed([(self.day(2), "阳线"), (self.day(1), "阳线"), (self.day(0), "阳线")])   # 连着三天是阳线
        self.classes()
        row = self.mon.classes[SYMBOL]["last"][0]
        self.assertEqual((self.mon.last_signals[SYMBOL], row["date"], row["fresh"], row["holding"]),
                         ("测试·阳线 %s" % DATES[-3][5:], DATES[-3], False, True))

    def test_alerts_carry_the_direction(self):
        self.store.save_rules([self.rule("测", "ready", "阳线"), self.rule("老写法", "sell", "阴线")])
        self.feed([(self.day(0), "阳线"), (self.day(1), "阴线")])
        alerts = self.mon.evaluate(dt.datetime.combine(dt.date.fromisoformat(DATES[-1]), CLOSED))
        self.assertEqual(sorted((a["rule"], a["side"]) for a in alerts), [("测", "ready"), ("老写法", "reduce")])


class UpgradeTests(unittest.TestCase):
    """老版本的规则文件只换一次：代号换成档的代号，补上「超跌」「站上5日均线」；删掉的不会长回来。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_upgrade_")
        self.store = Store(self.tmp)
        self.store.add_symbols([(SYMBOL, "贵州茅台")])
        self.no_config = os.path.join(self.tmp, "没有的.ini")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_old_file_is_converted_once(self):
        old = [old_rule(r) for r in rules.DEFAULT_RULES[:4]]
        mine = {"name": "自己的", "side": "nope", "expr": "CLOSE>OPEN", "conds": []}
        self.store.save_rules(old + [mine])
        settings = {"monitoring": False, "expressions": {"sell": "angry", "state_down": "angry"}, "alertIndicators": ["KDJ"]}
        self.store.save_settings(settings)
        first_run(self.store, self.no_config)
        saved = self.store.rules()
        self.assertEqual([r["name"] for r in saved], [r["name"] for r in rules.DEFAULT_RULES[:4]] + ["自己的", "超跌", "站上5日均线"])
        self.assertEqual([r["side"] for r in saved[:4]], [r["side"] for r in rules.DEFAULT_RULES[:4]])
        self.assertEqual([r["name"] for r in saved[:4]], [r["name"] for r in old])        # 原来四条的顺序不动
        self.assertNotIn("valid", saved[0])                                              # 老规则没设过天数：读的时候按方向给
        self.assertEqual(rules.valid_days(saved[0]), 5)
        self.assertEqual(saved[5:], rules.DEFAULT_RULES[4:])                             # 新的两条补在最后
        self.assertEqual(saved[4], mine)                                                 # 不认识的代号原样留着，读的时候当建议买入
        self.assertEqual(rules.side_of(saved[4]), "buy")
        stored = self.store.settings()
        self.assertEqual(stored.pop("rulesVersion"), RULES_VERSION)
        self.assertEqual(stored.pop("libraryVersion"), LIBRARY_VERSION)             # 「大盘资金进场」补进了“自己添加的”，只补这一回
        self.assertIn("大盘资金进场", self.store.user_indicators())
        self.assertEqual(stored, settings)                                           # 别的设置一样不动
        self.assertEqual([w["symbol"] for w in self.store.watchlist()], [SYMBOL])

    def test_a_second_start_changes_nothing(self):
        first_run(self.store, self.no_config)
        before = (self.store.rules(), self.store.settings())
        first_run(self.store, self.no_config)
        self.assertEqual((self.store.rules(), self.store.settings()), before)

    def test_deleted_defaults_do_not_grow_back(self):
        self.store.save_rules([dict(rule) for rule in rules.DEFAULT_RULES])
        first_run(self.store, self.no_config)                # 老用户第一次跑到新版：补上「超跌」「站上5日均线」
        kept = self.store.rules()[:4]                        # 用户把那两条删了，又改了第一条的天数
        kept[0] = dict(kept[0], valid=8)
        self.store.save_rules(kept)
        first_run(self.store, self.no_config)
        self.assertEqual(self.store.rules(), kept)

    def test_a_rule_with_the_same_name_is_not_duplicated(self):
        mine = {"name": "超跌", "side": "ready", "enabled": False, "expr": '"RSI.超卖"', "conds": []}
        self.store.save_rules([old_rule(r) for r in rules.DEFAULT_RULES[1:4]] + [mine])
        first_run(self.store, self.no_config)
        names = [r["name"] for r in self.store.rules()]
        self.assertEqual((names.count("超跌"), names[-1]), (1, "站上5日均线"))
        self.assertEqual(self.store.rules()[3], mine)

    def test_fresh_install_gets_no_preset_rules(self):
        store = Store(os.path.join(self.tmp, "新装"))
        first_run(store, self.no_config)
        self.assertEqual(store.rules(), [])                                  # 一条规则都不预置，信号让用户自己填
        self.assertEqual(store.settings(), {"rulesVersion": RULES_VERSION, "libraryVersion": LIBRARY_VERSION})
        self.assertEqual([(w["symbol"], w["name"]) for w in store.watchlist()], [(INDEX, "上证指数")])
        self.assertEqual(list(store.user_indicators()), [])                   # 「大盘资金进场」也不种了
        first_run(store, self.no_config)                                     # 再启动一回也不变
        self.assertEqual((store.rules(), list(store.user_indicators())), ([], []))

    def test_an_upgrade_still_seeds_the_library(self):
        """老用户（有规则文件）第一次跑到新版：规则换写法、「大盘资金进场」照旧补上——升级的人不受清预置影响。"""
        store = Store(os.path.join(self.tmp, "升级"))
        store.save_rules([{"name": "自己的", "side": "watch", "expr": "CLOSE>OPEN", "conds": []}])
        first_run(store, self.no_config)
        saved = store.rules()
        self.assertEqual(saved[0]["side"], "ready")                          # 老写法换成了代号
        self.assertIn("超跌", [r["name"] for r in saved])                    # 老用户缺的还是补上
        self.assertIn("大盘资金进场", store.user_indicators())

    def test_strange_files_are_left_alone(self):
        self.store.save_rules({"不是": "列表"})
        upgrade_rules(self.store, self.store.rules())
        self.assertEqual(self.store.rules(), {"不是": "列表"})
        self.assertEqual(self.store.settings()["rulesVersion"], RULES_VERSION)


if __name__ == "__main__":
    unittest.main()
