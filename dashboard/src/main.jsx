import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { readDashboardToken } from "./lib/api.js";
import "./styles.css";

// Capture and remove the query token before React or any network requests start.
const authentication = readDashboardToken();
createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App authentication={authentication} />
  </React.StrictMode>,
);
