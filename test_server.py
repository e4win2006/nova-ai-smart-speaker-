"""
test_server.py — Nova AI Smart Speaker Interactive Testing Console
===================================================================
A local web application providing an end-to-end interactive testing
harness for Nova on your PC without needing physical Raspberry Pi hardware.

Features:
- Live conversation with Nova (using Groq LPU or Local LM Studio)
- Real-time animated NeoPixel LED ring status simulator
- MPD Local Music & Curated Internet Radio player with real-time audio stream
- Automatic audio ducking when Nova listens or speaks
- Text-to-Speech audio playback directly in the browser
- Smart Home tool execution & test triggers
- Wake word simulation
- System latency & conversation state diagnostics
"""

import sys
import os
import re
import json
import time
import uuid
import threading
import urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

# Wake-word debounce: use shorter delay for direct wake phrases
WAKE_TRIGGER_REGEX = re.compile(r"\b(nova|hey nova|hey)\b", re.IGNORECASE)

# Add root directory to path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_ROOT)

from config.settings import settings
from utils.logger import get_logger
from ai import get_ai
from ai.context import ConversationContext
from tts import get_tts
from smart_home.registry import ToolRegistry
from media import get_media_controller
from media.radio import get_all_stations, resolve_station
from recommender import NovaRecommender
from iot_manager import IoTDeviceManager
from assistant_tools import (
    OPENAI_TOOLS,
    execute_tool_call,
    run_tool_calling_loop,
    control_iot_device,
)

log = get_logger("nova.test_server")

# In-memory storage for test session
context = ConversationContext()
tts_engine = None
tools_registry = None
media_controller = None
ai_engine = None
_active_ai_provider = settings.ai.provider
_active_ai_model = settings.ai.groq.model if settings.ai.provider == "groq" else (settings.ai.gemini.model if settings.ai.provider == "gemini" else settings.ai.local.model)
recommender = NovaRecommender()
iot_manager = IoTDeviceManager()
audio_cache = {}  # id -> bytes
_TTS_MEMO_CACHE = {}  # clean_text -> audio_url
_audio_events = {}  # id -> threading.Event

# Initialize components
try:
    ai_engine = get_ai()
    log.info("Initialized AI engine for test console: %s", type(ai_engine).__name__)
except Exception as e:
    log.warning("AI engine init error: %s", e)

try:
    media_controller = get_media_controller()
    log.info("Initialized media controller for test console")
except Exception as e:
    log.warning("Media controller init error: %s", e)

try:
    tools_registry = ToolRegistry()
    tool_desc = tools_registry.get_tool_descriptions_for_prompt()
    if tool_desc:
        context.system_prompt = settings.ai.system_prompt.strip() + "\n\n" + tool_desc
    log.info("Loaded tools into test session: %s", list(tools_registry.list_tools().keys()))
except Exception as e:
    log.warning("Tool registry init error: %s", e)

try:
    tts_engine = get_tts()
    log.info("Initialized TTS for web audio playback: %s", type(tts_engine).__name__)
except Exception as e:
    log.warning("TTS init error: %s", e)

# ── Smart Cube Dashboard State (thread-safe in-memory state with tool sync) ──
_cube_lock = threading.Lock()
cube_state = {
    "cube_name": "Nova Smart Cube 01",
    "weather": {"temp_c": 28, "condition": "Sunny", "icon": "☀️"},
    "dnd": False,
    "output_target": "Cube Speaker",
    "devices": {
        "living_lights": {"on": True, "brightness": 78, "color": "Warm White"},
        "master_fan": {"on": True, "speed": 3},
        "climate_ac": {"on": True, "temp": 22, "mode": "Cool"},
        "smart_plug": {"on": False},
    },
    "sources": [
        {"id": "spotify", "name": "Spotify Connect", "status": "Linked", "connected": True, "type": "music", "account": "Premium"},
        {"id": "youtube", "name": "YouTube", "status": "Active", "connected": True, "type": "video", "account": "Signed In"},
        {"id": "apple_tv", "name": "Apple TV 4K", "status": "HDMI 1", "connected": True, "type": "display", "account": "Living Room"},
        {"id": "hue", "name": "Philips Hue Bridge", "status": "Synced", "connected": True, "type": "bridge", "account": "12 Lights"},
    ],
    "timers": [
        {
            "id": "t_pasta",
            "label": "Pasta",
            "total_sec": 255,
            "remaining_sec": 255,
            "paused": False,
            "last_tick": time.time(),
        }
    ],
    "alarms": [
        {"id": "a_morning", "time": "07:00", "label": "Morning Wake", "enabled": True},
        {"id": "a_standup", "time": "09:30", "label": "Daily Standup", "enabled": False},
    ],
    "reminders": [
        {"id": "r_plants", "label": "Water living room plants", "time": "20:00", "done": False},
    ],
    "routines": {
        "cinema": {"id": "cinema", "name": "Cinema Routine", "desc": "Lights 20%, TV HDMI 1, Fan Low", "icon": "🎬", "active": False},
        "morning": {"id": "morning", "name": "Good Morning", "desc": "Lights 90%, AC 23°C, Briefing", "icon": "☀️", "active": False},
        "focus": {"id": "focus", "name": "Focus Mode", "desc": "DND On, Lofi Radio, Lights 65%", "icon": "🎧", "active": False},
        "bedtime": {"id": "bedtime", "name": "Bedtime", "desc": "Lights Off, Fan 2, AC 21°C, DND", "icon": "🌙", "active": False},
    },
    "broadcast_history": [],
}


def _tick_timers_locked():
    """Update remaining_sec for active timers."""
    now = time.time()
    for t in cube_state["timers"]:
        if not t.get("paused") and t.get("remaining_sec", 0) > 0:
            elapsed = now - t.get("last_tick", now)
            t["remaining_sec"] = max(0, int(round(t["remaining_sec"] - elapsed)))
        t["last_tick"] = now


def _get_cube_snapshot():
    with _cube_lock:
        _tick_timers_locked()
        return json.loads(json.dumps(cube_state))


def _synthesize_tts_async(text_val: str):
    """Synthesize TTS in background and return audio_url if available."""
    if not text_val or not tts_engine:
        return None
    clean_key = text_val.strip().lower()
    if clean_key in _TTS_MEMO_CACHE:
        return _TTS_MEMO_CACHE[clean_key]
    aid = str(uuid.uuid4())
    audio_url = f"/api/audio?id={aid}"
    _TTS_MEMO_CACHE[clean_key] = audio_url
    ev = threading.Event()
    _audio_events[aid] = ev
    _cur_tts = tts_engine

    def _bg_tts(tv=text_val, ak=aid, ready_ev=ev, engine=_cur_tts):
        try:
            if engine:
                data_bytes = engine.synthesize(tv)
                if data_bytes:
                    audio_cache[ak] = data_bytes
        except Exception as exc:
            log.warning("Background TTS synthesis error: %s", exc)
        finally:
            ready_ev.set()

    threading.Thread(target=_bg_tts, daemon=True).start()
    return audio_url


