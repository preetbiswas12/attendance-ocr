import React from "react";
import { useNavigate } from "react-router-dom";
import "../App.css";

function AttendanceDashboardPage() {
  const navigate = useNavigate();

  const highlights = [
    {
      key: "master",
      badge: "Workspace",
      icon: "📋",
      title: "Master Sheet",
      desc: "Upload your participant roster or Excel schedule once, scan daily printed or handwritten sheets, and export a consolidated attendance report.",
      cta: "Open Master Sheet →",
      route: "/master-sheet",
      primary: true,
    },
    {
      key: "handwriting",
      badge: "AI OCR",
      icon: "✍️",
      title: "Handwriting & Printed Recognition",
      desc: "Reads both printed tables and handwritten names or signatures added at the bottom of a sheet, matching them automatically against your roster.",
      cta: "See How It Works →",
      route: "/know-more",
      primary: false,
    },
    {
      key: "pdf",
      badge: "Multi-Format",
      icon: "📄",
      title: "Multi-Page PDF & Excel Support",
      desc: "Upload multi-page PDF attendance packets and Excel (.xlsx / .csv) participant schedules directly with zero manual conversion.",
      cta: "Get Help & Guide →",
      route: "/help",
      primary: false,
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
            R
          </span>
          <span className="site-brand-name">RegisAi</span>
        </div>

        <nav className="site-nav" aria-label="App navigation">
          <button
            type="button"
            className="site-nav-btn"
            onClick={() => navigate("/know-more")}
          >
            Why RegisAi?
          </button>
          <button
            type="button"
            className="site-nav-btn"
            onClick={() => navigate("/developers")}
          >
            Developers
          </button>
          <button
            type="button"
            className="site-nav-btn"
            onClick={() => navigate("/help")}
          >
            Need help?
          </button>
          <button
            type="button"
            className="site-nav-cta"
            onClick={() => navigate("/master-sheet")}
          >
            Open Master Sheet
          </button>
        </nav>
      </header>

      <main className="site-main">
        <section className="hero-section">
          <span className="hero-pill">
            Smart Attendance • Printed &amp; Handwritten OCR
          </span>
          <h1 className="hero-title">
            Turn Physical Attendance Sheets into{" "}
            <span className="hero-title-accent">Clean Master Records</span>
          </h1>
          <p className="hero-subtitle">
            Upload your Excel schedule or roster, scan multi-page PDF or photo
            signature sheets, automatically match handwritten names, and export
            accurate session-wise attendance in seconds.
          </p>
          <div className="hero-actions">
            <button
              type="button"
              className="hero-btn-primary"
              onClick={() => navigate("/master-sheet")}
            >
              Launch Master Sheet →
            </button>
            <button
              type="button"
              className="hero-btn-secondary"
              onClick={() => navigate("/know-more")}
            >
              Explore Features
            </button>
          </div>
        </section>

        <section className="hero-cards-grid" aria-label="Core capabilities">
          {highlights.map((card) => (
            <div
              key={card.key}
              className={`feature-card ${card.primary ? "feature-card-primary" : ""}`}
              role="button"
              tabIndex={0}
              onClick={() => navigate(card.route)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  navigate(card.route);
                }
              }}
            >
              <div className="feature-card-top">
                <span className="feature-card-icon" aria-hidden="true">
                  {card.icon}
                </span>
                <span className="feature-card-badge">{card.badge}</span>
              </div>
              <h2 className="feature-card-title">{card.title}</h2>
              <p className="feature-card-desc">{card.desc}</p>
              <span className="feature-card-link">{card.cta}</span>
            </div>
          ))}
        </section>
      </main>
    </div>
  );
}

export default AttendanceDashboardPage;
