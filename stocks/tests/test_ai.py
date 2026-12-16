"""AI 解读（ai.py）：地址补全、服务端拒绝时的人话、请求的格式、模型的回答怎么整理、提示词里有什么、
后台线程的流程（每只一回、大跌不算、同一只只留最新的一件、每日上限、说得够多了只在页面上看、出错不崩）。
用的是临时数据目录、编的 K 线、真的监控引擎和假的“大模型”，不联网，不碰 data/。"""
import configparser
import datetime as dt
import json
import math
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import ai
import indicators
import narrative
import portfolio
import quotes
from monitor import Monitor
from net import HttpError
from store import Store

SYMBOL, OTHER, INDEX = "sh600519", "sz000001", "sh000001"
LIBRARY = {ind["name"]: ind for ind in indicators.BUILTIN}
END = dt.date(2026, 12, 11)
SHARES = 1.0e11                                  # 流通 1000 亿股：每天 100 万股的量，换手 0.1%


def rows(count=130, loud=True):
    """一路往上走的日线，每天 100 万股的量；loud 的话最近第三天放了三倍的量（300 万股）。"""
    dates, day = [], END
    while len(dates) < count:
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day -= dt.timedelta(days=1)
    out = []
    for i, date in enumerate(dates[::-1]):
        close = 50 + 0.3 * i + 0.8 * math.sin(i / 5)
        out.append(quotes.Bar(date, close - 0.2, close + 0.5, close - 0.6, close, 3e6 if loud and i == count - 3 else 1e6))
    return out


class Rig:
    """真的监控引擎 + 编的日线：只替掉取 K 线的那一层，不联网。基本数据那一列（换手率、量比、成交额）由引擎自己拼，
    和真猫上一模一样。"""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_ai_")
        self.store = Store(self.tmp)
        self.store.add_symbols([(SYMBOL, "贵州茅台"), (OTHER, "平安银行")])
        for symbol in (SYMBOL, OTHER):
            self.store.set_float_cap(symbol, SHARES)
        self.data = {SYMBOL: rows(), OTHER: rows(), INDEX: rows(loud=False), "sz399001": rows(loud=False)}   # 两只对应的大盘也算
        self.old_get_bars, self.old_network = quotes.get_bars, (quotes.fetch_quotes, quotes.sources.fetch_kline, quotes.sources.fetch_factors)
        quotes.get_bars = lambda symbol, *a, **kw: self.data[symbol]
        quotes.fetch_quotes = lambda symbols: (_ for _ in ()).throw(AssertionError("测试里不该联网"))
        quotes.sources.fetch_kline = quotes.sources.fetch_factors = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("测试里不该联网"))
        self.mon = Monitor(self.store, configparser.ConfigParser(), log=lambda text: None)

    def close(self):
        self.mon.stop()
        quotes.get_bars = self.old_get_bars
        quotes.fetch_quotes, quotes.sources.fetch_kline, quotes.sources.fetch_factors = self.old_network
        shutil.rmtree(self.tmp, ignore_errors=True)


def alert(side, symbol=SYMBOL, rule="放量突破"):
    return {"side": side, "symbol": symbol, "name": "贵州茅台" if symbol == SYMBOL else "平安银行", "rule": rule,
            "title": "", "body": "", "stage": "收盘", "date": "2026-12-11", "scope": "", "when": "12-11", "time": ""}


