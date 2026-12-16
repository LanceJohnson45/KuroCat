"""数据源：三种格式的解析、轮动的顺序、不通了歇多久、名单的存取（勾、删、加、恢复）、复权因子表。
全都不联网：联网的那个函数换成假的，按地址回相应格式的内容。另外是 bars.py 里那一根 K 线、一条报价。"""
import datetime as dt
import json
import time
import unittest

import sources
from bars import Bar, Quote, is_index, minute_index

STAMP = int(dt.datetime(2026, 12, 10, 6, 0, tzinfo=dt.timezone.utc).timestamp())      # 2026-12-10 14:00（北京时间）
TENCENT_KLINE = sources.BUILTIN[0]["kline"]
KNOWN = {"sh000001": ("上证指数", "3652.71", "3635.07"), "sz000001": ("平安银行", "12.09", "12.08")}    # 假的数据源只认这两个代码：名称、价、昨收
INDEX = ("上证指数", 3652.71, 3635.07, 3646.83, 3679.27, 3628.2, 473409966.0, 0.49, "20261210", "3652.71")  # 名称、价、昨收、开、高、低、量、涨跌幅、日期、写法


def tencent_line(symbol, name="上证指数", price="3652.71", when="20261210161427"):
    """腾讯的报价，一行一个，50 个字段，用 ~ 隔开。"""
    f = [""] * 50
    f[1], f[2], f[3], f[4], f[5], f[6] = name, symbol[2:], price, "3635.07", "3646.83", "473409966"
    f[30], f[32], f[33], f[34], f[37] = when, "0.49", "3679.27", "3628.20", "803781370"
    return 'v_%s="%s";' % (symbol, "~".join(f))


def sina_line(symbol, name="上证指数", price="3652.71", prev="3635.07", date="2026-12-10"):
    """新浪的报价：33 个字段，用逗号隔开；成交量是股。"""
    f = ["0"] * 33
    f[0], f[1], f[2], f[3], f[4], f[5], f[8], f[9] = name, "3646.83", prev, price, "3679.27", "3628.20", "47340996600", "803781366934"
    f[30], f[31] = date, "15:43:57"
    return ",".join(f)


def tencent_reply(codes):
    """腾讯照着问的代码回，一行一个；都不认识就回一行 pv_none_match。"""
    return "\n".join(tencent_line(s, *KNOWN[s][:2]) for s in codes if s in KNOWN) or 'v_pv_none_match="1";'


def sina_reply(codes):
    """新浪照着问的代码回；不认识的引号里是空的。"""
    return "\n".join('var hq_str_%s="%s";' % (s, sina_line(s, *KNOWN[s]) if s in KNOWN else "") for s in codes)


def eastmoney_item(name):
    return ('{"f2":%s,"f3":0.49,"f5":473409966,"f6":803781370000,"f12":"000001","f14":"%s",'
            '"f15":3679.27,"f16":3628.2,"f17":3646.83,"f18":3635.07,"f124":%d}' % (name[1], name[0], STAMP))


def eastmoney_reply(url):
    """东财问的是 secid（1.000001 是沪市、0.000001 是深市）：按问的顺序回，都不认识回 rc 102。"""
    codes = [("sh" if i.startswith("1.") else "sz") + i[2:] for i in url.split("secids=", 1)[1].split("&")[0].split(",")]
    items = [eastmoney_item(KNOWN[s]) for s in codes if s in KNOWN]
    return '{"rc":0,"data":{"diff":[%s]}}' % ",".join(items) if items else '{"rc":102,"data":null}'


TENCENT_QUOTES = tencent_reply(["sh000001", "sz000001"]) + '\n\nv_pv_none_match="1";\n'      # 真实回包的样子：后面还跟一行没对上的
SINA_QUOTES = sina_reply(["sh000001", "sz000001", "sz000999"])
DAYS = [("2026-12-09", 10.0, 10.3, 9.9, 10.2, 1000.0), ("2026-12-10", 10.2, 10.6, 10.1, 10.5, 1200.0)]
TENCENT_KLINES = ('{"code":0,"msg":"","data":{"sh600519":{"day":[["2026-12-10","10.20","10.50","10.60","10.10","1200"],'
                  '["2026-12-09","10.00","10.20","10.30","9.90","1000"],["2026-12-08","9.80","10.00","10.10","9.70","900"]]},'
                  '"sh000001":{"day":[["2026-12-10","3652.71","3646.83","3679.27","3628.20","473409966"]]}}}')
SINA_KLINES = ('[{"day":"2026-12-09","open":"10.000","high":"10.300","low":"9.900","close":"10.200","volume":"100000"},'
               '{"day":"2026-12-10","open":"10.200","high":"10.600","low":"10.100","close":"10.500","volume":"120000"}]')
EASTMONEY_KLINES = '{"rc":0,"data":{"klines":["2026-12-09,10.00,10.20,10.30,9.90,1000,0.00","2026-12-10,10.20,10.50,10.60,10.10,1200,0.00"]}}'
FACTORS = ('var sh600900hfq={"total":3,"data":[{"d":"2026-07-17","f":"3.9287540492179"},'
           '{"d":"1900-01-01","f":"1.0000"},{"d":"2025-07-18","f":"3.7885636676494"}]};')


