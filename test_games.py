"""End-to-end tests for the Game CRUD endpoints."""
import json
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
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def get(path):
    req = urllib.request.Request(f"{BASE}{path}")
    try:
        resp = urllib.request.urlopen(req)
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# ═══════════════════════════════════════════════════════════════════
#  1. CREATE GAME — happy path
# ═══════════════════════════════════════════════════════════════════
code, data = post("/api/games", {
    "title": "Valentine Surprise",
    "password": "secret1234",
    "victory_message": "I love you so much!",
    "selected_layout": [
        {"word": "LOVE",  "hint": "A deep feeling",  "x": 2, "y": 0, "orientation": "down"},
        {"word": "DATE",  "hint": "Romantic outing",  "x": 0, "y": 2, "orientation": "across"},
        {"word": "HEART", "hint": "It beats for you", "x": 4, "y": 1, "orientation": "down"},
    ]
})
assert code == 201, f"Expected 201, got {code}: {data}"
game_id = data["game_id"]
print(f"[PASS] 1. Create game: {game_id}")

# ═══════════════════════════════════════════════════════════════════
#  2. FETCH GAME — public info, no secrets
# ═══════════════════════════════════════════════════════════════════
code, data = get(f"/api/games/{game_id}")
assert code == 200
assert data["title"] == "Valentine Surprise"
assert data["times_solved"] == 0
# Must NOT contain answers or password
for w in data["words"]:
    assert "word" not in w, "Answer leaked in public fetch!"
    assert "length" in w
print(f"[PASS] 2. Fetch game: title={data['title']}, words={len(data['words'])}")

# ═══════════════════════════════════════════════════════════════════
#  3. FETCH GAME — 404 for non-existent ID
# ═══════════════════════════════════════════════════════════════════
code, data = get("/api/games/nonexistent-id")
assert code == 404
print(f"[PASS] 3. Fetch non-existent game: 404")

# ═══════════════════════════════════════════════════════════════════
#  4. VERIFY PASSWORD — wrong password
# ═══════════════════════════════════════════════════════════════════
code, data = post(f"/api/games/{game_id}/verify", {"password": "wrongpass"})
assert code == 403
print(f"[PASS] 4. Wrong password rejected: 403")

# ═══════════════════════════════════════════════════════════════════
#  5. VERIFY PASSWORD — correct password (unlocks words)
# ═══════════════════════════════════════════════════════════════════
code, data = post(f"/api/games/{game_id}/verify", {"password": "secret1234"})
assert code == 200
assert data["status"] == "success"
assert len(data["words"]) == 3
# Now answers SHOULD be present
assert data["words"][0]["word"] in ("LOVE", "DATE", "HEART")
print(f"[PASS] 5. Correct password: unlocked {len(data['words'])} words")

# ═══════════════════════════════════════════════════════════════════
#  6. COMPLETE GAME — get victory message
# ═══════════════════════════════════════════════════════════════════
code, data = post(f"/api/games/{game_id}/complete")
assert code == 200
assert data["victory_message"] == "I love you so much!"
assert data["times_solved"] == 1
print(f"[PASS] 6. Complete game: message='{data['victory_message']}', solved={data['times_solved']}")

# ═══════════════════════════════════════════════════════════════════
#  7. COMPLETE GAME again — count increments
# ═══════════════════════════════════════════════════════════════════
code, data = post(f"/api/games/{game_id}/complete")
assert code == 200
assert data["times_solved"] == 2
print(f"[PASS] 7. Complete again: solved={data['times_solved']}")

# ═══════════════════════════════════════════════════════════════════
#  8. VALIDATION — injection attempt in title
# ═══════════════════════════════════════════════════════════════════
code, data = post("/api/games", {
    "title": "Drop table; --",
    "password": "test1234",
    "victory_message": "Hello",
    "selected_layout": [
        {"word": "AB", "hint": "Test", "x": 0, "y": 0, "orientation": "across"},
        {"word": "CD", "hint": "Test", "x": 0, "y": 0, "orientation": "down"},
    ]
})
assert code == 422, f"Expected 422, got {code}"
print(f"[PASS] 8. Injection in title rejected: 422")

# ═══════════════════════════════════════════════════════════════════
#  9. VALIDATION — script tag in victory message
# ═══════════════════════════════════════════════════════════════════
code, data = post("/api/games", {
    "title": "Nice title",
    "password": "test1234",
    "victory_message": "<script>alert(1)</script>",
    "selected_layout": [
        {"word": "AB", "hint": "Test", "x": 0, "y": 0, "orientation": "across"},
        {"word": "CD", "hint": "Test", "x": 0, "y": 0, "orientation": "down"},
    ]
})
assert code == 422, f"Expected 422, got {code}"
print(f"[PASS] 9. Script tag in message rejected: 422")

# ═══════════════════════════════════════════════════════════════════
# 10. VALIDATION — password too short
# ═══════════════════════════════════════════════════════════════════
code, data = post("/api/games", {
    "title": "OK title",
    "password": "ab",
    "victory_message": "Hello",
    "selected_layout": [
        {"word": "AB", "hint": "Test", "x": 0, "y": 0, "orientation": "across"},
        {"word": "CD", "hint": "Test", "x": 0, "y": 0, "orientation": "down"},
    ]
})
assert code == 422, f"Expected 422, got {code}"
print(f"[PASS] 10. Short password rejected: 422")

# ═══════════════════════════════════════════════════════════════════
# 11. VALIDATION — non-alpha word
# ═══════════════════════════════════════════════════════════════════
code, data = post("/api/games", {
    "title": "OK title",
    "password": "test1234",
    "victory_message": "Hello",
    "selected_layout": [
        {"word": "A1B", "hint": "Test", "x": 0, "y": 0, "orientation": "across"},
        {"word": "CD",  "hint": "Test", "x": 0, "y": 0, "orientation": "down"},
    ]
})
assert code == 422, f"Expected 422, got {code}"
print(f"[PASS] 11. Non-alpha word rejected: 422")

# ═══════════════════════════════════════════════════════════════════
# 12. VALIDATION — single word (< 2)
# ═══════════════════════════════════════════════════════════════════
code, data = post("/api/games", {
    "title": "OK title",
    "password": "test1234",
    "victory_message": "Hello",
    "selected_layout": [
        {"word": "ONLY", "hint": "Solo", "x": 0, "y": 0, "orientation": "across"},
    ]
})
assert code == 422, f"Expected 422, got {code}"
print(f"[PASS] 12. Single word rejected: 422")

# ═══════════════════════════════════════════════════════════════════
# 13. EXISTING GENERATE ENDPOINT still works
# ═══════════════════════════════════════════════════════════════════
code, data = post("/api/generate", {
    "words": ["LOVE", "HEART", "CHOCOLATE"],
    "max_layouts": 3
})
assert code == 200
assert data["total_layouts"] > 0
print(f"[PASS] 13. Generate still works: {data['total_layouts']} layouts")


print("\n=== All 13 tests passed! ===")
