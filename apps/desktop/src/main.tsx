// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";

// ponytail: fixed port matching the backend default (WINGLINE_PORT); make it configurable when a user needs another port.
const HEALTH_URL = "http://127.0.0.1:8765/health";

function App() {
  const [status, setStatus] = useState("checking");

  useEffect(() => {
    // Poll, because `npm run dev` can open the window before the backend is up.
    const check = () =>
      fetch(HEALTH_URL)
        .then((r) => r.json())
        .then((body) => setStatus(body.status === "ok" ? "ok" : "unreachable"))
        .catch(() => setStatus("unreachable"));
    check();
    const id = setInterval(check, 2000);
    return () => clearInterval(id);
  }, []);

  return <p>backend: {status}</p>;
}

createRoot(document.getElementById("root")!).render(<App />);
