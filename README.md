# RegisAi — Master Attendance Sheet

> Upload a roster once, split each day into timed sessions (manually or from an
> Excel/CSV schedule), mark each session from its signature sheet, and export one
> consolidated Master Sheet for any date range or single day.

Manual attendance is slow and error-prone. RegisAi reads the signature sheet for
you: a lightweight **OpenCV** detector finds text lines, **TrOCR Small
Handwritten** runs in the browser (Transformers.js / ONNX WASM Web Worker) to
read the handwriting, and **OpenCV** on the server checks whether anything was
written beside each name. The UI lets you correct anything it got wrong before
saving a day.

<table>
  <tr>
    <td width="50%">
      <img src="./3%20Signature%20Sheet.png" width="380" alt="Demo signature sheet">
      <br><sub><b>Input:</b> a signature sheet — a name column with a mark beside it (a signature, a tick, even a dot).</sub>
    </td>
  </tr>
</table>

---

## Features

| Tool | Route | Backend endpoints | What you get |
|------|-------|-------------------|--------------|
| **Master Sheet** | `/master-sheet` | `POST /parse-schedule` + `POST /roster` + `POST /upload` | Upload a roster once, set a date range (e.g. a 5-day seminar), optionally add multiple timed sessions per day manually or by importing an Excel/CSV schedule (AI-assisted when configured), mark each session from its signature sheet, then view/export a consolidated master sheet or any single day/session |

Scheduling and Excel import:

- A day can have **any number of sessions**, each with a name and From/To time.
  The same sessions can apply to every day in the range, or each day can be
  edited separately.
- **Import schedule from Excel / CSV** sends the file to `POST /parse-schedule`.
  It understands `Date / Session / From / To` tables, `Day / Session / Timing`
  rows, timed session matrices, day-by-day headings and template sheets, and
  also pulls student names from roster sheets in the same workbook.
- When an OpenAI-compatible API key is configured (`AI_API_KEY` /
  `OPENAI_API_KEY` / `KILO_API_KEY`), the workbook text is sent to that model for
  normalisation; any AI failure falls back to the built-in rule parser. Without
  a key the rule parser runs entirely offline.
- Times and sessions stay editable in the Setup tab after import; dates with
  no configured sessions fall back to one whole-day attendance sheet.

How matching works:

- Detected **present** names are fuzzy-matched to the roster.
- Roster students who do **not** appear on that day's sheet default to **Absent**.
- A present name that is not on the roster (for example, a student added by hand
  at the end of the sheet) is shown as **(new)**, marked Present, and added to
  the roster when the day is saved.
- Every row can be toggled Present/Absent before saving.

The dashboard lives at **`/workplace`** and is the app's main page; `/` redirects
there. It has only the Master Sheet card. Help, "Why RegisAi?" and Developers
pages are linked from the dashboard header.

**Detection rules**

- Any ink beside a name counts as **present** — signature, initials, tick, or a single dot.
- An empty cell counts as **absent**.
- Column headers ("Student Name", "Roll No") are never turned into phantom students.
- Every row can be clicked to flip Present/Absent before saving.

---

## Architecture

```mermaid
flowchart TB
    subgraph FE["Frontend — React 19 + CRA · localhost:3000"]
        direction TB
        D["Dashboard /workplace"]
        M["Master Sheet /master-sheet"]
        OCR["Browser OCR worker<br/>TrOCR Small Handwritten · q8 WASM"]
        D --> M --> OCR
    end

    subgraph BE["Backend — Flask · localhost:5000"]
        direction TB
        API["/detect-lines · /upload · /roster<br/>/parse-schedule · /master-sessions · /health"]
        PRE["preprocess_image()<br/>grayscale → Gaussian blur → adaptive threshold"]
        DET["detect_text_lines()<br/>text-line boxes"]
        LOGIC["signature detector<br/>name filtering + ink scan"]
        DB[("Turso / SQLite<br/>master_sessions")]
        API --> PRE
        PRE --> DET
        PRE --> LOGIC
        API --> DB
    end

    M -- "image" --> API
    DET -- "line boxes" --> OCR
    OCR -- "file + lines JSON" --> API
    LOGIC -- "JSON (+ overlay JPEG)" --> FE

    style FE fill:#eef2ff,stroke:#4a4ae6
    style BE fill:#f0fdf4,stroke:#16a34a
```

