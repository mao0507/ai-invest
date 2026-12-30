"""畫面共用元件。計算都在 core/，這裡只負責顯示。"""
import json
from datetime import date, datetime

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from core.ai import AI
from core.data import Data
from core.http import ApiError
from core.settings import AI_PROVIDERS, env_keys

# 類別色依固定順序使用；漲跌採台股慣例（紅漲綠跌）
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
UP, DOWN, MUTED = "#dc3c3d", "#008a17", "#8a8a8a"


def init_state():
    s = st.session_state
    s.setdefault("keys", env_keys())
    s.setdefault("demo", not any(s["keys"].values()))
    s.setdefault("provider", next((p for p, (k, _) in AI_PROVIDERS.items() if s["keys"].get(k)), "OpenAI"))
    s.setdefault("models", {})


def data() -> Data:
    return Data(st.session_state["keys"], st.session_state["demo"])


def ai() -> AI:
    p = st.session_state["provider"]
    return AI(p, st.session_state["models"].get(p, ""), st.session_state["keys"], st.session_state["demo"])


def header(title, text):
    st.title(title)
    st.caption(text)
    if st.session_state["demo"]:
        st.warning("示範模式：畫面上的公司資料、股價與新聞都是模擬數字，不是真實行情。", icon="⚠️")


def run(slot, clicked, fn, label="計算中…"):
    """按下按鈕才執行，結果留在 session，切換分頁或操作其他元件時不會重跑、也不會重複扣次數。

    同一個 slot 重新執行時，會清掉先前的 AI 分析，避免舊分析配新數字。"""
    full = f"result:{slot}"
    mode = st.session_state["demo"]
    if clicked:
        st.session_state.pop(full, None)
        for k in [k for k in st.session_state if str(k).startswith(f"ai:{slot}")]:
            del st.session_state[k]
        try:
            with st.spinner(label):
                st.session_state[full] = (mode, fn())
        except ApiError as e:
            st.error(str(e))
    saved = st.session_state.get(full)
    return saved[1] if saved and saved[0] == mode else None


def _plain(x):
    if isinstance(x, pd.DataFrame):
        return [_plain(r) for r in x.to_dict("records")]
    if isinstance(x, pd.Series):
        return _plain(x.to_dict())
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_plain(v) for v in x]
    if isinstance(x, (np.bool_, bool)):
        return bool(x)
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else float(f"{x:.6g}")
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, (datetime, date, pd.Timestamp)):
        return None if pd.isna(x) else str(x)[:10]
    return x


def make_prompt(title, payload, tasks):
    body = json.dumps(_plain(payload), ensure_ascii=False, indent=1)
    lines = "\n".join(f"{i}. {t}" for i, t in enumerate(tasks, 1))
    return f"# {title}\n\n<data>\n{body}\n</data>\n\n請依序完成：\n{lines}"


def ai_panel(slot, title, payload, tasks, filename):
    """AI 解讀區。按下才呼叫；沒有金鑰時，可以複製內容貼到任何聊天機器人。"""
    st.subheader("AI 解讀", divider="gray")
    prompt, a = make_prompt(title, payload, tasks), ai()
    key = f"ai:{slot}"
    go_ = st.button(f"請 {a.provider} 分析", key=f"btn:{slot}", type="primary", disabled=not a.ready)
    if not a.ready:
        st.caption("尚未填寫 AI 金鑰。可以到「首頁與設定」填入，或複製下面的內容，貼到你常用的 AI。")
    if go_:
        try:
            with st.spinner("AI 分析中，通常需要數十秒…"):
                st.session_state[key] = a.ask(prompt)
        except ApiError as e:
            st.session_state.pop(key, None)
            st.error(str(e))
    if text := st.session_state.get(key):
        with st.container(border=True):
            st.markdown(text.replace("$", "\\$"))
        st.download_button("下載報告（Markdown）", f"# {title}\n\n產生日期：{date.today()}\n\n{text}\n\n---\n僅供學習，不構成投資建議。\n",
                           f"{filename}_{date.today():%Y%m%d}.md", "text/markdown", key=f"dl:{slot}")
    with st.expander("查看送給 AI 的內容"):
        st.code(prompt, language="markdown", height=300)


def table(df, **kw):
    st.dataframe(df, hide_index=True, width="stretch", **kw)


def download_csv(df, name, label="下載 CSV", key=None):
    st.download_button(label, df.to_csv(index=False).encode("utf-8-sig"), f"{name}.csv", "text/csv", key=key or f"csv:{name}")


def _layout(fig, height, title=None, **kw):
    fig.update_layout(height=height, title=title, margin=dict(l=10, r=10, t=80 if title else 50, b=10),
                      legend=dict(orientation="h", y=1.03, yanchor="bottom", x=0), hovermode="x unified", **kw)
    return fig


