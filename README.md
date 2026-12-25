# RegisAi — Automated Attendance Tracking

> Photograph a signature sheet or an attendance register → get back a
> present/absent list, a monthly debarment report, or an anomaly analysis.

Manual attendance is slow and error-prone. RegisAi reads the sheet for you:
**EasyOCR** reads the names, **OpenCV** checks whether anything was written in
the cell beside each name, and the UI lets you correct anything it got wrong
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
        W --> D
        D --> M & S & Q
    end

    subgraph BE["Backend — Flask · localhost:5000"]
        direction TB
        API["/upload · /monthly-summary · /ai-anomaly"]
        PRE["preprocess_image()<br/>grayscale → Gaussian blur → adaptive threshold"]
        OCR["easyocr.Reader"]
        LOGIC["signature detector<br/>register parser → % / anomaly"]
        API --> PRE --> OCR --> LOGIC
    end

    M -- "file + side" --> API
    S -- "file + debarPercent" --> API
    Q -- "file" --> API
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
    participant UI as React app
    participant API as Flask API
    participant CV as OpenCV + EasyOCR

    P->>UI: fill class / section / date, choose sheet photo
    UI->>API: POST /upload (multipart: file, side)
    API->>API: save as uploads/&lt;uuid&gt;.&lt;ext&gt;
    API->>CV: grayscale → blur → adaptive threshold
    CV-->>API: binary image
    API->>CV: OCR → (bbox, text, confidence)
    CV-->>API: text lines
    API->>API: filter names → split rows → scan cells → count ink
    API-->>UI: students[] + presentCount + annotated overlay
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

> **First run:** EasyOCR downloads a recognition model (~100 MB) on its first
> import, and installs PyTorch as a dependency — allow a few minutes.

| Variable | Default | Purpose |
|----------|---------|---------|
| `REACT_APP_API_URL` | `http://localhost:5000` | Where the React app sends uploads |
| `FLASK_DEBUG` | `0` | Set to `1` to enable the Werkzeug debugger (never in production) |

---

## 📁 Project structure

```
ai-att-ocr/
├── backend/
│   ├── app.py                  # Flask API, preprocessing, signature detection, parsing
│   ├── requirements.txt
│   └── tests/
│       ├── test_signature_detection.py   # geometry + filename-safety checks
│       ├── test_upload_endpoint.py       # HTTP contract + error paths
│       └── make_demo_sheet.py            # regenerates the demo sheet
├── docs/
│   ├── ARCHITECTURE.md         # pipeline diagrams, geometry, tuning, limitations
│   ├── API.md                  # endpoint reference with curl examples
│   └── USER-GUIDE.md           # workflows, photo guidelines, troubleshooting
├── public/                     # CRA assets, promo & developer pictures
├── src/
│   ├── App.js                  # route table
│   ├── App.css
│   └── pages/                  # Welcome, Help, KnowMore, Workplace,
│                               # MarkAttendance, MonthlySummarizer, AttendIQ, Developers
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
pip install flask opencv-python numpy Pillow   # test-only dependencies

python backend/tests/test_signature_detection.py   # detection geometry
python backend/tests/test_upload_endpoint.py       # HTTP contract, errors, cleanup
python backend/tests/test_register_endpoints.py    # monthly summary + AttendIQ parsing
python backend/tests/make_demo_sheet.py            # regenerate + verify the demo sheet
```

| Test file | Covers |
|-----------|--------|
| `test_signature_detection.py` | dot/tick/empty cells, row-splitting, `right`/`left`/`both` sides, header filtering, `.jpeg` path handling, path-traversal protection |
| `test_upload_endpoint.py` | success shape, missing file → 400, corrupt file → 400, bad `side` → default, no names → `fail`, 17 MB → 413, temp files cleaned up |
| `test_register_endpoints.py` | register parsing, debar threshold, anomaly classification bands, malformed-row recovery, error paths, cleanup |
| `make_demo_sheet.py` | builds `3 Signature Sheet.png` and asserts all 8 rows are classified correctly |

> ⚠️ These stub the OCR layer — real handwriting recognition still needs a
> live run with EasyOCR installed. Check the **Scan Preview** boxes when you
> try a real photo.

---

## 📖 Documentation

| Document | Read it when |
|----------|--------------|
| **[docs/USER-GUIDE.md](docs/USER-GUIDE.md)** | You want to *use* the app — step-by-step workflows, what a good photo looks like, troubleshooting |
| **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** | You want to *understand or change* the code — pipeline diagrams, geometry rules, tuning constants, limitations |
| **[docs/API.md](docs/API.md)** | You're integrating — request/response shapes, curl examples, error codes |

---

## ⚠️ Limitations

- **OCR accuracy on real handwriting is unverified** — the automated tests stub EasyOCR. Always glance at the Scan Preview.
- **No ruled lines through the signature column** — a horizontal rule crossing the cell reads as ink and marks everyone present.
- **Names must be horizontal, left-aligned and in one column.**
- **No database** — results live in the browser until you copy or export them.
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
