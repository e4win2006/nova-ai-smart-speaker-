"""
smart_home/tools/news.py
========================
Real-time News & Daily Briefing tool for Nova Smart Speaker.
Fetches up-to-the-minute news from curated live feeds and uses Google Gemini
to craft natural, spoken, conversational voice summaries.
"""

import time
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from smart_home.base import BaseTool
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

# RSS Feed Endpoints
_RSS_FEEDS = {
    "top": "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en",
    "tech": "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-US&gl=US&ceid=US:en",
    "world": "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-US&gl=US&ceid=US:en",
    "business": "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en",
    "science": "https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=en-US&gl=US&ceid=US:en",
    "sports": "https://news.google.com/rss/headlines/section/topic/SPORTS?hl=en-US&gl=US&ceid=US:en",
}

# In-memory cache: category/query -> (timestamp, summary_text)
_NEWS_CACHE: Dict[str, tuple[float, str]] = {}
_CACHE_TTL_SEC = 300  # 5 minutes


def _fetch_rss_titles(url: str, max_items: int = 5) -> List[str]:
    """Fetch and parse top news headline titles from an RSS feed."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) NovaSmartSpeaker/1.0"}
    )
    with urllib.request.urlopen(req, timeout=4.0) as resp:
        xml_data = resp.read()
        root = ET.fromstring(xml_data)
        titles = []
        for item in root.findall(".//item"):
            title_el = item.find("title")
            if title_el is not None and title_el.text:
                title = title_el.text.strip()
                # Clean up publisher suffix like " - CNN" or " - BBC News"
                if " - " in title:
                    title = title.rsplit(" - ", 1)[0].strip()
                if title and title not in titles:
                    titles.append(title)
                if len(titles) >= max_items:
                    break
        return titles


def _summarize_with_gemini(headlines: List[str], topic_desc: str = "today's top news") -> Optional[str]:
    """Use Gemini 3.6 Flash to turn headlines into a spoken news update."""
    api_key = settings.ai.gemini_api_key
    if not api_key:
        return None

    try:
        import requests
        model_name = getattr(settings.ai.gemini, "model", "gemini-3.6-flash") or "gemini-3.6-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"

        joined_headlines = "\n- ".join(headlines)
        prompt = (
            f"You are Nova, an AI voice smart speaker. Here are raw headlines about {topic_desc}:\n"
            f"- {joined_headlines}\n\n"
            "Summarize the key events in 2 to 3 natural, conversational sentences suitable to be read aloud by Text-to-Speech. "
            "Do NOT use markdown, asterisks, bullet points, or list numbering. Sound professional, lively, and warm."
        )

        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "maxOutputTokens": 180,
                "temperature": 0.5,
            }
        }

        resp = requests.post(url, json=payload, timeout=8.0)
        if resp.status_code == 200:
            data = resp.json()
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts and "text" in parts[0]:
                    text = parts[0]["text"].strip()
                    # Clean any accidental markdown
                    text = text.replace("*", "").replace("#", "").strip()
                    return text if text else None

        log.warning("Gemini REST returned status %d for news summary", resp.status_code)
        return None
    except Exception as exc:
        log.warning("Gemini news summarization failed: %s", exc)
        return None


class Tool(BaseTool):
    """Nova Real-Time News & Daily Briefing Tool powered by Gemini."""

    name = "news"
    description = "Live real-time news headlines, tech updates, world news, and daily briefings"
    examples = [
        "What's the news?",
        "Tell me tech news",
        "Give me world news",
        "Give me a daily briefing",
        "What's the news on artificial intelligence?",
    ]

    def execute(self, command: str, params: Optional[Dict[str, Any]] = None) -> str:
        params = params or {}
        now = time.time()

        # Check cache
        cache_key = f"{command}:{params.get('topic', '')}"
        if cache_key in _NEWS_CACHE:
            cached_time, cached_val = _NEWS_CACHE[cache_key]
            if now - cached_time < _CACHE_TTL_SEC:
                log.info("Returning cached news for '%s'", cache_key)
                return cached_val

        try:
            if command in ("daily_briefing", "briefing", "morning_brief"):
                result = self._daily_briefing()
            elif command in ("tech_news", "technology"):
                result = self._category_news("tech", "technology and AI")
            elif command in ("world_news", "international"):
                result = self._category_news("world", "international affairs")
            elif command in ("business_news", "finance", "markets"):
                result = self._category_news("business", "business and market news")
            elif command in ("science_news", "space"):
                result = self._category_news("science", "science and space")
            elif command in ("sports_news", "sports"):
                result = self._category_news("sports", "sports highlights")
            elif command in ("topic_news", "search_news"):
                topic = params.get("topic") or params.get("query") or "world"
                result = self._topic_news(topic)
            else:
                # Default: general top news
                result = self._category_news("top", "today's top news")

            _NEWS_CACHE[cache_key] = (now, result)
            return result

        except Exception as exc:
            log.error("News tool error: %s", exc)
            return "I'm having trouble retrieving the latest news right now. Please try again in a moment."

    def _category_news(self, category: str, desc: str) -> str:
        url = _RSS_FEEDS.get(category, _RSS_FEEDS["top"])
        headlines = _fetch_rss_titles(url, max_items=5)
        if not headlines:
            return f"I couldn't find any recent headlines for {desc}."

        summary = _summarize_with_gemini(headlines, desc)
        if summary:
            return summary

        # Fallback without LLM
        return f"Here are the top headlines in {desc}: " + ". ".join(headlines[:3]) + "."

    def _topic_news(self, topic: str) -> str:
        query_encoded = urllib.parse.quote_plus(topic)
        url = f"https://news.google.com/rss/search?q={query_encoded}&hl=en-US&gl=US&ceid=US:en"
        headlines = _fetch_rss_titles(url, max_items=5)
        if not headlines:
            return f"I couldn't find any recent news stories about {topic}."

        summary = _summarize_with_gemini(headlines, f"the topic '{topic}'")
        if summary:
            return summary

        return f"Here is what's in the news regarding {topic}: " + ". ".join(headlines[:3]) + "."

    def _daily_briefing(self) -> str:
        import datetime
        now = datetime.datetime.now()
        date_str = now.strftime("%A, %B %d")
        time_str = now.strftime("%I:%M %p")

        headlines = _fetch_rss_titles(_RSS_FEEDS["top"], max_items=4)
        if headlines:
            news_summary = _summarize_with_gemini(headlines, "today's top headlines")
            if not news_summary:
                news_summary = "Top stories include: " + ". ".join(headlines[:2]) + "."
        else:
            news_summary = "There are no major breaking alerts at this hour."

        return f"Good day! It is {time_str} on {date_str}. Here is your briefing: {news_summary}"