def shape(bars):
    return [(b.date, b.open, b.high, b.low, b.close, b.volume) for b in bars]


class ParseTests(unittest.TestCase):
    """三家各自的回包长什么样，解析出来应该是同一种报价、同一种 K 线（量一律是手）。"""

    def quote(self, parse, text):
        q = parse(text)["sh000001"]
        return (q.name, q.price, q.prev_close, q.open, q.high, q.low, q.volume, q.pct, q.date, q.price_text)

    def test_tencent_quotes(self):
        self.assertEqual(self.quote(sources._tencent_parse, TENCENT_QUOTES), INDEX)
        got = sources._tencent_parse(TENCENT_QUOTES)
        self.assertEqual((got["sz000001"].name, got["sz000001"].time, got["sh000001"].amount), ("平安银行", "16:14:27", 8037813700000.0))
        self.assertEqual("pv_none_match" in got, False)                    # 没有这个代码时回的那一行不算数

    def test_sina_quotes(self):
        self.assertEqual(self.quote(sources._sina_parse, SINA_QUOTES), INDEX)
        got = sources._sina_parse(SINA_QUOTES)
        self.assertEqual((got["sz000001"].name, got["sh000001"].time, got["sh000001"].amount), ("平安银行", "15:43:57", 803781366934.0))
        self.assertEqual("sz000999" in got, False)                         # 引号里是空的：没有这个代码

    def test_sina_change_is_rounded_like_the_others(self):
        """新浪自己不算涨跌幅，按没四舍五入的价算出来是 0.485178…：留两位，和另两家一样。"""
        text = 'var hq_str_sh000001="%s";' % sina_line("sh000001", price="3652.7078", prev="3635.0712")
        self.assertEqual(sources._sina_parse(text)["sh000001"].pct, 0.49)

    def test_eastmoney_quotes(self):
        text = eastmoney_reply("x?secids=1.000001")
        self.assertEqual(self.quote(lambda t: sources._eastmoney_parse(t, ["sh000001"]), text), INDEX)
        both = eastmoney_reply("?secids=0.000001,1.000001")                               # 问的是平安银行在前、上证指数在后
        got = sources._eastmoney_parse(both, ["sz000001", "sh000001"])      # 两个代码都是 000001：问的顺序是什么，回的顺序就是什么
        self.assertEqual((got["sz000001"].name, got["sh000001"].name), ("平安银行", "上证指数"))
        self.assertEqual(sources._eastmoney_parse('{"rc":102,"data":null}', ["sz000999"]), {})

    def test_funds_keep_the_third_decimal(self):
        self.assertEqual([sources._price_text("sh510300", p) for p in (4.0925, 4.09)], ["4.093", "4.09"])
        self.assertEqual([sources._price_text("sh000001", p) for p in (3652.7078, float("nan"))], ["3652.71", "--"])

    def test_blocked_pages_are_errors_but_unknown_codes_are_not(self):
        """被拦了（回一个网页、一个空的）：算这个源不通，换下一家。没有这个代码：正常返回空。"""
        for parse in (sources._tencent_parse, sources._sina_parse):
            for text in ("<html>403</html>", ""):
                with self.assertRaises(sources.SourceError):
                    parse(text)
        self.assertEqual(sources._tencent_parse('v_pv_none_match="1";'), {})
        self.assertEqual(sources._sina_parse('var hq_str_sh600519="";'), {})
        for text in ('var hq_str_sh600519="贵州茅台,1,2";', "<html>"):
            with self.assertRaises(sources.SourceError):
                sources._sina_parse(text)
        with self.assertRaises(sources.SourceError):
            sources._eastmoney_parse("<html>", ["sh000001"])

    def test_tencent_kline(self):
        """腾讯的日线每根是 日期, 开, 收, 高, 低, 量（手）。按日期从早到晚，不管回的时候是不是倒着的。"""
        self.assertEqual(shape(sources._tencent_kline_parse(TENCENT_KLINES, "sh600519")),
                         [("2026-12-08", 9.8, 10.1, 9.7, 10.0, 900.0)] + DAYS)
        for text in ('{"code":0,"data":{}}', '{"data":{"sh600519":{}}}', "<html>", "null"):
            with self.assertRaises(sources.SourceError):
                sources._tencent_kline_parse(text, "sh600519")

    def test_sina_kline(self):
        """新浪的量是股，换成手。要的根数太多它回 null。"""
        self.assertEqual(shape(sources._sina_kline_parse(SINA_KLINES)), DAYS)
        for text in ("null", "[]", "<html>"):
            with self.assertRaises(sources.SourceError):
                sources._sina_kline_parse(text)

    def test_eastmoney_kline(self):
        self.assertEqual(shape(sources._eastmoney_kline_parse(EASTMONEY_KLINES)), DAYS)
        with self.assertRaises(sources.SourceError):
            sources._eastmoney_kline_parse('{"rc":0,"data":null}')

    def test_rows_without_a_price_are_dropped(self):
        rows = [("2026-12-09", "10", "10.3", "9.9", "10.2", "1000"), ("2026-12-10", "0", "0", "0", "0", "0"), ("2026-12-11", "", "", "", "", "")]
        self.assertEqual([b.date for b in sources._bars(rows)], ["2026-12-09"])

    def test_urls_are_filled_with_what_the_format_needs(self):
        src = sources.Source("x", "eastmoney", "x", "https://e.test/ulist?secids={secids}", "https://e.test/k?secid={secid}&n={count}")
        self.assertEqual(sources._fill(src.quote, secids="1.600519,0.000001"), "https://e.test/ulist?secids=1.600519,0.000001")
        self.assertEqual(sources._fill(src.kline, secid=sources._secid("sz000001"), count=1800), "https://e.test/k?secid=0.000001&n=1800")
        with self.assertRaises(sources.SourceError):
            sources._fill("https://e.test/{secid}", count=5)


