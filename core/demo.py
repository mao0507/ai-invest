"""示範模式的模擬資料。全部是程式產生的假數字，格式與真正的 API 相同，用來試操作與測試。"""
import zlib
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .http import ApiError

COMPANIES = {  # 代碼: (名稱, 產業, 細分, 股價, Beta, 股數億, 年營收億, 淨利率)
    "AAPL": ("示範蘋果公司", "Technology", "Consumer Electronics", 230, 1.2, 150, 3900, .25),
    "MSFT": ("示範微軟公司", "Technology", "Software", 440, .95, 74, 2700, .36),
    "NVDA": ("示範輝達公司", "Technology", "Semiconductors", 150, 2.1, 244, 1800, .55),
    "TSLA": ("示範特斯拉公司", "Consumer Cyclical", "Auto Manufacturers", 320, 2.0, 32, 1000, .08),
    "JPM": ("示範摩根大通", "Financial Services", "Banks", 260, 1.1, 28, 1800, .31),
    "JNJ": ("示範嬌生公司", "Healthcare", "Drug Manufacturers", 160, .5, 24, 900, .2),
    "KO": ("示範可口可樂", "Consumer Defensive", "Beverages", 68, .55, 43, 470, .22),
    "XOM": ("示範埃克森美孚", "Energy", "Oil & Gas", 112, .85, 43, 3400, .1),
    "SPY": ("示範標普 500 ETF", "", "ETF", 600, 1.0, 9, 0, 0),
}
TW = {"2330": ("示範台積電", "半導體業", 1000, 7500e8, .4), "2317": ("示範鴻海", "其他電子業", 200, 17000e8, .03),
      "2454": ("示範聯發科", "半導體業", 1300, 1350e8, .19)}


def _rng(*parts):
    return np.random.default_rng(zlib.crc32("|".join(map(str, parts)).encode()))


def _company(symbol):
    if symbol not in COMPANIES:
        raise ApiError(f"示範模式沒有 {symbol}，請改用：{'、'.join(k for k in COMPANIES if k != 'SPY')}")
    return COMPANIES[symbol]


def _prices(symbol, last, start, end, beta=1.0):
    """幾何隨機漫步；同一檔、同一天的價格固定。共用一個大盤因子，股票之間才有相關性。"""
    days = pd.bdate_range("2019-01-01", date.today())
    mkt = _rng("market").normal(.0004, .010, 6000)[:len(days)]
    g = _rng("price", symbol)
    own = g.normal(0, .012, 6000)[:len(days)]
    path = np.exp(np.cumsum(beta * mkt + own))
    close = path / path[-1] * last
    op = close * (1 + g.normal(0, .004, 6000)[:len(days)])
    hi = np.maximum(op, close) * (1 + np.abs(g.normal(0, .006, 6000)[:len(days)]))
    lo = np.minimum(op, close) * (1 - np.abs(g.normal(0, .006, 6000)[:len(days)]))
    vol = (g.lognormal(17, .35, 6000)[:len(days)]).astype(int)
    df = pd.DataFrame(dict(date=days.strftime("%Y-%m-%d"), open=op, high=hi, low=lo, close=close, volume=vol)).round(2)
    return df[(df["date"] >= str(start)) & (df["date"] <= str(end))]


