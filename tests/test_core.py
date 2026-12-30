import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from core import (ai, data, dcf, events, fmt, fundamentals as fu, http, indicators as ind, insider, journal,
                  portfolio as pf, sentiment, strategy)
from core.http import ApiError

DEMO = data.Data(demo=True)


def ohlcv(close, volume):
    """用收盤價組成日 K：開高低都在收盤價上下 0.5 以內。"""
    c = pd.Series(close, pd.bdate_range("2024-01-01", periods=len(close)), dtype=float)
    return pd.DataFrame(dict(open=c, high=c + .5, low=c - .5, close=c, volume=pd.Series(volume, c.index, dtype=float)))


class Resp:
    def __init__(self, body, code=200):
        self.body, self.status_code, self.text = body, code, body if isinstance(body, str) else str(body)

    def json(self):
        if isinstance(self.body, str):
            raise ValueError
        return self.body


@pytest.fixture
def net(monkeypatch):
    """攔截網路，記錄送出的請求。用法：net(回應內容或函式)"""
    http.clear_cache()
    sent = []

    def use(body, code=200):
        def fake(method, url, **k):
            sent.append(dict(method=method, url=url, **k))
            return Resp(body(url, k.get("params") or {}) if callable(body) else body, code)
        monkeypatch.setattr(http.requests, "request", fake)
        return sent
    yield use
    http.clear_cache()


# ---------- 用可手算的價格核對 ----------
@pytest.mark.parametrize("after,reason,exit_price", [
    ([113], "停利", 113),                    # 113 / 102 = +10.8%
    ([96], "停損", 96),                      # 96 / 102 = −5.9%
    ([104, 106, 105.9], "RSI", 105.9),       # 幾乎只漲不跌，RSI 高於 70 後第一天轉跌
    ([100, 98, 97.5], "死叉", 97.5),         # 5 日均線 99.5 跌破 20 日均線 99.875
])
def test_backtest_exits(after, reason, exit_price):
    """平盤 25 天後放量漲到 102，5 日均線上穿 20 日均線，當天買進。"""
    close = [100] * 25 + [102] + after + [exit_price] * 3
    r = strategy.backtest_ma(ohlcv(close, [100] * 25 + [200] + [100] * (len(close) - 26)))
    t = r["trades"][0]
    assert len(r["trades"]) == 1 and t["buy_price"] == 102 and t["sell_price"] == exit_price and reason in t["reason"]
    assert math.isclose(r["stats"]["total"], exit_price / 102 - 1) and math.isclose(r["hold_return"], close[-1] / 100 - 1)


def test_backtest_rsi_method():
    """很久以前的大跌：Wilder 仍會計入，RSI 不到 70；簡單平均只看 14 天，RSI 超過 70 而出場。"""
    df = ohlcv([130] * 15 + [100] * 25 + [102, 104, 106, 105.9, 105.9], [100] * 40 + [200] + [100] * 4)
    why = {m: strategy.backtest_ma(df, rsi_method=m)["trades"][0]["reason"] for m in ("sma", "wilder")}
    assert "RSI" in why["sma"] and "仍持有" in why["wilder"]


def test_backtest_volume_and_cost():
    close = [100] * 25 + [102, 113, 113]
    assert strategy.backtest_ma(ohlcv(close, [100] * 28))["trades"] == []             # 沒有放量就不買
    r = strategy.backtest_ma(ohlcv(close, [100] * 25 + [200, 100, 100]), cost=.001)
    assert math.isclose(r["stats"]["total"], 113 / 102 * .999 ** 2 - 1)               # 買賣各扣一次成本


def w_shape(end):
    """平盤 → 80（低點一，第 40 天）→ 90（頸線，第 45 天）→ 82（低點二，第 49 天、量縮）→ end。"""
    legs = [np.full(30, 100.), np.linspace(98, 80, 11), np.linspace(82, 90, 5), np.linspace(88, 82, 4), np.linspace(84, end, 6)]
    volume = np.full(56, 100.)
    volume[40], volume[49], volume[50:] = 300, 80, 250
    return ohlcv(np.concatenate(legs), volume)


