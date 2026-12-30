import streamlit as st

import ui
from core import fundamentals as fu
from core.fmt import big, num, pct

ui.header("四階段財報分析", "F-Score、Z-Score、杜邦分析、現金流。台股採近四季合計，並與前一年同期相比。")
with st.form("f"):
    c = st.columns([3, 1], vertical_alignment="bottom")
    sym = c[0].text_input("股票代碼（美股如 NVDA，台股如 2330）", "NVDA")
    go = c[1].form_submit_button("分析財報", type="primary", width="stretch")


def work():
    info = fu.load(ui.data(), sym)
    return info, fu.analyze(info)


info, a = ui.stop_if_none(ui.run("fin", go, work, "抓取三大報表…"), "輸入代碼後，按「分析財報」。")
df, cur = info["df"], info["currency"]
st.subheader(f"{info['name']}（{info['symbol']}）")
st.caption(f"{info['industry']}｜{info['basis']}｜最新一期 {df['date'].iloc[0]}｜幣別 {cur}")
f, z, d, cf = a["f"], a["z"], a["dupont"], a["cash"]
c = st.columns(4)
c[0].metric("F-Score", f"{f['score']} / 9" if f else "－", f["level"] if f else "不足兩期", delta_color="off", delta_arrow="off")
c[1].metric("Z-Score", num(z["z"]), z["level"], delta_color="off", delta_arrow="off")
c[2].metric("ROE", pct(d["rows"][0]["roe"]), f"主因：{d['driver']}" if d["driver"] else None, delta_color="off", delta_arrow="off")
c[3].metric("現金流品質", num(cf["quality"]), cf["level"], delta_color="off", delta_arrow="off")
if f and f["unknown"]:
    st.warning(f"F-Score 有 {f['unknown']} 項缺少資料，未給分，實際分數可能更高。")
if z["missing"]:
    st.warning(f"Z-Score 缺少：{'、'.join(z['missing'])}，因此不計算總分。")

tabs = st.tabs(["1 F-Score", "2 Z-Score", "3 杜邦分析", "4 現金流", "損益表", "資產負債表", "現金流量表"])
fmt = {"pct": pct, "num": num, "big": big}
with tabs[0]:
    if f:
        ui.table([{"類別": r["group"], "指標": r["name"], "本期": fmt[r["kind"]](r["now"]),
                   "比較值": fmt[r["kind"]](r["before"]) if r["before"] is not None else "", "結果": ui.mark(r["passed"])} for r in f["rows"]])
        st.caption("7 分以上優秀，5 至 6 分良好，3 至 4 分一般。「營運現金流大於淨利」的比較值是淨利。股數增加 0.1% 以內視為未稀釋。")
with tabs[1]:
    ui.table([{"項目": r["name"], "比率": num(r["ratio"], 4), "權重": r["weight"], "得分": num(r["points"])} for r in z["rows"]])
    st.caption("高於 2.99 為安全，1.81 至 2.99 為灰色地帶，低於 1.81 為危險。原始模型以製造業為主，金融與服務業要保守看待。")
with tabs[2]:
    ui.table([{"期別": r["date"], "淨利率": pct(r["margin"]), "資產周轉率": num(r["turnover"], 3), "權益乘數": num(r["leverage"]),
               "ROE": pct(r["roe"])} for r in d["rows"]])
    if d["contrib"]:
        ui.show(ui.bars(list(d["contrib"]), {"貢獻": d["contrib"].values()}, "各因子對 ROE 變化的貢獻（與前一年相比）",
                        lambda x: pct(x, sign=True), 300))
        st.caption("三項相加約等於 ROE 的變化比例。若主要來自權益乘數，代表是靠負債推高。")
with tabs[3]:
    c = st.columns(3)
    c[0].metric("營運現金流", big(cf["cfo"]))
    c[1].metric("資本支出", big(cf["capex"]))
    c[2].metric("自由現金流", big(cf["fcf"]))
    ui.show(ui.bars(["營運", "投資", "融資"], {"金額": [cf["cfo"], cf["cfi"], cf["cff"]]}, "現金流結構", big, 300))
    st.caption("現金流品質＝營運現金流 ÷ 淨利。1.2 以上優秀，低於 0.8 要留意。")

o = df.iloc[::-1].astype(object).where(df.iloc[::-1].notna(), None)
def statement(cols, chart):
    ui.show(ui.bars(o["date"].tolist(), {fu.LABELS[c]: [x / 1e8 if x is not None else None for x in o[c]] for c in chart},
                    f"單位：億 {cur}", lambda x: f"{x:,.1f} 億"))
    ui.table([{"項目": fu.LABELS[c], **{r["date"]: big(r[c]) for _, r in df.iterrows()}} for c in cols])
with tabs[4]:
    statement(["revenue", "gross_profit", "operating_income", "pretax_income", "interest", "net_income"],
              ["revenue", "gross_profit", "operating_income", "net_income"])
with tabs[5]:
    statement(["assets", "current_assets", "liabilities", "current_liabilities", "long_term_debt", "equity", "retained_earnings",
               "shares", "market_cap"], ["assets", "liabilities", "equity"])
    ui.table([{"期別": r["date"], "負債比率": pct(fu.div(r["liabilities"], r["assets"])),
               "流動比率": num(fu.div(r["current_assets"], r["current_liabilities"]))} for _, r in o.iloc[::-1].iterrows()])
with tabs[6]:
    statement(["cfo", "cfi", "cff", "capex"], ["cfo", "cfi", "cff"])
if a["gaps"]:
    with st.expander("缺少的資料"):
        for g in a["gaps"]:
            st.write(g)

ui.ai_panel("fin", f"{info['name']} 財報分析", {
    "公司": {k: info[k] for k in ("symbol", "name", "industry", "currency", "basis")}, "財報": df.rename(columns={**fu.LABELS, "fcf": "自由現金流"}),
    "F-Score": f, "Z-Score": z, "杜邦": d, "現金流": cf, "缺少資料": a["gaps"]},
    ["資料限制：哪些缺漏或計算方式會影響結論", "F-Score：得分與失分項目反映什麼經營狀況", "Z-Score：哪一項影響最大，這個模型適不適合該產業",
     "杜邦：ROE 變化的主因，是否靠負債推高", "現金流：獲利品質、資本支出與可持續性", "用表格總結四階段，列出 3 項優勢、3 項風險與後續追蹤指標"],
    f"{info['symbol']}_財報分析")
