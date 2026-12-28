import React from "react";
import { BrowserRouter as Router, Routes, Route, Navigate } from "react-router-dom";
import HelpPage from "./pages/HelpPage";
import KnowMorePage from "./pages/KnowMorePage";
import AttendanceDashboardPage from "./pages/Workplace.js";
import DevelopersPage from "./pages/DevelopersPage";
import MasterSheetPage from "./pages/MasterSheetPage.js";
import "./App.css";

function App() {
  return (
    <Router>
      <Routes>
        <Route path="/" element={<Navigate to="/workplace" replace />} />
        <Route path="/workplace" caseSensitive element={<AttendanceDashboardPage />} />
        <Route path="/master-sheet" element={<MasterSheetPage />} />
        <Route path="/help" element={<HelpPage />} />
        <Route path="/know-more" element={<KnowMorePage />} />
        <Route path="/developers" element={<DevelopersPage />} />
        <Route path="*" element={<Navigate to="/workplace" replace />} />
      </Routes>
    </Router>
  );
}

export default App;
