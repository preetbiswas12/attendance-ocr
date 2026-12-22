# Architecture

How RegisAi turns a photo into an attendance decision.

- **[1. System overview](#1-system-overview)**
- **[2. Module map](#2-module-map)**
- **[3. Request lifecycle](#3-request-lifecycle)**
- **[4. Image preprocessing](#4-image-preprocessing)**
- **[5. Signature detection pipeline](#5-signature-detection-pipeline)**
- **[6. Monthly Summarizer parsing](#6-monthly-summarizer-parsing)**
- **[7. AttendIQ anomaly rules](#7-attendiq-anomaly-rules)**
- **[8. Error handling & cleanup](#8-error-handling--cleanup)**
- **[9. Security posture](#9-security-posture)**
- **[10. Tuning constants](#10-tuning-constants)**
- **[11. Known gaps & extension points](#11-known-gaps--extension-points)**

---

## 1. System overview

Two processes, no database, JSON over HTTP.

```mermaid
flowchart TB
    subgraph Client["Browser — React 19 (CRA)"]
        direction LR
        R["React Router 7<br/>8 routes"]
        P["Page components<br/>useState + axios"]
        R --> P
    end

    subgraph Server["Python — Flask"]
        direction LR
        E["3 endpoints<br/>/upload · /monthly-summary · /ai-anomaly"]
        CV["OpenCV<br/>preprocess + ink analysis"]
        OCR["EasyOCR<br/>text + boxes + confidence"]
        PY["stdlib re / json<br/>row parsing & rules"]
        E --> CV --> OCR --> PY
    end

    P -- "multipart/form-data" --> E
    PY -- "application/json<br/>(+ base64 overlay JPEG)" --> P

    FS[("uploads/&lt;uuid&gt;.&lt;ext&gt;<br/>deleted in finally")]
    E <--> FS

    style Client fill:#eef2ff,stroke:#4a4ae6
    style Server fill:#f0fdf4,stroke:#16a34a
```

**Key property:** every upload is written under a server-generated UUID name
and deleted in a `finally` block, so a crash mid-request never leaves files
behind and never lets a client choose a path.

---

## 2. Module map

| File | Responsibility |
|------|----------------|
| `backend/app.py` | Everything server-side: app setup, file helpers, preprocessing, signature detection, register parsing, anomaly rules, endpoints |
| `src/App.js` | Route table |
| `src/pages/MarkAttendancePage.js` | Signature scan UI, manual correction, message generation |
| `src/pages/MonthlySummarizerPage.js` | Register table, CSV export, debarment notice |
| `src/pages/AttendIQPage.js` | Anomaly table + summary |
| `src/pages/Workplace.js` | Dashboard cards linking the three tools |

There is no data layer — the API is stateless and the browser holds results
until they're copied or exported.

---

## 3. Request lifecycle

`POST /upload` end to end.

```mermaid
sequenceDiagram
    participant F as MarkAttendancePage
    participant A as /upload handler
    participant H as file helpers
    participant C as OpenCV
    participant O as EasyOCR
    participant D as detect_signatures()

    F->>A: multipart (file, side)
    A->>H: _save_upload(file)
    H-->>A: uploads/uuid.ext
    A->>C: preprocess_image(path)
    C-->>A: processed path (or None → 400)
    A->>D: detect_signatures(processed, original, side)
    D->>O: readtext(detail=1)
    O-->>D: [(bbox, text, conf)]
    D->>D: filter names → rows → zones → ink
    D-->>A: {students, overlay}
    A-->>F: 200 {status, students, presentCount, totalCount, overlay}
    Note over A: finally → _cleanup(file, processed)
    F-->>UI: table + scan preview
```

The `finally` block runs on **every** path — success, `400`, and the
`500` produced by the catch-all `except`.

---

## 4. Image preprocessing

Shared by all three endpoints.

```mermaid
flowchart LR
    A["cv2.imread<br/>grayscale"] --> B["GaussianBlur<br/>3×3"]
    B --> C["adaptiveThreshold<br/>GAUSSIAN · block 31 · C 15"]
    C --> D["_processed.ext<br/>written to disk"]
    D --> E["OCR reads this"]
    D --> F["ink mask =<br/>bitwise_not(this)"]
```

Why this order:

1. **Grayscale** — colour is noise for both OCR and ink counting.
2. **Gaussian blur 3×3** — kills scanner speckle so a 1-px dust fleck doesn't
   become a "signature".
3. **Adaptive threshold** — follows local illumination, so a photo with a
   shadow across one corner still comes out as clean black-on-white. A global
   (Otsu) threshold would fail on uneven lighting.

The output is used twice: EasyOCR reads it, and `bitwise_not` of it becomes the
**ink mask** where ink = 255 and paper = 0.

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
    D --> E["EasyOCR readtext detail=1<br/>→ (bbox, text, confidence)"]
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

### 5.1 Filtering OCR output into name lines

EasyOCR returns every text-looking thing in the image — including signatures
it mistakes for words, and column headers. Four filters run in order:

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
  `"Rahul Verma"` overlaps it vertically; only the higher-confidence box wins.
- **Column alignment** — real names start at nearly the same x. Anything far
  off the median (a centred title, a scribble on the right) is dropped.

### 5.2 Row geometry

Each name owns a vertical band and a horizontal zone; the band is what makes
rows independent.

```
     x=0                                               x=width
      ┌──────────────────────────────────────────────────────┐
      │  Student Name            Signature                   │  ← header (filtered out)
      ├──────────────────────────────────────────────────────┤
      │                                                      │
      │  Amit Kumar  ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄  │  ← ink found → PRESENT
      │  [name bbox]  [zone = name.xmax + 4 … page edge]    │
      ├ ─ ─ ─ ─ ─ ─ ─ midpoint between the two centres ─ ─ ─ ┤  ← row boundary
      │                                                      │
      │  Sara Singh                                          │  → ABSENT
      │  [name bbox]  [empty zone]                           │
      └──────────────────────────────────────────────────────┘
```

| Rule | Why |
|------|-----|
| Band = `ymin(name) − 2` … midpoint of the two name **centres** | A tall signature that starts above the next name's top still belongs to its own row — splitting at the next `ymin` credited it to the student above |
| Zone = `xmax(name) + 4` … page edge (`side=right`) | Only the cell *beside* the name is inspected, so the name's own ink can never count as a signature |
| `side=left` → `0` … `xmin − 4`; `side=both` → both slices | Layout varies between sheets; `both` **unions** the two slices rather than checking only the first usable one |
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

Thresholds are documented in [§10](#10-tuning-constants).

### 5.4 Overlay preview

The response includes a base64 JPEG so the professor can audit the judgement:

- **orange box** — the name the OCR read;
- **green box** — signature cell that produced `PRESENT`;
- **red box** — cell that produced `ABSENT`, with the label `ABSENT`.

Drawn on the *original* colour image (coordinates match because preprocessing
never resizes), quality 85.

---

## 6. Monthly Summarizer parsing

`/monthly-summary` and `/ai-anomaly` share the same sequential row parser;
only the post-processing differs.

```mermaid
flowchart TD
    A["OCR lines (detail=0)"] --> B{"line is digits only<br/>after stripping | and . ?"}
    B -- no --> Z["i += 1 · next line"] --> B
    B -- yes --> C["roll = line"]
    C --> D["scan forward collecting<br/>name parts: alphabetic, no '/'<br/>stop at next roll or a ratio"]
    D --> E{"next line matches<br/>'digits / digits' ?"}
    E -- no --> F["row dropped<br/>percent unknown"]
    E -- yes --> G["percent = attended / total × 100"]
    G --> H{"percent < debarPercent?"}
    H -- yes --> I["status = Debarred"]
    H -- no --> J["status = OK"]
    I --> K["append {roll, name, percent, status}"]
    J --> K
    K --> L["i = j + 1"]
    L --> B
    F --> L
```

Behavioural notes:

- The ratio pattern is **unanchored**, so `12/05/2026` or a page number can
  match as an attendance ratio — see [known gaps](#11-known-gaps--extension-points).
- Rows that don't parse are **silently dropped**; the endpoint returns
  `detected` (how many rows survived) but nothing about how many didn't.
- `debarPercent` comes from the form (`0–100`, default 75) and is validated
  before use — a non-numeric value is a `400`, not a `500`.

---

## 7. AttendIQ anomaly rules

Deterministic thresholds on the parsed percentage — no model is involved
despite the name.

```mermaid
flowchart TD
    X["percent"] --> C1{"≤ 60?"}
    C1 -- yes --> M["Medical Case<br/>an 'M' mark → 'frequent medical leaves'<br/>otherwise → 'possibly medical reasons'"]
    C1 -- no --> C2{"< 70?"}
    C2 -- yes --> PT["Participation Case<br/>'E' mark → 'participation in events'<br/>otherwise → 'possibly events'"]
    C2 -- no --> C3{"< 75?"}
    C3 -- yes --> LA["Low Attendance<br/>'no special reason detected'"]
    C3 -- no --> N["Normal<br/>'attendance is regular'"]
```

| Range | Classification | Notes |
|-------|----------------|-------|
| ≤ 60 % | Medical Case | `marks_list` is scanned for `M`; both branches return the same classification, only the reason differs |
| 60–70 % | Participation Case | scanned for `E` |
| 70–75 % | Low Attendance | — |
| ≥ 75 % | Normal | matches the usual 75 % debarment bar |

The **Need (%)** column in the UI is computed client-side as `75 − percent`,
and the summary counts are produced server-side in `analysis_text`.

> The 75 % bar appears in three places: `debarPercent` default, the AttendIQ
> `Need` column, and these thresholds. Consolidating them into one config
> object is listed in the [roadmap](../README.md#-roadmap).

---

## 8. Error handling & cleanup

```mermaid
stateDiagram-v2
    [*] --> Saved: _save_upload()
    Saved --> BadImage: imread → None
    Saved --> Preprocessed: preprocess_image()
    BadImage --> [*]: 400 + cleanup
    Preprocessed --> Ocr: readtext()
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
| Anything else | `500 {"status":"fail"}` + `log.exception` — no traceback in the response |
| Upload > 16 MB | `413` from Flask `MAX_CONTENT_LENGTH` |
| Temp files | deleted in `finally` on every path |
| Server-side logging | `logging` (`regisai` logger), never `print` |

---

## 9. Security posture

| Measure | Detail |
|---------|--------|
| Path traversal | Filenames are ignored; files are stored as `uploads/<uuid>.<ext>` with the extension allow-listed |
| Filename collisions | UUID names make concurrent uploads safe |
| Upload size | `MAX_CONTENT_LENGTH = 16 MB` |
| Debugger | `debug=True` only when `FLASK_DEBUG=1` — off by default |
| CORS | `origins: "*"` — fine for local use, **must** be restricted before any public deployment |
| Authentication | **none** — the API is local-first and trusts the network it runs on |
| Temp data | uploads are deleted immediately after processing; nothing is persisted |

See [roadmap](../README.md#-roadmap) for the auth/CORS items.

---

## 10. Tuning constants

All at the top of `backend/app.py`.

| Constant | Default | Effect if raised | Effect if lowered |
|----------|---------|------------------|-------------------|
| `MIN_MARK_INK` | `8` | faint/thin marks stop counting as present | dust and speckle start counting |
| `MIN_MARK_BLOB` | `3` | tiny dots no longer count | scanner noise counts as a signature |
| `MIN_NAME_CONF` | `0.35` | fewer junk "names", but sloppy handwriting gets dropped | more rows, more false names |
| `NAME_STOPWORDS` | header words | more header variants rejected | headers may become phantom students |
| column-alignment tolerance | `15 %` of width | more stray lines survive as rows | tight/centred columns get pruned |
| `MAX_CONTENT_LENGTH` | `16 MB` | bigger photos accepted | large phone photos rejected |
| OCR `detail` | `1` for `/upload`, `0` elsewhere | — | `detail=1` also yields confidences, which is what `MIN_NAME_CONF` consumes |

**If people are wrongly marked absent:** lower `MIN_MARK_BLOB` to `2`, or widen
the zone (`side=both`).

**If empty cells are wrongly marked present:** raise `MIN_MARK_INK` to `16`,
and make sure the sheet has no ruled lines in the signature column.

---

## 11. Known gaps & extension points

| Gap | Where it bites | Extension |
|-----|----------------|-----------|
| Ruled lines / table borders in the signature column | every cell contains ink → everyone present | detect long horizontal/vertical lines with Hough or morphological opening and subtract them from the ink mask |
| OCR accuracy on real handwriting is unverified | tests stub EasyOCR | run `backend/tests` with the real reader, add a fixture set of photographed sheets |
| Rows dropped without notice (monthly/AttendIQ) | a partial table looks complete | return `skipped` and render it in the UI |
| Unanchored `attended/total` regex | dates and page numbers match | anchor the pattern and require `total` to be plausible |
| Thresholds duplicated in 3 places | changing the bar means editing 3 files | one `THRESHOLDS` config returned to the client |
| No persistence | refreshing loses results | SQLite + a class roster; then signature verification becomes possible |
| Single parser duplicated across two endpoints | the two already drift (`attendance_mark_pattern` differs) | extract `parse_register()` |
| No auth, open CORS | unsafe beyond localhost | API key / session auth + an origin allow-list |