class WireTests(unittest.TestCase):
    """和大模型说话的那几个函数。"""

    def test_endpoint_adds_the_path(self):
        self.assertEqual(ai.endpoint("https://api.deepseek.com/v1"), "https://api.deepseek.com/v1/chat/completions")
        self.assertEqual(ai.endpoint("https://api.deepseek.com/v1/"), "https://api.deepseek.com/v1/chat/completions")
        self.assertEqual(ai.endpoint(" https://x.y/v1/chat/completions "), "https://x.y/v1/chat/completions")
        self.assertEqual(ai.endpoint(""), "/chat/completions")

    def test_why_translates_the_servers_refusal(self):
        self.assertEqual(ai._why(401, '{"error":{"message":"Incorrect API key"}}'), "密钥不对，或者这个账号没有权限（401）：Incorrect API key")
        self.assertEqual(ai._why(403, ""), "密钥不对，或者这个账号没有权限（403）")
        self.assertIn("接口地址或者模型名不对", ai._why(404, "not found"))
        self.assertIn("额度用完", ai._why(429, '{"error":{"message":"rate limited"}}'))
        self.assertIn("过一会儿再试", ai._why(503, ""))
        self.assertEqual(ai._why(400, '{"error":{"message":"Model not exist"}}'), "服务端没答应（400）：Model not exist")

    def test_the_request_is_openai_compatible(self):
        sent = []
        reply = {"choices": [{"message": {"role": "assistant", "content": " 收到。"}}]}

        def post_once(url, payload, headers, timeout):
            sent.append((url, payload, headers, timeout))
            return reply

        messages = [{"role": "user", "content": "你好"}]
        with mock.patch.object(ai.net, "post_once", post_once):
            text = ai.chat_completion("https://api.deepseek.com/v1", "sk-1", "deepseek-chat", messages, 12)
        self.assertEqual(text, "收到。")
        url, payload, headers, timeout = sent[0]
        self.assertEqual((url, timeout), ("https://api.deepseek.com/v1/chat/completions", 12))
        self.assertEqual((headers["Authorization"], headers["Content-Type"]), ("Bearer sk-1", "application/json"))
        self.assertEqual((payload["model"], payload["messages"], payload["stream"]), ("deepseek-chat", messages, False))
        reply["choices"][0]["message"] = {"content": "", "reasoning_content": "想了想"}
        with mock.patch.object(ai.net, "post_once", post_once):
            self.assertEqual(ai.chat_completion("https://x/v1", "k", "m", [], 1), "想了想")     # 有的模型把话放在 reasoning_content 里

    def test_failures_carry_a_plain_reason(self):
        cases = [(HttpError(401, '{"error":{"message":"bad key"}}'), "密钥不对，或者这个账号没有权限（401）：bad key"),
                 (HttpError(404, ""), "接口地址或者模型名不对（404；地址一般到 /v1 为止，也可以带全 /chat/completions）"),
                 (RuntimeError("x.com 请求失败（TimeoutError：timed out）"), "连不上：x.com 请求失败（TimeoutError：timed out）"),
                 (ValueError("回的不是 JSON（JSONDecodeError：Expecting value）"), "那边的应答看不懂（ValueError：回的不是 JSON（JSONDecodeError：Expecting value））")]
        for raised, text in cases:
            with mock.patch.object(ai.net, "post_once", mock.Mock(side_effect=raised)):
                with self.assertRaises(ai.Failure) as caught:
                    ai.chat_completion("https://x/v1", "k", "m", [], 1)
                self.assertEqual(str(caught.exception), text)
        for reply in ({}, {"choices": []}, {"choices": [{"message": {"content": ""}}]}, {"choices": [{"message": {}}]}):
            with mock.patch.object(ai.net, "post_once", mock.Mock(return_value=reply)):
                with self.assertRaises(ai.Failure):
                    ai.chat_completion("https://x/v1", "k", "m", [], 1)

    def test_a_connected_request_is_sent_once_even_if_the_reply_is_not_json(self):
        """连上了、它却回了一页网页：说“回的不是 JSON”，不当成连不上；也不换一条路由再发一遍（同一次解读别问它两回）。"""
        import net

        class Reply:
            def __init__(self, body):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return self.body

        class Opener:
            def __init__(self):
                self.sent = []

            def open(self, request, timeout):
                self.sent.append((request.full_url, request.get_method(), dict(request.header_items())))
                return Reply(b"<html>gateway</html>" if len(self.sent) == 1 else b'{"choices": []}')

        proxy, direct = Opener(), Opener()
        with mock.patch.object(net, "_ROUTES", [proxy, direct]):
            with self.assertRaises(ValueError) as caught:
                net.post_once("https://x.y/v1/chat/completions", {"model": "m"}, {"Authorization": "Bearer k", "Content-Type": "application/json"}, 5)
        self.assertIn("回的不是 JSON", str(caught.exception))
        self.assertEqual((len(proxy.sent), len(direct.sent)), (1, 0))
        url, method, headers = proxy.sent[0]
        self.assertEqual((url, method, headers["Authorization"], headers["Content-type"]), ("https://x.y/v1/chat/completions", "POST", "Bearer k", "application/json"))

    def test_the_reply_becomes_a_few_sentences(self):
        """去掉序号和 Markdown 的记号、它自己写的声明不念（我们另有一句）、太长的截一下、一次最多三句。"""
        self.assertEqual(ai.sentences("1. MACD 在零轴下方，短线偏弱；\n2. 量能平和，**观望为主**。\n\n股市有风险，投资需谨慎。"),
                         ["MACD 在零轴下方，短线偏弱。", "量能平和，观望为主。"])
        self.assertEqual(ai.sentences("① 这一笔回调到了 -1.2%。② 成交量没有放大。③ 先看 10 日线。④ 第四句不会被念到。"),
                         ["这一笔回调到了 -1.2%。", "成交量没有放大。", "先看 10 日线。"])
        self.assertEqual(ai.sentences("好的"), [])                                    # 不到四个字的不算一句
        self.assertEqual(ai.sentences("长" * 70 + "。"), ["长" * 60 + "…。"])                  # 超过 60 个字的截一下
        self.assertEqual(ai.sentences(""), [])
        self.assertEqual(ai._fmt(1400000.0), "1400000")
        self.assertEqual(ai._fmt(0.7142857), "0.7143")


