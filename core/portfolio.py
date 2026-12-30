"""風險屬性、投資組合、ETF 比較與壓力測試。"""
import io
import json
import re

import numpy as np
import pandas as pd

from . import indicators as ind
from .data import Data, clean_symbol, is_tw, years_ago
from .http import ApiError

SECTORS = {"Technology": "資訊科技", "Communication Services": "通訊服務", "Consumer Cyclical": "非必需消費",
           "Consumer Defensive": "必需消費", "Healthcare": "醫療保健", "Financial Services": "金融",
           "Industrials": "工業", "Energy": "能源", "Basic Materials": "原材料", "Real Estate": "房地產",
           "Utilities": "公用事業"}
_ALIAS = {"Consumer Discretionary": "Consumer Cyclical", "Consumer Staples": "Consumer Defensive",
          "Information Technology": "Technology", "Health Care": "Healthcare", "Financials": "Financial Services",
          "Financial": "Financial Services", "Materials": "Basic Materials"}
TRAITS = {"Consumer Defensive": "防禦", "Healthcare": "防禦", "Utilities": "防禦、利率敏感", "Energy": "週期、通膨受惠",
          "Basic Materials": "週期、通膨受惠", "Industrials": "週期", "Consumer Cyclical": "週期",
          "Technology": "成長", "Communication Services": "成長", "Financial Services": "利率敏感、週期",
          "Real Estate": "利率敏感"}


def sector_key(name):
    return _ALIAS.get(name, name) or "Unknown"


def sector_name(key):
    return SECTORS.get(key, "未分類")


# ---------- 風險屬性 ----------
PROFILES = ["保守型", "穩健型", "平衡型", "成長型", "積極型"]
PROFILE_LIMIT = dict(zip(PROFILES, (25, 40, 55, 70, 100)))   # 各類型可接受的組合風險分數上限
DIMENSIONS = {"financial": "財務狀況", "experience": "投資經驗", "goal": "投資目標", "tolerance": "風險承受度"}
WEIGHTS = {"financial": .25, "experience": .15, "goal": .25, "tolerance": .35}

QUESTIONS = [  # 簡易問卷。選項由低風險到高風險
    ("financial", "緊急預備金可以支付幾個月的生活費？", ["不到 1 個月", "1 至 3 個月", "3 至 6 個月", "6 個月以上"]),
    ("financial", "每月負債還款占收入多少？", ["超過 50%", "30% 至 50%", "10% 至 30%", "10% 以下或沒有負債"]),
    ("experience", "你有多少年的股票或基金投資經驗？", ["沒有", "不到 2 年", "2 至 5 年", "5 年以上"]),
    ("experience", "你經歷過自己的部位下跌 20% 以上嗎？", ["沒有投資過", "沒有遇過", "遇過，當時賣出了", "遇過，並照計畫處理"]),
    ("goal", "這筆錢預計多久後要用？", ["1 年內", "1 至 3 年", "3 至 7 年", "7 年以上"]),
    ("goal", "你最重視什麼？", ["本金不能虧", "打敗定存", "穩定成長", "長期最大成長"]),
    ("tolerance", "投資 100 萬，一個月後剩 80 萬，你會？", ["全部賣出", "賣掉一部分", "不動作，持續觀察", "照原計畫執行"]),
    ("tolerance", "一年內最多能接受多少虧損？", ["5% 以內", "10%", "20%", "30% 以上"]),
]


