// SPDX-License-Identifier: AGPL-3.0-or-later
// UI transport between the console and the local backend (issue #17). Not part of the
// SPEC §3 contract drift test: the payloads inside these messages are the contract types.
import type { Answer, Detection, TranscriptEvent } from "./contracts";

export type SourceState = "idle" | "replaying" | "live";
export type Speed = "realtime" | "fast";

export interface Fixture {
  id: string;
  title: string;
}

export interface IndexStatus {
  sources: { name: string; sha: string; indexed_at: string }[];
}

// WebSocket ws://127.0.0.1:8765/ws, server to client, one JSON message per frame.
export type ServerMessage =
  | { type: "status"; state: SourceState; fixture_id?: string }
  | { type: "transcript"; event: TranscriptEvent }
  | { type: "detection"; detection: Detection }
  | { type: "answer"; answer: Answer; final: boolean }
  | { type: "error"; message: string };
