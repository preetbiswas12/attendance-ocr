# Architecture

How RegisAi turns a signature-sheet photo into a Master Sheet entry.

- **[1. System overview](#1-system-overview)**
- **[2. Module map](#2-module-map)**
- **[3. Request lifecycle](#3-request-lifecycle)**
- **[4. Image preprocessing](#4-image-preprocessing)**
- **[5. Signature detection pipeline](#5-signature-detection-pipeline)**
- **[6. Error handling & cleanup](#6-error-handling--cleanup)**
- **[7. Security posture](#7-security-posture)**
- **[8. Tuning constants](#8-tuning-constants)**
- **[9. Known gaps & extension points](#9-known-gaps--extension-points)**

---

## 1. System overview

React UI plus browser OCR worker, one Flask service, Master Sheet sessions in
Turso (or local SQLite), JSON over HTTP.

```mermaid
flowchart TB
    subgraph Client["Browser — React 19 (CRA) + Web Worker"]
        direction LR
        R["React Router 7<br/>routes"]
        P["Page components<br/>useState + axios"]
        W["TrOCR worker<br/>Transformers.js · q8 WASM"]
        R --> P --> W
    end

    subgraph Server["Python — Flask"]
        direction LR
        E["/detect-lines · /upload · /roster · /parse-schedule<br/>/master-sessions · /health"]
        CV["OpenCV<br/>preprocess · line boxes · ink analysis"]
        DB[("Turso / SQLite<br/>master_sessions")]
        E --> CV
        E --> DB
    end

    P -- "image" --> E
    E -- "line boxes" --> W
    W -- "file + lines JSON" --> E
    CV -- "application/json<br/>(+ base64 overlay JPEG)" --> P

    FS[("uploads/&lt;uuid&gt;.&lt;ext&gt;<br/>deleted in finally")]
    E <--> FS

    style Client fill:#eef2ff,stroke:#4a4ae6
    style Server fill:#f0fdf4,stroke:#16a34a
```

OCR runs in the browser: `POST /detect-lines` returns OpenCV text-line boxes,
a Web Worker crops and reads them with `Xenova/trocr-small-handwritten`
(quantized ONNX, WASM), and the resulting `lines` JSON is sent with the image
to `/upload` or `/roster`. The backend can still use EasyOCR as a fallback if
it is installed locally and `lines` is omitted, but `backend/requirements.txt`
no longer installs it or PyTorch.

The dashboard at `/workplace` is the app's main page; `/` and unknown routes
redirect there. It exposes only the **Master Sheet** tool. `/master-sheet`,
`/help`, `/know-more` and `/developers` are the remaining routes.

**Key property:** every upload is written under a server-generated UUID name
and deleted in a `finally` block, so a crash mid-request never leaves files
behind and never lets a client choose a path.

---

## 2. Module map

| File | Responsibility |
|------|----------------|
| `backend/app.py` | Everything server-side: app setup, file helpers, preprocessing, `/detect-lines` detector, signature/roster detection, `/parse-schedule` endpoint, Master Sheet session endpoints, production static serving |
| `backend/schedule_parser.py` | Excel/CSV schedule + roster extraction: tabular, matrix, section-heading and template parsers, optional OpenAI-compatible AI normalisation, validation/fallback |
| `backend/db.py` | Master Sheet session storage (Turso via `libsql`, or SQLite fallback) |
| `src/api.js` | API base URL (`REACT_APP_API_URL` in dev, same-origin in production) |
| `src/ocr.js` | Browser OCR client: `/detect-lines`, canvas crops, Web Worker orchestration and progress |
| `src/workers/ocrWorker.js` | Transformers.js `image-to-text` pipeline for `Xenova/trocr-small-handwritten` (`dtype: "q8"`, `device: "wasm"`) |
| `src/App.js` | Route table (`/` redirects to `/workplace`; old tool routes redirect to the dashboard) |
| `src/pages/Workplace.js` | Dashboard with the Master Sheet card and header links |
| `src/pages/MasterSheetPage.js` | Roster setup, per-day/per-session schedule editor (manual + Excel/CSV import via `/parse-schedule`), per-session uploads, fuzzy matching (missing roster students default absent; unmatched present names are added to the roster), consolidated/single-session export, cloud sync |
| `src/pages/HelpPage.js`, `KnowMorePage.js`, `DevelopersPage.js` | Help FAQ, feature overview and developer credits |

Only Master Sheet sessions are persisted (Turso/SQLite plus a `localStorage`
copy).

---

## 3. Request lifecycle

`POST /upload` end to end (browser OCR path).

```mermaid
sequenceDiagram
    participant F as MasterSheetPage + ocr.js
    participant W as TrOCR worker
    participant L as /detect-lines
    participant A as /upload handler
    participant C as OpenCV
    participant D as detect_signatures()

    F->>L: multipart (file)
    L->>C: preprocess_image + detect_text_lines
    C-->>F: line boxes [{box}]
    F->>W: cropped line images (one at a time)
    W-->>F: text per line
    F->>A: multipart (file, side, lines JSON)
    A->>C: preprocess_image (or None → 400)
    A->>D: detect_signatures(processed, original, side, ocr_rows)
    D->>D: clean/filter names → rows → zones → ink
    D-->>A: {students, overlay}
    A-->>F: 200 {status, students, presentCount, totalCount, overlay}
    Note over A: finally → _cleanup(file, processed)
    F->>F: fuzzy-match present names to roster;<br/>missing roster students → absent; extra present names → new students
    F->>A: PUT /master-sessions/<id> (debounced)
    F-->>UI: review table + scan preview
```

`/upload` and `/roster` only call the optional server EasyOCR reader when
`lines` is omitted. If neither is available they return a `400` explaining that
browser OCR lines are required.

The `finally` block runs on **every** path — success, `400`, and the `500`
produced by the catch-all `except`.

---

## 4. Image preprocessing

Shared by all image endpoints (`/detect-lines`, `/upload`, `/roster`).

```mermaid
flowchart LR
    A["cv2.imread<br/>grayscale"] --> B["GaussianBlur<br/>3×3"]
    B --> C["adaptiveThreshold<br/>GAUSSIAN · block 31 · C 15"]
    C --> D["_processed.ext<br/>written to disk"]
    D --> E["detect_text_lines()<br/>line boxes for browser OCR"]
    D --> F["ink mask =<br/>bitwise_not(this)"]
```

Why this order:

1. **Grayscale** — colour is noise for both OCR and ink counting.
2. **Gaussian blur 3×3** — kills scanner speckle so a 1-px dust fleck doesn't
   become a "signature".
3. **Adaptive threshold** — follows local illumination, so a photo with a
   shadow across one corner still comes out as clean black-on-white. A global
   (Otsu) threshold would fail on uneven lighting.

The output is used twice: `detect_text_lines()` finds the crops the browser
worker reads (and the optional EasyOCR fallback would read it directly), while
`bitwise_not` of it becomes the **ink mask** where ink = 255 and paper = 0.
Preprocessing never resizes, so detected boxes and overlay coordinates match
the original image.

If `cv2.imread` returns `None` (corrupt file, wrong format), preprocessing
returns `None` and the endpoint answers `400` instead of crashing.

---

## 5. Signature detection pipeline

```mermaid
flowchart TD
    A["Photo of the signature sheet"] --> B["Save uploads/uuid.ext"]
    B --> C{"cv2.imread readable?"}
    C -- no --> E1["400 · unsupported or corrupted image"]
    C -- yes --> D["Preprocess → binary image"]
    D --> E["Browser TrOCR lines<br/>→ (bbox, text, confidence)"]
    E --> F{"any name candidates?"}
    F -- none --> E2["fail · no student names detected"]
    F -- ok --> G["Filter candidates → name lines"]
    G --> H["Sort top → bottom"]
    H --> I["Split rows at midpoints<br/>between consecutive name centres"]
    I --> J["Build signature zone(s)<br/>right · left · both"]
    J --> K["Count ink pixels and<br/>connected components per zone"]
    K --> L{"ink ≥ 8<br/>or blob ≥ 3 px?"}
    L -- yes --> M["PRESENT"]
    L -- no --> N["ABSENT"]
    M --> O["JSON + annotated overlay JPEG"]
    N --> O
    O --> P["finally → delete temp files"]

    style M fill:#dcfce7,stroke:#16a34a
    style N fill:#fee2e2,stroke:#dc2626
```

### 5.0 Text-line detector and browser OCR

`POST /detect-lines` (`detect_text_lines()`) is a small OpenCV projection
detector:

1. Binarize the processed image and subtract long horizontal/vertical rules
   (morphological opening, kernel ≈ 1/22 of the shorter side), then drop tiny
   specks and thin leftover rule fragments.
2. Find horizontal bands of ink (row projection, merging gaps smaller than
   ~0.4 % of height) and discard bands that are too short or too tall.
3. Split each band at wide horizontal gaps (word spaces stay together; name
   and signature columns separate). In tables, tall vertical rules are
   detected and each cell becomes its own crop; single-character mark cells
   (P/A/date columns) are skipped so TrOCR only reads names.
4. Grid-cell boxes are tightened to the ink extent and clipped inside the
   table borders, so border lines never reach TrOCR as stray `I`/`(`/`)`.

The browser (`src/ocr.js`) crops each box on a `<canvas>` (with a white
margin, no extra source padding), converts the crop to grayscale (photos of
paper carry a colour tint that makes TrOCR misread names), sends it to
`src/workers/ocrWorker.js`, and runs `Xenova/trocr-small-handwritten` with
`dtype: "q8"` and `device: "wasm"`. The model is cached by the browser after
the first scan. Results are sent as the `lines` form field.

### 5.1 Filtering OCR output into name lines

Browser lines (or EasyOCR fallback rows) contain every text-looking thing in
the image — including signatures it mistakes for words, and column headers.
The server cleans stray edge punctuation/brackets and runs four filters in
order:

```mermaid
flowchart TD
    A["OCR rows (bbox, text, conf)"] --> B{"confidence ≥ 0.35?"}
    B -- no --> X["drop"]
    B -- yes --> C{"≥2 letters, and<br/>no word is a header word?"}
    C -- no --> X
    C -- yes --> D["one candidate per visual line<br/>overlapping boxes → keep highest conf"]
    D --> E{"≥3 lines?"}
    E -- no --> G["keep all"]
    E -- yes --> F["keep lines whose x-start is within<br/>15% of image width of the median"]
    F --> G
    G --> H["sorted top → bottom"]
```

- **Header words** — `NAME_STOPWORDS` is matched *per word*, so
  `"Student Name"` is rejected because of `name`, while `"Anil Yadav"` passes.
- **Line merging** — a signature OCR'd as `"Amit"` next to the real
  `"Rahul Verma"` overlaps it vertically; only the higher-confidence box wins
  (browser lines all carry `0.9`, so the earlier left-hand name crop wins).
- **Column alignment** — real names start at nearly the same x. Anything far
  off the median (a centred title, a scribble on the right) is dropped.

`POST /roster` reuses this name extraction without the ink scan, so the same
roster sheet can seed a Master Sheet session.

### 5.2 Row geometry

Each name owns a vertical band and a horizontal zone; the band is what makes
rows independent.

| Rule | Why |
|------|-----|
| Band = `ymin(name) - 2` → midpoint of the two name **centres** | A tall signature that starts above the next name's top still belongs to its own row — splitting at the next `ymin` credited it to the student above |
| Zone = `xmax(name) + 4` → page edge (`side=right`) | Only the cell *beside* the name is inspected, so the name's own ink can never count as a signature |
| `side=left` → `0` → `xmin - 4`; `side=both` → both slices | Layout varies between sheets; `both` **unions** the two slices rather than checking only the first usable one |
| No usable zone → treated as absent, zone skipped in the overlay | A name running off the page edge has nowhere to sign |

### 5.3 Scoring a cell

```python
total_ink = count of non-zero pixels in the zone
marks     = connected components with area >= MIN_MARK_BLOB
present   = total_ink >= MIN_MARK_INK  or  marks > 0
```

Two criteria instead of one because they catch different things:

- **blob count** catches a small deliberate mark (a dot, a tick) while ignoring
  sub-3-px dust;
- **total ink** catches a faint or very thin stroke that fragments into
  components below the blob size.

### 5.4 Overlay preview

The response includes a base64 JPEG so the professor can audit the judgement:

- **orange box** — the name the OCR read;
- **green box** — signature cell that produced `PRESENT`;
- **red box** — cell that produced `ABSENT`, with the label `ABSENT`.

Drawn on the *original* colour image (coordinates match because preprocessing
never resizes), quality 85.

### 5.5 Master Sheet matching

Master Sheet does the roster matching client-side in
`src/pages/MasterSheetPage.js` (`matchPresent`) with a fuzzy name score
(`MATCH_THRESHOLD = 0.72`) combining full-string and token-level Levenshtein
similarity:

1. Every roster student starts as **absent**.
2. Detected present names are matched to roster names (highest scores first,
   one-to-one).
3. Any unmatched present name is added as a new student and marked **present**
   (deduplicated against existing new names). Extra absent names are ignored.
4. New students are shown as `(new)` in the review table and are merged into
   `session.roster` only when **Save Day Attendance** is clicked.

### 5.6 Sessions per day and Excel/CSV schedule parsing

A Master Sheet session stores an optional schedule and per-session attendance:

- `schedule[date]` is an ordered list of `{ id, name, from, to }`. A date with
  no entry (or an empty schedule) uses one implicit `Full day` session with id
  `"day"` so existing single-sheet usage and legacy saved sessions still work.
- `days[date][sessionId]` holds `{ present, updatedAt }`. Legacy sessions with
  `days[date] = { present, updatedAt }` are normalised to the `"day"` session on
  load.
- The Setup tab can keep one session list for every day or edit each day
  separately (including copying the first day's sessions to all days). Times
  are validated (`From` must be before `To`).
- The Master Sheet computes one column per `(date, session)` slot; the
  denominator for percentages is the number of **marked slots**, not the raw
  number of days.

`POST /parse-schedule` (`backend/schedule_parser.py`) converts an uploaded
workbook/CSV into `schedule`, `templateSessions`, `roster`, optional `title`,
`startDate`/`endDate` and warnings:

1. **Extract** every sheet into a clean string grid (`.xlsx`/`.xlsm` via
   `openpyxl`, `.xls` via `xlrd`, CSV/TSV decoded as text).
2. **Rule parsers** run on each sheet: header-based tables (`Date`, `Day`,
   `Session`, `From`, `To`, `Time`/`Timing`), wide matrices with timed column
   headers, day section headings, and a headerless date + time-range heuristic.
   `Day N`/numeric day columns resolve against the optional `startDate`; a sheet
   with sessions but no dates becomes `templateSessions`. Roster-like sheets
   yield names.
3. **Optional AI normalisation** runs only when an API key is present
   (`AI_API_KEY` / `OPENAI_API_KEY` / `KILO_API_KEY`, optional base URL/model).
   The sheet text is sent through an OpenAI-compatible chat-completions call;
   the JSON payload is validated and merged with the rule output, and any
   failure keeps the deterministic result (`source: "rules"`).
4. **Validation** drops malformed rows, deduplicates sessions and roster names,
   normalises times to `HH:MM` and reports non-fatal warnings.

The frontend merges the response into the Setup form: dated schedules set the
start date and day count (up to 60 days), template sessions switch the editor
to the shared-sessions mode, and parsed roster names replace the roster only
after confirmation (or when it is empty).

---

## 6. Error handling & cleanup

```mermaid
stateDiagram-v2
    [*] --> Saved: _save_upload()
    Saved --> BadImage: imread → None
    Saved --> Preprocessed: preprocess_image()
    BadImage --> [*]: 400 + cleanup
    Preprocessed --> Ocr: parse lines / readtext fallback
    Ocr --> NoNames: no name lines
    Ocr --> Scored: names found
    NoNames --> [*]: fail + cleanup
    Scored --> Done: 200 JSON
    Done --> [*]: cleanup
    Ocr --> Crashed: unexpected exception
    Scored --> Crashed: unexpected exception
    Crashed --> [*]: 500 + log.exception + cleanup
```

| Concern | Handling |
|---------|----------|
| Missing file / empty filename | `400 {"error": ...}` |
| Non-image or corrupt payload | `400 {"status":"fail"}` — checked before preprocessing |
| No readable names | `200 {"status":"fail", "error": ...}` (the UI treats non-`success` as an error) |
| Malformed `lines` JSON | `400 {"status":"fail", "error": "lines must be valid JSON."}` |
| No `lines` and no EasyOCR fallback | `400 {"status":"fail", "error": "Server OCR is not installed. Send browser OCR lines with the request."}` |
| Anything else | `500 {"status":"fail"}` + `log.exception` — no traceback in the response |
| Upload > 16 MB | `413` from Flask `MAX_CONTENT_LENGTH` |
| Temp files | deleted in `finally` on every path |
| Server-side logging | `logging` (`regisai` logger), never `print` |

---

## 7. Security posture

| Measure | Detail |
|---------|--------|
| Path traversal | Filenames are ignored; files are stored as `uploads/<uuid>.<ext>` with the extension allow-listed |
| Filename collisions | UUID names make concurrent uploads safe |
| Upload size | `MAX_CONTENT_LENGTH = 16 MB` |
| Debugger | `debug=True` only when `FLASK_DEBUG=1` — off by default |
| CORS | `origins: "*"` — fine for local use, **must** be restricted before any public deployment |
| Authentication | **none** — the API is local-first and trusts the network it runs on |
| Temp data | uploads are deleted immediately after processing; only the Master Sheet session JSON is persisted |

See [roadmap](../README.md#roadmap) for the auth/CORS items.

---

## 8. Tuning constants

All at the top of `backend/app.py`.

| Constant | Default | Effect if raised | Effect if lowered |
|----------|---------|------------------|-------------------|
| `MIN_MARK_INK` | `8` | faint/thin marks stop counting as present | dust and speckle start counting |
| `MIN_MARK_BLOB` | `3` | tiny dots no longer count | scanner noise counts as a signature |
| `MIN_NAME_CONF` | `0.35` | fewer junk "names", but sloppy handwriting gets dropped | more rows, more false names |
| `NAME_STOPWORDS` | header words | more header variants rejected | headers may become phantom students |
| column-alignment tolerance | `15 %` of width | more stray lines survive as rows | tight/centred columns get pruned |
| `MAX_CONTENT_LENGTH` | `16 MB` | bigger photos accepted | large phone photos rejected |
| OCR `detail` (EasyOCR fallback only) | `1` for `/upload`, `0` for `/roster` | — | `detail=1` also yields confidences, which is what `MIN_NAME_CONF` consumes |
| TrOCR model (`src/workers/ocrWorker.js`) | `Xenova/trocr-small-handwritten`, `q8`, `wasm` | `max_new_tokens=48`, `num_beams=1` | ~64 MB cached browser download |
| Line detector kernel (`detect_text_lines`) | ≈ shorter side / 22 | catches longer rules but may eat long strokes | shorter rules may glue rows |
| Grid-cell mark filter | ink span < 0.8 × band height | risks dropping short names | extra TrOCR calls on single marks |
| Master Sheet `MATCH_THRESHOLD` (`src/pages/MasterSheetPage.js`) | `0.72` | stricter matching (more new students added) | looser matching (more false roster matches) |

**If people are wrongly marked absent:** lower `MIN_MARK_BLOB` to `2`, or widen
the zone (`side=both`).

**If empty cells are wrongly marked present:** raise `MIN_MARK_INK` to `16`,
and make sure the sheet has no ruled lines in the signature column.

---

## 9. Known gaps & extension points

| Gap | Where it bites | Extension |
|-----|----------------|-----------|
| Ruled lines / table borders in the signature column | the ink check still counts the rule → everyone present | subtract detected rules from the ink mask too |
| OCR accuracy on real handwriting is unverified | tests stub both OCR paths; TrOCR reads one cropped line and may hallucinate on signature scribbles | run in a real browser, add a fixture set of photographed sheets, keep manual corrections |
| Browser OCR needs CDN/model network on first use | offline/intranet deployments fail until cached | self-host the ONNX model and WASM runtime under `public/` |
| Fuzzy matching can add an OCR misread as a new student | present extras are added on save | review `(new)` rows before saving, or tune `MATCH_THRESHOLD` |
| Only Master Sheet sessions persist | users on another device need the same browser to read local-only sessions if cloud fails | add auth/session lookup and restore from `/master-sessions/<id>` |
| Excel/CSV schedule parser is heuristic | unusual merged cells or free-form timetables may need manual editing after import | review the Setup tab, or configure an OpenAI-compatible AI key for a second normalisation pass |
| AI schedule parsing depends on an external provider | without a key only the rule parser runs; with a key, workbook text leaves the server to that provider | keep keys optional, redact/limit sheet text, always validate the response |
| No auth, open CORS | unsafe beyond localhost | API key / session auth + an origin allow-list |
