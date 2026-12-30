"""超跌反彈、均線回測與 EMA Super。"""
import numpy as np
import pandas as pd

from . import indicators as ind
from .http import ApiError


# ---------- 超跌反彈四條件 ----------
def _swing_lows(close, k=3):
    """前後 k 天內最低的收盤價。最後 k 天還沒走完，不算。"""
    v = close.to_numpy()
    return [i for i in range(k, len(v) - k) if v[i] == v[i - k:i + k + 1].min()]


def find_w_bottom(df, window=60, tolerance=.10, gap=5, rebound=.03):
    """在最近 window 天找 W 底，回傳 (低點一, 頸線, 低點二) 的位置；找不到回傳 None。"""
    close = df["close"].to_numpy()
    lows = [i for i in _swing_lows(df["close"]) if i >= len(df) - window]
    best = None
    for a in lows:
        for b in lows:
            if b - a < gap or abs(close[b] / close[a] - 1) > tolerance:
                continue
            neck = a + 1 + int(np.argmax(close[a + 1:b]))
            low = min(close[a], close[b])
            if close[neck] < max(close[a], close[b]) * (1 + rebound) or close[a:b + 1].min() < low:
                continue
            key = (-low, b)                       # 優先選最低的一組，其次選最近的
            if best is None or key > best[0]:
                best = (key, (a, neck, b))
    return best[1] if best else None


def oversold(df) -> dict:
    """布林通道、RSI、W 底、AD 線四條件，每項列出細項結果。"""
    if len(df) < 40:
        raise ApiError("資料不足 40 個交易日，無法判斷")
    d = df.copy()
    d["lower"], d["mid"], d["upper"] = ind.bollinger(d["close"])
    d["rsi"], d["ad"] = ind.rsi(d["close"]), ind.ad_line(d)
    d["vol20"] = d["volume"].rolling(20, min_periods=5).mean()
    w = find_w_bottom(d)
    day = lambda i: d.index[i].strftime("%Y-%m-%d")
    last, recent = d.iloc[-1], d.tail(60)
    if w:
        a, neck, b = w
        near = lambda i: d.iloc[max(0, i - 3):i + 4]
        A, B, N = d.iloc[a], d.iloc[b], d.iloc[neck]
        after = d.iloc[b + 1:]
        broke = after[after["close"] > N["close"]]
        bo = broke.index[0] if len(broke) else None
        vol_ok = bo is not None and bool((after.loc[bo:, "volume"] > after.loc[bo:, "vol20"]).head(5).any())
        touch = near(a)
        boll = [("低點一附近觸及或跌破下軌", bool((touch["low"] <= touch["lower"]).any()),
                 f"{day(a)} 收盤與下軌差 {A['close'] / A['lower'] - 1:+.1%}" if pd.notna(A["lower"]) else "下軌尚未算滿"),
                ("目前站回下軌之上", bool(last["close"] > last["lower"]), f"{last['close'] / last['lower'] - 1:+.1%}")]
        r1, r2 = near(a)["rsi"].min(), near(b)["rsi"].min()
        rs = [("低點期間 RSI 曾低於 30", bool(min(r1, r2) < 30), f"最低 {min(r1, r2):.1f}"),
              ("低點二的 RSI 較高（背離）", bool(r2 > r1), f"{r1:.1f} → {r2:.1f}"),
              ("RSI 已回升", bool(last["rsi"] > min(r1, r2)), f"目前 {last['rsi']:.1f}")]
        wb = [("兩個低點相差 10% 以內", True, f"{day(a)} {A['close']:,.2f}；{day(b)} {B['close']:,.2f}"),
              ("低點二量縮", bool(B["volume"] < A["volume"]), f"為低點一的 {B['volume'] / A['volume']:.0%}"),
              ("收盤突破頸線", bo is not None,
               f"頸線 {N['close']:,.2f}（{day(neck)}）" + (f"，{bo:%Y-%m-%d} 突破" if bo is not None else "")),
              ("突破後 5 天內曾放量", vol_ok, "以 20 日均量為準")]
        ad = [("低點二的 AD 線未創新低", bool(B["ad"] > A["ad"]), "比低點一" + ("高" if B["ad"] > A["ad"] else "低")),
              ("近 10 日 AD 線上升", bool(last["ad"] > d["ad"].iloc[-11]), "")]
    else:
        boll = [("近 60 日曾觸及下軌", bool((recent["low"] <= recent["lower"]).any()), ""),
                ("目前站回下軌之上", bool(last["close"] > last["lower"]), "")]
        rs = [("近 60 日 RSI 曾低於 30", bool(recent["rsi"].min() < 30), f"最低 {recent['rsi'].min():.1f}")]
        wb = [("近 60 日有完整的 W 底", False, "沒有找到符合的兩個低點")]
        ad = [("需要先有 W 底才能比較", False, "")]
    out = []
    for name, checks in (("布林通道", boll), ("RSI", rs), ("W 底型態", wb), ("AD 線", ad)):
        n = sum(c[1] for c in checks)
        out.append(dict(name=name, checks=checks, passed=n == len(checks),
                        status="符合" if n == len(checks) else "部分符合" if n else "不符合"))
    return {"conditions": out, "count": sum(c["passed"] for c in out), "all": all(c["passed"] for c in out),
            "w": w, "df": d}


