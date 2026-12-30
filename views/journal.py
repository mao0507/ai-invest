import io
from datetime import timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

import ui
from core import indicators as ind
from core import journal as jn
from core.data import is_tw
from core.fmt import num, pct, usd
from core.http import ApiError

ui.header("投資日誌", "檢討自己的決策。每筆交易都寫下理由、當時心情、停損點與預計持有時間。")
sample = (Path(__file__).parent.parent / "samples/journal.csv").read_text("utf-8")
up = st.file_uploader("上傳日誌 CSV", ["csv"], key="jn_up")
source = up.getvalue().decode("utf-8-sig", "replace") if up else sample
if not up:
    st.caption("下面是範例。可以直接修改、新增，再下載保存；或上傳自己的 CSV。")
try:
    raw = pd.read_csv(io.StringIO(source), dtype=str)
    raw = raw.reindex(columns=jn.COLUMNS) if set(jn.COLUMNS) <= set(raw.columns) else raw
except (pd.errors.ParserError, pd.errors.EmptyDataError):
    st.error("CSV 讀取失敗。理由裡若有半形逗號，整格要用雙引號包起來。")
    st.stop()
cfg = {"Date": st.column_config.TextColumn("Date", help="YYYY-MM-DD"), "Type": st.column_config.SelectboxColumn("Type", options=["Buy", "Sell"]),
       "Reason": st.column_config.TextColumn("Reason", width="large")}
edited = st.data_editor(raw, num_rows="dynamic", width="stretch", column_config=cfg, key=f"jn:{up.file_id if up else 'sample'}")
c = st.columns([1, 1, 3], vertical_alignment="center")
c[0].download_button("下載日誌 CSV", edited.to_csv(index=False).encode("utf-8-sig"), "trading_journal.csv", "text/csv")
go = c[1].button("分析日誌", type="primary")


def work():
    df, notes = jn.validate(edited)
    if df["Symbol"].map(is_tw).any():
        raise ApiError("日誌以美元計算，目前只支援美股")
    d, prices = ui.data(), {}
    for s in df["Symbol"].unique():
        try:
            prices[s] = d.quote(s)
        except ApiError as e:
            notes.append(f"{s} 沒有報價（{e}），持倉損益不計入")
    r = jn.fifo(df, prices)
    try:
        spy = jn.benchmark(d, df)
    except ApiError:
        spy = None
        notes.append("沒有取得 SPY 股價，無法和大盤比較")
    charts, background = {}, {}
    for s in df["Symbol"].unique():
        try:
            charts[s] = d.prices(s, (df.loc[df["Symbol"] == s, "Date"].min() - timedelta(days=150)).date())
            p = d.profile(s)
            background[s] = {k: p.get(k) for k in ("companyName", "sector", "beta")}
        except ApiError as e:
            notes.append(str(e))
    return dict(df=df, notes=notes, r=r, spy=spy, charts=charts, background=background)


out = ui.stop_if_none(ui.run("jn", go, work), "確認內容後，按「分析日誌」。")
df, r = out["df"], out["r"]
for n in out["notes"]:
    st.warning(n)
c = st.columns(6)
c[0].metric("累計買進", usd(r["invested"], 0))
c[1].metric("總報酬率", pct(r["total_return"], sign=True), help="（已實現 + 未實現）÷ 累計買進金額。反覆進出時會偏低")
c[2].metric("已實現損益", usd(r["realized"], 0))
c[3].metric("未實現損益", usd(r["unrealized"], 0))
c[4].metric("勝率", pct(r["win_rate"], 0), help="只計算已賣出的交易")
c[5].metric("平均持有", f"{r['days']:.0f} 天" if r["days"] is not None else "－", help="依股數加權")
if out["spy"] and r["total_return"] is not None:
    gap = r["total_return"] - out["spy"]["return"]
    st.info(f"同樣的錢在相同日期改買 SPY，報酬約 {pct(out['spy']['return'], sign=True)}。你的結果{'領先' if gap >= 0 else '落後'} {abs(gap) * 100:.1f} 個百分點（未計股利）。")