def _statements(symbol, limit):
    name, sec, ind, px, beta, shares, rev, margin = _company(symbol)
    if not rev:
        return []
    g, out, y = _rng("fs", symbol), [], date.today().year - 1
    for k in range(limit):
        r, m, sh = rev * 1e8 * .9 ** k, margin * (1 - .03 * k), shares * 1e8 * (1 + .01 * k)
        ni, a = r * m, r * (1.1 + .03 * k)
        out.append(dict(date=f"{y - k}-12-31", symbol=symbol, revenue=r, grossProfit=r * (.45 - .005 * k),
                        operatingIncome=ni * 1.2, incomeBeforeTax=ni * 1.2, interestExpense=r * .005, netIncome=ni,
                        weightedAverageShsOut=sh, totalAssets=a, totalLiabilities=a * .55, totalStockholdersEquity=a * .45,
                        totalCurrentAssets=a * .4, totalCurrentLiabilities=a * (.27 + .01 * k), retainedEarnings=a * .2,
                        longTermDebt=a * (.2 + .01 * k), netCashProvidedByOperatingActivities=ni * float(g.uniform(1.1, 1.4)),
                        netCashProvidedByInvestingActivities=-ni * .4, netCashProvidedByFinancingActivities=-ni * .6,
                        capitalExpenditure=-r * .06, marketCapitalization=px * .9 ** k * sh))
    return out


def _dcf(symbol, p):
    """簡化的五年 DCF，只用來讓示範模式的參數調整會有反應。"""
    name, sec, ind, px, beta0, shares, rev, margin = _company(symbol)
    if not rev:
        raise ApiError("示範模式：ETF 沒有 DCF 資料")
    get = lambda k, d: float(p.get(k, d))
    g, e, capex = get("revenueGrowthPct", .08), get("ebitdaPct", margin * 1.45), get("capitalExpenditurePct", .06)
    tax, gt = get("taxRate", .21), get("longTermGrowthRate", 3.)
    rf, mrp, beta = get("riskFreeRate", 4.2), get("marketRiskPremium", 4.6), get("beta", beta0)
    ke, kd = get("costOfEquity", rf + beta0 * mrp), get("costOfDebt", 4.5)
    wacc = .93 * ke + .07 * kd * (1 - tax)
    r, pv, f = rev * 1e8, 0, 0
    for t in range(1, 6):
        r *= 1 + g
        f = r * (e * (1 - tax) - capex * .5)
        pv += f / (1 + wacc / 100) ** t
    if wacc <= gt:
        raise ApiError("折現率必須高於永續成長率")
    tv = f * (1 + gt / 100) / ((wacc - gt) / 100)
    ptv = tv / (1 + wacc / 100) ** 5
    ev, debt = pv + ptv, rev * 1e8 * .1
    return [dict(year=str(date.today().year + 4), symbol=symbol, revenue=r, revenuePercentage=g * 100, ebitda=r * e,
                 ebitdaPercentage=e * 100, ebitPercentage=e * 90, depreciationPercentage=e * 10,
                 capitalExpenditurePercentage=-capex * 100, totalCashPercentage=10., receivablesPercentage=12.,
                 inventoriesPercentage=3., payablePercentage=11., price=px, beta=beta, taxRate=tax * 100,
                 dilutedSharesOutstanding=shares * 1e8, costofDebt=kd, afterTaxCostOfDebt=kd * (1 - tax), riskFreeRate=rf,
                 marketRiskPremium=mrp, costOfEquity=ke, debtWeighting=7., equityWeighting=93., wacc=wacc, ufcf=f,
                 longTermGrowthRate=gt, sumPvUfcf=pv, terminalValue=tv, presentTerminalValue=ptv, enterpriseValue=ev,
                 netDebt=debt, equityValue=ev - debt, equityValuePerShare=(ev - debt) / (shares * 1e8))]


def _insider(p):
    g, rows, today = _rng("insider", p.get("symbol", p.get("reportingCik"))), [], date.today()
    sym = p.get("symbol", "AAPL")
    _company(sym)
    people = [("0000000001", "DEMO CEO", "officer: CEO"), ("0000000002", "DEMO CFO", "officer: CFO"),
              ("0000000003", "DEMO DIRECTOR", "director")]
    for i in range(24):
        cik, name, role = people[i % 3]
        if p.get("reportingCik") and cik != p["reportingCik"]:
            continue
        d = today - timedelta(days=9 * i + 3)
        kinds = [["M-Exempt", "F-InKind", "S-Sale"], ["S-Sale"], ["P-Purchase"], ["L-Small"]][i % 4]
        for k in kinds:
            q = int(g.integers(500, 20000))
            rows.append(dict(symbol=sym, transactionDate=str(d), reportingCik=cik, reportingName=name, typeOfOwner=role,
                             transactionType=k, securitiesTransacted=q, securitiesOwned=q * 9,
                             price=0 if k == "M-Exempt" else round(COMPANIES[sym][3] * float(g.uniform(.85, 1)), 2),
                             url="https://www.sec.gov/edgar/search/"))
    return rows


