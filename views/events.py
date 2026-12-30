from datetime import date, timedelta

import pandas as pd
import streamlit as st

import ui
from core import events as ev
from core import portfolio as pf
from core.data import is_tw
from core.fmt import pct
from core.http import ApiError

ui.header("事件提醒", "找出和你的持股有關的財報與經濟事件。只在開啟頁面時查詢，不會自動通知。")
with st.form("f"):
    c = st.columns(2)
    text = c[0].text_area("持股（代碼, 股數）", "AAPL,100\nMSFT,50\nTSLA,30\nJPM,200\nJNJ,150", height=150)
    with c[1]:
        a, b = st.columns(2)
        start = a.date_input("起始日", date.today())
        end = b.date_input("結束日", date.today() + timedelta(days=90))
        eco = st.checkbox("加入經濟行事曆（需要 FMP 付費方案）", value=st.session_state["demo"])
        level = st.selectbox("影響程度", ["High", "Medium", "Low"], 1, format_func={"High": "只看高", "Medium": "中以上", "Low": "全部"}.get)
        countries = st.multiselect("國家", list(ev.COUNTRIES), ["US"], format_func=ev.COUNTRIES.get)
    go = st.form_submit_button("查詢事件", type="primary")


def work():
    if start > end:
        raise ApiError("起始日不能晚於結束日")
    d, h, rows, bad = ui.data(), pf.read_holdings(text), [], []
    for x in h.itertuples():
        try:
            if is_tw(x.symbol):
                raise ApiError("財報日曆只支援美股")
            p = d.profile(x.symbol)
            rows.append(dict(symbol=x.symbol, name=p.get("companyName", x.symbol), sector=pf.sector_key(p.get("sector")),
                             country=p.get("country") or "", value=float(p.get("price") or 0) * x.quantity))
        except ApiError as e:
            bad.append(f"{x.symbol}：{e}")
    df = pd.DataFrame(rows)
    if df.empty or df["value"].sum() <= 0:
        raise ApiError("沒有可用的持股資料\n\n" + "\n\n".join(bad))
    total = df["value"].sum()
    sectors, home = ((df.groupby(k)["value"].sum() / total).sort_values(ascending=False).to_dict() for k in ("sector", "country"))
    found = ev.match_earnings(d.earnings_calendar(), set(df["symbol"]), start, end)
    if eco:
        try:
            cal, last = [], start
            while last <= end:                               # 分段查詢，避免超過單次可查的天數
                stop = min(last + timedelta(days=85), end)
                cal.append(d.economic_calendar(last, stop))
                last = stop + timedelta(days=1)
            levels = ["High", "Medium", "Low"][:["High", "Medium", "Low"].index(level) + 1]
            found += ev.match_economic(pd.concat(cal), sectors, home, countries, levels)
        except ApiError as e:
            bad.append(f"經濟行事曆：{e}")
    return dict(holdings=df, total=total, sectors=sectors, home=home, events=ev.arrange(found), bad=bad)


r = ui.stop_if_none(ui.run("ev", go, work), "輸入持股後，按「查詢事件」。")
for b in r["bad"]:
    st.warning(b)
e = r["events"]
if e.empty:
    st.info("這段期間沒有找到相關事件。Alpha Vantage 只提供未來 3 個月的財報日期。")
    st.stop()
busy = ev.busy_weeks(e)
c = st.columns(4)
c[0].metric("相關事件", len(e))
c[1].metric("3 天內", int((e["priority"] == "緊急").sum()))
c[2].metric("7 天內", int(e["priority"].isin(["緊急", "本週"]).sum()))
c[3].metric("事件密集的週數", len(busy))
for w in busy:
    st.warning(f"{w['start']} 至 {w['end']} 有 {w['count']} 個高影響事件：{'、'.join(w['names'])}")
val = lambda x: "－" if x is None or pd.isna(x) else x
view = pd.DataFrame([{"急迫度": x.priority, "日期": str(x.date), "倒數": f"{x.days} 天", "類型": x.type, "事件": x.name,
                      "影響": ev.IMPACT_NAME[x.impact], "關聯度": pct(x.relevance, 0),
                      "影響對象": x.affects if isinstance(x.affects, str) else "、".join(pf.sector_name(k) for k in x.affects) or ev.COUNTRIES.get(x.country, x.country),
                      "前值": str(val(x.previous)), "預期": str(val(x.estimate)), "實際": str(val(x.actual)),
                      "備註": "預期與前值差超過 20%" if x.surprise else ""} for x in e.itertuples()])
ui.table(view)
ui.download_csv(view, "事件清單")
c = st.columns(2)
c[0].markdown("**產業分布**")
with c[0]:
    ui.table([{"產業": pf.sector_name(k), "比例": pct(v, 0)} for k, v in r["sectors"].items()])
c[1].markdown("**國家分布**")
with c[1]:
    ui.table([{"國家": ev.COUNTRIES.get(k, k or "未知"), "比例": pct(v, 0)} for k, v in r["home"].items()])
ui.ai_panel("ev", "投資組合事件分析", {"今天": date.today(), "產業比例": {pf.sector_name(k): v for k, v in r["sectors"].items()},
            "事件": view.head(30), "密集週": busy},
            ["先列出 7 天內要注意的事件與原因", "預期與前值差距大的事件可能代表什麼", "密集週的事件可能如何互相影響",
             "經濟事件可能怎麼傳導到這個組合的產業", "寫 3 至 5 則提醒，每則包含日期、要看的數字、需要先準備什麼"], "事件分析")
