"""行情数据：实时报价 + 日线；周线、月线由日线合成。

取数（见 sources.py）：实时报价和不复权的日线在勾着的几家源之间轮着用，三家的不复权日线逐日一样。
复权：每根 K 线乘它那一天的累计因子，因子表来自新浪，缓存在 data/bars/<代码>.factors.json。
前复权再除以最新的因子，最近的价格就是真实价格；指数、或者设置成不复权的不乘。
今天这根：交易时段里、收盘以后到下一次取数之前，用实时报价里的开、高、低、收和成交量拼出来，盘中不用再取 K 线。

取数闸门（fetch_allowed）：交易时段里，或者刚开了一个取数窗口（盘前提醒、盘后复盘、点了刷新、新加了自选），
才联网更新日线和因子表；别的时间一律用缓存——收盘以后行情不会再变，省着用数据源。"""
import csv
import datetime as dt
import json
import os
import threading
import time
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

import paths
import periods
import sources
from bars import Bar, Quote, is_index, minute_index
from periods import CLOSE_TIME

__all__ = ["Bar", "Quote", "is_index"]     # K 线、报价这两个类在 bars.py；一直用 quotes.Bar、quotes.Quote 的地方照旧

BAR_COUNT = sources.HISTORY
CACHE_DIR = os.path.join(paths.base_dir(), "data", "bars")
LIVE_START = dt.time(9, 25)       # 9:25 集合竞价后开始有当天的 K 线
FACTOR_DAYS = 3                  # 复权因子表几天刷新一次（只有除权那天才变）
MINUTE_FRESH = 60                # 分时线多久以内取过就不再取（一分钟一根，取勤了也一样）

_lock = threading.Lock()
_fetched = {}          # {代码: (日期, 收盘以后才取的)}：这只的不复权日线今天取过了；后半句说明历史里的今天这根是不是最终的
_tried = {}            # {代码: 日期}：这只的因子表今天试过了
_failed = {}           # {代码: 时刻}：这只的日线刚取失败过，一分钟里不再重试
_until = 0.0           # 取数窗口开到什么时候
_allowed = set()       # 点了名可以联网的代码（新加的自选）
STALE = set()          # 不复权日线该更新了却没取到的代码，状态行要说一声
NOFACTORS = set()      # 该复权却拿不到因子表的代码（先按不复权算），状态行要说一声


def candidates(text):
    """把用户输入的代码变成可能的代码：'600519' → ['sh600519']，'000001' → ['sz000001', 'sh000001']。"""
    t = text.strip().lower().replace(" ", "")
    if len(t) >= 4 and t[:2] in ("sh", "sz", "bj") and t[2:].isdigit():
        return [t[:2] + t[2:].zfill(6)]
    if t[:2] in ("sh", "sz", "bj") or not t.isdigit():
        return []
    code = t.zfill(6)
    first = code[0]
    if first in "569":
        return ["sh" + code]
    if first == "0":              # 000001 既是平安银行，也是上证指数这类沪市指数
        return ["sz" + code, "sh" + code]
    if first in "48" or code.startswith("92"):
        return ["bj" + code]
    return ["sz" + code]


def resolve(text):
    """用户输入的代码对应哪些真实存在的标的：[(代码, 名称), …]；都不存在就返回空列表。
    名称几家都问一遍，取叫得最全的那个（新浪把 ETF 的名字简写了，比如「创业板ETF易方达」只给「创业板」）。"""
    found = []
    for symbol in candidates(text):
        names = []
        for src in sources.entries("quotes"):
            try:
                q = src.quotes([symbol]).get(symbol)
            except Exception:  # noqa: BLE001 - 这家不通就听别家的
                continue
            if q and q.name:
                names.append(q.name)
        if names:
            found.append((symbol, max(names, key=len)))
    return found


def fetch_quotes(symbols):
    """批量实时报价：{代码: Quote}。轮着用勾着的源，一次最多带 50 个代码。"""
    symbols = [s for s in dict.fromkeys(symbols) if s]
    out = {}
    for i in range(0, len(symbols), 50):
        out.update(sources.fetch_quotes(symbols[i:i + 50]))
    return out


def adjust_mode(symbol, adjust):
    """这只按什么算：指数、或者设置成 none 是不复权；其余按设置，qfq 前复权、hfq 后复权。"""
    return "none" if is_index(symbol) or adjust not in ("qfq", "hfq") else adjust


