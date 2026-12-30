"""DCF 估值。計算由 FMP 的 custom-discounted-cash-flow 執行，情境與敏感度都實際重算。"""
from .data import Data, clean_symbol
from .http import ApiError

# 參數: (名稱, FMP 回傳欄位, 最小, 最大, 間距)。單位都是百分比，Beta 除外
PARAMS = {
    "revenueGrowthPct": ("營收成長率 %", "revenuePercentage", -20, 100, .5),
    "ebitdaPct": ("EBITDA 利潤率 %", "ebitdaPercentage", 0, 70, .5),
    "capitalExpenditurePct": ("資本支出占營收 %", "capitalExpenditurePercentage", 0, 40, .5),
    "costOfEquity": ("股權成本 %", "costOfEquity", 4, 25, .1),
    "costOfDebt": ("稅前債務成本 %", "costofDebt", 0, 15, .1),
    "riskFreeRate": ("無風險利率 %", "riskFreeRate", 0, 10, .1),
    "marketRiskPremium": ("市場風險溢價 %", "marketRiskPremium", 2, 12, .1),
    "beta": ("Beta", "beta", 0, 3, .05),
    "longTermGrowthRate": ("永續成長率 %", "longTermGrowthRate", 0, 6, .1),
    "taxRate": ("有效稅率 %", "taxRate", 0, 40, .5),
    "operatingCashFlowPct": ("營運現金流占營收 %", None, 0, 70, .5),
}
# 沒有放在畫面上，但也要一起送出的公司預設值
EXTRA = {"ebitPct": "ebitPercentage", "depreciationAndAmortizationPct": "depreciationPercentage",
         "cashAndShortTermInvestmentsPct": "totalCashPercentage", "receivablesPct": "receivablesPercentage",
         "inventoriesPct": "inventoriesPercentage", "payablePct": "payablePercentage"}
AS_PERCENT = {"costOfEquity", "costOfDebt", "riskFreeRate", "marketRiskPremium", "longTermGrowthRate", "beta"}

SCENARIOS = {  # 對公司預設或使用者設定的調整量（百分點）
    "悲觀": {"revenueGrowthPct": -3, "ebitdaPct": -3, "costOfEquity": 1},
    "基準": {},
    "樂觀": {"revenueGrowthPct": 3, "ebitdaPct": 3, "costOfEquity": -1},
}
SENSITIVITY = ["revenueGrowthPct", "ebitdaPct", "longTermGrowthRate", "costOfEquity", "taxRate"]


def _call(data: Data, symbol, **params):
    d = data.fmp("custom-discounted-cash-flow", symbol=symbol, **params)
    d = d[0] if isinstance(d, list) and d else d
    if not d or not isinstance(d, dict) or d.get("equityValuePerShare") is None:
        raise ApiError(f"FMP 沒有 {symbol} 的 DCF 資料")
    return d


def load_defaults(data: Data, symbol: str) -> tuple[dict, dict]:
    """回傳 (預設參數, FMP 原始結果)。缺少的參數不會用別家公司的數字代替。"""
    symbol = clean_symbol(symbol)
    raw = _call(data, symbol)
    p = {}
    for k, (_, field, *_rest) in PARAMS.items():
        if field and raw.get(field) is not None:
            p[k] = float(raw[field])
    if "capitalExpenditurePct" in p:
        p["capitalExpenditurePct"] = abs(p["capitalExpenditurePct"])
    for k, field in EXTRA.items():
        if raw.get(field) is not None:
            p[k] = float(raw[field])
    try:
        cf = data.fmp("cash-flow-statement", symbol=symbol, period="annual", limit=1)[0]
        inc = data.fmp("income-statement", symbol=symbol, period="annual", limit=1)[0]
        cfo = cf.get("netCashProvidedByOperatingActivities") or cf.get("operatingCashFlow")
        p["operatingCashFlowPct"] = cfo / inc["revenue"] * 100
    except (ApiError, LookupError, TypeError, ZeroDivisionError):
        pass
    return p, raw


