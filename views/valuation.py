import pandas as pd
import streamlit as st

import ui
from core import dcf
from core import fundamentals as fu
from core.data import clean_symbol, is_tw
from core.fmt import big, num, pct, usd
from core.http import ApiError

ui.header("DCF 估值", "估值應視為一個區間。假設稍有變動，答案就會跟著變。")
page = st.tabs(["DCF 模型", "選擇估值方法"])

with page[1]:
    ui.table(pd.DataFrame(dcf.METHODS, columns=["方法", "類別", "適合對象", "注意事項"]))
    st.markdown("#### 倍數估值")
    kind = st.selectbox("方法", ["P/E（每股盈餘）", "P/B（每股淨值）", "P/S（每股營收）", "EV/EBITDA", "DDM（股利折現）"])
    c = st.columns(4)
    if kind == "DDM（股利折現）":
        dv = c[0].number_input("最近一年股利", 0., value=2., step=.1)
        k = c[1].number_input("要求報酬率 %", .1, 30., 8., .1)
        g = c[2].number_input("股利成長率 %", -10., 20., 3., .1)
        try:
            c[3].metric("每股估值", num(dcf.ddm(dv, k / 100, g / 100)))
        except ApiError as e:
            st.error(str(e))
    elif kind == "EV/EBITDA":
        m = c[0].number_input("合理倍數", 0., value=12., step=.5)
        e = c[1].number_input("EBITDA（億）", 0., value=100., step=1.)
        nd = c[2].number_input("淨負債（億）", value=50., step=1.)
        sh = c[3].number_input("股數（億股）", .01, value=10., step=.1)
        st.metric("每股估值", num((m * e - nd) / sh))
    else:
        m = c[0].number_input("合理倍數（參考同業）", 0., value=15., step=.5)
        b = c[1].number_input(kind.split("（")[1].rstrip("）"), value=5., step=.1)
        c[2].metric("每股估值", num(dcf.relative_value(m, b)))
    st.caption("建議用第二種方法驗證 DCF。兩者差距很大時，先檢查輸入的數字。")

