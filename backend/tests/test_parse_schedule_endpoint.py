"""Tests for /parse-schedule (Excel / CSV timetable + roster parsing).

Run:  python backend/tests/test_parse_schedule_endpoint.py
"""
import importlib.util
import io
import os
import sys
import tempfile
import types
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
os.chdir(tempfile.mkdtemp())  # keep uploads/ out of the repo

easyocr_stub = types.ModuleType("easyocr")

class _Reader:
    def __init__(self, langs, **kw):
        pass

    def readtext(self, path, detail=1, paragraph=False):
        return []


easyocr_stub.Reader = _Reader
sys.modules["easyocr"] = easyocr_stub

cors_stub = types.ModuleType("flask_cors")
cors_stub.CORS = lambda *a, **k: None
sys.modules["flask_cors"] = cors_stub

# Never call a real AI provider from tests.
os.environ.pop("AI_API_KEY", None)
os.environ.pop("OPENAI_API_KEY", None)
os.environ.pop("KILO_API_KEY", None)

spec = importlib.util.spec_from_file_location(
    "attapp", os.path.join(ROOT, "backend", "app.py")
)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
app.app.config["TESTING"] = True
client = app.app.test_client()


def post(filename, payload, form=None):
    data = {"file": (io.BytesIO(payload), filename)}
    if form:
        data.update(form)
    return client.post("/parse-schedule", data=data, content_type="multipart/form-data")


def xlsx_bytes(build):
    from openpyxl import Workbook

    wb = Workbook()
    build(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# 1. Multi-day / multi-session Excel table
def build_schedule(wb):
    ws = wb.active
    ws.title = "Timetable"
    ws.append(["Date", "Session", "From", "To"])
    ws.append([date(2026, 1, 5), "Morning", "9:00", "11:00"])
    ws.append(["", "Afternoon", "1:00 PM", "3:00 PM"])
    ws.append(["Day 2", "Lab", "10:00", "12:00"])

res = post(
    "Seminar Schedule.xlsx",
    xlsx_bytes(build_schedule),
    {"startDate": "2026-01-05"},
)
assert res.status_code == 200, res.get_data(as_text=True)
body = res.get_json()
assert body["status"] == "success" and body["source"] == "rules", body
assert body["startDate"] == "2026-01-05" and body["endDate"] == "2026-01-06", body
assert body["schedule"]["2026-01-05"] == [
    {"name": "Morning", "from": "09:00", "to": "11:00"},
    {"name": "Afternoon", "from": "13:00", "to": "15:00"},
], body
assert body["schedule"]["2026-01-06"] == [
    {"name": "Lab", "from": "10:00", "to": "12:00"},
], body
assert body["sessionCount"] == 3, body
print("1. xlsx multi-session day -> 2 sessions on day 1, carried date, Day 2")

# 2. CSV Day / Session / Timing columns (single Time range column)
csv_payload = (
    "Day,Session,Timing\n"
    "1,Morning,9:00-11:00\n"
    "1,Afternoon,13:00-15:00\n"
    "2,Lab,10:00-12:00\n"
).encode("utf-8")
res = post("schedule.csv", csv_payload, {"startDate": "2026-02-01"})
assert res.status_code == 200, res.get_data(as_text=True)
body = res.get_json()
assert body["status"] == "success", body
assert body["schedule"]["2026-02-01"][1] == {
    "name": "Afternoon", "from": "13:00", "to": "15:00"
}, body
assert body["schedule"]["2026-02-02"][0]["name"] == "Lab", body
print("2. csv Day + Timing      -> range split into from/to")

# 3. Wide matrix (dates down rows, timed session columns across top)
def build_matrix(wb):
    ws = wb.active
    ws.append(["Date", "Morning (9:00-11:00)", "Afternoon (1:00-3:00)"])
    ws.append(["2026-03-02", "Morning", "Afternoon"])
    ws.append(["2026-03-03", "Morning", "-"])

res = post("matrix.xlsx", xlsx_bytes(build_matrix))
assert res.status_code == 200, res.get_data(as_text=True)
body = res.get_json()
assert body["status"] == "success", body
assert body["schedule"]["2026-03-02"] == [
    {"name": "Morning", "from": "09:00", "to": "11:00"},
    {"name": "Afternoon", "from": "13:00", "to": "15:00"},
], body
assert len(body["schedule"]["2026-03-03"]) == 1, body
print("3. wide matrix workbook  -> session times read from column headers")

# 4. Template sessions (no dates) + roster on a second sheet
def build_template_roster(wb):
    ws = wb.active
    ws.title = "Students"
    ws.append(["Roll No", "Student Name"])
    ws.append([1, "Amit Kumar"])
    ws.append([2, "Sara Singh"])
    ws2 = wb.create_sheet("Sessions")
    ws2.append(["Session", "From", "To"])
    ws2.append(["Morning", "9:00", "11:00"])
    ws2.append(["Afternoon", "1:00 PM", "3:00 PM"])

res = post("workshop.xlsx", xlsx_bytes(build_template_roster))
assert res.status_code == 200, res.get_data(as_text=True)
body = res.get_json()
assert body["schedule"] == {}, body
assert body["templateSessions"] == [
    {"name": "Morning", "from": "09:00", "to": "11:00"},
    {"name": "Afternoon", "from": "13:00", "to": "15:00"},
], body
assert body["roster"] == ["Amit Kumar", "Sara Singh"], body
print("4. template + roster     -> reusable sessions and student names")

# 5. Day headings above Session / From / To rows
sections_csv = (
    "Day 1 - 2026-03-02\n"
    "Session,From,To\n"
    "Morning,9:00,11:00\n"
    "Day 2 - 2026-03-03\n"
    "Session,From,To\n"
    "Afternoon,13:00,15:00\n"
).encode("utf-8")
res = post("sections.csv", sections_csv)
assert res.status_code == 200, res.get_data(as_text=True)
body = res.get_json()
assert body["schedule"]["2026-03-02"][0]["name"] == "Morning", body
assert body["schedule"]["2026-03-03"][0]["name"] == "Afternoon", body
print("5. day section headings  -> sessions attached to each date")

# 6. Error handling
res = client.post("/parse-schedule", data={}, content_type="multipart/form-data")
assert res.status_code == 400, res.status_code
res = post("notes.txt", b"hello")
assert res.status_code == 400 and res.get_json()["status"] == "fail", res.status_code
res = post("broken.xlsx", b"not a real workbook")
assert res.status_code == 400 and res.get_json()["status"] == "fail", res.status_code
res = post("empty.csv", b"foo,bar\n1,2\n")
assert res.status_code == 200, res.status_code
assert res.get_json()["status"] == "fail", res.get_json()
print("6. invalid / empty files -> clear 400 / fail responses")

# 7. uploads/ clean after all requests
leftover = os.listdir("uploads") if os.path.isdir("uploads") else []
assert leftover == [], leftover
print("7. uploads/ clean        -> after all requests")

print("\nALL PARSE-SCHEDULE CHECKS PASSED")
