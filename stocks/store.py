"""自选库、自定义指标、规则、设置、提醒记录的存取。都是 data/ 目录下的 json。"""
import configparser
import datetime as dt
import json
import os
import time

import indicators
import paths
import rules

DATA_DIR = os.path.join(paths.base_dir(), "data")
SENT_MAX = 500           # “已提醒”的名单只留最近这么多条（每条信号最近一次提醒是哪天另有一张不裁的表，见 mark_alert）
HISTORY_MAX = 2000       # 提醒过的信号留多少条：行情卡片下面的“信号历史”翻的就是它
REPLACE_TRIES = 6        # 改名的那一下没成（正好有别的线程在读这个文件）：隔一小会儿再试这么多次


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, data):
    """先写临时文件再改名：宠物和命令行同时跑也不会把文件写坏。
    改名的那一下要是正好有别的线程在读这个文件（Windows 上不让覆盖正被读着的文件），等一小会儿再试——
    不然网页那条线读「信号历史」读得巧，监控这条线的提醒就记不上了。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(0.02 * (attempt + 1))


class Store:
    def __init__(self, root=DATA_DIR):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def _p(self, name):
        return os.path.join(self.root, name)

    # ---------- 自己管内容的模块（模拟持仓这类）的 JSON 文件 ----------
    def read_json(self, name, default):
        """data/ 下的一个 JSON 文件：读不出来（没有过、坏了）就是 default。"""
        return _read(self._p(name), default)

    def write_json(self, name, data):
        """写回去：先写临时文件再换名，读到一半也不会读到半截的。"""
        _write(self._p(name), data)

    # ---------- 自选库：[{"symbol": "sh600519", "name": "贵州茅台"}, ...] ----------
    def watchlist(self):
        return _read(self._p("watchlist.json"), [])

    def save_watchlist(self, watch):
        _write(self._p("watchlist.json"), watch)

    def add_symbols(self, items):
        """items: [(代码, 名称), ...]；已经在库里的跳过。返回新的自选库。"""
        watch = self.watchlist()
        known = {w["symbol"] for w in watch}
        for symbol, name in items:
            if symbol not in known:
                watch.append({"symbol": symbol, "name": name})
                known.add(symbol)
        self.save_watchlist(watch)
        return watch

    def remove_symbol(self, symbol):
        watch = [w for w in self.watchlist() if w["symbol"] != symbol]
        self.save_watchlist(watch)
        return watch

    def rename(self, symbol, name):
        self.save_watchlist([dict(w, name=name) if w["symbol"] == symbol else w for w in self.watchlist()])

    def pin_symbol(self, symbol, on=True):
        """行情页上的置顶，记在自选库的这一条上（pin: true）。"""
        watch = []
        for w in self.watchlist():
            if w["symbol"] == symbol:
                w = dict(w)
                if on:
                    w["pin"] = True
                else:
                    w.pop("pin", None)
            watch.append(w)
        self.save_watchlist(watch)
        return watch

    @staticmethod
    def shown_first(watch):
        """行情页上的先后：置顶的排在前面（它们之间、没置顶的之间，都还是自选库原来的先后）。"""
        return [w for w in watch if w.get("pin")] + [w for w in watch if not w.get("pin")]

    # ---------- 自己添加的指标：{名称: {"name","source","desc"}} ----------
    def user_indicators(self):
        return _read(self._p("indicators.json"), {})

    def save_user_indicator(self, name, source, desc=""):
        inds = self.user_indicators()
        inds[name] = {"name": name, "source": source, "desc": desc}
        _write(self._p("indicators.json"), inds)

    def delete_user_indicator(self, name):
        inds = self.user_indicators()
        inds.pop(name, None)
        _write(self._p("indicators.json"), inds)

    def library(self):
        """指标广场的全部指标：内置的 + 自己添加的。"""
        lib = {ind["name"]: ind for ind in indicators.BUILTIN}
        lib.update(self.user_indicators())
        return lib

    # ---------- 规则 ----------
    def rules(self):
        return _read(self._p("rules.json"), None)

    def save_rules(self, rules_list):
        _write(self._p("rules.json"), rules_list)

    # ---------- 设置 ----------
    def settings(self):
        return _read(self._p("settings.json"), {})

    def save_settings(self, data):
        _write(self._p("settings.json"), data)

    # ---------- 提醒记录：哪些已经提醒过，免得重复 ----------
    def alerts(self):
        data = _read(self._p("alerts.json"), None)
        if not isinstance(data, dict):
            data = {}
        data.setdefault("sent", [])
        data.setdefault("history", [])
        if not isinstance(data.get("last"), dict):
            last = data["last"] = {}                # 老版本的文件里没有 last：从 sent 里补出来
            for key in data["sent"]:
                if isinstance(key, (list, tuple)) and len(key) >= 3:
                    tag = "%s|%s" % (key[0], key[1])
                    if str(last.get(tag, "")) < str(key[2]):
                        last[tag] = key[2]
        return data

    def mark_alert(self, key, record=None):
        """key: [代码, 规则名, 日期, '收盘'/'盘中']。record 是提醒过的那一条，记进 history（新的在前）给“信号历史”翻。"""
        key = list(key)
        data = self.alerts()
        if key not in data["sent"]:
            data["sent"].append(key)
        data["sent"] = data["sent"][-SENT_MAX:]
        tag = "%s|%s" % (key[0], key[1])           # 每条信号最近一次提醒是哪天。sent 会裁掉旧的，这个不裁
        if str(data["last"].get(tag, "")) < str(key[2]):
            data["last"][tag] = key[2]
        if record is not None:
            data["history"].insert(0, record)
            data["history"] = data["history"][:HISTORY_MAX]
        _write(self._p("alerts.json"), data)

    # ---------- 播报记录：宠物念过的定时播报，错过了可以回头翻 ----------
    def append_report(self, text, now=None):
        with open(os.path.join(self.root, "播报记录.txt"), "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % ((now or dt.datetime.now()).strftime("%Y-%m-%d %H:%M"), text))

    # ---------- 基本数据：每只的流通股本，和每天收盘记下的换手率、成交额、量比（公式里的 HSL、AMOUNT 要用）----------
    def basics(self):
        data = _read(self._p("basics.json"), {})
        return data if isinstance(data, dict) else {}

    def set_float_cap(self, symbol, shares):
        """报价里带着流通股本（股）：和记下的差了千分之一以上（送股、解禁）才重写，别每回拉报价都写一遍文件。"""
        if not (isinstance(shares, float) and shares > 0):
            return
        data = self.basics()
        row = data.get(symbol)
        row = row if isinstance(row, dict) else {}
        old = row.get("shares")
        if isinstance(old, (int, float)) and old > 0 and abs(old - shares) < old * 0.001:
            return
        data[symbol] = dict(row, shares=shares)
        _write(self._p("basics.json"), data)

    def record_basics(self, symbol, date, turnover, amount, ratio):
        """收盘后把当天的换手率、成交额、量比记下来，往后的日子才有历史。一只一天只记一回；只留最近 BASIC_DAYS 天。"""
        data = self.basics()
        row = data.get(symbol)
        row = row if isinstance(row, dict) else {}
        days = row.get("days") if isinstance(row.get("days"), dict) else {}
        if days.get(date):
            return
        number = lambda v: float(v) if isinstance(v, (int, float)) and v == v else None     # 算不出来的记 None：文件里不放 NaN
        days[date] = {"turnover": number(turnover), "amount": number(amount), "ratio": number(ratio)}
        row["days"] = dict(sorted(days.items())[-BASIC_DAYS:])
        data[symbol] = row
        _write(self._p("basics.json"), data)


def first_run(store, cfg_path):
    """启动时先把数据整理一遍，做过了再做也不会出错：老写法的规则文件换成新的写法（只换一次），
    最后把旧 config.ini 里盯的指数搬进自选库。全新安装不预置任何规则和指标——信号让用户自己填。"""
    rule_list = store.rules()
    if rule_list is None:                            # 新装：一条规则都不预置，版本直接记到最新（upgrade 里的补规则只给老用户）
        store.save_rules([])
        settings = store.settings()
        settings["rulesVersion"] = RULES_VERSION
        settings["libraryVersion"] = LIBRARY_VERSION
        store.save_settings(settings)
    else:
        upgrade_rules(store, rule_list)
        seed_library(store)
    if store.watchlist():
        return
    old = configparser.ConfigParser()
    old.read(cfg_path, encoding="utf-8")
    items = []
    for line in old.get("watch", "indices", fallback="").splitlines():
        line = line.strip()
        if line and not line.startswith(("#", ";")):
            secid, _, name = line.partition("=")
            market, _, code = secid.strip().partition(".")
            if code.isdigit():
                items.append((("sh" if market == "1" else "sz") + code, name.strip()))
    store.add_symbols(items or [("sh000001", "上证指数")])


RULES_VERSION = 2          # 规则文件是第几版，记在 settings.json 的 rulesVersion 里
LIBRARY_VERSION = 1        # 指标库整理到第几版，记在 settings.json 的 libraryVersion 里
BASIC_DAYS = 250           # 基本数据（换手率、成交额、量比）每只留最近多少天的记录


def seed_library(store):
    """「大盘资金进场」从内置指标挪到“自己添加的”（2026-12-11 起能看、能改、能删）：指标库里还没有这一条的，补上。
    做没做过记在 settings.json 的 libraryVersion 里，只做这一回——之后你自己删了它，也不会再长出来。"""
    settings = store.settings()
    if settings.get("libraryVersion") == LIBRARY_VERSION:
        return
    if indicators.DP_SEED["name"] not in store.library():
        store.save_user_indicator(indicators.DP_SEED["name"], indicators.DP_SEED["source"], indicators.DP_SEED["desc"])
    settings["libraryVersion"] = LIBRARY_VERSION
    store.save_settings(settings)


def upgrade_rules(store, rule_list):
    """老版本的规则文件换成新的写法，只做一次（做到第几版记在 settings.json 里）。

    第 2 版：方向改用档的代号（"关注"就是准备入场，"卖出"就是建议减仓），并给老用户补上「超跌」「站上5日均线」——
    以前这两条写死在分档里，现在成了「信号」页里看得见、改得了的规则。只补这一回，之后删掉就不会再长出来。"""
    settings = store.settings()
    if settings.get("rulesVersion") == RULES_VERSION:
        return
    changed = False
    if isinstance(rule_list, list):
        for rule in rule_list:
            if isinstance(rule, dict) and rule.get("side") in rules.LEGACY_SIDES:
                rule["side"] = rules.LEGACY_SIDES[rule["side"]]
                changed = True
        known = {rule.get("name") for rule in rule_list if isinstance(rule, dict)}
        for rule in rules.DEFAULT_RULES:
            if rule["name"] in rules.ADDED_LATER and rule["name"] not in known:
                rule_list.append(dict(rule))
                changed = True
        if changed:
            store.save_rules(rule_list)
    settings["rulesVersion"] = RULES_VERSION
    store.save_settings(settings)
