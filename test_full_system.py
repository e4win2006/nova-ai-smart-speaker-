"""
test_full_system.py
===================
End-to-end integration and regression test for:
1. Voice Intent Parser (all voice commands, media, smart plugs, lights, fans, TV, sensors, custom)
2. Smart Home Tools Direct Execution (all 7 tools & commands)
3. End-to-End Voice Intent -> Tool Execution Routing (as in main.py & test_server.py)
"""

import sys
from typing import Dict, Any, Optional

print("=" * 60)
print("TEST 1: Voice Intent Parser - All Categories & Smart Plugs")
print("=" * 60)

from voice.intent import parse_voice_command

test_cases = [
    # Media controls
    ("play illuminati song", "play", "illuminati song"),
    ("pause music", "pause", None),
    ("resume the song", "resume", None),
    ("stop music", "stop", None),
    ("next track", "next", None),
    ("previous song", "prev", None),
    ("volume up", "volume_up", None),
    ("volume down", "volume_down", None),
    ("set volume 75", "volume_set", 75),

    # Smart Plugs (feature)
    ("turn on the plug", "tool_plugs", "turn_on"),
    ("turn off the socket", "tool_plugs", "turn_off"),
    ("switch on charger", "tool_plugs", "turn_on"),
    ("turn off coffee maker", "tool_plugs", "turn_off"),

    # Lights
    ("turn on the lights", "tool_lights", "turn_on"),
    ("turn off the living room lights", "tool_lights", "turn_off"),

    # Fans
    ("turn on the fan", "tool_fan", "turn_on"),
    ("turn off the fan", "tool_fan", "turn_off"),

    # TV
    ("turn on the tv", "tool_tv", "turn_on"),
    ("turn off the tv", "tool_tv", "turn_off"),

    # Sensors
    ("what is the temperature", "tool_sensors", "read"),
    ("check humidity", "tool_sensors", "read"),

    # Custom
    ("what time is it", "tool_custom", "what_time"),
    ("what's the date", "tool_custom", "what_date"),
    ("tell me a joke", "tool_custom", "tell_joke"),

    # News & Briefing (Gemini + RSS)
    ("what is the latest news", "tool_news", "get_news"),
    ("tell me tech news", "tool_news", "tech_news"),
    ("give me a daily briefing", "tool_news", "daily_briefing"),
]

passed_intents = 0
for text, expected_intent, expected_detail in test_cases:
    cmd_dict = parse_voice_command(text)
    assert cmd_dict is not None, f"Failed to parse voice command for: '{text}'"
    actual_intent = cmd_dict.get("intent")
    assert actual_intent == expected_intent, f"Expected intent '{expected_intent}', got '{actual_intent}' for '{text}'"
    
    if expected_intent == "play":
        assert cmd_dict.get("query") == expected_detail
    elif expected_intent == "volume_set":
        assert cmd_dict.get("value") == expected_detail
    elif expected_intent.startswith("tool_"):
        assert cmd_dict.get("command") == expected_detail
        
    passed_intents += 1

print(f"  [OK] Successfully parsed all {passed_intents}/{len(test_cases)} voice commands.")


print("\n" + "=" * 60)
print("TEST 2: Smart Home Tools Direct Execution")
print("=" * 60)

from smart_home.registry import ToolRegistry

registry = ToolRegistry()
loaded_tools = registry.list_tools()
print("  Loaded tools:", list(loaded_tools.keys()))
required_tools = ["lights", "fan", "plugs", "tv", "sensors", "custom", "music", "news"]
for rt in required_tools:
    assert rt in loaded_tools, f"Missing required tool: {rt}"

# Test Plugs tool
print("\n  Testing Plugs Tool:")
res = registry.execute("plugs", "turn_on", {"name": "coffee maker"})
print(f"    plugs turn_on: {res}")
assert "on" in res.lower()

res = registry.execute("plugs", "turn_off", {"name": "coffee maker"})
print(f"    plugs turn_off: {res}")
assert "off" in res.lower()

res = registry.execute("plugs", "toggle", {"name": "lamp"})
print(f"    plugs toggle: {res}")
assert "toggled" in res.lower() or "switched" in res.lower() or "lamp" in res.lower()

