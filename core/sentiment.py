"""新聞情緒與 VIX 判讀。"""
import pandas as pd

LEVELS = [(.35, "看多"), (.15, "偏多"), (-.15, "中性"), (-.35, "偏空")]


def label(score):
    if score >= .35:
        return "看多"
    if score >= .15:
        return "偏多"
    if score > -.15:
        return "中性"
    return "偏空" if score > -.35 else "看空"


def relevance(x):
    return "高度相關" if x >= .8 else "相關" if x >= .5 else "中度相關" if x >= .3 else "略為提到"


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def parse(feed: list, symbol: str, limit=10, min_relevance=0.0) -> pd.DataFrame:
    rows = []
    for n in feed:
        t = next((t for t in n.get("ticker_sentiment", []) if t.get("ticker") == symbol), None)
        if not t or _f(t.get("relevance_score")) < min_relevance:
            continue
        rel = _f(t.get("relevance_score"))
        topics = sorted(((x.get("topic", ""), _f(x.get("relevance_score"))) for x in n.get("topics", [])),
                        key=lambda x: -x[1])
        s = _f(t.get("ticker_sentiment_score"))
        rows.append(dict(time=pd.to_datetime(n.get("time_published"), format="%Y%m%dT%H%M%S", errors="coerce"),
                         title=n.get("title", "無標題"), source=n.get("source", ""), url=n.get("url", ""),
                         summary=n.get("summary", ""), score=s, label=label(s), relevance=rel, rel_label=relevance(rel),
                         overall=_f(n.get("overall_sentiment_score")), topics=[a for a, b in topics if b > .2]))
    df = pd.DataFrame(rows)
    return df if df.empty else df.sort_values("relevance", ascending=False).head(limit).reset_index(drop=True)


def summary(df) -> dict:
    w = df["relevance"].sum()
    return {"count": len(df), "mean": float(df["score"].mean()),
            "weighted": float((df["score"] * df["relevance"]).sum() / w) if w else 0.0,   # 相關性高的新聞影響較大
            "overall": float(df["overall"].mean()), "relevance": float(df["relevance"].mean()),
            "labels": df["label"].value_counts().reindex(["看多", "偏多", "中性", "偏空", "看空"], fill_value=0)}


def vix_level(v):
    for top, name, text in ((12, "過度平靜", "市場可能低估風險"), (20, "正常", "波動在一般範圍"),
                            (30, "開始不安", "避免臨時加碼或砍倉"), (50, "恐慌", "先對照原本的計畫再行動")):
        if v < top:
            return name, text
    return "極端恐慌", "歷史上少見，更要避免情緒化決定"


BIASES = [
    ("從眾", "我是因為大家都在買，才想買嗎？"),
    ("損失厭惡", "我不賣，是因為前景好，還是不想承認虧損？"),
    ("不願認錯", "如果今天才第一次看到這檔股票，我還會買嗎？"),
    ("過度樂觀", "最壞的情況是什麼？我寫下來了嗎？"),
    ("權威誤導", "我有自己查證，還是只聽了某個人的說法？"),
]
