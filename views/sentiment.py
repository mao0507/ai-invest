import streamlit as st

import ui
from core import indicators as ind
from core import sentiment as se
from core.data import clean_symbol, is_tw, years_ago
from core.fmt import num, pct
from core.http import ApiError

ui.header("新聞情緒", "情緒指標用來提醒自己冷靜，不能單獨當成買賣依據。")
t = st.tabs(["個股新聞", "大盤恐慌程度", "買賣前自我檢查"])
with t[1]:
    c = st.columns([1, 1, 2], vertical_alignment="bottom")
    if c[1].button("從 FMP 取得 VIX"):
        try:
            st.session_state["vix_in"] = float(ui.data().quote("^VIX"))
        except ApiError as e:
            st.error(f"{e}。可以自行查詢後填入。")
    v = c[0].number_input("VIX", 0., 100., step=.1, key="vix_in")
    if v:
        name, text = se.vix_level(v)
        c[2].metric("判讀", name)
        st.write(text)
    ui.table([{"VIX": a, "判讀": b} for a, b in (("低於 12", "過度平靜"), ("12 至 20", "正常"), ("20 至 30", "開始不安"), ("30 至 50", "恐慌"), ("50 以上", "極端恐慌"))])
    st.markdown("也可以對照 [CNN 恐慌貪婪指數](https://edition.cnn.com/markets/fear-and-greed) 與 [AAII 散戶調查](https://www.aaii.com/sentimentsurvey)。")
with t[2]:
    st.write("下單前逐題回答。有任何一題答不出來，就先等一天。")
    done = [st.checkbox(f"**{a}**：{b}", key=f"bias{i}") for i, (a, b) in enumerate(se.BIASES)]
    st.progress(sum(done) / len(done), f"已確認 {sum(done)} / {len(done)}")
with t[0]:
    with st.form("f"):
        c = st.columns([2, 2, 1], vertical_alignment="bottom")
        sym = c[0].text_input("美股代碼", "AAPL")
        low = c[1].slider("最低相關性", 0., 1., .3, .05, help="低於 0.3 的新聞只是略為提到這家公司")
        go = c[2].form_submit_button("分析新聞", type="primary", width="stretch")

    def work():
        s, d = clean_symbol(sym), ui.data()
        if is_tw(s):
            raise ApiError("Alpha Vantage 的新聞情緒不支援台股代碼")
        news = se.parse(d.news(s), s, 10, low)
        if news.empty:
            raise ApiError("沒有符合條件的新聞，可以調低最低相關性")
        try:
            px = d.prices(s, years_ago(.6))
        except ApiError as e:
            px = str(e)
        return s, news, px

    s, news, px = ui.stop_if_none(ui.run("news", go, work), "輸入代碼後，按「分析新聞」。")
    m = se.summary(news)
    c = st.columns(4)
    c[0].metric("個股情緒（依相關性加權）", f"{m['weighted']:+.2f}", se.label(m["weighted"]), delta_color="off", delta_arrow="off")
    c[1].metric("文章整體情緒", f"{m['overall']:+.2f}", se.label(m["overall"]), delta_color="off", delta_arrow="off")
    c[2].metric("新聞數", m["count"])
    c[3].metric("平均相關性", num(m["relevance"]))
    ui.show(ui.bars(list(m["labels"].index), {"則數": m["labels"].tolist()}, "個股情緒分布", lambda x: f"{x:.0f} 則", 280))
    st.caption("分數介於 −1 與 1。0.35 以上看多，−0.35 以下看空。只取相關性最高的 10 則，容易受一兩則影響。")
    for r in news.itertuples():
        with st.expander(f"{r.label} {r.score:+.2f}｜{r.title}"):
            st.caption(f"{r.time:%Y-%m-%d %H:%M}｜{r.source}｜{r.rel_label}（{r.relevance:.2f}）｜主題：{'、'.join(r.topics) or '－'}")
            st.write(r.summary)
            if str(r.url).startswith("http"):
                st.link_button("閱讀原文", r.url)
    if isinstance(px, str):
        st.warning(f"沒有股價圖：{px}")
        tail = None
    else:
        ui.show(ui.candles(px.tail(60), {f"MA{n}": ind.sma(px["close"], n).tail(60) for n in (5, 20, 60)}, currency="USD"))
        tail = px["close"].tail(30).rename_axis("date").reset_index()
    ui.ai_panel("news", f"{s} 市場情緒分析", {"代碼": s, "統計": {**m, "labels": m["labels"].to_dict()},
                "新聞": news[["time", "title", "summary", "label", "score", "relevance", "topics"]], "近30日收盤": tail},
                ["用 3 至 5 句總結目前情緒", "主要話題是什麼，正負面各有哪些依據", "情緒與近期股價走勢是否一致",
                 "哪些是事實、哪些是評論或推測", "短期與中長期各要觀察什麼，以及樣本限制"], f"{s}_情緒分析")
