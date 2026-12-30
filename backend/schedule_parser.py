"""Parse a timetable / session schedule from an Excel or CSV upload.

The parser understands the common ways people lay out a multi-day timetable:

* a table with Date, Session, From and To columns (or a single Time column),
* a matrix with dates down the rows and timed session columns across the top,
* day headings followed by Session / From / To rows,
* a simple Session / From / To sheet with no dates (reused for every day).

It is rule-based by default so it works offline and in tests.  When an
OpenAI-compatible AI key is configured (``AI_API_KEY`` or ``OPENAI_API_KEY``),
the extracted sheet text is also sent to the model to normalise messy layouts;
the AI result is validated and falls back to the rule-based result on failure.
"""
import csv
import io
import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta

log = logging.getLogger("regisai")

MONTHS = (
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
)
WEEKDAYS = (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "mon", "tue", "tues", "wed", "thu", "thur", "thurs", "fri",
    "sat", "sun",
)

NAME_HEADERS = {
    "name", "student", "student name", "students", "participant",
    "participant name", "attendee", "attendee name", "full name",
    "candidate", "candidate name", "student names", "name of student",
}
DATE_HEADERS = {
    "date", "day", "dates", "day date", "session date", "class date",
    "event date", "lecture date", "date of session", "session day",
    "schedule date", "date of event",
}
SESSION_HEADERS = {
    "session", "session name", "session title", "session topic",
    "session description", "name of session", "topic", "topic name",
    "activity", "event", "title", "module", "subject", "program",
    "programme", "description", "details", "lecture", "workshop",
    "session details", "activity name", "event name", "class",
}
FROM_HEADERS = {
    "from", "from time", "start", "start time", "starts", "starts at",
    "begin", "begin time", "begins", "beginning", "time from",
    "start_time", "from_time", "in", "start at",
}
TO_HEADERS = {
    "to", "to time", "end", "end time", "ends", "ends at", "finish",
    "finishes", "until", "time to", "end_time", "to_time", "out",
    "finish time", "till",
}
RANGE_HEADERS = {
    "time", "timing", "timings", "time slot", "timeslot", "slot",
    "slot time", "time range", "hours", "period", "duration", "time period",
    "session time", "schedule time", "session timing", "timings of session",
    "from to", "from - to", "from to time", "time from to",
}
ROSTER_SKIP_WORDS = {
    "name", "names", "student", "students", "student name", "roll", "no",
    "roll no", "roll number", "serial", "s no", "sno", "sr no", "sr",
    "signature", "attendance", "total", "remarks", "class", "section",
    "subject", "department", "semester", "year", "list", "roster", "group",
    "batch", "present", "absent", "date", "sheet", "register", "page",
}

