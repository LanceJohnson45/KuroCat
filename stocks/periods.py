"""K 线周期和「总信号」里的做法。

做短线看日线，做中长线看周线，做长线看月线；组合做法要两个周期的 K 线同时成立，才算一个信号。
这里只管日历和说法：一个日期属于哪一周、哪一月，一根周 K 线、月 K 线走完没有，各个周期怎么叫。
取数在 quotes.py，怎么算在 monitor.py。
"""
import calendar
import datetime as dt

PERIODS = (("day", "日线"), ("week", "周线"), ("month", "月线"))     # 从细到粗
LABEL = dict(PERIODS)
MARK = {"day": "日", "week": "周", "month": "月"}                    # “5 周内”“金叉（周）”里的那个字
ALL = tuple(p for p, _ in PERIODS)
DEFAULT_MODE = "short"
CLOSE_TIME = dt.time(15, 5)       # 15:00 收市，留几分钟给数据源落地。日线那边的 quotes.bar_forming 用的也是它

# (代号, 名字, 用哪几根 K 线（细的在前）, 选了它之后页面上的一句说明)
MODES = (
    ("short", "做短线", ("day",), "所有信号按日线算。"),
    ("mid", "做中长线", ("week",), "所有信号按周线算。周线这一根周五收盘才确认，周中算“盘中未确认”。"),
    ("long", "做长线", ("month",), "所有信号按月线算。月线这一根月底收盘才确认，月中算“盘中未确认”。"),
    ("short+mid", "短线 + 中长线", ("day", "week"), "日线今天这根、周线本周这根都成立，才算信号。周线要到周五收盘才确认。"),
    ("long+short", "长线 + 短线", ("day", "month"), "日线今天这根、月线本月这根都成立，才算信号。月线要到月底收盘才确认。"),
    ("mid+long", "中长线 + 长线", ("week", "month"), "周线本周这根、月线本月这根都成立，才算信号。月线要到月底收盘才确认。"),
)

# 换了做法、点了刷新，小猫先说的那一句
ANNOUNCE = {
    "short": "当前我们进入了短线状态，所有信号按日线算。",
    "mid": "当前我们进入了中长线状态，所有信号按周线算。",
    "long": "当前我们进入了长线状态，所有信号按月线算。",
    "short+mid": "当前我们进入了短线加中长线状态，日线和周线同一周都成立才算信号。",
    "long+short": "当前我们进入了长线加短线状态，月线和日线同一个月都成立才算信号。",
    "mid+long": "当前我们进入了中长线加长线状态，周线和月线同一个月都成立才算信号。",
}
PENDING = {"week": "周线要到周五收盘才确认。", "month": "月线要到月底收盘才确认。"}      # 组合做法里，粗周期那根还没走完时多说的一句

_MODES = {mode[0]: mode for mode in MODES}


def known(mode):
    return isinstance(mode, str) and mode in _MODES


def periods_of(mode):
    """这个做法用哪几根 K 线，细的在前。不认识的做法就是做短线。"""
    return _MODES[mode][2] if known(mode) else _MODES[DEFAULT_MODE][2]


def label(mode):
    return _MODES[mode][1] if known(mode) else _MODES[DEFAULT_MODE][1]


def hint(mode):
    return _MODES[mode][3] if known(mode) else _MODES[DEFAULT_MODE][3]


def announce(mode):
    return ANNOUNCE[mode] if known(mode) else ANNOUNCE[DEFAULT_MODE]


def scope(used):
    """提醒标题里的周期标记：做短线没有；其余是“周线”“日线+周线”这样的。"""
    if len(used) == 1:
        return "" if used[0] == "day" else LABEL[used[0]]
    return "+".join(LABEL[p] for p in used)


def pid(date, period="day"):
    """一个交易日属于哪一周、哪一月：拿那一周的周一、那一个月的 1 号当这一根 K 线的记号。日线原样。
    接口的周线、月线是按最后一个交易日标日期的（周五、月底），统一改成这个记号，日线合出来的才和它对得上。"""
    if period == "day":
        return date
    day = dt.date.fromisoformat(date)
    if period == "week":
        day -= dt.timedelta(days=day.weekday())
    else:
        day = day.replace(day=1)
    return day.isoformat()


def _last_weekday(day):
    while day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    return day


def end_date(date, period="day"):
    """一根周 K 线、月 K 线到哪一天走完：那一周、那一个月的最后一个工作日。日线就是它自己。
    提醒窗口按这个日子往前数——月线的日期是 1 号，按它数的话月底走完时已经落在窗口外面了。"""
    if period == "day":
        return date
    start = dt.date.fromisoformat(date)
    length = 7 if period == "week" else calendar.monthrange(start.year, start.month)[1]
    return _last_weekday(start + dt.timedelta(days=length - 1)).isoformat()


def forming(last, period, now):
    """最新这根 K 线走完没有。日线看到今天 15:05；周线要等到这一周最后一个工作日收盘，月线要等到月底最后一个工作日收盘。
    不看节假日：周中放假的那几天它还在走，本来就是；最后一个工作日放假的话，这根 K 线多算几天才确认，不碍事。"""
    if period == "day":
        return last == now.strftime("%Y-%m-%d") and now.time() < CLOSE_TIME
    if pid(now.strftime("%Y-%m-%d"), period) != last:
        return False                  # 最新这根不是当前这一周 / 这一个月：走完了（或者数据落后了一个周期）
    end, today = dt.date.fromisoformat(end_date(last, period)), now.date()
    return today < end or (today == end and now.time() < CLOSE_TIME)


def bar_text(date, period="day"):
    """一根 K 线怎么叫：日线就是日期，周线“12-07 当周”，月线“2026-12”。"""
    if period == "week":
        return "%s 当周" % date[5:]
    if period == "month":
        return date[:7]
    return date


def note_date(date, period="day", ref=None):
    """行情卡片“最新信号”、提醒气泡、试算里的简短日期：日线“12-08”，周线“12-07当周”，月线“2026-11”。
    周线、月线的历史有十几年，和 ref（最新那根的日期）不是同一年的就带上年份，不然“12-30当周”分不清是哪一年的。"""
    same_year = not ref or date[:4] == ref[:4]
    if period == "week":
        return "%s当周" % (date[5:] if same_year else date)
    if period == "month":
        return date[:7]
    return date[5:] if same_year else date
