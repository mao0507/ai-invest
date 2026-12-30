import pandas as pd
import streamlit as st

import ui
from core import insider as ins
from core.data import clean_symbol, is_tw
from core.fmt import num, usd
from core.http import ApiError

ui.header("內部人交易", "查詢公司高層與董事的買賣。買進比賣出更有參考價值，因為賣出的原因很多。")
with st.form("f"):
    c = st.columns([2, 2, 1], vertical_alignment="bottom")
    sym = c[0].text_input("美股代碼", "AAPL")
    cik = c[1].text_input("內部人代碼 CIK（選填）", help="從下方表格複製，可以查這個人在所有公司的交易")
    go = c[2].form_submit_button("查詢", type="primary", width="stretch")


def work():
    s, d = clean_symbol(sym), ui.data()
    if is_tw(s):
        raise ApiError("這裡使用美國 SEC 申報資料，不支援台股")
    k = cik.strip()
    if k and not k.isdigit():
        raise ApiError("CIK 只能是數字")
    company = ins.parse(d.insider(symbol=s))
    person = ins.parse(d.insider(cik=k)) if k else None
    if company.empty and (person is None or person.empty):
        raise ApiError(f"找不到 {s} 的內部人交易")
    return s, k, company, person


s, k, company, person = ui.stop_if_none(ui.run("ins", go, work), "輸入代碼後，按「查詢」。")


def view(df, name):
    m = ins.summary(df)
    c = st.columns(4)
    c[0].metric("公開市場買進", f"{m['buys']} 筆", usd(m["buy_amount"], 0), delta_color="off", delta_arrow="off")
    c[1].metric("公開市場賣出", f"{m['sells']} 筆", usd(m["sell_amount"], 0), delta_color="off", delta_arrow="off")
    c[2].metric("疑似薪酬變現", f"{m['planned']} 筆", help="前後 2 天內，同一人也有行權（M）與抵稅（F），通常是薪酬計畫的正常流程")
    c[3].metric("內部人／公司", f"{m['people']}／{m['companies']}")
    if m["buyers"] >= 2:
        st.info(f"有 {m['buyers']} 位內部人在公開市場買進。多人同時買進比單人買進更值得查證。")
    only = st.multiselect("只看類型", sorted(df["code"].unique()), format_func=lambda x: f"{x} {ins.CODES.get(x, ('未標示',))[0]}", key=f"only:{name}")
    d = df[df["code"].isin(only)] if only else df
    t = pd.DataFrame({"日期": d["date"].dt.strftime("%Y-%m-%d"), "代碼": d["symbol"], "姓名": d["name"], "CIK": d["cik"], "職位": d["role"],
                      "類型": d["code"] + " " + d["kind"], "股數": d["quantity"].map(lambda x: num(x, 0)), "價格": d["price"].map(usd),
                      "金額": d["amount"].map(lambda x: usd(x, 0)), "交易後持股": d["owned"].map(lambda x: num(x, 0)),
                      "備註": d["planned"].map({True: "疑似薪酬變現", False: ""}), "SEC": d["url"]})
    ui.table(t, column_config={"SEC": st.column_config.LinkColumn("SEC Form 4", display_text="查看")})
    ui.download_csv(t, name)


tabs = st.tabs(["公司交易", "內部人交易", "交易類型說明"])
with tabs[0]:
    if company.empty:
        st.info("沒有資料")
    else:
        view(company, f"{s}_內部人")
with tabs[1]:
    if person is None:
        st.info("從「公司交易」複製 CIK，貼到上方欄位後重新查詢。")
    elif person.empty:
        st.info(f"找不到 CIK {k} 的交易")
    else:
        st.subheader(person["name"].iloc[0])
        view(person, f"CIK{k}_交易")
with tabs[2]:
    codes = pd.DataFrame([{"代碼": a, "名稱": b[0], "分類": b[1], "參考價值": "★" * b[2] or "－", "說明": b[3]}
                          for a, b in sorted(ins.CODES.items(), key=lambda x: -x[1][2])])
    ui.table(codes)
    ui.download_csv(codes, "交易類型")
if not company.empty:
    ui.ai_panel("ins", f"{s} 內部人交易", {"代碼": s, "統計": ins.summary(company), "近期交易": company.head(40).drop(columns=["url", "cik"])},
                ["買進與賣出的整體情況", "哪些賣出較像薪酬變現，哪些較像主動賣出，依據是什麼", "是否有多人在相近時間買進",
                 "需要到 SEC Form 4 確認哪些細節", "這份資料的限制"], f"{s}_內部人")
