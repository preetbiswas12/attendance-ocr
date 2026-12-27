"""Tests for /detect-lines and browser OCR `lines` payloads.

Run:  python backend/tests/test_detect_lines_endpoint.py

Covers the text-line detector contract, OCR-line parsing with TrOCR-style
artifacts (stray brackets, dropped slashes) and the clear error when neither
lines nor a server OCR fallback is available.
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import types

import cv2
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
os.chdir(tempfile.mkdtemp())  # keep generated files out of the repo

easyocr_stub = types.ModuleType("easyocr")


class _Reader:
    def __init__(self, langs, **kw):
        pass

    def readtext(self, path, detail=1, paragraph=False):
        raise AssertionError("server OCR fallback should not be called")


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

# Synthetic sheet with three horizontal text lines.
sheet = np.full((400, 600, 3), 255, np.uint8)
for i, name in enumerate(["Amit Kumar", "Sara Singh", "Rahul Verma"]):
    y = 90 + i * 100
    cv2.putText(sheet, name, (60, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    if i != 1:
        cv2.circle(sheet, (430, y - 25), 5, (0, 0, 0), -1)
ok, buf = cv2.imencode(".png", sheet)
png = buf.tobytes()


def post(path, payload=None, data_extra=None, filename="sheet.png"):
    data = {}
    if payload is not None:
        data["file"] = (io.BytesIO(payload), filename)
    data.update(data_extra or {})
    return client.post(path, data=data, content_type="multipart/form-data")


def lines_payload(items):
    return {"lines": json.dumps(items)}


# 1. /detect-lines returns boxes inside the image
res = post("/detect-lines", png)
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success", body
assert body["width"] == 600 and body["height"] == 400, body
assert len(body["lines"]) >= 3, body
for item in body["lines"]:
    x1, y1, x2, y2 = item["box"]
    assert 0 <= x1 < x2 < 600 and 0 <= y1 < y2 < 400, item
print(f"1. detect-lines            -> {len(body['lines'])} boxes in bounds")

# 2. /detect-lines error paths
res = post("/detect-lines", b"not an image")
assert res.status_code == 400 and res.get_json()["status"] == "fail"
res = post("/detect-lines")
assert res.status_code == 400 and "error" in res.get_json()
blank = cv2.imencode(".png", np.full((200, 300, 3), 255, np.uint8))[1].tobytes()
res = post("/detect-lines", blank)
assert res.status_code == 200 and res.get_json()["status"] == "fail"
print("2. detect-lines errors     -> corrupt/missing/blank handled")

# 3. /upload with browser OCR lines (no server OCR)
lines = [
    {"text": "( Amit Kumar", "box": [60, 60, 300, 100], "conf": 0.9},
    {"text": "Sara Singh", "box": [60, 160, 300, 200], "conf": 0.9},
    {"text": "I Rahul Verma!", "box": [60, 260, 310, 300], "conf": 0.9},
]
res = post("/upload", png, lines_payload(lines))
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success", body
assert [s["name"] for s in body["students"]] == [
    "Amit Kumar", "Sara Singh", "Rahul Verma"
], body
assert [s["present"] for s in body["students"]] == [True, False, True], body
print("3. /upload with lines      -> names cleaned, present/absent correct")

# 4. /roster with browser OCR lines filters headers and cleans noise
lines = [
    {"text": "Student Name", "box": [60, 10, 300, 50], "conf": 0.9},
    {"text": "( Amit Kumar )", "box": [60, 90, 300, 130], "conf": 0.9},
    {"text": "Sara Singh", "box": [60, 190, 300, 230], "conf": 0.9},
    {"text": "Rahul Verma", "box": [60, 290, 300, 330], "conf": 0.9},
]
res = post("/roster", png, lines_payload(lines))
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success", body
assert body["names"] == ["Amit Kumar", "Sara Singh", "Rahul Verma"], body
print("4. /roster with lines      -> headers filtered, names cleaned")

# 5. /monthly-summary normalizes TrOCR artifacts (brackets, dropped slashes)
register_lines = [
    {"text": "Demo Register", "box": [200, 10, 500, 50]},
    {"text": "Roll", "box": [30, 90, 140, 140]},
    {"text": "Name", "box": [160, 90, 400, 140]},
    {"text": "Total", "box": [850, 90, 970, 140]},
    {"text": "( 101", "box": [30, 160, 140, 210]},
    {"text": "Amit Kumar", "box": [160, 160, 400, 210]},
    {"text": "610", "box": [850, 160, 970, 210]},
    {"text": "102", "box": [30, 230, 140, 280]},
    {"text": "Sara Singh", "box": [160, 230, 400, 280]},
    {"text": "9/10", "box": [850, 230, 970, 280]},
    {"text": "108", "box": [30, 300, 140, 350]},
    {"text": "Kiran Gupta", "box": [160, 300, 400, 350]},
    {"text": "4110", "box": [850, 300, 970, 350]},
    {"text": "L 110", "box": [30, 370, 140, 420]},
    {"text": "Ananya Rai", "box": [160, 370, 400, 420]},
    {"text": "8/10", "box": [850, 370, 970, 420]},
]
res = post("/monthly-summary", png, lines_payload(register_lines))
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success", body
assert [(r["roll"], r["name"], r["percent"], r["status"]) for r in body["results"]] == [
    ("101", "Amit Kumar", 60.0, "Debarred"),
    ("102", "Sara Singh", 90.0, "OK"),
    ("108", "Kiran Gupta", 40.0, "Debarred"),
    ("110", "Ananya Rai", 80.0, "OK"),
], body
print("5. /monthly-summary lines  -> 4 rows, artifacts normalized")

# 6. /ai-anomaly uses the same normalized rows
res = post("/ai-anomaly", png, lines_payload(register_lines))
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success" and len(body["students"]) == 4, body
by_roll = {s["roll"]: s for s in body["students"]}
assert by_roll["101"]["anomaly"] == "Medical Case", body
assert by_roll["102"]["anomaly"] == "Normal", body
assert by_roll["110"]["anomaly"] == "Normal", body
print("6. /ai-anomaly lines       -> rows parsed + classified")

# 7. malformed lines field -> 400 on every lines-aware endpoint
for path in ("/upload", "/roster", "/monthly-summary", "/ai-anomaly"):
    res = post(path, png, {"lines": "{not json"})
    assert res.status_code == 400, (path, res.status_code)
    assert res.get_json()["status"] == "fail", path
    res = post(path, png, {"lines": json.dumps([{"text": "x", "box": [1]}] )})
    assert res.status_code == 400, (path, res.status_code)
print("7. malformed lines         -> 400 on all endpoints")

# 8. without lines and without server OCR -> clear 400 (not a 500)
app.easyocr = None
app._reader = None
res = post("/upload", png)
assert res.status_code == 400, res.status_code
body = res.get_json()
assert body["status"] == "fail" and "browser OCR" in body["error"], body
print("8. no lines + no EasyOCR   -> clear error")

# 9. uploads/ clean
leftovers = os.listdir(app.UPLOAD_DIR) if os.path.isdir(app.UPLOAD_DIR) else []
assert not leftovers, f"temp files leaked: {leftovers}"
print("9. uploads/ clean          -> after all requests")

print("\nALL DETECT-LINES / OCR LINES CHECKS PASSED")
