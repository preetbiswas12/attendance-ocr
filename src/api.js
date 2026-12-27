// Local dev talks to Flask on :5000. In a production build served by Flask
// (single Render web service), the API is same-origin unless explicitly set.
const API_URL =
  process.env.REACT_APP_API_URL ||
  (process.env.NODE_ENV === "production" ? "" : "http://localhost:5000");

export default API_URL;
