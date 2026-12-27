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

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("regisai")

# =================== FLASK APP & OCR SETUP ===================
app = Flask(__name__, static_folder=None)
CORS(app, resources={r"/*": {"origins": "*"}})
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB upload cap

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
MIN_MARK_INK = 8      # total ink pixels in the signature cell
MIN_MARK_BLOB = 3     # ...or a single connected blob at least this big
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
def preprocess_image(image_path, processed_path=None):
    """Grayscale -> Gaussian blur -> adaptive threshold.

    Returns the output path, or None when the file is not a readable image.
    """
    img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None
    img = cv2.GaussianBlur(img, (3, 3), 0)
    img = cv2.adaptiveThreshold(
        img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15
    )
    out = processed_path or _processed_path(image_path)
    cv2.imwrite(out, img)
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


def _clean_token(token):
    """Strip OCR border noise like ``( 101`` / ``8/10,`` around one token."""
    cleaned = token.strip().strip(_TOKEN_EDGE_CHARS)
    if cleaned.lower() in {"i", "l", "|", "!"} and len(cleaned) == 1:
        return ""
    return cleaned


def _clean_line_text(text):
    """Clean one OCR line for name extraction."""
    cleaned = " ".join(str(text or "").split()).strip(_TOKEN_EDGE_CHARS)
    words = cleaned.split()
    while words and words[0].lower() in _EDGE_NOISE and len(words[0]) == 1:
        words.pop(0)
    while words and words[-1].lower() in _EDGE_NOISE and len(words[-1]) == 1:
        words.pop()
    return " ".join(words).strip(_TOKEN_EDGE_CHARS)


def _collapsed_fraction(token):
    """Recover ``a/b`` when TrOCR drops or misreads the slash.

    Handles common cases like ``610`` -> ``6/10``, ``9110`` -> ``9/10`` and
    ``4110`` -> ``4/10`` for a total of 10. Context (previous token is a name,
    next is not) is checked by the caller.
    """
    if not token.isdigit() or len(token) < 3 or not token.endswith("10"):
        return None
    prefix = token[:-2]
    if len(prefix) == 1:
        return f"{prefix}/10" if 1 <= int(prefix) <= 10 else None
    if len(prefix) == 2:
        if prefix.endswith("1") and 1 <= int(prefix[:-1]) <= 10:
            return f"{int(prefix[:-1])}/10"
        if 1 <= int(prefix) <= 10:
            return f"{int(prefix)}/10"
        return None
    if len(prefix) == 3:
        head = prefix[:-1]
        if head.isdigit() and 1 <= int(head) <= 10:
            return f"{int(head)}/10"
    return None