The full pipeline, geometry rules and design decisions live in
**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

### End-to-end flow (Master Sheet day upload)

```mermaid
sequenceDiagram
    actor P as Professor
    participant UI as React app + TrOCR worker
    participant API as Flask API
    participant CV as OpenCV

    P->>UI: pick date and session, choose signature sheet photo
    UI->>API: POST /detect-lines (file)
    API->>CV: preprocess → detect text-line boxes
    CV-->>UI: boxes [{x1, y1, x2, y2}]
    UI->>UI: crop each line, run TrOCR in Web Worker
    UI->>API: POST /upload (multipart: file, side, lines JSON)
    API->>CV: preprocess → match OCR names → scan cells → count ink
    CV-->>UI: students[] + presentCount + annotated overlay
    UI->>UI: fuzzy-match present names, default missing roster members to absent
    UI-->>P: review table (existing + new names) and scan preview
    P->>UI: correct any row, click Save Day Attendance
```

---

## Quick start

**Prerequisites:** Python 3.10+, Node 18+

```bash
# 1. Backend — http://localhost:5000
cd backend
pip install -r requirements.txt
python app.py

# 2. Frontend — http://localhost:3000 (new terminal)
npm install
npm start
```

> **First scan:** the browser downloads the quantized TrOCR model (~64 MB)
> from Hugging Face into the browser cache, and loads the ONNX WASM runtime
> from jsDelivr. The backend itself only needs Flask/OpenCV — no PyTorch and no
> EasyOCR model download. Requires a modern browser with WebAssembly and Web
> Workers (current Chrome, Edge, Firefox or Safari).

| Variable | Default | Purpose |
|----------|---------|---------|
| `REACT_APP_API_URL` | `http://localhost:5000` (dev), same-origin (prod build) | Where the React app sends requests |
| `TURSO_DATABASE_URL` | *(unset)* | Turso database URL (`libsql://…`). When set, Master Sheet sessions are stored in Turso; otherwise a local `regisai.db` SQLite file is used |
| `TURSO_AUTH_TOKEN` | *(unset)* | Turso database token |
| `DATABASE_PATH` | `regisai.db` | SQLite fallback path (used only when `TURSO_DATABASE_URL` is unset) |
| `AI_API_KEY` (or `OPENAI_API_KEY` / `KILO_API_KEY`) | *(unset)* | Optional OpenAI-compatible key for AI-assisted schedule parsing; without it `/parse-schedule` uses the built-in rule parser |
| `AI_BASE_URL` (or `OPENAI_BASE_URL`) | `https://api.openai.com/v1` | Chat-completions base URL for the AI schedule parser |
| `AI_MODEL` (or `OPENAI_MODEL`) | `gpt-4o-mini` | Model name for the AI schedule parser |

---

## Deploy on Render (frontend + backend in one service + Turso)

The production build is served by Flask itself, so **one Render Web Service**
hosts both the React frontend and the Python API on the same origin.

### 1. Create the Turso database

```bash
# Install the Turso CLI, then:
turso auth signup
turso db create regisai
turso db show regisai --url        # -> libsql://regisai-<org>.turso.io
turso db tokens create regisai     # -> long token string
```

Save the URL as `TURSO_DATABASE_URL` and the token as `TURSO_AUTH_TOKEN`.
The `master_sessions` table is created automatically on first use.

### 2. Push the repo to GitHub

Render deploys from a Git repository. Make sure `render.yaml` is committed.

### 3. Create the Render service

**Blueprint (recommended):** Render Dashboard → **New** → **Blueprint** →
pick the repo. Render reads [`render.yaml`](render.yaml) and asks for the two
Turso values. Paste them and apply.

**Or manually:** **New** → **Web Service** → pick the repo, then set:

