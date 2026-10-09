// SPDX-License-Identifier: AGPL-3.0-or-later
// Mirrors services/backend/src/wingline/contracts.py (SPEC §3).
// The backend test suite fails if a field here drifts from the Pydantic models.

export interface TranscriptEvent {
  id: string;
  t_start: number;
  t_end: number;
  speaker: string; // v1 uses "me" and "them"
  text: string;
  is_final: boolean;
  source: "live" | "replay";
}

export interface Detection {
  id: string;
  trigger_event_ids: string[];
  kind: "technical_question" | "buying_signal" | "other";
  question_text: string;
  detected_at: number;
}

export interface Citation {
  chunk_id: string;
  uri: string;
  quote?: string | null;
}

export interface Timings {
  stt_final_ms?: number | null;
  detect_ms: number;
  retrieve_ms: number;
  llm_first_token_ms: number;
  llm_total_ms: number;
  total_ms: number;
}

export interface Answer {
  detection_id: string;
  status: "answered" | "abstained";
  headline: string;
  bullets: string[];
  citations: Citation[];
  confidence: "high" | "medium" | "low";
  follow_up_question?: string | null;
  timings: Timings;
}