class FakeNet:
    """替掉 sources 里的 request：看地址是哪种格式，就回那种格式的内容（照着问的代码回）。
    哪家（主机名）的行情 / K 线不通，记在 bad 里。with FakeNet() as net: 用完了自动换回去。"""

    def __init__(self):
        self.sent, self.bad = [], set()

    def __enter__(self):
        self.old, sources.request = sources.request, self
        return self

    def __exit__(self, *exc):
        sources.request = self.old

    def __call__(self, url, data=None, headers=None, timeout=15, rounds=2, encoding="utf-8"):
        self.sent.append(url)
        cap, text = self.answer(url)
        if (self.host(url), cap) in self.bad:
            raise RuntimeError("%s 请求失败（RemoteDisconnected：Remote end closed connection）" % self.host(url))
        return text

    @staticmethod
    def host(url):
        return url.split("//", 1)[1].split("/", 1)[0]

    @staticmethod
    def codes(url, mark):
        return url.split(mark, 1)[1].split("&")[0].split(",")

    def answer(self, url):
        if "/q=" in url:
            return "quotes", tencent_reply(self.codes(url, "/q="))
        if "list=" in url:
            return "quotes", sina_reply(self.codes(url, "list="))
        if "secids=" in url:
            return "quotes", eastmoney_reply(url)
        if any(m in url for m in ("/appstock/", "/kline?", "/kline/")):
            return "kline", TENCENT_KLINES
        if "getKLineData" in url:
            return "kline", SINA_KLINES
        if "stock/kline/get" in url:
            return "kline", EASTMONEY_KLINES
        if "/sh000001/" in url:                                                       # 指数没有除权这回事
            return "factors", 'var sh000001hfq={"total":0,"data":[]};'
        return "factors", FACTORS

    def hosts(self):
        return [self.host(url) for url in self.sent]


class FactorTests(unittest.TestCase):
    """新浪的因子表：按日期从早到晚，1900-01-01 那个记号不要；看不懂的、有不像话的数算取不到。"""

    def test_table(self):
        with FakeNet() as net:
            self.assertEqual(sources.fetch_factors("sh600900"), [("2025-07-18", 3.7885636676494), ("2026-07-17", 3.9287540492179)])
            self.assertEqual(sources.fetch_factors("sh000001"), [])                              # 指数：空表
            self.assertEqual(net.sent, [sources.FACTOR_URL % "sh600900", sources.FACTOR_URL % "sh000001"])

    def test_unreadable_table(self):
        with FakeNet():
            for text in ("<html>", 'var x={"total":0,"data":[{"d":"2026-01-01","f":"0"}]}', 'var x={"total":1,"data":[{"d":"x"}]}'):
                sources.request = lambda url, **kw: text
                with self.assertRaises(sources.SourceError):
                    sources.fetch_factors("sh600519")


