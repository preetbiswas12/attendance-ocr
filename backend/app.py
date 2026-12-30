# =================== IMPORTS & INITIALIZATION ===================
import base64
import json
import logging
import os
import re
import sys
import threading
import uuid

import cv2
import numpy as np
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

try:
    import fitz
except Exception:  # pragma: no cover - optional PDF support
    fitz = None

try:
    import easyocr
except Exception:  # pragma: no cover - optional server-side fallback
    easyocr = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db import (  # noqa: E402
    backend_name,
    delete_master_session,
    load_master_session,
    save_master_session,
)
from schedule_parser import parse_schedule_file  # noqa: E402

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("regisai")

# =================== FLASK APP & OCR SETUP ===================
app = Flask(__name__, static_folder=None)
CORS(app, resources={r"/*": {"origins": "*"}})
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024  # 32 MB upload cap

_reader = None
_reader_lock = threading.Lock()


def get_reader():
    """Load the optional EasyOCR fallback lazily.

    The app defaults to browser OCR (TrOCR via Transformers.js) and only uses
    this when a request omits OCR lines AND easyocr is installed locally.
    """
    global _reader
    if easyocr is None:
        raise RuntimeError(
            "Server OCR is not installed. Send browser OCR lines with the request."
        )
    if _reader is None:
        with _reader_lock:
            if _reader is None:
                _reader = easyocr.Reader(['en'])
    return _reader


UPLOAD_DIR = "uploads"
FRONTEND_BUILD_DIR = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build")
)

# =================== SIGNATURE DETECTION TUNING ===================
# A cell counts as "present" when the ink beside the name reaches either
# threshold. Both are deliberately tiny: a dot, tick or initials all count.
MIN_MARK_INK = 30     # total non-grid, non-printed ink pixels in the signature cell
MIN_MARK_BLOB = 10    # ...or a single connected blob at least this big
MIN_NAME_CONF = 0.35  # OCR confidence required to accept a line as a name
NAME_STOPWORDS = {
    "name", "names", "student", "students", "signature", "sign", "signed",
    "initials", "roll", "no", "date", "day", "month", "attendance", "remarks",
    "present", "absent", "total", "sno", "sl", "sr", "serial", "reg", "regno",
    "class", "section", "daily", "sheet", "list", "roster", "register",
    "subject", "department", "dept", "branch", "year", "sem", "semester",
    "period", "topic", "faculty", "teacher", "page", "event", "seminar",
    "workshop", "session", "january", "february", "march", "april", "may",
    "june", "july", "august", "september", "october", "november", "december",
    "school", "center", "centre", "education", "engineering", "science",
    "sciences", "technology", "studies", "management", "business", "law",
    "commerce", "design", "nursing", "agriculture", "hospitality", "tourism",
    "computer", "applications", "artificial", "intelligence", "biosciences",
    "medical", "allied", "health", "basic", "liberal", "arts", "distance",
    "online", "skill", "skills", "entrepreneurship", "learning", "life",
    "long", "left", "uni", "university", "institute", "college",
}


