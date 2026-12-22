"""Signature-detection geometry tests (OCR is stubbed).

Run:  python backend/tests/test_signature_detection.py

EasyOCR and flask_cors are replaced with stubs before app.py is imported, so
these run in seconds with no PyTorch download and no model loading.
"""
import importlib.util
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

# ---------------------------------------------------------------- test sheet
# 800x600: centred header, three names at x=60, marks beside two of them.
W, H = 800, 600
img = np.full((H, W, 3), 255, np.uint8)
cv2.putText(img, "Demo Register", (260, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)

rows = [
    ("Amit Kumar", 120, "dot"),       # present: a single dot
    ("Sara Singh", 220, None),        # absent: nothing beside the name
    ("Rahul Verma", 320, "scribble"), # present: a scribble
]
for name, y, kind in rows:
    cv2.putText(img, name, (60, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    if kind == "dot":
        cv2.circle(img, (520, y - 25), 5, (0, 0, 0), -1)
    elif kind == "scribble":
        cv2.polylines(
            img,
            [np.array([[500, y - 30], [540, y - 10], [580, y - 32]])],
            False, (0, 0, 0), 2,
        )

# a signature that OCR reads as junk text, far right of the name column
cv2.putText(img, "Amit", (560, 320), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)

os.makedirs("work", exist_ok=True)
orig = os.path.join("work", "_test_orig.png")
cv2.imwrite(orig, img)

proc = app.preprocess_image(orig)
assert proc and proc != orig, "preprocess failed or collided with source path"
assert proc.endswith("_processed.png"), proc


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


# header + three names + one signature read as a word
OCR_ROWS[:] = [
    (box(260, 10, 660, 50), "Demo Register", 0.99),  # centred header -> filtered
    (box(60, 90, 330, 130), "Amit Kumar", 0.95),
    (box(60, 190, 330, 230), "Sara Singh", 0.94),
    (box(60, 290, 340, 330), "Rahul Verma", 0.93),
    (box(560, 295, 660, 330), "Amit", 0.40),          # merged into the line above
]

result = app.detect_signatures(proc, orig, side="right")
assert result, "no names detected"

print("detected students:")
for s in result["students"]:
    print(f"  {s['name']:<14} present={s['present']}  marks={s['marks']}  ink={s['ink']}")

got = {s["name"]: s["present"] for s in result["students"]}
assert list(got) == ["Amit Kumar", "Sara Singh", "Rahul Verma"], got
assert got["Amit Kumar"] is True, "dot should count as present"
assert got["Sara Singh"] is False, "empty cell should be absent"
assert got["Rahul Verma"] is True, "scribble should count as present"
assert result["overlay"].startswith("data:image/jpeg;base64,"), "missing overlay"

# side=both must union both zones without counting the name's own ink
both = app.detect_signatures(proc, orig, side="both")
assert {s["name"]: s["present"] for s in both["students"]} == got

# side=left finds nothing: the names start at x=60, nothing is written left of them
left = app.detect_signatures(proc, orig, side="left")
assert {s["name"]: s["present"] for s in left["students"]} == {
    "Amit Kumar": False, "Sara Singh": False, "Rahul Verma": False
}

# ------------------------------------------------- filename safety, .jpeg fix
class FakeFile:
    filename = "../../evil.jpg"

    def save(self, p):
        self.saved = p


path = app._save_upload(FakeFile())
assert os.path.dirname(path) == app.UPLOAD_DIR and ".." not in os.path.basename(path), path
assert app._processed_path("uploads/abc.jpeg").endswith("abc_processed.jpeg")
assert app._processed_path("a.jpg.b.jpg").endswith("a.jpg.b_processed.jpg")

# header words never become phantom students
assert not app._is_name("Student Name")
assert not app._is_name("Roll No")
assert app._is_name("Anil Yadav")

app._cleanup(orig, proc, path)
print("\nALL SIGNATURE CHECKS PASSED")