class RotationTests(unittest.TestCase):
    """轮动：每次从上一次用的下一个开始；不通就换下一个；连续两次不通就歇一会儿。"""

    def setUp(self):
        self.old = (sources.request, sources._entries, sources._state, dict(sources._turn), dict(sources._good), sources._sent[0])
        self.net = FakeNet()
        sources.request = self.net
        sources._state.clear()
        sources._turn = {"quotes": -1, "kline": -1}
        sources._good.clear()
        sources._sent[0] = 0

    def tearDown(self):
        sources.request, sources._entries, sources._state, sources._sent[0] = self.old[0], self.old[1], self.old[2], self.old[5]
        sources._turn, sources._good = self.old[3], self.old[4]

    def use(self, on, **blank):
        """on: {记号: 勾没勾}。每个源自带行情、K 线两个地址（主机名里带着它的记号），腾讯的格式；
        blank 里放着哪个记号的哪一项留空，比如 c={"kline": ""}。"""
        saved = [dict(id=id, kind="tencent", name=id, builtin=False, on=ticked,
                      quote="https://%s.test/q={codes}" % id, kline="https://%s.test/kline?param={symbol},day,,,{count}," % id)
                 for id, ticked in on.items()]
        saved = [dict(e, **blank.get(e["name"], {})) for e in saved]
        sources.configure(saved)

    def expire(self, id):
        sources._state[id]["until"] = time.time() - 1

    def state(self, id):
        return next(e for e in sources.status() if e["id"] == id)

    def test_requests_go_round_robin(self):
        self.use({"a": True, "b": True, "c": True})
        for _ in range(4):
            sources.fetch_quotes(["sh000001"])
        self.assertEqual(self.net.hosts(), ["a.test", "b.test", "c.test", "a.test"])

    def test_one_failure_moves_on_to_the_next(self):
        self.use({"a": True, "b": True})
        self.net.bad.add(("a.test", "quotes"))
        self.assertEqual(sources.fetch_quotes(["sh000001"])["sh000001"].name, "上证指数")
        sources.fetch_quotes(["sh000001"])
        self.assertEqual(self.net.hosts(), ["a.test", "b.test", "a.test", "b.test"])       # 只坏了一次：下回还先问它

    def test_two_failures_in_a_row_mean_a_rest(self):
        self.use({"a": True, "b": True})
        self.net.bad.add(("a.test", "quotes"))
        for _ in range(4):
            sources.fetch_quotes(["sh000001"])
        self.assertEqual(self.net.hosts(), ["a.test", "b.test", "a.test", "b.test", "b.test", "b.test"])   # 连着两次不通：先歇着
        resting = self.state("a")
        self.assertEqual((resting["state"], resting["text"]), ("cool", "RemoteDisconnected：Remote end closed connection"))
        self.assertTrue(sources.REST - 5 < resting["until"] - time.time() <= sources.REST)
        self.assertEqual((self.state("b")["good"], resting["bad"]), (4, 2))
        self.net.bad.clear()                                                             # 歇完了、它也好了：下回接着用，记数清零
        self.expire("a")
        sources.fetch_quotes(["sh000001"])
        self.assertEqual((self.net.hosts()[-1], self.state("a")["state"]), ("a.test", "ok"))
        self.assertEqual(sources._state["a"]["fail"], 0)

    def test_the_rest_doubles_up_to_half_an_hour(self):
        self.use({"a": True, "b": True})
        self.net.bad.add(("a.test", "quotes"))
        rests = []
        for _ in range(6):
            sources.fetch_quotes(["sh000001"])
            if self.state("a")["until"]:
                rests.append(round(self.state("a")["until"] - time.time()))
                self.expire("a")
        self.assertEqual(rests, [300, 600, 1200, 1800, 1800])

    def test_all_resting_are_still_tried(self):
        """全都在歇着：也照试，不至于干等着；都不通才报最后一个错。"""
        self.use({"a": True, "b": True})
        self.net.bad.update({("a.test", "quotes"), ("b.test", "quotes")})
        for _ in range(3):                                                             # 第三回两家都在歇着：照样各问一次
            with self.assertRaises(RuntimeError):
                sources.fetch_quotes(["sh000001"])
        self.assertEqual(self.net.hosts(), ["a.test", "b.test"] * 3)

    def test_quotes_and_klines_keep_their_own_turns(self):
        self.use({"a": True, "b": True})
        self.net.bad.add(("a.test", "kline"))
        sources.fetch_quotes(["sh000001"])
        sources.fetch_kline("sh600519")
        sources.fetch_kline("sh600519")
        self.assertEqual([(h, "/q=" in u) for h, u in zip(self.net.hosts(), self.net.sent)],
                         [("a.test", True), ("a.test", False), ("b.test", False), ("a.test", False), ("b.test", False)])

    def test_unticked_sources_and_missing_capabilities_stay_out(self):
        self.use({"a": True, "b": False, "c": True}, c={"kline": ""})
        for _ in range(2):
            sources.fetch_quotes(["sh000001"])
            sources.fetch_kline("sh600519")
        self.assertEqual(self.net.hosts(), ["a.test", "a.test", "c.test", "a.test"])       # 行情在 a、c 之间轮；K 线只有 a 有

    def test_nothing_ticked_says_so(self):
        self.use({"a": False})
        for fetch in (lambda: sources.fetch_quotes(["sh000001"]), lambda: sources.fetch_kline("sh600519")):
            with self.assertRaisesRegex(sources.SourceError, "设置"):
                fetch()
        self.assertEqual(self.net.hosts(), [])

    def test_an_unknown_code_is_not_a_failure(self):
        self.use({"a": True})
        self.assertEqual(sources.fetch_quotes(["sz000999"]), {})
        self.assertEqual((self.state("a")["state"], self.state("a")["good"]), ("ok", 1))

    def test_each_vendor_serves_its_own_format(self):
        """腾讯、新浪、东财的格式各走各的解析，报出来是同一个价。"""
        saved = sources.add([], "tencent", "腾讯镜像", "https://t.test/q={codes}", "")
        saved = sources.add(saved, "sina", "新浪镜像", "https://s.test/list={codes}", "")
        saved = sources.add(saved, "eastmoney", "东财镜像", "https://e.test/api/ulist?secids={secids}", "")
        sources.configure(saved)
        got = [sources.fetch_quotes(["sh000001"])["sh000001"] for _ in range(3)]
        self.assertEqual(self.net.hosts(), ["t.test", "s.test", "e.test"])
        self.assertEqual([(q.name, q.price, q.pct, q.date, q.price_text) for q in got],
                         [(INDEX[0], INDEX[1], INDEX[7], INDEX[8], INDEX[9])] * 3)

    def test_builtin_tencent_tries_its_other_quote_hosts(self):
        """2026-12-10 下午的实际情况：腾讯的几个域名，一个被拦了就换下一个，并且记住上次通的那个，下回先用它。"""
        sources.configure()
        self.net.bad.add(("qt.gtimg.cn", "quotes"))
        sources.fetch_quotes(["sh000001"])
        self.assertEqual(self.net.hosts(), ["qt.gtimg.cn", "web.sqt.gtimg.cn"])
        self.net.bad.update({("web.sqt.gtimg.cn", "quotes"), ("hq.sinajs.cn", "quotes")})
        with self.assertRaises(RuntimeError):
            sources.fetch_quotes(["sh000001"])                                           # 三个都不通：新浪也问过了才报错
        self.assertEqual(self.net.hosts()[-3:], ["hq.sinajs.cn", "web.sqt.gtimg.cn", "qt.gtimg.cn"])
        self.net.bad = {("web.sqt.gtimg.cn", "quotes")}
        sources.fetch_quotes(["sh000001"])                                           # 先轮到新浪
        sources.fetch_quotes(["sh000001"])                                           # 再轮到腾讯：上次通的 web.sqt 先用，它不通才轮到 qt
        self.assertEqual(self.net.hosts()[-3:], ["hq.sinajs.cn", "web.sqt.gtimg.cn", "qt.gtimg.cn"])

    def test_builtin_tencent_tries_its_other_kline_hosts(self):
        sources.configure()
        self.net.bad.add(("web.ifzq.gtimg.cn", "kline"))
        sources.fetch_kline("sh600519")
        sources.fetch_kline("sh600519")                                                 # 轮到新浪
        sources.fetch_kline("sh600519")                                                 # 又轮到腾讯：上次通的 ifzq 先用
        self.assertEqual(self.net.hosts(), ["web.ifzq.gtimg.cn", "ifzq.gtimg.cn", "quotes.sina.cn", "ifzq.gtimg.cn"])
        for host in ("ifzq.gtimg.cn", "proxy.finance.qq.com", "quotes.sina.cn"):       # 腾讯三个域名、新浪都不通：报最后一个错
            self.net.bad.add((host, "kline"))
        with self.assertRaisesRegex(RuntimeError, "proxy.finance.qq.com 请求失败"):
            sources.fetch_kline("sh600519")

    def test_a_custom_mirror_has_only_its_own_address(self):
        self.use({"a": True})
        self.net.bad.add(("a.test", "kline"))
        with self.assertRaises(RuntimeError):
            sources.fetch_kline("sh600519")
        self.assertEqual(self.net.hosts(), ["a.test"])

    def test_requests_are_counted_and_reported(self):
        self.use({"a": True, "b": True})
        self.net.bad.add(("a.test", "quotes"))
        self.assertEqual(sources.used(), 0)
        sources.fetch_quotes(["sh000001"])
        self.assertEqual(sources.used(), 2)                                             # a 没通那一下也算一个请求
        sources.fetch_kline("sh600519")
        self.assertEqual([(self.state(x)["good"], self.state(x)["bad"]) for x in "ab"], [(1, 1), (1, 0)])
        self.assertEqual([e["kindName"] for e in sources.status()], ["腾讯", "腾讯"])
        self.assertEqual(sorted(self.state("a")), sorted(
            ["id", "kind", "name", "quote", "kline", "builtin", "on", "kindName", "state", "text", "at", "until", "good", "bad"]))
        for id in "ab":                                       # 过了一天还没用过：昨天的次数和情况不拿来充数
            sources._state[id]["day"] = "2000-01-01"
        self.assertEqual([(e["state"], e["good"], e["bad"]) for e in sources.status()], [("idle", 0, 0)] * 2)

    def test_probe(self):
        """「测一下」：拿上证指数试行情和 K 线，只试这一次，不记进轮动。通没通记在 passed 里。"""
        with FakeNet() as net:
            ok = sources.probe("tencent", "https://qt.gtimg.cn/q={codes}", TENCENT_KLINE)
            self.assertEqual((ok["passed"], len(net.sent)), (True, 2))
            self.assertRegex(ok["text"], r"^行情 \d+\.\d 秒，正常；K 线 \d+\.\d 秒，正常$")
            quotes_only = sources.probe("sina", "https://hq.sinajs.cn/list={codes}", "")
            self.assertEqual(quotes_only["passed"], True)
            self.assertRegex(quotes_only["text"], r"^行情 \d+\.\d 秒，正常$")
            nothing = sources.probe("eastmoney", "", "")
            self.assertEqual((nothing["passed"], nothing["text"]), (False, "两个地址都没填，没什么可试的"))
            net.bad.add(("qt.gtimg.cn", "quotes"))
            broken = sources.probe("tencent", "https://qt.gtimg.cn/q={codes}", "")
            self.assertEqual((broken["passed"], broken["text"].startswith("行情不通：RemoteDisconnected")), (False, True))
            half = sources.probe("tencent", "https://qt.gtimg.cn/q={codes}", TENCENT_KLINE)     # 行情不通、K 线通：算不通
            self.assertEqual((half["passed"], half["text"].count("不通"), half["text"].count("正常")), (False, 1, 1))
            self.assertEqual(sources.status()[0]["state"], "idle")                       # 试的这几下不算在腾讯头上


