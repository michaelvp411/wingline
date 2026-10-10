// SPDX-License-Identifier: AGPL-3.0-or-later
// The answer card (PRD F5-F8, SPEC §6): headline first, up to 3 bullets, cited sources, confidence.
import { useState } from "react";
import type { Citation } from "./contracts";
import { type Card, citeLabel, isConflict } from "./model";
import { Close } from "./icons";

export const ABSTAIN_TEXT = "Not enough evidence. Verify with engineering";

export function AnswerCard({ card }: { card: Card }) {
  const [open, setOpen] = useState<Citation | null>(null);
  const a = card.answer;
  if (!a) {
    return (
      <article className="card">
        <p className="question">{card.question}</p>
        <h1 className="headline pending">Looking it up…</h1>
      </article>
    );
  }
  const abstained = a.status === "abstained";
  const conflict = isConflict(a);
  const streaming = !card.final;

  return (
    <article className={`card ${a.status}`} aria-busy={streaming}>
      {card.question && <p className="question">{card.question}</p>}
      <h1 className="headline" title={abstained ? undefined : a.headline}>
        {abstained ? ABSTAIN_TEXT : a.headline}
        {streaming && <span className="caret" />}
      </h1>
      {!abstained && a.bullets.length > 0 && (
        <ul className="bullets">
          {a.bullets.slice(0, 3).map((b, i) => (
            <li key={i}>{b}</li>
          ))}
        </ul>
      )}
      {conflict && (
        <div className="conflict">
          {a.citations.map((c) => (
            <blockquote key={c.chunk_id}>
              <p>{c.quote || "(no excerpt)"}</p>
              <cite>{citeLabel(c.uri)}</cite>
            </blockquote>
          ))}
        </div>
      )}
      {(a.citations.length > 0 || card.final) && (
        <div className="meta">
          {a.citations.length > 0 && (
            <span className="meta-label">{abstained ? "Closest sources" : conflict ? "Both sources" : "Sources"}</span>
          )}
          {a.citations.map((c) => (
            <button
              key={c.chunk_id}
              className={`chip cite ${open === c ? "on" : ""}`}
              title={c.uri}
              onClick={() => setOpen(open === c ? null : c)}
            >
              {citeLabel(c.uri)}
            </button>
          ))}
          {card.final && <span className={`badge ${a.confidence}`}>{a.confidence}</span>}
        </div>
      )}
      {open && (
        <div className="popover" role="dialog" aria-label="Citation">
          <button className="icon close" aria-label="Close" onClick={() => setOpen(null)}>
            <Close />
          </button>
          {open.quote ? <blockquote>{open.quote}</blockquote> : <p className="muted">No excerpt for this source.</p>}
          <code>{open.uri}</code>
        </div>
      )}
      {a.follow_up_question && <p className="followup">Ask next: {a.follow_up_question}</p>}
    </article>
  );
}
