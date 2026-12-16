"""监控引擎：拉行情、逐只算指标和规则、找出新出现的信号。

它自己不弹提醒，发现了什么就通过回调告诉外面，宠物界面和命令行各自决定怎么提醒。
事件：
    quotes(dict)    行情刷新，{代码: quotes.Quote}
    signals(dict)   每只自选最近的信号摘要，{代码: "KDJ·金叉 12-07当周、量能·倍量 11-30当周"}
    alerts(list)    新出现的提醒，[{key, symbol, name, rule, side, date, stage, scope, title, body, time}]
    error(str)      有标的或规则算不出来
    state(bool)     监控开关变了
    status(str)     托盘提示用的简短状态
    classes(dict)   每只自选归到哪一档，{代码: {side, reason, states, flags, last, tech}}，见 narrative.profile
    speech(list, int, str)   宠物该说话了：几行字、停留几秒、'report' 定时播报 / 'chat' 唠嗑（盘中每检查一遍、没有新信号
                             就说一句；午休、收盘后、周末隔一阵说一句）/ 'mode' 换了做法（「总信号」）/ 'pre' 盘前提醒 / 'post' 盘后复盘
    mood(str)       小猫"平时的神情"变了：state_buy 有自选建议买入 / state_down 大盘在下跌状态 / state_calm 其余

按哪根 K 线算（「总信号」里的做法）见 periods.py：做短线是日线，做中长线是周线，做长线是月线，组合做法要两个周期同时成立。
规则、指标信号、唠嗑里的技术面都按现在做法的那根 K 线说；神情和盘面看大盘的日线。

一天按时段走（schedule.py）：开盘前说一段盘前提醒，交易时段里盯盘，收盘后说一段盘后复盘；别的时间不取数，只剩唠嗑。
取数的闸门在 quotes.py：什么时候可以为哪些标的联网更新日线，都由它说了算。
"""
import datetime as dt
import json
import os
import threading
import time

import numpy as np

import formula_lang
import indicators
import narrative
import periods
import quotes
import rules
import schedule
import sources
from bars import Quote, is_index
from formula_lang import FormulaError

REPORT_WITHIN = dt.timedelta(minutes=30)      # 到点没开着的播报，过后这么久之内启动还补一次
CHECK_STEPS = (15, 30, 60, 120, 300, 900, 1800, 3600)     # 「多久检查一次新信号」的档位（秒），页签里的滑条用
REPEAT_STEPS = (0, 1, 2, 3, 5, 10, 20)                    # 「同一条信号隔多久再提醒」的档位（交易日），0 是每天都提醒
CLOSED_CHAT_STEPS = (1, 2, 5, 10, 15, 30, 60)            # 「非盘中多久唠嗑一句」的档位（分钟）
MODE_SECONDS = 72            # 换了做法那一段播报停留多久（几批气泡分着用）
PRE_SECONDS = 60             # 盘前提醒那一段停留多久；盘后复盘和定时播报一样长
GREETING_SECONDS = 22        # 启动后那声招呼停留多久：这期间不唠嗑
HOLDINGS_SECONDS = 26        # 模拟持仓的盈亏提醒停留多久
ASOF_BARS = 60               # 试算组合做法时，往前看多少根细周期的 K 线
SPOKEN = {"report": "播报：", "chat": "唠嗑：", "mode": "做法：", "pre": "盘前：", "post": "复盘：", "holdings": "持仓："}     # 日志里每种话的前缀


def step(value, steps, fallback):
    """滑条设的是哪一档。不在档位里的值（老设置、手改坏的文件）一律当没设，用 fallback。"""
    return value if isinstance(value, int) and not isinstance(value, bool) and value in steps else fallback



