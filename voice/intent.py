"""
voice/intent.py
===============
Accent-tolerant, conversational voice command matcher for Nova.
Handles varied regional accents, phrasing variations, polite prefixes,
and minor phonetic transcription discrepancies.
"""

import re
from typing import Dict, Optional, Tuple


# Regex patterns that capture intents across diverse accents and phrasings
_PREFIX_STRIP_RE = re.compile(
    r"^(?:hey\s+nova\s*[,:]?\s*|nova\s*[,:]?\s*|hey\s*[,:]?\s*|hai\s+nova\s*[,:]?\s*|hai\s*[,:]?\s*|hello\s+nova\s*[,:]?\s*|please\s+|can\s+you\s+(?:please\s+)?|could\s+you\s+(?:please\s+)?|would\s+you\s+(?:please\s+)?|just\s+|kindly\s+|nahin\s+|njan\s+|enikku\s+|i\s+want\s+(?:to\s+)?(?:hear|listen\s+to|play)?\s*|play\s+me\s+)+",
    re.IGNORECASE,
)

_SUFFIX_STRIP_RE = re.compile(
    r"(?:\s+please|\s+nova|\s+for\s+me|\s+now)+$",
    re.IGNORECASE,
)


def clean_voice_text(text: str) -> str:
    """Strip conversational filler, wake words, and punctuation."""
    if not text:
        return ""
    cleaned = text.lower().strip()
    # If the user ONLY said the wake word itself, preserve it for greeting detection
    raw_clean = re.sub(r"[^\w\s%]", " ", cleaned).strip()
    if raw_clean in ("hey nova", "nova", "hey", "hai nova", "hello nova", "hi nova"):
        return raw_clean

    cleaned = _PREFIX_STRIP_RE.sub("", cleaned).strip()
    cleaned = _SUFFIX_STRIP_RE.sub("", cleaned).strip()
    cleaned = re.sub(r"[^\w\s%]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def parse_voice_command(text: str) -> Optional[Dict]:
    """
    Parse natural spoken text into structured intent and parameters.
    Tolerant to Indian, British, American, and regional phonetic accents.

    Returns dict:
      {
        "intent": "play" | "pause" | "resume" | "stop" | "next" | "prev" |
                  "volume_set" | "volume_up" | "volume_down" |
                  "autoplay_on" | "autoplay_off",
        "query": str (optional song/station/search query),
        "value": int (optional volume number),
      }
    or None if no media fast-path matched (should fall back to AI LLM).
    """
    cleaned = clean_voice_text(text)
    if not cleaned:
        return None

    # 0. WAKE WORD GREETING / STANDALONE TRIGGER
    if re.search(r"^(?:hey\s+nova|nova|hey|hai\s+nova|hello\s+nova|hi\s+nova)$", cleaned):
        return {"intent": "greeting", "reply": "Hey! I'm listening, what can I do for you?"}

    # CONVERSATIONAL FOLLOW-UP PHRASES & RELATED TRACKS
    if re.search(r"^(?:another\s+one|play\s+another|play\s+one\s+more|one\s+more|next\s+please|related|play\s+related|related\s+song|related\s+songs|play\s+related\s+songs?|similar|similar\s+song|similar\s+songs?|play\s+similar(?:\s+songs?)?|more\s+like\s+this|play\s+more\s+like\s+this)$", cleaned):
        return {"intent": "next"}

    # 1. STOP / CANCEL (high priority)
    if re.search(r"^(?:stop|cancel|shut\s*up|hush|silence|be\s+quiet|kill\s+music|stop\s+music)$", cleaned):
        return {"intent": "stop"}

    # 2. PAUSE
    # Covers "pause", "paws", "pause music", "hold on", "wait"
    if re.search(r"^(?:pause|paws|pause\s+music|hold\s+on|wait|freeze)$", cleaned):
        return {"intent": "pause"}

    # 3. RESUME / CONTINUE
    if re.search(r"^(?:resume|continue|unpause|keep\s+playing|resume\s+music|resume\s+the\s+music|resume\s+song|resume\s+the\s+song|play\s+again|continue\s+playing|start\s+playing\s+again|start\s+music\s+again)$", cleaned):
        return {"intent": "resume"}

    # 4. NEXT / SKIP
    if re.search(r"^(?:next|skip|next\s+song|skip\s+song|next\s+track|skip\s+track|next\s+one|skip\s+this)$", cleaned):
        return {"intent": "next"}

    # 5. PREVIOUS / BACK
    if re.search(r"^(?:previous|prev|last\s+song|previous\s+song|previous\s+track|go\s+back|play\s+previous)$", cleaned):
        return {"intent": "prev"}

    # 6. AUTOPLAY CONTROLS
    if re.search(r"(?:turn\s+on\s+autoplay|enable\s+autoplay|start\s+autoplay|autoplay\s+on|continuous\s+play)", cleaned):
        return {"intent": "autoplay_on"}
    if re.search(r"(?:turn\s+off\s+autoplay|disable\s+autoplay|stop\s+autoplay|autoplay\s+off|no\s+autoplay)", cleaned):
        return {"intent": "autoplay_off"}

    # 7. VOLUME CONTROLS
    # Set to specific %
    vol_num_m = re.search(r"(?:volume|sound|loudness)\s*(?:to|at|level)?\s*(\d{1,3})%?", cleaned)
    if not vol_num_m:
        vol_num_m = re.search(r"^set\s+volume\s+(\d{1,3})%?$", cleaned)
    if vol_num_m:
        try:
            val = int(vol_num_m.group(1))
            if 0 <= val <= 100:
                return {"intent": "volume_set", "value": val}
        except ValueError:
            pass

    # Volume up / down relative
    if re.search(r"(?:volume\s+up|sound\s+up|louder|turn\s+it\s+up|increase\s+volume|make\s+it\s+louder)", cleaned):
        return {"intent": "volume_up"}
    if re.search(r"(?:volume\s+down|sound\s+down|quieter|turn\s+it\s+down|decrease\s+volume|softer)", cleaned):
        return {"intent": "volume_down"}

    # 8. PLAY SONG / RADIO / MUSIC / YOUTUBE
    # 8a. Standalone "play", "start music", etc.
    if cleaned in (
        "play", "plei", "start", "start music", "play music", "play a song", "play songs",
        "play something", "resume playing", "audio on", "music on"
    ):
        return {"intent": "play_generic", "query": ""}

    # 8b. Explicit YouTube music commands: "open youtube and play X", "search youtube for X", "play on youtube X"
    yt_match = re.search(
        r"^(?:open|launch|start|search)?\s*(?:on\s+)?(?:youtube|yt|youtube\s+music)\s*(?:for|and\s+play|to\s+play|play)\s*(.+)$",
        cleaned,
    )
    if yt_match:
        raw_yt = yt_match.group(1).strip()
        q_yt = re.sub(r"^(?:and\s+play|to\s+play|play|for)\s+", "", raw_yt, flags=re.IGNORECASE).strip()
        if q_yt in ("", "music", "songs", "some music", "something", "a song", "some song", "song", "a track", "audio"):
            return {"intent": "play", "query": "trending songs"}
        return {"intent": "play", "query": q_yt}

    # 8d. Video playback requests: "watch X on youtube", "play youtube video X", "play video of X", "show video X"
    video_m = re.search(
        r"^(?:play\s+youtube\s+video|watch\s+youtube\s+video|watch\s+video|play\s+video|show\s+video|open\s+video|watch|show)\s+(?:of\s+|on\s+youtube\s+|from\s+youtube\s+)?(.+)$",
        cleaned,
    )
    if video_m:
        raw_v = video_m.group(1).strip()
        v_q = re.sub(r"\s+(?:on|from)?\s*youtube$", "", raw_v, flags=re.IGNORECASE).strip()
        if v_q in ("", "video", "youtube", "music", "songs"):
            v_q = "trending songs"
        return {"intent": "play_video", "query": v_q}

    # 9. SMART HOME CONTROLS (Lights, Fan, TV, Plugs)
    # Lights
    if re.search(r"(?:turn\s+on|switch\s+on|power\s+on)?\s*(?:the\s+)?(?:living\s+room\s+|bedroom\s+)?lights\s+on$", cleaned) or \
       re.search(r"^(?:turn\s+on|switch\s+on)\s+(?:the\s+)?(?:living\s+room\s+|bedroom\s+)?lights?$", cleaned):
        return {"intent": "tool_lights", "command": "turn_on", "params": {"room": "living room lights"}}
    if re.search(r"(?:turn\s+off|switch\s+off|power\s+off)?\s*(?:the\s+)?(?:living\s+room\s+|bedroom\s+)?lights\s+off$", cleaned) or \
       re.search(r"^(?:turn\s+off|switch\s+off)\s+(?:the\s+)?(?:living\s+room\s+|bedroom\s+)?lights?$", cleaned):
        return {"intent": "tool_lights", "command": "turn_off", "params": {"room": "living room lights"}}

    # Fan
    if re.search(r"^(?:turn\s+on|switch\s+on|start)\s+(?:the\s+)?fan$", cleaned) or re.search(r"^fan\s+on$", cleaned):
        return {"intent": "tool_fan", "command": "turn_on", "params": {}}
    if re.search(r"^(?:turn\s+off|switch\s+off|stop)\s+(?:the\s+)?fan$", cleaned) or re.search(r"^fan\s+off$", cleaned):
        return {"intent": "tool_fan", "command": "turn_off", "params": {}}

    # ── TV & Fire TV Cube Set-Top Box Commands ───────────────────────────
    # Power
    if re.search(r"^(?:turn\s+on|switch\s+on|start)\s+(?:the\s+)?tv$", cleaned) or re.search(r"^tv\s+on$", cleaned):
        return {"intent": "tool_tv", "command": "turn_on", "params": {}}
    if re.search(r"^(?:turn\s+off|switch\s+off)\s+(?:the\s+)?tv$", cleaned) or re.search(r"^tv\s+off$", cleaned):
        return {"intent": "tool_tv", "command": "turn_off", "params": {}}

    # TV Volume / Mute
    if re.search(r"^(?:tv\s+volume\s+up|volume\s+up\s+on\s+tv)$", cleaned):
        return {"intent": "tool_tv", "command": "volume_up", "params": {}}
    if re.search(r"^(?:tv\s+volume\s+down|volume\s+down\s+on\s+tv)$", cleaned):
        return {"intent": "tool_tv", "command": "volume_down", "params": {}}
    if re.search(r"^(?:mute\s+(?:the\s+)?tv|tv\s+mute)$", cleaned):
        return {"intent": "tool_tv", "command": "mute", "params": {}}
    if re.search(r"^(?:unmute\s+(?:the\s+)?tv|tv\s+unmute)$", cleaned):
        return {"intent": "tool_tv", "command": "unmute", "params": {}}

    # TV Streaming App Launches ("open netflix", "launch prime video", "open youtube", "open disney plus")
    app_launch_m = re.search(
        r"^(?:open|launch|start|switch\s+to|put\s+on)\s+(netflix|prime\s+video|amazon\s+prime|disney\s*(?:plus|\+)?|hotstar|youtube|spotify|twitch|apple\s+tv|plex|cable\s+tv)(?:\s+(?:on|on\s+the)\s+tv)?$",
        cleaned,
    )
    if app_launch_m:
        app_name = app_launch_m.group(1).strip()
        return {"intent": "tool_tv", "command": "launch_app", "params": {"app": app_name}}

    # HDMI & Input Switching ("switch to hdmi 1", "change input to hdmi 2", "switch to game console")
    input_m = re.search(
        r"^(?:switch|change|set)\s+(?:the\s+)?(?:tv\s+)?input\s+to\s+(.+)$",
        cleaned,
    ) or re.search(r"^(?:switch|change)\s+to\s+(hdmi\s*\d+|cable|satellite|game\s*console|playstation|xbox)(?:\s+(?:on|on\s+the)\s+tv)?$", cleaned)
    if input_m:
        raw_inp = input_m.group(1).strip()
        return {"intent": "tool_tv", "command": "switch_input", "params": {"input": raw_inp}}

    # Channel Tuning & Guide ("tune to channel 5", "change channel to 3", "channel up", "channel down", "tune to espn")
    if re.search(r"^(?:channel\s+up|next\s+channel)(?:\s+(?:on|on\s+the)\s+tv)?$", cleaned):
        return {"intent": "tool_tv", "command": "channel_up", "params": {}}
    if re.search(r"^(?:channel\s+down|prev\s+channel|previous\s+channel)(?:\s+(?:on|on\s+the)\s+tv)?$", cleaned):
        return {"intent": "tool_tv", "command": "channel_down", "params": {}}

    channel_m = re.search(
        r"^(?:tune\s+to|change\s+to|switch\s+to|watch|put\s+on)\s+(?:channel\s+)?(\d+|bbc|cnn|espn|nat\s*geo|national\s+geographic|hbo|discovery|cartoon\s+network|mtv)(?:\s+(?:on|on\s+the)\s+tv)?$",
        cleaned,
    ) or re.search(r"^channel\s+(\d+)$", cleaned)
    if channel_m:
        ch_val = channel_m.group(1).strip()
        return {"intent": "tool_tv", "command": "set_channel", "params": {"channel": ch_val}}

    # Fire TV Remote Navigation ("go home", "tv home", "back", "tv select", "tv menu")
    if re.search(r"^(?:go\s+home(?:\s+on\s+tv)?|home|tv\s+home|fire\s+tv\s+home)$", cleaned):
        return {"intent": "tool_tv", "command": "navigate", "params": {"direction": "home"}}
    if re.search(r"^(?:tv\s+back|back(?:\s+on\s+tv)?|go\s+back)$", cleaned):
        return {"intent": "tool_tv", "command": "navigate", "params": {"direction": "back"}}
    if re.search(r"^(?:tv\s+select|select(?:\s+on\s+tv)?|tv\s+ok)$", cleaned):
        return {"intent": "tool_tv", "command": "navigate", "params": {"direction": "select"}}
    if re.search(r"^(?:tv\s+menu|menu(?:\s+on\s+tv)?)$", cleaned):
        return {"intent": "tool_tv", "command": "navigate", "params": {"direction": "menu"}}

    # Play active selection ("play it", "play this", "watch this", "watch it")
    if re.search(r"^(?:play\s+it|play\s+this|watch\s+this|watch\s+it)$", cleaned):
        return {"intent": "tool_tv", "command": "play_selected", "params": {}}

    # Universal Content Search ("search interstellar", "search for interstellar", "find breaking bad")
    tv_search_m = re.search(
        r"^(?:search|find|look\s+for)\s+(?:for\s+)?(.+?)(?:\s+(?:on|on\s+the)\s+tv)?$",
        cleaned,
    )
    if tv_search_m:
        q_tv = tv_search_m.group(1).strip()
        # If user explicitly specified youtube search (e.g. "search youtube for X"), let YouTube handler catch it
        if not re.search(r"\b(?:youtube|yt)\b", q_tv):
            return {"intent": "tool_tv", "command": "search_content", "params": {"query": q_tv}}

    # Plugs
    if re.search(r"^(?:turn\s+on|switch\s+on|start)\s+(?:the\s+)?(?:plug|coffee\s+maker|socket|charger)$", cleaned) or re.search(r"^plug\s+on$", cleaned):
        return {"intent": "tool_plugs", "command": "turn_on", "params": {"name": "the plug"}}
    if re.search(r"^(?:turn\s+off|switch\s+off|stop)\s+(?:the\s+)?(?:plug|coffee\s+maker|socket|charger)$", cleaned) or re.search(r"^plug\s+off$", cleaned):
        return {"intent": "tool_plugs", "command": "turn_off", "params": {"name": "the plug"}}

    # 8e. Explicit command: "play X", "put on X", "start X", "listen to X", "tune into X", "open X"
    play_match = re.search(
        r"^(?:play|plei|put\s+on|start|tune\s+into|listen\s+to|stream|open|launch)\s+(.+)$",
        cleaned,
    )
    if play_match:
        raw_query = play_match.group(1).strip()
        q = re.sub(r"\s+(?:on|from)?\s*youtube$", "", raw_query, flags=re.IGNORECASE).strip()
        if q in ("youtube", "youtube music", "yt"):
            return {"intent": "play", "query": "trending songs"}
        if q in ("music", "songs", "some music", "something", "a song", "some song", "song", "a track", "audio"):
            return {"intent": "play_generic", "query": ""}
        
        # Check if query matches a known movie/series for direct TV entertainment playback
        from media.tv_content import search_tv_content
        tv_matches = search_tv_content(q)
        if tv_matches and tv_matches[0]["title"].lower() in q.lower():
            best = tv_matches[0]
            return {"intent": "tool_tv", "command": "play_content", "params": {"title": best["title"], "platform": best["platform"]}}

        # If user asked for a language/genre without "songs" (e.g. "play malayalam", "play tamil", "play hindi")
        if q.lower() in ("malayalam", "tamil", "hindi", "punjabi", "telugu", "kannada", "bengali", "english", "devotional", "christian devotional", "hindu devotional", "islamic devotional", "romantic", "party", "sad"):
            q = f"{q} hit songs"
        return {"intent": "play", "query": q}

    # 8f. Implicit song/music request without saying "play"
    # Examples: "Christian devotional song", "Nahin Malayalam christian devotional song", "Malayalam songs", "Illuminati song", "trending tracks"
    music_keywords = ("song", "songs", "music", "track", "tracks", "devotional", "bhajan", "bhajans", "ghazal", "qawwali", "lofi", "melody", "melodies", "soundtrack")
    if any(k in cleaned for k in music_keywords) and not re.search(r"\b(?:what|who|where|when|why|how)\b", cleaned):
        q = re.sub(r"\s+(?:on|from)?\s*youtube$", "", cleaned, flags=re.IGNORECASE).strip()
        q = re.sub(r"^(?:nahin|njan|a|the|some)\s+", "", q, flags=re.IGNORECASE).strip()
        if q in ("music", "songs", "some music", "a song", "some song", "song", "audio"):
            return {"intent": "play_generic", "query": ""}
        return {"intent": "play", "query": q}

    # 10. SENSORS & UTILITIES (Temperature, Humidity, Time, Joke)
    if re.search(r"(?:what\s+is|what\s*s|check|how\s+hot\s+is\s+it|get)\s+(?:the\s+)?(?:room\s+|current\s+)?temperature", cleaned) or \
       re.search(r"^temperature$", cleaned):
        return {"intent": "tool_sensors", "command": "read", "params": {"entity_id": "sensor.temperature", "name": "Living room temperature"}}

    if re.search(r"(?:what\s+is|what\s*s|check|get)\s+(?:the\s+)?(?:current\s+)?humidity", cleaned) or \
       re.search(r"^humidity$", cleaned):
        return {"intent": "tool_sensors", "command": "read", "params": {"entity_id": "sensor.humidity", "name": "Living room humidity"}}

    if re.search(r"(?:what\s+is|what\s*s|tell\s+me)\s+(?:the\s+)?(?:current\s+)?time", cleaned) or \
       re.search(r"^what\s+time\s+is\s+it$", cleaned):
        return {"intent": "tool_custom", "command": "what_time", "params": {}}

    if re.search(r"(?:what\s+is|what\s*s|tell\s+me)\s+(?:the\s+)?(?:current\s+)?date", cleaned) or \
       re.search(r"^what\s+date\s+is\s+it|what\s+day\s+is\s+today$", cleaned):
        return {"intent": "tool_custom", "command": "what_date", "params": {}}

    if re.search(r"(?:tell\s+me|say|tell|make)\s+(?:me\s+)?(?:a\s+)?(?:quick\s+|funny\s+)?joke", cleaned) or \
       re.search(r"^tell\s+a\s+joke$", cleaned):
        return {"intent": "tool_custom", "command": "tell_joke", "params": {}}

    # 11. NEWS & DAILY BRIEFING (Powered by Gemini & Real-Time Feeds)
    if re.search(r"^(?:(?:give\s+me\s+|tell\s+me\s+)?(?:a\s+|the\s+|my\s+)?(?:daily|morning)\s+briefing|brief\s+me(?:\s+now)?|daily\s+update)$", cleaned):
        return {"intent": "tool_news", "command": "daily_briefing", "params": {}}

    if re.search(r"(?:tech|technology|ai|artificial\s+intelligence)\s+news", cleaned):
        return {"intent": "tool_news", "command": "tech_news", "params": {}}

    if re.search(r"(?:world|international|global)\s+news", cleaned):
        return {"intent": "tool_news", "command": "world_news", "params": {}}

    if re.search(r"(?:business|market|markets|finance|financial|stock)\s+news", cleaned):
        return {"intent": "tool_news", "command": "business_news", "params": {}}

    if re.search(r"(?:science|space|nasa)\s+news", cleaned):
        return {"intent": "tool_news", "command": "science_news", "params": {}}

    if re.search(r"(?:sports?|cricket|football)\s+news", cleaned):
        return {"intent": "tool_news", "command": "sports_news", "params": {}}

    topic_news_m = re.search(r"(?:news\s+(?:about|on|regarding)|what(?:\s*s|\s+is)\s+(?:the\s+)?latest\s+on)\s+(.+)", cleaned)
    if topic_news_m:
        topic = topic_news_m.group(1).strip()
        return {"intent": "tool_news", "command": "topic_news", "params": {"topic": topic}}

    if re.search(r"^(?:(?:what\s+is|what\s*s|tell\s+me|give\s+me|get)\s+(?:the\s+)?(?:latest\s+|current\s+|today\s*s?\s+)?(?:news|headlines|updates?)|news|headlines|news\s+update)$", cleaned):
        return {"intent": "tool_news", "command": "get_news", "params": {}}

    return None