with page[0]:
    with st.form("load"):
        c = st.columns([3, 1], vertical_alignment="bottom")
        sym = c[0].text_input("美股代碼", "AAPL")
        go = c[1].form_submit_button("1. 載入公司資料", type="primary", width="stretch")

    def load():
        s = clean_symbol(sym)
        if is_tw(s):
            raise ApiError("FMP 的 DCF 只支援美股。台股可用「選擇估值方法」的倍數估值")
        params, raw = dcf.load_defaults(ui.data(), s)
        try:
            fin = fu.load_us(ui.data(), s).head(3).rename(columns=fu.LABELS)
        except ApiError:
            fin = None                                  # 只給 AI 參考，抓不到不影響估值
        return dict(symbol=s, params=params, raw=raw, fin=fin)

    if go:
        st.session_state.pop("result:dcf", None)
        st.session_state["dcf_v"] = st.session_state.get("dcf_v", 0) + 1
    base = ui.stop_if_none(ui.run("dcf_base", go, load), "先載入公司資料，再調整假設。")
    p0, v = base["params"], st.session_state.get("dcf_v", 0)
    c = st.columns([3, 1], vertical_alignment="bottom")
    c[0].markdown(f"#### 2. 調整 {base['symbol']} 的假設")
    if c[1].button("還原預設值", width="stretch"):
        st.session_state["dcf_v"] = v = v + 1          # 換一組元件 key，滑桿才會真的回到預設值
        st.session_state.pop("result:dcf", None)
    use_capm = st.toggle("用 CAPM 算股權成本（無風險利率 + Beta × 市場風險溢價）", key=f"capm{v}",
                         help="開啟後，股權成本會跟著三個參數變動，避免兩組設定互相矛盾")
    params, cols = dict(p0), st.columns(3)
    shown = [k for k in dcf.PARAMS if k in p0]
    for i, k in enumerate(shown):
        name, _, lo, hi, step = dcf.PARAMS[k]
        lo, hi = float(min(lo, p0[k])), float(max(hi, p0[k]))
        params[k] = cols[i % 3].slider(name, lo, hi, float(p0[k]), float(step), key=f"dcf{v}:{k}",
                                       disabled=use_capm and k == "costOfEquity", help=f"公司預設：{p0[k]:.2f}")
    ke = dcf.capm(params)
    if ke is not None:
        if use_capm:
            params["costOfEquity"] = ke
        st.caption(f"CAPM：{params['riskFreeRate']:.2f}% + {params['beta']:.2f} × {params['marketRiskPremium']:.2f}% = {ke:.2f}%"
                   + ("（已套用）" if use_capm else ""))
    missing = [dcf.PARAMS[k][0] for k in dcf.PARAMS if k not in p0]
    if missing:
        st.caption(f"FMP 沒有提供：{'、'.join(missing)}，因此使用 FMP 內部預設值。")

    more = st.checkbox("同時計算情境與敏感度（FMP 會多用 13 次額度）", value=st.session_state["demo"])

    def calc():
        d, s = ui.data(), base["symbol"]
        r = dcf.value(d, s, params)
        out = dict(r=r, params=dict(params))
        if more:
            out["sc"] = dcf.scenarios(d, s, params)
            out["se"] = dcf.sensitivity(d, s, params, r["equityValuePerShare"])
        return out

    res = ui.stop_if_none(ui.run("dcf", st.button("3. 計算估值", type="primary"), calc), "調整好假設後，按「計算估值」。")
    r, used, raw = res["r"], res["params"], base["raw"]
    if used != params:
        st.warning("假設已變更，下面仍是上一次的結果。請重新計算。")
    val, price = r["equityValuePerShare"], r.get("price") or 0
    c = st.columns(4)
    c[0].metric("DCF 每股估值", usd(val), f"{val / raw['equityValuePerShare'] - 1:+.1%} 對比預設" if raw["equityValuePerShare"] else None, delta_color="off", delta_arrow="off")
    c[1].metric("目前股價", usd(price))
    c[2].metric("估值與股價差距", pct(val / price - 1, sign=True) if price else "－")
    c[3].metric("WACC", f"{num(r.get('wacc'))}%")
    t = st.tabs(["合理性檢查", "情境分析", "敏感度", "企業價值", "WACC", "參數對照"])
    with t[0]:
        ui.table([{"檢查": n, "結果": "✓ 正常" if ok else "⚠ 請確認", "數值": x} for n, ok, x in dcf.validate(r)])
    with t[1]:
        if "sc" in res:
            sc = res["sc"]
            ui.show(ui.bars([x["name"] for x in sc] + ["目前股價"], {"每股": [x["value"] for x in sc] + [price]}, "每股估值（美元）", usd, 340))
            ui.table([{"情境": x["name"], "營收成長率": f"{num(x['revenueGrowthPct'], 1)}%", "EBITDA 利潤率": f"{num(x['ebitdaPct'], 1)}%",
                       "股權成本": f"{num(x['costOfEquity'], 1)}%", "每股估值": usd(x["value"])} for x in sc])
            st.caption("悲觀與樂觀情境：成長率與利潤率各調整 3 個百分點，股權成本反向調整 1 個百分點，皆實際重新計算。")
        else:
            st.info("勾選「同時計算情境與敏感度」後重新計算。")
    with t[2]:
        if "se" in res:
            ui.table([{"參數": x["name"], "目前值": num(x["base"]), "增加 10%": pct(x["up"], sign=True), "減少 10%": pct(x["down"], sign=True)} for x in res["se"]])
            st.caption("「增加 10%」是相對比例，例如成長率 8% 變成 8.8%。影響最大的排在最前面，這些假設最需要查證。")
        else:
            st.info("勾選「同時計算情境與敏感度」後重新計算。")
    with t[3]:
        nd = r.get("netDebt")
        ui.table([{"項目": a, "金額（美元）": big(b)} for a, b in (("預測期現金流現值", r.get("sumPvUfcf")), ("終值現值", r.get("presentTerminalValue")),
                  ("企業價值", r.get("enterpriseValue")), ("減：淨負債", nd), ("股權價值", r.get("equityValue")))])
        ui.show(ui.bars(["預測期現金流", "終值"], {"現值": [r.get("sumPvUfcf"), r.get("presentTerminalValue")]}, "企業價值的來源", big, 300))
        st.caption("每股估值＝（企業價值 − 淨負債）÷ 股數。淨負債已扣掉現金，不要再加一次。")
    with t[4]:
        ui.table([{"項目": a, "數值": f"{num(r.get(k))}%"} for a, k in (("股權成本", "costOfEquity"), ("稅後債務成本", "afterTaxCostOfDebt"),
                  ("股權權重", "equityWeighting"), ("債務權重", "debtWeighting"), ("WACC", "wacc"))])
    with t[5]:
        ui.table([{"參數": dcf.PARAMS[k][0], "你的設定": num(used[k]), "公司預設": num(p0[k])} for k in shown])

    ui.ai_panel("dcf", f"{base['symbol']} DCF 估值分析", {
        "代碼": base["symbol"], "每股估值": val, "股價": price, "你的假設": {dcf.PARAMS[k][0]: used[k] for k in shown},
        "公司預設": {dcf.PARAMS[k][0]: p0[k] for k in shown}, "結果": r, "合理性檢查": dcf.validate(r), "情境": res.get("sc"), "敏感度": res.get("se"),
        "近三年財報": base["fin"]},
        ["財報趨勢是否支持這些假設；沒有提供財報時請說明", "估值與市價的差距可能來自哪裡", "哪些假設偏樂觀或保守，影響最大的是哪一項",
         "主要風險與最可能讓估值失準的情況", "這個案例適不適合用 DCF，建議再用哪種方法驗證"], f"{base['symbol']}_DCF")
