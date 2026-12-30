"""集中管理金鑰名稱與 AI 模型。模型停用時，只要改 .env 或這個檔案。"""
import os

from dotenv import load_dotenv

load_dotenv()

KEYS = {
    "FMP_API_KEY": "FMP（美股資料）",
    "FINMIND_TOKEN": "FinMind（台股資料）",
    "ALPHAVANTAGE_API_KEY": "Alpha Vantage（新聞、財報日曆）",
    "OPENAI_API_KEY": "OpenAI",
    "ANTHROPIC_API_KEY": "Claude",
    "GEMINI_API_KEY": "Gemini",
    "PERPLEXITY_API_KEY": "Perplexity",
}

# 服務名稱: (金鑰, 預設模型)
AI_PROVIDERS = {
    "OpenAI": ("OPENAI_API_KEY", os.getenv("OPENAI_MODEL") or "gpt-6.1-terra"),
    "Claude": ("ANTHROPIC_API_KEY", os.getenv("ANTHROPIC_MODEL") or "claude-sonnet-5-6"),
    "Gemini": ("GEMINI_API_KEY", os.getenv("GEMINI_MODEL") or "gemini-3.8-flash"),
    # Perplexity 用 effort 選擇深度（fast / low / medium / high），不填模型名稱
    "Perplexity": ("PERPLEXITY_API_KEY", os.getenv("PERPLEXITY_EFFORT") or "low"),
}


def env_keys() -> dict:
    return {name: os.getenv(name, "").strip() for name in KEYS}
