# =================== IMPORTS & INITIALIZATION ===================
import base64
import logging
import os
import re
import uuid

import cv2
import easyocr
import numpy as np
from flask import Flask, jsonify, request
from flask_cors import CORS

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("regisai")

# =================== FLASK APP & OCR SETUP ===================
app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "*"}})
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB upload cap
reader = easyocr.Reader(['en'])

UPLOAD_DIR = "uploads"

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


# =================== SIGNATURE DETECTION ===================
def _is_name(text):
    """Accept a line as a student name.

    Column headers ("Student Name", "Roll No", "Signature") are rejected by
    checking every word against NAME_STOPWORDS, so a header never turns into
    a phantom absent student.
    """
    t = (text or "").strip().strip(".:;- ")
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
        cands.append({
            "text": " ".join(text.split()),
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


def detect_signatures(processed_path, original_path, side="right"):
    """Find each name, then check the cell beside it for ink.

    Returns {"students": [...], "overlay": data-url} or None when no names
    could be read off the sheet.
    """
    mask = cv2.imread(processed_path, cv2.IMREAD_GRAYSCALE)
    if mask is None:
        return None
    ink = cv2.bitwise_not(mask)  # ink = 255, paper = 0
    height, width = ink.shape

    names = _collect_names(
        reader.readtext(processed_path, detail=1, paragraph=False), width
    )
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

    file_path = _save_upload(file)
    processed_path = None
    try:
        processed_path = preprocess_image(file_path)
        if processed_path is None:
            return jsonify({'status': 'fail', 'error': 'Unsupported or corrupted image.'}), 400

        detected = detect_signatures(processed_path, file_path, side)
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
    except Exception:
        log.exception("signature scan failed")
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

    file_path = _save_upload(file)
    processed_path = None
    try:
        processed_path = preprocess_image(file_path)
        if processed_path is None:
            return jsonify({'status': 'fail', 'error': 'Unsupported or corrupted image.'}), 400
        ocr_result = reader.readtext(processed_path, detail=0, paragraph=False)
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

    file_path = _save_upload(file)
    processed_path = None
    try:
        processed_path = preprocess_image(file_path)
        if processed_path is None:
            return jsonify({'status': 'fail', 'error': 'Unsupported or corrupted image.'}), 400
        ocr_result = reader.readtext(processed_path, detail=0, paragraph=False)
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
    except Exception:
        log.exception("ai anomaly failed")
        return jsonify({'status': 'fail', 'error': 'Could not process the image.'}), 500
    finally:
        _cleanup(file_path, processed_path)


# =================== MAIN ===================
if __name__ == '__main__':
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
