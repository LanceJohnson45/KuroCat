"""AI 解读：出了信号、勾着的指标有异动，或者点了「AI 结合量价解读」，把这一只的指标数值、内置解释、最近几根 K 线
发给一个大模型（OpenAI 兼容的接口；预设了智谱 GLM、DeepSeek、通义千问、Kimi、豆包，也能自定义），让它解读这段数据。

几道防线：提示词里写明只解释数据、不预测涨跌、不给买卖建议；每天最多调用 LIMIT 次；开关默认关着，填了密钥、
打开开关才生效；小猫说的时候角标是「AI 解读」，末尾的风险提示是我们自己加的（narrative.RISK），不管它回什么。
只发这一只的行情和指标数值。密钥明文存在本机 data/settings.json 的 ai 里，给页面的永远只有末四位。
调用在后台线程里排队做，不挡监控、不挡页面；结果存 data/ai.json（只留当天的），页面隔几秒来看一眼。
"""
import datetime as dt
import json
import os
import queue
import re
import threading
import time

import explain
import indicators
import narrative
import net
import periods
import rules
from formula_lang import FormulaError
from net import HttpError

PRESETS = (
    # (代号, 名字, 接口地址, 默认的模型)。地址末尾不带 /chat/completions 也行，发的时候补上（endpoint）
    ("zhipu", "智谱 GLM", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"),
    ("deepseek", "DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat"),
    ("qwen", "通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-turbo"),
    ("kimi", "Kimi", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    ("doubao", "豆包", "https://ark.cn-beijing.volces.com/api/v3", "doubao-1-5-lite-32k-250115"),
    ("custom", "自定义", "", ""),
)
FEEDS = {"signal": "出了买入、准备入场、减仓和自己建的方向的信号时", "indicator": "勾了要提醒的指标出了信号时",
         "holdings": "每天收盘总结以后分析一遍模拟持仓"}       # 「设置」页 AI 开关下面的三个分开关：哪几种情况自动叫 AI
DEFAULTS = {"on": False, "preset": "zhipu", "url": PRESETS[0][2], "model": PRESETS[0][3], "key": "",
            "feeds": {"signal": True, "indicator": True, "holdings": True}}
HOLDINGS = "portfolio"         # 持仓分析在解读记录里算哪一只：用它当“代码”
LIMIT = 100                   # 每天最多调用这么多次（提醒触发的、按钮的、「测一下」的都算）
KEEP = 60                     # data/ai.json 里留最近多少条解读
BARS = 12                     # 提示词里带最近几根 K 线
SAY_MAX, WINDOW = 3, 600      # 小猫说 AI 解读：WINDOW 秒内最多 SAY_MAX 段，其余的只在页面上看
SAY_SECONDS = 40              # 一段 AI 解读在头顶上停多久
WAIT_QUIET = 135              # 解读回来了、提醒的气泡（或者一段定时播报，config.ini 里默认 120 秒）还没说完：最多等这么久再说
TIMEOUT = 40                  # 等大模型回话，最多这么多秒
KINDS = {"auto": "出了提醒", "volume": "结合量价", "holdings": "持仓分析"}      # 三种解读：来了提醒自动的 / 点了按钮的 / 分析整个模拟持仓的
SYSTEM = (
    "你是一个只看技术面的行情分析助手，帮一位普通投资者读懂他关注的某只股票此刻的指标数据。\n"
    "规则：\n"
    "1. 只根据给出的数据解读：各指标此刻在什么位置、说明什么，最近的价格走势和量价关系是怎样的。\n"
    "2. 不预测之后的涨跌，不给买入、卖出、加仓、减仓这类操作建议，不说“看好”“看空”。\n"
    "3. 不编造数据里没有的东西：消息面、基本面、资金流向、新闻都不要提。\n"
    "4. 数据不够或者互相矛盾时，照实说不确定。\n"
    "5. 用简体中文，口语一点，分 2 到 3 条短句，总共不超过 150 个字；不用 Markdown，不用标题和星号。"
)
DISCLAIMERS = ("股市有风险", "入市需谨慎", "不构成投资建议", "投资有风险")     # 模型自己加的声明：我们另有一句，它写的这句不念
SYSTEM_HOLDINGS = SYSTEM.replace("他关注的某只股票此刻的指标数据", "他模拟持仓里的几只股票此刻的指标数据和整个持仓的盈亏")


class Failure(Exception):
    """这次解读没成：str() 里是一句给人看的原因。"""


# ---------- 和大模型说话 ----------

def endpoint(url):
    """接口地址补全：没写 /chat/completions 的补上。"""
    url = (url or "").strip().rstrip("/")
    return url if url.endswith("/chat/completions") else url + "/chat/completions"


def _why(status, body):
    """服务端拒绝的时候，它说的原因翻成一句人话。"""
    message = body.strip()
    try:
        message = str(json.loads(body).get("error", {}).get("message") or message)
    except (ValueError, AttributeError):
        pass
    tail = "：%s" % message[:120] if message else ""
    if status in (401, 403):
        return "密钥不对，或者这个账号没有权限（%d）%s" % (status, tail)
    if status == 404:
        return "接口地址或者模型名不对（404；地址一般到 /v1 为止，也可以带全 /chat/completions）"
    if status == 429:
        return "请求太频繁，或者额度用完了（429）%s" % tail
    if status >= 500:
        return "那边的服务出错了（%d），过一会儿再试%s" % (status, tail)
    return "服务端没答应（%d）%s" % (status, tail)


def chat_completion(url, key, model, messages, timeout=TIMEOUT):
    """发给大模型（OpenAI 兼容的格式），返回它回的正文。密钥不对、模型名不对、连不上……抛 Failure，带着一句人话。"""
    payload = {"model": model, "messages": messages, "temperature": 0.3, "max_tokens": 500, "stream": False}
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    try:
        data = net.post_once(endpoint(url), payload, headers, timeout)
    except HttpError as e:
        raise Failure(_why(e.status, e.body))
    except RuntimeError as e:
        raise Failure("连不上：%s" % e)
    except (OSError, ValueError) as e:
        raise Failure("那边的应答看不懂（%s：%s）" % (type(e).__name__, e))
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise Failure("那边的应答不是 OpenAI 兼容的格式（没有 choices[0].message）")
    text = str(message.get("content") or message.get("reasoning_content") or "").strip()
    if not text:
        raise Failure("它什么都没回")
    return text


def sentences(text, most=3, width=60):
    """模型的回答整理成几句给小猫念：按行和句号切开，去掉序号和 Markdown 的记号、它自己写的声明，太长的截一下；
    不到四个字的不算一句；一次最多念 most 句。"""
    out = []
    for piece in re.split(r"[\n；;]+|[。！？!?]+", str(text or "")):
        piece = re.sub(r"^[\s\d①-⑳一二三四五、.．)）:：\-]+", "", piece).strip(" 　")
        piece = piece.replace("*", "").replace("#", "").strip(" 　")
        if len(piece) < 4 or any(word in piece for word in DISCLAIMERS):
            continue
        out.append("%s。" % (piece if len(piece) <= width else piece[:width] + "…"))
        if len(out) >= most:
            break
    return out


# ---------- 拼提示词 ----------

def _fmt(value):
    """给大模型看的数：很大的（成交量）不带科学计数法，其余留四位有效数字。"""
    return "%.0f" % value if abs(value) >= 1e5 else "%.4g" % value


def bars_text(bars, period):
    """最近几根 K 线，一根一行：日期 开 高 低 收 成交量(手) 涨跌幅。"""
    rows = []
    for i in range(max(1, len(bars) - BARS), len(bars)):
        bar, prev = bars[i], bars[i - 1]
        pct = (bar.close / prev.close - 1) * 100 if prev.close else float("nan")
        rows.append("%s %s %s %s %s %s %s" % (
            periods.bar_text(bar.date, period), _fmt(bar.open), _fmt(bar.high), _fmt(bar.low), _fmt(bar.close),
            _fmt(bar.volume), "%+.2f%%" % pct if pct == pct else "-"))
    return "\n".join(rows)


def readings(names, ev, day_ev, flags, period):
    """每个指标此刻的样子：[(指标, “DIF -0.325、DEA -0.228”, 内置解释, 是不是按日线读的)]。
    数值是各条输出线在最新一根 K 线上的（结果是真是假的信号线不算）；内置指标再带一句它此刻说明什么（explain.reading）。
    换手率、量比、成交额只有日线上有数：从日线那套读，其余按 period 那套。"""
    out = []
    for ind in dict.fromkeys(names):
        daily = ind in indicators.BASIC_SET
        source = day_ev if daily else ev
        if source is None or ind not in source.library:
            continue
        try:
            signals = source.result(ind).signals
            outputs = [(name, value) for name, value in indicators.latest_outputs(source, ind) if name not in signals]
        except FormulaError:
            continue
        if not outputs:
            continue
        t = dict(("%s.%s" % (ind, name), value) for name, value in outputs)
        t["close"] = float(source.bars.close[-1])
        out.append((ind, "、".join("%s %s" % (name, _fmt(value)) for name, value in outputs[:8]),
                    explain.reading(ind, t, flags, "day" if daily else period), daily and period != "day"))
    return out


def volume_text(day_bars, day_ev, flags):
    """「结合量价」多带的一块（都按日线）：几条均量、最新一根的量是均量的几倍、近几日量能的变化、换手率、成交额、量比。
    日线不够 21 根，或者里面有没数的，就是空串。"""
    vols = [bar.volume for bar in day_bars]
    if len(vols) < 21 or not all(v == v and v > 0 for v in vols[-21:]):
        return ""
    mean = lambda n: sum(vols[-n:]) / n                                  # noqa: E731
    changes = ["%s %.1f 倍" % (day_bars[i].date[5:], vols[i] / (sum(vols[i - 5:i]) / 5))
               for i in range(len(vols) - BARS, len(vols))]
    parts = ["5 日均量 %s、10 日均量 %s、20 日均量 %s（手）" % (_fmt(mean(5)), _fmt(mean(10)), _fmt(mean(20))),
             "最新一根的成交量是 5 日均量的 %.1f 倍" % (vols[-1] / mean(5)),
             "最近 %d 根每根的量 ÷ 前 5 根均量：%s" % (len(changes), "、".join(changes))]
    t = {"close": float(day_bars[-1].close)}
    for ind in indicators.BASIC:
        try:
            t.update(("%s.%s" % (ind, name), value) for name, value in indicators.latest_outputs(day_ev, ind))
        except FormulaError:
            pass
    for ind, word in (("换手率", "换手率 %s%%"), ("成交额", "成交额 %s 亿"), ("量比", "量比 %s")):
        value = t.get("%s.%s" % (ind, ind))
        if value is not None:
            note = explain.reading(ind, t, flags, "day")
            parts.append(word % _fmt(value) + ("（%s）" % note if note else ""))
    return "\n".join(parts)


def user_prompt(name, period, last, forming, alerts, blocks, bars, volume=""):
    """发给大模型的那段数据。last 是最新那根 K 线怎么叫（“2026-12-11”“12-07 当周”）；blocks 是 readings(...) 的结果；
    bars 是 bars_text(...)；volume 是 volume_text(...)，没有就是空串（点了「结合量价」才有）。"""
    lines = ["标的：%s。" % name,
             "按%s算信号，最新一根：%s%s。" % (periods.LABEL[period], last, "，还没走完（盘中未确认）" if forming else "")]
    if alerts:
        lines.append("此刻出的信号 / 提醒：")
        lines += ["- " + text for text in alerts]
    if blocks:
        lines.append("指标数值（最新一根 K 线上的）：")
        for ind, values, note, daily in blocks:
            lines.append("- %s：%s%s%s" % (ind, values, "；" + note if note else "", "（这三项只有日线上有数，按日线）" if daily else ""))
    if bars:
        lines.append("最近几根 K 线（日期 开 高 低 收 成交量[手] 涨跌幅）：")
        lines.append(bars)
    if volume:
        lines.append("量能（按日线）：")
        lines.append(volume)
    lines.append("请结合量能解读这段数据：这些指标此刻说明什么，最近的走势和量价关系是怎样的。" if volume
                 else "请解读这段数据：这些指标此刻说明什么，最近的走势是怎样的。")
    return "\n".join(lines)


def holdings_prompt(view, blocks):
    """「持仓分析」发给大模型的那段数据：资产概况、每一笔持仓（股数、成本、现价、盈亏、今天的盈亏）和它此刻的指标读数。
    不带 K 线（持仓多了太长）。blocks 和 view["positions"] 一只对一只，是 [readings(...) 的结果]。"""
    def pct(x):
        return "%+.2f%%" % x if x is not None else "-"

    lines = ["这是一个模拟持仓（虚拟资金，不是真实账户）。",
             "总资产 %.2f 元，其中现金 %.2f 元、股票市值 %.2f 元；累计盈亏 %+.2f 元（%s），今天的盈亏 %+.2f 元（%s）。"
             % (view["total"], view["cash"], view["market"], view["pnl"], pct(view["pnlPct"]), view["day"], pct(view["dayPct"]))]
    for row, readings_ in zip(view["positions"], blocks):
        lines.append("持仓 %s（%s）：%d 股，其中可卖 %d 股；成本 %.2f，现价 %.2f（今天 %s）；市值 %.2f 元，盈亏 %+.2f 元（%s），"
                     "今天的盈亏 %+.2f 元（%s）。"
                     % (row["name"], row["symbol"], row["shares"], row["available"], row["cost"], row["price"], pct(row["pct"]),
                        row["market"], row["pnl"], pct(row["pnlPct"]), row["day"], pct(row["dayPct"])))
        lines += ["- %s：%s%s" % (ind, values, "；" + note if note else "") for ind, values, note, daily in readings_]
    if not view["positions"]:
        lines.append("现在是空仓。")
    lines.append("请解读这个模拟持仓：结合每只持仓的指标说明它们此刻的状态、今天的盈亏是怎么来的，整个持仓承担着怎样的波动。")
    return "\n".join(lines)


# ---------- 解读这件事：排队、后台线程、存结果 ----------

class Assistant:
    """AI 解读的管家：设置、每日上限、后台线程、结果都在这儿。pet.py 把小猫的几个动作接在 hooks 上
    （thinking 挂“思考中”、say 说一段、quiet 等气泡说完、forget 收掉“思考中”）；webui.py 调 view / save / ask /
    results / test 给页面用。"""

    def __init__(self, store, monitor, cfg=None, log=print, call=None):
        self.store, self.monitor, self.cfg, self.log = store, monitor, cfg, log
        self.call = call or chat_completion        # 真的去连大模型；测试里换成假的
        self.lock = threading.RLock()
        self.queue = queue.Queue()
        self.speech = queue.Queue()                  # 已经问到、等着小猫说的那几段：(几行字, 说完了的记号)
        self.thread, self.speaker, self._stop = None, None, threading.Event()
        self.pending = {}                          # {(代码, auto / volume): 排着的那一件}：同一只同一种只留最新的一件
        self.spoken_at = []                        # 最近小猫说 AI 解读的时刻（WINDOW 秒内最多 SAY_MAX 段）
        self.last_error = ""                       # 最近一次没成的原因（页面上写一句）
        self.thinking = False                      # 小猫头顶此刻挂着“思考中”：挂着就不重复挂（一批提醒同时来好几只的时候）
        self.hooks = {"thinking": None, "say": None, "quiet": None, "forget": None}
        self._data = None                          # data/ai.json 的内容：只有这个对象读写它，读一遍放在内存里

    # ---------- 设置 ----------
    def settings(self):
        """现在的设置（settings.json 的 ai 盖在默认值上）：on、preset、url、model、key、feeds（哪几种情况叫 AI）。"""
        saved = self.store.settings().get("ai")
        saved = saved if isinstance(saved, dict) else {}
        feeds = saved.get("feeds")
        clean = dict(DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS})
        clean["feeds"] = dict(DEFAULTS["feeds"], **{k: bool(v) for k, v in (feeds.items() if isinstance(feeds, dict) else ()) if k in DEFAULTS["feeds"]})
        return clean

    def view(self):
        """给页面的：设置里除了密钥（只说有没有、末四位是什么），今天的用量，哪几只正在解读，最近一次没成的原因。"""
        s = self.settings()
        with self.lock:
            pending, used = sorted(self.pending), self._read()["used"]
        return {"on": bool(s["on"]), "preset": s["preset"], "url": s["url"], "model": s["model"],
                "hasKey": bool(s["key"]), "keyTail": s["key"][-4:] if s["key"] else "",
                "ready": bool(s["key"] and s["url"] and s["model"]),
                "used": used, "limit": LIMIT, "pending": [symbol for symbol, _ in pending], "error": self.last_error,
                "presets": [list(x) for x in PRESETS], "feeds": dict(s["feeds"])}

    def save(self, fields):
        """「设置」页的 AI 卡片存的：on、preset、url、model、key（传了、而且不是空串的才换掉原来的密钥），clearKey 是删掉密钥，
        feeds 是三个分开关（信号、指标、持仓；只换传来的那几个）。选了预设，地址和模型跟着换成那家的（页面上还能手改）。
        不像话的抛 ValueError。"""
        if not isinstance(fields, dict):
            raise ValueError("请求格式不对")
        clean = {}
        if "on" in fields:
            if not isinstance(fields["on"], bool):
                raise ValueError("开关只能是开或者关")
            clean["on"] = fields["on"]
        if "feeds" in fields:
            feeds = fields["feeds"]
            if not isinstance(feeds, dict) or not feeds or set(feeds) - set(DEFAULTS["feeds"]) or not all(isinstance(v, bool) for v in feeds.values()):
                raise ValueError("哪几种情况叫 AI，只能是信号、指标、持仓各自的开或者关")
            clean["feeds"] = dict(self.settings()["feeds"], **feeds)
        if "preset" in fields:
            found = next((p for p in PRESETS if p[0] == str(fields["preset"])), None)
            if found is None:
                raise ValueError("没有这家服务：%s" % fields["preset"])
            clean["preset"] = found[0]
            if found[0] != "custom":
                clean.update(url=found[2], model=found[3])
        for key, label in (("url", "接口地址"), ("model", "模型")):
            if key in fields:
                value = str(fields[key]).strip()
                if key == "url" and value and not re.match(r"^https?://[^\s/]+", value):
                    raise ValueError("%s要以 http:// 或者 https:// 开头" % label)
                clean[key] = value
        if fields.get("clearKey"):
            clean["key"] = ""
        elif isinstance(fields.get("key"), str) and fields["key"].strip():
            clean["key"] = fields["key"].strip()
        with self.lock:
            settings = self.store.settings()
            settings["ai"] = dict(self.settings(), **clean)
            self.store.save_settings(settings)
        return self.view()

    # ---------- 当天的记录（data/ai.json）----------
    def _path(self):
        return os.path.join(self.store.root, "ai.json")

    def _read(self):
        """ai.json 的内容：头一回读进内存，过后就用内存里的。过了一天，用量和记录从头来。调用它的拿着 self.lock。"""
        if self._data is None:
            try:
                with open(self._path(), encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = None
            self._data = data if isinstance(data, dict) else {}
            if not isinstance(self._data.get("results"), list):
                self._data["results"] = []
            if not isinstance(self._data.get("seen"), dict):
                self._data["seen"] = {}
            self._data.setdefault("used", 0)
        if self._data.get("day") != dt.date.today().isoformat():
            self._data.update(day=dt.date.today().isoformat(), used=0, results=[])
        return self._data

    def _write(self):
        """写回 ai.json：先写临时文件再换过去，免得写到一半断电留下半截。"""
        tmp = self._path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(self._data, ensure_ascii=False, indent=1))
        os.replace(tmp, self._path())

    def used(self):
        """今天用了几次（排上的就算，免得连着来一批提醒时冲过上限）。"""
        with self.lock:
            return self._read()["used"]

    def _spend(self):
        """今天还能不能用：能就记上一笔，返回 True。"""
        with self.lock:
            data = self._read()
            if data["used"] >= LIMIT:
                return False
            data["used"] += 1
            self._write()
        return True

    def _refund(self, job):
        """排在队里就被后一件顶掉的那件：它那一笔没用上，退回去。"""
        with self.lock:
            if not job["started"]:
                self._read()["used"] = max(0, self._read()["used"] - 1)
                self._write()

    def badge(self, symbols):
        """行情页每只卡片旁的小「AI」标记：{代码: {"pending": 正在解读, "unread": 有没看过的解读}}。"""
        with self.lock:
            data = self._read()
            seen, pending = data["seen"], {symbol for symbol, _ in self.pending}
        return {symbol: {"pending": symbol in pending,
                         "unread": any(r.get("symbol") == symbol and str(r.get("time", "")) > seen.get(symbol, "") for r in data["results"])}
                for symbol in symbols}

    def results(self, symbol):
        """这一只今天的解读，新的在前，最多 5 条；顺手把它记成“看过了”。pending 是它还排着的几种解读。"""
        with self.lock:
            data = self._read()
            found = [r for r in data["results"] if r.get("symbol") == symbol]
            if found and data["seen"].get(symbol, "") < str(found[0]["time"]):
                data["seen"][symbol] = str(found[0]["time"])
                self._write()
        return {"items": found[:5], "pending": [kind for s, kind in self.pending if s == symbol]}

    # ---------- 排队、后台线程 ----------
    def start(self):
        """后台的两条线程：一条问大模型（一件一件来），一条等小猫头顶空了再说（提醒的气泡先说完，见 _speak）。"""
        if self.thread is None:
            self._stop.clear()
            self.thread = threading.Thread(target=self._run, daemon=True, name="ai")
            self.speaker = threading.Thread(target=self._speak, daemon=True, name="ai-say")
            self.thread.start()
            self.speaker.start()

    def stop(self):
        self._stop.set()

    def alerts(self, alerts):
        """来了一批提醒：出了买入、准备入场、减仓、自己建的方向的信号，或者勾着的指标出了信号，每只各解读一回。当日大跌不算。
        「设置」页的三个分开关里把这一种关了的也不算（信号管规则信号，指标管指标提醒）。
        开关没开、没配好、今天的次数用完了：不解读，也不打扰（不抛错）。"""
        feeds = self.settings()["feeds"]
        groups = {}
        for a in alerts:
            if a["side"] == "drop":
                continue
            event = a["side"] == "event"
            if not feeds["indicator" if event else "signal"]:
                continue
            label = "指标提醒" if event else rules.side_label(a["side"], getattr(self.monitor, "directions", None))
            groups.setdefault(a["symbol"], {"name": a["name"], "items": []})["items"].append("%s：%s" % (label, a["rule"]))
        for symbol, group in groups.items():
            try:                                     # 同一条信号盘中提醒过、收盘又确认：只写一遍
                self.enqueue(symbol, "auto", "、".join(dict.fromkeys(group["items"])))
            except ValueError:
                pass

    def holdings(self, trigger, auto=False):
        """分析一遍模拟持仓：auto 是收盘总结以后自动来的（「设置」页的分开关「持仓」管它，关了就不来）；
        不是 auto 是点了板块上的「AI 持仓分析」（点了就是要点）。返回排上的那一件，或者 None。"""
        if auto and not self.settings()["feeds"]["holdings"]:
            return None
        return self.enqueue(HOLDINGS, "holdings", trigger)

    def enqueue(self, symbol, kind, trigger):
        """排一件解读：kind 是 "auto"（来了提醒）或者 "volume"（点了「AI 结合量价解读」）。开关没开、没配好、今天的次数
        用完了就不排，原因抛 ValueError。排上就算进了今天的次数，“思考中”也马上挂出来。同一只同一种的解读还排在队里：
        换成最新的这一件（旧的那件没用上的次数退回去）。返回这一件（测试里等它 done）。"""
        s = self.settings()
        if not s["on"]:
            raise ValueError("AI 解读的开关还没打开（「设置」页的 AI 解读）")
        if not (s["key"] and s["url"] and s["model"]):
            raise ValueError("AI 解读还没配好：接口地址、模型、API Key 都要填（「设置」页的 AI 解读）")
        if not self._spend():
            raise ValueError("今天的 AI 解读已经用了 %d 次，明天再试" % LIMIT)
        job = {"symbol": symbol, "kind": kind, "trigger": trigger, "done": threading.Event(), "started": False,
               "told": threading.Event()}           # told：小猫这边也交代完了（说过了，或者收掉了“思考中”）
        with self.lock:
            old = self.pending.get((symbol, kind))
            self.pending[(symbol, kind)] = job
            show = not self.thinking                # 头顶已经挂着一条“思考中”了就不重复挂
            self.thinking = True
        if old is not None:
            self._refund(old)
        if show:
            self._hook("thinking", "AI 正在解读 %s…" % self.name_of(symbol))
        self.queue.put((symbol, kind))
        return job

    def _run(self):
        while not self._stop.is_set():
            try:
                key = self.queue.get(timeout=1)
            except queue.Empty:
                continue
            try:
                with self.lock:
                    job = self.pending.get(key)
                    if job is not None:
                        job["started"] = True
                if job is not None:                     # 被同一只的后一件顶掉的那件已经不在了：跳过
                    self._work(job, key)
            except Exception as e:  # noqa: BLE001 - 一次解读出什么错都不该把这条线程带走
                self.log("AI 解读出错：%r" % e)

    def _work(self, job, key):
        """解读一件：拼数据、问大模型；回话一到就存档、撤下“正在解读”（页面马上看得到，不用等小猫头顶轮到它）。
        要说的那一段交给 _speak：等提醒的气泡说完再说；说得够多了（_may_speak）就只在页面上看。"""
        symbol, kind = job["symbol"], job["kind"]
        settings = self.settings()
        name = self.name_of(symbol)
        record = {"time": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "symbol": symbol, "name": name, "kind": kind,
                  "trigger": job["trigger"], "text": "", "error": "", "spoken": False, "seconds": 0.0, "model": settings["model"]}
        started, reply = time.time(), ""
        try:
            built = self.build_holdings() if kind == "holdings" else self.build(symbol, kind, job["trigger"])
            if built is None:                          # 排上的时候还有持仓，轮到它已经卖光了
                raise Failure("模拟持仓现在是空仓，没什么可分析的")
            system, user = built
            reply = self.call(settings["url"], settings["key"], settings["model"], [
                {"role": "system", "content": system}, {"role": "user", "content": user}], TIMEOUT)
        except Failure as e:
            record["error"] = str(e)
        except Exception as e:  # noqa: BLE001 - 取 K 线、拼提示词出的一切错，都当成这一件没成
            record["error"] = "准备数据的时候出错：%s" % e
            self.log("AI 解读「%s」没成：%r" % (name, e))
        record["seconds"] = round(time.time() - started, 1)
        if reply:
            record["text"] = reply
            record["spoken"] = self._may_speak(time.time())
        else:
            record["error"] = record["error"] or "它什么都没回"
            self.last_error = record["error"]
        with self.lock:
            if self.pending.get(key) is job:
                del self.pending[key]
            data = self._read()
            data["results"].insert(0, record)
            data["results"] = data["results"][:KEEP]
            self._write()
            rest, hung = sorted(self.pending), self.thinking
        if rest:
            if not hung:                            # 头顶的“思考中”刚被一段话顶掉了，可还有别的在解读：再挂上，写那一只的
                self.thinking = True
                self._hook("thinking", "AI 正在解读 %s…" % self.name_of(rest[0][0]))
        elif not record["spoken"]:
            self.thinking = False
            self._hook("forget")                   # 没成，或者这一阵说得够多了：只在页面上看。说过的那一段轮到它的时候自然顶掉“思考中”
        if record["spoken"]:
            self.speech.put((["AI 解读 %s：" % name] + sentences(reply) + [narrative.RISK], job["told"]))
        else:
            job["told"].set()
        job["done"].set()

    def _speak(self):
        """说解读的那条线程：一段一段来，每段先等提醒的气泡说完（最多等 WAIT_QUIET 秒）再说，别把提醒顶掉。
        问大模型的那条不用等这个，接着问下一只。"""
        while not self._stop.is_set():
            try:
                lines, told = self.speech.get(timeout=1)
            except queue.Empty:
                continue
            self._hook("quiet", WAIT_QUIET)            # 先等提醒的气泡说完，再轮到它
            self._hook("say", lines, SAY_SECONDS)
            with self.lock:
                rest, self.thinking = sorted(self.pending), False     # 这一段把“思考中”顶掉了
            if rest:                                 # 还有别的在解读：再挂上
                self.thinking = True
                self._hook("thinking", "AI 正在解读 %s…" % self.name_of(rest[0][0]))
            told.set()

    def _hook(self, name, *args):
        """叫小猫做一个动作（挂“思考中”、说一段、收掉……）。小猫那边的动作出什么错，都不该把 AI 的线程带走、让解读白问。"""
        if self.hooks.get(name):
            try:
                self.hooks[name](*args)
            except Exception as e:  # noqa: BLE001
                self.log("AI 解读：让小猫“%s”的时候出错：%r" % (name, e))

    def _may_speak(self, now):
        """小猫这一阵子说 AI 解读说得够多了（WINDOW 秒内 SAY_MAX 段）：这一段就只在页面上看。"""
        self.spoken_at = [t for t in self.spoken_at if now - t < WINDOW]
        if len(self.spoken_at) >= SAY_MAX:
            return False
        self.spoken_at.append(now)
        return True

    def name_of(self, symbol):
        if symbol == HOLDINGS:
            return "模拟持仓"
        return next((w.get("name") or symbol for w in self.store.watchlist() if w["symbol"] == symbol), symbol)

    def triggered(self, trigger):
        """这次提醒里用到的指标：“指标提醒：量比·放量”里的量比；规则信号（“建议买入：放量突破”）那条规则的条件里
        引用的指标。提醒的标题里只写了规则名，得回到规则里去找。"""
        found = []
        for text in trigger.split("、"):
            head, _, tail = text.partition("：")
            if head == "指标提醒" and "·" in tail:
                found.append(tail.split("·", 1)[0])
            else:
                found += [ind for rule in (self.store.rules() or []) if isinstance(rule, dict) and rule.get("name") == tail
                          for ind in rules.indicators_of(rule)]
        return found

    def build(self, symbol, kind, trigger):
        """这一只此刻的数据，拼成发给大模型的两段话 (system, user)。读哪些指标：勾了要提醒的、「指标」页勾了的、
        这次的信号用到的。换手率、量比、成交额按日线读（它们只有日线上有数），其余按现在做法的那根 K 线；
        点了「结合量价」的多一块量能。"""
        now = dt.datetime.now()
        period = periods.periods_of(self.monitor.signal_mode())[0]
        day_bars, day_ev = self.monitor.context(symbol, now)
        bars, ev = (day_bars, day_ev) if period == "day" else self.monitor.context(symbol, now, period)
        info = self.monitor.classes.get(symbol) or {}
        flags = info.get("flags") or []
        names = list(self.monitor.alert_indicators()) + list(self.store.settings().get("indicators") or indicators.DEFAULT_SHOWN)
        if kind == "auto":
            names += self.triggered(trigger)
        user = user_prompt(self.name_of(symbol), period, periods.bar_text(bars[-1].date, period),
                           periods.forming(bars[-1].date, period, now), trigger.split("、") if kind == "auto" else [],
                           readings(names, ev, day_ev, flags, period), bars_text(bars, period),
                           volume_text(day_bars, day_ev, flags) if kind == "volume" else "")
        return SYSTEM, user

    def portfolio_view(self):
        """模拟持仓此刻的样子（Portfolio.view）；这一份没有模拟持仓就是 None。"""
        pf = getattr(self.monitor, "portfolio", None)
        return pf.view(self.monitor.last_quotes, dt.datetime.now()) if pf is not None else None

    def _position_readings(self, view):
        """持仓里每一只此刻的指标读数（「指标」页勾了的那些；换手率这些按日线），和 view["positions"] 一只对一只。一只算不出来不影响别的。"""
        now, period = dt.datetime.now(), periods.periods_of(self.monitor.signal_mode())[0]
        names = list(self.store.settings().get("indicators") or indicators.DEFAULT_SHOWN)
        out = []
        for row in view["positions"]:
            try:
                day_bars, day_ev = self.monitor.context(row["symbol"], now)
                ev = day_ev if period == "day" else self.monitor.context(row["symbol"], now, period)[1]
                out.append(readings(names, ev, day_ev, [], period))
            except Exception as e:  # noqa: BLE001 - 没有 K 线、公式出错：这一只就读不到
                out.append([])
                self.log("AI 持仓分析：「%s」的指标读不出来：%r" % (row["name"], e))
        return out

    def build_holdings(self):
        """整个模拟持仓的数据，拼成 (system, user)。空仓、没有模拟持仓的返回 None（没什么可分析的）。"""
        view = self.portfolio_view()
        if not view or view["empty"]:
            return None
        return SYSTEM_HOLDINGS, holdings_prompt(view, self._position_readings(view))

    def test(self):
        """「测一下」：用现在的设置发一句极短的话。通了回它说的话和花了几秒；不通的话原因是一句人话（抛出去给页面显示）。"""
        s = self.settings()
        if not (s["key"] and s["url"] and s["model"]):
            raise ValueError("先填好接口地址、模型和 API Key")
        if not self._spend():
            raise ValueError("今天的 AI 解读已经用了 %d 次" % LIMIT)
        started = time.time()
        reply = self.call(s["url"], s["key"], s["model"], [{"role": "user", "content": "只回两个字：收到"}], TIMEOUT)
        return {"passed": True, "text": reply[:60], "seconds": round(time.time() - started, 1)}
