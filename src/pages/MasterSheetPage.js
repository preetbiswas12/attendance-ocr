import React, { useEffect, useState } from "react";
import axios from "axios";
import "../App.css";
import API_URL from "../api";
import { isPdfFile, pdfToPageFiles, recognizeSheet } from "../ocr";

const STORAGE_KEY = "regisai.masterSession.v1";
const MATCH_THRESHOLD = 0.68;
const MAX_DAYS = 60;
const FULL_DAY_ID = "day";

let idCounter = 0;
function makeId(prefix = "s") {
  idCounter += 1;
  return `${prefix}_${Date.now().toString(36)}_${idCounter}_${Math.random()
    .toString(36)
    .slice(2, 7)}`;
}

function makeSessionId() {
  return `ms_${Date.now().toString(36)}_${Math.random()
    .toString(36)
    .slice(2, 12)}`;
}

function todayIso() {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function isValidIsoDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value || "")) return false;
  const [y, m, d] = value.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return (
    dt.getUTCFullYear() === y &&
    dt.getUTCMonth() === m - 1 &&
    dt.getUTCDate() === d
  );
}

function getDates(startDate, numDays) {
  if (!isValidIsoDate(startDate)) return [];
  const count = Number(numDays);
  if (!Number.isInteger(count) || count < 1 || count > MAX_DAYS) return [];
  const [y, m, d] = startDate.split("-").map(Number);
  const dates = [];
  for (let i = 0; i < count; i += 1) {
    const dt = new Date(Date.UTC(y, m - 1, d + i));
    dates.push(dt.toISOString().slice(0, 10));
  }
  return dates;
}

function daysBetweenInclusive(startIso, endIso) {
  if (!isValidIsoDate(startIso) || !isValidIsoDate(endIso)) return 0;
  const [sy, sm, sd] = startIso.split("-").map(Number);
  const [ey, em, ed] = endIso.split("-").map(Number);
  const start = Date.UTC(sy, sm - 1, sd);
  const end = Date.UTC(ey, em - 1, ed);
  return Math.floor((end - start) / 86400000) + 1;
}

function formatDate(iso) {
  if (!isValidIsoDate(iso)) return iso || "";
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

function shortDate(iso) {
  if (!isValidIsoDate(iso)) return iso || "";
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
}

function normalizeTimeValue(value) {
  const match = /^(\d{1,2}):(\d{2})/.exec(String(value || "").trim());
  if (!match) return "";
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (hours > 23 || minutes > 59) return "";
  return `${String(hours).padStart(2, "0")}:${match[2]}`;
}

function normalizeSessionList(rawList) {
  if (!Array.isArray(rawList)) return [];
  const out = [];
  rawList.forEach((raw) => {
    if (!raw || typeof raw !== "object") return;
    const name = String(raw.name || "").trim();
    const from = normalizeTimeValue(raw.from);
    const to = normalizeTimeValue(raw.to);
    if (!name && !from && !to) return;
    const rawId = String(raw.id || "");
    out.push({
      id: /^[A-Za-z0-9_-]{3,60}$/.test(rawId) ? rawId : makeId("ss"),
      name,
      from,
      to,
    });
  });
  return out;
}

function normalizeSchedule(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  const out = {};
  Object.keys(raw).forEach((date) => {
    if (!isValidIsoDate(date)) return;
    const list = normalizeSessionList(raw[date]);
    if (list.length) out[date] = list;
  });
  return out;
}

function normalizeDays(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  const out = {};
  Object.keys(raw).forEach((date) => {
    if (!isValidIsoDate(date)) return;
    const value = raw[date];
    if (!value || typeof value !== "object" || Array.isArray(value)) return;
    const records = {};
    if (value.present && typeof value.present === "object") {
      // Legacy v1 record: one attendance map per date.
      records[FULL_DAY_ID] = {
        present: { ...value.present },
        updatedAt: value.updatedAt || new Date().toISOString(),
      };
    } else {
      Object.keys(value).forEach((sessionId) => {
        const record = value[sessionId];
        if (
          record &&
          typeof record === "object" &&
          record.present &&
          typeof record.present === "object"
        ) {
          records[sessionId] = {
            present: { ...record.present },
            updatedAt: record.updatedAt || new Date().toISOString(),
          };
        }
      });
    }
    if (Object.keys(records).length) out[date] = records;
  });
  return out;
}

function loadSession() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const saved = JSON.parse(raw);
    if (
      !saved ||
      typeof saved !== "object" ||
      !Array.isArray(saved.roster) ||
      !getDates(saved.startDate, saved.numDays).length
    ) {
      return null;
    }
    const sessionId = /^[A-Za-z0-9_-]{8,80}$/.test(saved.id || "")
      ? saved.id
      : makeSessionId();
    return {
      id: sessionId,
      title: saved.title || "Attendance",
      startDate: saved.startDate,
      numDays: Number(saved.numDays),
      side: ["left", "right", "both"].includes(saved.side)
        ? saved.side
        : "right",
      roster: saved.roster.filter((s) => s && s.id && s.name),
      schedule: normalizeSchedule(saved.schedule),
      days: normalizeDays(saved.days),
      createdAt: saved.createdAt || new Date().toISOString(),
    };
  } catch (err) {
    return null;
  }
}

function deriveSetupMode(schedule, dates) {
  const empty = {
    sameForAllDays: true,
    templateSessions: [],
    sessionsByDate: {},
  };
  if (!dates.length) return empty;
  const anySessions = dates.some(
    (date) => (schedule?.[date]?.length || 0) > 0
  );
  if (!anySessions) return empty;
  const first = schedule[dates[0]] || [];
  const allSame =
    first.length > 0 &&
    dates.every((date) => {
      const list = schedule[date] || [];
      return (
        list.length === first.length &&
        list.every(
          (session, idx) =>
            session.name === first[idx].name &&
            session.from === first[idx].from &&
            session.to === first[idx].to
        )
      );
    });
  if (allSame) {
    return {
      sameForAllDays: true,
      templateSessions: first.map((s) => ({ ...s })),
      sessionsByDate: {},
    };
  }
  const sessionsByDate = {};
  dates.forEach((date) => {
    const list = schedule[date] || [];
    if (list.length) sessionsByDate[date] = list.map((s) => ({ ...s }));
  });
  return {
    sameForAllDays: false,
    templateSessions: first.map((s) => ({ ...s })),
    sessionsByDate,
  };
}

function toSetup(session) {
  if (!session) {
    return {
      title: "",
      startDate: todayIso(),
      numDays: 1,
      side: "right",
      roster: [],
      sameForAllDays: true,
      templateSessions: [],
      sessionsByDate: {},
    };
  }
  const dates = getDates(session.startDate, session.numDays);
  const mode = deriveSetupMode(session.schedule || {}, dates);
  return {
    title: session.title,
    startDate: session.startDate,
    numDays: session.numDays,
    side: session.side || "right",
    roster: session.roster.map((s) => ({ ...s })),
    ...mode,
  };
}

function fullDaySession() {
  return { id: FULL_DAY_ID, name: "Full day", from: "", to: "" };
}

function getSessionsForSchedule(schedule, date) {
  const list = schedule?.[date];
  if (Array.isArray(list) && list.length) return list;
  return [fullDaySession()];
}

function sessionTimeRange(session) {
  if (!session || (!session.from && !session.to)) return "";
  return `${session.from || "?"}–${session.to || "?"}`;
}

function sessionDisplayName(session) {
  if (!session) return "Session";
  const name = String(session.name || "").trim();
  const range = sessionTimeRange(session);
  const isFullDay =
    session.id === FULL_DAY_ID && (!name || name === "Full day" || name === "Full Day");
  if (isFullDay) return range ? `Full day (${range})` : "Full day";
  if (name && range) return `${name} (${range})`;
  if (name) return name;
  if (range) return range;
  return "Session";
}

function sessionColumnLabel(slot) {
  if (slot.session.id === FULL_DAY_ID) return "";
  const name = slot.session.name || "Session";
  const range = sessionTimeRange(slot.session);
  return range ? `${name} · ${range}` : name;
}

function slotCsvLabel(slot) {
  const datePart = `${slot.date} (${shortDate(slot.date)})`;
  if (slot.session.id === FULL_DAY_ID) return datePart;
  const name = slot.session.name || "Session";
  const range = sessionTimeRange(slot.session);
  return `${datePart} ${name}${range ? ` ${range}` : ""}`;
}

