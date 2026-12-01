"""
media/youtube.py
================
YouTube & YouTube Music audio stream search and extraction for Nova.
Uses yt-dlp to search for tracks and retrieve direct audio stream URLs
that can be played instantly via MPD or web audio with zero subscriptions.
"""

import re
import time
from typing import Dict, Optional
from utils.logger import get_logger

log = get_logger(__name__)

try:
    import yt_dlp  # type: ignore
    _YTDLP_AVAILABLE = True
except ImportError:
    yt_dlp = None  # type: ignore
    _YTDLP_AVAILABLE = False
    log.warning("yt-dlp not installed. YouTube playback will be simulated.")

# In-memory search cache: query -> {data, timestamp}
_SEARCH_CACHE: Dict[str, Dict] = {}
# YouTube direct audio URLs typically expire after 6 hours; refresh cache after 30 mins
_CACHE_TTL_SEC = 1800


def clean_song_title(raw_title: str) -> str:
    """
    Clean up noisy YouTube video titles into concise, natural song titles for Nova's speech.
    Transforms:
      "Premam Malare Video Song | Rajesh Murugesan | Vijay Yesudas | Nivin Pauly | Sai Pallavi"
      -> "Premam Malare"
      "Illuminati|Aavesham|Jithu Madhavan|Fahadh Faasil|Sushin Shyam"
      -> "Illuminati (Aavesham)"
      "KALYANI (with Shreya Ghoshal) OFFICIAL MUSIC VIDEO | ARJN | KDS | FIFTY4 |"
      -> "Kalyani (with Shreya Ghoshal)"
    """
    if not raw_title:
        return ""

    # Remove square bracket tags like [Official 4K Video]
    cleaned = re.sub(r"\[.*?\]", "", raw_title)

    # Remove paren tags that contain video descriptors, while preserving artist notes like (with Shreya Ghoshal)
    cleaned = re.sub(
        r"\((?![^)]*with)[^)]*?(?:official|video|audio|lyric|remaster|hd|4k|song|teaser|trailer)[^)]*?\)",
        "", cleaned, flags=re.IGNORECASE,
    )

    # Remove common video buzzwords
    junk_patterns = [
        r"(?i)\b(?:official\s+)?(?:music\s+)?video(?:\s+song)?\b",
        r"(?i)\blyrical\s+(?:video|song)\b",
        r"(?i)\bfull\s+(?:video|audio)?\s*song\b",
        r"(?i)\b(?:4k|hd|1080p|720p|uhd|2k|60fps|remastered)\b",
        r"(?i)\bwith\s+lyrics\b",
        r"(?i)\bteaser\b",
    ]
    for pat in junk_patterns:
        cleaned = re.sub(pat, "", cleaned)

    # Split by pipe '|', '//', or '-'
    parts = [p.strip(" -|:,") for p in re.split(r"[|/]", cleaned) if p.strip(" -|:,")]
    if parts:
        if len(parts) >= 2 and len(parts[1]) < 35:
            cleaned = f"{parts[0]} ({parts[1]})"
        else:
            cleaned = parts[0]

    # Remove emojis and miscellaneous non-standard symbols
    cleaned = re.sub(r"[^\w\s\(\)\-\.,'\"&/|:]", "", cleaned)

    # Normalize whitespace and strip residual punctuation
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -|:,")
    return cleaned or raw_title


