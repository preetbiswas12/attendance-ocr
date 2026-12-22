# API Reference

Base URL: `http://localhost:5000` (override in the frontend with
`REACT_APP_API_URL`)

| | |
|---|---|
| **Method** | `POST` only — anything else returns `405` |
| **Content type** | `multipart/form-data` |
| **Max body size** | 16 MB (`MAX_CONTENT_LENGTH`) → `413` beyond that |
| **CORS** | enabled for all origins (`*`) |
| **Auth** | none — local-first, do not expose publicly |
| **Side effects** | the uploaded file is written to `uploads/<uuid>` and deleted before the response returns |

Two response shapes are used everywhere:

- **Success** → HTTP `200` with `"status": "success"` and data.
- **Handled failure** → HTTP `200` with `"status": "fail"` and an `error`
  string (the React app shows `error` in the red box whenever `status !== "success"`).
- **Rejected request** → HTTP `4xx/5xx` with an `error` string.

---

## `POST /upload` — signature attendance

Reads the name column, then checks the cell beside each name for ink.

### Request

| Form field | Type | Default | Notes |
|------------|------|---------|-------|
| `file` | file | — | **required**; any image format OpenCV can read (`.jpg`, `.jpeg`, `.png`, `.bmp`, `.webp`, `.tif`) |
| `side` | string | `right` | which side of the name holds the signature: `right`, `left`, `both`. Unknown values fall back to `right` |

### Success — `200`

```json
{
  "status": "success",
  "students": [
    { "name": "Amit Kumar",  "present": true,  "marks": 1, "ink": 93, "confidence": 0.95 },
    { "name": "Sara Singh",  "present": false, "marks": 0, "ink": 0,  "confidence": 0.94 },
    { "name": "Rahul Verma", "present": true,  "marks": 1, "ink": 759, "confidence": 0.93 }
  ],
  "presentCount": 2,
  "totalCount": 3,
  "overlay": "data:image/jpeg;base64,/9j/4AAQSkZJRg..."
}
```

| Field | Meaning |
|-------|---------|
| `students[].name` | the OCR'd line, top-to-bottom order |
| `students[].present` | `true` when the cell contains ink (see thresholds) |
| `students[].marks` | number of distinct blobs ≥ 3 px in the cell |
| `students[].ink` | total ink pixels in the cell |
| `students[].confidence` | EasyOCR confidence for that line (0–1) |
| `presentCount` / `totalCount` | convenience counts |
| `overlay` | base64 JPEG with **orange** name boxes and **green** (present) / **red** (absent) cell boxes, or `null` if the image couldn't be re-read |

### Failure — `200`

```json
{ "status": "fail", "error": "No student names detected. Check that the name column is clear, in focus and written horizontally." }
```

### Errors

| HTTP | Body | Cause |
|------|------|-------|
| `400` | `{"error":"No file part"}` | no `file` field in the form |
| `400` | `{"error":"No selected file"}` | `file` present but filename empty |
| `400` | `{"status":"fail","error":"Unsupported or corrupted image."}` | OpenCV could not decode the file |
| `413` | HTML (Flask default) | body over 16 MB |
| `500` | `{"status":"fail","error":"Could not process the image."}` | unexpected exception (details go to the server log) |

### Example

```bash
curl -X POST http://localhost:5000/upload \
  -F "file=@3 Signature Sheet.png" \
  -F "side=right"
```

---

## `POST /monthly-summary` — register report

Parses `roll → name → attended/total` rows and flags anyone under the debar
threshold.

### Request

| Form field | Type | Default | Notes |
|------------|------|---------|-------|
| `file` | file | — | **required**; register photo/scan |
| `debarPercent` | number | `75` | students below this % get `"status": "Debarred"` |
| `className`, `section`, `month` | string | — | accepted for symmetry with the UI, **not used** server-side |

### Success — `200`

```json
{
  "status": "success",
  "detected": 10,
  "results": [
    { "roll": "101", "name": "Amit Kumar",  "percent": 80.0, "status": "OK" },
    { "roll": "108", "name": "Kiran Gupta", "percent": 60.0, "status": "Debarred" }
  ]
}
```

| Field | Meaning |
|-------|---------|
| `results[].percent` | `attended / total × 100`, rounded to 2 dp |
| `results[].status` | `"OK"` or `"Debarred"` (`percent < debarPercent`) |
| `detected` | how many rows parsed successfully — rows that didn't parse are **not** included and not counted separately |

### Failure — `200`

```json
{ "status": "fail", "error": "Failed to extract from register. Please check image quality and format." }
```

Returned when zero rows parsed — usually a wrong image type or unreadable
handwriting.

### Errors

| HTTP | Body | Cause |
|------|------|-------|
| `400` | `{"error":"No file part"}` / `{"error":"No selected file"}` | missing upload |
| `400` | `{"error":"Debar percent must be a number."}` | non-numeric `debarPercent` |
| `400` | `{"status":"fail","error":"Unsupported or corrupted image."}` | undecodable file |
| `413` | — | over 16 MB |
| `500` | `{"status":"fail","error":"Could not process the image."}` | unexpected exception |

### Example

```bash
curl -X POST http://localhost:5000/monthly-summary \
  -F "file=@2 3 Attendance.png" \
  -F "debarPercent=75"
```

---

## `POST /ai-anomaly` — AttendIQ

Same parser as `/monthly-summary`, then a threshold-based classification.

### Request

| Form field | Type | Default | Notes |
|------------|------|---------|-------|
| `file` | file | — | **required**; register photo/scan |

### Success — `200`

```json
{
  "status": "success",
  "students": [
    {
      "roll": "108",
      "name": "Kiran Gupta",
      "percent": 60.0,
      "anomaly": "Medical Case",
      "reason": "Low attendance, possibly due to medical reasons."
    }
  ],
  "analysis": "AI Analysis Summary:\nTotal students: 10\nMedical cases (<=60%): 2\nParticipation cases (60-70%): 1\nLow attendance (70-74.99%): 1\nRegular students (>=75%): 6\n"
}
```

| `anomaly` value | Range |
|-----------------|-------|
| `Medical Case` | `percent ≤ 60` |
| `Participation Case` | `60 < percent < 70` |
| `Low Attendance` | `70 ≤ percent < 75` |
| `Normal` | `percent ≥ 75` (also the fallback when no branch matched) |

`analysis` is a pre-formatted plain-text block rendered inside the "AI Insights"
panel.

### Errors

Same set as `/monthly-summary` minus the `debarPercent` check (this endpoint
takes no form fields besides `file`).

### Example

```bash
curl -X POST http://localhost:5000/ai-anomaly \
  -F "file=@2 3 Attendance.png"
```

---

## Frontend integration notes

| | |
|---|---|
| Base URL | `process.env.REACT_APP_API_URL \|\| "http://localhost:5000"` |
| Timeouts | `/upload` uses a **180 s** axios timeout (OCR on a large photo is slow); the other calls use the axios default (none) |
| Errors | any `catch` shows a friendly message; `err.response.data.error` is preferred when present |
| Non-success | `status !== "success"` → render `error` in the red box and clear previous results |
| Corrections | Present/Absent flips are client-side only — the API is stateless and never receives them |

---

## Testing the API without the UI

```bash
# health-ish check: expect 405 for GET
curl -i http://localhost:5000/upload

# minimal upload
curl -X POST http://localhost:5000/upload -F "file=@3 Signature Sheet.png"
```

Automated coverage for these contracts lives in
[`backend/tests/test_upload_endpoint.py`](../backend/tests/test_upload_endpoint.py)
(OCR stubbed — no PyTorch required).
