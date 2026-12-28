# User Guide

How to actually use RegisAi — step by step.

- **[Getting the app running](#getting-the-app-running)**
- **[Workflow — Master Sheet](#workflow--master-sheet)**
- **[What a good photo looks like](#what-a-good-photo-looks-like)**
- **[Reading the scan preview](#reading-the-scan-preview)**
- **[Troubleshooting](#troubleshooting)**
- **[FAQ](#faq)**

---

## Getting the app running

```bash
# Terminal 1 — API on http://localhost:5000
cd backend
pip install -r requirements.txt
python app.py

# Terminal 2 — UI on http://localhost:3000
npm install
npm start
```

Open <http://localhost:3000>. The **Dashboard (`/workplace`)** opens
automatically and has the **Master Sheet** card. The app root `/` redirects to
`/workplace`.

> The backend starts in seconds — it only needs Flask and OpenCV (no PyTorch
> and no EasyOCR model). The **first scan** downloads the quantized TrOCR
> model (~64 MB) into the browser cache and the ONNX WASM runtime from
> jsDelivr, so allow extra time for that first scan. Use a recent Chrome,
> Edge, Firefox or Safari with WebAssembly and Web Workers.

---

## Workflow — Master Sheet

For seminars, workshops or any session where the same roster is marked on
several days.

```mermaid
flowchart TD
    A["Open Master Sheet from /workplace"] --> B["Setup tab:<br/>name, start date, number of days, signature side"]
    B -. "session syncs to cloud" .-> S[("Turso / local DB")]
    B --> B2["Optional: import Excel/CSV schedule<br/>or add timed sessions per day manually"]
    B2 --> C["Upload roster sheet → extract names<br/>(or use roster parsed from the workbook)"]
    C --> D["Edit / paste / add names → Create Session"]
    D --> E["Mark a Day tab:<br/>pick a date + session, upload its signature sheet"]
    E --> F["Present names are fuzzy-matched to the roster"]
    F --> G["Extra present names become new roster students;<br/>missing roster students default to absent"]
    G --> H["Review toggles, fix any rows, Save Day Attendance"]
    H --> I["Master Sheet tab:<br/>all-sessions matrix or a single day/session"]
    I --> J["Export Consolidated CSV / Session or Day CSV"]
```

### 1. Setup & Roster

- Enter a session **name**, **start date** and **number of days** (1–60). The
  day list is generated consecutively from the start date.
- Choose the **signature side** — where the marks sit relative to the name:
  `right` (default), `left` or `both`. If everyone shows absent, this is the
  first thing to change.
- **Sessions per day (optional):** leave empty to mark one whole-day sheet per
  day. To split a day into multiple sessions (for example Morning 09:00–11:00
  and Afternoon 13:00–15:00), click **Add Session**, type a **Session name**
  and pick **From** / **To** times. With more than one day you can either keep
  **Use the same sessions for every day** checked (the sessions repeat on every
  date) or uncheck it to edit sessions per day, optionally starting with
  **Copy first day's sessions to all days**. `From` must be earlier than `To`;
  empty rows are ignored.
- **Import schedule from Excel / CSV (AI-assisted):** choose a `.xlsx`, `.xlsm`,
  `.xls`, `.csv` or `.tsv` file and click **Parse Schedule with AI**. Set the
  start date first if the file uses relative days like `Day 1`, `Day 2`. The
  parser recognises `Date / Session / From / To` tables, `Day / Session /
  Timing` rows with ranges, timed session matrices, day section headings and
  template sheets, and also pulls student names from roster sheets in the same
  workbook. When an OpenAI-compatible API key is configured on the backend
  (`AI_API_KEY`, `OPENAI_API_KEY` or `KILO_API_KEY`) the AI model helps
  normalise the schedule; without a key—or if the AI call fails—the built-in
  rule parser produces the result. The parsed dates, day count, sessions and
  roster are filled into the form for you to review and edit before saving.
  If the current roster already has names you are asked before it is replaced.
- Build the roster by uploading a roster sheet and clicking **Extract Names
  from Sheet**, pasting names (one per line), or adding/editing students by
  hand.
- Click **Save Setup & Continue** (or **Create Session & Continue**). The
  session is kept in the browser's `localStorage` and synced to the backend
  (Turso on the deployed app, or a local SQLite file in development).

### 2. Mark a Day

- Pick the day from the date list. If that day has timed sessions, pick the
  **Session** too (each option shows its name, time range, and whether it is
  saved or not marked). Days with sessions show how many are saved (e.g.
  `1/2 sessions saved`); days without a configured schedule fall back to one
  whole-day sheet.
- Choose that day/session's signature sheet photo and click
  **Upload & Match for …**.
- The image is sent to `/detect-lines`, your browser crops and reads each line
  with TrOCR, and the OCR lines plus image are sent to `/upload`. The server
  checks whether anything was written beside each name.
- Detected **present** names are fuzzy-matched to the roster:
  - Matched roster students are marked **Present**.
  - Roster students who do **not** appear on that day's sheet default to
    **Absent**.
  - A present name that does not match anyone on the roster — for example, a
    student added by hand at the end of the physical sheet — is listed as a new
    name, shown as `Name (new)`, and marked Present. It is added to the roster
    when you click **Save Day Attendance** (duplicate detected extras are
    deduplicated and ignored).
  - Extra **absent** names on the sheet are not added to the roster.
- Review the table and **Scan Preview**. You can toggle any row
  Present/Absent before saving. **Save Day Attendance** merges any new
  students into the roster and records that day's attendance.
- Attendance is saved per day **and session**; each session has its own upload,
  review table, saved record and **Delete Saved Attendance** action. The
  summary bar shows **Saved to cloud** or **Saved on this device (cloud
  unavailable)** if the backend is unreachable.

### 3. Master Sheet

- `View` switches between the **consolidated range** (one column per date +
  session, with the session name and time range under the date; `P`/`A`/`–`,
  totals and percentage using marked sessions/days only) and any **single day
  or session**.
- Both views export to CSV (**Export Consolidated CSV** / **Export Session
  CSV** or **Export Day CSV**). Consolidated CSV headers include the date plus
  session name and time range when sessions are configured.
- Use **Start New Session** in the Setup tab to clear the current session
  locally and from the backend.
- Editing the schedule later keeps saved attendance for dates and sessions
  that still match, and drops records for sessions that were removed.

---

## What a good photo looks like

Use the bundled sample to see the expected input:

| File | Shows |
|------|-------|
| `3 Signature Sheet.png` | ✅ the signature-sheet format (regenerate with `python backend/tests/make_demo_sheet.py`) |

### ✅ Do

| | |
|---|---|
| **Names in one column** | left-aligned, horizontal, one per line, written normally |
| **Marks beside the name** | signature, initials, tick — or just a dot |
| **Flat page, even light** | no strong shadow across the sheet |
| **In focus, filling the frame** | text should be large in the photo |
| **Plain paper in the signature area** | nothing written in that column except the marks |

### ❌ Don't

| Problem | What happens |
|---------|--------------|
| **Ruled lines or table borders through the signature column** | the line is ink → *everyone* reads as present |
| **Names in two columns / scattered** | only one column is read; the rest are ignored |
| **Curved or diagonal writing** | OCR misses the names |
| **Marks above/below the name** | try `side=left`/`both`; otherwise the cell looks empty |
| **Very faint pencil** | may fall below the ink threshold → wrongly absent |
| **Blurry or backlit photo** | OCR fails → *"No student names detected"* |

---

## Reading the scan preview

The `overlay` image in the response is the ground truth for what the backend
decided:

| Colour | Meaning |
|--------|---------|
| **Orange** | a name box — this is the line the OCR read as a student |
| **Green + `PRESENT`** | that cell had ink → counted present |
| **Red + `ABSENT`** | that cell was empty → counted absent |
| *no box* | the line was filtered out (header, junk OCR, off-column) |

If a green box sits on an empty cell, the sheet probably has a ruled line — see
the don'ts above. If an orange box wraps something that isn't a name, the OCR
misread a signature; the row will show up in the table and can be toggled to
Absent before saving.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| *"Could not reach the backend…"* | Flask isn't running | `cd backend && python app.py`, check the terminal |
| *"No student names detected"* | blurry photo, names too small, writing not horizontal | retake: fill the frame, keep the page flat |
| Everyone **Present** | a ruled line or border crosses the signature column | use plain paper, or crop the photo to the name + signature columns |
| Everyone **Absent** | wrong `side` selected, or marks are above/below the name | switch side to `left` / `both`; check the preview |
| A roster student is missing from a day | OCR didn't read their name on that sheet | toggle them Present manually before saving, or re-upload with a clearer photo |
| A roster student is missing from the roster | they only appeared as a present name on a day and that day was not saved | save the day; new present names are added to the roster automatically |
| `413` / upload rejected | file over 16 MB | downscale the photo |
| First scan is slow | browser is downloading the ~64 MB TrOCR model + WASM runtime | wait once; the browser caches both, later scans are much faster |
| *"Browser OCR is not supported…"* | old browser or Web Workers disabled | use a current Chrome, Edge, Firefox or Safari over `http://localhost` or HTTPS |
| *"No text lines detected…"* | blank/blurred photo or writing not horizontal | retake with clear, horizontal writing filling the frame |
| OCR model fails to load | no internet access to Hugging Face / `cdn.jsdelivr.net` | connect to the internet for the first scan; for an offline deployment self-host the model and WASM files |
| CSV opens with broken columns | a name contains a comma | fix the cell in Excel, or clean the OCR name |
| Session shows *has From time after To time* | `From` is later than or equal to `To` | swap the times; use 24-hour time (e.g. 13:00–15:00) |
| Imported schedule has wrong dates/times | unusual layout or missing `Start date` before parsing | edit the rows in the Sessions editor, or re-upload with the start date set; keep `Date / Session / From / To` columns if possible |
| *"The file did not contain any usable schedule or roster rows."* | no recognisable timetable/roster columns | check the sheet has headers like Date/Session/From/To or Student Name, or add sessions manually |
| Excel upload is rejected | unsupported extension or corrupt workbook | save as `.xlsx` or `.csv` under 16 MB and try again |
| AI parse unavailable / slow | no API key configured, provider unreachable, or timeout | the rule parser result is used automatically; configure `AI_API_KEY` (and optional `AI_BASE_URL`/`AI_MODEL`) on the backend for AI assistance |
| React can't reach a non-localhost API | hardcoded origin | start with `REACT_APP_API_URL=http://<host>:5000 npm start` |

---

## FAQ

**Does it store my photos?**
No. Files are written to `uploads/<uuid>` and deleted in a `finally` block
before the response returns. Only Master Sheet sessions (roster, dates,
session schedule and marked sessions — not the photos or uploaded spreadsheets)
are saved to `localStorage` and the backend (Turso/SQLite).

**Does OCR run on the server?**
No. The server's `/detect-lines` endpoint finds text-line boxes with OpenCV;
your browser crops them and runs TrOCR Small Handwritten (Transformers.js, q8
ONNX WASM) in a Web Worker, then sends the text boxes with the image. The
server only does OpenCV ink checks and parsing. An optional EasyOCR fallback
exists for requests that omit `lines`, but it is not installed by default.

**Why did a new name get added to my roster?**
It was marked present on a saved day's sheet but did not match any existing
roster student. RegisAi treats that as a student added by hand on the physical
sheet, adds them to the roster once, and marks them Present. If it was an OCR
mistake, toggle that row to Absent before saving (only present extras are
added).

**Why are some students Absent by default?**
If a roster student's name is not found as present on that day's sheet, they
are assumed absent for that day. You can still toggle them Present before
saving.

**Can I trust it without checking?**
Treat it as a first draft. The scan preview exists so you can audit it in a few
seconds; the manual flip is one click.

**Why did my header row disappear?**
By design. `Student Name`, `Roll No`, `Signature`, `Date` and similar words are
matched against a stopword list so they never become phantom students.

**Can I run the tests without installing PyTorch?**
Yes — PyTorch/EasyOCR is not a dependency at all; the suite stubs the OCR
layers:

```bash
pip install flask opencv-python-headless numpy Pillow
python backend/tests/test_signature_detection.py
python backend/tests/test_upload_endpoint.py
python backend/tests/test_roster_endpoint.py
python backend/tests/test_detect_lines_endpoint.py
python backend/tests/test_parse_schedule_endpoint.py
python backend/tests/test_master_sessions_endpoint.py
npm test -- --watchAll=false
```
