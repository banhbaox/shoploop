import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { startBackend, STATIC } from "./api";
import App from "./App";
import "./styles.css";

/** In the no-server build, wait for Python to load into the page before showing the app. */
function Boot() {
  const [state, setState] = useState<"loading" | "ready" | "failed">(STATIC ? "loading" : "ready");
  useEffect(() => {
    if (STATIC) startBackend().then(() => setState("ready"), () => setState("failed"));
  }, []);
  if (state === "ready") return <App />;
  return (
    <div className="login">
      <div className="card login-card" role="status">
        <h1>{state === "loading" ? "Starting the demo…" : "The demo could not start"}</h1>
        <p className="muted">
          {state === "loading"
            ? "Loading Python and two years of made-up shop data into your browser. This takes a few seconds the first time."
            : "Python could not be downloaded. Check your connection and reload the page."}
        </p>
      </div>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Boot />
  </StrictMode>,
);
