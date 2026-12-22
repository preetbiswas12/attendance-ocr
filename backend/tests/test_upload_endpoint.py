"""End-to-end /upload endpoint tests (OCR is stubbed).

Run:  python backend/tests/test_upload_endpoint.py

Covers the contract the React app depends on, plus the error paths:
happy path (.jpeg filename), missing file, corrupt file, bad side value,
no readable names, and temp-file cleanup.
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


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


# 600x400 sheet: three names at x=60, dots beside the first and third
img = np.full((400, 600, 3), 255, np.uint8)
for i, name in enumerate(["Amit Kumar", "Sara Singh", "Rahul Verma"]):
    y = 90 + i * 100
    cv2.putText(img, name, (60, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    if i != 1:
        cv2.circle(img, (420, y - 25), 5, (0, 0, 0), -1)

OCR_ROWS[:] = [
    (box(60, 60, 300, 100), "Amit Kumar", 0.95),
    (box(60, 160, 300, 200), "Sara Singh", 0.94),
    (box(60, 260, 310, 300), "Rahul Verma", 0.93),
]

ok, buf = cv2.imencode(".png", img)
png = buf.tobytes()
ok, buf = cv2.imencode(".jpg", img)
jpg = buf.tobytes()


def upload(payload_bytes, filename, extra=None):
    data = {"file": (io.BytesIO(payload_bytes), filename)}
    data.update(extra or {})
    return client.post("/upload", data=data, content_type="multipart/form-data")


# 1. happy path with a .jpeg filename (the old crash case)
res = upload(jpg, "attendance.jpeg", {"side": "right"})
assert res.status_code == 200, res.status_code
body = res.get_json()
assert body["status"] == "success", body
assert body["presentCount"] == 2 and body["totalCount"] == 3, body
assert [s["name"] for s in body["students"]] == ["Amit Kumar", "Sara Singh", "Rahul Verma"]
assert [s["present"] for s in body["students"]] == [True, False, True]
assert body["overlay"].startswith("data:image/jpeg;base64,")
print(f"1. .jpeg upload            -> {body['presentCount']}/{body['totalCount']} present")

# 2. no file part
res = client.post("/upload", data={}, content_type="multipart/form-data")
assert res.status_code == 400 and "error" in res.get_json()
print(f"2. missing file            -> {res.status_code} {res.get_json()}")

# 3. corrupt / non-image payload
res = upload(b"not an image at all", "sheet.png")
assert res.status_code == 400 and res.get_json()["status"] == "fail"
print(f"3. corrupt file            -> {res.status_code} {res.get_json()}")

# 4. unsupported side value falls back to 'right'
res = upload(png, "sheet.png", {"side": "diagonal"})
assert res.status_code == 200 and res.get_json()["status"] == "success"
print("4. bad side value          -> falls back to 'right'")

# 5. image with no readable names
OCR_ROWS[:] = []
res = upload(png, "sheet.png")
assert res.status_code == 200 and res.get_json()["status"] == "fail"
assert "names" in res.get_json()["error"]
print(f"5. no names                -> {res.get_json()['error'][:52]}...")

# 6. no leftover files in uploads/
leftovers = os.listdir(app.UPLOAD_DIR) if os.path.isdir(app.UPLOAD_DIR) else []
assert not leftovers, f"temp files leaked: {leftovers}"
print("6. uploads/ clean          -> after all requests")

# 7. side=left: nothing is written left of the names
OCR_ROWS[:] = [
    (box(60, 60, 300, 100), "Amit Kumar", 0.95),
    (box(60, 160, 300, 200), "Sara Singh", 0.94),
    (box(60, 260, 310, 300), "Rahul Verma", 0.93),
]
res = upload(png, "sheet.png", {"side": "left"})
body = res.get_json()
assert body["status"] == "success" and body["presentCount"] == 0, body
print(f"7. side=left               -> {body['presentCount']} present (as expected)")

# 8. oversized upload is rejected by MAX_CONTENT_LENGTH
big = b"\xff" * (17 * 1024 * 1024)
res = upload(big, "huge.png")
assert res.status_code == 413, res.status_code
print(f"8. 17 MB upload            -> {res.status_code} rejected")

print("\nALL ENDPOINT CHECKS PASSED")