def _ocr_tokens_from_lines(rows):
    """Flatten OCR lines into the word sequence the register parsers expect."""
    tokens = []
    for _, text, _ in rows:
        normalised = re.sub(r"(\d+)\s*[/|\\]\s*(\d+)", r"\1/\2", text)
        for raw_token in normalised.split():
            tok = _clean_token(raw_token)
            if tok:
                tokens.append(tok)

    # TrOCR sometimes drops the slash in "6/10" (reads "610"); use position
    # in the row to tell a collapsed fraction apart from a roll number.
    out = []
    for idx, tok in enumerate(tokens):
        if "/" not in tok and tok.isdigit():
            nxt = tokens[idx + 1] if idx + 1 < len(tokens) else ""
            prev = out[-1] if out else ""
            looks_like_fraction = (
                any(c.isalpha() for c in prev)
                and (not nxt or not any(c.isalpha() for c in nxt))
            )
            if looks_like_fraction:
                recovered = _collapsed_fraction(tok)
                if recovered:
                    tok = recovered
        out.append(tok)
    return out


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

    # Drop long ruled lines so table borders / notebook rules don't glue rows.
    # Table borders are broken into cell-sized segments by crossings, so the
    # kernel must be short enough to catch one cell side but longer than any
    # letter stroke (roughly 1/10 of the shorter image side).
    rule_len = max(20, min(height, width) // 22)
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (rule_len, 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, rule_len))
    h_rules = cv2.morphologyEx(binary, cv2.MORPH_OPEN, h_kernel)
    v_rules = cv2.morphologyEx(binary, cv2.MORPH_OPEN, v_kernel)
    clean = cv2.subtract(binary, cv2.bitwise_or(h_rules, v_rules))

    # Remove leftover rule fragments and photo speckles from the line mask.
    num, labels, stats, _ = cv2.connectedComponentsWithStats(
        (clean > 0).astype(np.uint8), connectivity=8
    )
    keep = np.zeros_like(clean)
    thin = max(3, min(height, width) // 350)
    long_side = 8
    for idx in range(1, num):
        area = int(stats[idx, cv2.CC_STAT_AREA])
        bw = int(stats[idx, cv2.CC_STAT_WIDTH])
        bh = int(stats[idx, cv2.CC_STAT_HEIGHT])
        if area < 4:
            continue
        if (bh <= thin and bw >= long_side) or (bw <= thin and bh >= long_side):
            continue
        keep[labels == idx] = 255
    clean = keep

    # Keep only vertical rules that are genuinely tall (table borders) — letter
    # stems are much shorter. Used to crop table cells one by one.
    num_v, v_labels, v_stats, _ = cv2.connectedComponentsWithStats(
        (v_rules > 0).astype(np.uint8), connectivity=8
    )
    table_v_rules = np.zeros_like(v_rules)
    min_border_h = max(rule_len * 2, int(height * 0.35))
    for idx in range(1, num_v):
        if int(v_stats[idx, cv2.CC_STAT_HEIGHT]) >= min_border_h:
            table_v_rules[v_labels == idx] = 255

    row_ink = (clean > 0).sum(axis=1)
    row_on = row_ink >= max(2, int(width * 0.0015))
    gap_tol = max(3, int(height * 0.004))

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

    # Text lines are at least ~1.2% of the image height; smaller bands are
    # table-cell specks / rule residue that TrOCR reads as a stray letter.
    min_h = max(8, int(height * 0.012))
    max_h = max(min_h + 1, int(height * 0.18))
    lines = []
    for y1, y2 in merged:
        band_h = y2 - y1
        if band_h < min_h or band_h > max_h:
            continue
        band = clean[y1:y2]
        if int((band > 0).sum()) < 10:
            continue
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

        # Table grid columns: vertical rules that run down most of the page.
        # (Letter stems are far shorter, so they never count.) Cells become
        # separate crops, so TrOCR reads one cell at a time.
        band_v = (table_v_rules[y1:y2] > 0).sum(axis=0) >= max(2, int(band_h * 0.35))
        col_bounds = []
        in_b = False
        b_start = 0
        for x in range(width):
            if band_v[x] and not in_b:
                in_b = True
                b_start = x
            elif not band_v[x] and in_b:
                in_b = False
                col_bounds.append((b_start + x) // 2)
        if in_b:
            col_bounds.append((b_start + width) // 2)

        split_gap = max(12, int(band_h * 1.8))
        merged_segments = []
        for a, b in col_runs:
            if merged_segments and a - merged_segments[-1][1] <= split_gap:
                merged_segments[-1] = (merged_segments[-1][0], b)
            else:
                merged_segments.append((a, b))

        segments = []
        for a, b in merged_segments:
            cuts = [x for x in col_bounds if a < x < b]
            if not cuts:
                segments.append((a, b, 0, width))
                continue
            bounds = [0] + cuts + [width]
            for left, right in zip(bounds, bounds[1:]):
                sa, sb = max(a, left), min(b, right)
                if sb - sa >= 2:
                    segments.append((sa, sb, left, right))

        pad_x = max(4, int(band_h * 0.25))
        pad_y = max(3, int(band_h * 0.15))
        for a, b, left_limit, right_limit in segments:
            if b - a < max(4, band_h // 4):
                continue
            in_grid = left_limit > 0 or right_limit < width
            # Outside a grid, a blob narrower than it is tall is a bullet,
            # slash or speck — not a readable text line.
            if not in_grid and (b - a) < band_h:
                continue
            # In a table grid, skip single-character mark cells (the P/A/date
            # columns): TrOCR would spend seconds per tick and the parsers
            # only need roll, name and the attended/total column.
            ink_lo, ink_hi = a, b
            core_a, core_b = a, b
            if in_grid:
                # Ignore the 2px next to cell borders (rule residue).
                if left_limit > 0:
                    ink_lo = max(ink_lo, left_limit + 2)
                if right_limit < width:
                    ink_hi = min(ink_hi, right_limit - 2)
                if ink_hi <= ink_lo:
                    continue
                inner = col_ink[ink_lo:ink_hi]
                span_cols = np.flatnonzero(inner)
                if span_cols.size == 0:
                    continue
                ink_span = int(span_cols[-1] - span_cols[0] + 1)
                if ink_span < band_h * 0.8:
                    continue
                # Crop tightly around the text itself so table borders never
                # reach TrOCR (they get misread as "I", "(", ")").
                core_a = ink_lo + int(span_cols[0])
                core_b = ink_lo + int(span_cols[-1]) + 1
            if int(col_ink[ink_lo:ink_hi].sum()) < max(8, band_h // 3):
                continue
            box_x1 = max(0, int(core_a - pad_x))
            box_x2 = min(width - 1, int(core_b + pad_x))
            if in_grid:
                if left_limit > 0:
                    box_x1 = max(box_x1, left_limit + 3)
                if right_limit < width:
                    box_x2 = min(box_x2, right_limit - 3)
            if box_x2 - box_x1 < 4:
                box_x1, box_x2 = max(0, int(core_a)), min(width - 1, int(core_b))
            lines.append({
                "box": [
                    box_x1,
                    max(0, int(y1 - pad_y)),
                    box_x2,
                    min(height - 1, int(y2 + pad_y)),
                ]
            })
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
        lines = [l for l in lines if abs(l["xmin"] - median) <= 0.15 * width]

    lines.sort(key=lambda l: l["ymin"])
    return lines


def _row_bounds(names, idx, height):
    """Vertical band belonging to one name.

    Rows are split halfway between the centres of consecutive names, so a
    tall signature that starts above the next name still stays in its own
    row instead of being credited to the student above.
    """
    name = names[idx]
    top = max(0, int(name["ymin"]) - 2)
    if idx + 1 < len(names):
        centre = (name["ymin"] + name["ymax"]) / 2
        next_centre = (names[idx + 1]["ymin"] + names[idx + 1]["ymax"]) / 2
        bottom = int((centre + next_centre) / 2)
        if bottom - top < 4:
            bottom = int(names[idx + 1]["ymin"]) - 2
    else:
        bottom = height
    if bottom - top < 4:
        bottom = min(height, int(name["ymax"]) + 6)
    return top, bottom


def _signature_zones(name, width, side):
    """Horizontal slices of the row that the signature is expected in.

    Returns an empty list when there is no usable space on the chosen side
    (e.g. the name runs off the edge of the page).
    """
    zones = []
    if side in ("right", "both"):
        zones.append((int(name["xmax"]) + 4, width))
    if side in ("left", "both"):
        zones.append((0, int(name["xmin"]) - 4))
    usable = []
    for left, right in zones:
        left, right = max(0, left), min(width, right)
        if right - left >= 4:
            usable.append((left, right))
    return usable


def _draw_overlay(original_path, names, students, side):
    """Draw the name boxes and signature cells we inspected, for the UI."""
    canvas = cv2.imread(original_path)
    if canvas is None:
        return None
    height, width = canvas.shape[:2]
    for idx, (name, student) in enumerate(zip(names, students)):
        top, bottom = _row_bounds(names, idx, height)
        colour = (0, 160, 0) if student["present"] else (0, 0, 220)
        for left, right in _signature_zones(name, width, side):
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


def detect_signatures(processed_path, original_path, side="right", ocr_rows=None):
    """Find each name, then check the cell beside it for ink.

    ``ocr_rows`` are browser OCR lines ((bbox, text, conf) tuples); when None
    the optional EasyOCR fallback reads the processed image.
    Returns {"students": [...], "overlay": data-url} or None when no names
    could be read off the sheet.
    """
    mask = cv2.imread(processed_path, cv2.IMREAD_GRAYSCALE)
    if mask is None:
        return None
    ink = cv2.bitwise_not(mask)  # ink = 255, paper = 0
    height, width = ink.shape

    if ocr_rows is None:
        ocr_rows = get_reader().readtext(processed_path, detail=1, paragraph=False)
    names = _collect_names(ocr_rows, width)
    if not names:
        return None

    students = []
    for idx, name in enumerate(names):
        top, bottom = _row_bounds(names, idx, height)
        zones = _signature_zones(name, width, side)

        total_ink = 0
        marks = 0
        for left, right in zones:
            region = ink[top:bottom, left:right]
            if not region.size:
                continue
            total_ink += int(np.count_nonzero(region))
            count, _, stats, _ = cv2.connectedComponentsWithStats(
                (region > 0).astype(np.uint8), connectivity=8
            )
            marks += sum(
                1 for k in range(1, count)
                if stats[k, cv2.CC_STAT_AREA] >= MIN_MARK_BLOB
            )

        students.append({
            "name": name["text"],
            "present": bool(total_ink >= MIN_MARK_INK or marks > 0),
            "marks": marks,
            "ink": total_ink,
            "confidence": round(name["conf"], 2),
        })

    return {"students": students, "overlay": _draw_overlay(original_path, names, students, side)}


# =================== TEXT-LINE DETECTOR ENDPOINT ===================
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


# =================== MONTHLY SUMMARY ENDPOINT ===================
@app.route('/monthly-summary', methods=['POST'])
def monthly_summary():
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'No selected file'}), 400
    try:
        debar_percent = float(request.form.get('debarPercent', 75))
    except (TypeError, ValueError):
        return jsonify({'error': 'Debar percent must be a number.'}), 400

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
        if ocr_rows is None:
            ocr_result = get_reader().readtext(processed_path, detail=0, paragraph=False)
        else:
            ocr_result = _ocr_tokens_from_lines(ocr_rows)
        log.info("OCR Result (monthly-summary): %s", ocr_result)
        students = []
        i = 0
        roll_pattern = re.compile(r"^\d+$")
        attendance_pattern = re.compile(r"(\d+)\s*[/|\-]\s*(\d+)")
        attendance_mark_pattern = re.compile(r"^[PAHBDF/|\s]+$", re.IGNORECASE)
        while i < len(ocr_result):
            roll_match = roll_pattern.match(ocr_result[i].strip().replace("|", "").replace(".", ""))
            if roll_match:
                roll = roll_match.group()
                name_parts = []
                percent = None
                status = "OK"
                j = i + 1
                while j < len(ocr_result):
                    part = ocr_result[j].strip()
                    if attendance_pattern.match(part):
                        break
                    if roll_pattern.match(part.replace("|", "").replace(".", "")):
                        break
                    if (
                        not attendance_mark_pattern.match(part)
                        and not "/" in part
                        and sum(c.isalpha() for c in part) >= max(2, len(part) // 2)
                    ):
                        name_parts.append(part)
                    j += 1
                name = " ".join(name_parts).strip()
                had_fraction = j < len(ocr_result) and bool(attendance_pattern.match(ocr_result[j].strip()))
                if had_fraction:
                    try:
                        attended, total = map(
                            int, attendance_pattern.match(ocr_result[j].strip()).groups()
                        )
                        percent = round((attended / total) * 100, 2) if total > 0 else 0
                        status = "Debarred" if percent < debar_percent else "OK"
                    except Exception:
                        percent = None
                if name and percent is not None:
                    students.append({
                        "roll": roll,
                        "name": name,
                        "percent": percent,
                        "status": status
                    })
                # If the scan stopped on the next roll number, resume there so a
                # malformed row doesn't swallow the student below it.
                i = j + 1 if had_fraction else j
            else:
                i += 1
        if not students:
            return jsonify({'status': 'fail', 'error': 'Failed to extract from register. Please check image quality and format.'})
        return jsonify({'status': 'success', 'results': students, 'detected': len(students)})
    except RuntimeError as exc:
        return jsonify({'status': 'fail', 'error': str(exc)}), 400
    except Exception:
        log.exception("monthly summary failed")
        return jsonify({'status': 'fail', 'error': 'Could not process the image.'}), 500
    finally:
        _cleanup(file_path, processed_path)


# =================== AI ANOMALY ENDPOINT ===================
@app.route('/ai-anomaly', methods=['POST'])
def ai_anomaly():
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
        if ocr_rows is None:
            ocr_result = get_reader().readtext(processed_path, detail=0, paragraph=False)
        else:
            ocr_result = _ocr_tokens_from_lines(ocr_rows)
        students = []
        roll_pattern = re.compile(r"^\d+$")
        attendance_pattern = re.compile(r"(\d+)\s*[/|\-]\s*(\d+)")
        attendance_mark_pattern = re.compile(r"^[PAHBDFMEC/|\s]+$", re.IGNORECASE)
        i = 0
        while i < len(ocr_result):
            roll_match = roll_pattern.match(ocr_result[i].strip().replace("|", "").replace(".", ""))
            if roll_match:
                roll = roll_match.group()
                name_parts = []
                marks_list = []
                percent = None
                anomaly = None
                reason = ""
                j = i + 1
                # --- Extract name and attendance marks ---
                while j < len(ocr_result):
                    part = ocr_result[j].strip()
                    if attendance_pattern.match(part):
                        break
                    if roll_pattern.match(part.replace("|", "").replace(".", "")):
                        break
                    if attendance_mark_pattern.match(part):
                        marks_list.extend([x.strip().upper() for x in re.split(r'[|/,\s]+', part) if x.strip()])
                    elif (
                        not "/" in part
                        and sum(c.isalpha() for c in part) >= max(2, len(part) // 2)
                    ):
                        name_parts.append(part)
                    j += 1
                name = " ".join(name_parts).strip()
                had_fraction = j < len(ocr_result) and bool(attendance_pattern.match(ocr_result[j].strip()))
                if had_fraction:
                    try:
                        attended, total = map(
                            int, attendance_pattern.match(ocr_result[j].strip()).groups()
                        )
                        percent = round((attended / total) * 100, 2) if total > 0 else 0
                    except Exception:
                        percent = None
                # --- AI Anomaly Detection Logic ---
                if percent is not None:
                    if percent <= 60:
                        if any("M" in m for m in marks_list):
                            anomaly = "Medical Case"
                            reason = "Frequent medical leaves detected."
                        else:
                            anomaly = "Medical Case"
                            reason = "Low attendance, possibly due to medical reasons."
                    elif 60 < percent < 70:
                        if any("E" in m or "PART" in m for m in marks_list):
                            anomaly = "Participation Case"
                            reason = "Participation in events detected."
                        else:
                            anomaly = "Participation Case"
                            reason = "Low attendance, possibly due to participation in events."
                    elif 70 <= percent < 75:
                        anomaly = "Low Attendance"
                        reason = "Consistently low attendance, no special reason detected."
                    elif percent >= 75:
                        anomaly = "Normal"
                        reason = "Attendance is regular."
                if name and percent is not None:
                    students.append({
                        "roll": roll,
                        "name": name,
                        "percent": percent,
                        "anomaly": anomaly if anomaly else "Normal",
                        "reason": reason
                    })
                # If the scan stopped on the next roll number, resume there so a
                # malformed row doesn't swallow the student below it.
                i = j + 1 if had_fraction else j
            else:
                i += 1
        analysis_text = (
            "AI Analysis Summary:\n"
            f"Total students: {len(students)}\n"
            f"Medical cases (<=60%): {sum(1 for s in students if s['anomaly'] == 'Medical Case')}\n"
            f"Participation cases (60-70%): {sum(1 for s in students if s['anomaly'] == 'Participation Case')}\n"
            f"Low attendance (70-74.99%): {sum(1 for s in students if s['anomaly'] == 'Low Attendance')}\n"
            f"Regular students (>=75%): {sum(1 for s in students if s['anomaly'] == 'Normal')}\n"
        )
        return jsonify({'status': 'success', 'students': students, 'analysis': analysis_text})
    except RuntimeError as exc:
        return jsonify({'status': 'fail', 'error': str(exc)}), 400
    except Exception:
        log.exception("ai anomaly failed")
        return jsonify({'status': 'fail', 'error': 'Could not process the image.'}), 500
    finally:
        _cleanup(file_path, processed_path)


# =================== HEALTH & MASTER SESSION STORAGE ===================
MASTER_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
KNOWN_API_PATHS = {
    "upload", "roster", "monthly-summary", "ai-anomaly", "master-sessions",
    "detect-lines",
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
