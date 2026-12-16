"""数据源：哪几家的接口、各是什么格式、怎么轮着用。

实时报价和不复权日线有三家免费的：腾讯、新浪、东方财富。2026-12-10 在这台电脑上实测：报价三家都通；
日线腾讯、新浪通，东财的不通，所以东财默认不勾。三家的不复权日线逐日一样，所以可以轮换着用。

轮动：每次请求从上一次用的下一个源开始，只用勾着的；不通就换下一个。一个源连续两次不通就歇一会儿
（5 分钟起，再不通逐次加倍，最多半小时），成功一次就清零；全都在歇着的时候也照试，不至于干等着。

名单存在 data/settings.json 的 sources 里：内置的源只记代号和勾没勾，自己加的带地址。这个模块不读写文件，
名单由 configure() 传进来（信号助手启动时，和每次在「设置」页改过以后）。复权因子表只有新浪有（fetch_factors），不参与轮动。"""
import datetime as dt
import json
import threading
import time

from bars import Bar, MinuteChart, Quote, is_index, minute_index
from net import request

HISTORY = 1800       # 日线一次取多少根：新浪最多给这么多（要 2000 根回 null），腾讯能给 2000 根；取一样多，换源时长度不变
REST = 300           # 一个源连续两次不通，先歇这么多秒
MAX_REST = 1800      # 歇的头数多了，最多歇这么久
KINDS = (("tencent", "腾讯"), ("sina", "新浪"), ("eastmoney", "东方财富"))
# minute 是分时（一天的价格线），行情页的「多股同列」用；自己加的源填不了这一项，只有内置的带
BUILTIN = (
    {"id": "tencent", "kind": "tencent", "name": "腾讯财经",
     "quote": "https://qt.gtimg.cn/q={codes}",
     "kline": "https://web.ifzq.gtimg.cn/appstock/app/kline/kline?param={symbol},day,,,{count},",
     "minute": "https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={symbol}"},
    {"id": "sina", "kind": "sina", "name": "新浪财经",
     "quote": "https://hq.sinajs.cn/list={codes}",
     "kline": "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData?symbol={symbol}&scale=240&ma=no&datalen={count}",
     "minute": "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData?symbol={symbol}&scale=1&ma=no&datalen=330"},
    {"id": "eastmoney", "kind": "eastmoney", "name": "东方财富",
     "quote": "https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f2,f3,f4,f5,f6,f8,f10,f12,f14,f15,f16,f17,f18,f21,f31,f32,f124&secids={secids}",
     "kline": "https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={secid}&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57&klt=101&fqt=0&beg=0&end=20500101&lmt={count}",
     "minute": "https://push2his.eastmoney.com/api/qt/stock/trends2/get?secid={secid}&fields1=f1,f2,f3,f7,f8&fields2=f51,f53,f56,f58&iscr=0&ndays=1"},
)
DEFAULT_ON = ("tencent", "sina")
# 每种格式要带什么 Referer、是什么编码；地址里要有哪些占位符
STYLE = {"tencent": ("https://gu.qq.com/", "gbk"), "sina": ("https://finance.sina.com.cn/", "gbk"),
         "eastmoney": ("https://quote.eastmoney.com/", "utf-8")}
NEED = {("tencent", "quotes"): ("{codes}",), ("sina", "quotes"): ("{codes}",), ("eastmoney", "quotes"): ("{secids}",),
        ("tencent", "kline"): ("{symbol}", "{count}"), ("sina", "kline"): ("{symbol}", "{count}"),
        ("eastmoney", "kline"): ("{secid}", "{count}"),
        ("tencent", "minute"): ("{symbol}",), ("sina", "minute"): ("{symbol}",), ("eastmoney", "minute"): ("{secid}",)}