def test_oversold_w_bottom():
    r = strategy.oversold(w_shape(94))
    c = {x["name"]: x for x in r["conditions"]}
    assert r["w"] == (40, 45, 49) and c["W 底型態"]["passed"] and c["RSI"]["passed"]
    r = strategy.oversold(w_shape(89))                                                 # 沒有站上頸線 90
    c = {x["name"]: x for x in r["conditions"]}
    assert r["w"] == (40, 45, 49) and not c["W 底型態"]["passed"] and not r["all"]


def quarter(rev, gp, ni, assets, liab, eq, ca, cl, re, ltd, shares, cfo, capex, d):
    return dict(date=d, revenue=rev, gross_profit=gp, net_income=ni, assets=assets, liabilities=liab, equity=eq, current_assets=ca,
                current_liabilities=cl, retained_earnings=re, long_term_debt=ltd, shares=shares, cfo=cfo, capex=capex)


def test_split_is_not_dilution():
    row = lambda d, sh: quarter(100, 50, 20, 100, 40, 60, 50, 20, 30, 10, sh, 25, 5, d)
    f = fu.f_score(fu._finish([row("2025-01-01", 245.6), row("2024-01-01", 24.7)]))
    share = f["rows"][6]
    assert f["split"] == 10 and share["passed"] and "1 拆 10" in share["name"]
    f = fu.f_score(fu._finish([row("2025-01-01", 110), row("2024-01-01", 100)]))
    assert f["rows"][6]["passed"] is False


def test_missing_values_are_not_zero():
    row = lambda d: {**quarter(100, 50, 20, 100, 40, 60, 50, 20, 30, 10, 10, 25, 5, d), "pretax_income": 25}
    df = fu._finish([row("2025-01-01"), row("2024-01-01")])
    z = fu.z_score(df)
    assert z["z"] is None and z["missing"] == ["市值 ÷ 總負債"]
    df["long_term_debt"] = None
    assert fu.f_score(df)["unknown"] == 1


# ---------- 台股季報 ----------
def test_cash_flow_is_cumulative():
    """2330 在 2024 年的實際營運現金流（FinMind，年初累計）。"""
    idx = pd.to_datetime(["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31"])
    cum = pd.DataFrame({"cfo": [436311108e3, 813979318e3, 1205971785e3, 1826177068e3]}, idx)
    q = fu.to_single_quarter(cum)["cfo"]
    assert q.iloc[1] == 377668210e3 and q.sum() == cum["cfo"].iloc[-1]
    assert pd.isna(fu.to_single_quarter(cum.drop(idx[1]))["cfo"].iloc[1])      # 缺第二季，第三季不能亂算


def test_taiwan_uses_trailing_year(net):
    qs = [q for q in pd.period_range("2022Q1", "2024Q4", freq="Q")]

    def api(url, p):
        rows = []
        for k, q in enumerate(qs):
            base = dict(date=str(q.end_time.date()), stock_id="2330")
            v = {"TaiwanStockFinancialStatements": dict(Revenue=100 + k, IncomeAfterTaxes=40, PreTaxIncome=50, GrossProfit=60),
                 "TaiwanStockBalanceSheet": dict(TotalAssets=1000, Liabilities=300, Equity=700, CurrentAssets=500, CurrentLiabilities=200,
                                                 RetainedEarnings=400, OrdinaryShare=10, BondsPayable=50),
                 "TaiwanStockCashFlowsStatement": dict(CashFlowsFromOperatingActivities=60 * q.quarter, InterestExpense=1 * q.quarter,
                                                       PropertyAndPlantAndEquipment=-20 * q.quarter)}.get(p["dataset"])
            if p["dataset"] == "TaiwanStockPER":
                # 季底沒有資料，只有前三天有
                rows.append(dict(date=str((q.end_time - pd.Timedelta(days=3)).date()), PBR=2))
            elif v:
                rows += [dict(base, type=t, value=x) for t, x in v.items()]
        return dict(status=200, msg="success", data=rows)
    net(api)
    df = fu.load_tw(data.Data({"FINMIND_TOKEN": "t"}), "2330")
    top = df.iloc[0]
    assert df["date"].tolist() == ["2024-12-31", "2023-12-31", "2022-12-31"]
    assert top["revenue"] == 108 + 109 + 110 + 111 and top["cfo"] == 240 and top["capex"] == 80 and top["fcf"] == 160
    assert top["market_cap"] == 1400                                             # 用季底之前最近的交易日
    assert fu.z_score(df)["z"] is not None and round(fu.dupont(df)["rows"][0]["roe"], 4) == round(160 / 700, 4)


