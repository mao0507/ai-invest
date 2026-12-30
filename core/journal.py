"""投資日誌。先進先出（FIFO）計算損益。"""
import io

import pandas as pd

from .data import Data
from .http import ApiError

COLUMNS = ["Date", "Type", "Symbol", "Name", "Price", "Quantity", "Reason"]


def read(text: str) -> tuple[pd.DataFrame, list[str]]:
    """讀取並檢查日誌，回傳 (資料, 提醒)。有錯誤時會指出是哪一列。"""
    try:
        df = pd.read_csv(io.StringIO(text.lstrip("\ufeff")), dtype=str, skipinitialspace=True)
    except (pd.errors.EmptyDataError, pd.errors.ParserError) as e:
        raise ApiError("CSV 讀取失敗。理由裡若有半形逗號，整格要用雙引號包起來") from e
    return validate(df)


def validate(df):
    missing = [c for c in COLUMNS if c not in df]
    if missing:
        raise ApiError("缺少欄位：" + "、".join(missing))
    df = df[COLUMNS].dropna(how="all").copy()
    if df.empty:
        raise ApiError("日誌沒有任何交易")
    for c in ("Type", "Symbol", "Name", "Reason"):
        df[c] = df[c].fillna("").astype(str).str.strip()
    df["Type"], df["Symbol"] = df["Type"].str.capitalize(), df["Symbol"].str.upper()
    df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d", errors="coerce")
    for c in ("Price", "Quantity"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    errors = []
    for n, r in enumerate(df.itertuples(), start=2):
        bad = [t for ok, t in ((pd.notna(r.Date), "日期要用 YYYY-MM-DD"), (r.Type in ("Buy", "Sell"), "Type 只能是 Buy 或 Sell"),
                               (bool(r.Symbol), "缺少代碼"), (r.Price > 0, "價格要大於 0"), (r.Quantity > 0, "數量要大於 0")) if not ok]
        if bad:
            errors.append(f"第 {n} 列：" + "、".join(bad))
    if errors:
        raise ApiError("\n\n".join(errors[:10]))
    # 同一天先買後賣；其餘維持原本順序
    df = df.assign(_o=(df["Type"] == "Sell").astype(int)).sort_values(["Date", "_o"], kind="stable")
    df = df.drop(columns="_o").reset_index(drop=True)
    notes, held = [], {}
    for r in df.itertuples():
        held[r.Symbol] = held.get(r.Symbol, 0) + (r.Quantity if r.Type == "Buy" else -r.Quantity)
        if held[r.Symbol] < -1e-6:
            notes.append(f"{r.Date:%Y-%m-%d} 賣出 {r.Symbol} 的數量超過持有，超出的部分不計損益")
            held[r.Symbol] = 0
        if not r.Reason:
            notes.append(f"{r.Date:%Y-%m-%d} {r.Symbol} 沒有寫理由")
    if (df["Date"] > pd.Timestamp.today()).any():
        notes.append("有未來日期的交易")
    return df, notes


def fifo(df, prices: dict) -> dict:
    """prices 缺少的股票，持倉列為「無報價」，不會當成 0 元計算。"""
    lots, sells = {}, []
    for r in df.itertuples():
        q = lots.setdefault(r.Symbol, [])
        if r.Type == "Buy":
            q.append([r.Date, r.Price, r.Quantity])
            continue
        left, cost, sold, days = r.Quantity, 0., 0., 0.
        while left > 1e-9 and q:
            use = min(left, q[0][2])
            cost, sold, days = cost + use * q[0][1], sold + use, days + use * (r.Date - q[0][0]).days
            left -= use
            q[0][2] -= use
            if q[0][2] <= 1e-9:
                q.pop(0)
        if sold:
            sells.append(dict(date=r.Date, symbol=r.Symbol, quantity=sold, price=r.Price, avg_cost=cost / sold,
                              pnl=r.Price * sold - cost, ret=r.Price * sold / cost - 1, days=days / sold))
    names = df.groupby("Symbol")["Name"].first()
    held = []
    for s, q in lots.items():
        if not q:
            continue
        n, cost = sum(x[2] for x in q), sum(x[1] * x[2] for x in q)
        p = prices.get(s)
        held.append(dict(symbol=s, name=names[s], quantity=n, avg_cost=cost / n, price=p, cost=cost,
                         value=p * n if p else None, pnl=p * n - cost if p else None, ret=p * n / cost - 1 if p else None))
    held = pd.DataFrame(held, columns=["symbol", "name", "quantity", "avg_cost", "price", "cost", "value", "pnl", "ret"])
    sells = pd.DataFrame(sells, columns=["date", "symbol", "quantity", "price", "avg_cost", "pnl", "ret", "days"])
    buys = df[df["Type"] == "Buy"]
    invested = float((buys["Price"] * buys["Quantity"]).sum())
    realized, unrealized = float(sells["pnl"].sum()), float(pd.to_numeric(held["pnl"]).sum())
    unpriced = held.loc[held["price"].isna(), "symbol"].tolist()
    return {"held": held, "sells": sells, "invested": invested, "realized": realized,
            "unrealized": None if unpriced and len(unpriced) == len(held) else unrealized, "unpriced": unpriced,
            "value": float(pd.to_numeric(held["value"]).sum()),
            "total_return": (realized + unrealized) / invested if invested and not unpriced else None,
            "win_rate": float((sells["pnl"] > 0).mean()) if len(sells) else None,
            "days": float((sells["days"] * sells["quantity"]).sum() / sells["quantity"].sum()) if len(sells) else None}


def benchmark(data: Data, df, symbol="SPY") -> dict | None:
    """同一筆錢在同一天改買 SPY 的報酬：買進時買入，賣出時依相同股數比例賣出。"""
    px = data.prices(symbol, df["Date"].min().date())["close"]

    def at(d):
        s = px.loc[:d]
        return float(s.iloc[-1] if len(s) else px.iloc[0])

    invested, back, pos = 0., 0., {}
    for r in df.itertuples():
        shares, units = pos.get(r.Symbol, (0., 0.))
        if r.Type == "Buy":
            amount = r.Price * r.Quantity
            invested += amount
            pos[r.Symbol] = (shares + r.Quantity, units + amount / at(r.Date))
        elif shares > 0:
            part = min(r.Quantity / shares, 1)
            back += units * part * at(r.Date)
            pos[r.Symbol] = (shares * (1 - part), units * (1 - part))
    back += sum(u for _, u in pos.values()) * float(px.iloc[-1])
    return {"symbol": symbol, "return": back / invested - 1} if invested else None
