import pandas as pd
import streamlit as st

import ui
from core import strategy
from core.data import clean_symbol, years_ago
from core.fmt import num, pct

ui.header("策略回測", "均線交叉且放量時買進；死叉、RSI 過熱轉跌、停損或停利時賣出。上線前先驗證。")
with st.form("f"):
    c = st.columns(4)
    sym = c[0].text_input("股票代碼", "AAPL")
    years = c[1].selectbox("期間", [1, 2, 3, 5], index=1, format_func=lambda x: f"最近 {x} 年")
    method = c[2].selectbox("RSI 算法", ["wilder", "sma"], format_func={"wilder": "Wilder（看盤軟體）", "sma": "簡單平均"}.get)
    cost = c[3].number_input("單邊交易成本 %", 0., 2., .1, .05, help="手續費加滑價。台股賣出另有證交稅，可設高一點")
    c = st.columns(6)
    fast, slow = c[0].number_input("短均線", 2, 60, 5), c[1].number_input("長均線", 5, 250, 20)
    vol_n, hot = c[2].number_input("均量天數", 2, 60, 10), c[3].number_input("RSI 過熱", 50, 95, 70)
    stop, take = c[4].number_input("停損 %", 1., 50., 5.), c[5].number_input("停利 %", 1., 200., 10.)
    go = st.form_submit_button("開始回測", type="primary")


def work():
    s = clean_symbol(sym)
    df = ui.data().prices(s, years_ago(years))
    return s, df, strategy.backtest_ma(df, fast, slow, vol_n, stop / 100, take / 100, hot, method, cost / 100)


s, df, r = ui.stop_if_none(ui.run("bt", go, work), "設定策略後，按「開始回測」。")
k = r["stats"]
c = st.columns(6)
c[0].metric("策略報酬", pct(k["total"], sign=True))
c[1].metric("一直持有", pct(r["hold_return"], sign=True))
c[2].metric("交易次數", k["trades"])
c[3].metric("勝率", pct(k["win_rate"], 0))
c[4].metric("最大回撤", pct(k["max_drawdown"]))
c[5].metric("獲利因子", num(k["profit_factor"]), help="總獲利 ÷ 總虧損，大於 1 才有賺")
if k["trades"] < 30:
    st.warning(f"只有 {k['trades']} 筆交易，樣本太少，不足以判斷策略好壞。可以拉長期間或多測幾檔。")
ui.show(ui.trend({"策略": r["equity"] - 1, "一直持有": r["hold"] - 1}, "累計報酬", tickformat=".0%"))
t = r["trades"]
ui.show(ui.candles(df, r["lines"], marks=[
    ("買進", [x["buy"] for x in t], [x["buy_price"] for x in t], [f"買進 {x['buy_price']:,.2f}" for x in t]),
    ("賣出", [x["sell"] for x in t], [x["sell_price"] for x in t], [f"{x['reason']} {x['net']:+.2%}" for x in t])]))
total, rows = 1., []
for x in t:
    total *= 1 + x["net"]
    rows.append({"買進日": str(x["buy"].date()), "買價": num(x["buy_price"]), "賣出日": str(x["sell"].date()), "賣價": num(x["sell_price"]),
                 "原因": x["reason"], "持有天數": x["days"], "報酬": pct(x["net"], 2, True), "累計": pct(total - 1, 2, True)})
if rows:
    ui.table(rows)
    ui.download_csv(pd.DataFrame(rows), f"{s}_回測")
st.caption("假設訊號當天能以收盤價成交，這比實際情況樂觀。停損與停利也以收盤價判斷，實際虧損可能超過設定值。")
ui.ai_panel("bt", f"{s} 回測檢討", {"代碼": s, "設定": dict(短均線=fast, 長均線=slow, 停損=stop, 停利=take, 成本=cost, RSI算法=method),
            "績效": k, "一直持有": r["hold_return"], "交易": rows},
            ["策略是否優於一直持有，差距來自哪裡", "檢查交易明細：獲利集中在少數幾筆嗎，哪種出場原因最常虧損", "樣本數與期間是否足夠，有沒有過度配適的風險",
             "提出 2 至 3 個值得再驗證的假設，不要宣稱改了就會賺"], f"{s}_回測")
