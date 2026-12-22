"""Generate the demo signature sheet, then verify the detector on it.

Run:  python backend/tests/make_demo_sheet.py

Writes "3 Signature Sheet.png" to the project root (next to the other sample
images) and asserts the detector agrees with what the sheet says.
"""
import importlib.util
import math
import os
import random
import sys
import tempfile
import types

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(ROOT, "3 Signature Sheet.png")
os.chdir(tempfile.mkdtemp())  # keep generated files out of the repo

INK = (28, 54, 140)   # blue pen
DARK = (25, 25, 30)   # black pen
GREY = (140, 140, 150)

W, H = 1000, 1250
img = Image.new("RGB", (W, H), (252, 251, 248))
draw = ImageDraw.Draw(img)

f_title = ImageFont.truetype(r"C:\Windows\Fonts\calibriz.ttf", 44)
f_sub = ImageFont.truetype(r"C:\Windows\Fonts\calibri.ttf", 28)
f_name = ImageFont.truetype(r"C:\Windows\Fonts\Inkfree.ttf", 40)
f_head = ImageFont.truetype(r"C:\Windows\Fonts\calibriz.ttf", 30)

draw.text((70, 55), "Class 10  \u00b7  Section A", font=f_title, fill=DARK)
draw.text((70, 120), "Daily Attendance  \u00b7  22 December 2026", font=f_sub, fill=(90, 90, 100))
draw.text((70, 205), "Student Name", font=f_head, fill=GREY)
draw.text((620, 205), "Signature", font=f_head, fill=GREY)

# (name, mark) — mark=None means the student did not sign
names = [
    ("Amit Kumar", "scribble"),
    ("Sara Singh", None),
    ("Rahul Verma", "loop"),
    ("Priya Patel", "dot"),
    ("Anil Yadav", None),
    ("Neha Sharma", "scribble"),
    ("Vivek Mishra", None),
    ("Ananya Rai", "tick"),
]
ROW_H, TOP = 118, 275
name_boxes = []

for i, (name, kind) in enumerate(names):
    y = TOP + i * ROW_H
    draw.text((75, y), name, font=f_name, fill=DARK)
    name_boxes.append(draw.textbbox((75, y), name, font=f_name))

    sx, sy = 620, y + 45
    rnd = random.Random(i * 7 + 3)
    if kind == "scribble":
        pts = []
        for k in range(30):
            t = k / 29
            pts.append((
                sx + t * 300,
                sy - 30 + math.sin(t * math.pi * 3.2) * 26 + rnd.uniform(-3, 3) + t * 18,
            ))
        draw.line(pts, fill=INK, width=3, joint="curve")
        draw.line([(sx + 180, sy + 14), (sx + 305, sy - 18)], fill=INK, width=2)
    elif kind == "loop":
        pts = []
        for k in range(40):
            a = k / 39 * math.pi * 4
            pts.append((sx + 60 + k * 5.5 + math.cos(a) * 22, sy + math.sin(a) * 24))
        draw.line(pts, fill=INK, width=3, joint="curve")
    elif kind == "dot":
        draw.ellipse([sx + 40, sy - 6, sx + 52, sy + 6], fill=INK)
        draw.line([(sx + 90, sy + 4), (sx + 150, sy - 10)], fill=INK, width=3)
    elif kind == "tick":
        draw.line([(sx + 30, sy), (sx + 55, sy + 24), (sx + 105, sy - 34)], fill=INK, width=4, joint="curve")
        draw.line([(sx + 130, sy - 10), (sx + 240, sy + 8)], fill=INK, width=2)

# subtle paper texture so the sheet is not a flat white rectangle
noise = np.random.default_rng(7).normal(0, 3.0, (H, W, 1)).astype(np.int16)
arr = np.clip(np.asarray(img).astype(np.int16) + noise, 0, 255).astype(np.uint8)
Image.fromarray(arr).filter(ImageFilter.GaussianBlur(0.4)).save(OUT)
print("wrote", OUT)

# ------------------------------------------------- verify the detector on it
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

# simulate EasyOCR: tight boxes around the column header and each drawn name
OCR_ROWS = [([[70, 205], [300, 205], [300, 240], [70, 240]], "Student Name", 0.97)]
for bbox, (name, _) in zip(name_boxes, names):
    OCR_ROWS.append((
        [[bbox[0], bbox[1]], [bbox[2], bbox[1]], [bbox[2], bbox[3]], [bbox[0], bbox[3]]],
        name, 0.95,
    ))

proc = app.preprocess_image(OUT)
result = app.detect_signatures(proc, OUT, side="right")
app._cleanup(proc)

expected = {n: (mark is not None) for n, mark in names}
got = {s["name"]: s["present"] for s in result["students"]}
print()
for s in result["students"]:
    want = "present" if expected[s["name"]] else "absent"
    mark = "present" if s["present"] else "absent"
    print(f"  {'OK ' if want == mark else '!! '}{s['name']:<14} detected={mark:<8} "
          f"(sheet says {want})  marks={s['marks']}")
assert got == expected, (got, expected)
print("\nDETECTOR MATCHES THE SHEET")
