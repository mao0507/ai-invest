import streamlit as st

import ui
from core import portfolio as pf

ui.header("風險屬性", "先弄清楚自己能承受多少風險。結果會帶到「組合風險」頁面比對。")
t1, t2 = st.tabs(["直接填入結果", "用簡易問卷估算"])

with t1:
    st.markdown("已在別處做過風險評估時，把結果填進來。")
    old = st.session_state.get("profile", {})
    with st.form("report"):
        kind = st.selectbox("風險類型", pf.PROFILES, index=pf.PROFILES.index(old.get("type", "平衡型")),
                            help="對應 Conservative、Moderate、Balanced、Growth-oriented、Aggressive")
        total = st.slider("總分", 0, 100, old.get("total", 50))
        cols = st.columns(4)
        parts = {k: c.number_input(v, 0, 100, old.get(k, 50)) for c, (k, v) in zip(cols, pf.DIMENSIONS.items())}
        if st.form_submit_button("儲存", type="primary"):
            st.session_state["profile"] = {"type": kind, "total": total, **parts}

with t2:
    st.caption("這 8 題只能粗略估算。")
    with st.form("quiz"):
        ans = [st.radio(q, range(len(o)), format_func=o.__getitem__, index=None, key=f"q{i}")
               for i, (_, q, o) in enumerate(pf.QUESTIONS)]
        if st.form_submit_button("計算", type="primary"):
            if None in ans:
                st.error("還有題目沒有作答")
            else:
                st.session_state["profile"] = pf.score_answers(ans)

if p := st.session_state.get("profile"):
    st.subheader("目前的風險屬性", divider="gray")
    cols = st.columns(6)
    cols[0].metric("類型", p["type"])
    cols[1].metric("總分", p["total"])
    for c, (k, v) in zip(cols[2:], pf.DIMENSIONS.items()):
        c.metric(v, p[k])
    low = min(p["financial"], p["tolerance"])
    if low < p["total"] - 15:
        st.warning(f"財務狀況或風險承受度只有 {low} 分，明顯低於總分。遇到大跌時，實際能承受的程度可能比總分顯示的低。")
