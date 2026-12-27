"""Tests for /health and /master-sessions persistence (SQLite fallback).

Run:  python backend/tests/test_master_sessions_endpoint.py
"""
import importlib.util
import os
import sys
import tempfile
import types

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
os.chdir(tempfile.mkdtemp())  # keep the fallback sqlite db out of the repo

easyocr_stub = types.ModuleType("easyocr")


class _Reader:
    def __init__(self, langs, **kw):
        pass

    def readtext(self, path, detail=1, paragraph=False):
        return []


easyocr_stub.Reader = _Reader
sys.modules["easyocr"] = easyocr_stub

cors_stub = types.ModuleType("flask_cors")
cors_stub.CORS = lambda *a, **k: None
sys.modules["flask_cors"] = cors_stub

spec = importlib.util.spec_from_file_location(
    "attapp", os.path.join(ROOT, "backend", "app.py")
)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
app.app.config["TESTING"] = True
client = app.app.test_client()

SID = "sess_test_12345"
session = {
    "title": "5-Day Seminar",
    "startDate": "2026-12-28",
    "numDays": 5,
    "side": "right",
    "roster": [{"id": "s1", "name": "Amit Kumar"}],
    "days": {},
    "createdAt": "2026-12-25T10:00:00.000Z",
}

# 1. health
res = client.get("/health")
assert res.status_code == 200, res.status_code
assert res.get_json()["status"] == "ok", res.get_json()
print("1. health                  -> ok")

# 2. PUT creates, GET returns it
res = client.put(f"/master-sessions/{SID}", json=session)
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success" and body["id"] == SID and body["updatedAt"], body

res = client.get(f"/master-sessions/{SID}")
assert res.status_code == 200, res.status_code
loaded = res.get_json()["session"]
assert loaded["title"] == "5-Day Seminar", loaded
assert loaded["roster"] == session["roster"], loaded
assert loaded["id"] == SID, loaded
print("2. create + load session   -> persisted")

# 3. PUT updates existing session
session["days"] = {"2026-12-28": {"present": {"s1": True}}}
res = client.put(f"/master-sessions/{SID}", json=session)
assert res.status_code == 200, res.status_code
loaded = client.get(f"/master-sessions/{SID}").get_json()["session"]
assert loaded["days"]["2026-12-28"]["present"]["s1"] is True, loaded
print("3. update session          -> days saved")

# 4. unknown session -> 404
res = client.get("/master-sessions/sess_missing_999")
assert res.status_code == 404 and res.get_json()["status"] == "fail"
print("4. unknown session         -> 404")

# 5. invalid id and bad payload -> 400
res = client.get("/master-sessions/bad id")
assert res.status_code == 400
res = client.put(f"/master-sessions/{SID}", json={"title": "no roster"})
assert res.status_code == 400
res = client.put(f"/master-sessions/{SID}", data="not-json", content_type="text/plain")
assert res.status_code == 400
print("5. bad id / bad payload    -> 400")

# 6. DELETE then GET -> 404
res = client.delete(f"/master-sessions/{SID}")
assert res.status_code == 200 and res.get_json()["status"] == "success"
res = client.get(f"/master-sessions/{SID}")
assert res.status_code == 404
print("6. delete session          -> removed")

print("\nALL MASTER SESSION CHECKS PASSED")