function scheduleHasSessions(schedule, dates) {
  return dates.some((date) => (schedule?.[date]?.length || 0) > 0);
}

function cleanSessionRows(list, label) {
  const cleaned = [];
  (list || []).forEach((row, idx) => {
    const rawFrom = String(row?.from || "").trim();
    const rawTo = String(row?.to || "").trim();
    const name = String(row?.name || "").trim();
    if (!name && !rawFrom && !rawTo) return;
    const from = normalizeTimeValue(rawFrom);
    const to = normalizeTimeValue(rawTo);
    if (!from || !to) {
      throw new Error(
        `${label}: session ${idx + 1} needs both a valid From and To time.`
      );
    }
    if (from && to && from >= to) {
      throw new Error(
        `${label}: session ${idx + 1} has From time after To time.`
      );
    }
    const rawId = String(row?.id || "");
    cleaned.push({
      id: /^[A-Za-z0-9_-]{3,60}$/.test(rawId) ? rawId : makeId("ss"),
      name: name || `Session ${cleaned.length + 1}`,
      from,
      to,
    });
  });
  return cleaned;
}

function buildScheduleFromSetup(setup, dates) {
  const schedule = {};
  if (setup.sameForAllDays) {
    const template = cleanSessionRows(setup.templateSessions, "Sessions");
    if (template.length) {
      dates.forEach((date) => {
        schedule[date] = template.map((session) => ({ ...session }));
      });
    }
    return schedule;
  }
  dates.forEach((date) => {
    const list = cleanSessionRows(
      setup.sessionsByDate?.[date] || [],
      `Sessions for ${formatDate(date)}`
    );
    if (list.length) schedule[date] = list;
  });
  return schedule;
}

function makeDraft(date, sessionId, record) {
  if (!record) return null;
  return {
    date,
    sessionId,
    present: { ...record.present },
    overlay: "",
    addedStudents: [],
    matchedCount: null,
    detectedPresentCount: null,
    dirty: false,
  };
}

function normalizeName(value) {
  return String(value || "")
    .toLowerCase()
    .replace(/^\s*\d+[\s.):-]+/, "")
    .replace(/[^a-z0-9\s]/g, " ")
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");
}

function levenshtein(a, b) {
  if (a === b) return 0;
  if (!a.length) return b.length;
  if (!b.length) return a.length;
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i += 1) {
    const cur = [i];
    for (let j = 1; j <= b.length; j += 1) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
    }
    prev = cur;
  }
  return prev[b.length];
}

function nameScore(a, b) {
  const na = normalizeName(a);
  const nb = normalizeName(b);
  if (!na || !nb) return 0;
  if (na === nb) return 1;
  const full = 1 - levenshtein(na, nb) / Math.max(na.length, nb.length);
  const ta = na.split(" ");
  const tb = nb.split(" ");
  const [shorter, longer] = ta.length <= tb.length ? [ta, tb] : [tb, ta];
  let tokenSum = 0;
  shorter.forEach((token) => {
    let best = 0;
    longer.forEach((other) => {
      if (token === other) {
        best = 1;
      } else {
        const score =
          1 - levenshtein(token, other) / Math.max(token.length, other.length);
        if (score > best) best = score;
      }
    });
    tokenSum += best;
  });
  const tokenScore =
    (tokenSum / Math.max(shorter.length, 1)) *
    (shorter.length / Math.max(longer.length, 1));
  // If a single-word handwritten name (e.g. "Amit") strongly matches one token
  // of a multi-word roster name ("Amit Kumar"), allow it to match.
  const singleTokenBoost =
    shorter.length === 1 && tokenSum >= 0.85 ? tokenSum * 0.85 : 0;
  return Math.max(full, tokenScore, singleTokenBoost);
}

export function matchPresent(detected, roster) {
  const present = {};
  roster.forEach((student) => {
    present[student.id] = false;
  });

  const presentNames = (detected || [])
    .filter((s) => s && s.present && s.name)
    .map((s) => s.name);

  const pairs = [];
  presentNames.forEach((name, detectedIndex) => {
    roster.forEach((student) => {
      const score = nameScore(name, student.name);
      if (score >= MATCH_THRESHOLD) {
        pairs.push({ detectedIndex, id: student.id, score });
      }
    });
  });
  pairs.sort((a, b) => b.score - a.score);

  const usedDetected = new Set();
  const usedRoster = new Set();
  const matchedNames = [];
  const rosterById = new Map(roster.map((s) => [s.id, s]));
  pairs.forEach((pair) => {
    if (usedDetected.has(pair.detectedIndex) || usedRoster.has(pair.id)) {
      return;
    }
    usedDetected.add(pair.detectedIndex);
    usedRoster.add(pair.id);
    present[pair.id] = true;
    const student = rosterById.get(pair.id);
    if (student) matchedNames.push(student.name);
  });

  // Present signatures that do not match anyone on the roster belong to a
  // student who joined/was added by hand on the physical sheet. Add them to
  // the roster (once) and mark them present. Roster members who did not
  // appear on this day's sheet stay false below - default absent.
  const added = [];
  presentNames.forEach((rawName, detectedIndex) => {
    if (usedDetected.has(detectedIndex)) return;
    const name = String(rawName).replace(/\s+/g, " ").trim();
    if (!name) return;
    if (added.some((student) => nameScore(name, student.name) >= MATCH_THRESHOLD)) {
      return;
    }
    const student = { id: makeId(), name };
    added.push(student);
    present[student.id] = true;
  });

  return {
    present,
    added,
    matchedNames,
    matchedCount: usedDetected.size,
    detectedPresentCount: presentNames.length,
  };
}

function csvCell(value) {
  const text = String(value ?? "");
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function slugify(value) {
  return (
    String(value || "session")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "") || "session"
  );
}

function downloadCsv(filename, rows) {
  const csv = rows.map((row) => row.map(csvCell).join(",")).join("\r\n");
  const blob = new Blob(["\uFEFF" + csv], {
    type: "text/csv;charset=utf-8;",
  });
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(url);
}

