// SPDX-License-Identifier: AGPL-3.0-or-later
// In-browser stand-in for the backend, used with ?mock=1 or when the backend has no /fixtures yet.
// Everything here is sample text about a fictional product, not facts from the indexed corpus.
// ponytail: scaffolding for UI work without a backend or audio (?mock=1: replay, ask, a fake live session);
// delete it and its import in main.tsx once the real backend and capture are easy enough to run for UI work.
import type { Answer, Citation } from "./contracts";
import type { Backend } from "./backend";
import type { Capture, CaptureState } from "./live";
import type { ServerMessage, Speed } from "./protocol";

const FIXTURE = { id: "mock-sso-airgap", title: "Mock: SSO and air-gapped install" };

const timings = { detect_ms: 0, retrieve_ms: 0, llm_first_token_ms: 0, llm_total_ms: 0, total_ms: 0 };
const cite = (path: string, lines: string, quote: string): Citation => ({
  chunk_id: `sample-${path}-${lines}`,
  uri: `repo://sample@0000000/${path}#${lines}`,
  quote,
});
const answer = (detection_id: string, a: Partial<Answer>): Answer => ({
  detection_id,
  status: "answered",
  headline: "",
  bullets: [],
  citations: [],
  confidence: "high",
  timings,
  ...a,
});

let n = 0;
const line = (t: number, speaker: string, text: string, is_final = true, id = `mock-u${++n}`, source = "replay") => ({
  t,
  msg: {
    type: "transcript",
    event: { id, t_start: t, t_end: t + 2, speaker, text, is_final, source },
  } as ServerMessage,
});
const live = (t: number, speaker: string, text: string, is_final: boolean, id: string) => line(t, speaker, text, is_final, id, "live");
const at = (t: number, msg: ServerMessage) => ({ t, msg });
const detect = (t: number, id: string, question_text: string) =>
  at(t, { type: "detection", detection: { id, trigger_event_ids: [], kind: "technical_question", question_text, detected_at: t } });

const SSO = answer("mock-d1", {
  headline: "Yes. Sample answer: single sign-on works with any standard OIDC identity provider.",
  bullets: ["Configure an issuer URL, client ID and client secret.", "Users are created on first sign-in."],
  citations: [
    cite("docs/sample.md", "L1-L5", "Sign in with any OpenID Connect provider."),
    cite("docs/sample-config.md", "L10-L18", "oidc.issuer_url: the provider's issuer URL"),
  ],
  follow_up_question: "Which identity provider do your engineers use today?",
});
const AIRGAP_HEAD = "Yes. Sample answer: offline installs pull images from a mirrored internal registry.";
const AIRGAP = answer("mock-d2", {
  headline: AIRGAP_HEAD,
  bullets: [
    "Mirror the release images into your registry first.",
    "Point the installer at the mirror instead of the public registry.",
    "Telemetry and update checks can be switched off.",
  ],
  citations: [cite("docs/sample-offline.md", "L20-L42", "Mirror the images to a registry you control.")],
  confidence: "medium",
});

const SCRIPT = [
  at(0, { type: "status", state: "replaying", fixture_id: FIXTURE.id }),
  line(0.5, "me", "Thanks for making the time. Where would you like to start?"),
  line(3, "them", "We run everything behind our own identity provider, so", false, "mock-q1"),
  line(5, "them", "We run everything behind our own identity provider, so does it support single sign-on with OIDC?", true, "mock-q1"),
  detect(5.6, "mock-d1", "Does it support single sign-on with OIDC?"),
  at(6.4, { type: "answer", answer: { ...SSO, bullets: [], citations: [], follow_up_question: null }, final: false }),
  at(7.4, { type: "answer", answer: SSO, final: true }),
  line(9, "me", "Good question, let me pull that up for you."),
  line(11, "them", "And can we install it with no", false, "mock-q2"),
  line(13, "them", "And can we install it with no internet access at all, fully air-gapped?", true, "mock-q2"),
  detect(13.6, "mock-d2", "Can it be installed fully air-gapped, with no internet access?"),
  at(14.4, { type: "answer", answer: answer("mock-d2", { headline: AIRGAP_HEAD.slice(0, 40) }), final: false }),
  at(15.2, { type: "answer", answer: { ...AIRGAP, bullets: AIRGAP.bullets.slice(0, 1), citations: [] }, final: false }),
  at(16.4, { type: "answer", answer: AIRGAP, final: true }),
  line(19, "them", "What's your support response SLA for the self-hosted edition?"),
  detect(19.6, "mock-d3", "What is the support response SLA for the self-hosted edition?"),
  at(21, {
    type: "answer",
    answer: answer("mock-d3", {
      status: "abstained",
      confidence: "low",
      citations: [cite("docs/sample-support.md", "L3-L9", "Contact support through the portal."), cite("docs/sample-pricing.md", "L1-L4", "")],
    }),
    final: true,
  }),
  line(24, "them", "Your guide and the config file disagree on the default session timeout. Which is right?"),
  detect(24.6, "mock-d4", "What is the default session timeout?"),
  at(26, {
    type: "answer",
    answer: answer("mock-d4", {
      headline: "The sources conflict on the default session timeout.",
      bullets: ["The sample guide says sessions last 24 hours.", "The sample config default is 8 hours."],
      citations: [
        cite("docs/sample-guide.md", "L12-L14", "Sessions expire after 24 hours."),
        cite("config/sample.yaml", "L30-L31", "session_timeout: 8h"),
      ],
      confidence: "low",
    }),
    final: true,
  }),
  at(28, { type: "status", state: "idle" }),
];