def test_dupont_contribution_adds_up():
    d = fu.dupont(fu.load(DEMO, "AAPL")["df"])
    assert math.isclose(sum(d["contrib"].values()), math.log(d["rows"][0]["roe"] / d["rows"][1]["roe"]), rel_tol=1e-9)


# ---------- 指標 ----------
def test_indicators():
    up = pd.Series(np.arange(100., 140))
    assert ind.rsi(up).iloc[-1] == 100 and ind.rsi(up, method="sma").iloc[-1] == 100
    assert ind.rsi(pd.Series([5.] * 30)).iloc[-1] == 50 and ind.rsi(up).iloc[:14].isna().all()
    assert ind.sma(up, 60).isna().all() and ind.ema(up, 60).isna().all()
    # Wilder 原書範例，第一個 RSI 約 70.5
    c = pd.Series([44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28, 46.00])
    assert abs(ind.rsi(c).iloc[14] - 70.5) < .2 and abs(ind.rsi(c).iloc[15] - 66.3) < .3
    assert math.isclose(ind.rsi(c, method="sma").iloc[15], 100 * 3.34 / (3.34 + 1.43))     # 14 天漲幅合計 3.34、跌幅 1.43


def test_supertrend_side():
    d = strategy.ema_super(ohlcv(100 + 20 * np.sin(np.arange(250) / 12), [100] * 250))["df"].dropna(subset=["Supertrend"])
    assert ((d["close"] >= d["Supertrend"]) == (d["方向"] == 1)).all() and set(d["方向"]) == {1, -1}


# ---------- 投資組合 ----------
def test_portfolio():
    r = pf.portfolio_risk(DEMO, {"AAPL": 40, "KO": 40, "CASH": 20})
    assert 0 < r["score"] < 100 and 0 < r["diversification"] < 1
    with pytest.raises(ApiError, match="100%"):
        pf.portfolio_risk(DEMO, {"AAPL": 50})
    with pytest.raises(ApiError, match="ZZZZ"):                                   # 抓不到就停止，不給偏低的分數
        pf.portfolio_risk(DEMO, {"AAPL": 50, "ZZZZ": 50})
    assert (pf.asset_risk(.25), pf.asset_risk(.25, continuous=True), pf.asset_risk(.25, 1.2)) == (60, 62.5, 60)


def test_holdings_csv():
    h = pf.read_holdings("\ufeffsymbol,quantity,cost\naapl,10,100\nAAPL,30,200\nKO,5,60\n")
    assert h.to_dict("records")[0] == dict(symbol="AAPL", quantity=40, cost=175)
    assert pf.read_holdings("0050,1000")["symbol"][0] == "0050"
    for bad in ("", "AAPL", "AAPL,-5", "AAPL,x\nKO,y"):
        with pytest.raises(ApiError):
            pf.read_holdings(bad)


def test_stress():
    assert pf.stress_impact(-.72, 1.5, .3, 2) == -1                               # 股價不會變成負數
    assert math.isclose(pf.stress_impact(-.18, 1.2, .3), -.18 * 1.2 * 1.03)
    r = pf.stress_test(DEMO, pf.read_holdings("AAPL,10,100\n2330,5,1"), pf.STRESS["2008 金融危機"]["impact"])
    assert len(r["skipped"]) == 1 and r["change"] < 0 and r["df"]["beta"][0] == 1.2
    assert all(len(s["impact"]) == 11 for s in pf.STRESS.values())
    with pytest.raises(ApiError):
        pf.check_scenario({"impact": {"Energy": -.2}})


