# RegisAi — Automated Attendance Tracking

> Photograph a signature sheet or an attendance register → get back a
> present/absent list, a monthly debarment report, or an anomaly analysis.

Manual attendance is slow and error-prone. RegisAi reads the sheet for you:
a lightweight **OpenCV** detector finds text lines, **TrOCR Small Handwritten**
runs in the browser (Transformers.js / ONNX WASM Web Worker) to read the
handwriting, and **OpenCV** on the server checks whether anything was written
in the cell beside each name. The UI lets you correct anything it got wrong
before you submit.

<table>
  <tr>
    <td width="50%">
      <img src="./3%20Signature%20Sheet.png" width="380" alt="Demo signature sheet">
      <br><sub><b>Input:</b> a signature sheet — a name column with a mark beside it (a signature, a tick, even a dot).</sub>
    </td>
    <td width="50%">
      <img src="./2%203%20Attendance.png" width="380" alt="Demo register">
      <br><sub><b>Input:</b> a register — roll, name, daily marks and an <code>attended/total</code> column.</sub>
    </td>
  </tr>
</table>

---

## ✨ Features

| # | Tool | Route | Backend endpoint | What you get |
|---|------|-------|------------------|--------------|
| 1 | **Mark Attendance** | `/mark-attendance` | `POST /upload` | Present/Absent per name, live counts, annotated scan preview, one-click corrections, paste-ready attendance message |
| 2 | **Monthly Summarizer** | `/monthly-summary` | `POST /monthly-summary` | Attendance % per student, **Debarred** flag below a configurable threshold, CSV export, debarment notice |
| 3 | **AttendIQ** | `/attendiq` | `POST /ai-anomaly` | Per-student classification (Medical / Participation / Low / Normal), "how much % you need" column, summary counts |
| 4 | **Master Sheet** | `/master-sheet` | `POST /roster` + `POST /upload` | Upload a roster once, set a date range (e.g. a 5-day seminar), mark each day from that day's signature sheet (fuzzy-matched to the roster; missing roster members default to absent, extra present names are added to the roster), then view/export a consolidated master sheet or any single day |

Plus a dashboard (`/Workplace`), welcome/help/know-more pages and a developers page.

**Detection rules**

- ✅ Any ink beside a name counts as **present** — signature, initials, tick, or a single dot.
- ❌ An empty cell counts as **absent**.
- 👤 Column headers ("Student Name", "Roll No") are never turned into phantom students.
- ✏️ Every row can be clicked to flip Present/Absent before you generate the message.

---

## 🏗️ Architecture

```mermaid
flowchart TB
    subgraph FE["Frontend — React 19 + CRA · localhost:3000"]
        direction TB
        W["Welcome · Help · Know More · Developers"]
        D["Dashboard /Workplace"]
        M["Mark Attendance"]
        S["Monthly Summarizer"]
        Q["AttendIQ"]
        OCR["Browser OCR worker<br/>TrOCR Small Handwritten · q8 WASM"]
        W --> D
        D --> M & S & Q
        M & S & Q --> OCR
    end

    subgraph BE["Backend — Flask · localhost:5000"]
        direction TB
        API["/detect-lines · /upload · /roster<br/>/monthly-summary · /ai-anomaly"]
        PRE["preprocess_image()<br/>grayscale → Gaussian blur → adaptive threshold"]
        DET["detect_text_lines()<br/>text-line boxes"]
        LOGIC["signature detector<br/>register parser → % / anomaly"]
        API --> PRE
        PRE --> DET
        PRE --> LOGIC
    end

    M -- "image" --> API
    S -- "image" --> API
    Q -- "image" --> API
    DET -- "line boxes" --> OCR
    OCR -- "file + lines JSON" --> API
    LOGIC -- "JSON (+ overlay JPEG for /upload)" --> FE

    style FE fill:#eef2ff,stroke:#4a4ae6
    style BE fill:#f0fdf4,stroke:#16a34a
```

The full pipeline, geometry rules and design decisions live in
**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

### End-to-end flow (Mark Attendance)

```mermaid
sequenceDiagram
    actor P as Professor
    participant UI as React app + TrOCR worker
    participant API as Flask API
    participant CV as OpenCV

    P->>UI: fill class / section / date, choose sheet photo
    UI->>API: POST /detect-lines (file)
    API->>CV: preprocess → detect text-line boxes
    CV-->>UI: boxes [{x1, y1, x2, y2}]
    UI->>UI: crop each line, run TrOCR in Web Worker
    UI->>API: POST /upload (multipart: file, side, lines JSON)
    API->>CV: preprocess → match OCR names → scan cells → count ink
    CV-->>UI: students[] + presentCount + annotated overlay
    UI-->>P: Present/Absent table and scan preview
    P->>UI: click to correct any row
    P->>UI: Generate attendance message / Copy / open GEHU ERP
```

---

## 🏁 Quick start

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
| `FLASK_DEBUG` | `0` | Set to `1` to enable the Werkzeug debugger (never in production) |

---

## 🚀 Deploy on Render (frontend + backend in one service + Turso)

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

## 📁 Project structure

