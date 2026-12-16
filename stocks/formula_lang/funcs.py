"""通达信 / 同花顺公式里的函数，按通达信的语义实现。

入参是等长的 numpy 数组（常数会被铺成整条序列），返回也是数组。无效值一律用 NaN。
"""
import contextlib
import warnings

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .lexer import FormulaError

NAN = float("nan")


@contextlib.contextmanager
def quiet():
    """窗口里全是无效值时，nanmax / nanmin 这些会打一条 RuntimeWarning，这里把它静音。"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        yield


def arr(ctx, x):
    """常数 → 整条序列；数组原样返回。"""
    if isinstance(x, np.ndarray):
        return x
    if isinstance(x, str):
        raise FormulaError("字符串 %r 不能参与数值计算" % x)
    return np.full(ctx.n, float(x))


def truthy(x):
    """公式的"成立"：非 0，且不是无效值。"""
    with np.errstate(invalid="ignore"):
        return (x != 0) & ~np.isnan(x)


def period(v, what="周期"):
    """N、M 这类参数：通常是常数；写成序列时取最后一根的值。"""
    return int(round(scalar(v, what)))


def scalar(v, what="数值"):
    """参数取成一个数；写成序列时用最后一根的值。"""
    if isinstance(v, np.ndarray):
        v = v[~np.isnan(v)]
        if not len(v):
            raise FormulaError("%s是空值" % what)
        v = v[-1]
    if isinstance(v, str):
        raise FormulaError("%s不能是字符串" % what)
    return float(v)


def windows(x, n, fill=NAN):
    """第 i 行是"第 i 根 K 线和它之前 n-1 根"，开头不足的补 fill。"""
    return sliding_window_view(np.concatenate([np.full(n - 1, fill), x]), n)


def full_window(x, n, fn):
    """窗口里 n 个值都有效才算，否则结果无效。"""
    w = windows(x, n)
    with quiet():                                 # 开头全是无效值的窗口，求均值方差会告警
        out = fn(w)
    out[np.isnan(w).any(axis=1)] = NAN
    return out


def smooth(x, alpha):
    """y = alpha*x + (1-alpha)*y'。首个有效值作为起点；x 无效时沿用上一根的值。"""
    xs = x.tolist()
    al = alpha.tolist() if isinstance(alpha, np.ndarray) else None
    out, last = [], None
    for i, v in enumerate(xs):
        if v == v:
            if last is None:
                last = v
            else:
                a = al[i] if al is not None else alpha
                last = a * v + (1.0 - a) * last
        out.append(NAN if last is None else last)
    return np.array(out)


def divide(a, b):
    """除法：除数为 0 时结果无效，不报错。"""
    with np.errstate(all="ignore"):
        out = np.full(len(a), NAN)
        np.divide(a, b, out=out, where=b != 0)
    return out


# ---------- 均线类 ----------