def test_etf():
    a = pf.parse_etf([dict(asset="2330.TW", name="TSMC", weightPercentage=9), dict(asset="700.HK", name="Tencent Holdings Ltd", weightPercentage=5),
                      dict(asset="HDFCB", name="HDFC Bank Ltd", weightPercentage=2), dict(asset="", name="MKTLIQ", weightPercentage=3)])
    b = pf.parse_etf([dict(asset="2330", name="TSMC", isin="TW0002330008", weightPercentage=8), dict(asset="0700.HK", name="TENCENT HOLDINGS LTD", weightPercentage=4),
                      dict(asset="HDFCBANK.NS", name="HDFC BANK LTD", weightPercentage=1)])
    r = pf.compare_etf(a, b)
    assert r["overlap"] == 13 and r["common"] == 3 and a.attrs["cash"] == 3
    assert r["country"].loc["印度", "a"] == 2


# ---------- 日誌 ----------
def test_journal():
    df, notes = journal.read("Date,Type,Symbol,Name,Price,Quantity,Reason\n2025-01-01,Buy,A,A,10,100,x\n2025-02-01,buy,A,A,20,100,\n"
                             "2025-03-01,Sell,A,A,30,150,\"好,賣\"\n2025-03-02,Buy,B,B,5,10,y")
    r = journal.fifo(df, {"A": 40.})
    assert r["realized"] == 100 * 20 + 50 * 10 and r["held"]["avg_cost"][0] == 20
    assert r["unpriced"] == ["B"] and r["total_return"] is None                    # 沒報價不會變成 -100%
    assert round(r["days"], 1) == round((100 * 59 + 50 * 28) / 150, 1) and any("沒有寫理由" in n for n in notes)
    with pytest.raises(ApiError, match="第 2 列"):
        journal.read("Date,Type,Symbol,Name,Price,Quantity,Reason\n2025/1/1,Hold,A,A,-1,0,x")
    df, notes = journal.read("Date,Type,Symbol,Name,Price,Quantity,Reason\n2025-01-01,Buy,A,A,10,10,x\n2025-02-01,Sell,A,A,20,30,x")
    assert journal.fifo(df, {})["realized"] == 100 and any("超過持有" in n for n in notes)


def test_benchmark_same_asset_is_same_return():
    px = DEMO.prices("SPY", "2025-01-01")["close"]
    d = px.index
    df = pd.DataFrame(dict(Date=[d[0], d[50]], Type=["Buy", "Sell"], Symbol="X", Price=[px.iloc[0], px.iloc[50]], Quantity=[10., 10.]))
    assert math.isclose(journal.benchmark(DEMO, df)["return"], px.iloc[50] / px.iloc[0] - 1)


# ---------- 事件、內部人、情緒 ----------
def test_events():
    t = date(2025, 1, 6)
    cal = pd.DataFrame(dict(symbol=["A", "A", "Z"], name="x", reportDate=["2025-01-06", "2025-09-01", "2025-01-07"], estimate=1))
    e = events.arrange(events.match_earnings(cal, {"A"}, t, date(2025, 2, 1)), t)
    assert len(e) == 1 and e["days"][0] == 0 and e["priority"][0] == "緊急"         # 今天的事件是 0 天，不是 -1
    eco = pd.DataFrame([dict(date="2025-01-08 13:00:00", country="US", event="Fed Interest Rate Decision", impact="High", previous=4, estimate=3),
                        dict(date="2025-01-08", country="JP", event="Interest Rate", impact="High", previous=1, estimate=1)])
    m = events.arrange(events.match_economic(eco, {"Technology": 1.}, {"US": 1.}, ["US"], ["High"]), t)
    assert len(m) == 1 and m["surprise"][0] and m["relevance"][0] == 1
    assert len(events.busy_weeks(pd.concat([e, m]))) == 1


def test_insider_codes():
    t = lambda k, d="2025-01-01", c="1": dict(transactionType=k, transactionDate=d, reportingCik=c, symbol="A", price=10, securitiesTransacted=5)
    df = insider.parse([t("S-Sale"), t("M-Exempt", "2025-01-02"), t("F-InKind"), t("S-Sale", c="2"), t("L-Small"), t("K-Swap"),
                        t("E-ExpireShort"), t("P-Purchase"), t("X-InTheMoney")])
    s = insider.summary(df)
    assert (s["buys"], s["sells"], s["planned"]) == (1, 2, 1)


