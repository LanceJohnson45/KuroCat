"""指标广场：每个指标 = 名称 + 一段同花顺公式源码。

内置的写在 BUILTIN 里，自己添加的存在 data/indicators.json。
信号来自公式里的 DRAWTEXT 文字，以及结果为真 / 假的输出线。
同花顺里大多数指标只画线、不自带信号；内置指标里的信号是按通行口径加的，阈值就写在公式里（「指标」页看得到）。
"""
import threading

import numpy as np

import formula_lang
from formula_lang import Bars, FormulaError
from formula_lang.funcs import truthy

# 「大盘资金进场」以前是内置的。2026-12-11 起放进“自己添加的”（能看、能改、能删）：store.first_run 拿它当种子，
# 给还没有这一条的指标库补上，只补一回。
DP_SEED = {"name": "大盘资金进场", "source": """V1:=(C*2+H+L)/4*10;
V2:=EMA(V1,13)-EMA(V1,34);
V3:=EMA(V2,5);
V4:=2*(V2-V3)*5.5;
主力撤: IF(V4<=0,V4,0),colorgreen;
主力进: IF(V4>=0,V4,0);
V5:=(HHV(INDEXH,8)-INDEXC)/(HHV(INDEXH,8)-LLV(INDEXL,8))*8;
V6:=EMA(3*V5-2*SMA(V5,18,1),5);
V7:=(INDEXC-LLV(INDEXL,8))/(HHV(INDEXH,8)-LLV(INDEXL,8))*10;
V8:=(INDEXC*2+INDEXH+INDEXL)/4;
V9:=EMA(V8,13)-EMA(V8,34);
VA:=EMA(V9,3);
VB:=(V9-VA)/2;
大盘资金进场: IF(VB>=0,VB,0),coloryellow;
大盘资金撤走: IF(VB<=0,VB,0),colorblue;
V11:=3*SMA((C-LLV(L,55))/(HHV(H,55)-LLV(L,55))*100,5,1)-2*SMA(SMA((C-LLV(L,55))/(HHV(H,55)-LLV(L,55))*100,5,1),3,1);
趋势线: EMA(V11,3);
V12:=(趋势线-REF(趋势线,1))/REF(趋势线,1)*100;
准备现金: STICKLINE(趋势线<=13,0,20,5,0),COLORCC9900;
AA:=(趋势线<=13) AND FILTER((趋势线<=13),15);
DRAWTEXT (AA,30,'准备现金'),COLORCC9900;
买入股票: STICKLINE(趋势线<=13 AND V12>13,0,50,5,0),COLOR0099FF;
BB:= (趋势线<=13 AND V12>13) AND FILTER((趋势线<=13 AND V12>13),10) ;
DRAWTEXT (BB,60,'买入股票'),COLOR0099FF;
见顶清仓: STICKLINE(趋势线>=90 AND V12,0,30,5,0),colorgray;
CC:=(趋势线>=90 AND V12) AND FILTER((趋势线>=90 AND V12),10);
DRAWTEXT (CC,40,'见顶清仓'),colorgray;""",
          "desc": "同花顺指标广场里那个。趋势线跌进低位区先提示准备现金，拐头时提示买入股票；高位回落时提示见顶清仓。"}

DP_SOURCE = DP_SEED["source"]      # 这段公式的老名字，测试里还在用

BASIC = ("换手率", "量比", "成交额")      # 基本数据指标：换手率、成交额的数来自实时报价和每天收盘的记账，量比从成交量算；只有日线有
BASIC_SET = frozenset(BASIC)
HSL_LIMIT, HSL_MIN, HSL_MAX = 15.0, 0.1, 100.0     # 换手率多高算「换手率过高」（%）：「提醒」页里可以改，改了由 monitor._library 填进公式


def hsl_limit(value=None):
    """换手率的门槛（%）：0.1 到 100 之间的数才算，没设过、存的不是数，用默认的 HSL_LIMIT。"""
    if isinstance(value, bool):
        return HSL_LIMIT
    try:
        number = float(value)
    except (TypeError, ValueError):
        return HSL_LIMIT
    return number if number == number and HSL_MIN <= number <= HSL_MAX else HSL_LIMIT


def plain_number(value):
    """门槛写进公式里的样子：15、2.5，不带多余的 0。"""
    return ("%.2f" % value).rstrip("0").rstrip(".")


def hsl_source(limit=None):
    """换手率指标的公式，门槛写在里面（和别的内置指标一样，阈值在公式里看得见）。"""
    return "换手率:HSL;\n换手率过高:HSL>%s,NODRAW;" % plain_number(hsl_limit(limit))


