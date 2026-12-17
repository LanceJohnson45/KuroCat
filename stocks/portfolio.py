"""模拟持仓：一笔虚拟资金，按限价单模拟买卖，到价才成交。

「自选」页顶上的「模拟持仓」板块用它（webui.py），小猫的持仓盈亏提醒也读它（monitor.py、narrative.py），AI 的持仓分析
也是（ai.py）。数据在 data/portfolio.json：资金、持仓、挂单、成交记录、当天的买卖。

规矩（都照实盘来）：
- 一律到价才成交：买入挂单等卖一低于或等于委托价，卖出挂单等买一高于或等于委托价，每回行情来了对一遍（monitor 的
  quotes 事件带着这一回新取到的报价，只用新取的，不拿存着的旧报价对）。成交价就是委托价。取不到盘口的行情源用最新价判断。
  挂单一直有效，成交或者撤单为止；所以收盘后下的单要等开盘。
- 下单就冻结：买入挂单占着资金，卖出挂单占着股数；撤单解冻。
- 买入 100 股整数倍；卖出 100 股整数倍，或者一次性全卖。T+1：今天买的明天才能卖。
- 手续费照实盘：佣金万 2.5（最低 5 元）双向，印花税卖出万 5，过户费双向万 0.1。「登记已有持仓」按填的成本价算，不收。
- 限价要在当天的跌停价和涨停价之间（quotes.limits）。
- 买入不在自选里的股票时自动把它加进自选（行情、信号、小猫的提醒照常有）。"""
import datetime as dt
import math
import re
import threading
import uuid

import quotes

