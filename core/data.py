"""資料來源：FMP（美股）、FinMind（台股）、Alpha Vantage（新聞與財報日曆）。

demo=True 時改用 core/demo.py 的模擬資料，不需要金鑰，也不會連線。
"""
import io
import re
from datetime import date, timedelta

import pandas as pd

from . import demo as demo_data
from .http import ApiError, cached_get

FMP = "https://financialmodelingprep.com/stable/"
FINMIND = "https://api.finmindtrade.com/api/v4/data"
AV = "https://www.alphavantage.co/query"
PRICE_COLS = ["open", "high", "low", "close", "volume"]


def is_tw(symbol: str) -> bool:
    """台股代碼：4 至 6 碼數字，可帶一個英文字尾（例如 2330、0050、00878、00631L）。"""
    return bool(re.fullmatch(r"\d{4,6}[A-Z]?", symbol.strip().upper()))


def clean_symbol(symbol: str) -> str:
    s = str(symbol or "").strip().upper()
    s = re.sub(r"\.(TW|TWO)$", "", s)
    if not re.fullmatch(r"[A-Z0-9.\-^]{1,12}", s):
        raise ApiError("股票代碼格式不正確")
    return s


class Data:
    def __init__(self, keys: dict | None = None, demo: bool = False):
        self.keys = keys or {}
        self.demo = demo

    # ---------- 底層 ----------
    def _key(self, name, label):
        k = self.keys.get(name, "").strip()
        if not k:
            raise ApiError(f"尚未填寫 {label} 金鑰，請到「首頁與設定」填入，或開啟示範模式")
        return k

    def fmp(self, path, ttl=1800, **params):
        if self.demo:
            return demo_data.fmp(path, params)

        def check(d):
            if isinstance(d, dict) and (d.get("Error Message") or d.get("error")):
                raise ApiError(f"FMP：{d.get('Error Message') or d.get('error')}")

        key = self._key("FMP_API_KEY", "FMP")
        return cached_get("FMP", FMP + path, {**params, "apikey": key}, ttl, check=check)

    def finmind(self, dataset, symbol, start, end=None):
        if self.demo:
            return demo_data.finmind(dataset, symbol, str(start), str(end or date.today()))

        def check(d):
            if not isinstance(d, dict) or d.get("status") != 200:
                raise ApiError(f"FinMind：{d.get('msg', '未知錯誤') if isinstance(d, dict) else '格式不正確'}")

        p = {"dataset": dataset, "data_id": symbol, "start_date": str(start),
             "token": self._key("FINMIND_TOKEN", "FinMind")}
        if end:
            p["end_date"] = str(end)
        return cached_get("FinMind", FINMIND, p, 3600, check=check).get("data", [])

    def alpha(self, function, as_text=False, **params):
        if self.demo:
            return demo_data.alpha(function, params)

        def check(d):
            # 額度用完時，Alpha Vantage 仍回傳 200，要看內容才知道
            if isinstance(d, str):
                text = d if d.lstrip().startswith("{") else ""
            else:
                text = " ".join(str(d.get(k, "")) for k in ("Error Message", "Note", "Information"))
            if text.strip():
                limited = re.search(r"rate limit|per day|per minute|frequency|premium", text, re.I)
                raise ApiError("Alpha Vantage：" + ("免費次數已用完，或需要付費方案" if limited
                                                    else text.strip()[:200]))

        p = {"function": function, "apikey": self._key("ALPHAVANTAGE_API_KEY", "Alpha Vantage"), **params}
        return cached_get("Alpha Vantage", AV, p, 3600, as_text, check)

    def _first(self, path, symbol, **kw):
        d = self.fmp(path, symbol=symbol, **kw)
        if isinstance(d, list):
            d = d[0] if d else None
        if not d:
            raise ApiError(f"找不到 {symbol} 的資料")
        return d

    # ---------- 價格 ----------
    def prices(self, symbol, start, end=None) -> pd.DataFrame:
        """日 K 線，索引為日期（舊到新）。台股與美股欄位一致。"""
        symbol = clean_symbol(symbol)
        end = end or date.today()
        if is_tw(symbol):
            rows = self.finmind("TaiwanStockPrice", symbol, start, end)
            df = pd.DataFrame(rows).rename(columns={"max": "high", "min": "low", "Trading_Volume": "volume"})
        else:
            rows = self.fmp("historical-price-eod/full", symbol=symbol, **{"from": str(start), "to": str(end)})
            if isinstance(rows, dict):
                rows = rows.get("historical", [])
            df = pd.DataFrame(rows)
        if df.empty:
            raise ApiError(f"找不到 {symbol} 在這段期間的股價")
        missing = {"date", *PRICE_COLS} - set(df.columns)
        if missing:
            raise ApiError(f"{symbol} 的股價資料缺少欄位：{', '.join(sorted(missing))}")
        df["date"] = pd.to_datetime(df["date"])
        df = df.drop_duplicates("date").set_index("date").sort_index()[PRICE_COLS]
        df = df.apply(pd.to_numeric, errors="coerce")
        # 台股停牌日會回傳 0，會讓均線與報酬率失真
        return df[df["close"] > 0].dropna(subset=["close"])

    def profile(self, symbol) -> dict:
        d = dict(self._first("profile", clean_symbol(symbol)))
        d["marketCap"] = d.get("marketCap") or d.get("mktCap") or 0
        return d

    def quote(self, symbol) -> float:
        p = float(self._first("quote", clean_symbol(symbol), ttl=300).get("price") or 0)
        if p <= 0:
            raise ApiError(f"{symbol} 沒有有效的報價")
        return p

    def tw_info(self, symbol) -> dict:
        rows = self.finmind("TaiwanStockInfo", symbol, "2020-01-01")
        r = rows[0] if rows else {}
        return {"name": r.get("stock_name", symbol), "industry": r.get("industry_category", "")}

    # ---------- 新聞與日曆 ----------
    def news(self, symbol) -> list:
        return self.alpha("NEWS_SENTIMENT", tickers=clean_symbol(symbol)).get("feed", [])

    def earnings_calendar(self) -> pd.DataFrame:
        df = pd.read_csv(io.StringIO(self.alpha("EARNINGS_CALENDAR", as_text=True, horizon="3month")))
        if "reportDate" not in df:
            raise ApiError("Alpha Vantage：財報日曆的格式不正確")
        return df

    def economic_calendar(self, start, end) -> pd.DataFrame:
        return pd.DataFrame(self.fmp("economic-calendar", **{"from": str(start), "to": str(end)}))

    def insider(self, symbol=None, cik=None) -> list:
        p = {"page": 0, "limit": 100}
        p.update({"symbol": clean_symbol(symbol)} if symbol else {"reportingCik": cik})
        d = self.fmp("insider-trading/search", **p)
        return d if isinstance(d, list) else []


def years_ago(n: float) -> date:
    return date.today() - timedelta(days=int(365.25 * n))