st.subheader("目前持倉", divider="gray")
if len(r["held"]):
    ui.table([{"代碼": x.symbol, "名稱": x.name, "股數": num(x.quantity, 0), "平均成本": usd(x.avg_cost), "現價": usd(x.price) if pd.notna(x.price) else "無報價",
               "市值": usd(x.value, 0) if pd.notna(x.value) else "－", "未實現損益": usd(x.pnl, 0) if pd.notna(x.pnl) else "－",
               "報酬率": pct(x.ret, sign=True) if pd.notna(x.ret) else "－"} for x in r["held"].itertuples()])
else:
    st.write("目前沒有持倉")
if len(r["sells"]):
    st.subheader("已實現交易", divider="gray")
    ui.table([{"日期": str(x.date.date()), "代碼": x.symbol, "股數": num(x.quantity, 0), "賣價": usd(x.price), "平均成本": usd(x.avg_cost),
               "損益": usd(x.pnl, 0), "報酬率": pct(x.ret, sign=True), "持有天數": f"{x.days:.0f}"} for x in r["sells"].itertuples()])
st.subheader("買賣點與理由", divider="gray")
syms = list(df["Symbol"].unique())
s = st.selectbox("股票", syms)
mine = df[df["Symbol"] == s]
if s in out["charts"]:
    px, marks = out["charts"][s], []
    for kind, name in (("Buy", "買進"), ("Sell", "賣出")):
        m = mine[mine["Type"] == kind]
        if len(m):
            marks.append((name, m["Date"], m["Price"], [f"{a:g} 股 @ {b:g}<br>{str(w)[:40]}" for a, b, w in zip(m["Quantity"], m["Price"], m["Reason"])]))
    ui.show(ui.candles(px, {f"MA{n}": ind.sma(px["close"], n) for n in (5, 20, 60)}, marks=marks, currency="USD"))
ui.table(mine.assign(Date=mine["Date"].dt.strftime("%Y-%m-%d"), Type=mine["Type"].map({"Buy": "買進", "Sell": "賣出"}))[["Date", "Type", "Price", "Quantity", "Reason"]]
         .rename(columns=dict(Date="日期", Type="動作", Price="價格", Quantity="數量", Reason="理由")))
context = {}
for x in mine.itertuples():
    if s in out["charts"]:
        px = out["charts"][s]["close"]
        past, later = px.loc[:x.Date], px.loc[x.Date:]
        if len(past) and len(later):
            win = past.tail(60)
            context[f"{x.Date:%Y-%m-%d} {x.Type}"] = {"成交價在前60日區間的位置": (x.Price - win.min()) / (win.max() - win.min()) if win.max() > win.min() else None,
                "之後20個交易日漲跌": later.iloc[min(20, len(later) - 1)] / later.iloc[0] - 1}
held = r["held"]
st.caption("AI 分析會送出這檔股票的交易與理由。請勿在理由中寫入帳號等個人資料。")
ui.ai_panel(f"jn:{s}", f"{s} 交易檢討", {"代碼": s, "公司": out["background"].get(s), "交易": mine[["Date", "Type", "Price", "Quantity", "Reason"]],
            "已實現": r["sells"][r["sells"]["symbol"] == s], "持倉": held[held["symbol"] == s], "進出場位置": context, "大盤對照": out["spy"]},
            ["交易執行（40%）：依進出場位置與後續漲跌，評估時機；注意不要只用結果論好壞", "決策品質（30%）：理由是否具體、前後是否一致，有沒有停損與持有計畫",
             "市場環境（20%）：與大盤和公司特性對照", "心理因素（10%）：從理由看出的情緒，引用原句，不要過度推論",
             "做得好的地方與 3 項具體改進；最後選 1 項寫成下次交易可以直接用的檢查句"], f"{s}_交易檢討")