def benchmark(symbol):
    """同花顺公式里 INDEXC / INDEXH 这些"对应大盘"取哪个指数。"""
    if is_index(symbol):
        return symbol
    return {"sh": "sh000001", "sz": "sz399001"}.get(symbol[:2], "sh000001")


# ---------- 五档盘口、涨跌停价（模拟持仓下单要用） ----------
def limit_ratio(symbol, name=""):
    """这只一天最多涨跌百分之几：创业板、科创板 20%，北交所 30%，ST 的 5%（创业板、科创板的 ST 也是 20%），其余 10%。
    科创板的 ETF（588 开头）也是 20%；别的 ETF 先按 10% 算——腾讯的报价里带着真的涨跌停价，以它为准。"""
    code, name = symbol[2:], (name or "").upper()
    if code.startswith(("300", "301", "688", "689", "588")):
        return 0.20
    if symbol.startswith("bj") or code.startswith(("4", "8", "92")):
        return 0.30
    if "ST" in name:
        return 0.05
    return 0.10


def price_decimals(symbol):
    """交易价格的最小变动单位有几位小数：股票、指数到分（2 位）；ETF、LOF、封闭式基金等基金类到厘（3 位）。
    沪市基金 5 开头（50/51/52/56/58 等 ETF、501/502/506/508 等 LOF）和 18 开头的封闭式基金；
    深市基金 15/16/18 开头（159 ETF、16x LOF、15x/18x 封闭式基金）。"""
    if not isinstance(symbol, str) or len(symbol) != 8 or symbol[:2] not in ("sh", "sz"):
        return 2
    code = symbol[2:]
    if symbol.startswith("sh") and (code.startswith("5") or code.startswith("18")):
        return 3
    if symbol.startswith("sz") and code.startswith(("15", "16", "18")):
        return 3
    return 2


def limit_prices(symbol, name, prev_close):
    """按昨收算今天的涨停价、跌停价，四舍五入到分（基金这类三位小数的到厘）。算不出来（没有昨收）就是 (None, None)。"""
    if not isinstance(prev_close, (int, float)) or not prev_close > 0:
        return None, None
    prev, ratio = Decimal(str(prev_close)), Decimal(str(limit_ratio(symbol, name)))
    step = Decimal("0.001") if (prev * 100) != (prev * 100).to_integral_value() else Decimal("0.01")
    up = (prev * (1 + ratio)).quantize(step, rounding=ROUND_HALF_UP)
    return float(up), float((prev * (1 - ratio)).quantize(step, rounding=ROUND_HALF_UP))


def limits(quote):
    """这条报价那天能填的限价范围 (涨停价, 跌停价)：报价里带着就用它（腾讯），没带按昨收算；都没有就是 (None, None)。"""
    if quote is None:
        return None, None
    if quote.limit_up and quote.limit_down:
        return quote.limit_up, quote.limit_down
    return limit_prices(quote.symbol, quote.name, quote.prev_close)


def book(quote):
    """这条报价的 (买档, 卖档)，各是 [[价, 量(手)], …]，最好的一档在前。没有盘口的（指数、老的报价）就是两个空名单。"""
    quote = quote if isinstance(quote, Quote) else None
    return (list(quote.bids) if quote is not None and quote.bids else [],
            list(quote.asks) if quote is not None and quote.asks else [])


# ---------- 取数闸门 ----------

def open_window(seconds=90):
    """开一个取数窗口：这么多秒以内可以为所有自选联网更新日线（盘前提醒、盘后复盘、点了刷新）。"""
    global _until
    _until = time.time() + seconds


def allow(symbols):
    """点名：这几只可以联网（新加的自选，要为它取一次历史）。"""
    _allowed.update(symbols)


def take_allowed():
    """点名作废，返回刚才点过名的代码（一轮算完以后调用：没取到也等下一个取数的时段）。"""
    global _allowed
    allowed, _allowed = _allowed, set()
    return allowed


def fetch_allowed(symbol=None):
    """现在能不能为这只联网更新日线：交易时段里、取数窗口开着、或者它被点了名。"""
    return market_phase() == "live" or window_open() or (symbol is not None and symbol in _allowed)


def window_open():
    return time.time() < _until


def refresh(seconds=150):
    """开一轮取数：日线、因子表都重取一遍，为此开一个取数窗口（盘前提醒、盘后复盘、点了「总信号」的刷新）。"""
    _fetched.clear()
    _tried.clear()
    _failed.clear()
    open_window(seconds)


