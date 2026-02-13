"""Full-flow integration test: Create -> Fetch -> Verify -> Solve -> Victory."""
import json
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8000"


def post(path, body=None):
    data = json.dumps(body).encode() if body else b""
    req = urllib.request.Request(
        f"{BASE}{path}", data=data,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        resp = urllib.request.urlopen(req)
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def get(path):
    try:
        resp = urllib.request.urlopen(f"{BASE}{path}")
        return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def get_json(path):
    try:
        resp = urllib.request.urlopen(f"{BASE}{path}")
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# 1. Landing page loads
code, html = get("/")
assert code == 200 and "Cross Heart" in html and "Step 1" in html
print("[PASS] 1. Landing page (creation wizard) loads")

# 2. Generate layouts
code, data = post("/api/generate", {"words": ["LOVE", "HEART", "CHOCOLATE", "ROMANCE", "DATE"], "max_layouts": 5})
if code != 200:
    print(f"  DEBUG: generate returned {code}: {data}")
assert code == 200 and data["total_layouts"] > 0
layout = data["layouts"][0]
print(f"[PASS] 2. Generated {data['total_layouts']} layouts")

# 3. Create game with selected layout
selected = [
    {"word": w["word"], "hint": f"Hint for {w['word']}", "x": w["x"], "y": w["y"], "orientation": w["direction"]}
    for w in layout["words"]
]
code, data = post("/api/games", {
    "title": "My Valentine Puzzle",
    "password": "love2026",
    "victory_message": "I love you forever!",
    "selected_layout": selected,
})
assert code == 201
game_id = data["game_id"]
print(f"[PASS] 3. Game created: {game_id}")

# 4. Play page loads
code, html = get(f"/play/{game_id}")
assert code == 200 and "Solve" in html
print("[PASS] 4. Play page loads")

# 5. Fetch game (no secrets)
code, data = get_json(f"/api/games/{game_id}")
assert code == 200
assert data["title"] == "My Valentine Puzzle"
assert data["times_solved"] == 0
for w in data["words"]:
    assert "word" not in w, "Answer leaked!"
    assert "length" in w
    assert "hint" in w
print(f"[PASS] 5. Fetch game: {len(data['words'])} words, no answers leaked")

# 6. Wrong password
code, data = post(f"/api/games/{game_id}/verify", {"password": "wrongwrong"})
assert code == 403
print("[PASS] 6. Wrong password rejected")

# 7. Correct password -> get full words
code, data = post(f"/api/games/{game_id}/verify", {"password": "love2026"})
assert code == 200
assert len(data["words"]) > 0
assert all("word" in w for w in data["words"])  # answers present
print(f"[PASS] 7. Correct password: {len(data['words'])} words unlocked")

# 8. Complete game -> victory message
code, data = post(f"/api/games/{game_id}/complete")
assert code == 200
assert data["victory_message"] == "I love you forever!"
assert data["times_solved"] == 1
print(f"[PASS] 8. Game completed: msg='{data['victory_message']}', solved={data['times_solved']}")

# 9. Verify solve count incremented
code, data = get_json(f"/api/games/{game_id}")
assert data["times_solved"] == 1
print(f"[PASS] 9. Solve count persisted: {data['times_solved']}")

# 10. Non-existent play page still serves HTML (client-side routing)
code, html = get("/play/nonexistent-id")
assert code == 200  # HTML served, JS handles the 404
print("[PASS] 10. Play page serves HTML for any game_id (client-side routing)")

print("\n=== All 10 full-flow tests passed! ===")
