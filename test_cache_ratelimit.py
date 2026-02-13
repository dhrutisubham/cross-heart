"""
End-to-end tests for LRU caching and IP-based rate limiting.
"""

import json
import time
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8000"


def post(path, body=None):
    data = json.dumps(body).encode() if body else b""
    req = urllib.request.Request(
        f"{BASE}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        resp = urllib.request.urlopen(req)
        return resp.status, json.loads(resp.read()), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), dict(e.headers)


def get(path):
    req = urllib.request.Request(f"{BASE}{path}")
    try:
        resp = urllib.request.urlopen(req)
        return resp.status, json.loads(resp.read()), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), dict(e.headers)


# ══════════════════════════════════════════════════════════════════════
#  CACHE TESTS
# ══════════════════════════════════════════════════════════════════════

# 1. Cache stats endpoint works
code, stats, _ = get("/api/cache/stats")
assert code == 200
assert "game_cache" in stats
assert "generator_cache" in stats
assert stats["game_cache"]["max_bytes"] == 64 * 1024 * 1024
assert stats["generator_cache"]["max_bytes"] == 192 * 1024 * 1024
print(f"[PASS] 1. Cache stats endpoint OK")

# 2. Generate request populates generator cache
code, data, _ = post("/api/generate", {
    "words": ["CACHE", "TEST", "ALPHA"],
    "max_layouts": 3,
})
assert code == 200
assert data["total_layouts"] > 0

code, stats, _ = get("/api/cache/stats")
assert stats["generator_cache"]["items"] > 0, "Generator cache should have entries"
gen_misses_1 = stats["generator_cache"]["misses"]
print(f"[PASS] 2. Generate populates cache: {stats['generator_cache']['items']} items")

# 3. Second identical request is a cache HIT (same sorted words)
code, data2, _ = post("/api/generate", {
    "words": ["CACHE", "TEST", "ALPHA"],
    "max_layouts": 3,
})
assert code == 200

code, stats, _ = get("/api/cache/stats")
assert stats["generator_cache"]["hits"] > 0, "Should have cache hit"
print(f"[PASS] 3. Repeat generate = cache HIT (hits={stats['generator_cache']['hits']})")

# 4. Create a game and fetch it — game_cache should populate
code, gdata, _ = post("/api/games", {
    "title": "Cache Test Game",
    "password": "pass1234",
    "victory_message": "You found the cache!",
    "selected_layout": [
        {"word": "CACHE", "hint": "Storage", "x": 0, "y": 0, "orientation": "across"},
        {"word": "TEST",  "hint": "Trial",   "x": 2, "y": 0, "orientation": "down"},
    ]
})
assert code == 201
game_id = gdata["game_id"]

# First fetch -> cache MISS, DB read, then cached
code, fdata, _ = get(f"/api/games/{game_id}")
assert code == 200
code, stats, _ = get("/api/cache/stats")
game_misses = stats["game_cache"]["misses"]

# Second fetch -> cache HIT
code, fdata2, _ = get(f"/api/games/{game_id}")
assert code == 200
code, stats, _ = get("/api/cache/stats")
assert stats["game_cache"]["hits"] > 0
print(f"[PASS] 4. Fetch game cache HIT (hits={stats['game_cache']['hits']})")

# 5. Complete game invalidates cache (times_solved changes)
code, _, _ = post(f"/api/games/{game_id}/complete")
assert code == 200

# Next fetch should be a miss (cache was invalidated)
old_misses = stats["game_cache"]["misses"]
code, fdata3, _ = get(f"/api/games/{game_id}")
assert code == 200
assert fdata3["times_solved"] == 1, "times_solved should be 1 after completing"
code, stats, _ = get("/api/cache/stats")
assert stats["game_cache"]["misses"] > old_misses, "Should have new cache miss after invalidation"
print(f"[PASS] 5. Complete game invalidates cache, re-fetches from DB")


# ══════════════════════════════════════════════════════════════════════
#  RATE LIMIT TESTS
# ══════════════════════════════════════════════════════════════════════

# 6. Generate endpoint: 5 req / 10 s — we already used some,
#    blast the rest and expect a 429
print("       Rate-limit test: hammering /api/generate ...")
hits_429 = 0
for i in range(8):
    code, _, hdrs = post("/api/generate", {
        "words": [f"RATE{i}", "LIMIT"],
        "max_layouts": 1,
    })
    if code == 429:
        hits_429 += 1
        hdrs_lower = {k.lower(): v for k, v in hdrs.items()}
        assert "retry-after" in hdrs_lower, "429 should include Retry-After header"

assert hits_429 > 0, "Should have hit rate limit on /api/generate"
print(f"[PASS] 6. Rate limiter triggered on /api/generate ({hits_429} x 429)")

# 7. Static / root endpoint is NOT rate-limited
for _ in range(5):
    req = urllib.request.Request(f"{BASE}/")
    resp = urllib.request.urlopen(req)
    assert resp.status == 200
print(f"[PASS] 7. Static files not rate-limited")


print("\n=== All 7 cache + rate-limit tests passed! ===")
