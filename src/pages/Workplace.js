import React from "react";
import { useNavigate } from "react-router-dom";
import "../App.css";

function AttendanceDashboardPage() {
  const navigate = useNavigate();
  const cards = [
    {
      key: "master",
      icon: "📋",
      title: "Master Sheet",
      desc: "Upload a roster once, mark each day from its signature sheet, and get a consolidated attendance sheet for any date range or single day.",
      route: "/master-sheet",
    },
  ];

  return (
    <div className="dashboard-container">
      <header className="dashboard-header">
        <h1 className="dashboard-logo">RegisAi</h1>
        <nav className="dashboard-nav" aria-label="App navigation">
          <button
            type="button"
            className="dashboard-nav-btn"
            onClick={() => navigate("/know-more")}
          >
            Why RegisAi?
          </button>
          <button
            type="button"
            className="dashboard-nav-btn"
            onClick={() => navigate("/developers")}
          >
            Developers
          </button>
          <button
            type="button"
            className="dashboard-nav-btn"
            onClick={() => navigate("/help")}
          >
            Need help?
          </button>
        </nav>
      </header>

      <section className="dashboard-greeting">
        <h2 style={{ fontSize: "2.5rem", color: "#4a4ae6", fontWeight: "bold" }}>
          Welcome to RegisAi
        </h2>
        <p style={{ fontSize: "1.3rem", color: "#fff", marginBottom: "1.5rem" }}>
          Your smart attendance assistant — upload a roster, mark each day from
          its signature sheet, and export the consolidated Master Sheet.
        </p>
      </section>

      <div className="dashboard-cards big-cards">
        {cards.map((card) => (
          <div
            className={`dashboard-card ${card.key}`}
            key={card.key}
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
            <div className="card-icon" style={{ fontSize: "3rem" }}>
              {card.icon}
            </div>
            <h3 style={{ fontSize: "1.7rem" }}>{card.title}</h3>
            <p style={{ fontSize: "1.15rem" }}>{card.desc}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

export default AttendanceDashboardPage;
