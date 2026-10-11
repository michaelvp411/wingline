// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure console state: merges server messages, formats citations. No React, no I/O,
// type-only imports, so `node --test` can run it directly (test/model.test.ts).
import type { Answer, TranscriptEvent } from "./contracts";
import type { IndexStatus, ServerMessage, SourceState } from "./protocol";

/** One detected question and its (possibly still streaming) answer. */
export interface Card {
  id: string; // detection_id
  question: string;
  answer?: Answer;
  final: boolean;
}

export interface State {
  source: SourceState;
  transcript: TranscriptEvent[]; // oldest first
  cards: Card[]; // oldest first; the last one is the current answer card
}

export const initialState: State = { source: "idle", transcript: [], cards: [] };

const MAX_LINES = 300;
const MAX_CARDS = 10; // current card plus a short history (PRD F11)

function upsert<T>(list: T[], key: (x: T) => boolean, update: (old?: T) => T): T[] {
  const i = list.findIndex(key);
  if (i < 0) return [...list, update()];
  const next = list.slice();
  next[i] = update(list[i]);
  return next;
}

function upsertCard(cards: Card[], id: string, update: (c: Card) => Card): Card[] {
  const blank: Card = { id, question: "", final: false };
  return upsert(cards, (c) => c.id === id, (c) => update(c ?? blank)).slice(-MAX_CARDS);
}

export function reduce(s: State, m: ServerMessage): State {
  switch (m.type) {
    case "status": {
      // A new run starts with an empty transcript; answer history is kept.
      const starting = s.source === "idle" && m.state !== "idle";
      return { ...s, source: m.state, transcript: starting ? [] : s.transcript };
    }
    case "transcript": {
      // Partials and their final share an id, so the final replaces the partial in place.
      // ponytail: live STT must reuse the partial's id for its final (M3 contract item 5); if a provider
      // can't, match the speaker's in-flight partial instead (one per speaker stream).
      const transcript = upsert(s.transcript, (e) => e.id === m.event.id, () => m.event);
      return { ...s, transcript: transcript.slice(-MAX_LINES) };
    }
    case "detection":
      return { ...s, cards: upsertCard(s.cards, m.detection.id, (c) => ({ ...c, question: m.detection.question_text })) };
    case "answer":
      return {
        ...s,
        cards: upsertCard(s.cards, m.answer.detection_id, (c) =>
          // A late partial must not overwrite the final answer.
          c.final && !m.final ? c : { ...c, answer: m.answer, final: m.final },
        ),
      };
    case "error":
      return s; // shown as a notice by the UI, not stored
  }
}

/** repo://name@sha/path#L3-L9 -> path:3-9, doc://source/path#heading -> path#heading. */
export function citeLabel(uri: string): string {
  const repo = /^repo:\/\/[^/]+\/(.+?)(?:#L(\d+)(?:-L(\d+))?)?$/.exec(uri);
  if (repo) {
    const [, path, a, b] = repo;
    return a ? `${path}:${a}${b && b !== a ? `-${b}` : ""}` : path;
  }
  const doc = /^doc:\/\/[^/]+\/(.+)$/.exec(uri);
  return doc ? doc[1] : uri;
}

// ponytail: keyword sniffing, since SPEC §3 Answer has no conflict field; switch to a
// backend flag if the answer service starts phrasing conflicts differently.
export function isConflict(a: Answer): boolean {
  return a.status === "answered" && /\b(conflict|disagree)/i.test([a.headline, ...a.bullets].join(" "));
}

/** "Index as of 1a2b3c4 · Oct 10" (several sources: name + sha each, oldest date). */
export function indexLabel(status: IndexStatus): string {
  const { sources } = status;
  if (!sources.length) return "Not indexed yet";
  const shas =
    sources.length === 1 ? sources[0].sha.slice(0, 7) : sources.map((s) => `${s.name} ${s.sha.slice(0, 7)}`).join(", ");
  const oldest = sources.map((s) => s.indexed_at).sort()[0];
  const date = new Date(oldest).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return `Index as of ${shas} · ${date}`;
}
