"""逐頁在示範模式下操作一次：開啟頁面、按下執行、按下 AI 分析，全程不能有例外或錯誤訊息。"""
import pytest
from streamlit.testing.v1 import AppTest

PAGES = {  # 頁面: (執行按鈕, 執行後應出現的指標)
    "stock": ("開始分析", "最大回撤"), "financials": ("分析財報", "Z-Score"), "sentiment": ("分析新聞", "新聞數"),
    "insider": ("查詢", "公開市場買進"), "oversold": ("檢查條件", None), "backtest": ("開始回測", "策略報酬"),
    "tradingview": ("開始分析", "最新訊號"), "portfolio": ("分析組合", "組合風險分數"), "etf": ("開始比較", "權重重疊度"),
    "stress": ("執行壓力測試", "預估變化"), "events": ("查詢事件", "相關事件"), "journal": ("分析日誌", "總報酬率"),
}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    for k in ("FMP_API_KEY", "FINMIND_TOKEN", "ALPHAVANTAGE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "PERPLEXITY_API_KEY"):
        monkeypatch.setenv(k, "")

    def blocked(*a, **k):
        raise AssertionError("示範模式不應該連線")
    monkeypatch.setattr("requests.request", blocked)


def open_page(name):
    at = AppTest.from_file("../app.py", default_timeout=60).run()
    at.switch_page(f"views/{name}.py").run()
    clean(at)
    return at


def clean(at):
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def press(at, label):
    next(b for b in at.button if b.label == label).click().run()
    clean(at)
    return at


@pytest.mark.parametrize("name", PAGES)
def test_page(name):
    label, metric = PAGES[name]
    at = press(open_page(name), label)
    if metric:
        assert metric in [m.label for m in at.metric]
    if name == "tradingview":        # 這一頁沒有 AI 解讀
        return
    press(at, next(b.label for b in at.button if b.label.startswith("請 ") and b.label.endswith("分析")))
    assert any("示範模式" in m.value for m in at.markdown)


def test_home_and_quiz():
    clean(AppTest.from_file("../app.py", default_timeout=60).run())
    at = open_page("risk_profile")
    for r in at.radio:
        r.set_value(3)
    press(at, "計算")
    assert next(m for m in at.metric if m.label == "總分").value == "100"


def test_dcf_flow_and_reset():
    at = press(open_page("valuation"), "1. 載入公司資料")
    before = at.slider[0].value
    at.slider[0].set_value(before + 10).run()
    press(at, "3. 計算估值")
    changed = next(m for m in at.metric if m.label == "DCF 每股估值").value
    press(at, "還原預設值")
    assert at.slider[0].value == before
    press(at, "3. 計算估值")
    assert next(m for m in at.metric if m.label == "DCF 每股估值").value != changed


def test_taiwan_financials():
    at = open_page("financials")
    at.text_input[0].set_value("2330")
    press(at, "分析財報")
    assert any("近四季合計" in c.value for c in at.caption)


def test_missing_key_message():
    at = open_page("stock")
    next(t for t in at.toggle if "示範" in t.label).set_value(False).run()
    next(b for b in at.button if b.label == "開始分析").click().run()
    assert not at.exception and "FMP 金鑰" in at.error[0].value