def to_api(params: dict) -> dict:
    """介面一律用百分比；FMP 有些參數要小數（0.27），有些要百分比（4.5）。"""
    return {k: round(v if k in AS_PERCENT else v / 100, 6) for k, v in params.items() if v is not None}


def value(data: Data, symbol, params) -> dict:
    return _call(data, clean_symbol(symbol), **to_api(params))


def capm(params) -> float | None:
    try:
        return params["riskFreeRate"] + params["beta"] * params["marketRiskPremium"]
    except KeyError:
        return None


def validate(r: dict) -> list[tuple[str, bool, str]]:
    v, price, ev = r.get("equityValuePerShare") or 0, r.get("price") or 0, r.get("enterpriseValue") or 0
    pv, tv = r.get("sumPvUfcf") or 0, r.get("presentTerminalValue") or 0
    out = [("每股估值在 10 至 10,000 美元之間", 10 <= v <= 10000, f"${v:,.2f}")]
    if price:
        gap = v / price - 1
        out.append(("與市價差距在 50% 以內", abs(gap) <= .5, f"{gap:+.1%}"))
    if ev:
        out.append(("企業價值等於兩段現值相加", abs(pv + tv - ev) < abs(ev) * .01, f"差 {(pv + tv) / ev - 1:+.2%}"))
        out.append(("終值占比在 50% 至 90% 之間", .5 <= tv / ev <= .9, f"{tv / ev:.1%}"))
    w, g = r.get("wacc"), r.get("longTermGrowthRate")
    if w is not None and g is not None:
        out.append(("WACC 高於永續成長率", w > g, f"{w:.2f}% 對 {g:.2f}%"))
    return out


def scenarios(data: Data, symbol, params, shifts=None) -> list[dict]:
    out = []
    for name, shift in (shifts or SCENARIOS).items():
        p = {k: v + shift.get(k, 0) for k, v in params.items()}
        r = value(data, symbol, p)
        out.append({"name": name, "value": r["equityValuePerShare"], "wacc": r.get("wacc"),
                    **{k: p.get(k) for k in ("revenueGrowthPct", "ebitdaPct", "costOfEquity")}})
    return out


def sensitivity(data: Data, symbol, params, base_value, change=.1) -> list[dict]:
    """每次只改一個參數（相對增減 10%），記錄每股價值的變化。"""
    out = []
    for k in SENSITIVITY:
        if not params.get(k):
            continue
        row = {"name": PARAMS[k][0].replace(" %", ""), "base": params[k]}
        for side, m in (("up", 1 + change), ("down", 1 - change)):
            row[side] = value(data, symbol, {**params, k: params[k] * m})["equityValuePerShare"] / base_value - 1
        out.append(row)
    return sorted(out, key=lambda r: -max(abs(r["up"]), abs(r["down"])))


# ---------- 估值方法選擇 ----------
METHODS = [
    ("DCF 現金流折現", "絕對估值", "現金流穩定、可預測的公司", "成長率、折現率稍有變動，結果就差很多"),
    ("DDM 股利折現", "絕對估值", "長期穩定配息的公司", "不適合不配息或股利不穩的公司"),
    ("NAV 淨資產價值", "絕對估值", "資產密集型企業、控股公司", "帳面資產可能與市價有落差"),
    ("P/E、PEG", "相對估值", "穩定獲利的公司；PEG 另考慮成長率", "虧損或獲利大起大落時失真"),
    ("P/B", "相對估值", "銀行、保險等資產為主的公司", "不適合輕資產公司"),
    ("EV/EBITDA", "相對估值", "折舊高、負債差異大的公司", "忽略資本支出需求"),
    ("P/S、EV/Sales", "相對估值", "有營收但尚未獲利的公司", "沒有考慮何時能獲利"),
]


def relative_value(multiple, per_share):
    return multiple * per_share


def ddm(dividend, required, growth):
    """高登成長模型。dividend 為最近一年股利，報酬率與成長率為小數。"""
    if required <= growth:
        raise ApiError("要求報酬率必須高於股利成長率")
    return dividend * (1 + growth) / (required - growth)
