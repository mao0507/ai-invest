"""四階段財報分析（F-Score、Z-Score、杜邦、現金流）。

美股用 FMP 年報；台股用 FinMind 季報，先換算成「近四季合計」再與前一年同期相比。
兩邊都轉成相同欄位，後面的計算只寫一次。
"""
import math

import pandas as pd

from .data import Data, clean_symbol, is_tw, years_ago
from .http import ApiError

FLOW = ["revenue", "gross_profit", "operating_income", "pretax_income", "interest", "net_income",
        "cfo", "cfi", "cff", "capex"]
LABELS = {
    "revenue": "營收", "gross_profit": "毛利", "operating_income": "營業利益", "pretax_income": "稅前淨利",
    "interest": "利息費用", "net_income": "淨利", "cfo": "營運現金流", "cfi": "投資現金流", "cff": "融資現金流",
    "capex": "資本支出", "assets": "總資產", "liabilities": "總負債", "equity": "股東權益",
    "current_assets": "流動資產", "current_liabilities": "流動負債", "retained_earnings": "保留盈餘",
    "long_term_debt": "長期負債", "shares": "流通股數", "market_cap": "市值",
}
SHARE_TOLERANCE = 0.001  # 股數增加 0.1% 以內視為未稀釋，避免四捨五入造成誤判


def _n(x):
    try:
        x = float(x)
        return None if math.isnan(x) else x
    except (TypeError, ValueError):
        return None


def div(a, b):
    return a / b if a is not None and b not in (None, 0) else None


# ---------- 美股 ----------
def load_us(data: Data, symbol: str) -> pd.DataFrame:
    q = dict(symbol=symbol, period="annual", limit=5)
    inc, bal, cf = (data.fmp(p, ttl=86400, **q) for p in
                    ("income-statement", "balance-sheet-statement", "cash-flow-statement"))
    try:
        ev = {r["date"]: r for r in data.fmp("enterprise-values", ttl=86400, **q)}
    except ApiError:
        ev = {}
    bal, cf = {r["date"]: r for r in bal}, {r["date"]: r for r in cf}
    rows = []
    for i in inc:
        d = i["date"]
        if d not in bal or d not in cf:
            continue
        b, c = bal[d], cf[d]

        def first(src, *names):
            return next((_n(src[k]) for k in names if src.get(k) is not None), None)

        rows.append({
            "date": d, "revenue": first(i, "revenue"), "gross_profit": first(i, "grossProfit"),
            "operating_income": first(i, "operatingIncome"), "pretax_income": first(i, "incomeBeforeTax"),
            "interest": first(i, "interestExpense"), "net_income": first(i, "netIncome"),
            "shares": first(i, "weightedAverageShsOut"),
            "assets": first(b, "totalAssets"), "liabilities": first(b, "totalLiabilities"),
            "equity": first(b, "totalStockholdersEquity"), "current_assets": first(b, "totalCurrentAssets"),
            "current_liabilities": first(b, "totalCurrentLiabilities"),
            "retained_earnings": first(b, "retainedEarnings"), "long_term_debt": first(b, "longTermDebt"),
            "cfo": first(c, "netCashProvidedByOperatingActivities", "operatingCashFlow"),
            "cfi": first(c, "netCashProvidedByInvestingActivities", "netCashUsedForInvestingActivites"),
            "cff": first(c, "netCashProvidedByFinancingActivities", "netCashUsedProvidedByFinancingActivities"),
            "capex": first(c, "capitalExpenditure"), "market_cap": first(ev.get(d, {}), "marketCapitalization"),
        })
    return _finish(rows)


# ---------- 台股 ----------
_TW_INCOME = {"revenue": ["Revenue"], "gross_profit": ["GrossProfit"], "operating_income": ["OperatingIncome"],
              "pretax_income": ["PreTaxIncome"], "net_income": ["IncomeAfterTaxes"]}
