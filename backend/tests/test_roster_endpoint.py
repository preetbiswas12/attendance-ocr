"""Tests for the /roster endpoint (OCR is stubbed).

Run:  python backend/tests/test_roster_endpoint.py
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


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def upload(payload, filename="roster.png"):
    return client.post(
        "/roster",
        data={"file": (io.BytesIO(payload), filename)},
        content_type="multipart/form-data",
    )


# 1. happy path: names returned top-to-bottom, headers filtered
OCR_ROWS[:] = [
    (box(260, 10, 660, 50), "Student Name", 0.99),
    (box(60, 90, 330, 130), "Amit Kumar", 0.95),
    (box(60, 190, 330, 230), "Sara Singh", 0.94),
    (box(60, 290, 340, 330), "Rahul Verma", 0.93),
]
res = upload(png)
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success", body
assert body["names"] == ["Amit Kumar", "Sara Singh", "Rahul Verma"], body
assert body["count"] == 3, body
print("1. roster extract          -> 3 names, header filtered")

# 2. no names -> status fail (HTTP 200)
OCR_ROWS[:] = []
res = upload(png)
assert res.status_code == 200 and res.get_json()["status"] == "fail"
print("2. empty roster            -> status fail")

# 3. missing file -> 400
res = client.post("/roster", data={}, content_type="multipart/form-data")
assert res.status_code == 400 and "error" in res.get_json()
print("3. missing file            -> 400")

# 4. corrupt image -> 400 fail
res = upload(b"not an image")
assert res.status_code == 400 and res.get_json()["status"] == "fail"
print("4. corrupt roster          -> 400")

# 5. no leftover files in uploads/
leftovers = os.listdir(app.UPLOAD_DIR) if os.path.isdir(app.UPLOAD_DIR) else []
assert not leftovers, f"temp files leaked: {leftovers}"
print("5. uploads/ clean          -> after all requests")

print("\nALL ROSTER ENDPOINT CHECKS PASSED")
