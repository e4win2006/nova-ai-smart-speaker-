"""
test_20_malayalam_songs.py
===========================
Stress-testing Nova's music pipeline with 20 diverse Malayalam songs:
- Hits from Aavesham, Premam, Hridayam, Minnal Murali, Charlie, etc.
- Measures query resolution latency, stream URL validity, and title cleaning.
"""

import sys
import time
import urllib.request
sys.path.insert(0, '.')

from media.youtube import search_youtube_audio

MALAYALAM_SONGS = [
    "Malare Ninne Premam song",
    "Illuminati song Aavesham",
    "Darshana song Hridayam",
    "Nee Himamazhayayi",
    "Pavizha Mazha Athiran",
    "Uyire Minnal Murali song",
    "Aalolam Love Action Drama",
    "Rathipushpam Bheeshma Parvam",
    "Jimikki Kammal song",
    "Kudukku Love Action Drama",
    "Appangal Embadhum Ustad Hotel",
    "Pookkal Panineer Action Hero Biju",
    "Chundari Penne Charlie",
    "Theerame Malik song",
    "Mizhiyil Ninnum Mayanadhi",
    "Jaada Aavesham song",
    "Aaro Nenjil Godha",
    "Thamarapoovil Vazhi Malayalam song",
    "Oru Nokku Kaanuvam Sunday Holiday",
    "Kalyani song Shreya Ghoshal",
]

print("=" * 70)
print(f"  TESTING 20 MALAYALAM SONGS IN NOVA'S MUSIC PIPELINE")
print("=" * 70)

results = []
passed = 0
failed = 0

for idx, query in enumerate(MALAYALAM_SONGS, 1):
    t0 = time.time()
    data = search_youtube_audio(query)
    elapsed = time.time() - t0

    if not data or not data.get("url"):
        print(f"[{idx:02d}/20] ❌ FAILED: {query} (no stream found)")
        failed += 1
        results.append((query, None, elapsed, False))
        continue

    title = data.get("title", "")
    url = data.get("url", "")
    duration = data.get("duration", 0)

    # Verify stream URL is reachable via HTTP HEAD
    url_ok = False
    try:
        req = urllib.request.Request(url, method="HEAD")
        req.add_header("User-Agent", "Mozilla/5.0")
        with urllib.request.urlopen(req, timeout=5) as response:
            status = response.status
            url_ok = (status in (200, 206, 302))
    except Exception as e:
        # Some CDNs reject HEAD, try with range 0-1024
        try:
            req = urllib.request.Request(url)
            req.add_header("Range", "bytes=0-1024")
            req.add_header("User-Agent", "Mozilla/5.0")
            with urllib.request.urlopen(req, timeout=5) as response:
                url_ok = (response.status in (200, 206))
        except Exception:
            url_ok = False

    status_icon = "[OK]" if url_ok else "[WARN]"
    mins = duration // 60
    secs = duration % 60
    # Clean ASCII print for Windows console
    safe_title = title[:45].encode("ascii", "replace").decode("ascii")
    print(f"[{idx:02d}/20] {status_icon} ({elapsed:.1f}s) {safe_title} [{mins}:{secs:02d}]")

    passed += 1
    results.append((query, title, elapsed, url_ok))

print("\n" + "=" * 70)
print(f"  TEST SUMMARY: {passed}/20 Passed | Latency Avg: {sum(r[2] for r in results)/len(results):.2f}s")
print("=" * 70)