# ---------- 缓存 ----------

def _raw_path(symbol):
    return os.path.join(CACHE_DIR, "%s.raw.csv" % symbol)


def _factor_path(symbol):
    return os.path.join(CACHE_DIR, "%s.factors.json" % symbol)


def _load_cache(path):
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return [Bar(r[0], *(float(v) for v in r[1:])) for r in csv.reader(f)]
    except (OSError, ValueError, IndexError):
        return []


def _save_cache(path, bars):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([b.date, b.open, b.high, b.low, b.close, b.volume] for b in bars)
        os.replace(tmp, path)
    except OSError:        # 另一个进程正好在读这个文件：缓存写不进去不要紧
        pass


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except OSError:
        pass


def market_phase(now=None):
    """'live' = 交易时段（最后一根 K 线还在变），'closed' = 其它时间。"""
    now = now or dt.datetime.now()
    return "live" if now.weekday() < 5 and LIVE_START <= now.time() < CLOSE_TIME else "closed"


def bar_forming(date, now=None):
    """这根 K 线是不是今天还没走完的那根。"""
    now = now or dt.datetime.now()
    return date == now.strftime("%Y-%m-%d") and now.time() < CLOSE_TIME


def _expected_last(now):
    """到这一刻，最后一根已经走完的日 K 线是哪天的：收盘以后是今天，之前是上一个工作日。
    节假日它还会更早，所以一只一天最多取一次，取不到就这么放着。"""
    day = now.date()
    if now.time() < CLOSE_TIME:
        day -= dt.timedelta(days=1)
    while day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    return day.isoformat()


def _history(symbol, now):
    """不复权的日线，到最新一根为止。缓存够新、或者现在不该取数，就用缓存。
    取不到、又有旧缓存的：记到 STALE 里先用旧的；连缓存都没有才抛。一分钟里同一只不重试第二遍。"""
    today = now.strftime("%Y-%m-%d")
    bars = _load_cache(_raw_path(symbol))
    stamp = _fetched.get(symbol)
    if (stamp and stamp[0] == today) or (bars and bars[-1].date >= _expected_last(now)):
        STALE.discard(symbol)
        return bars
    if bars and not fetch_allowed(symbol):
        STALE.discard(symbol)      # 现在不取数：缓存里的先用着，不算“没取到”
        return bars
    if time.time() - _failed.get(symbol, 0.0) < 60:
        if bars:
            return bars
        raise RuntimeError("%s 的日线刚才没取到，过一会儿再试" % symbol)
    try:
        fresh = sources.fetch_kline(symbol, BAR_COUNT)
    except Exception:  # noqa: BLE001 - 全都不通
        _failed[symbol] = time.time()
        STALE.add(symbol)
        if not bars:
            raise
        return bars
    _fetched[symbol] = (today, now.time() >= periods.CLOSE_TIME)      # 收盘以后取的，历史里的今天这根才是最终的
    STALE.discard(symbol)
    if not bars or fresh[-1].date >= bars[-1].date:      # 别让数据落后的那家把新 K 线盖掉
        bars = fresh
        _save_cache(_raw_path(symbol), bars)
    return bars


def _factors(symbol, now):
    """{除权日: 从这一天起通用的累计因子}。缓存在 data/bars/<代码>.factors.json，FACTOR_DAYS 天刷新一次，一天最多试一次；
    跟日线一样只在取数的时候才联网。取不到、又没有缓存的返回 None（先按不复权算，状态行会说一声）；取到了但一只没除权过的，是空表。"""
    path, today = _factor_path(symbol), now.strftime("%Y-%m-%d")
    saved = _load_json(path)
    saved = saved if isinstance(saved, dict) and isinstance(saved.get("table"), list) else None
    try:
        age = (now.date() - dt.date.fromisoformat(saved["at"])).days
    except (TypeError, KeyError, ValueError):
        age = FACTOR_DAYS
    if age >= FACTOR_DAYS and _tried.get(symbol) != today and fetch_allowed(symbol):
        _tried[symbol] = today
        try:
            saved = {"at": today, "table": sources.fetch_factors(symbol)}
            _save_json(path, saved)
        except Exception:  # noqa: BLE001 - 新浪不通：有旧表用旧的
            pass
    if saved is None:
        return None
    table = {}
    for date, factor in saved["table"]:
        try:
            if float(factor) > 0:
                table[str(date)] = float(factor)
        except (TypeError, ValueError):
            continue
    return table