// A short live session: partials grow in place until their final lands.
const LIVE_SCRIPT = [
  at(0, { type: "status", state: "live" }),
  live(1, "me", "Hi, can you", false, "mock-l1"),
  live(1.8, "me", "Hi, can you hear me okay?", true, "mock-l1"),
  live(3, "them", "Yes. Quick one", false, "mock-l2"),
  live(3.8, "them", "Yes. Quick one before we start, does it", false, "mock-l2"),
  live(4.8, "them", "Yes. Quick one before we start, does it support single sign-on with OIDC?", true, "mock-l2"),
  detect(5.4, "mock-ld1", "Does it support single sign-on with OIDC?"),
  at(6.2, { type: "answer", answer: { ...SSO, detection_id: "mock-ld1", bullets: [], citations: [] }, final: false }),
  at(7, { type: "answer", answer: { ...SSO, detection_id: "mock-ld1" }, final: true }),
  live(9, "me", "It does, let me show", false, "mock-l3"),
  live(10, "me", "It does, let me show you the setup page.", true, "mock-l3"),
];

/** Fake audio capture for mock mode: fake devices and wobbling levels, no audio. */
export function createMockCapture(): Capture {
  const listeners = new Set<(s: CaptureState) => void>();
  let timer: ReturnType<typeof setInterval> | undefined;
  const emit = (s: CaptureState) => listeners.forEach((l) => l(s));
  return {
    listDevices: async () => ({
      inputs: [
        { id: "mock-mic", name: "MacBook Pro Microphone (mock)", is_default: true },
        { id: "mock-usb", name: "USB Microphone (mock)", is_default: false },
      ],
      outputs: [{ id: "mock-system", name: "System audio (mock)", is_default: true }],
    }),
    start: async (c) => {
      clearInterval(timer);
      timer = setInterval(() => {
        const wobble = () => Math.random() * 0.7 + (Math.random() < 0.2 ? 0.3 : 0);
        emit({ capturing: true, me_level: c.mic ? wobble() : 0, them_level: c.system ? wobble() : 0, error: null });
      }, 100);
    },
    stop: async () => {
      clearInterval(timer);
      emit({ capturing: false, me_level: 0, them_level: 0, error: null });
    },
    onState(cb) {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
  };
}

export function createMock(): Backend {
  const listeners = new Set<(m: ServerMessage) => void>();
  let timers: ReturnType<typeof setTimeout>[] = [];
  const emit = (m: ServerMessage) => listeners.forEach((l) => l(m));
  const schedule = (steps: { t: number; msg: ServerMessage }[], scale: number) => {
    timers.forEach(clearTimeout);
    timers = steps.map((s) => setTimeout(() => emit(s.msg), s.t * 1000 * scale));
  };
  let asked = 0;

  return {
    fixtures: async () => [FIXTURE],
    indexStatus: async () => ({ sources: [{ name: "sample", sha: "mock0000", indexed_at: new Date().toISOString() }] }),
    replay: async (_id: string, speed: Speed) => schedule(SCRIPT, speed === "fast" ? 0.2 : 1),
    live: async () => schedule(LIVE_SCRIPT, 1),
    stop: async () => {
      timers.forEach(clearTimeout);
      emit({ type: "status", state: "idle" });
    },
    ask: async (question) => {
      const id = `mock-ask${++asked}`;
      emit({ type: "detection", detection: { id, trigger_event_ids: [], kind: "technical_question", question_text: question, detected_at: 0 } });
      const abstain = answer(id, { status: "abstained", confidence: "low", citations: [cite("docs/sample.md", "L1-L5", "")] });
      setTimeout(() => emit({ type: "answer", answer: abstain, final: true }), 900);
    },
    connect(onMessage, onUp) {
      listeners.add(onMessage);
      onUp(true);
      onMessage({ type: "status", state: "idle" });
      return () => listeners.delete(onMessage);
    },
  };
}