_TW_BALANCE = {"assets": ["TotalAssets"], "liabilities": ["Liabilities"], "equity": ["Equity"],
               "equity_parent": ["EquityAttributableToOwnersOfParent", "Equity"],
               "current_assets": ["CurrentAssets"], "current_liabilities": ["CurrentLiabilities"],
               "retained_earnings": ["RetainedEarnings"], "shares": ["OrdinaryShare", "CapitalStock"]}
_TW_CASH = {"cfo": ["CashFlowsFromOperatingActivities", "NetCashInflowFromOperatingActivities"],
            "cfi": ["CashProvidedByInvestingActivities"], "cff": ["CashFlowsProvidedFromFinancingActivities"],
            "capex": ["PropertyAndPlantAndEquipment"], "interest": ["InterestExpense"]}


def _pivot(rows, mapping):
    if not rows:
        return pd.DataFrame(columns=list(mapping))
    p = pd.DataFrame(rows).pivot_table(index="date", columns="type", values="value", aggfunc="last")
    p.index = pd.to_datetime(p.index)
    out = pd.DataFrame(index=p.index)
    for name, types in mapping.items():
        s = pd.Series(float("nan"), index=p.index)
        for t in types:
            if t in p:
                s = s.fillna(p[t])
        out[name] = s
    if "BondsPayable" in p or "LongtermBorrowings" in p:
        out["long_term_debt"] = p.reindex(columns=["BondsPayable", "LongtermBorrowings"]).sum(axis=1, min_count=1)
    return out.sort_index()


def to_single_quarter(cum: pd.DataFrame) -> pd.DataFrame:
    """FinMind 的現金流量表是年初累計值，要相減才是單季。前一季缺資料時留空。"""
    out = cum.copy().astype(float)
    by_date = {(d.year, d.quarter): d for d in cum.index}
    for d in cum.index:
        if d.quarter > 1:
            prev = by_date.get((d.year, d.quarter - 1))
            out.loc[d] = cum.loc[d] - cum.loc[prev] if prev is not None else float("nan")
    return out


def load_tw(data: Data, symbol: str) -> pd.DataFrame:
    start = years_ago(7).replace(month=1, day=1)
    inc = _pivot(data.finmind("TaiwanStockFinancialStatements", symbol, start), _TW_INCOME)
    bal = _pivot(data.finmind("TaiwanStockBalanceSheet", symbol, start), _TW_BALANCE)
    cf = to_single_quarter(_pivot(data.finmind("TaiwanStockCashFlowsStatement", symbol, start), _TW_CASH))
    if inc.empty or bal.empty:
        raise ApiError(f"找不到 {symbol} 的財報（ETF 沒有財報可分析）")
    flows = inc.join(cf[[c for c in _TW_CASH if c in cf]], how="left")
    quarters = pd.PeriodIndex(flows.index, freq="Q")
    flows = flows.groupby(quarters).last()
    full = flows.reindex(pd.period_range(flows.index.min(), flows.index.max(), freq="Q"))
    ttm = full.rolling(4, min_periods=4).sum()          # 近四季合計，缺任何一季就留空
    bal = bal.groupby(pd.PeriodIndex(bal.index, freq="Q")).last()
    try:
        per = data.finmind("TaiwanStockPER", symbol, start)
        pbr = pd.DataFrame(per).assign(date=lambda x: pd.to_datetime(x["date"])).set_index("date")["PBR"].sort_index()
        pbr = pbr[pbr > 0]
    except (ApiError, KeyError):
        pbr = pd.Series(dtype=float)
    valid = [q for q in ttm.index if q in bal.index and pd.notna(ttm.loc[q, "revenue"])]
    if not valid:
        raise ApiError(f"{symbol} 的季報不足四季，無法計算")
    rows = []
    for k in range(5):
        q = valid[-1] - 4 * k
        if q not in valid:
            break
        r = {**{c: _n(ttm.loc[q].get(c)) for c in FLOW}, **{c: _n(v) for c, v in bal.loc[q].items()}}
        end = q.end_time.normalize()
        past = pbr.loc[:end]                             # 季底可能是假日，取之前最近的交易日
        r["market_cap"] = float(past.iloc[-1]) * r["equity_parent"] \
            if len(past) and (end - past.index[-1]).days <= 15 and r.get("equity_parent") else None
        r["date"] = str(end.date())
        rows.append(r)
    return _finish(rows)


