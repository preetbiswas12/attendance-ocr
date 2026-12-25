"""Register endpoint tests for /monthly-summary and /ai-anomaly (OCR stubbed).

Run:  python backend/tests/test_register_endpoints.py

Covers parsing, debar threshold, anomaly classification, malformed-row
recovery (the next student must not be skipped), error paths, and cleanup.
"""
import importlib.util
import io
import os
import sys
import tempfile
import types

import cv2
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
os.chdir(tempfile.mkdtemp())  # keep generated files out of the repo

OCR_ROWS = []

easyocr_stub = types.ModuleType("easyocr")


class _Reader:
    def __init__(self, langs, **kw):
        pass

    def readtext(self, path, detail=1, paragraph=False):
        return list(OCR_ROWS)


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

ok, buf = cv2.imencode(".png", np.full((60, 60, 3), 255, np.uint8))
png = buf.tobytes()


def post(path, payload, filename="register.png", extra=None):
    data = {"file": (io.BytesIO(payload), filename)}
    data.update(extra or {})
    return client.post(path, data=data, content_type="multipart/form-data")


# 1. /monthly-summary parses rows and applies the debar threshold
OCR_ROWS[:] = [
    "101", "Amit Kumar", "16/20",
    "102", "Sara Singh", "18/20",
    "103", "Rahul Verma", "12/20",
]
res = post("/monthly-summary", png, extra={"debarPercent": "75"})
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success" and body["detected"] == 3, body
assert [(r["roll"], r["percent"], r["status"]) for r in body["results"]] == [
    ("101", 80.0, "OK"),
    ("102", 90.0, "OK"),
    ("103", 60.0, "Debarred"),
], body
print("1. monthly-summary rows    -> 3 parsed, threshold applied")

# 2. a malformed row must not swallow the valid student below it
OCR_ROWS[:] = ["101", "Amit Kumar", "102", "Sara Singh", "18/20"]
body = post("/monthly-summary", png, extra={"debarPercent": "75"}).get_json()
assert body["status"] == "success", body
assert [r["roll"] for r in body["results"]] == ["102"], body
assert body["results"][0]["percent"] == 90.0, body
print("2. monthly malformed row   -> skipped 101, kept 102")

# 3. bad debarPercent -> 400
res = post("/monthly-summary", png, extra={"debarPercent": "abc"})
assert res.status_code == 400 and "Debar percent" in res.get_json()["error"]
print("3. bad debarPercent        -> 400")

# 4. corrupt image -> 400 fail
res = post("/monthly-summary", b"not an image", extra={"debarPercent": "75"})
assert res.status_code == 400 and res.get_json()["status"] == "fail"
print("4. corrupt register        -> 400")

# 5. no parseable rows -> status fail (HTTP 200)
OCR_ROWS[:] = []
res = post("/monthly-summary", png, extra={"debarPercent": "75"})
assert res.status_code == 200 and res.get_json()["status"] == "fail"
print("5. empty register          -> status fail")

# 6. /ai-anomaly classifies all four attendance bands
OCR_ROWS[:] = [
    "201", "Asha Rao", "P", "P", "10/20",   # 50%  -> Medical Case
    "202", "Bina Das", "E", "65/100",       # 65%  -> Participation Case
    "203", "Chetan Jain", "72/100",         # 72%  -> Low Attendance
    "204", "Divya Nair", "80/100",          # 80%  -> Normal
]
res = post("/ai-anomaly", png)
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success", body
got = [(s["roll"], s["percent"], s["anomaly"]) for s in body["students"]]
assert got == [
    ("201", 50.0, "Medical Case"),
    ("202", 65.0, "Participation Case"),
    ("203", 72.0, "Low Attendance"),
    ("204", 80.0, "Normal"),
], got
assert "Total students: 4" in body["analysis"]
assert "Medical cases (<=60%): 1" in body["analysis"]
assert "Participation cases (60-70%): 1" in body["analysis"]
assert "Low attendance (70-74.99%): 1" in body["analysis"]
assert "Regular students (>=75%): 1" in body["analysis"]
print("6. ai-anomaly bands        -> all 4 classifications correct")

# 7. malformed row regression for /ai-anomaly
OCR_ROWS[:] = ["301", "Esha Kapoor", "302", "Farhan Ali", "15/20"]
body = post("/ai-anomaly", png).get_json()
assert body["status"] == "success", body
assert [(s["roll"], s["anomaly"]) for s in body["students"]] == [
    ("302", "Normal")
], body
print("7. anomaly malformed row   -> skipped 301, kept 302")

# 8. anomaly missing file / corrupt image
res = client.post("/ai-anomaly", data={}, content_type="multipart/form-data")
assert res.status_code == 400 and "error" in res.get_json()
res = post("/ai-anomaly", b"not an image")
assert res.status_code == 400 and res.get_json()["status"] == "fail"
print("8. anomaly error paths     -> 400")

# 9. no leftover files in uploads/
leftovers = os.listdir(app.UPLOAD_DIR) if os.path.isdir(app.UPLOAD_DIR) else []
assert not leftovers, f"temp files leaked: {leftovers}"
print("9. uploads/ clean          -> after all requests")

print("\nALL REGISTER ENDPOINT CHECKS PASSED")