```
ai-att-ocr/
├── backend/
│   ├── app.py                  # Flask API, preprocessing, line detector, signature check, parsing, static serving
│   ├── db.py                   # Master Sheet session storage (Turso / SQLite fallback)
│   ├── requirements.txt
│   └── tests/
│       ├── test_signature_detection.py   # geometry + filename-safety checks
│       ├── test_upload_endpoint.py       # HTTP contract + error paths
│       ├── test_register_endpoints.py    # monthly summary + AttendIQ parsing
│       ├── test_roster_endpoint.py       # roster name extraction
│       ├── test_detect_lines_endpoint.py # /detect-lines + lines payloads
│       ├── test_master_sessions_endpoint.py  # /master-sessions CRUD + /health
│       └── make_demo_sheet.py            # regenerates the demo sheet
├── render.yaml                 # Render Blueprint (one service + Turso env vars)
├── .env.example                # environment variable reference
├── docs/
│   ├── ARCHITECTURE.md         # pipeline diagrams, geometry, tuning, limitations
│   ├── API.md                  # endpoint reference with curl examples
│   └── USER-GUIDE.md           # workflows, photo guidelines, troubleshooting
├── public/                     # CRA assets, promo & developer pictures
├── src/
│   ├── App.js                  # route table
│   ├── api.js                  # API base URL (same-origin in production)
│   ├── ocr.js                  # detect lines → crop → TrOCR progress
│   ├── workers/ocrWorker.js    # Transformers.js TrOCR Small Handwritten (q8 WASM)
│   ├── App.css
│   └── pages/                  # Welcome, Help, KnowMore, Workplace,
│                               # MarkAttendance, MonthlySummarizer, AttendIQ,
│                               # MasterSheet, Developers
├── 1 Attendance.png            # sample input — marks list
├── 2 3 Attendance.png          # sample input — register
├── 3 Signature Sheet.png       # sample input — signature sheet (generated)
├── package.json
└── README.md
```

---

## 🧪 Testing

The test suite **stubs the OCR engine**, so it runs in seconds with no
PyTorch install and no model download:

```bash
pip install flask opencv-python-headless numpy Pillow   # test-only dependencies

python backend/tests/test_signature_detection.py   # detection geometry
python backend/tests/test_upload_endpoint.py       # HTTP contract, errors, cleanup
python backend/tests/test_register_endpoints.py    # monthly summary + AttendIQ parsing
python backend/tests/test_roster_endpoint.py       # roster name extraction
python backend/tests/test_detect_lines_endpoint.py # /detect-lines + lines payloads
python backend/tests/test_master_sessions_endpoint.py  # /master-sessions CRUD + /health
python backend/tests/make_demo_sheet.py            # regenerate + verify the demo sheet
npm test -- --watchAll=false                       # frontend tests
```

| Test file | Covers |
|-----------|--------|
| `test_signature_detection.py` | dot/tick/empty cells, row-splitting, `right`/`left`/`both` sides, header filtering, `.jpeg` path handling, path-traversal protection |
| `test_upload_endpoint.py` | success shape, missing file → 400, corrupt file → 400, bad `side` → default, no names → `fail`, 17 MB → 413, temp files cleaned up |
| `test_register_endpoints.py` | register parsing, debar threshold, anomaly classification bands, malformed-row recovery, error paths, cleanup |
| `test_roster_endpoint.py` | roster name extraction, header filtering, empty/corrupt/missing uploads, cleanup |
| `test_detect_lines_endpoint.py` | `/detect-lines` response/errors, browser `lines` payloads for `/upload`/`/roster`/register endpoints, OCR artifact normalization, clear error without server OCR |
| `test_master_sessions_endpoint.py` | `/health`, create/load/update/delete Master Sheet session (SQLite fallback), invalid id/payload → 400, missing → 404 |
| `make_demo_sheet.py` | builds `3 Signature Sheet.png` and asserts all 8 rows are classified correctly |

> ⚠️ These stub the OCR layer — real handwriting recognition still needs a
> live run in a browser (which downloads and runs TrOCR). Check the **Scan
> Preview** boxes and the editable rows when you try a real photo.

---

## 📖 Documentation

| Document | Read it when |
|----------|--------------|
| **[docs/USER-GUIDE.md](docs/USER-GUIDE.md)** | You want to *use* the app — step-by-step workflows, what a good photo looks like, troubleshooting |
| **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** | You want to *understand or change* the code — pipeline diagrams, geometry rules, tuning constants, limitations |
| **[docs/API.md](docs/API.md)** | You're integrating — request/response shapes, curl examples, error codes |

---

## ⚠️ Limitations

- **OCR accuracy on real handwriting is unverified** — the automated tests stub OCR, and TrOCR Small Handwritten reads one cropped line at a time. Always glance at the Scan Preview and correct rows before submitting.
- **Browser OCR needs a network connection on first use** — the quantized TrOCR model (~64 MB) downloads from Hugging Face and the ONNX WASM runtime from jsDelivr, then is cached by the browser. Large sheets with many lines can take a while on slower devices.
- **No ruled lines through the signature column** — a horizontal rule crossing the cell reads as ink and marks everyone present.
- **Names must be horizontal, left-aligned and in one column.**
- **Persistence** — other workflows keep results only in the browser until copied/exported. The Master Sheet session (roster, dates, marked days) is saved in `localStorage` and mirrored to the backend (`TURSO_DATABASE_URL` on Render, `regisai.db` locally); if the backend is unreachable it stays on the current device and shows "Saved on this device".
- **Monthly Summarizer / AttendIQ silently skip** rows whose `roll → name → attended/total` pattern doesn't parse cleanly.
- **Single-user, local-first** — no auth; CORS is open. Don't expose the API to the internet as-is.

---

## 🗺️ Roadmap

- [ ] Confidence-based flagging of unclear rows (`detail=1` scores are already collected)
- [ ] Return a `skipped` count so partial parses are visible in the UI
- [ ] Persist results (SQLite/Postgres) and a class roster
- [ ] Signature *verification* against an enrolled signature bank
- [ ] Straight-line suppression so ruled registers work
- [ ] Dockerfile + production WSGI server (gunicorn)

---

## 📄 License

Free to use and modify for academic and internal use. Contributions welcome —
open an issue or a PR.
