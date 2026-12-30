"""技術指標。天數不足時一律回傳空值，不用不完整的資料硬算。"""
import numpy as np
import pandas as pd


def sma(s, n):
    return s.rolling(n).mean()


def _smooth(s, n, **ewm):
    """以前 n 天的簡單平均當起點，再做指數平滑（與 TradingView 相同）。"""
    s = s.astype(float)
    out = pd.Series(np.nan, index=s.index)
    first = s.first_valid_index()
    if first is None or len(s.loc[first:]) < n:
        return out
    v = s.loc[first:].copy()
    start = v.iloc[:n].mean()
    v.iloc[:n - 1] = np.nan
    v.iloc[n - 1] = start
    out.loc[first:] = v.ewm(adjust=False, **ewm).mean()
    return out


def ema(s, n):
    return _smooth(s, n, span=n)


def rma(s, n):
    """Wilder 平滑，RSI 與 ATR 使用。"""
    return _smooth(s, n, alpha=1 / n)


def rsi(close, n=14, method="wilder"):
    """method='wilder' 與看盤軟體一致；'sma' 是簡單平均。"""
    d = close.diff()
    avg = rma if method == "wilder" else sma
    up, down = avg(d.clip(lower=0), n), avg(-d.clip(upper=0), n)
    out = 100 - 100 / (1 + up / down.replace(0, np.nan))
    out = out.mask((down == 0) & (up > 0), 100.0)   # 完全沒跌：100，不是 50
    return out.mask((down == 0) & (up == 0), 50.0)


def bollinger(close, n=20, k=2):
    mid, sd = sma(close, n), close.rolling(n).std(ddof=0)
    return mid - k * sd, mid, mid + k * sd


def macd(close, fast=12, slow=26, signal=9):
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def ad_line(df):
    """累積派發線（Accumulation/Distribution）。"""
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    mfm = ((df["close"] - df["low"]) - (df["high"] - df["close"])) / rng
    return (mfm.fillna(0) * df["volume"]).cumsum()


def atr(df, n=14):
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return rma(tr, n)


def supertrend(df, n=10, factor=4.0):
    """回傳 (線, 方向)。方向 1 = 上升，-1 = 下降。"""
    a = atr(df, n).to_numpy()
    mid = ((df["high"] + df["low"]) / 2).to_numpy()
    c = df["close"].to_numpy()
    line, direction = np.full(len(df), np.nan), np.full(len(df), np.nan)
    up = lo = trend = None
    for i in range(len(df)):
        if np.isnan(a[i]):
            continue
        bu, bl = mid[i] + factor * a[i], mid[i] - factor * a[i]
        if up is None:
            up, lo, trend = bu, bl, -1
        else:
            up = bu if bu < up or c[i - 1] > up else up
            lo = bl if bl > lo or c[i - 1] < lo else lo
            trend = (-1 if c[i] < lo else 1) if trend == 1 else (1 if c[i] > up else -1)
        line[i], direction[i] = (lo if trend == 1 else up), trend
    return pd.Series(line, df.index), pd.Series(direction, df.index)


def annual_volatility(close):
    r = close.pct_change().dropna()
    return float(r.std() * np.sqrt(252)) if len(r) >= 20 else None


def max_drawdown(close):
    return float((close / close.cummax() - 1).min())