function MasterSheetPage() {
  const [session, setSession] = useState(loadSession);
  const [tab, setTab] = useState(() => (session ? "mark" : "setup"));

  const initialDates = session
    ? getDates(session.startDate, session.numDays)
    : [];
  const firstDate = initialDates[0] || "";
  const initialSessions = session
    ? getSessionsForSchedule(session.schedule, firstDate)
    : [fullDaySession()];
  const initialSessionId = initialSessions[0]?.id || FULL_DAY_ID;

  const [selectedDate, setSelectedDate] = useState(firstDate);
  const [selectedSessionId, setSelectedSessionId] = useState(initialSessionId);
  const [dayDraft, setDayDraft] = useState(() =>
    makeDraft(
      firstDate,
      initialSessionId,
      session?.days?.[firstDate]?.[initialSessionId]
    )
  );

  // Setup tab state
  const [setup, setSetup] = useState(() => toSetup(session));
  const [rosterFile, setRosterFile] = useState(null);
  const [rosterLoading, setRosterLoading] = useState(false);
  const [setupError, setSetupError] = useState("");
  const [setupMsg, setSetupMsg] = useState("");
  const [newStudentName, setNewStudentName] = useState("");
  const [pasteText, setPasteText] = useState("");
  const [scheduleFile, setScheduleFile] = useState(null);
  const [scheduleLoading, setScheduleLoading] = useState(false);
  const [scheduleError, setScheduleError] = useState("");
  const [scheduleMsg, setScheduleMsg] = useState("");

  // Mark-day tab state
  const [dayFile, setDayFile] = useState(null);
  const [dayFileKey, setDayFileKey] = useState(0);
  const [dayLoading, setDayLoading] = useState(false);
  const [dayError, setDayError] = useState("");
  const [dayInfo, setDayInfo] = useState("");

  // Master tab state
  const [masterView, setMasterView] = useState("all");
  const [syncState, setSyncState] = useState("idle");

  useEffect(() => {
    try {
      if (session) {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
      } else {
        window.localStorage.removeItem(STORAGE_KEY);
      }
    } catch (err) {
      // Storage can be unavailable (private mode/quota); the page still works.
    }
  }, [session]);

  // Mirror the session to the backend (Turso in production) after every
  // change. Local storage stays the offline fallback if the API is unreachable.
  useEffect(() => {
    if (!session || !session.id) return undefined;
    let cancelled = false;
    setSyncState("saving");
    const timer = window.setTimeout(async () => {
      try {
        await axios.put(`${API_URL}/master-sessions/${session.id}`, session, {
          timeout: 15000,
        });
        if (!cancelled) setSyncState("saved");
      } catch (err) {
        if (!cancelled) setSyncState("local");
      }
    }, 500);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [session]);

  const syncLabel =
    syncState === "saving"
      ? "Syncing to cloud…"
      : syncState === "saved"
      ? "Saved to cloud"
      : syncState === "local"
      ? "Saved on this device (cloud unavailable)"
      : "";

  const dates = session ? getDates(session.startDate, session.numDays) : [];
  const days = session?.days || {};
  const schedule = session?.schedule || {};
  const explicitSchedule = scheduleHasSessions(schedule, dates);

  const allSlots = [];
  dates.forEach((date) => {
    getSessionsForSchedule(schedule, date).forEach((daySession) => {
      const record = days[date]?.[daySession.id];
      allSlots.push({
        key: `${date}|${daySession.id}`,
        date,
        session: daySession,
        record,
      });
    });
  });
  const markedCount = allSlots.filter((slot) => Boolean(slot.record)).length;
  const activeDate = dates.includes(selectedDate) ? selectedDate : dates[0] || "";
  const activeDaySessions = session
    ? getSessionsForSchedule(schedule, activeDate)
    : [fullDaySession()];
  const activeSession =
    activeDaySessions.find((s) => s.id === selectedSessionId) ||
    activeDaySessions[0] ||
    fullDaySession();
  const activeSessionId = activeSession.id;
  const activeSessionHasSelector = Boolean(schedule?.[activeDate]?.length);
  const setupPreviewDates = getDates(setup.startDate, setup.numDays);

  const setupChange = (e) => {
    const { name, value } = e.target;
    setSetup((prev) => ({ ...prev, [name]: value }));
    setSetupMsg("");
  };

  const updateRosterName = (id, name) => {
    setSetup((prev) => ({
      ...prev,
      roster: prev.roster.map((s) => (s.id === id ? { ...s, name } : s)),
    }));
    setSetupMsg("");
  };

  const removeRosterStudent = (id) => {
    setSetup((prev) => ({
      ...prev,
      roster: prev.roster.filter((s) => s.id !== id),
    }));
    setSetupMsg("");
  };

  const addRosterStudent = () => {
    const name = newStudentName.trim();
    if (!name) return;
    setSetup((prev) => ({
      ...prev,
      roster: [...prev.roster, { id: makeId(), name }],
    }));
    setNewStudentName("");
    setSetupMsg("");
  };

  const addPastedNames = () => {
    const names = pasteText
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    if (!names.length) return;
    setSetup((prev) => ({
      ...prev,
      roster: [
        ...prev.roster,
        ...names.map((name) => ({ id: makeId(), name })),
      ],
    }));
    setPasteText("");
    setSetupMsg("");
  };

  // ---------- Session / schedule editor handlers ----------
  const toggleSameForAllDays = (checked) => {
    setSetup((prev) => {
      const previewDates = getDates(prev.startDate, prev.numDays);
      if (!checked) {
        const byDate = { ...(prev.sessionsByDate || {}) };
        previewDates.forEach((date) => {
          if (!byDate[date]) {
            byDate[date] = (prev.templateSessions || []).map((s) => ({
              ...s,
            }));
          }
        });
        return {
          ...prev,
          sameForAllDays: false,
          sessionsByDate: byDate,
        };
      }
      const firstExisting = previewDates
        .map((date) => prev.sessionsByDate?.[date])
        .find((list) => list && list.length);
      const template = firstExisting || prev.templateSessions || [];
      return {
        ...prev,
        sameForAllDays: true,
        templateSessions: template.map((s) => ({ ...s })),
      };
    });
    setSetupMsg("");
  };

  const updateSessionField = (date, index, field, value) => {
    setSetup((prev) => {
      if (prev.sameForAllDays) {
        return {
          ...prev,
          templateSessions: (prev.templateSessions || []).map((s, i) =>
            i === index ? { ...s, [field]: value } : s
          ),
        };
      }
      const list = prev.sessionsByDate?.[date] || [];
      return {
        ...prev,
        sessionsByDate: {
          ...(prev.sessionsByDate || {}),
          [date]: list.map((s, i) =>
            i === index ? { ...s, [field]: value } : s
          ),
        },
      };
    });
    setSetupMsg("");
  };

  const addSessionRow = (date) => {
    setSetup((prev) => {
      const row = { id: makeId("ss"), name: "", from: "", to: "" };
      if (prev.sameForAllDays) {
        return {
          ...prev,
          templateSessions: [...(prev.templateSessions || []), row],
        };
      }
      const previewDates = getDates(prev.startDate, prev.numDays);
      const targetDate = date || previewDates[0] || "";
      const list = prev.sessionsByDate?.[targetDate] || [];
      return {
        ...prev,
        sessionsByDate: {
          ...(prev.sessionsByDate || {}),
          [targetDate]: [...list, row],
        },
      };
    });
    setSetupMsg("");
  };

  const removeSessionRow = (date, index) => {
    setSetup((prev) => {
      if (prev.sameForAllDays) {
        return {
          ...prev,
          templateSessions: (prev.templateSessions || []).filter(
            (_, i) => i !== index
          ),
        };
      }
      const list = prev.sessionsByDate?.[date] || [];
      return {
        ...prev,
        sessionsByDate: {
          ...(prev.sessionsByDate || {}),
          [date]: list.filter((_, i) => i !== index),
        },
      };
    });
    setSetupMsg("");
  };

  const copyFirstDaySessionsToAll = () => {
    setSetup((prev) => {
      const previewDates = getDates(prev.startDate, prev.numDays);
      const sourceList =
        previewDates
          .map((date) => prev.sessionsByDate?.[date])
          .find((list) => list && list.length) ||
        prev.templateSessions ||
        [];
      const byDate = {};
      previewDates.forEach((date) => {
        byDate[date] = sourceList.map((s) => ({ ...s }));
      });
      return { ...prev, sessionsByDate: byDate };
    });
    setSetupMsg("");
  };

  // ---------- Excel / CSV schedule import ----------
  const importScheduleExcel = async () => {
    if (!scheduleFile) {
      setScheduleError(
        "Choose an Excel (.xlsx/.xls) or CSV schedule file first."
      );
      return;
    }
    const data = new FormData();
    data.append("file", scheduleFile);
    if (isValidIsoDate(setup.startDate)) {
      data.append("startDate", setup.startDate);
    }
    setScheduleLoading(true);
    setScheduleError("");
    setScheduleMsg("");
    setSetupError("");
    try {
      setScheduleMsg("Parsing schedule…");
      const res = await axios.post(`${API_URL}/parse-schedule`, data, {
        timeout: 120000,
      });
      const body = res.data || {};
      if (body.status !== "success") {
        setScheduleError(
          body.error || "Could not read a schedule from this file."
        );
        setScheduleMsg("");
        return;
      }

      const parsedSchedule = {};
      Object.keys(body.schedule || {}).forEach((date) => {
        if (!isValidIsoDate(date)) return;
        const list = normalizeSessionList(body.schedule[date]);
        if (list.length) parsedSchedule[date] = list;
      });
      const parsedDates = Object.keys(parsedSchedule).sort();
      const parsedTemplate = normalizeSessionList(body.templateSessions || []);
      const parsedRoster = Array.isArray(body.roster)
        ? body.roster
            .map((name) => String(name || "").trim())
            .filter(Boolean)
        : [];
      const warnings = Array.isArray(body.warnings) ? body.warnings : [];
      const sourceLabel = body.source === "ai" ? "AI" : "the smart parser";

      const notes = [];
      const shouldReplaceRoster =
        parsedRoster.length > 0 &&
        (setup.roster.length === 0 ||
          window.confirm(
            `Replace the current roster with ${parsedRoster.length} name(s) parsed from this sheet?`
          ));

      if (parsedDates.length > 0) {
        const start = parsedDates[0];
        const end = parsedDates[parsedDates.length - 1];
        const fullSpan = daysBetweenInclusive(start, end);
        const numDays = Math.min(Math.max(fullSpan, 1), MAX_DAYS);
        const rangeDates = getDates(start, numDays);
        const mappedSchedule = {};
        rangeDates.forEach((date) => {
          if (parsedSchedule[date]) mappedSchedule[date] = parsedSchedule[date];
        });
        const firstList = mappedSchedule[rangeDates[0]] || [];
        const allSame =
          firstList.length > 0 &&
          rangeDates.every((date) => {
            const list = mappedSchedule[date] || [];
            return (
              list.length === firstList.length &&
              list.every(
                (sess, idx) =>
                  sess.name === firstList[idx].name &&
                  sess.from === firstList[idx].from &&
                  sess.to === firstList[idx].to
              )
            );
          });
        const sharedTemplate = firstList.map((s) => ({ ...s }));
        const sessionsByDate = {};
        if (!allSame) {
          Object.keys(mappedSchedule).forEach((date) => {
            sessionsByDate[date] = mappedSchedule[date].map((s) => ({
              ...s,
            }));
          });
        }
        setSetup((prev) => ({
          ...prev,
          title: prev.title.trim()
            ? prev.title
            : String(body.title || "").trim().slice(0, 100) || prev.title,
          startDate: start,
          numDays,
          sameForAllDays: allSame,
          templateSessions: sharedTemplate,
          sessionsByDate,
          roster: shouldReplaceRoster
            ? parsedRoster.map((name) => ({ id: makeId(), name }))
            : prev.roster,
        }));
        const sessionTotal = Object.values(mappedSchedule).reduce(
          (sum, list) => sum + list.length,
          0
        );
        notes.push(
          `Parsed ${sessionTotal} session(s) across ${rangeDates.length} day(s) with ${sourceLabel}. Review the sessions and roster below, then save.`
        );
        if (fullSpan > MAX_DAYS) {
          notes.push(
            `The sheet spans ${fullSpan} days; only the first ${MAX_DAYS} days fit in one session.`
          );
        }
      } else if (parsedTemplate.length > 0) {
        setSetup((prev) => ({
          ...prev,
          title: prev.title.trim()
            ? prev.title
            : String(body.title || "").trim().slice(0, 100) || prev.title,
          sameForAllDays: true,
          templateSessions: parsedTemplate.map((s) => ({ ...s })),
          sessionsByDate: {},
          roster: shouldReplaceRoster
            ? parsedRoster.map((name) => ({ id: makeId(), name }))
            : prev.roster,
        }));
        notes.push(
          `Parsed ${parsedTemplate.length} session(s) with ${sourceLabel}; they will be used for every day in the date range.`
        );
      } else if (shouldReplaceRoster) {
        setSetup((prev) => ({
          ...prev,
          roster: parsedRoster.map((name) => ({ id: makeId(), name })),
        }));
      }

      if (shouldReplaceRoster) {
        notes.push(`Loaded ${parsedRoster.length} student name(s) into the roster.`);
      }
      if (!parsedDates.length && !parsedTemplate.length && !parsedRoster.length) {
        setScheduleError(
          "The file did not contain any usable schedule or roster rows."
        );
        setScheduleMsg("");
        return;
      }
      warnings.forEach((warning) => notes.push(warning));
      setScheduleMsg(notes.join(" "));
    } catch (err) {
      if (err.response?.status === 413) {
        setScheduleError("File is too large. Please upload a file under 16 MB.");
      } else {
        setScheduleError(
          err.response?.data?.error ||
            err.message ||
            "Could not reach the backend. Make sure it is running on " +
              (API_URL || window.location.origin) +
              "."
        );
      }
      setScheduleMsg("");
    } finally {
      setScheduleLoading(false);
    }
  };

  const extractRoster = async () => {
    if (!rosterFile) {
      setSetupError("Choose a roster sheet image first.");
      return;
    }
    if (
      setup.roster.length > 0 &&
      !window.confirm(
        "Replace the current roster with names extracted from this sheet?"
      )
    ) {
      return;
    }
    try {
      setRosterLoading(true);
      setSetupError("");
      setSetupMsg("");
      const pageFiles = isPdfFile(rosterFile)
        ? await pdfToPageFiles(rosterFile, setSetupMsg)
        : [rosterFile];
      const allNames = [];
      const seen = new Set();
      for (let idx = 0; idx < pageFiles.length; idx += 1) {
        const pageFile = pageFiles[idx];
        const prefix =
          pageFiles.length > 1 ? `Page ${idx + 1}/${pageFiles.length}: ` : "";
        const data = new FormData();
        data.append("file", pageFile);
        const lines = await recognizeSheet(pageFile, (msg) =>
          setSetupMsg(`${prefix}${msg}`)
        );
        data.append("lines", JSON.stringify(lines));
        setSetupMsg(`${prefix}Finding student names…`);
        // eslint-disable-next-line no-await-in-loop
        const res = await axios.post(`${API_URL}/roster`, data, {
          timeout: 180000,
        });
        if (res.data.status === "success") {
          (res.data.names || []).forEach((name) => {
            const key = normalizeName(name);
            if (key && !seen.has(key)) {
              seen.add(key);
              allNames.push(name);
            }
          });
        } else if (pageFiles.length === 1) {
          setSetupError(
            res.data.error || "Could not read names from the sheet."
          );
          return;
        }
      }
      if (allNames.length > 0) {
        setSetup((prev) => ({
          ...prev,
          roster: allNames.map((name) => ({ id: makeId(), name })),
        }));
        setSetupMsg(
          `Extracted ${allNames.length} name(s) from ${pageFiles.length} page(s). Review and edit the roster below, then save.`
        );
      } else {
        setSetupError("Could not read names from the sheet.");
      }
    } catch (err) {
      if (err.response?.status === 413) {
        setSetupError("Image is too large. Please upload a file under 16 MB.");
      } else {
        setSetupError(
          err.response?.data?.error ||
            err.message ||
            "Could not reach the backend. Make sure it is running on " +
              (API_URL || window.location.origin) +
              "."
        );
      }
    } finally {
      setRosterLoading(false);
    }
  };

  const handleSaveSetup = (e) => {
    e.preventDefault();
    setSetupError("");
    setSetupMsg("");

    const numDays = Number(setup.numDays);
    if (!isValidIsoDate(setup.startDate)) {
      setSetupError("Please choose a valid start date.");
      return;
    }
    if (!Number.isInteger(numDays) || numDays < 1 || numDays > MAX_DAYS) {
      setSetupError(`Number of days must be a whole number from 1 to ${MAX_DAYS}.`);
      return;
    }
    const roster = setup.roster
      .map((s) => ({ id: s.id, name: s.name.trim() }))
      .filter((s) => s.name);
    if (!roster.length) {
      setSetupError(
        "Add at least one student to the roster (extract from a sheet, paste names, or add manually)."
      );
      return;
    }

    const newDates = getDates(setup.startDate, numDays);
    let newSchedule;
    try {
      newSchedule = buildScheduleFromSetup(setup, newDates);
    } catch (err) {
      setSetupError(err.message || "Check the session times.");
      return;
    }

    const existingDays = session?.days || {};
    const keptDays = {};
    // Keep saved attendance that is still inside the range and still has a
    // matching session, refreshing the present map for the current roster.
    newDates.forEach((date) => {
      const existingForDate = existingDays[date];
      if (!existingForDate) return;
      const targetSessions = newSchedule[date]?.length
        ? newSchedule[date]
        : [{ id: FULL_DAY_ID }];
      let legacyRecord = null;
      if (!newSchedule[date]?.length && !existingForDate[FULL_DAY_ID]) {
        legacyRecord =
          Object.values(existingForDate).find(
            (record) => record && record.present
          ) || null;
      }
      const keptForDate = {};
      targetSessions.forEach((daySession, idx) => {
        let record = existingForDate[daySession.id];
        if (
          !record &&
          idx === 0 &&
          newSchedule[date]?.length &&
          existingForDate[FULL_DAY_ID]
        ) {
          record = existingForDate[FULL_DAY_ID];
        }
        if (!record && idx === 0 && legacyRecord) record = legacyRecord;
        if (!record) return;
        const present = {};
        roster.forEach((student) => {
          present[student.id] = Boolean(record.present?.[student.id]);
        });
        keptForDate[daySession.id] = {
          present,
          updatedAt: record.updatedAt || new Date().toISOString(),
        };
      });
      if (Object.keys(keptForDate).length) keptDays[date] = keptForDate;
    });

    const nextSession = {
      id: session?.id || makeSessionId(),
      title: setup.title.trim() || "Attendance",
      startDate: setup.startDate,
      numDays,
      side: setup.side,
      roster,
      schedule: newSchedule,
      days: keptDays,
      createdAt: session?.createdAt || new Date().toISOString(),
    };

    setSession(nextSession);
    const nextFirst = newDates[0] || "";
    const nextDefaultDate = newDates.includes(selectedDate)
      ? selectedDate
      : nextFirst;
    const nextSessions = getSessionsForSchedule(
      newSchedule,
      nextDefaultDate
    );
    const nextSessionId = nextSessions[0]?.id || FULL_DAY_ID;
    setSelectedDate(nextDefaultDate);
    setSelectedSessionId(nextSessionId);
    const savedForSlot = keptDays[nextDefaultDate]?.[nextSessionId];
    setDayDraft(makeDraft(nextDefaultDate, nextSessionId, savedForSlot));
    setSetup(toSetup(nextSession));
    setSetupMsg("Session saved.");
    setDayError("");
    setDayInfo("");
    setDayFile(null);
    setDayFileKey((k) => k + 1);
    setTab("mark");
  };

  const resetSetupForm = () => {
    setSetup(toSetup(session));
    setSetupError("");
    setSetupMsg("");
    setScheduleError("");
    setScheduleMsg("");
    setScheduleFile(null);
    setNewStudentName("");
    setPasteText("");
  };

  const startNewSession = () => {
    if (
      !window.confirm(
        "Start a new session? This clears the saved roster and all marked days on this device."
      )
    ) {
      return;
    }
    if (session?.id) {
      axios
        .delete(`${API_URL}/master-sessions/${session.id}`, { timeout: 15000 })
        .catch(() => {});
    }
    setSession(null);
    setSetup(toSetup(null));
    setSelectedDate("");
    setSelectedSessionId(FULL_DAY_ID);
    setDayDraft(null);
    setDayFile(null);
    setDayFileKey((k) => k + 1);
    setDayError("");
    setDayInfo("");
    setMasterView("all");
    setSetupError("");
    setSetupMsg("");
    setScheduleError("");
    setScheduleMsg("");
    setScheduleFile(null);
    setTab("setup");
  };

  const handleDateChange = (date) => {
    const nextSessions = getSessionsForSchedule(schedule, date);
    const nextSessionId = nextSessions[0]?.id || FULL_DAY_ID;
    setSelectedDate(date);
    setSelectedSessionId(nextSessionId);
    setDayError("");
    setDayInfo("");
    setDayFile(null);
    setDayFileKey((k) => k + 1);
    setDayDraft(
      makeDraft(date, nextSessionId, days[date]?.[nextSessionId])
    );
  };

  const handleSessionChange = (sessionId) => {
    setSelectedSessionId(sessionId);
    setDayError("");
    setDayInfo("");
    setDayFile(null);
    setDayFileKey((k) => k + 1);
    setDayDraft(makeDraft(activeDate, sessionId, days[activeDate]?.[sessionId]));
  };

  const handleDayUpload = async (e) => {
    e.preventDefault();
    if (!session || !activeDate) return;
    if (!dayFile) {
      setDayError("Choose the signature sheet image for this day.");
      return;
    }
    const uploadSessionId = activeSessionId;
    try {
      setDayLoading(true);
      setDayError("");
      setDayInfo("Detecting text lines…");
      const pageFiles = isPdfFile(dayFile)
        ? await pdfToPageFiles(dayFile, setDayInfo)
        : [dayFile];
      const detected = [];
      let overlay = "";
      for (let idx = 0; idx < pageFiles.length; idx += 1) {
        const pageFile = pageFiles[idx];
        const prefix =
          pageFiles.length > 1 ? `Page ${idx + 1}/${pageFiles.length}: ` : "";
        const data = new FormData();
        data.append("file", pageFile);
        data.append("side", session.side || "right");
        const lines = await recognizeSheet(pageFile, (msg) =>
          setDayInfo(`${prefix}${msg}`)
        );
        data.append("lines", JSON.stringify(lines));
        setDayInfo(`${prefix}Finding student names…`);
        // eslint-disable-next-line no-await-in-loop
        const res = await axios.post(`${API_URL}/upload`, data, {
          timeout: 180000,
        });
        if (res.data.status === "success") {
          detected.push(...(res.data.students || []));
          if (!overlay && res.data.overlay) {
            overlay = res.data.overlay;
          }
        } else if (pageFiles.length === 1) {
          setDayError(
            res.data.error || "Failed to process the signature sheet."
          );
          return;
        }
      }
      if (detected.length > 0) {
        const match = matchPresent(detected, session.roster);
        setDayDraft({
          date: activeDate,
          sessionId: uploadSessionId,
          present: match.present,
          overlay,
          addedStudents: match.added,
          matchedNames: match.matchedNames,
          matchedCount: match.matchedCount,
          detectedPresentCount: match.detectedPresentCount,
          dirty: true,
        });
        setDayInfo(
          `Scanned ${detected.length} row(s) across ${pageFiles.length} page(s), detected ${match.detectedPresentCount} signature(s). ` +
            (match.matchedNames.length
              ? `Already in list & present on this sheet: ${match.matchedNames.join(", ")}. `
              : `Matched ${match.matchedCount} to the roster. `) +
            (match.added.length
              ? `Added ${match.added.length} new name(s): ${match.added.map((s) => s.name).join(", ")}. `
              : "") +
            `Review the list and save.`
        );
      } else {
        setDayError("No student names detected on the uploaded sheet.");
      }
    } catch (err) {
      if (err.response?.status === 413) {
        setDayError("Image is too large. Please upload a file under 16 MB.");
      } else {
        setDayError(
          err.response?.data?.error ||
            err.message ||
            "Could not reach the backend. Make sure it is running on " +
              (API_URL || window.location.origin) +
              "."
        );
      }
    } finally {
      setDayLoading(false);
    }
  };

  const toggleDraftStudent = (id) => {
    setDayDraft((prev) =>
      prev
        ? {
            ...prev,
            present: { ...prev.present, [id]: !prev.present[id] },
            dirty: true,
          }
        : prev
    );
  };

  const saveDay = () => {
    if (!session || !dayDraft || !activeDate) return;
    const savedDate = dayDraft.date;
    const savedSessionId = dayDraft.sessionId;
    const added = dayDraft.addedStudents || [];
    const updatedAt = new Date().toISOString();
    setSession((prev) => {
      const nextRoster = [
        ...prev.roster,
        ...added.filter(
          (student) => !prev.roster.some((s) => s.id === student.id)
        ),
      ];
      const nextPresent = {};
      nextRoster.forEach((student) => {
        nextPresent[student.id] = Boolean(dayDraft.present[student.id]);
      });
      const currentDate = prev.days?.[savedDate] || {};
      return {
        ...prev,
        roster: nextRoster,
        days: {
          ...(prev.days || {}),
          [savedDate]: {
            ...currentDate,
            [savedSessionId]: { present: nextPresent, updatedAt },
          },
        },
      };
    });
    const present = {};
    [...session.roster, ...added].forEach((student) => {
      present[student.id] = Boolean(dayDraft.present[student.id]);
    });
    setDayDraft((prev) =>
      prev
        ? {
            ...prev,
            present,
            addedStudents: [],
            dirty: false,
          }
        : prev
    );
    const draftSession =
      getSessionsForSchedule(schedule, savedDate).find(
        (s) => s.id === savedSessionId
      ) || fullDaySession();
    const sessionSuffix =
      draftSession.id === FULL_DAY_ID
        ? ""
        : ` — ${sessionDisplayName(draftSession)}`;
    setDayInfo(
      `Saved attendance for ${formatDate(savedDate)}${sessionSuffix}.${
        added.length
          ? ` Added ${added.length} new student(s) to the roster.`
          : ""
      }`
    );
  };

  const deleteDay = () => {
    if (!session || !activeDate) return;
    const draftSession =
      activeDaySessions.find((s) => s.id === activeSessionId) ||
      fullDaySession();
    const sessionSuffix =
      activeSessionHasSelector
        ? ` — ${sessionDisplayName(draftSession)}`
        : "";
    if (
      !window.confirm(
        `Delete the saved attendance for ${formatDate(activeDate)}${sessionSuffix}?`
      )
    ) {
      return;
    }
    setSession((prev) => {
      const nextDays = { ...(prev.days || {}) };
      const dateRecords = { ...(nextDays[activeDate] || {}) };
      delete dateRecords[activeSessionId];
      if (Object.keys(dateRecords).length) {
        nextDays[activeDate] = dateRecords;
      } else {
        delete nextDays[activeDate];
      }
      return { ...prev, days: nextDays };
    });
    setDayDraft(null);
    setDayInfo("");
    setDayError("");
  };

  const rosterStats = session
    ? session.roster.map((student) => {
        let present = 0;
        allSlots.forEach((slot) => {
          if (slot.record?.present?.[student.id]) present += 1;
        });
        const percent = markedCount
          ? Math.round((present / markedCount) * 10000) / 100
          : 0;
        return { student, present, percent };
      })
    : [];
  const overallPercent =
    session && markedCount && session.roster.length
      ? Math.round(
          (rosterStats.reduce((sum, row) => sum + row.present, 0) /
            (session.roster.length * markedCount)) *
            10000
        ) / 100
      : 0;
  const viewSlot =
    masterView !== "all"
      ? allSlots.find((slot) => slot.key === masterView) || null
      : null;
  const effectiveView = masterView !== "all" && viewSlot ? masterView : "all";
  const viewRecord = viewSlot?.record || null;
  const dayPresentCount = viewRecord
    ? session.roster.filter((s) => viewRecord.present?.[s.id]).length
    : 0;

  const handleExport = () => {
    if (!session) return;
    if (effectiveView === "all") {
      if (!dates.length || !markedCount) return;
      const header = [
        "#",
        "Student Name",
        ...allSlots.map(slotCsvLabel),
        "Present",
        explicitSchedule ? "Sessions Marked" : "Days Marked",
        "Attendance %",
      ];
      const rows = rosterStats.map((row, idx) => [
        idx + 1,
        row.student.name,
        ...allSlots.map((slot) => {
          if (!slot.record) return "-";
          return slot.record.present?.[row.student.id] ? "P" : "A";
        }),
        row.present,
        markedCount,
        row.percent.toFixed(2),
      ]);
      downloadCsv(
        `master_${slugify(session.title)}_${dates[0]}_to_${
          dates[dates.length - 1]
        }.csv`,
        [header, ...rows]
      );
    } else if (viewRecord && viewSlot) {
      const rows = session.roster.map((student, idx) => [
        idx + 1,
        student.name,
        viewRecord.present?.[student.id] ? "Present" : "Absent",
      ]);
      const sessionPart =
        viewSlot.session.id === FULL_DAY_ID
          ? ""
          : `_${slugify(viewSlot.session.name || "session")}`;
      downloadCsv(
        `attendance_${slugify(session.title)}_${viewSlot.date}${sessionPart}.csv`,
        [["#", "Student Name", "Status"], ...rows]
      );
    }
  };

  const renderSessionRows = (list, dateKey) => (
    <div className="master-session-rows">
      {list.length === 0 && (
        <p className="hint-text">
          No sessions added — this day is marked once from one whole-day
          signature sheet.
        </p>
      )}
      {list.map((daySession, idx) => (
        <div className="master-session-row" key={daySession.id}>
          <label>
            Session name
            <input
              type="text"
              placeholder="e.g. Morning session"
              aria-label={`${dateKey} session ${idx + 1} name`}
              value={daySession.name}
              onChange={(e) =>
                updateSessionField(dateKey, idx, "name", e.target.value)
              }
            />
          </label>
          <label>
            From
            <input
              type="time"
              aria-label={`${dateKey} session ${idx + 1} from`}
              value={daySession.from || ""}
              onChange={(e) =>
                updateSessionField(dateKey, idx, "from", e.target.value)
              }
            />
          </label>
          <label>
            To
            <input
              type="time"
              aria-label={`${dateKey} session ${idx + 1} to`}
              value={daySession.to || ""}
              onChange={(e) =>
                updateSessionField(dateKey, idx, "to", e.target.value)
              }
            />
          </label>
          <button
            type="button"
            className="remove-btn"
            onClick={() => removeSessionRow(dateKey, idx)}
            aria-label={`Remove ${dateKey} session ${idx + 1}`}
          >
            Remove
          </button>
        </div>
      ))}
    </div>
  );

  const renderScheduleEditor = () => {
    const previewDates = setupPreviewDates;
    if (!previewDates.length) return null;
    const same = setup.sameForAllDays;
    const templateKey = previewDates.length > 1 ? "all" : previewDates[0];
    return (
      <div className="master-schedule">
        <h3>Sessions per day (optional)</h3>
        <p className="hint-text">
          Leave empty to mark one whole-day attendance sheet per day. When a
          day is split into sessions, add a name and both From/To times for
          each session — for example Morning 09:00–11:00 and Afternoon
          13:00–15:00. Each session gets its own signature sheet.
        </p>
        {previewDates.length > 1 && (
          <label className="master-checkbox">
            <input
              type="checkbox"
              checked={same}
              onChange={(e) => toggleSameForAllDays(e.target.checked)}
            />
            Use the same sessions for every day
          </label>
        )}
        {same ? (
          <div className="master-session-block">
            <h4>
              {previewDates.length > 1
                ? `Sessions for every day (${previewDates.length} days)`
                : `Sessions for ${formatDate(previewDates[0])}`}
            </h4>
            {renderSessionRows(setup.templateSessions || [], templateKey)}
            <div className="master-session-actions">
              <button type="button" onClick={() => addSessionRow(previewDates[0])}>
                Add Session
              </button>
            </div>
          </div>
        ) : (
          <div className="master-session-block">
            <div className="master-session-actions">
              <button type="button" onClick={copyFirstDaySessionsToAll}>
                Copy first day&apos;s sessions to all days
              </button>
            </div>
            <div className="master-session-days">
              {previewDates.map((date) => (
                <div className="master-session-day" key={date}>
                  <h4>{formatDate(date)}</h4>
                  {renderSessionRows(
                    setup.sessionsByDate?.[date] || [],
                    date
                  )}
                  <div className="master-session-actions">
                    <button type="button" onClick={() => addSessionRow(date)}>
                      Add Session
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  };

  const renderSetup = () => (
    <form className="master-card master-setup" onSubmit={handleSaveSetup}>
      {session && (
        <p className="hint-text">
          Editing an existing session. Marked days and sessions stay saved as
          long as their dates and sessions remain in the schedule.
        </p>
      )}
      <div className="master-grid">
        <label>
          Session / event name
          <input
            type="text"
            name="title"
            placeholder="e.g. 5-Day Seminar"
            value={setup.title}
            onChange={setupChange}
          />
        </label>
        <label>
          Start date
          <input
            type="date"
            name="startDate"
            value={setup.startDate}
            onChange={setupChange}
            required
          />
        </label>
        <label>
          Number of days
          <input
            type="number"
            name="numDays"
            min={1}
            max={MAX_DAYS}
            value={setup.numDays}
            onChange={setupChange}
            required
          />
        </label>
        <label>
          Signature column
          <select name="side" value={setup.side} onChange={setupChange}>
            <option value="right">Right of the name</option>
            <option value="left">Left of the name</option>
            <option value="both">Both sides</option>
          </select>
        </label>
      </div>

      {setupPreviewDates.length > 0 && (
        <p className="master-range-note">
          Session dates: <strong>{formatDate(setupPreviewDates[0])}</strong> to{" "}
          <strong>
            {formatDate(setupPreviewDates[setupPreviewDates.length - 1])}
          </strong>{" "}
          ({setupPreviewDates.length} day
          {setupPreviewDates.length === 1 ? "" : "s"})
        </p>
      )}

      <div className="master-excel-box">
        <h3>Import schedule from Excel / CSV (AI-assisted)</h3>
        <p className="hint-text">
          Upload a timetable workbook with dates, session names and From/To
          times (or a session template). A roster sheet in the same workbook is
          also picked up. The parser understands Date / Session / From / To
          tables, timed session matrices and day-by-day sections, using the
          configured AI model when available and the built-in parser otherwise.
        </p>
        <div className="master-inline">
          <input
            type="file"
            accept=".xlsx,.xls,.xlsm,.csv,.tsv"
            aria-label="Schedule Excel or CSV file"
            onChange={(e) => {
              setScheduleFile(e.target.files[0] || null);
              setScheduleError("");
              setScheduleMsg("");
            }}
          />
          <button
            type="button"
            onClick={importScheduleExcel}
            disabled={scheduleLoading}
          >
            {scheduleLoading ? "Parsing schedule..." : "Parse Schedule with AI"}
          </button>
        </div>
        {scheduleError && <div className="master-error">{scheduleError}</div>}
        {scheduleMsg && <div className="master-success">{scheduleMsg}</div>}
      </div>

      {renderScheduleEditor()}

      <div className="master-roster-upload">
        <h3>Step 1 — Upload the roster sheet (names)</h3>
        <p className="hint-text">
          Upload a clear photo or scan of the sheet that lists the students&apos;
          names. Names are read automatically and can be edited below. If you
          uploaded an Excel schedule with a roster sheet, the names are already
          filled in.
        </p>
        <div className="master-inline">
          <input
            type="file"
            accept="image/*,.pdf,application/pdf"
            onChange={(e) => setRosterFile(e.target.files[0] || null)}
          />
          <button
            type="button"
            onClick={extractRoster}
            disabled={rosterLoading}
          >
            {rosterLoading ? "Reading names..." : "Extract Names from Sheet"}
          </button>
        </div>
      </div>

      {setupError && <div className="master-error">{setupError}</div>}
      {setupMsg && <div className="master-success">{setupMsg}</div>}

      <div className="master-roster-editor">
        <h3>
          Step 2 — Roster ({setup.roster.length} student
          {setup.roster.length === 1 ? "" : "s"})
        </h3>
        {setup.roster.length === 0 ? (
          <p className="hint-text">
            No students yet. Extract names from the roster sheet, parse an Excel
            roster, paste a list below, or add students one by one.
          </p>
        ) : (
          <div className="roster-list">
            {setup.roster.map((student, idx) => (
              <div className="roster-row" key={student.id}>
                <span className="roster-index">{idx + 1}</span>
                <input
                  type="text"
                  value={student.name}
                  onChange={(e) => updateRosterName(student.id, e.target.value)}
                  aria-label={`Student ${idx + 1} name`}
                />
                <button
                  type="button"
                  className="remove-btn"
                  onClick={() => removeRosterStudent(student.id)}
                  aria-label={`Remove ${student.name || `student ${idx + 1}`}`}
                >
                  Remove
                </button>
              </div>
            ))}
          </div>
        )}

        <div className="master-inline">
          <input
            type="text"
            placeholder="Add a student name"
            value={newStudentName}
            onChange={(e) => setNewStudentName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                addRosterStudent();
              }
            }}
          />
          <button type="button" onClick={addRosterStudent}>
            Add Student
          </button>
        </div>

        <div className="master-paste">
          <textarea
            rows={3}
            placeholder="Or paste names here, one per line"
            value={pasteText}
            onChange={(e) => setPasteText(e.target.value)}
          />
          <button type="button" onClick={addPastedNames}>
            Add Pasted Names
          </button>
        </div>
      </div>

      <div className="master-actions">
        <button type="submit">
          {session ? "Save Setup & Continue" : "Create Session & Continue"}
        </button>
        {session && (
          <>
            <button type="button" onClick={resetSetupForm}>
              Reset Changes
            </button>
            <button type="button" className="remove-btn" onClick={startNewSession}>
              Start New Session
            </button>
          </>
        )}
      </div>
    </form>
  );

  const renderMarkDay = () => {
    const draftRoster = dayDraft
      ? [
          ...session.roster,
          ...(dayDraft.addedStudents || []).filter(
            (student) => !session.roster.some((s) => s.id === student.id)
          ),
        ]
      : session.roster;
    const draftSession =
      dayDraft
        ? getSessionsForSchedule(schedule, dayDraft.date).find(
            (s) => s.id === dayDraft.sessionId
          ) || fullDaySession()
        : fullDaySession();
    const savedDraftRecord = dayDraft
      ? days[dayDraft.date]?.[dayDraft.sessionId]
      : null;
    const summaryLabel = explicitSchedule ? "Sessions marked" : "Days marked";
    return (
      <div>
        <div className="summary-bar master-summary">
          <span>
            <strong>{session.title}</strong>
          </span>
          <span>
            <strong>Range:</strong> {shortDate(dates[0])} –{" "}
            {shortDate(dates[dates.length - 1])}
          </span>
          <span>
            <strong>{summaryLabel}:</strong> {markedCount} / {allSlots.length}
          </span>
          <span>
            <strong>Students:</strong> {session.roster.length}
          </span>
          {syncLabel && <span className="master-sync">{syncLabel}</span>}
        </div>

        <form className="master-card master-day-form" onSubmit={handleDayUpload}>
          <h3>Mark attendance for a day</h3>
          <p className="hint-text">
            Pick the day and session, then upload that session&apos;s signature
            sheet. RegisAi matches detected names to your roster: students on
            the roster who are not on that sheet default to absent, and extra
            present names found on the sheet are added to the roster and marked
            present.
          </p>
          <label className="master-field">
            Day
            <select
              value={activeDate}
              onChange={(e) => handleDateChange(e.target.value)}
            >
              {dates.map((date) => {
                const daySessions = getSessionsForSchedule(schedule, date);
                const savedSessions = daySessions.filter(
                  (s) => days[date]?.[s.id]
                ).length;
                const hasExplicit = Boolean(schedule?.[date]?.length);
                let status = "not marked";
                if (hasExplicit) {
                  status = savedSessions
                    ? `${savedSessions}/${daySessions.length} session${
                        daySessions.length === 1 ? "" : "s"
                      } saved`
                    : "not marked";
                } else if (days[date]?.[FULL_DAY_ID]) {
                  status = "saved";
                }
                return (
                  <option key={date} value={date}>
                    {formatDate(date)} — {status}
                  </option>
                );
              })}
            </select>
          </label>

          {activeSessionHasSelector && (
            <label className="master-field">
              Session
              <select
                value={activeSessionId}
                onChange={(e) => handleSessionChange(e.target.value)}
              >
                {activeDaySessions.map((daySession) => (
                  <option key={daySession.id} value={daySession.id}>
                    {sessionDisplayName(daySession)}
                    {days[activeDate]?.[daySession.id]
                      ? " — saved"
                      : " — not marked"}
                  </option>
                ))}
              </select>
            </label>
          )}

          <label className="master-field">
            Signature sheet for {formatDate(activeDate)}
            {activeSessionHasSelector
              ? ` — ${sessionDisplayName(activeSession)}`
              : ""}
            <input
              key={dayFileKey}
              type="file"
              accept="image/*,.pdf,application/pdf"
              onChange={(e) => setDayFile(e.target.files[0] || null)}
            />
          </label>

          <button type="submit" disabled={dayLoading}>
            {dayLoading
              ? "Scanning sheet..."
              : `Upload & Match for ${shortDate(activeDate)}`}
          </button>
        </form>

        {dayError && <div className="master-error">{dayError}</div>}
        {dayLoading && (
          <div className="processing-caption">
            Please wait while we scan this day&apos;s signature sheet.
          </div>
        )}
        {dayInfo && <div className="master-success">{dayInfo}</div>}

        {dayDraft && (
          <div className="master-card">
            <div className="result-header">
              <h3>
                Attendance for {formatDate(dayDraft.date)}
                {draftSession.id !== FULL_DAY_ID
                  ? ` — ${sessionDisplayName(draftSession)}`
                  : ""}
              </h3>
              <span
                className={
                  savedDraftRecord && !dayDraft.dirty
                    ? "master-pill present"
                    : "master-badge-draft"
                }
              >
                {savedDraftRecord && !dayDraft.dirty
                  ? "Saved ✓"
                  : savedDraftRecord
                  ? "Unsaved changes"
                  : "Review & save"}
              </span>
            </div>

            {dayDraft.detectedPresentCount !== null && (
              <p className="hint-text">
                Detected {dayDraft.detectedPresentCount} signature(s); matched{" "}
                {dayDraft.matchedCount} to the roster
                {(dayDraft.addedStudents || []).length > 0
                  ? `; added ${dayDraft.addedStudents.length} new student(s)`
                  : ""}
                . Students not on this sheet default to absent.
              </p>
            )}

            {(dayDraft.addedStudents || []).length > 0 && (
              <div className="master-note">
                New name(s) found present on this sheet will be added to the
                roster and marked present:{" "}
                <strong>
                  {dayDraft.addedStudents.map((s) => s.name).join(", ")}
                </strong>
                .
              </div>
            )}

            <p className="hint-text">
              Click a status to correct it. Present:{" "}
              {draftRoster.filter((s) => dayDraft.present[s.id]).length} /{" "}
              {draftRoster.length}
            </p>

            <div className="master-table-wrap">
              <table className="master-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Student Name</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {draftRoster.map((student, idx) => {
                    const isPresent = Boolean(dayDraft.present[student.id]);
                    const isNew = !session.roster.some(
                      (s) => s.id === student.id
                    );
                    return (
                      <tr key={student.id}>
                        <td>{idx + 1}</td>
                        <td>
                          {student.name}
                          {isNew ? " (new)" : ""}
                        </td>
                        <td>
                          <button
                            type="button"
                            className={`status-toggle ${
                              isPresent ? "ok-status" : "debarred-status"
                            }`}
                            onClick={() => toggleDraftStudent(student.id)}
                          >
                            {isPresent ? "Present ✓" : "Absent ✗"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="master-actions">
              <button type="button" onClick={saveDay}>
                Save Day Attendance
              </button>
              {savedDraftRecord && (
                <button type="button" className="remove-btn" onClick={deleteDay}>
                  Delete Saved Attendance
                </button>
              )}
            </div>

            {dayDraft.overlay && (
              <div className="master-preview">
                <h4>Scan Preview</h4>
                <img
                  src={dayDraft.overlay}
                  alt={`Scan preview for ${formatDate(dayDraft.date)}`}
                />
                <p className="hint-text">
                  <span style={{ color: "green" }}>Green</span> = signature
                  found &nbsp;•&nbsp;
                  <span style={{ color: "red" }}>Red</span> = nothing beside the
                  name
                </p>
              </div>
            )}
          </div>
        )}

        {!dayDraft && (
          <p className="hint-text master-empty-hint">
            No attendance recorded for {shortDate(activeDate)}
            {activeSessionHasSelector
              ? ` — ${sessionDisplayName(activeSession)}`
              : ""}{" "}
            yet. Upload that day&apos;s signature sheet above.
          </p>
        )}
      </div>
    );
  };

  const renderMaster = () => {
    const summaryLabel = explicitSchedule ? "Sessions marked" : "Days marked";
    return (
      <div>
        <div className="summary-bar master-summary">
          <span>
            <strong>{session.title}</strong>
          </span>
          <span>
            <strong>Range:</strong> {shortDate(dates[0])} –{" "}
            {shortDate(dates[dates.length - 1])}
          </span>
          <span>
            <strong>{summaryLabel}:</strong> {markedCount} / {allSlots.length}
          </span>
          <span>
            <strong>Students:</strong> {session.roster.length}
          </span>
          <span>
            <strong>Overall:</strong>{" "}
            {markedCount ? `${overallPercent.toFixed(2)}%` : "—"}
          </span>
          {syncLabel && <span className="master-sync">{syncLabel}</span>}
        </div>

        <div className="master-card">
          <div className="master-toolbar">
            <label className="master-field">
              View
              <select
                value={effectiveView}
                onChange={(e) => setMasterView(e.target.value)}
              >
                <option value="all">All days (consolidated)</option>
                {allSlots.map((slot) => (
                  <option key={slot.key} value={slot.key}>
                    {formatDate(slot.date)}
                    {slot.session.id !== FULL_DAY_ID
                      ? ` — ${sessionDisplayName(slot.session)}`
                      : ""}
                    {slot.record ? " — marked" : " — not marked"}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              onClick={handleExport}
              disabled={
                effectiveView === "all" ? !markedCount : !viewRecord
              }
            >
              Export{" "}
              {effectiveView === "all"
                ? "Consolidated"
                : explicitSchedule
                ? "Session"
                : "Day"}{" "}
              CSV
            </button>
          </div>

          {effectiveView === "all" ? (
            <>
              {!markedCount && (
                <div className="master-warning">
                  {explicitSchedule ? (
                    <>
                      No sessions have been marked yet. Go to{" "}
                      <strong>2. Mark a Day</strong> to upload the first
                      signature sheet.
                    </>
                  ) : (
                    <>
                      No days have been marked yet. Go to{" "}
                      <strong>2. Mark a Day</strong> to upload the first
                      signature sheet.
                    </>
                  )}
                </div>
              )}
              <p className="hint-text">
                Consolidated master sheet for {formatDate(dates[0])} to{" "}
                {formatDate(dates[dates.length - 1])}.{" "}
                {explicitSchedule
                  ? "Each column is a day + session. "
                  : "Each column is one day. "}
                <strong>P</strong> = present, <strong>A</strong> = absent,{" "}
                <strong>—</strong> = not marked yet. Percentages use marked
                {explicitSchedule ? " sessions" : " days"} only.
              </p>
              <div className="master-table-wrap">
                <table className="master-table">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Student Name</th>
                      {allSlots.map((slot) => {
                        const subLabel = sessionColumnLabel(slot);
                        return (
                          <th
                            key={slot.key}
                            title={`${formatDate(slot.date)}${
                              subLabel ? ` — ${subLabel}` : ""
                            }`}
                          >
                            <div>{shortDate(slot.date)}</div>
                            {subLabel && (
                              <div className="master-session-head">
                                {subLabel}
                              </div>
                            )}
                          </th>
                        );
                      })}
                      <th>Present</th>
                      <th>Attendance %</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rosterStats.map((row, idx) => (
                      <tr key={row.student.id}>
                        <td>{idx + 1}</td>
                        <td>{row.student.name}</td>
                        {allSlots.map((slot) => {
                          if (!slot.record) {
                            return (
                              <td key={slot.key} className="master-unmarked">
                                —
                              </td>
                            );
                          }
                          const present = Boolean(
                            slot.record.present?.[row.student.id]
                          );
                          return (
                            <td
                              key={slot.key}
                              className={
                                present ? "master-present" : "master-absent"
                              }
                            >
                              {present ? "P" : "A"}
                            </td>
                          );
                        })}
                        <td>
                          {row.present} / {markedCount}
                        </td>
                        <td>
                          {markedCount
                            ? `${row.percent.toFixed(2)}%`
                            : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : !viewRecord ? (
            <div className="master-warning">
              No attendance saved for {formatDate(viewSlot.date)}
              {viewSlot.session.id !== FULL_DAY_ID
                ? ` — ${sessionDisplayName(viewSlot.session)}`
                : ""}{" "}
              yet. Mark this {explicitSchedule ? "session" : "day"} first from{" "}
              <strong>2. Mark a Day</strong>.
            </div>
          ) : (
            <>
              <p className="hint-text">
                Attendance for <strong>{formatDate(viewSlot.date)}</strong>
                {viewSlot.session.id !== FULL_DAY_ID ? (
                  <>
                    {" "}
                    — <strong>{sessionDisplayName(viewSlot.session)}</strong>
                  </>
                ) : null}{" "}
                • Present: {dayPresentCount} / {session.roster.length} • Absent:{" "}
                {session.roster.length - dayPresentCount}
              </p>
              <div className="master-table-wrap">
                <table className="master-table">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Student Name</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {session.roster.map((student, idx) => {
                      const present = Boolean(
                        viewRecord.present?.[student.id]
                      );
                      return (
                        <tr key={student.id}>
                          <td>{idx + 1}</td>
                          <td>{student.name}</td>
                          <td>
                            <span
                              className={`master-pill ${
                                present ? "present" : "absent"
                              }`}
                            >
                              {present ? "Present" : "Absent"}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="mark-container master-container">
      <a className="master-back-link" href="/workplace">
        ← Dashboard
      </a>
      <h2>Master Attendance Sheet</h2>
      <p className="page-subtitle">
        Upload the roster once, set the dates and optional sessions per day
        (manually or from an Excel schedule), mark each session from its
        signature sheet, and get a consolidated master sheet for the full range
        or any single day / session.
      </p>

      <div className="master-tabs">
        <button
          type="button"
          className={tab === "setup" ? "active" : ""}
          onClick={() => setTab("setup")}
        >
          1. Setup &amp; Roster
        </button>
        <button
          type="button"
          className={tab === "mark" ? "active" : ""}
          disabled={!session}
          onClick={() => setTab("mark")}
        >
          2. Mark a Day
        </button>
        <button
          type="button"
          className={tab === "master" ? "active" : ""}
          disabled={!session}
          onClick={() => setTab("master")}
        >
          3. Master Sheet
        </button>
      </div>

      {tab === "setup" && renderSetup()}
      {tab === "mark" && session && renderMarkDay()}
      {tab === "master" && session && renderMaster()}
    </div>
  );
}

export default MasterSheetPage;
