"""KuroCat 右键菜单里「股票」页签用的本机网页服务。

那个页签（kurocat_custom/patch.py 给 KuroCat 加的）自己没有内容：第一次点开时它从 http://127.0.0.1:27521/stocks.js
取一个脚本，脚本在这里画出页面——行情、自选、指标、信号、提醒——数据都从 /api/… 拿。所以页面不用编进 KuroCat：
改了 web/ 下的文件，重开一次菜单就是新的。

只监听本机。页面文件谁都能取（脚本标签取文件时带不上来源，认不了人）；/api/… 只答应来自 KuroCat 菜单页面的请求
（看 Origin），并且核对 Host，别的网页调不动。能做的事和 PyQt 面板完全一样，还是走 store / rules / indicators 那一层。
"""
import datetime as dt
import json
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import ai
import cat_protocol as kurocat
import indicators
import narrative
import periods
import quotes
import rules
import schedule
import sources
from formula_lang import FormulaError
from monitor import CHECK_STEPS, CLOSED_CHAT_STEPS, REPEAT_STEPS, step

PORT = 27521                     # 信号助手的本机网页服务端口，和 KuroCat.app 里的 StockEngine.swift、patch.py 保持一致
                                 # 27420 / 27421 是 KuroCat 自己的（接口、OBS 直播源），别用它们
WEB_DIR = Path(__file__).resolve().parent / "web"
LOCAL_ORIGINS = ("http://127.0.0.1:%d" % PORT, "http://localhost:%d" % PORT)
ORIGINS = ("http://tauri.localhost", "https://tauri.localhost", "tauri://localhost", "http://localhost:1420") + LOCAL_ORIGINS
                                # Windows KuroCat 菜单页面的来源 + macOS 股票面板页自己的来源（最后两个）


class _Signal:
    """极简版 Qt 信号：headless 引擎（stockd.py）不依赖 PyQt5。"""

    def __init__(self):
        self._slots = []

    def connect(self, fn, *_args):
        self._slots.append(fn)

    def emit(self, *args):
        for fn in list(self._slots):
            try:
                fn(*args)
            except Exception:  # noqa: BLE001
                pass


def pyqtSignal(*_args, **_kwargs):
    return _Signal()


class QObject:
    def __init__(self, *args, **kwargs):
        for name in dir(type(self)):
            value = getattr(type(self), name, None)
            if isinstance(value, _Signal):
                setattr(self, name, _Signal())
MAX_BODY = 256 * 1024
FOCUS_SECONDS = 30               # 页面隔这么久没再来取行情，就当它关了，不用再为它拉报价
DAYS_MAX = 120                   # 和 RuleDialog.DAYS_MAX 一致
HISTORY_PAGE = 10                # 行情卡片下面的“信号历史”：一页几条
HISTORY_RANGES = ("today", "week", "month", "all")      # 它的四个时段：今天 / 本周 / 本月 / 全部
SIDE_TEXT = {"buy": "建议买入", "ready": "准备入场", "reduce": "建议减仓", "event": "指标信号", "drop": "大跌"}   # 提醒记录里的方向怎么说
MAX_MINUTES = 30                 # 「多股同列」一次最多给几只的分时线


def _label(side, dirs):
    """这个方向现在叫什么：先观望、自己建的、改过名的都在；不认识的（已经删了的）照内置的叫法说。还没归过档的是 None。"""
    if not side:
        return None
    return "先观望" if side == "watch" else dirs.labels.get(side, SIDE_TEXT.get(side, side))

FILES = {"/stocks.js": ("stocks.js", "text/javascript; charset=utf-8"),
         "/stocks.css": ("stocks.css", "text/css; charset=utf-8"),
         "/stocks.html": ("stocks.html", "text/html; charset=utf-8"),
         "/base.css": ("base.css", "text/css; charset=utf-8")}
resolve = quotes.resolve         # 单独拎出来，测试时可以换成不联网的
EXPRESSIONS = dict(kurocat.EXPRESSIONS)


def _num(value):
    """JSON 里不能有 NaN：算不出来的数给 None。"""
    return float(value) if value == value else None