# ---------- 回測 ----------
def performance(trades, equity) -> dict:
    r = pd.Series([t["net"] for t in trades], dtype=float)
    win, loss = r[r > 0].sum(), -r[r <= 0].sum()
    return {"trades": len(r), "win_rate": float((r > 0).mean()) if len(r) else None,
            "total": float(equity.iloc[-1] - 1), "avg": float(r.mean()) if len(r) else None,
            "profit_factor": float(win / loss) if loss > 0 else None,
            "max_drawdown": ind.max_drawdown(equity)}


def simulate(df, entry, exit_reason, cost=0.0) -> dict:
    """訊號當天以收盤價成交。entry 為布林序列；exit_reason(i, 進場價) 回傳出場原因或 None。

    cost 是單邊成本比例。期末仍持有的部位以最後收盤價計入，另外標示。"""
    close, dates = df["close"].to_numpy(), df.index
    trades, equity, cash, pos = [], np.ones(len(df)), 1.0, None

    def close_trade(i, why):
        gross = close[i] / pos["price"] - 1
        net = (1 + gross) * (1 - cost) ** 2 - 1
        trades.append(dict(buy=dates[pos["i"]], buy_price=pos["price"], sell=dates[i], sell_price=close[i],
                           reason=why, net=net, days=(dates[i] - dates[pos["i"]]).days))
        return cash * (1 + net)

    for i in range(len(df)):
        if pos:
            why = exit_reason(i, pos["price"])
            if why:
                cash, pos = close_trade(i, why), None
        elif bool(entry.iloc[i]) and i < len(df) - 1:
            pos = {"i": i, "price": close[i]}
        equity[i] = cash * (close[i] / pos["price"] * (1 - cost) if pos else 1)
    if pos:
        equity[-1] = close_trade(len(df) - 1, "期末仍持有（以收盤價計）")
    eq = pd.Series(equity, dates)
    return {"trades": trades, "equity": eq, "hold": df["close"] / close[0],
            "stats": performance(trades, eq), "hold_return": float(close[-1] / close[0] - 1)}


def backtest_ma(df, fast=5, slow=20, vol_n=10, stop=.05, take=.10, rsi_exit=70, rsi_method="wilder", cost=0.0):
    """均線黃金交叉且放量買進；死叉、RSI 過熱轉跌、停損或停利時賣出。"""
    if fast >= slow:
        raise ApiError("短天期均線必須小於長天期均線")
    if len(df) < slow + 5:
        raise ApiError(f"資料太短，至少要 {slow + 5} 個交易日")
    c = df["close"]
    f, s, v = ind.sma(c, fast), ind.sma(c, slow), df["volume"].rolling(vol_n).mean()
    up = (f > s) & (f.shift() <= s.shift())
    down = (f < s) & (f.shift() >= s.shift())
    r = ind.rsi(c, 14, rsi_method)

    def exit_reason(i, price):
        g = c.iloc[i] / price - 1
        if g <= -stop:
            return f"停損 −{stop:.0%}"
        if g >= take:
            return f"停利 +{take:.0%}"
        if down.iloc[i]:
            return "均線死叉"
        if r.iloc[i] > rsi_exit and c.iloc[i] < c.iloc[i - 1]:
            return f"RSI 高於 {rsi_exit} 且轉跌"

    out = simulate(df, up & (df["volume"] > v), exit_reason, cost)
    out["lines"] = {f"MA{fast}": f, f"MA{slow}": s}
    return out


# ---------- TradingView：EMA Super ----------
def ema_super(df, fast=9, slow=21, atr_n=10, factor=4.0, trend_filter=False, cost=0.0) -> dict:
    d = df.copy()
    for n in (9, 21, 50, 100, 200):
        d[f"EMA{n}"] = ind.ema(d["close"], n)
    for n in (20, 50, 200):
        d[f"DMA{n}"] = ind.sma(d["close"], n)
    f, s = ind.ema(d["close"], fast), ind.ema(d["close"], slow)
    d["訊號均線"] = ind.sma(d["close"], 10)
    d["Supertrend"], d["方向"] = ind.supertrend(d, atr_n, factor)
    buy = (f > s) & (f.shift() <= s.shift())
    sell = (f < s) & (f.shift() >= s.shift())
    if trend_filter:
        buy &= d["方向"] == 1
    sig = d[buy | sell]
    table = pd.DataFrame({"日期": sig.index.strftime("%Y-%m-%d"), "訊號": np.where(buy[sig.index], "買進", "賣出"),
                          "收盤": sig["close"].round(2), f"EMA{fast}": f[sig.index].round(2),
                          f"EMA{slow}": s[sig.index].round(2), "Supertrend": sig["Supertrend"].round(2),
                          "趨勢": np.where(sig["方向"] == 1, "上升", "下降")}).reset_index(drop=True)
    bt = simulate(d, buy, lambda i, p: "EMA 死叉" if sell.iloc[i] else None, cost)
    return {"df": d, "signals": table, "buy": buy, "sell": sell, "backtest": bt}


STRATEGIES = {"EMA Super": ema_super}   # 要新增 TradingView 策略，寫好函式後加在這裡
