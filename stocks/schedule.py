"""一天的安排：盘前提醒、盘中、盘后复盘各在几点，下一次取数是什么时候。

时刻本身（09:30 开盘、15:00 收盘、09:25 起才有当天的 K 线、15:05 算收盘）写在 periods.py 和 quotes.py 里，
这里只管「提醒」页里那几项：盘中提醒开不开、盘前提前几分钟、收盘后几分钟复盘。
设置存在 data/settings.json 的 schedule 里；这个模块不读写文件，由 Monitor.schedule() 拿进来。"""
import datetime as dt

OPEN = dt.time(9, 30)
CLOSE = dt.time(15, 0)
LIVE_START = dt.time(9, 25)
AUCTION = dt.time(9, 15)     # 集合竞价从这时候开始，才有今天的行情：盘前提醒再早也只能早到这儿
SETTLED = dt.time(15, 6)     # 15:05 以前这根 K 线还算没走完（periods.CLOSE_TIME），复盘最早只能到这儿
LUNCH = (dt.time(11, 30), dt.time(13, 0))     # 午休：没有成交。取数照旧，唠嗑按非盘中的间隔来
MINUTES_MAX = 60
DEFAULTS = {"intraday": True, "unconfirmed": None, "pre": True, "preMinutes": 10, "post": True, "postMinutes": 10}
WEEKDAYS = "一二三四五六日"


def is_lunch(now):
    return LUNCH[0] <= now.time() < LUNCH[1]


def load(saved, unconfirmed=True):
    """「提醒」页里的取数和提醒时段。没设过、或者存的值不像话，用默认的。
    unconfirmed（盘中没收盘先提醒）没设过的话听 config.ini 的 live_alerts。"""
    saved = saved if isinstance(saved, dict) else {}
    out = dict(DEFAULTS)
    for key in ("intraday", "pre", "post"):
        out[key] = saved[key] if isinstance(saved.get(key), bool) else DEFAULTS[key]
    for key in ("preMinutes", "postMinutes"):
        value = saved.get(key)
        out[key] = value if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MINUTES_MAX else DEFAULTS[key]
    out["unconfirmed"] = saved["unconfirmed"] if isinstance(saved.get("unconfirmed"), bool) else bool(unconfirmed)
    return out


def pre_time(schedule, day=None):
    """盘前提醒在几点：开盘前 preMinutes 分钟。设得再早也早不过 9:15——集合竞价开始了才有今天的行情，
    太早的话报价还是昨天收盘的那一条，分不出今天是不是休市。"""
    at = dt.datetime.combine(day or dt.date.today(), OPEN) - dt.timedelta(minutes=schedule["preMinutes"])
    return max(at.time(), AUCTION)


def post_time(schedule, day=None):
    """盘后复盘在几点：收盘后 postMinutes 分钟（最早 15:06，那之前这根 K 线还没走完）。"""
    at = dt.datetime.combine(day or dt.date.today(), CLOSE) + dt.timedelta(minutes=schedule["postMinutes"])
    return max(at.time(), SETTLED)


def next_fetch(schedule, now):
    """下一次取数是什么时候：(时刻, 说法)。盘前提醒、盘中、盘后复盘都关着就是 None。
    说法像“明天 09:20 盘前提醒”“今天 09:25 盘中”。"""
    for offset in range(8):
        date = now.date() + dt.timedelta(days=offset)
        if date.weekday() >= 5:
            continue
        points = []
        if schedule["pre"]:
            points.append((pre_time(schedule), "盘前提醒"))
        if schedule["intraday"]:
            points.append((LIVE_START, "盘中"))
        if schedule["post"]:
            points.append((post_time(schedule), "盘后复盘"))
        for at, name in sorted(points):
            if dt.datetime.combine(date, at) > now:
                day = "今天" if offset == 0 else "明天" if offset == 1 else "周" + WEEKDAYS[date.weekday()]
                return at, "%s %s %s" % (day, at.strftime("%H:%M"), name)
    return None


def say_when(text):
    """存下来的“数据更新到”的时刻：YYYY-MM-DD HH:MM → 说法。不是今天的话带上哪一天。"""
    try:
        when = dt.datetime.strptime(text, "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return ""
    day, today = when.date(), dt.date.today()
    if day == today:
        return when.strftime("%H:%M")
    gap = (today - day).days
    return "%s %s" % ("昨天" if gap == 1 else "周" + WEEKDAYS[day.weekday()] if 1 < gap < 7 else day.isoformat(), when.strftime("%H:%M"))
