"""HTTP 小工具：每一轮里先按系统代理走一遍，不通再直连，两轮都不行才报错。"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
_ROUTES = (
    urllib.request.build_opener(),                                  # 跟随系统代理设置
    urllib.request.build_opener(urllib.request.ProxyHandler({})),   # 直连
)


def request(url, data=None, headers=None, timeout=15, rounds=2, encoding="utf-8"):
    """返回响应文本。换路由、重试都失败时抛 RuntimeError。"""
    headers = dict({"User-Agent": UA}, **(headers or {}))
    last = None
    for attempt in range(rounds):
        for opener in _ROUTES:
            try:
                with opener.open(urllib.request.Request(url, data=data, headers=headers),
                                 timeout=timeout) as r:
                    return r.read().decode(encoding, "replace")
            except Exception as e:  # noqa: BLE001 - 换下一条路再试
                last = e
        time.sleep(attempt + 1)
    raise RuntimeError("%s 请求失败（%s：%s）" % (urllib.parse.urlsplit(url).netloc, type(last).__name__, last))


def get_json(url, referer=None, **kw):
    return json.loads(request(url, headers={"Referer": referer} if referer else None, **kw))


def post_form(url, fields, **kw):
    return request(url, data=urllib.parse.urlencode(fields).encode(), **kw)


def post_json(url, payload, **kw):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return request(url, data=body, headers={"Content-Type": "application/json"}, **kw)


class HttpError(Exception):
    """服务端回了一个错误的状态码。status 是状态码，body 是它说的原因（正文，最多留 600 个字）。"""

    def __init__(self, status, body):
        super().__init__("HTTP %d" % status)
        self.status, self.body = status, body


def post_once(url, payload, headers=None, timeout=30):
    """只试一轮的 JSON 请求（先按系统代理，不通再直连），回的正文按 JSON 解析。
    AI 解读这种要看清服务端说了什么的时候用：4xx、5xx 原样抛 HttpError（带着响应的正文），不重试、不把原因吞掉；
    两条路都连不上抛 RuntimeError；连上了、回的却不是 JSON 抛 ValueError。"""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last, text = None, None
    for opener in _ROUTES:
        try:
            with opener.open(urllib.request.Request(url, data=body, method="POST", headers=dict({"User-Agent": UA}, **(headers or {}))),
                             timeout=timeout) as r:
                text = r.read().decode("utf-8", "replace")
            break
        except urllib.error.HTTPError as e:
            raise HttpError(e.code, e.read().decode("utf-8", "replace")[:600])
        except Exception as e:  # noqa: BLE001 - 换下一条路再试
            last = e
    if text is None:
        raise RuntimeError("%s 请求失败（%s：%s）" % (urllib.parse.urlsplit(url).netloc, type(last).__name__, last))
    try:
        return json.loads(text)
    except ValueError as e:
        raise ValueError("回的不是 JSON（%s：%s）" % (type(e).__name__, e))
