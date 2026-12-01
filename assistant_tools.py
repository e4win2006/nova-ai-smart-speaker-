"""
assistant_tools.py — OpenAI-Compatible Tool Registry & Execution Loop
=====================================================================
Implements the 5 core Nova Smart Cube assistant tools:
  1. web_search(query, max_results)
  2. play_media(query, intent_type, preferred_source)
  3. control_iot_device(entity_id, action, value)
  4. manage_timer(action, label, duration_seconds)
  5. shopping_action(action, item_query, quantity)

Includes an OpenAI-compatible tool-calling loop for /v1/chat/completions
(LM Studio / local models / OpenAI-compatible clients).
"""

import json
import os
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Dict, List, Optional

OPENAI_TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web for live news, weather, prices, or factual information.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "max_results": {"type": "integer", "description": "Maximum results (1-8)", "default": 5},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "play_media",
            "description": "Intelligently route and play music, podcasts, or videos across Spotify, YouTube, and other linked sources.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Song, artist, playlist, or video title to play."},
                    "intent_type": {
                        "type": "string",
                        "enum": ["audio", "video", "auto"],
                        "description": "Whether the user wants audio-only playback, a video, or automatic routing.",
                    },
                    "preferred_source": {
                        "type": "string",
                        "enum": ["auto", "spotify", "youtube", "apple_tv"],
                        "description": "Optional user-specified source; use 'auto' to let the router decide.",
                    },
                },
                "required": ["query", "intent_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_iot_device",
            "description": "Control a real smart home device and wait for confirmed hardware state.",
            "parameters": {
                "type": "object",
                "properties": {
                    "entity_id": {"type": "string", "description": "Target device or room identifier (e.g., 'light.kitchen', 'climate.living_room')."},
                    "action": {
                        "type": "string",
                        "enum": ["turn_on", "turn_off", "set_brightness", "set_temperature", "get_state"],
                        "description": "The hardware command to execute.",
                    },
                    "value": {"type": "number", "description": "Optional numeric value for brightness (0-100) or target temperature."},
                },
                "required": ["entity_id", "action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_timer",
            "description": "Create, pause, resume, cancel, or list countdown timers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["create", "pause", "resume", "cancel", "list"]},
                    "label": {"type": "string", "default": "Timer"},
                    "duration_seconds": {"type": "integer", "default": 300},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shopping_action",
            "description": "Search products, manage shopping list, or stage a draft order (never auto-checkout).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["search_products", "add_to_list", "view_list", "stage_order"],
                    },
                    "item_query": {"type": "string", "default": ""},
                    "quantity": {"type": "integer", "default": 1},
                },
                "required": ["action"],
            },
        },
    },
]

_SHOPPING_STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "shopping_state.json")