class ListTests(unittest.TestCase):
    """名单的存取：只跟存盘的那种 plain dict / list 打交道。"""

    def mirror(self):
        return sources.add([], "sina", "我的镜像", "https://m.test/list={codes}", "")[-1]

    def test_defaults(self):
        self.assertEqual(sources.defaults(), [{"id": "tencent", "on": True}, {"id": "sina", "on": True}, {"id": "eastmoney", "on": False}])

    def test_normalize_puts_builtins_first_and_drops_rubbish(self):
        saved = [self.mirror(), {"id": "eastmoney", "on": True, "whoever": 1}, {"id": "sina", "on": "关"}, {"id": "tencent"},
                 {"id": "c9", "kind": "sina", "name": "坏的", "quote": "ftp://x", "kline": ""},
                 {"id": "c8", "kind": "nope", "quote": "https://x/list={codes}"}, "garbage", {"id": "tencent", "on": True}]
        out = sources.normalize(saved)
        self.assertEqual([(e["id"], e["on"]) for e in out], [("tencent", False), ("sina", True), ("eastmoney", True), ("c1", True)])
        self.assertEqual([e["builtin"] for e in out], [True, True, True, False])       # "关" 当勾着；没说勾没勾的当没勾
        self.assertEqual((out[3]["quote"], out[0]["kline"]), ("https://m.test/list={codes}", sources.BUILTIN[0]["kline"]))

    def test_add_checks_the_addresses(self):
        good = sources.add([], "tencent", "", "https://m.test/q={codes}", "")
        self.assertEqual((good[0]["id"], good[0]["name"], good[0]["on"], good[0]["builtin"]), ("c1", "腾讯", True, False))
        self.assertEqual(sources.add(good, "sina", "二", "https://m2.test/list={codes}", "")[-1]["id"], "c2")
        long = "一个名字特别特别特别特别特别长的源"
        self.assertEqual(sources.add(good, "sina", long, "https://m2.test/list={codes}", "")[-1]["name"], long[:24])
        for kind, quote, kline in (("nope", "", ""), ("tencent", "", ""), ("tencent", "ftp://m.test/q={codes}", ""),
                                   ("tencent", "https://m.test/q={codes} x", ""), ("tencent", "https://m.test/quotes", ""),
                                   ("sina", "", "https://m.test/x?symbol={symbol}"), ("eastmoney", "https://m.test/q={codes}", "")):
            with self.assertRaises(ValueError):
                sources.add([], kind, "x", quote, kline)
        self.assertEqual(sources.add([], "eastmoney", "东财", "https://e.test/ulist?secids={secids}", "")[0]["kind"], "eastmoney")

    def test_restore_puts_deleted_builtins_back_with_default_ticks(self):
        saved = [e for e in sources.normalize([{"id": "tencent", "on": False}, self.mirror()]) if e["id"] not in ("sina", "eastmoney")]
        self.assertEqual([e["id"] for e in saved], ["tencent", "c1"])
        self.assertEqual([(e["id"], e["on"], e["builtin"]) for e in sources.restore(saved)],
                         [("tencent", False, True), ("sina", True, True), ("eastmoney", False, True), ("c1", True, False)])

    def test_configure_feeds_the_rotation(self):
        old = sources._entries
        try:
            self.assertEqual([e["on"] for e in sources.current()], [True, True, False])             # 没人来 configure 过：默认的名单
            sources.configure([{"id": "sina", "on": True}])
            self.assertEqual([(e["id"], e["on"]) for e in sources.current()], [("sina", True)])
            self.assertEqual(sources.entries("quotes")[0].template("kline"), sources.BUILTIN[1]["kline"])
            sources.configure("garbage")
            self.assertEqual([e["on"] for e in sources.current()], [True, True, False])
        finally:
            sources._entries = old


