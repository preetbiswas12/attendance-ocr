import React from "react";
import "../App.css";

function HelpPage() {
  return (
    <div className="help-main-container">
      <h2 className="help-title">Need Some Help?</h2>

      <div className="faq-box">
        <div className="faq-question">
          Q1: How does the <span className="highlight">Master Sheet</span> work?
        </div>
        <ol className="faq-steps">
          <li>Open the Master Sheet from the dashboard.</li>
          <li>
            In <b>Setup &amp; Roster</b>, enter a session name, start date,
            number of days (1–60) and which side the signatures are on.
          </li>
          <li>
            Upload a roster sheet to extract names, paste names one per line, or
            add/edit students by hand. Save the setup to create the session.
          </li>
          <li>
            In <b>Mark a Day</b>, pick a date, upload that day&apos;s signature
            sheet and review the detected names. Present signatures are
            fuzzy-matched to the roster; missing roster members default to
            absent, and extra present names are added to the roster when you
            save the day.
          </li>
          <li>
            In <b>Master Sheet</b>, view the full date range or a single day and
            export the table as CSV.
          </li>
        </ol>
      </div>

      <div className="faq-box">
        <div className="faq-question">
          Q2: What do the <span className="highlight">Present / Absent</span>{" "}
          toggles do?
        </div>
        <ol className="faq-steps">
          <li>
            The system marks a student present when it finds ink beside their
            name on that day&apos;s sheet. Every row can be flipped manually
            before clicking <b>Save Day Attendance</b>.
          </li>
          <li>
            Students on the roster who do not appear on that day&apos;s sheet
            default to Absent.
          </li>
          <li>
            A present name that is not on the roster is shown as{" "}
            <b>(new)</b> and is added to the roster after saving that day.
          </li>
        </ol>
      </div>

      <div className="faq-box">
        <div className="faq-question">
          Q3: Where is my <span className="highlight">Master Sheet</span> saved?
        </div>
        <ol className="faq-steps">
          <li>
            The session (roster, dates and marked days) is kept in the
            browser&apos;s local storage and synced to the cloud database when
            available.
          </li>
          <li>
            The summary bar shows <b>Saved to cloud</b> or{" "}
            <b>Saved on this device (cloud unavailable)</b>.
          </li>
          <li>
            Use <b>Start New Session</b> in the Setup tab to clear the current
            session and begin again.
          </li>
        </ol>
      </div>

      <div className="help-contact">
        For any queries, support, or feedback, contact us at{" "}
        <b>vikaskumarjha763@gmail.com</b>
      </div>
    </div>
  );
}

export default HelpPage;