def show(fig, key=None):
    st.plotly_chart(fig, width="stretch", key=key)


def candles(df, lines=None, lower=None, marks=None, currency="", height=None):
    """K 線圖。lines：疊在價格上的線；lower：[(標題, {名稱: 序列}, [參考線])]；marks：[(名稱, 日期, 價格, 說明)]。"""
    lower = lower or []
    n = 2 + len(lower)
    heights = [.55, .15] + [.3 / max(len(lower), 1)] * len(lower)
    fig = make_subplots(n, 1, shared_xaxes=True, vertical_spacing=.05, row_heights=heights,
                        subplot_titles=[f"價格（{currency}）" if currency else "價格", "成交量"] + [t for t, *_ in lower])
    fig.add_trace(go.Candlestick(x=df.index, open=df["open"], high=df["high"], low=df["low"], close=df["close"], name="K 線",
                                 increasing=dict(line_color=UP, fillcolor=UP),
                                 decreasing=dict(line_color=DOWN, fillcolor=DOWN)), 1, 1)
    for i, (name, s) in enumerate((lines or {}).items()):
        fig.add_trace(go.Scatter(x=s.index, y=s, name=name, line=dict(width=1.8, color=COLORS[i % 8])), 1, 1)
    for name, xs, ys, text in marks or []:
        buy = "買" in name
        fig.add_trace(go.Scatter(x=xs, y=ys, name=name, mode="markers", text=text, hovertemplate="%{text}<extra>" + name + "</extra>",
                                 marker=dict(size=13, symbol="triangle-up" if buy else "triangle-down",
                                             color=COLORS[0] if buy else COLORS[1], line=dict(width=2, color="white"))), 1, 1)
    fig.add_trace(go.Bar(x=df.index, y=df["volume"], name="成交量", showlegend=False,
                         marker_color=np.where(df["close"] >= df["open"], UP, DOWN), opacity=.6), 2, 1)
    for k, (_, series, refs) in enumerate(lower):
        for i, (name, s) in enumerate(series.items()):
            fig.add_trace(go.Scatter(x=s.index, y=s, name=name, line=dict(width=1.8, color=COLORS[(i + 6) % 8])), 3 + k, 1)
        for r in refs:
            fig.add_hline(y=r, line=dict(dash="dot", width=1, color=MUTED), row=3 + k, col=1)
    fig.update_annotations(x=1, xanchor="right", font_size=13)      # 小標靠右，避開左上角的圖例
    gaps = pd.bdate_range(df.index[0], df.index[-1]).difference(df.index)
    fig.update_xaxes(rangeslider_visible=False, rangebreaks=[dict(bounds=["sat", "mon"]), dict(values=gaps)])
    return _layout(fig, height or 520 + 150 * len(lower))


def bars(categories, series: dict, title=None, fmt=None, height=360, horizontal=False):
    """長條圖。只有一組資料時不放圖例，直接標數值。"""
    fig, series = go.Figure(), {k: list(v) for k, v in series.items()}
    for i, (name, v) in enumerate(series.items()):
        xy = dict(x=v, y=categories, orientation="h") if horizontal else dict(x=categories, y=v)
        text = [fmt(x) if fmt and x is not None else "" for x in v]
        fig.add_trace(go.Bar(name=name, **xy, text=text if len(series) == 1 else None, customdata=text,
                             textposition="outside", cliponaxis=False, marker_color=COLORS[i % 8],
                             hovertemplate=("%{y}" if horizontal else "%{x}") + "：%{customdata}" if fmt else None))
    fig.update_layout(barmode="group", showlegend=len(series) > 1, bargap=.35)
    if len(series) == 1:                                            # 已直接標數值，座標刻度就不重複顯示
        v = [x for x in next(iter(series.values())) if x is not None]
        lo, hi = min([0, *v]), max([0, *v])
        pad = (hi - lo or 1) * .16
        axis = dict(range=[lo - pad * (lo < 0), hi + pad * (hi > 0)], showticklabels=False)
        fig.update_xaxes(**axis) if horizontal else fig.update_yaxes(**axis)
    return _layout(fig, height, title)


def trend(series: dict, title=None, height=360, tickformat=None):
    fig = go.Figure()
    for i, (name, s) in enumerate(series.items()):
        fig.add_trace(go.Scatter(x=list(s.index), y=list(s), name=name, line=dict(width=2, color=COLORS[i % 8])))
    fig.update_yaxes(tickformat=tickformat)
    fig.update_layout(showlegend=len(series) > 1)
    return _layout(fig, height, title)


def mark(passed):
    return "－ 缺資料" if passed is None else "✓ 通過" if passed else "✗ 未通過"


def stop_if_none(x, text):
    if x is None:
        st.info(text)
        st.stop()
    return x
