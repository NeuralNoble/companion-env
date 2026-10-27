import React from "react";
import { createRoot } from "react-dom/client";
import { api, setLatency } from "../shared/api";
import { config } from "../shared/hooks";
import { RouterProvider } from "../shared/router";
import { ToastProvider } from "../shared/ui";
import "../shared/base.css";
import "./bookings.css";
import { App } from "./App";

api
  .get("/api/config")
  .then((c) => Object.assign(config, c))
  .catch(() => {})
  .finally(() => {
    setLatency(config.latency_ms);
    createRoot(document.getElementById("root")!).render(
      <RouterProvider>
        <ToastProvider>
          <App />
        </ToastProvider>
      </RouterProvider>,
    );
  });