def _finish(rows):
    if not rows:
        raise ApiError("找不到可用的財報")
    df = pd.DataFrame(rows).sort_values("date", ascending=False).reset_index(drop=True)
    for c in LABELS:
        if c not in df:
            df[c] = None
    df["capex"] = [abs(x) if x is not None and pd.notna(x) else None for x in df["capex"]]
    df["fcf"] = [a - b if pd.notna(a) and pd.notna(b) else None for a, b in zip(df["cfo"], df["capex"])]
    return df


def load(data: Data, symbol: str) -> dict:
    symbol = clean_symbol(symbol)
    if is_tw(symbol):
        info = data.tw_info(symbol)
        return {"symbol": symbol, "name": info["name"], "industry": info["industry"], "currency": "TWD",
                "basis": "近四季合計", "df": load_tw(data, symbol)}
    p = data.profile(symbol)
    return {"symbol": symbol, "name": p.get("companyName", symbol),
            "industry": f"{p.get('sector', '')}／{p.get('industry', '')}", "currency": p.get("currency", "USD"),
            "basis": "年度", "df": load_us(data, symbol), "price": p.get("price"), "market_cap": p.get("marketCap")}


# ---------- 四階段計算 ----------
def split_ratio(now, before):
    """股數比例接近常見的分割倍數時，視為股票分割而不是增資。"""
    r = div(now, before)
    if r is None or r < 1.4:
        return 1
    return next((k for k in (1.5, 2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 50) if abs(r / k - 1) < 0.03), 1)


def f_score(df) -> dict:
    if len(df) < 2:
        raise ApiError("財報不足兩期，無法計算 F-Score")
    c, p = ({k: _n(v) for k, v in df.iloc[i].items() if k != "date"} for i in (0, 1))
    split = split_ratio(c["shares"], p["shares"])
    before = p["shares"] * split if p["shares"] else None
    roa, roa0 = div(c["net_income"], c["assets"]), div(p["net_income"], p["assets"])
    ltd, ltd0 = div(c["long_term_debt"], c["assets"]), div(p["long_term_debt"], p["assets"])
    cr, cr0 = div(c["current_assets"], c["current_liabilities"]), div(p["current_assets"], p["current_liabilities"])
    gm, gm0 = div(c["gross_profit"], c["revenue"]), div(p["gross_profit"], p["revenue"])
    at, at0 = div(c["revenue"], c["assets"]), div(p["revenue"], p["assets"])

    def test(cond, *needed):
        return None if any(x is None for x in needed) else bool(cond())

    items = [
        ("獲利", "ROA 為正", roa, None, test(lambda: roa > 0, roa), "pct"),
        ("獲利", "營運現金流為正", c["cfo"], None, test(lambda: c["cfo"] > 0, c["cfo"]), "big"),
        ("獲利", "ROA 比前期高", roa, roa0, test(lambda: roa > roa0, roa, roa0), "pct"),
        ("獲利", "營運現金流大於淨利", c["cfo"], c["net_income"],
         test(lambda: c["cfo"] > c["net_income"], c["cfo"], c["net_income"]), "big"),
        ("體質", "長期負債比率下降（或都沒有負債）", ltd, ltd0,
         test(lambda: ltd < ltd0 or ltd == ltd0 == 0, ltd, ltd0), "pct"),
        ("體質", "流動比率上升", cr, cr0, test(lambda: cr > cr0, cr, cr0), "num"),
        ("體質", "股份未稀釋" + (f"（已還原 1 拆 {split:g}）" if split != 1 else ""), c["shares"], before,
         test(lambda: c["shares"] <= before * (1 + SHARE_TOLERANCE), c["shares"], before), "big"),
        ("效率", "毛利率上升", gm, gm0, test(lambda: gm > gm0, gm, gm0), "pct"),
        ("效率", "資產周轉率上升", at, at0, test(lambda: at > at0, at, at0), "num"),
    ]
    rows = [dict(group=g, name=n, now=a, before=b, passed=ok, kind=k) for g, n, a, b, ok, k in items]
    score = sum(bool(r["passed"]) for r in rows)
    unknown = sum(r["passed"] is None for r in rows)
    level = "優秀" if score >= 7 else "良好" if score >= 5 else "一般" if score >= 3 else "需改善"
    return {"score": score, "unknown": unknown, "level": level, "rows": rows, "split": split}


