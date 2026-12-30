"""內部人交易。"""
import pandas as pd

# 代碼: (中文, 分類, 參考價值 0-5, 說明)
CODES = {
    "P": ("公開市場買進", "一般交易", 5, "用自己的錢買，最值得注意"),
    "S": ("公開市場賣出", "一般交易", 2, "原因很多，要搭配其他交易判斷"),
    "V": ("自願提前申報", "一般交易", 0, "只表示申報時間"),
    "A": ("公司授予獎勵", "薪酬計畫", 1, "薪酬的一部分"),
    "D": ("賣回給公司", "薪酬計畫", 1, "技術性交易"),
    "F": ("以股票抵稅或付款", "薪酬計畫", 1, "常與 M、S 一起出現"),
    "I": ("全權委託交易", "薪酬計畫", 2, "要看申報內容"),
    "M": ("行使或轉換選擇權", "薪酬計畫", 1, "薪酬計畫的正常流程"),
    "C": ("衍生品轉換", "衍生證券", 1, "技術性交易"),
    "E": ("空頭部位到期", "衍生證券", 1, "技術性交易"),
    "H": ("多頭部位到期", "衍生證券", 1, "技術性交易"),
    "O": ("價外行權", "衍生證券", 1, "少見"),
    "X": ("價內行權", "衍生證券", 2, "一般行權"),
    "G": ("贈與", "其他豁免", 0, "無參考價值"),
    "L": ("小額取得", "其他豁免", 1, "金額小，通常忽略"),
    "W": ("遺囑或繼承", "其他豁免", 0, "無參考價值"),
    "Z": ("信託操作", "其他豁免", 1, "技術性交易"),
    "J": ("其他", "特殊", 1, "要看申報註腳"),
    "K": ("股權互換", "特殊", 2, "較複雜的金融操作"),
    "U": ("要約收購", "特殊", 3, "與併購有關"),
}


def _f(x):
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def parse(raw: list) -> pd.DataFrame:
    rows = []
    for t in raw:
        kind = str(t.get("transactionType") or "").strip()
        # 只看「-」前面的代碼，避免 L-Small、K-Swap 因含有 S 而被當成賣出
        code = kind.split("-")[0].upper() if kind else ""
        qty, price = _f(t.get("securitiesTransacted")), _f(t.get("price"))
        rows.append(dict(date=pd.to_datetime(t.get("transactionDate"), errors="coerce"), symbol=t.get("symbol", ""),
                         name=t.get("reportingName", ""), cik=str(t.get("reportingCik") or ""),
                         role=t.get("typeOfOwner", ""), code=code, kind=CODES.get(code, ("未標示",))[0], quantity=qty,
                         price=price, amount=qty * price, owned=_f(t.get("securitiesOwned")),
                         url=t.get("url") or t.get("link") or ""))
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.sort_values("date", ascending=False).reset_index(drop=True)
    df["planned"] = _planned(df)
    return df


def _planned(df, days=2):
    """賣出前後兩天內，同一人也有行權（M）與抵稅（F），較像薪酬變現而不是主動賣出。"""
    out = pd.Series(False, index=df.index)
    for _, g in df.groupby(["cik", "symbol"]):
        for i, r in g[g["code"] == "S"].iterrows():
            near = g[(g["date"] - r["date"]).abs() <= pd.Timedelta(days=days)]["code"]
            out[i] = {"M", "F"} <= set(near)
    return out


def summary(df) -> dict:
    b, s = df[df["code"] == "P"], df[df["code"] == "S"]
    return {"total": len(df), "buys": len(b), "sells": len(s), "buy_amount": b["amount"].sum(),
            "sell_amount": s["amount"].sum(), "planned": int(s["planned"].sum()), "people": df["cik"].nunique(),
            "companies": df["symbol"].nunique(), "buyers": b["cik"].nunique()}