def fmp(path, p):
    s = p.get("symbol", "")
    if path == "historical-price-eod/full":
        c = _company(s)
        return _prices(s, c[3], p["from"], p["to"], c[4]).to_dict("records")
    if path == "quote":
        if s == "^VIX":
            return [dict(symbol=s, price=17.6)]
        return [dict(symbol=s, price=_company(s)[3])]
    if path == "profile":
        n, sec, ind, px, beta, sh, *_ = _company(s)
        return [dict(symbol=s, companyName=n, sector=sec, industry=ind, price=px, beta=beta, marketCap=px * sh * 1e8,
                     country="US", currency="USD")]
    if path in ("income-statement", "balance-sheet-statement", "cash-flow-statement", "enterprise-values"):
        return _statements(s, int(p.get("limit", 5)))
    if path == "custom-discounted-cash-flow":
        return _dcf(s, p)
    if path == "insider-trading/search":
        return _insider(p)
    if path == "economic-calendar":
        t, ev = date.fromisoformat(p["from"]), []
        for d, n, imp, a, b in ((2, "Fed Interest Rate Decision", "High", 4.25, 4.0), (3, "CPI YoY", "High", 3.0, 2.9),
                                (9, "Retail Sales MoM", "Medium", .2, .5), (16, "GDP Growth Rate QoQ", "High", 2.1, 2.3),
                                (24, "Crude Oil Inventories", "Low", 1.1, 1.0)):
            ev.append(dict(date=f"{t + timedelta(days=d)} 13:30:00", country="US", event=n, impact=imp, previous=a,
                           estimate=b, actual=None))
        return ev
    if path == "etf/holdings":
        g = _rng("etf", s)
        base = [("2330.TW", "示範台積電", "TW0002330008"), ("700.HK", "示範騰訊", "KYG875721634"),
                ("9988.HK", "示範阿里巴巴", "KYG017191142"), ("HDFCBANK.NS", "示範 HDFC 銀行", "INE040A01034"),
                ("RELIANCE.NS", "示範信實工業", "INE002A01018"), ("PETR4.SA", "示範巴西石油", "BRPETRACNPR6")]
        extra = [("005930.KS", "示範三星電子", "KR7005930003")] if s in ("IEMG", "EEM") else []
        return [dict(symbol=s, asset=a, name=n, isin=i, weightPercentage=round(float(g.uniform(2, 14)), 2))
                for a, n, i in base + extra]
    if path == "etf/info":
        return [dict(symbol=s, name=f"示範 {s} ETF", expenseRatio=round(float(_rng("er", s).uniform(.05, .4)), 2),
                     assetsUnderManagement=8e10, avgVolume=9e6, holdingsCount=2500, inceptionDate="2012-10-18")]
    raise ApiError(f"示範模式沒有這項資料：{path}")


