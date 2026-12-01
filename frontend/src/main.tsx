// Phase 1 Setup (T005) minimal Vite entry stub so `npm run build` compiles cleanly.
// Full providers (AuthContext, NotificationContext, Router) are wired in Phase 2 (T021).
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      // Service Worker registration is best-effort outside secure contexts.
    });
  });
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
