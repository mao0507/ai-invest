import streamlit as st

import ui
from core import strategy
from core.data import clean_symbol, years_ago
from core.fmt import num
from core.http import ApiError

ui.header("超跌反彈", "布林通道、RSI、W 底、AD 線四個條件由程式逐項計算，再交給 AI 解讀。")
with st.form("f"):
    c = st.columns([3, 1], vertical_alignment="bottom")
    text = c[0].text_input("股票代碼（可用逗號分隔，一次最多 10 檔）", "2330, AAPL, KO")
    go = c[1].form_submit_button("檢查條件", type="primary", width="stretch")


def work():
    syms = list(dict.fromkeys(clean_symbol(x) for x in text.replace("，", ",").split(",") if x.strip()))
    if not 1 <= len(syms) <= 10:
        raise ApiError("請輸入 1 至 10 檔")
    good, bad = {}, []
    for s in syms:
        try:
            good[s] = strategy.oversold(ui.data().prices(s, years_ago(.6)))
        except ApiError as e:
            bad.append(f"{s}：{e}")
    if not good:
        raise ApiError("\n\n".join(bad))
    return good, bad


good, bad = ui.stop_if_none(ui.run("over", go, work), "輸入代碼後，按「檢查條件」。")
for b in bad:
    st.warning(b)
ui.table([{"代碼": s, "結論": "四項都符合" if r["all"] else f"條件不符（{r['count']} / 4）",
           **{c["name"]: c["status"] for c in r["conditions"]}, "收盤": num(r["df"]["close"].iloc[-1])}
          for s, r in sorted(good.items(), key=lambda x: -x[1]["count"])])
s = st.selectbox("查看細節", list(good))
r = good[s]
rows = [{"條件": c["name"], "檢查項目": n, "結果": "✓" if ok else "✗", "數值": x} for c in r["conditions"] for n, ok, x in c["checks"]]
ui.table(rows)
d = r["df"].tail(90)
fig = ui.candles(d, {"布林下軌": d["lower"], "20 日均線": d["mid"], "布林上軌": d["upper"]},
                 [("RSI(14)", {"RSI": d["rsi"]}, [30, 70]), ("AD 線", {"AD": d["ad"]}, [])])
if r["w"]:
    for i, t in zip(r["w"], ("低點一", "頸線", "低點二")):
        day = r["df"].index[i]
        if day >= d.index[0]:
            fig.add_annotation(x=day, y=r["df"]["close"].iloc[i], text=t, showarrow=True, ay=-35 if t == "頸線" else 35, row=1, col=1)
ui.show(fig)
st.caption("四個條件要在同一段時間互相印證，只符合一項不足以判斷。低點需要後面 3 天的資料才能確認。")
ui.ai_panel(f"over:{s}", f"{s} 超跌反彈檢查", {"代碼": s, "四項都符合": r["all"], "檢查結果": rows,
            "近60日": d.tail(60)[["close", "volume", "lower", "rsi", "ad"]].reset_index()},
            ["先說明是否四項都符合；以程式結果為準，不要改判", "逐項說明條件與關鍵數值", "四個條件的發生時間是否合理、能否互相印證",
             "目前處於型態的哪個階段，還缺什麼訊號", "什麼情況代表這個型態失敗"], f"{s}_超跌反彈")
