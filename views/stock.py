from datetime import date, timedelta

import pandas as pd
import streamlit as st

import ui
from core import indicators as ind
from core.data import clean_symbol, is_tw
from core.fmt import num, pct

ui.header("股價與技術指標", "K 線、均線、RSI、MACD 與布林通道。輸入 AAPL 等美股代碼，或 2330 等台股代碼。")

with st.form("f"):
    c = st.columns([2, 2, 2, 2])
    sym = c[0].text_input("股票代碼", "AAPL")
    start = c[1].date_input("起始日", date.today() - timedelta(days=180))
    end = c[2].date_input("結束日", date.today())
    method = c[3].selectbox("RSI 算法", ["wilder", "sma"], format_func={"wilder": "Wilder（看盤軟體）", "sma": "簡單平均"}.get)
    c = st.columns(3)
    period = c[0].slider("RSI 天數", 5, 30, 14)
    mas = c[1].multiselect("均線", [5, 10, 20, 60, 120, 200], [5, 20, 60])
    extra = c[2].multiselect("其他指標", ["布林通道", "MACD", "AD 線"], [])
    go = st.form_submit_button("開始分析", type="primary")


def work():
    from core.http import ApiError
    if start >= end:
        raise ApiError("起始日必須早於結束日")
    s = clean_symbol(sym)
    # 多抓一段暖身資料，指標在畫面第一天就是完整的
    df = ui.data().prices(s, start - timedelta(days=int(max([*mas, 60]) * 1.6) + 40), end)
    if df.loc[str(start):].empty:
        raise ApiError("這段期間沒有交易資料")
    lines = {f"MA{n}": ind.sma(df["close"], n) for n in sorted(mas)}
    if "布林通道" in extra:
        lo, _, up = ind.bollinger(df["close"])
        lines |= {"布林上軌": up, "布林下軌": lo}
    r = ind.rsi(df["close"], period, method)
    lower = [(f"RSI({period})", {"RSI": r}, [30, 70])]
    if "MACD" in extra:
        m, sig, _ = ind.macd(df["close"])
        lower.append(("MACD", {"MACD": m, "訊號線": sig}, [0]))
    if "AD 線" in extra:
        lower.append(("AD 線", {"AD": ind.ad_line(df)}, []))
    cut = lambda x: x.loc[str(start):]
    return dict(symbol=s, df=cut(df), lines={k: cut(v) for k, v in lines.items()},
                lower=[(t, {k: cut(v) for k, v in d.items()}, ref) for t, d, ref in lower], rsi=cut(r), period=period)


r = ui.stop_if_none(ui.run("stock", go, work), "設定好條件後，按「開始分析」。")
df, cur = r["df"], "TWD" if is_tw(r["symbol"]) else "USD"
first, last, rs = df["close"].iloc[0], df["close"].iloc[-1], r["rsi"].iloc[-1]
state = "－" if pd.isna(rs) else "超買" if rs >= 70 else "超賣" if rs <= 30 else "正常區間"
c = st.columns(5)
c[0].metric(f"{r['symbol']} 收盤", num(last), help=str(df.index[-1].date()))
c[1].metric("期間漲跌", pct(last / first - 1, sign=True))
c[2].metric(f"RSI({r['period']})", num(rs, 1), state, delta_color="off", delta_arrow="off")
c[3].metric("年化波動率", pct(ind.annual_volatility(df["close"])))
c[4].metric("最大回撤", pct(ind.max_drawdown(df["close"])))
ui.show(ui.candles(df, r["lines"], r["lower"], currency=cur))
empty = [k for k, v in r["lines"].items() if v.isna().any()]
if empty:
    st.caption(f"{'、'.join(empty)} 的部分日期歷史資料不足，因此留空。")

full = df.assign(**r["lines"], RSI=r["rsi"]).round(2).reset_index()
full["date"] = full["date"].dt.strftime("%Y-%m-%d")
full = full.rename(columns=dict(date="日期", open="開盤", high="最高", low="最低", close="收盤", volume="成交量"))
with st.expander("歷史數據"):
    ui.table(full.iloc[::-1])
    ui.download_csv(full, f"{r['symbol']}_股價")

ui.ai_panel("stock", f"{r['symbol']} 技術分析", {
    "代碼": r["symbol"], "期間": [df.index[0], df.index[-1]], "期間漲跌": last / first - 1, "RSI": rs, "RSI狀態": state,
    "期間最高": df["high"].max(), "期間最低": df["low"].min(), "近60日資料": full.tail(60)},
    ["趨勢：方向、強度，以及均線排列代表什麼", "RSI 與動能：目前位置，是否與股價背離", "量價關係與近期重要轉折",
     "歷史上的支撐與壓力區，並說明依據哪幾天", "短期（1 至 2 週）與中期（1 至 3 個月）各要觀察什麼", "技術面的主要風險與分析限制"],
    f"{r['symbol']}_技術分析")