class PromptTests(unittest.TestCase):
    """发给大模型的那段数据里有什么。"""

    def setUp(self):
        self.rig = Rig()
        self.assistant = ai.Assistant(self.rig.store, self.rig.mon, log=lambda text: None)
        self.rig.mon.classes[SYMBOL] = {"flags": ["MACD·金叉"], "tech": {}}

    def tearDown(self):
        self.rig.close()

    def test_the_rules_are_written_into_the_system_prompt(self):
        system, _ = self.assistant.build(SYMBOL, "auto", "建议买入：放量突破")
        self.assertEqual(system, ai.SYSTEM)
        for must in ("不预测之后的涨跌", "不给买入、卖出", "不编造", "简体中文", "不超过 150 个字"):
            self.assertIn(must, system)

    def test_data_for_an_alert(self):
        _, user = self.assistant.build(SYMBOL, "auto", "建议买入：放量突破、指标提醒：量比·放量")
        self.assertIn("标的：贵州茅台。", user)
        self.assertIn("按日线算信号，最新一根：2026-12-11。", user)
        self.assertIn("此刻出的信号 / 提醒：\n- 建议买入：放量突破\n- 指标提醒：量比·放量", user)
        self.assertIn("- 量比：量比 0.7143；和过去 5 日同时段的平均差不多", user)        # 勾了要提醒的量比：数值和内置解释都在
        self.assertIn("；DIF 在 DEA 上方，零轴上方，多头走势，指标上算金叉：DIF 上穿了 DEA，短线由弱转强", user)
        self.assertIn("最近几根 K 线（日期 开 高 低 收 成交量[手] 涨跌幅）：\n", user)
        bars = [line for line in user.split("\n") if line.startswith("2026-")]     # 12 根，不多不少
        self.assertEqual((len(bars), bars[0][:10], bars[-1][:10]), (ai.BARS, "2026-11-26", "2026-12-11"))
        self.assertRegex(bars[-1], r"^2026-12-11 [\d.]+ [\d.]+ [\d.]+ [\d.]+ 1000000 [+-][\d.]+%$")
        self.assertNotIn("量能（按日线）", user)                                     # 自动的那种没有量能那一块
        self.assertTrue(user.endswith("请解读这段数据：这些指标此刻说明什么，最近的走势是怎样的。"))

    def test_data_with_volume(self):
        _, user = self.assistant.build(SYMBOL, "volume", "点了「AI 结合量价解读」")
        block = user.split("量能（按日线）：\n")[1].split("\n\n")[0]
        self.assertIn("5 日均量 1400000、10 日均量 1200000、20 日均量 1100000（手）", block)
        self.assertIn("最新一根的成交量是 5 日均量的 0.7 倍", block)
        self.assertIn("12-09 3.0 倍", block)                                         # 放量的那一天
        self.assertIn("换手率 0.1%（换手率在 3% 以下，交投平稳）", block)
        self.assertTrue(user.endswith("请结合量能解读这段数据：这些指标此刻说明什么，最近的走势和量价关系是怎样的。"))
        self.assertNotIn("此刻出的信号", user)                                        # 点按钮的那种没有“出了什么信号”

    def test_weekly_mode_reads_the_basics_from_the_daily_bars(self):
        self.rig.store.save_settings(dict(self.rig.store.settings(), mode="mid"))
        _, user = self.assistant.build(SYMBOL, "auto", "指标提醒：量比·放量")
        self.assertIn("按周线算信号，最新一根：12-07 当周。", user)
        self.assertIn("- 量比：量比 0.7143；和过去 5 日同时段的平均差不多（这三项只有日线上有数，按日线）", user)
        self.assertIn("12-07 当周 ", user)                                            # K 线是周线的


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.calls, self.gate, self.notes, self.logs = [], threading.Event(), [], []
        self.assistant = ai.Assistant(self.rig.store, self.rig.mon, log=self.logs.append, call=self.call)
        self.assistant.hooks.update(thinking=lambda text: self.notes.append(("thinking", text)),
                                    say=lambda lines, seconds: self.notes.append(("say", list(lines), seconds)),
                                    quiet=lambda seconds: self.notes.append(("quiet",)),
                                    forget=lambda: self.notes.append(("forget",)))
        self.assistant.start()

    def tearDown(self):
        self.assistant.stop()
        self.rig.close()

    def call(self, url, key, model, messages, timeout):
        self.calls.append((url, key, model, messages[1]["content"]))
        self.gate.wait(5)
        return "MACD 在零轴下方，短线偏弱。量能平和。"

    def on(self, **settings):
        fields = {"on": True, "key": "sk-test-6789"}
        fields.update(settings)
        self.rig.store.save_settings(dict(self.rig.store.settings(), ai=dict(ai.DEFAULTS, **fields)))

    def settle(self, *jobs):
        self.gate.set()
        for job in jobs:
            self.assertTrue(job["done"].wait(5))
            self.assertTrue(job["told"].wait(5))       # 小猫这边也交代完了：说过了，或者收掉了“思考中”

    def test_the_same_signal_is_written_once_and_the_pill_waits_for_the_next_stock(self):
        """同一条信号盘中提醒过、收盘又确认：“因为”里只写一遍。一批提醒同时来两只：“思考中”只挂一回。一件没成的时候
        另一只还在解读：“思考中”不收。等提醒气泡的等待在另一条线程里，不挡着问下一只。"""
        self.on()
        real, later = self.assistant.call, threading.Event()

        def call(url, key, model, messages, timeout):
            if "平安银行" in messages[1]["content"]:       # 排在后面那一只：先等着，前一件交代完了再问
                later.wait(5)
                return real(url, key, model, messages, timeout)
            raise ai.Failure("密钥不对（401）")

        self.assistant.call = call
        self.assistant.alerts([alert("event", rule="换手率·换手率过高"), dict(alert("event", rule="换手率·换手率过高"), stage="盘中"),
                               alert("ready", OTHER, "准备现金")])
        self.assertEqual(self.notes, [("thinking", "AI 正在解读 贵州茅台…")])
        self.settle(self.assistant.pending[(SYMBOL, "auto")])
        self.assertEqual(self.notes, [("thinking", "AI 正在解读 贵州茅台…")])        # 没成，可另一只还在解读：不收，也不重复挂
        self.assertEqual(self.records()[0]["trigger"], "指标提醒：换手率·换手率过高")
        later.set()
        self.settle(self.assistant.pending[(OTHER, "auto")])
        self.assertEqual(self.notes[-2:], [("quiet",), ("say", ["AI 解读 平安银行：", "MACD 在零轴下方，短线偏弱。", "量能平和。", narrative.RISK],
                                                       ai.SAY_SECONDS)])
        self.assertEqual([r["error"] for r in self.records()], ["", "密钥不对（401）"])

    def test_a_broken_cat_action_does_not_lose_the_reading(self):
        """小猫那边的动作出错（界面刚关掉之类）：解读照问、照存，两条线程都还在，出错记一条日志。"""
        self.on()
        broken = lambda *a: (_ for _ in ()).throw(RuntimeError("界面没了"))  # noqa: E731
        self.assistant.hooks.update(thinking=broken, forget=broken, say=broken)
        job = self.assistant.enqueue(SYMBOL, "volume", "点了")
        self.settle(job)
        self.assertEqual((self.records()[0]["text"], self.assistant.used()), ("MACD 在零轴下方，短线偏弱。量能平和。", 1))
        self.assertTrue(any("出错" in line for line in self.logs))
        self.assistant.hooks.update(thinking=lambda text: self.notes.append(("thinking", text)),
                                    say=lambda lines, seconds: self.notes.append(("say",)))
        job = self.assistant.enqueue(SYMBOL, "volume", "又点了")
        self.settle(job)
        self.assertEqual([n for n in self.notes if n[0] != "quiet"], [("thinking", "AI 正在解读 贵州茅台…"), ("say",)])

    def records(self):
        with self.assistant.lock:
            return [dict(r) for r in self.assistant._read()["results"]]

    def said(self):
        return [note for note in self.notes if note[0] == "say"]

    def test_off_by_default_and_the_key_stays_home(self):
        self.assertEqual((self.assistant.settings(), self.assistant.view()["used"]), (ai.DEFAULTS, 0))
        self.assistant.alerts([alert("buy")])
        self.assertEqual((self.assistant.pending, self.calls, self.notes), ({}, [], []))
        with self.assertRaises(ValueError) as caught:
            self.assistant.enqueue(SYMBOL, "volume", "点了")
        self.assertIn("开关", str(caught.exception))
        self.on(key="")
        with self.assertRaises(ValueError) as caught:
            self.assistant.enqueue(SYMBOL, "volume", "点了")
        self.assertIn("还没配好", str(caught.exception))
        self.on()
        view = self.assistant.view()
        self.assertEqual((view["on"], view["hasKey"], view["keyTail"], view["ready"]), (True, True, "6789", True))
        self.assertNotIn("sk-test", json.dumps(view, ensure_ascii=False))            # 页面拿到的视图里没有密钥

    def test_an_alert_makes_the_cat_think_then_speak(self):
        """来了提醒：马上挂“思考中”，问大模型，等气泡说完（quiet），说一段（末尾是风险提示），结果存档；大跌不算。"""
        self.on()
        self.assistant.alerts([alert("buy"), alert("drop"), alert("event", rule="量比·放量")])
        self.assertEqual((self.assistant.view()["pending"], self.assistant.used()), ([SYMBOL], 1))
        job = self.assistant.pending[(SYMBOL, "auto")]
        self.assertEqual(self.notes, [("thinking", "AI 正在解读 贵州茅台…")])
        self.settle(job)
        self.assertEqual(self.notes[1:], [("quiet",), ("say", ["AI 解读 贵州茅台：", "MACD 在零轴下方，短线偏弱。", "量能平和。", narrative.RISK],
                                                       ai.SAY_SECONDS)])
        url, key, model, user = self.calls[0]
        self.assertEqual((url, key, model), (ai.DEFAULTS["url"], "sk-test-6789", ai.DEFAULTS["model"]))
        self.assertIn("此刻出的信号 / 提醒：\n- 建议买入：放量突破\n- 指标提醒：量比·放量", user)
        (record,) = self.records()
        self.assertEqual((record["symbol"], record["kind"], record["trigger"], record["spoken"], record["error"]),
                         (SYMBOL, "auto", "建议买入：放量突破、指标提醒：量比·放量", True, ""))
        self.assertEqual((self.assistant.used(), self.assistant.view()["pending"]), (1, []))
        self.assertTrue(self.assistant.badge([SYMBOL])[SYMBOL]["unread"])             # 有没看过的解读
        self.assertEqual([r["kind"] for r in self.assistant.results(SYMBOL)["items"]], ["auto"])
        self.assertFalse(self.assistant.badge([SYMBOL])[SYMBOL]["unread"])            # 取过就算看过了
        with open(os.path.join(self.rig.tmp, "ai.json"), encoding="utf-8") as f:
            self.assertNotIn("sk-test", f.read())                                      # 密钥不在解读记录里

    def test_each_stock_is_asked_once_and_the_newest_job_wins(self):
        self.on()
        self.assistant.alerts([alert("buy"), alert("ready", OTHER, "准备现金")])
        first = self.assistant.enqueue(SYMBOL, "volume", "点了「AI 结合量价解读」")
        self.assertEqual(sorted(self.assistant.pending), [(SYMBOL, "auto"), (SYMBOL, "volume"), (OTHER, "auto")])
        self.assertEqual(self.assistant.used(), 3)
        self.assistant.enqueue(SYMBOL, "volume", "又点了一回")
        self.assertEqual(self.assistant.used(), 3)                                   # 被顶掉的那一件：那一笔退回去了
        self.settle(*list(self.assistant.pending.values()))
        self.assertFalse(first["done"].is_set())                                      # 没有为它白问一回
        self.assertEqual(len(self.calls), 3)                                          # 两只各一回，同一只同一种只算最新的一件
        self.assertEqual((self.records()[0]["trigger"], self.assistant.used()), ("又点了一回", 3))
        self.assertEqual(sorted(r["symbol"] for r in self.records()), sorted([OTHER, SYMBOL, SYMBOL]))

    def test_the_cat_speaks_at_most_three_times_in_ten_minutes(self):
        self.on()
        for n in range(5):
            self.settle(self.assistant.enqueue(SYMBOL, "volume", "点了 %d" % n))
        self.assertEqual((len(self.said()), sum(r["spoken"] for r in self.records()), len(self.records())), (ai.SAY_MAX, ai.SAY_MAX, 5))
        self.assertEqual(len(self.calls), 5)                                          # 页面上照样都有：只是小猫不多说了
        self.assertEqual(self.notes.count(("forget",)), 2)
        self.assistant.spoken_at = [t - ai.WINDOW for t in self.assistant.spoken_at]   # 过了十分钟
        self.settle(self.assistant.enqueue(SYMBOL, "volume", "过了十分钟"))
        self.assertEqual(len(self.said()), ai.SAY_MAX + 1)

    def test_a_failure_is_recorded_and_the_thread_survives(self):
        self.on()
        real = self.assistant.call
        self.assistant.call = lambda *a, **kw: (_ for _ in ()).throw(ai.Failure("密钥不对（401）"))
        job = self.assistant.enqueue(SYMBOL, "volume", "点了")
        self.settle(job)
        (record,) = self.records()
        self.assertEqual((record["text"], record["error"], record["spoken"]), ("", "密钥不对（401）", False))
        self.assertEqual((self.assistant.last_error, self.notes[-1], self.assistant.used()), ("密钥不对（401）", ("forget",), 1))
        self.assistant.call = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("K 线取不到"))
        job = self.assistant.enqueue(SYMBOL, "volume", "又点了")
        self.settle(job)
        self.assertIn("准备数据的时候出错", self.records()[0]["error"])
        self.assertTrue(any("没成" in line for line in self.logs))
        self.assistant.call = real
        job = self.assistant.enqueue(SYMBOL, "volume", "再点")
        self.settle(job)
        self.assertEqual(self.records()[0]["text"], "MACD 在零轴下方，短线偏弱。量能平和。")     # 线程还在

    def test_the_daily_limit_counts_down_and_resets_tomorrow(self):
        self.on()
        with mock.patch.object(ai, "LIMIT", 2):
            first = self.assistant.enqueue(SYMBOL, "volume", "一")
            second = self.assistant.enqueue(OTHER, "volume", "二")
            with self.assertRaises(ValueError) as caught:
                self.assistant.enqueue(SYMBOL, "auto", "三")
            self.assertIn("已经用了 2 次", str(caught.exception))
            self.settle(first, second)
            self.assertEqual((self.assistant.used(), len(self.calls)), (2, 2))
        with self.assistant.lock:
            self.assistant._data["day"] = "2000-01-01"                                 # 过了一天
        self.assertEqual((self.assistant.used(), self.records()), (0, []))

    def test_settings_follow_the_preset(self):
        view = self.assistant.save({"on": True, "preset": "kimi", "key": " sk-1 "})
        self.assertEqual((view["preset"], view["url"], view["model"], view["keyTail"]),
                         ("kimi", "https://api.moonshot.cn/v1", "moonshot-v1-8k", "sk-1"))
        self.assertEqual(self.rig.store.settings()["ai"]["key"], "sk-1")
        self.assistant.save({"preset": "custom", "model": "我的模型", "key": ""})      # 选了自定义：地址和模型自己填；空串不换掉密钥
        self.assertEqual((self.assistant.settings()["model"], self.assistant.settings()["key"]), ("我的模型", "sk-1"))
        self.assertEqual([p[0] for p in ai.PRESETS], ["zhipu", "deepseek", "qwen", "kimi", "doubao", "custom"])
        self.assertTrue(all(p[2].startswith("https://") for p in ai.PRESETS[:-1]))

    def test_test_button(self):
        with self.assertRaises(ValueError) as caught:
            self.assistant.test()
        self.assertIn("先填好", str(caught.exception))
        self.on()
        self.assistant.call = lambda url, key, model, messages, timeout: "收到"
        first = self.assistant.test()
        self.assertEqual((first["passed"], first["text"], self.assistant.used()), (True, "收到", 1))     # 「测一下」也算一次

    def test_the_three_feeds_gate_their_own_alerts(self):
        """「设置」页 AI 总开关下面的三个分开关：信号管规则信号、指标管指标提醒，各自关了各自的不解读。
        没说的那种不抛错、不打扰。"""
        view = self.assistant.view()
        self.assertEqual(view["feeds"], {"signal": True, "indicator": True, "holdings": True})     # 默认都开着
        view = self.assistant.save({"feeds": {"holdings": False}})
        self.assertEqual(view["feeds"], {"signal": True, "indicator": True, "holdings": False})    # 只换传来的那个
        self.assertEqual(self.rig.store.settings()["ai"]["feeds"]["holdings"], False)
        with self.assertRaises(ValueError) as caught:
            self.assistant.save({"feeds": {"nope": True}})
        self.assertIn("信号、指标、持仓", str(caught.exception))
        self.on()
        self.assistant.save({"feeds": {"signal": False, "indicator": False}})
        self.assistant.alerts([alert("buy"), alert("event", rule="量比·放量")])
        self.assertEqual((self.assistant.pending, self.calls, self.notes), ({}, [], []))           # 两种都关了：都不解读
        self.assistant.save({"feeds": {"indicator": True}})                                        # 信号还关着
        self.assistant.alerts([alert("buy"), alert("event", rule="量比·放量")])
        self.assertEqual(list(self.assistant.pending), [(SYMBOL, "auto")])                         # 只有指标的那种来了
        self.settle(self.assistant.pending.get((SYMBOL, "auto")) or list(self.assistant.pending.values())[0])
        self.assertIn("指标提醒：量比·放量", self.records()[0]["trigger"])

    def test_the_holdings_analysis(self):
        """持仓分析：发的是每只的股数、成本、现价、盈亏和指标读数（不带 K 线）；小猫说的头一句是「AI 解读 模拟持仓：」。
        收盘总结以后自动来的那个受「持仓」分开关管，点按钮的不受。空仓的时候没得分析，如实说一句。"""
        self.on()
        self.rig.mon.portfolio = portfolio.Portfolio(self.rig.store, self.rig.mon, log=lambda text: None)
        self.rig.mon.portfolio.entry(SYMBOL, 40.0, 100, "2026-12-10",
                                     quote=quotes.Quote(symbol=SYMBOL, name="贵州茅台", price=45.0, prev_close=44.0,
                                                        price_text="45.00", date="20261211", pct=2.27, time="15:00:00"),
                                     now=dt.datetime(2026, 12, 11, 15, 0))
        self.rig.mon.last_quotes[SYMBOL] = quotes.Quote(symbol=SYMBOL, name="贵州茅台", price=45.0, prev_close=44.0,
                                                        price_text="45.00", date="20261211", pct=2.27, time="15:00:00")
        job = self.assistant.holdings("收盘总结以后", auto=True)
        self.assertEqual(job["symbol"], ai.HOLDINGS)
        self.settle(job)
        (record,) = self.records()
        self.assertEqual((record["symbol"], record["kind"], record["name"], record["error"]), (ai.HOLDINGS, "holdings", "模拟持仓", ""))
        self.assertIn("持仓 贵州茅台（sh600519）：100 股，其中可卖 100 股；成本 40.00，现价 45.00", self.calls[0][3])
        self.assertIn("累计盈亏", self.calls[0][3])
        self.assertNotIn("最近几根 K 线", self.calls[0][3])                                        # 持仓分析不带 K 线
        self.assertEqual(self.said()[-1][1][0], "AI 解读 模拟持仓：")                              # 小猫说的头一句
        self.assertEqual(self.assistant.results(ai.HOLDINGS)["items"][0]["kind"], "holdings")     # 板块上看的也是它
        self.assistant.save({"feeds": {"holdings": False}})
        self.assertIsNone(self.assistant.holdings("收盘总结以后", auto=True))                      # 分开关关了：自动的不来
        self.settle(self.assistant.holdings("点了「AI 持仓分析」"))                                 # 点了按钮的不受管
        self.rig.mon.portfolio.reset(100000.0)
        job = self.assistant.holdings("点了「AI 持仓分析」")
        self.settle(job)
        self.assertIn("空仓", self.records()[0]["error"])                                          # 空仓：没得分析，如实说一句


if __name__ == "__main__":
    unittest.main()