_TIME_TOKEN = r"(\d{1,2}(?:[:.]\d{2})?(?::\d{2})?\s*(?:[ap]\.?m\.?)?)"
RANGE_RE = re.compile(
    r"(?<!\d)" + _TIME_TOKEN + r"\s*(?:-|–|—|to|until|till)\s*" + _TIME_TOKEN + r"(?!\d)",
    re.I,
)
MAX_SHEET_ROWS = 5000
_ISO_DATE_RE = re.compile(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b")
_DMY_DATE_RE = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b")
_MONTH_DAY_RE = re.compile(
    r"\b(\d{1,2})[\s-]+(" + "|".join(MONTHS) + r"|"
    + "|".join(m[:3] for m in MONTHS) + r")(?:[\s,-]+(\d{2,4}))?\b",
    re.I,
)
_DAY_N_RE = re.compile(r"\b(?:day|d)\s*[-:#]?\s*(\d{1,3})\b", re.I)


# =================== CELL / VALUE NORMALISATION ===================
def clean_text(value):
    """Turn a cell value into a compact, display-friendly string."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, datetime):
        if value.time() == time(0, 0):
            return value.date().isoformat()
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        text = ("%.6f" % value).rstrip("0").rstrip(".")
        return text
    if isinstance(value, int):
        return str(value)
    return " ".join(str(value).replace("\xa0", " ").split()).strip()


def parse_time(value):
    """Return ``HH:MM`` (24-hour) or None."""
    text = clean_text(value).lower()
    if not text:
        return None
    # Normalise dot-separated clock times ("9.00", "9.00 am").
    text = re.sub(r"(\d{1,2})\.(\d{2})(?=\s*(?:[ap]\.?m\.?)?$)", r"\1:\2", text)
    if text in ("noon",):
        return "12:00"
    if text in ("midnight",):
        return "00:00"
    # Bare hour / HH:MM / HH:MM:SS with optional am/pm.
    m = re.fullmatch(
        r"(\d{1,2})(?::(\d{1,2}))?(?::\d{1,2})?\s*([ap]\.?m\.?)?", text
    )
    if not m:
        # Compact 3/4-digit times such as 900 or 1430 (not a year like 2026).
        if re.fullmatch(r"\d{3,4}", text):
            if len(text) == 4 and 1900 <= int(text) <= 2100:
                return None
            digits = text.zfill(4)
            hour, minute = int(digits[:2]), int(digits[2:])
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                return f"{hour:02d}:{minute:02d}"
        # Excel time fraction written as a decimal (e.g. 0.375 -> 09:00).
        if re.fullmatch(r"0?\.\d+", text):
            frac = float(text)
            if 0 <= frac < 1:
                total = int(round(frac * 24 * 60)) % (24 * 60)
                return f"{total // 60:02d}:{total % 60:02d}"
        return None
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    meridiem = (m.group(3) or "").replace(".", "")
    if minute > 59 or hour > 23:
        return None
    if meridiem:
        if hour < 1 or hour > 12:
            return None
        if meridiem == "am":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
    return f"{hour:02d}:{minute:02d}"


def _mask_dates(text):
    """Blank out full dates (same string length) so they aren't read as times."""
    def blank(match):
        return " " * len(match.group(0))

    masked = re.sub(r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\b", blank, text)
    masked = re.sub(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{4}\b", blank, masked)
    return masked


def split_time_range(value):
    """Split ``9:00 - 11:00 Morning`` into name/from/to (best effort)."""
    text = clean_text(value)
    if not text:
        return {"name": "", "from": None, "to": None}
    match = RANGE_RE.search(_mask_dates(text))
    if not match:
        return {"name": text, "from": None, "to": None}
    start = parse_time(text[match.start(1):match.end(1)])
    end = parse_time(text[match.start(2):match.end(2)])
    if not start or not end:
        return {"name": text, "from": None, "to": None}
    remainder = (text[:match.start()] + " " + text[match.end():]).strip()
    remainder = re.sub(r"\(\s*\)|\[\s*\]|\{\s*\}", " ", remainder)
    remainder = remainder.strip(" -–—:,(;)|[]{}")
    remainder = " ".join(remainder.split())
    return {"name": remainder, "from": start, "to": end}


def _base_year(start_date):
    if isinstance(start_date, date):
        return start_date.year
    try:
        return date.fromisoformat(str(start_date)).year
    except (TypeError, ValueError):
        return date.today().year


def _parse_date_string(text, start_date=None):
    raw = clean_text(text)
    if not raw:
        return None
    # "Day 1" / "D2" relative to the setup start date.
    m = _DAY_N_RE.fullmatch(raw.strip(" ."))
    if m and isinstance(start_date, date):
        number = int(m.group(1))
        if 1 <= number <= 400:
            return (start_date + timedelta(days=number - 1)).isoformat()

    # Excel serial dates stored as plain numbers.
    if re.fullmatch(r"\d{5}", raw):
        serial = int(raw)
        if 20000 <= serial <= 80000:
            return (date(1899, 12, 30) + timedelta(days=serial)).isoformat()

    # ISO date, optionally followed by a time.
    iso = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s].*)?$", raw)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3))).isoformat()
        except ValueError:
            getattr(iso, "group", lambda *_: None)
    m = _ISO_DATE_RE.search(raw)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            pass

    # Strip a leading weekday ("Monday, 5 Jan 2026").
    cleaned = re.sub(
        r"^(?:" + "|".join(WEEKDAYS) + r")[a-z]*\.?,?\s+", "", raw, flags=re.I
    )
    # Remove ordinal suffixes (5th -> 5).
    cleaned = re.sub(r"(\d{1,2})(?:st|nd|rd|th)\b", r"\1", cleaned, flags=re.I)
    cleaned = cleaned.replace(",", " ").strip()

    year = _base_year(start_date)
    if isinstance(start_date, date):
        year = start_date.year

    # Month-name formats (day first and month first).
    for fmt in (
        "%d %b %Y", "%d %B %Y", "%d %b %y", "%d %B %y",
        "%b %d %Y", "%B %d %Y", "%b %d %y", "%B %d %y",
    ):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            pass
    for fmt in ("%d %b", "%d %B", "%b %d", "%B %d"):
        try:
            parsed = datetime.strptime(cleaned, fmt)
            return date(year, parsed.month, parsed.day).isoformat()
        except ValueError:
            pass
    # "5 Jan" / "Jan 5" with extra tokens like "2026" handled above.
    m = _MONTH_DAY_RE.search(cleaned)
    if m:
        mon_text = m.group(2).lower()
        month = next(
            (idx + 1 for idx, name in enumerate(MONTHS)
             if name.startswith(mon_text) or name[:3] == mon_text[:3]),
            None,
        )
        if month:
            yr = int(m.group(3)) if m.group(3) else year
            if yr < 100:
                yr += 2000
            try:
                return date(yr, month, int(m.group(1))).isoformat()
            except ValueError:
                pass

    day_first = _DMY_DATE_RE.search(cleaned)
    if day_first:
        a, b, c = int(day_first.group(1)), int(day_first.group(2)), day_first.group(3)
        yr = int(c)
        if len(c) == 2:
            yr += 2000
        candidates = []
        # Day-first is the default for ambiguous values (e.g. 05/01/2026).
        try:
            candidates.append(date(yr, b, a).isoformat())
        except ValueError:
            pass
        if a != b:
            try:
                candidates.append(date(yr, a, b).isoformat())
            except ValueError:
                pass
        if candidates:
            return candidates[0]
    return None


def parse_date(value, start_date=None):
    """Parse a date cell into an ISO ``YYYY-MM-DD`` string (or None)."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return _parse_date_string(value, start_date)


def find_date_in_text(text, start_date=None):
    """Find the first date-like token inside a longer heading string."""
    raw = clean_text(text)
    if not raw:
        return None
    candidate = _parse_date_string(raw, start_date)
    if candidate:
        return candidate
    m = _ISO_DATE_RE.search(raw)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            pass
    m = _DMY_DATE_RE.search(raw)
    if m:
        try:
            return _parse_date_string(m.group(0), start_date)
        except (TypeError, ValueError):
            pass
    m = _MONTH_DAY_RE.search(raw)
    if m:
        return _parse_date_string(m.group(0), start_date)
    m = _DAY_N_RE.search(raw)
    if m and isinstance(start_date, date):
        number = int(m.group(1))
        if 1 <= number <= 400:
            return (start_date + timedelta(days=number - 1)).isoformat()
    return None


# =================== FILE EXTRACTION ===================
def _extract_csv(path):
    raw = open(path, "rb").read()
    text = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Could not read the CSV file.")
    sample = text[:4096]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        if sample.count("\t") > sample.count(","):
            delimiter = "\t"
        elif sample.count(";") > sample.count(","):
            delimiter = ";"
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [[clean_text(cell) for cell in row] for row in reader]
    return [{"name": "CSV", "rows": rows}]


def _extract_xlsx(path):
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:
        raise ValueError(
            "Could not read the Excel file. Make sure it is a valid .xlsx workbook."
        ) from exc
    sheets = []
    try:
        for sheet in workbook.worksheets:
            rows = []
            for row_idx, row in enumerate(sheet.iter_rows(values_only=True)):
                if row_idx >= MAX_SHEET_ROWS:
                    break
                values = [clean_text(cell) for cell in row[:60]]
                while values and values[-1] == "":
                    values.pop()
                rows.append(values)
            sheets.append({"name": sheet.title, "rows": rows})
    finally:
        workbook.close()
    return sheets


def _extract_xls(path):
    try:
        import xlrd
    except ImportError as exc:  # pragma: no cover - optional legacy format
        raise ValueError(
            "Legacy .xls files need the xlrd package. Save the sheet as .xlsx or .csv."
        ) from exc
    book = xlrd.open_workbook(path)
    sheets = []
    for sheet in book.sheets():
        rows = []
        for r in range(min(sheet.nrows, MAX_SHEET_ROWS)):
            values = []
            for c in range(min(sheet.ncols, 60)):
                cell = sheet.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        value = xlrd.xldate_as_datetime(cell.value, book.datemode)
                    except Exception:
                        value = cell.value
                else:
                    value = cell.value
                values.append(clean_text(value))
            while values and values[-1] == "":
                values.pop()
            rows.append(values)
        sheets.append({"name": sheet.name, "rows": rows})
    return sheets


def extract_sheets(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".csv", ".tsv", ".txt"):
        return _extract_csv(path)
    if ext in (".xlsx", ".xlsm", ".xltx", ".xltm"):
        return _extract_xlsx(path)
    if ext == ".xls":
        return _extract_xls(path)
    raise ValueError("Unsupported file type. Upload an .xlsx, .xls or .csv file.")


# =================== TABLE / MATRIX PARSERS ===================
def _norm_header(value):
    text = clean_text(value).lower()
    text = re.sub(r"[\(\)\[\]_:/\\.\-]+", " ", text)
    return " ".join(text.split())


def _header_kind(value):
    n = _norm_header(value)
    if not n or not re.search(r"[a-z]", n):
        return None
    # A header like "Session 1" or "Day 2" is a matrix column label, not a
    # column type.
    if re.search(r"\d", n) and (
        "session" in n or RANGE_RE.search(clean_text(value))
    ):
        return None
    if n in DATE_HEADERS:
        return "date"
    if any(word in n for word in ("start time", "from time", "start_time", "from_time")) or n in FROM_HEADERS:
        return "from"
    if any(word in n for word in ("end time", "to time", "finish time", "end_time", "to_time")) or n in TO_HEADERS:
        return "to"
    if n in RANGE_HEADERS or ("timing" in n and "session" not in n):
        return "range"
    if n in SESSION_HEADERS or (
        any(word in n for word in ("session", "topic", "activity", "module", "subject", "program", "event"))
        and not any(word in n for word in ("date", "time", "from", "to"))
        and "session" in n
        and len(n.split()) <= 4
        and not re.fullmatch(r"session\s*\d+", n)
    ):
        return "session"
    if n in NAME_HEADERS or (
        "name" in n
        and "session" not in n
        and "event" not in n
        and "topic" not in n
        and "activity" not in n
    ):
        return "name"
    return None


def _header_mapping(row):
    mapping = {}
    for idx, cell in enumerate(row):
        kind = _header_kind(cell)
        if kind and kind not in mapping:
            mapping[kind] = idx
    return mapping


def _find_header(rows, max_scan=30):
    best = None
    for idx, row in enumerate(rows[:max_scan]):
        mapping = _header_mapping(row)
        if not mapping:
            continue
        score = 0
        if "date" in mapping:
            score += 3
        for key in ("session", "from", "to", "range", "name"):
            if key in mapping:
                score += 2
        if score >= 2 and (best is None or score > best[0]):
            best = (score, idx, mapping)
    if not best:
        return None
    return {"row": best[1], "mapping": best[2]}


def _append_session(bucket, session):
    name = clean_text(session.get("name"))
    start = parse_time(session.get("from"))
    end = parse_time(session.get("to"))
    if not name and not start and not end:
        return
    if not name:
        name = "Session"
    # "Afternoon (1:00-3:00)" clearly means 13:00-15:00; apply that context
    # when the sheet omitted AM/PM.
    low = name.lower()
    if any(word in low for word in ("afternoon", "evening", "night")):
        if start and end:
            sh, eh = int(start[:2]), int(end[:2])
            if 1 <= sh < 12 and 0 <= eh < 12:
                start = f"{sh + 12:02d}:{start[3:]}"
                end = f"{eh + 12:02d}:{end[3:]}"
    entry = {"name": name, "from": start or "", "to": end or ""}
    if entry not in bucket:
        bucket.append(entry)


def _parse_tabular(rows, header_info, start_date):
    mapping = header_info["mapping"]
    header_idx = header_info["row"]
    has_date = "date" in mapping
    has_time_cols = any(k in mapping for k in ("session", "from", "to", "range"))
    if not has_time_cols:
        return {}, []

    schedule = {}
    template = []
    pending = []
    last_date = None
    saw_date = False

    # A day heading can sit above the Session/From/To header row.
    if not has_date:
        for heading_row in reversed(rows[:header_idx]):
            non_empty = [cell for cell in heading_row if cell.strip()]
            if 0 < len(non_empty) <= 3:
                maybe_date = find_date_in_text(" ".join(non_empty), start_date)
                if maybe_date:
                    last_date = maybe_date
                    saw_date = True
                    break

    def get(row, key):
        idx = mapping.get(key)
        if idx is None or idx >= len(row):
            return ""
        return row[idx]

    for raw_row in rows[header_idx + 1:]:
        row = list(raw_row)
        if not any(cell.strip() for cell in row):
            continue

        # Skip repeated headers embedded in the body / repeated for each day.
        if mapping and all(
            _header_kind(get(row, key)) == key
            for key in mapping
            if clean_text(get(row, key))
        ):
            continue

        row_date = None
        if has_date:
            date_value = get(row, "date")
            row_date = parse_date(date_value, start_date)
            if not row_date and date_value:
                row_date = find_date_in_text(date_value, start_date)
            # A "Day" column containing plain numbers (1, 2, ...) maps onto
            # the setup start date, just like "Day 1", "Day 2".
            if (
                not row_date
                and isinstance(start_date, date)
                and re.fullmatch(r"\d{1,3}", date_value or "")
                and "day" in _norm_header(rows[header_idx][mapping["date"]])
            ):
                number = int(date_value)
                if 1 <= number <= 400:
                    row_date = (start_date + timedelta(days=number - 1)).isoformat()
            if row_date:
                last_date = row_date
                saw_date = True
        else:
            # Day headings can live in a title row above Session/From/To rows.
            non_empty = [cell for cell in row if cell.strip()]
            if len(non_empty) == 1:
                maybe_date = find_date_in_text(non_empty[0], start_date)
                if maybe_date:
                    last_date = maybe_date
                    saw_date = True
                    continue

        session_raw = clean_text(get(row, "session"))
        from_raw = clean_text(get(row, "from"))
        to_raw = clean_text(get(row, "to"))
        range_raw = clean_text(get(row, "range"))

        # If a row contains only a date heading, it starts the next section.
        if (not session_raw and not from_raw and not to_raw and not range_raw):
            if not has_date:
                non_empty = [cell for cell in row if cell.strip()]
                if len(non_empty) == 1:
                    maybe_date = find_date_in_text(non_empty[0], start_date)
                    if maybe_date:
                        last_date = maybe_date
                        saw_date = True
            continue

        if session_raw.lower() in {"total", "grand total", "notes", "note"}:
            continue
        if _header_kind(session_raw) == "session" and not from_raw and not to_raw and not range_raw:
            continue

        start = parse_time(from_raw)
        end = parse_time(to_raw)
        if range_raw:
            rng = split_time_range(range_raw)
            if start is None:
                start = rng["from"]
            if end is None:
                end = rng["to"]
            if not session_raw and rng["name"] and _header_kind(rng["name"]) != "range":
                session_raw = rng["name"]
        if start is None and from_raw:
            rng = split_time_range(from_raw)
            start, end = rng["from"], end or rng["to"]
            if not session_raw and rng["name"]:
                session_raw = rng["name"]
        if end is None and to_raw:
            end = split_time_range(to_raw)["from"]

        if not (session_raw or start or end):
            continue
        session = {"name": session_raw, "from": start or "", "to": end or ""}

        if not has_date:
            if saw_date and last_date:
                _append_session(schedule.setdefault(last_date, []), session)
            else:
                pending.append(session)
        elif last_date:
            _append_session(schedule.setdefault(last_date, []), session)
        # Rows with a session/time but no date seen yet are kept as a template
        # only when the sheet has no dates at all.

    if has_date and not saw_date:
        # The sheet had a Date column but no usable date values; treat the
        # remaining session rows as a reusable template.
        for session in pending:
            _append_session(template, session)
        # Also re-scan rows without taking dates (template mode).
        if not template:
            for raw_row in rows[header_idx + 1:]:
                session_raw = clean_text(get(raw_row, "session"))
                from_raw = clean_text(get(raw_row, "from"))
                to_raw = clean_text(get(raw_row, "to"))
                range_raw = clean_text(get(raw_row, "range"))
                start = parse_time(from_raw)
                end = parse_time(to_raw)
                if range_raw:
                    rng = split_time_range(range_raw)
                    start = start or rng["from"]
                    end = end or rng["to"]
                    if not session_raw and rng["name"] and _header_kind(rng["name"]) != "range":
                        session_raw = rng["name"]
                if session_raw or start or end:
                    _append_session(template, {"name": session_raw, "from": start, "to": end})
    elif not has_date:
        for session in pending:
            _append_session(template, session)

    return {k: v for k, v in schedule.items() if v}, template


def _parse_wide_matrix(rows, start_date, max_scan=30):
    """Parse a sheet with dates down the rows and timed sessions across the top."""
    for header_idx, row in enumerate(rows[:max_scan]):
        if not row:
            continue
        date_cols = [i for i, cell in enumerate(row) if _header_kind(cell) == "date"]
        date_col = date_cols[0] if date_cols else None
        # A data row from a roster/attendance register can also contain time
        # ranges; never treat a row with a Name header as a matrix header.
        if date_col is None and any(_header_kind(cell) == "name" for cell in row):
            continue
        timed_cols = []
        for idx, cell in enumerate(row):
            if idx == date_col or not cell.strip():
                continue
            rng = split_time_range(cell)
            if rng["from"] and rng["to"]:
                timed_cols.append({
                    "col": idx,
                    "name": rng["name"],
                    "from": rng["from"],
                    "to": rng["to"],
                })
        if not timed_cols:
            continue
        # Without a date header, use the first column as the date column when
        # the rows below actually contain dates.
        if date_col is None:
            candidate_col = 0
            sample_dates = [
                parse_date(r[candidate_col], start_date)
                for r in rows[header_idx + 1: header_idx + 8]
                if len(r) > candidate_col
            ]
            if not any(sample_dates):
                continue
            date_col = candidate_col
            timed_cols = [t for t in timed_cols if t["col"] != date_col]
            if not timed_cols:
                continue

        schedule = {}
        for data_row in rows[header_idx + 1:]:
            if date_col >= len(data_row):
                continue
            row_date = parse_date(data_row[date_col], start_date)
            if not row_date:
                row_date = find_date_in_text(data_row[date_col], start_date)
            if not row_date:
                continue
            for col_info in timed_cols:
                idx = col_info["col"]
                if idx >= len(data_row):
                    continue
                cell = clean_text(data_row[idx])
                if not cell or cell in {"-", "—", "–", "nil", "none"}:
                    continue
                name = col_info["name"]
                start = col_info["from"]
                end = col_info["to"]
                cell_range = split_time_range(cell)
                if cell_range["from"] or cell_range["to"]:
                    start = cell_range["from"] or start
                    end = cell_range["to"] or end
                    cell = cell_range["name"] or cell
                if not name:
                    name = cell
                elif cell and cell.lower() not in {"class", "session", "lecture"}:
                    # If the header is a generic "Session 1" keep the richer
                    # cell label when the cell clearly names the session.
                    if re.fullmatch(r"session\s*\d+", name, re.I):
                        name = cell
                _append_session(
                    schedule.setdefault(row_date, []),
                    {"name": name, "from": start, "to": end},
                )
        if schedule:
            return schedule
    return {}


def _find_roster_header(rows):
    """Find a header row with a Name column, even in large/late-header sheets."""
    for idx, row in enumerate(rows):
        mapping = _header_mapping(row)
        if "name" not in mapping:
            continue
        # Schedule tables with Session / From / To / Time columns are not
        # participant rosters.
        if any(k in mapping for k in ("session", "from", "to", "range")):
            continue
        return {"row": idx, "mapping": mapping}
    return None


def _attendance_header_candidates(rows):
    """Yield header-like rows with a Name column and 'Session N' columns.

    Real attendance registers often repeat the same columns for every
    participant row (Employee ID, Name, School, Date, Session 1, Session 2)
    where Session 1/2 hold the session time range.  The header can also sit
    in the middle of a sheet after rows copied from another table, so scan all
    rows instead of only the first few.
    """
    for idx, row in enumerate(rows):
        mapping = _header_mapping(row)
        if "name" not in mapping:
            continue
        session_cols = []
        for col, cell in enumerate(row):
            n = _norm_header(cell)
            if re.fullmatch(r"session\s*\d+", n):
                session_cols.append((col, clean_text(cell)))
        if not session_cols:
            continue
        yield {
            "row": idx,
            "name_col": mapping["name"],
            "date_col": mapping.get("date"),
            "session_cols": session_cols,
        }


def _looks_like_attendance_header(row, header):
    if header["name_col"] < len(row) and _header_kind(row[header["name_col"]]) == "name":
        return True
    for col, _ in header["session_cols"]:
        if col < len(row) and re.fullmatch(r"session\s*\d+", _norm_header(row[col])):
            return True
    return False


def _parse_attendance_register(rows, sheet_name, start_date):
    """Parse an attendance register into per-day sessions and a shared roster.

    Example layout::

        S.no. | Employee ID | Name      | School | Date       | Session 1          | Session 2
        1     | GU...       | Raju R... | ...    | 2026-08-18 | 09:30 am to 12:30 pm | 01:30 pm to 04:30 pm

    The repeated time ranges describe each session column; every distinct
    Date becomes a day with those sessions.  Rows are participants, not
    schedule entries, so they must not create one session per participant.
    """
    for header in _attendance_header_candidates(rows):
        data_rows = []
        for idx, row in enumerate(rows):
            if idx == header["row"] or not any(cell.strip() for cell in row):
                continue
            if _looks_like_attendance_header(row, header):
                continue
            data_rows.append(row)

        sessions = []
        for col, label in header["session_cols"]:
            counts = {}
            for row in data_rows:
                if col >= len(row):
                    continue
                cell = clean_text(row[col])
                if not cell:
                    continue
                rng = split_time_range(cell)
                if rng["from"] and rng["to"]:
                    key = (rng["name"], rng["from"], rng["to"])
                    counts[key] = counts.get(key, 0) + 1
            if not counts:
                continue
            # The most common time range in the column defines the session.
            name, start, end = max(counts.items(), key=lambda item: item[1])[0]
            _append_session(sessions, {
                "name": name or label,
                "from": start,
                "to": end,
            })
        if not sessions:
            continue

        dates = []
        seen = set()
        date_col = header["date_col"]
        if date_col is not None:
            for row in data_rows:
                if date_col >= len(row):
                    continue
                value = clean_text(row[date_col])
                if not value:
                    continue
                parsed = parse_date(value, start_date)
                if not parsed:
                    parsed = find_date_in_text(value, start_date)
                if parsed and parsed not in seen:
                    seen.add(parsed)
                    dates.append(parsed)
        if not dates:
            sheet_date = find_date_in_text(sheet_name, start_date)
            if sheet_date:
                dates = [sheet_date]
        if dates:
            schedule = {day: [dict(session) for session in sessions] for day in dates}
            return schedule, []
        return {}, sessions
    return {}, []


def _parse_heuristic(rows, start_date):
    """Fallback for header-less sheets with date headings and time ranges."""
    # A roster / attendance register is a participant list, not a timetable.
    if _find_roster_header(rows):
        return {}, []
    schedule = {}
    template = []
    current_date = None
    saw_date = False
    for row in rows:
        cells = [clean_text(cell) for cell in row if clean_text(cell)]
        if not cells:
            continue
        row_text = " | ".join(cells)
        range_cells = [c for c in cells if RANGE_RE.search(_mask_dates(c))]
        if len(cells) <= 3 and find_date_in_text(row_text, start_date):
            if not range_cells:
                current_date = find_date_in_text(row_text, start_date)
                saw_date = True
                continue
            # A heading with a time range on the same line continues below.
            heading_date = find_date_in_text(row_text, start_date)
            if heading_date and not re.search(r"\d{1,2}:\d{2}", row_text):
                current_date = heading_date
                saw_date = True
                continue
        if not range_cells:
            continue
        for cell in range_cells:
            rng = split_time_range(cell)
            if not (rng["from"] and rng["to"]):
                continue
            others = [c for c in cells if c != cell]
            name_parts = []
            for other in others:
                if find_date_in_text(other, start_date) and len(other) <= 40:
                    heading_date = find_date_in_text(other, start_date)
                    if heading_date:
                        current_date = heading_date
                        saw_date = True
                    continue
                name_parts.append(other)
            name = rng["name"] or " ".join(name_parts)
            name = " ".join(name.split())
            entry = {"name": name, "from": rng["from"], "to": rng["to"]}
            if current_date:
                _append_session(schedule.setdefault(current_date, []), entry)
            else:
                template.append(entry)
    if saw_date:
        # Entries collected before the first date heading are ignored.
        return {k: v for k, v in schedule.items() if v}, []
    return {}, template


def _extract_roster(sheets):
    names = []
    seen = set()
    for sheet in sheets:
        rows = sheet["rows"]
        header_info = _find_roster_header(rows)
        if not header_info:
            continue
        mapping = header_info["mapping"]
        idx = mapping["name"]
        # Scan every row: in some attendance registers the header is repeated
        # in the middle of the sheet, with participant rows before and after.
        for row in rows:
            if idx >= len(row):
                continue
            value = clean_text(row[idx])
            if not value:
                continue
            # Remove leading serial numbers ("1. Amit Kumar").
            value = re.sub(r"^\d{1,3}[\.\)]\s*", "", value).strip()
            low = _norm_header(value)
            if low in ROSTER_SKIP_WORDS or _header_kind(value) == "name":
                continue
            if any(word in low.split() for word in ("total", "signature", "remarks")):
                continue
            letters = sum(ch.isalpha() for ch in value)
            digits = sum(ch.isdigit() for ch in value)
            if letters < 2 or digits > letters or len(value) > 80:
                continue
            key = low
            if key in seen:
                continue
            seen.add(key)
            names.append(value)
    return names


def _rule_parse(sheets, start_date):
    schedule = {}
    template = []
    for sheet in sheets:
        rows = sheet["rows"]
        attendance = _parse_attendance_register(rows, sheet["name"], start_date)
        if attendance[0] or attendance[1]:
            sheet_schedule, sheet_template = attendance
        else:
            header_info = _find_header(rows)
            tabular = ({}, [])
            if header_info:
                tabular = _parse_tabular(rows, header_info, start_date)
            wide = _parse_wide_matrix(rows, start_date)

            sheet_schedule = tabular[0]
            sheet_template = tabular[1]
            if sum(len(v) for v in wide.values()) > sum(len(v) for v in sheet_schedule.values()):
                sheet_schedule, sheet_template = wide, []
            if not sheet_schedule and not sheet_template:
                sheet_schedule, sheet_template = _parse_heuristic(rows, start_date)

        for day, sessions in sheet_schedule.items():
            bucket = schedule.setdefault(day, [])
            for session in sessions:
                _append_session(bucket, session)
        for session in sheet_template:
            _append_session(template, session)
    schedule = {day: sessions for day, sessions in schedule.items() if sessions}
    roster = _extract_roster(sheets)
    return schedule, template, roster


# =================== OPTIONAL AI NORMALISATION ===================
def _ai_config():
    api_key = (
        os.environ.get("AI_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("KILO_API_KEY")
        or ""
    ).strip()
    if not api_key:
        return None
    base_url = (
        os.environ.get("AI_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or "https://api.openai.com/v1"
    ).strip().rstrip("/")
    model = (
        os.environ.get("AI_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or "gpt-4o-mini"
    ).strip()
    return {"api_key": api_key, "base_url": base_url, "model": model}


def _dump_sheets(sheets, limit=16000):
    lines = []
    total = 0
    for sheet in sheets:
        lines.append(f"### Sheet: {sheet['name']}")
        for row in sheet["rows"]:
            if not any(cell.strip() for cell in row):
                continue
            line = " | ".join(cell for cell in row)
            if total + len(line) > limit:
                lines.append("... (truncated)")
                return "\n".join(lines)
            lines.append(line)
            total += len(line) + 1
    return "\n".join(lines)


def _normalise_ai_payload(payload, start_date):
    if not isinstance(payload, dict):
        return None
    schedule = {}
    template = []
    raw_schedule = payload.get("schedule")
    if isinstance(raw_schedule, dict):
        raw_schedule = [
            {"date": day, "sessions": sessions}
            for day, sessions in raw_schedule.items()
        ]
    if isinstance(raw_schedule, list):
        for entry in raw_schedule:
            if not isinstance(entry, dict):
                continue
            day = parse_date(entry.get("date"), start_date)
            sessions = entry.get("sessions")
            if day is None or not isinstance(sessions, list):
                continue
            bucket = schedule.setdefault(day, [])
            for session in sessions:
                if not isinstance(session, dict):
                    continue
                item = {
                    "name": clean_text(session.get("name")),
                    "from": parse_time(session.get("from")) or "",
                    "to": parse_time(session.get("to")) or "",
                }
                if item["name"] or item["from"] or item["to"]:
                    _append_session(bucket, item)
    raw_template = payload.get("templateSessions")
    if isinstance(raw_template, list):
        for session in raw_template:
            if not isinstance(session, dict):
                continue
            _append_session(template, {
                "name": clean_text(session.get("name")),
                "from": parse_time(session.get("from")) or "",
                "to": parse_time(session.get("to")) or "",
            })
    roster = []
    seen = set()
    for value in payload.get("roster") or []:
        name = clean_text(value)
        if not name or len(name) > 80:
            continue
        key = _norm_header(name)
        if key in seen:
            continue
        seen.add(key)
        roster.append(name)
    schedule = {day: sessions for day, sessions in schedule.items() if sessions}
    if not schedule and not template and not roster:
        return None
    return {
        "title": clean_text(payload.get("title")),
        "schedule": schedule,
        "templateSessions": template,
        "roster": roster,
    }


def _ai_parse(sheets, start_date):
    config = _ai_config()
    if not config:
        return None
    dump = _dump_sheets(sheets)
    if not dump.strip():
        return None
    prompt = (
        "You are a timetable parser. Read the spreadsheet text below and "
        "return ONLY a JSON object with this exact shape:\n"
        '{"title": string, "schedule": [{"date": "YYYY-MM-DD", '
        '"sessions": [{"name": string, "from": "HH:MM", "to": "HH:MM"}]}], '
        '"templateSessions": [{"name": string, "from": "HH:MM", "to": "HH:MM"}], '
        '"roster": [string]}\n\n'
        "Rules:\n"
        "- Put dated sessions in schedule. Use 24-hour HH:MM times.\n"
        "- If the sheet has sessions with times but no dates, put them in "
        "templateSessions and leave schedule empty.\n"
        "- If a date is written as Day 1, Day 2, ... map it using the session "
        "start date if one is known: "
        + (start_date.isoformat() if isinstance(start_date, date) else "not given")
        + ".\n"
        "- Put student names in roster only if the workbook contains a student "
        "roster; never put session names in roster.\n"
        "- Do not invent dates, sessions, times or names that are not present.\n"
        "- If a session has no name, use a short sensible name such as "
        "'Session 1'. Omit empty fields/arrays rather than using nulls.\n\n"
        "Spreadsheet text:\n" + dump
    )
    body = json.dumps({
        "model": config["model"],
        "temperature": 0,
        "messages": [
            {"role": "system", "content": "You parse spreadsheets into strict JSON."},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")
    request = urllib.request.Request(
        config["base_url"] + "/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + config["api_key"],
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.loads(response.read().decode("utf-8"))
        content = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
        )
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError) as exc:
        log.warning("AI schedule parse failed, using rule parser: %s", exc)
        return None
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("AI schedule parse failed unexpectedly: %s", exc)
        return None
    if not isinstance(content, str) or not content.strip():
        return None
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        payload = json.loads(text)
    except ValueError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            payload = json.loads(text[start:end + 1])
        except ValueError:
            return None
    return _normalise_ai_payload(payload, start_date)


# =================== PUBLIC ENTRY POINT ===================
def parse_schedule_file(path, start_date=None, filename="", use_ai=True):
    """Parse an Excel/CSV workbook into schedule + optional roster.

    ``start_date`` may be an ISO string or ``date`` and is used to resolve
    labels like "Day 1".  Returns a plain dict ready for ``jsonify``.
    """
    if isinstance(start_date, str):
        try:
            start = date.fromisoformat(start_date)
        except ValueError:
            start = None
    elif isinstance(start_date, date):
        start = start_date
    else:
        start = None

    sheets = extract_sheets(path)
    schedule, template, roster = _rule_parse(sheets, start)
    ai_result = _ai_parse(sheets, start) if use_ai else None

    source = "rules"
    title = ""
    if ai_result:
        source = "ai"
        if ai_result.get("schedule"):
            schedule = ai_result["schedule"]
        if ai_result.get("templateSessions"):
            template = ai_result["templateSessions"]
        if ai_result.get("roster"):
            roster = ai_result["roster"]
        title = ai_result.get("title") or ""
    elif filename:
        stem = os.path.splitext(os.path.basename(filename))[0]
        cleaned = re.sub(r"[_\-]+", " ", stem).strip()
        if cleaned and cleaned.lower() not in {
            "schedule", "timetable", "time table", "sheet", "book1",
            "excel", "csv", "worksheet", "session", "sessions",
        }:
            title = cleaned[:100]

    schedule = {
        day: sessions
        for day, sessions in sorted(schedule.items())
        if sessions
    }
    dates = sorted(schedule.keys())
    warnings = []
    if dates:
        try:
            first = date.fromisoformat(dates[0])
            last = date.fromisoformat(dates[-1])
            span = (last - first).days + 1
            if span > len(dates):
                warnings.append(
                    "The parsed dates are not consecutive; the date range "
                    "also includes unlisted days without session times."
                )
            if span > 60:
                warnings.append(
                    "The parsed schedule spans more than 60 days; only the "
                    "first 60 days can be stored in one Master Sheet session."
                )
        except ValueError:
            pass

    session_count = sum(len(v) for v in schedule.values()) + len(template)
    return {
        "status": "success",
        "source": source,
        "title": title,
        "schedule": schedule,
        "templateSessions": template,
        "dates": dates,
        "startDate": dates[0] if dates else None,
        "endDate": dates[-1] if dates else None,
        "sessionCount": session_count,
        "roster": roster,
        "warnings": warnings,
    }
