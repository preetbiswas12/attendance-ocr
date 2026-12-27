import React, { useState } from "react";
import axios from "axios";
import "../App.css";
import API_URL from "../api";
import { recognizeSheet } from "../ocr";

function MarkAttendancePage() {
  const [form, setForm] = useState({
    className: "",
    section: "",
    date: "",
    side: "right",
  });
  const [image, setImage] = useState(null);
  const [students, setStudents] = useState([]);
  const [overlay, setOverlay] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadingMsg, setLoadingMsg] = useState("");
  const [error, setError] = useState("");
  const [copied, setCopied] = useState("");
  const [attendanceMsg, setAttendanceMsg] = useState("");
  const [msgCopied, setMsgCopied] = useState(false);

  const handleChange = (e) => {
    setForm({ ...form, [e.target.name]: e.target.value });
    setAttendanceMsg("");
  };

  const handleImageUpload = (e) => {
    setImage(e.target.files[0]);
    setStudents([]);
    setOverlay("");
    setError("");
    setAttendanceMsg("");
  };

  const presentStudents = students.filter((s) => s.present);
  const absentStudents = students.filter((s) => !s.present);

  const handleSubmit = async (e) => {
    e.preventDefault();

    if (!image || !form.className || !form.section || !form.date) {
      setError("Please fill all fields and upload an image.");
      return;
    }

    const data = new FormData();
    data.append("file", image);
    data.append("side", form.side);

    try {
      setLoading(true);
      setLoadingMsg("");
      setError("");
      setStudents([]);
      setOverlay("");
      setAttendanceMsg("");

      const lines = await recognizeSheet(image, setLoadingMsg);
      data.append("lines", JSON.stringify(lines));
      setLoadingMsg("Checking signature cells…");

      const res = await axios.post(`${API_URL}/upload`, data, { timeout: 180000 });

      if (res.data.status === "success") {
        setStudents(res.data.students || []);
        setOverlay(res.data.overlay || "");
      } else {
        setError(res.data.error || "Failed to process the image.");
      }
    } catch (err) {
      console.error("Error:", err);
      if (err.response?.status === 413) {
        setError("Image is too large. Please upload a file under 16 MB.");
      } else {
        setError(
          err.response?.data?.error ||
            err.message ||
            "Could not reach the backend. Make sure it is running on " +
              (API_URL || window.location.origin) +
              "."
        );
      }
    } finally {
      setLoading(false);
      setLoadingMsg("");
    }
  };

  const togglePresent = (index) => {
    setStudents((prev) =>
      prev.map((s, i) => (i === index ? { ...s, present: !s.present } : s))
    );
    setAttendanceMsg("");
  };

  const handleCopy = (type, text) => {
    navigator.clipboard?.writeText(text);
    setCopied(type);
    setTimeout(() => setCopied(""), 1500);
  };

  const handleCopyMsg = () => {
    navigator.clipboard?.writeText(attendanceMsg);
    setMsgCopied(true);
    setTimeout(() => setMsgCopied(false), 1500);
  };

  const generateAttendanceMessage = () => {
    if (!form.className || !form.section || !form.date) {
      setAttendanceMsg("Please fill all the details first.");
      return;
    }
    if (students.length === 0) {
      setAttendanceMsg("No students detected. Please upload a sheet first.");
      return;
    }
    if (presentStudents.length === 0) {
      setAttendanceMsg(
        `Attendance for Class ${form.className}, Section ${form.section} on ${form.date}:\nNo students are marked present.`
      );
      return;
    }
    const formattedDate = new Date(form.date).toLocaleDateString();
    const names = presentStudents.map((s) => s.name).join(", ");
    setAttendanceMsg(
      `Attendance for Class ${form.className}, Section ${form.section} on ${formattedDate}:\nThe following students are present: ${names}`
    );
  };

  return (
    <div className="mark-container">
      <h2>Mark Attendance via Signatures</h2>
      <p className="page-subtitle">
        Upload a photo of the signature sheet. Every name with a signature,
        tick or even a single dot beside it is counted as present.
      </p>
      <form onSubmit={handleSubmit}>
        <input
          type="text"
          name="className"
          placeholder="Class (e.g., 10)"
          value={form.className}
          onChange={handleChange}
          required
        />
        <input
          type="text"
          name="section"
          placeholder="Section (e.g., A)"
          value={form.section}
          onChange={handleChange}
          required
        />
        <input
          type="date"
          name="date"
          value={form.date}
          onChange={handleChange}
          required
        />
        <select name="side" value={form.side} onChange={handleChange}>
          <option value="right">Signature column: right of name</option>
          <option value="left">Signature column: left of name</option>
          <option value="both">Signature column: both sides</option>
        </select>
        <input
          type="file"
          accept="image/*"
          onChange={handleImageUpload}
          required
        />
        <button type="submit" disabled={loading}>
          {loading ? "Processing..." : "Upload & Detect Signatures"}
        </button>
      </form>

      {error && (
        <div className="error-box">
          <p style={{ color: "red" }}>{error}</p>
        </div>
      )}

      {loading && (
        <div
          className="processing-caption"
          style={{
            textAlign: "center",
            margin: "1.5rem 0",
            color: "#4a4ae6",
            fontWeight: 500,
          }}
        >
          {loadingMsg ||
            "Please wait while we scan the sheet. This may take a few moments."}
        </div>
      )}

      {students.length > 0 && (
        <>
          <div className="summary-bar">
            <span>
              <strong>Class:</strong> {form.className}
            </span>
            <span>
              <strong>Section:</strong> {form.section}
            </span>
            <span>
              <strong>Date:</strong> {form.date}
            </span>
            <span>
              <strong>Present:</strong> {presentStudents.length} / {students.length}
            </span>
            <span>
              <strong>Absent:</strong> {absentStudents.length}
            </span>
          </div>

          <div className="result-box">
            <div className="result-header">
              <h3>Detected Students</h3>
              <button
                className="copy-btn"
                onClick={() =>
                  handleCopy(
                    "present",
                    presentStudents.map((s) => s.name).join(", ")
                  )
                }
              >
                Copy Present
              </button>
              {copied === "present" && <span className="copied-msg">Copied!</span>}
            </div>
            <p className="hint-text">
              Click a status to correct it — the generated message follows your
              edits.
            </p>
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Name</th>
                  <th>Marks Found</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {students.map((s, idx) => (
                  <tr key={`${s.name}-${idx}`} className={s.present ? "" : "debarred-row"}>
                    <td>{idx + 1}</td>
                    <td>{s.name}</td>
                    <td>
                      {s.marks > 0 ? `${s.marks} mark(s)` : s.ink > 0 ? "faint ink" : "—"}
                    </td>
                    <td>
                      <button
                        type="button"
                        className={`status-toggle ${s.present ? "ok-status" : "debarred-status"}`}
                        onClick={() => togglePresent(idx)}
                      >
                        {s.present ? "Present ✓" : "Absent ✗"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {overlay && (
            <div className="result-box">
              <div className="result-header">
                <h3>Scan Preview</h3>
              </div>
              <img
                src={overlay}
                alt="Detected signature cells"
                style={{ width: "100%", borderRadius: "8px" }}
              />
              <p className="hint-text">
                <span style={{ color: "green" }}>Green</span> = signature found
                &nbsp;·&nbsp;
                <span style={{ color: "red" }}>Red</span> = nothing beside the
                name
              </p>
            </div>
          )}

          <div className="action-btns-row">
            <a
              href="https://student.gehu.ac.in/"
              target="_blank"
              rel="noopener noreferrer"
              className="gehu-erp-btn"
            >
              Directly Mark On GEHU ERP
            </a>
            <button
              className="gehu-erp-btn"
              onClick={generateAttendanceMessage}
              type="button"
            >
              Generate Attendance Message
            </button>
          </div>

          {attendanceMsg && (
            <div className="result-box attendance-msg-box">
              <div className="result-header">
                <h3>Attendance Message</h3>
                <button className="copy-btn" onClick={handleCopyMsg}>
                  Copy
                </button>
                {msgCopied && <span className="copied-msg">Copied!</span>}
              </div>
              <pre
                style={{
                  whiteSpace: "pre-wrap",
                  fontSize: "1.05rem",
                  color: "#222",
                  background: "none",
                  border: "none",
                  margin: 0,
                }}
              >
                {attendanceMsg}
              </pre>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default MarkAttendancePage;