def _adjust(bars, table, mode):
    """每根 K 线乘它那一天的累计因子。前复权再除以最新的因子，最近的价格就是真实价格。"""
    if mode == "none" or not table:
        return list(bars)
    dates = sorted(table)
    values = [table[d] for d in dates]
    latest = values[-1]
    out, i = [], -1
    for bar in bars:
        while i + 1 < len(dates) and dates[i + 1] <= bar.date:
            i += 1
        k = values[i] if i >= 0 else 1.0                 # 第一回除权之前的不乘
        out.append(bar.scaled(k / latest if mode == "qfq" else k))
    return out


def _today_bar(quote, today):
    """今天这根：实时报价里的开、高、低、收和成交量（不复权的真实数字）。报价不是今天的、或者没有价格的，不拼。"""
    if not quote or quote.date != today.replace("-", "") or not quote.price or quote.price != quote.price or quote.price <= 0:
        return None
    c = quote.price
    o = quote.open if quote.open and quote.open > 0 else c
    h = max(quote.high if quote.high and quote.high > 0 else c, o, c)
    low = min(quote.low if quote.low and quote.low > 0 else c, o, c)
    volume = quote.volume if quote.volume and quote.volume > 0 else 0.0
    return Bar(today, o, h, low, c, volume)


def get_bars(symbol, adjust="qfq", now=None, quote=None, settled=False):
    """某标的的日线，最新一根在最后。历史是不复权的日线乘复权因子；今天这根（有的话）用实时报价拼。
    settled=True 只算已经走完的 K 线（盘前提醒按昨天收盘算，今天集合竞价的那点波动不算）。
    历史取不到、又没有缓存时抛异常。"""
    now = now or dt.datetime.now()
    mode = adjust_mode(symbol, adjust)
    with _lock:
        raw = _history(symbol, now)
        table = _factors(symbol, now) if mode != "none" else {}
        if mode != "none" and table is None:
            NOFACTORS.add(symbol)
        else:
            NOFACTORS.discard(symbol)
        table, today = table or {}, now.strftime("%Y-%m-%d")
        bars = _adjust(raw, table, mode)
        if settled:
            return [b for b in bars if b.date < today]
        bar = _today_bar(quote, today)       # 报价不是今天的、或者没有价格的：不拼
        if bar is None:
            return bars
        if not bars or bars[-1].date < today:
            return bars + _adjust([bar], table, mode)
        if _fetched.get(symbol) != (today, True):        # 历史里的今天这根是盘中哪一刻取的，不算数，换成最新的报价
            bars[-1] = _adjust([bar], table, mode)[0]
        return bars


# ---------- 基本数据：换手率、成交额、量比（公式里的 HSL、AMOUNT、LB）----------

def _num(x):
    """报价、记录里的一个数：是数就是它，None 和无效值都是无效值。"""
    return float(x) if isinstance(x, (int, float)) and x == x else float("nan")


def volume_ratio(dates, volumes, quote=None, now=None):
    """量比，和同花顺一个口径：当天的成交量 ÷ 过去 5 日每分钟的平均成交量（一天按 240 分钟算）。
    走完的日子就是 当天量 ÷ 前 5 日均量（前 5 根里有一根没有数就不算）；最新这根是今天还没走完的，成交量按已交易的时间折算
    （午休不算）。dates、volumes 是日线的日期和成交量（手），返回逐根的量比，算不出的是无效值。"""
    v = np.asarray(volumes, float)
    out = np.full(len(v), np.nan)
    if len(v) > 5:
        with np.errstate(all="ignore"):
            out[5:] = v[5:] / sliding_window_view(v, 5)[:-1].mean(axis=1)
    now = now or dt.datetime.now()
    if quote is not None and len(v) and bar_forming(dates[-1], now) and quote.date == now.strftime("%Y%m%d") \
            and isinstance(quote.time, str) and len(quote.time) >= 5 and out[-1] == out[-1]:
        index = minute_index(int(quote.time[:2]), int(quote.time[3:5]))
        out[-1] *= 240.0 / max(1, 120 if index is None else index)
    return out.tolist()