# 腾讯的几个域名给的东西一样：一个被拦就换个域名
SAME = {("tencent", "quotes"): ("/q=", ("https://qt.gtimg.cn", "https://web.sqt.gtimg.cn")),
        ("tencent", "kline"): ("/appstock/app/", ("https://web.ifzq.gtimg.cn", "https://ifzq.gtimg.cn",
                                                   "https://proxy.finance.qq.com/ifzqgtimg")),
        ("tencent", "minute"): ("/appstock/app/", ("https://web.ifzq.gtimg.cn", "https://ifzq.gtimg.cn",
                                                   "https://proxy.finance.qq.com/ifzqgtimg"))}
FACTOR_URL = "https://finance.sina.com.cn/realstock/company/%s/hfq.js"


class SourceError(Exception):
    """这个源没给像样的数据：被拦了、格式变了、没有这个代码。换下一个源。"""


def _f(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return float("nan")


def _opt(text):
    """报价里可有可无的一项：有就是数，没有（空的、不是数）就是 None，和 Quote 里别的项一样。"""
    value = _f(text)
    return None if value != value else value


def _pos(text):
    """报价里的一个正数（涨停价这种）：没有、不是数、不大于 0（指数回的 -1）都当没给。"""
    value = _opt(text)
    return value if value and value > 0 else None


def _levels(pairs, lot=1):
    """五档盘口：[[价, 量(手)], …]，最好的一档在前。价是 0 或者没有的档不要（指数的回包、停牌的都是 0）。
    lot 是回包里量的单位是多少股：腾讯是手（1），新浪是股（100）。"""
    out = []
    for price, volume in pairs:
        price, volume = _pos(price), _opt(volume)
        if price:
            out.append([price, volume / lot if volume is not None else None])
    return out


def _price_text(symbol, price):
    """报价表上价格的写法：两位小数，基金、ETF 的第三位不是 0 就留三位。各家给的位数不一样，统一一下。"""
    if price != price:
        return "--"
    third = 0 if is_index(symbol) else round(price * 1000) % 10
    return ("%.3f" if third else "%.2f") % price


def _secid(symbol):
    return ("1." if symbol.startswith("sh") else "0.") + symbol[2:]


class Source:
    """一个数据源：什么格式，行情、K 线、分时的地址各是什么（带占位符）。哪一项是空的，就不参与那一项的轮动。"""

    def __init__(self, id, kind, name, quote="", kline="", builtin=False, minute=""):
        self.id, self.kind, self.name, self.quote, self.kline, self.builtin = id, kind, name, quote, kline, builtin
        self.minute = minute

    def quotes(self, symbols):
        return _QUOTES[self.kind](self, list(symbols))

    def daily(self, symbol, count):
        """不复权的日线。"""
        return _KLINES[self.kind](self, symbol, count)

    def intraday(self, symbol):
        """最近一个交易日的分时线。"""
        return _MINUTES[self.kind](self, symbol)

    def template(self, cap):
        """行情 / K 线 / 分时的地址。"""
        return getattr(self, "quote" if cap == "quotes" else cap)


# ---------- 名单（规整、加、删、恢复）：只跟 plain dict 打交道，存盘的事交给调用它的 ----------

def defaults():
    """没设过时的名单：三个内置的源，腾讯、新浪勾着。"""
    return [{"id": b["id"], "on": b["id"] in DEFAULT_ON} for b in BUILTIN]


def _checked(text, cap, kind):
    """一个像样的地址：http 开头、没有空格、带着这种格式要的占位符；空的就是空。"""
    text = (text or "").strip()
    if not text:
        return ""
    if not text.startswith(("http://", "https://")) or any(c.isspace() for c in text):
        raise ValueError("地址要以 http:// 或 https:// 开头，中间不能有空格")
    missing = [mark for mark in NEED[(kind, cap)] if mark not in text]
    if missing:
        raise ValueError("地址里少了 %s" % "、".join(missing))
    return text


def _custom(id, kind, name, quote, kline):
    if kind not in dict(KINDS):
        return None
    try:
        quote, kline = _checked(quote, "quotes", kind), _checked(kline, "kline", kind)
    except ValueError:
        return None
    if not (quote or kline):
        return None
    return {"id": id, "kind": kind, "name": ((name or "").strip() or dict(KINDS)[kind])[:24],
            "quote": quote, "kline": kline, "builtin": False}


def _default_entries():
    return [dict(b, on=b["id"] in DEFAULT_ON, builtin=True) for b in BUILTIN]


def normalize(saved):
    """存下来的名单规整一遍：内置的只认代号（写重了只算头一个）；自己加的格式、地址不对的丢掉。内置的排前面，自己加的按加的先后。"""
    out, items = [], saved if isinstance(saved, list) else []
    for b in BUILTIN:
        found = next((e for e in items if isinstance(e, dict) and e.get("id") == b["id"]), None)
        if found is not None:
            out.append(dict(b, on=bool(found.get("on")), builtin=True))
    for e in items:
        if isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"] not in {b["id"] for b in BUILTIN}:
            entry = _custom(e["id"], e.get("kind"), e.get("name"), e.get("quote"), e.get("kline"))
            if entry and all(x["id"] != e["id"] for x in out):
                out.append(dict(entry, on=bool(e.get("on"))))
    return out


def add(saved, kind, name, quote, kline):
    """加一个自己的源，返回新名单。格式、地址不像话抛 ValueError（页面上原样显示）。"""
    if kind not in dict(KINDS):
        raise ValueError("没有这种格式：%r" % (kind,))
    quote, kline = _checked(quote, "quotes", kind), _checked(kline, "kline", kind)
    if not (quote or kline):
        raise ValueError("行情地址、K 线地址至少填一个")
    used = {e["id"] for e in saved}
    n = 1
    while "c%d" % n in used:
        n += 1
    entry = _custom("c%d" % n, kind, name, quote, kline)
    return list(saved) + [dict(entry, on=True)]


def restore(saved):
    """删掉的内置源按默认的勾选状态放回来。"""
    return normalize(saved + [d for d in defaults() if d["id"] not in {e["id"] for e in saved}])


# ---------- 轮动 ----------

_lock = threading.RLock()
_entries = _default_entries()        # 没人来 configure() 之前：默认的名单
_state = {}                         # 代号 → 这个源最近的情况
_turn = {"quotes": -1, "kline": -1, "minute": -1}      # 上一次用的是名单里的第几个
_good = {}                          # (代号, 能力) → 上次通的那个域名
_sent = [0]                         # 一共发出去多少个请求


def configure(saved=None):
    """把名单交给轮动。没传、存的不是名单、或者规整完一个源都不剩（文件坏了），就用默认的。"""
    global _entries
    with _lock:
        _entries = normalize(saved) or _default_entries()


def current():
    with _lock:
        return [dict(e) for e in _entries]


def _make(entry):
    """名单里的一项变成能用的 Source。分时的地址只有内置的源有，自己加的没有。"""
    return Source(*[entry[k] for k in ("id", "kind", "name", "quote", "kline", "builtin")], entry.get("minute", ""))


def entries(cap=None):
    """名单里勾着的（并且能干 cap 这件事的：行情 / K 线 / 分时）源，按名单的先后。cap 不说就是所有勾着的。"""
    with _lock:
        return [_make(e) for e in _entries if e["on"] and (cap is None or e.get("quote" if cap == "quotes" else cap))]


def _cooling(id):
    s = _state.get(id) or {}
    return s.get("fail", 0) >= 2 and time.time() < s.get("until", 0.0)


def candidates(cap):
    """这次按什么顺序试：从上一次用的下一个开始轮；正在歇的排最后（全都在歇也照试）。"""
    with _lock:
        pool = entries(cap)
        if not pool:
            return []
        start = (_turn[cap] + 1) % len(pool)
        order = [pool[(start + k) % len(pool)] for k in range(len(pool))]
        return [s for s in order if not _cooling(s.id)] + [s for s in order if _cooling(s.id)]


def _today(id):
    today, s = dt.date.today().isoformat(), _state.setdefault(id, {})
    if s.get("day") != today:
        s.update(day=today, good=0, bad=0)
    s.setdefault("fail", 0)
    return s


def _note(cap, src, error):
    """记下这个源这次通没通，并把“轮到谁”挪到它身上（下一个请求从它后面开始）。"""
    with _lock:
        ids = [s.id for s in entries(cap)]
        if src.id in ids:
            _turn[cap] = ids.index(src.id)
        s = _today(src.id)
        if error is None:
            s.update(fail=0, until=0.0, ok=True, at=time.time(), text="正常")
            s["good"] += 1
        else:
            s["fail"] += 1
            s.update(ok=False, at=time.time(), text=_short(error))
            s["bad"] += 1
            if s["fail"] >= 2:
                s["until"] = time.time() + min(REST * 2 ** min(s["fail"] - 2, 3), MAX_REST)


def _short(error):
    text = str(error).split("（", 1)[-1].rstrip("）")
    return text if len(text) <= 48 else text[:47] + "…"


def _fetch(cap, empty, call):
    error = None
    for src in candidates(cap):
        try:
            out = call(src)
        except Exception as e:  # noqa: BLE001 - 这个源不通，换下一个
            error = e
            _note(cap, src, e)
            continue
        _note(cap, src, None)
        return out
    raise error if error is not None else SourceError(empty)


def fetch_quotes(symbols):
    """实时报价：{代码: Quote}。轮着用勾着的源；全都不通抛最后一个错，一个都没勾也抛。"""
    return _fetch("quotes", "没有可用的行情源，到「设置」页勾一个", lambda src: src.quotes(symbols))


def fetch_kline(symbol, count=HISTORY):
    """不复权的日线，最新一根在最后。"""
    return _fetch("kline", "没有可用的 K 线源，到「设置」页勾一个", lambda src: src.daily(symbol, count))


def fetch_minute(symbol):
    """最近一个交易日的分时线（MinuteChart）。和日线一样轮着用勾着的源。"""
    return _fetch("minute", "没有可用的分时源，到「设置」页勾一个", lambda src: src.intraday(symbol))


def status():
    """给「设置」页看的：名单里每个源勾没勾、最近一次通没通、今天用了多少次。"""
    with _lock:
        out, today = [], dt.date.today().isoformat()
        for e in _entries:
            s = _state.get(e["id"]) or {}
            if s.get("day") != today:        # 今天还没用过：昨天的情况和次数不拿来充数
                s = {}
            state = "idle" if not s else "cool" if _cooling(e["id"]) else "ok" if s.get("ok") else "err"
            out.append(dict(e, kindName=dict(KINDS)[e["kind"]], state=state, text=s.get("text", ""), at=s.get("at"),
                            until=s.get("until", 0.0) if state == "cool" else 0.0, good=s.get("good", 0), bad=s.get("bad", 0)))
        return out


def probe(kind, quote, kline):
    """「测一下」：拿上证指数的一条报价、5 根日线试这个地址。只试这一次，不记进轮动。
    通没通记在 passed 里（接口外面那层 {"ok": true} 说的是请求本身办成了，和这个不是一回事）。"""
    src, out, ok, start = Source("probe", kind, "试", quote, kline), [], True, time.time()
    for cap, call in (("quotes", lambda: src.quotes(["sh000001"])), ("kline", lambda: src.daily("sh000001", 5))):
        if not src.template(cap):
            continue
        began = time.time()
        try:
            call()
            out.append("%s %.1f 秒，正常" % ("行情" if cap == "quotes" else "K 线", time.time() - began))
        except Exception as e:  # noqa: BLE001
            ok = False
            out.append("%s不通：%s" % ("行情" if cap == "quotes" else "K 线", _short(e)))
    return {"passed": ok and bool(out), "text": "；".join(out) or "两个地址都没填，没什么可试的",
            "seconds": round(time.time() - start, 1)}


# ---------- 各家的格式 ----------

def _fill(template, **kw):
    try:
        return template.format(**kw)
    except (KeyError, IndexError, ValueError) as e:
        raise SourceError("地址里的占位符不对：%s" % e)


def _variants(src, cap):
    """内置腾讯的同一个地址换几个域名再试（几个域名给的东西一样）：上次通的那个域名先用。
    自己加的源只有它给的那一个地址。"""
    url, mark = src.template(cap), SAME.get((src.kind, cap))
    if not src.builtin or not mark or mark[0] not in url:
        return [url]
    head, sep, tail = url.partition(mark[0])
    good = _good.get((src.id, cap))
    first = [good + sep + tail] if good and good != head else []
    return first + [url] + [h + sep + tail for h in mark[1] if h not in (head, good)]


def _send(url, referer, encoding):
    """发一个请求，顺手记数（used() 给日志算“这一轮用了几个请求”）。"""
    with _lock:
        _sent[0] += 1
    return request(url, headers={"Referer": referer}, encoding=encoding, rounds=1)


def used():
    """这次开机以来一共发出去多少个请求（「测一下」的也算）。"""
    return _sent[0]


def _pull(src, cap, build, parse):
    """挨个域名试：哪个通用哪个，并记下来下次先用它。全都不通抛最后一个错。"""
    referer, encoding = STYLE[src.kind]
    error = None
    for url in _variants(src, cap):
        try:
            out = parse(_send(build(url), referer, encoding))
        except Exception as e:  # noqa: BLE001
            error = e
            continue
        mark = SAME.get((src.kind, cap))
        _good[(src.id, cap)] = url.partition(mark[0])[0] if mark else ""
        return out
    raise error


def _codes(symbols):
    return ",".join(symbols)


def _tencent_quotes(src, symbols):
    return _pull(src, "quotes", lambda url: _fill(url, codes=_codes(symbols)), _tencent_parse)


def _sina_quotes(src, symbols):
    return _pull(src, "quotes", lambda url: _fill(url, codes=_codes(symbols)), _sina_parse)


def _eastmoney_quotes(src, symbols):
    return _pull(src, "quotes", lambda url: _fill(url, secids=",".join(map(_secid, symbols))), lambda text: _eastmoney_parse(text, symbols))


def _tencent_kline(src, symbol, count):
    return _pull(src, "kline", lambda url: _fill(url, symbol=symbol, count=count), lambda text: _tencent_kline_parse(text, symbol))


def _sina_kline(src, symbol, count):
    return _pull(src, "kline", lambda url: _fill(url, symbol=symbol, count=count), _sina_kline_parse)


def _eastmoney_kline(src, symbol, count):
    return _pull(src, "kline", lambda url: _fill(url, secid=_secid(symbol), count=count), lambda text: _eastmoney_kline_parse(text))


def _tencent_minute(src, symbol):
    return _pull(src, "minute", lambda url: _fill(url, symbol=symbol), lambda text: _tencent_minute_parse(text, symbol))


def _sina_minute(src, symbol):
    return _pull(src, "minute", lambda url: _fill(url, symbol=symbol), lambda text: _sina_minute_parse(text, symbol))


def _eastmoney_minute(src, symbol):
    return _pull(src, "minute", lambda url: _fill(url, secid=_secid(symbol)), lambda text: _eastmoney_minute_parse(text, symbol))


_QUOTES = {"tencent": _tencent_quotes, "sina": _sina_quotes, "eastmoney": _eastmoney_quotes}
_KLINES = {"tencent": _tencent_kline, "sina": _sina_kline, "eastmoney": _eastmoney_kline}
_MINUTES = {"tencent": _tencent_minute, "sina": _sina_minute, "eastmoney": _eastmoney_minute}


def _tencent_parse(text):
    """腾讯的报价，一行一个：v_sh600519="1~名称~代码~价格~昨收~开盘~成交量(手)~…~日期时间~涨跌额~涨跌幅~最高~最低~成交额(万元)~换手率~…~流通股本(股)~…"。
    换手率在第 38 个字段、流通股本在第 72 个（2026-12-11 拿真实报价核对的）；回包短了没有这两项的，就是无效值。
    第 9–18 个是买一…买五的价、量（手），19–28 个是卖一…卖五，47、48 是涨停价、跌停价（2026-12-14 核对的）。"""
    out, seen = {}, False
    for line in text.splitlines():
        if not line.startswith("v_") or "=" not in line:
            continue
        seen = True
        symbol, body = line.split("=", 1)
        f = body.strip().rstrip(";").strip('"').split("~")
        if len(f) < 45 or not f[1] or not f[3]:
            continue                        # 没有这个代码时回一行空的
        price = _f(f[3])
        hhmmss = f[30][8:14] if len(f[30]) >= 14 else ""
        out[symbol[2:]] = Quote(
            symbol=symbol[2:], name=f[1], price=price, prev_close=_f(f[4]), open=_f(f[5]), volume=_f(f[6]),
            time="%s:%s:%s" % (hhmmss[0:2], hhmmss[2:4], hhmmss[4:6]) if hhmmss else "",
            pct=_f(f[32]), high=_f(f[33]), low=_f(f[34]), amount=_f(f[37]) * 10000, price_text=_price_text(symbol[2:], price),
            turnover=_opt(f[38] if len(f) > 38 else None), float_cap=_opt(f[72] if len(f) > 72 else None),   # 换手率（%）、流通股本（股）
            bids=_levels(list(zip(f[9:18:2], f[10:19:2]))), asks=_levels(list(zip(f[19:28:2], f[20:29:2]))),   # 买一…买五、卖一…卖五：价、量（手）
            limit_up=_pos(f[47] if len(f) > 47 else None), limit_down=_pos(f[48] if len(f) > 48 else None),
            date=f[30][:8] if len(f[30]) >= 8 else "")      # 报价的日期，用来分辨今天开不开市
    if not seen:
        raise SourceError("回的不是报价，多半是被拦了")
    return out


def _sina_parse(text):
    """新浪的报价：var hq_str_sh600519="名称,开盘,昨收,价格,最高,最低,买一价,卖一价,…,成交量(股),成交额,买一量,买一价,…,日期,时间,…"。
    指数那一行短一些，但日期、时间在同一个位置。没有这个代码时引号里是空的。
    第 10–19 个是买一…买五的量（股）、价，20–29 个是卖一…卖五的量、价（2026-12-14 核对的）。新浪不带涨停价、跌停价。"""
    out, seen = {}, False
    for line in text.splitlines():
        if not line.startswith("var hq_str_") or "=" not in line:
            continue
        seen = True
        symbol, body = line.split("=", 1)
        body = body.strip().rstrip(";").strip('"')
        if not body:
            continue
        f = body.split(",")
        if len(f) < 32:
            raise SourceError("新浪报价的格式变了")
        prev, price = _f(f[2]), _f(f[3])
        if not f[0] or not price:
            continue
        out[symbol[11:]] = Quote(
            symbol=symbol[11:], name=f[0], price=price, prev_close=prev, open=_f(f[1]), volume=_f(f[8]) / 100,
            amount=_f(f[9]), pct=round((price / prev - 1) * 100, 2) if prev > 0 else float("nan"),     # 和另两家一样留两位
            high=_f(f[4]), low=_f(f[5]), time=f[31], price_text=_price_text(symbol[11:], price),
            bids=_levels(list(zip(f[11:20:2], f[10:19:2])), lot=100), asks=_levels(list(zip(f[21:30:2], f[20:29:2])), lot=100),
            date=f[30].replace("-", ""))
    if not seen:
        raise SourceError("回的不是报价，多半是被拦了")
    return out


def _eastmoney_parse(text, symbols):
    """东财的报价（一次一串）：data.diff 里每只一项，f12 是不带市场的代码、f124 是更新时间。没有这些代码时 data 是空的（rc 102）。
    平安银行 sz000001 和上证指数 sh000001 代码一样，回的顺序和问的顺序一致，按这个对回去。
    这条批量接口只带买一价（f31）、卖一价（f32），没有后几档，也没有量（2026-12-14 核对的）。"""
    try:
        data = json.loads(text)
    except ValueError:
        raise SourceError("回的不是 JSON，多半是被拦了")
    body = data.get("data") if isinstance(data, dict) else None
    if body is None:
        if isinstance(data, dict) and data.get("rc") in (0, 102):
            return {}
        raise SourceError("东财没给数据")
    diff = body.get("diff") or []
    out, pending = {}, {}
    for d in diff.values() if isinstance(diff, dict) else diff:
        queue = pending.setdefault(str(d.get("f12", "")), [s for s in symbols if s[2:] == str(d.get("f12", ""))])
        if not queue:
            continue
        symbol = queue.pop(0)
        price = _f(d.get("f2"))
        if not price or price != price:
            continue
        when = dt.datetime.fromtimestamp(d["f124"]) if d.get("f124") else None
        cap = _f(d.get("f21"))               # 流通市值（元）：除以现价就是流通股本
        out[symbol] = Quote(
            symbol=symbol, name=str(d.get("f14") or ""), price=price, prev_close=_f(d.get("f18")), open=_f(d.get("f17")),
            volume=_f(d.get("f5")), amount=_f(d.get("f6")), pct=_f(d.get("f3")), high=_f(d.get("f15")), low=_f(d.get("f16")),
            time=when.strftime("%H:%M:%S") if when else "", price_text=_price_text(symbol, price),
            turnover=_opt(d.get("f8")), float_cap=cap / price if cap > 0 else None,   # 换手率（%）；流通股本 = 流通市值 ÷ 现价
            bids=_levels([(d.get("f31"), None)]), asks=_levels([(d.get("f32"), None)]),
            date=when.strftime("%Y%m%d") if when else "")
    return out


def _points(rows):
    """[(分钟, 价格, 均价)] 按分钟排好；同一分钟留后到的那个，价格不是数的不要。"""
    best = {}
    for minute, price, avg in rows:
        if minute is not None and price == price and price > 0:
            best[minute] = (minute, price, avg)
    return [best[m] for m in sorted(best)]


def _chart(symbol, date, prev, rows, who):
    if is_index(symbol):                   # 指数的“成交额 ÷ 成交量”不是价钱：指数不画均价线
        rows = [(m, p, float("nan")) for m, p, _avg in rows]
    points = _points(rows)
    if not points:
        raise SourceError("%s没给分时" % who)
    return MinuteChart(symbol, date, prev, points)


def _tencent_minute_parse(text, symbol):
    """腾讯的分时：data.<代码>.data.data 里每分钟一项 "0930 价格 累计成交量(手) 累计成交额(元)"，是最近一个交易日从头到现在的一天。
    昨收在 data.<代码>.qt 里（有就拿，没有的交给报价补）；均价 = 累计成交额 ÷ 累计成交量。"""
    try:
        stock = json.loads(text)["data"][symbol]
        rows, date = stock["data"]["data"], str(stock["data"].get("date") or "")
    except (ValueError, KeyError, IndexError, TypeError):
        raise SourceError("腾讯没给分时")
    try:
        prev = _f(stock["qt"][symbol][4])
    except (KeyError, IndexError, TypeError):
        prev = float("nan")
    out = []
    for row in rows:
        f = str(row).split()
        if len(f) < 2:
            continue
        volume, amount = _f(f[2]) if len(f) > 2 else float("nan"), _f(f[3]) if len(f) > 3 else float("nan")
        out.append((minute_index(int(f[0][:2]), int(f[0][2:4])) if len(f[0]) >= 4 else None, _f(f[1]),
                    amount / (volume * 100) if volume > 0 else float("nan")))
    return _chart(symbol, "%s-%s-%s" % (date[:4], date[4:6], date[6:8]) if len(date) == 8 else date, prev, out, "腾讯")


def _sina_minute_parse(text, symbol):
    """新浪的分时是 1 分钟 K 线（和日线同一个接口，scale=1）：跨着一两天，只取最近那个交易日的；每根的收盘价是这一分钟的价格，
    均价用累计成交额 ÷ 累计成交量算。昨收它不给。"""
    try:
        rows = json.loads(text)
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not rows:
        raise SourceError("新浪没给分时")
    date = max(str(r.get("day") or "")[:10] for r in rows if isinstance(r, dict))
    out, volume, amount = [], 0.0, 0.0
    for r in rows:
        stamp = str(r.get("day") or "")
        if stamp[:10] != date or len(stamp) < 16:
            continue
        volume, amount = volume + _f(r.get("volume")), amount + _f(r.get("amount"))
        out.append((minute_index(int(stamp[11:13]), int(stamp[14:16])), _f(r.get("close")),
                    amount / volume if volume > 0 else float("nan")))
    return _chart(symbol, date, float("nan"), out, "新浪")


def _eastmoney_minute_parse(text, symbol):
    """东财的分时：data.trends 里每分钟一项 "日期 时间,价格,成交量(手),均价"，只要最近那个交易日的；昨收在 data.preClose。"""
    try:
        data = json.loads(text)["data"]
        rows, prev = data["trends"], _f(data.get("preClose"))
    except (ValueError, KeyError, TypeError):
        raise SourceError("东财没给分时")
    date = max(str(r)[:10] for r in rows) if rows else ""
    out = []
    for r in rows:
        f = str(r).split(",")
        if str(r)[:10] != date or len(f) < 2 or len(f[0]) < 16:
            continue
        out.append((minute_index(int(f[0][11:13]), int(f[0][14:16])), _f(f[1]), _f(f[3]) if len(f) > 3 else float("nan")))
    return _chart(symbol, date, prev, out, "东财")


def _bars(rows):
    """(日期, 开, 高, 低, 收, 量) → 按日期排好的 K 线；没有价格的行不要。"""
    out = []
    for date, o, h, low, c, v in rows:
        bar = Bar(str(date)[:10], _f(o), _f(h), _f(low), _f(c), _f(v))
        if bar.close > 0 and bar.open > 0:
            out.append(bar)
    return sorted(out, key=lambda b: b.date)


def _tencent_kline_parse(text, symbol):
    """腾讯的不复权日线：data.<代码>.day 里每根是 日期, 开, 收, 高, 低, 量(手)。要的根数太多、或者被拦了，回的里面没有它。"""
    try:
        rows = json.loads(text)["data"][symbol]
        rows = rows.get("day") or []
    except (ValueError, KeyError, TypeError, AttributeError):
        rows = []
    if not rows:
        raise SourceError("腾讯没给 K 线")
    return _bars((r[0], r[1], r[3], r[4], r[2], r[5]) for r in rows if len(r) >= 6)


def _sina_kline_parse(text):
    """新浪的不复权日线：一个数组，day/open/high/low/close/volume，量是股。要的根数太多回 null。"""
    try:
        rows = json.loads(text)
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not rows:
        raise SourceError("新浪没给 K 线")
    return _bars((r["day"], r["open"], r["high"], r["low"], r["close"], float(r["volume"]) / 100) for r in rows)


def _eastmoney_kline_parse(text):
    """东财的不复权日线：data.klines 里每根是一行 "日期,开,收,高,低,量(手),…"。"""
    try:
        rows = json.loads(text)["data"]["klines"]
    except (ValueError, KeyError, TypeError):
        rows = []
    if not rows:
        raise SourceError("东财没给 K 线")
    return _bars((f[0], f[1], f[3], f[4], f[2], f[5]) for f in (k.split(",") for k in rows) if len(f) >= 6)


def fetch_factors(symbol):
    """新浪的复权因子表：[(除权日, 从这一天起通用的累计因子), …]，按日期从早到晚。指数、没除权过的返回空表。"""
    text = _send(FACTOR_URL % symbol, "https://finance.sina.com.cn/", "gbk")
    try:
        rows = json.loads(text[text.index("{"):text.rindex("}") + 1])["data"]
        table = sorted((str(r["d"]), float(r["f"])) for r in rows if str(r.get("d", "")) > "1901")
    except (ValueError, KeyError, TypeError, IndexError) as e:
        raise SourceError("复权因子表的格式看不懂：%s" % e)
    if any(k <= 0 for _, k in table):
        raise SourceError("复权因子表里有不像话的数")
    return table