LOT = 100                                         # 一手多少股
COMMISSION, COMMISSION_MIN = 0.00025, 5.0         # 佣金（最低 5 元）
STAMP_DUTY, TRANSFER_FEE = 0.00005, 0.00001       # 印花税（只有卖出收）、过户费
DEFAULT_CAPITAL = 100000.0
CAPITAL_MIN, CAPITAL_MAX = 1000.0, 1e9
HOLDINGS_STEPS = (5, 10, 15, 30, 60)              # 盘中多久说一遍持仓盈亏（分钟）；提醒页的滑条
DEFAULT_MINUTES = 15
TRADES_KEPT = 200                                 # 成交记录留这么多条
TRADES_SHOWN = 12                                 # 板块上「今日成交」最多列这么多条
SYMBOL = re.compile(r"(sh|sz|bj)\d{6}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def fee(side, price, shares):
    """这一笔的手续费：佣金（最低 5 元）、过户费，卖出再加印花税。四舍五入到分。"""
    amount = price * shares
    total = max(COMMISSION_MIN, amount * COMMISSION) + amount * TRANSFER_FEE
    if side == "sell":
        total += amount * STAMP_DUTY
    return round(total + 1e-9, 2)


def _yuan(x):
    return "%.2f" % x


def _price(x, decimals=2):
    """价格按这只的位数写：股票两位，ETF/基金三位。"""
    return ("%." + str(decimals) + "f") % x


def _fresh(capital):
    return {"capital": float(capital), "cash": float(capital), "positions": {}, "orders": [], "trades": [],
            "today": {"day": "", "trades": {}}}


def _number(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if n == n and n != math.inf else None


def _today(now):
    return now.strftime("%Y-%m-%d")


class Portfolio:
    """资金、持仓、挂单、成交都在这儿，存在 data/portfolio.json，只有这个对象读写它。"""

    def __init__(self, store, monitor=None, log=print):
        self.store, self.monitor, self.log = store, monitor, log
        self.lock = threading.RLock()
        self._data = None

    # ---------- 存取 ----------
    @property
    def data(self):
        if self._data is None:
            self._data = self._load()
        return self._data

    def _load(self):
        saved = self.store.read_json("portfolio.json", None)
        data = _fresh(DEFAULT_CAPITAL)
        if isinstance(saved, dict):
            cash, capital = _number(saved.get("cash")), _number(saved.get("capital"))
            if cash is not None:
                data["cash"] = round(cash, 2)
            data["capital"] = round(capital, 2) if capital is not None and capital > 0 else data["cash"]
            for key in ("positions", "orders", "trades"):
                if isinstance(saved.get(key), (dict, list)):
                    data[key] = saved[key]
            today = saved.get("today")
            if isinstance(today, dict) and isinstance(today.get("trades"), dict):
                data["today"] = {"day": today.get("day") or "", "trades": today["trades"]}
        return data

    def _save(self):
        self.store.write_json("portfolio.json", self.data)

    def _roll(self, now):
        """换了日子：昨天的买卖记录翻篇（T+1 的可用股数也就跟着放开）。"""
        if self.data["today"]["day"] != _today(now):
            self.data["today"] = {"day": _today(now), "trades": {}}
            self._save()

    def symbols(self):
        """要取行情的代码：持仓里的、挂单里的。"""
        with self.lock:
            return sorted(set(self.data["positions"]) | {o["symbol"] for o in self.data["orders"] if o.get("symbol")})

    # ---------- 到价成交 ----------
    def on_quotes(self, found, now=None):
        """每回行情来了对一遍挂单。found 是这一回新取到的 {代码: Quote}。返回这一回成交了的单子。"""
        if not found:
            return []
        now = now or dt.datetime.now()
        done = []
        with self.lock:
            self._roll(now)
            for order in list(self.data["orders"]):
                quote = found.get(order["symbol"])
                if quote is not None and self.reached(order, quote):
                    self._fill(order, now, "order")
                    done.append(order)
            if done:
                self._save()
        return done

    @staticmethod
    def reached(order, quote):
        """这单到了价没有：买入等卖一（取不到盘口就看最新价）低于或等于委托价，卖出等买一高于或等于委托价。"""
        bids, asks = quotes.book(quote)
        price = _number(quote.price)
        if order["side"] == "buy":
            touch = asks[0][0] if asks else price
            return touch is not None and touch > 0 and touch <= order["price"] + 1e-9
        touch = bids[0][0] if bids else price
        return touch is not None and touch > 0 and touch >= order["price"] - 1e-9

    def _fill(self, order, now, kind):
        """成交（kind 是 order 限价单到了价、entry 登记已有持仓）：改现金和持仓，记一笔成交，记进当天的买卖。"""
        data, symbol, side = self.data, order["symbol"], order["side"]
        price, shares = order["price"], int(order["shares"])
        amount = round(price * shares, 2)
        cost = fee(side, price, shares) if kind == "order" else 0.0
        pos = data["positions"].setdefault(symbol, {"name": order["name"], "shares": 0, "cost": 0.0})
        name = order["name"] or pos.get("name") or symbol
        pos["name"] = name
        if side == "buy":
            held = float(pos.get("cost") or 0.0) * int(pos.get("shares") or 0)
            pos["cost"] = (held + amount + cost) / (int(pos.get("shares") or 0) + shares)
            pos["shares"] = int(pos.get("shares") or 0) + shares
            data["cash"] = round(data["cash"] - amount - cost, 2)
        else:
            pos["shares"] = int(pos.get("shares") or 0) - shares
            if pos["shares"] <= 0:
                del data["positions"][symbol]
            data["cash"] = round(data["cash"] + amount - cost, 2)
        if order.get("id"):
            data["orders"] = [o for o in data["orders"] if o.get("id") != order["id"]]
        trade = {"time": now.strftime("%Y-%m-%d %H:%M:%S"), "day": _today(now), "symbol": symbol, "name": name, "side": side,
                 "price": price, "shares": shares, "amount": amount, "fee": cost, "kind": kind}
        if order.get("day_bought"):
            trade["day_bought"] = order["day_bought"]
        data["trades"].insert(0, trade)
        del data["trades"][TRADES_KEPT:]
        if kind != "entry" or order["day_bought"] == _today(now):     # 登记的是以前买的：不算今天的买入
            day = data["today"]["trades"].setdefault(symbol, {"name": name, "bought": 0, "paid": 0.0, "sold": 0, "got": 0.0})
            if side == "buy":
                day["bought"] += shares
                day["paid"] += amount + cost
            else:
                day["sold"] += shares
                day["got"] += amount - cost
        text = "模拟%s %s %s × %d 股，%s 元" % ("成交" if kind == "order" else "登记", "买入" if side == "buy" else "卖出", name, shares, _yuan(amount))
        if cost:
            text += "，手续费 %s 元" % _yuan(cost)
        self.log(text + "。")

    # ---------- 冻结、可用 ----------
    def frozen_cash(self):
        """买入挂单占着的资金（含手续费）。"""
        return round(sum(o["amount"] + fee("buy", o["price"], o["shares"]) for o in self.data["orders"] if o["side"] == "buy"), 2)

    def frozen_shares(self, symbol):
        """这只的卖出挂单占着的股数。"""
        return sum(int(o["shares"]) for o in self.data["orders"] if o["side"] == "sell" and o["symbol"] == symbol)

    def available_cash(self):
        return round(self.data["cash"] - self.frozen_cash(), 2)

    def sellable(self, symbol):
        """这只现在能卖多少股：持仓 − 今天买的 − 卖出挂单占着的。"""
        pos = self.data["positions"].get(symbol)
        if not pos:
            return 0
        today = self.data["today"]["trades"].get(symbol)
        return max(0, int(pos["shares"]) - (int(today["bought"]) if today else 0) - self.frozen_shares(symbol))

    def affordable(self, price):
        """按这个价最多能买多少股（留足手续费，算成整手）。"""
        budget = self.available_cash()
        if not price or price <= 0 or budget <= 0:
            return 0
        shares = int(budget / (price * (1 + COMMISSION + TRANSFER_FEE)) / LOT) * LOT
        while shares > 0 and shares * price + fee("buy", price, shares) > budget + 1e-6:
            shares -= LOT
        return shares

    # ---------- 下单、撤单、登记、重置 ----------
    @staticmethod
    def _check(symbol, price, shares, decimals=2):
        if not isinstance(symbol, str) or not SYMBOL.fullmatch(symbol):
            raise ValueError("股票代码不对，要像 sh600900、sz000425 这样带市场的代码")
        price, shares = _number(price), _number(shares)
        if price is None or price <= 0:
            raise ValueError("限价要填一个正数")
        unit = 10 ** decimals
        if abs(price * unit - round(price * unit)) > 1e-6:
            if decimals == 3:
                raise ValueError("价格最多写到厘（三位小数，ETF、基金价格到厘）")
            raise ValueError("价格最多写到分（两位小数）")
        if shares is None or shares <= 0 or shares != int(shares):
            raise ValueError("数量要填整数的股数")
        return round(price + 1e-9, decimals), int(shares)

    def place(self, symbol, side, price, shares, quote, now=None):
        """下一张限价单。不合规矩的抛 ValueError（页面上原样显示）。quote 是这只最新的报价（看名字、涨跌停价）。
        到了价的单子也先挂上，等下一回行情来了对一遍再成交——和实盘一个样。返回这张单子。"""
        now = now or dt.datetime.now()
        if side not in ("buy", "sell"):
            raise ValueError("没有这种买卖")
        if quotes.is_index(symbol):
            raise ValueError("指数不能买卖，模拟交易只做股票和 ETF")
        decimals = quotes.price_decimals(symbol)
        price, shares = self._check(symbol, price, shares, decimals)
        if quote is None or not _number(quote.price):
            raise ValueError("取不到这只的行情，先在代码框里回车查一下")
        up, down = quotes.limits(quote)
        if up and down and not down - 1e-9 <= price <= up + 1e-9:
            raise ValueError("限价要在今天的跌停价 %s 和涨停价 %s 之间" % (_price(down, decimals), _price(up, decimals)))
        name = quote.name or symbol
        with self.lock:
            self._roll(now)
            order = {"id": uuid.uuid4().hex[:12], "symbol": symbol, "name": name, "side": side, "price": price, "shares": shares,
                     "amount": round(price * shares, 2), "time": now.strftime("%Y-%m-%d %H:%M:%S")}
            if side == "buy":
                if shares % LOT:
                    raise ValueError("买入要 100 股的整数倍")
                need = order["amount"] + fee("buy", price, shares)
                if need > self.available_cash() + 1e-6:
                    raise ValueError("可用资金不够：要 %s 元，可用 %s 元" % (_yuan(need), _yuan(self.available_cash())))
            else:
                free = self.sellable(symbol)
                if shares > free:
                    raise ValueError("可卖的不够：现在能卖 %d 股" % free)
                if shares % LOT and shares != free:
                    raise ValueError("卖出要 100 股的整数倍（或者一次全卖）")
            self.data["orders"].append(order)
            self._save()
            self._watch(symbol, name)
        self.log("模拟挂单：%s %s %s × %d 股，等到了价成交。" % ("买入" if side == "buy" else "卖出", name, _price(price, decimals), shares))
        return order

    def _watch(self, symbol, name):
        """买入的股票不在自选里：加进去（行情、信号、小猫的提醒照常有）。"""
        if symbol not in {w["symbol"] for w in self.store.watchlist()}:
            self.store.add_symbols([(symbol, name)])
            self.log("「%s」不在自选里，替你加进去了。" % (name or symbol))

    def cancel(self, oid):
        with self.lock:
            for order in self.data["orders"]:
                if order.get("id") == oid:
                    self.data["orders"].remove(order)
                    self._save()
                    self.log("撤单：%s %s %s × %d 股。" % ("买入" if order["side"] == "buy" else "卖出", order["name"],
                                                          _price(order["price"], quotes.price_decimals(order["symbol"])), order["shares"]))
                    return order
        raise ValueError("这张单子不在了（可能已经成交，或者已经撤了）")

    def entry(self, symbol, price, shares, day, quote, now=None):
        """登记一笔以前买的持仓：按填的成本价算已经拿着，占用资金，不收手续费。
        day 是买入那天（YYYY-MM-DD）：今天登记今天买的，今天不能卖；以前的全部可用。"""
        now = now or dt.datetime.now()
        if quotes.is_index(symbol):
            raise ValueError("指数不能买卖，模拟交易只做股票和 ETF")
        price, shares = self._check(symbol, price, shares, quotes.price_decimals(symbol))
        if shares % LOT:
            raise ValueError("股数要 100 股的整数倍")
        day = str(day or "")
        if not DAY.fullmatch(day) or day > _today(now):
            raise ValueError("买入日期要填今天或者以前的（年-月-日）")
        if quote is None or not _number(quote.price):
            raise ValueError("取不到这只的行情，先在代码框里回车查一下")
        name = quote.name or symbol
        need = round(price * shares, 2)
        with self.lock:
            self._roll(now)
            if need > self.available_cash() + 1e-6:
                raise ValueError("可用资金不够登记这一笔：要 %s 元，可用 %s 元。重置的时候把初始资金设大一点" % (_yuan(need), _yuan(self.available_cash())))
            self._fill({"id": None, "symbol": symbol, "name": name, "side": "buy", "price": price, "shares": shares, "day_bought": day}, now, "entry")
            self._save()
            self._watch(symbol, name)
        return need

    def reset(self, capital):
        """从头来：清空持仓、挂单、成交记录，换一笔新的初始资金。"""
        capital = _number(capital)
        if capital is None or not CAPITAL_MIN <= capital <= CAPITAL_MAX:
            raise ValueError("初始资金要在 %s 到 %s 元之间" % ("{:,.0f}".format(CAPITAL_MIN), "{:,.0f}".format(CAPITAL_MAX)))
        with self.lock:
            self._data = _fresh(capital)
            self._save()
        self.log("模拟持仓重置了：初始资金 %s 元。" % "{:,.2f}".format(capital))
        return self.view({}, dt.datetime.now())

    # ---------- 提醒页的开关、间隔 ----------
    def remind(self):
        saved = self.store.settings().get("holdings")
        saved = saved if isinstance(saved, dict) else {}
        minutes = saved.get("minutes")
        return {"on": bool(saved.get("on", True)), "minutes": minutes if minutes in HOLDINGS_STEPS else DEFAULT_MINUTES,
                "steps": [[m, "%d 分钟" % m] for m in HOLDINGS_STEPS]}

    def set_remind(self, fields):
        if not isinstance(fields, dict):
            raise ValueError("请求格式不对")
        with self.lock:
            settings = self.store.settings()
            saved = settings.get("holdings")
            saved = dict(saved) if isinstance(saved, dict) else {}
            changed = False
            if "on" in fields:
                if not isinstance(fields["on"], bool):
                    raise ValueError("开关只能是开或者关")
                saved["on"], changed = fields["on"], True
            if "minutes" in fields:
                if fields["minutes"] not in HOLDINGS_STEPS:
                    raise ValueError("这个间隔不在档位里：%r" % (fields["minutes"],))
                saved["minutes"], changed = fields["minutes"], True
            if not changed:
                raise ValueError("没有要改的设置")
            settings["holdings"] = saved
            self.store.save_settings(settings)
        return self.remind()

    # ---------- 给页面、小猫、AI 看的 ----------
    def _day_pnl(self, base, shares, trades):
        """这一只今天的盈亏：手里的股票相对昨收的涨跌，加上今天买卖相对昨收赚的（卖了比昨收高的、买了比昨收低的）。
        base 是昨收（没有就用现价：只剩今天买卖的差价）。"""
        pnl = (base[1] - base[0]) * shares
        if trades:
            pnl += (trades.get("got", 0.0) - base[0] * trades.get("sold", 0)) + (base[0] * trades.get("bought", 0) - trades.get("paid", 0.0))
        return round(pnl, 2)

    def view(self, last=None, now=None):
        """资产概况、每一行的持仓、挂单、今天的成交。last 是 {代码: Quote}（monitor.last_quotes）；取不到行情的按成本算。"""
        now = now or dt.datetime.now()
        last = last or {}
        with self.lock:
            self._roll(now)
            data = self.data
            frozen = self.frozen_cash()
            rows, day_total = [], 0.0
            for symbol in sorted(set(data["positions"]) | set(data["today"]["trades"]), key=lambda s: (s not in data["positions"], s)):
                pos = data["positions"].get(symbol)
                trades = data["today"]["trades"].get(symbol) or {}
                quote = last.get(symbol)
                price = _number(quote.price) if quote is not None else None
                prev = _number(quote.prev_close) if quote is not None else None
                if not pos:                               # 今天卖光了：这一行只为了当天的盈亏不算丢
                    if trades.get("bought"):
                        base = prev if prev and prev > 0 else trades["paid"] / trades["bought"]
                    elif trades.get("sold") and not (prev and prev > 0):
                        base = None                       # 昨收不知道：卖出的那笔今天赚了多少算不出来
                    else:
                        base = prev
                    day_total += self._day_pnl((base, price or base), 0, trades) if base else 0.0
                    continue
                shares, cost = int(pos["shares"]), float(pos.get("cost") or 0.0)
                if not price or price <= 0:               # 取不到行情：按成本算，别让总资产突然缩水
                    price, prev = cost, None
                value = round(price * shares, 2)
                day = self._day_pnl((prev if prev and prev > 0 else price, price), shares, trades)
                day_total += day
                start = prev * (shares + trades.get("sold", 0) - trades.get("bought", 0)) if prev and prev > 0 else 0.0    # 昨天收盘时这一笔值多少
                rows.append({"symbol": symbol, "name": pos.get("name") or symbol, "shares": shares, "available": self.sellable(symbol),
                             "cost": cost, "price": price, "pct": round((price / prev - 1) * 100, 2) if prev and prev > 0 else None,
                             "market": value, "pnl": round((price - cost) * shares, 2),
                             "pnlPct": round((price / cost - 1) * 100, 2) if cost > 0 else None, "day": day,
                             "dayPct": round(day / start * 100, 2) if start > 0 else None})      # 全是今天买的：没有“昨天的市值”，不算百分比
            rows.sort(key=lambda r: -r["market"])      # 市值大的在前
            market = round(sum(r["market"] for r in rows), 2)
            total = round(data["cash"] + market, 2)     # 挂单买入的钱成交时才扣：算总资产别再把「冻结」加一遍（那样一张单子就能凭空多出一份钱）
            capital = data["capital"] or total
            base_total = total - day_total
            today = _today(now)
            return {
                "capital": capital, "cash": round(data["cash"], 2), "frozen": frozen, "available": self.available_cash(),
                "market": market, "total": total, "pnl": round(total - capital, 2),
                "pnlPct": round((total / capital - 1) * 100, 2) if capital > 0 else None,
                "day": round(day_total, 2), "dayPct": round(day_total / base_total * 100, 2) if base_total > 0 else None,
                "positions": rows, "empty": not data["positions"],
                "orders": [dict(o) for o in data["orders"]],
                "trades": [dict(t) for t in data["trades"] if t.get("day") == today][:TRADES_SHOWN],
                "remind": self.remind()}

    def signature(self, view=None):
        """今天的盈亏和成交笔数：和上回一样的话小猫不重复说。"""
        view = view or self.view()
        return (view["day"], len(view["trades"]))