def finmind(dataset, symbol, start, end):
    if symbol not in TW:
        raise ApiError(f"示範模式沒有 {symbol}，請改用：{'、'.join(TW)}")
    name, ind, px, rev, m = TW[symbol]
    if dataset == "TaiwanStockInfo":
        return [dict(stock_id=symbol, stock_name=name, industry_category=ind)]
    if dataset == "TaiwanStockPrice":
        d = _prices(symbol, px, start, end).rename(columns={"high": "max", "low": "min", "volume": "Trading_Volume"})
        return d.assign(stock_id=symbol).to_dict("records")
    if dataset == "TaiwanStockPER":
        d = _prices(symbol, 6, start, end)
        return [dict(date=a, stock_id=symbol, PER=20, PBR=b) for a, b in zip(d["date"], d["close"])]
    out, qs = [], [q for q in pd.period_range("2018Q1", periods=60, freq="Q")
                   if start <= str(q.end_time.date()) <= end and q.end_time.date() < date.today() - timedelta(days=45)]
    cum = {}
    for q in qs:
        k = (q - pd.Period("2018Q1", "Q")).n
        r = rev * .55 * 1.025 ** k * (1 + .08 * (q.quarter == 4))
        a = r * 8.5
        if dataset == "TaiwanStockFinancialStatements":
            v = dict(Revenue=r, GrossProfit=r * (m + .15), OperatingIncome=r * m * 1.12, PreTaxIncome=r * m * 1.18,
                     IncomeAfterTaxes=r * m)
        elif dataset == "TaiwanStockBalanceSheet":
            v = dict(TotalAssets=a, Liabilities=a * .36, Equity=a * .64, EquityAttributableToOwnersOfParent=a * .635,
                     CurrentAssets=a * .45, CurrentLiabilities=a * .19, RetainedEarnings=a * .55, BondsPayable=a * .1,
                     OrdinaryShare=2593e8)
        elif dataset == "TaiwanStockCashFlowsStatement":      # 與真實資料相同：年初累計值
            one = dict(CashFlowsFromOperatingActivities=r * m * 1.4, CashProvidedByInvestingActivities=-r * m * .9,
                       CashFlowsProvidedFromFinancingActivities=-r * m * .3, PropertyAndPlantAndEquipment=-r * .3,
                       InterestExpense=r * .004)
            cum = one if q.quarter == 1 or not cum else {x: cum[x] + one[x] for x in one}
            v = cum
        else:
            raise ApiError(f"示範模式沒有這項資料：{dataset}")
        out += [dict(date=str(q.end_time.date()), stock_id=symbol, type=t, value=x) for t, x in v.items()]
    return out


def alpha(function, p):
    if function == "NEWS_SENTIMENT":
        s, g = p["tickers"], _rng("news", p["tickers"])
        _company(s)
        titles = ["新產品訂單優於預期", "分析師對估值看法分歧", "供應鏈成本上升", "宣布擴大研發投資", "主管機關展開例行審查",
                  "季度營收創同期新高", "競爭對手推出低價方案", "與大型客戶簽訂長約", "產業研討會觀察", "大盤回檔，科技股走弱",
                  "庫存水位回到正常", "市場日報"]
        feed = []
        for i, t in enumerate(titles):
            sc = round(float(np.clip(g.normal(.08, .28), -1, 1)), 3)
            feed.append(dict(title=f"（示範）{t}", url="https://example.com/", source="示範新聞",
                             time_published=(date.today() - timedelta(days=i)).strftime("%Y%m%dT090000"),
                             summary="這是示範模式產生的假新聞，不代表任何真實事件。", overall_sentiment_score=sc * .7,
                             topics=[dict(topic="Technology", relevance_score="0.9"),
                                     dict(topic="Earnings", relevance_score="0.4")],
                             ticker_sentiment=[dict(ticker=s, relevance_score=str(round(float(g.uniform(.1, 1)), 2)),
                                                    ticker_sentiment_score=str(sc))]))
        return {"feed": feed}
    if function == "EARNINGS_CALENDAR":
        rows = ["symbol,name,reportDate,fiscalDateEnding,estimate,currency"]
        for i, (s, c) in enumerate(COMPANIES.items()):
            if c[6]:
                rows.append(f"{s},{c[0]},{date.today() + timedelta(days=5 * i + 2)},,{1 + i * .3:.2f},USD")
        return "\n".join(rows)
    raise ApiError(f"示範模式沒有這項資料：{function}")
