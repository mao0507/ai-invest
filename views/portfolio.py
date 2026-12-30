import pandas as pd
import streamlit as st

import ui
from core import portfolio as pf
from core.data import clean_symbol
from core.fmt import num, pct
from core.http import ApiError

ui.header("組合風險", "分散與否要看產業和風險特性，持股檔數多不代表風險低。")
prof = st.session_state.get("profile")
if prof:
    st.caption(f"你的風險屬性：{prof['type']}，{prof['total']} 分")
else:
    st.info("尚未設定風險屬性，因此無法比對適不適合你。可以先到「風險屬性」頁面填寫。")
with st.form("f"):
    st.write("輸入代碼與比例，現金寫 CASH，合計要等於 100%。")
    start = pd.DataFrame({"代碼": ["AAPL", "JNJ", "JPM", "XOM", "CASH"], "比例 %": [40., 20., 15., 15., 10.]})
    grid = st.data_editor(start, num_rows="dynamic", width="stretch", key="pf_grid",
                          column_config={"比例 %": st.column_config.NumberColumn(min_value=0., max_value=100., step=1.)})
    c = st.columns(2)
    beta = c[0].checkbox("納入 Beta（占 30%）", True)
    cont = c[1].checkbox("用連續公式計算波動分數", help="預設把波動率分三級給分；勾選後改用波動率 × 2.5（上限 100）。兩者結果不同")
    go = st.form_submit_button("分析組合", type="primary")


def work():
    w = {}
    for r in grid.itertuples(index=False):
        if pd.isna(r[0]) or not str(r[0]).strip() or pd.isna(r[1]) or r[1] == 0:
            continue
        k = clean_symbol(r[0])
        w[k] = w.get(k, 0) + float(r[1])
    if not w:
        raise ApiError("請至少輸入一檔")
    return pf.portfolio_risk(ui.data(), w, beta, cont)


r = ui.stop_if_none(ui.run("pf", go, work, "抓取一年股價…"), "輸入持股後，按「分析組合」。")
df = r["df"]
c = st.columns(4)
c[0].metric("組合風險分數", f"{r['score']:.0f} / 100")
c[1].metric("實際年化波動率", pct(r["vol"]), help="用過去一年的報酬率計算，已考慮股票之間的相關性")
c[2].metric("分散效果", pct(r["diversification"], 0), help="因為漲跌不同步而減少的波動。越高代表越分散")
c[3].metric("現金", pct(df.loc[df["symbol"] == "CASH", "weight"].sum(), 0))
limit = pf.PROFILE_LIMIT[prof["type"]] if prof else None
if limit:
    if r["score"] <= limit:
        st.success(f"組合風險 {r['score']:.0f} 分，在{prof['type']}的參考上限 {limit} 分以內。")
    else:
        st.error(f"組合風險 {r['score']:.0f} 分，超過{prof['type']}的參考上限 {limit} 分。")
    st.caption("各類型的上限是本專案設定的參考值，不是法規標準。")
for n in r["notes"]:
    st.warning(n)
name = lambda k: pf.sector_name(k) if k in pf.SECTORS else k
ui.table([{"代碼": x.symbol, "名稱": x.name, "產業": name(x.sector), "特性": pf.TRAITS.get(x.sector, ""), "比例": pct(x.weight, 0),
           "一年報酬": pct(x.ret, sign=True), "波動率": pct(x.vol), "最大回撤": pct(x.drawdown),
           "Beta": num(x.beta) if pd.notna(x.beta) else "－", "風險分數": f"{x.risk:.0f}"}
          for x in df.itertuples(index=False)])
c = st.columns(2)
with c[0]:
    if len(r["sectors"]):
        ui.show(ui.bars([name(k) for k in r["sectors"].index][::-1], {"比例": r["sectors"].tolist()[::-1]}, "產業配置", lambda x: pct(x, 0), 320, True))
with c[1]:
    if r["corr"] is not None and len(r["corr"]) > 1:
        st.markdown("**報酬率相關係數**")
        st.dataframe(r["corr"].round(2), width="stretch")
        st.caption("越接近 1，漲跌越同步，分散效果越差。")
ui.ai_panel("pf", "投資組合風險分析", {"風險屬性": prof, "參考上限": limit, "組合分數": r["score"], "年化波動率": r["vol"], "分散效果": r["diversification"],
            "持股": df.assign(sector=df["sector"].map(name)), "產業": {name(k): v for k, v in r["sectors"].items()},
            "相關係數": r["corr"].to_dict() if r["corr"] is not None else None, "提醒": r["notes"]},
            ["整體風險水準，以及分數與實際波動率是否一致", "集中度：個股、產業與相關性", "與風險屬性是否相符；沒有提供風險屬性時請說明",
             "組合在升息、通膨、衰退時各可能有什麼弱點", "可以思考的產業配置方向，只談產業特性，不推薦個股"], "組合風險")