# Test Lights tool
print("\n  Testing Lights Tool:")
res = registry.execute("lights", "turn_on", {"room": "kitchen"})
print(f"    lights turn_on: {res}")
assert "kitchen" in res.lower()

res = registry.execute("lights", "set_brightness", {"brightness": 75})
print(f"    lights set_brightness: {res}")
assert "75" in res

res = registry.execute("lights", "set_color", {"color": "red"})
print(f"    lights set_color: {res}")
assert "red" in res.lower()

# Test Fan tool
print("\n  Testing Fan Tool:")
res = registry.execute("fan", "turn_on", {"device": "bedroom fan"})
print(f"    fan turn_on: {res}")
assert "fan" in res.lower()

res = registry.execute("fan", "set_speed", {"speed": "medium"})
print(f"    fan set_speed: {res}")
assert "medium" in res.lower()

# Test TV tool
print("\n  Testing TV Tool:")
res = registry.execute("tv", "turn_on")
print(f"    tv turn_on: {res}")
assert "tv" in res.lower() or "television" in res.lower()

res = registry.execute("tv", "mute")
print(f"    tv mute: {res}")
assert "muted" in res.lower()

res = registry.execute("tv", "unmute")
print(f"    tv unmute: {res}")
assert "unmuted" in res.lower()

# Test Sensors tool
print("\n  Testing Sensors Tool:")
res = registry.execute("sensors", "read", {"entity_id": "sensor.temperature", "name": "Room temperature"})
print(f"    sensors read temperature: {res}")
assert "°" in res or "degree" in res.lower() or "temperature" in res.lower()

res = registry.execute("sensors", "read", {"entity_id": "sensor.humidity", "name": "Room humidity"})
print(f"    sensors read humidity: {res}")
assert "%" in res or "humidity" in res.lower()

# Test Custom tool
print("\n  Testing Custom Tool:")
res = registry.execute("custom", "what_time")
print(f"    custom what_time: {res}")
assert ":" in res

res = registry.execute("custom", "what_date")
print(f"    custom what_date: {res}")
assert "202" in res

res = registry.execute("custom", "tell_joke")
print(f"    custom tell_joke: {res}")
assert len(res) > 10

# Test Music tool
print("\n  Testing Music Tool:")
res = registry.execute("music", "get_status")
print(f"    music get_status: {res}")
assert "music" in res.lower() or "playing" in res.lower() or "stopped" in res.lower()

res = registry.execute("music", "set_volume", {"volume": 60})
print(f"    music set_volume: {res}")
assert "60" in res

# Test News tool
print("\n  Testing News Tool:")
res = registry.execute("news", "get_news")
print(f"    news get_news: {res[:70]}...")
assert len(res) > 20

res = registry.execute("news", "daily_briefing")
print(f"    news daily_briefing: {res[:70]}...")
assert "briefing" in res.lower() or "good" in res.lower() or len(res) > 20

print("  [OK] All 8 smart home & intelligence tools executed their commands successfully.")


print("\n" + "=" * 60)
print("TEST 3: End-to-End Voice Intent -> Tool Execution Routing")
print("=" * 60)

e2e_samples = [
    "turn on the plug",
    "turn off the living room lights",
    "what is the temperature",
    "tell me a joke",
    "turn on the tv",
    "turn on the fan",
    "what time is it",
    "what is the latest news",
    "give me a daily briefing",
]

for phrase in e2e_samples:
    cmd_dict = parse_voice_command(phrase)
    assert cmd_dict is not None
    intent = cmd_dict.get("intent")
    assert intent is not None and intent.startswith("tool_"), f"Intent {intent} does not start with tool_"
    
    tool_name = intent.split("tool_")[1]
    cmd = cmd_dict.get("command", "")
    params = cmd_dict.get("params")
    
    output = registry.execute(tool_name, cmd, params)
    print(f"  Spoken: '{phrase}'")
    print(f"    -> Route: {tool_name}.{cmd}({params})")
    print(f"    -> Speaker Voice Output: '{output}'")
    assert output is not None and len(output) > 0

print("  [OK] End-to-end voice command routing passed completely.")

print("\n" + "=" * 60)
print("ALL TESTS PASSED SUCCESSFULLY!")
print("=" * 60)