# =================== UPLOAD / FILE HELPERS ===================
def _save_upload(file):
    """Store the upload under a server-generated name (no path traversal,
    no collisions between concurrent uploads)."""
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    suffix = os.path.splitext(file.filename)[1].lower() or ".jpg"
    if suffix not in (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"):
        suffix = ".jpg"
    path = os.path.join(UPLOAD_DIR, uuid.uuid4().hex + suffix)
    file.save(path)
    return path


def _processed_path(image_path):
    stem, ext = os.path.splitext(image_path)
    return f"{stem}_processed{ext or '.jpg'}"


def _cleanup(*paths):
    for path in paths:
        if not path:
            continue
        try:
            os.remove(path)
        except OSError:
            pass


# =================== IMAGE PREPROCESSING ===================
def _deskew_image(gray_or_bgr, binary_ink):
    """Rotate an image by -skew_angle so tilted phone photos become horizontal."""
    angle = _estimate_skew(binary_ink)
    if abs(angle) < 0.35 or abs(angle) > 15.0:
        return gray_or_bgr, 0.0
    h, w = gray_or_bgr.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    border = 255 if len(gray_or_bgr.shape) == 2 else (255, 255, 255)
    rotated = cv2.warpAffine(
        gray_or_bgr, matrix, (w, h),
        flags=cv2.INTER_LINEAR, borderValue=border,
    )
    return rotated, angle


def preprocess_image(image_path, processed_path=None):
    """Grayscale -> Gaussian blur -> adaptive threshold -> deskew.

    Returns the output path, or None when the file is not a readable image.
    """
    img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None
    img = cv2.GaussianBlur(img, (3, 3), 0)
    thresh = cv2.adaptiveThreshold(
        img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15
    )
    ink = ((cv2.bitwise_not(thresh) > 0).astype(np.uint8)) * 255
    clean = _extract_text_mask(ink)
    thresh, angle = _deskew_image(thresh, clean)
    if abs(angle) >= 0.35:
        # Also deskew the original image in-place? No, keep original untouched
        # and let _draw_overlay deskew by the same angle if needed.
        pass
    out = processed_path or _processed_path(image_path)
    cv2.imwrite(out, thresh)
    return out


# =================== OCR LINES (browser TrOCR) & TEXT-LINE DETECTOR ===================
def _parse_lines_field():
    """Read the optional ``lines`` form field sent by the browser OCR worker.

    Format: JSON list of {"text": str, "box": [x1, y1, x2, y2], "conf": 0..1}.
    Returns OCR rows shaped like EasyOCR output: (bbox_points, text, conf),
    or None when the field is absent. Raises ValueError on malformed input.
    """
    raw = request.form.get("lines")
    if raw is None or not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise ValueError("lines must be valid JSON.")
    if not isinstance(data, list):
        raise ValueError("lines must be a JSON list.")
    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        text = " ".join(str(item.get("text") or "").split())
        if not text:
            continue
        box = item.get("box") or item.get("bbox")
        try:
            if isinstance(box, dict):
                x1, y1 = float(box["xmin"]), float(box["ymin"])
                x2, y2 = float(box["xmax"]), float(box["ymax"])
            else:
                x1, y1, x2, y2 = (float(v) for v in box[:4])
            conf = float(item.get("conf", 0.9))
        except (KeyError, TypeError, ValueError):
            raise ValueError("Each line needs a text and a [x1, y1, x2, y2] box.")
        if x2 < x1:
            x1, x2 = x2, x1
        if y2 < y1:
            y1, y2 = y2, y1
        rows.append((
            [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
            text,
            max(0.0, min(conf, 1.0)),
        ))
    return rows


_TOKEN_EDGE_CHARS = "()[]{}<>\"'“”‘’.,;:!?*~`"
_EDGE_NOISE = {"i", "l", "|", "!", "1"}


def _clean_line_text(text):
    """Clean one OCR line for name extraction."""
    cleaned = " ".join(str(text or "").split()).strip(_TOKEN_EDGE_CHARS)
    words = cleaned.split()
    while words and words[0].lower() in _EDGE_NOISE and len(words[0]) == 1:
        words.pop(0)
    while words and words[-1].lower() in _EDGE_NOISE and len(words[-1]) == 1:
        words.pop()
    return " ".join(words).strip(_TOKEN_EDGE_CHARS)


def _extract_text_mask(binary):
    """Remove table grids and rule fragments, keeping text/signature blobs.

    The previous morphological opening left skewed/curved table borders in
    place on real scans, gluing every row into one band.  Connected-component
    filtering handles the same grid even when it is tilted or slightly warped:
    a table grid is one giant page-spanning component plus long thin rule
    fragments, while text lives in small compact components.
    """
    height, width = binary.shape[:2]
    num, labels, stats, _ = cv2.connectedComponentsWithStats(
        (binary > 0).astype(np.uint8), connectivity=8
    )
    keep = np.zeros_like(binary)
    thin = max(4, min(height, width) // 200)
    for idx in range(1, num):
        area = int(stats[idx, cv2.CC_STAT_AREA])
        bw = int(stats[idx, cv2.CC_STAT_WIDTH])
        bh = int(stats[idx, cv2.CC_STAT_HEIGHT])
        if area < 4:
            continue
        if bw > 0.55 * width or bh > 0.35 * height:
            continue
        if (bw >= 10 and bh <= thin) or (bh >= 10 and bw <= thin):
            continue
        keep[labels == idx] = 255
    return keep


def _estimate_skew(mask):
    """Estimate page skew in degrees from the cleaned text mask."""
    height, width = mask.shape[:2]
    if height < 40 or width < 40:
        return 0.0
    scale = 0.25
    small = cv2.resize(
        (mask > 0).astype(np.uint8),
        (max(1, int(width * scale)), max(1, int(height * scale))),
        interpolation=cv2.INTER_AREA,
    )
    small = (small > 0).astype(np.uint8)
    sh, sw = small.shape[:2]
    center = (sw / 2.0, sh / 2.0)

    def score(angle):
        mat = cv2.getRotationMatrix2D(center, float(angle), 1.0)
        rotated = cv2.warpAffine(
            small, mat, (sw, sh), flags=cv2.INTER_NEAREST, borderValue=0
        )
        profile = rotated.sum(axis=1).astype(np.float64)
        if profile.size < 2:
            return 0.0
        diff = np.diff(profile)
        return float(np.sum(diff * diff))

    best_angle, best_score = 0.0, score(0.0)
    for angle in np.arange(-4.0, 4.01, 0.5):
        value = score(angle)
        if value > best_score:
            best_score, best_angle = value, float(angle)
    coarse = best_angle
    for angle in np.arange(coarse - 0.45, coarse + 0.451, 0.1):
        value = score(angle)
        if value > best_score:
            best_score, best_angle = value, float(angle)
    # Tiny angles are just noise on already-straight synthetic sheets.
    if abs(best_angle) < 0.25:
        return 0.0
    return best_angle


def _row_bands(mask):
    """Find text-line y-bands in a cleaned (and optionally deskewed) mask.

    Dense printed tables have tall signatures and slight curvature that bridge
    rows in a full-width projection.  Projecting a narrow vertical slice
    instead keeps rows separate; the slice with the most clean bands supplies
    the row boundaries for the whole page.
    """
    height, width = mask.shape[:2]
    min_h = max(6, int(height * 0.005))
    max_h = max(min_h + 1, int(height * 0.18))
    gap_tol = max(2, int(height * 0.001))

    def bands_in(x0, x1):
        row_ink = (mask[:, x0:x1] > 0).sum(axis=1)
        row_on = row_ink >= 2
        raw_runs = []
        start = None
        for y in range(height):
            if row_on[y] and start is None:
                start = y
            elif not row_on[y] and start is not None:
                raw_runs.append((start, y))
                start = None
        if start is not None:
            raw_runs.append((start, height))
        merged = []
        for a, b in raw_runs:
            if merged and a - merged[-1][1] <= gap_tol:
                merged[-1] = (merged[-1][0], b)
            else:
                merged.append((a, b))
        result = []
        for a, b in merged:
            if b - a < min_h or b - a > max_h:
                continue
            if int((mask[a:b, x0:x1] > 0).sum()) < 10:
                continue
            result.append((a, b))
        return result

    best = []
    if width <= 0:
        return best
    for frac in (0.22, 0.35, 0.5, 1.0):
        win = max(32, int(width * frac))
        if win >= width:
            starts = [0]
        else:
            step = max(16, win // 3)
            starts = list(range(0, width - win + 1, step))
        for x0 in starts:
            candidate = bands_in(x0, x0 + win)
            if len(candidate) > len(best):
                best = candidate
    return best


def detect_text_lines(processed_path):
    """Lightweight text-line detector for browser TrOCR.

    Returns a list of {"box": [x1, y1, x2, y2]} crops (in original image
    pixels), one per horizontal line of text. Names and signature columns are
    split when separated by a clear horizontal gap, so TrOCR reads the name
    column without signature scribbles mixed in.
    """
    mask = cv2.imread(processed_path, cv2.IMREAD_GRAYSCALE)
    if mask is None:
        return None
    ink = cv2.bitwise_not(mask)
    height, width = ink.shape

    binary = ((ink > 0).astype(np.uint8)) * 255
    clean = _extract_text_mask(binary)

    # Real scans of wide tables are usually slightly rotated; deskew so text
    # rows line up across columns, then map boxes back to the uploaded image.
    clean = (clean > 0).astype(np.uint8) * 255
    angle = _estimate_skew(clean)
    matrix = None
    if abs(angle) >= 0.25:
        center = (width / 2.0, height / 2.0)
        matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
        clean = cv2.warpAffine(
            clean, matrix, (width, height),
            flags=cv2.INTER_NEAREST, borderValue=0,
        )
    inverse = cv2.invertAffineTransform(matrix) if matrix is not None else None

    bands = _row_bands(clean)
    lines = []
    for y1, y2 in bands:
        band_h = y2 - y1
        band = clean[y1:y2]
        col_ink = (band > 0).sum(axis=0)
        col_on = col_ink > 0

        # Group active columns into runs, then merge runs separated by only a
        # normal word space. Wider gaps (name | signature, table columns) split.
        col_runs = []
        cstart = None
        for x in range(width):
            if col_on[x] and cstart is None:
                cstart = x
            elif not col_on[x] and cstart is not None:
                col_runs.append((cstart, x))
                cstart = None
        if cstart is not None:
            col_runs.append((cstart, width))

        split_gap = max(8, int(band_h * 0.9))
        merged_segments = []
        for a, b in col_runs:
            if merged_segments and a - merged_segments[-1][1] <= split_gap:
                merged_segments[-1] = (merged_segments[-1][0], b)
            else:
                merged_segments.append((a, b))

        pad_x = max(4, int(band_h * 0.25))
        pad_y = max(3, int(band_h * 0.15))
        for a, b in merged_segments:
            if b - a < max(4, band_h // 4):
                continue
            # A blob narrower than it is tall is a bullet, slash or speck —
            # not a readable text line.
            if (b - a) < band_h:
                continue
            if int(col_ink[a:b].sum()) < max(8, band_h // 3):
                continue
            box_x1 = max(0, int(a - pad_x))
            box_x2 = min(width - 1, int(b + pad_x))
            box_y1 = max(0, int(y1 - pad_y))
            box_y2 = min(height - 1, int(y2 + pad_y))
            if box_x2 - box_x1 < 4:
                box_x1, box_x2 = max(0, int(a)), min(width - 1, int(b))
            if inverse is not None:
                corners = np.array([
                    [box_x1, box_y1, 1.0],
                    [box_x2, box_y1, 1.0],
                    [box_x2, box_y2, 1.0],
                    [box_x1, box_y2, 1.0],
                ])
                mapped = corners.dot(inverse.T)
                box_x1 = max(0, int(np.floor(mapped[:, 0].min())))
                box_y1 = max(0, int(np.floor(mapped[:, 1].min())))
                box_x2 = min(width - 1, int(np.ceil(mapped[:, 0].max())))
                box_y2 = min(height - 1, int(np.ceil(mapped[:, 1].max())))
            if box_x2 <= box_x1 or box_y2 <= box_y1:
                continue
            lines.append({"box": [box_x1, box_y1, box_x2, box_y2]})
            if len(lines) >= 200:
                return lines
    return lines


# =================== SIGNATURE DETECTION ===================
def _is_name(text):
    """Accept a line as a student name.

    Column headers ("Student Name", "Roll No", "Signature") are rejected by
    checking every word against NAME_STOPWORDS, so a header never turns into
    a phantom absent student.
    """
    t = _clean_line_text(text)
    if len(t) < 2:
        return False
    words = re.findall(r"[a-z]+", t.lower())
    if not words or any(w in NAME_STOPWORDS for w in words):
        return False
    letters = sum(c.isalpha() for c in t)
    digits = sum(c.isdigit() for c in t)
    return letters >= 2 and digits <= letters


def _collect_names(ocr_rows, width):
    """Turn raw OCR output into one entry per visual line of names.

    Signatures often get OCR'd as junk words too, so two filters run here:
    overlapping lines keep only the highest-confidence candidate, and lines
    far off the median x-start (headers, right-hand scribbles) are dropped.
    """
    cands = []
    for bbox, text, conf in ocr_rows:
        if conf < MIN_NAME_CONF or not _is_name(text):
            continue
        xs = [p[0] for p in bbox]
        ys = [p[1] for p in bbox]
        cleaned_text = _clean_line_text(text)
        if not cleaned_text:
            continue
        cands.append({
            "text": cleaned_text,
            "conf": float(conf),
            "xmin": min(xs), "xmax": max(xs),
            "ymin": min(ys), "ymax": max(ys),
        })
    if not cands:
        return []

    cands.sort(key=lambda c: (c["ymin"], -c["conf"]))
    lines = []
    for cand in cands:
        merged = False
        for idx, line in enumerate(lines):
            overlap = min(cand["ymax"], line["ymax"]) - max(cand["ymin"], line["ymin"])
            height = min(cand["ymax"] - cand["ymin"], line["ymax"] - line["ymin"])
            if height > 0 and overlap > 0.5 * height:
                if cand["conf"] > line["conf"]:
                    lines[idx] = cand
                merged = True
                break
        if not merged:
            lines.append(cand)

    if len(lines) >= 3:
        starts = sorted(l["xmin"] for l in lines)
        median = starts[len(starts) // 2]
        lines = [l for l in lines if abs(l["xmin"] - median) <= 0.25 * width]

    lines.sort(key=lambda l: l["ymin"])
    return lines


def _detect_table_row_lines(raw_ink):
    """Detect horizontal table ruling lines and return sorted y-coordinates.

    Uses a wide horizontal morphological opening so only true page/table
    lines survive, then merges adjacent rows of pixels into single y-positions.
    """
    height, width = raw_ink.shape[:2]
    kernel_w = max(40, width // 10)
    horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_w, 1))
    horiz = cv2.morphologyEx(raw_ink, cv2.MORPH_OPEN, horiz_kernel)
    row_sum = (horiz > 0).sum(axis=1)
    active_ys = np.where(row_sum >= max(40, int(width * 0.25)))[0]
    if not len(active_ys):
        return []
    lines = []
    group = [int(active_ys[0])]
    for y in active_ys[1:]:
        y = int(y)
        if y - group[-1] <= 6:
            group.append(y)
        else:
            lines.append(int(sum(group) / len(group)))
            group = [y]
    lines.append(int(sum(group) / len(group)))
    return lines


def _row_bounds(names, idx, height, row_lines=None):
    """Vertical band belonging to one name.

    When horizontal table ruling lines are detected above and below the name,
    use those exact line positions across the full width of the page.
    Otherwise (e.g. handwritten rows below the table), split halfway between
    consecutive name centres.
    """
    name = names[idx]
    centre = (name["ymin"] + name["ymax"]) / 2.0

    # Fallback bounds from neighbouring names
    fb_top = max(0, int(name["ymin"]) - 2)
    if idx + 1 < len(names):
        next_centre = (names[idx + 1]["ymin"] + names[idx + 1]["ymax"]) / 2.0
        fb_bottom = int((centre + next_centre) / 2.0)
        if fb_bottom - fb_top < 4:
            fb_bottom = int(names[idx + 1]["ymin"]) - 2
    else:
        fb_bottom = height
    if fb_bottom - fb_top < 4:
        fb_bottom = min(height, int(name["ymax"]) + 6)

    if not row_lines:
        return fb_top, fb_bottom

    above = [y for y in row_lines if y <= name["ymin"] + 4]
    below = [y for y in row_lines if y >= name["ymax"] - 4]
    top = fb_top
    bottom = fb_bottom
    name_h = max(12.0, name["ymax"] - name["ymin"])
    if above and (name["ymin"] - above[-1]) <= max(36.0, name_h * 2.5):
        top = max(0, above[-1] + 2)
    if below and (below[0] - name["ymax"]) <= max(36.0, name_h * 2.5):
        bottom = min(height, below[0] - 2)
    if bottom - top < 6:
        return fb_top, fb_bottom
    return top, bottom


def _infer_signature_left(names, ocr_rows, width):
    """Find the x-coordinate where the signature columns begin.

    Tables often have printed columns (e.g. School / Department / Remarks)
    between the student Name and the Signature column.  Using OCR headers
    ("Signature", "Session 1") or printed metadata lines lets us skip past
    those printed columns instead of mistaking printed text for signatures.
    """
    if not names or not ocr_rows:
        return 0
    name_xmax = sorted(n["xmax"] for n in names)[len(names) // 2]
    sig_header_xs = []
    meta_xmax = []
    for bbox, text, _conf in ocr_rows:
        xs = [p[0] for p in bbox]
        xmin, xmax = min(xs), max(xs)
        if xmin <= name_xmax:
            continue
        words = set(re.findall(r"[a-z]+", str(text or "").lower()))
        if words & {"signature", "signatures", "sign", "signed", "session"}:
            if xmin < 0.85 * width:
                sig_header_xs.append(xmin)
        elif xmax < 0.70 * width and (
            (words & NAME_STOPWORDS) or not _is_name(text)
        ):
            meta_xmax.append(xmax)
    if sig_header_xs:
        return max(0, int(min(sig_header_xs)) - 6)
    if meta_xmax:
        return min(int(0.75 * width), int(max(meta_xmax)) + 6)
    return 0


def _signature_zones(name, width, side, sig_left_floor=0):
    """Horizontal slices of the row that the signature is expected in.

    Returns an empty list when there is no usable space on the chosen side
    (e.g. the name runs off the edge of the page).
    """
    zones = []
    if side in ("right", "both"):
        left = max(int(name["xmax"]) + 4, int(sig_left_floor))
        zones.append((left, width))
    if side in ("left", "both"):
        zones.append((0, int(name["xmin"]) - 4))
    usable = []
    for left, right in zones:
        left, right = max(0, left), min(width, right)
        if right - left >= 4:
            usable.append((left, right))
    return usable


def _draw_overlay(original_path, names, students, side, sig_left_floor=0, skew_angle=0.0, row_lines=None):
    """Draw the name boxes and signature cells we inspected, for the UI."""
    canvas = cv2.imread(original_path)
    if canvas is None:
        return None
    height, width = canvas.shape[:2]
    if abs(skew_angle) >= 0.35 and abs(skew_angle) <= 15.0:
        center = (width / 2.0, height / 2.0)
        matrix = cv2.getRotationMatrix2D(center, skew_angle, 1.0)
        canvas = cv2.warpAffine(
            canvas, matrix, (width, height),
            flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255),
        )
    for idx, (name, student) in enumerate(zip(names, students)):
        top, bottom = _row_bounds(names, idx, height, row_lines=row_lines)
        colour = (0, 160, 0) if student["present"] else (0, 0, 220)
        for left, right in _signature_zones(name, width, side, sig_left_floor):
            cv2.rectangle(canvas, (left, top), (min(width - 1, right), bottom), colour, 2)
            label = "PRESENT" if student["present"] else "ABSENT"
            cv2.putText(
                canvas, label, (left, max(14, top - 4)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, colour, 1, cv2.LINE_AA,
            )
        cv2.rectangle(
            canvas,
            (int(name["xmin"]) - 2, int(name["ymin"]) - 2),
            (int(name["xmax"]) + 2, int(name["ymax"]) + 2),
            (220, 120, 0), 1,
        )
    ok, buf = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def _mask_printed_ocr_boxes(clean_ink, ocr_rows, height, width):
    """Zero out known printed-text OCR boxes so printed words/numbers never
    count as handwritten signatures.
    """
    if not ocr_rows:
        return clean_ink
    for bbox, text, _conf in ocr_rows:
        t = _clean_line_text(text)
        words = set(re.findall(r"[a-z]+", t.lower()))
        digits = sum(c.isdigit() for c in t)
        letters = sum(c.isalpha() for c in t)
        is_printed_meta = bool(words & NAME_STOPWORDS) or (digits > letters)
        if not is_printed_meta:
            continue
        xs = [p[0] for p in bbox]
        ys = [p[1] for p in bbox]
        x1 = max(0, int(min(xs)) - 2)
        y1 = max(0, int(min(ys)) - 2)
        x2 = min(width, int(max(xs)) + 2)
        y2 = min(height, int(max(ys)) + 2)
        if x2 > x1 and y2 > y1:
            clean_ink[y1:y2, x1:x2] = 0
    return clean_ink


def _has_handwritten_signature(region_ink, region_bgr=None):
    """Distinguish handwritten pen strokes ('scramble inkwork') from noise.

    Checks both connected-component stroke geometry (cursive/connected pen
    strokes or multiple pen marks) and chromatic pen ink (blue/colored pen)
    when a color crop is available.
    """
    if not region_ink.size:
        return False, 0, 0
    total_ink = int(np.count_nonzero(region_ink))
    count, _, stats, _ = cv2.connectedComponentsWithStats(
        (region_ink > 0).astype(np.uint8), connectivity=8
    )
    marks = 0
    has_cursive = False
    for k in range(1, count):
        area = int(stats[k, cv2.CC_STAT_AREA])
        bw = int(stats[k, cv2.CC_STAT_WIDTH])
        bh = int(stats[k, cv2.CC_STAT_HEIGHT])
        if area >= MIN_MARK_BLOB:
            marks += 1
        if bw >= 24 or bh >= 22:
            has_cursive = True

    pen_pixels = 0
    if region_bgr is not None and region_bgr.size:
        hsv = cv2.cvtColor(region_bgr, cv2.COLOR_BGR2HSV)
        # Colored pen ink (e.g. blue/violet/red ink) has noticeable saturation
        # and is darker than paper glare, unlike black/gray printed toner.
        pen_mask = (hsv[:, :, 1] >= 35) & (hsv[:, :, 2] <= 215)
        pen_pixels = int(np.count_nonzero(pen_mask))

    present = bool(
        has_cursive
        or pen_pixels >= 15
        or total_ink >= MIN_MARK_INK
        or marks >= 2
    )
    return present, total_ink, marks


def detect_signatures(processed_path, original_path, side="right", ocr_rows=None):
    """Find each name, then check the cell beside it for handwritten ink.

    ``ocr_rows`` are browser OCR lines ((bbox, text, conf) tuples); when None
    the optional EasyOCR fallback reads the processed image.
    Returns {"students": [...], "overlay": data-url} or None when no names
    could be read off the sheet.
    """
    mask = cv2.imread(processed_path, cv2.IMREAD_GRAYSCALE)
    if mask is None:
        return None
    raw_ink = ((cv2.bitwise_not(mask) > 0).astype(np.uint8)) * 255
    height, width = raw_ink.shape

    row_lines = _detect_table_row_lines(raw_ink)
    # Remove table borders/grid lines before measuring signature ink.
    ink = _extract_text_mask(raw_ink)

    if ocr_rows is None:
        ocr_rows = get_reader().readtext(processed_path, detail=1, paragraph=False)
    names = _collect_names(ocr_rows, width)
    if not names:
        return None

    ink = _mask_printed_ocr_boxes(ink, ocr_rows, height, width)
    sig_left_floor = _infer_signature_left(names, ocr_rows, width)

    orig_bgr = cv2.imread(original_path)
    skew_angle = 0.0
    if orig_bgr is not None:
        orig_gray = cv2.cvtColor(orig_bgr, cv2.COLOR_BGR2GRAY)
        orig_blur = cv2.GaussianBlur(orig_gray, (3, 3), 0)
        orig_thresh = cv2.adaptiveThreshold(
            orig_blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15
        )
        orig_ink = ((cv2.bitwise_not(orig_thresh) > 0).astype(np.uint8)) * 255
        skew_angle = _estimate_skew(_extract_text_mask(orig_ink))
        if 0.35 <= abs(skew_angle) <= 15.0:
            center = (width / 2.0, height / 2.0)
            matrix = cv2.getRotationMatrix2D(center, skew_angle, 1.0)
            orig_bgr = cv2.warpAffine(
                orig_bgr, matrix, (width, height),
                flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255),
            )

    students = []
    for idx, name in enumerate(names):
        top, bottom = _row_bounds(names, idx, height, row_lines=row_lines)
        zones = _signature_zones(name, width, side, sig_left_floor)

        total_ink = 0
        marks = 0
        is_present = False
        for left, right in zones:
            region = ink[top:bottom, left:right]
            region_bgr = orig_bgr[top:bottom, left:right] if orig_bgr is not None else None
            zone_present, zone_ink, zone_marks = _has_handwritten_signature(region, region_bgr)
            total_ink += zone_ink
            marks += zone_marks
            if zone_present:
                is_present = True

        students.append({
            "name": name["text"],
            "present": is_present,
            "marks": marks,
            "ink": total_ink,
            "confidence": round(name["conf"], 2),
        })

    overlay = _draw_overlay(
        original_path, names, students, side,
        sig_left_floor=sig_left_floor, skew_angle=skew_angle, row_lines=row_lines,
    )
    return {"students": students, "overlay": overlay}


# =================== TEXT-LINE DETECTOR ENDPOINT ===================
@app.route('/pdf-pages', methods=['POST'])
def pdf_pages_endpoint():
    """Render each page of an uploaded PDF to a PNG data URL."""
    if fitz is None:
        return jsonify({'status': 'fail', 'error': 'PDF support is not installed on the server (pymupdf missing).'}), 500
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'No selected file'}), 400

    pdf_bytes = file.read()
    if not pdf_bytes:
        return jsonify({'status': 'fail', 'error': 'Uploaded PDF is empty.'}), 400

    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        return jsonify({'status': 'fail', 'error': 'Could not open PDF file.'}), 400

    try:
        pages = []
        for idx, page in enumerate(doc):
            pix = page.get_pixmap(dpi=150)
            png_bytes = pix.tobytes("png")
            b64 = base64.b64encode(png_bytes).decode("ascii")
            pages.append({
                'page': idx + 1,
                'width': pix.width,
                'height': pix.height,
                'image': f"data:image/png;base64,{b64}",
            })
        if not pages:
            return jsonify({'status': 'fail', 'error': 'PDF has no pages.'}), 400
        return jsonify({
            'status': 'success',
            'pageCount': len(pages),
            'pages': pages,
        })
    finally:
        doc.close()


@app.route('/detect-lines', methods=['POST'])
def detect_lines_endpoint():
    """Return horizontal text-line boxes for the browser TrOCR worker."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'No selected file'}), 400

    file_path = _save_upload(file)
    processed_path = None
    try:
        processed_path = preprocess_image(file_path)
        if processed_path is None:
            return jsonify({'status': 'fail', 'error': 'Unsupported or corrupted image.'}), 400
        lines = detect_text_lines(processed_path)
        if lines is None:
            return jsonify({'status': 'fail', 'error': 'Unsupported or corrupted image.'}), 400
        if not lines:
            return jsonify({
                'status': 'fail',
                'error': 'No text lines detected. Check that the sheet is clear, '
                         'in focus and written horizontally.',
            })
        mask = cv2.imread(processed_path, cv2.IMREAD_GRAYSCALE)
        height, width = mask.shape[:2] if mask is not None else (0, 0)
        return jsonify({
            'status': 'success',
            'width': width,
            'height': height,
            'lines': lines,
            'count': len(lines),
        })
    except Exception:
        log.exception("line detection failed")
        return jsonify({'status': 'fail', 'error': 'Could not process the image.'}), 500
    finally:
        _cleanup(file_path, processed_path)


# =================== SIGNATURE ATTENDANCE ENDPOINT ===================
@app.route('/upload', methods=['POST'])
def upload_image():
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'No selected file'}), 400

    side = request.form.get('side', 'right')
    if side not in ('left', 'right', 'both'):
        side = 'right'

    try:
        ocr_rows = _parse_lines_field()
    except ValueError as exc:
        return jsonify({'status': 'fail', 'error': str(exc)}), 400

    file_path = _save_upload(file)
    processed_path = None
    try:
        processed_path = preprocess_image(file_path)
        if processed_path is None:
            return jsonify({'status': 'fail', 'error': 'Unsupported or corrupted image.'}), 400

        detected = detect_signatures(processed_path, file_path, side, ocr_rows)
        if not detected:
            return jsonify({
                'status': 'fail',
                'error': 'No student names detected. Check that the name column is '
                         'clear, in focus and written horizontally.',
            })

        students = detected['students']
        log.info("signature scan: %s/%s present", sum(s['present'] for s in students), len(students))
        return jsonify({
            'status': 'success',
            'students': students,
            'presentCount': sum(1 for s in students if s['present']),
            'totalCount': len(students),
            'overlay': detected['overlay'],
        })
    except RuntimeError as exc:
        return jsonify({'status': 'fail', 'error': str(exc)}), 400
    except Exception:
        log.exception("signature scan failed")
        return jsonify({'status': 'fail', 'error': 'Could not process the image.'}), 500
    finally:
        _cleanup(file_path, processed_path)


# =================== ROSTER ENDPOINT ===================
@app.route('/roster', methods=['POST'])
def roster_upload():
    """Read the name column from a roster sheet (no signature check)."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'No selected file'}), 400

    try:
        ocr_rows = _parse_lines_field()
    except ValueError as exc:
        return jsonify({'status': 'fail', 'error': str(exc)}), 400

    file_path = _save_upload(file)
    processed_path = None
    try:
        processed_path = preprocess_image(file_path)
        if processed_path is None:
            return jsonify({'status': 'fail', 'error': 'Unsupported or corrupted image.'}), 400
        mask = cv2.imread(processed_path, cv2.IMREAD_GRAYSCALE)
        if mask is None:
            return jsonify({'status': 'fail', 'error': 'Unsupported or corrupted image.'}), 400
        if ocr_rows is None:
            ocr_rows = get_reader().readtext(processed_path, detail=1, paragraph=False)
        names = _collect_names(ocr_rows, mask.shape[1])
        if not names:
            return jsonify({
                'status': 'fail',
                'error': 'No student names detected. Check that the name column is '
                         'clear, in focus and written horizontally.',
            })
        result = [n['text'] for n in names]
        log.info("roster scan: %d names", len(result))
        return jsonify({'status': 'success', 'names': result, 'count': len(result)})
    except RuntimeError as exc:
        return jsonify({'status': 'fail', 'error': str(exc)}), 400
    except Exception:
        log.exception("roster scan failed")
        return jsonify({'status': 'fail', 'error': 'Could not process the image.'}), 500
    finally:
        _cleanup(file_path, processed_path)


# =================== SCHEDULE (EXCEL / CSV) PARSER ENDPOINT ===================
SCHEDULE_EXTENSIONS = (".xlsx", ".xlsm", ".xltx", ".xltm", ".xls", ".csv", ".tsv")


@app.route('/parse-schedule', methods=['POST'])
def parse_schedule_endpoint():
    """Parse a timetable Excel/CSV file into dates, sessions and roster names."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'No selected file'}), 400
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in SCHEDULE_EXTENSIONS:
        return jsonify({
            'status': 'fail',
            'error': 'Upload an Excel (.xlsx, .xls) or CSV (.csv) schedule file.',
        }), 400

    os.makedirs(UPLOAD_DIR, exist_ok=True)
    file_path = os.path.join(UPLOAD_DIR, uuid.uuid4().hex + ext)
    try:
        file.save(file_path)
        result = parse_schedule_file(
            file_path,
            start_date=request.form.get('startDate') or None,
            filename=file.filename,
        )
        if not result["schedule"] and not result["templateSessions"] and not result["roster"]:
            return jsonify({
                'status': 'fail',
                'error': 'Could not find dates, session times or student names in '
                         'the uploaded sheet. Check that it has columns such as '
                         'Date, Session, From and To.',
            })
        return jsonify(result)
    except ValueError as exc:
        return jsonify({'status': 'fail', 'error': str(exc)}), 400
    except Exception:
        log.exception("schedule parse failed")
        return jsonify({
            'status': 'fail',
            'error': 'Could not read the uploaded schedule file.',
        }), 400
    finally:
        _cleanup(file_path)


# =================== HEALTH & MASTER SESSION STORAGE ===================
MASTER_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
KNOWN_API_PATHS = {
    "upload", "roster", "master-sessions", "detect-lines", "parse-schedule",
}
API_ROOTS = KNOWN_API_PATHS | {"health", "uploads"}


@app.route('/health', methods=['GET'])
def health():
    return jsonify({'status': 'ok', 'database': backend_name()})


@app.route('/master-sessions/<session_id>', methods=['GET'])
def get_master_session(session_id):
    if not MASTER_SESSION_ID_RE.match(session_id):
        return jsonify({'status': 'fail', 'error': 'Invalid session id.'}), 400
    try:
        session = load_master_session(session_id)
    except Exception:
        log.exception("loading master session failed")
        return jsonify({'status': 'fail', 'error': 'Could not load session.'}), 500
    if not session:
        return jsonify({'status': 'fail', 'error': 'Session not found.'}), 404
    return jsonify({'status': 'success', 'session': session})


@app.route('/master-sessions/<session_id>', methods=['PUT'])
def put_master_session(session_id):
    if not MASTER_SESSION_ID_RE.match(session_id):
        return jsonify({'status': 'fail', 'error': 'Invalid session id.'}), 400
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get('roster'), list):
        return jsonify({
            'status': 'fail',
            'error': 'Session payload must be a JSON object with a roster list.',
        }), 400
    session = dict(body)
    session['id'] = session_id
    if not isinstance(session.get('days'), dict):
        session['days'] = {}
    try:
        updated_at = save_master_session(session)
    except Exception:
        log.exception("saving master session failed")
        return jsonify({'status': 'fail', 'error': 'Could not save session.'}), 500
    return jsonify({
        'status': 'success',
        'id': session_id,
        'updatedAt': updated_at,
    })


@app.route('/master-sessions/<session_id>', methods=['DELETE'])
def remove_master_session(session_id):
    if not MASTER_SESSION_ID_RE.match(session_id):
        return jsonify({'status': 'fail', 'error': 'Invalid session id.'}), 400
    try:
        delete_master_session(session_id)
    except Exception:
        log.exception("deleting master session failed")
        return jsonify({'status': 'fail', 'error': 'Could not delete session.'}), 500
    return jsonify({'status': 'success'})


# =================== FRONTEND STATIC FILES (PRODUCTION) ===================
@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def serve_frontend(path):
    if path:
        root = path.split('/', 1)[0]
        if path in KNOWN_API_PATHS:
            return jsonify({'error': 'Method not allowed.'}), 405
        if root in API_ROOTS:
            return jsonify({'error': 'Not found.'}), 404
        candidate = os.path.normpath(os.path.join(FRONTEND_BUILD_DIR, path))
        if (
            candidate.startswith(FRONTEND_BUILD_DIR + os.sep)
            and os.path.isfile(candidate)
        ):
            return send_from_directory(FRONTEND_BUILD_DIR, path)
    index_path = os.path.join(FRONTEND_BUILD_DIR, "index.html")
    if os.path.isfile(index_path):
        return send_from_directory(FRONTEND_BUILD_DIR, "index.html")
    return (
        "Frontend build not found. Run `npm run build` first.",
        404,
        {"Content-Type": "text/plain; charset=utf-8"},
    )


# =================== MAIN ===================
if __name__ == '__main__':
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