class BarTests(unittest.TestCase):
    def test_scaled_multiplies_prices_only(self):
        bar = Bar("2026-12-10", 1.0, 2.0, 0.5, 1.5, 10.0).scaled(2)
        self.assertEqual((bar.date, bar.open, bar.high, bar.low, bar.close, bar.volume), ("2026-12-10", 2.0, 4.0, 1.0, 3.0, 10.0))
        self.assertEqual(repr(bar), "Bar(2026-12-10, 2.0, 4.0, 1.0, 3.0, 10.0)")

    def test_quote_leaves_what_it_does_not_know_empty(self):
        q = Quote(symbol="sh600519", price=1518.1)
        self.assertEqual((q.symbol, q.price, q.name, q.open, q.pct), ("sh600519", 1518.1, None, None, None))

    def test_indexes(self):
        self.assertEqual([is_index(s) for s in ("sh000001", "sz399001", "bj899050", "sh600519", "sh000300")], [True, True, True, False, True])

    def test_minute_index(self):
        """几点几分是当天的第几分钟：9:30 算 0（集合竞价也算它），午休不算，收盘以后都算 15:00。"""
        clock = [(9, 15), (9, 30), (9, 31), (11, 30), (11, 31), (12, 59), (13, 0), (13, 1), (14, 42), (15, 0), (15, 30)]
        self.assertEqual([minute_index(h, m) for h, m in clock], [0, 0, 1, 120, None, None, None, 121, 222, 240, 240])


