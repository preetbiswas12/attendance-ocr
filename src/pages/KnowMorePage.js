import React from "react";
import { useNavigate } from "react-router-dom";
import "../App.css";

function KnowMorePage() {
  const navigate = useNavigate();

  return (
    <div className="knowmore-main-container">
      <h2 className="knowmore-title">Why Choose Regis.AI?</h2>
      <p className="knowmore-subtitle">
        Regis.AI turns paper attendance sheets into a digital Master Sheet —
        fast, accurate, and easy to review.
      </p>

      <div className="knowmore-features-section">
        <div className="knowmore-feature-box">
          <img src="promo_pics/first.jpg" alt="Upload Sheet" />
          <div>
            <h4>📄 Paper to Digital</h4>
            <p>
              <b>Advantage:</b> Upload your roster once, then scan each day&apos;s
              signature sheet. Regis.AI extracts the names and builds one
              consolidated Master Sheet automatically, saving hours of manual
              data entry.
            </p>
          </div>
        </div>
        <div className="knowmore-feature-box">
          <img src="/face_pic/face2.jpg" alt="AI Extraction Result" />
          <div>
            <h4>🤖 AI-Powered Extraction</h4>
            <p>
              <b>Advantage:</b> Handwriting recognition runs right in your
              browser, while OpenCV checks whether each student actually signed
              beside their name. You can review and correct any row before
              saving.
            </p>
          </div>
        </div>
        <div className="knowmore-feature-box">
          <img src="/face_pic/face3.jpg" alt="Master Sheet Example" />
          <div>
            <h4>📊 One Consolidated Master Sheet</h4>
            <p>
              <b>Advantage:</b> Pick a date range for a seminar, workshop or
              class series. Mark each day from its signature sheet, then view
              the full grid or any single day and export it as CSV.
            </p>
          </div>
        </div>
        <div className="knowmore-feature-box">
          <img src="/promo_pics/fourth.jpg" alt="Cloud Sync" />
          <div>
            <h4>☁️ Cloud Sync</h4>
            <p>
              <b>Advantage:</b> Your roster, dates and marked days are stored
              locally and synced to the cloud when available, so you can pick
              up where you left off.
            </p>
          </div>
        </div>
      </div>

      <div className="knowmore-workflow-section">
        <h3>How It Works</h3>
        <div className="workflow-stepper">
          <div className="workflow-step">
            <div className="workflow-step-label">Step 1</div>
            <div className="workflow-step-desc">
              Create a session with a name, start date and number of days.
            </div>
          </div>
          <div className="workflow-connector"></div>
          <div className="workflow-step">
            <div className="workflow-step-label">Step 2</div>
            <div className="workflow-step-desc">
              Upload a roster sheet or add student names manually.
            </div>
          </div>
          <div className="workflow-connector"></div>
          <div className="workflow-step">
            <div className="workflow-step-label">Step 3</div>
            <div className="workflow-step-desc">
              Upload each day&apos;s signature sheet and review the detected
              attendance.
            </div>
          </div>
          <div className="workflow-connector"></div>
          <div className="workflow-step">
            <div className="workflow-step-label">Step 4</div>
            <div className="workflow-step-desc">
              Export the consolidated Master Sheet or any single day as CSV.
            </div>
          </div>
        </div>
      </div>

      <div className="knowmore-cta">
        <p>
          <b style={{ color: "#f55c47" }}>
            Join forward-thinking teams choosing Regis.AI for smarter,
            streamlined attendance management.
          </b>
        </p>
        <button
          className="knowmore-btn"
          onClick={() => navigate("/workplace")}
        >
          Back to Dashboard
        </button>
      </div>
    </div>
  );
}

export default KnowMorePage;
