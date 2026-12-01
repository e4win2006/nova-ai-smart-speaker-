"""
test_media.py
=============
Unit test suite for Nova's MPD and Internet Radio media subsystem.
"""

import sys
sys.path.insert(0, '.')

from media.radio import resolve_station, get_all_stations
from media import get_media_controller
from smart_home.tools.music import Tool as MusicTool

print("=== TEST 1: Radio Station Resolver ===")
stations = get_all_stations()
print("  Total available stations:", len(stations))
assert "lofi" in stations
assert "jazz" in stations
assert "bbc" in stations

# Test keyword matching
test_queries = [
    ("play some lofi", "lofi"),
    ("tune to jazz", "jazz"),
    ("listen to bbc news", "bbc"),
    ("play mozart classical", "classical"),
    ("ambient groove salad", "chill"),
    ("top 40 pop hits", "pop"),
    ("npr news stream", "npr"),
    ("", "lofi"),  # fallback
]

for query, expected_key in test_queries:
    res = resolve_station(query)
    assert res is not None, f"Failed to resolve: '{query}'"
    key, name, url = res
    assert key == expected_key, f"Query '{query}' resolved to '{key}', expected '{expected_key}'"
    print(f"  '{query or '<default>'}' -> {name} ({key})")

print("  PASSED: All station queries resolved correctly.\n")

print("=== TEST 2: Media Controller & Audio Ducking ===")
media = get_media_controller()

# Volume test
media.set_volume(60)
assert media.get_volume() == 60, f"Expected 60, got {media.get_volume()}"
print(f"  Volume set: {media.get_volume()}%")

# Radio test
r_res = media.play_radio("lofi")
print("  play_radio result:", r_res)
assert media.is_playing() == True

# Audio Ducking Test
assert media._is_ducked == False
media.duck()
assert media._is_ducked == True
assert media.get_volume() == 15, f"Expected ducked volume 15%, got {media.get_volume()}%"
print(f"  Ducked volume: {media.get_volume()}% (is_ducked={media._is_ducked})")

# Audio Unducking Test
media.unduck()
assert media._is_ducked == False
assert media.get_volume() == 60, f"Expected restored volume 60%, got {media.get_volume()}%"
print(f"  Restored volume: {media.get_volume()}% (is_ducked={media._is_ducked})")

# Playback controls
print("  Pause:", media.pause())
print("  Resume:", media.resume())
print("  Stop:", media.stop())
assert media.is_playing() == False
print("  PASSED: Media controller and audio ducking work as expected.\n")

print("=== TEST 3: Music Smart Home Tool ===")
tool = MusicTool()
print("  Tool execute radio:", tool.execute("radio", {"station": "jazz"}))
print("  Tool execute volume:", tool.execute("volume", {"level": 40}))
assert media.get_volume() == 40
print("  Tool execute status:", tool.execute("status"))
print("  Tool execute stop:", tool.execute("stop"))
print("  PASSED: Music tool integration verified.\n")

print("ALL MEDIA TESTS PASSED SUCCESSFULLY!")
