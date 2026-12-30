"""財報與經濟事件提醒。"""
from datetime import date

import pandas as pd

# 產業: (敏感度, 高影響關鍵字, 一般關鍵字)
RULES = {
    "Technology": (.8, ["Interest Rate", "GDP"], ["CPI", "Inflation", "Consumer Confidence", "Manufacturing PMI", "Retail Sales", "Unemployment"]),
    "Financial Services": (1., ["Interest Rate", "Fed "], ["CPI", "PPI", "Inflation", "Treasury", "Unemployment", "GDP"]),
    "Energy": (.9, ["Oil", "Crude"], ["Petroleum", "Natural Gas", "Energy", "OPEC", "Industrial Production"]),
    "Consumer Cyclical": (.7, ["Retail Sales", "Consumer Confidence"], ["Consumer Spending", "Unemployment", "Wage", "GDP", "CPI"]),
    "Healthcare": (.4, ["Healthcare", "Drug"], ["GDP", "CPI", "Medicare", "FDA"]),
    "Industrials": (.7, ["Manufacturing PMI", "Trade"], ["Industrial Production", "GDP", "Tariff", "Exports", "Imports"]),
    "Consumer Defensive": (.3, ["CPI"], ["Inflation", "Consumer Spending", "Retail Sales"]),
    "Real Estate": (.9, ["Interest Rate", "Housing"], ["Fed ", "Mortgage", "Construction", "Building Permits"]),
    "Communication Services": (.6, ["GDP"], ["Consumer Confidence", "Interest Rate", "Advertising", "Retail Sales"]),
    "Utilities": (.5, ["Interest Rate"], ["Energy", "Natural Gas", "Inflation"]),
    "Basic Materials": (.8, ["Manufacturing PMI"], ["Industrial Production", "GDP", "Trade", "China", "Commodity"]),
}
COUNTRIES = {"US": "美國", "TW": "台灣", "CN": "中國", "JP": "日本", "KR": "南韓", "EU": "歐元區", "DE": "德國",
             "FR": "法國", "UK": "英國", "CA": "加拿大", "IN": "印度", "AU": "澳洲", "BR": "巴西", "MX": "墨西哥",
             "SG": "新加坡", "HK": "香港", "CH": "瑞士", "NL": "荷蘭"}
IMPACT = {"High": 1., "Medium": .7, "Low": .4}
IMPACT_NAME = {"High": "高", "Medium": "中", "Low": "低"}


def priority(days):
    return "已過" if days < 0 else "緊急" if days <= 3 else "本週" if days <= 7 else "本月" if days <= 30 else "之後"


def match_earnings(cal: pd.DataFrame, symbols, start, end) -> list[dict]:
    d = pd.to_datetime(cal["reportDate"], errors="coerce")
    hit = cal[cal["symbol"].isin(symbols) & d.between(pd.Timestamp(start), pd.Timestamp(end))]
    return [dict(date=pd.Timestamp(r["reportDate"]).date(), type="財報", name=f"{r.get('name', r['symbol'])} 財報",
                 symbol=r["symbol"], country="", impact="High", relevance=1.0, affects=r["symbol"],
                 previous=None, estimate=r.get("estimate"), actual=None) for _, r in hit.iterrows()]


def match_economic(cal: pd.DataFrame, sectors: dict, home: dict, countries, levels, threshold=.2) -> list[dict]:
    """關聯度 = 產業（關鍵字 × 敏感度 × 權重）與國家（權重 × 影響程度）取大者，兩者都有再加 20%。"""
    out = []
    for r in cal.to_dict("records"):
        name, c, imp = str(r.get("event", "")), str(r.get("country", "")), str(r.get("impact", ""))
        if imp not in levels or (countries and c not in countries):
            continue
        text, hits = name.lower() + " ", []
        for s, w in sectors.items():
            if s in RULES:
                k, high, normal = RULES[s]
                m = 1. if any(x.lower() in text for x in high) else .6 if any(x.lower() in text for x in normal) else 0
                if m:
                    hits.append((s, m * k * w))
        by_sector, by_country = sum(h[1] for h in hits), home.get(c, 0) * IMPACT[imp]
        rel = max(by_sector, by_country) * (1.2 if by_sector and by_country else 1)
        d = pd.to_datetime(r.get("date"), errors="coerce")
        if rel > threshold and pd.notna(d):
            out.append(dict(date=d.date(), type="經濟", name=name, symbol="", country=c, impact=imp,
                            relevance=min(rel, 1.), affects=[h[0] for h in hits], previous=r.get("previous"),
                            estimate=r.get("estimate"), actual=r.get("actual")))
    return out


def arrange(events: list[dict], today=None) -> pd.DataFrame:
    today = today or date.today()
    df = pd.DataFrame(events)
    if df.empty:
        return df
    df["days"] = [(d - today).days for d in df["date"]]        # 用日期相減，今天的事件是 0 天
    df["priority"] = df["days"].map(priority)

    def big_gap(r):
        p, e = pd.to_numeric(r["previous"], errors="coerce"), pd.to_numeric(r["estimate"], errors="coerce")
        return bool(pd.notna(p) and pd.notna(e) and p != 0 and abs(e / p - 1) > .2)

    df["surprise"] = df.apply(big_gap, axis=1)                  # 預期與前值相差超過 20%
    return df.sort_values(["date", "relevance"], ascending=[True, False]).reset_index(drop=True)


def busy_weeks(df) -> list[dict]:
    """同一週內有兩個以上高影響事件。"""
    h = df[df["impact"] == "High"]
    if h.empty:
        return []
    week = pd.to_datetime(h["date"]).dt.to_period("W")
    return [dict(start=str(w.start_time.date()), end=str(w.end_time.date()), count=len(g), names=g["name"].tolist())
            for w, g in h.groupby(week) if len(g) >= 2]