| Setting | Value |
|---------|-------|
| Runtime | Python 3 |
| Build Command | `npm ci --no-audit --no-fund && npm run build && pip install -r backend/requirements.txt` |
| Start Command | `gunicorn --chdir backend app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 300` |
| Health Check Path | `/health` |
| Env vars | `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN` |

Notes:

- Node and Python versions are pinned in `.node-version` (`24.22.2`) and
  `.python-version` (`3.12.8`), so Render picks the tested versions even on a
  manually created service.
- If your Render build command is only `npm run build`, the build wrapper
  (`scripts/build.js`) automatically runs `npm ci` and installs
  `backend/requirements.txt` before building the React app. The full build
  command above is still recommended. Make sure the **Start Command** is set to
  the gunicorn command above (including `--chdir backend`).
- OCR runs in the user's browser (TrOCR via Transformers.js), so the server
  only handles OpenCV preprocessing, line detection and ink checks. `workers 1
  --threads 4` keeps the small Render instance within its RAM limit.
- Each browser downloads the quantized TrOCR model (~64 MB) from Hugging Face
  on its first scan and caches it; later scans reuse the cache. The browser
  also needs access to `cdn.jsdelivr.net` for the ONNX WASM runtime.
- The Free plan spins down after inactivity and has a small RAM limit; if line
  detection or ink checks are slow on first load, upgrade to Starter.
- Uploaded images are temporary and deleted after processing; only the
  Master Sheet session JSON is persisted (in Turso).

---

## Project structure

```
ai-att-ocr/
├── backend/
│   ├── app.py                  # Flask API, preprocessing, line detector, signature check, static serving
│   ├── schedule_parser.py      # Excel/CSV schedule + roster parser (rules + optional OpenAI-compatible AI)
│   ├── db.py                   # Master Sheet session storage (Turso / SQLite fallback)
│   ├── requirements.txt
│   └── tests/
│       ├── test_signature_detection.py   # geometry + filename-safety checks
│       ├── test_upload_endpoint.py       # HTTP contract + error paths
│       ├── test_roster_endpoint.py       # roster name extraction
│       ├── test_detect_lines_endpoint.py # /detect-lines + lines payloads
│       ├── test_parse_schedule_endpoint.py  # /parse-schedule Excel/CSV/matrix/template/errors
│       ├── test_master_sessions_endpoint.py  # /master-sessions CRUD + /health
│       └── make_demo_sheet.py            # regenerates the demo sheet
├── render.yaml                 # Render Blueprint (one service + Turso env vars)
├── .env.example                # environment variable reference
├── docs/
│   ├── ARCHITECTURE.md         # pipeline diagrams, geometry, tuning, limitations
│   ├── API.md                  # endpoint reference with curl examples
│   └── USER-GUIDE.md           # Master Sheet workflow, photo guidelines, troubleshooting
├── public/                     # CRA assets, promo & developer pictures
├── src/
│   ├── App.js                  # route table (/ -> /workplace)
│   ├── api.js                  # API base URL (same-origin in production)
│   ├── ocr.js                  # detect lines → crop → TrOCR progress
│   ├── workers/ocrWorker.js    # Transformers.js TrOCR Small Handwritten (q8 WASM)
│   ├── App.css
│   └── pages/                  # Workplace dashboard, MasterSheet, Help, KnowMore, Developers
├── 3 Signature Sheet.png       # sample input — signature sheet (generated)
├── package.json
└── README.md
```

---

## Testing

The backend test suite **stubs the OCR engine**, so it runs in seconds with no
PyTorch install and no model download:

```bash
pip install flask opencv-python-headless numpy Pillow   # test-only dependencies

python backend/tests/test_signature_detection.py   # detection geometry
python backend/tests/test_upload_endpoint.py       # HTTP contract, errors, cleanup
python backend/tests/test_roster_endpoint.py       # roster name extraction
python backend/tests/test_detect_lines_endpoint.py # /detect-lines + lines payloads
python backend/tests/test_parse_schedule_endpoint.py  # Excel/CSV schedule + roster parsing
python backend/tests/test_master_sessions_endpoint.py  # /master-sessions CRUD + /health
python backend/tests/make_demo_sheet.py            # regenerate + verify the demo sheet
npm test -- --watchAll=false                       # frontend tests
CI=true npm run build                              # production build
```

