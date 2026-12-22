# User Guide

How to actually use RegisAi — step by step.

- **[Getting the app running](#getting-the-app-running)**
- **[Workflow A — Mark Attendance](#workflow-a--mark-attendance)**
- **[Workflow B — Monthly Summarizer](#workflow-b--monthly-summarizer)**
- **[Workflow C — AttendIQ](#workflow-c--attendiq)**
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

Open <http://localhost:3000>. The **Welcome → Dashboard (`/Workplace`)** page
has the three tool cards.

> The first backend start downloads EasyOCR's model and installs PyTorch —
> allow a few minutes. You'll see ` * Running on http://127.0.0.1:5000` when
> it's ready.

---

## Workflow A — Mark Attendance

Daily present/absent from a signature sheet.

```mermaid
flowchart TD
    A["Open Mark Attendance"] --> B["Fill class, section, date"]
    B --> C["Choose the signature column side<br/>right of name · left of name · both"]
    C --> D["Upload the photo"]
    D --> E["Processing… (up to 3 min on first run)"]
    E --> F{"Names found?"}
    F -- no --> G["Red error → retake the photo<br/>names must be clear and horizontal"] --> C
    F -- yes --> H["Review the table:<br/># · Name · Marks Found · Status"]
    H --> I["Check the Scan Preview<br/>green = marked, red = empty"]
    I --> J{"Any row wrong?"}
    J -- yes --> K["Click the status pill to flip it"] --> H
    J -- no --> L["Copy Present list, or<br/>Generate Attendance Message"]
    L --> M["Open GEHU ERP and submit"]

    style K fill:#fef9c3,stroke:#ca8a04
    style L fill:#dcfce7,stroke:#16a34a
```

1. **Class / Section / Date** — these go into the generated message; they are
   not sent to the OCR.
2. **Signature column side** — where the marks sit *relative to the name*.
   If everyone shows absent, this is the first thing to change.
3. **Upload & Detect Signatures** — the button label switches to
   *Processing…* while OCR runs.
4. **Review** — three columns:
   - *Marks Found*: `2 mark(s)` (distinct blobs), `faint ink` (pixels but no
     blob big enough), or `—` (nothing).
   - *Status*: click to flip Present ⇄ Absent. Counts in the summary bar update
     immediately.
5. **Scan Preview** — the photo with orange name boxes and green/red cell
   boxes. Use it to audit anything doubtful.
6. **Generate Attendance Message** — builds:

   ```
   Attendance for Class 10, Section A on 12/22/2026:
   The following students are present: Amit Kumar, Rahul Verma, ...
   ```

   Copy it with the **Copy** button, or jump straight to the GEHU ERP link.

---

## Workflow B — Monthly Summarizer

Turns a register photo into a percentage table and a debarment notice.

```mermaid
flowchart TD
    A["Open Monthly Summarizer"] --> B["Fill class, section, month<br/>and the debar threshold (default 75%)"]
    B --> C["Upload a photo of the register"]
    C --> D["OCR → roll / name / attended-total rows"]
    D --> E{"Any rows parsed?"}
    E -- no --> F["'Failed to extract from register'<br/>check image quality and format"] --> C
    E -- yes --> G["Table: Roll · Name · Attendance % · Status"]
    G --> H{"Row missing?"}
    H -- yes --> I["Rows that didn't parse are dropped<br/>compare against the register"] --> G
    H -- no --> J["Copy All · Export CSV · Generate Debarred Message"]

    style J fill:#dcfce7,stroke:#16a34a
```

- **Status** is `Debarred` when `percent < debarPercent`, otherwise `OK`.
- **Export Summary** downloads
  `attendance_summary_<class>_<section>_<month>.csv`.
- **Generate Debarred Message** produces a formal notice naming every debarred
  student, or *"No students are debarred this month."*

Register layout the parser expects (see `2 3 Attendance.png`):

```
roll │ name        │ P A P … │ 45/60
─────┼─────────────┼─────────┼──────
101  │ Amit Kumar  │ B P P … │  8/10
```

---

## Workflow C — AttendIQ

Classifies each student by attendance band.

```mermaid
flowchart TD
    A["Open AttendIQ"] --> B["Upload a register photo"]
    B --> C["OCR → percent per student"]
    C --> D{"Any rows parsed?"}
    D -- no --> E["Error → retake photo"] --> B
    D -- yes --> F["Table: Roll · Name · % ·<br/>Prediction · Need · Reason"]
    F --> G["Need = 75 − percent, or 'Safe'"]
    G --> H["AI Insights panel:<br/>counts per classification"]
```

| Prediction | Range | What it means |
|------------|-------|---------------|
| Medical Case | ≤ 60 % | lowest band; reason mentions medical leave |
| Participation Case | 60–70 % | reason mentions events |
| Low Attendance | 70–75 % | below the usual bar, no special reason |
| Normal | ≥ 75 % | safe |

**Need (%)** tells a student how many more percentage points they need to reach
75 %. It is calculated in the browser, so it is always relative to 75 —
independent of the debar threshold you type elsewhere.

> AttendIQ is rule-based (if/else on the percentage), not a trained model.

---

## What a good photo looks like

Use the bundled samples to see the expected inputs:

| File | Shows |
|------|-------|
| `3 Signature Sheet.png` | ✅ the signature-sheet format (regenerate with `python backend/tests/make_demo_sheet.py`) |
| `2 3 Attendance.png` | ✅ the register format |
| `1 Attendance.png` | ⚠️ a marks list — **no** roll numbers or `x/y` ratios, so the register parser extracts nothing from it |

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
misread a signature; the row will show up in the table and can be ignored or
flipped.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| *"Could not reach the backend…"* | Flask isn't running | `cd backend && python app.py`, check the terminal |
| *"No student names detected"* | blurry photo, names too small, writing not horizontal | retake: fill the frame, keep the page flat |
| Everyone **Present** | a ruled line or border crosses the signature column | use plain paper, or crop the photo to the name + signature columns |
| Everyone **Absent** | wrong `side` selected, or marks are above/below the name | switch side to `left` / `both`; check the preview |
| One student missing from the table | OCR didn't read that name | retype it mentally against the preview, or retake with more contrast |
| *"Failed to extract from register"* | wrong image (e.g. `1 Attendance.png`), or no `x/y` column | use a register that has `attended/total` |
| Rows missing from the register table | those rows didn't parse (roll → name → ratio out of order) | compare with the paper register before trusting the table |
| `413` / upload rejected | file over 16 MB | downscale the photo |
| Backend very slow on first request | model download / lazy load | wait for the first response; later requests are fast |
| CSV opens with broken columns | a name contains a comma | fix the cell in Excel, or clean the OCR name |
| React can't reach a non-localhost API | hardcoded origin | start with `REACT_APP_API_URL=http://<host>:5000 npm start` |

---

## FAQ

**Does it store my photos?**
No. Files are written to `uploads/<uuid>` and deleted in a `finally` block
before the response returns. Nothing is persisted — refresh the page and the
results are gone.

**Can I trust it without checking?**
Treat it as a first draft. The scan preview exists so you can audit it in a few
seconds; the manual flip is one click.

**Why did my header row disappear?**
By design. `Student Name`, `Roll No`, `Signature`, `Date` and similar words are
matched against a stopword list so they never become phantom students.

**Does AttendIQ really use AI?**
It applies deterministic thresholds to the parsed percentage. There is no model
inference.

**How do I change the 75 % bar?**
`debarPercent` on the Monthly Summarizer form changes it for that report. The
AttendIQ *Need* column and its classification bands are fixed at 75 % in
`backend/app.py` — see [Tuning constants](ARCHITECTURE.md#10-tuning-constants).

**Can I run the tests without installing PyTorch?**
Yes — the suite stubs EasyOCR:

```bash
pip install flask opencv-python numpy Pillow
python backend/tests/test_signature_detection.py
python backend/tests/test_upload_endpoint.py
```
