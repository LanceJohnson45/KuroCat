"""KuroCat 菜单里「股票」页签用的本机网页服务：来源校验、每个接口、出错时的回答。
用的是临时数据目录和编的 K 线，不联网，不碰 data/。"""
import configparser
import datetime as dt
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

import numpy as np

import ai
import indicators
import portfolio
import cat_protocol as kurocat
import periods
import quotes
import rules
import sources
import webui
from bars import MinuteChart
from formula_lang import Bars
from monitor import Monitor
from store import Store, seed_library

ORIGIN = webui.ORIGINS[0]          # KuroCat 菜单页面的来源
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # 本机地址不走系统代理
N = 60


def resolve(text):
    """不联网的代码查询。"""
    if text == "boom":
        raise OSError("断网了")
    return {"600519": [("sh600519", "贵州茅台")],
            "000001": [("sz000001", "平安银行"), ("sh000001", "上证指数")]}.get(text, [])


def bars():
    dates = [(dt.date(2026, 7, 1) + dt.timedelta(days=i)).isoformat() for i in range(N)]
    close = np.arange(1, N + 1, dtype=float)                # 一路上涨
    volume = np.full(N, 100.0)
    volume[-1] = 500.0                                      # 最后一根放量：这一天"倍量"成立
    return Bars(dates, close, close + 1, close - 1, close, volume)


BARS = bars()
LAST = BARS.date[-1]


class FakeMonitor:
    """和 Monitor 同名的几个方法。K 线是编的，不联网。"""

    def __init__(self, store, on=True):
        self.store, self.library, self.on = store, store.library(), on
        self.last_quotes, self.last_signals, self.classes = {}, {}, {}
        self.market = {"ma5": True}
        self.web_focus_until, self.evaluated, self.touched = 0.0, [], 0
        self.fetched, self.live = [], False       # 为哪些新加的自选取过数；现在算不算在盯盘
        self._ev = None                     # 和真的 Monitor 一样：短时间内反复要，给的是同一个计算器
        self.cfg = configparser.ConfigParser()
        self.lock, self._ctx, self._seen = threading.RLock(), {}, {}
        self._market_at, self._days_at, self._once, self._mode_pending = 0.0, 0.0, False, False

    def is_on(self):
        return self.on

    def touch(self):
        self.touched += 1
        self._load_sources()                # 和真引擎一样：改过设置，数据源名单重新交给轮动

    def log(self, text):
        pass

    _load_sources = Monitor._load_sources

    # 「提醒」「设置」两页里几项设置的读法、存法，直接用真引擎的：它们只看 store 和 config
    _step = Monitor._step
    check_seconds = Monitor.check_seconds
    repeat_days = Monitor.repeat_days
    closed_chat_minutes = Monitor.closed_chat_minutes
    alert_indicators = Monitor.alert_indicators
    signal_mode = Monitor.signal_mode
    set_mode = Monitor.set_mode
    schedule = Monitor.schedule
    set_schedule = Monitor.set_schedule
    turnover_alert, set_turnover_alert, _library = Monitor.turnover_alert, Monitor.set_turnover_alert, Monitor._library
    explain_on = Monitor.explain_on

    def fetch_new(self, symbols):
        self.fetched.append(list(symbols))   # 真引擎在这儿为新来的联网取一回；测试里只记下来

    def watching(self, now=None):
        return self.live

    def data_time(self):
        return "15:10"

    def next_fetch(self, now=None):
        return "明天 09:20 盘前提醒"

    def status_text(self, now=None):
        return "%d 只自选 · 上次检查 10:00:00" % len(self.store.watchlist()) if self.on else "监控已关闭"

    def context(self, symbol, now=None, period="day"):
        library = self.store.library()
        if self._ev is None or self._ev.library is not library:
            self._ev = indicators.Evaluator(library, BARS)
        rows = [quotes.Bar(d, o, h, l, c, v) for d, o, h, l, c, v in zip(BARS.date, BARS.open, BARS.high, BARS.low, BARS.close, BARS.volume)]
        return rows, self._ev             # 和真的 Monitor 一样：K 线的行，和在它上面的计算器

    def trial_rule(self, rule, symbol, count=8, now=None):
        ev = self.context(symbol)[1]
        dates = rules.recent_dates(rule, ev, count)
        return {"title": "试算「%s」" % (rule.get("name") or "这条规则"), "describe": rules.describe(rule),
                "dates": [date for date, _ in dates], "latest": bool(dates and dates[-1][1] == len(ev.bars.date) - 1),
                "lines": ["规则：" + rules.describe(rule), "最近成立的日子：" + "  ".join(date for date, _ in dates)]}

    def trial_indicator(self, name, symbol, now=None):
        ev = self.context(symbol)[1]
        return {"title": "试算「%s」" % name, "groups": [
            {"scope": "", "outputs": [{"name": out, "value": value} for out, value in indicators.latest_outputs(ev, name)],
             "signals": indicators.signal_dates(ev, name)}]}

    def evaluate(self, now=None, live=None, announce=True):
        self.evaluated.append(announce)
        for w in self.store.watchlist():
            ev = self.context(w["symbol"])[1]
            for rule in self.store.rules() or []:
                rules.hits(rule, ev)


class WebUITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_webui_")
        self.store = Store(self.tmp)
        self.store.add_symbols([("sh600519", "贵州茅台"), ("sz000001", "平安银行")])
        self.store.save_rules([dict(r) for r in rules.DEFAULT_RULES])
        self.old_resolve, self.logs, self.seen, self.auto = webui.resolve, [], [], False
        webui.resolve = resolve
        sources.configure(None)                # 数据源名单是模块里的一份：每个测试都从默认名单起步
        self.monitor = FakeMonitor(self.store)
        self.ui = webui.WebUI(self.store, self.monitor, log=self.logs.append, port=0, autostart=lambda: self.auto)
        self.ui.changed.connect(lambda: self.seen.append("changed"))
        self.ui.toggle_monitor.connect(lambda on: self.seen.append(("monitor", on)))
        self.ui.faces_changed.connect(lambda: self.seen.append("faces"))
        self.ui.face.connect(lambda action: self.seen.append(("face", action)))
        self.ui.autostart.connect(lambda on: self.seen.append(("autostart", on)))
        self.ui.quit_app.connect(lambda: self.seen.append("quit"))
        self.assertTrue(self.ui.start())
        self.port = self.ui.server.server_address[1]

    def tearDown(self):
        if getattr(self, "ai", None):
            self.ai.stop()
        self.ui.stop()
        webui.resolve = self.old_resolve
        sources.configure(None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, method, path, body=None, origin=ORIGIN, **headers):
        """发一个请求，返回 (状态码, 应答的 JSON 或者文字)。origin=None 表示不带 Origin。"""
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), method=method,
                                     data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={k: v for k, v in {"Origin": origin, **headers}.items() if v is not None})
        try:
            with OPENER.open(req, timeout=5) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))
        try:
            return r.status, json.loads(raw.decode("utf-8"))
        except ValueError:
            return r.status, raw.decode("utf-8")

    def get(self, path, **kw):
        code, data = self.call("GET", path, **kw)
        return data if code == 200 else (_ for _ in ()).throw(AssertionError("%s → %s %s" % (path, code, data)))

    def post(self, path, body=None, **kw):
        return self.call("POST", path, body, **kw)

    def ok(self, path, body=None):
        code, data = self.post(path, body)
        self.assertEqual(code, 200, data)
        self.assertTrue(data["ok"], data)
        return data

    # ---------- 页面文件和健康检查 ----------
    def test_health_and_page_files(self):
        self.assertEqual(self.get("/health", origin=None), {"ok": True, "name": "ths-signal-webui", "version": 2})
        code, script = self.call("GET", "/stocks.js", origin=None)      # 脚本标签取文件时不带 Origin
        self.assertEqual(code, 200)
        self.assertIn("__thsStocks", script)
        self.assertEqual(self.call("GET", "/stocks.css", origin=ORIGIN)[0], 200)
        self.assertEqual(self.call("GET", "/api/nothing")[0], 404)

    def test_foreign_requests_are_refused(self):
        """/api/… 只答应 KuroCat 菜单页面；Host 必须是本机的这个端口（防 DNS 重绑定）。"""
        # 同源无 Origin 的只读 GET 放行（macOS 股票面板的 WKWebView fetch 就是这种请求）；写操作仍必须带 Origin
        self.assertEqual(self.call("GET", "/api/state", origin=None)[0], 200)
        self.assertEqual(self.call("GET", "/api/state", origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/api/state", Host="evil.example:%d" % self.port)[0], 403)
        self.assertEqual(self.call("POST", "/api/monitor", {"on": False}, origin=None)[0], 403)
        self.assertEqual(self.call("POST", "/api/monitor", {"on": False}, origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/watchlist/add", {"items": [["sz300750", "宁德时代"]]},
                                   origin="https://evil.example")[0], 403)
        self.assertEqual(len(self.store.watchlist()), 2)              # 什么都没被改到
        self.assertEqual(self.seen, [])
        self.assertEqual(self.call("OPTIONS", "/api/state", origin="https://evil.example")[0], 403)
        # 页面文件：带了来源就得是认得的那几个
        self.assertEqual(self.call("GET", "/stocks.js", origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/stocks.js", **{"Sec-Fetch-Site": "same-origin"})[0], 200)
        self.assertEqual(self.call("GET", "/stocks.js", **{"Sec-Fetch-Site": "cross-site"})[0], 200)

    def test_preflight(self):
        code = self.call("OPTIONS", "/api/state")[0]
        self.assertEqual(code, 204)

    def test_bad_bodies(self):
        req = urllib.request.Request("http://127.0.0.1:%d/api/monitor" % self.port, method="POST",
                                     data=b"{not json", headers={"Origin": ORIGIN})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            OPENER.open(req, timeout=5)
        self.assertEqual(caught.exception.code, 400)
        code, data = self.call("POST", "/api/monitor", ["not", "a", "dict"])
        self.assertEqual((code, data["ok"]), (400, False))
        self.assertEqual(self.call("POST", "/api/monitor", {"on": True}, **{"Content-Length": str(webui.MAX_BODY + 1)})[0], 413)

    # ---------- 读 ----------
    def test_state_and_quotes(self):
        self.monitor.last_quotes["sh600519"] = quotes.Quote(symbol="sh600519", name="贵州茅台", price=1518.1, prev_close=1502.0,
                                                            pct=1.07, time="11:20:52", price_text="1518.10")
        self.monitor.classes["sh600519"] = {"side": "buy", "reason": "买入股票 今天", "states": ["放倍量"]}
        self.monitor.last_signals["sh600519"] = "买入股票 11-24"
        state = self.get("/api/state")
        self.assertEqual(sorted(state), sorted([
            "ok", "monitoring", "status", "market", "watchlist", "quotes", "labels", "order", "sides", "colors", "nameMax",
            "library", "enabled", "daysMax", "validMax", "rules", "rulesOn", "remind", "autostart", "mode", "modes", "disclaimer",
            "unit", "validWords", "sources", "kinds", "builtins", "need", "schedule", "watching", "dataTime", "nextFetch",
            "explain", "ai", "pf"]))
        self.assertIsNone(state["pf"])                                   # 这个服务没带模拟持仓（演示模式就这样）：自选页不画那个板块
        self.assertIsNone(state["remind"]["holdings"])
        self.assertEqual(state["rulesOn"], len(rules.DEFAULT_RULES))      # 启用了几条规则：都启用着
        self.assertTrue(state["monitoring"])
        self.assertEqual([w["symbol"] for w in state["watchlist"]], ["sh600519", "sz000001"])
        first, second = state["quotes"]
        self.assertEqual(first["quote"]["priceText"], "1518.10")
        self.assertEqual(first["quote"]["pctText"], "+1.07%")
        self.assertEqual(first["quote"]["changeText"], "+16.10")
        self.assertEqual((first["side"], first["signal"], first["reason"]), ("buy", "买入股票 11-24", "买入股票 今天"))
        self.assertIsNone(second["quote"])                             # 还没取到报价
        self.assertEqual(state["labels"]["buy"], "建议买入")
        self.assertEqual((state["daysMax"], state["validMax"]), (120, 120))
        self.assertEqual([x["name"] for x in state["library"]], indicators.builtin_names() + [])   # 只直接建了库、没补过种子
        # 「总信号」：默认做短线；六个选项；有效期的说法是日线的
        self.assertEqual(state["mode"], "short")
        self.assertEqual([m[0] for m in state["modes"]], ["short", "mid", "long", "short+mid", "long+short", "mid+long"])
        self.assertEqual(state["modes"][1][1:], ["做中长线", periods.MODES[1][3]])
        self.assertEqual(state["disclaimer"], "技术分析不代表未来收益，股市有风险，入市需谨慎。本工具的内容不构成投资建议。")
        self.assertEqual((state["unit"], state["validWords"]), ("日", {"row": "个交易日内都算", "lead": "规则成立后",
                                                                      "count": "个交易日", "only": "规则成立的那天"}))
        self.assertEqual(state["sides"], [{"id": "buy", "label": "建议买入", "color": "#ff6c6c", "valid": 3, "builtin": True},
                                          {"id": "ready", "label": "准备入场", "color": "#fbbf24", "valid": 5, "builtin": True},
                                          {"id": "reduce", "label": "建议减仓", "color": "#4ade80", "valid": 3, "builtin": True}])
        self.assertEqual((len(state["colors"]), state["nameMax"]), (10, 8))
        self.assertEqual(first["color"], "#ff6c6c")                    # 行情里归到哪一档：名字和颜色跟着方向走
        self.assertEqual((first["code"], first["label"], first["pinned"]), ("600519", "建议买入", False))
        self.assertEqual(sorted(first), sorted(["symbol", "code", "name", "quote", "signal", "side", "label", "color", "pinned",
                                                "reason", "states"]))
        self.assertEqual(sorted(second), sorted(first))
        self.assertEqual((second["label"], second["color"], second["quote"]), (None, None, None))     # 还没取到报价、没归过档
        self.assertEqual((first["quote"]["price"], first["quote"]["prev"]), (1518.1, 1502.0))
        self.assertNotIn(indicators.DP_SEED["name"], indicators.builtin_names())                  # 不再是内置的
        seed_library(self.store)                   # 启动时补进“自己添加的”（这儿直接建的库没跑 first_run，补一回看看）
        lib = {x["name"]: x for x in self.get("/api/state")["library"]}
        self.assertEqual((lib["大盘资金进场"]["builtin"], lib["大盘资金进场"]["mine"]), (False, True))
        self.assertTrue(all(lib[n]["builtin"] for n in indicators.builtin_names()))
        self.assertEqual(state["enabled"], list(indicators.DEFAULT_SHOWN))
        self.assertEqual(len(state["rules"]), len(rules.DEFAULT_RULES))
        self.assertTrue(state["rules"][1]["describe"].startswith("同时满足："))
        self.assertEqual((state["rules"][1]["sideLabel"], state["rules"][1]["valid"], state["rules"][1]["effect"]),
                         ("建议买入", 3, "成立后 3 个交易日内都算「建议买入」"))
        self.assertEqual((state["rules"][4]["sideLabel"], state["rules"][4]["effect"]), ("准备入场", "只在成立的那天算「准备入场」"))
        self.assertEqual((state["rules"][5]["describe"], state["rules"][5]["effect"]),
                         ("今天的收盘价从下方越过了 5 日均线", "只在成立的那天算「准备入场」"))

        code, light = self.call("GET", "/api/quotes")                 # 页面每隔几秒来取的：只变的东西，外加“数据更新到”几点
        self.assertEqual((code, sorted(light)), (200, sorted(["ok", "quotes", "market", "status", "monitoring",
                                                             "watching", "dataTime", "nextFetch", "rulesOn", "aiBadges", "pf"])))
        self.assertIsNone(light["pf"])
        self.assertEqual(light["quotes"][0]["quote"]["time"], "11:20:52")
        self.assertEqual((light["watching"], light["dataTime"], light["nextFetch"]), (False, "15:10", "明天 09:20 盘前提醒"))
        self.assertEqual(light["rulesOn"], len(rules.DEFAULT_RULES))               # 规则在别处改了：行情卡片上“为什么”跟着变

    def test_history(self):
        """行情卡片下面的“信号历史”：只给这一只的、提醒过的；四个时段按提醒的那一刻筛；一页 10 条，能往前翻。"""
        today = dt.date.today()
        stamp = lambda ago, clock="10:00:00": (today - dt.timedelta(days=ago)).isoformat() + " " + clock     # noqa: E731

        def rec(symbol, when, rule, **extra):
            return dict({"symbol": symbol, "name": "贵州茅台" if symbol == "sh600519" else "平安银行", "rule": rule, "side": "event",
                         "date": when[:10], "stage": "收盘", "time": when}, **extra)

        mine = [rec("sh600519", stamp(0), "量能·倍量"), rec("sh600519", stamp(0, "09:40:00"), "KDJ·金叉", side="watch"),
                rec("sh600519", stamp(1), "MACD·死叉", scope="周线", stage="盘中")]
        mine += [rec("sh600519", stamp(ago), "规则%d" % ago, side="buy") for ago in (2, 3, 4, 5, 8, 12, 20, 40, 400)]
        other = rec("sz000001", stamp(0), "均线·金叉")
        with open(os.path.join(self.tmp, "alerts.json"), "w", encoding="utf-8") as f:      # 新的在前
            json.dump({"sent": [], "last": {}, "history": mine[:3] + [other] + mine[3:]}, f)

        def get(query):
            return self.get("/api/history?" + query)

        def kept(bound):
            return [r for r in mine if dt.date.fromisoformat(r["time"][:10]) >= bound]

        first = get("symbol=sh600519&range=all")
        self.assertEqual((first["ok"], first["name"], first["total"], first["more"], len(first["items"])), (True, "贵州茅台", 12, True, 10))
        second = get("symbol=sh600519&range=all&page=1")
        self.assertEqual((second["total"], second["more"], [r["text"] for r in second["items"]]), (12, False, ["规则40", "规则400"]))
        rows = first["items"]
        self.assertEqual(rows[0], {"time": stamp(0)[5:16], "side": "event", "label": "指标信号", "color": None,
                                   "text": "量能·倍量", "pending": False})
        self.assertEqual(rows[1], {"time": stamp(0, "09:40:00")[5:16], "side": "ready", "label": "准备入场", "color": "#fbbf24",
                                   "text": "KDJ·金叉", "pending": False})   # 老记录里的 watch
        self.assertEqual(rows[2], {"time": stamp(1)[5:16], "side": "event", "label": "指标信号", "color": None,
                                   "text": "MACD·死叉（周线）", "pending": True})
        self.assertEqual(second["items"][-1], {"time": stamp(400)[:16], "side": "buy", "label": "建议买入", "color": "#ff6c6c",
                                               "text": "规则400", "pending": False})   # 不是今年的带着年份
        monday, month = today - dt.timedelta(days=today.weekday()), today.replace(day=1)
        for name, bound in (("today", today), ("week", monday), ("month", month)):
            data = get("symbol=sh600519&range=" + name)
            self.assertEqual((data["range"], data["total"], [r["text"] for r in data["items"]]),
                             (name, len(kept(bound)), [r["rule"] + ("（%s）" % r["scope"] if r.get("scope") else "") for r in kept(bound)]), name)
        self.assertEqual([r["text"] for r in get("symbol=sz000001")["items"]], ["均线·金叉"])      # 别的自选的不混进来
        self.assertEqual((get("symbol=sz000001")["name"], get("symbol=sz300750")["total"]), ("平安银行", 0))   # 不在自选库里的：名字就是代码
        for query in ("symbol=bad", "symbol=sh600519&range=nope", "symbol=sh600519&page=-1", "symbol=sh600519&page=x", "range=today"):
            self.assertEqual(get(query)["ok"], False, query)

    def test_history_tags_follow_renamed_and_custom_directions(self):
        """信号历史里的标签：方向改了名跟着改，自己建的方向带着它的颜色；后来删掉的照“信号”说。"""
        record = {"symbol": "sh600519", "rule": "低吸的", "side": "c1", "stage": "收盘", "time": dt.date.today().isoformat() + " 10:00:00"}
        old = {"symbol": "sh600519", "rule": "老的", "side": "buy", "stage": "收盘", "time": dt.date.today().isoformat() + " 09:40:00"}
        with open(os.path.join(self.tmp, "alerts.json"), "w", encoding="utf-8") as f:
            json.dump({"sent": [], "last": {}, "history": [record, old]}, f)
        self.ok("/api/sides/save", {"side": {"id": "buy", "name": "做多", "color": "#fb923c"}})
        self.ok("/api/sides/save", {"side": {"name": "回调低吸", "color": "#60a5fa"}})
        rows = self.get("/api/history?symbol=sh600519")["items"]
        self.assertEqual([(r["side"], r["label"], r["color"]) for r in rows], [("c1", "回调低吸", "#60a5fa"), ("buy", "做多", "#fb923c")])
        self.store.save_rules([])                                                  # 这条规则删了，方向也就没人用了
        self.ok("/api/sides/delete", {"id": "c1"})
        rows = self.get("/api/history?symbol=sh600519")["items"]
        self.assertEqual([(r["side"], r["label"], r["color"]) for r in rows], [("c1", "信号", None), ("buy", "做多", "#fb923c")])

    # ---------- 方向：自己建的、改过名和颜色的 ----------
    def test_sides_can_be_added_renamed_and_deleted(self):
        """「新方向」存进 settings.json 的 sides；内置的能改名换色不能删；还有规则在用的不能删；表情联动认自己建的。"""
        data = self.ok("/api/sides/save", {"side": {"name": "回调低吸", "color": "#60a5fa"}})
        self.assertEqual(data["sides"][-1], {"id": "c1", "label": "回调低吸", "color": "#60a5fa", "valid": 3, "builtin": False})
        self.assertEqual(self.store.settings()["sides"][-1]["name"], "回调低吸")
        data = self.ok("/api/sides/save", {"side": {"id": "buy", "name": "做多", "color": "#fb923c"}})
        self.assertEqual(data["sides"][0], {"id": "buy", "label": "做多", "color": "#fb923c", "valid": 3, "builtin": True})
        state = self.get("/api/state")
        self.assertEqual(state["labels"], {"buy": "做多", "ready": "准备入场", "reduce": "建议减仓", "c1": "回调低吸", "watch": "先观望"})
        self.assertEqual(state["order"], ["buy", "ready", "reduce", "c1", "watch"])
        self.assertEqual((state["rules"][1]["sideLabel"], state["rules"][1]["sideColor"]), ("做多", "#fb923c"))
        self.assertEqual(state["rules"][1]["effect"], "成立后 3 个交易日内都算「做多」")
        self.assertEqual(state["remind"]["alertKinds"][-1], ["c1", "「回调低吸」信号"])
        self.assertEqual(state["remind"]["restKinds"][0], ["state_buy", "有自选做多"])
        self.assertEqual(state["remind"]["faces"].get("c1"), None)                 # 没给它选表情：这一档还没有
        self.ok("/api/remind/face", {"kind": "c1", "action": "happy"})
        self.assertEqual(self.get("/api/state")["remind"]["faces"]["c1"], "happy")
        self.assertEqual(self.seen[-1], "faces")
        for bad, word in (({"name": "", "color": "#ff6c6c"}, "还没有名字"), ({"name": "一二三四五六七八九", "color": "#ff6c6c"}, "最多 8 个字"),
                          ({"name": "可以", "color": "#123456"}, "十个里挑"), ({"name": "做多", "color": "#ff6c6c"}, "已经有一个方向叫"),
                          ({"id": "c9", "name": "可以", "color": "#ff6c6c"}, "没有这个方向"), ("乱的", "请求格式不对")):
            code, data = self.post("/api/sides/save", {"side": bad})
            self.assertEqual((code, data["ok"]), (200, False), bad)
            self.assertIn(word, data["error"])
        code, data = self.post("/api/remind/face", {"kind": "c9", "action": "happy"})   # 没建过的方向：表情联动不收
        self.assertEqual((code, data["ok"]), (200, False))
        rule = {"name": "低吸的", "side": "c1", "expr": "CLOSE>OPEN", "conds": []}
        code, data = self.post("/api/rules/validate", {"rule": rule})                 # 规则可以指到自己建的方向上
        self.assertEqual((code, data["errors"]), (200, []))
        rule["side"] = "c2"
        code, data = self.post("/api/rules/validate", {"rule": rule})
        self.assertEqual(data["errors"], ["方向要选做多 / 准备入场 / 建议减仓 / 回调低吸"])
        self.ok("/api/rules/save", {"rule": dict(rule, side="c1"), "index": 0})
        self.store.save_rules(self.store.rules())                                    # 引擎那边也要知道规则变了
        code, data = self.post("/api/sides/delete", {"id": "c1"})
        self.assertEqual((code, data["ok"]), (200, False))
        self.assertEqual(data["error"], "还有规则在用它：低吸的。先把它们改到别的方向")
        code, data = self.post("/api/sides/delete", {"id": "buy"})
        self.assertIn("内置的三个方向不能删", data["error"])
        code, data = self.post("/api/sides/delete", {"id": "c9"})
        self.assertIn("没有这个方向", data["error"])
        self.ok("/api/rules/save", {"rule": dict(rule, side="buy"), "index": 0})
        data = self.ok("/api/sides/delete", {"id": "c1"})
        self.assertEqual([s["id"] for s in data["sides"]], ["buy", "ready", "reduce"])
        state = self.get("/api/state")
        self.assertNotIn("c1", state["remind"]["faces"])                             # 给它选过的表情跟着删
        self.assertNotIn("c1", (self.store.settings().get("expressions") or {}))
        self.assertNotIn("c1", [k for k, _ in state["remind"]["alertKinds"]])

    # ---------- 行情页的置顶、多股同列的分时线 ----------
    def test_pin_puts_a_stock_first_without_touching_the_cat(self):
        self.ok("/api/watchlist/pin", {"symbol": "sz000001", "on": True})
        self.assertEqual([q["symbol"] for q in self.get("/api/state")["quotes"]], ["sz000001", "sh600519"])
        self.assertEqual([q["pinned"] for q in self.get("/api/quotes")["quotes"]], [True, False])
        self.assertEqual([w["symbol"] for w in self.store.watchlist()], ["sh600519", "sz000001"])   # 自选库里的先后没动
        self.ok("/api/watchlist/pin", {"symbol": "sz000001", "on": False})
        self.assertEqual([q["symbol"] for q in self.get("/api/state")["quotes"]], ["sh600519", "sz000001"])
        self.assertNotIn("pin", self.store.watchlist()[1])
        code, data = self.post("/api/watchlist/pin", {"symbol": "sh999999"})
        self.assertEqual((code, data["ok"]), (200, False))
        self.assertIn("自选库里没有 sh999999", data["error"])
        self.assertEqual(self.seen, [])                                              # 置顶只是排先后变了：小猫不用重算、也不用说话

    def test_minutes_for_the_grid(self):
        """「多股同列」的分时线：一次问几只，不在自选库里的不要、重复的只算一回；取不到的记在 failed 里。
        盯盘时每回都问 quotes.get_minute（它一分钟里同一只只真取一回）；不盯盘时十分钟里只为一只取一回。"""
        chart = MinuteChart("sh600519", "2026-12-11", 1500.0, [(0, 1510.0, 1510.0), (1, 1512.5, float("nan"))])
        self.monitor.last_quotes["sh600519"] = quotes.Quote(symbol="sh600519", prev_close=1499.0)
        calls, old = [], quotes.get_minute

        def fake(symbol, now=None, max_age=quotes.MINUTE_FRESH, fetch=True, permit=False):
            calls.append((symbol, fetch, permit))
            return None if symbol == "sz000001" else chart
        quotes.get_minute = fake
        try:
            self.monitor.live = True
            data = self.get("/api/minutes?symbols=sh600519,sz000001,sh600519,sz300750")
            self.assertEqual(calls, [("sh600519", True, False), ("sz000001", True, False)])
            self.assertEqual(data, {"ok": True, "watching": True, "failed": ["sz000001"], "symbols": {"sh600519": {
                "name": "贵州茅台", "date": "2026-12-11", "prev": 1500.0, "points": [[0, 1510.0, 1510.0], [1, 1512.5, None]]}}})
            chart.prev_close = float("nan")
            self.assertEqual(self.get("/api/minutes?symbols=sh600519")["symbols"]["sh600519"]["prev"], 1499.0)   # 分时没给昨收：用报价的
            self.monitor.live = False
            calls.clear()
            self.get("/api/minutes?symbols=sh600519")
            self.get("/api/minutes?symbols=sh600519")
            self.get("/api/minutes?symbols=sh600519")
            self.assertEqual(calls, [("sh600519", True, True), ("sh600519", False, True), ("sh600519", False, True)])
            self.ui._minute_tried["sh600519"] -= quotes.MINUTE_RETRY + 1                # 十分钟过去了
            self.get("/api/minutes?symbols=sh600519")
            self.assertEqual(calls[-1], ("sh600519", True, True))
            self.assertEqual(self.get("/api/minutes?symbols=")["symbols"], {})
            for query in ("symbols=" + ",".join(["sh600519"] * (webui.MAX_MINUTES + 1)),):
                self.assertEqual(self.get("/api/minutes?" + query)["ok"], False)
        finally:
            quotes.get_minute = old

    def test_quotes_keep_the_page_alive_and_reclassify_only_when_off(self):
        self.assertLessEqual(self.monitor.web_focus_until, 0)
        self.call("GET", "/api/quotes")
        self.assertGreater(self.monitor.web_focus_until, 0)            # 监控关着也为它继续拉报价
        self.assertEqual(self.monitor.evaluated, [])                   # 监控开着：引擎自己会算，不重复
        self.monitor.on = False
        self.ui.focus(True)
        for _ in range(50):                                            # 在后台线程里算，等它一下
            if self.monitor.evaluated:
                break
            time.sleep(0.02)
        self.assertEqual(self.monitor.evaluated, [False])              # 只刷新分档，不提醒
        self.ui._reclassify(60)
        self.assertEqual(self.monitor.evaluated, [False])              # 刚算过，一分钟内不重复
        self.assertEqual(self.get("/api/quotes")["monitoring"], False)

    # ---------- 自选 ----------
    def test_watchlist_flow(self):
        found = self.ok("/api/watchlist/resolve", {"text": "600519, 000001 999999"})
        self.assertEqual(found["single"], [["sh600519", "贵州茅台"]])
        self.assertEqual(found["multi"], [{"token": "000001", "candidates": [["sz000001", "平安银行"], ["sh000001", "上证指数"]]}])
        self.assertEqual(found["missing"], ["999999"])
        self.ok("/api/watchlist/add", {"items": found["single"] + [["sz300750", "宁德时代"]]})
        self.assertEqual([w["symbol"] for w in self.store.watchlist()], ["sh600519", "sz000001", "sz300750"])
        self.assertEqual(self.monitor.fetched, [["sz300750"]])        # 新来的交给引擎，为它们取一回；已经在库里的不算
        self.ok("/api/watchlist/add", {"items": [["sz300750", "宁德时代"]]})       # 已经在库里的跳过，也不为它再取
        self.assertEqual(len(self.store.watchlist()), 3)
        self.assertEqual(self.monitor.fetched, [["sz300750"]])
        self.ok("/api/watchlist/remove", {"symbol": "sh600519"})
        self.assertEqual([w["symbol"] for w in self.store.watchlist()], ["sz000001", "sz300750"])
        self.assertEqual(self.seen, ["changed"] * 3)
        self.assertEqual(self.store.watchlist()[1]["name"], "宁德时代")

    def test_watchlist_errors(self):
        code, data = self.post("/api/watchlist/resolve", {"text": "600519 boom"})
        self.assertEqual((code, data["ok"]), (200, False))
        self.assertIn("查询 boom 的时候出错：断网了", data["error"])
        self.assertEqual(self.post("/api/watchlist/add", {"items": "600519"})[1]["ok"], False)
        self.assertEqual(len(self.store.watchlist()), 2)
        self.assertEqual(self.post("/api/watchlist/add", {"items": [["sh600519", "x", "y"]]})[1]["ok"], False)

    # ---------- 指标 ----------
    def test_indicators(self):
        self.ok("/api/indicators/enabled", {"names": ["量能", "MACD", "没有这个指标"]})
        self.assertEqual(self.store.settings()["indicators"], ["量能", "MACD"])
        self.ok("/api/indicators/save", {"name": "我的指标", "desc": "测试", "source": "买:CLOSE>OPEN,NODRAW;\n线:MA(CLOSE,3);"})
        self.assertIn("我的指标", self.store.user_indicators())
        mine = [x for x in self.get("/api/state")["library"] if x["name"] == "我的指标"][0]
        self.assertEqual((mine["mine"], mine["builtin"], mine["signals"], mine["desc"]), (True, False, ["买"], "测试"))
        self.ok("/api/indicators/save", {"name": "改名了", "desc": "", "source": "买:CLOSE>OPEN,NODRAW;", "old": "我的指标"})
        self.assertEqual(list(self.store.user_indicators()), ["改名了"])            # 改名 = 存新的、删旧的
        # 规则里引用着它也不要紧：这里只管指标；删掉之后规则校验会报错
        self.ok("/api/indicators/delete", {"name": "改名了"})
        self.assertEqual(self.store.user_indicators(), {})
        self.ok("/api/indicators/delete", {"name": "不存在"})                        # 删一个没有的：不算错
        self.ok("/api/indicators/delete", {"name": "MACD"})                          # 内置的删不掉
        self.assertIn("MACD", self.store.library())
        self.assertEqual(self.post("/api/indicators/enabled", {"names": "量能"})[1]["ok"], False)

    def test_indicator_errors(self):
        def error(body):
            code, data = self.post("/api/indicators/save", body)
            self.assertEqual((code, data["ok"]), (200, False))
            return data["error"]
        self.assertIn("起个名字", error({"name": "  ", "source": "A:CLOSE;"}))
        self.assertIn("已经有", error({"name": "MACD", "source": "A:CLOSE;"}))
        self.assertIn("FUNCS", error({"name": "坏公式", "source": "A:没有这个函数(CLOSE);"}))
        self.assertEqual(self.store.user_indicators(), {})
        self.assertEqual(self.post("/api/trial/indicator", {"name": "MACD", "symbol": "sh000001"})[1]["error"], "自选库里没有这只，先加进去。")
        self.assertIn("没有", self.post("/api/trial/indicator", {"name": "不存在的指标", "symbol": "sh600519"})[1]["error"])

    def test_trial_indicator(self):
        data = self.ok("/api/trial/indicator", {"name": "量能", "symbol": "sh600519"})
        self.assertEqual((data["kind"], data["title"], data["symbol"], data["name"]),
                         ("indicator", "试算「量能」", "sh600519", "贵州茅台"))
        group = data["groups"][0]                                      # 做短线只有一组，不带周期的标记
        self.assertEqual(group["scope"], "")
        self.assertIn(("五日均量", 180.0), [(o["name"], o["value"]) for o in group["outputs"]])
        self.assertIn("倍量：" + LAST, group["signals"])
        # 自己加的指标公式有问题：试算时把原因报出来
        self.store.save_user_indicator("坏的", "A:没有这个函数(CLOSE);", "")
        code, data = self.post("/api/trial/indicator", {"name": "坏的", "symbol": "sh600519"})
        self.assertEqual((code, data["ok"]), (200, False))

    # ---------- 规则 ----------
    def test_expr_and_validate(self):
        expr = self.ok("/api/expr", {"conds": [{"indicator": "量能", "signal": "倍量", "days": 5},
                                               {"indicator": "MACD", "signal": "金叉", "days": 1}], "combine": "any"})
        self.assertEqual(expr["expr"], 'EXIST("量能.倍量",5) OR "MACD.金叉"')
        self.assertEqual(self.ok("/api/expr", {"conds": [], "combine": "all"})["expr"], "")
        self.assertEqual(self.post("/api/expr", {"conds": "x"})[1]["ok"], False)

        good = {"name": "放量", "side": "buy", "expr": '"量能.倍量"', "combine": "all",
                "conds": [{"indicator": "量能", "signal": "倍量", "days": 1}]}
        self.assertEqual(self.ok("/api/rules/validate", {"rule": good})["errors"], [])
        data = self.ok("/api/rules/validate", {"rule": dict(good, name=" ", expr='"没有的指标.信号"')})
        self.assertEqual(data["errors"][0], "给规则起个名字")
        self.assertEqual(data["errors"][-1], "指标广场里没有「没有的指标」")
        self.assertEqual(self.post("/api/rules/validate", {"rule": None})[1]["ok"], False)

    def test_rules_save_toggle_delete(self):
        rule = {"name": "放量", "side": "buy", "expr": '"量能.倍量"', "combine": "all",
                "conds": [{"indicator": "量能", "signal": "倍量", "days": 1}]}
        self.ok("/api/rules/save", {"rule": rule, "index": -1})
        saved = self.store.rules()[-1]
        self.assertEqual(saved, dict(rule, enabled=True))
        self.ok("/api/rules/toggle", {"index": len(self.store.rules()) - 1, "on": False})
        self.assertEqual(self.store.rules()[-1], dict(rule, enabled=False))         # 只动了启不启用
        self.ok("/api/rules/save", {"rule": dict(rule, name="放量改"), "index": len(self.store.rules()) - 1})
        self.assertEqual(self.store.rules()[-1]["enabled"], False)                  # 改内容不动"启不启用"
        self.ok("/api/rules/save", {"rule": dict(rule, name="关着的"), "index": -1})
        self.ok("/api/rules/toggle", {"index": 0, "on": False})                     # 第一条停用
        first = self.store.rules()[0]
        self.assertFalse(first["enabled"])
        self.assertEqual({k: v for k, v in first.items() if k != "enabled"},
                         {k: v for k, v in rules.DEFAULT_RULES[0].items() if k != "enabled"})
        count = len(self.store.rules())
        self.ok("/api/rules/delete", {"index": count - 1})
        self.assertEqual(len(self.store.rules()), count - 1)
        self.assertEqual(self.store.rules()[0]["name"], rules.DEFAULT_RULES[0]["name"])
        self.assertEqual(self.post("/api/rules/delete", {"index": 99})[1]["ok"], True)   # 没有这一条：什么都不做
        self.assertEqual(self.post("/api/rules/toggle", {"index": 99, "on": True})[1]["ok"], False)

        code, data = self.post("/api/rules/save", {"rule": dict(rule, expr="CLOSE >"), "index": -1})
        self.assertEqual((code, data["ok"]), (200, False))
        self.assertIn("公式写错了", data["error"])
        self.assertEqual(len(self.store.rules()), count - 1)                         # 没存进去

    def test_rule_validity_and_direction(self):
        """方向就是行情里的档，有效天数跟着规则存；设得不对的存不进去。老文件里的叫法页面上看到的已经是新的。"""
        rule = {"name": "放量", "side": "ready", "valid": 7, "expr": '"量能.倍量"', "combine": "all", "conds": []}
        self.assertEqual(self.ok("/api/rules/validate", {"rule": rule})["errors"], [])
        self.ok("/api/rules/save", {"rule": rule, "index": -1})
        self.assertEqual(self.store.rules()[-1], dict(rule, enabled=True))
        shown = self.get("/api/state")["rules"][-1]
        self.assertEqual((shown["side"], shown["sideLabel"], shown["effect"]), ("ready", "准备入场", "成立后 7 个交易日内都算「准备入场」"))
        plain = dict(rule, valid=None)
        del plain["valid"]
        self.ok("/api/rules/save", {"rule": plain, "index": -1})                     # 没设天数：按这个方向的默认值算
        self.assertEqual(self.get("/api/state")["rules"][-1]["valid"], 5)
        self.ok("/api/rules/save", {"rule": dict(plain, side="watch", valid=2), "index": -1})   # 老代号
        self.assertEqual(self.get("/api/state")["rules"][-1]["side"], "ready")
        for bad, error in ((dict(rule, side="nope"), "方向要选建议买入 / 准备入场 / 建议减仓"),
                           (dict(rule, valid=-1), "有效天数要是 0 到 120 之间的整数"),
                           (dict(rule, valid=121), "有效天数要是 0 到 120 之间的整数"),
                           (dict(rule, valid="5"), "有效天数要是 0 到 120 之间的整数"),
                           (dict(rule, valid=True), "有效天数要是 0 到 120 之间的整数")):
            self.assertEqual(self.ok("/api/rules/validate", {"rule": bad})["errors"], [error], bad)
            code, data = self.post("/api/rules/save", {"rule": bad, "index": -1})
            self.assertEqual((code, data["ok"]), (200, False), bad)
        self.assertEqual(self.ok("/api/rules/validate", {"rule": dict(rule, valid=0)})["errors"], [])     # 0 是只在成立那天

    def test_trial_rule(self):
        rule = {"name": "放量", "side": "buy", "expr": '"量能.倍量"', "combine": "all",
                "conds": [{"indicator": "量能", "signal": "倍量", "days": 1}]}
        data = self.ok("/api/trial/rule", {"rule": rule, "symbol": "sz000001"})
        self.assertEqual(data["kind"], "rule")
        self.assertEqual(data["dates"], [LAST])
        self.assertTrue(data["latest"])
        self.assertEqual((data["describe"], data["name"]), ("同时满足：量能·倍量", "平安银行"))
        self.assertEqual(data["lines"][0], "规则：同时满足：量能·倍量")
        draft = self.ok("/api/trial/rule", {"rule": dict(rule, name=""), "symbol": "sz000001"})
        self.assertEqual(draft["title"], "试算「这条规则」")                          # 没起名字的草稿也能试
        never = self.ok("/api/trial/rule", {"rule": dict(rule, expr='"量能.缩量"'), "symbol": "sz000001"})
        self.assertEqual((never["dates"], never["latest"]), ([], False))
        self.assertIn("公式写错了", self.post("/api/trial/rule", {"rule": dict(rule, expr="CLOSE >"), "symbol": "sz000001"})[1]["error"])
        self.assertIn("先加进去", self.post("/api/trial/rule", {"rule": rule, "symbol": "sh000001"})[1]["error"])

    # ---------- 「总信号」 ----------
    def test_mode_switch_and_refresh(self):
        """「总信号」：换做法存进设置、让引擎马上重算一遍；不认识的做法不收。有效期的说法跟着做法变。"""
        data = self.ok("/api/mode", {"mode": "mid"})
        self.assertEqual((data["mode"], len(data["modes"])), ("mid", 6))
        self.assertEqual(self.store.settings()["mode"], "mid")
        self.assertTrue(self.monitor._once and self.monitor._mode_pending)      # 马上重算；那一遍只播报不逐条提醒
        state = self.get("/api/state")
        self.assertEqual((state["mode"], state["unit"], state["validWords"]["row"]), ("mid", "周", "根周 K 线内都算"))
        self.assertEqual(state["rules"][1]["effect"], "成立后 3 根周 K 线内（3 周）都算「建议买入」")
        self.assertEqual(state["rules"][4]["effect"], "只在成立的那根周 K 线算「准备入场」")
        self.ok("/api/mode", {"mode": "short+mid", "refresh": True})             # 点了刷新
        state = self.get("/api/state")
        self.assertEqual(state["validWords"], {"row": "天内都算", "lead": "日线和周线同一周都成立后",
                                               "count": "天", "only": "日线和周线同一周都成立的那一天"})
        self.assertEqual(state["rules"][0]["effect"], "日线和周线同一周都成立后 5 天内都算「准备入场」")
        self.assertEqual(state["rules"][4]["effect"], "只在日线和周线同一周都成立的那一天算「准备入场」")
        self.assertEqual(state["rules"][3]["describe"], "同时满足：量能·倍量（5 日内）、大盘资金进场·买入股票")   # 按细周期数
        code, data = self.post("/api/mode", {"mode": "nope"})
        self.assertEqual((code, data["ok"]), (200, False))
        self.assertIn("没有这种做法", data["error"])
        self.assertEqual(self.store.settings()["mode"], "short+mid")              # 没被改到
        self.assertEqual(self.post("/api/mode", ["mid"])[1]["ok"], False)
        self.monitor.on = False                                                   # 监控关着：引擎不自己重算，这儿替它算一遍
        self.ok("/api/mode", {"mode": "long"})
        for _ in range(50):
            if self.monitor.evaluated:
                break
            time.sleep(0.02)
        self.assertEqual(self.monitor.evaluated, [False])
        self.assertEqual(self.get("/api/state")["unit"], "月")

    def test_trial_while_the_monitor_is_evaluating(self):
        """试算和后台监控用的是同一个计算器（Monitor.context 里缓存的那一个）：两边同时算，不能互相说对方"循环引用"。"""
        seed_library(self.store)                     # 默认规则里引用了「大盘资金进场」：启动时它会在“自己添加的”里
        errors, stop = [], threading.Event()

        def background():
            while not stop.is_set():
                try:
                    self.monitor.evaluate(announce=False)
                except Exception as e:  # noqa: BLE001
                    errors.append("监控：" + repr(e))

        def trial():
            for _ in range(25):
                code, data = self.post("/api/trial/rule", {"rule": rules.DEFAULT_RULES[3], "symbol": "sh600519"})
                if code != 200 or not data["ok"]:
                    errors.append("试算：" + str(data))

        workers = [threading.Thread(target=background)] + [threading.Thread(target=trial) for _ in range(3)]
        for t in workers:
            t.start()
        for t in workers[1:]:
            t.join(60)
        stop.set()
        workers[0].join(60)
        self.assertEqual(errors, [])

    # ---------- 监控开关 ----------
    def test_monitor_switch(self):
        self.assertEqual(self.ok("/api/monitor", {"on": False})["monitoring"], False)
        self.assertEqual(self.seen, [("monitor", False)])          # 真正去改的是主线程里的 PetApp.set_monitoring
        self.ok("/api/monitor", {"on": 1})
        self.assertEqual(self.seen[-1], ("monitor", True))
        self.assertTrue(self.store.settings().get("monitoring", True))   # 接口自己不动设置

    def test_port_busy(self):
        other = webui.WebUI(self.store, self.monitor, log=self.logs.append, port=self.port)
        self.assertFalse(other.start())
        self.assertEqual(len(self.logs), 1)
        self.assertIn("被占用", self.logs[0])
        self.assertTrue(self.ui.start())                           # 已经起着：再叫也不重复起
        other.stop()                                               # 没起来过：stop 不出错

    # ---------- 「提醒」页 ----------
    def test_remind_defaults(self):
        remind = self.get("/api/state")["remind"]
        self.assertEqual([s for s, _ in remind["checkSteps"]], [15, 30, 60, 120, 300, 900, 1800, 3600])
        self.assertEqual([n for n, _ in remind["repeatSteps"]], [0, 1, 2, 3, 5, 10, 20])
        self.assertEqual((remind["check"], remind["repeat"], remind["chat"]), (15, 0, True))
        self.assertEqual(remind["checkSteps"][2], [60, "1 分钟"])
        self.assertEqual((remind["repeatSteps"][0][1], remind["repeatSteps"][-1][1]), ("每天都提醒", "隔 20 个交易日"))
        self.assertEqual((remind["closedChat"], remind["closedChatSteps"]), (30, [[1, "1 分钟"], [2, "2 分钟"], [5, "5 分钟"], [10, "10 分钟"],
                                                                                 [15, "15 分钟"], [30, "30 分钟"], [60, "60 分钟"]]))
        self.assertEqual((remind["faces"]["reduce"], remind["faces"]["ready"], remind["faces"]["state_down"],
                          remind["faces"]["state_calm"]), ("boop", "curious", "sleep", ""))
        self.assertEqual(remind["expressions"][0], ["", "不做表情"])
        self.assertEqual([k for k, _ in remind["restKinds"]], ["state_buy", "state_down", "state_calm"])
        self.assertEqual(remind["alertKinds"], [["buy", "建议买入信号"], ["ready", "准备入场信号"],
                                                ["reduce", "建议减仓信号"], ["drop", "当日大跌"], ["event", "指标事件"]])
        self.assertEqual(sorted(remind["faces"]), sorted(kurocat.FACES))
        self.assertEqual(remind["alertIndicators"], [])
        self.assertFalse(any(x["alert"] for x in self.get("/api/state")["library"]))
        self.assertFalse(self.get("/api/state")["autostart"])

    def test_sliders_and_chat_switch(self):
        data = self.ok("/api/remind", {"check": 300, "repeat": 5, "chat": False, "closedChat": 1})
        self.assertEqual((data["remind"]["check"], data["remind"]["repeat"], data["remind"]["chat"], data["remind"]["closedChat"]),
                         (300, 5, False, 1))
        self.assertEqual((self.monitor.check_seconds(), self.monitor.repeat_days(), self.monitor.closed_chat_minutes()), (300, 5, 1))   # 引擎马上按新的算
        self.assertEqual(self.monitor.touched, 1)
        self.assertEqual(self.seen, [])                           # 不用让小猫说"设置已更新"
        self.assertEqual(self.ok("/api/remind", {"chat": True})["remind"]["check"], 300)        # 只改传来的那一项
        self.assertEqual(self.store.settings()["closedChatMinutes"], 1)
        self.assertTrue(self.store.settings()["chat"])
        for bad in ({"check": 7}, {"repeat": "5"}, {"check": True}, {"closedChat": 3}, {"closedChat": "5"}, {"nothing": 1}):
            code, data = self.post("/api/remind", bad)
            self.assertEqual((code, data["ok"]), (200, False), bad)
        self.assertEqual((self.store.settings()["checkSeconds"], self.monitor.touched), (300, 2))

    def test_expressions(self):
        data = self.ok("/api/remind/face", {"kind": "reduce", "action": "angry"})
        self.assertEqual((data["remind"]["faces"]["reduce"], data["remind"]["faces"]["buy"]), ("angry", "happy"))
        self.assertEqual(self.seen, ["faces"])                    # 主线程让小猫马上换成平时该有的神情
        self.assertEqual(self.store.settings()["expressions"]["reduce"], "angry")
        for kind, action in (("nope", "happy"), ("reduce", "excited"), ("sell", "angry"), ("watch", "curious")):
            code, data = self.post("/api/remind/face", {"kind": kind, "action": action})
            self.assertEqual((code, data["ok"]), (200, False), (kind, action))
        self.assertEqual(self.store.settings()["expressions"]["reduce"], "angry")
        self.assertEqual(self.ok("/api/remind/try", {"action": "dizzy"}), {"ok": True})
        self.assertEqual(self.seen[-1], ("face", "dizzy"))
        self.assertEqual(self.post("/api/remind/try", {"action": "nope"})[1]["ok"], False)
        settings = self.store.settings()                          # 文件里存坏的：读的时候丢掉，不影响别的
        settings["expressions"] = {"reduce": "nope", "nope": "happy", "buy": "curious"}
        self.store.save_settings(settings)
        faces = self.get("/api/state")["remind"]["faces"]
        self.assertEqual((faces["reduce"], faces["buy"], "nope" in faces), ("boop", "curious", False))

    def test_old_expression_names_are_kept(self):
        """老版本的设置里建议减仓叫 sell、准备入场叫 watch：用户当时选的表情不能丢，之后一存就换成新的叫法。"""
        settings = self.store.settings()
        settings["expressions"] = {"buy": "happy", "sell": "chin", "watch": "think", "drop": "dizzy", "event": "curious",
                                   "state_buy": "happy", "state_down": "angry", "state_calm": ""}
        self.store.save_settings(settings)
        faces = self.get("/api/state")["remind"]["faces"]
        self.assertEqual((faces["reduce"], faces["ready"], faces["state_down"]), ("chin", "think", "angry"))
        self.assertEqual(self.seen, [])                           # 只是读：没动小猫
        data = self.ok("/api/remind/face", {"kind": "ready", "action": "happy"})
        self.assertEqual(data["remind"]["faces"]["ready"], "happy")
        self.assertEqual(self.store.settings()["expressions"],
                         dict(kurocat.FACES, reduce="chin", ready="happy", state_down="angry"))

    def test_alert_indicators(self):
        """「提醒」页只认「指标」页勾着的指标：那儿没勾的，这儿勾了也不收。公式有问题的不收，告诉页面为什么。"""
        self.ok("/api/indicators/save", {"name": "我的", "source": "买:CLOSE>OPEN,NODRAW;"})
        self.store.save_user_indicator("坏", "A:COST(10),NODRAW;")
        data = self.ok("/api/remind/indicators", {"names": ["KDJ", "我的", "KDJ", 3, "没有的"]})
        self.assertEqual(data["remind"]["alertIndicators"], ["KDJ"])                 # 「我的」在「指标」页还没勾：不收
        self.ok("/api/indicators/enabled", {"names": list(indicators.DEFAULT_SHOWN) + ["我的", "坏"]})
        data = self.ok("/api/remind/indicators", {"names": ["KDJ", "我的", "KDJ", 3, "没有的"]})
        self.assertEqual(data["remind"]["alertIndicators"], ["KDJ", "我的"])
        self.assertEqual(self.monitor.alert_indicators(), ["KDJ", "我的"])
        library = {x["name"]: x["alert"] for x in self.get("/api/state")["library"]}
        self.assertEqual((library["KDJ"], library["我的"], library["MACD"]), (True, True, False))
        code, data = self.post("/api/remind/indicators", {"names": ["坏"]})
        self.assertEqual((code, data["ok"]), (200, False))
        self.assertIn("公式有问题", data["error"])
        self.assertEqual(self.store.settings()["alertIndicators"], ["KDJ", "我的"])       # 出错时没动
        self.ok("/api/indicators/save", {"name": "新名", "source": "买:CLOSE>OPEN,NODRAW;", "old": "我的"})
        self.assertEqual(self.monitor.alert_indicators(), ["KDJ", "新名"])               # 改了名字，两页的勾选都跟着走
        self.assertIn("新名", self.store.settings()["indicators"])
        self.ok("/api/indicators/delete", {"name": "新名"})
        self.assertEqual(self.monitor.alert_indicators(), ["KDJ"])
        self.assertNotIn("新名", self.store.settings()["indicators"])
        self.assertEqual(self.ok("/api/remind/indicators", {"names": []})["remind"]["alertIndicators"], [])

    def test_unticking_on_the_indicator_page_clears_the_alert_tick(self):
        """「指标」页取消勾选一个指标：它在「提醒」页里的勾选跟着取消；以后再勾回来，默认也不提醒。"""
        self.ok("/api/indicators/save", {"name": "我的", "source": "买:CLOSE>OPEN,NODRAW;"})
        self.ok("/api/indicators/enabled", {"names": list(indicators.DEFAULT_SHOWN) + ["我的"]})
        self.ok("/api/remind/indicators", {"names": ["KDJ", "我的"]})
        self.ok("/api/indicators/enabled", {"names": list(indicators.DEFAULT_SHOWN)})     # 取消勾选「我的」
        self.assertEqual((self.monitor.alert_indicators(), self.store.settings()["alertIndicators"]), (["KDJ"], ["KDJ"]))
        self.ok("/api/indicators/enabled", {"names": list(indicators.DEFAULT_SHOWN) + ["我的"]})   # 又勾回来
        state = self.get("/api/state")
        self.assertEqual(state["remind"]["alertIndicators"], ["KDJ"])
        self.assertEqual({x["name"]: x["alert"] for x in state["library"] if x["name"] in ("KDJ", "我的")}, {"KDJ": True, "我的": False})
        self.ok("/api/indicators/enabled", {"names": list(indicators.DEFAULT_SHOWN) + ["我的"]})   # 没变化的保存不动「提醒」页的勾选
        self.ok("/api/remind/indicators", {"names": ["KDJ", "我的"]})
        self.ok("/api/indicators/enabled", {"names": list(indicators.DEFAULT_SHOWN) + ["我的"]})
        self.assertEqual(self.monitor.alert_indicators(), ["KDJ", "我的"])

    def test_an_old_tick_for_an_unticked_indicator_does_not_count(self):
        """换上这一版以前存得下的设置：「指标」页没勾换手率，「提醒」页勾了它。现在不算数——引擎不提醒，两页上也不勾着它。"""
        settings = self.store.settings()
        settings.update(indicators=["均线", "MACD"], alertIndicators=["MACD", "换手率"])
        self.store.save_settings(settings)
        state = self.get("/api/state")
        self.assertEqual((state["remind"]["alertIndicators"], self.monitor.alert_indicators()), (["MACD"], ["MACD"]))
        self.assertEqual([x["name"] for x in state["library"] if x["alert"]], ["MACD"])

    def test_nothing_ticked_on_the_indicator_page_means_no_indicator_alerts(self):
        """「指标」页一个都没勾：存的是空名单，不当成“没存过”（不然默认那七个的旧勾选会回来）。"""
        settings = self.store.settings()
        settings.update(indicators=[], alertIndicators=["KDJ"])
        self.store.save_settings(settings)
        self.assertEqual((self.monitor.alert_indicators(), self.get("/api/state")["remind"]["alertIndicators"]), ([], []))

    def test_turnover_threshold(self):
        """「提醒」页里换手率的门槛：默认 15；存了马上生效（引擎里的公式跟着换）；不像话的数不收。"""
        remind = self.get("/api/state")["remind"]
        self.assertEqual((remind["turnover"], remind["turnoverRange"], remind["basics"]), (15.0, [0.1, 100.0], ["换手率", "量比", "成交额"]))
        data = self.ok("/api/remind/turnover", {"value": 2.5})
        self.assertEqual((data["turnover"], data["remind"]["turnover"], self.store.settings()["turnoverAlert"]), (2.5, 2.5, 2.5))
        self.assertEqual((self.monitor.touched, self.monitor.evaluated), (1, []))          # 引擎重算，监控开着时页面不替它算
        self.assertIn("HSL>2.5,NODRAW;", self.monitor._library()["换手率"]["source"])
        for bad in (0, 101, "abc", None, True):
            code, data = self.post("/api/remind/turnover", {"value": bad})
            self.assertEqual((code, data["ok"]), (200, False), bad)
        self.assertEqual((self.store.settings()["turnoverAlert"], self.monitor.touched), (2.5, 1))     # 出错时没动
        basic = {x["name"]: x["basic"] for x in self.get("/api/state")["library"]}
        self.assertEqual((basic["换手率"], basic["量比"], basic["成交额"], basic["MACD"]), (True, True, True, False))
        rules = self.get("/api/state")["rules"]
        self.assertFalse(any(r["daily"] for r in rules))               # 做短线时没有“按日线算”这一说

    def test_bubble_colours(self):
        """「提醒」页的气泡颜色：默认买入红、减仓绿、指标提醒白；选了马上同步给小猫；自己建的方向也能选。"""
        remind = self.get("/api/state")["remind"]
        self.assertEqual(remind["tones"], [["", "白色"], ["error", "红色"], ["done", "绿色"], ["waiting", "黄色"]])
        self.assertEqual([remind["bubbles"][k] for k in ("buy", "ready", "reduce", "drop", "event")], ["error", "error", "done", "error", ""])
        data = self.ok("/api/remind/bubble", {"kind": "buy", "tone": ""})
        self.assertEqual((data["remind"]["bubbles"]["buy"], self.store.settings()["bubbleColors"]["buy"]), ("", ""))
        self.assertEqual(self.seen, ["faces"])                        # 主线程把颜色同步给小猫
        self.ok("/api/sides/save", {"side": {"name": "回调低吸", "color": "#60a5fa"}})
        self.ok("/api/remind/bubble", {"kind": "c1", "tone": "done"})
        self.assertEqual(self.get("/api/state")["remind"]["bubbles"]["c1"], "done")
        for kind, tone in (("nope", "error"), ("state_calm", "error"), ("buy", "紫的"), ("c9", "done")):
            code, data = self.post("/api/remind/bubble", {"kind": kind, "tone": tone})
            self.assertEqual((code, data["ok"]), (200, False), (kind, tone))
        self.assertEqual(self.store.settings()["bubbleColors"], {
            "buy": "", "ready": "error", "reduce": "done", "drop": "error", "event": "", "ai": "", "c1": "done"})       # 出错时没动

    def test_explain_switch(self):
        """「设置」页的“内置解释”：默认开着；关了只报数字。只是重算，不用让小猫说话。"""
        self.assertTrue(self.get("/api/state")["explain"])
        self.assertEqual(self.ok("/api/settings/explain", {"on": False}), {"ok": True, "explain": False})
        self.assertEqual((self.store.settings()["explain"], self.monitor.explain_on(), self.seen), (False, False, []))
        code, data = self.post("/api/settings/explain", {"on": "开"})
        self.assertEqual((code, data["ok"]), (200, False))

    # ---------- AI 解读的接口 ----------
    def ai_ui(self, reply="MACD 在零轴下方，短线偏弱。量能平和。"):
        """换一个带着假 AI 的服务：call 是假的“大模型”，不联网。它记下请求后卡在一道闸门上，测试放行（settle）才回话：
        这样“正在解读”的样子看得见。"""
        self.ui.stop()
        self.calls, self.gate, self.jobs = [], threading.Event(), []

        def call(url, key, model, messages, timeout):
            self.calls.append((url, key, model, messages))
            self.gate.wait(5)
            return reply

        self.ai = ai.Assistant(self.store, self.monitor, call=call, log=self.logs.append)
        real, self.ai.enqueue = self.ai.enqueue, (lambda *a, **kw: self.jobs.append(real(*a, **kw)) or self.jobs[-1])
        self.ai.start()
        self.ui = webui.WebUI(self.store, self.monitor, log=self.logs.append, port=0, autostart=lambda: self.auto, ai=self.ai)
        self.ui.changed.connect(lambda: self.seen.append("changed"))
        self.assertTrue(self.ui.start())
        self.port = self.ui.server.server_address[1]

    def settle(self):
        """放行，等后台把排着的解读做完。"""
        self.gate.set()
        for job in self.jobs:
            self.assertTrue(job["done"].wait(5))

    def test_ai_settings_are_saved_and_the_key_is_never_shown(self):
        self.ai_ui()
        view = self.get("/api/state")["ai"]
        self.assertEqual((view["on"], view["preset"], view["hasKey"], view["keyTail"], view["ready"], view["used"], view["limit"]),
                         (False, "zhipu", False, "", False, 0, 100))
        self.assertEqual([p[0] for p in view["presets"]], ["zhipu", "deepseek", "qwen", "kimi", "doubao", "custom"])
        data = self.ok("/api/ai/settings", {"on": True, "preset": "deepseek", "key": "  sk-secret-1234  "})
        self.assertEqual((data["ai"]["on"], data["ai"]["preset"], data["ai"]["url"], data["ai"]["model"]),
                         (True, "deepseek", "https://api.deepseek.com/v1", "deepseek-chat"))
        self.assertEqual((data["ai"]["hasKey"], data["ai"]["keyTail"], data["ai"]["ready"]), (True, "1234", True))
        self.assertNotIn("sk-secret", json.dumps(data))                 # 密钥只存不回显
        self.assertNotIn("sk-secret", json.dumps(self.get("/api/state")))
        self.assertEqual(self.store.settings()["ai"]["key"], "sk-secret-1234")
        self.assertEqual(self.ok("/api/ai/settings", {"key": ""})["ai"]["hasKey"], True)       # 传了空串：不换掉原来的密钥
        data = self.ok("/api/ai/settings", {"preset": "custom", "url": "http://127.0.0.1:9/v1/", "model": "m1"})
        self.assertEqual((data["ai"]["preset"], data["ai"]["url"], data["ai"]["model"]), ("custom", "http://127.0.0.1:9/v1/", "m1"))
        for bad in ({"on": "开"}, {"preset": "nope"}, {"url": "ftp://x"}):
            code, data = self.post("/api/ai/settings", bad)
            self.assertEqual((code, data["ok"]), (200, False), bad)
        self.assertEqual(self.ok("/api/ai/settings", {"clearKey": True})["ai"]["hasKey"], False)
        self.assertEqual(self.seen, [])                                 # 改 AI 的设置不用让小猫说话

    def test_ai_ask_runs_in_the_background_and_the_page_polls_the_result(self):
        """点「AI 结合量价解读」：马上回“排上了”；后台发的请求里带着这只的指标、K 线和量能；页面来取结果，取过就算看过了。"""
        self.ai_ui()
        code, data = self.post("/api/ai/ask", {"symbol": "sh600519"})
        self.assertEqual((code, data["ok"]), (200, False))
        self.assertIn("开关", data["error"])                            # 开关没开：原因告诉页面
        self.ok("/api/ai/settings", {"on": True, "key": "sk-test"})
        data = self.ok("/api/ai/ask", {"symbol": "sh600519", "volume": True})
        self.assertEqual(data["ai"]["pending"], ["sh600519"])
        self.settle()
        url, key, model, messages = self.calls[0]
        self.assertEqual((url, key, model), ("https://open.bigmodel.cn/api/paas/v4", "sk-test", "glm-4-flash"))
        self.assertEqual((messages[0]["role"], messages[1]["role"]), ("system", "user"))
        self.assertIn("量能（按日线）", messages[1]["content"])          # 按钮的那种多一块量能
        self.assertIn("标的：贵州茅台。", messages[1]["content"])
        badge = self.get("/api/quotes")["aiBadges"]["sh600519"]
        self.assertEqual((badge["pending"], badge["unread"]), (False, True))
        data = self.get("/api/ai/results?symbol=sh600519")
        self.assertEqual([(r["kind"], r["text"], r["error"], r["spoken"]) for r in data["items"]],
                         [("volume", "MACD 在零轴下方，短线偏弱。量能平和。", "", True)])
        self.assertFalse(self.get("/api/quotes")["aiBadges"]["sh600519"]["unread"])      # 看过了
        self.assertEqual(self.get("/api/state")["ai"]["used"], 1)
        self.ok("/api/ai/ask", {"symbol": "sz000001", "volume": False})
        self.settle()
        self.assertNotIn("量能（按日线）", self.calls[1][3][1]["content"])
        for bad in ({"symbol": "sh000001"}, {"symbol": 5}):
            code, data = self.post("/api/ai/ask", bad)
            self.assertEqual((code, data["ok"]), (200, False), bad)
        self.assertEqual(self.post("/api/ai/results?symbol=bad")[1]["ok"], False)
        self.assertEqual(self.ok("/api/ai/test")["passed"], True)         # 「测一下」也走假的那个
        self.assertEqual(self.get("/api/state")["ai"]["used"], 3)

    def test_ai_errors_reach_the_page(self):
        """大模型那边出错（密钥不对）：页面上写原因，服务不倒。没有 AI 的那一份（演示模式）：接口说不提供。"""
        self.ai_ui()
        self.ai.call = lambda url, key, model, messages, timeout: (_ for _ in ()).throw(ai.Failure("密钥不对，或者这个账号没有权限（401）"))
        self.ok("/api/ai/settings", {"on": True, "key": "bad"})
        code, data = self.post("/api/ai/test")
        self.assertEqual((code, data["ok"], data["error"]), (200, False, "密钥不对，或者这个账号没有权限（401）"))
        self.ok("/api/ai/ask", {"symbol": "sh600519"})
        self.settle()
        item = self.get("/api/ai/results?symbol=sh600519")["items"][0]
        self.assertEqual((item["text"], item["error"], item["spoken"]), ("", "密钥不对，或者这个账号没有权限（401）", False))
        self.assertIn("密钥不对", self.get("/api/state")["ai"]["error"])
        self.ai.stop()
        self.ui.stop()
        self.ui = webui.WebUI(self.store, self.monitor, log=self.logs.append, port=0, autostart=lambda: self.auto)   # 没有 AI 的那一份
        self.assertTrue(self.ui.start())
        self.port = self.ui.server.server_address[1]
        self.assertIsNone(self.get("/api/state")["ai"])
        self.assertEqual((self.get("/api/quotes")["aiBadges"], self.post("/api/ai/ask", {"symbol": "sh600519"})[1]["ok"]), ({}, False))
        self.assertEqual(self.post("/api/ai/test")[1]["ok"], False)
        self.ai = None

    def test_autostart_and_quit_go_through_the_main_thread(self):
        self.ok("/api/autostart", {"on": True})
        self.assertEqual(self.seen, [("autostart", True)])
        self.auto = True                                           # 注册表是主线程改的：页面过一下再来看
        self.assertTrue(self.get("/api/state")["autostart"])
        self.assertEqual(self.ok("/api/quit", {}), {"ok": True})
        self.assertEqual(self.seen[-1], "quit")

    # ---------- 「设置」页：数据源 ----------
    def test_sources_default_list(self):
        state = self.get("/api/state")
        self.assertEqual([(s["id"], s["on"], s["builtin"], s["state"]) for s in state["sources"]],
                         [("tencent", True, True, "idle"), ("sina", True, True, "idle"), ("eastmoney", False, True, "idle")])
        self.assertEqual([s["name"] for s in state["sources"]], ["腾讯财经", "新浪财经", "东方财富"])
        self.assertEqual(state["builtins"], ["tencent", "sina", "eastmoney"])
        self.assertEqual(state["kinds"], [["tencent", "腾讯"], ["sina", "新浪"], ["eastmoney", "东方财富"]])
        self.assertEqual(state["need"]["sina"], {"quotes": ["{codes}"], "kline": ["{symbol}", "{count}"]})
        self.assertEqual(state["need"]["eastmoney"]["kline"], ["{secid}", "{count}"])      # 添加表单里告诉人家要带哪些占位
        self.assertNotIn("sources", self.store.settings())            # 没改过就不往设置里写

    def test_sources_toggle_delete_restore_add(self):
        data = self.ok("/api/sources/toggle", {"id": "eastmoney", "on": True})
        self.assertEqual([s["id"] for s in data["sources"] if s["on"]], ["tencent", "sina", "eastmoney"])
        saved = self.store.settings()["sources"]
        self.assertEqual(saved[0], {"id": "tencent", "on": True})     # 内置的只存代号和勾没勾
        self.assertEqual(len(saved), 3)
        self.assertEqual(self.monitor.touched, 1)                     # 引擎马上按新的名单重算一遍
        self.assertEqual(self.seen, [])                               # 不用让小猫说"设置已更新"
        data = self.ok("/api/sources/delete", {"id": "sina"})          # 删掉新浪：名单里、设置里都没了
        self.assertEqual([s["id"] for s in data["sources"]], ["tencent", "eastmoney"])
        self.assertEqual([e["id"] for e in self.store.settings()["sources"]], ["tencent", "eastmoney"])
        data = self.ok("/api/sources/restore", {})                     # 恢复内置源：按默认的勾选状态放回来
        self.assertEqual([(s["id"], s["on"]) for s in data["sources"]], [("tencent", True), ("sina", True), ("eastmoney", True)])
        # 自己加一个：腾讯格式的另一个行情地址，没填 K 线地址。加上的默认勾着
        data = self.ok("/api/sources/add", {"kind": "tencent", "name": "我的镜像", "quote": "https://web.sqt.gtimg.cn/q={codes}", "kline": ""})
        mine = data["sources"][-1]
        self.assertEqual((mine["id"], mine["name"], mine["on"], mine["builtin"], mine["kindName"], mine["kline"]),
                         ("c1", "我的镜像", True, False, "腾讯", ""))
        self.assertEqual(self.store.settings()["sources"][-1], {"id": "c1", "kind": "tencent", "name": "我的镜像",
                                                                "quote": "https://web.sqt.gtimg.cn/q={codes}", "kline": "", "on": True})
        self.assertEqual([s["id"] for s in self.get("/api/state")["sources"]], ["tencent", "sina", "eastmoney", "c1"])
        self.assertFalse(self.ok("/api/sources/toggle", {"id": "c1", "on": False})["sources"][-1]["on"])
        data = self.ok("/api/sources/add", {"kind": "sina", "name": "  ", "kline": "https://a.example/k?symbol={symbol}&n={count}"})
        self.assertEqual((data["sources"][-1]["id"], data["sources"][-1]["name"]), ("c2", "新浪"))   # 没起名字：按格式叫
        self.assertEqual(len(self.store.settings()["sources"]), 5)
        self.ok("/api/sources/delete", {"id": "c1"})
        self.assertEqual([e["id"] for e in self.store.settings()["sources"]], ["tencent", "sina", "eastmoney", "c2"])
        for path, body, error in (("/api/sources/toggle", {"id": "nope", "on": True}, "名单里没有这个源"),
                                  ("/api/sources/delete", {"id": "nope"}, "名单里没有这个源"),
                                  ("/api/sources/add", {"kind": "nope", "quote": "https://a.example/q={codes}"}, "没有这种格式"),
                                  ("/api/sources/add", {"kind": "sina", "quote": "ftp://a.example/{codes}"}, "地址要以 http:// 或 https:// 开头"),
                                  ("/api/sources/add", {"kind": "sina", "quote": "https://a.example/list=nothing"}, "地址里少了 {codes}"),
                                  ("/api/sources/add", {"kind": "eastmoney", "quote": "https://a.example/{codes}"}, "地址里少了 {secids}"),
                                  ("/api/sources/add", {"kind": "sina", "name": "只有名字"}, "至少填一个")):
            code, data = self.post(path, body)
            self.assertEqual((code, data["ok"]), (200, False), body)
            self.assertIn(error, data["error"], body)
        self.assertEqual(self.post("/api/sources/add", ["sina"])[0], 400)             # 请求本身不是个 JSON 对象
        self.assertEqual(len(self.store.settings()["sources"]), 4)     # 出错时名单没动

    def test_sources_test_only_probes(self):
        """「测一下」只试这一次：不改名单、不让引擎重算。"""
        calls, old = [], webui.sources.probe
        webui.sources.probe = lambda kind, quote, kline: calls.append((kind, quote, kline)) or {"passed": True, "text": "行情 0.3 秒，正常", "seconds": 0.3}
        try:
            data = self.ok("/api/sources/test", {"kind": "sina", "quote": "https://a.example/list={codes}", "kline": ""})   # 通没通不占 ok（那是请求本身办没办成）
            self.assertIn("没有这种格式", self.post("/api/sources/test", {"kind": "nope"})[1]["error"])
            self.assertEqual(self.post("/api/sources/test", ["sina"])[0], 400)
        finally:
            webui.sources.probe = old
        self.assertEqual(calls, [("sina", "https://a.example/list={codes}", "")])
        self.assertEqual((data["ok"], data["passed"], data["text"]), (True, True, "行情 0.3 秒，正常"))
        self.assertNotIn("sources", self.store.settings())
        self.assertEqual((self.monitor.touched, self.seen), (0, []))

    def test_saved_source_list_is_read_back(self):
        """设置文件里存的名单（上次删掉了东财、关掉新浪、自己加过一个），启动时就按它来；重写了的内置源只算头一个。"""
        self.store.save_settings({"sources": [{"id": "tencent", "on": True}, {"id": "sina", "on": False}, {"id": "tencent", "on": False},
                                              {"id": "c1", "kind": "sina", "name": "备用", "quote": "", "on": True,
                                               "kline": "https://a.example/k?symbol={symbol}&n={count}"}]})
        sources.configure(self.store.settings()["sources"])
        shown = self.get("/api/state")["sources"]
        self.assertEqual([(s["id"], s["on"]) for s in shown], [("tencent", True), ("sina", False), ("c1", True)])
        self.assertEqual(shown[2]["quote"], "")

    # ---------- 「设置」页：取数和提醒的时段 ----------
    def test_schedule_defaults_and_changes(self):
        plan = self.get("/api/state")["schedule"]
        self.assertEqual(plan, {"intraday": True, "unconfirmed": True, "pre": True, "preMinutes": 10, "post": True, "postMinutes": 10,
                                "preTime": "09:20", "postTime": "15:10", "max": 60})
        data = self.ok("/api/schedule", {"preMinutes": 12, "postMinutes": 1, "unconfirmed": False})
        self.assertEqual(data["schedule"], dict(plan, preMinutes=12, postMinutes=1, unconfirmed=False, preTime="09:18", postTime="15:06"))
        self.assertEqual(self.store.settings()["schedule"], {"intraday": True, "unconfirmed": False, "pre": True, "preMinutes": 12,
                                                             "post": True, "postMinutes": 1})
        self.assertEqual(self.monitor.schedule()["preMinutes"], 12)    # 引擎马上按新的来
        self.assertEqual(self.seen, [])
        self.assertEqual(self.ok("/api/schedule", {"intraday": False})["schedule"]["preMinutes"], 12)      # 只改传来的那一项
        self.assertFalse(self.get("/api/state")["schedule"]["intraday"])
        self.monitor.live = True
        self.assertTrue(self.get("/api/state")["watching"])          # 在不在盯盘，页面按它决定隔几秒取一回
        for bad in ({"preMinutes": 0}, {"preMinutes": 61}, {"postMinutes": "5"}, {"preMinutes": True}, {"intraday": "yes"}, {"nothing": 1}):
            code, data = self.post("/api/schedule", bad)
            self.assertEqual((code, data["ok"]), (200, False), bad)
        self.assertEqual(self.store.settings()["schedule"]["preMinutes"], 12)      # 出错时没动

    def test_remind_api_is_closed_to_other_sites(self):
        self.assertEqual(self.call("POST", "/api/quit", {}, origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/remind/face", {"kind": "reduce", "action": "angry"},
                                   origin=None)[0], 403)
        self.assertEqual(self.call("POST", "/api/remind/indicators", {"names": ["KDJ"]}, origin=None)[0], 403)
        self.assertEqual(self.call("POST", "/api/sources/toggle", {"id": "sina", "on": False}, origin=None)[0], 403)
        self.assertEqual(self.call("POST", "/api/schedule", {"pre": False}, origin=None)[0], 403)
        self.assertEqual((self.seen, self.store.settings().get("expressions"), self.monitor.alert_indicators()),
                         ([], None, []))
        self.assertFalse({"sources", "schedule"} & set(self.store.settings()))
        self.assertEqual([s["on"] for s in self.get("/api/state")["sources"]], [True, True, False])


class PortfolioRoutesTests(unittest.TestCase):
    """模拟持仓的接口：查行情（一个代码对应好几个的，挑股票不挑指数）、下单、撤单、到价成交、登记已有持仓、重置、
    「让小猫说一遍」，「提醒」页的持仓开关，「AI 持仓分析」。不联网：交易面板不盯盘时现取的那一回用编的行情。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_pfweb_")
        self.store = Store(self.tmp)
        self.store.add_symbols([("sh600519", "贵州茅台")])
        self.store.save_rules([dict(r) for r in rules.DEFAULT_RULES])
        self.old_resolve, self.said = webui.resolve, []
        webui.resolve = resolve
        sources.configure(None)
        self.monitor = FakeMonitor(self.store)
        self.pf = portfolio.Portfolio(self.store, self.monitor, log=lambda text: None)
        self.calls, self.quotes, self.fetched = [], {}, []
        self.real_fetch = quotes.fetch_quotes
        quotes.fetch_quotes = self.fetch
        self.ai = ai.Assistant(self.store, self.monitor, log=lambda text: None, call=self.model)
        self.ui = webui.WebUI(self.store, self.monitor, log=lambda text: None, port=0, autostart=lambda: False,
                              ai=self.ai, portfolio=self.pf)
        self.ui.holdings_now.connect(lambda: self.said.append("now"))
        self.assertTrue(self.ui.start())
        self.port = self.ui.server.server_address[1]

    def tearDown(self):
        self.ai.stop()
        self.ui.stop()
        webui.resolve = self.old_resolve
        quotes.fetch_quotes = self.real_fetch
        sources.configure(None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fetch(self, symbols):
        self.fetched.append(list(symbols))
        return {s: q for s, q in self.quotes.items() if s in symbols}

    def model(self, url, key, model, messages, timeout):
        self.calls.append(messages[1]["content"])
        return "持仓偏重，注意节奏。"

    def call(self, method, path, body=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), method=method,
                                     data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Origin": ORIGIN})
        try:
            with OPENER.open(req, timeout=5) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))
        return r.status, json.loads(raw.decode("utf-8"))

    def get(self, path):
        code, data = self.call("GET", path)
        return data if code == 200 else (_ for _ in ()).throw(AssertionError("%s → %s %s" % (path, code, data)))

    def post(self, path, body=None):
        return self.call("POST", path, body)

    def ok(self, path, body=None):
        code, data = self.post(path, body)
        self.assertEqual(code, 200, data)
        self.assertTrue(data["ok"], data)
        return data

    @staticmethod
    def quote(symbol="sh600519", name="贵州茅台", price=100.0, prev=99.0):
        return quotes.Quote(symbol=symbol, name=name, price=price, prev_close=prev, price_text="%.2f" % price,
                            date="20261215", pct=(price / prev - 1) * 100, time="10:30:00", open=0.0, high=0.0, low=0.0,
                            volume=0.0, bids=[[price - 0.01, 5], [price - 0.02, 3]], asks=[[price + 0.01, 5], [price + 0.02, 3]],
                            limit_up=round(prev * 1.1, 2), limit_down=round(prev * 0.9, 2))

    def test_state_and_quotes_carry_the_portfolio(self):
        state = self.get("/api/state")
        self.assertEqual(sorted(state["pf"]), sorted(["capital", "cash", "frozen", "available", "market", "total", "pnl",
                                                      "pnlPct", "day", "dayPct", "positions", "empty", "orders", "trades", "remind"]))
        self.assertEqual((state["pf"]["total"], state["pf"]["available"], state["pf"]["empty"]), (100000.0, 100000.0, True))
        self.assertEqual(state["remind"]["holdings"], {"on": True, "minutes": 15,
                                                       "steps": [[5, "5 分钟"], [10, "10 分钟"], [15, "15 分钟"], [30, "30 分钟"], [60, "60 分钟"]]})
        self.assertEqual(self.get("/api/quotes")["pf"]["cash"], 100000.0)

    def test_looking_up_a_stock_for_the_panel(self):
        self.quotes["sh600519"] = self.quote()
        self.quotes["sz000001"] = self.quote("sz000001", "平安银行", 10.0, 9.9)
        data = self.ok("/api/portfolio/quote", {"text": "600519"})
        self.assertEqual((data["symbol"], data["name"], data["price"], data["watching"]), ("sh600519", "贵州茅台", 100.0, False))
        self.assertEqual((data["asks"][0], data["bids"][0]), ([100.01, 5], [99.99, 5]))
        self.assertEqual((data["limitUp"], data["limitDown"]), (108.9, 89.1))
        data = self.ok("/api/portfolio/quote", {"text": "000001"})          # 既是大盘又是股票的代码：挑股票，不挑指数
        self.assertEqual(data["symbol"], "sz000001")
        code, err = self.post("/api/portfolio/quote", {"text": "999999"})
        self.assertEqual((code, err["ok"]), (200, False))
        self.assertIn("没有找到", err["error"])
        self.ok("/api/portfolio/quote", {"symbol": "sh600519"})             # 同一只十分钟里只为它联网一回
        self.assertEqual(self.fetched, [["sh600519"], ["sz000001"]])

    def test_orders_cancel_and_fills(self):
        self.monitor.last_quotes["sh600519"] = self.quote()
        self.monitor.last_quotes["sh000001"] = self.quote("sh000001", "上证指数", 3000.0, 2990.0)
        data = self.ok("/api/portfolio/order", {"symbol": "sh600519", "side": "buy", "price": "100.01", "shares": "200"})
        order = data["order"]
        self.assertEqual((order["side"], order["price"], order["shares"], order["amount"]), ("buy", 100.01, 200, 20002.0))
        self.assertEqual(len(data["pf"]["orders"]), 1)
        self.assertEqual(data["pf"]["available"], round(100000.0 - 20002.0 - portfolio.fee("buy", 100.01, 200), 2))   # 挂单冻结
        back = self.ok("/api/portfolio/cancel", {"id": order["id"]})
        self.assertEqual((len(back["pf"]["orders"]), back["pf"]["available"]), (0, 100000.0))                         # 撤单解冻
        for body, word in (({"symbol": "sh600519", "side": "buy", "price": "0", "shares": "100"}, "正数"),
                           ({"symbol": "sh600519", "side": "buy", "price": "100.01", "shares": "150"}, "整数倍"),
                           ({"symbol": "sh600519", "side": "buy", "price": "120.00", "shares": "100"}, "涨停"),
                           ({"symbol": "sh600519", "side": "sell", "price": "100.01", "shares": "100"}, "可卖"),
                           ({"symbol": "sh000001", "side": "buy", "price": "3000.00", "shares": "100"}, "指数"),
                           ({"symbol": "600519", "side": "buy", "price": "1", "shares": "100"}, "代码")):
            code, err = self.post("/api/portfolio/order", body)
            self.assertFalse(err["ok"], body)
            self.assertIn(word, err["error"])
        data = self.ok("/api/portfolio/order", {"symbol": "sh600519", "side": "buy", "price": "100.01", "shares": "200"})
        filled = self.pf.on_quotes({"sh600519": self.quote(price=99.99)})
        self.assertEqual(len(filled), 1)                                    # 卖一掉到了限价下：成交
        row = self.pf.view()["positions"][0]
        self.assertEqual((row["shares"], row["available"]), (200, 0))       # T+1：今天买的今天不能卖
        self.assertEqual([t["side"] for t in self.pf.view()["trades"]], ["buy"])

    def test_registering_a_holding(self):
        self.quotes["sz000425"] = self.quote("sz000425", "东晶电子", 10.0, 9.9)
        data = self.ok("/api/portfolio/entry", {"symbol": "sz000425", "price": "9.50", "shares": "300", "day": "2026-12-14"})
        row = data["pf"]["positions"][0]
        self.assertEqual((row["name"], row["shares"], row["available"]), ("东晶电子", 300, 300))   # 以前买的全部可卖
        self.assertEqual(data["pf"]["available"], 97150.0)                                        # 按成本占资金，不收手续费
        self.assertIn(("sz000425", "东晶电子"), [(w["symbol"], w["name"]) for w in self.store.watchlist()])   # 自动加进自选
        self.assertEqual(self.monitor.fetched, [["sz000425"]])                                    # 像在「自选」页添加了一样：取一回
        code, err = self.post("/api/portfolio/entry", {"symbol": "sz000425", "price": "9.50", "shares": "1000000", "day": "2026-12-14"})
        self.assertIn("初始资金", err["error"])                                                   # 资金不够：提示重置时设大一点
        code, err = self.post("/api/portfolio/entry", {"symbol": "sz000425", "price": "9.50", "shares": "300", "day": "2030-01-01"})
        self.assertIn("买入日期", err["error"])

    def test_reset_and_the_say_button(self):
        self.quotes["sh600519"] = self.quote()
        self.ok("/api/portfolio/entry", {"symbol": "sh600519", "price": "99.00", "shares": "100", "day": "2026-12-14"})
        data = self.ok("/api/portfolio/reset", {"capital": "200000"})
        self.assertEqual((data["pf"]["total"], data["pf"]["available"], data["pf"]["empty"]), (200000.0, 200000.0, True))
        code, err = self.post("/api/portfolio/reset", {"capital": "10"})
        self.assertIn("初始资金", err["error"])
        self.ok("/api/portfolio/say", {})
        self.assertEqual(self.said, ["now"])                                # 交给主线程去说（pet.py 那头接的）

    def test_the_remind_page_switch(self):
        data = self.ok("/api/remind", {"holdings": False})
        self.assertFalse(data["remind"]["holdings"]["on"])
        self.assertIs(self.store.settings()["holdings"]["on"], False)
        data = self.ok("/api/remind", {"holdingsMinutes": 30})
        self.assertEqual(data["remind"]["holdings"]["minutes"], 30)
        code, err = self.post("/api/remind", {"holdingsMinutes": 7})
        self.assertFalse(err["ok"])

    def test_the_ai_holdings_button(self):
        code, err = self.post("/api/ai/holdings", {})                      # 开关没开：一句人话
        self.assertIn("开关", err["error"])
        self.ai.save({"on": True, "key": "sk-test-6789"})
        data = self.ok("/api/ai/holdings", {})
        self.assertIn(ai.HOLDINGS, data["ai"]["pending"])                  # 排上了（后台的线程在 pet.py 里起来）
        self.assertEqual(self.get("/api/ai/results?symbol=" + ai.HOLDINGS)["items"], [])


if __name__ == "__main__":
    unittest.main()
