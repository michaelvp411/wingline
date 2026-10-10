// SPDX-License-Identifier: AGPL-3.0-or-later
import { type FormEvent, type ReactNode, useEffect, useReducer, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { type Backend, httpBackend, probe, RETRY_MS } from "./backend";
import { createMock } from "./mock";
import { indexLabel, initialState, reduce, type State } from "./model";
import type { Fixture, IndexStatus, ServerMessage, Speed } from "./protocol";
import { ABSTAIN_TEXT, AnswerCard } from "./card";
import { ChevronDown, ChevronUp, Minus, Pin, Search } from "./icons";
import "./styles.css";

const inTauri = "__TAURI_INTERNALS__" in window;

function App() {
  const [mode, setMode] = useState<"probing" | "real" | "mock" | "down">("probing");
  const backend = useRef<Backend>(httpBackend);
  const [up, setUp] = useState(false);
  const [state, dispatch] = useReducer(reduce, initialState);
  const [notice, setNotice] = useState("");
  const [fixtures, setFixtures] = useState<Fixture[]>([]);
  const [index, setIndex] = useState<IndexStatus | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [speed, setSpeed] = useState<Speed>("realtime");

  // Find the backend (polling, because `npm run dev` can open the window before it is up), then stream from it.
  useEffect(() => {
    let disconnect = () => {};
    let timer: ReturnType<typeof setTimeout>;
    const start = async () => {
      const found = await probe();
      setMode(found);
      if (found === "down") {
        timer = setTimeout(start, RETRY_MS);
        return;
      }
      const b = found === "mock" ? createMock() : httpBackend;
      backend.current = b;
      const onMessage = (m: ServerMessage) => (m.type === "error" ? setNotice(m.message) : dispatch(m));
      disconnect = b.connect(onMessage, (isUp) => {
        setUp(isUp);
        if (isUp) {
          b.fixtures().then(setFixtures, (e) => setNotice(String(e)));
          b.indexStatus().then(setIndex, () => setIndex(null));
        }
      });
    };
    start();
    return () => {
      clearTimeout(timer);
      disconnect();
    };
  }, []);

  const act = (p: Promise<void>) => p.catch((e) => setNotice(String(e)));
  const reachable = mode === "mock" || (mode === "real" && up);
  const current = state.cards.at(-1);
  const history = state.cards.slice(0, -1).reverse();

  const togglePin = () => {
    const next = !pinned;
    getCurrentWindow()
      .setAlwaysOnTop(next)
      .then(() => setPinned(next), (e) => setNotice(String(e)));
  };

  const pill = (
    <LivePill
      state={state}
      panelOpen={panelOpen}
      onToggle={() => setPanelOpen(!panelOpen)}
      onStop={() => act(backend.current.stop())}
    />
  );

  return (
    <div className="app">
      <main className="page">
        <div className="chips">
          {index && <span className="chip">{indexLabel(index)}</span>}
          <button
            className={`chip ${pinned ? "on" : ""}`}
            aria-pressed={pinned}
            disabled={!inTauri}
            title={inTauri ? "Keep this window above other windows" : "Available in the desktop app"}
            onClick={togglePin}
          >
            <Pin /> Always on top
          </button>
          {mode === "mock" && <span className="chip warn">Mock data</span>}
          {mode !== "probing" && !reachable && (
            <span className="chip warn" title={`Start it with: npm run backend. Retrying every ${RETRY_MS / 1000}s.`}>
              Backend unreachable
            </span>
          )}
          {notice && (
            <button className="chip error" title="Dismiss" onClick={() => setNotice("")}>
              {notice} ×
            </button>
          )}
        </div>

        {current ? (
          <AnswerCard key={current.id} card={current} />
        ) : (
          <div className="empty">
            <h1 className="headline pending">Listening for questions</h1>
            <p className="muted">Answers appear here. Replay a call from the transcript panel, or ask anything below.</p>
          </div>
        )}

        {history.length > 0 && (
          <section className="history">
            <h2>Earlier</h2>
            {history.map((c) => (
              <details key={c.id}>
                <summary>
                  <span className="q">{c.question}</span>
                  <span className="h">{c.answer?.status === "abstained" ? ABSTAIN_TEXT : c.answer?.headline}</span>
                </summary>
                <AnswerCard card={c} />
              </details>
            ))}
          </section>
        )}
      </main>

      <footer className="dock">
        {panelOpen ? (
          <TranscriptPanel
            state={state}
            pill={pill}
            fixtures={fixtures}
            speed={speed}
            setSpeed={setSpeed}
            disabled={!reachable}
            onReplay={(id) => act(backend.current.replay(id, speed))}
            onClose={() => setPanelOpen(false)}
          />
        ) : (
          <div className="bar">
            {pill}
            <AskBar disabled={!reachable} onAsk={(q) => act(backend.current.ask(q))} />
          </div>
        )}
      </footer>
    </div>
  );
}

function LivePill(p: { state: State; panelOpen: boolean; onToggle: () => void; onStop: () => void }) {
  const running = p.state.source !== "idle";
  return (
    <div className="pill">
      <span className={`dots ${running ? "on" : ""}`} aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      {/* SPEC §8: a visible indicator whenever a source runs. */}
      {running && <span className="pill-label">{p.state.source === "live" ? "Capturing" : "Replaying"}</span>}
      <button className="icon" aria-label={p.panelOpen ? "Hide transcript" : "Show transcript"} onClick={p.onToggle}>
        {p.panelOpen ? <ChevronDown /> : <ChevronUp />}
      </button>
      <button className="icon stop" aria-label="Stop" title="Stop" disabled={!running} onClick={p.onStop}>
        <span />
      </button>
    </div>
  );
}

function AskBar({ disabled, onAsk }: { disabled: boolean; onAsk: (q: string) => void }) {
  const [q, setQ] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!q.trim()) return;
    onAsk(q.trim());
    setQ("");
  };
  return (
    <form className="ask" onSubmit={submit}>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask anything" disabled={disabled} />
    </form>
  );
}

