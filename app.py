import streamlit as st

import ui

st.set_page_config("AI 投資分析工作台", "📈", layout="wide")
ui.init_state()

P = st.Page
page = st.navigation({
    "開始": [P("views/home.py", title="首頁與設定", default=True), P("views/risk_profile.py", title="風險屬性")],
    "個股分析": [P("views/stock.py", title="股價與技術指標"), P("views/financials.py", title="四階段財報分析"),
             P("views/valuation.py", title="DCF 估值"), P("views/sentiment.py", title="新聞情緒"),
             P("views/insider.py", title="內部人交易")],
    "交易策略": [P("views/oversold.py", title="超跌反彈"), P("views/backtest.py", title="策略回測"),
             P("views/tradingview.py", title="TradingView 策略")],
    "投資組合": [P("views/portfolio.py", title="組合風險"), P("views/etf.py", title="ETF 比較"),
             P("views/stress.py", title="壓力測試"), P("views/events.py", title="事件提醒"),
             P("views/journal.py", title="投資日誌")],
}, expanded=True)

with st.sidebar:
    st.toggle("示範模式（模擬資料）", key="demo_toggle", value=st.session_state["demo"],
              on_change=lambda: st.session_state.update(demo=st.session_state["demo_toggle"]),
              help="不需要金鑰，用假資料試操作")
    st.caption("僅供學習，不構成投資建議。")

page.run()   # 放最後：頁面會用 st.stop()，後面的程式不會執行