def resolve_youtube_video(query: str) -> dict:
    """Resolve a real YouTube video_id, title, channel, watch_url & embed_url.

    3-layer fallback:
      1. YouTube Data API v3 (if YOUTUBE_API_KEY is set)
      2. yt-dlp flat search (ytsearch1:<query>)
      3. Direct YouTube search HTML regex fallback
    """
    clean_q = re.sub(r"\b(on|in)\s+youtube\b|\byoutube\b", "", query or "", flags=re.IGNORECASE).strip(" ,.-")
    if not clean_q:
        clean_q = "trending music"

    vid = ""
    title = clean_q
    channel = "YouTube"
    thumb = ""

    # Layer 1: YouTube Data API v3
    yt_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if yt_key:
        try:
            import urllib.request as _ur
            api_url = (
                "https://www.googleapis.com/youtube/v3/search?"
                + urllib.parse.urlencode({
                    "part": "snippet",
                    "type": "video",
                    "maxResults": 1,
                    "q": clean_q,
                    "key": yt_key,
                })
            )
            with _ur.urlopen(api_url, timeout=6) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            items = payload.get("items") or []
            if items:
                vid = items[0].get("id", {}).get("videoId", "")
                snip = items[0].get("snippet", {})
                title = snip.get("title") or title
                channel = snip.get("channelTitle") or channel
                thumb = (snip.get("thumbnails", {}).get("high", {}) or {}).get("url", "")
        except Exception as exc:
            log.warning("YouTube Data API fallback triggered: %s", exc)

    # Layer 2: yt-dlp flat search (fast, no stream extraction needed)
    if not vid:
        try:
            import yt_dlp
            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": True,
                "skip_download": True,
                "default_search": "ytsearch1",
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"ytsearch1:{clean_q}", download=False)
            entries = info.get("entries") if isinstance(info, dict) else None
            entry = entries[0] if entries else info
            if isinstance(entry, dict) and entry.get("id"):
                vid = str(entry["id"])[:11]
                title = entry.get("title") or title
                channel = entry.get("uploader") or entry.get("channel") or channel
                thumb = entry.get("thumbnail") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
        except Exception as exc:
            log.warning("yt-dlp flat search fallback triggered: %s", exc)

    # Layer 3: Lightweight YouTube HTML search scrape
    if not vid:
        try:
            import urllib.request as _ur
            search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(clean_q)
            req = _ur.Request(search_url, headers={"User-Agent": "Mozilla/5.0"})
            with _ur.urlopen(req, timeout=6) as resp:
                html_text = resp.read().decode("utf-8", errors="ignore")
            m = re.search(r'"videoId":"([a-zA-Z0-9_-]{11})"', html_text)
            if m:
                vid = m.group(1)
                thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
        except Exception as exc:
            log.warning("YouTube HTML scrape fallback failed: %s", exc)

    if not vid:
        return {}

    return {
        "source": "youtube",
        "video_id": vid,
        "title": title,
        "channel": channel,
        "watch_url": f"https://www.youtube.com/watch?v={vid}",
        "embed_url": f"https://www.youtube.com/embed/{vid}?enablejsapi=1&autoplay=1&playsinline=1&rel=0",
        "thumbnail": thumb or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        "playback_trigger": "youtube_video",
    }


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Nova Smart Cube 01 — Echo Show</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #0B0F17;
      --surface: rgba(18, 24, 38, 0.72);
      --surface-solid: #121826;
      --tile-off: rgba(255, 255, 255, 0.07);
      --tile-blue: #1D8FE1;
      --tile-teal: #00A8B5;
      --cyan: #22d3ee;
      --emerald: #10b981;
      --amber: #f59e0b;
      --purple: #a855f7;
      --rose: #f43f5e;
      --border: rgba(255, 255, 255, 0.08);
      --border-strong: rgba(255, 255, 255, 0.16);
      --text: #f8fafc;
      --text-dim: #94a3b8;
      --text-muted: #64748b;
      --radius: 22px;
      --radius-sm: 16px;
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }

    html, body {
      height: 100%;
      background:
        radial-gradient(circle at 12% 18%, rgba(29, 143, 225, 0.16), transparent 40%),
        radial-gradient(circle at 86% 14%, rgba(0, 168, 181, 0.14), transparent 38%),
        radial-gradient(circle at 50% 90%, rgba(34, 211, 238, 0.08), transparent 45%),
        var(--bg);
      color: var(--text);
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
      overflow-x: hidden;
    }

    ::-webkit-scrollbar { width: 5px; height: 5px; }
    ::-webkit-scrollbar-track { background: transparent; }
    ::-webkit-scrollbar-thumb { background: rgba(255, 255, 255, 0.16); border-radius: 99px; }

    /* ── Echo Show Viewport Shell (1280x800 / 1920x1080 zero-scroll Home) ─── */
    .display-shell {
      height: 100vh;
      display: flex;
      flex-direction: column;
      padding: 14px 24px 12px;
      max-width: 1920px;
      margin: 0 auto;
    }

    /* ── Minimalist Echo Show Top Bar ─────────────────────────────────────── */
    .echo-top-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      height: 46px;
      flex-shrink: 0;
      margin-bottom: 12px;
    }

    .top-left, .top-right {
      display: flex;
      align-items: center;
      gap: 12px;
    }

    .icon-circle-btn {
      width: 40px;
      height: 40px;
      border-radius: 50%;
      border: 1px solid var(--border);
      background: rgba(255, 255, 255, 0.06);
      backdrop-filter: blur(18px);
      color: var(--text);
      font-size: 1.05rem;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      position: relative;
      transition: all 0.18s;
    }

    .icon-circle-btn:hover { background: rgba(255, 255, 255, 0.12); border-color: var(--border-strong); }

    .unread-dot {
      position: absolute;
      top: 7px;
      right: 8px;
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: #1D8FE1;
      box-shadow: 0 0 8px #1D8FE1;
    }

    .weather-chip {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 1.05rem;
      font-weight: 600;
      color: var(--text);
    }

    .clock-display {
      font-size: 1.35rem;
      font-weight: 700;
      letter-spacing: -0.02em;
    }

    .profile-pill {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 5px 12px 5px 6px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.07);
      border: 1px solid var(--border);
      font-size: 0.82rem;
      font-weight: 600;
      cursor: pointer;
    }

    .profile-avatar {
      width: 28px;
      height: 28px;
      border-radius: 50%;
      background: linear-gradient(135deg, var(--tile-blue), var(--tile-teal));
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 0.85rem;
    }

    /* ── Main View Area ───────────────────────────────────────────────────── */
    .views-stage {
      flex: 1;
      min-height: 0;
      position: relative;
    }

    .view-pane {
      display: none;
      height: 100%;
    }

    .view-pane.active {
      display: flex;
      flex-direction: column;
    }

    .glass-card {
      background: var(--surface);
      backdrop-filter: blur(24px);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 18px;
      box-shadow: 0 18px 40px rgba(0, 0, 0, 0.38);
    }

    /* ── VIEW 1: ALEXA+ CONVERSATIONAL HOME (32% / 34% / 34%) ─────────────── */
    .home-asymmetric-grid {
      display: grid;
      grid-template-columns: 32fr 34fr 34fr;
      gap: 18px;
      height: 100%;
      min-height: 0;
    }

    @media (max-width: 1024px) {
      .display-shell { height: auto; min-height: 100vh; }
      .home-asymmetric-grid { grid-template-columns: 1fr; height: auto; }
    }

    /* Left Column: Alexa+ Conversational Assistant */
    .assistant-col {
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      min-height: 0;
    }

    .assistant-prompt-area {
      flex: 1;
      min-height: 0;
      display: flex;
      flex-direction: column;
    }

    .assistant-headline {
      font-size: clamp(1.15rem, 1.8vw, 1.55rem);
      font-weight: 700;
      line-height: 1.3;
      letter-spacing: -0.02em;
      margin-bottom: 10px;
    }

    .chat-scroll {
      flex: 1;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 8px;
      padding-right: 4px;
      margin-bottom: 10px;
    }

    .message {
      max-width: 92%;
      padding: 9px 13px;
      border-radius: 16px;
      font-size: 0.86rem;
      line-height: 1.42;
    }

    .msg-user {
      align-self: flex-end;
      background: rgba(29, 143, 225, 0.28);
      border: 1px solid rgba(29, 143, 225, 0.45);
      color: #fff;
    }

    .msg-nova {
      align-self: flex-start;
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid var(--border);
      color: var(--text);
    }

    .msg-meta {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-top: 5px;
      font-size: 0.7rem;
      color: var(--text-dim);
    }

    .audio-btn {
      background: rgba(34, 211, 238, 0.16);
      border: 1px solid rgba(34, 211, 238, 0.35);
      color: var(--cyan);
      border-radius: 999px;
      padding: 2px 9px;
      font-size: 0.68rem;
      cursor: pointer;
    }

    /* Alexa+ Animated Orb & Waveform */
    .alexa-orb-dock {
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 8px;
      padding-top: 8px;
    }

    .orb-row {
      display: flex;
      align-items: center;
      gap: 14px;
      width: 100%;
    }

    .led-ring-outer {
      position: relative;
      width: 68px;
      height: 68px;
      border-radius: 50%;
      background: radial-gradient(circle, rgba(29, 143, 225, 0.32), rgba(11, 15, 23, 0.95));
      border: 1px solid rgba(34, 211, 238, 0.35);
      box-shadow: 0 0 28px rgba(29, 143, 225, 0.35);
      flex-shrink: 0;
      cursor: pointer;
      transition: all 0.25s;
    }

    .led-dot {
      position: absolute;
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--cyan);
      opacity: 0.8;
    }

    .led-center-core {
      position: absolute;
      inset: 10px;
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 1.25rem;
      background: radial-gradient(circle, rgba(34, 211, 238, 0.25), rgba(11, 15, 23, 0.92));
    }

    .state-listening .led-ring-outer, .led-ring-outer.state-listening {
      box-shadow: 0 0 36px rgba(34, 211, 238, 0.7);
      animation: orbPulse 0.9s infinite alternate;
    }
    .state-speaking .led-ring-outer, .led-ring-outer.state-speaking {
      box-shadow: 0 0 36px rgba(16, 185, 129, 0.65);
      animation: orbPulse 0.65s infinite alternate;
    }
    .state-processing .led-ring-outer, .led-ring-outer.state-processing {
      box-shadow: 0 0 34px rgba(245, 158, 11, 0.6);
    }
    .state-muted .led-ring-outer, .led-ring-outer.state-muted {
      box-shadow: 0 0 20px rgba(168, 85, 247, 0.45);
      border-color: rgba(168, 85, 247, 0.5);
    }

    @keyframes orbPulse {
      from { transform: scale(0.96); }
      to { transform: scale(1.06); }
    }

    #waveform-canvas {
      flex: 1;
      height: 44px;
      border-radius: 12px;
      background: rgba(0, 0, 0, 0.25);
      border: 1px solid var(--border);
    }

    .echo-input-bar {
      display: flex;
      align-items: center;
      gap: 8px;
      width: 100%;
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 5px 8px;
    }

    .echo-input-bar input {
      flex: 1;
      background: transparent;
      border: none;
      color: var(--text);
      font-size: 0.85rem;
      outline: none;
      padding: 4px 8px;
    }

    .btn-pill {
      padding: 7px 14px;
      border-radius: 999px;
      border: none;
      background: var(--tile-blue);
      color: #fff;
      font-size: 0.78rem;
      font-weight: 700;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 5px;
      transition: all 0.18s;
    }

    .btn-pill:hover { filter: brightness(1.1); }
    .btn-pill.ghost {
      background: rgba(255, 255, 255, 0.08);
      border: 1px solid var(--border);
      color: var(--text);
    }
    .btn-pill.recording { background: var(--rose); animation: orbPulse 0.7s infinite alternate; }

    /* Middle Column: Smart Home Cluster */
    .smarthome-col {
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      min-height: 0;
    }

    .camera-strip {
      position: relative;
      height: 145px;
      border-radius: var(--radius-sm);
      overflow: hidden;
      background:
        linear-gradient(180deg, rgba(11, 15, 23, 0.1) 20%, rgba(11, 15, 23, 0.86) 100%),
        radial-gradient(circle at 60% 40%, rgba(29, 143, 225, 0.25), #0f172a);
      border: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      padding: 12px 14px;
      margin-bottom: 12px;
    }

    .live-badge {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 3px 9px;
      border-radius: 999px;
      background: rgba(0, 0, 0, 0.55);
      font-size: 0.68rem;
      font-weight: 700;
      letter-spacing: 0.04em;
      width: fit-content;
    }

    .tile-grid-2x2 {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
      flex: 1;
    }

    .echo-tile {
      border-radius: var(--radius-sm);
      background: var(--tile-off);
      border: 1px solid var(--border);
      padding: 14px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      cursor: pointer;
      transition: all 0.2s;
      position: relative;
    }

    .echo-tile.active-blue {
      background: linear-gradient(135deg, #1D8FE1, #1474bd);
      border-color: rgba(255, 255, 255, 0.22);
      box-shadow: 0 8px 22px rgba(29, 143, 225, 0.3);
    }

    .echo-tile.active-teal {
      background: linear-gradient(135deg, #00A8B5, #008590);
      border-color: rgba(255, 255, 255, 0.22);
      box-shadow: 0 8px 22px rgba(0, 168, 181, 0.28);
    }

    .echo-tile-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 1.2rem;
    }

    .echo-tile-title { font-size: 0.94rem; font-weight: 700; margin-top: 8px; }
    .echo-tile-state { font-size: 0.78rem; color: rgba(255, 255, 255, 0.82); margin-top: 2px; }

    .pagination-dots {
      display: flex;
      justify-content: center;
      gap: 6px;
      margin-top: 10px;
    }

    .p-dot { width: 6px; height: 6px; border-radius: 50%; background: rgba(255, 255, 255, 0.25); }
    .p-dot.active { width: 18px; border-radius: 99px; background: #fff; }

    /* Right Column: Ambient Memories / Glanceable Card */
    .memories-col {
      position: relative;
      border-radius: var(--radius);
      overflow: hidden;
      border: 1px solid var(--border);
      background:
        linear-gradient(180deg, rgba(11, 15, 23, 0.15) 35%, rgba(11, 15, 23, 0.92) 100%),
        linear-gradient(135deg, #1e293b, #0f172a 55%, #064e3b);
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      padding: 18px;
      min-height: 0;
    }

    .mini-np-pill {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 10px 12px;
      border-radius: 16px;
      background: rgba(11, 15, 23, 0.72);
      backdrop-filter: blur(18px);
      border: 1px solid var(--border-strong);
      cursor: pointer;
    }

    /* ── VIEW 2: SMART HOME CONTROL GRID ──────────────────────────────────── */
    .filter-tabs-row {
      display: flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 16px;
      flex-wrap: wrap;
    }

    .filter-pill {
      padding: 8px 16px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid var(--border);
      color: var(--text-dim);
      font-size: 0.84rem;
      font-weight: 600;
      cursor: pointer;
    }

    .filter-pill.active {
      background: #fff;
      color: #0B0F17;
    }

    .devices-full-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
      gap: 14px;
    }

    /* ── VIEW 3: FULL-SCREEN MUSIC NOW-PLAYING ────────────────────────────── */
    .media-full-backdrop {
      position: relative;
      border-radius: var(--radius);
      overflow: hidden;
      height: 100%;
      border: 1px solid var(--border);
      background: var(--surface-solid);
      display: grid;
      grid-template-columns: 360px 1fr;
      gap: 28px;
      padding: 28px;
      align-items: center;
    }

    @media (max-width: 960px) {
      .media-full-backdrop { grid-template-columns: 1fr; height: auto; }
    }

    .media-blur-bg {
      position: absolute;
      inset: -30px;
      background-size: cover;
      background-position: center;
      filter: blur(55px) brightness(0.35);
      z-index: 0;
    }

    .media-art-large {
      position: relative;
      z-index: 1;
      width: 100%;
      aspect-ratio: 1 / 1;
      max-width: 340px;
      border-radius: 18px;
      background: linear-gradient(135deg, #1D8FE1, #00A8B5);
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 4rem;
      overflow: hidden;
      box-shadow: 0 24px 50px rgba(0, 0, 0, 0.55);
    }

    .media-art-large img { width: 100%; height: 100%; object-fit: cover; display: none; }

    .media-right-pane {
      position: relative;
      z-index: 1;
      display: flex;
      flex-direction: column;
      gap: 14px;
      min-width: 0;
    }

    .transport-circle-row {
      display: flex;
      align-items: center;
      gap: 16px;
    }

    .transport-btn {
      width: 48px;
      height: 48px;
      border-radius: 50%;
      border: 1px solid var(--border-strong);
      background: rgba(255, 255, 255, 0.1);
      color: #fff;
      font-size: 1.1rem;
      cursor: pointer;
    }

    .transport-btn.play-main {
      width: 60px;
      height: 60px;
      background: #fff;
      color: #0B0F17;
      font-size: 1.25rem;
    }

    /* ── VIEW 4: VIDEO HOME LAUNCHER ──────────────────────────────────────── */
    .video-hero {
      border-radius: var(--radius);
      padding: 26px 28px;
      background:
        linear-gradient(90deg, rgba(11, 15, 23, 0.94) 30%, rgba(11, 15, 23, 0.35) 100%),
        linear-gradient(135deg, #1e1b4b, #0f766e);
      border: 1px solid var(--border);
      margin-bottom: 18px;
      display: flex;
      flex-direction: column;
      justify-content: flex-end;
      min-height: 200px;
    }

    .app-tiles-row {
      display: flex;
      gap: 16px;
      flex-wrap: wrap;
      margin-bottom: 16px;
    }

    .app-tile {
      width: 112px;
      text-align: center;
      cursor: pointer;
    }

    .app-tile-box {
      width: 112px;
      height: 92px;
      border-radius: 18px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-weight: 800;
      font-size: 1rem;
      border: 1px solid var(--border-strong);
      margin-bottom: 6px;
    }

    /* ── Bottom Voice Hint & Collapsible View Switcher ────────────────────── */
    .echo-footer {
      flex-shrink: 0;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding-top: 10px;
      flex-wrap: wrap;
    }

    .voice-hint {
      font-style: italic;
      font-size: 0.82rem;
      color: var(--text-dim);
    }

    .nav-pill-bar {
      display: inline-flex;
      gap: 4px;
      padding: 4px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid var(--border);
    }

    .nav-pill-btn {
      padding: 6px 14px;
      border-radius: 999px;
      border: none;
      background: transparent;
      color: var(--text-dim);
      font-size: 0.78rem;
      font-weight: 600;
      cursor: pointer;
    }

    .nav-pill-btn.active {
      background: var(--tile-blue);
      color: #fff;
    }

    /* ── Modals ───────────────────────────────────────────────────────────── */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      z-index: 80;
      background: rgba(2, 6, 12, 0.75);
      backdrop-filter: blur(8px);
      display: none;
      align-items: center;
      justify-content: center;
      padding: 18px;
    }
    .modal-backdrop.open { display: flex; }
    .modal-card {
      width: 100%;
      max-width: 500px;
      background: var(--surface-solid);
      border: 1px solid var(--border-strong);
      border-radius: var(--radius);
      padding: 20px;
    }
    .form-field {
      width: 100%;
      padding: 9px 12px;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: rgba(0, 0, 0, 0.35);
      color: var(--text);
      font-size: 0.84rem;
      margin-top: 6px;
      outline: none;
    }
    .list-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 8px 11px;
      border-radius: 12px;
      background: rgba(255, 255, 255, 0.05);
      border: 1px solid var(--border);
      font-size: 0.8rem;
      margin-top: 6px;
    }
    .toggle-switch-btn {
      padding: 4px 11px;
      border-radius: 999px;
      border: 1px solid var(--border);
      font-size: 0.7rem;
      font-weight: 700;
      cursor: pointer;
    }
    .toggle-switch-btn.active { background: var(--emerald); color: #041b11; border-color: var(--emerald); }
    .toggle-switch-btn.inactive { background: rgba(255, 255, 255, 0.08); color: var(--text-dim); }
  </style>
</head>
<body>
  <div class="display-shell">

    <!-- ── Minimalist Echo Show Top Bar ───────────────────────────────────── -->
    <header class="echo-top-bar">
      <div class="top-left">
        <button class="icon-circle-btn" onclick="switchTab('settings')" title="Node & Settings">≡</button>
        <button class="icon-circle-btn" onclick="openModal('timers-modal')" title="Timers, Alarms & Notifications">
          🔔<span class="unread-dot" id="notif-dot"></span>
        </button>
        <span id="header-timer-text" style="font-size:0.78rem; color:#fbbf24; font-family:'JetBrains Mono', monospace; cursor:pointer;" onclick="openModal('timers-modal')">04:15 Pasta</span>
        <button class="btn-pill ghost" style="padding:4px 10px; font-size:0.72rem;" onclick="openModal('broadcast-modal')">📢 Drop-In</button>
        <button id="top-dnd-pill" class="btn-pill ghost" style="padding:4px 10px; font-size:0.72rem;" onclick="toggleDND()">🌙 DND: OFF</button>
        <button id="top-mic-pill" class="btn-pill ghost" style="padding:4px 10px; font-size:0.72rem;" onclick="toggleMute()">🎙️ Mic ON</button>
      </div>

      <div class="top-right">
        <span class="weather-chip" id="weather-pill">☀️ 28°C</span>
        <span class="clock-display" id="header-clock">--:--</span>
        <div class="profile-pill" onclick="switchTab('settings')">
          <div class="profile-avatar">🧊</div>
          <span>Nova Cube 01</span>
        </div>
      </div>
    </header>

    <!-- ── Main Views Stage ───────────────────────────────────────────────── -->
    <main class="views-stage">

      <!-- ══════════════════════════════════════════════════════════════════ -->
      <!-- VIEW A: ALEXA+ CONVERSATIONAL HOME                                -->
      <!-- ══════════════════════════════════════════════════════════════════ -->
      <section id="tab-cube" class="view-pane active">
        <div class="home-asymmetric-grid">

          <!-- Left Column (~32%): Conversational Assistant + Orb -->
          <div class="glass-card assistant-col">
            <div class="assistant-prompt-area">
              <div class="assistant-headline" id="assistant-headline">
                Hi! Ask me anything, play music, or control your home.
              </div>
              <div id="autoplay-banner" style="display:none; padding:7px 10px; border-radius:12px; background:rgba(16,185,129,0.16); border:1px solid rgba(16,185,129,0.35); font-size:0.76rem; margin-bottom:8px; justify-content:space-between; align-items:center;">
                <span id="autoplay-banner-text">Auto-Playing...</span>
                <button class="btn-pill ghost" style="padding:2px 8px; font-size:0.68rem;" onclick="this.parentElement.style.display='none'">✕</button>
              </div>
              <div class="chat-scroll" id="chat-history">
                <div class="message msg-nova">
                  Ready on <strong>Nova Smart Cube 01</strong>. Say <em>"Hey Nova"</em> or tap below.
                </div>
              </div>
            </div>

            <div class="alexa-orb-dock">
              <div class="orb-row">
                <div class="led-ring-outer state-standby" id="led-ring" onclick="triggerWakeWord()" title="Tap to Wake Hey Nova">
                  <div class="led-center-core">💠</div>
                </div>
                <canvas id="waveform-canvas" width="220" height="44"></canvas>
              </div>
              <div style="display:flex; justify-content:space-between; width:100%; font-size:0.72rem; color:var(--text-dim);">
                <span><strong id="state-label" style="color:var(--cyan);">READY</strong> • <span id="state-desc">Listening for "Hey Nova"</span></span>
                <span id="followup-indicator" style="display:none; color:var(--emerald); font-weight:700;">● Follow-Up</span>
              </div>
              <div class="echo-input-bar">
                <button id="mic-btn" class="btn-pill ghost" onclick="toggleMicRecording()">🎤 <span id="mic-btn-label">Speak</span></button>
                <input id="chat-input" type="text" placeholder='Ask Nova...' onkeydown="if(event.key==='Enter') sendChat(true)">
                <button id="send-btn" class="btn-pill" onclick="sendChat(true)">Send</button>
              </div>
            </div>
          </div>

          <!-- Middle Column (~34%): Smart Home Cluster -->
          <div class="glass-card smarthome-col">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
              <strong style="font-size:0.95rem;">Smart Home</strong>
              <button class="btn-pill ghost" style="padding:4px 10px; font-size:0.72rem;" onclick="switchTab('devices')">All Devices →</button>
            </div>

            <div class="camera-strip">
              <span class="live-badge"><span style="width:7px;height:7px;border-radius:50%;background:#10b981;display:inline-block;"></span> LIVE • Living Room Camera</span>
              <div>
                <div style="font-weight:700; font-size:0.92rem;">Front Room Feed</div>
                <div style="font-size:0.74rem; color:var(--text-dim);">Motion clear • 28°C</div>
              </div>
            </div>

            <div class="tile-grid-2x2">
              <div class="echo-tile active-blue" id="tile-living-lights" onclick="toggleDevice('living_lights')">
                <div class="echo-tile-top"><span>💡</span><span onclick="event.stopPropagation(); switchTab('devices')">⋮</span></div>
                <div>
                  <div class="echo-tile-title">Living Lights</div>
                  <div class="echo-tile-state" id="sub-living-lights">On • 78%</div>
                </div>
              </div>

              <div class="echo-tile active-blue" id="tile-master-fan" onclick="toggleDevice('master_fan')">
                <div class="echo-tile-top"><span>🌀</span><span onclick="event.stopPropagation(); switchTab('devices')">⋮</span></div>
                <div>
                  <div class="echo-tile-title">Master Fan</div>
                  <div class="echo-tile-state" id="sub-master-fan">On • Speed 3</div>
                </div>
              </div>

              <div class="echo-tile active-teal" id="tile-climate-ac" onclick="toggleDevice('climate_ac')">
                <div class="echo-tile-top"><span>❄️</span><span onclick="event.stopPropagation(); switchTab('devices')">⋮</span></div>
                <div>
                  <div class="echo-tile-title">Climate AC</div>
                  <div class="echo-tile-state" id="sub-climate-ac">Cool to 22°C</div>
                </div>
              </div>

              <div class="echo-tile" id="tile-cinema-routine" onclick="runRoutine('cinema')">
                <div class="echo-tile-top"><span>🎬</span><span onclick="event.stopPropagation(); switchTab('routines')">⋮</span></div>
                <div>
                  <div class="echo-tile-title">Cinema Routine</div>
                  <div class="echo-tile-state">One-Tap Scene</div>
                </div>
              </div>
            </div>

            <div class="pagination-dots">
              <span class="p-dot active"></span><span class="p-dot"></span><span class="p-dot"></span>
            </div>
          </div>

          <!-- Right Column (~34%): Ambient Memories & Glanceable Card -->
          <div class="memories-col">
            <div class="mini-np-pill" onclick="switchTab('media')">
              <span style="font-size:1.35rem;">🎵</span>
              <div style="flex:1; min-width:0;">
                <div id="home-np-title" style="font-size:0.84rem; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">No Track Playing</div>
                <div id="home-np-sub" style="font-size:0.72rem; color:var(--text-dim);">Tap to open Media Player</div>
              </div>
              <span style="font-size:0.75rem; color:var(--cyan); font-weight:700;">Open →</span>
            </div>

            <div>
              <div style="font-size:0.74rem; text-transform:uppercase; letter-spacing:0.08em; color:var(--cyan); font-weight:700; margin-bottom:4px;">Daily Moments</div>
              <div style="font-size:1.35rem; font-weight:800; line-height:1.25;">Ambient Memories & Schedule</div>
              <div style="font-size:0.84rem; color:var(--text-dim); margin-top:6px;">
                28°C Sunny • Next: Morning Wake 07:00 • Spotify & YouTube Synced
              </div>
            </div>
          </div>

        </div>
      </section>

      <!-- ══════════════════════════════════════════════════════════════════ -->
      <!-- VIEW B: SMART HOME CONTROL GRID                                   -->
      <!-- ══════════════════════════════════════════════════════════════════ -->
      <section id="tab-devices" class="view-pane">
        <div class="glass-card" style="height:100%; overflow-y:auto;">
          <div class="filter-tabs-row">
            <button class="icon-circle-btn" onclick="switchTab('cube')">‹</button>
            <button class="filter-pill active" onclick="filterDevices('all', this)">Favorites</button>
            <button class="filter-pill" onclick="filterDevices('all', this)">Groups</button>
            <button class="filter-pill" onclick="filterDevices('lights', this)">Lights</button>
            <button class="filter-pill" onclick="filterDevices('plugs', this)">Plugs</button>
            <button class="filter-pill" onclick="filterDevices('climate', this)">Climate</button>
            <button class="btn-pill" style="padding:6px 12px; font-size:0.74rem;" onclick="openModal('add-device-modal')">+ Add Device</button>
            <span id="iot-confirm-badge" style="margin-left:auto; font-size:0.76rem; color:var(--emerald); font-weight:600;">● State Confirmed</span>
          </div>

          <div class="devices-full-grid" id="devices-full-grid">
            <div class="echo-tile active-blue" data-cat="lights" id="dev-tile-lights" onclick="toggleDevice('living_lights')">
              <div class="echo-tile-top"><span>💡</span><span>⋮</span></div>
              <div>
                <div class="echo-tile-title">Living Room Lights</div>
                <div class="echo-tile-state" id="dev-sub-lights">On • 78%</div>
                <input type="range" min="0" max="100" value="78" id="dev-slider-lights" style="width:100%; margin-top:8px;" onclick="event.stopPropagation()" oninput="setLightsBrightness(this.value)">
              </div>
            </div>

            <div class="echo-tile active-blue" data-cat="climate" id="dev-tile-fan" onclick="toggleDevice('master_fan')">
              <div class="echo-tile-top"><span>🌀</span><span>⋮</span></div>
              <div>
                <div class="echo-tile-title">Master Fan</div>
                <div class="echo-tile-state" id="dev-sub-fan">On • Speed 3</div>
                <div style="display:flex; gap:6px; margin-top:8px;" onclick="event.stopPropagation()">
                  <button class="btn-pill ghost" style="flex:1; justify-content:center;" onclick="stepFan(-1)">-</button>
                  <button class="btn-pill ghost" style="flex:1; justify-content:center;" onclick="stepFan(1)">+</button>
                </div>
              </div>
            </div>

            <div class="echo-tile active-teal" data-cat="climate" id="dev-tile-ac" onclick="toggleDevice('climate_ac')">
              <div class="echo-tile-top"><span>❄️</span><span>⋮</span></div>
              <div>
                <div class="echo-tile-title">Climate AC</div>
                <div class="echo-tile-state" id="dev-sub-ac">22°C • Cool</div>
                <div style="display:flex; gap:6px; margin-top:8px;" onclick="event.stopPropagation()">
                  <button class="btn-pill ghost" style="flex:1; justify-content:center;" onclick="stepAC(-1)">-1°C</button>
                  <button class="btn-pill ghost" style="flex:1; justify-content:center;" onclick="stepAC(1)">+1°C</button>
                </div>
              </div>
            </div>

            <div class="echo-tile" data-cat="plugs" id="dev-tile-plug" onclick="toggleDevice('smart_plug')">
              <div class="echo-tile-top"><span>🔌</span><span>⋮</span></div>
              <div>
                <div class="echo-tile-title">Smart Plug</div>
                <div class="echo-tile-state" id="sub-smart-plug">Off</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- ══════════════════════════════════════════════════════════════════ -->
      <!-- VIEW C: FULL-SCREEN MUSIC NOW-PLAYING                             -->
      <!-- ══════════════════════════════════════════════════════════════════ -->
      <section id="tab-media" class="view-pane">
        <div class="media-full-backdrop">
          <div class="media-blur-bg" id="media-blur-bg"></div>

          <div class="media-art-large">
            <img id="now-playing-thumb" alt="Album Art">
            <span id="now-playing-icon">🎧</span>
          </div>

          <div class="media-right-pane">
            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
              <button class="icon-circle-btn" style="width:32px; height:32px; font-size:0.9rem;" onclick="switchTab('cube')" title="Back to Home">‹</button>
              <span class="btn-pill ghost" id="media-status-pill" style="font-size:0.72rem;">IDLE</span>
              <span class="btn-pill ghost" id="media-routing-badge" style="font-size:0.72rem; color:var(--emerald);">Audio Stream</span>
              <button class="btn-pill ghost" style="padding:3px 9px; font-size:0.68rem;" onclick="overrideMediaSource('auto')">Auto</button>
              <button class="btn-pill ghost" style="padding:3px 9px; font-size:0.68rem;" onclick="overrideMediaSource('spotify')">Spotify</button>
              <button class="btn-pill ghost" style="padding:3px 9px; font-size:0.68rem;" onclick="overrideMediaSource('youtube')">YouTube</button>
              <span id="rec-reason-badge" style="font-size:0.76rem; color:var(--cyan); font-weight:600;">✨ Recommended for Nova Cube</span>
              <span id="ducking-badge" style="display:none; font-size:0.72rem; color:var(--amber); font-weight:700;">DUCKED</span>
            </div>

            <div>
              <div id="now-playing-title" style="font-size:1.7rem; font-weight:800; line-height:1.2;">No Track Playing</div>
              <div id="now-playing-sub" style="font-size:0.95rem; color:var(--text-dim); margin-top:4px;">Spotify Connect / YouTube Music</div>
            </div>

            <div style="display:flex; gap:8px; flex-wrap:wrap;">
              <button id="video-toggle-btn" class="btn-pill ghost" onclick="toggleVideoMode()">🎬 Watch Video</button>
              <button id="lyrics-toggle-btn" class="btn-pill ghost" onclick="toggleLyricsPanel()">🎤 Lyrics</button>
              <button id="btn-like-track" class="btn-pill ghost" onclick="interactTrack('like')">🤍 Like</button>
              <button class="btn-pill ghost" onclick="interactTrack('playlist_add')">➕ Playlist</button>
              <button class="btn-pill ghost" onclick="interactTrack('share')">📺 Cast</button>
              <button class="btn-pill ghost" onclick="interactTrack('dislike')">👎</button>
            </div>

            <!-- Expandable Video & Lyrics Containers -->
            <div id="yt-video-container" style="display:none; background:rgba(6,10,16,0.9); border:1px solid var(--border-strong); border-radius:16px; padding:10px;">
              <div style="display:flex; justify-content:space-between; margin-bottom:6px; font-size:0.74rem;">
                <span style="color:var(--cyan); font-weight:700;">🎬 Video Player</span>
                <div style="display:flex; gap:8px;">
                  <a id="yt-watch-btn" href="#" target="_blank" style="color:var(--cyan);">Watch on YouTube ↗</a>
                  <button class="btn-pill ghost" style="padding:2px 8px; font-size:0.68rem;" onclick="toggleVideoMode(false)">Minimize</button>
                </div>
              </div>
              <div style="aspect-ratio:16/9; max-height:220px; width:100%;">
                <iframe id="yt-video-frame" style="width:100%; height:100%; border:none; border-radius:10px;" allow="autoplay; encrypted-media" allowfullscreen></iframe>
              </div>
              <div id="yt-embed-fallback" style="display:flex; justify-content:space-between; align-items:center; margin-top:6px; font-size:0.72rem; color:#fcd34d;">
                <span id="yt-embed-fallback-msg">If embed is blocked (Error 150/153), open directly:</span>
                <a id="yt-watch-fallback-btn" href="#" target="_blank" class="btn-pill" style="padding:3px 10px; font-size:0.7rem; text-decoration:none;">Open on YouTube ↗</a>
              </div>
            </div>

            <div id="lyrics-panel" style="display:none; background:rgba(6,10,16,0.9); border:1px solid var(--border-strong); border-radius:16px; padding:12px;">
              <div style="display:flex; justify-content:space-between; margin-bottom:6px; font-size:0.74rem;">
                <span style="color:var(--emerald); font-weight:700;">🎤 Live Lyrics (LRCLIB)</span>
                <button class="btn-pill ghost" style="padding:2px 8px; font-size:0.68rem;" onclick="toggleLyricsPanel(false)">Close</button>
              </div>
              <div id="lyrics-content" style="max-height:150px; overflow-y:auto; font-size:0.82rem; line-height:1.6; color:var(--text-dim);"></div>
            </div>

            <div class="transport-circle-row">
              <button class="transport-btn" onclick="sendMediaAction('prev')">⏮</button>
              <button class="transport-btn play-main" id="play-pause-btn" onclick="togglePlayPause()">▶</button>
              <button class="transport-btn" onclick="skipWithAffinity()">⏭</button>
              <button class="transport-btn" onclick="sendMediaAction('stop')">⏹</button>
              <div style="display:flex; align-items:center; gap:8px; flex:1; max-width:220px;">
                <span>🔊</span>
                <input type="range" min="0" max="100" value="50" id="vol-slider" style="flex:1;" oninput="changeVolume(this.value)">
                <span id="vol-display" style="font-size:0.76rem; font-family:'JetBrains Mono';">50%</span>
              </div>
              <button id="autoplay-toggle-btn" class="toggle-switch-btn active" onclick="toggleAutoplay()">Auto: ON</button>
            </div>

            <div style="display:flex; align-items:center; gap:10px;">
              <span id="media-time-elapsed" style="font-size:0.74rem; font-family:'JetBrains Mono'; color:var(--text-dim); min-width:38px;">0:00</span>
              <input type="range" id="media-scrubber" min="0" max="100" value="0" style="flex:1; accent-color:var(--cyan); cursor:pointer;" oninput="seekMedia(this.value)">
              <span id="media-time-total" style="font-size:0.74rem; font-family:'JetBrains Mono'; color:var(--text-dim); min-width:38px;">0:00</span>
            </div>

            <div id="rec-queue-list" style="display:grid; grid-template-columns:repeat(3,1fr); gap:8px;"></div>
            <audio id="radio-audio-stream" style="display:none;"></audio>
          </div>
        </div>
      </section>

      <!-- ══════════════════════════════════════════════════════════════════ -->
      <!-- VIEW D: VIDEO HOME LAUNCHER                                       -->
      <!-- ══════════════════════════════════════════════════════════════════ -->
      <section id="tab-video" class="view-pane">
        <div class="glass-card" style="height:100%; overflow-y:auto;">
          <div style="display:flex; align-items:center; gap:12px; margin-bottom:14px;">
            <button class="icon-circle-btn" onclick="switchTab('cube')">‹</button>
            <strong style="letter-spacing:0.08em; font-size:0.9rem;">VIDEO HOME</strong>
            <div style="margin-left:auto; display:flex; gap:8px;">
              <input id="yt-search-input" class="form-field" style="margin-top:0; width:260px;" placeholder="Search YouTube / TV..." onkeydown="if(event.key==='Enter') searchAndWatchYouTube()">
              <button class="btn-pill" onclick="searchAndWatchYouTube()">Watch</button>
            </div>
          </div>

          <div class="video-hero" id="video-hero-banner">
            <span style="font-size:0.75rem; font-weight:700; color:var(--cyan); margin-bottom:6px;">FEATURED ON YOUTUBE</span>
            <h2 style="font-size:1.8rem; font-weight:800; margin-bottom:8px;">Uppum Mulakum — Latest Episode</h2>
            <div style="display:flex; gap:10px;">
              <button class="btn-pill" onclick="sendPrompt('play latest Uppum Mulakum episode in YouTube')">▶ Watch Now</button>
              <button class="btn-pill ghost" onclick="sendTVAction('power_toggle')">📺 Toggle Living Room TV</button>
            </div>
          </div>

          <div id="video-tab-player" style="display:none; margin-bottom:16px; background:rgba(6,10,16,0.92); border:1px solid var(--border-strong); border-radius:18px; padding:12px;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
              <strong id="video-tab-title" style="color:var(--cyan); font-size:0.86rem;">🎬 Now Playing Video</strong>
              <div style="display:flex; gap:8px;">
                <a id="video-tab-watch" href="#" target="_blank" style="color:var(--cyan); font-size:0.76rem;">Open on YouTube ↗</a>
                <button class="btn-pill ghost" style="padding:2px 8px; font-size:0.7rem;" onclick="document.getElementById('video-tab-player').style.display='none'">Close</button>
              </div>
            </div>
            <div style="aspect-ratio:16/9; max-height:360px; width:100%;">
              <iframe id="video-tab-frame" style="width:100%; height:100%; border:none; border-radius:12px;" allow="autoplay; encrypted-media" allowfullscreen></iframe>
            </div>
          </div>

          <div class="app-tiles-row">
            <div class="app-tile" onclick="sendTVAction('launch_app',{app:'YouTube'})"><div class="app-tile-box" style="background:#b91c1c;">YouTube</div><span style="font-size:0.78rem;">YouTube</span></div>
            <div class="app-tile" onclick="sendTVAction('launch_app',{app:'Prime Video'})"><div class="app-tile-box" style="background:#0284c7;">prime</div><span style="font-size:0.78rem;">Prime Video</span></div>
            <div class="app-tile" onclick="sendTVAction('launch_app',{app:'Netflix'})"><div class="app-tile-box" style="background:#991b1b;">NETFLIX</div><span style="font-size:0.78rem;">Netflix</span></div>
            <div class="app-tile" onclick="sendTVAction('set_input',{input:'HDMI 1'})"><div class="app-tile-box" style="background:#1e293b;">Apple TV</div><span style="font-size:0.78rem;">Apple TV 4K</span></div>
          </div>

          <div class="filter-tabs-row">
            <button class="filter-pill" onclick="playYouTubeTrack('sci-fi trailers', true)">Sci-Fi</button>
            <button class="filter-pill" onclick="playYouTubeTrack('malayalam comedy episodes', true)">Comedies</button>
            <button class="filter-pill" onclick="playYouTubeTrack('nature documentary 4k', true)">Documentaries</button>
            <button class="filter-pill" onclick="playYouTubeTrack('lofi study live', true)">Music Live</button>
          </div>
        </div>
      </section>

      <!-- ══════════════════════════════════════════════════════════════════ -->
      <!-- VIEW E: NODE SETTINGS & TELEMETRY                                 -->
      <!-- ══════════════════════════════════════════════════════════════════ -->
      <section id="tab-settings" class="view-pane">
        <div class="glass-card" style="height:100%; overflow-y:auto;">
          <div style="display:flex; align-items:center; gap:12px; margin-bottom:16px;">
            <button class="icon-circle-btn" onclick="switchTab('cube')">‹</button>
            <strong style="font-size:1rem;">Node Telemetry, Routines & Settings</strong>
            <button class="btn-pill ghost" style="margin-left:auto;" id="header-dnd-btn" onclick="toggleDND()">🌙 <span id="header-dnd-pill">DND: OFF</span></button>
            <button class="btn-pill ghost" id="btn-mute" onclick="toggleMute()">🔇 <span id="mute-label">Mute Cube</span></button>
          </div>

          <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); gap:16px;">
            <div class="glass-card">
              <strong style="font-size:0.86rem;">⚡ Voice & VAD Controls</strong>
              <div class="list-row">
                <span>Hands-Free Wake</span>
                <button id="handsfree-toggle-btn" class="toggle-switch-btn inactive" onclick="toggleHandsFree()">OFF</button>
              </div>
              <div class="list-row">
                <span>Auto-Send on Silence (<span id="silence-vad-badge">VAD Ready</span>)</span>
                <button id="autosend-toggle-btn" class="toggle-switch-btn active" onclick="toggleAutoSendOnSilence()">ON</button>
              </div>
              <div id="silence-countdown-card" style="display:none; margin-top:8px; font-size:0.74rem; color:var(--cyan);">
                <div id="silence-status-text">Silence detected...</div>
                <div style="height:4px; background:rgba(255,255,255,0.1); border-radius:99px; margin-top:4px;"><div id="silence-progress-bar" style="height:100%; width:0%; background:var(--cyan);"></div></div>
              </div>
            </div>

            <div class="glass-card">
              <strong style="font-size:0.86rem;">📊 Live System Diagnostics</strong>
              <div class="list-row"><span>AI Provider</span><strong id="diag-provider" style="color:var(--cyan);">groq</strong></div>
              <div class="list-row"><span>Model</span><strong id="diag-model" style="color:var(--cyan);">groq/compound-mini</strong></div>
              <div class="list-row"><span>Last Latency</span><strong id="diag-latency" style="color:var(--cyan);">-- ms</strong></div>
              <div class="list-row"><span>Context Turns</span><strong id="diag-turns" style="color:var(--cyan);">0</strong></div>
            </div>

            <div class="glass-card">
              <strong style="font-size:0.86rem;">✨ Routines & App Sync</strong>
              <div id="routines-list"></div>
              <div id="header-source-pills" style="display:flex; gap:6px; flex-wrap:wrap; margin-top:10px;"></div>
            </div>
          </div>
        </div>
      </section>

    </main>

    <!-- ── Bottom Voice Hint & View Switcher ──────────────────────────────── -->
    <footer class="echo-footer">
      <div class="voice-hint">Try "Hey Nova, play Lofi Beats" or "Play latest Uppum Mulakum episode in YouTube"</div>
      <nav class="nav-pill-bar">
        <button class="nav-pill-btn active" data-tab="cube" onclick="switchTab('cube')">Home</button>
        <button class="nav-pill-btn" data-tab="devices" onclick="switchTab('devices')">Smart Home</button>
        <button class="nav-pill-btn" data-tab="media" onclick="switchTab('media')">Media</button>
        <button class="nav-pill-btn" data-tab="video" onclick="switchTab('video')">Video</button>
        <button class="nav-pill-btn" data-tab="settings" onclick="switchTab('settings')">Node Settings</button>
      </nav>
    </footer>
  </div>

  <!-- ── Modals (Timers / Add Source) ─────────────────────────────────────── -->
  <div class="modal-backdrop" id="timers-modal" onclick="if(event.target===this) closeModal('timers-modal')">
    <div class="modal-card">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
        <strong>⏱️ Timers, Alarms & Reminders</strong>
        <button class="btn-pill ghost" onclick="closeModal('timers-modal')">✕</button>
      </div>
      <div style="display:flex; gap:6px; margin-bottom:8px;">
        <input id="new-timer-label" class="form-field" style="margin-top:0; flex:1;" placeholder="Timer label">
        <input id="new-timer-min" type="number" class="form-field" style="margin-top:0; width:80px;" value="5" min="1">
        <button class="btn-pill" onclick="addTimer()">+ Timer</button>
      </div>
      <div id="modal-timers-list"></div>
      <div id="modal-alarms-list"></div>
      <div id="modal-reminders-list"></div>
    </div>
  </div>

  <div class="modal-backdrop" id="add-source-modal" onclick="if(event.target===this) closeModal('add-source-modal')">
    <div class="modal-card">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
        <strong>➕ Add App or Smart Source</strong>
        <button class="btn-pill ghost" onclick="closeModal('add-source-modal')">✕</button>
      </div>
      <input id="new-source-name" class="form-field" placeholder="e.g. Apple Music, Sonos">
      <select id="new-source-type" class="form-field"><option value="music">Music</option><option value="video">Video</option><option value="bridge">Bridge</option></select>
      <input id="new-source-account" class="form-field" placeholder="Account / Room">
      <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:12px;">
        <button class="btn-pill ghost" onclick="closeModal('add-source-modal')">Cancel</button>
        <button class="btn-pill" onclick="submitNewSource()">Link Source</button>
      </div>
    </div>
  </div>

  <div class="modal-backdrop" id="broadcast-modal" onclick="if(event.target===this) closeModal('broadcast-modal')">
    <div class="modal-card">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
        <strong>📢 Drop-In / Intercom Broadcast</strong>
        <button class="btn-pill ghost" onclick="closeModal('broadcast-modal')">✕</button>
      </div>
      <input id="broadcast-modal-input" class="form-field" placeholder="Announce to all rooms...">
      <select id="broadcast-modal-target" class="form-field"><option value="All Cubes">All Cubes</option><option value="Living Room">Living Room</option><option value="Kitchen">Kitchen</option></select>
      <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:12px;">
        <button class="btn-pill ghost" onclick="closeModal('broadcast-modal')">Cancel</button>
        <button class="btn-pill" onclick="sendBroadcastModal()">Broadcast</button>
      </div>
    </div>
  </div>

  <div class="modal-backdrop" id="add-device-modal" onclick="if(event.target===this) closeModal('add-device-modal')">
    <div class="modal-card">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
        <strong>➕ Add Real IoT Device</strong>
        <button class="btn-pill ghost" onclick="closeModal('add-device-modal')">✕</button>
      </div>
      <input id="dev-new-name" class="form-field" placeholder="Device Name (e.g. Kitchen Light)">
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px;">
        <input id="dev-new-room" class="form-field" placeholder="Room (e.g. Kitchen)" value="Living Room">
        <select id="dev-new-type" class="form-field"><option value="light">Light</option><option value="fan">Fan</option><option value="climate">AC / Climate</option><option value="switch">Switch / Plug</option></select>
      </div>
      <select id="dev-new-proto" class="form-field">
        <option value="http">Local HTTP / Tasmota / Shelly / ESP32</option>
        <option value="home_assistant">Home Assistant REST</option>
        <option value="webhook">Webhook</option>
      </select>
      <input id="dev-new-endpoint" class="form-field" placeholder="Endpoint URL (e.g. http://192.168.1.50/cm?cmnd=Power%20Toggle)">
      <input id="dev-new-token" class="form-field" placeholder="Optional Auth / Bearer Token">
      <div id="dev-test-status" style="font-size:0.74rem; color:var(--text-dim); margin-top:8px;"></div>
      <div style="display:flex; justify-content:space-between; gap:8px; margin-top:12px; flex-wrap:wrap;">
        <button class="btn-pill ghost" onclick="discoverHADevices()">🔍 Discover HA</button>
        <div style="display:flex; gap:8px;">
          <button class="btn-pill ghost" onclick="testNewDevice()">Test</button>
          <button class="btn-pill" onclick="saveNewDevice()">Save Device</button>
        </div>
      </div>
    </div>
  </div>

  <audio id="tts-audio-player"></audio>

  <script>
    let isMuted = false;
    let currentLEDState = 'STANDBY';
    let isChatProcessing = false;
    let lastChatStartTime = 0;
    let cubeData = null;

    // 12 LEDs on Orb Ring
    const ring = document.getElementById('led-ring');
    for (let i = 0; i < 12; i++) {
      const angle = (i / 12) * 2 * Math.PI - Math.PI / 2;
      const dot = document.createElement('div');
      dot.className = 'led-dot';
      dot.style.left = (34 + 29 * Math.cos(angle) - 3) + 'px';
      dot.style.top = (34 + 29 * Math.sin(angle) - 3) + 'px';
      ring.appendChild(dot);
    }

    // Live Waveform Visualizer
    const waveCanvas = document.getElementById('waveform-canvas');
    const waveCtx = waveCanvas ? waveCanvas.getContext('2d') : null;
    let wavePhase = 0;
    function drawWaveform() {
      if (!waveCtx) return;
      const w = waveCanvas.width, h = waveCanvas.height;
      waveCtx.clearRect(0, 0, w, h);
      const bars = 28, barW = (w - 12) / bars;
      wavePhase += 0.08;
      for (let i = 0; i < bars; i++) {
        let amp = 0.14;
        if (vadAnalyser && vadDataArray && isRecordingMic) {
          const idx = Math.min(vadDataArray.length - 1, Math.floor((i / bars) * vadDataArray.length));
          amp = Math.max(0.12, vadDataArray[idx] / 255);
        } else if (currentLEDState === 'SPEAKING') amp = 0.25 + 0.65 * Math.abs(Math.sin(wavePhase * 1.8 + i * 0.45));
        else if (currentLEDState === 'LISTENING') amp = 0.2 + 0.45 * Math.abs(Math.sin(wavePhase * 1.4 + i * 0.35));
        else if (currentLEDState === 'PROCESSING') amp = 0.18 + 0.35 * Math.abs(Math.cos(wavePhase * 2.2 + i * 0.5));
        else if (currentLEDState === 'MUTED') amp = 0.06;
        else amp = 0.1 + 0.08 * Math.sin(wavePhase * 0.6 + i * 0.3);
        const barH = Math.max(4, amp * (h - 10));
        waveCtx.fillStyle = currentLEDState === 'MUTED' ? '#a855f7' : currentLEDState === 'PROCESSING' ? '#f59e0b' : '#22d3ee';
        waveCtx.beginPath();
        waveCtx.roundRect(6 + i * barW, (h - barH) / 2, Math.max(3, barW - 3), barH, 3);
        waveCtx.fill();
      }
      requestAnimationFrame(drawWaveform);
    }
    requestAnimationFrame(drawWaveform);

    function switchTab(tabName) {
      document.querySelectorAll('.view-pane').forEach(el => el.classList.remove('active'));
      document.getElementById('tab-' + tabName)?.classList.add('active');
      document.querySelectorAll('.nav-pill-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === tabName));
    }

    function filterDevices(cat, btn) {
      document.querySelectorAll('.filter-pill').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      document.querySelectorAll('#tab-devices .echo-tile').forEach(tile => {
        tile.style.display = (cat === 'all' || tile.dataset.cat === cat) ? 'flex' : 'none';
      });
    }

    function openModal(id) { document.getElementById(id)?.classList.add('open'); }
    function closeModal(id) { document.getElementById(id)?.classList.remove('open'); }

    function updateClock() {
      const el = document.getElementById('header-clock');
      if (el) el.innerText = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    }
    setInterval(updateClock, 1000);
    updateClock();

    function formatMMSS(sec) {
      const s = Math.max(0, Math.floor(sec));
      return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
    }

    function setLEDState(state) {
      currentLEDState = state;
      ring.className = 'led-ring-outer state-' + state.toLowerCase();
      const label = document.getElementById('state-label');
      const desc = document.getElementById('state-desc');
      if (state === 'STANDBY') { label.innerText = 'READY'; label.style.color = '#22d3ee'; desc.innerText = 'Listening for "Hey Nova"'; unduckBrowserRadio(); }
      else if (state === 'LISTENING') { label.innerText = 'LISTENING'; label.style.color = '#22d3ee'; desc.innerText = 'Recording voice...'; duckBrowserRadio(); }
      else if (state === 'PROCESSING') { label.innerText = 'THINKING'; label.style.color = '#f59e0b'; desc.innerText = 'Routing request...'; duckBrowserRadio(); }
      else if (state === 'SPEAKING') { label.innerText = 'SPEAKING'; label.style.color = '#10b981'; desc.innerText = 'Speaking...'; duckBrowserRadio(); }
      else if (state === 'MUTED') { label.innerText = 'MUTED'; label.style.color = '#a855f7'; desc.innerText = 'Mic muted'; }
      else if (state === 'ERROR') { label.innerText = 'ERROR'; label.style.color = '#f43f5e'; desc.innerText = 'Pipeline fault'; unduckBrowserRadio(); }
    }

    function duckBrowserRadio() {
      const radio = document.getElementById('radio-audio-stream');
      const badge = document.getElementById('ducking-badge');
      if (radio && !radio.paused) { radio.volume = 0.15; if (badge) badge.style.display = 'inline-block'; }
    }
    function unduckBrowserRadio() {
      const radio = document.getElementById('radio-audio-stream');
      const badge = document.getElementById('ducking-badge');
      const slider = document.getElementById('vol-slider');
      if (radio && !radio.paused && slider) radio.volume = (slider.value / 100);
      if (badge) badge.style.display = 'none';
    }

    // ── Voice, AEC, VAD & SpeechRecognition ────────────────────────────────
    let speechRecognition = null, isRecordingMic = false, handsFreeMode = false, followUpActive = false, followUpTimer = null;
    let isNovaAudioActive = false, ttsCooldownActive = false, ttsCooldownTimer = null, recentNovaReplies = [];
    let speechDebounceTimer = null, lastSentTranscript = '', lastSentTime = 0, isRearming = false;
    let autoSendOnSilence = true, silenceDelayMs = 1200, silenceTimer = null, silenceProgressInterval = null, silenceStartTimestamp = 0, silencePendingText = '', isSilenceCountingDown = false;
    let vadAudioCtx = null, vadAnalyser = null, vadMicSource = null, vadStream = null, vadDataArray = null;

    const WAKE_WORD_REGEX = /^(?:hey\s+nova|nova|hello\s+nova|hai\s+nova)\b/i;
    const PURE_WAKE_REGEX = /^(?:hey\s+nova|nova|hello\s+nova|hai\s+nova)$/i;
    const DIRECT_CONTROL_REGEX = /^(?:pause|resume|stop\s+music|stop|next\s+track|next\s+song|skip|volume\s+up|volume\s+down|mute|unmute|related)\b/i;

    function registerNovaReply(text) {
      if (!text) return;
      const clean = text.replace(/[•*\-_#]/g, ' ').replace(/\s+/g, ' ').trim();
      if (clean.length > 2) { recentNovaReplies.push(clean); if (recentNovaReplies.length > 8) recentNovaReplies.shift(); }
    }
    function isEchoOfNova(phrase) {
      if (!phrase) return false;
      const cp = phrase.toLowerCase().replace(/[^a-z0-9\s]/g, ' ').replace(/\s+/g, ' ').trim();
      if (cp.length < 3) return false;
      for (const r of recentNovaReplies) {
        const cr = (r || '').toLowerCase().replace(/[^a-z0-9\s]/g, ' ').replace(/\s+/g, ' ').trim();
        if (cr.length < 3) continue;
        if ((cr.includes(cp) && cp.length >= 5) || (cp.includes(cr) && cr.length >= 5)) return true;
      }
      return false;
    }
    function isNovaSpeaking() {
      const t = document.getElementById('tts-audio-player');
      return isNovaAudioActive || ttsCooldownActive || (t && !t.paused && !t.ended) || (('speechSynthesis' in window) && window.speechSynthesis.speaking) || currentLEDState === 'SPEAKING' || isChatProcessing;
    }
    function isMusicPlaying() {
      const r = document.getElementById('radio-audio-stream');
      return r && !r.paused && !r.ended && r.currentTime > 0;
    }
    function startNovaSpeakingState(replyText) {
      registerNovaReply(replyText); isNovaAudioActive = true; ttsCooldownActive = false;
      if (ttsCooldownTimer) clearTimeout(ttsCooldownTimer);
      if (speechDebounceTimer) clearTimeout(speechDebounceTimer);
      cancelSilenceAutoSend(); endFollowUpWindow(); setLEDState('SPEAKING');
    }
    function stopNovaSpeakingState() {
      isNovaAudioActive = false; ttsCooldownActive = true; setLEDState('SPEAKING');
      if (ttsCooldownTimer) clearTimeout(ttsCooldownTimer);
      ttsCooldownTimer = setTimeout(() => { ttsCooldownActive = false; rearm_voice_pipeline('tts_ended'); }, 750);
    }
    function rearm_voice_pipeline() {
      if (isRearming) return; isRearming = true; cancelSilenceAutoSend();
      if (vadAudioCtx && vadAudioCtx.state === 'suspended') vadAudioCtx.resume().catch(() => {});
      setTimeout(() => {
        if (!isMuted && handsFreeMode) startMicRecording();
        isRearming = false;
        setLEDState(isMuted ? 'MUTED' : followUpActive ? 'LISTENING' : 'STANDBY');
      }, 120);
    }

    function toggleAutoSendOnSilence() {
      autoSendOnSilence = !autoSendOnSilence;
      const btn = document.getElementById('autosend-toggle-btn');
      if (btn) { btn.innerText = autoSendOnSilence ? 'ON' : 'OFF'; btn.className = 'toggle-switch-btn ' + (autoSendOnSilence ? 'active' : 'inactive'); }
      if (!autoSendOnSilence) cancelSilenceAutoSend();
    }
    function cancelSilenceAutoSend() {
      if (silenceTimer) clearTimeout(silenceTimer);
      if (silenceProgressInterval) clearInterval(silenceProgressInterval);
      isSilenceCountingDown = false;
      const card = document.getElementById('silence-countdown-card');
      if (card) card.style.display = 'none';
    }
    function startSilenceCountdown(commandText) {
      if (!autoSendOnSilence || isNovaSpeaking() || isChatProcessing || !commandText || commandText.trim().length < 2 || PURE_WAKE_REGEX.test(commandText.trim())) { cancelSilenceAutoSend(); return; }
      silencePendingText = commandText.trim(); silenceStartTimestamp = Date.now(); isSilenceCountingDown = true;
      const card = document.getElementById('silence-countdown-card'), pbar = document.getElementById('silence-progress-bar'), txt = document.getElementById('silence-status-text');
      if (card) card.style.display = 'block';
      if (silenceTimer) clearTimeout(silenceTimer);
      if (silenceProgressInterval) clearInterval(silenceProgressInterval);
      silenceProgressInterval = setInterval(() => {
        if (!isSilenceCountingDown) { clearInterval(silenceProgressInterval); return; }
        const elapsed = Date.now() - silenceStartTimestamp;
        if (pbar) pbar.style.width = Math.min(100, (elapsed / silenceDelayMs) * 100) + '%';
        if (txt) txt.innerText = `Auto-sending in ${Math.max(0, (silenceDelayMs - elapsed) / 1000).toFixed(1)}s...`;
      }, 25);
      silenceTimer = setTimeout(() => triggerAutoSendFromSilence(), silenceDelayMs);
    }
    function triggerAutoSendFromSilence() {
      cancelSilenceAutoSend();
      const input = document.getElementById('chat-input');
      const text = (input && input.value.trim()) || silencePendingText;
      if (!text || text.length < 2) return;
      if (!handsFreeMode && isRecordingMic) stopMicRecording();
      endFollowUpWindow(); lastSentTranscript = text; lastSentTime = Date.now(); sendChat();
    }
    function initMicrophoneVAD() {
      if (vadAudioCtx || !navigator.mediaDevices?.getUserMedia) return;
      navigator.mediaDevices.getUserMedia({ audio: true }).then(stream => {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        vadAudioCtx = new AudioCtx(); vadAnalyser = vadAudioCtx.createAnalyser(); vadAnalyser.fftSize = 256;
        vadMicSource = vadAudioCtx.createMediaStreamSource(stream); vadMicSource.connect(vadAnalyser);
        vadDataArray = new Uint8Array(vadAnalyser.frequencyBinCount);
        const loop = () => {
          vadAnalyser.getByteFrequencyData(vadDataArray);
          let sum = 0; for (let i = 0; i < vadDataArray.length; i++) sum += vadDataArray[i];
          const avg = sum / vadDataArray.length;
          const badge = document.getElementById('silence-vad-badge');
          if (isRecordingMic && autoSendOnSilence && badge) {
            badge.innerText = avg > 14 ? 'Voice Active' : 'Silent';
            if (avg > 14 && isSilenceCountingDown) silenceStartTimestamp = Date.now();
          }
          requestAnimationFrame(loop);
        };
        loop();
      }).catch(() => {});
    }
    function initSpeechRecognition() {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) return null;
      const sr = new SR(); sr.continuous = true; sr.interimResults = true; sr.lang = 'en-US';
      sr.onstart = () => {
        isRecordingMic = true;
        document.getElementById('mic-btn')?.classList.add('recording');
        const lbl = document.getElementById('mic-btn-label'); if (lbl) lbl.innerText = 'Listening';
        setLEDState('LISTENING'); initMicrophoneVAD();
      };
      sr.onresult = (event) => {
        if (isNovaSpeaking()) return;
        let t = '';
        for (let i = event.resultIndex; i < event.results.length; ++i) t += event.results[i][0].transcript;
        t = t.trim();
        if (!t || isEchoOfNova(t)) return;
        let cmdText = WAKE_WORD_REGEX.test(t) ? t.replace(/^(?:hey\s+nova|nova|hello\s+nova|hai\s+nova)[,\s]*/i, '').trim() : t;
        document.getElementById('chat-input').value = cmdText || t;
        if (PURE_WAKE_REGEX.test(t)) { cancelSilenceAutoSend(); setLEDState('LISTENING'); startFollowUpWindow(); return; }
        if (autoSendOnSilence && (cmdText.length >= 2 || t.length >= 2)) startSilenceCountdown(cmdText || t);
      };
      sr.onend = () => {
        isRecordingMic = false;
        if (handsFreeMode && !isMuted) setTimeout(() => { try { sr.start(); } catch (e) {} }, 350);
        else stopMicRecording();
      };
      return sr;
    }
    function toggleHandsFree() {
      handsFreeMode = !handsFreeMode;
      const btn = document.getElementById('handsfree-toggle-btn');
      if (btn) { btn.innerText = handsFreeMode ? 'ON' : 'OFF'; btn.className = 'toggle-switch-btn ' + (handsFreeMode ? 'active' : 'inactive'); }
      if (handsFreeMode) startMicRecording(); else { stopMicRecording(); endFollowUpWindow(); }
    }
    function startFollowUpWindow() {
      if (!handsFreeMode) return; followUpActive = true;
      const ind = document.getElementById('followup-indicator'); if (ind) ind.style.display = 'inline';
      if (followUpTimer) clearTimeout(followUpTimer);
      followUpTimer = setTimeout(endFollowUpWindow, 6000);
    }
    function endFollowUpWindow() {
      followUpActive = false;
      const ind = document.getElementById('followup-indicator'); if (ind) ind.style.display = 'none';
      if (handsFreeMode) setLEDState('STANDBY');
    }
    function toggleMicRecording() { if (!isMuted) { if (isRecordingMic) stopMicRecording(); else startMicRecording(); } }
    function startMicRecording() {
      if (!speechRecognition) speechRecognition = initSpeechRecognition();
      if (speechRecognition) { try { speechRecognition.start(); } catch (e) {} }
    }
    function stopMicRecording() {
      isRecordingMic = false; cancelSilenceAutoSend();
      document.getElementById('mic-btn')?.classList.remove('recording');
      const lbl = document.getElementById('mic-btn-label'); if (lbl) lbl.innerText = 'Speak';
      try { speechRecognition?.stop(); } catch (e) {}
    }
    function triggerWakeWord() { if (!isMuted) { setLEDState('LISTENING'); startMicRecording(); } }
    function toggleMute() {
      isMuted = !isMuted;
      const lbl = document.getElementById('mute-label');
      if (lbl) lbl.innerText = isMuted ? 'Unmute Cube' : 'Mute Cube';
      const topMic = document.getElementById('top-mic-pill');
      if (topMic) {
        topMic.innerText = isMuted ? '🔇 Muted' : '🎙️ Mic ON';
        topMic.style.color = isMuted ? '#fda4af' : '';
      }
      if (isMuted) stopMicRecording();
      setLEDState(isMuted ? 'MUTED' : 'STANDBY');
    }

    // ── Chat, TTS & Auto-Play ──────────────────────────────────────────────
    async function sendPrompt(text) { document.getElementById('chat-input').value = text; await sendChat(true); }
    function showAutoPlayBanner(text) {
      const b = document.getElementById('autoplay-banner'), t = document.getElementById('autoplay-banner-text');
      if (b && t) { t.innerText = text; b.style.display = 'flex'; setTimeout(() => { b.style.display = 'none'; }, 6000); }
    }

    async function sendChat(force = false) {
      cancelSilenceAutoSend();
      if (isChatProcessing && (Date.now() - lastChatStartTime > 5000 || force)) isChatProcessing = false;
      if (isChatProcessing) return;
      const input = document.getElementById('chat-input');
      const text = input.value.trim();
      if (!text || isMuted) return;

      isChatProcessing = true; lastChatStartTime = Date.now(); input.value = '';
      appendMessage('user', text);
      setLEDState('PROCESSING');
      const radio = document.getElementById('radio-audio-stream');
      if (!/^(?:resume|continue|play|next|skip)\b/i.test(text) && radio && !radio.paused) radio.pause();

      const start = Date.now();
      try {
        const res = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message: text }) });
        const data = await res.json();
        const latency = Date.now() - start;

        document.getElementById('diag-latency').innerText = latency + ' ms';
        if (data.turn_count !== undefined) document.getElementById('diag-turns').innerText = data.turn_count;
        if (data.ai_provider) document.getElementById('diag-provider').innerText = data.ai_provider;
        if (data.model) document.getElementById('diag-model').innerText = data.model;
        document.getElementById('assistant-headline').innerText = data.reply || 'Done.';
        appendMessage('nova', data.reply, data.audio_url, latency);
        if (Array.isArray(data.cards) && data.cards.length) renderAssistantCards(data.cards);
        if (data.routing_reason) {
          const rb = document.getElementById('media-routing-badge');
          if (rb) rb.innerText = data.routing_reason;
        }

        if (data.stream_url) {
          radio.pause(); radio.currentTime = 0; radio.src = data.stream_url; radio.load(); radio.play().catch(() => {});
          showAutoPlayBanner(data.title || data.media_state?.title || 'Playing media');
          switchTab('media');
        }
        if (data.media_state) syncMediaUI(data.media_state);
        if ((data.video_mode && data.video_id) || data.show_video) {
          const vid = data.video_id || currentVideoId || 'jfKfPfyJRdk';
          const wUrl = data.watch_url || ('https://www.youtube.com/watch?v=' + vid);
          const vFrame = document.getElementById('video-tab-frame');
          const vWrap = document.getElementById('video-tab-player');
          const vTitle = document.getElementById('video-tab-title');
          const vWatch = document.getElementById('video-tab-watch');
          if (vFrame) vFrame.src = `https://www.youtube.com/embed/${vid}?enablejsapi=1&autoplay=1&playsinline=1&rel=0`;
          if (vTitle) vTitle.innerText = '🎬 ' + (data.title || 'YouTube Video');
          if (vWatch) vWatch.href = wUrl;
          if (vWrap) vWrap.style.display = 'block';
          toggleVideoMode(true, vid, wUrl);
          switchTab('video');
          showAutoPlayBanner(data.title || 'Video Player Expanded');
        } else if (data.auto_played) {
          switchTab('media');
        }
        if (data.media_state?.title && data.media_state.title !== 'None') {
          loadRecommendations(data.media_state.title, data.channel || data.media_state.station || '');
        }
        if (data.show_lyrics) { switchTab('media'); toggleLyricsPanel(true); }
        if (data.audio_url && !(cubeData && cubeData.dnd)) {
          startNovaSpeakingState(data.reply);
          const audio = document.getElementById('tts-audio-player');
          audio.src = data.audio_url;
          audio.onended = () => stopNovaSpeakingState();
          audio.onerror = () => stopNovaSpeakingState();
          audio.play().catch(() => stopNovaSpeakingState());
        } else {
          setLEDState('STANDBY');
        }
      } catch (err) {
        setLEDState('ERROR');
        appendMessage('nova', 'Error: ' + err);
        setTimeout(() => setLEDState('STANDBY'), 1500);
      } finally {
        isChatProcessing = false;
      }
    }

    function appendMessage(role, text, audioUrl, latency) {
      const container = document.getElementById('chat-history');
      const div = document.createElement('div');
      div.className = 'message msg-' + (role === 'user' ? 'user' : 'nova');
      let html = String(text || '').replace(/\n/g, '<br>');
      if (role === 'nova' && (latency || audioUrl)) {
        html += `<div class="msg-meta">${latency ? `<span>${latency}ms</span>` : ''}${audioUrl ? `<button class="audio-btn" onclick="playTTS('${audioUrl}')">🔊 Play</button>` : ''}</div>`;
      }
      div.innerHTML = html;
      container.appendChild(div);
      container.scrollTop = container.scrollHeight;
    }

    function renderAssistantCards(cards) {
      const container = document.getElementById('chat-history');
      for (const c of cards) {
        const card = document.createElement('div');
        card.className = 'message msg-nova';
        card.style.width = '100%';
        if (c.type === 'ProductCard') {
          const safeTitle = String(c.title || 'Product').replace(/'/g, "\\'");
          card.innerHTML = `
            <div style="font-weight:700;">🛍️ ${c.title}</div>
            <div style="font-size:0.76rem; color:var(--cyan); margin:3px 0;">${c.price || ''} • ${c.source || 'Amazon'} • ★ ${c.rating || '4.7'}</div>
            <div style="display:flex; gap:6px; margin-top:6px; flex-wrap:wrap;">
              <button class="btn-pill ghost" style="padding:4px 9px; font-size:0.7rem;" onclick="shoppingCardAction('add_to_list','${safeTitle}')">Save to Shopping List</button>
              <button class="btn-pill" style="padding:4px 9px; font-size:0.7rem;" onclick="shoppingCardAction('stage_order','${safeTitle}')">Stage Order (Confirm Required)</button>
            </div>`;
        } else if (c.type === 'CameraSnapshotCard') {
          card.innerHTML = `
            <div style="font-weight:700;">📷 ${c.name}</div>
            <div style="font-size:0.74rem; color:var(--text-dim); margin:3px 0;">${c.status} • ${c.timestamp}</div>
            <button class="btn-pill ghost" style="padding:4px 9px; font-size:0.7rem; margin-top:4px;" onclick="switchTab('cube')">Open Live View</button>`;
        } else if (c.type === 'IoTActionCard') {
          card.innerHTML = `
            <div style="display:flex; justify-content:space-between; align-items:center;">
              <div><strong>💡 ${c.name}</strong><div style="font-size:0.72rem; color:var(--emerald);">${c.room} • ${c.state}</div></div>
              <button class="btn-pill" style="padding:4px 10px; font-size:0.7rem;" onclick="toggleDevice('${c.entity_id}')">Toggle</button>
            </div>`;
        } else if (c.type === 'SearchResultCard' && Array.isArray(c.results)) {
          card.innerHTML = c.results.map(r => `<div style="margin-bottom:4px;"><strong>🌐 ${r.title}</strong><div style="font-size:0.74rem; color:var(--text-dim);">${r.snippet || ''}</div></div>`).join('');
        } else if (c.type === 'TimerCard' && Array.isArray(c.timers)) {
          card.innerHTML = c.timers.map(t => `<div>⏱️ <strong>${t.label}</strong>: ${formatMMSS(t.remaining_sec)}</div>`).join('') || '<div>No active timers</div>';
        }
        container.appendChild(card);
      }
      container.scrollTop = container.scrollHeight;
    }

    async function shoppingCardAction(action, item) {
      const res = await fetch('/api/assistant/tools', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tool: 'shopping_action', arguments: { action, item_query: item, quantity: 1 } })
      });
      const data = await res.json();
      const msg = data.result?.draft?.confirmation_prompt || (action === 'add_to_list' ? `Saved "${item}" to Shopping List.` : 'Updated shopping list.');
      appendMessage('nova', '🛍️ ' + msg);
    }

    async function overrideMediaSource(pref) {
      const res = await fetch('/api/music', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'override_source', preferred_source: pref, query: currentTrackMeta.title })
      });
      const data = await res.json();
      if (data.routing_reason) {
        const rb = document.getElementById('media-routing-badge');
        if (rb) rb.innerText = data.routing_reason;
      }
      if (data.media_state) syncMediaUI(data.media_state);
      if (data.stream_url) { const r = document.getElementById('radio-audio-stream'); r.src = data.stream_url; r.play().catch(() => {}); }
    }

    async function sendBroadcastModal() {
      const msg = document.getElementById('broadcast-modal-input').value.trim();
      const target = document.getElementById('broadcast-modal-target').value;
      if (!msg) return;
      const res = await fetch('/api/broadcast', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message: msg, target }) });
      const data = await res.json();
      appendMessage('nova', `📢 Drop-In (${target}): "${msg}"`, data.audio_url);
      document.getElementById('broadcast-modal-input').value = '';
      closeModal('broadcast-modal');
    }

    function playTTS(url) {
      startNovaSpeakingState('Audio playback');
      const audio = document.getElementById('tts-audio-player');
      audio.src = url; audio.onended = () => stopNovaSpeakingState();
      audio.play().catch(() => stopNovaSpeakingState());
    }

    // ── Media, Recommender, Video & LRCLIB Lyrics ──────────────────────────
    let currentVideoId = null, isVideoModeActive = false, isLyricsOpen = false, parsedLrcLines = [];
    let currentTrackMeta = { id: 'trk_lofi_rain', title: 'Midnight Lofi Study', artist: 'ChilledCow', genre: 'Lofi', mood: 'lofi' };
    let trackStartTime = Date.now(), autoplayEnabled = true, autoTransitionTriggered = false;

    function toggleVideoMode(forceState = null, videoId = null, watchUrl = null) {
      const container = document.getElementById('yt-video-container'), frame = document.getElementById('yt-video-frame'), btn = document.getElementById('video-toggle-btn'), radio = document.getElementById('radio-audio-stream');
      if (videoId) currentVideoId = videoId;
      if (!currentVideoId && currentTrackMeta.video_id) currentVideoId = currentTrackMeta.video_id;
      if (!currentVideoId) currentVideoId = 'jfKfPfyJRdk';
      const finalWatch = watchUrl || ('https://www.youtube.com/watch?v=' + currentVideoId);
      const open = (forceState !== null) ? forceState : !isVideoModeActive;
      if (open) {
        isVideoModeActive = true;
        if (radio) radio.pause();
        document.getElementById('yt-watch-btn').href = finalWatch;
        document.getElementById('yt-watch-fallback-btn').href = finalWatch;
        const src = `https://www.youtube.com/embed/${currentVideoId}?enablejsapi=1&autoplay=1&playsinline=1&rel=0`;
        if (frame.src !== src) frame.src = src;
        container.style.display = 'block';
        if (btn) btn.innerText = '🎬 Minimize';
      } else {
        isVideoModeActive = false; container.style.display = 'none';
        if (btn) btn.innerText = '🎬 Watch Video';
      }
    }

    async function toggleLyricsPanel(forceState = null) {
      const p = document.getElementById('lyrics-panel');
      isLyricsOpen = (forceState !== null) ? forceState : !isLyricsOpen;
      p.style.display = isLyricsOpen ? 'block' : 'none';
      if (isLyricsOpen) await fetchPublicLyrics(currentTrackMeta.title, currentTrackMeta.artist);
    }

    function parseLRC(lrcText) {
      const lines = [], rx = /\[(\d{2}):(\d{2}(?:\.\d{1,3})?)\](.*)/;
      for (const raw of (lrcText || '').split('\n')) {
        const m = rx.exec(raw);
        if (m && m[3].trim()) lines.push({ time: parseInt(m[1], 10) * 60 + parseFloat(m[2]), text: m[3].trim() });
      }
      return lines;
    }

    async function fetchPublicLyrics(title, artist) {
      const box = document.getElementById('lyrics-content');
      box.innerHTML = 'Searching LRCLIB...'; parsedLrcLines = [];
      try {
        const ct = (title || '').replace(/\(.*?\)|\[.*?\]/g, '').trim();
        let data = null;
        if (ct && artist) { const r = await fetch(`https://lrclib.net/api/get?track_name=${encodeURIComponent(ct)}&artist_name=${encodeURIComponent(artist)}`); if (r.ok) data = await r.json(); }
        if (!data && ct) { const r2 = await fetch(`https://lrclib.net/api/search?track_name=${encodeURIComponent(ct)}`); if (r2.ok) { const a = await r2.json(); if (a.length) data = a[0]; } }
        if (!data || (!data.syncedLyrics && !data.plainLyrics)) { box.innerHTML = 'Lyrics not publicly available for this track.'; return; }
        if (data.syncedLyrics) {
          parsedLrcLines = parseLRC(data.syncedLyrics);
          box.innerHTML = parsedLrcLines.map((l, i) => `<div id="lrc-line-${i}">${l.text}</div>`).join('');
        } else box.innerHTML = String(data.plainLyrics).replace(/\n/g, '<br>');
      } catch (e) { box.innerHTML = 'Lyrics not publicly available for this track.'; }
    }

    async function interactTrack(action) {
      const res = await fetch('/api/media/interact', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ track_id: currentTrackMeta.id || currentTrackMeta.title, title: currentTrackMeta.title, artist: currentTrackMeta.artist, genre: currentTrackMeta.genre, mood: currentTrackMeta.mood, source: currentTrackMeta.source || 'youtube', action })
      });
      const data = await res.json();
      if (action === 'like') {
        const btn = document.getElementById('btn-like-track');
        if (btn) {
          btn.innerText = data.liked ? '❤️ Liked' : '🤍 Like';
          btn.style.borderColor = data.liked ? '#f43f5e' : '';
          btn.style.color = data.liked ? '#fda4af' : '';
        }
      }
      if (data.recommendations) renderRecommendations(data.recommendations);
    }
    async function skipWithAffinity() {
      await interactTrack(((Date.now() - trackStartTime) / 1000) < 30 ? 'skip_early' : 'complete');
      await sendMediaAction('next');
    }
    function renderRecommendations(recs) {
      const el = document.getElementById('rec-queue-list');
      if (!el || !Array.isArray(recs)) return;
      el.innerHTML = recs.slice(0, 3).map(t => `
        <div class="list-row" style="margin-top:0; cursor:pointer;" onclick="playRecommendedTrack('${(t.title||'').replace(/'/g,"\\'")}','${(t.artist||'').replace(/'/g,"\\'")}','${t.id}','${t.video_id||''}','${(t.rec_reason||'').replace(/'/g,"\\'")}')">
          <div style="min-width:0;"><div style="font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">▶ ${t.title}</div><div style="font-size:0.68rem; color:var(--cyan);">${t.rec_reason || t.artist}</div></div>
        </div>
      `).join('');
    }
    async function loadRecommendations(seedTitle = '', seedArtist = '') {
      try {
        const qs = seedTitle ? `?title=${encodeURIComponent(seedTitle)}&artist=${encodeURIComponent(seedArtist)}` : '';
        const r = await fetch('/api/media/recommendations' + qs);
        const d = await r.json();
        if (d.recommendations) renderRecommendations(d.recommendations);
      } catch (e) {}
    }
    async function playRecommendedTrack(title, artist, id, videoId, reason) {
      currentTrackMeta = { id, title, artist, genre: 'Recommended', mood: 'chill', video_id: videoId };
      trackStartTime = Date.now();
      document.getElementById('rec-reason-badge').innerText = '✨ ' + (reason || 'Recommended');
      await playYouTubeTrack(`${title} ${artist}`, false);
    }
    async function searchAndWatchYouTube() {
      const q = document.getElementById('yt-search-input').value.trim();
      if (q) await playYouTubeTrack(q, true);
    }
    async function playYouTubeTrack(query, watchVideo = false) {
      const res = await fetch('/api/music', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'youtube', query }) });
      const data = await res.json();
      syncMediaUI(data.media_state);
      if (watchVideo && data.media_state?.video_id) { toggleVideoMode(true, data.media_state.video_id); switchTab('media'); }
      else if (data.stream_url) { const r = document.getElementById('radio-audio-stream'); r.src = data.stream_url; r.play().catch(() => {}); }
    }
    async function sendMediaAction(action) {
      const res = await fetch('/api/music', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action }) });
      const data = await res.json(); syncMediaUI(data.media_state);
      const r = document.getElementById('radio-audio-stream');
      if (data.stream_url) { r.src = data.stream_url; r.play().catch(() => {}); }
      else if (action === 'pause') r.pause();
      else if (action === 'resume' || action === 'play') r.play().catch(() => {});
      else if (action === 'stop') { r.pause(); r.src = ''; if (isVideoModeActive) toggleVideoMode(false); }
    }
    function togglePlayPause() { const r = document.getElementById('radio-audio-stream'); sendMediaAction(r.paused ? 'resume' : 'pause'); }
    async function changeVolume(val) {
      document.getElementById('vol-display').innerText = val + '%';
      document.getElementById('radio-audio-stream').volume = val / 100;
      await fetch('/api/music', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'volume', volume: parseInt(val, 10) }) });
    }
    async function toggleAutoplay() {
      autoplayEnabled = !autoplayEnabled;
      const b = document.getElementById('autoplay-toggle-btn');
      b.textContent = autoplayEnabled ? 'Auto: ON' : 'Auto: OFF';
      b.className = 'toggle-switch-btn ' + (autoplayEnabled ? 'active' : 'inactive');
      await fetch('/api/music', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'toggle_autoplay', enabled: autoplayEnabled }) });
    }
    const radioAudio = document.getElementById('radio-audio-stream');
    function seekMedia(pct) {
      if (radioAudio.duration && !isNaN(radioAudio.duration)) {
        radioAudio.currentTime = (pct / 100) * radioAudio.duration;
      }
    }
    radioAudio.ontimeupdate = () => {
      const cur = radioAudio.currentTime || 0;
      const dur = (radioAudio.duration && !isNaN(radioAudio.duration)) ? radioAudio.duration : 0;
      const el = document.getElementById('media-time-elapsed');
      const tot = document.getElementById('media-time-total');
      const scrub = document.getElementById('media-scrubber');
      if (el) el.innerText = formatMMSS(cur);
      if (tot) tot.innerText = formatMMSS(dur);
      if (scrub && dur > 0) scrub.value = Math.round((cur / dur) * 100);
      if (isLyricsOpen && parsedLrcLines.length) {
        let idx = -1;
        for (let i = 0; i < parsedLrcLines.length; i++) { if (parsedLrcLines[i].time <= cur) idx = i; else break; }
        for (let i = 0; i < parsedLrcLines.length; i++) {
          const lineEl = document.getElementById('lrc-line-' + i);
          if (lineEl) { lineEl.style.color = i === idx ? '#34d399' : 'var(--text-dim)'; lineEl.style.fontWeight = i === idx ? '700' : '400'; }
        }
      }
    };

    function syncMediaUI(st) {
      if (!st) return;
      if (st.title && st.title !== 'None') {
        document.getElementById('now-playing-title').innerText = st.title;
        document.getElementById('home-np-title').innerText = st.title;
        if (currentTrackMeta.title !== st.title) {
          currentTrackMeta = { id: st.video_id || st.title, title: st.title, artist: st.station || 'YouTube', genre: 'Music', mood: 'chill', video_id: st.video_id || '' };
          trackStartTime = Date.now();
        }
      }
      const likeBtn = document.getElementById('btn-like-track');
      if (likeBtn && st.liked !== undefined) {
        likeBtn.innerText = st.liked ? '❤️ Liked' : '🤍 Like';
        likeBtn.style.borderColor = st.liked ? '#f43f5e' : '';
        likeBtn.style.color = st.liked ? '#fda4af' : '';
      }
      document.getElementById('now-playing-sub').innerText = st.station || 'Spotify Connect / YouTube Music';
      document.getElementById('home-np-sub').innerText = st.station || 'Tap to open Media Player';
      document.getElementById('media-status-pill').innerText = (st.state || 'IDLE').toUpperCase();
      document.getElementById('play-pause-btn').innerText = st.state === 'play' ? '⏸' : '▶';
      const thumb = document.getElementById('now-playing-thumb'), icon = document.getElementById('now-playing-icon'), bg = document.getElementById('media-blur-bg');
      if (st.thumbnail) { thumb.src = st.thumbnail; thumb.style.display = 'block'; icon.style.display = 'none'; if (bg) bg.style.backgroundImage = `url('${st.thumbnail}')`; }
      else { thumb.style.display = 'none'; icon.style.display = 'block'; }
    }

    // ── Smart Home, Timers, Routines & Sources ─────────────────────────────
    function syncCubeUI(cube) {
      if (!cube) return; cubeData = cube;
      const dndEl = document.getElementById('header-dnd-pill');
      if (dndEl) dndEl.innerText = cube.dnd ? 'DND: ON' : 'DND: OFF';
      const topDnd = document.getElementById('top-dnd-pill');
      if (topDnd) {
        topDnd.innerText = cube.dnd ? '🌙 DND: ON' : '🌙 DND: OFF';
        topDnd.style.color = cube.dnd ? '#d8b4fe' : '';
      }
      const pills = document.getElementById('header-source-pills');
      if (pills && cube.sources) {
        pills.innerHTML = cube.sources.map(s => `<button class="btn-pill ghost" onclick="toggleSource('${s.id}')">${s.connected ? '🟢' : '⚪'} ${s.name}</button>`).join('') + `<button class="btn-pill" onclick="openModal('add-source-modal')">+ Add Source</button>`;
      }
      const d = cube.devices || {};
      if (d.living_lights) {
        const on = d.living_lights.on, b = d.living_lights.brightness;
        document.getElementById('tile-living-lights')?.classList.toggle('active-blue', on);
        document.getElementById('dev-tile-lights')?.classList.toggle('active-blue', on);
        document.getElementById('sub-living-lights').innerText = on ? `On • ${b}%` : 'Off';
        document.getElementById('dev-sub-lights').innerText = on ? `On • ${b}%` : 'Off';
        document.getElementById('dev-slider-lights').value = b;
      }
      if (d.master_fan) {
        const on = d.master_fan.on, sp = d.master_fan.speed;
        document.getElementById('tile-master-fan')?.classList.toggle('active-blue', on);
        document.getElementById('dev-tile-fan')?.classList.toggle('active-blue', on);
        document.getElementById('sub-master-fan').innerText = on ? `On • Speed ${sp}` : 'Off';
        document.getElementById('dev-sub-fan').innerText = on ? `On • Speed ${sp}` : 'Off';
      }
      if (d.climate_ac) {
        const on = d.climate_ac.on, t = d.climate_ac.temp;
        document.getElementById('tile-climate-ac')?.classList.toggle('active-teal', on);
        document.getElementById('dev-tile-ac')?.classList.toggle('active-teal', on);
        document.getElementById('sub-climate-ac').innerText = on ? `Cool to ${t}°C` : 'Off';
        document.getElementById('dev-sub-ac').innerText = on ? `${t}°C • Cool` : 'Off';
      }
      if (d.smart_plug) {
        const on = d.smart_plug.on;
        document.getElementById('dev-tile-plug')?.classList.toggle('active-blue', on);
        document.getElementById('sub-smart-plug').innerText = on ? 'On' : 'Off';
      }
      const tTxt = document.getElementById('header-timer-text');
      if (tTxt && cube.timers?.length) {
        const t = cube.timers[0];
        tTxt.innerText = t.remaining_sec <= 0 ? `${t.label} Done!` : `${formatMMSS(t.remaining_sec)} ${t.label}`;
      }
      const rWrap = document.getElementById('routines-list');
      if (rWrap && cube.routines) {
        rWrap.innerHTML = Object.values(cube.routines).map(r => `<div class="list-row" style="cursor:pointer;" onclick="runRoutine('${r.id}')"><span>${r.icon} ${r.name}</span><span style="color:var(--cyan);">${r.active ? 'ACTIVE' : 'RUN'}</span></div>`).join('');
      }
      const mT = document.getElementById('modal-timers-list');
      if (mT) mT.innerHTML = (cube.timers || []).map(t => `<div class="list-row"><span>⏱️ ${t.label} (${formatMMSS(t.remaining_sec)})</span><button class="btn-pill ghost" style="padding:2px 8px;" onclick="timerAction('delete_timer','${t.id}')">✕</button></div>`).join('');
    }

    async function toggleDevice(device) {
      const b = document.getElementById('iot-confirm-badge');
      if (b) b.innerText = '⏳ Pending confirmation...';
      const res = await fetch('/api/devices', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ device, action: 'toggle' }) });
      const data = await res.json();
      if (data.cube) syncCubeUI(data.cube);
      if (b) b.innerText = `● Confirmed (${data.iot_mode || 'Synced'})`;
    }
    async function setLightsBrightness(val) {
      const res = await fetch('/api/devices', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ device: 'living_lights', action: 'set', value: parseInt(val, 10) }) });
      const data = await res.json(); if (data.cube) syncCubeUI(data.cube);
    }
    async function stepFan(delta) {
      const next = Math.max(0, Math.min(5, (cubeData?.devices?.master_fan?.speed ?? 3) + delta));
      const res = await fetch('/api/devices', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ device: 'master_fan', action: 'speed', value: next }) });
      const data = await res.json(); if (data.cube) syncCubeUI(data.cube);
    }
    async function stepAC(delta) {
      const next = Math.max(16, Math.min(30, (cubeData?.devices?.climate_ac?.temp ?? 22) + delta));
      const res = await fetch('/api/devices', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ device: 'climate_ac', action: 'temp', value: next }) });
      const data = await res.json(); if (data.cube) syncCubeUI(data.cube);
    }
    async function toggleDND() {
      const res = await fetch('/api/devices', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ device: 'dnd', enabled: !(cubeData?.dnd) }) });
      const data = await res.json(); if (data.cube) syncCubeUI(data.cube);
    }
    async function toggleSource(id) {
      const res = await fetch('/api/sources', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'toggle', id }) });
      const data = await res.json(); if (data.cube) syncCubeUI(data.cube);
    }
    async function submitNewSource() {
      const name = document.getElementById('new-source-name').value.trim(); if (!name) return;
      const res = await fetch('/api/sources', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'add', name, type: document.getElementById('new-source-type').value, account: document.getElementById('new-source-account').value.trim() }) });
      const data = await res.json(); if (data.cube) syncCubeUI(data.cube);
      closeModal('add-source-modal');
    }
    async function runRoutine(id) {
      const res = await fetch('/api/routines', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) });
      const data = await res.json(); if (data.cube) syncCubeUI(data.cube);
      if (data.message) appendMessage('nova', '✨ ' + data.message);
    }
    async function timerAction(action, id) {
      const res = await fetch('/api/timers', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, id }) });
      const data = await res.json(); if (data.cube) syncCubeUI(data.cube);
    }
    async function addTimer() {
      const label = document.getElementById('new-timer-label').value.trim() || 'Timer';
      const mins = parseInt(document.getElementById('new-timer-min').value, 10) || 5;
      const res = await fetch('/api/timers', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'add_timer', label, seconds: mins * 60 }) });
      const data = await res.json(); if (data.cube) syncCubeUI(data.cube);
    }
    async function sendTVAction(command, params = {}) {
      await fetch('/api/tv', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ command, params }) });
    }

    function renderCustomIoTDevices(devices) {
      const grid = document.getElementById('devices-full-grid');
      if (!grid || !Array.isArray(devices)) return;
      grid.querySelectorAll('.custom-iot-tile').forEach(el => el.remove());
      for (const d of devices) {
        const div = document.createElement('div');
        div.className = `echo-tile custom-iot-tile ${d.on ? 'active-blue' : ''}`;
        div.dataset.cat = d.type === 'light' ? 'lights' : (d.type === 'climate' || d.type === 'fan' ? 'climate' : 'plugs');
        div.onclick = () => toggleCustomDevice(d.id);
        div.innerHTML = `
          <div class="echo-tile-top"><span>${d.type === 'light' ? '💡' : d.type === 'fan' ? '🌀' : d.type === 'climate' ? '❄️' : '🔌'}</span><span style="font-size:0.7rem;" onclick="event.stopPropagation(); deleteCustomDevice('${d.id}')">✕</span></div>
          <div>
            <div class="echo-tile-title">${d.name}</div>
            <div class="echo-tile-state">${d.room} • ${d.on ? 'On' : 'Off'} (${d.protocol})</div>
          </div>`;
        grid.appendChild(div);
      }
    }

    async function testNewDevice() {
      const st = document.getElementById('dev-test-status');
      st.innerText = '⏳ Testing connection...';
      const res = await fetch('/api/iot/devices', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'test',
          protocol: document.getElementById('dev-new-proto').value,
          endpoint: document.getElementById('dev-new-endpoint').value.trim(),
          token: document.getElementById('dev-new-token').value.trim(),
        })
      });
      const data = await res.json();
      st.style.color = data.ok ? '#34d399' : '#fda4af';
      st.innerText = data.ok ? `✅ ${data.message}` : `❌ ${data.error}`;
    }

    async function discoverHADevices() {
      const st = document.getElementById('dev-test-status');
      st.innerText = '⏳ Discovering Home Assistant entities...';
      const res = await fetch('/api/iot/devices', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'discover_ha',
          endpoint: document.getElementById('dev-new-endpoint').value.trim(),
          token: document.getElementById('dev-new-token').value.trim(),
        })
      });
      const data = await res.json();
      st.style.color = data.ok ? '#34d399' : '#fda4af';
      st.innerText = data.ok ? `✅ Imported ${data.count} entities` : `❌ ${data.error}`;
      if (data.devices) renderCustomIoTDevices(data.devices);
    }

    async function saveNewDevice() {
      const res = await fetch('/api/iot/devices', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'add',
          name: document.getElementById('dev-new-name').value.trim(),
          room: document.getElementById('dev-new-room').value.trim(),
          type: document.getElementById('dev-new-type').value,
          protocol: document.getElementById('dev-new-proto').value,
          endpoint: document.getElementById('dev-new-endpoint').value.trim(),
          token: document.getElementById('dev-new-token').value.trim(),
        })
      });
      const data = await res.json();
      if (data.ok) { renderCustomIoTDevices(data.devices); closeModal('add-device-modal'); }
      else { document.getElementById('dev-test-status').innerText = '❌ ' + (data.error || 'Failed'); }
    }

    async function toggleCustomDevice(id) {
      const b = document.getElementById('iot-confirm-badge');
      if (b) { b.style.color = '#fbbf24'; b.innerText = '⏳ Pending device confirmation...'; }
      const res = await fetch('/api/iot/devices', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'control', id, command: 'toggle' })
      });
      const data = await res.json();
      if (data.status === 'CONFIRMED') {
        if (b) { b.style.color = 'var(--emerald)'; b.innerText = '● Confirmed'; }
        if (data.devices) renderCustomIoTDevices(data.devices);
      } else {
        if (b) { b.style.color = '#fda4af'; b.innerText = '❌ Unreachable (Reverted): ' + (data.error || 'Failed'); }
      }
    }

    async function deleteCustomDevice(id) {
      const res = await fetch('/api/iot/devices', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'delete', id }) });
      const data = await res.json();
      if (data.devices) renderCustomIoTDevices(data.devices);
    }

    async function refreshDashboard() {
      try {
        const res = await fetch('/api/dashboard');
        const data = await res.json();
        if (data.cube) syncCubeUI(data.cube);
        if (data.iot_devices) renderCustomIoTDevices(data.iot_devices);
        if (data.media) syncMediaUI(data.media);
        if (data.ai_provider) document.getElementById('diag-provider').innerText = data.ai_provider;
        if (data.model) document.getElementById('diag-model').innerText = data.model;
        if (data.turn_count !== undefined) document.getElementById('diag-turns').innerText = data.turn_count;
      } catch (e) {}
    }

    window.addEventListener('DOMContentLoaded', () => {
      refreshDashboard(); loadRecommendations();
      setInterval(refreshDashboard, 5000);
      setInterval(() => {
        if (cubeData?.timers?.length) {
          cubeData.timers.forEach(t => { if (!t.paused && t.remaining_sec > 0) t.remaining_sec -= 1; });
          const t0 = cubeData.timers[0];
          document.getElementById('header-timer-text').innerText = t0.remaining_sec <= 0 ? `${t0.label} Done!` : `${formatMMSS(t0.remaining_sec)} ${t0.label}`;
        }
      }, 1000);
    });
  </script>
