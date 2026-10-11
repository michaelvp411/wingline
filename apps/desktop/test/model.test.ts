// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from "node:assert/strict";
import { test } from "node:test";
import type { Answer, TranscriptEvent } from "../src/contracts.ts";
import { citeLabel, indexLabel, initialState, isConflict, reduce } from "../src/model.ts";

const ev = (id: string, text: string, is_final: boolean, speaker = "them"): TranscriptEvent => ({
  id, t_start: 0, t_end: 1, speaker, text, is_final, source: "replay",
});
const timings = { detect_ms: 0, retrieve_ms: 0, llm_first_token_ms: 0, llm_total_ms: 0, total_ms: 0 };
const ans = (headline: string, extra: Partial<Answer> = {}): Answer => ({
  detection_id: "d1", status: "answered", headline, bullets: [], citations: [], confidence: "high", timings, ...extra,
});

test("a final transcript event replaces its partial in place", () => {
  let s = reduce(initialState, { type: "transcript", event: ev("u1", "does it", false) });
  s = reduce(s, { type: "transcript", event: ev("u2", "hello", true) });
  s = reduce(s, { type: "transcript", event: ev("u1", "does it support OIDC?", true) });
  assert.deepEqual(s.transcript.map((e) => [e.id, e.text, e.is_final]), [
    ["u1", "does it support OIDC?", true],
    ["u2", "hello", true],
  ]);
});

test("live: interleaved speakers' partials update in place until each final lands", () => {
  let s = reduce(initialState, { type: "transcript", event: ev("t1", "does", false) });
  s = reduce(s, { type: "transcript", event: ev("m1", "mm", false, "me") });
  s = reduce(s, { type: "transcript", event: ev("t1", "does it support", false) });
  s = reduce(s, { type: "transcript", event: ev("m1", "mm-hm.", true, "me") });
  s = reduce(s, { type: "transcript", event: ev("t1", "does it support OIDC?", true) });
  s = reduce(s, { type: "transcript", event: ev("t2", "and", false) });
  assert.deepEqual(s.transcript.map((e) => [e.speaker, e.text, e.is_final]), [
    ["them", "does it support OIDC?", true],
    ["me", "mm-hm.", true],
    ["them", "and", false],
  ]);
});

test("starting a run clears the transcript but keeps answer history", () => {
  let s = reduce(initialState, { type: "transcript", event: ev("u1", "old", true) });
  s = reduce(s, { type: "answer", answer: ans("old answer"), final: true });
  s = reduce(s, { type: "status", state: "replaying", fixture_id: "call-01" });
  assert.equal(s.transcript.length, 0);
  assert.equal(s.cards.length, 1);
});

test("answers merge by detection id; the final wins over a late partial", () => {
  let s = reduce(initialState, {
    type: "detection",
    detection: { id: "d1", trigger_event_ids: [], kind: "technical_question", question_text: "Q?", detected_at: 1 },
  });
  s = reduce(s, { type: "answer", answer: ans("Yes"), final: false });
  s = reduce(s, { type: "answer", answer: ans("Yes, with OIDC."), final: true });
  s = reduce(s, { type: "answer", answer: ans("Ye"), final: false });
  assert.equal(s.cards.length, 1);
  assert.equal(s.cards[0].question, "Q?");
  assert.equal(s.cards[0].answer?.headline, "Yes, with OIDC.");
  assert.equal(s.cards[0].final, true);
});

test("history is capped", () => {
  let s = initialState;
  for (let i = 0; i < 15; i++) s = reduce(s, { type: "answer", answer: ans("a", { detection_id: `d${i}` }), final: true });
  assert.equal(s.cards.length, 10);
  assert.equal(s.cards.at(-1)?.id, "d14");
});

test("citation labels", () => {
  assert.equal(citeLabel("repo://coder@abc123/coderd/oidc.go#L10-L42"), "coderd/oidc.go:10-42");
  assert.equal(citeLabel("repo://coder@abc123/a.go#L7-L7"), "a.go:7");
  assert.equal(citeLabel("doc://docs/admin/auth.md#openid-connect"), "admin/auth.md#openid-connect");
  assert.equal(citeLabel("https://example.com/x"), "https://example.com/x");
});

test("conflict detection and index label", () => {
  assert.equal(isConflict(ans("The sources conflict on the timeout.")), true);
  assert.equal(isConflict(ans("Yes.")), false);
  assert.equal(isConflict(ans("conflict", { status: "abstained" })), false);
  assert.match(indexLabel({ sources: [{ name: "coder", sha: "1a2b3c4d5e", indexed_at: "2026-10-01T12:00:00Z" }] }), /^Index as of 1a2b3c4 · /);
  assert.equal(indexLabel({ sources: [] }), "Not indexed yet");
});
