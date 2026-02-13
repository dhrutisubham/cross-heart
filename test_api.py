"""Quick smoke test for the crossword API."""
import json
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8000"


def post(words, **kw):
    body = {"words": words, **kw}
    req = urllib.request.Request(
        f"{BASE}/api/generate",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        resp = urllib.request.urlopen(req)
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# 1. Happy path
code, data = post(["LOVE", "HEART", "CHOCOLATE", "ROMANCE", "DATE", "KISS", "CUPID"])
assert code == 200, f"Expected 200, got {code}"
assert data["status"] == "success"
assert data["total_layouts"] > 0
print(f"[PASS] Happy path: {data['total_layouts']} layouts generated")

# 2. Single word -> 422
code, data = post(["HELLO"])
assert code == 422, f"Expected 422, got {code}"
print(f"[PASS] Single word rejected: {code}")

# 3. No intersections -> 400
code, data = post(["AAA", "BBB"])
assert code == 400, f"Expected 400, got {code}"
print(f"[PASS] No intersections: {data['detail']}")

# 4. Duplicates removed
code, data = post(["LOVE", "love", "HEART"])
assert code == 200
words_in_layout = [w["word"] for w in data["layouts"][0]["words"]]
assert "LOVE" in words_in_layout
print(f"[PASS] Duplicates handled: {words_in_layout}")

# 5. Non-alpha rejected
code, data = post(["HE!!O", "WORLD"])
assert code == 422, f"Expected 422, got {code}"
print(f"[PASS] Non-alpha rejected: {code}")

print("\nAll tests passed!")
