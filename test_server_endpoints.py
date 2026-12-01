"""
test_server_endpoints.py
========================
Starts test_server in a daemon thread, executes HTTP requests against all
endpoints (/api/status, /api/chat, /api/tool, /api/clear, /),
and validates responses.
"""

import time
import json
import urllib.request
import urllib.error
import threading
from http.server import HTTPServer

import test_server

PORT = 8089

# Start test_server in background thread
server = HTTPServer(("127.0.0.1", PORT), test_server.NovaTestHandler)
t = threading.Thread(target=server.serve_forever, daemon=True)
t.start()
time.sleep(1.0)

base_url = f"http://127.0.0.1:{PORT}"

def get(path):
    req = urllib.request.Request(f"{base_url}{path}")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, resp.read().decode("utf-8")

def post(path, data):
    body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}{path}",
        data=body,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))

print("=" * 60)
print("TESTING SERVER ENDPOINTS")
print("=" * 60)

# 1. Test GET /
status, html = get("/")
assert status == 200
assert "<html" in html.lower()
print("  [OK] GET / returned 200 OK (Interactive Console loaded)")

# 2. Test GET /api/status
status, data = get("/api/status")
status_json = json.loads(data)
assert status == 200
assert "ai_provider" in status_json
assert "tools" in status_json
assert "media" in status_json
tools_list = status_json["tools"]
print("  [OK] GET /api/status returned 200 OK:")
print(f"       AI Provider: {status_json['ai_provider']}")
print(f"       Registered Tools ({len(tools_list)}): {tools_list}")
assert "plugs" in tools_list
assert "lights" in tools_list
assert "fan" in tools_list
assert "tv" in tools_list
assert "sensors" in tools_list
assert "custom" in tools_list
assert "music" in tools_list
assert "news" in tools_list

# 3. Test POST /api/tool (direct tool execution)
for tool_name, cmd, params in [
    ("plugs", "turn_on", {"name": "kettle"}),
    ("plugs", "turn_off", {"name": "kettle"}),
    ("lights", "turn_on", {"room": "dining room"}),
    ("lights", "set_brightness", {"brightness": 80}),
    ("fan", "turn_on", {}),
    ("tv", "turn_on", {}),
    ("tv", "mute", {}),
    ("sensors", "read", {"entity_id": "sensor.humidity", "name": "Living room humidity"}),
    ("custom", "what_time", {}),
    ("custom", "tell_joke", {}),
    ("music", "get_status", {}),
    ("news", "get_news", {}),
]:
    status, res = post("/api/tool", {"tool": tool_name, "command": cmd, "params": params})
    assert status == 200
    assert "result" in res
    print(f"  [OK] POST /api/tool ({tool_name}.{cmd}) -> {res['result'][:70]}...")

# 4. Test POST /api/chat (Voice intent routing & speech generation)
chat_tests = [
    "turn on the plug",
    "turn off the lights",
    "what time is it",
    "tell me a joke",
    "what is the latest news",
]
for text in chat_tests:
    status, res = post("/api/chat", {"message": text})
    assert status == 200
    assert "reply" in res
    print(f"  [OK] POST /api/chat ('{text}') -> Reply: '{res['reply']}'")
    if res.get("audio_url"):
        print(f"       Audio synthesized: {res['audio_url']}")

# 5. Test POST /api/music (Music controls)
status, res = post("/api/music", {"action": "pause"})
assert status == 200
print(f"  [OK] POST /api/music (action=pause) -> {res.get('status')}")

# 6. Test POST /api/clear
status, res = post("/api/clear", {})
assert status == 200
assert res.get("status") == "cleared"
print("  [OK] POST /api/clear returned 200 OK")

server.shutdown()
print("=" * 60)
print("ALL SERVER TESTS COMPLETED AND FULLY VERIFIED!")
print("=" * 60)
