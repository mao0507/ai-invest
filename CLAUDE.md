# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Streamlit 網站，整合個股分析、交易策略與投資組合工具。原則：**數字由程式計算，AI 只負責解讀**。

## 指令

使用 uv（Python 3.13，`package = false`）。

```powershell
uv sync
uv run streamlit run app.py                         # http://localhost:8501
uv run pytest                                       # 全部測試，不連線、不耗額度
uv run pytest tests/test_core.py -k dcf             # 單一測試
uv run pytest "tests/test_pages.py::test_page[stock]"
uv add 套件名稱
```

## 架構

- `app.py`：`st.navigation` 選單與側欄示範模式開關。`page.run()` 必須放最後，因為頁面會呼叫 `st.stop()`。
- `views/*.py`：一頁一檔，由上而下執行的 Streamlit 腳本（沒有 `main()`）。固定模式：
  1. `ui.header(...)`，接著用 `st.form` 收集輸入。
  2. 定義 `work()` 做資料抓取與計算，錯誤一律丟 `ApiError`。
  3. `r = ui.stop_if_none(ui.run(slot, clicked, work), 提示)`：結果存在 `session_state["result:<slot>"]`，按鈕按下才重算，切換示範模式後舊結果失效；重算時會清掉 `ai:<slot>` 開頭的舊 AI 解讀。
  4. 顯示指標或圖表，最後呼叫 `ui.ai_panel(slot, title, payload, tasks, filename)`。payload 會經 `_plain()` 轉成 JSON，包進 `<data>` 標籤送給 AI。
- `ui.py`：session 初始化（`keys`、`demo`、`provider`、`models`）、`ui.data()`／`ui.ai()` 工廠、Plotly 圖表輔助。配色採台股慣例：紅漲綠跌。
- `core/`：純計算與資料來源，**不 import streamlit**。
  - `http.py`：所有外部連線的唯一出口，負責逾時、狀態碼轉中文訊息、遮蔽金鑰（`mask`），並提供記憶體快取 `cached_get`（TTL，最多 500 筆）。`ApiError` 的訊息會直接顯示給使用者，所以不可包含金鑰。
  - `data.py`：`Data(keys, demo)` 包裝 FMP（美股）、FinMind（台股）與 Alpha Vantage。`demo=True` 時改用 `core/demo.py` 的模擬資料，不連線。台股代碼判斷用 `is_tw`（4～6 碼數字，可帶一個英文字尾）。
  - `ai.py`：`AI(provider).ask(prompt)` 統一 OpenAI、Claude、Gemini、Perplexity 的介面。刻意不傳 `temperature`；`max_tokens` 只有 Claude 傳（必填），避免換模型時出錯。
  - `settings.py`：金鑰名稱與預設模型，可用 `.env` 的 `*_MODEL` 覆寫。
  - `strategy.py`：新增 TradingView 策略時，寫好函式後加入 `STRATEGIES`。
- 沒有任何金鑰時，預設進入示範模式。

## 測試

- `tests/test_core.py`：計算邏輯。以 `net` fixture 攔截並記錄請求；股價用 `ohlcv()` 自建可手算的序列，不使用外部股價檔。
- `tests/test_pages.py`：用 `streamlit.testing.v1.AppTest`，在示範模式下逐頁按「執行」和「請 X 分析」，不可出現例外或錯誤訊息。`requests.request` 被替換成直接失敗。**新增頁面時要加進 `PAGES`**（執行按鈕文字、預期出現的指標）。

## 計算慣例

修改前先看 README「計算方式」表。例如：台股財報用近四季合計；1 億 = 10⁸；RSI／ATR 預設 Wilder 算法；DCF 的情境與敏感度會實際重新計算；組合中任何一檔抓不到資料就停止計算。
