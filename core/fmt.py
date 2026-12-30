"""數字格式。"""
import math


def ok(x):
    return x is not None and not (isinstance(x, float) and math.isnan(x))


def big(x, prefix=""):
    """大數字轉中文單位：兆 = 1e12、億 = 1e8、萬 = 1e4。"""
    if not ok(x):
        return "－"
    a, sign = abs(x), "-" if x < 0 else ""
    for unit, name in ((1e12, "兆"), (1e8, "億"), (1e4, "萬")):
        if a >= unit:
            return f"{sign}{prefix}{a / unit:,.2f} {name}"
    return f"{sign}{prefix}{a:,.0f}"


def pct(x, digits=1, sign=False):
    return f"{x * 100:{'+' if sign else ''}.{digits}f}%" if ok(x) else "－"


def num(x, digits=2):
    return f"{x:,.{digits}f}" if ok(x) else "－"


def usd(x, digits=2):
    return f"{'-' if x < 0 else ''}${abs(x):,.{digits}f}" if ok(x) else "－"