def search_youtube_audio(query: str) -> Optional[Dict]:
    """
    Search YouTube for a track and extract direct streaming audio URL.

    Returns dict with keys:
      - 'title': Cleaned title for speech/display
      - 'raw_title': Original YouTube video title
      - 'url': Direct streaming HTTPS audio URL
      - 'duration': Duration in seconds
      - 'uploader': Channel / artist name
      - 'webpage_url': Full YouTube link
      - 'thumbnail': Artwork URL
    or None if search failed.
    """
    if not query:
        return None

    clean_query = query.strip()

    # Check cache
    now = time.time()
    if clean_query.lower() in _SEARCH_CACHE:
        cached = _SEARCH_CACHE[clean_query.lower()]
        if (now - cached["ts"]) < _CACHE_TTL_SEC:
            log.debug("YouTube cache hit for '%s'", clean_query)
            return cached["data"]

    if not _YTDLP_AVAILABLE:
        # Simulated fallback
        title = clean_query.title()
        mock_data = {
            "title": title,
            "raw_title": f"{title} (YouTube Audio)",
            "url": "https://stream.zeno.fm/f3wvbbqmdg8uv",
            "duration": 210,
            "uploader": "YouTube Music",
            "webpage_url": f"https://youtube.com/results?search_query={clean_query}",
            "thumbnail": "",
        }
        return mock_data

    # Query refinement: ensure YouTube searches for music/songs rather than movie reviews or talk shows
    search_q = clean_query
    lang_genres = {"malayalam", "tamil", "hindi", "telugu", "kannada", "punjabi", "english", "bengali", "marathi"}
    if search_q.lower() in lang_genres:
        search_q = f"{search_q} hit songs"
    elif not any(k in search_q.lower() for k in ["song", "music", "audio", "track", "hits", "devotional", "bhajan", "remix", "lofi", "official"]):
        search_q = f"{search_q} song"

    log.info("Searching YouTube Music for: '%s' (query: '%s')...", clean_query, search_q)

    ydl_opts = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "default_search": "ytsearch1",
        "ignoreerrors": True,
        "socket_timeout": 6,
        "extract_flat": False,
    }

    try:
        assert yt_dlp is not None, "yt-dlp is not installed"
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:  # type: ignore
            info = ydl.extract_info(search_q, download=False)
            if not info:
                log.warning("No YouTube results found for: '%s'", clean_query)
                return None

            entries = info.get("entries") if isinstance(info, dict) else None
            candidates = entries if (isinstance(entries, list) and entries) else [info]

            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                stream_url = candidate.get("url")
                if stream_url:
                    entry = candidate
                    break
            else:
                log.warning("Could not extract stream URL for: '%s'", clean_query)
                return None

            raw_title = str(entry.get("title") or clean_query)
            clean_title = clean_song_title(raw_title)

            video_id = str(entry.get("id") or "")
            if not video_id and entry.get("webpage_url"):
                vm = re.search(r"[?&]v=([a-zA-Z0-9_-]{11})", entry["webpage_url"])
                if vm:
                    video_id = vm.group(1)

            data = {
                "title": clean_title,
                "raw_title": raw_title,
                "video_id": video_id,
                "url": stream_url,
                "duration": entry.get("duration", 0),
                "uploader": entry.get("uploader", "YouTube"),
                "webpage_url": entry.get("webpage_url", f"https://www.youtube.com/watch?v={video_id}"),
                "thumbnail": entry.get("thumbnail", f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg" if video_id else ""),
            }

            _SEARCH_CACHE[clean_query.lower()] = {
                "data": data,
                "ts": now,
            }

            # Safe log print for any character set
            safe_title = clean_title.encode("ascii", "replace").decode("ascii")
            log.info("Found on YouTube: '%s' by %s", safe_title, data["uploader"])

            # Populate autoplay recommendations in background
            get_autoplay_manager().set_seed(clean_query, clean_title)

            return data

    except Exception as exc:
        log.error("YouTube search error for '%s': %s", clean_query, exc)
        return None


def get_related_tracks(seed_query: str, current_title: str = "", limit: int = 5) -> list:
    """
    Find diverse, truly different related song titles on YouTube.
    Strictly filters out alternative uploads, remixes, or lyric videos of the CURRENT song,
    as well as full jukeboxes and collections.
    """
    if not _YTDLP_AVAILABLE:
        return [f"{seed_query} track {i}" for i in range(1, limit + 1)]

    # 1. Extract base song name to prevent looping the same song
    base_title = re.sub(r"\(.*?\)", "", current_title).strip().lower()
    words = [w for w in re.split(r"\s+", base_title) if len(w) > 2]
    main_kw = words[0] if words else base_title

    # 2. Extract album or movie name if present, e.g. "(Aavesham)"
    m = re.search(r"\((.*?)\)", current_title)
    album_or_movie = m.group(1).strip() if m else ""

    # Build smart search strategies
    search_queries = []
    if album_or_movie and len(album_or_movie) > 2:
        search_queries.append(f"{album_or_movie} songs playlist")
    search_queries.append(f"{seed_query} related songs playlist")
    search_queries.append(f"songs like {seed_query}")

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "socket_timeout": 6,
    }

    results = []
    seen = set()

    assert yt_dlp is not None, "yt-dlp is not installed"
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:  # type: ignore
        for sq in search_queries:
            try:
                info = ydl.extract_info(f"ytsearch8:{sq}", download=False)
                entries = info.get("entries", []) if info else []
                for entry in entries:
                    raw = entry.get("title", "")
                    if not raw:
                        continue
                    raw_lower = raw.lower()

                    # Filter out compilation videos, jukeboxes, long mixes
                    if any(j in raw_lower for j in [
                        "jukebox", "full album", "all songs", "collection",
                        "best songs", "top songs", "mashup", "reaction", "status", "bgm"
                    ]):
                        continue

                    clean = clean_song_title(raw)
                    clean_lower = clean.lower()

                    # CRITICAL: Filter out the SAME song or alternate uploads of the seed!
                    if main_kw and main_kw in clean_lower:
                        continue
                    if base_title and (base_title in clean_lower or clean_lower in base_title):
                        continue

                    if clean and clean_lower not in seen:
                        seen.add(clean_lower)
                        results.append(clean)

                    if len(results) >= limit:
                        return results
            except Exception as exc:
                log.debug("Recommendation search error for '%s': %s", sq, exc)

    return results


