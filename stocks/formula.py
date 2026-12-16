"""「大盘资金进场」指标的手工移植版，按通达信 / 同花顺的函数语义实现。

现在指标广场里的「大盘资金进场」由公式解释器直接跑原公式（见 indicators.py），
这个文件保留下来当对照：tests/test_formula_lang.py 会逐根比较两者的结果。

原公式见同目录的《大盘资金进场-公式.txt》。三个文字信号（准备现金 / 买入股票 /
见顶清仓）只用到了 K 线自身的高、低、收盘价，所以这里不需要成交量和大盘数据。
"""

SIGNALS = ("准备现金", "买入股票", "见顶清仓")


def sma(x, n, m):
    """SMA(X,N,M)：Y=(M*X+(N-M)*Y')/N，首根取 X 本身。"""
    out, y = [], 0.0
    for i, v in enumerate(x):
        y = v if i == 0 else (m * v + (n - m) * y) / n
        out.append(y)
    return out


def ema(x, n):
    """EMA(X,N)：Y=(2*X+(N-1)*Y')/(N+1)，首根取 X 本身。"""
    out, y = [], 0.0
    for i, v in enumerate(x):
        y = v if i == 0 else (2 * v + (n - 1) * y) / (n + 1)
        out.append(y)
    return out


def hhv(x, n):
    """HHV(X,N)：N 根内的最高值，开头不足 N 根时用已有的全部。"""
    return [max(x[max(0, i - n + 1):i + 1]) for i in range(len(x))]


def llv(x, n):
    """LLV(X,N)：N 根内的最低值，开头不足 N 根时用已有的全部。"""
    return [min(x[max(0, i - n + 1):i + 1]) for i in range(len(x))]


def filt(cond, n):
    """FILTER(X,N)：X 成立之后的 N 根内再成立一律不算，也不会顺延。

    例如连续 20 根都成立、N=15：第 1 根算，第 2~16 根被忽略，第 17 根重新算。
    """
    out = [False] * len(cond)
    last = -n - 1
    for i, c in enumerate(cond):
        if c and i - last > n:
            out[i] = True
            last = i
    return out


def compute(high, low, close):
    """传入 K 线的高 / 低 / 收，返回 趋势线、V12 和三个信号（各自在哪根 K 线上成立）。

    V12 第一根没有前值，记为 None。
    """
    hi, lo = hhv(high, 55), llv(low, 55)
    k = [(c - l) * 100.0 / (h - l) if h > l else 0.0 for h, l, c in zip(hi, lo, close)]
    k1 = sma(k, 5, 1)
    k2 = sma(k1, 3, 1)       # 原公式是 SMA(SMA(…,5,1),3,1)，第二层的周期是 3
    trend = ema([3 * a - 2 * b for a, b in zip(k1, k2)], 3)      # 趋势线

    v12 = []
    for i, t in enumerate(trend):
        p = trend[i - 1] if i else None
        if p is None:
            v12.append(None)
        elif p == 0:                     # 前一根正好为 0：涨了记正无穷，否则记 0
            v12.append(float("inf") if t > 0 else 0.0)
        else:
            v12.append((t - p) * 100.0 / p)

    low_zone = [t <= 13 for t in trend]
    buy_zone = [lz and v is not None and v > 13 for lz, v in zip(low_zone, v12)]
    top_zone = [t >= 90 and v is not None and v != 0 for t, v in zip(trend, v12)]
    return {
        "trend": trend,
        "v12": v12,
        "准备现金": filt(low_zone, 15),
        "买入股票": filt(buy_zone, 10),
        "见顶清仓": filt(top_zone, 10),
    }


if __name__ == "__main__":
    assert sma([1, 2, 3], 5, 1) == [1, 1.2, (3 + 4 * 1.2) / 5]
    assert ema([1, 2, 3], 3) == [1, 1.5, 2.25]
    assert hhv([1, 3, 2], 2) == [1, 3, 3] and llv([3, 1, 2], 2) == [3, 1, 1]
    assert filt([1, 1, 1, 0, 1], 2) == [True, False, False, False, True]
    assert filt([0, 1, 0, 1, 1], 1) == [False, True, False, True, False]
    print("formula self-test OK")