def basic_series(symbol, bars, quote=None, now=None, records=None):
    """给公式解释器的三列，按日线的日期对齐：{"amount" | "turnover" | "volume_ratio": {日期: 值}}。
    成交额、换手率记过账的日子最准（records 是 store 里这只的记录：{"shares": 流通股本, "days": {日期: {…}}}）；
    没记账的日子，换手率用当天的成交量 ÷ 流通股本估一个（流通股本按现在的算，所以是估算）；
    量比整天都能从成交量算。今天这根用实时报价里的：换手率报价里没有时，用成交量 ÷ 流通股本。"""
    records = records if isinstance(records, dict) else {}
    dates = [b.date for b in bars]
    extra = {"amount": {}, "turnover": {}}
    for date, row in (records.get("days") or {}).items():
        if isinstance(row, dict):
            for key in ("amount", "turnover"):
                value = _num(row.get(key))
                if value == value:
                    extra[key][date] = value
    shares = _num(records.get("shares"))
    if shares > 0:                                    # 记账以前的日子：成交量(手)×100 ÷ 流通股本，换成百分数
        for date, bar in zip(dates, bars):
            volume = _num(bar.volume)
            if date not in extra["turnover"] and volume > 0:
                extra["turnover"][date] = volume * 10000.0 / shares
    extra["volume_ratio"] = {date: value for date, value in zip(dates, volume_ratio(dates, [b.volume for b in bars], quote, now))
                             if value == value}
    now = now or dt.datetime.now()
    if quote is not None and dates and dates[-1] == now.strftime("%Y-%m-%d") and quote.date == now.strftime("%Y%m%d"):
        turnover = _num(quote.turnover)
        if turnover != turnover and shares > 0:
            turnover = _num(quote.volume) * 10000.0 / shares      # 报价里没给换手率（新浪）：成交量(手)×100 ÷ 流通股本，再换成百分数
        if turnover == turnover:
            extra["turnover"][dates[-1]] = turnover
        if _num(quote.amount) > 0:
            extra["amount"][dates[-1]] = _num(quote.amount)
    return extra


# ---------- 分时线：行情页「多股同列」用 ----------

_minute_cache = {}      # {代码: (取到的时刻, MinuteChart)}

MINUTE_RETRY = 600      # 不在盯盘的时段，多股同列开着的时候：这么久（秒）以内不为同一只再取分时


def get_minute(symbol, now=None, max_age=MINUTE_FRESH, fetch=True, permit=False):
    """最近一个交易日的分时线。这么久以内取过就用上回的；现在能联网（交易时段里，或者这只被点了名）才取，
    不能联网、或者三家都不通：有上回取到的就给那份，从来没有才是 None。
    fetch=False 是只用缓存（不盯盘的时候取过一回就不再联网），过没过 MINUTE_RETRY 由调用的人算；
    permit=True 是不看着闸门（页面为分时单独取这一回，不走点名的路，免得把这只的日线也放到闸门外）。"""
    with _lock:
        hit = _minute_cache.get(symbol)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    if not fetch or not (permit or fetch_allowed(symbol)):
        return hit[1] if hit else None
    try:
        chart = sources.fetch_minute(symbol)
    except Exception:  # noqa: BLE001 - 都不通：先用上回那份
        return hit[1] if hit else None
    with _lock:
        _minute_cache[symbol] = (time.time(), chart)
    return chart


# ---------- 周线、月线：从日线合成 ----------

def aggregate(daily, period):
    """把日线合成周线、月线：开取第一根、高取最高、低取最低、收取最后一根、成交量相加。日期用周一、1 号。"""
    out = []
    for bar in daily:
        key = periods.pid(bar.date, period)
        if not out or out[-1].date != key:
            out.append(Bar(key, bar.open, bar.high, bar.low, bar.close, bar.volume))
            continue
        last = out[-1]
        last.high, last.low, last.close, last.volume = (
            max(last.high, bar.high), min(last.low, bar.low), bar.close, last.volume + bar.volume)
    return out


def period_series(daily, period):
    """日线合成的周线、月线。合出来的第一根往往只有半周、半个月，不要。"""
    agg = aggregate(daily, period)
    return agg[1:] if len(agg) > 1 else agg


def partial(daily, coarse, through):
    """到 through 这一天为止，这一周 / 这一个月的 K 线长什么样：开高低收、量只算到这一天。
    组合做法回看“那几天周线那根成不成立”时用它，不偷看后面的行情。"""
    start = periods.pid(through, coarse)
    inside = [b for b in daily if start <= b.date <= through]
    if not inside:
        return None
    return Bar(start, inside[0].open, max(b.high for b in inside), min(b.low for b in inside),
               inside[-1].close, sum(b.volume for b in inside))