class MinuteTests(unittest.TestCase):
    """分时线（行情页「多股同列」用）三种格式的解析，和报价里多出来的换手率、流通股本。"""

    def test_tencent_minute(self):
        """腾讯：每分钟一项 "时间 价格 累计量(手) 累计额(元)"，均价 = 累计额 ÷ 累计量；午休那一项不要；昨收在 qt 里。"""
        rows = ["0930 30.48 1234 37500000", "0931 30.50 2000 61000000", "1130 30.60 100000 3050000000",
                "1300 30.60 100000 3050000000", "1301 30.61 101000 3053000000", "1500 30.64 240000 7340000000"]
        text = json.dumps({"code": 0, "data": {"sh600900": {"data": {"date": "20261211", "data": rows},
                                                            "qt": {"sh600900": ["1", "长江电力", "600900", "30.64", "30.30"]}}}})
        chart = sources._tencent_minute_parse(text, "sh600900")
        self.assertEqual((chart.symbol, chart.date, chart.prev_close), ("sh600900", "2026-12-11", 30.3))
        self.assertEqual([(m, p) for m, p, _ in chart.points], [(0, 30.48), (1, 30.5), (120, 30.6), (121, 30.61), (240, 30.64)])
        self.assertAlmostEqual(chart.points[0][2], 37500000 / 123400)
        self.assertAlmostEqual(chart.points[-1][2], 7340000000 / 24000000)
        self.assertEqual(chart.rows()[-1], [240, 30.64, chart.points[-1][2]])
        bare = sources._tencent_minute_parse(json.dumps({"data": {"sh600900": {"data": {"date": "20261211", "data": ["0930 30.48", "0931 30.50"]}}}}), "sh600900")
        self.assertTrue(bare.prev_close != bare.prev_close)                 # 没给昨收：交给报价去补
        self.assertEqual([p for _, p, _ in bare.points], [30.48, 30.5])
        self.assertEqual([row[2] for row in bare.rows()], [None, None])    # 那两项没有累计量、额：均价是空的，给网页的是 None

    def test_sina_minute(self):
        """新浪：1 分钟 K 线，跨着两天，只取最近的那个交易日；均价用累计的额 ÷ 累计的量（量是股）。它不给昨收。"""
        rows = [{"day": "2026-12-10 14:59:00", "close": "30.10", "volume": "1000", "amount": "30100000"},
                {"day": "2026-12-11 09:31:00", "close": "30.46", "volume": "76600", "amount": "2336000"},
                {"day": "2026-12-11 09:32:00", "close": "30.47", "volume": "77000", "amount": "2360000"},
                {"day": "2026-12-11 11:30:00", "close": "30.60", "volume": "100000", "amount": "3050000"},
                {"day": "2026-12-11 15:00:00", "close": "30.64", "volume": "240000", "amount": "7340000"}]
        chart = sources._sina_minute_parse(json.dumps(rows), "sh600900")
        self.assertEqual((chart.date, chart.prev_close != chart.prev_close), ("2026-12-11", True))
        self.assertEqual([(m, p) for m, p, _ in chart.points], [(1, 30.46), (2, 30.47), (120, 30.6), (240, 30.64)])
        self.assertAlmostEqual(chart.points[1][2], (2336000 + 2360000) / 153600)

    def test_eastmoney_minute(self):
        """东财：每分钟一项 "日期 时间,价格,量(手),均价"，只取最近的那个交易日；昨收在 preClose。"""
        rows = ["2026-12-10 1500,30.10,1000,30.10", "2026-12-11 09:30,30.48,1234,30.48", "2026-12-11 09:31,30.50,2000,30.49",
                "2026-12-11 11:30,30.60,100000,30.55", "2026-12-11 13:00,30.60,100000,30.55",
                "2026-12-11 13:01,30.61,101000,30.55", "2026-12-11 15:00,30.64,240000,30.58"]
        chart = sources._eastmoney_minute_parse(json.dumps({"rc": 0, "data": {"code": "600900", "preClose": 30.3, "trends": rows}}), "sh600900")
        self.assertEqual((chart.date, chart.prev_close), ("2026-12-11", 30.3))
        self.assertEqual(list(chart.points), [(0, 30.48, 30.48), (1, 30.5, 30.49), (120, 30.6, 30.55), (121, 30.61, 30.55), (240, 30.64, 30.58)])

    def test_minute_errors_and_odd_rows(self):
        for parse, text in ((sources._tencent_minute_parse, "<html>"), (sources._tencent_minute_parse, '{"data":{}}'),
                            (sources._tencent_minute_parse, '{"data":{"sh600900":{"data":{}}}}'),
                            (sources._sina_minute_parse, "null"), (sources._sina_minute_parse, "[]"), (sources._sina_minute_parse, "{}"),
                            (sources._eastmoney_minute_parse, '{"rc":0,"data":null}'), (sources._eastmoney_minute_parse, "<html>")):
            with self.assertRaises(sources.SourceError, msg=text):
                parse(text, "sh600900")
        chart = sources._eastmoney_minute_parse(json.dumps({"data": {"preClose": 30.3, "trends": [
            "2026-12-11 09:30,30.48,1,30", "2026-12-11 09:30,30.49,2,30", "2026-12-11 09:31,,3,30"]}}), "sh600900")
        self.assertEqual([(m, p) for m, p, _ in chart.points], [(0, 30.49)])      # 同一分钟留后到的那个，没有价的不要
        with self.assertRaises(sources.SourceError):                              # 一条都没有：算这个源不通
            sources._eastmoney_minute_parse('{"data":{"preClose":30.3,"trends":["2026-12-11 09:31,,3,30"]}}', "sh600900")
        index = sources._eastmoney_minute_parse('{"data":{"preClose":1,"trends":["2026-12-11 09:30,3652.71,1,3652.5",'
                                                 '"2026-12-11 09:31,3653,2,3652.6"]}}', "sh000001")
        self.assertEqual([(m, p) for m, p, _ in index.points], [(0, 3652.71), (1, 3653.0)])
        self.assertTrue(all(avg != avg for _, _, avg in index.points))     # 指数没有均价：不画那条线

    def test_only_builtin_sources_can_fetch_minutes(self):
        """分时的地址只有内置的三家有；自己加的源没有这一项，不参与分时的轮动。"""
        self.assertEqual([e["kind"] for e in sources.BUILTIN if e.get("minute")], ["tencent", "sina", "eastmoney"])
        self.assertTrue(all("{symbol}" in e["minute"] or "{secid}" in e["minute"] for e in sources.BUILTIN))
        custom = sources.Source("x", "tencent", "自己加的", "https://t.test/q={codes}", "https://t.test/k?{symbol}")
        self.assertEqual(custom.template("minute"), "")
        self.assertEqual(custom.template("quotes"), "https://t.test/q={codes}")

    def test_tencent_quote_carries_turnover_and_float_shares(self):
        """腾讯的报价第 38 个字段是换手率（%），第 72 个是流通股本（股）；老格式的回包没有这两项。"""
        f = [""] * 80
        f[1], f[2], f[3], f[4], f[30], f[32], f[37], f[38], f[72] = ("长江电力", "600900", "30.64", "30.30", "20261211150003",
                                                                      "1.12", "734000", "0.2387", "24485700000")
        q = sources._tencent_parse('v_sh600900="%s";' % "~".join(f))["sh600900"]
        self.assertEqual((q.turnover, q.float_cap), (0.2387, 24485700000.0))
        for q in sources._tencent_parse(TENCENT_QUOTES).values():
            self.assertEqual((q.turnover, q.float_cap), (None, None))

    def test_eastmoney_quote_carries_turnover_and_float_cap(self):
        """东财的 f8 是换手率（%），f21 是流通市值（元）：除以现价就是流通股本。新浪的报价这两项都没有。"""
        text = ('{"rc":0,"data":{"diff":[{"f2":30.64,"f3":1.12,"f5":734000,"f6":734000000,"f8":0.2387,"f10":1.05,"f12":"600900",'
                '"f14":"长江电力","f15":30.70,"f16":30.20,"f17":30.40,"f18":30.30,"f21":75000000000,"f124":%d}]}}' % STAMP)
        q = sources._eastmoney_parse(text, ["sh600900"])["sh600900"]
        self.assertEqual((q.turnover, q.float_cap), (0.2387, 75000000000 / 30.64))
        q = sources._eastmoney_parse(eastmoney_reply("x?secids=1.000001"), ["sh000001"])["sh000001"]
        self.assertEqual((q.turnover, q.float_cap), (None, None))          # 没给：空的
        q = sources._sina_parse(SINA_QUOTES)["sh000001"]
        self.assertEqual((q.turnover, q.float_cap), (None, None))


if __name__ == "__main__":
    unittest.main()
