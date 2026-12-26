import React from "react";
import ReactDOM from "react-dom/client";
import { App } from "./app/App";
import { bootstrapUiSlots } from "./slots/bootstrap";
import "./ui/index.css";

bootstrapUiSlots();

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
