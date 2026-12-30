import pandas as pd
import streamlit as st

import ui
from core import portfolio as pf
from core.data import clean_symbol
from core.fmt import big, num
from core.http import ApiError

ui.header("ETF 比較", "追蹤標的相近時，直接比較成分股，看清楚真正的差異。")
src = st.radio("資料來源", ["從 FMP 下載", "上傳成分股檔案"], horizontal=True, help="FMP 的 ETF 成分股可能需要付費方案")
with st.form("f"):
    c = st.columns(2)
    a, b = c[0].text_input("第一檔", "VWO"), c[1].text_input("第二檔", "IEMG")
    fa = fb = None
    if src == "上傳成分股檔案":
        fa = c[0].file_uploader("第一檔成分股（JSON、TXT 或 CSV）", ["json", "txt", "csv"])
        fb = c[1].file_uploader("第二檔成分股（JSON、TXT 或 CSV）", ["json", "txt", "csv"])
        st.caption("CSV 需要 asset、name、weightPercentage 欄位，isin 選填。")
    go = st.form_submit_button("開始比較", type="primary")


def work():
    d, x, y = ui.data(), clean_symbol(a), clean_symbol(b)
    if x == y:
        raise ApiError("請輸入兩檔不同的 ETF")
    if src == "上傳成分股檔案":
        if not (fa and fb):
            raise ApiError("請上傳兩個檔案")
        A, B = pf.parse_etf(fa.getvalue()), pf.parse_etf(fb.getvalue())
    else:
        A, B = (pf.parse_etf(d.fmp("etf/holdings", ttl=86400, symbol=s)) for s in (x, y))
    info = {}
    for s in (x, y):
        try:
            i = d.fmp("etf/info", ttl=86400, symbol=s)
            info[s] = (i[0] if isinstance(i, list) else i) or {}
        except (ApiError, IndexError):
            info[s] = {}
    return x, y, len(A), len(B), pf.compare_etf(A, B), info


x, y, na, nb, r, info = ui.stop_if_none(ui.run("etf", go, work), "選好兩檔後，按「開始比較」。")
c = st.columns(4)
c[0].metric("權重重疊度", f"{r['overlap']:.0f}%", help="兩檔都持有的部分，取較小的權重相加")
c[1].metric("共同持股", f"{r['common']:,}")
c[2].metric(f"{x} 持股數", f"{na:,}")
c[3].metric(f"{y} 持股數", f"{nb:,}")
if any(info.values()):
    f = lambda i, k, fn: fn(i[k]) if i.get(k) is not None else "－"
    ui.table([{"項目": n, x: f(info[x], k, fn), y: f(info[y], k, fn)} for n, k, fn in (
        ("費用率", "expenseRatio", lambda v: f"{num(v)}%"), ("資產規模（美元）", "assetsUnderManagement", big),
        ("平均成交量", "avgVolume", big), ("成立日", "inceptionDate", str))])
elif not st.session_state["demo"]:
    st.caption("沒有取得費用率與規模。需要填寫 FMP 金鑰，且可能需要付費方案。")
t = st.tabs(["國家配置", "前 20 大持股"])
with t[0]:
    top = r["country"].head(12)
    ui.show(ui.bars(top.index.tolist(), {x: top["a"], y: top["b"]}, "國家權重（%）", lambda v: f"{v:.1f}%"))
    gap = r["country"].reindex(r["country"]["diff"].abs().sort_values(ascending=False).index).reset_index(names="國家")
    ui.table(gap.rename(columns={"a": f"{x} %", "b": f"{y} %", "diff": "差距"}).round(2))
    if max(r["unknown"]) > 1:
        st.warning(f"有些持股的資料沒有國別（{x} {r['unknown'][0]:.1f}%，{y} {r['unknown'][1]:.1f}%），列為「無法判斷」，比較時要留意。")
with t[1]:
    top = r["top"].rename(columns={"asset": "代碼", "name": "名稱", "weight_a": f"{x} %", "weight_b": f"{y} %", "diff": "差距"}).round(2)
    ui.table(top)
    ui.download_csv(top, f"{x}_{y}_持股比較")
st.caption("已剔除現金類項目，並統一兩份清單的代碼寫法。")
ui.ai_panel("etf", f"{x} 與 {y} 比較", {"ETF": [x, y], "重疊度%": r["overlap"], "共同持股數": r["common"], "基本資料": info,
            "國家權重": r["country"].head(20).reset_index(), "前20大": r["top"], "無法判斷國別%": r["unknown"]},
            ["兩檔最主要的差異，用一句話說清楚", "國家配置差異可能來自追蹤指數的哪些規則；不確定的部分要說明", "前 20 大持股的差異",
             "費用率、規模與流動性比較；沒有資料就說明", "兩檔各適合什麼需求，同時持有是否有意義"], f"{x}_{y}_比較")