BUILTIN = [
    {"name": "量能",
     "source": ("五日均量:MA(VOL,5),NODRAW;\n"
                "倍量:VOL>=2*REF(MA(VOL,5),1),NODRAW;\n"
                "缩量:VOL<=0.5*REF(MA(VOL,5),1),NODRAW;\n"
                "放量上涨:VOL>=1.5*REF(MA(VOL,5),1) AND CLOSE>OPEN AND CLOSE>REF(CLOSE,1),NODRAW;"),
     "desc": "成交量和前一日的 5 日均量比：倍量（2 倍以上）、缩量（一半以下）、放量上涨。"},
    {"name": "均线",
     "source": ("MA5:MA(CLOSE,5);\nMA10:MA(CLOSE,10);\nMA20:MA(CLOSE,20);\nMA60:MA(CLOSE,60);\n"
                "金叉:CROSS(MA5,MA10),NODRAW;\n死叉:CROSS(MA10,MA5),NODRAW;\n"
                "站上20日线:CROSS(CLOSE,MA20),NODRAW;\n跌破20日线:CROSS(MA20,CLOSE),NODRAW;"),
     "desc": "5 / 10 / 20 / 60 日均线，金叉死叉，收盘价上穿或跌破 20 日线。"},
    {"name": "MACD",
     "source": ("DIF:EMA(CLOSE,12)-EMA(CLOSE,26);\nDEA:EMA(DIF,9);\nMACD:2*(DIF-DEA);\n"
                "金叉:CROSS(DIF,DEA),NODRAW;\n死叉:CROSS(DEA,DIF),NODRAW;\n零轴上金叉:CROSS(DIF,DEA) AND DIF>0,NODRAW;"),
     "desc": "经典 MACD（12、26、9）：金叉、死叉、零轴上方金叉。"},
    {"name": "KDJ",
     "source": ("RSV:=(CLOSE-LLV(LOW,9))/(HHV(HIGH,9)-LLV(LOW,9))*100;\nK:SMA(RSV,3,1);\nD:SMA(K,3,1);\nJ:3*K-2*D;\n"
                "金叉:CROSS(K,D),NODRAW;\n死叉:CROSS(D,K),NODRAW;\n超卖:J<0,NODRAW;\n超买:J>100,NODRAW;"),
     "desc": "9 日 KDJ：金叉、死叉、超买（J 大于 100）、超卖（J 小于 0）。"},
    {"name": "RSI",
     "source": ("LC:=REF(CLOSE,1);\n"
                "RSI6:SMA(MAX(CLOSE-LC,0),6,1)/SMA(ABS(CLOSE-LC),6,1)*100;\n"
                "RSI12:SMA(MAX(CLOSE-LC,0),12,1)/SMA(ABS(CLOSE-LC),12,1)*100;\n"
                "RSI24:SMA(MAX(CLOSE-LC,0),24,1)/SMA(ABS(CLOSE-LC),24,1)*100;\n"
                "超卖:RSI6<20,NODRAW;\n超买:RSI6>80,NODRAW;"),
     "desc": "6 / 12 / 24 日 RSI：超买、超卖。"},
    {"name": "BOLL",
     "source": ("MID:MA(CLOSE,20);\nUPPER:MID+2*STD(CLOSE,20);\nLOWER:MID-2*STD(CLOSE,20);\n"
                "突破上轨:CROSS(CLOSE,UPPER),NODRAW;\n跌破下轨:CROSS(LOWER,CLOSE),NODRAW;"),
     "desc": "20 日布林带：收盘价上穿上轨、跌破下轨。"},
    {"name": "涨跌幅",
     "source": ("涨幅:CLOSE/REF(CLOSE,1)*100-100;\n大涨:涨幅>=5,NODRAW;\n大跌:涨幅<=-5,NODRAW;\n"
                "三连阳:EVERY(CLOSE>OPEN AND CLOSE>REF(CLOSE,1),3),NODRAW;\n"
                "三连阴:EVERY(CLOSE<OPEN AND CLOSE<REF(CLOSE,1),3),NODRAW;"),
     "desc": "当日涨跌幅 5% 以上算大涨 / 大跌，另外有三连阳、三连阴。"},
    # ---------- 趋势类（参数是同花顺的默认值）----------
    {"name": "BBI",
     "source": ("BBI:(MA(CLOSE,3)+MA(CLOSE,6)+MA(CLOSE,12)+MA(CLOSE,24))/4;\n"
                "站上BBI:CROSS(CLOSE,BBI),NODRAW;\n跌破BBI:CROSS(BBI,CLOSE),NODRAW;"),
     "desc": "多空指标（3、6、12、24 日均线的平均）：收盘价上穿叫站上BBI，下穿叫跌破BBI。"},
    {"name": "EXPMA",
     "source": ("EXPMA12:EMA(CLOSE,12);\nEXPMA50:EMA(CLOSE,50);\n"
                "金叉:CROSS(EXPMA12,EXPMA50),NODRAW;\n死叉:CROSS(EXPMA50,EXPMA12),NODRAW;"),
     "desc": "指数均线（12、50）：快线上穿慢线是金叉，下穿是死叉。"},
    {"name": "DMA",
     "source": ("DDD:MA(CLOSE,10)-MA(CLOSE,50);\nAMA:MA(DDD,10);\n"
                "金叉:CROSS(DDD,AMA),NODRAW;\n死叉:CROSS(AMA,DDD),NODRAW;"),
     "desc": "平均线差（10、50、10）：10 日均线减 50 日均线（DDD）和它的 10 日均线（AMA）的金叉死叉。"},
    {"name": "TRIX",
     "source": ("TR1:=EMA(EMA(EMA(CLOSE,12),12),12);\n"
                "TRIX:(TR1-REF(TR1,1))/REF(TR1,1)*100;\nMATRIX:MA(TRIX,9);\n"
                "金叉:CROSS(TRIX,MATRIX),NODRAW;\n死叉:CROSS(MATRIX,TRIX),NODRAW;"),
     "desc": "三重指数平滑平均（12、9）：TRIX 上穿 MATRIX 是金叉。"},
    {"name": "DMI",
     "source": ("TR:=EXPMEMA(MAX(MAX(HIGH-LOW,ABS(HIGH-REF(CLOSE,1))),ABS(REF(CLOSE,1)-LOW)),14);\n"
                "HD:=HIGH-REF(HIGH,1);\nLD:=REF(LOW,1)-LOW;\n"
                "DMP:=EXPMEMA(IF(HD>0 AND HD>LD,HD,0),14);\nDMM:=EXPMEMA(IF(LD>0 AND LD>HD,LD,0),14);\n"
                "PDI:DMP*100/TR;\nMDI:DMM*100/TR;\n"
                "ADX:EXPMEMA(ABS(MDI-PDI)/(MDI+PDI)*100,6);\nADXR:EXPMEMA(ADX,6);\n"
                "金叉:CROSS(PDI,MDI),NODRAW;\n死叉:CROSS(MDI,PDI),NODRAW;"),
     "desc": "趋向指标（14、6）：PDI 多方力量、MDI 空方力量、ADX 和 ADXR 趋势强弱。PDI 上穿 MDI 是金叉。"},
    {"name": "MTM",
     "source": ("MTM:CLOSE-REF(CLOSE,6);\nMTMMA:MA(MTM,5);\n"
                "上穿零轴:CROSS(MTM,0),NODRAW;\n下穿零轴:CROSS(0,MTM),NODRAW;"),
     "desc": "动量指标（6、5）：收盘价减 6 天前的收盘价，上穿零轴、下穿零轴。"},
    # ---------- 反趋势类 ----------
    {"name": "WR",
     "source": ("WR:100*(HHV(HIGH,14)-CLOSE)/(HHV(HIGH,14)-LLV(LOW,14));\n"
                "超买:WR<20,NODRAW;\n超卖:WR>80,NODRAW;"),
     "desc": "威廉指标（14）：收盘价离 14 日最低价越近 WR 越高。低于 20 算超买、高于 80 算超卖，是通行口径。"},
    {"name": "BIAS",
     "source": ("BIAS1:(CLOSE-MA(CLOSE,6))/MA(CLOSE,6)*100;\n"
                "BIAS2:(CLOSE-MA(CLOSE,12))/MA(CLOSE,12)*100;\n"
                "BIAS3:(CLOSE-MA(CLOSE,24))/MA(CLOSE,24)*100;"),
     "desc": "乖离率（6、12、24）：收盘价比均线高出或低出百分之几。只看数值，没有信号。"},
    {"name": "CCI",
     "source": ("TYP:=(HIGH+LOW+CLOSE)/3;\nCCI:(TYP-MA(TYP,14))/(0.015*AVEDEV(TYP,14));\n"
                "进强势区:CROSS(CCI,100),NODRAW;\n进弱势区:CROSS(-100,CCI),NODRAW;"),
     "desc": "顺势指标（14）：上穿 +100 进强势区，下穿 -100 进弱势区，是通行口径。"},
    {"name": "ROC",
     "source": ("ROC:100*(CLOSE-REF(CLOSE,12))/REF(CLOSE,12);\nMAROC:MA(ROC,6);\n"
                "上穿零轴:CROSS(ROC,0),NODRAW;\n下穿零轴:CROSS(0,ROC),NODRAW;"),
     "desc": "变动速率（12、6）：收盘价比 12 天前涨跌了百分之几，上穿零轴、下穿零轴。"},
    # ---------- 能量类 ----------
    {"name": "PSY",
     "source": ("PSY:COUNT(CLOSE>REF(CLOSE,1),12)/12*100;\nPSYMA:MA(PSY,6);\n"
                "超买:PSY>75,NODRAW;\n超卖:PSY<25,NODRAW;"),
     "desc": "心理线（12、6）：12 天里上涨的天数占比。高于 75 算超买、低于 25 算超卖，是通行口径。"},
    {"name": "ARBR",
     "source": ("AR:SUM(HIGH-OPEN,26)/SUM(OPEN-LOW,26)*100;\n"
                "BR:SUM(MAX(0,HIGH-REF(CLOSE,1)),26)/SUM(MAX(0,REF(CLOSE,1)-LOW),26)*100;\n"
                "人气过旺:AR>180,NODRAW;\n人气不足:AR<60,NODRAW;"),
     "desc": "人气意愿指标（26）：AR 人气、BR 意愿。AR 高于 180 算人气过旺、低于 60 算人气不足，是通行口径。"},
    # ---------- 波动类 ----------
    {"name": "ATR",
     "source": ("MTR:=MAX(MAX(HIGH-LOW,ABS(HIGH-REF(CLOSE,1))),ABS(REF(CLOSE,1)-LOW));\nATR:MA(MTR,14);"),
     "desc": "真实波幅（14）：一天里价格波动的幅度，单位是元。只看数值，没有信号。"},
    # ---------- 基本数据：只有日线上有数。换手率、成交额来自实时报价和每天收盘的记账（HSL、AMOUNT），量比从成交量算（LB） ----------
    {"name": "换手率",
     "source": hsl_source(),
     "desc": "当天成交的股数占流通股本的百分比。高于门槛算换手率过高，门槛默认 15%，「提醒」页里可以改。"
             "记过账的日子用记账的数，其余的用当天成交量 ÷ 流通股本估。"},
    {"name": "量比",
     "source": "量比:LB;\n放量:LB>2.5,NODRAW;\n缩量:LB<0.5,NODRAW;",
     "desc": "今天每分钟的成交量是过去 5 日每分钟平均成交量的几倍（和同花顺的量比一个口径，盘中按已交易的时间折算）。"
             "高于 2.5 算放量、低于 0.5 算缩量。"},
    {"name": "成交额",
     "source": "成交额:AMOUNT/100000000;\n新高:AMOUNT>=HHV(AMOUNT,20) AND COUNT(AMOUNT>0,20)>=20,NODRAW;",
     "desc": "当天的成交金额，单位是亿。创 20 日新高时提醒；要攒够 20 天的记录才开始判。历史从装上这天起记。"},
]

