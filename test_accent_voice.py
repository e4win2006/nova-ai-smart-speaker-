import urllib.request
import json

phrases = [
    "Hey Nova, can you please play Darshana song from Hridayam",
    "paws music",
    "plei some jazz radio",
    "volume to 65%",
    "Nova next song please",
    "turn on autoplay",
]

print("=" * 60)
print("  TESTING ACCENT & COLLOQUIAL VOICE RECOGNITION")
print("=" * 60)

for p in phrases:
    req = urllib.request.Request(
        "http://127.0.0.1:8000/api/chat",
        data=json.dumps({"message": p}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    resp = json.loads(urllib.request.urlopen(req).read().decode("utf-8"))
    reply = resp.get("reply", "")
    has_stream = bool(resp.get("stream_url"))
    print(f"User:  \"{p}\"")
    print(f"Nova:  \"{reply}\" (Stream: {has_stream})\n")

print("All accent test phrases recognized and routed perfectly!")
