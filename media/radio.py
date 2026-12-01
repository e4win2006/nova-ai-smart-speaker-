"""
media/radio.py
==============
Curated internet radio station resolver for Nova.
Matches spoken user queries (genres, station names, moods) to high-quality,
free, subscription-less streaming audio URLs.
"""

import re
from typing import Dict, Optional, Tuple
from config.settings import settings
from utils.logger import get_logger

log = get_logger(__name__)

# Default curated stations with user-friendly metadata
DEFAULT_STATIONS = {
    "lofi": {
        "name": "Lo-Fi Chill Radio",
        "url": "https://stream.zeno.fm/f3wvbbqmdg8uv",
        "keywords": ["lofi", "lo-fi", "chill", "chillhop", "study", "study beats", "relaxing beats", "beats"],
    },
    "chill": {
        "name": "SomaFM Groove Salad",
        "url": "https://somafm.com/groovesalad256.pls",
        "keywords": ["ambient", "groove", "salad", "groove salad", "downtempo", "chillout", "lounge"],
    },
    "jazz": {
        "name": "SomaFM Secret Agent (Jazz/Lounge)",
        "url": "https://somafm.com/secretagent.pls",
        "keywords": ["jazz", "smooth jazz", "secret agent", "blues", "cafe"],
    },
    "classical": {
        "name": "WQXR New York Classical",
        "url": "https://icecast.wqxr.org/wqxr",
        "keywords": ["classical", "orchestra", "symphony", "piano", "mozart", "beethoven", "bach"],
    },
    "bbc": {
        "name": "BBC World Service",
        "url": "http://stream.live.vc.bbcmedia.co.uk/bbc_world_service",
        "keywords": ["bbc", "bbc news", "world service", "british", "uk news"],
    },
    "npr": {
        "name": "NPR 24-Hour Program Stream",
        "url": "https://npr-ice.streamguys1.com/live.mp3",
        "keywords": ["npr", "national public radio", "news", "talk radio", "talk", "public radio"],
    },
    "pop": {
        "name": "Global Hits Radio",
        "url": "http://stream.zeno.fm/0r0xa792kwzuv",
        "keywords": ["pop", "hits", "top 40", "charts", "dance", "today's hits", "party"],
    },
}


def get_all_stations() -> Dict[str, Dict]:
    """
    Return all configured stations, merging settings.media.radio_stations overrides.
    """
    stations = dict(DEFAULT_STATIONS)
    custom_cfg = getattr(settings.media, "radio_stations", {}) or {}

    for key, url in custom_cfg.items():
        if key in stations:
            stations[key]["url"] = url
        else:
            stations[key] = {
                "name": f"{key.capitalize()} Radio",
                "url": url,
                "keywords": [key.lower()],
            }
    return stations


def resolve_station(query: str) -> Optional[Tuple[str, str, str]]:
    """
    Resolve a user query to a station: returns (key, display_name, stream_url).
    Example queries:
      - "play some lofi" -> ("lofi", "Lo-Fi Chill Radio", "...")
      - "tune in to BBC news" -> ("bbc", "BBC World Service", "...")
      - "play jazz" -> ("jazz", "SomaFM Secret Agent (Jazz/Lounge)", "...")
    """
    if not query:
        # Default fallback station
        st = DEFAULT_STATIONS["lofi"]
        return ("lofi", st["name"], st["url"])

    q = re.sub(r"[^\w\s-]", "", query.lower().strip())
    # Remove common prefix stop-words
    for prefix in ["play ", "tune to ", "listen to ", "radio ", "stream "]:
        if q.startswith(prefix):
            q = q[len(prefix):].strip()

    stations = get_all_stations()

    # 1. Exact station key match
    if q in stations:
        st = stations[q]
        return (q, st["name"], st["url"])

    # 2. Keyword match
    for key, info in stations.items():
        for kw in info.get("keywords", []):
            if kw in q or q in kw:
                return (key, info["name"], info["url"])

    # 3. Fuzzy partial name match
    for key, info in stations.items():
        if key in q or q in info["name"].lower():
            return (key, info["name"], info["url"])

    return None