_programs = {}       # (名称, 源码) → Program，编译一次反复用
DEFAULT_SHOWN = ("量能", "均线", "MACD", "KDJ", "RSI", "BOLL", "涨跌幅")     # 「指标」页没存过勾选时默认勾着的：原来那七个，后加的默认不勾


def shown_list(settings):
    """「指标」页勾着的指标：没存过（或者存的不是名单）就是默认勾着的那些。"""
    shown = settings.get("indicators")
    return shown if isinstance(shown, (list, tuple)) else DEFAULT_SHOWN


def alert_list(settings, library=None):
    """「提醒」页里勾了“一出信号就提醒”的指标。只算「指标」页也勾着的：那儿没勾的指标不用，也就不提醒
    （名单里留着它以前的勾选也不算数）。不在指标库里的（删掉的、还没装的）不要；library 不说就只看勾选。"""
    names = settings.get("alertIndicators")
    if not isinstance(names, list):
        return []
    shown = shown_list(settings)
    return [n for n in names if isinstance(n, str) and n in shown and (library is None or n in library)]


def after_shown_change(settings, was):
    """「指标」页的勾选原来是 was、现在存在 settings["indicators"] 里：整理「提醒」页的勾选——
    刚取消勾选的指标、刚勾上的指标（默认不提醒）都从名单里拿掉，两边一直勾着的才留着。"""
    picked = settings.get("alertIndicators")
    if isinstance(picked, list):
        kept = set(shown_list(settings)) & set(was)
        settings["alertIndicators"] = [n for n in picked if isinstance(n, str) and n in kept]