def f_ma(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 1:
        raise FormulaError("MA 的周期要大于 0")
    if n == 1:
        return x.copy()
    return full_window(x, n, lambda w: w.mean(axis=1))


def f_ema(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 1:
        raise FormulaError("EMA 的周期要大于 0")
    return smooth(x, 2.0 / (n + 1))


def f_sma(ctx, x, n, m):
    x, n, m = arr(ctx, x), period(n), period(m, "权重")
    if n < 1:
        raise FormulaError("SMA 的周期要大于 0")
    return smooth(x, float(m) / n)


def f_expmema(ctx, x, n):
    """EXPMEMA（通达信的“指数平滑移动平均”）：和 EMA 一样按 2/(N+1) 平滑，只是起点不是第一个有效值，
    而是头 N 个有效值的简单平均；凑够 N 个之前是无效值。DMI 的 TR、DMP、DMM 用的就是它。"""
    x, n = arr(ctx, x), period(n)
    if n < 1:
        raise FormulaError("EXPMEMA 的周期要大于 0")
    out = np.full(ctx.n, NAN)
    where = np.flatnonzero(~np.isnan(x))
    if n == 1:
        return x.copy()
    if len(where) < n:
        return out
    start, alpha = int(where[n - 1]), 2.0 / (n + 1)
    last = float(np.mean(x[where[:n]]))
    out[start] = last
    for i in range(start + 1, ctx.n):
        v = x[i]
        if v == v:
            last = alpha * v + (1.0 - alpha) * last
        out[i] = last                              # 无效值沿用上一根
    return out


def f_wma(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 1:
        raise FormulaError("WMA 的周期要大于 0")
    if n == 1:
        return x.copy()
    weight = np.arange(1, n + 1, dtype=float)
    return full_window(x, n, lambda w: (w * weight).sum(axis=1) / weight.sum())


def f_dma(ctx, x, a):
    return smooth(arr(ctx, x), np.nan_to_num(arr(ctx, a), nan=0.0))


# ---------- 引用类 ----------

def f_hhv(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n <= 0:                                    # N=0：从第一根有效值开始
        with quiet():
            return np.fmax.accumulate(x)
    if n == 1:
        return x.copy()
    with quiet():
        return np.nanmax(windows(x, n), axis=1)


def f_llv(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n <= 0:
        with quiet():
            return np.fmin.accumulate(x)
    if n == 1:
        return x.copy()
    with quiet():
        return np.nanmin(windows(x, n), axis=1)


def _extreme_bars(ctx, x, n, high):
    """当前值在最近 n 根里的最高 / 最低点距今几根。"""
    x, n = arr(ctx, x), period(n)
    idx = np.arange(len(x))
    if n <= 0:
        with quiet():
            run = np.fmax.accumulate(x) if high else np.fmin.accumulate(x)
        last = np.maximum.accumulate(np.where(x == run, idx, -1))
        return np.where((last >= 0) & ~np.isnan(x), idx - last, NAN)
    w = windows(x, n)
    filled = np.where(np.isnan(w), -np.inf if high else np.inf, w)
    pos = np.argmax(filled, axis=1) if high else np.argmin(filled, axis=1)
    out = (n - 1 - pos).astype(float)
    out[np.isnan(w).all(axis=1)] = NAN
    return out


def f_hhvbars(ctx, x, n):
    return _extreme_bars(ctx, x, n, True)


def f_llvbars(ctx, x, n):
    return _extreme_bars(ctx, x, n, False)


def f_ref(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n <= 0:
        return x.copy()
    if n >= len(x):
        return np.full(len(x), NAN)
    return np.concatenate([np.full(n, NAN), x[:-n]])


def f_sum(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n <= 0:
        return np.nancumsum(x)
    if n == 1:
        return x.copy()
    with np.errstate(all="ignore"):
        return np.nansum(windows(x, n), axis=1)


def f_sumbars(ctx, x, a):
    """往前数几根，累计 X 才第一次达到 A。"""
    x, a = arr(ctx, x), scalar(a, "数值")
    xs, out = x.tolist(), []
    for i in range(len(xs)):
        total, j = 0.0, i
        while j >= 0 and total < a:
            v = xs[j]
            total += v if v == v else 0.0
            j -= 1
        out.append(float(i - j) if total >= a else 0.0)
    return np.array(out)


def f_const(ctx, x):
    x = arr(ctx, x)
    valid = x[~np.isnan(x)]
    return np.full(len(x), valid[-1] if len(valid) else NAN)


def f_valuewhen(ctx, c, v):
    t, v = truthy(arr(ctx, c)), arr(ctx, v)
    last = np.maximum.accumulate(np.where(t, np.arange(len(t)), -1))
    return np.where(last >= 0, v[np.maximum(last, 0)], NAN)


# ---------- 统计类 ----------

def f_count(ctx, x, n):
    t, n = truthy(arr(ctx, x)).astype(float), period(n)
    if n <= 0:
        return np.cumsum(t)
    if n == 1:
        return t
    return windows(t, n, 0.0).sum(axis=1)          # 开头不足 n 根时数已有的


def f_every(ctx, x, n):
    t, n = truthy(arr(ctx, x)), period(n)
    if n <= 0:
        return np.minimum.accumulate(t).astype(float)
    if n == 1:
        return t.astype(float)
    out = windows(t, n, False).all(axis=1).astype(float)
    out[:n - 1] = 0.0                              # 不满 n 根不算连续 n 根成立
    return out


def f_exist(ctx, x, n):
    t, n = truthy(arr(ctx, x)).astype(float), period(n)
    if n <= 0:
        return np.maximum.accumulate(t)
    if n == 1:
        return t
    return windows(t, n, 0.0).max(axis=1)


def f_barslast(ctx, x):
    t = truthy(arr(ctx, x))
    idx = np.arange(len(t))
    last = np.maximum.accumulate(np.where(t, idx, -1))
    return np.where(last >= 0, idx - last, NAN)


def f_barssince(ctx, x):
    t = truthy(arr(ctx, x))
    idx = np.arange(len(t))
    first = np.flatnonzero(t)
    return np.where(idx >= first[0], idx - first[0], NAN) if len(first) else np.full(len(t), NAN)


def f_barscount(ctx, x):
    return np.cumsum(~np.isnan(arr(ctx, x))).astype(float)


def f_filter(ctx, x, n):
    """FILTER(X,N)：X 成立之后的 N 根内再成立一律不算，也不会顺延。"""
    t, n = truthy(arr(ctx, x)), period(n)
    out, last = np.zeros(len(t), bool), -n - 1
    for i in np.flatnonzero(t):
        if i - last > n:
            out[i] = True
            last = i
    return out.astype(float)


def f_backset(ctx, x, n):
    """BACKSET(X,N)：X 成立时，把它和之前 N-1 根都设成成立。"""
    t, n = truthy(arr(ctx, x)), period(n)
    out = np.zeros(len(t), bool)
    for i in np.flatnonzero(t):
        out[max(0, i - n + 1):i + 1] = True
    return out.astype(float)


def f_cross(ctx, a, b):
    a, b = arr(ctx, a), arr(ctx, b)
    out = np.zeros(len(a), bool)
    if len(a) > 1:
        out[1:] = (a[1:] > b[1:]) & (a[:-1] <= b[:-1])
    return out.astype(float)


def f_longcross(ctx, a, b, n):
    a, b = arr(ctx, a), arr(ctx, b)
    below = np.where(f_ref(ctx, a, 1) < f_ref(ctx, b, 1), 1.0, 0.0)   # NaN 比较为 False → 0
    return (truthy(f_every(ctx, below, period(n))) & (a > b)).astype(float)


def f_between(ctx, a, b, c):
    a, b, c = arr(ctx, a), arr(ctx, b), arr(ctx, c)
    return ((a >= np.minimum(b, c)) & (a <= np.maximum(b, c))).astype(float)


def f_range(ctx, a, b, c):
    a, b, c = arr(ctx, a), arr(ctx, b), arr(ctx, c)
    return ((a > b) & (b > c)).astype(float)


def f_upnday(ctx, x, n):
    x = arr(ctx, x)
    return f_every(ctx, (x > f_ref(ctx, x, 1)).astype(float), period(n))


def f_downnday(ctx, x, n):
    x = arr(ctx, x)
    return f_every(ctx, (x < f_ref(ctx, x, 1)).astype(float), period(n))


def f_nday(ctx, a, b, n):
    a, b = arr(ctx, a), arr(ctx, b)
    return f_every(ctx, (a > b).astype(float), period(n))


def f_isup(ctx):
    return (ctx.data("close") > ctx.data("open")).astype(float)


def f_isdown(ctx):
    return (ctx.data("close") < ctx.data("open")).astype(float)


def f_isequal(ctx):
    return (ctx.data("close") == ctx.data("open")).astype(float)


def f_islastbar(ctx):
    out = np.zeros(ctx.n)
    out[-1] = 1.0
    return out


def f_std(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 2:
        raise FormulaError("STD 的周期要大于 1")
    return full_window(x, n, lambda w: w.std(axis=1, ddof=1))


def f_stdp(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 2:
        raise FormulaError("STDP 的周期要大于 1")
    return full_window(x, n, lambda w: w.std(axis=1))


def f_var(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 2:
        raise FormulaError("VAR 的周期要大于 1")
    return full_window(x, n, lambda w: w.var(axis=1, ddof=1))


def f_varp(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 2:
        raise FormulaError("VARP 的周期要大于 1")
    return full_window(x, n, lambda w: w.var(axis=1))


def f_avedev(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 1:
        raise FormulaError("AVEDEV 的周期要大于 0")
    return full_window(x, n, lambda w: np.abs(w - w.mean(axis=1, keepdims=True)).mean(axis=1))


def f_devsq(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 1:
        raise FormulaError("DEVSQ 的周期要大于 0")
    return full_window(x, n, lambda w: ((w - w.mean(axis=1, keepdims=True)) ** 2).sum(axis=1))


def _slope(w):
    n = w.shape[1]
    centered = np.arange(n, dtype=float) - (n - 1) / 2.0
    return ((w - w.mean(axis=1, keepdims=True)) * centered).sum(axis=1) / (centered ** 2).sum()


def f_slope(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 2:
        raise FormulaError("SLOPE 的周期要大于 1")
    return full_window(x, n, _slope)


def f_forcast(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    if n < 2:
        raise FormulaError("FORCAST 的周期要大于 1")
    return full_window(x, n, lambda w: w.mean(axis=1) + _slope(w) * (n - 1) / 2.0)


def f_correl(ctx, x, y, n):
    x, y, n = arr(ctx, x), arr(ctx, y), period(n)
    if n < 2:
        raise FormulaError("CORREL 的周期要大于 1")
    wx, wy = windows(x, n), windows(y, n)
    dx, dy = wx - wx.mean(axis=1, keepdims=True), wy - wy.mean(axis=1, keepdims=True)
    out = divide((dx * dy).sum(axis=1), np.sqrt((dx ** 2).sum(axis=1) * (dy ** 2).sum(axis=1)))
    out[np.isnan(wx).any(axis=1) | np.isnan(wy).any(axis=1)] = NAN
    return out


def f_covar(ctx, x, y, n):
    x, y, n = arr(ctx, x), arr(ctx, y), period(n)
    if n < 1:
        raise FormulaError("COVAR 的周期要大于 0")
    wx, wy = windows(x, n), windows(y, n)
    out = ((wx - wx.mean(axis=1, keepdims=True)) * (wy - wy.mean(axis=1, keepdims=True))).mean(axis=1)
    out[np.isnan(wx).any(axis=1) | np.isnan(wy).any(axis=1)] = NAN
    return out


def f_rsi(ctx, x, n):
    x, n = arr(ctx, x), period(n)
    change = x - f_ref(ctx, x, 1)
    gain = f_sma(ctx, np.maximum(change, 0.0), n, 1)
    loss = f_sma(ctx, np.abs(change), n, 1)
    return divide(gain, loss) * 100.0


# ---------- 算术类 ----------

def f_abs(ctx, x):
    return np.abs(arr(ctx, x))


def f_max(ctx, a, b):
    with np.errstate(invalid="ignore"):
        return np.maximum(arr(ctx, a), arr(ctx, b))


def f_min(ctx, a, b):
    with np.errstate(invalid="ignore"):
        return np.minimum(arr(ctx, a), arr(ctx, b))


def f_sqrt(ctx, x):
    with np.errstate(all="ignore"):
        return np.sqrt(arr(ctx, x))


def f_pow(ctx, a, b):
    with np.errstate(all="ignore"):
        return np.power(arr(ctx, a), arr(ctx, b))


def f_exp(ctx, x):
    return np.exp(arr(ctx, x))


def f_ln(ctx, x):
    with np.errstate(all="ignore"):
        return np.log(arr(ctx, x))


def f_log(ctx, x):
    with np.errstate(all="ignore"):
        return np.log10(arr(ctx, x))


def f_sign(ctx, x):
    return np.sign(arr(ctx, x))


def f_mod(ctx, a, b):
    a, b = arr(ctx, a), arr(ctx, b)
    out = divide(a, b)
    with np.errstate(all="ignore"):
        return np.where(b != 0, a - np.floor(out) * b, NAN)


def f_int(ctx, x):
    return np.trunc(arr(ctx, x))


def f_round(ctx, x):
    x = arr(ctx, x)
    return np.sign(x) * np.floor(np.abs(x) + 0.5)


def f_ceiling(ctx, x):
    return np.ceil(arr(ctx, x))


def f_floor(ctx, x):
    return np.floor(arr(ctx, x))


def f_fracpart(ctx, x):
    x = arr(ctx, x)
    return x - np.trunc(x)


def f_reverse(ctx, x):
    return -arr(ctx, x)


def f_if(ctx, c, a, b):
    if isinstance(a, str) or isinstance(b, str):
        raise FormulaError("IF 的两个结果不能是字符串")
    return np.where(truthy(arr(ctx, c)), arr(ctx, a), arr(ctx, b))


def f_ifn(ctx, c, a, b):
    return f_if(ctx, ~truthy(arr(ctx, c)).astype(float), a, b)


def f_barpos(ctx):
    return np.arange(1, ctx.n + 1, dtype=float)


def f_currbarscount(ctx):
    return np.arange(ctx.n, 0, -1, dtype=float)


FUNCS = {
    "MA": f_ma, "EMA": f_ema, "EXPMA": f_ema, "SMA": f_sma, "EXPMEMA": f_expmema, "WMA": f_wma, "DMA": f_dma,
    "HHV": f_hhv, "LLV": f_llv, "HHVBARS": f_hhvbars, "LLVBARS": f_llvbars, "REF": f_ref,
    "SUM": f_sum, "SUMBARS": f_sumbars, "CONST": f_const, "VALUEWHEN": f_valuewhen,
    "COUNT": f_count, "EVERY": f_every, "EXIST": f_exist, "BARSLAST": f_barslast,
    "BARSSINCE": f_barssince, "BARSCOUNT": f_barscount, "FILTER": f_filter, "BACKSET": f_backset,
    "CROSS": f_cross, "LONGCROSS": f_longcross, "BETWEEN": f_between, "RANGE": f_range,
    "UPNDAY": f_upnday, "DOWNNDAY": f_downnday, "NDAY": f_nday, "ISUP": f_isup,
    "ISDOWN": f_isdown, "ISEQUAL": f_isequal, "ISLASTBAR": f_islastbar,
    "STD": f_std, "STDP": f_stdp, "VAR": f_var, "VARP": f_varp, "AVEDEV": f_avedev,
    "DEVSQ": f_devsq, "SLOPE": f_slope, "FORCAST": f_forcast, "CORREL": f_correl,
    "COVAR": f_covar, "RSI": f_rsi,
    "ABS": f_abs, "MAX": f_max, "MIN": f_min, "SQRT": f_sqrt, "POW": f_pow, "EXP": f_exp,
    "LN": f_ln, "LOG": f_log, "SIGN": f_sign, "SGN": f_sign, "MOD": f_mod, "INT": f_int,
    "INTPART": f_int, "ROUND": f_round, "CEILING": f_ceiling, "FLOOR": f_floor,
    "FRACPART": f_fracpart, "REVERSE": f_reverse, "IF": f_if, "IFF": f_if, "IFN": f_ifn,
    "BARPOS": f_barpos, "CURRBARSCOUNT": f_currbarscount,
}

# 结果只可能是"成立 / 不成立"的函数，用来判断一条输出线是不是信号
BOOL_FUNCS = {"CROSS", "LONGCROSS", "EVERY", "EXIST", "ISUP", "ISDOWN", "ISEQUAL", "UPNDAY",
              "DOWNNDAY", "NDAY", "BETWEEN", "RANGE", "ISLASTBAR", "FILTER", "BACKSET"}