| Test file | Covers |
|-----------|--------|
| `test_signature_detection.py` | dot/tick/empty cells, row-splitting, `right`/`left`/`both` sides, header filtering, `.jpeg` path handling, path-traversal protection |
| `test_upload_endpoint.py` | success shape, missing file → 400, corrupt file → 400, bad `side` → default, no names → `fail`, 17 MB → 413, temp files cleaned up |
| `test_roster_endpoint.py` | roster name extraction, header filtering, empty/corrupt/missing uploads, cleanup |
| `test_detect_lines_endpoint.py` | `/detect-lines` response/errors, browser `lines` payloads for `/upload` and `/roster`, clear error without server OCR |
| `test_parse_schedule_endpoint.py` | `/parse-schedule` multi-day/multi-session xlsx, CSV time ranges, wide matrices, template + roster sheets, section headings, invalid/empty files, upload cleanup |
| `test_master_sessions_endpoint.py` | `/health`, create/load/update/delete Master Sheet session (SQLite fallback), invalid id/payload → 400, missing → 404 |
| `make_demo_sheet.py` | builds `3 Signature Sheet.png` and asserts all 8 rows are classified correctly |
| `src/App.test.js` | `/` opens `/workplace` with only Master Sheet; old tool routes redirect |
| `src/pages/MasterSheetPage.test.js` | session creation, manual multi-session/per-day setup and time validation, per-session attendance, AI/Excel schedule import merge, fuzzy matching, default-absent behavior, adding new present names |

> ℹ️ These stub the OCR layer — real handwriting recognition still needs a
> live run in a browser (which downloads and runs TrOCR). Check the **Scan
> Preview** boxes and the editable rows when you try a real photo.

---

## Documentation

| Document | Read it when |
|----------|--------------|
| **[docs/USER-GUIDE.md](docs/USER-GUIDE.md)** | You want to *use* the app — Master Sheet steps, what a good photo looks like, troubleshooting |
| **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** | You want to *understand or change* the code — pipeline diagrams, geometry rules, tuning constants, limitations |
| **[docs/API.md](docs/API.md)** | You're integrating — request/response shapes, curl examples, error codes |

---

## Limitations

- **OCR accuracy on real handwriting is unverified** — the automated tests stub OCR, and TrOCR Small Handwritten reads one cropped line at a time. Always glance at the Scan Preview and correct rows before saving.
- **Browser OCR needs a network connection on first use** — the quantized TrOCR model (~64 MB) downloads from Hugging Face and the ONNX WASM runtime from jsDelivr, then is cached by the browser. Large sheets with many lines can take a while on slower devices.
- **No ruled lines through the signature column** — a horizontal rule crossing the cell reads as ink and marks everyone present.
- **Names must be horizontal, left-aligned and in one column.**
- **Persistence** — the Master Sheet session (roster, dates, session schedule, marked sessions) is saved in `localStorage` and mirrored to the backend (`TURSO_DATABASE_URL` on Render, `regisai.db` locally); if the backend is unreachable it stays on the current device and shows "Saved on this device".
- **Schedule parsing** — the built-in Excel/CSV parser covers common layouts but is heuristic; always review imported dates, session times and roster names before saving. AI-assisted parsing needs an OpenAI-compatible key and may still need manual corrections.
- **Single-user, local-first** — no auth; CORS is open. Don't expose the API to the internet as-is.

---

## Roadmap

- [ ] Confidence-based flagging of unclear rows (`detail=1` scores are already collected)
- [ ] Signature *verification* against an enrolled signature bank
- [ ] Straight-line suppression so ruled sheets work
- [ ] Dockerfile + production WSGI server (gunicorn)

---

## License

Free to use and modify for academic and internal use. Contributions welcome —
open an issue or a PR.
