"""重算 core/portfolio.py 的 STRESS：各產業 ETF 在危機期間的收盤價漲跌（不含股利）。

資料來源：Yahoo Finance 日收盤價（已還原分割）。執行：uv run python scripts/stress_data.py
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

URL = "https://query1.finance.yahoo.com/v8/finance/chart/"
# 順序與 core/portfolio.py 的 _ORDER 相同
ETFS = ["XLK", "XLC", "XLY", "XLP", "XLV", "XLF", "XLI", "XLE", "XLB", "XLRE", "XLU"]
PROXY_2008 = {"XLC": "VOX", "XLRE": "IYR"}      # 2008 年 XLC、XLRE 尚未成立
PERIODS = [  # 名稱, 起始收盤日, 結束收盤日, 替代 ETF
    ("2008 金融危機", "2008-09-12", "2008-11-20", PROXY_2008),
    ("2018 貿易戰", "2018-09-20", "2018-12-24", {}),
    ("2020 疫情與油價崩盤", "2020-02-19", "2020-03-23", {}),
    ("2022 俄烏戰爭", "2022-02-09", "2022-03-08", {}),
    ("2022 激進升息", "2022-01-03", "2022-10-12", {}),
    ("2025 全球關稅戰", "2025-04-02", "2025-04-08", {}),
]


def change(symbol: str, start: str, end: str) -> float:
    """兩個交易日收盤價之間的漲跌。任一天沒有資料就中止，不用鄰近日期代替。"""
    a, b = (datetime.fromisoformat(d).replace(tzinfo=timezone.utc) for d in (start, end))
    r = requests.get(URL + symbol, timeout=30, headers={"User-Agent": "Mozilla/5.0"},
                     params={"period1": int(a.timestamp()), "period2": int((b + timedelta(days=1)).timestamp()), "interval": "1d"})
    r.raise_for_status()
    d = r.json()["chart"]["result"][0]
    closes = {datetime.fromtimestamp(t, timezone.utc).date().isoformat(): c
              for t, c in zip(d["timestamp"], d["indicators"]["quote"][0]["close"]) if c}
    if start not in closes or end not in closes:
        raise SystemExit(f"{symbol} 缺少 {start} 或 {end} 的收盤價")
    return closes[end] / closes[start] - 1


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        for name, start, end, proxy in PERIODS:
            symbols = ["^GSPC", *(proxy.get(s, s) for s in ETFS)]
            sp500, *values = pool.map(lambda s: change(s, start, end), symbols)
            print(f"{name} {start}~{end} S&P 500 {sp500:.3f}｜" + ", ".join(f"{v:.3f}" for v in values))