def z_score(df) -> dict:
    c = {k: _n(v) for k, v in df.iloc[0].items() if k != "date"}
    # EBIT = 稅前淨利 + 利息。不用「營業利益 + 利息」，因為營業利益本來就沒扣利息
    if c["pretax_income"] is not None:
        ebit = c["pretax_income"] + abs(c["interest"] or 0)
    else:
        ebit = c["operating_income"]
    wc = c["current_assets"] - c["current_liabilities"] \
        if None not in (c["current_assets"], c["current_liabilities"]) else None
    parts = [("營運資本 ÷ 總資產", 1.2, div(wc, c["assets"])),
             ("保留盈餘 ÷ 總資產", 1.4, div(c["retained_earnings"], c["assets"])),
             ("EBIT ÷ 總資產", 3.3, div(ebit, c["assets"])),
             ("市值 ÷ 總負債", 0.6, div(c["market_cap"], c["liabilities"])),
             ("營收 ÷ 總資產", 1.0, div(c["revenue"], c["assets"]))]
    rows = [dict(name=n, weight=w, ratio=r, points=None if r is None else w * r) for n, w, r in parts]
    missing = [r["name"] for r in rows if r["ratio"] is None]
    z = None if missing else sum(r["points"] for r in rows)     # 缺一項就不給分，不把缺值當 0
    level = "無法判斷" if z is None else "安全" if z > 2.99 else "灰色地帶" if z >= 1.81 else "危險"
    return {"z": z, "level": level, "rows": rows, "missing": missing, "ebit": ebit}


def dupont(df) -> dict:
    rows = []
    for _, r in df.head(5).iterrows():
        ni, rev, a, e = (_n(r[k]) for k in ("net_income", "revenue", "assets", "equity"))
        rows.append(dict(date=r["date"], margin=div(ni, rev), turnover=div(rev, a), leverage=div(a, e), roe=div(ni, e)))
    driver, contrib = None, {}
    if len(rows) >= 2:
        n, p = rows[0], rows[1]
        names = {"margin": "淨利率", "turnover": "資產周轉率", "leverage": "權益乘數"}
        if all((n[k] or 0) > 0 and (p[k] or 0) > 0 for k in names):
            # 三個因子單位不同，要比「變化比例」；取對數後三項相加剛好等於 ROE 的變化
            contrib = {v: math.log(n[k] / p[k]) for k, v in names.items()}
            driver = max(contrib, key=lambda k: abs(contrib[k]))
    return {"rows": rows, "contrib": contrib, "driver": driver}


def cash_flow(df) -> dict:
    c = {k: _n(v) for k, v in df.iloc[0].items() if k != "date"}
    ni = c["net_income"]
    q = div(c["cfo"], ni) if ni and ni > 0 else None    # 虧損公司的比值沒有意義
    level = "淨利為負，不適用" if q is None else "優秀" if q >= 1.2 else "良好" if q >= 1 else "尚可" if q >= .8 else "需留意"
    return {"quality": q, "level": level, **{k: c[k] for k in ("cfo", "cfi", "cff", "capex", "fcf", "net_income")}}


def analyze(info: dict) -> dict:
    df = info["df"]
    gaps = [f"{r['date']}：{'、'.join(LABELS[c] for c in LABELS if pd.isna(r[c]))}"
            for _, r in df.iterrows() if any(pd.isna(r[c]) for c in LABELS)]
    return {"f": f_score(df) if len(df) > 1 else None, "z": z_score(df), "dupont": dupont(df),
            "cash": cash_flow(df), "gaps": gaps}