def builtin_names():
    return [ind["name"] for ind in BUILTIN]


def compile_source(name, source):
    key = (name, source)
    if key not in _programs:
        _programs[key] = formula_lang.compile(source)
    return _programs[key]


def static_signals(name, source):
    return compile_source(name, source).signal_names()


SMOKE_BARS = 12                    # 空跑公式用的假 K 线的根数


def check_source(name, source, library):
    """这段公式能不能用：先编译（查语法），再拿几根编的 K 线空跑一遍。
    没实现的函数、不认识的变量、引用了别的指标里没有的输出，要到运行时才报错，光编译查不出来。
    有问题抛 FormulaError；空跑时别的异常不算数（那是假 K 线太短的缘故，不是公式的问题）。"""
    program = compile_source(name, source)
    ones = np.ones(SMOKE_BARS)
    bars = Bars(["2000-01-%02d" % (i + 1) for i in range(SMOKE_BARS)], ones, ones, ones, ones, ones)
    with np.errstate(all="ignore"):
        try:
            program.run(bars, Evaluator(library, bars).resolve)
        except FormulaError:
            raise
        except Exception:  # noqa: BLE001
            pass


def signal_dates(ev, ind_name, count=5, text=None):
    """一个指标的每个信号最近几次出现在哪天：["金叉：2026-11-03  2026-11-20", ...]。面板和网页的"试算"共用。
    text 是日期怎么写：周线、月线上说“12-07当周”“2026-11”（periods.note_date），默认原样。"""
    res = ev.result(ind_name)
    lines = []
    for name, hit in res.signals.items():
        idx = [i for i in np.flatnonzero(hit)[-count:]]
        lines.append("%s：%s" % (name, "  ".join((text or str)(ev.bars.date[i]) for i in idx) or "从没出现过"))
    return lines or ["这个指标里没有信号（没有 DRAWTEXT，也没有结果为真假的输出线）"]


