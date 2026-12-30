import React from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowRight,
  CheckCircle2,
  ClipboardList,
  Code2,
  FileSpreadsheet,
  FileText,
  HelpCircle,
  PenTool,
  ScanLine,
  Sparkles,
  Users,
} from "lucide-react";
import "../App.css";

function AttendanceDashboardPage() {
  const navigate = useNavigate();

  const capabilities = [
    {
      key: "master",
      Icon: ClipboardList,
      tag: "Workspace",
      title: "Master Sheet",
      desc: "Manage multi-day sessions, review daily attendance drafts, and export consolidated CSV reports.",
      cta: "Open workspace",
      route: "/master-sheet",
    },
    {
      key: "handwriting",
      Icon: PenTool,
      tag: "TrOCR + OpenCV",
      title: "Handwriting & Printed OCR",
      desc: "Detects printed rows and handwritten names added at the bottom of physical sheets, matching against your roster.",
      cta: "See how it works",
      route: "/know-more",
    },
    {
      key: "formats",
      Icon: FileSpreadsheet,
      tag: "PDF & Excel",
      title: "Multi-Page PDF & Schedule Import",
      desc: "Upload .xlsx/.csv participant schedules and multi-page .pdf attendance packets directly in one flow.",
      cta: "Read guide",
      route: "/help",
    },
  ];

  const steps = [
    {
      Icon: FileSpreadsheet,
      label: "1. Import Roster or Schedule",
      detail: "Upload .xlsx / .csv or scan a roster PDF",
    },
    {
      Icon: ScanLine,
      label: "2. Scan Daily Attendance Sheet",
      detail: "Printed tables + handwritten additions",
    },
    {
      Icon: Users,
      label: "3. Auto-Match & Flag Present",
      detail: "Matches existing names & adds new ones",
    },
    {
      Icon: CheckCircle2,
      label: "4. Export Master Sheet",
      detail: "Session-wise & date-range CSV export",
    },
  ];

  return (
    <div className="site-shell">
      <header className="site-header">
        <div
          className="site-brand"
          role="button"
          tabIndex={0}
          onClick={() => navigate("/workplace")}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              navigate("/workplace");
            }
          }}
        >
          <span className="site-brand-mark" aria-hidden="true">
            <ScanLine size={18} strokeWidth={2.25} />
          </span>
          <span className="site-brand-name">RegisAi</span>
        </div>

        <nav className="site-nav" aria-label="App navigation">
          <button
            type="button"
            className="site-nav-btn"
            onClick={() => navigate("/know-more")}
          >
            <Sparkles size={15} />
            <span>Why RegisAi?</span>
          </button>
          <button
            type="button"
            className="site-nav-btn"
            onClick={() => navigate("/developers")}
          >
            <Code2 size={15} />
            <span>Developers</span>
          </button>
          <button
            type="button"
            className="site-nav-btn"
            onClick={() => navigate("/help")}
          >
            <HelpCircle size={15} />
            <span>Help</span>
          </button>
          <button
            type="button"
            className="site-nav-cta"
            onClick={() => navigate("/master-sheet")}
          >
            <span>Open Master Sheet</span>
            <ArrowRight size={15} />
          </button>
        </nav>
      </header>

      <main className="site-main">
        <section className="hero-split">
          <div className="hero-copy">
            <span className="hero-pill">
              <FileText size={14} />
              <span>Printed &amp; Handwritten Attendance OCR</span>
            </span>
            <h1 className="hero-title">
              Attendance tracking built for{" "}
              <span className="hero-title-accent">real paper sheets.</span>
            </h1>
            <p className="hero-subtitle">
              Import your Excel schedule, scan multi-page PDF or photo
              signature sheets, automatically match handwritten names against
              your roster, and export clean Master Sheet reports.
            </p>
            <div className="hero-actions">
              <button
                type="button"
                className="hero-btn-primary"
                onClick={() => navigate("/master-sheet")}
              >
                <span>Launch Master Sheet</span>
                <ArrowRight size={17} />
              </button>
              <button
                type="button"
                className="hero-btn-secondary"
                onClick={() => navigate("/know-more")}
              >
                How it works
              </button>
            </div>
          </div>

          <aside className="hero-pipeline-card" aria-label="Workflow overview">
            <div className="pipeline-header">
              <span className="pipeline-title">OCR &amp; Matching Pipeline</span>
              <span className="pipeline-status">Ready</span>
            </div>
            <div className="pipeline-list">
              {steps.map(({ Icon, label, detail }) => (
                <div className="pipeline-item" key={label}>
                  <div className="pipeline-icon">
                    <Icon size={17} />
                  </div>
                  <div className="pipeline-text">
                    <div className="pipeline-label">{label}</div>
                    <div className="pipeline-detail">{detail}</div>
                  </div>
                </div>
              ))}
            </div>
          </aside>
        </section>

        <section className="hero-cards-grid" aria-label="Core capabilities">
          {capabilities.map(({ key, Icon, tag, title, desc, cta, route }) => (
            <div
              key={key}
              className="bento-card"
              role="button"
              tabIndex={0}
              onClick={() => navigate(route)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  navigate(route);
                }
              }}
            >
              <div className="bento-card-top">
                <span className="bento-icon-wrap" aria-hidden="true">
                  <Icon size={20} strokeWidth={2} />
                </span>
                <span className="bento-tag">{tag}</span>
              </div>
              <h2 className="bento-title">{title}</h2>
              <p className="bento-desc">{desc}</p>
              <span className="bento-link">
                <span>{cta}</span>
                <ArrowRight size={15} />
              </span>
            </div>
          ))}
        </section>
      </main>
    </div>
  );
}

export default AttendanceDashboardPage;
