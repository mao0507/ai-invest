import copy
from pathlib import Path

import pandas as pd
import streamlit as st

import ui
from core import portfolio as pf
from core.fmt import num, pct, usd
from core.http import ApiError

ui.header("壓力測試", "把歷史危機的產業跌幅，套用到你的持股。結果是假設推演，不是預測。")
sample = (Path(__file__).parent.parent / "samples/portfolio.csv").read_text("utf-8")
c = st.columns(2)
with c[0]:
    up = st.file_uploader("持股 CSV（代碼, 股數, 成本；成本可省略）", ["csv"])
    text = st.text_area("或直接編輯", sample, height=150, disabled=up is not None)
with c[1]:
    choice = st.selectbox("情境", [*pf.STRESS, "自訂情境"])
    severity = st.slider("嚴重度", .5, 2., 1., .1, help="1 代表與歷史事件相同")
    if choice != "自訂情境":
        sc = pf.STRESS[choice]
        st.caption(f"{sc['event']}。標普 500 約 {pct(sc['sp500'], 0, True)}，歷時約 {sc['weeks']} 週。產業漲跌為 ETF 實際數據（Yahoo Finance）。")
    else:
        desc = st.text_area("描述你想模擬的情況，請 AI 估計各產業影響", placeholder="例如：全球晶片供應中斷半年", height=80)
        if st.button("請 AI 產生參數", disabled=not ui.ai().ready or st.session_state["demo"] or not desc.strip()):
            try:
                with st.spinner("AI 估計中…"):
                    st.session_state["custom"] = pf.check_scenario(ui.ai().ask_json(pf.scenario_prompt(desc)))
                    st.session_state["custom_v"] = st.session_state.get("custom_v", 0) + 1
            except ApiError as e:
                st.error(str(e))
        cu = st.session_state.get("custom")
        sc = dict(name="自訂情境", event=desc or "自訂", sp500=(cu or {}).get("sp500"), weeks=(cu or {}).get("weeks"),
                  impact=(cu or {"impact": {k: -.2 for k in pf.SECTORS}})["impact"])
        if cu:
            st.caption(f"{cu.get('summary', '')} {cu.get('reason', '')}")

sc = copy.deepcopy(sc)
with st.expander("各產業影響（可以自行修改）", expanded=choice == "自訂情境"):
    ed = st.data_editor(pd.DataFrame({"產業": [pf.SECTORS[k] for k in sc["impact"]], "影響 %": [v * 100 for v in sc["impact"].values()]}),
                        disabled=["產業"], hide_index=True, width="stretch", key=f"imp:{choice}:{st.session_state.get('custom_v', 0)}")
    sc["impact"] = {k: (float(v) / 100 if pd.notna(v) else None) for k, v in zip(sc["impact"], ed["影響 %"])}


def work():
    h = pf.read_holdings(up.getvalue().decode("utf-8-sig", "replace") if up else text)
    return {**pf.stress_test(ui.data(), h, sc["impact"], severity), "scenario": sc, "severity": severity}


r = ui.stop_if_none(ui.run("stress", st.button("執行壓力測試", type="primary"), work), "確認持股與情境後，按「執行壓力測試」。")
df = r["df"]
st.caption(f"結果為：{r['scenario']['name']}，嚴重度 {r['severity']}")
for s in r["skipped"]:
    st.warning(f"未納入計算：{s}")
c = st.columns(4)
c[0].metric("目前市值", usd(r["total"], 0))
c[1].metric("情境後市值", usd(r["after"], 0))
c[2].metric("預估變化", pct(r["change"], sign=True), r["level"], delta_color="off", delta_arrow="off")
c[3].metric("相對買進成本", usd(r["vs_cost"], 0) if r["vs_cost"] is not None else "－")
for x in r["concentrated"]:
    st.warning(f"{x['symbol']} 占 {x['weight']:.0%}，單一持股超過 20%")
c = st.columns(2)
with c[0]:
    ui.show(ui.bars(df["symbol"].tolist()[::-1], {"變化": df["change"].tolist()[::-1]}, "個股預估變化", lambda x: pct(x, sign=True), 340, True))
with c[1]:
    g = df.groupby("sector")["weight"].sum().sort_values()
    ui.show(ui.bars([pf.sector_name(k) for k in g.index], {"比例": g.tolist()}, "產業配置（目前市值）", lambda x: pct(x, 0), 340, True))
view = pd.DataFrame([{"代碼": x.symbol, "產業": pf.sector_name(x.sector), "股數": x.quantity, "股價": usd(x.price), "情境後": usd(x.after),
                      "變化": pct(x.change, sign=True), "損益": usd(x.loss, 0), "Beta": num(x.beta), "波動率": pct(x.vol), "備註": x.note} for x in df.itertuples()])
ui.table(view)
ui.download_csv(view, "壓力測試")
st.caption("變化＝產業影響 × 嚴重度 × Beta ×（1 + 波動率 × 0.1），跌幅最多 100%。沒有考慮股票之間的連鎖反應。")
ui.ai_panel("stress", f"壓力測試：{r['scenario']['name']}", {"情境": r["scenario"], "嚴重度": r["severity"],
            "整體": {k: r[k] for k in ("total", "after", "change", "level", "vs_cost")}, "個股": df, "集中持股": r["concentrated"], "未納入": r["skipped"]},
            ["用 3 句話總結最大的弱點", "哪些持股與產業貢獻最多虧損，原因是產業、Beta 還是集中度", "這個情境的直接衝擊與後續連鎖效應",
             "相對抗跌的部位與原因", "模型沒有考慮到、可能被低估的風險", "值得持續監控的指標與警戒情況"], "壓力測試")