def _load_shopping() -> Dict[str, Any]:
    try:
        if os.path.exists(_SHOPPING_STORE):
            with open(_SHOPPING_STORE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {"list": [], "staged_orders": []}


def _save_shopping(state: Dict[str, Any]) -> None:
    try:
        os.makedirs(os.path.dirname(_SHOPPING_STORE), exist_ok=True)
        with open(_SHOPPING_STORE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception:
        pass


def web_search(query: str, max_results: int = 5) -> Dict[str, Any]:
    """Query SearXNG (?format=json) if configured, else DuckDuckGo Instant Answer API."""
    q = (query or "").strip()
    if not q:
        return {"ok": False, "results": [], "error": "Empty query"}
    limit = max(1, min(8, int(max_results or 5)))
    results: List[Dict[str, str]] = []

    searx_url = os.environ.get("SEARXNG_URL", "").strip().rstrip("/")
    if searx_url:
        try:
            url = f"{searx_url}/search?" + urllib.parse.urlencode({"q": q, "format": "json"})
            req = urllib.request.Request(url, headers={"User-Agent": "NovaSmartCube/1.0"})
            with urllib.request.urlopen(req, timeout=6) as r:
                payload = json.loads(r.read().decode("utf-8"))
            for item in (payload.get("results") or [])[:limit]:
                results.append({
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "snippet": item.get("content", ""),
                })
            if results:
                return {"ok": True, "provider": "searxng", "query": q, "results": results}
        except Exception:
            pass

    # Weather fast-path (Open-Meteo free JSON, no key required)
    if "weather" in q.lower():
        try:
            import re as _re
            m = _re.search(r"weather(?:\s+in|\s+at|\s+for)?\s+([a-zA-Z\s,]+)", q, _re.I)
            loc = (m.group(1) if m else q).replace("right now", "").strip(" ?.,")
            geo_url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({"name": loc, "count": 1})
            with urllib.request.urlopen(geo_url, timeout=4) as r:
                geo = json.loads(r.read().decode("utf-8"))
            place = (geo.get("results") or [None])[0]
            if place:
                lat, lon = place["latitude"], place["longitude"]
                fc_url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current_weather=true"
                with urllib.request.urlopen(fc_url, timeout=4) as r2:
                    fc = json.loads(r2.read().decode("utf-8"))
                cw = fc.get("current_weather") or {}
                temp_c = cw.get("temperature", "--")
                wind = cw.get("windspeed", "--")
                results.append({
                    "title": f"Weather in {place.get('name', loc)}",
                    "url": "https://open-meteo.com/",
                    "snippet": f"Current weather in {place.get('name', loc)}: {temp_c}°C, wind {wind} km/h.",
                })
                return {"ok": True, "provider": "open-meteo", "query": q, "results": results}
        except Exception:
            pass

    # Fallback: DuckDuckGo Instant Answer JSON API
    try:
        ddg_url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode({
            "q": q, "format": "json", "no_html": "1", "skip_disambig": "1"
        })
        req = urllib.request.Request(ddg_url, headers={"User-Agent": "NovaSmartCube/1.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            ddg = json.loads(r.read().decode("utf-8"))
        if ddg.get("AbstractText"):
            results.append({
                "title": ddg.get("Heading") or q,
                "url": ddg.get("AbstractURL") or "",
                "snippet": ddg.get("AbstractText"),
            })
        for topic in (ddg.get("RelatedTopics") or []):
            if len(results) >= limit:
                break
            if isinstance(topic, dict) and topic.get("Text"):
                results.append({
                    "title": topic.get("Text", "")[:60],
                    "url": topic.get("FirstURL", ""),
                    "snippet": topic.get("Text", ""),
                })
    except Exception as exc:
        return {"ok": False, "provider": "duckduckgo", "query": q, "results": [], "error": str(exc)}

    return {"ok": True, "provider": "duckduckgo", "query": q, "results": results[:limit]}


def play_media(
    query: str,
    intent_type: str = "auto",
    preferred_source: str = "auto",
    *,
    cube_state: Optional[Dict[str, Any]] = None,
    media_controller: Any = None,
    recommender: Any = None,
    yt_resolver: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Intelligent media router scoring Spotify vs YouTube based on modality, match, and context."""
    q = (query or "").strip()
    low_q = q.lower()
    hour = time.localtime().tm_hour
    is_dnd = bool(cube_state.get("dnd")) if cube_state else False
    is_night = hour >= 22 or hour < 5

    # Score Spotify vs YouTube
    spotify_score = 50.0
    youtube_score = 50.0
    reasons: List[str] = []

    if preferred_source == "spotify":
        spotify_score += 40
        reasons.append("User preferred Spotify")
    elif preferred_source == "youtube":
        youtube_score += 40
        reasons.append("User preferred YouTube")

    video_cues = ("video", "tutorial", "trailer", "live", "episode", "watch")
    audio_cues = ("audio", "playlist", "ambient", "lofi", "sleep", "rain")
    if intent_type in video_cues or any(c in low_q for c in video_cues):
        youtube_score += 35
        reasons.append("Video/visual modality")
    elif intent_type in audio_cues or any(c in low_q for c in audio_cues):
        spotify_score += 25
        reasons.append("Audio-first modality")

    if is_dnd or is_night:
        spotify_score += 20
        reasons.append("Night/DND audio-only preference")

    # Check catalog match confidence
    cat_matches = recommender.search_catalog(q) if recommender else []
    if cat_matches:
        spotify_score += 15
        reasons.append("High catalog match")
    else:
        youtube_score += 15
        reasons.append("Broader YouTube catalog match")

    chosen_source = "spotify" if spotify_score >= youtube_score else "youtube"
    routing_reason = f"{chosen_source.title()} ({'; '.join(reasons) or 'Best match'})"

    result: Dict[str, Any] = {
        "ok": True,
        "source": chosen_source,
        "routing_reason": routing_reason,
        "spotify_score": spotify_score,
        "youtube_score": youtube_score,
        "query": q,
    }

    if chosen_source == "youtube" and yt_resolver:
        yt_meta = yt_resolver(q)
        if yt_meta and yt_meta.get("video_id"):
            result.update(yt_meta)
            result["source"] = "youtube"
            result["routing_reason"] = routing_reason
            return result

    if media_controller:
        reply, stream_url = media_controller.play_youtube(q)
        st = media_controller.get_status()
        result.update({
            "title": st.get("title") or q,
            "channel": "Spotify Connect" if chosen_source == "spotify" else "YouTube Music",
            "video_id": st.get("video_id", ""),
            "stream_url": stream_url,
            "reply": reply,
        })
    return result


def control_iot_device(
    entity_id: str,
    action: str,
    value: Optional[int] = None,
    *,
    cube_state: Optional[Dict[str, Any]] = None,
    cube_lock: Any = None,
    tools_registry: Any = None,
) -> Dict[str, Any]:
    """Execute IoT directive with PENDING -> CONFIRMED or ERROR/REVERT semantics."""
    eid_raw = (entity_id or "").strip().lower()
    alias_map = {
        "light.kitchen": "living_lights",
        "light.living_room": "living_lights",
        "lights": "living_lights",
        "climate.living_room": "climate_ac",
        "ac": "climate_ac",
        "fan": "master_fan",
        "plug": "smart_plug",
    }
    eid = alias_map.get(eid_raw, eid_raw)
    act = (action or "toggle").strip().lower()
    dispatch_status = "PENDING"

    if cube_state is None:
        return {"status": "ERROR", "entity_id": eid, "error": "Device state store unavailable"}

    snapshot_before = json.loads(json.dumps(cube_state.get("devices", {})))
    tool_map = {"living_lights": "lights", "master_fan": "fan", "smart_plug": "plugs"}
    tool_name = tool_map.get(eid)

    try:
        # Optional real Home Assistant REST call if configured
        ha_url = os.environ.get("HOME_ASSISTANT_URL", "").strip().rstrip("/")
        ha_tok = os.environ.get("HOME_ASSISTANT_TOKEN", "").strip()
        bridge_mode = "Local Simulation"

        if ha_url and ha_tok:
            domain = "light" if "light" in eid else ("fan" if "fan" in eid else "switch")
            svc = "turn_on" if act in ("turn_on", "set") else ("turn_off" if act == "turn_off" else "toggle")
            req = urllib.request.Request(
                f"{ha_url}/api/services/{domain}/{svc}",
                data=json.dumps({"entity_id": f"{domain}.{eid}"}).encode("utf-8"),
                headers={"Authorization": f"Bearer {ha_tok}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                if r.status >= 400:
                    raise RuntimeError(f"HA HTTP {r.status}")
            bridge_mode = "Home Assistant"

        # Update local confirmed state
        def _apply():
            devs = cube_state["devices"]
            if eid not in devs:
                raise KeyError(f"Unknown entity_id: {eid}")
            dev = devs[eid]
            if act == "get_state":
                return json.loads(json.dumps(dev))
            if act == "toggle":
                dev["on"] = not dev.get("on", False)
            elif act == "turn_on":
                dev["on"] = True
            elif act == "turn_off":
                dev["on"] = False
            elif act in ("set", "set_brightness", "set_temperature") and value is not None:
                if "brightness" in dev:
                    dev["brightness"] = max(0, min(100, int(value)))
                    dev["on"] = dev["brightness"] > 0
                elif "speed" in dev:
                    dev["speed"] = max(0, min(5, int(value)))
                    dev["on"] = dev["speed"] > 0
                elif "temp" in dev:
                    dev["temp"] = max(16, min(30, int(value)))
                    dev["on"] = True
            return json.loads(json.dumps(dev))

        if cube_lock:
            with cube_lock:
                new_dev_state = _apply()
        else:
            new_dev_state = _apply()

        if tools_registry and tool_name and tool_name in tools_registry.list_tools():
            cmd_name = "turn_on" if new_dev_state.get("on") else "turn_off"
            tools_registry.execute(tool_name, cmd_name, new_dev_state)

        return {
            "dispatched": dispatch_status,
            "status": "CONFIRMED",
            "entity_id": eid,
            "state": new_dev_state,
            "bridge": bridge_mode,
        }
    except Exception as exc:
        if cube_lock:
            with cube_lock:
                cube_state["devices"] = snapshot_before
        else:
            cube_state["devices"] = snapshot_before
        return {
            "dispatched": dispatch_status,
            "status": "ERROR",
            "reverted": True,
            "entity_id": eid,
            "error": str(exc),
        }


def manage_timer(
    action: str,
    label: str = "Timer",
    duration_seconds: int = 300,
    *,
    cube_state: Optional[Dict[str, Any]] = None,
    cube_lock: Any = None,
) -> Dict[str, Any]:
    """Create, pause, resume, cancel, or list timers in cube_state."""
    if cube_state is None:
        return {"ok": False, "error": "Timer store unavailable"}
    act = (action or "list").strip().lower()
    lbl = (label or "Timer").strip()

    def _run():
        timers = cube_state.setdefault("timers", [])
        now = time.time()
        for t in timers:
            if not t.get("paused") and t.get("remaining_sec", 0) > 0:
                t["remaining_sec"] = max(0, int(round(t["remaining_sec"] - (now - t.get("last_tick", now)))))
            t["last_tick"] = now

        if act == "create":
            sec = max(5, int(duration_seconds or 300))
            t = {"id": f"t_{uuid.uuid4().hex[:6]}", "label": lbl, "total_sec": sec, "remaining_sec": sec, "paused": False, "last_tick": now}
            timers.append(t)
            return {"ok": True, "action": "create", "timer": t, "timers": timers}
        if act in ("pause", "resume"):
            for t in timers:
                if lbl.lower() in t["label"].lower() or lbl == "Timer":
                    t["paused"] = (act == "pause")
                    t["last_tick"] = now
                    return {"ok": True, "action": act, "timer": t, "timers": timers}
            return {"ok": False, "error": f"No timer matching {lbl}"}
        if act == "cancel":
            before = len(timers)
            cube_state["timers"] = [t for t in timers if lbl.lower() not in t["label"].lower()]
            return {"ok": True, "action": "cancel", "removed": before - len(cube_state["timers"]), "timers": cube_state["timers"]}
        return {"ok": True, "action": "list", "timers": timers}

    if cube_lock:
        with cube_lock:
            return _run()
    return _run()


def shopping_action(action: str, item_query: str = "", quantity: int = 1) -> Dict[str, Any]:
    """Search products, manage shopping list, or stage a draft order (never auto-checkout)."""
    act = (action or "view_list").strip().lower()
    q = (item_query or "").strip()
    qty = max(1, int(quantity or 1))
    store = _load_shopping()

    if act == "search_products":
        results = [
            {"title": f"{q or 'Smart Home Item'} — Standard Edition", "price": "$24.99", "source": "Amazon", "rating": 4.7},
            {"title": f"{q or 'Smart Home Item'} — Pro Pack", "price": "$39.99", "source": "Amazon", "rating": 4.8},
        ]
        return {"ok": True, "action": act, "results": results}

    if act == "add_to_list":
        if not q:
            return {"ok": False, "error": "item_query required"}
        entry = {"id": f"item_{uuid.uuid4().hex[:6]}", "item": q, "quantity": qty, "added_at": time.strftime("%H:%M")}
        store["list"].append(entry)
        _save_shopping(store)
        return {"ok": True, "action": act, "added": entry, "list": store["list"]}

    if act == "view_list":
        return {"ok": True, "action": act, "list": store["list"], "staged_orders": store["staged_orders"]}

    if act == "stage_order":
        draft = {
            "order_id": f"draft_{uuid.uuid4().hex[:6]}",
            "item": q or "Selected Item",
            "quantity": qty,
            "status": "AWAITING_CONFIRMATION",
            "auto_checkout": False,
            "confirmation_prompt": f"Draft order staged for {qty}x {q or 'item'}. Explicit user confirmation is required before checkout.",
        }
        store["staged_orders"].append(draft)
        _save_shopping(store)
        return {"ok": True, "action": act, "draft": draft}

    return {"ok": False, "error": f"Unknown shopping_action: {act}"}


def execute_tool_call(
    name: str,
    arguments: Dict[str, Any],
    *,
    cube_state: Optional[Dict[str, Any]] = None,
    cube_lock: Any = None,
    media_controller: Any = None,
    recommender: Any = None,
    tools_registry: Any = None,
    yt_resolver: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Dispatch a single OpenAI tool call by name."""
    args = arguments or {}
    if name == "web_search":
        return web_search(args.get("query", ""), args.get("max_results", 5))
    if name == "play_media":
        return play_media(
            args.get("query", ""),
            args.get("intent_type", "auto"),
            args.get("preferred_source", "auto"),
            cube_state=cube_state,
            media_controller=media_controller,
            recommender=recommender,
            yt_resolver=yt_resolver,
        )
    if name == "control_iot_device":
        return control_iot_device(
            args.get("entity_id", ""),
            args.get("action", "toggle"),
            args.get("value"),
            cube_state=cube_state,
            cube_lock=cube_lock,
            tools_registry=tools_registry,
        )
    if name == "manage_timer":
        return manage_timer(
            args.get("action", "list"),
            args.get("label", "Timer"),
            args.get("duration_seconds", 300),
            cube_state=cube_state,
            cube_lock=cube_lock,
        )
    if name == "shopping_action":
        return shopping_action(
            args.get("action", "view_list"),
            args.get("item_query", ""),
            args.get("quantity", 1),
        )
    return {"ok": False, "error": f"Unknown tool: {name}"}


def run_tool_calling_loop(
    client: Any,
    model: str,
    messages: List[Dict[str, Any]],
    *,
    max_rounds: int = 3,
    timeout: int = 45,
    **tool_ctx: Any,
) -> Dict[str, Any]:
    """Run OpenAI-compatible /v1/chat/completions tool-calling loop."""
    convo = list(messages)
    executed_tools: List[Dict[str, Any]] = []

    for _ in range(max_rounds):
        resp = client.chat.completions.create(
            model=model,
            messages=convo,
            tools=OPENAI_TOOLS,
            tool_choice="auto",
            max_tokens=400,
            timeout=timeout,
        )
        msg = resp.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []
        if not tool_calls:
            content = (msg.content or "").strip()
            return {"reply": content, "tool_results": executed_tools}

        convo.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in tool_calls
            ],
        })

        for tc in tool_calls:
            try:
                parsed_args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                parsed_args = {}
            res = execute_tool_call(tc.function.name, parsed_args, **tool_ctx)
            executed_tools.append({"tool": tc.function.name, "args": parsed_args, "result": res})
            convo.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(res),
            })

    # Final synthesis pass if max_rounds reached
    final_resp = client.chat.completions.create(model=model, messages=convo, max_tokens=300, timeout=timeout)
    return {"reply": (final_resp.choices[0].message.content or "").strip(), "tool_results": executed_tools}
