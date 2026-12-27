import React, { useEffect, useState } from "react";
import axios from "axios";
import "../App.css";
import API_URL from "../api";
import { recognizeSheet } from "../ocr";

const STORAGE_KEY = "regisai.masterSession.v1";
const MATCH_THRESHOLD = 0.72;
const MAX_DAYS = 60;

let idCounter = 0;
function makeId() {
  idCounter += 1;
  return `s_${Date.now().toString(36)}_${idCounter}_${Math.random()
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
      days: saved.days && typeof saved.days === "object" ? saved.days : {},
      createdAt: saved.createdAt || new Date().toISOString(),
    };
  } catch (err) {
    return null;
  }
}

function toSetup(session) {
  if (!session) {
    return {
      title: "",
      startDate: todayIso(),
      numDays: 1,
      side: "right",
      roster: [],
    };
  }
  return {
    title: session.title,
    startDate: session.startDate,
    numDays: session.numDays,
    side: session.side || "right",
    roster: session.roster.map((s) => ({ ...s })),
  };
}

function normalizeName(value) {
  return String(value || "")
    .toLowerCase()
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
  const full =
    1 - levenshtein(na, nb) / Math.max(na.length, nb.length);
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
  return Math.max(full, tokenScore);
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
  pairs.forEach((pair) => {
    if (usedDetected.has(pair.detectedIndex) || usedRoster.has(pair.id)) {
      return;
    }
    usedDetected.add(pair.detectedIndex);
    usedRoster.add(pair.id);
    present[pair.id] = true;
  });

  // Present signatures that do not match anyone on the roster belong to a
  // student who joined/was added by hand on the physical sheet. Add them to
  // the roster (once) and mark them present. Roster members who did not
  // appear on this day's sheet stay false above → default absent.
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
  const [tab, setTab] = useState(() => (loadSession() ? "mark" : "setup"));

  const initialDates = session
    ? getDates(session.startDate, session.numDays)
    : [];
  const firstDate = initialDates[0] || "";

  const [selectedDate, setSelectedDate] = useState(firstDate);
  const [dayDraft, setDayDraft] = useState(() => {
    const saved = session?.days?.[firstDate];
    if (!saved) return null;
    return {
      date: firstDate,
      present: { ...saved.present },
      overlay: "",
      addedStudents: [],
      matchedCount: null,
      detectedPresentCount: null,
      dirty: false,
    };
  });

  // Setup tab state
  const [setup, setSetup] = useState(() => toSetup(session));
  const [rosterFile, setRosterFile] = useState(null);
  const [rosterLoading, setRosterLoading] = useState(false);
  const [setupError, setSetupError] = useState("");
  const [setupMsg, setSetupMsg] = useState("");
  const [newStudentName, setNewStudentName] = useState("");
  const [pasteText, setPasteText] = useState("");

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
  const markedCount = dates.filter((d) => Boolean(days[d])).length;
  const activeDate = dates.includes(selectedDate) ? selectedDate : dates[0] || "";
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
    const data = new FormData();
    data.append("file", rosterFile);
    try {
      setRosterLoading(true);
      setSetupError("");
      setSetupMsg("");
      const lines = await recognizeSheet(rosterFile, setSetupMsg);
      data.append("lines", JSON.stringify(lines));
      setSetupMsg("Finding student names…");
      const res = await axios.post(`${API_URL}/roster`, data, {
        timeout: 180000,
      });
      if (res.data.status === "success") {
        const names = res.data.names || [];
        setSetup((prev) => ({
          ...prev,
          roster: names.map((name) => ({ id: makeId(), name })),
        }));
        setSetupMsg(
          `Extracted ${names.length} name(s). Review and edit the roster below, then save.`
        );
      } else {
        setSetupError(res.data.error || "Could not read names from the sheet.");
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
    if (
      !Number.isInteger(numDays) ||
      numDays < 1 ||
      numDays > MAX_DAYS
    ) {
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
    const existingDays = session?.days || {};
    const keptDays = {};
    // Keep saved days that are still inside the range, and refresh their
    // present map so removed roster members no longer contribute.
    newDates.forEach((date) => {
      if (!existingDays[date]) return;
      const present = {};
      roster.forEach((student) => {
        present[student.id] = Boolean(existingDays[date].present?.[student.id]);
      });
      keptDays[date] = {
        present,
        updatedAt: existingDays[date].updatedAt || new Date().toISOString(),
      };
    });

    const nextSession = {
      id: session?.id || makeSessionId(),
      title: setup.title.trim() || "Attendance",
      startDate: setup.startDate,
      numDays,
      side: setup.side,
      roster,
      days: keptDays,
      createdAt: session?.createdAt || new Date().toISOString(),
    };

    setSession(nextSession);
    const nextFirst = newDates[0] || "";
    const nextDefaultDate = newDates.includes(selectedDate)
      ? selectedDate
      : nextFirst;
    setSelectedDate(nextDefaultDate);
    const savedForDate = keptDays[nextDefaultDate];
    setDayDraft(
      savedForDate
        ? {
            date: nextDefaultDate,
            present: { ...savedForDate.present },
            overlay: "",
            addedStudents: [],
            matchedCount: null,
            detectedPresentCount: null,
            dirty: false,
          }
        : null
    );
    setSetup(toSetup(nextSession));
    setSetupMsg("Session saved.");
    setDayError("");
    setDayInfo("");
    setTab("mark");
  };

  const resetSetupForm = () => {
    setSetup(toSetup(session));
    setSetupError("");
    setSetupMsg("");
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
    setDayDraft(null);
    setDayFile(null);
    setDayFileKey((k) => k + 1);
    setDayError("");
    setDayInfo("");
    setMasterView("all");
    setSetupError("");
    setSetupMsg("");
    setTab("setup");
  };

  const handleDateChange = (date) => {
    setSelectedDate(date);
    setDayError("");
    setDayInfo("");
    setDayFile(null);
    setDayFileKey((k) => k + 1);
    const saved = session?.days?.[date];
    if (saved) {
      setDayDraft({
        date,
        present: { ...saved.present },
        overlay: "",
        addedStudents: [],
        matchedCount: null,
        detectedPresentCount: null,
        dirty: false,
      });
    } else {
      setDayDraft(null);
    }
  };

  const handleDayUpload = async (e) => {
    e.preventDefault();
    if (!session || !activeDate) return;
    if (!dayFile) {
      setDayError("Choose the signature sheet image for this day.");
      return;
    }
    const data = new FormData();
    data.append("file", dayFile);
    data.append("side", session.side || "right");
    try {
      setDayLoading(true);
      setDayError("");
      setDayInfo("Detecting text lines…");
      const lines = await recognizeSheet(dayFile, setDayInfo);
      data.append("lines", JSON.stringify(lines));
      setDayInfo("Finding student names…");
      const res = await axios.post(`${API_URL}/upload`, data, {
        timeout: 180000,
      });
      if (res.data.status === "success") {
        const detected = res.data.students || [];
        const match = matchPresent(detected, session.roster);
        setDayDraft({
          date: activeDate,
          present: match.present,
          overlay: res.data.overlay || "",
          addedStudents: match.added,
          matchedCount: match.matchedCount,
          detectedPresentCount: match.detectedPresentCount,
          dirty: true,
        });
        setDayInfo(
          `Scanned ${detected.length} row(s), detected ${match.detectedPresentCount} signature(s). Matched ${match.matchedCount} to the roster${
            match.added.length
              ? ` and found ${match.added.length} new name(s) to add`
              : ""
          }. Review the list and save.`
        );
      } else {
        setDayError(
          res.data.error || "Failed to process the signature sheet."
        );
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
      return {
        ...prev,
        roster: nextRoster,
        days: {
          ...(prev.days || {}),
          [activeDate]: { present: nextPresent, updatedAt },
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
            date: activeDate,
            present,
            addedStudents: [],
            dirty: false,
          }
        : prev
    );
    setDayInfo(
      `Saved attendance for ${formatDate(activeDate)}.${
        added.length
          ? ` Added ${added.length} new student(s) to the roster.`
          : ""
      }`
    );
  };

  const deleteDay = () => {
    if (!session || !activeDate) return;
    if (
      !window.confirm(
        `Delete the saved attendance for ${formatDate(activeDate)}?`
      )
    ) {
      return;
    }
    setSession((prev) => {
      const nextDays = { ...(prev.days || {}) };
      delete nextDays[activeDate];
      return { ...prev, days: nextDays };
    });
    setDayDraft(null);
    setDayInfo("");
    setDayError("");
  };

  const rosterStats = session
    ? session.roster.map((student) => {
        let present = 0;
        dates.forEach((date) => {
          if (days[date]?.present?.[student.id]) present += 1;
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
  const viewDate =
    masterView !== "all" && dates.includes(masterView) ? masterView : "all";
  const viewRecord = viewDate !== "all" ? days[viewDate] : null;
  const dayPresentCount = viewRecord
    ? session.roster.filter((s) => viewRecord.present?.[s.id]).length
    : 0;

  const handleExport = () => {
    if (!session) return;
    if (viewDate === "all") {
      if (!dates.length || !markedCount) return;
      const header = [
        "#",
        "Student Name",
        ...dates.map((d) => `${d} (${shortDate(d)})`),
        "Present",
        "Days Marked",
        "Attendance %",
      ];
      const rows = rosterStats.map((row, idx) => [
        idx + 1,
        row.student.name,
        ...dates.map((date) => {
          const record = days[date];
          if (!record) return "-";
          return record.present?.[row.student.id] ? "P" : "A";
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
    } else if (viewRecord) {
      const rows = session.roster.map((student, idx) => [
        idx + 1,
        student.name,
        viewRecord.present?.[student.id] ? "Present" : "Absent",
      ]);
      downloadCsv(
        `attendance_${slugify(session.title)}_${viewDate}.csv`,
        [["#", "Student Name", "Status"], ...rows]
      );
    }
  };

  const renderSetup = () => (
    <form className="master-card master-setup" onSubmit={handleSaveSetup}>
      {session && (
        <p className="hint-text">
          Editing an existing session. Marked days stay saved as long as their
          dates remain in the range.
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
          <strong>{formatDate(setupPreviewDates[setupPreviewDates.length - 1])}</strong>{" "}
          ({setupPreviewDates.length} day
          {setupPreviewDates.length === 1 ? "" : "s"})
        </p>
      )}

      <div className="master-roster-upload">
        <h3>Step 1 — Upload the roster sheet (names)</h3>
        <p className="hint-text">
          Upload a clear photo or scan of the sheet that lists the students'
          names. Names are read automatically and can be edited below.
        </p>
        <div className="master-inline">
          <input
            type="file"
            accept="image/*"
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
            No students yet. Extract names from the roster sheet, paste a list
            below, or add students one by one.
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
          <strong>Days marked:</strong> {markedCount} / {dates.length}
        </span>
        <span>
          <strong>Students:</strong> {session.roster.length}
        </span>
        {syncLabel && <span className="master-sync">{syncLabel}</span>}
      </div>

      <form className="master-card master-day-form" onSubmit={handleDayUpload}>
        <h3>Mark attendance for a day</h3>
        <p className="hint-text">
          Pick the day, then upload that day's signature sheet. RegisAi matches
          detected names to your roster: students on the roster who are not on
          that day's sheet default to absent, and extra present names found on
          the sheet are added to the roster and marked present.
        </p>
        <label className="master-field">
          Day
          <select
            value={activeDate}
            onChange={(e) => handleDateChange(e.target.value)}
          >
            {dates.map((date) => (
              <option key={date} value={date}>
                {formatDate(date)}
                {days[date] ? " — saved ✓" : " — not marked"}
              </option>
            ))}
          </select>
        </label>

        <label className="master-field">
          Signature sheet for {formatDate(activeDate)}
          <input
            key={dayFileKey}
            type="file"
            accept="image/*"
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
          Please wait while we scan this day's signature sheet.
        </div>
      )}
      {dayInfo && <div className="master-success">{dayInfo}</div>}

      {dayDraft && (
        <div className="master-card">
          <div className="result-header">
            <h3>Attendance for {formatDate(dayDraft.date)}</h3>
            <span
              className={
                days[dayDraft.date] && !dayDraft.dirty
                  ? "master-pill present"
                  : "master-badge-draft"
              }
            >
              {days[dayDraft.date] && !dayDraft.dirty
                ? "Saved ✓"
                : days[dayDraft.date]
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
            {days[dayDraft.date] && (
              <button
                type="button"
                className="remove-btn"
                onClick={deleteDay}
              >
                Delete Saved Day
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
                <span style={{ color: "green" }}>Green</span> = signature found
                &nbsp;·&nbsp;
                <span style={{ color: "red" }}>Red</span> = nothing beside the
                name
              </p>
            </div>
          )}
        </div>
      )}

      {!dayDraft && (
        <p className="hint-text master-empty-hint">
          No attendance recorded for {shortDate(activeDate)} yet. Upload that
          day's signature sheet above.
        </p>
      )}
    </div>
    );
  };

  const renderMaster = () => (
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
          <strong>Days marked:</strong> {markedCount} / {dates.length}
        </span>
        <span>
          <strong>Students:</strong> {session.roster.length}
        </span>
        <span>
          <strong>Overall:</strong> {markedCount ? `${overallPercent.toFixed(2)}%` : "—"}
        </span>
        {syncLabel && <span className="master-sync">{syncLabel}</span>}
      </div>

      <div className="master-card">
        <div className="master-toolbar">
          <label className="master-field">
            View
            <select
              value={viewDate}
              onChange={(e) => setMasterView(e.target.value)}
            >
              <option value="all">All days (consolidated)</option>
              {dates.map((date) => (
                <option key={date} value={date}>
                  {formatDate(date)}
                  {days[date] ? " — marked" : " — not marked"}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            onClick={handleExport}
            disabled={
              viewDate === "all" ? !markedCount : !viewRecord
            }
          >
            Export {viewDate === "all" ? "Consolidated" : "Day"} CSV
          </button>
        </div>

        {viewDate === "all" ? (
          <>
            {!markedCount && (
              <div className="master-warning">
                No days have been marked yet. Go to{" "}
                <strong>2. Mark a Day</strong> to upload the first signature
                sheet.
              </div>
            )}
            <p className="hint-text">
              Consolidated master sheet for {formatDate(dates[0])} to{" "}
              {formatDate(dates[dates.length - 1])}.{" "}
              <strong>P</strong> = present, <strong>A</strong> = absent,{" "}
              <strong>—</strong> = day not marked yet. Percentages use marked
              days only.
            </p>
            <div className="master-table-wrap">
              <table className="master-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Student Name</th>
                    {dates.map((date) => (
                      <th key={date} title={formatDate(date)}>
                        {shortDate(date)}
                      </th>
                    ))}
                    <th>Present</th>
                    <th>Attendance %</th>
                  </tr>
                </thead>
                <tbody>
                  {rosterStats.map((row, idx) => (
                    <tr key={row.student.id}>
                      <td>{idx + 1}</td>
                      <td>{row.student.name}</td>
                      {dates.map((date) => {
                        const record = days[date];
                        if (!record) {
                          return (
                            <td key={date} className="master-unmarked">
                              —
                            </td>
                          );
                        }
                        const present = Boolean(
                          record.present?.[row.student.id]
                        );
                        return (
                          <td
                            key={date}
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
                        {markedCount ? `${row.percent.toFixed(2)}%` : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : !viewRecord ? (
          <div className="master-warning">
            No attendance saved for {formatDate(viewDate)} yet. Mark this day
            first from <strong>2. Mark a Day</strong>.
          </div>
        ) : (
          <>
            <p className="hint-text">
              Attendance for <strong>{formatDate(viewDate)}</strong> · Present:{" "}
              {dayPresentCount} / {session.roster.length} · Absent:{" "}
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

  return (
    <div className="mark-container master-container">
      <h2>Master Attendance Sheet</h2>
      <p className="page-subtitle">
        Upload the roster once, choose the session dates, mark each day from its
        signature sheet, and get a consolidated master sheet for the full range
        or any single day.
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