def test_sentiment_edges():
    assert [sentiment.label(x) for x in (.35, .15, 0, -.15, -.35)] == ["看多", "偏多", "中性", "偏空", "看空"]
    assert [sentiment.vix_level(x)[0] for x in (11, 12, 25, 40, 60)] == ["過度平靜", "正常", "開始不安", "恐慌", "極端恐慌"]


# ---------- DCF ----------
def test_dcf():
    p, raw = dcf.load_defaults(DEMO, "AAPL")
    base = dcf.value(DEMO, "AAPL", p)["equityValuePerShare"]
    lo, mid, hi = (x["value"] for x in dcf.scenarios(DEMO, "AAPL", p))
    assert lo < mid < hi and math.isclose(mid, base)
    s = {x["name"]: x for x in dcf.sensitivity(DEMO, "AAPL", p, base)}
    assert s["股權成本"]["up"] < 0 < s["股權成本"]["down"] and s["營收成長率"]["up"] > 0
    assert dcf.to_api({"revenueGrowthPct": 27, "costOfEquity": 9.5, "beta": 1.2, "taxRate": 21}) == \
        {"revenueGrowthPct": .27, "costOfEquity": 9.5, "beta": 1.2, "taxRate": .21}
    assert math.isclose(dcf.ddm(2, .08, .03), 41.2)


# ---------- 格式與連線 ----------
def test_units():
    assert fmt.big(839253664000) == "8,392.54 億" and fmt.big(-290192426000) == "-2,901.92 億" and fmt.big(2.5e12) == "2.50 兆"


def test_fmp_request(net):
    rows = [dict(symbol="AAPL", date="2025-01-03", open=1, high=2, low=1, close=2, volume=5), dict(symbol="AAPL", date="2025-01-02", open=1, high=1, low=1, close=1, volume=5)]
    sent, d = net(rows), data.Data({"FMP_API_KEY": "secret"})
    df = d.prices("aapl", "2025-01-01", "2025-01-05")
    d.prices("aapl", "2025-01-01", "2025-01-05")
    assert df["close"].tolist() == [1, 2] and len(sent) == 1                       # 第二次用快取
    assert sent[0]["url"].endswith("/stable/historical-price-eod/full")
    assert sent[0]["params"] == {"symbol": "AAPL", "from": "2025-01-01", "to": "2025-01-05", "apikey": "secret"}


def test_errors_are_readable(net):
    d = data.Data({"FMP_API_KEY": "SECRET1", "ALPHAVANTAGE_API_KEY": "k"})
    net("bad https://x/?apikey=SECRET1&a=1", 402)
    with pytest.raises(ApiError, match="方案") as e:
        d.quote("AAPL")
    assert "SECRET1" not in str(e.value)
    sent = net({"Information": "our standard API rate limit is 25 requests per day"})
    for _ in range(2):
        with pytest.raises(ApiError, match="次數"):
            d.news("AAPL")
    assert sum('alphavantage' in x['url'] for x in sent) == 2                                                  # 錯誤不會被快取
    with pytest.raises(ApiError, match="金鑰"):
        data.Data({}).quote("AAPL")
    for bad in ("", "A B", "../x", "AAPL&x=1"):
        with pytest.raises(ApiError):
            data.clean_symbol(bad)


@pytest.mark.parametrize("name,key,body,host", [
    ("OpenAI", "OPENAI_API_KEY", {"choices": [{"message": {"content": "好"}}]}, "api.openai.com"),
    ("Claude", "ANTHROPIC_API_KEY", {"content": [{"type": "thinking"}, {"type": "text", "text": "好"}]}, "api.anthropic.com"),
    ("Gemini", "GEMINI_API_KEY", {"candidates": [{"content": {"parts": [{"text": "好"}]}}]}, "generativelanguage.googleapis.com"),
    ("Perplexity", "PERPLEXITY_API_KEY", {"output": [{"type": "search_results"}, {"type": "message", "content": [{"type": "output_text", "text": "好"}]}]}, "api.perplexity.ai"),
])
def test_ai_providers(net, name, key, body, host):
    sent = net(body)
    assert ai.AI(name, keys={key: "k"}).ask("hi") == "好"
    assert host in sent[0]["url"] and "temperature" not in sent[0]["json"]
    net({})
    with pytest.raises(ApiError, match="空的"):
        ai.AI(name, keys={key: "k"}).ask("hi")