class AutoplayManager:
    """
    Manages continuous song playback queue without looping.
    When a song plays, pre-fetches 5-6 different related tracks in the background.
    Continuously replenishes the queue so music never stops.
    """
    def __init__(self):
        import threading
        self._lock = threading.Lock()
        self._queue: list = []
        self._current_seed: str = ""
        self._played_history: set = set()
        self._bg_thread = None

    def set_seed(self, seed_query: str, current_title: str = ""):
        """Asynchronously populate autoplay queue based on currently playing song."""
        import threading
        with self._lock:
            self._current_seed = seed_query
            if current_title:
                self._played_history.add(current_title.lower())
                base = re.sub(r"\(.*?\)", "", current_title).strip().lower()
                if base:
                    self._played_history.add(base)
            self._played_history.add(seed_query.lower())

        self._bg_thread = threading.Thread(
            target=self._fetch_related_bg,
            args=(seed_query, current_title),
            daemon=True,
            name="autoplay-prefetch"
        )
        self._bg_thread.start()

    def _fetch_related_bg(self, seed_query: str, current_title: str):
        candidates = get_related_tracks(seed_query, current_title, limit=8)
        with self._lock:
            # Filter out any track previously played in this entire session
            filtered = []
            for c in candidates:
                c_low = c.lower()
                c_base = re.sub(r"\(.*?\)", "", c).strip().lower()
                if not any(h in c_low or (c_base and c_base in h) for h in self._played_history):
                    filtered.append(c)

            # Append to remaining queue without duplicates
            for f in filtered:
                if f not in self._queue:
                    self._queue.append(f)

            log.info("Autoplay queue updated (%d tracks): %s", len(self._queue), self._queue[:3])

    def pop_next(self) -> Optional[str]:
        """Pop and return next related song query, and auto-replenish queue."""
        with self._lock:
            if not self._queue:
                return None
            next_track = self._queue.pop(0)
            self._played_history.add(next_track.lower())
            base = re.sub(r"\(.*?\)", "", next_track).strip().lower()
            if base:
                self._played_history.add(base)

            remaining = len(self._queue)

        # If queue has fewer than 3 tracks, pre-fetch more in the background using next_track as seed
        if remaining < 3:
            log.debug("Autoplay queue low (%d remaining) — auto-replenishing...", remaining)
            self.set_seed(next_track, next_track)

        return next_track

    def peek_queue(self) -> list:
        """Return list of upcoming queued songs."""
        with self._lock:
            return list(self._queue)

    def clear(self):
        with self._lock:
            self._queue.clear()


_AUTOPLAY_MANAGER = None

def get_autoplay_manager() -> AutoplayManager:
    """Singleton getter for AutoplayManager."""
    global _AUTOPLAY_MANAGER
    if _AUTOPLAY_MANAGER is None:
        _AUTOPLAY_MANAGER = AutoplayManager()
    return _AUTOPLAY_MANAGER
