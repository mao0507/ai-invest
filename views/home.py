import streamlit as st

import ui
from core.http import ApiError, clear_cache
from core.settings import AI_PROVIDERS, KEYS

s = st.session_state
ui.header("AI 投資分析工作台", "數字由程式計算，AI 只負責解讀。")

st.subheader("功能")
st.markdown("""
| 想做什麼 | 使用頁面 | 需要的資料金鑰 |
|---|---|---|
| 知道自己能承受多少風險 | 風險屬性 | 不用 |
| 看走勢、均線、RSI | 股價與技術指標 | 美股 FMP；台股 FinMind |
| 檢查公司體質 | 四階段財報分析 | 美股 FMP；台股 FinMind |
| 估算合理股價 | DCF 估值 | FMP |
| 找超跌反彈、驗證策略 | 超跌反彈、策略回測 | 美股 FMP；台股 FinMind |
| 檢查組合、比較 ETF | 組合風險、ETF 比較 | FMP（上傳 ETF 檔案則不用） |
| 了解市場情緒 | 新聞情緒 | Alpha Vantage |
| 檢討自己的交易 | 投資日誌 | FMP |
| 模擬危機、追蹤事件與內部人 | 壓力測試、事件提醒、內部人交易、TradingView 策略 | FMP；事件提醒另需 Alpha Vantage |
""")

st.subheader("金鑰設定")
st.caption("在這裡填寫只保留到關閉瀏覽器分頁為止。要長期保存，請把 `.env.example` 複製成 `.env` 再填入。")


def save(name):
    s["keys"] = {**s["keys"], name: s[f"in:{name}"].strip()}


cols = st.columns(2)
for i, (name, label) in enumerate(KEYS.items()):
    cols[i % 2].text_input(label, value=s["keys"].get(name, ""), type="password", key=f"in:{name}",
                           on_change=save, args=(name,), autocomplete="off")

if s["demo"] and any(s["keys"].values()):
    st.info("已填寫金鑰，但目前仍是示範模式。要使用真實資料，請關閉左側的「示範模式」。")

st.subheader("AI 服務")
names = list(AI_PROVIDERS)
c1, c2 = st.columns(2)
s["provider"] = c1.selectbox("使用哪一家", names, index=names.index(s["provider"]))
default = AI_PROVIDERS[s["provider"]][1]
model = c2.text_input("分析深度（fast、low、medium、high）" if s["provider"] == "Perplexity" else "模型名稱",
                      value=s["models"].get(s["provider"], default), key=f"model:{s['provider']}")
s["models"] = {**s["models"], s["provider"]: model.strip()}

c1, c2 = st.columns(2)
if c1.button("測試連線", help="每個已填寫的服務會使用 1 次額度；AI 只送出一句話"):
    if s["demo"]:
        st.info("目前是示範模式，不會連線。請先關閉左側的示範模式。")
    else:
        from core.data import years_ago
        d = ui.data()
        checks = {"FMP_API_KEY": lambda: d.quote("AAPL"),
                  "FINMIND_TOKEN": lambda: d.prices("2330", years_ago(.05)),
                  "ALPHAVANTAGE_API_KEY": lambda: d.news("AAPL"),
                  AI_PROVIDERS[s["provider"]][0]: lambda: ui.ai().ask("只回答：連線成功")}
        for name, fn in checks.items():
            if not s["keys"].get(name):
                st.write(f"－ {KEYS[name]}：未填寫")
                continue
            try:
                fn()
                st.write(f"✓ {KEYS[name]}：正常")
            except ApiError as e:
                st.write(f"✗ {e}")
if c2.button("清除資料快取", help="報價保留 5 分鐘，其他資料 30 分鐘到 24 小時"):
    clear_cache()
    st.success("已清除，下次會重新抓資料")
