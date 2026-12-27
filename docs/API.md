# API Reference

Base URL: `http://localhost:5000` (override in the frontend with
`REACT_APP_API_URL`)

| | |
|---|---|
| **Method** | OCR endpoints use `POST` only — anything else returns `405`; `/health` is `GET`, `/master-sessions/<id>` is `GET` / `PUT` / `DELETE` |
| **Content type** | `multipart/form-data` for image endpoints, JSON for session storage |
| **Max body size** | 16 MB (`MAX_CONTENT_LENGTH`) → `413` beyond that |
| **CORS** | enabled for all origins (`*`) |
| **Auth** | none — local-first, do not expose publicly |
| **Side effects** | the uploaded file is written to `uploads/<uuid>` and deleted before the response returns |

Most image endpoints accept an optional `lines` form field holding the OCR
result from the browser TrOCR worker (see [`POST /detect-lines`](#post-detect-lines--text-line-detector) below):

```json
[{"text": "Amit Kumar", "box": [60, 262, 300, 345], "conf": 0.9}]
```

When `lines` is present the server does **not** run any OCR itself — it only
uses OpenCV to preprocess the image and check ink. When `lines` is omitted the
server falls back to EasyOCR only if it happens to be installed locally;
otherwise it returns `400` with a clear error. Malformed `lines` JSON returns
`400`.

Two response shapes are used everywhere:

- **Success** → HTTP `200` with `"status": "success"` and data.
- **Handled failure** → HTTP `200` with `"status": "fail"` and an `error`
  string (the React app shows `error` in the red box whenever `status !== "success"`).
- **Rejected request** → HTTP `4xx/5xx` with an `error` string.

---

## `POST /detect-lines` — text-line detector

Lightweight OpenCV detector used by the browser TrOCR worker. It preprocesses
the image, removes table rules, finds horizontal text bands and splits table
cells / signature columns into separate crops. Single-character mark cells in a
table grid are skipped (they are not needed by the parsers and would make OCR
very slow).

### Request

| Form field | Type | Notes |
|------------|------|-------|
| `file` | file | **required**; sheet or register image |

### Success — `200`

```json
{
  "status": "success",
  "width": 1000,
  "height": 1250,
  "count": 17,
  "lines": [
    { "box": [64, 53, 442, 93] },
    { "box": [64, 205, 254, 236] }
  ]
}
```

`box` is `[x1, y1, x2, y2]` in the original image's pixel coordinates (the
preprocessing step preserves dimensions). Boxes already include padding for
TrOCR.

### Failure — `200`

```json
{ "status": "fail", "error": "No text lines detected. Check that the sheet is clear, in focus and written horizontally." }
```

### Errors

| HTTP | Body | Cause |
|------|------|-------|
| `400` | `{"error":"No file part"}` / `{"error":"No selected file"}` | missing upload |
| `400` | `{"status":"fail","error":"Unsupported or corrupted image."}` | undecodable file |
| `413` | — | over 16 MB |
| `500` | `{"status":"fail","error":"Could not process the image."}` | unexpected exception |

### Example

```bash
curl -X POST http://localhost:5000/detect-lines \
  -F "file=@3 Signature Sheet.png"
```

---

## `POST /upload` — signature attendance

Reads the name column, then checks the cell beside each name for ink.

### Request

| Form field | Type | Default | Notes |
|------------|------|---------|-------|
| `file` | file | — | **required**; any image format OpenCV can read (`.jpg`, `.jpeg`, `.png`, `.bmp`, `.webp`, `.tif`) |
| `side` | string | `right` | which side of the name holds the signature: `right`, `left`, `both`. Unknown values fall back to `right` |
| `lines` | JSON string | — | browser OCR lines (`[{text, box:[x1,y1,x2,y2], conf}]`); see above |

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
| `students[].confidence` | OCR confidence for that line (0–1); browser TrOCR lines send `0.9` |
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
| `400` | `{"status":"fail","error":"lines must be valid JSON."}` | malformed `lines` form field |
| `400` | `{"status":"fail","error":"Server OCR is not installed. Send browser OCR lines with the request."}` | no `lines` and no EasyOCR fallback |
| `413` | HTML (Flask default) | body over 16 MB |
| `500` | `{"status":"fail","error":"Could not process the image."}` | unexpected exception (details go to the server log) |

### Example

```bash
curl -X POST http://localhost:5000/upload \
  -F "file=@3 Signature Sheet.png" \
  -F "side=right"
```

With browser OCR lines:

```bash
curl -X POST http://localhost:5000/upload \
  -F "file=@3 Signature Sheet.png" \
  -F "side=right" \
  -F 'lines=[{"text":"Amit Kumar","box":[60,262,300,345],"conf":0.9}]'
```

---

## `POST /roster` — extract names for a roster

Reads only the name column from a roster sheet (no signature check). Used by
the Master Sheet page to build the student list once per session.

### Request

| Form field | Type | Notes |
|------------|------|-------|
| `file` | file | **required**; roster sheet image |
| `lines` | JSON string | optional browser OCR lines (same shape as `/upload`) |

### Success — `200`

```json
{
  "status": "success",
  "names": ["Amit Kumar", "Sara Singh", "Rahul Verma"],
  "count": 3
}
```

Names are returned top-to-bottom in visual order. Column headers such as
"Student Name" and "Roll No" are filtered out.

### Failure — `200`

```json
{ "status": "fail", "error": "No student names detected. Check that the name column is clear, in focus and written horizontally." }
```

### Errors

| HTTP | Body | Cause |
|------|------|-------|
| `400` | `{"error":"No file part"}` / `{"error":"No selected file"}` | missing upload |
| `400` | `{"status":"fail","error":"Unsupported or corrupted image."}` | undecodable file |
| `400` | `{"status":"fail","error":"lines must be valid JSON."}` | malformed `lines` field |
| `400` | `{"status":"fail","error":"Server OCR is not installed. Send browser OCR lines with the request."}` | no `lines` and no EasyOCR fallback |
| `413` | — | over 16 MB |
| `500` | `{"status":"fail","error":"Could not process the image."}` | unexpected exception |

### Example

```bash
curl -X POST http://localhost:5000/roster \
  -F "file=@3 Signature Sheet.png"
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
| `lines` | JSON string | — | optional browser OCR lines; flattened to tokens, with TrOCR artifacts (stray brackets, dropped slashes like `610` → `6/10`) normalized |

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
| `400` | `{"status":"fail","error":"lines must be valid JSON."}` | malformed `lines` field |
| `400` | `{"status":"fail","error":"Server OCR is not installed. Send browser OCR lines with the request."}` | no `lines` and no EasyOCR fallback |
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
| `lines` | JSON string | — | optional browser OCR lines (same normalization as `/monthly-summary`) |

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
takes no form fields besides `file` and the optional `lines`).

### Example

```bash
curl -X POST http://localhost:5000/ai-anomaly \
  -F "file=@2 3 Attendance.png"
```

---

## `GET /health`

Cheap liveness check for Render (does not touch OpenCV or any OCR engine).

```json
{ "status": "ok", "database": "turso" }
```

`database` is `"turso"` when `TURSO_DATABASE_URL` is configured, otherwise
`"sqlite"`.

---

## Master Sheet session storage

Sessions are stored in Turso when `TURSO_DATABASE_URL` is set (with
`TURSO_AUTH_TOKEN`), otherwise in a local SQLite file (`DATABASE_PATH`, default
`regisai.db`). The `master_sessions` table is created automatically. The
browser also keeps a copy in `localStorage` as an offline fallback.

### `PUT /master-sessions/<session_id>`

`session_id` must match `^[A-Za-z0-9_-]{8,80}$` (the UI generates ids like
`ms_...`). Body is a JSON object with at least `roster` (array); typical shape:

```json
{
  "title": "5-Day Seminar",
  "startDate": "2026-12-28",
  "numDays": 5,
  "side": "right",
  "roster": [{ "id": "s_...", "name": "Amit Kumar" }],
  "days": {
    "2026-12-28": { "present": { "s_...": true }, "updatedAt": "..." }
  },
  "createdAt": "..."
}
```

Upserts the session and returns `{ "status": "success", "id": "...", "updatedAt": "..." }`.
Missing `roster` / non-object body → `400`.

### `GET /master-sessions/<session_id>`

Returns `{ "status": "success", "session": { ... } }`, `404` when not found,
`400` for an invalid id.

### `DELETE /master-sessions/<session_id>`

Deletes the session; returns `{ "status": "success" }` (also when absent).

---

## Frontend integration notes

| | |
|---|---|
| Base URL | `REACT_APP_API_URL`, or `http://localhost:5000` in dev; same-origin in a production build served by Flask |
| Timeouts | `/detect-lines` and the OCR endpoints use a **180 s** axios timeout; TrOCR itself runs in the browser Web Worker before the final request |
| OCR client | `src/ocr.js` posts the image to `/detect-lines`, crops each box on a `<canvas>` (white margin, no source padding), converts the crop to grayscale (coloured paper tints hurt TrOCR accuracy), runs `Xenova/trocr-small-handwritten` (`dtype: "q8"`, `device: "wasm"`) in `src/workers/ocrWorker.js`, then sends `lines` JSON with the next request |
| Model caching | `env.allowLocalModels = false`, `env.useBrowserCache = true`; the ~64 MB quantized model is downloaded from Hugging Face once per browser |
| Errors | any `catch` shows a friendly message; `err.response.data.error` is preferred when present, else the local error message |
| Non-success | `status !== "success"` → render `error` in the red box and clear previous results |
| Corrections | Present/Absent flips are client-side only — the API is stateless and never receives them |
| Master Sheet | Calls `POST /roster` once for the roster, then `POST /upload` per day (both after browser OCR) and fuzzy-matches detected present names to the roster client-side; roster members missing from a day's sheet default to absent, and unmatched present names are added to the roster and marked present when the day is saved. The session is kept in `localStorage` under `regisai.masterSession.v1` and debounced-saved to `PUT /master-sessions/<id>` (deleted on Start New Session) |

---

## Testing the API without the UI

```bash
# health-ish check: expect 405 for GET
curl -i http://localhost:5000/upload

# minimal upload
curl -X POST http://localhost:5000/upload -F "file=@3 Signature Sheet.png"
```

Automated coverage for these contracts lives in
[`backend/tests/test_upload_endpoint.py`](../backend/tests/test_upload_endpoint.py),
[`backend/tests/test_roster_endpoint.py`](../backend/tests/test_roster_endpoint.py)
and [`backend/tests/test_detect_lines_endpoint.py`](../backend/tests/test_detect_lines_endpoint.py)
(OCR stubbed — no PyTorch required).