def score_answers(answers: list[int]) -> dict:
    parts = {k: [] for k in DIMENSIONS}
    for (dim, _, options), a in zip(QUESTIONS, answers):
        parts[dim].append(a / (len(options) - 1) * 100)
    parts = {k: round(sum(v) / len(v)) for k, v in parts.items()}
    total = round(sum(parts[k] * WEIGHTS[k] for k in parts))
    return {"total": total, "type": PROFILES[min(total // 20, 4)], **parts}


# ---------- 讀取持股 ----------
def read_holdings(text: str, need_cost=False) -> pd.DataFrame:
    """代碼,股數[,成本]；有沒有標題列都可以。"""
    try:
        df = pd.read_csv(io.StringIO(text.lstrip("\ufeff")), header=None, dtype=str, skipinitialspace=True)
    except (pd.errors.EmptyDataError, pd.errors.ParserError):
        raise ApiError("CSV 是空的或格式不正確") from None
    if df.shape[1] < 2:
        raise ApiError("CSV 至少要有「代碼、股數」兩欄")
    if pd.isna(pd.to_numeric(df.iloc[0, 1], errors="coerce")):
        df = df.iloc[1:]
    out = pd.DataFrame({"symbol": [clean_symbol(x) for x in df[0]],
                        "quantity": pd.to_numeric(df[1], errors="coerce"),
                        "cost": pd.to_numeric(df[2], errors="coerce") if df.shape[1] > 2 else np.nan})
    if out.empty or out["quantity"].isna().any() or (out["quantity"] <= 0).any():
        raise ApiError("股數必須都是大於 0 的數字")
    if need_cost and out["cost"].isna().any():
        raise ApiError("每一列都要有買進成本")
    out["value"] = out["quantity"] * out["cost"]
    g = out.groupby("symbol", sort=False).agg(quantity=("quantity", "sum"), value=("value", lambda s: s.sum(min_count=len(s))))
    g["cost"] = g["value"] / g["quantity"]                       # 同一檔出現多次就合併
    return g.drop(columns="value").reset_index()


# ---------- 組合風險 ----------
def vol_score(vol, continuous=False):
    """預設分三級（30/60/90）；continuous 用連續公式：波動率 × 2.5，上限 100。"""
    return min(vol * 250, 100) if continuous else 30 if vol < .20 else 60 if vol < .35 else 90


def asset_risk(vol, beta=None, continuous=False):
    v = vol_score(vol, continuous)
    return v if beta is None else v * .7 + max(0, min(beta * 50, 100)) * .3


def portfolio_risk(data: Data, weights: dict, use_beta=True, continuous=False) -> dict:
    """weights 為 {代碼: 百分比}，可含 CASH，合計必須是 100。任何一檔抓不到就停止，不給偏低的分數。"""
    if abs(sum(weights.values()) - 100) > .01:
        raise ApiError(f"比例合計是 {sum(weights.values()):g}%，必須等於 100%")
    rows, returns, failed = [], {}, []
    for s, w in weights.items():
        if s == "CASH":
            rows.append(dict(symbol="CASH", name="現金", sector="現金", weight=w / 100, ret=0., vol=0.,
                             drawdown=0., beta=None, risk=0.))
            continue
        try:
            close = data.prices(s, years_ago(1))["close"]
            vol = ind.annual_volatility(close)
            if vol is None:
                raise ApiError(f"{s} 的股價不足 20 天")
            if is_tw(s):
                info = data.tw_info(s)
                p = {"companyName": info["name"], "sector": info["industry"]}
            else:
                p = data.profile(s)
        except ApiError as e:
            failed.append(f"{s}：{e}")
            continue
        beta = p.get("beta") if use_beta else None
        beta = float(beta) if beta not in (None, "", 0) else None
        returns[s] = close.pct_change()
        rows.append(dict(symbol=s, name=p.get("companyName", s), sector=sector_key(p.get("sector")), weight=w / 100,
                         ret=float(close.iloc[-1] / close.iloc[0] - 1), vol=vol, drawdown=ind.max_drawdown(close),
                         beta=beta, risk=asset_risk(vol, beta, continuous)))
    if failed:
        raise ApiError("以下標的抓不到資料，補齊前不計算分數，以免結果偏低：\n\n" + "\n\n".join(failed))
    df = pd.DataFrame(rows)
    score = float((df["risk"] * df["weight"]).sum())
    out = {"df": df, "score": score, "vol": None, "corr": None, "diversification": None}
    if returns:
        r = pd.DataFrame(returns).dropna()
        w = df.set_index("symbol")["weight"].reindex(r.columns)
        if len(r) >= 20:
            out["vol"] = float(np.sqrt(w @ (r.cov() * 252) @ w))      # 考慮股票之間的相關性
            simple = float((df["vol"] * df["weight"]).sum())
            out["diversification"] = 1 - out["vol"] / simple if simple else None
            out["corr"] = r.corr()
    stock = df[df["symbol"] != "CASH"]
    sec = stock.groupby("sector")["weight"].sum().sort_values(ascending=False)
    out["sectors"] = sec
    notes = [f"{r.symbol} 占 {r.weight:.0%}，單一持股超過 20%" for r in stock.itertuples() if r.weight > .2]
    notes += [f"{sector_name(k) if k in SECTORS else k} 占 {v:.0%}，單一產業超過 40%" for k, v in sec.items() if v > .4]
    out["notes"] = notes
    return out


# ---------- ETF 比較 ----------
_SUFFIX = {"TW": "台灣", "TWO": "台灣", "HK": "中國／香港", "SS": "中國／香港", "SZ": "中國／香港", "KS": "南韓",
           "KQ": "南韓", "NS": "印度", "BO": "印度", "SA": "巴西", "JO": "南非", "SR": "沙烏地阿拉伯", "MX": "墨西哥",
           "BK": "泰國", "JK": "印尼", "KL": "馬來西亞", "IS": "土耳其", "WA": "波蘭", "AT": "希臘", "QA": "卡達",
           "AE": "阿聯", "KW": "科威特", "SN": "智利", "PS": "菲律賓", "T": "日本", "L": "英國", "TO": "加拿大",
           "DE": "德國", "PA": "法國", "AX": "澳洲", "SW": "瑞士"}
_ISIN = {"TW": "台灣", "HK": "中國／香港", "CN": "中國／香港", "KR": "南韓", "IN": "印度", "BR": "巴西", "ZA": "南非",
         "SA": "沙烏地阿拉伯", "MX": "墨西哥", "TH": "泰國", "ID": "印尼", "MY": "馬來西亞", "TR": "土耳其", "PL": "波蘭",
         "GR": "希臘", "QA": "卡達", "AE": "阿聯", "KW": "科威特", "CL": "智利", "PH": "菲律賓", "JP": "日本",
         "GB": "英國", "CA": "加拿大", "DE": "德國", "FR": "法國", "AU": "澳洲", "CH": "瑞士", "HU": "匈牙利",
         "CZ": "捷克", "EG": "埃及", "CO": "哥倫比亞", "PE": "秘魯", "NL": "荷蘭"}


UNKNOWN = "無法判斷"
_NOISE = set("LTD LIMITED CO COMPANY CORP CORPORATION INC PLC GROUP GPO HOLDING HOLDINGS THE SA BHD PCL TBK PT ADR ADS "
             "CLASS A B H SHARES AG NV JSC PJSC SAB DE CV OF AND PUBLIC BERHAD".split())


def _norm(name):
    words = re.sub(r"[^A-Z0-9 ]", " ", name.upper()).split()
    return " ".join(w for w in words if w not in _NOISE)


def _country(asset, isin):
    suffix = asset.rsplit(".", 1)[1] if "." in asset else ""
    if suffix in _SUFFIX:
        return _SUFFIX[suffix]
    code = isin[:2]
    if code in ("KY", "BM"):          # 註冊在開曼、百慕達，多為中港企業，但無法確定
        return "境外註冊（多為中港）"
    if code == "US":
        return "美國掛牌／ADR"
    return _ISIN.get(code, UNKNOWN)          # 沒有依據就標示未知，不用代碼長相猜測


def _ticker(asset):
    base = asset.rsplit(".", 1)[0] if asset.rsplit(".", 1)[-1] in _SUFFIX else asset
    return base.lstrip("0") if base.isdigit() else base          # 0700.HK 與 700.HK 視為同一檔


def parse_etf(raw) -> pd.DataFrame:
    """讀取 FMP 格式的成分股（JSON 或 CSV），剔除現金類項目。"""
    if isinstance(raw, (bytes, str)):
        text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw
        try:
            raw = json.loads(text)
        except ValueError:
            try:
                raw = pd.read_csv(io.StringIO(text), dtype={"asset": str}).to_dict("records")
            except pd.errors.ParserError:
                raise ApiError("成分股檔案必須是 JSON 或 CSV") from None
    df = pd.DataFrame(raw)
    if df.empty or not {"asset", "weightPercentage"} <= set(df.columns):
        raise ApiError("成分股檔案要有 asset 與 weightPercentage 欄位")
    for c in ("asset", "name", "isin"):
        df[c] = df[c].fillna("").astype(str).str.strip() if c in df else ""
    df["weight"] = pd.to_numeric(df["weightPercentage"], errors="coerce").fillna(0)
    cash = ((df["asset"] == "") & (df["isin"] == "")) | df["name"].str.contains(r"\bCASH\b|CSH FND|TREASURY SL", case=False)
    other = float(df.loc[cash, "weight"].sum())
    df = df[~cash].copy()
    df["country"] = [_country(a, i) for a, i in zip(df["asset"], df["isin"])]
    market = df["country"].replace({"境外註冊（多為中港）": "中國／香港"})
    df["key"] = [f"{m}:{_ticker(a)}" if a else i for a, i, m in zip(df["asset"], df["isin"], market)]
    out = df.groupby("key", as_index=False).agg(asset=("asset", "first"), name=("name", "first"),
                                                country=("country", "first"), weight=("weight", "sum"))
    out = out.sort_values("weight", ascending=False).reset_index(drop=True)
    out.attrs["cash"] = other
    return out


def _align(a, b):
    """同一家公司在兩份清單的代碼可能不同。名稱完全相同時，改用國別較明確的那一筆代碼。"""
    a, b = a.copy(), b.copy()
    weak = {UNKNOWN, "美國掛牌／ADR", "境外註冊（多為中港）"}
    for x, y in ((a, b), (b, a)):
        x["norm"], y["norm"] = x["name"].map(_norm), y["name"].map(_norm)
        ref = y[~y["country"].isin(weak) & (y["norm"] != "")].drop_duplicates("norm").set_index("norm")
        hit = x["country"].isin(weak) & x["norm"].isin(ref.index)
        x.loc[hit, "key"] = x.loc[hit, "norm"].map(ref["key"])
        x.loc[hit, "country"] = x.loc[hit, "norm"].map(ref["country"])
    merge = lambda d: d.groupby("key", as_index=False).agg(
        asset=("asset", "first"), name=("name", "first"), country=("country", "first"), weight=("weight", "sum")
    ).sort_values("weight", ascending=False)
    return merge(a), merge(b)


def compare_etf(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    a, b = _align(a, b)
    m = a.merge(b, on="key", how="outer", suffixes=("_a", "_b"))
    m["name"] = m["name_a"].fillna(m["name_b"])
    m["asset"] = m["asset_a"].fillna(m["asset_b"])
    m[["weight_a", "weight_b"]] = m[["weight_a", "weight_b"]].fillna(0.)
    m["diff"] = m["weight_a"] - m["weight_b"]
    top = set(a.head(20)["key"]) | set(b.head(20)["key"])
    c = pd.DataFrame({"a": a.groupby("country")["weight"].sum(), "b": b.groupby("country")["weight"].sum()}).fillna(0.)
    c["diff"] = c["a"] - c["b"]
    return {"overlap": float(m[["weight_a", "weight_b"]].min(axis=1).sum()),
            "common": int(((m["weight_a"] > 0) & (m["weight_b"] > 0)).sum()),
            "top": m[m["key"].isin(top)].sort_values(["weight_a", "weight_b"], ascending=False)[
                ["asset", "name", "weight_a", "weight_b", "diff"]].reset_index(drop=True),
            "country": c.sort_values("a", ascending=False),
            "unknown": (float(a.loc[a["country"] == UNKNOWN, "weight"].sum()),
                        float(b.loc[b["country"] == UNKNOWN, "weight"].sum()))}


# ---------- 壓力測試 ----------
_ORDER = ["Technology", "Communication Services", "Consumer Cyclical", "Consumer Defensive", "Healthcare",
          "Financial Services", "Industrials", "Energy", "Basic Materials", "Real Estate", "Utilities"]


def _s(name, event, sp, weeks, *impact):
    return dict(name=name, event=event, sp500=sp, weeks=weeks, impact=dict(zip(_ORDER, impact)))


# 各產業 SPDR ETF（XLK、XLC、XLY、XLP、XLV、XLF、XLI、XLE、XLB、XLRE、XLU）在期間內的收盤價漲跌，不含股利。
# 2008 年 XLC、XLRE 尚未成立，改用 VOX、IYR。來源：Yahoo Finance；重算：uv run python scripts/stress_data.py
STRESS = {s["name"]: s for s in [
    _s("2008 金融危機", "2008-09-12（雷曼兄弟破產前）至 2008-11-20", -.399, 10, -.394, -.409, -.477, -.247, -.273, -.556, -.414, -.420, -.478, -.611, -.282),
    _s("2018 貿易戰", "2018-09-20 至 2018-12-24，美中貿易戰與升息", -.198, 14, -.233, -.203, -.219, -.119, -.146, -.230, -.245, -.283, -.224, -.110, -.033),
    _s("2020 疫情與油價崩盤", "2020-02-19 至 2020-03-23，COVID-19 與油價暴跌", -.339, 5, -.315, -.300, -.338, -.246, -.283, -.433, -.420, -.570, -.366, -.383, -.360),
    _s("2022 俄烏戰爭", "2022-02-09 至 2022-03-08，俄羅斯入侵烏克蘭前後", -.091, 4, -.125, -.108, -.135, -.051, -.049, -.131, -.053, .126, -.070, -.042, .029),
    _s("2022 激進升息", "2022-01-03 至 2022-10-12，聯準會快速升息", -.254, 40, -.336, -.391, -.339, -.123, -.126, -.234, -.192, .400, -.233, -.338, -.132),
    _s("2025 全球關稅戰", "2025-04-02 至 2025-04-08，美國宣布全面關稅", -.121, 1, -.142, -.111, -.133, -.064, -.078, -.124, -.125, -.188, -.146, -.119, -.080),
]}


def stress_impact(sector, beta, vol, severity=1.0):
    """產業影響 × 嚴重度 × Beta ×（1 + 波動率 × 0.1）。跌幅最多 100%，股價不會變成負數。"""
    return max(sector * severity * beta * (1 + vol * .1), -1.0)


def stress_test(data: Data, holdings: pd.DataFrame, impact: dict, severity=1.0) -> dict:
    rows, skipped = [], []
    for h in holdings.itertuples():
        try:
            if is_tw(h.symbol):
                raise ApiError("壓力測試的產業分類只支援美股")
            p = data.profile(h.symbol)
            price = float(p.get("price") or 0)
            sec = sector_key(p.get("sector"))
            if price <= 0:
                raise ApiError("沒有報價")
            if impact.get(sec) is None:
                raise ApiError(f"產業「{p.get('sector')}」不在情境內")
            vol = ind.annual_volatility(data.prices(h.symbol, years_ago(1))["close"])
        except ApiError as e:
            skipped.append(f"{h.symbol}：{e}")
            continue
        beta, notes = p.get("beta"), []
        if beta in (None, "", 0):
            beta = 1.0
            notes.append("Beta 用 1")
        if vol is None:
            vol = .20
            notes.append("波動率用 20%")
        chg = stress_impact(impact[sec], float(beta), vol, severity)
        if chg <= -1:
            notes.append("已達跌幅上限")
        now = price * h.quantity
        rows.append(dict(symbol=h.symbol, sector=sec, quantity=h.quantity, cost=h.cost, price=price, beta=float(beta),
                         vol=vol, change=chg, after=price * (1 + chg), value=now, value_after=now * (1 + chg),
                         loss=now * chg, note="、".join(notes)))
    if not rows:
        raise ApiError("沒有可以測試的持股：\n\n" + "\n\n".join(skipped))
    df = pd.DataFrame(rows).sort_values("loss").reset_index(drop=True)
    total, after = df["value"].sum(), df["value_after"].sum()
    df["weight"] = df["value"] / total
    chg = after / total - 1
    return {"df": df, "skipped": skipped, "total": total, "after": after, "change": chg,
            "level": "高風險" if chg < -.15 else "中風險" if chg < -.05 else "低風險",
            "concentrated": df[df["weight"] > .2][["symbol", "weight"]].to_dict("records"),
            "vs_cost": after - (df["cost"] * df["quantity"]).sum() if df["cost"].notna().all() else None}


def scenario_prompt(text):
    return ("依下面的假設情境，估計美股各產業的可能跌幅。這是壓力測試的假設，不是預測。\n"
            f"<data>{text}</data>\n"
            "輸出 JSON：{\"summary\": \"兩句話說明\", \"sp500\": 小數, \"weeks\": 整數, \"impact\": {產業: 小數}, "
            "\"reason\": \"傳導路徑\"}。\n"
            f"impact 必須包含這 11 個產業：{', '.join(_ORDER)}；數值介於 -0.6 與 0.4 之間，跌 20% 寫成 -0.2。")


def check_scenario(d: dict) -> dict:
    impact = d.get("impact") if isinstance(d, dict) else None
    try:
        clean = {k: max(-.6, min(.4, float(impact[k]))) for k in _ORDER}
    except (KeyError, TypeError, ValueError):
        raise ApiError("AI 產生的情境缺少產業或數字格式不對，請再試一次") from None
    return {**d, "impact": clean}
