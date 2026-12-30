import pandas as pd
import streamlit as st

import ui
from core import strategy
from core.data import clean_symbol, years_ago
from core.fmt import num, pct

ui.header("TradingView 策略", "把 TradingView 的 EMA Super 指標轉成 Python：EMA 9 與 21 交叉產生訊號，搭配 Supertrend 判斷趨勢。")
st.markdown("[原始指標](https://tw.tradingview.com/script/vEbaMVtL-EMA-Super/)")
with st.form("f"):
    c = st.columns(4)
    sym = c[0].text_input("股票代碼", "AAPL")
    years = c[1].selectbox("期間", [1, 2, 3, 5], index=1, format_func=lambda x: f"最近 {x} 年")
    name = c[2].selectbox("策略", list(strategy.STRATEGIES))
    cost = c[3].number_input("單邊交易成本 %", 0., 2., .1, .05)
    c = st.columns(5, vertical_alignment="bottom")
    fast, slow = c[0].number_input("快線", 2, 50, 9), c[1].number_input("慢線", 5, 200, 21)
    n, factor = c[2].number_input("ATR 天數", 3, 50, 10), c[3].number_input("Supertrend 倍數", 1., 10., 4., .5)
    filt = c[4].checkbox("只在上升趨勢買進", help="額外加入的條件，原策略沒有")
    go = st.form_submit_button("開始分析", type="primary")


def work():
    from core.http import ApiError
    if fast >= slow:
        raise ApiError("快線天數必須小於慢線")
    s = clean_symbol(sym)
    df = ui.data().prices(s, years_ago(years + 1.2))       # 多抓一年讓 EMA200 暖身
    r = strategy.STRATEGIES[name](df, fast, slow, n, factor, filt, 0)
    start = pd.Timestamp(years_ago(years))
    d = r["df"].loc[start:]
    if len(d) < 30:
        raise ApiError("這段期間的交易日太少")
    buy, sell = r["buy"].loc[start:], r["sell"].loc[start:]
    r |= dict(df=d, buy=buy, sell=sell, signals=r["signals"][r["signals"]["日期"] >= str(start.date())].reset_index(drop=True),
              backtest=strategy.simulate(d, buy, lambda i, p: "EMA 死叉" if sell.iloc[i] else None, cost / 100))
    return s, r


s, r = ui.stop_if_none(ui.run("tv", go, work), "設定後按「開始分析」。")
d, sig, b = r["df"], r["signals"], r["backtest"]
c = st.columns(5)
c[0].metric("最新訊號", sig["訊號"].iloc[-1] if len(sig) else "－", sig["日期"].iloc[-1] if len(sig) else None, delta_color="off", delta_arrow="off")
c[1].metric("目前趨勢", "上升" if d["方向"].iloc[-1] == 1 else "下降")
c[2].metric("訊號數", len(sig))
c[3].metric("策略報酬", pct(b["stats"]["total"], sign=True))
c[4].metric("一直持有", pct(b["hold_return"], sign=True))
t = st.tabs(["圖表", "交易訊號", "回測", "原始數據", "策略說明"])
with t[0]:
    ui.show(ui.candles(d, {k: d[k] for k in ("EMA9", "EMA21", "EMA50", "EMA200", "Supertrend")}, marks=[
        ("買進訊號", d.index[r["buy"]], d["close"][r["buy"]], ["買進訊號"] * int(r["buy"].sum())),
        ("賣出訊號", d.index[r["sell"]], d["close"][r["sell"]], ["賣出訊號"] * int(r["sell"].sum()))]))
with t[1]:
    ui.table(sig.iloc[::-1])
    ui.download_csv(sig, f"{s}_訊號")
with t[2]:
    ui.show(ui.trend({"策略": b["equity"] - 1, "一直持有": b["hold"] - 1}, "累計報酬", tickformat=".0%"))
    ui.table([{"買進日": str(x["buy"].date()), "賣出日": str(x["sell"].date()), "原因": x["reason"], "報酬": pct(x["net"], 2, True)} for x in b["trades"]])
    st.caption(f"勝率 {pct(b['stats']['win_rate'], 0)}，最大回撤 {pct(b['stats']['max_drawdown'])}，獲利因子 {num(b['stats']['profit_factor'])}。以收盤價成交計算。")
with t[3]:
    raw = d.round(2).reset_index()
    raw["date"] = raw["date"].dt.strftime("%Y-%m-%d")
    ui.table(raw.iloc[::-1])
    ui.download_csv(raw, f"{s}_指標")
with t[4]:
    st.markdown("""
- **買進**：快線由下往上穿越慢線。**賣出**：快線由上往下穿越慢線。
- **Supertrend**：用 ATR 畫出的趨勢線，原策略只當參考，不影響訊號。勾選「只在上升趨勢買進」才會納入。
- **適合**：趨勢明確的市場。**不適合**：盤整，會頻繁出現假訊號。
- **限制**：均線是落後指標，而且原策略沒有停損。
- **新增其他策略**：把 Pine Script 轉成同樣格式的函式，放進 `core/strategy.py`，再加到 `STRATEGIES`。
""")