def outputs_at(ev, ind_name, i=-1):
    """一个指标每条输出线在第 i 根 K 线上的值（默认最新那根）：[(名称, 值)]，只留算得出数的。"""
    outputs = ev.result(ind_name).outputs
    return [(out, float(outputs[out][i])) for out in outputs if np.isfinite(outputs[out][i])]


def latest_outputs(ev, ind_name):
    """一个指标每条输出线在最新一根 K 线上的值：[(名称, 值)]，只留算得出数的。"""
    return outputs_at(ev, ind_name)


class Evaluator:
    """给一只标的把指标算出来；指标之间用 "指标名.信号名" 互相引用时也在这里取值。"""

    def __init__(self, library, bars):
        self.library, self.bars, self.cache, self.busy = library, bars, {}, []
        self.lock = threading.RLock()      # 后台监控和面板 / 菜单里的试算会同时用它：一次只让一个算完

    def result(self, name):
        with self.lock:                    # busy 是用来查循环引用的，两个线程各放一半会误报成"循环引用"
            if name not in self.library:
                raise FormulaError("指标广场里没有「%s」" % name)
            if name not in self.cache:
                if name in self.busy:
                    raise FormulaError("指标之间循环引用：%s" % " → ".join(self.busy + [name]))
                self.busy.append(name)
                try:
                    ind = self.library[name]
                    self.cache[name] = compile_source(name, ind["source"]).run(self.bars, self.resolve)
                finally:
                    self.busy.pop()
            return self.cache[name]

    def resolve(self, indicator, output):
        value = self.result(indicator).get(output)
        if value is None:
            known = "、".join(self.cache[indicator].signals) or "没有任何输出"
            raise FormulaError("指标「%s」里没有「%s」这个输出，它有：%s" % (indicator, output, known))
        return value

    def values(self, program):
        """跑一段只有表达式的公式（规则），返回它逐根 K 线的数值。"""
        value = program.run(self.bars, self.resolve).value
        if not isinstance(value, np.ndarray):
            raise FormulaError("规则里没有可计算的表达式")
        return value

    def evaluate(self, program):
        """同上，但返回"成立 / 不成立"的 bool 数组。"""
        return truthy(self.values(program))
