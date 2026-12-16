"""Mac 端股票引擎与 KuroCat 之间的本机协议（内容与 purocat_ths_signal/kurocat.py 保持一致）。

只保留不依赖 PyQt5 / Windows API 的部分：气泡文案切句、表情联动、/health 与 /agent/event 客户端、
后台 Speaker，以及 macOS 用的 MacPet（没有托盘图标和窗口句柄探测，由 KuroCat.app 负责显示）。"""
import json
import os
import threading
import time
import urllib.error
import urllib.request

import narrative


SOURCE = "信号助手"            # 气泡左边的角标
EVENT_SOURCE = "指标提醒"      # 指标提醒（勾了要提醒的指标出了信号）的角标
AI_SOURCE = "AI 解读"          # AI 解读的角标
HOLDINGS_SOURCE = "模拟持仓"    # 模拟持仓盈亏提醒的角标
PORT = 27420                   # KuroCat 菜单里的「MCP 端口」，默认就是这个
PILL_CHARS = 24                # 一条气泡最多按几个汉字切（字母和数字按半个多算）；实际按小猫当前大小算，见 pill_limit
MIN_VIEW = 280                 # 小猫缩得很小时，它的窗口会临时撑宽到至少 280 像素来放气泡
LAUNCH_GRACE = 60              # 刚拉起它之后，这么久之内不再拉（免得它启动慢的时候被反复拉）
DEAF_SECONDS = 30              # 它开着、接口却一直不响应，过了这么久就请它重启
PILLS = 4                      # 它最多同时显示 4 条
BASE_KEY = 0xA11E7000            # 气泡"会话"号的起点
AI_SESSION = "%014x" % (BASE_KEY - 1)     # AI“思考中”那条气泡的“会话”号：和别的气泡不重样，也像机器 ID（角标才显示出来）
BREAK_AFTER = "，。；、！？,;!)）】"      # 可以在它后面断句的标点（不含英文的句点、冒号：别把 0.12%、09:35 切开）
# 小猫会做的表情（KuroCat 的动作名 → 叫法）。"" 是不做表情，也就是待机
EXPRESSIONS = (("", "不做表情"), ("happy", "开心"), ("curious", "好奇"), ("think", "思考"), ("boop", "打喷嚏"),
               ("dizzy", "晃晕"), ("chin", "爱心"), ("angry", "生气"), ("sleep", "瞌睡"))
# 什么情况做哪个表情（「提醒」页里可以改）。前五个是来提醒的时候按方向挑一个，见 alert_face（代号就是行情里的档）；
# 后三个是没有提醒的时候跟整体情况走（Monitor._mood），情况变了才换一次
FACES = {"buy": "happy", "ready": "curious", "reduce": "boop", "drop": "dizzy", "event": "curious",
         "state_buy": "happy", "state_down": "sleep", "state_calm": ""}
LEGACY_FACES = {"sell": "reduce", "watch": "ready"}       # 老设置文件里的叫法：卖出 → 建议减仓，关注 → 准备入场
ALERT_KINDS = (("buy", "建议买入信号"), ("ready", "准备入场信号"), ("reduce", "建议减仓信号"), ("drop", "当日大跌"),
               ("event", "指标事件"))
REST_KINDS = (("state_buy", "有自选建议买入"), ("state_down", "大盘在下跌状态"), ("state_calm", "其余时间"))
ALERT_ORDER = ("buy", "reduce", "drop", "event", "ready")        # 一批提醒里有好几种时，按这个先后挑表情
# 气泡的颜色。KuroCat 的气泡只有这几种固定的颜色字条，而且各带一个自己的图标：红色是 ❌、绿色是 ✅、黄色是 ⏳，白色没有。
TONES = (("", "白色"), ("error", "红色"), ("done", "绿色"), ("waiting", "黄色"))
# 每种提醒的气泡默认什么颜色（和行情页的方向一个颜色：买入红、减仓绿）；「提醒」页里每一档都能改，见 bubbles_from
BUBBLES = {"buy": "error", "ready": "error", "reduce": "done", "drop": "error", "event": "", "ai": ""}
NAP_SECONDS = 30                # 平时的神情是"瞌睡"的那段时间里，隔这么久再哄它睡一次（它会被鼠标碰醒）


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))    # 本机地址不走代理