</body>
</html>
"""


class NovaTestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_PAGE.encode("utf-8"))

        elif path == "/api/audio":
            params = urllib.parse.parse_qs(parsed.query)
            audio_id = params.get("id", [None])[0]
            audio_bytes = None
            if audio_id:
                # Fast event wait: return immediately when synthesis finishes without poll latency
                ev = _audio_events.get(audio_id)
                if ev and not ev.is_set():
                    ev.wait(timeout=6.0)
                elif audio_id not in audio_cache:
                    for _ in range(120):  # 120 x 0.05s = 6s max
                        if audio_id in audio_cache:
                            break
                        time.sleep(0.05)
                audio_bytes = audio_cache.get(audio_id)
            if audio_bytes:
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Content-Length", str(len(audio_bytes)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(audio_bytes)
                except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, OSError):
                    pass
            else:
                self.send_error(404, "Audio not found or TTS timed out")

        elif path == "/api/status":
            data = {
                "ai_provider": _active_ai_provider,
                "model": _active_ai_model,
                "turn_count": context.turn_count,
                "tools": list(tools_registry.list_tools().keys()) if tools_registry else [],
                "media": media_controller.get_status() if media_controller else {},
            }
            self._send_json(data)
        elif path == "/api/tv":
            tv_st = {}
            if tools_registry and "tv" in tools_registry.list_tools():
                tv_tool = tools_registry.get_tool("tv")
                if hasattr(tv_tool, "get_status"):
                    tv_st = tv_tool.get_status()
            from media.tv_content import get_popular_content, get_channels
            self._send_json({
                "state": tv_st,
                "channels": get_channels(),
                "popular": get_popular_content(8)
            })
        elif path == "/api/dashboard":
            tv_st = {}
            if tools_registry and "tv" in tools_registry.list_tools():
                tv_tool = tools_registry.get_tool("tv")
                if hasattr(tv_tool, "get_status"):
                    tv_st = tv_tool.get_status()
            st_media = media_controller.get_status() if media_controller else {}
            if st_media.get("title") and st_media.get("title") != "None":
                st_media["liked"] = recommender.is_liked(st_media.get("video_id", ""), st_media.get("title", ""))
            self._send_json({
                "cube": _get_cube_snapshot(),
                "iot_devices": iot_manager.list_devices(),
                "media": st_media,
                "tv": tv_st,
                "ai_provider": _active_ai_provider,
                "model": _active_ai_model,
                "turn_count": context.turn_count,
            })
        elif path == "/api/iot/devices":
            self._send_json({"devices": iot_manager.list_devices()})
        elif path == "/api/media/recommendations":
            params = urllib.parse.parse_qs(parsed.query)
            st = media_controller.get_status() if media_controller else {}
            seed_title = params.get("title", [None])[0] or (st.get("title") if st.get("title") != "None" else "")
            seed_artist = params.get("artist", [None])[0] or (st.get("station") or "")
            recs = recommender.get_similar_tracks(title=seed_title or "", artist=seed_artist or "", limit=6)
            self._send_json({"recommendations": recs, "seed_title": seed_title})
        elif path == "/api/media/search":
            params = urllib.parse.parse_qs(parsed.query)
            q = params.get("q", [""])[0]
            self._send_json({"results": recommender.search_catalog(q), "query": q})
        elif path == "/api/assistant/tools":
            self._send_json({"tools": OPENAI_TOOLS})
        else:
            self.send_error(404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8") if length > 0 else ""
        try:
            data = json.loads(body) if body else {}
        except json.JSONDecodeError:
            data = {}

        if path == "/api/chat":
            user_msg = data.get("message", "")
            if not user_msg:
                self._send_json({"reply": "No message received."})
                return

            start_t = time.time()
            # 1. Check fast-path media commands with accent-tolerant parser
            reply = None
            stream_url = None
            cmd = None
            low_msg = user_msg.strip().lower()
            show_video = any(p in low_msg for p in ("show video", "watch video", "open video"))
            show_lyrics = any(p in low_msg for p in ("show lyrics", "open lyrics", "what are the lyrics", "lyrics"))

            if show_video and not reply:
                reply = "Opening the video player for you."
            elif show_lyrics and not reply:
                reply = "Fetching lyrics for the current track."

            # Fast-path timer, shopping, and live web_search intents
            t_match = re.search(r"(?:set|start|create)\s+(?:a\s+)?(\d+)[\s-]*(second|sec|minute|min|hour|hr)s?\s+(?:(.+?)\s+)?timer(?:\s+for\s+(.+))?", low_msg)
            if t_match and not reply:
                num = int(t_match.group(1))
                unit = t_match.group(2)
                secs = num * 3600 if unit.startswith("h") else (num * 60 if unit.startswith("m") else num)
                lbl = (t_match.group(3) or t_match.group(4) or "Timer").strip().title()
                execute_tool_call("manage_timer", {"action": "create", "label": lbl, "duration_seconds": secs}, cube_state=cube_state, cube_lock=_cube_lock)
                reply = f"Started a {num}-{unit} {lbl} timer."
            elif any(k in low_msg for k in ("order ", "buy ", "add to shopping")) and not reply:
                shop = execute_tool_call("shopping_action", {"action": "search_products", "item_query": user_msg})
                items = shop.get("results") or []
                reply = f"Found {items[0]['title']} ({items[0]['price']}). Please confirm to save or stage the order." if items else "Found matching products. Confirmation required."
            elif any(k in low_msg for k in ("weather in", "search ", "what is the weather")) and not reply:
                ws = execute_tool_call("web_search", {"query": user_msg, "max_results": 3})
                res_list = ws.get("results") or []
                if res_list and res_list[0].get("snippet"):
                    reply = res_list[0]["snippet"][:260]
                elif res_list:
                    reply = f"Top result: {res_list[0].get('title', user_msg)}"

            if media_controller and not (show_video or show_lyrics):
                from voice.intent import parse_voice_command
                cmd = parse_voice_command(user_msg)

                # Amazon Alexa behavior:
                # If a question or tool command is asked (anything other than play/resume/skip),
                # PAUSE the background music immediately!
                is_media_continue_cmd = cmd and cmd.get("intent") in ("play", "play_video", "resume", "next", "prev", "play_generic")
                if not is_media_continue_cmd:
                    media_controller.pause()
                if cmd:
                    intent = cmd.get("intent")
                    if intent == "stop":
                        tv_tool = tools_registry.get_tool("tv") if tools_registry and "tv" in tools_registry.list_tools() else None
                        tv_st = tv_tool.get_status() if tv_tool and hasattr(tv_tool, "get_status") else {}
                        if tv_st.get("power") == "on" and tv_st.get("screen_mode") in ("video", "channel", "app"):
                            reply = tv_tool.execute("home")
                        else:
                            reply = media_controller.stop()
                    elif intent == "pause":
                        tv_tool = tools_registry.get_tool("tv") if tools_registry and "tv" in tools_registry.list_tools() else None
                        tv_st = tv_tool.get_status() if tv_tool and hasattr(tv_tool, "get_status") else {}
                        if tv_st.get("power") == "on" and tv_st.get("screen_mode") in ("video", "channel", "app"):
                            reply = tv_tool.execute("pause")
                        else:
                            reply = media_controller.pause()
                    elif intent == "resume":
                        tv_tool = tools_registry.get_tool("tv") if tools_registry and "tv" in tools_registry.list_tools() else None
                        tv_st = tv_tool.get_status() if tv_tool and hasattr(tv_tool, "get_status") else {}
                        if tv_st.get("power") == "on" and tv_st.get("is_paused"):
                            reply = tv_tool.execute("resume")
                        else:
                            reply = media_controller.resume()
                    elif intent == "next":
                        if media_controller.is_autoplay_enabled():
                            reply, stream_url = media_controller.play_next_autoplay()
                            if not reply or "No upcoming" in reply:
                                reply = media_controller.next_track()
                        else:
                            reply = media_controller.next_track()
                    elif intent == "prev":
                        reply = media_controller.previous_track()
                    elif intent == "autoplay_on":
                        reply = media_controller.enable_autoplay(True)
                    elif intent == "autoplay_off":
                        reply = media_controller.enable_autoplay(False)
                    elif intent == "volume_set":
                        vol_val = cmd.get("value", 50)
                        media_controller.set_volume(vol_val)
                        tv_tool = tools_registry.get_tool("tv") if tools_registry and "tv" in tools_registry.list_tools() else None
                        if tv_tool:
                            reply = tv_tool.execute("set_volume", {"value": vol_val})
                        else:
                            reply = f"Volume set to {vol_val}%."
                    elif intent == "volume_up":
                        media_controller.volume_up()
                        tv_tool = tools_registry.get_tool("tv") if tools_registry and "tv" in tools_registry.list_tools() else None
                        if tv_tool:
                            reply = tv_tool.execute("volume_up")
                        else:
                            reply = "Volume turned up."
                    elif intent == "volume_down":
                        media_controller.volume_down()
                        tv_tool = tools_registry.get_tool("tv") if tools_registry and "tv" in tools_registry.list_tools() else None
                        if tv_tool:
                            reply = tv_tool.execute("volume_down")
                        else:
                            reply = "Volume turned down."
                    elif intent in ("play", "play_video"):
                        raw_query = cmd.get("query", "")
                        wants_spotify = "spotify" in low_msg
                        clean_q = re.sub(r"\b(from|on|in)\s+(youtube|spotify)\b|\b(youtube|spotify)\b", "", raw_query, flags=re.IGNORECASE).strip(" ,.-")
                        clean_q = re.sub(r"\b(from|in|on)$", "", clean_q, flags=re.IGNORECASE).strip(" ,.-")
                        wants_yt_video = (
                            intent == "play_video"
                            or "youtube" in low_msg
                            or "episode" in low_msg
                            or "trailer" in low_msg
                            or "video" in low_msg
                            or "watch" in low_msg
                        )
                        is_sleep_or_dnd = bool(cube_state.get("dnd")) or any(w in low_msg for w in ("sleep", "rain", "ambient"))
                        if wants_spotify and not wants_yt_video:
                            # Intelligent Audio-First Routing via Spotify Connect / Recommender
                            if not clean_q or clean_q.lower() in ("song", "a song", "music", "something", "playlist"):
                                recs = recommender.rank_tracks(limit=1)
                                top_t = recs[0] if recs else {"title": "Anti-Hero", "artist": "Taylor Swift", "video_id": "b1kbLwvqugk"}
                                search_term = f"{top_t['title']} {top_t['artist']}"
                            else:
                                search_term = clean_q
                            reply, stream_url = media_controller.play_youtube(search_term)
                            st = media_controller.get_status()
                            reply = f"Playing {st.get('title', search_term)} via Spotify Connect."
                            yt_info = {"source": "spotify", "channel": "Spotify Connect", "title": st.get("title", search_term), "video_id": st.get("video_id", "")}
                        elif not wants_yt_video and any(w in clean_q.lower() for w in ["radio", "lofi", "jazz", "bbc", "npr", "chill", "classical", "pop"]):
                            reply = media_controller.play_radio(clean_q)
                            resolved = resolve_station(clean_q)
                            if resolved:
                                stream_url = resolved[2]
                        elif wants_yt_video and not is_sleep_or_dnd:
                            yt_info = resolve_youtube_video(clean_q or user_msg)
                            if yt_info and yt_info.get("video_id"):
                                show_video = True
                                reply = f"Playing {yt_info['title']} from {yt_info['channel']} on YouTube."
                            else:
                                reply, stream_url = media_controller.play_youtube(clean_q)
                        else:
                            reply, stream_url = media_controller.play_youtube(clean_q)
                            if not stream_url and not is_sleep_or_dnd:
                                yt_info = resolve_youtube_video(clean_q or user_msg)
                                if yt_info and yt_info.get("video_id"):
                                    show_video = True
                                    reply = f"Playing {yt_info['title']} on YouTube."
                    elif intent == "greeting":
                        reply = cmd.get("reply", "Hey there! I am listening, what can I do for you?")
                    elif intent == "play_generic":
                        st = media_controller.get_status()
                        if st.get("state") == "pause":
                            reply = media_controller.resume()
                        else:
                            reply, stream_url = media_controller.play_youtube("trending songs")
                    elif intent and intent.startswith("tool_"):
                        tool_name = intent.replace("tool_", "")
                        command = cmd.get("command", "")
                        params = cmd.get("params", {})
                        if tools_registry:
                            reply = tools_registry.execute(tool_name, command, params)
                        else:
                            reply = f"Simulated: Executed {tool_name} {command}."

            if not reply:
                global _active_ai_provider, _active_ai_model
                try:
                    ai = ai_engine or get_ai()
                    reply = ai.chat(user_msg, context)
                    if reply:
                        _active_ai_provider = settings.ai.provider
                        _active_ai_model = settings.ai.groq.model if settings.ai.provider == "groq" else settings.ai.local.model
                except Exception as exc:
                    # --- Fallback: try Gemini, then LocalAI when primary AI fails ---
                    log.warning("Primary AI failed (%s: %s) — attempting fallbacks.", type(exc).__name__, exc)
                    if settings.ai.gemini_api_key and settings.ai.provider != "gemini":
                        try:
                            from ai.gemini_ai import GeminiAI
                            gemini_ai = GeminiAI()
                            reply = gemini_ai.chat(user_msg, context)
                            if reply:
                                _active_ai_provider = "gemini (fallback)"
                                _active_ai_model = settings.ai.gemini.model
                                log.info("Gemini fallback succeeded (%d chars).", len(reply))
                        except Exception as gemini_exc:
                            log.warning("Gemini fallback failed: %s", gemini_exc)

                    if not reply:
                        try:
                            from ai.local_ai import LocalAI
                            fallback_ai = LocalAI()
                            context.add_user(user_msg)
                            loop_res = run_tool_calling_loop(
                                fallback_ai._client,
                                settings.ai.local.model,
                                context.get_messages(),
                                timeout=max(60, settings.reliability.api_timeout_sec),
                                cube_state=cube_state,
                                cube_lock=_cube_lock,
                                media_controller=media_controller,
                                recommender=recommender,
                                tools_registry=tools_registry,
                                yt_resolver=resolve_youtube_video,
                            )
                            reply = loop_res.get("reply", "")
                            if reply:
                                context.add_assistant(reply)
                                _active_ai_provider = "local (fallback)"
                                _active_ai_model = settings.ai.local.model
                                log.info("LocalAI tool-loop fallback succeeded (%d chars).", len(reply))
                            else:
                                context.rollback_last_user()
                        except Exception as fallback_exc:
                            log.error("LocalAI fallback also failed: %s", fallback_exc)
                            reply = "Sorry, both the primary AI and fallbacks are unavailable right now. Please check your settings."

            latency = int((time.time() - start_t) * 1000)

            # Fast in-memory TTS caching and non-blocking background synthesis
            audio_url = None
            if reply:
                clean_key = reply.strip().lower()
                if clean_key in _TTS_MEMO_CACHE:
                    audio_url = _TTS_MEMO_CACHE[clean_key]
                elif tts_engine:
                    aid = str(uuid.uuid4())
                    audio_url = f"/api/audio?id={aid}"
                    _TTS_MEMO_CACHE[clean_key] = audio_url
                    ev = threading.Event()
                    _audio_events[aid] = ev
                    # Synthesize immediately in background with event trigger
                    _cur_tts = tts_engine
                    def _bg_tts(text_val, audio_key, ready_ev=ev, engine=_cur_tts):
                        try:
                            if engine:
                                data_bytes = engine.synthesize(text_val)
                                if data_bytes:
                                    audio_cache[audio_key] = data_bytes
                                    log.debug("TTS ready: %d bytes for id=%s", len(data_bytes), audio_key)
                                else:
                                    log.warning("TTS returned empty bytes for id=%s", audio_key)
                        except Exception as e:
                            log.warning("Background TTS synthesis error: %s", e)
                        finally:
                            ready_ev.set()
                    threading.Thread(target=_bg_tts, args=(reply, aid), daemon=True).start()

            # Amazon Alexa behavior: Music remains paused after speech!
            # It will ONLY resume when the user explicitly commands "resume" or "play".

            media_st = media_controller.get_status() if media_controller else {}
            yt_meta = locals().get("yt_info") or {}
            resolved_vid = yt_meta.get("video_id") or media_st.get("video_id", "")
            if yt_meta.get("video_id"):
                media_st = {
                    **media_st,
                    "state": "play",
                    "title": yt_meta.get("title") or media_st.get("title"),
                    "station": yt_meta.get("channel") or "YouTube",
                    "video_id": resolved_vid,
                    "thumbnail": yt_meta.get("thumbnail") or media_st.get("thumbnail", ""),
                    "watch_url": yt_meta.get("watch_url"),
                    "embed_url": yt_meta.get("embed_url"),
                }
            is_video_mode = bool(cmd and cmd.get("intent") == "play_video") or show_video
            if cmd and cmd.get("intent") in ("play", "play_video") and media_st.get("title"):
                recommender.log_interaction(
                    track_id=resolved_vid or media_st.get("title"),
                    artist=media_st.get("station") or "YouTube",
                    genre="Voice Request",
                    mood="chill",
                    action="voice_request",
                    title=media_st.get("title"),
                )
            tv_st = {}
            if tools_registry and "tv" in tools_registry.list_tools():
                tv_tool = tools_registry.get_tool("tv")
                if hasattr(tv_tool, "get_status"):
                    tv_st = tv_tool.get_status()

            cards = []
            # Attach structured Echo Show inline cards when relevant
            if any(k in low_msg for k in ("buy", "order", "flower", "shop", "cart", "price")):
                prod_res = execute_tool_call("shopping_action", {"action": "search_products", "item_query": user_msg})
                for p in (prod_res.get("results") or [])[:1]:
                    cards.append({"type": "ProductCard", **p})
            if any(k in low_msg for k in ("camera", "front room", "door", "snapshot")):
                cards.append({
                    "type": "CameraSnapshotCard",
                    "name": "Living Room Front Camera",
                    "timestamp": time.strftime("%H:%M:%S"),
                    "status": "Motion Clear",
                })
            if cmd and cmd.get("intent", "").startswith("tool_"):
                t_name = cmd["intent"].replace("tool_", "")
                if t_name in ("lights", "fan", "plugs"):
                    cards.append({
                        "type": "IoTActionCard",
                        "entity_id": "living_lights" if t_name == "lights" else ("master_fan" if t_name == "fan" else "smart_plug"),
                        "name": f"Living {t_name.title()}",
                        "room": "Living Room",
                        "state": "Confirmed",
                    })
            if any(k in low_msg for k in ("timer", "pasta", "countdown")):
                cards.append({
                    "type": "TimerCard",
                    "timers": _get_cube_snapshot().get("timers", [])[:2],
                })
            if any(k in low_msg for k in ("search", "news", "headline", "weather")) and not cmd:
                ws = execute_tool_call("web_search", {"query": user_msg, "max_results": 2})
                if ws.get("results"):
                    cards.append({"type": "SearchResultCard", "results": ws["results"][:2]})

            routing_reason = (
                "Spotify • Audio Match"
                if yt_meta.get("source") == "spotify"
                else ("YouTube • Video/Stream" if (is_video_mode or resolved_vid) else "Audio Stream")
            )

            self._send_json({
                "reply": reply or "No response from AI.",
                "audio_url": audio_url,
                "stream_url": stream_url,
                "auto_played": bool(stream_url or is_video_mode),
                "source": yt_meta.get("source") or ("youtube" if resolved_vid else None),
                "routing_reason": routing_reason,
                "cards": cards,
                "title": media_st.get("title"),
                "channel": yt_meta.get("channel") or media_st.get("station"),
                "watch_url": yt_meta.get("watch_url") or (f"https://www.youtube.com/watch?v={resolved_vid}" if resolved_vid else None),
                "embed_url": yt_meta.get("embed_url") or (f"https://www.youtube.com/embed/{resolved_vid}?enablejsapi=1&autoplay=1&playsinline=1&rel=0" if resolved_vid else None),
                "playback_trigger": yt_meta.get("playback_trigger") or ("youtube_video" if is_video_mode else None),
                "show_video": show_video,
                "show_lyrics": show_lyrics,
                "latency_ms": latency,
                "turn_count": context.turn_count,
                "ai_provider": _active_ai_provider,
                "model": _active_ai_model,
                "media_state": media_st,
                "video_id": resolved_vid,
                "video_mode": is_video_mode,
                "tv_state": tv_st,
            })

        elif path == "/api/music":
            action = data.get("action", "")
            station = data.get("station", "")
            vol = data.get("volume")
            query = data.get("query", "")
            stream_url = None

            if media_controller:
                if action == "radio":
                    res = media_controller.play_radio(station)
                    resolved = resolve_station(station)
                    if resolved:
                        stream_url = resolved[2]
                elif action in ("youtube", "video"):
                    res, stream_url = media_controller.play_youtube(query)
                elif action == "override_source":
                    pref = str(data.get("preferred_source") or "auto")
                    pm = execute_tool_call(
                        "play_media",
                        {"query": query or (media_controller.get_status().get("title") or "Lofi beats"), "intent_type": "auto", "preferred_source": pref},
                        cube_state=cube_state,
                        media_controller=media_controller,
                        recommender=recommender,
                        yt_resolver=resolve_youtube_video,
                    )
                    res = pm.get("routing_reason", "Routed")
                    stream_url = pm.get("stream_url")
                    self._send_json({
                        "result": res,
                        "stream_url": stream_url,
                        "source": pm.get("source"),
                        "routing_reason": pm.get("routing_reason"),
                        "media_state": media_controller.get_status(),
                    })
                    return
                elif action == "autoplay_next":
                    res, stream_url = media_controller.play_next_autoplay()
                elif action == "toggle_autoplay":
                    enabled = data.get("enabled", True)
                    res = media_controller.enable_autoplay(enabled)
                elif action == "pause":
                    res = media_controller.pause()
                elif action == "resume" or action == "play":
                    res = media_controller.resume()
                elif action == "stop":
                    res = media_controller.stop()
                elif action == "next":
                    if media_controller.is_autoplay_enabled():
                        res, stream_url = media_controller.play_next_autoplay()
                        if not stream_url:
                            res = media_controller.next_track()
                    else:
                        res = media_controller.next_track()
                elif action == "prev":
                    res = media_controller.previous_track()
                elif action == "volume" and vol is not None:
                    res = media_controller.set_volume(int(vol))
                else:
                    res = "Unknown media action."

                self._send_json({
                    "result": res,
                    "stream_url": stream_url,
                    "media_state": media_controller.get_status(),
                })
            else:
                self._send_json({"result": "Media controller unavailable."})

        elif path == "/api/tool":
            tool_name = str(data.get("tool") or "")
            command = str(data.get("command") or "")
            params = data.get("params", {})
            if tools_registry and tool_name and command:
                res = tools_registry.execute(tool_name, command, params)
            else:
                res = "Tools not loaded or missing tool/command parameter"
            self._send_json({"result": res, "tool": tool_name, "command": command})

        elif path == "/api/assistant/tools":
            tool_name = str(data.get("tool") or "")
            args = data.get("arguments") or {}
            if tool_name:
                res = execute_tool_call(
                    tool_name,
                    args,
                    cube_state=cube_state,
                    cube_lock=_cube_lock,
                    media_controller=media_controller,
                    recommender=recommender,
                    tools_registry=tools_registry,
                    yt_resolver=resolve_youtube_video,
                )
                self._send_json({"ok": True, "tool": tool_name, "result": res, "cube": _get_cube_snapshot()})
            else:
                self._send_json({"ok": False, "error": "Missing tool name"})

        elif path == "/api/devices":
            device = data.get("device", "")
            action = data.get("action", "")
            value = data.get("value")
            if device == "dnd":
                with _cube_lock:
                    cube_state["dnd"] = bool(data.get("enabled", not cube_state["dnd"]))
                self._send_json({"cube": _get_cube_snapshot(), "result": "Updated", "confirmed": True, "status": "CONFIRMED", "iot_mode": "Local"})
                return
            act_norm = "set" if action in ("set", "speed", "temp") else ("toggle" if action == "toggle" else action)
            iot_res = control_iot_device(
                device,
                act_norm,
                value,
                cube_state=cube_state,
                cube_lock=_cube_lock,
                tools_registry=tools_registry,
            )
            self._send_json({
                "cube": _get_cube_snapshot(),
                "result": iot_res.get("status", "Updated"),
                "confirmed": iot_res.get("status") == "CONFIRMED",
                "status": iot_res.get("status", "ERROR"),
                "iot_mode": iot_res.get("bridge", "Local Simulation"),
                "error": iot_res.get("error"),
            })

        elif path == "/api/sources":
            action = data.get("action", "")
            src_id = data.get("id", "")
            with _cube_lock:
                if action == "toggle" and src_id:
                    for s in cube_state["sources"]:
                        if s["id"] == src_id:
                            s["connected"] = not s["connected"]
                            s["status"] = "Connected" if s["connected"] else "Disconnected"
                elif action == "add":
                    name = str(data.get("name", "")).strip()
                    src_type = str(data.get("type", "music")).strip() or "music"
                    account = str(data.get("account", "Local")).strip() or "Local"
                    if name:
                        new_id = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or f"src_{int(time.time())}"
                        cube_state["sources"].append({
                            "id": new_id,
                            "name": name,
                            "status": "Synced",
                            "connected": True,
                            "type": src_type,
                            "account": account,
                        })
                elif action == "remove" and src_id:
                    cube_state["sources"] = [s for s in cube_state["sources"] if s["id"] != src_id]
                elif action == "set_output":
                    target = str(data.get("target", "Cube Speaker"))
                    cube_state["output_target"] = target
            self._send_json({"cube": _get_cube_snapshot()})

        elif path == "/api/timers":
            action = data.get("action", "")
            with _cube_lock:
                _tick_timers_locked()
                if action == "add_timer":
                    label = str(data.get("label", "Timer")).strip() or "Timer"
                    seconds = max(10, int(data.get("seconds", 300)))
                    cube_state["timers"].append({
                        "id": f"t_{uuid.uuid4().hex[:6]}",
                        "label": label,
                        "total_sec": seconds,
                        "remaining_sec": seconds,
                        "paused": False,
                        "last_tick": time.time(),
                    })
                elif action == "toggle_timer":
                    tid = data.get("id")
                    for t in cube_state["timers"]:
                        if t["id"] == tid:
                            t["paused"] = not t["paused"]
                            t["last_tick"] = time.time()
                elif action == "delete_timer":
                    tid = data.get("id")
                    cube_state["timers"] = [t for t in cube_state["timers"] if t["id"] != tid]
                elif action == "add_alarm":
                    t_str = str(data.get("time", "08:00")).strip() or "08:00"
                    label = str(data.get("label", "Alarm")).strip() or "Alarm"
                    cube_state["alarms"].append({
                        "id": f"a_{uuid.uuid4().hex[:6]}",
                        "time": t_str,
                        "label": label,
                        "enabled": True,
                    })
                elif action == "toggle_alarm":
                    aid = data.get("id")
                    for a in cube_state["alarms"]:
                        if a["id"] == aid:
                            a["enabled"] = not a["enabled"]
                elif action == "delete_alarm":
                    aid = data.get("id")
                    cube_state["alarms"] = [a for a in cube_state["alarms"] if a["id"] != aid]
                elif action == "add_reminder":
                    label = str(data.get("label", "")).strip()
                    t_str = str(data.get("time", "")).strip() or "Today"
                    if label:
                        cube_state["reminders"].append({
                            "id": f"r_{uuid.uuid4().hex[:6]}",
                            "label": label,
                            "time": t_str,
                            "done": False,
                        })
                elif action == "toggle_reminder":
                    rid = data.get("id")
                    for r in cube_state["reminders"]:
                        if r["id"] == rid:
                            r["done"] = not r["done"]
                elif action == "delete_reminder":
                    rid = data.get("id")
                    cube_state["reminders"] = [r for r in cube_state["reminders"] if r["id"] != rid]
            self._send_json({"cube": _get_cube_snapshot()})

        elif path == "/api/routines":
            rid = str(data.get("id", "")).lower()
            actions_taken = []
            with _cube_lock:
                for key, r in cube_state["routines"].items():
                    r["active"] = (key == rid)
                devs = cube_state["devices"]
                if rid == "cinema":
                    devs["living_lights"].update({"on": True, "brightness": 20})
                    devs["master_fan"].update({"on": True, "speed": 1})
                    devs["climate_ac"].update({"on": True, "temp": 21})
                    actions_taken = ["Living Lights dimmed to 20%", "Master Fan set to Low", "Climate AC set to 21°C", "TV switched to HDMI 1"]
                elif rid == "morning":
                    devs["living_lights"].update({"on": True, "brightness": 90})
                    devs["climate_ac"].update({"on": True, "temp": 23})
                    cube_state["dnd"] = False
                    actions_taken = ["Living Lights set to 90%", "Climate AC set to 23°C", "DND disabled"]
                elif rid == "focus":
                    devs["living_lights"].update({"on": True, "brightness": 65})
                    cube_state["dnd"] = True
                    actions_taken = ["Do Not Disturb enabled", "Living Lights set to 65%", "Focus ambiance ready"]
                elif rid == "bedtime":
                    devs["living_lights"].update({"on": False, "brightness": 0})
                    devs["master_fan"].update({"on": True, "speed": 2})
                    devs["climate_ac"].update({"on": True, "temp": 21})
                    cube_state["dnd"] = True
                    actions_taken = ["Living Lights turned OFF", "Master Fan set to 2", "Climate AC set to 21°C", "DND enabled"]
            if rid == "cinema" and tools_registry and "tv" in tools_registry.list_tools():
                try:
                    tools_registry.execute("tv", "power_on", {})
                    tools_registry.execute("tv", "set_input", {"input": "HDMI 1"})
                except Exception:
                    pass
            if tools_registry and "lights" in tools_registry.list_tools():
                try:
                    cmd_name = "turn_on" if cube_state["devices"]["living_lights"]["on"] else "turn_off"
                    tools_registry.execute("lights", cmd_name, {"brightness": cube_state["devices"]["living_lights"]["brightness"]})
                except Exception:
                    pass
            self._send_json({
                "cube": _get_cube_snapshot(),
                "routine": rid,
                "actions": actions_taken,
                "message": f"Executed {rid.title()} routine: " + (", ".join(actions_taken) if actions_taken else "Done"),
            })

        elif path == "/api/broadcast":
            msg = str(data.get("message", "")).strip()
            target = str(data.get("target", "All Cubes")).strip() or "All Cubes"
            if not msg:
                self._send_json({"error": "Empty broadcast message"})
                return
            entry = {
                "id": f"b_{uuid.uuid4().hex[:6]}",
                "message": msg,
                "target": target,
                "timestamp": time.strftime("%H:%M"),
            }
            with _cube_lock:
                cube_state["broadcast_history"].insert(0, entry)
                cube_state["broadcast_history"] = cube_state["broadcast_history"][:10]
            audio_url = _synthesize_tts_async(f"Broadcast to {target}: {msg}")
            self._send_json({
                "status": "sent",
                "entry": entry,
                "audio_url": audio_url,
                "cube": _get_cube_snapshot(),
            })
        elif path == "/api/iot/devices":
            action = data.get("action", "")
            if action == "test":
                res = iot_manager.test_connection(data.get("endpoint", ""), data.get("protocol", "http"), data.get("token", ""))
                self._send_json(res)
            elif action == "add":
                res = iot_manager.add_device(data)
                self._send_json(res)
            elif action == "discover_ha":
                res = iot_manager.discover_home_assistant(data.get("endpoint", ""), data.get("token", ""))
                self._send_json(res)
            elif action == "delete":
                res = iot_manager.delete_device(data.get("id", ""))
                self._send_json(res)
            elif action == "control":
                res = iot_manager.control_device(data.get("id", ""), data.get("command", "toggle"))
                self._send_json(res)
            else:
                self._send_json({"ok": False, "error": "Unknown iot action"})

        elif path == "/api/media/interact":
            track_id = str(data.get("track_id") or data.get("title") or "current_track")
            title = str(data.get("title") or track_id)
            artist = str(data.get("artist") or "Nova Artist")
            genre = str(data.get("genre") or "Pop")
            mood = str(data.get("mood") or "chill")
            source = str(data.get("source") or "youtube")
            action = str(data.get("action") or "")
            res = recommender.log_interaction(track_id, artist, genre, mood, action, title=title, source=source)
            recs = recommender.get_similar_tracks(title=title, artist=artist, genre=genre, limit=6)
            self._send_json({**res, "recommendations": recs})
        elif path == "/api/tv":
            action = data.get("action", "")
            cmd_name = data.get("command", action)
            params = data.get("params", {})
            res = "TV tool not available."
            tv_st = {}
            if tools_registry and "tv" in tools_registry.list_tools():
                res = tools_registry.execute("tv", cmd_name, params)
                tv_tool = tools_registry.get_tool("tv")
                if hasattr(tv_tool, "get_status"):
                    tv_st = tv_tool.get_status()
            self._send_json({
                "result": res,
                "state": tv_st
            })

        elif path == "/api/clear":
            context.clear()
            self._send_json({"status": "cleared"})
        else:
            self.send_error(404)

    def _send_json(self, data: dict):
        body = json.dumps(data).encode("utf-8")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, OSError):
            pass

    def log_message(self, format, *args):
        # Silence default access logging to keep console clean
        pass


def run_server(port=8000):
    server = ThreadingHTTPServer(("127.0.0.1", port), NovaTestHandler)
    log.info("Nova Interactive Testing Console running at http://127.0.0.1:%d", port)
    print("=" * 65)
    print(f"  Nova Interactive Testing Console with MPD & Radio is ready!")
    print(f"  URL: http://127.0.0.1:{port}")
    print(f"  AI Provider : {settings.ai.provider} (Groq LPU)")
    print(f"  Media Engine: MPD + 7 Internet Radio Stations")
    print("=" * 65)
    server.serve_forever()


if __name__ == "__main__":
    run_server()