function TranscriptPanel(p: {
  state: State;
  pill: ReactNode;
  fixtures: Fixture[];
  speed: Speed;
  setSpeed: (s: Speed) => void;
  disabled: boolean;
  onReplay: (id: string) => void;
  onClose: () => void;
}) {
  const [filter, setFilter] = useState<string | null>(null);
  const [menu, setMenu] = useState(false);
  const linesRef = useRef<HTMLDivElement>(null);
  const lines = p.state.transcript.filter((e) => !filter || e.text.toLowerCase().includes(filter.toLowerCase()));

  // Follow the newest line unless the user is searching.
  useEffect(() => {
    const el = linesRef.current;
    if (el && filter === null) el.scrollTop = el.scrollHeight;
  }, [p.state.transcript, filter]);

  return (
    <section className="panel" aria-label="Transcript">
      <header>
        <button className="icon" aria-label="Search transcript" onClick={() => setFilter(filter === null ? "" : null)}>
          <Search />
        </button>
        {filter !== null && (
          <input
            className="filter"
            autoFocus
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Search transcript"
          />
        )}
        <button className="icon minimize" aria-label="Minimize" onClick={p.onClose}>
          <Minus />
        </button>
      </header>
      <div className="lines" ref={linesRef}>
        {lines.length ? (
          lines.map((e) => (
            <p key={e.id} className={`line ${e.speaker === "me" ? "me" : "them"} ${e.is_final ? "" : "partial"}`}>
              <span className="who">{e.speaker}</span>
              {e.text}
            </p>
          ))
        ) : (
          <p className="muted center">{filter ? "No matching lines." : "The transcript appears here while a call runs."}</p>
        )}
      </div>
      <div className="consent">Always get consent when transcribing others.</div>
      <footer>
        {p.pill}
        <div className="source">
          <button className="picker" disabled={p.disabled} onClick={() => setMenu(!menu)} aria-expanded={menu}>
            Replay a call <ChevronDown />
          </button>
          {menu && (
            <div className="menu" role="menu">
              <button role="menuitem" disabled title="Coming in M3">
                Microphone + system audio (live)
                <small>Coming in M3</small>
              </button>
              <hr />
              {p.fixtures.length === 0 && <p className="muted">No fixtures found.</p>}
              {p.fixtures.map((f) => (
                <button
                  key={f.id}
                  role="menuitem"
                  onClick={() => {
                    setMenu(false);
                    p.onReplay(f.id);
                  }}
                >
                  {f.title}
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="speed" role="group" aria-label="Replay speed">
          {(["realtime", "fast"] as const).map((s) => (
            <button key={s} className={p.speed === s ? "on" : ""} aria-pressed={p.speed === s} onClick={() => p.setSpeed(s)}>
              {s === "realtime" ? "1x" : "fast"}
            </button>
          ))}
        </div>
      </footer>
    </section>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