def _seconds_label(seconds):
    return "%d 秒" % seconds if seconds < 60 else "%d 分钟" % (seconds // 60) if seconds < 3600 else "%d 小时" % (seconds // 3600)


def _days_label(days):
    return "每天都提醒" if not days else "隔 %d 个交易日" % days


def _quote(q):
    """一条报价：和行情面板那几列一样的文字。price、prev 是数（「多股同列」里算涨跌点数、画分时线用）。"""
    if q is None:
        return None
    decimals = len(q.price_text.split(".")[1]) if "." in q.price_text else 2
    change = q.price - q.prev_close
    return {"symbol": q.symbol, "name": q.name, "priceText": q.price_text, "pct": _num(q.pct),
            "changeText": ("%+." + str(decimals) + "f") % change if change == change else "--",
            "pctText": "%+.2f%%" % q.pct if q.pct == q.pct else "--", "time": q.time,
            "price": _num(q.price), "prev": _num(q.prev_close)}


class WebUI(QObject):
    changed = pyqtSignal()               # 自选、指标、规则改了：主线程里跑 PetApp.on_changed()
    toggle_monitor = pyqtSignal(bool)    # 页面上的监控开关：主线程里跑 PetApp.set_monitoring()
    faces_changed = pyqtSignal()         # 「提醒」页改了表情联动：小猫马上换成平时该有的神情
    face = pyqtSignal(str)               # 「提醒」页里选了一个表情：让小猫示范一下（动作名，见 kurocat.EXPRESSIONS）
    autostart = pyqtSignal(bool)         # 「设置」页里的"开机自动启动"
    quit_app = pyqtSignal()              # 「提醒」页里的"退出"
    holdings_now = pyqtSignal()          # 模拟持仓板块上的「让小猫说一遍」：主线程里跑 PetApp.say_holdings()

    def __init__(self, store, monitor, log=print, port=PORT, autostart=None, ai=None, portfolio=None):
        super().__init__()
        self.store, self.monitor, self.log, self.port = store, monitor, log, port
        self.is_autostart = autostart or (lambda: False)      # 开机自启记在注册表里，读它的事在 pet.py
        self.ai = ai                                          # AI 解读（ai.Assistant）；演示模式没有，页面上就不画那张卡片
        self.portfolio = portfolio                            # 模拟持仓（portfolio.Portfolio）；演示模式没有，自选页上就不画那个板块
        self.lock = threading.RLock()    # store 的读改写没有锁，网页这条线上的都串起来
        self._focus_at = 0.0
        self._classifying, self._classified_at = False, 0.0
        self._minute_tried = {}         # {代码: 时刻}：不盯盘的时候，这只的分时上回是几点试的
        self._pf_tried = {}             # {代码: 时刻}：交易面板查过的那只上回是几点联网取的
        self.server = None

    def start(self):
        """起服务。端口被占用了的话记一条日志、返回 False，别的功能照常。"""
        if self.server:
            return True
        try:
            self.server = Server(("127.0.0.1", self.port), Handler)
        except OSError:
            self.server = None
            self.log("本机网页服务起不来：端口 %d 被占用了（信号助手是不是已经开着一份？）。"
                     "KuroCat 菜单里的「股票」页签会打不开，别的照常。" % self.port)
            return False
        self.server.owner = self
        threading.Thread(target=self.server.serve_forever, daemon=True, name="webui").start()
        return True

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    # ---------- 读 ----------
    def _quotes(self, watch, dirs=None):
        """每只自选此刻的样子：报价、归到哪一档（代号、现在叫什么、什么颜色）、最新的信号、是不是置顶的。"""
        dirs = dirs or rules.DEFAULT
        out = []
        for w in watch:
            q = self.monitor.last_quotes.get(w["symbol"])
            info = self.monitor.classes.get(w["symbol"]) or {}
            side = info.get("side")
            out.append({"symbol": w["symbol"], "code": w["symbol"][2:], "name": w.get("name") or w["symbol"], "quote": _quote(q),
                        "signal": self.monitor.last_signals.get(w["symbol"], ""),
                        "side": side, "label": info.get("label") or _label(side, dirs), "color": dirs.colors.get(side),
                        "pinned": bool(w.get("pin")), "reason": info.get("reason", ""), "states": info.get("states", [])})
        return out

    def _dirs(self):
        """现在有哪些方向（自己建的、改过名和颜色的也在）。"""
        return rules.load_directions(self.store.settings())

    def state(self):
        with self.lock:
            watch = self.store.watchlist()
            library = self.store.library()
            mine = self.store.user_indicators()
            settings = self.store.settings()
            dirs = rules.Directions(rules.load_sides(settings))
            enabled = settings.get("indicators", indicators.DEFAULT_SHOWN)
            alert = set(indicators.alert_list(settings))
            rule_list = self.store.rules() or []
            shown = self.store.shown_first(watch)
        lib = []
        for name, ind in library.items():
            try:
                sigs = indicators.static_signals(name, ind["source"])
            except FormulaError:
                sigs = []
            try:                                    # 和保存时查得一样严：用不了的公式在页面上标出来
                indicators.check_source(name, ind["source"], library)
                err = ""
            except FormulaError as e:
                err = str(e)
            lib.append({"name": name, "desc": ind.get("desc", ""), "source": ind["source"],
                        "builtin": name in indicators.builtin_names(), "mine": name in mine, "signals": sigs, "error": err,
                        "alert": name in alert, "basic": name in indicators.BASIC_SET})
        used = periods.periods_of(self.monitor.signal_mode())
        daily = used != ("day",)
        return {
            "monitoring": self.monitor.is_on(), "status": self.monitor.status_text(),
            "market": narrative.market_line(self.monitor),
            "watchlist": watch, "quotes": self._quotes(shown, dirs),
            "labels": dict(dirs.labels, **{"watch": "先观望"}), "order": list(dirs.ids) + ["watch"],
            # 方向就是行情里的档：内置的三个 + 自己建的。label 是名字，color 是颜色，valid 是没设过时这个方向默认管几天
            "sides": [{"id": s["id"], "label": s["name"], "color": s["color"], "valid": s["valid"], "builtin": bool(s["builtin"])}
                      for s in dirs.sides],
            "colors": list(rules.COLORS), "nameMax": rules.NAME_MAX,
            # 「总信号」：现在按哪几根 K 线算（mode），六个选项各是什么（[代号, 名字, 一句说明]），有效期的说法跟着它变
            "mode": self.monitor.signal_mode(), "modes": [[m[0], m[1], m[3]] for m in periods.MODES],
            "disclaimer": narrative.RISK + "。本工具的内容不构成投资建议。",      # 每个子页底部的一行
            "unit": rules.BAR_UNIT[used[0]], "validWords": rules.editor_words(used),
            "library": lib, "enabled": enabled, "daysMax": DAYS_MAX, "validMax": rules.VALID_MAX,
            "rulesOn": sum(1 for r in rule_list if isinstance(r, dict) and r.get("enabled", True)),   # 启用了几条规则：一条都没有的话行情卡片上要提醒先去添加
            "rules": [dict(r, side=rules.side_of(r, dirs), valid=rules.valid_days(r, dirs), effect=rules.effect(r, used, dirs),
                           describe=rules.describe(r, rules.BAR_UNIT[used[0]]), sideLabel=rules.side_label(rules.side_of(r, dirs), dirs),
                           sideColor=dirs.colors.get(rules.side_of(r, dirs)),
                           # 条件里有换手率、量比、成交额的规则整条按日线算（周线、月线做法里要标出来）
                           daily=bool(daily and rules.uses_basics(r)),
                           # 这条规则的方向被删了：现在按建议买入算，页面上要提醒一句
                           lost=not (r.get("side") in dirs.labels or r.get("side") in rules.LEGACY_SIDES))
                      for r in rule_list if isinstance(r, dict)],
            "remind": self.remind(), "autostart": bool(self.is_autostart()),
            "pf": self.pf_view(),                                     # 模拟持仓：自选页顶上那个板块（没有这一项的就不画）
            "explain": self.monitor.explain_on() if hasattr(self.monitor, "explain_on") else True,    # 「设置」页的“内置解释”开关
            "ai": self.ai.view() if self.ai else None,                                              # 「设置」页的 AI 卡片（不带密钥）
            # 「设置」页：数据源名单和各家的近况；「提醒」页：取数和提醒的时段。现在是不是在盯盘（/api/quotes 每隔几秒也给）
            "sources": self.sources_state(), "kinds": [[kind, label] for kind, label in sources.KINDS],
            "builtins": [b["id"] for b in sources.BUILTIN],
            "need": {kind: {cap: list(sources.NEED[(kind, cap)]) for cap in ("quotes", "kline")} for kind, _ in sources.KINDS},
            "schedule": self.schedule_state(), "watching": bool(self.monitor.watching()),
            "dataTime": self.monitor.data_time(), "nextFetch": self.monitor.next_fetch(),
        }

    def _faces(self, settings):
        """现在生效的表情联动：「提醒」页里改过的盖在默认值上，老设置里的叫法也认；自己建的方向里给它选过表情的也算。"""
        return kurocat.faces_from(settings.get("expressions"), rules.Directions(rules.load_sides(settings)).custom)

    def remind(self):
        """「提醒」页要的东西：三个滑条的档位、唠嗑开关、表情联动、勾了要提醒的指标。"""
        with self.lock:
            settings = self.store.settings()
            library = self.store.library()
            dirs = rules.Directions(rules.load_sides(settings))
        has_check = hasattr(self.monitor, "check_seconds")
        return {
            "check": self.monitor.check_seconds() if has_check else step(settings.get("checkSeconds"), CHECK_STEPS, CHECK_STEPS[0]),
            "checkSteps": [[s, _seconds_label(s)] for s in CHECK_STEPS],
            "repeat": self.monitor.repeat_days() if has_check else step(settings.get("repeatDays"), REPEAT_STEPS, 0),
            "repeatSteps": [[n, _days_label(n)] for n in REPEAT_STEPS],
            "closedChat": (self.monitor.closed_chat_minutes() if hasattr(self.monitor, "closed_chat_minutes")
                           else step(settings.get("closedChatMinutes"), CLOSED_CHAT_STEPS, CLOSED_CHAT_STEPS[-2])),
            "closedChatSteps": [[n, "%d 分钟" % n] for n in CLOSED_CHAT_STEPS],
            "chat": bool(settings.get("chat", True)),
            "faces": self._faces(settings),
            # 表情联动的几行：方向的名字跟着它现在叫的（自己建的方向排在最后）
            "alertKinds": [list(x) for x in kurocat.alert_kinds(dirs)],
            "restKinds": [list(x) for x in kurocat.rest_kinds(dirs)],
            "expressions": [[action, label] for action, label in kurocat.EXPRESSIONS],
            "mood": getattr(self.monitor, "mood", None),        # 小猫现在的神情是哪一档：页面上标出来
            # 只列「指标」页勾着的：那儿没勾的指标不用，「提醒」页里也就没有它（见 indicators.alert_list）
            "alertIndicators": indicators.alert_list(settings, library),
            # 换手率多高算「换手率过高」（%）：换手率那一行下面的步进器；能设的范围
            "turnover": self.monitor.turnover_alert() if hasattr(self.monitor, "turnover_alert") else indicators.HSL_LIMIT,
            "turnoverRange": [indicators.HSL_MIN, indicators.HSL_MAX],
            "basics": list(indicators.BASIC),       # 这几项只有日线上有数：什么做法都按日线算，页面上要说一声
            # 「气泡颜色」：每一档提醒能选哪几种，现在选的是什么（表情联动的每一行多一个下拉）
            "tones": [list(x) for x in kurocat.TONES], "bubbles": self._bubbles(settings),
            # 模拟持仓的盈亏提醒：开关、盘中多久说一遍
            "holdings": self.portfolio.remind() if self.portfolio else None,
        }

    def _bubbles(self, settings):
        """现在生效的气泡颜色：「提醒」页里选过的盖在默认值上；自己建的方向里给它选过颜色的也算。"""
        return kurocat.bubbles_from(settings.get("bubbleColors"), rules.Directions(rules.load_sides(settings)).custom)

    def save_turnover(self, value):
        """「提醒」页里换手率的门槛：当天换手率高于它就算换手率过高。引擎校验、存盘，马上按新的算一遍。
        监控关着的话引擎不会自己重算：这儿替它算一遍。"""
        value = self.monitor.set_turnover_alert(value)
        if not self.monitor.is_on():
            self._classified_at = 0.0
            self._reclassify()
        return {"remind": self.remind(), "turnover": value}

    def save_bubble(self, kind, tone):
        """哪一档提醒的气泡是什么颜色（「提醒」页里的气泡颜色）。自己建的方向也算。存了马上同步给小猫。"""
        if kind not in kurocat.BUBBLES and kind not in self._dirs().custom:
            raise ValueError("没有这一档：%s" % kind)
        if tone not in dict(kurocat.TONES):
            raise ValueError("气泡没有这个颜色：%s" % tone)
        with self.lock:
            settings = self.store.settings()
            settings["bubbleColors"] = dict(self._bubbles(settings), **{kind: tone})
            self.store.save_settings(settings)
        self.faces_changed.emit()       # 和表情联动一起同步给小猫（pet.push_faces）
        return {"remind": self.remind()}

    def save_explain(self, on):
        """「设置」页里的“内置解释”：开着的话小猫说技术面时，每个内置指标都带一句它此刻说明什么。"""
        if not isinstance(on, bool):
            raise ValueError("内置解释只能是开或者关")
        self._save_settings({"explain": on})
        self.monitor.touch()            # 不走 changed：不用让小猫说"设置已更新"
        return {"explain": on}

    # ---------- AI 解读 ----------
    def _need_ai(self):
        if self.ai is None:
            raise ValueError("这一份信号助手没有 AI 解读")
        return self.ai

    def ai_settings(self, data):
        """「设置」页 AI 卡片存的（开关、服务、地址、模型、密钥）：ai.Assistant 校验、存盘；密钥只存不回显。"""
        return {"ai": self._need_ai().save(data)}

    def ai_ask(self, data):
        """行情卡片上的「AI 结合量价解读」（volume 不说是自动那种）：排进后台，马上回；结果页面隔几秒来看。"""
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        symbol, volume = str(data.get("symbol", "")), bool(data.get("volume", True))
        with self.lock:
            watch = self.store.watchlist()
        if not any(w["symbol"] == symbol for w in watch):
            raise ValueError("自选库里没有这只，先加进去。")
        self._need_ai().enqueue(symbol, "volume" if volume else "auto", "点了「%s」" % ("AI 结合量价解读" if volume else "AI 解读"))
        return {"ai": self.ai.view()}

    def ai_results(self, symbol):
        """这一只今天的解读（新的在前）；没建过自选的代码不给。symbol 是 ai.HOLDINGS 的是模拟持仓的分析。"""
        if not isinstance(symbol, str) or not (re.fullmatch(r"[a-z]{2}\d{6}", symbol) or symbol == ai.HOLDINGS):
            raise ValueError("代码不对")
        return self._need_ai().results(symbol)

    def ai_holdings(self):
        """模拟持仓板块上的「AI 持仓分析」：排进后台，马上回；结果板块上隔几秒来看。"""
        self._need_ai().holdings("点了「AI 持仓分析」")
        return {"ai": self.ai.view()}

    def ai_test(self):
        """「测一下」：用现在的设置发一句极短的话。同步等它回（最多四十秒），原因原样告诉页面。"""
        return self._need_ai().test()

    # ---------- 模拟持仓 ----------
    def _need_pf(self):
        if self.portfolio is None:
            raise ValueError("这一份信号助手没有模拟持仓")
        return self.portfolio

    def pf_view(self):
        """模拟持仓此刻的样子（市值、盈亏按引擎手上最新的报价算）；这一份没有模拟持仓就是 None。"""
        return self.portfolio.view(getattr(self.monitor, "last_quotes", None)) if self.portfolio is not None else None

    @staticmethod
    def _pf_symbol(data):
        symbol = str(data.get("symbol", "")).strip().lower() if isinstance(data, dict) else ""
        if not re.fullmatch(r"(sh|sz|bj)\d{6}", symbol):
            raise ValueError("股票代码不对，要像 sh600900、sz000425 这样带市场的代码")
        return symbol

    def _pf_quote(self, symbol):
        """这只的最新报价：盯盘的时候引擎几秒刷一回，直接用；不盯盘的时候现取一回，十分钟里只为这一只联网一次，
        再要就给上回存着的。取不到、没有这个代码的抛 ValueError。"""
        q = getattr(self.monitor, "last_quotes", {}).get(symbol)
        if q is None or not self.monitor.watching() and time.time() - self._pf_tried.get(symbol, 0.0) >= quotes.MINUTE_RETRY:
            try:
                found = quotes.fetch_quotes([symbol])
            except Exception as e:  # noqa: BLE001 - 不通：有存着的就先用存着的
                found = {}
                if q is None:
                    raise ValueError("取不到 %s 的行情，过一会儿再试（%s）" % (symbol, e))
            q = found.get(symbol) or q
            if q is not None and hasattr(self.monitor, "last_quotes"):
                self.monitor.last_quotes[symbol] = q      # 持仓的市值、盈亏按它算
            self._pf_tried[symbol] = time.time()
        if q is None:
            raise ValueError("没有 %s 这只的行情，代码对不对？" % symbol)
        return q

    def pf_quote(self, data):
        """交易面板里查一只（代码框里回车、「查询」）：名称、现价、涨跌幅、五档、涨跌停价、这份行情是几点的。
        text 是框里的字（600900、000001、平安银行都行）：一个代码对应好几个的（000001 既是平安银行也是上证指数），
        模拟买卖只做股票和 ETF，挑不是指数的那个。symbol 是已经确定的代码。"""
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        text = str(data.get("text", "")).strip()
        if not text:
            symbol = self._pf_symbol(data)
        else:
            found = [s for s, _ in resolve(text)]
            tradable = [s for s in found if not quotes.is_index(s)]
            if not found:
                raise ValueError("没有找到 %s 这只，检查一下代码" % text)
            if not tradable:
                raise ValueError("%s 是指数，模拟买卖只做股票和 ETF" % text)
            symbol = tradable[0]
        q = self._pf_quote(symbol)
        bids, asks = quotes.book(q)
        up, down = quotes.limits(q)
        return {"symbol": q.symbol, "name": q.name or q.symbol, "price": _num(q.price), "pct": _num(q.pct), "prev": _num(q.prev_close),
                "time": ("%s %s" % (q.date, q.time)).strip(), "bids": bids, "asks": asks, "limitUp": up, "limitDown": down,
                "watching": bool(self.monitor.watching())}

    def _pf_after(self, symbol, known):
        """下单、登记以后：这只是新加进自选的，就像在「自选」页添加了一样，为新来的取一回 K 线、重算一遍
        （不走 changed：小猫不用说“设置已更新”）。"""
        if symbol not in known:
            self.monitor.fetch_new([symbol])
            self.monitor.touch()

    def pf_order(self, data):
        """下一张限价单：先取这只的报价（名字、涨跌停价），交给模拟持仓校验、挂单。不合规矩的它抛 ValueError。"""
        pf = self._need_pf()
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        symbol = self._pf_symbol(data)
        q = self._pf_quote(symbol)
        with self.lock:
            known = {w["symbol"] for w in self.store.watchlist()}
            order = pf.place(symbol, data.get("side"), data.get("price"), data.get("shares"), q)
        self._pf_after(symbol, known)
        return {"pf": self.pf_view(), "order": order}

    def pf_cancel(self, data):
        order = self._need_pf().cancel(str(data.get("id", "")) if isinstance(data, dict) else "")
        return {"pf": self.pf_view(), "order": order}

    def pf_entry(self, data):
        """登记一笔以前买的持仓（成本价、股数、买入日期）。"""
        pf = self._need_pf()
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        symbol = self._pf_symbol(data)
        q = self._pf_quote(symbol)
        with self.lock:
            known = {w["symbol"] for w in self.store.watchlist()}
            pf.entry(symbol, data.get("price"), data.get("shares"), data.get("day"), q)
        self._pf_after(symbol, known)
        return {"pf": self.pf_view()}

    def pf_reset(self, data):
        """重置：清空持仓、挂单、成交，换一笔初始资金。"""
        return {"pf": self._need_pf().reset(data.get("capital") if isinstance(data, dict) else None)}

    def pf_say(self):
        """板块上的「让小猫说一遍」：交给主线程去说（引擎那头的话）。"""
        self._need_pf()
        self.holdings_now.emit()
        return {}

    def quotes(self):
        """页面每隔几秒来取一次：只变的东西。取一次就把"页面还开着"的有效期续上。
        不在盯盘的时段这儿不联网：给的是上回存下的那批报价，外加“数据更新到”几点、下次几点取。"""
        with self.lock:
            watch = self.store.watchlist()
            rules_on = sum(1 for r in (self.store.rules() or []) if isinstance(r, dict) and r.get("enabled", True))
            dirs, shown = self._dirs(), self.store.shown_first(watch)
        self._touch_focus()
        self._reclassify(60)
        # rulesOn：启用了几条规则。行情卡片上“先观望”的为什么跟着它变（一条都没启用就提醒先去添加），所以几秒一次也带着
        return {"quotes": self._quotes(shown, dirs), "market": narrative.market_line(self.monitor),
                "status": self.monitor.status_text(), "monitoring": self.monitor.is_on(),
                "watching": bool(self.monitor.watching()), "dataTime": self.monitor.data_time(), "nextFetch": self.monitor.next_fetch(),
                "rulesOn": rules_on,
                # 每只卡片旁的「AI」标记（正在解读的、有没看过的解读）。不叫 ai：/api/state 里的 ai 是设置卡片那块，
                # 页面每隔几秒把这次的结果并进同一份 state 里，重名会把那块冲掉
                "aiBadges": self.ai.badge([w["symbol"] for w in shown] + ([ai.HOLDINGS] if self.portfolio else [])) if self.ai else {},
                "pf": self.pf_view()}                  # 模拟持仓的市值、盈亏跟着行情变：和卡片一起几秒刷一回

    def focus(self, on):
        """页面露出来的时候说一声：监控关着也要为它拉报价，分档也要现算。"""
        self._touch_focus()
        if on:
            self._reclassify()
        return {}

    # ---------- 行情页的置顶、多股同列的分时线 ----------
    def pin(self, symbol, on):
        """行情页上的置顶。只是排先后变了，不用让引擎重算，也不用让小猫说话。"""
        with self.lock:
            watch = self.store.watchlist()
            if not any(w["symbol"] == symbol for w in watch):
                raise ValueError("自选库里没有 %s" % symbol)
            self.store.pin_symbol(symbol, bool(on))
        return {}

    def minutes(self, symbols):
        """「多股同列」里每只的分时线。盯盘时一分钟内同一只不重复取（quotes.get_minute）；不盯盘的时候为这几只点一次名，
        每只取一回（上一场的分时），没取到的也要等十分钟才再试。全都不通的记在 failed 里，页面上写一句取不到。"""
        if not isinstance(symbols, list) or len(symbols) > MAX_MINUTES:
            raise ValueError("代码列表不对")
        with self.lock:
            watch = {w["symbol"]: w for w in self.store.watchlist()}
        symbols = [s for s in dict.fromkeys(str(s) for s in symbols) if s in watch]
        watching = bool(self.monitor.watching())
        out, failed = {}, []
        for symbol in symbols:
            again = time.time() - self._minute_tried.get(symbol, 0.0) >= quotes.MINUTE_RETRY
            try:
                chart = quotes.get_minute(symbol, fetch=watching or again, permit=not watching)
            except Exception:  # noqa: BLE001 - 取不到就标出来，别挡着别的
                chart = None
            if not watching and again:
                self._minute_tried[symbol] = time.time()
            if chart is None:
                failed.append(symbol)
                continue
            q = self.monitor.last_quotes.get(symbol)
            prev = chart.prev_close if chart.prev_close == chart.prev_close else (q.prev_close if q else float("nan"))
            out[symbol] = {"name": watch[symbol].get("name") or symbol, "date": chart.date, "prev": _num(prev),
                           "points": chart.rows()}
        return {"symbols": out, "failed": failed, "watching": watching}

    # ---------- 方向：自己建的、改过名和颜色的 ----------
    def save_side(self, data):
        """「新方向」，或者给已有的方向改名、换色。存在 settings.json 的 sides 里；规则只记方向的代号，别的都不用动。"""
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        with self.lock:
            settings = self.store.settings()
            sides = rules.upsert_side(rules.load_sides(settings), data)
            settings["sides"] = sides
            self.store.save_settings(settings)
        self.monitor.touch()            # 不走 changed：不用让小猫说"设置已更新"，重算一遍分档和说法就行
        return {"sides": self.state()["sides"]}

    def delete_side(self, sid):
        """删掉一个自己建的方向。内置的三个不能删；还有规则在用它的时候也不能（原因原样告诉页面）。"""
        with self.lock:
            settings = self.store.settings()
            sides = rules.remove_side(rules.load_sides(settings), str(sid), self.store.rules() or [])
            settings["sides"] = sides
            settings["expressions"] = {k: v for k, v in (settings.get("expressions") or {}).items() if k != sid}
            self.store.save_settings(settings)
        self.monitor.touch()
        self.faces_changed.emit()
        return {"sides": self.state()["sides"]}

    # ---------- 行情卡片下面的“信号历史” ----------
    def history(self, symbol, range_="all", page="0"):
        """某一只自选被提醒过的信号（data/alerts.json 的 history，新的在前），按时段筛、一页一页给。
        记的只是小猫提醒过的（含大跌提醒）；没提醒过的不在里面。只在点开的时候读文件，不跟着 /api/quotes 那几秒一次的刷新走。"""
        if not isinstance(symbol, str) or not re.fullmatch(r"[a-z]{2}\d{6}", symbol):
            raise ValueError("代码不对")
        if range_ not in HISTORY_RANGES:
            raise ValueError("没有这个时段")
        page = str(page)
        if not page.isdigit() or len(page) > 4:
            raise ValueError("页码不对")
        page = int(page)
        with self.lock:
            watch = self.store.watchlist()
            records = self.store.alerts()["history"]
            dirs = rules.Directions(rules.load_sides(self.store.settings()))
        found = [r for r in records if isinstance(r, dict) and r.get("symbol") == symbol]
        today = dt.date.today()
        since = {"today": today, "week": today - dt.timedelta(days=today.weekday()), "month": today.replace(day=1)}.get(range_)
        if since:                                   # 按提醒的那一刻算（老记录没有的话按信号那根 K 线的日子）
            found = [r for r in found if str(r.get("time") or r.get("date") or "")[:10] >= since.isoformat()]
        return {"symbol": symbol, "name": next((w.get("name") or symbol for w in watch if w["symbol"] == symbol), symbol),
                "range": range_, "page": page, "total": len(found), "more": (page + 1) * HISTORY_PAGE < len(found),
                "items": [self._history_row(r, dirs) for r in found[page * HISTORY_PAGE:(page + 1) * HISTORY_PAGE]]}

    @staticmethod
    def _history_row(record, dirs=None):
        """一条提醒记录给页面看的几样：几点提醒的（“12-11 09:33”）、哪一档（现在叫什么、什么颜色）、哪条信号（带周期）、是不是盘中未确认。
        老记录里方向还叫 watch 的，就是现在的准备入场；自己建的方向后来删了的，照“信号”说。"""
        dirs = dirs or rules.DEFAULT
        side = rules.LEGACY_SIDES.get(record.get("side"), record.get("side"))
        when = str(record.get("time") or "")
        return {"time": when[5:16] if when[:4] == dt.date.today().isoformat()[:4] else when[:16],
                "side": side, "label": dirs.labels.get(side) or SIDE_TEXT.get(side, "信号"),
                "color": dirs.colors.get(side), "pending": record.get("stage") == "盘中",
                "text": str(record.get("rule") or "") + ("（%s）" % record["scope"] if record.get("scope") else "")}

    def _touch_focus(self):
        self._focus_at = time.time()
        self.monitor.web_focus_until = self._focus_at + FOCUS_SECONDS

    def _reclassify(self, min_gap=0):
        """监控关着的时候引擎不会自己重算：页面开着的话替它算一遍分档和"最新信号"，只刷新不提醒。"""
        if self.monitor.is_on() or self._classifying or time.time() - self._classified_at < min_gap:
            return
        self._classifying, self._classified_at = True, time.time()

        def run():
            try:
                self.monitor.evaluate(announce=False)
            except Exception as e:  # noqa: BLE001 - 断网之类：页面下一轮再来
                self.log("行情页重算出错：%s" % e)
            finally:
                self._classifying = False

        threading.Thread(target=run, daemon=True, name="webui-reclassify").start()

    # ---------- 自选 ----------
    def resolve_symbols(self, text):
        """输入的代码对应哪些标的：只有一个结果的直接给，有好几个的列出来让页面点选，没找到的也报出来。"""
        out = {"single": [], "multi": [], "missing": []}
        for token in text.replace(",", " ").replace("，", " ").replace(";", " ").replace("；", " ").split():
            try:
                matches = resolve(token)
            except Exception as e:  # noqa: BLE001 - 断网之类，和面板一样：出错就停
                raise ValueError("查询 %s 的时候出错：%s" % (token, e))
            if not matches:
                out["missing"].append(token)
            elif len(matches) == 1:
                out["single"].append(list(matches[0]))
            else:
                out["multi"].append({"token": token, "candidates": [list(m) for m in matches]})
        return out

    def add_symbols(self, items):
        if not isinstance(items, list) or not all(isinstance(x, list) and len(x) == 2 for x in items):
            raise ValueError("要添加的自选格式不对")
        items = [(str(symbol), str(name)) for symbol, name in items]
        with self.lock:
            known = {w["symbol"] for w in self.store.watchlist()}
            self.store.add_symbols(items)
        added = [symbol for symbol, _ in items if symbol not in known]
        if added:
            self.monitor.fetch_new(added)            # 就算现在不是取数的时段，也为新来的取一回
        self.changed.emit()
        return {}

    def remove_symbol(self, symbol):
        with self.lock:
            self.store.remove_symbol(str(symbol))
        self.changed.emit()
        return {}

    # ---------- 指标 ----------
    def set_indicators(self, names):
        """「指标」页勾了哪些指标。这儿没勾的指标不用，「提醒」页里也就没有它：刚取消勾选的，它在「提醒」页里的勾选不跟着回来。"""
        if not isinstance(names, list):
            raise ValueError("指标列表格式不对")
        with self.lock:
            data = self.store.settings()
            was = indicators.shown_list(data)
            data["indicators"] = [n for n in dict.fromkeys(str(n) for n in names) if n in self.store.library()]
            indicators.after_shown_change(data, was)     # 「提醒」页的勾选只认「指标」页勾着的：刚勾上的指标默认不提醒
            self.store.save_settings(data)
        self.changed.emit()
        return {}

    def save_indicator(self, data):
        name, source = str(data.get("name", "")).strip(), str(data.get("source", ""))
        old = data.get("old") or None
        with self.lock:
            library = self.store.library()
            if not name:
                raise ValueError("给指标起个名字。")
            if name != old and name in library:
                raise ValueError("已经有一个叫「%s」的指标了。" % name)
            try:
                indicators.check_source(name, source, library)
            except FormulaError as e:
                raise ValueError("%s\n支持的函数可以在 formula_lang/funcs.py 的 FUNCS 里查。" % e)
            self.store.save_user_indicator(name, source, str(data.get("desc", "")).strip())
            if old and old != name:
                self.store.delete_user_indicator(old)
                self._rename_alert(old, name)         # 改了名字：它在「指标」页、「提醒」页里的勾选跟着走
        self.changed.emit()
        return {}

    def delete_indicator(self, name):
        with self.lock:
            if str(name) in self.store.user_indicators():
                self.store.delete_user_indicator(str(name))
                self._rename_alert(str(name), None)
        self.changed.emit()
        return {}

    def _rename_alert(self, old, new):
        """指标改了名字（删掉的时候 new 是 None）：它在「提醒」页、「指标」页里的勾选跟着走。"""
        settings = self.store.settings()
        changed = False
        for key in ("alertIndicators", "indicators"):
            names = settings.get(key)
            if isinstance(names, list) and old in names:
                settings[key] = [n for n in names if n != old] + ([new] if new else [])
                changed = True
        if changed:
            self.store.save_settings(settings)

    def trial_indicator(self, name, symbol):
        """在一个指标上试算：最新的输出值，和每个信号最近的日期。按现在的做法算，一个周期一组。"""
        return self._trial(name, symbol, lambda: self.monitor.trial_indicator(name, symbol))

    # ---------- 规则 ----------
    def expression(self, conds, combine):
        if not isinstance(conds, list):
            raise ValueError("条件格式不对")
        try:
            return {"expr": rules.expr_from_conditions(conds, combine) if conds else ""}
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError("条件格式不对：%s" % e)

    def validate_rule(self, rule):
        if not isinstance(rule, dict):
            raise ValueError("规则格式不对")
        with self.lock:
            library = self.store.library()
            dirs = self._dirs()
        errors = rules.validate(rule, library, dirs)
        if not str(rule.get("name", "")).strip():                    # 引擎说的是"规则还没有名字"，换成更具体的一句
            errors = ["给规则起个名字"] + [e for e in errors if e != "规则还没有名字"]
        return {"errors": errors}

    def save_rule(self, rule, index):
        if not isinstance(rule, dict):
            raise ValueError("规则格式不对")
        errors = self.validate_rule(rule)["errors"]
        if errors:
            raise ValueError("\n".join(errors))
        with self.lock:
            rule_list = self.store.rules() or []
            index = int(index)
            if 0 <= index < len(rule_list):
                rule.setdefault("enabled", rule_list[index].get("enabled", True))    # 改内容不动"启不启用"
                rule_list[index] = rule
            else:
                rule.setdefault("enabled", True)
                rule_list.append(rule)
            self.store.save_rules(rule_list)
        self.changed.emit()
        return {}

    def toggle_rule(self, index, on):
        """只改一条规则启不启用，不动它的内容（内容有问题的规则也照样能停用）。"""
        with self.lock:
            rule_list = self.store.rules() or []
            index = int(index)
            if not 0 <= index < len(rule_list):
                raise ValueError("没有第 %d 条规则" % (index + 1))
            rule_list[index]["enabled"] = bool(on)
            self.store.save_rules(rule_list)
        self.changed.emit()
        return {}

    def delete_rule(self, index):
        with self.lock:
            rule_list = self.store.rules() or []
            if 0 <= int(index) < len(rule_list):
                rule_list.pop(int(index))
                self.store.save_rules(rule_list)
        self.changed.emit()
        return {}

    def trial_rule(self, rule, symbol):
        """一条规则最近几次成立在哪天，最新这根 K 线上成不成立。没起名字的草稿也能试。按现在的做法算。"""
        if not isinstance(rule, dict):
            raise ValueError("规则格式不对")
        errors = [e for e in rules.validate(rule, self.store.library(), self._dirs()) if not e.startswith("规则还没有名字")]
        if errors:
            raise ValueError("\n".join(errors))
        return self._trial(None, symbol, lambda: self.monitor.trial_rule(rule, symbol))

    # ---------- 「总信号」：换一个做法，或者点了刷新 ----------
    def set_mode(self, data):
        """「总信号」里选了下拉框（mode），或者点了刷新（refresh）。引擎存下来、马上重算一遍，小猫播报一段汇总。
        监控关着的话引擎不会自己重算：这儿替它算一遍，行情里的档马上换成新做法的。"""
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        mode = self.monitor.set_mode(str(data.get("mode", "")), bool(data.get("refresh")))
        if not self.monitor.is_on():
            self._classified_at = 0.0
            self._reclassify()
        return {"mode": mode, "modes": [[m[0], m[1], m[3]] for m in periods.MODES]}

    # ---------- 监控开关 ----------
    def set_monitoring(self, on):
        self.toggle_monitor.emit(bool(on))      # 真正去改的是主线程里的 PetApp.set_monitoring
        return {"monitoring": bool(on)}

    # ---------- 「提醒」页 ----------
    def _save_settings(self, fields):
        with self.lock:
            settings = self.store.settings()
            settings.update(fields)
            self.store.save_settings(settings)

    def save_remind(self, data):
        """三个滑条和唠嗑开关。只改传来的那几项；不在档位里的值不收。存了就让引擎马上按新设置算一遍。"""
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        fields = {}
        for key, name, steps in (("check", "checkSeconds", CHECK_STEPS), ("repeat", "repeatDays", REPEAT_STEPS),
                                 ("closedChat", "closedChatMinutes", CLOSED_CHAT_STEPS)):
            if key in data:
                value = data[key]
                if step(value, steps, None) is None:
                    raise ValueError("这个间隔不在档位里：%r" % (value,))
                fields[name] = value
        if "chat" in data:
            fields["chat"] = bool(data["chat"])
        holdings = {}                              # 持仓盈亏提醒的开关、间隔：存在模拟持仓那儿，它自己校验
        if "holdings" in data:
            holdings["on"] = data["holdings"]
        if "holdingsMinutes" in data:
            holdings["minutes"] = data["holdingsMinutes"]
        if not fields and not holdings:
            raise ValueError("没有要改的设置")
        if holdings:
            self._need_pf().set_remind(holdings)
        if fields:
            self._save_settings(fields)
        self.monitor.touch()            # 不走 changed：不用让小猫说"设置已更新"
        return {"remind": self.remind()}

    def save_face(self, kind, action):
        """哪一档情况做哪个表情。自己建的方向也算（「新方向」建了以后，这里就多一行）。"""
        if kind not in kurocat.FACES and kind not in self._dirs().custom:
            raise ValueError("没有这一档：%s" % kind)
        if action not in EXPRESSIONS:
            raise ValueError("小猫没有这个表情：%s" % action)
        with self.lock:
            settings = self.store.settings()
            settings["expressions"] = dict(self._faces(settings), **{kind: action})
            self.store.save_settings(settings)
        self.faces_changed.emit()       # 小猫马上换成平时该有的神情
        return {"remind": self.remind()}

    def try_face(self, action):
        """让小猫示范一个表情。"""
        if action not in EXPRESSIONS:
            raise ValueError("小猫没有这个表情：%s" % action)
        self.face.emit(action)
        return {}

    def _save_alert_indicators(self, names):
        settings = self.store.settings()
        settings["alertIndicators"] = names
        self.store.save_settings(settings)

    def set_alert_indicators(self, names):
        """「提醒」页勾了“一出信号就提醒”的指标。公式有问题的不收，告诉页面为什么；「指标」页没勾的也不收（那儿没勾的指标不用）。"""
        if not isinstance(names, list):
            raise ValueError("指标列表格式不对")
        with self.lock:
            library = self.store.library()
            shown = indicators.shown_list(self.store.settings())
            picked = []
            for name in dict.fromkeys(str(n) for n in names):
                if name not in library or name not in shown:
                    continue
                try:
                    indicators.check_source(name, library[name]["source"], library)
                except FormulaError as e:
                    raise ValueError("「%s」的公式有问题，先到「指标」页改好再勾它：%s" % (name, e))
                picked.append(name)
            self._save_alert_indicators(picked)
        self.monitor.touch()
        return {"remind": self.remind()}

    def set_autostart(self, on):
        """真正去改注册表的是主线程里的 pet.set_autostart；页面过一下再来看现在的状态。"""
        self.autostart.emit(bool(on))
        return {}

    # ---------- 「提醒」页里的取数和提醒时段 ----------
    def sources_state(self):
        """名单里每个源：勾没勾、最近一次通没通、今天用了多少次（见 sources.status）。"""
        return sources.status()

    def schedule_state(self):
        """取数和提醒的时段设置，外加算出来的钟点：盘前提醒几点、盘后复盘几点。"""
        plan = self.monitor.schedule()
        return dict(plan, preTime=schedule.pre_time(plan).strftime("%H:%M"), postTime=schedule.post_time(plan).strftime("%H:%M"),
                    max=schedule.MINUTES_MAX)

    def _save_sources(self, entries):
        """名单存进 settings.json（内置的只记代号和勾没勾，自己加的连地址一起），交给轮动，让引擎按新的马上重算一遍。
        调用它的拿着 self.lock：读名单、改、存盘要一口气做完。"""
        keys = lambda e: ("id", "on") if e["builtin"] else ("id", "kind", "name", "quote", "kline", "on")  # noqa: E731
        data = self.store.settings()
        data["sources"] = [{k: e[k] for k in keys(e)} for e in entries]
        self.store.save_settings(data)
        self.monitor.touch()            # 不走 changed：不用让小猫说"设置已更新"
        return {"sources": self.sources_state()}

    def toggle_source(self, id, on):
        with self.lock:
            entries = sources.current()
            entry = next((e for e in entries if e["id"] == id), None)
            if entry is None:
                raise ValueError("名单里没有这个源")
            entry["on"] = bool(on)
            return self._save_sources(entries)

    def delete_source(self, id):
        """从名单里删掉。内置的删了还能「恢复内置源」；自己加的删了得重新填。"""
        with self.lock:
            entries = sources.current()
            if not any(e["id"] == id for e in entries):
                raise ValueError("名单里没有这个源")
            return self._save_sources([e for e in entries if e["id"] != id])

    def add_source(self, data):
        """自己加一个源：格式 + 行情地址 / K 线地址（至少填一个）。地址不像话的，原因原样告诉页面。"""
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        with self.lock:
            return self._save_sources(sources.add(sources.current(), str(data.get("kind", "")), str(data.get("name", "")),
                                                   str(data.get("quote", "")), str(data.get("kline", ""))))

    def restore_sources(self):
        """删掉的内置源按默认的勾选状态放回来。"""
        with self.lock:
            return self._save_sources(sources.restore(sources.current()))

    def test_source(self, data):
        """「测一下」：拿上证指数试这种格式的两个地址各通不通。只是试，不改名单、不算进轮动。"""
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        kind = str(data.get("kind", ""))
        if kind not in dict(sources.KINDS):
            raise ValueError("没有这种格式")
        return sources.probe(kind, str(data.get("quote", "")), str(data.get("kline", "")))

    def save_schedule(self, data):
        """「提醒」页里的取数和提醒时段。引擎校验、存盘，马上按新的算一遍；不像话的抛 ValueError。"""
        if not isinstance(data, dict):
            raise ValueError("请求格式不对")
        self.monitor.set_schedule(data)
        return {"schedule": self.schedule_state()}

    def quit(self):
        self.quit_app.emit()
        return {}

    # ---------- 共用 ----------
    def _trial(self, name, symbol, build):
        """取这只标的的 K 线算一遍（按现在的做法，见 monitor.trial_rule / trial_indicator）。
        算不出来（公式有问题、断网）原样把原因告诉页面。"""
        with self.lock:
            watch = {w["symbol"]: w for w in self.store.watchlist()}
            library = self.store.library()
        if symbol not in watch:
            raise ValueError("自选库里没有这只，先加进去。")
        if name and name not in library:
            raise ValueError("指标广场里没有「%s」" % name)
        data = build()
        data.setdefault("kind", "indicator" if name else "rule")
        data["symbol"] = symbol
        data["name"] = watch[symbol].get("name") or symbol
        return data


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 上开了 SO_REUSEADDR 两个服务能绑同一个端口（谁应答看运气），保持 False 报出来；
    # macOS/Linux 上它只允许复用 TIME_WAIT 连接，引擎重启才能马上绑回原端口（不会让两个服务同时监听）。
    allow_reuse_address = sys.platform != "win32"

    def handle_error(self, request, client_address):
        """菜单关了的时候浏览器会把还连着的几条线掐断，这不算错；别的错记一条日志，别刷一屏调用栈。"""
        error = sys.exc_info()[1]
        if not isinstance(error, (ConnectionError, TimeoutError)):
            self.owner.log("网页服务出错：%r" % error)


class Handler(BaseHTTPRequestHandler):
    server_version = "THSWeb/1.0"
    protocol_version = "HTTP/1.1"
    timeout = 30                   # 空着的连接过半分钟自己断掉

    def log_message(self, *_):     # 默认往 stderr 写访问日志；后台运行时没有控制台，不要它
        pass

    # ---------- 应答 ----------
    def _send(self, status, body, content_type, origin=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")      # 页面文件改了马上生效，不用重开程序
        if origin in ORIGINS:                              # 跨来源的 fetch 要有这一行才读得到应答
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status=200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", self.headers.get("Origin"))

    def _allowed(self, path):
        """Host 必须是本机的这个端口（防 DNS 重绑定）。/api/… 必须来自 KuroCat 的菜单页面；
        页面文件可以没有来源（脚本标签取文件时不带 Origin），但带了就得是我们认的那几个。"""
        port = self.server.server_address[1]
        if self.headers.get("Host", "").lower() not in ("127.0.0.1:%d" % port, "localhost:%d" % port):
            return False
        origin = self.headers.get("Origin")
        site = self.headers.get("Sec-Fetch-Site", "").lower()
        if path.startswith("/api/"):
            if origin in ORIGINS:
                return site in ("", "none", "cross-site", "same-site", "same-origin")
            # 同源页面的 GET fetch 不带 Origin（老 WebKit 也可能不带 Sec-Fetch-Site）：
            # /api/ 的 GET 全是只读的（行情、状态、历史），允许同源/无标记；POST 仍必须有认得出来的 Origin。
            if origin is None and self.command == "GET":
                return site in ("", "same-origin")
            return False
        return (origin is None or origin in ORIGINS) and site in ("", "none", "cross-site", "same-site", "same-origin")

    # ---------- 请求 ----------
    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/health":
            return self._json({"ok": True, "name": "ths-signal-webui", "version": 2})
        if not self._allowed(path):
            return self._json({"ok": False, "error": "不答应这个来源的请求"}, 403)
        if path in FILES:
            try:
                body = (WEB_DIR / FILES[path][0]).read_bytes()
            except OSError as e:
                return self._json({"ok": False, "error": "读不到页面文件：%s" % e}, 500)
            return self._send(200, body, FILES[path][1], self.headers.get("Origin"))
        owner = self.server.owner
        if path == "/api/state":
            return self._run(owner.state)
        if path == "/api/quotes":
            return self._run(owner.quotes)
        if path == "/api/history":
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            return self._run(lambda: owner.history(query.get("symbol", [""])[0], query.get("range", ["all"])[0], query.get("page", ["0"])[0]))
        if path == "/api/minutes":
            # 「多股同列」的分时线：?symbols=sh600900,sz000425
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            return self._run(lambda: owner.minutes([s for s in query.get("symbols", [""])[0].split(",") if s]))
        if path == "/api/ai/results":
            # 某一只今天的 AI 解读：?symbol=sh600519
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            return self._run(lambda: owner.ai_results(query.get("symbol", [""])[0]))
        self._json({"ok": False, "error": "没有这个地址：%s" % path}, 404)

    def do_OPTIONS(self):
        """fetch 发 JSON 之前浏览器会先问一声。"""
        if not self._allowed("/api/"):
            return self._json({"ok": False, "error": "不答应这个来源的请求"}, 403)
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin"))
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = -1
        if not self._allowed(path):
            return self._refuse(403, {"ok": False, "error": "不答应这个来源的请求"}, length)
        if not 0 <= length <= MAX_BODY:
            return self._refuse(413, {"ok": False, "error": "请求太大或者没有长度"}, max(length, 0))
        owner = self.server.owner
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("要一个 JSON 对象")
        except ValueError as e:
            return self._json({"ok": False, "error": "请求的内容不是合法的 JSON：%s" % e}, 400)
        if path == "/api/watchlist/resolve":
            return self._run(lambda: owner.resolve_symbols(str(data.get("text", ""))))
        if path == "/api/watchlist/add":
            return self._run(lambda: owner.add_symbols(data.get("items")))
        if path == "/api/watchlist/remove":
            return self._run(lambda: owner.remove_symbol(data.get("symbol")))
        if path == "/api/watchlist/pin":
            return self._run(lambda: owner.pin(str(data.get("symbol", "")), data.get("on", True)))
        if path == "/api/sides/save":
            return self._run(lambda: owner.save_side(data.get("side")))
        if path == "/api/sides/delete":
            return self._run(lambda: owner.delete_side(data.get("id")))
        if path == "/api/indicators/enabled":
            return self._run(lambda: owner.set_indicators(data.get("names")))
        if path == "/api/indicators/save":
            return self._run(lambda: owner.save_indicator(data))
        if path == "/api/indicators/delete":
            return self._run(lambda: owner.delete_indicator(data.get("name")))
        if path == "/api/trial/indicator":
            return self._run(lambda: owner.trial_indicator(str(data.get("name", "")), str(data.get("symbol", ""))))
        if path == "/api/expr":
            return self._run(lambda: owner.expression(data.get("conds"), data.get("combine", "all")))
        if path == "/api/rules/validate":
            return self._run(lambda: owner.validate_rule(data.get("rule")))
        if path == "/api/rules/save":
            return self._run(lambda: owner.save_rule(data.get("rule"), data.get("index", -1)))
        if path == "/api/rules/toggle":
            return self._run(lambda: owner.toggle_rule(data.get("index"), data.get("on")))
        if path == "/api/rules/delete":
            return self._run(lambda: owner.delete_rule(data.get("index")))
        if path == "/api/trial/rule":
            return self._run(lambda: owner.trial_rule(data.get("rule"), str(data.get("symbol", ""))))
        if path == "/api/mode":
            return self._run(lambda: owner.set_mode(data))
        if path == "/api/monitor":
            return self._run(lambda: owner.set_monitoring(data.get("on")))
        if path == "/api/remind":
            return self._run(lambda: owner.save_remind(data))
        if path == "/api/remind/face":
            return self._run(lambda: owner.save_face(str(data.get("kind", "")), str(data.get("action", ""))))
        if path == "/api/remind/try":
            return self._run(lambda: owner.try_face(str(data.get("action", ""))))
        if path == "/api/remind/indicators":
            return self._run(lambda: owner.set_alert_indicators(data.get("names")))
        if path == "/api/remind/turnover":
            return self._run(lambda: owner.save_turnover(data.get("value")))
        if path == "/api/remind/bubble":
            return self._run(lambda: owner.save_bubble(str(data.get("kind", "")), str(data.get("tone", ""))))
        if path == "/api/settings/explain":
            return self._run(lambda: owner.save_explain(data.get("on")))
        if path == "/api/ai/settings":
            return self._run(lambda: owner.ai_settings(data))
        if path == "/api/ai/ask":
            return self._run(lambda: owner.ai_ask(data))
        if path == "/api/ai/test":
            return self._run(owner.ai_test)
        if path == "/api/ai/holdings":
            return self._run(owner.ai_holdings)
        if path == "/api/portfolio/quote":                 # 模拟持仓：交易面板里查一只的行情、五档
            return self._run(lambda: owner.pf_quote(data))
        if path == "/api/portfolio/order":
            return self._run(lambda: owner.pf_order(data))
        if path == "/api/portfolio/cancel":
            return self._run(lambda: owner.pf_cancel(data))
        if path == "/api/portfolio/entry":
            return self._run(lambda: owner.pf_entry(data))
        if path == "/api/portfolio/reset":
            return self._run(lambda: owner.pf_reset(data))
        if path == "/api/portfolio/say":
            return self._run(owner.pf_say)
        if path == "/api/sources/toggle":
            return self._run(lambda: owner.toggle_source(str(data.get("id", "")), data.get("on")))
        if path == "/api/sources/delete":
            return self._run(lambda: owner.delete_source(str(data.get("id", ""))))
        if path == "/api/sources/add":
            return self._run(lambda: owner.add_source(data))
        if path == "/api/sources/restore":
            return self._run(lambda: owner.restore_sources())
        if path == "/api/sources/test":
            return self._run(lambda: owner.test_source(data))
        if path == "/api/schedule":
            return self._run(lambda: owner.save_schedule(data))
        if path == "/api/autostart":
            return self._run(lambda: owner.set_autostart(data.get("on")))
        if path == "/api/quit":
            return self._run(lambda: owner.quit())
        if path == "/api/focus":
            return self._run(lambda: owner.focus(data.get("on")) or {})
        self._json({"ok": False, "error": "没有这个地址：%s" % path}, 404)

    def _refuse(self, status, payload, length):
        """回一个拒绝的应答，然后把请求体读掉再收连接。
        留着它不读就关，Windows 会发一个复位包，把刚回的应答也从浏览器那边冲掉：
        实测五次里有一次，对方收到的是"连接被中止"，或者干脆等到超时。"""
        self.close_connection = True
        self._json(payload, status)
        try:
            self.connection.settimeout(0.5)
            while length > 0:
                chunk = self.rfile.read(min(length, 65536))
                if not chunk:
                    break
                length -= len(chunk)
        except (OSError, ValueError):        # 对方没把说好的那么多发来：等一小会儿就算了
            pass

    def _run(self, fn):
        """一件事做完了回 {"ok": true, …}；出错了把原因原样告诉页面，让它显示红字。"""
        try:
            data = fn()
        except Exception as e:  # noqa: BLE001 - 公式有问题、断网……都是给用户看的一句话
            return self._json({"ok": False, "error": str(e)})
        data = dict(data or {})
        data["ok"] = True
        self._json(data)
