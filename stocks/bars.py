"""一根 K 线、一条实时报价。单独放一个文件：数据源（sources.py）和行情（quotes.py）都要用，免得它俩互相引用。"""


class Bar:
    __slots__ = ("date", "open", "high", "low", "close", "volume")

    def __init__(self, date, open_, high, low, close, volume):
        self.date, self.open, self.high, self.low, self.close, self.volume = date, open_, high, low, close, volume

    def scaled(self, k):
        """四个价格同乘一个数。"""
        return Bar(self.date, self.open * k, self.high * k, self.low * k, self.close * k, self.volume)

    def __repr__(self):
        return "Bar(%s, %s, %s, %s, %s, %s)" % (self.date, self.open, self.high, self.low, self.close, self.volume)


class Quote:
    """一标的的实时报价。price_text 是报价表上显示的写法。volume 一律是手，amount 是元。
    turnover 是换手率（%），float_cap 是流通股本（股）：腾讯、东财的报价里有，新浪的没有（None）。
    bids、asks 是五档盘口：买一…买五、卖一…卖五，每档 [价, 量(手)]，最好的一档在前。腾讯、新浪给全五档，东财只有买一、卖一
    （量是 None）；指数、取不到的是空名单，老的报价里是 None。limit_up、limit_down 是今天的涨停价、跌停价：只有腾讯的报价里
    带着（指数回的是 -1，也当没给），别家要按昨收自己算（见 quotes.limit_prices）。"""
    __slots__ = ("symbol", "name", "price", "prev_close", "open", "high", "low", "volume", "amount", "pct",
                 "time", "price_text", "date", "turnover", "float_cap", "bids", "asks", "limit_up", "limit_down")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


class MinuteChart:
    """一天的分时线。points 是 [(第几分钟, 价格, 均价)，…]：第几分钟 0 是 9:30，120 是 11:30，121 是 13:01，240 是 15:00
    （见 minute_index）；均价可能没有（无效值）。date 是 "YYYY-MM-DD"。"""
    __slots__ = ("symbol", "date", "prev_close", "points")

    def __init__(self, symbol, date, prev_close, points):
        self.symbol, self.date, self.prev_close, self.points = symbol, date, prev_close, points

    def rows(self):
        """给网页用的：[[分钟, 价格, 均价], …]。没有均价的（指数、还没成交的第一分钟）是 None——JSON 里不能放 NaN。"""
        return [[m, p, a if a == a else None] for m, p, a in self.points]


def minute_index(hour, minute):
    """几点几分是当天的第几分钟：9:30 是 0，11:30 是 120，13:01 是 121，15:00 是 240。9:30 以前的（集合竞价）算 9:30，
    午休里的不算（None），收盘以后的算 15:00。"""
    t = hour * 60 + minute
    if t <= 570:
        return 0
    if t <= 690:
        return t - 570
    if t < 781:
        return None
    return min(t - 660, 240)


def is_index(symbol):
    """上证、深证的指数和北证 50：它们没有复权这回事。"""
    return symbol.startswith("sh000") or symbol.startswith("sz399") or symbol == "bj899050"
