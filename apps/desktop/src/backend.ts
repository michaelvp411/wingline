// SPDX-License-Identifier: AGPL-3.0-or-later
// Client for the local backend (HTTP + WebSocket protocol in protocol.ts).
import type { Fixture, IndexStatus, ServerMessage, Speed } from "./protocol";

// ponytail: fixed port matching the backend default (WINGLINE_PORT); make it configurable when a user needs another port.
const BASE = "http://127.0.0.1:8765";
const WS_URL = "ws://127.0.0.1:8765/ws";
export const RETRY_MS = 2000;

export interface Backend {
  fixtures(): Promise<Fixture[]>;
  indexStatus(): Promise<IndexStatus>;
  replay(fixture_id: string, speed: Speed): Promise<void>;
  /** Starts a live run; the backend answers 409 while another run is active. */
  live(): Promise<void>;
  stop(): Promise<void>;
  ask(question: string): Promise<void>;
  /** Streams server messages; onUp reports whether the socket is open. Returns a disconnect function. */
  connect(onMessage: (m: ServerMessage) => void, onUp: (up: boolean) => void): () => void;
}

async function get<T>(path: string): Promise<T> {
  const r = await fetch(BASE + path);
  if (!r.ok) throw new Error(`GET ${path}: HTTP ${r.status}`);
  return r.json();
}

async function post(path: string, body?: object): Promise<void> {
  const r = await fetch(BASE + path, {
    method: "POST",
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body && JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`POST ${path}: HTTP ${r.status}`);
}

export const httpBackend: Backend = {
  fixtures: () => get("/fixtures"),
  indexStatus: () => get("/index/status"),
  replay: (fixture_id, speed) => post("/replay", { fixture_id, speed }),
  live: () => post("/live", {}),
  stop: () => post("/stop"),
  ask: (question) => post("/ask", { question }),
  connect(onMessage, onUp) {
    let ws: WebSocket;
    let timer: ReturnType<typeof setTimeout>;
    let closed = false;
    const open = () => {
      ws = new WebSocket(WS_URL);
      ws.onopen = () => onUp(true);
      ws.onmessage = (e) => onMessage(JSON.parse(e.data));
      ws.onclose = () => {
        onUp(false);
        if (!closed) timer = setTimeout(open, RETRY_MS);
      };
    };
    open();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws.close();
    };
  },
};

/** "mock" with ?mock=1 or when the backend predates the console protocol (no /fixtures). */
export async function probe(): Promise<"real" | "mock" | "down"> {
  if (new URLSearchParams(location.search).get("mock") === "1") return "mock";
  try {
    const r = await fetch(BASE + "/fixtures");
    return r.ok ? "real" : r.status === 404 ? "mock" : "down";
  } catch {
    return "down";
  }
}