class Monitor:
    def __init__(self, store, cfg, dry_run=False, log=print):
        self.store, self.cfg, self.dry_run, self.log = store, cfg, dry_run, log
        self.listeners = {}
        saved, saved_at = self._load_quotes()
        self.last_quotes = saved           # 代码 → quotes.Quote（多带上证指数，播报里说大盘用）；重启时先带着上次存的那批
        self.last_signals = {}       # 代码 → 最近信号的摘要文字（“指标·信号 日期”）
        self.last_date = {}          # 代码 → 最新 K 线的日期
        self.classes = {}            # 代码 → narrative.profile(...)：归到哪一档、为什么、此刻成立着哪些指标信号
        self.market = {}             # 上证指数此刻的概况（站在 5 日线上方还是下方、均线怎么排、今天开不开市）
        self.mood = None             # 小猫平时的神情，见 _mood()；None 是还没算过
        self.said = {}               # 唠嗑的去重：key → 上次说它的时间
        self.chat_turn = 0           # 唠嗑说到第几句了（narrative.chat 按它轮换话题）
        self.need_quotes = False     # 有面板开着要看行情时，监控关着也继续拉行情
        self.web_focus_until = 0.0   # KuroCat 菜单里的行情页开着（到这个时刻为止）：同上，由 webui.py 续期
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._once = True            # 不在交易时段也先算一遍，把关机期间错过的信号补上
        self._phase = None
        self._ctx = {}               # 刚取过的 K 线，短时间内重复要就不再联网：{(代码, 周期): (时间, K 线, Evaluator)}
        self._seen, self._seen_day = {}, ""       # 组合做法回看用的缓存（见 _asof）：到某一天为止粗周期那根上各规则成不成立，按天清
        self._mode_pending = False   # 换了做法、点了刷新：这一遍算完只播报一段汇总，不逐条提醒
        self._last_errors = []
        self._event_errors = {}      # 勾了要提醒、可公式到运行时才出错的指标：{指标名: 上次的报错}
        self._days, self._days_at = None, 0.0     # 上证指数的 K 线日期（数交易日用），一分钟内不重复取
        self._reported = set()       # (日期, "HH:MM")：已经播报过的
        self._greeted = False
        self._chat_at = 0.0         # 上一句非盘中唠嗑（或者打招呼、盘前盘后那一段）的时刻：下一句从这儿起算
        self._quiet_until = 0.0     # 到这个时刻为止不唠嗑：刚弹过提醒、刚说完一段长的，别把气泡顶掉
        self._chat_due = False      # 盘中：刚检查完一遍、没有新信号，该唠一句了
        self.announced = []         # 上一遍真正发出去的提醒（提醒过的留在窗口里不算，见 evaluate）
        self._evaluated_at = 0.0
        self._market_at = 0.0
        self._fired = set()       # (日期, "pre" / "post")：盘前提醒、盘后复盘今天已经做过
        self._closed = ""         # 这一天查出来是休市（工作日的节假日）：不再取数
        self._missed = ""         # 这一天盘后复盘过了点没做成：改成像以前那样逐条提醒
        self._settled = False     # 盘前提醒算的那一遍只算走完的 K 线
        self._lengths = {}        # (代码, 周期) → 上一遍算出来的 K 线有几根
        self._short = []          # 上一遍算出来不到 60 根的周期（“周线”“月线”），状态行要说一声
        self.today_hits = {}      # 代码 → [(名称, 信号名), …]：今天收盘确认成立的信号，盘后复盘里要说
        self._data_at = max(str(self.store.settings().get("dataAt") or ""), saved_at)   # 数据更新到什么时候：两处各记了一份，取晚的
        self._quotes_saved = 0.0
        self._retry_at = 0.0       # 盘前提醒、盘后复盘出过错：歇到这个时刻再试
        self._first_at = 0.0       # 手上还没有过数据（刚装好）：到这个时刻为止不再试头一回取数
        self.directions = rules.load_directions(self.store.settings())   # 现在有哪些方向（自己建的也算）：分档、小猫嘴里说的都看它
        self._basics_at, self._basics_data = 0.0, {}     # basics.json 的缓存：十五秒内不重复读
        self._shares = {}         # 代码 → 上次记下的流通股本：变了才去重写文件
        self._basics_done = set() # (日期, 代码)：收盘后的基本数据已经记过了，一只一天记一回
        self._rule_errors = {}    # 算不出来的规则：{规则名: 上次的报错}，多半是它引用的指标被删了
        self.portfolio = None     # 模拟持仓（portfolio.Portfolio），pet.py 挂上来：挂单到价成交、持仓盈亏提醒、取行情的代码都用它
        self._holdings_at = 0.0   # 上一遍持仓盈亏提醒的时刻（盘中按「提醒」页的间隔）
        self._holdings_tick = 0   # 恭喜、安慰的话轮到第几句
        self._holdings_seen = None    # 上一遍说的时候今天的盈亏和成交笔数：没变就不重复说
        self._load_sources()

    # ---------- 事件 ----------
    def on(self, event, fn):
        self.listeners.setdefault(event, []).append(fn)

    def _emit(self, event, *args):
        for fn in self.listeners.get(event, []):
            try:
                fn(*args)
            except Exception as e:  # noqa: BLE001 - 一个回调出错不影响别的
                self.log("回调出错（%s）：%r" % (event, e))

    # ---------- 开关 ----------
    def is_on(self):
        return bool(self.store.settings().get("monitoring", True))

    def set_on(self, on):
        data = self.store.settings()
        data["monitoring"] = bool(on)
        self.store.save_settings(data)
        self._once = True
        self._emit("state", bool(on))

    def touch(self):
        """自选库、指标、规则、数据源改了之后调用：尽快重算一遍。"""
        self._load_sources()
        self._once = True
        self._seen.clear()            # 规则变了，回看的缓存就不对了

    def _load_sources(self):
        """「设置」页里的数据源名单交给轮动（每次改过设置都会走到这儿）。"""
        try:
            sources.configure(self.store.settings().get("sources"))
        except Exception as e:  # noqa: BLE001 - 设置文件坏了也不该挡着监控，用默认名单
            self.log("数据源名单读不出来，先用默认的：%s" % e)
            sources.configure()

    # ---------- 「提醒」页里的取数和提醒时段（data/settings.json 的 schedule）----------
    def schedule(self):
        """盘前提醒、盘中提醒、盘后复盘的设置，见 schedule.py。"""
        return schedule.load(self.store.settings().get("schedule"),
                             self.cfg.getboolean("monitor", "live_alerts", fallback=True))

    def set_schedule(self, fields):
        """「提醒」页改了取数和提醒时段：只收传来的那几项，不像话的抛 ValueError（页面上原样显示）。
        存了就让引擎马上按新的算一遍。"""
        clean = {}
        for key, label in (("intraday", "盘中提醒"), ("unconfirmed", "没收盘先提醒"), ("pre", "盘前提醒"), ("post", "盘后复盘")):
            if key in fields:
                if not isinstance(fields[key], bool):
                    raise ValueError("%s只能是开或者关" % label)
                clean[key] = fields[key]
        for key, label in (("preMinutes", "盘前"), ("postMinutes", "盘后")):
            if key in fields:
                value = fields[key]
                if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= schedule.MINUTES_MAX:
                    raise ValueError("%s的分钟要是 1 到 %d 的整数" % (label, schedule.MINUTES_MAX))
                clean[key] = value
        if not clean:
            raise ValueError("没有要改的设置")
        data = self.store.settings()
        data["schedule"] = dict(self.schedule(), **clean)
        self.store.save_settings(data)
        self.touch()
        return self.schedule()

    # ---------- 「总信号」：按哪根 K 线算（data/settings.json 的 mode）----------
    def signal_mode(self):
        """「总信号」里选的做法（periods.MODES）。没设过、或者存的值不认识，就是做短线。"""
        mode = self.store.settings().get("mode")
        return mode if periods.known(mode) else periods.DEFAULT_MODE

    def set_mode(self, mode, refresh=False):
        """「总信号」里换了一个做法（refresh=True 是点了刷新）。存下来、把取数的缓存清掉、马上重算一遍；
        那一遍算完小猫播报一段汇总，当前已成立的信号不逐条提醒（见 evaluate）。不认识的做法抛 ValueError。"""
        if not periods.known(mode):
            raise ValueError("没有这种做法：%r" % (mode,))
        data = self.store.settings()
        data["mode"] = mode
        self.store.save_settings(data)
        if refresh:
            quotes.refresh()
        with self.lock:
            self._ctx.clear()
        self._seen.clear()
        self._market_at = self._days_at = 0.0
        self._once = True
        self._mode_pending = True
        return mode

    # ---------- 「提醒」页里的几项设置（data/settings.json）----------
    def _step(self, key, steps, fallback):
        """滑条设的是哪一档。没设过、或者存的值不在档位里，就用 fallback。"""
        return step(self.store.settings().get(key), steps, fallback)

    def check_seconds(self):
        """多久检查一次新信号。没设过就是 config.ini 里的 evaluate_seconds。"""
        return self._step("checkSeconds", CHECK_STEPS, self.cfg.getint("monitor", "evaluate_seconds", fallback=15))

    def repeat_days(self):
        """同一条信号提醒过之后，几个交易日内不重复提醒；0 是每天都提醒。"""
        return self._step("repeatDays", REPEAT_STEPS, 0)

    def closed_chat_minutes(self):
        """午休、收盘后、周末、夜里，隔多少分钟唠嗑一句。没设过就是 config.ini 里的 closed_chat_minutes。"""
        return self._step("closedChatMinutes", CLOSED_CHAT_STEPS, self.cfg.getint("pet", "closed_chat_minutes", fallback=30))

    def chat_on(self):
        """小猫要不要唠嗑（打招呼、盘中每检查一遍说一句、平时隔一阵说一句）。关着的话只剩定时播报和信号提醒。"""
        return bool(self.store.settings().get("chat", True))

    def explain_on(self):
        """「设置」页里的“内置解释”：开着的话小猫说技术面时，每个内置指标都带一句它此刻说明什么（explain.py）。没设过就是开。"""
        return bool(self.store.settings().get("explain", True))

    def alert_indicators(self):
        """勾了“一出信号就提醒”的指标：只有「指标」页也勾着的才算（那儿没勾的指标不用，也就不提醒）。"""
        return indicators.alert_list(self.store.settings())

    # ---------- 行情 ----------
    def quote_symbols(self, watch=None):
        """要拉报价的代码：自选，加上证指数（播报里说大盘、用它判断今天开不开市），加深市自选对应的深证成指
        （今天这根 K 线是用报价拼的，公式里的 INDEXC 要有今天这一根才对得上）；模拟持仓里拿着的、挂了单的也在，
        哪怕它已经不在自选里（持仓要算市值，挂单要等到了价成交）。"""
        watch = watch if watch is not None else self.store.watchlist()
        held = self.portfolio.symbols() if self.portfolio is not None else []
        return [w["symbol"] for w in watch] + sorted({narrative.INDEX} | {quotes.benchmark(w["symbol"]) for w in watch} | set(held))

    def poll_quotes(self, now=None, drop=True):
        """拉一遍自选库的实时报价（现在该不该拉，由调用它的决定：别的时间不取数）。
        当日跌幅达到阈值的，在这里就当成提醒发出去；drop=False 是盘前提醒、盘后复盘用的，那时候的涨跌不算大跌。"""
        now = now or dt.datetime.now()
        watch = self.store.watchlist()
        found = quotes.fetch_quotes(self.quote_symbols(watch))
        renamed = False
        for w in watch:
            q = found.get(w["symbol"])
            if q and q.name and (not w.get("name") or w["name"] == w["symbol"]):
                w["name"], renamed = q.name, True
        if renamed:
            self.store.save_watchlist(watch)
        self.last_quotes.update(found)
        for symbol, q in found.items():                 # 报价里带着流通股本（腾讯、东财有）：记下来，换手率要用
            if q and q.float_cap and q.float_cap == q.float_cap and q.float_cap > 0 and not is_index(symbol) \
                    and abs(self._shares.get(symbol, 0.0) - q.float_cap) > q.float_cap * 0.001:
                self.store.set_float_cap(symbol, float(q.float_cap))
                self._shares[symbol] = q.float_cap
        fresh = found and not self._resting(now)     # 休市的时候接口给的还是上一交易日的那一条，不算更新
        if found:
            if fresh:
                self._data_at = now.strftime("%Y-%m-%d %H:%M")
            if not self.watching(now) or time.time() - self._quotes_saved > 30:     # 盯盘的时候半分钟存一次，别的一拉就存
                self._quotes_saved = time.time()
                self._save_quotes()
        self._emit("quotes", dict(found))
        own = {w["symbol"]: found[w["symbol"]] for w in watch if w["symbol"] in found}
        if drop:
            self._announce(self._drop_alerts(own, now))
        return found

    def peek_quotes(self):
        """只拉一遍报价（给命令行版用，手动跑就是要取最新的）：不弹大跌提醒。拿不到就算了。"""
        quotes.refresh(120)
        try:
            self.poll_quotes(drop=False)
        except Exception as e:  # noqa: BLE001
            self.log("拉不到报价，K 线只能按缓存的算：%s" % e)

    def fetch_new(self, symbols):
        """新加了自选：就算现在不是取数的时段，也为这几只取一次（一条报价、到收盘为止的 K 线），然后马上算一遍。
        “数据更新到”的时刻不动：新来的这一只，数据也只到收盘为止。"""
        self.touch()
        symbols = [s for s in symbols if s]
        if not symbols:
            return {}
        quotes.allow(symbols)
        try:
            found = quotes.fetch_quotes(symbols)
        except Exception as e:  # noqa: BLE001
            self.log("为新加的自选拉报价没拉到：%s" % e)
            return {}
        self.last_quotes.update(found)
        if not self._data_at and found and not self._resting():     # 从没取过（刚装好）：记下这一回
            self._data_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
            self._keep_data_time()
        else:
            self._save_quotes()
        return found

    def _resting(self, now=None):
        """上证指数的报价明明白白是今天以前的：今天休市（节假日的接口还挂着上一交易日的那一条）。
        报价上没有日期的、还没取到的，不算——分不清的时候按开市算。"""
        q = self.last_quotes.get(narrative.INDEX)
        date = q.date if q else None
        return bool(date and len(date) == 8 and date.isdigit() and date < (now or dt.datetime.now()).strftime("%Y%m%d"))

    def trading_today(self, now=None):
        """今天这根 K 线出来没有。工作日不一定是交易日，节假日看上证指数报价上的日期；取不到就当作开市。"""
        today = (now or dt.datetime.now()).strftime("%Y-%m-%d")
        if self._resting(now):
            return False
        return self.last_date.get(narrative.INDEX, today) == today

    def _drop_alerts(self, found, now):
        text = self.cfg.get("monitor", "drop_alert_pct", fallback="").strip()
        if not text:
            return []
        limit, date, out = float(text), now.strftime("%Y-%m-%d"), []
        for q in found.values():
            if q.pct == q.pct and q.pct <= limit:
                out.append({
                    "key": [q.symbol, "大跌", date, "收盘"], "symbol": q.symbol, "name": q.name,
                    "rule": "当日跌 %.2f%%" % q.pct, "side": "drop", "date": date, "stage": "收盘",
                    "title": "%s：当日大跌 %.2f%%" % (q.name, q.pct),
                    "body": "现价 %s，昨收 %s。" % (q.price, q.prev_close),
                    "time": now.strftime("%Y-%m-%d %H:%M:%S"),
                })
        return out

    # ---------- 信号 ----------
    def context(self, symbol, now=None, period="day"):
        """某只标的的 K 线，和一个在这只标的上算指标用的 Evaluator。period 是日线 / 周线 / 月线（见 periods.py）：
        周线、月线由日线合成（quotes.period_series），对应大盘的同期 K 线也一样。五秒内要同一只的同一个周期不再重复算。"""
        now = now or dt.datetime.now()
        with self.lock:
            hit = self._ctx.get((symbol, period, self._settled))
            if hit and time.time() - hit[0] < 5:
                return hit[1], hit[2]
            adjust = self.cfg.get("quotes", "adjust", fallback="qfq")
            bars = quotes.get_bars(symbol, adjust, now, self.last_quotes.get(symbol), settled=self._settled)
            bench = quotes.benchmark(symbol)
            index_rows = None if bench == symbol else self.context(bench, now)[0]
            if period != "day":
                bars = quotes.period_series(bars, period)
                if index_rows is not None:
                    index_rows = quotes.period_series(index_rows, period)
            extra = None
            if period == "day":                       # 基本数据（换手率、成交额、量比）只有日线上有：记过账的 + 估出来的 + 今天这根
                extra = quotes.basic_series(symbol, bars, self.last_quotes.get(symbol), now, self._basics().get(symbol))
            ev = indicators.Evaluator(self._library(), formula_lang.Bars.from_rows(bars, index_rows, extra))
            if len(self._ctx) > 24:
                self._ctx.clear()                  # 一轮里每只自选两三个周期，留得下一轮用的就够了
            self._ctx[(symbol, period, self._settled)] = (time.time(), bars, ev)
            return bars, ev

    def _library(self):
        """指标库，换手率那条公式里的门槛换成「提醒」页里设的数（默认门槛时公式原样不动）。"""
        library = self.store.library()
        mine, limit = library.get("换手率"), self.turnover_alert()
        if limit != indicators.HSL_LIMIT and mine is not None and any(mine is row for row in indicators.BUILTIN):
            library["换手率"] = dict(mine, source=indicators.hsl_source(limit))
        return library

    def turnover_alert(self):
        """「提醒」页里换手率多高算过高（%）。没设过、存的不是数，就是默认的 15。"""
        return indicators.hsl_limit(self.store.settings().get("turnoverAlert"))

    def set_turnover_alert(self, value):
        """改换手率的门槛：存进设置，马上按新的算一遍。不像话的数抛 ValueError。"""
        try:
            if isinstance(value, bool):
                raise TypeError
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError("换手率的门槛要是 0.1 到 100 之间的数")
        if not indicators.HSL_MIN <= number <= indicators.HSL_MAX:
            raise ValueError("换手率的门槛要是 %.1f 到 %d 之间的数" % (indicators.HSL_MIN, indicators.HSL_MAX))
        data = self.store.settings()
        data["turnoverAlert"] = float(indicators.plain_number(number))     # 存的数和公式里的写法一致（2.345 存成 2.35）
        self.store.save_settings(data)
        with self.lock:
            self._ctx.clear()                     # 公式变了：算过的指标全作废
        self.touch()
        return self.turnover_alert()

    def _basics(self):
        """basics.json 里的记录（每只的流通股本、每天收盘记下的换手率 / 成交额 / 量比）：十五秒内重复要就不再读文件。"""
        if time.time() - self._basics_at > 15:
            self._basics_data, self._basics_at = self.store.basics(), time.time()
        return self._basics_data

    def _record_basics(self, now):
        """收盘以后把今天最后的换手率、成交额、量比记进 basics.json，往后的日子才有历史。一只一天记一回；
        报价不是今天的、或者还没到收盘价的，不记（记下来的是半截的数）。"""
        today, stamp = now.strftime("%Y-%m-%d"), now.strftime("%Y%m%d")
        if now.time() < periods.CLOSE_TIME:
            return
        for item in self.store.watchlist():
            symbol = item["symbol"]
            if (today, symbol) in self._basics_done:
                continue
            q, shares = self.last_quotes.get(symbol), self._basics().get(symbol) or {}
            try:
                bars = self.context(symbol, now)[0]
            except Exception:  # noqa: BLE001 - 日线都取不到的，今天先不记
                continue
            if bars and bars[-1].date == today and q and q.date == stamp and isinstance(q.time, str) and q.time >= "15:00:00":
                extra = quotes.basic_series(symbol, bars, q, now, shares)        # 和喂给公式的那三列是同一套算法
                row = {key: extra[key].get(today) for key in ("turnover", "amount", "volume_ratio")}
                if any(value is not None for value in row.values()):
                    self.store.record_basics(symbol, today, row["turnover"], row["amount"], row["volume_ratio"])
                    self._basics_done.add((today, symbol))     # 记下了才算完：报价还没到收盘价的，下一遍再试

    def evaluate(self, now=None, live=None, announce=True, hold=False):
        """逐只重算指标和规则，返回这次新出现的提醒（不是试运行的话，同时记成"已提醒"）。
        announce=False 时只刷新分档和"最新信号"，不提醒（KuroCat 菜单里的行情页在监控关着时用）。
        hold=True 时这一遍的提醒先不发也不记：马上要说的一段话里会一并说到（盘后复盘），这一遍算完由调用它的处理。
        换了做法、点了刷新之后的头一遍（set_mode 留的记号）：当前成立的信号只进小猫的那段汇总，不逐条提醒。"""
        now = now or dt.datetime.now()
        if live is None:
            live = self.schedule()["unconfirmed"]     # 「提醒」页里的“没收盘先提醒”
        within = self.cfg.getint("monitor", "within_days", fallback=7)
        library = self.store.library()
        self.directions = rules.load_directions(self.store.settings())     # 方向（自己建的、改过名和颜色的）每次重算时读一遍
        enabled = [r for r in (self.store.rules() or []) if r.get("enabled", True)]
        shown = self.store.settings().get("indicators", indicators.DEFAULT_SHOWN)
        watched = self.alert_indicators()
        announce_mode, self._mode_pending = announce and self._mode_pending, False
        alerts, errors, self._lengths = [], [], {}
        self.today_hits = {}
        for item in self.store.watchlist():
            symbol = item["symbol"]
            try:
                alerts += self._evaluate_symbol(symbol, item.get("name") or symbol, library, enabled, shown,
                                                now, live, within, watched)
            except Exception as e:  # noqa: BLE001 - 一只算不出来不影响别的
                errors.append("%s：%s" % (item.get("name") or symbol, e))
        if not self.dry_run:
            try:
                self._record_basics(now)
            except Exception as e:  # noqa: BLE001 - 记账失败不影响提醒
                self.log("今天的基本数据没记上：%s" % e)
        if errors != self._last_errors:               # 同一批错误只报一次
            self._last_errors = errors
            for text in errors:
                self.log("算不出来：" + text)
            if errors:
                self._emit("error", "；".join(errors))
        if not announce or hold:
            self.announced = [] if not announce else list(alerts)   # 先不发的那一遍（盘后复盘排着）：有信号就占着，不唠嗑
        elif announce_mode:
            self._quiet(alerts)
            self.announced = []
        else:
            self.announced = self._announce(alerts) or []     # 真正发出去的才是“新信号”；提醒过的留在窗口里不算
        kept = {w["symbol"] for w in self.store.watchlist()}
        self.classes = {s: c for s, c in self.classes.items() if s in kept}       # 删掉的自选不再算数
        self.today_hits = {s: c for s, c in self.today_hits.items() if s in kept and c}
        thin = {p for (_, p), count in self._lengths.items() if count < 60}      # 周、月线不到 60 根（日线历史不够长）：指标会偏
        self._short = [periods.LABEL[p] for p in periods.ALL if p in thin]
        self.market = self._market(now)
        mood = self._mood()
        if announce and mood != self.mood:            # 平时的神情变了才说一声；监控关着时的重算不动小猫
            self.mood = mood
            self._emit("mood", mood)
        self._emit("signals", dict(self.last_signals))
        self._emit("classes", dict(self.classes))
        self._emit("status", self.status_text(now))
        if announce_mode:
            self._speak(narrative.mode_report(self), MODE_SECONDS, "mode", now)
        quotes.take_allowed()                        # 新加的自选取过一遍了，点名作废（没取到也等下一个取数的时段）
        return alerts

    def _mood(self):
        """小猫"平时的神情"：有自选归到建议买入 → state_buy；大盘均线一路排下去在跌 → state_down；其余 → state_calm。
        行情还没取到（刚启动、断网）时不算，保持原来的，免得小猫一会儿睡一会儿醒。"""
        if not self.classes or not self.market:
            return self.mood or "state_calm"
        if any((c or {}).get("side") == "buy" for c in self.classes.values()):
            return "state_buy"
        return "state_down" if self.market.get("trend") == "down" else "state_calm"

    def _market(self, now):
        """上证指数此刻站没站在 5 日线上方、均线怎么排、今天开不开市，都看「均线」指标的输出（narrative.index_trend）；
        取不到就是空的。一分钟内不重复算。"""
        if time.time() - self._market_at < 60 and self.market:
            return self.market
        try:
            bars, ev = self.context(narrative.INDEX, now)
            self.last_date[narrative.INDEX] = bars[-1].date
            self.market = dict(narrative.index_trend(ev), rest=not self.trading_today(now))
        except Exception:  # noqa: BLE001 - 只是播报里的一句话，拿不到就算了
            self.market = {}
        self._market_at = time.time()
        return self.market

    @staticmethod
    def _window(bars, period, now, within):
        """提醒窗口：最近 within 天里走完的 K 线是 [start, end)；最新这根还在走的话 forming 为真，不算收盘中。
        周线、月线按“这一根到哪一天走完”往前数（periods.end_date），不是按它标的日子（周一、1 号）。"""
        n = len(bars)
        forming = periods.forming(bars[-1].date, period, now)
        end = n - 1 if forming else n
        earliest = (now.date() - dt.timedelta(days=within)).isoformat()
        start = end
        while start > 0 and periods.end_date(bars[start - 1].date, period) >= earliest:
            start -= 1
        return start, end, forming

    def _quiet(self, alerts):
        """换了做法、点了刷新：当前成立的信号只进小猫的那段汇总，不逐条提醒——先记成“已提醒”，之后新出现的才提醒。"""
        if not self.dry_run:
            for a in alerts:
                self.store.mark_alert(a["key"])

    def _evaluate_symbol(self, symbol, name, library, enabled, shown, now, live, within, watched=()):
        used = periods.periods_of(self.signal_mode())
        base, others = used[0], used[1:]
        day_bars, day_ev = self.context(symbol, now)
        self.last_date[symbol] = day_bars[-1].date
        ctx = {p: ((day_bars, day_ev) if p == "day" else self.context(symbol, now, p)) for p in used}
        ctx.setdefault("day", (day_bars, day_ev))     # 换手率、量比、成交额只有日线上有数：什么做法都留着日线这一套给它们用（见 home）
        bars = ctx[base][0]
        n = len(bars)
        for p in used:
            self._lengths[(symbol, p)] = len(ctx[p][0])
        win = {p: self._window(ctx[p][0], p, now, within) for p in ctx}
        start, end, forming = win[base]
        tag = periods.scope(used) if others else ""     # 提醒的名字里都带周期；分档那句“为什么”只在组合做法里带
        daily_scope = "" if "day" in used else "日线"    # 不按日线算的做法里，按日线算出来的信号名字后面写明“日线”

        def home(p, ind):
            """这个指标在这一遍里该用哪套 K 线：基本数据永远是日线那套，别的用它自己这个周期的。返回 (周期, K 线, 计算器)。"""
            return ("day", *ctx["day"]) if ind in indicators.BASIC_SET else (p, *ctx[p])

        events = {}                                   # (周期, 指标) → 它的各个信号
        for p in used:
            for ind in watched:
                if ind not in library:
                    continue
                q, p_bars, p_ev = home(p, ind)
                if (q, ind) in events:
                    continue                          # 组合做法里同一只的基本数据只有一份：只算一回
                try:
                    events[(q, ind)] = p_ev.result(ind).signals
                except FormulaError as e:
                    self._note_event_error(ind, e)   # 公式要到真 K 线上才出错的：记一次，别挡着别的信号

        # 最近 10 根 K 线上出过的指标信号：「指标」页勾了的 + 勾了要提醒的，各周期各算各的。连着成立的信号（超买、缩量这种状态）
        # 按它最早成立的那一根算日子，免得天天挤在“最新信号”的头里。公式要到真 K 线上才出错的指标记一次、跳过它。
        look = list(dict.fromkeys(list(shown or []) + [name for _, name in events]))
        notes, seen = [], set()
        for p in used:
            for ind in look:
                if ind not in library:
                    continue
                q, p_bars, p_ev = home(p, ind)
                if (q, ind) in seen:
                    continue                          # 组合做法里同一只的基本数据只记一回
                seen.add((q, ind))
                count, offset = len(p_bars), max(0, len(p_bars) - narrative.RECENT_BARS)
                try:
                    signals = p_ev.result(ind).signals
                except FormulaError as e:
                    self._note_event_error(ind, e)
                    continue
                for signal, hit in signals.items():
                    found = np.flatnonzero(hit[offset:])
                    if not len(found):
                        continue
                    i = offset + int(found[-1])          # 最近 10 根里最后一次成立的那根
                    began = i                             # 连着成立的：最早的那一根（别动 start，那是下面提醒窗口的起点）
                    while began > 0 and hit[began - 1]:
                        began -= 1
                    label = "%s·%s" % (ind, signal)
                    mark = "%s（%s）" % (label, periods.MARK[q]) if others or q != p else label
                    notes.append({"label": label, "mark": mark, "date": p_bars[began].date,
                                  "text": "%s %s" % (mark, periods.note_date(p_bars[began].date, q, p_bars[-1].date)),
                                  "fresh": began == count - 1, "holding": i == count - 1, "forming": win[q][2], "period": q})
        notes.sort(key=lambda row: row["date"], reverse=True)      # 最近出的在前；同一天出的按指标原来的顺序
        self.last_signals[symbol] = "、".join(row["text"] for row in notes[:4])

        out, recent, closed = [], {}, []              # recent: {方向: (最近一次成立是几根 K 线前, 规则名)}，只收有效期内的
        today = now.date().isoformat()                # closed：最新这根走完的 K 线正好今天走完、上面成立的信号，盘后复盘里要说
        for rule in enabled:
            side = rules.side_of(rule, self.directions)
            daily = base != "day" and rules.uses_basics(rule)     # 条件里有换手率、量比、成交额的：整条规则按日线算
            r_ctx, r_used, r_win = ({"day": ctx["day"]}, ("day",), win["day"]) if daily else (ctx, used, win[base])
            r_bars, m = r_ctx[r_used[0]][0], len(r_ctx[r_used[0]][0])
            scope = daily_scope if daily else None
            try:
                hit = self._rule_series(rule, symbol, r_ctx, r_used, day_bars, now, enabled,
                                        min(r_win[0], m - 1 - rules.valid_days(rule, self.directions)))
            except FormulaError as e:                 # 这条算不出来（多半是它引用的指标被删了）：先跳过它，别的规则照常
                self._note_rule_error(rule, e)
                continue
            detail = "规则：" + rules.describe(rule, rules.BAR_UNIT[r_used[0]])
            idx = np.flatnonzero(hit[r_win[0]:r_win[1]])
            if len(idx):                              # 窗口里只报最近的一次，更早的要么提醒过，要么已经过期
                out.append(self._signal(symbol, name, rule["name"], side, detail, r_bars, r_win[0] + int(idx[-1]),
                                         "收盘", r_used, now, scope))
            if live and r_win[2] and hit[-1]:
                out.append(self._signal(symbol, name, rule["name"], side, detail, r_bars, m - 1, "盘中", r_used, now, scope))
            if r_win[1] and hit[r_win[1] - 1] and periods.end_date(r_bars[r_win[1] - 1].date, r_used[0]) == today:
                closed.append((name, rule["name"]))
            every = np.flatnonzero(hit)
            if len(every):                            # 给分档用：最近一次成立离最新这根 K 线多远，还在不在有效期内
                ago = m - 1 - int(every[-1])
                if daily:                             # 有效期按做法那根 K 线数：成立的那一天落在基准周期（周、月）的第几根上
                    week = periods.pid(r_bars[int(every[-1])].date, base)
                    ago = n - 1 - next((k for k in range(n - 1, -1, -1) if bars[k].date <= week), 0)
                if rules.in_window(rule, ago, self.directions) and (side not in recent or ago < recent[side][0]):
                    recent[side] = (ago, rule)
        for (p, ind), signals in events.items():     # 勾了要提醒的指标：它自己的信号一出现就算一条，不参与分档；各周期各报各的
            p_bars, p_start, p_end, p_forming = ctx[p][0], *win[p]
            scope = daily_scope if p == "day" else None
            for signal, hit in signals.items():
                label = "%s·%s" % (ind, signal)
                idx = np.flatnonzero(hit[p_start:p_end])
                if len(idx):                      # “指标：换手率  换手率 3”带的是信号成立那一根上的数，不是最新一根的
                    i = p_start + int(idx[-1])
                    out.append(self._signal(symbol, name, label, "event", self._event_detail(ctx[p][1], ind, i),
                                            p_bars, i, "收盘", (p,), now, scope))
                if live and p_forming and hit[-1]:
                    out.append(self._signal(symbol, name, label, "event", self._event_detail(ctx[p][1], ind, len(p_bars) - 1),
                                            p_bars, len(p_bars) - 1, "盘中", (p,), now, scope))
                if p_end and hit[p_end - 1] and periods.end_date(p_bars[p_end - 1].date, p) == today:
                    closed.append((name, label))
        self.today_hits[symbol] = closed
        self.classes[symbol] = narrative.profile(ctx[base][1], recent, forming, tag, base, bool(enabled), notes, look,
                                                 self.directions, day_ev=day_ev)
        return out

    @staticmethod
    def _event_detail(ev, ind, i=-1):
        """指标事件的提醒里那一行“指标：换手率”，后面带上它的几个数：“指标：换手率  换手率 18.5”（第 i 根 K 线上的，默认最新那根）。
        只带数值输出线，结果是非真即假的那些（金叉、超买）不带。"""
        try:
            signals = ev.result(ind).signals
            latest = [(name, value) for name, value in indicators.outputs_at(ev, ind, i) if name not in signals][:4]
        except FormulaError:
            latest = []
        return "指标：%s" % ind + ("  " + "、".join("%s %.3g" % (name, value) for name, value in latest) if latest else "")

    def _rule_series(self, rule, symbol, ctx, used, day_bars, now, enabled, first):
        """这条规则在细周期的每一根 K 线上成不成立（bool 数组）。单个周期：直接在那个周期的 K 线上算。
        组合做法（严格口径）：细周期这根成立，并且粗周期最新那根也成立，才算。
        最新这根两边都用现在的 K 线；往回 first 之后的每一天（有效期里、提醒窗口里的），粗周期那根都按
        “到那一天为止”的样子重算（_asof），不偷看后面的行情——不然“周一日线成立、周四周线才成立”会被算成同时成立。"""
        bars, ev = ctx[used[0]]
        try:
            hit = rules.hits(rule, ev)
            if len(used) == 1:
                return hit
            out = np.zeros(len(hit), bool)
            for j in range(max(0, min(first, len(hit) - 1)), len(hit) - 1):
                if hit[j] and all(self._asof(symbol, ctx, used, day_bars, now, enabled, j, p).get(rule["name"]) for p in used[1:]):
                    out[j] = True
            out[-1] = bool(hit[-1]) and all(bool(rules.hits(rule, ctx[p][1])[-1]) for p in used[1:])
            return out
        except FormulaError as e:
            raise FormulaError("规则「%s」：%s" % (rule["name"], e))

    def _asof(self, symbol, ctx, used, day_bars, now, enabled, j, coarse):
        """细周期第 j 根 K 线收盘的时候，粗周期那根长什么样、各条规则在它上面成不成立：{规则名: 成立没有}。
        这一根正好是那一周 / 那一个月的最后一根细周期 K 线：粗周期那根早走完了，直接用它自己的结果。
        不然把日线只合到这一天，接在已经走完的周期 K 线后面重算一遍（quotes.partial），对应大盘的同期 K 线也一样。
        已经走完的日子结果不会再变，按天缓存。"""
        b_bars = ctx[used[0]][0]
        through = b_bars[j].date
        if used[0] != "day":                          # 基准是周线：这一周的最后一天是哪天，要从日线上找
            through = next((b.date for b in reversed(day_bars) if periods.pid(b.date, used[0]) == through), None)
            if through is None:
                return {}
        today = now.strftime("%Y-%m-%d")
        if self._seen_day != today:
            self._seen, self._seen_day = {}, today
        key = (symbol, coarse, through)
        if key not in self._seen:
            self._seen[key] = self._asof_eval(symbol, ctx, used, day_bars, now, enabled, through,
                                              j + 1 < len(b_bars) and periods.pid(b_bars[j + 1].date, coarse) != periods.pid(through, coarse))
        return self._seen[key]

    def _asof_eval(self, symbol, ctx, used, day_bars, now, enabled, through, last_of_period):
        coarse = used[-1]
        start, current = periods.pid(through, coarse), periods.pid(now.strftime("%Y-%m-%d"), coarse)
        c_bars, c_ev = ctx[coarse]
        done = next((k for k, b in enumerate(c_bars) if b.date == start), None)
        if last_of_period and done is not None and start < current:
            return {rule["name"]: bool(series[done]) for rule in enabled for series in [self._hit(rule, c_ev)]}
        rows = [b for b in c_bars if b.date < start]                       # 已经走完的周期 K 线
        bar = quotes.partial(day_bars, coarse, through)                    # 只合到这一天的这一根
        if bar is None:
            return {}
        bench, index_rows = quotes.benchmark(symbol), None
        if bench != symbol:                                                 # 对应大盘也是一样：已走完的 + 只合到这一天的
            i_day = self.context(bench, now)[0]
            i_bar = quotes.partial(i_day, coarse, through)
            index_rows = [b for b in quotes.period_series(i_day, coarse) if b.date < start] + ([i_bar] if i_bar else [])
        ev = indicators.Evaluator(self._library(), formula_lang.Bars.from_rows(rows + [bar], index_rows))
        return {rule["name"]: bool(series[-1]) for rule in enabled for series in [self._hit(rule, ev)]}

    @staticmethod
    def _hit(rule, evaluator):
        try:
            return rules.hits(rule, evaluator)
        except FormulaError as e:
            raise FormulaError("规则「%s」：%s" % (rule["name"], e))

    def _note_event_error(self, ind, error):
        text = str(error)
        if self._event_errors.get(ind) != text:
            self._event_errors[ind] = text
            self.log("指标「%s」算不出来，先跳过它：%s" % (ind, text))

    def _note_rule_error(self, rule, error):
        text = str(error)
        if self._rule_errors.get(rule["name"]) != text:
            self._rule_errors[rule["name"]] = text
            self.log("规则「%s」算不出来，先跳过它：%s" % (rule["name"], text))

    def _signal(self, symbol, name, label, side, detail, bars, i, stage, used=("day",), now=None, scope=None):
        """一条提醒：某条规则成立了，或者勾了要提醒的指标出了信号（side 是 event）。
        used 是这条信号按哪几根 K 线算的。做短线和以前一模一样；其余的名字后面带上周期（“超跌（周线）”“买入股票（日线+周线）”），
        周线、月线按“12-07 当周”“2026-12”说；组合做法里粗周期那根还没走完的，再多说一句。
        scope 不说就是按 used 起的周期标记；周线、月线做法里按日线算的换手率、量比、成交额，名字后面写“日线”。"""
        period, date, close = used[0], bars[i].date, bars[i].close
        tag = periods.scope(used) if scope is None else scope
        shown = "盘中未确认" if stage == "盘中" else periods.bar_text(date, period)
        keyed = label + ("（%s）" % tag if tag else "")
        head = "%s 这根 K 线成立。" % date
        if len(used) > 1:
            head = "和".join("%s %s这根" % (periods.LABEL[p], periods.bar_text(date if p == period else periods.pid(date, p), p))
                            for p in used) + "都成立。"
            if periods.forming(periods.pid(date, used[-1]), used[-1], now or dt.datetime.now()):
                head += "\n" + periods.PENDING[used[-1]]
        elif period != "day":
            head = "%s这根%s K 线成立。" % (periods.bar_text(date, period), periods.LABEL[period][0])
        return {
            "key": [symbol, keyed, date, stage],
            "symbol": symbol, "name": name, "rule": label, "side": side,
            "date": date, "stage": stage, "scope": tag,
            "when": shown if stage == "盘中" else periods.note_date(date, period),
            "title": "%s：%s（%s）" % (name, label, "，".join(x for x in (tag, shown) if x)),
            "body": "%s\n%s\n%s %s" % (head, detail, "最新价" if stage == "盘中" else "收盘", close),
            "time": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _trading_days(self, early, late):
        """early 之后到 late（含）之间有几个交易日：数上证指数的 K 线；指数拿不到就按工作日算。"""
        if self._days is None or time.time() - self._days_at > 60:
            try:
                self._days = [row.date for row in self.context(narrative.INDEX)[0]]
            except Exception:  # noqa: BLE001 - 断网之类：下面按工作日算
                self._days = None
            self._days_at = time.time()
        if self._days and self._days[-1] >= late:
            return sum(1 for date in self._days if early < date <= late)
        first, last = dt.date.fromisoformat(early), dt.date.fromisoformat(late)
        return sum(1 for i in range(1, (last - first).days + 1) if (first + dt.timedelta(days=i)).weekday() < 5)

    def _announce(self, alerts, emit=True):
        """没提醒过的才发，返回发出去的那几条。设了"隔几天再提醒"的话，同一条信号（同一只自选的同一个规则或指标信号）
        提醒过之后，这几个交易日内再成立也不发；当天的收盘确认不算重复。
        emit=False：只记进提醒记录、不发给宠物（盘后复盘的那段话里一并说）。"""
        data = self.store.alerts()
        sent = {tuple(k) for k in data["sent"]}
        last, gap = dict(data["last"]), self.repeat_days()
        fresh = []
        for a in alerts:
            key = tuple(a["key"])
            tag = "%s|%s" % (key[0], key[1])         # 大跌提醒的 key 里用的才是固定的名字，a["rule"] 里带着百分比
            if key in sent or (gap and last.get(tag) and 0 < self._trading_days(last[tag], a["date"]) <= gap):
                continue
            fresh.append(a)
            last[tag] = a["date"]                    # 同一批里后面同一条信号的收盘确认放行，别的日子不再发
        if not fresh:
            return []
        if emit:
            self._emit("alerts", fresh)
            self._quiet_until = max(self._quiet_until, time.time() + self.cfg.getint("pet", "alert_seconds", fallback=45))   # 气泡还在头顶上：先不唠嗑
        if not self.dry_run:
            for a in fresh:
                self.store.mark_alert(a["key"], a)
        return fresh

    def status_text(self, now=None):
        """托盘和页面顶上那一行。盯盘的时候写上次检查的时间；不取数的时段写数据更新到什么时候。
        不做短线的话写明按哪根 K 线算；K 线没取到最新的、复权因子没取到的、周月线历史太短的，也说一声。"""
        if not self.is_on():
            return "监控已关闭"
        now = now or dt.datetime.now()
        used = periods.periods_of(self.signal_mode())
        text = "%d 只自选" % len(self.store.watchlist())
        if used != ("day",):
            text += " · " + periods.scope(used)
        if self.watching(now):
            text += " · 上次检查 %s" % now.strftime("%H:%M:%S")
        else:
            text += " · 数据更新到 %s" % (self.data_time() or "还没取过")
        watch = [w["symbol"] for w in self.store.watchlist()] + [narrative.INDEX]
        if quotes.STALE.intersection(watch):
            text += " · K 线没取到最新的"
        if quotes.NOFACTORS.intersection(watch):
            text += " · 复权因子没取到，先按不复权算"
        return text + (" · %s历史偏短" % "、".join(self._short) if self._short else "")     # 历史够不够长是上一遍算的时候看下的，这儿不现算

    def watching(self, now=None):
        """现在是不是在盯盘：交易时段里，「提醒」里盘中提醒开着，今天不是休市。"""
        now = now or dt.datetime.now()
        return (quotes.market_phase(now) == "live" and self.schedule()["intraday"]
                and self._closed != now.strftime("%Y-%m-%d"))

    def data_time(self):
        """数据更新到什么时候的说法（“15:10”“昨天 15:10”）。拉过报价记在内存里；不取数的时点写进设置，重启也还记得。"""
        return schedule.say_when(self._data_at) if self._data_at else ""

    def next_fetch(self, now=None):
        """下一次取数的说法（“明天 09:20 盘前提醒”）；都关着就是空。"""
        found = schedule.next_fetch(self.schedule(), now or dt.datetime.now())
        return found[1] if found else ""

    def _keep_data_time(self):
        """不取数的时点拉过一次报价：“数据更新到”记进设置（重启以后状态行还记得），这批报价也存一份。"""
        try:
            data = self.store.settings()
            if data.get("dataAt") != self._data_at:
                self.store.save_settings(dict(data, dataAt=self._data_at))
        except (OSError, ValueError):
            pass
        self._save_quotes()

    def _save_quotes(self):
        """把这批报价记到 data/last_quotes.json（连同“数据更新到”的时刻）：重启以后不取数也有的看，价格是那一次的。"""
        try:
            with open(self._quotes_path(), "w", encoding="utf-8") as f:
                json.dump({"at": self._data_at, "quotes": {s: {k: getattr(q, k, None) for k in Quote.__slots__}
                                                           for s, q in self.last_quotes.items()}}, f)
        except (OSError, TypeError, ValueError):
            pass

    def _quotes_path(self):
        return os.path.join(self.store.root, "last_quotes.json")

    def _load_quotes(self):
        """上次记下的报价和“数据更新到”的时刻（老版本存的是不带时刻的一张表）：重启以后不取数也有的看。"""
        try:
            with open(self._quotes_path(), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}, ""
        rows = data.get("quotes") if isinstance(data, dict) and isinstance(data.get("quotes"), dict) else data
        at = data.get("at") if isinstance(data, dict) else None
        found = {s: Quote(**row) for s, row in (rows.items() if isinstance(rows, dict) else []) if isinstance(row, dict)}
        return found, at if isinstance(at, str) and at else ""

    # ---------- 试算：网页、PyQt 面板、命令行共用，按现在的做法算 ----------
    def trial_rule(self, rule, symbol, count=8, now=None):
        """这条规则在某只标的上最近几次成立在哪几根 K 线上、最新这根上成不成立。lines 是排好版的几行字。
        组合做法把每个周期单独的结果也列出来，好看出是哪一边没成立。"""
        now = now or dt.datetime.now()
        used = periods.periods_of(self.signal_mode())
        day_ctx = self.context(symbol, now)
        daily = used != ("day",) and rules.uses_basics(rule)
        ctx = {"day": day_ctx} if daily else {p: self.context(symbol, now, p) for p in used}
        if daily:
            used = ("day",)                      # 条件里有换手率、量比、成交额的：整条规则按日线算（那三项只有日线上有数）
        bars, day_bars = ctx[used[0]][0], day_ctx[0]
        hit = (self._rule_series(rule, symbol, ctx, used, day_bars, now, [rule], max(0, len(bars) - ASOF_BARS))
               if len(used) > 1 else self._hit(rule, ctx[used[0]][1]))
        idx = [int(i) for i in np.flatnonzero(hit)][-count:]
        forming = periods.forming(bars[-1].date, used[0], now)
        when = periods.bar_text(bars[-1].date, used[0])
        lines = []
        if len(used) > 1:
            for p in used:
                p_bars, p_ev = ctx[p]
                alone = [int(i) for i in np.flatnonzero(self._hit(rule, p_ev))][-count:]
                dates = "  ".join(periods.note_date(p_bars[i].date, p, p_bars[-1].date) for i in alone)
                lines.append("%s上：%s；最新这根上%s" % (
                    periods.LABEL[p], "最近成立 " + dates if dates else "最近没有成立过",
                    "成立" if alone and alone[-1] == len(p_bars) - 1 else "不成立"))
            lines.append("同时成立的日子：%s" % ("  ".join(periods.note_date(bars[i].date, used[0], bars[-1].date) for i in idx) or "没有"))
            latest = "成立" if hit[-1] else "不成立"
            if hit[-1] and periods.forming(periods.pid(bars[-1].date, used[-1]), used[-1], now):
                latest += "（%s）" % periods.PENDING[used[-1]].rstrip("。")
            lines.append("最新这几根上：%s" % latest)
        else:
            lines = ["规则：" + rules.describe(rule, rules.BAR_UNIT[used[0]]),
                     "最近成立的日子：%s" % ("  ".join(periods.note_date(bars[i].date, used[0], bars[-1].date) for i in idx) or "没有"),
                     "最新这根 K 线（%s%s）上：%s" % (when, "，盘中未确认" if forming else "", "成立" if hit[-1] else "不成立")]
        return {"title": "试算「%s」" % (rule.get("name") or "这条规则"), "describe": rules.describe(rule, rules.BAR_UNIT[used[0]]),
                "dates": [bars[i].date for i in idx], "latest": bool(hit[-1]), "lines": lines, "daily": daily}

    def trial_indicator(self, name, symbol, now=None):
        """一个指标在某只标的上：最新的输出值，和每个信号最近的日期。按现在的做法算，一个周期一组。
        换手率、量比、成交额只有日线上有数：不管什么做法都按日线算，那一组标着“日线”。"""
        now = now or dt.datetime.now()
        used = periods.periods_of(self.signal_mode())
        daily = name in indicators.BASIC_SET
        if daily:
            used = ("day",)
        groups = []
        for p in used:
            p_bars, p_ev = self.context(symbol, now, p)
            groups.append({"scope": periods.LABEL[p] if len(used) > 1 or daily else "",     # 组合做法下每组标明是哪个周期的
                           "outputs": [{"name": out, "value": value if value == value else None} for out, value in
                                       indicators.latest_outputs(p_ev, name)],
                           "signals": indicators.signal_dates(p_ev, name, text=lambda date, p=p, ref=p_bars[-1].date: periods.note_date(date, p, ref))})
        return {"title": "试算「%s」" % name, "groups": groups}

    # ---------- 说话：到点播报，中间唠嗑 ----------
    def _report_times(self):
        text = self.cfg.get("report", "times", fallback="09:35, 10:30, 13:30, 14:30, 15:06")
        return [p.strip() for p in text.replace("，", ",").split(",") if len(p.strip()) == 5 and p.strip()[2] == ":"]

    def _speak(self, lines, seconds, kind, now=None):
        self._emit("speech", list(lines), seconds, kind)
        text = " / ".join(lines)
        if kind in ("report", "mode", "pre", "post"):
            self.store.append_report(text, now)       # 播报记录里留一份，错过了可以回头翻
            self._quiet_until = max(self._quiet_until, time.time() + seconds)     # 这一段还在头顶上：先不唠嗑
        self.log(SPOKEN.get(kind, "") + text)

    def say_holdings(self, now=None, final=False):
        """小猫说一遍模拟持仓的盈亏（「提醒」页的开关；final 是收盘后的总结）：今天赚了多少、哪些股票赚了，赚了恭喜、亏了安慰。
        空仓、今天也没做过买卖的不说（返回 None）。板块上的「让小猫说一遍」也走这儿。"""
        if self.portfolio is None:
            return None
        now = now or dt.datetime.now()
        view = self.portfolio.view(self.last_quotes, now)
        lines = narrative.holdings(view, now, final, self._holdings_tick)
        if not lines:
            return None
        self._holdings_tick += 1
        self._holdings_seen = self.portfolio.signature(view)
        self._speak(lines, HOLDINGS_SECONDS, "holdings", now)
        self._quiet_until = max(self._quiet_until, time.time() + HOLDINGS_SECONDS)    # 这一段还在头顶上：先不唠嗑、不播报
        if final:
            self.store.append_report(" / ".join(lines), now)      # 播报记录里留一份
        return lines

    def _holdings_due(self, now, live, plan):
        """模拟持仓的盈亏提醒该说了没有：收盘后说一段今天的总结（和盘后复盘同一个钟点，等它说完再说，半小时内开着就算数）；
        盘中按「提醒」页的间隔说一遍，数字和上回一样就不重复，午休不说。说了返回 True。"""
        if self.portfolio is None or not self.portfolio.remind()["on"] or self._closed == now.strftime("%Y-%m-%d"):
            return False
        today = now.strftime("%Y-%m-%d")
        at = dt.datetime.combine(now.date(), schedule.post_time(plan))
        if now.weekday() < 5 and at <= now <= at + REPORT_WITHIN and (today, "holdings") not in self._fired:
            self._fired.add((today, "holdings"))
            if self.say_holdings(now, final=True):
                self._emit("holdings", True)
            return True
        if not live or not plan["intraday"] or schedule.is_lunch(now):
            return False
        if now.timestamp() < self._holdings_at + self.portfolio.remind()["minutes"] * 60:
            return False
        if self.portfolio.signature(self.portfolio.view(self.last_quotes, now)) == self._holdings_seen:
            return False
        if not self.say_holdings(now):
            return False
        self._holdings_at = now.timestamp()
        return True

    def hold_speech(self, seconds):
        """有别的话正等着小猫（AI 解读在等提醒的气泡收、或者正说着）：这几秒内先别安排播报和唠嗑，免得把它顶掉。
        只会往后推，不会把已经等着的缩短。"""
        self._quiet_until = max(self._quiet_until, time.time() + seconds)

    def _speech_due(self, now, live):
        """这一秒该说什么。先看到点的定时播报，再看唠嗑：盯盘的时候跟着检查走（_tick 每检查完一遍、没有新信号就记一笔），
        午休、收盘后、周末按「非盘中多久唠嗑一句」的间隔。刚弹过提醒、刚说完一段长的（_quiet_until），播报和唠嗑都先等一等：
        不然提醒的气泡闪一下就被顶掉（播报有半小时的补播时间，等得起）。"""
        plan = self.schedule()
        if time.time() < self._quiet_until:
            return
        if now.weekday() < 5 and plan["intraday"]:
            today = now.strftime("%Y-%m-%d")
            for hhmm in self._report_times():
                if plan["post"] and hhmm >= "15:00":
                    continue                           # 收盘以后的那几次播报，换成了盘后复盘那一段
                at = dt.datetime.strptime(today + " " + hhmm, "%Y-%m-%d %H:%M")
                if at <= now <= at + REPORT_WITHIN and (today, hhmm) not in self._reported:
                    self._reported.add((today, hhmm))
                    if not self.classes or time.time() - self._evaluated_at > 60:
                        self.evaluate(now)           # 播报前先把每只自选重新分一遍档
                    self._speak(narrative.report(self, now), self.cfg.getint("pet", "report_seconds", fallback=120),
                                "report", now)
                    break
        if self._holdings_due(now, live, plan):
            return                                   # 持仓盈亏提醒排在播报后面、唠嗑前面（「提醒」页的开关，和唠嗑的开关各管各的）
        if not self.chat_on():
            return                                   # 「提醒」页里把唠嗑关了：只剩定时播报和信号提醒
        if live and not plan["intraday"]:
            return                                   # 盘中提醒关着：交易时段里不取数，没什么可聊的，等盘后复盘
        if now.timestamp() < self._quiet_until or not self.classes:
            return
        if live and not schedule.is_lunch(now):
            if not self._chat_due:
                return                               # 盘中：刚检查完一遍、没有新信号，才轮到唠嗑
        elif now.timestamp() < self._chat_at + self.closed_chat_minutes() * 60:
            return                                   # 午休、收盘后、周末：从上一句起，满了间隔才说
        else:
            self._chat_at = now.timestamp()         # 记这一句的时刻，间隔每次按滑条现在的档位算：刚拖过就按新的来
        self._chat_due = False
        found = narrative.chat(self, now)
        if not found:
            return
        self.chat_turn += 1
        _, line, analysis = found
        # 读指标、下判断的那句（“DIF 在 DEA 下方”“指标上算超买”“现在是建议买入”）后面带风险提示，当同一句的第二行，
        # 停留的时间和只说一句一样；只报数字的（MACD 的数、几涨几跌、闲话）不带
        self._speak([line, narrative.RISK] if analysis else [line], self.cfg.getint("pet", "chat_seconds", fallback=16), "chat", now)

    def _rest_line(self, now):
        """今天休市：说一句，不盯盘了。"""
        text = "今天上证指数没有行情，休市。我就不盯盘了。"
        self.log(text)
        if self.chat_on():
            self._speak([text], self.cfg.getint("pet", "chat_seconds", fallback=16), "chat", now)

    def _reviewed(self, alerts, lines):
        """盘后复盘：今天收盘成立的那几条并进那段话里说，不另外逐条弹（提醒记录里照记）；
        别的（比如关机那几天错过的）没人替它们说，照常提醒。"""
        told = {(s, label) for s, hits in self.today_hits.items() for _, label in hits}
        self._announce([a for a in alerts if (a["symbol"], a["rule"]) not in told])
        self._announce([a for a in alerts if (a["symbol"], a["rule"]) in told], emit=not lines)    # 那段话万一没说出来，还得逐条提醒

    # ---------- 后台循环：按时段走 ----------
    def start(self):
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="monitor")
            self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        next_quote = next_eval = 0.0
        self._evaluated_at = 0.0
        while not self._stop.is_set():
            now = dt.datetime.now()
            live = quotes.market_phase(now) == "live"
            try:
                kind = self._due(now)
                if kind:
                    self._run_event(kind, now)
                else:
                    closing = self._phase == "live" and not live
                    if closing or self._post_missed(now):
                        self._once = True               # 刚收市：把今天这根 K 线按收盘价再算一遍；复盘没赶上的，逐条提醒
                    self._phase = "live" if live else "closed"
                    next_quote, next_eval = self._tick(now, live, closing, next_quote, next_eval)
            except Exception as e:  # noqa: BLE001 - 断网之类，记下来过一会儿再试
                self.log("监控这一轮出错：%s" % e)
                self._emit("error", str(e))
                next_quote = next_eval = time.time() + 10
                self._retry_at = time.time() + 30
            self._stop.wait(1)

    def _due(self, now):
        """这一秒该做盘前提醒（"pre"）还是盘后复盘（"post"），都不该就是 None。
        周末、监控关着、今天查出来是休市、上一轮出了错还在歇着，都不做；过了点太久也不补——过了复盘的时间就只剩唠嗑。"""
        if now.weekday() >= 5 or not self.is_on() or time.time() < self._retry_at:
            return None
        today, plan = now.strftime("%Y-%m-%d"), self.schedule()
        if self._closed == today:
            return None
        at = dt.datetime.combine(now.date(), schedule.pre_time(plan))
        if plan["pre"] and at <= now < dt.datetime.combine(now.date(), schedule.OPEN) and (today, "pre") not in self._fired:
            return "pre"
        at = dt.datetime.combine(now.date(), schedule.post_time(plan))
        if plan["post"] and at <= now <= at + REPORT_WITHIN and (today, "post") not in self._fired:
            return "post"
        return None

    def _review_pending(self, now):
        """盘后复盘今天还排着没做：收市那一下先不逐条提醒，留给复盘那一段一并说。"""
        today, plan = now.strftime("%Y-%m-%d"), self.schedule()
        return (plan["post"] and (today, "post") not in self._fired and self._closed != today
                and now <= dt.datetime.combine(now.date(), schedule.post_time(plan)) + REPORT_WITHIN)

    def _post_missed(self, now):
        """盘后复盘过了点还没做成（那半小时里没开机、或者一直出错）：一天只认这一回，
        让引擎像以前那样把今天收盘的信号逐条提醒一遍。"""
        today, plan = now.strftime("%Y-%m-%d"), self.schedule()
        over = dt.datetime.combine(now.date(), schedule.post_time(plan)) + REPORT_WITHIN
        if not plan["post"] or self._missed == today or self._closed == today or (today, "post") in self._fired or now < over:
            return False
        self._missed = today
        self.log("今天的盘后复盘没赶上，改成逐条提醒今天收盘的信号。")
        return True

    def _run_event(self, kind, now):
        """盘前提醒（pre）、盘后复盘（post）：开一轮取数，拉一遍报价、把日线更新到最新，算一遍，说一段。
        做成了才记进 _fired（一天一回）；半道出错了留给后面的轮次再试。"""
        today, began = now.strftime("%Y-%m-%d"), sources.used()
        name = "盘前提醒" if kind == "pre" else "盘后复盘"
        quotes.refresh(150)
        self.poll_quotes(now, drop=False)
        if kind == "pre" and self._resting(now):     # 上证指数还是上一交易日的那一条：集合竞价还没出今天的价
            self._retry_at = time.time() + 30        # 过一会儿再看（到了 9:30 就不等了）；是不是休市，9:25 以后盯盘的时候才下结论
            return
        try:
            if self._resting(now):
                self._closed = today
                self._rest_line(now)
            else:
                with self.lock:
                    self._ctx.clear()
                self._market_at = self._days_at = 0.0
                self._settled = kind == "pre"                # 盘前按昨天收盘算
                try:
                    alerts = self.evaluate(now, live=False, hold=kind == "post")
                    lines = narrative.review(self, now) if kind == "post" else narrative.pre_open(self, now)
                finally:
                    self._settled = False
                if kind == "post":
                    self._reviewed(alerts, lines)
                self._speak(lines, PRE_SECONDS if kind == "pre" else self.cfg.getint("pet", "report_seconds", fallback=120),
                            kind, now)
                self._chat_at = time.time()
                self._fired.add((today, kind))
        finally:
            self._keep_data_time()
            self.log("%s：这一轮取数用了 %d 个请求" % (name, sources.used() - began))

    def _tick(self, now, live, closing, next_quote, next_eval):
        """平时每一秒做的一步。只有交易时段里、「盘中提醒」开着，才隔几秒拉一回行情，隔一个检查间隔算一遍；
        别的时间不取数，也不算。刚收市那一下（closing）按收盘价再算一遍，复盘还排着的话这一遍先不提醒。"""
        today = now.strftime("%Y-%m-%d")
        polled = False
        if (self.watching(now) and (self.is_on() or self.need_quotes or time.time() < self.web_focus_until)
                and time.time() >= next_quote):
            self.poll_quotes(now)
            polled = True
            next_quote = time.time() + self.cfg.getint("quotes", "poll_seconds", fallback=5)
            if self._resting(now):                   # 上证指数还是上一交易日的那一条：今天休市
                self._closed = today
                self._rest_line(now)
        if not self._data_at and not polled and self.is_on() and time.time() >= self._first_at:
            self._first_run(now)                     # 刚装好、还没有过数据：先取一回（紧接着的那一遍算就用得上）
        if self.is_on() and (self._once or (self.watching(now) and time.time() >= next_eval)):
            scheduled = not self._once                # 按间隔到点的那一遍（不是改了设置、刚收市那种马上算的）
            pending = closing and self._review_pending(now)
            self.evaluate(now, hold=pending)         # _once：改了设置、刚收市……这一遍不等下一个检查间隔，马上算
            self._once = False
            self._evaluated_at = time.time()
            next_eval = self._evaluated_at + self.check_seconds()
            self._chat_due = bool(scheduled and not self.announced)   # 盯盘时每检查完一遍、没有新提醒，小猫唠一句
        if self.is_on() and not self._greeted and self._evaluated_at and time.time() >= self._quiet_until:
            self._greeted = True                      # 启动后算完第一遍：先打个招呼。头一遍就弹了提醒的话，等提醒的气泡收了再说（每一秒都回来看一眼）
            if self.chat_on():
                self._speak(narrative.greeting(self), GREETING_SECONDS, "chat", now)
                self._quiet_until = time.time() + GREETING_SECONDS
            self._chat_at = time.time()
            self._holdings_at = time.time()            # 招呼刚说完：持仓盈亏提醒过一个间隔再说
        if closing:
            self._keep_data_time()                  # 收市了：“数据更新到”记下来，重启以后状态行还记得
        if self.is_on():
            self._speech_due(now, live)
        return next_quote, next_eval

    def _first_run(self, now):
        """手上还没有过任何数据（刚装好，或者升级到按时段取数的头一回）：先取一回，页面上才有报价可看。
        平时启动不取——该几点取，见 schedule.next_fetch。“数据更新到”记报价自己带的日期、时刻（最晚算到 15:00：
        晚上取到的就是今天收盘的那一份）。没取到五分钟后再试；监控关着不取。"""
        self._first_at = time.time() + 300
        began = sources.used()
        quotes.refresh(150)
        try:
            found = self.poll_quotes(now, drop=False)
        except Exception as e:  # noqa: BLE001 - 没取到就算了，到点自然会取
            self.log("手上还没有数据，想先取一回，没取到：%s" % e)
            return
        if found:
            self._data_at = self._quote_time(found) or now.strftime("%Y-%m-%d %H:%M")
            self._keep_data_time()
        self.log("手上还没有数据，先取了一回（数据更新到 %s），用了 %d 个请求" % (self.data_time(), sources.used() - began))

    @staticmethod
    def _quote_time(found):
        """上证指数那条报价自己带的日期和时刻：YYYY-MM-DD HH:MM；看不懂就是空。
        时刻最晚算到 15:00：收盘以后接口盖的时间戳是它自己后台的（16:14、19:30 都有），数据其实就是收盘的那一份。"""
        q = (found or {}).get(narrative.INDEX)
        date, clock = (q.date, q.time) if q else (None, None)
        if not (isinstance(date, str) and len(date) == 8 and date.isdigit()):
            return ""
        if not (isinstance(clock, str) and len(clock) == 8 and clock.replace(":", "").isdigit()):
            clock = "00:00:00"
        return "%s-%s-%s %s" % (date[:4], date[4:6], date[6:8], min(clock, schedule.CLOSE.strftime("%H:%M:%S"))[:5])