def _url(path, port):
    return "http://127.0.0.1:%d%s" % (port, path)


def health(port=PORT):
    """KuroCat 的状态：接口能用返回它的版本信息；None 表示没开着或还没起来。"""
    try:
        req = urllib.request.Request(_url("/health", port), headers={"Accept": "application/json"})
        with _opener.open(req, timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def has_tab(state):
    return isinstance(state, dict) and bool(state.get("stocksTab"))


def event(port=PORT, **fields):
    """发一个事件：做表情（kind=action）、换状态并带一条彩色气泡（kind=status）或者冒气泡（kind=bubble）。"""
    body = {"sound": False, "source": SOURCE}
    body.update(fields)
    req = urllib.request.Request(_url("/agent/event", port), data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with _opener.open(req, timeout=2.5) as r:
            return r.status == 200 and json.loads(r.read().decode("utf-8")).get("dispatched", True)
    except (OSError, ValueError):
        return False


# ---------- 把话切成气泡放得下的短句 ----------
def _width(text):
    return sum(1 if ord(c) > 0x2E7F else 0.55 for c in text)


TRIM = " ，,、；;：:"                  # 断句处两头的标点和空格都不要


def _word_char(c):
    return c.isascii() and (c.isalnum() or c in ".-/:%")


def pill_limit(view_w):
    """KuroCat 的窗口现在有 view_w 个 CSS 像素宽时，一条气泡放得下几个字（汉字算 1，字母数字算半个多）。
    气泡里的角标和图标先占掉一截；窗口不到 340 像素时它会把一条气泡折成三行，每行只有窗口的一半宽。"""
    if view_w > 340:                                   # 一行放得下
        return _clamp(int((view_w - 108) / 11.5) - 1)
    half = view_w / 2 - 22                             # 一行里放字的宽度
    return _clamp(int((half - 80) / 11.5) + 2 * int(half / 11.5) - 2)


def _clamp(n):
    return max(6, min(PILL_CHARS, n))


OPEN, CLOSE = "（【([", "）】)]"


def _closer_index(rest, cut):
    """从 cut 往后找和它前面那个没闭合的左括号配对的右括号；没闭合的左括号是 rest[:cut] 里最后一个。返回 (左括号的位置, 右括号的位置或 None)。"""
    stack = []
    for i in range(cut):
        if rest[i] in OPEN:
            stack.append(i)
        elif rest[i] in CLOSE and stack:
            stack.pop()
    if not stack:
        return None, None
    depth = 0
    for j in range(cut, len(rest)):
        if rest[j] in OPEN:
            depth += 1
        elif rest[j] in CLOSE:
            if depth == 0:
                return stack[-1], j
            depth -= 1
    return stack[-1], None


def _opener_of(rest, close_at):
    """rest[close_at] 是个右括号，它配的左括号在哪个位置；配不上是 None。"""
    depth = 0
    for i in range(close_at, -1, -1):
        if rest[i] in CLOSE and i != close_at:
            depth += 1
        elif rest[i] in OPEN:
            if depth == 0:
                return i
            depth -= 1
    return None


def _soft_cut(rest, cut, limit):
    """没有标点可断时在哪断。断口落在一对括号里，而括号前面已经有小半句：括号整段挪到下一条（括号太长的话
    下一条再自己切）；括号只差一点就闭合了，就连右括号一起带上；不然退到后半段最后一个空格处；再不然硬切。"""
    cut = max(cut, 1)
    start, end = _closer_index(rest, cut)
    if start is not None:
        if _width(rest[:start]) >= limit * 0.3:
            return start
        if end is not None and _width(rest[:end + 1]) <= limit:
            return end + 1
    space = next((i for i in range(cut - 1, 0, -1)                  # 后半段里最后一个空格
                  if rest[i] == " " and _width(rest[:i]) >= limit * 0.5), 0)
    if space:
        cut = space
    else:
        while 0 < cut and (cut < len(rest) and rest[cut] in CLOSE or            # 右括号别孤零零地掉到下一条
                           rest[cut - 1] in OPEN or                               # 左括号别孤零零地留在上一条
                           _word_char(rest[cut - 1]) and _word_char(rest[cut])):  # 数字、英文单词别从中间切开
            cut -= 1
    if _width(rest[cut:].lstrip(TRIM)) < 3:           # 下一条只剩一两个字：退到前面最近的断句处
        for i in range(cut - 1, 1, -1):
            if _width(rest[:i]) >= 2 and (rest[i - 1] in BREAK_AFTER + "：:" or (rest[i] == " " and rest[i + 1] not in OPEN)):
                return i
    return cut or 1


def split_pill(text, limit=PILL_CHARS):
    """把一句话切成气泡放得下的几条：优先在后半段最后一个标点后面断；没有标点再按 _soft_cut 找地方。"""
    out, rest = [], " ".join(str(text).split())          # 气泡只有一行，换行和多余的空格都压掉
    while _width(rest) > limit:
        cut, best, width = 0, 0, 0.0
        for i, ch in enumerate(rest):
            width += 1 if ord(ch) > 0x2E7F else 0.55
            if width > limit:
                break
            cut = i + 1
            if ch in BREAK_AFTER and width >= limit * 0.5:
                best = i + 1                            # 记下最后一个能断的标点
        if best and _width(rest[best:]) >= 3:           # 标点后面只剩一两个字的话，换个断法（见 _soft_cut）
            cut = best
            if cut < len(rest) and rest[cut] in CLOSE:  # 刚断在一个右括号后面、紧跟的又是右括号：括号套着括号（“（准备现金 本周（盘中未确认））”）
                outer = _closer_index(rest, cut)[0]     # 后面那个右括号配的左括号（外面那一层）
                inner = _opener_of(rest, cut - 1)       # 刚断在它后面的那个右括号配的左括号（里面那一层）
                if outer is not None and inner is not None and outer < inner:
                    if _width(rest[:outer]) >= limit * 0.3 and _width(rest[outer:cut + 1]) <= limit:
                        cut = outer                     # 外面这一层整条气泡放得下：整个挪到下一条，别从两个右括号中间断开
                    elif _width(rest[:inner]) >= limit * 0.3:
                        cut = inner                     # 放不下：里面那一层连着外面的右括号一起挪过去
        else:
            cut = _soft_cut(rest, cut, limit)
        out.append(rest[:cut].rstrip(TRIM))
        rest = rest[cut:].lstrip(TRIM)
    if rest:
        out.append(rest)
    return out


def pills_by_line(lines, limit=PILL_CHARS):
    """几行话各自切成短句，一行一组：分批显示时不把一行的上下半句拆到两批里。"""
    return [split_pill(line, limit) for line in lines if str(line).strip()]


def report_lines(lines, market_first=False):
    """定时播报的几行字整理成小猫头顶的短句：先说分档，再说大盘和入场时间；空着的档合成一句。
    market_first（盘后复盘）：大盘那一句放在最前面说。"""
    buckets, market, entry = [], [], []
    for line in lines:
        if line.startswith("【"):
            continue                                    # 标题不用单独占一条，时间通知和记录里都有
        elif line.startswith("入场时间："):
            entry = [line]
        elif line.startswith("大盘"):
            market = [line]
        else:
            buckets.append(line)
    full, empty = [], []
    for line in buckets:
        label, _, names = line.partition("：")
        (empty if names in ("暂时没有", "没有") else full).append(label)
    pills = [line for line in buckets if line.partition("：")[0] in full]
    if empty:
        pills.append("、".join(empty) + "：都没有")
    return (market + pills if market_first else pills + market) + entry


def alert_lines(alerts):
    """提醒的标题压短：徐工机械：准备现金（12-07）。周线、月线上成立的带上是哪根 K 线：超跌（周线 12-07当周）。"""
    lines = []
    for a in alerts[:3]:
        if a["side"] == "drop":
            lines.append(a["title"])
        else:
            when = a["stage"] == "盘中" and "盘中未确认" or a["date"][5:]
            parts = [a.get("scope"), a.get("when") or when]
            lines.append("%s：%s（%s）" % (a["name"], a["rule"].replace(":", "：").split("：")[-1], " ".join(p for p in parts if p)))
    if len(alerts) > 3:
        lines.append("还有 %d 条，见实时行情" % (len(alerts) - 3))
    return lines


def alert_face(alerts, custom=(), bubbles=None):
    """一批提醒用哪种神情：里面最重要的那种方向（表情按「表情联动」里给它选的做）。
    内置的方向按 ALERT_ORDER 挑；只有自己建的方向（custom 是它们的代号）时用它自己，没选就不做。
    第二个返回值是这种方向的气泡颜色（bubbles 是现在生效的颜色，见 bubbles_from）。"""
    sides = {a["side"] for a in alerts}
    side = next((s for s in ALERT_ORDER if s in sides), None) or next((s for s in custom if s in sides), "ready")
    return side, (bubbles or BUBBLES).get(side, "")


def risk_pills(limit=PILL_CHARS):
    """风险提示切成气泡：整句放得下就一条；放不下从中间的逗号处断开（两条都匀称，比“…股市有风险”“入市需谨慎”好看）。"""
    if _width(narrative.RISK) <= limit:
        return [narrative.RISK]
    out = []
    for half in narrative.RISK.split("，", 1):
        out += split_pill(half, limit)
    return out


def alert_rows(alerts, bubbles=None):
    """一批提醒头顶上的气泡，每行配它的颜色和角标：[(这行, 颜色, 角标)]，和 alert_lines 一行对一行。
    前 3 条提醒一行一条，各按自己的方向上色（买入红、减仓绿、指标提醒白，「提醒」页里能改），指标提醒标「指标提醒」，
    规则信号、当日大跌标「信号助手」；“还有 N 条”和最后的风险提示是白的、标「信号助手」。"""
    bubbles = bubbles or BUBBLES
    rows = [(line, bubbles.get(a["side"], ""), EVENT_SOURCE if a["side"] == "event" else SOURCE)
            for line, a in zip(alert_lines(alerts), alerts[:3])]
    if len(alerts) > 3:
        rows.append(("还有 %d 条，见实时行情" % (len(alerts) - 3), "", SOURCE))
    return rows + [(narrative.RISK, "", SOURCE)]


def bubbles_from(saved, custom=()):
    """现在生效的气泡颜色：「提醒」页里存过的（settings.json 的 bubbleColors）盖在默认值上。
    不认识的档、不认识的颜色不要；自己建的方向（custom）只在给它选过颜色时才有。"""
    tones = dict(BUBBLES)
    for kind, tone in (saved.items() if isinstance(saved, dict) else ()):
        if tone in dict(TONES) and (kind in tones or kind in custom):
            tones[kind] = tone
    return tones


def faces_from(saved, custom=()):
    """现在生效的表情联动：「提醒」页里存过的（settings.json 的 expressions）盖在默认值上。
    老设置里的叫法在这儿换成新的；改坏的（不认识的档、不认识的表情）不要。自己建的方向（custom）只在给它选过表情时才有。"""
    faces = dict(FACES)
    for kind, action in (saved.items() if isinstance(saved, dict) else ()):
        kind = LEGACY_FACES.get(kind, kind)
        if (kind in faces or kind in custom) and action in dict(EXPRESSIONS):
            faces[kind] = action
    return faces


def alert_kinds(dirs=None):
    """「表情联动」里的几行“来提醒的时候”：各个方向（名字是它现在叫的名字）+ 当日大跌 + 指标事件，自己建的方向排在最后。
    dirs 是现在有哪些方向（rules.Directions，.sides 里每一项有 id、name、builtin）；不说就是内置的三个、默认的名字。"""
    if dirs is None:
        return list(ALERT_KINDS[:3]) + [("drop", "当日大跌"), ("event", "指标事件")]
    rows = [(s["id"], s["name"]) for s in dirs.sides]
    return [(kind, "%s信号" % name) for kind, name in rows[:3]] + [("drop", "当日大跌"), ("event", "指标事件")] + \
        [(kind, "「%s」信号" % name) for kind, name in rows[3:]]


def rest_kinds(dirs=None):
    """「表情联动」里的三行“没有提醒的时候”：有自选归到建议买入（名字跟着它现在的叫法）、大盘在下跌状态、其余时间。"""
    buy = dirs.labels.get("buy", "建议买入") if dirs is not None else "建议买入"
    return (("state_buy", "有自选%s" % buy), ("state_down", "大盘在下跌状态"), ("state_calm", "其余时间"))


def batches(groups):
    """几行话分批：一批最多 4 条气泡，按整行装。"""
    out, cur = [], []
    for group in groups:
        if cur and len(cur) + len(group) > PILLS:
            out.append(cur)
            cur = []
        while len(group) > PILLS:                       # 一行本身就比一批还长：只能硬拆
            out.append(group[:PILLS])
            group = group[PILLS:]
        cur += group
    out.append(cur)
    return out





# ---------- 后台说话 ----------
class Speaker(threading.Thread):
    """在后台线程里把要说的话分批发给 KuroCat：接口调用不占界面线程；新的一句话会顶掉还没显示完的上一句。
    KuroCat 暂时没开着（正在启动）时，最近的一句话先留着，等它起来再说；放了太久的就不补了。"""

    def __init__(self, port=PORT):
        super().__init__(daemon=True, name="kurocat-speaker")
        self.port, self.lock, self.wake, self.cancel = port, threading.Lock(), threading.Event(), threading.Event()
        self.pending, self.shown, self.seq, self.warned = None, [], 0, False
        self.busy = False                  # 一句话正在显示（气泡收起来之前都算）：别在这时候打扰小猫
        self.log = lambda text: None
        self.warn = lambda text: None

    def say(self, groups, seconds, status=None, action=None, after=None, tones=None, sources=None, source=None):
        """groups: 几行话，每行已经切成了短句 [[…], […]]。status 给第一行的第一条上色（done / error / waiting）。
        action 是跟着做的表情；after 是这句话说完、气泡也收了之后要做的事（比如让小猫回到平时的神情）。
        tones、sources 是第一批每条气泡各自的颜色和角标（提醒用：一条提醒一种颜色，指标提醒标「指标提醒”），
        source 是整句话共用的角标（AI 解读）；都不说就是白色、标「信号助手」。
        新的一句话会顶掉还没显示完的上一句，上一句的 after 也就不做了。"""
        job = (list(groups), max(3.0, float(seconds)), status, action, after, time.time(), tones, sources, source)
        with self.lock:
            self.pending = job
        self.cancel.set()
        self.wake.set()

    def clear(self):
        self.say([[]], 0)

    def note(self, key, text, tone="", source=SOURCE, seconds=120):
        """单挂一条气泡，不排队也不顶掉正在说的话（AI 的“思考中”）：到 ttl、或者下一句话来的时候才收。"""
        with self.lock:
            self.shown = [k for k in self.shown if k != key] + [key]
        fields = {"kind": "bubble", "session": key, "text": split_pill(text, PILL_CHARS)[0], "source": source,
                  "ttlMs": int(seconds * 1000)}
        if tone:
            fields.update(kind="status", status=tone)
        return event(self.port, **fields)

    def forget(self, key):
        """把单挂着的那条气泡收掉（AI 的“思考中”）。"""
        with self.lock:
            self.shown = [k for k in self.shown if k != key]
        return event(self.port, kind="bubble", session=key, text="")

    def run(self):
        while True:
            self.wake.wait(3.0)
            self.wake.clear()
            self.cancel.clear()                         # 先清"取消"再取活：这之后来的新话才打断得了手里这句
            with self.lock:
                job, self.pending = self.pending, None
            if not job:
                continue
            self.busy = True
            try:
                done = self._perform(job)
            finally:
                self.busy = False
            if done:
                self.warned = False
            elif not self.cancel.is_set():
                if time.time() - job[5] < 120:
                    with self.lock:                     # 发不出去：它还没起来。先留着，过一会儿再试；放太久的就不补了
                        self.pending = self.pending or job
                self._note_down()

    def _note_down(self):
        """发不出去时在日志里说一声（连续失败只说一次）；是它把接口关了的话，托盘上也提示一下。"""
        if self.warned:
            return
        self.warned = True
        state = health(self.port)
        if state == "disabled":
            self.log("KuroCat 的「MCP 扩展」关着，宠物说不了话。")
            self.warn("KuroCat 的「MCP 扩展」关了，小猫听不到信号助手说话。\n"
                      "在它的小猫或者托盘图标上右键，打开「开启 MCP 扩展」就好。")
        else:
            self.log("KuroCat 没响应，宠物暂时说不了话。等它启动后自动接上。")

    def _perform(self, job):
        groups, seconds, status, action, after, _, tones, sources, source = job
        chunks = batches(groups)
        each = seconds / len(chunks)
        for n, chunk in enumerate(chunks):
            if self.cancel.is_set():
                return True
            first = n == 0
            if not self._show(chunk, each, status if first else None, tones if first else None, sources if first else None, source):
                return False
            # 表情跟在第一条气泡后面发。带颜色的气泡（done / error / waiting）在 KuroCat 那边自带一个表情，
            # 先发气泡再做表情，后发的才说了算——反过来做的话，"大跌→晃晕"会被红色气泡的生气脸盖掉
            if first and action and not event(self.port, kind="action", action=action):
                return False
            if n < len(chunks) - 1 and self.cancel.wait(each):
                return True
        if after and not self.cancel.wait(each):        # 说完、气泡也收了，再做后面的事
            after()
        return True

    def _show(self, chunk, seconds, status=None, tones=None, sources=None, source=None):
        ok = True
        for key in self.shown:                          # 上一批（和单挂着的“思考中”）先收起
            ok = event(self.port, kind="bubble", session=key, text="") and ok
        self.shown = []
        keys = []
        for n in reversed(range(len(chunk))):           # 先发下面的：第一行最后发，才会在最上面
            self.seq += 1                               # 每批都用新的"会话"号：旧的退场、新的按发送的顺序叠好
            key = "%014x" % (BASE_KEY + self.seq)       # 像机器 ID，气泡角标才会显示 SOURCE
            fields = {"kind": "bubble", "session": key, "text": chunk[n], "ttlMs": int(seconds * 1000 + 1500)}
            tone = tones[n] if tones and n < len(tones) else status if n == 0 else None
            if tone:
                fields.update(kind="status", status=tone)
            fields["source"] = (sources[n] if sources and n < len(sources) and sources[n] else None) or source or SOURCE
            if event(self.port, **fields):
                keys.append(key)
            else:
                ok = False
        self.shown = keys
        return ok





def _express(port, action):
    """让小猫做一个表情。做"思考"之前先把它扶正：不然刚被红色气泡惹生气的小猫会皱着眉思考。"""
    if action == "think":
        event(port, kind="action", action="wake")
    return event(port, kind="action", action=action)




# ---------- macOS 用的"宠物"：说话/表情都走上面的本机接口 ----------
class _Hook:
    def __init__(self):
        self.slots = []

    def connect(self, fn):
        self.slots.append(fn)

    def emit(self, *args):
        for fn in list(self.slots):
            try:
                fn(*args)
            except Exception:  # noqa: BLE001
                pass


class MacPet:
    """和 kurocat.KuroCatPet 暴露同样的接口，给 stockd.py 用；猫本身的显示在 KuroCat.app 里。"""

    def __init__(self, port=PORT, log=print, view_w=420):
        self.port = int(port)
        self.log = log
        self.view_w = float(view_w)
        self.speaker = Speaker(self.port)
        self.speaker.log = log
        self.speaker.warn = lambda text: self.problem.emit(text)
        self.problem = _Hook()
        self.closed = _Hook()
        self.on = True
        self.faces = dict(FACES)
        self.bubbles = dict(BUBBLES)
        self.custom = ()
        self.mood = "state_calm"
        self._slept = False
        self._closed = False
        self.announce_sequence = 0

    def start(self):
        self.speaker.start()
        return True

    def _limit(self):
        return pill_limit(self.view_w)

    def say(self, lines, seconds=6):
        self.speaker.say(pills_by_line(lines, self._limit()), seconds, after=self._settle)

    def report(self, lines, seconds, market_first=False):
        self.speaker.say(pills_by_line(report_lines(lines, market_first), self._limit()), seconds,
                         action="curious", after=self._settle)

    def show_alerts(self, alerts, seconds):
        if not alerts:
            return
        rows = alert_rows(alerts, self.bubbles)[:-1]
        limit = self._limit()
        groups = pills_by_line([row[0] for row in rows], limit) + [risk_pills(limit)]
        flat = lambda at, last: [v for group, v in zip(groups, [row[at] for row in rows] + [last] * (len(groups) - len(rows))) for v in [v] + [""] * (len(group) - 1)]  # noqa: E731
        side = alert_face(alerts, self.custom)[0]
        self.speaker.say(groups, seconds, tones=flat(1, ""), sources=flat(2, SOURCE),
                         action=self.faces.get(side), after=self._settle)

    def thinking(self, text):
        return self.speaker.note(AI_SESSION, text, tone="thinking", source=AI_SOURCE)

    def forget_thinking(self):
        return self.speaker.forget(AI_SESSION)

    def _plain_say(self, lines, seconds, source):
        groups = pills_by_line(lines, self._limit())
        if lines and lines[-1] == narrative.RISK:
            groups = groups[:-1] + [risk_pills(self._limit())]
        self.speaker.say(groups, seconds, source=source, after=self._settle)

    def ai_say(self, lines, seconds):
        self._plain_say(lines, seconds, AI_SOURCE)

    def holdings_say(self, lines, seconds):
        self._plain_say(lines, seconds, HOLDINGS_SOURCE)

    def dismiss(self):
        self.speaker.clear()

    @property
    def napping(self):
        return self.on and self.mood == "state_down" and self.faces.get("state_down") == "sleep"

    def set_mood(self, mood):
        changed = mood != self.mood
        self.mood = mood
        self._look(changed)

    def set_faces(self, faces, play=True, custom=(), bubbles=None):
        self.custom = tuple(custom)
        self.faces = faces_from(faces, self.custom)
        if bubbles is not None:
            self.bubbles = dict(bubbles)
        self._look(play)

    def _settle(self):
        self._look(False)

    def _look(self, play):
        if not self.on or self.napping:
            action = "sleep"
        elif play:
            action = self.faces.get(self.mood) or ("wake" if self._slept else "")
        else:
            action = "wake" if self._slept else ""
        self._slept = action == "sleep"
        if action:
            _express(self.port, action)

    def preview(self, action):
        if not action:
            return
        threading.Thread(target=_express, args=(self.port, action), daemon=True).start()
        if action == "sleep":
            def wake_later():
                time.sleep(6)
                self._look(False)
            threading.Thread(target=wake_later, daemon=True).start()

    def set_monitoring(self, on):
        self.on = bool(on)
        self._slept = not self.on
        event(self.port, kind="action", action="wake" if self.on else "sleep")

    def quit(self):
        self._closed = True
        self.speaker.clear()
