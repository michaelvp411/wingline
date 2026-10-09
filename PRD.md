# Trolla: Product Requirements (v0)

Name changed from "Wingline" to "Trolla" on 2026-10-09. The earlier preliminary web and USPTO check covered "Wingline" only; "Trolla" has not been checked. Get an attorney clearance search before any public release.
Owner: Michael Patterson. Date: 2026-10-08. Status: ready for build.

## 1. Problem

Technical sales engineers get questions on live calls that they cannot answer on the spot, and they often don't know which discovery question to ask next. Answers go out in a follow-up email days later, which slows deals and costs credibility. The knowledge to answer exists (source code, docs, API specs, release notes), but nobody can search it fast enough mid-call.

## 2. User

Deeply technical SEs at software companies with complex products. Not reps, not support agents, not all of sales. The SE is the only user in v1. They are on a call, partly distracted, and glancing at a second window.

## 3. Product in one paragraph

A self-hostable desktop console that listens to the SE's call audio, produces a live transcript, detects when a technical question is asked, retrieves evidence from the company's own repos and docs, and shows a short answer with a citation and a confidence level, fast enough to use mid-call. When evidence is weak it says so instead of guessing.

## 4. Core loop

1. Capture call audio on the SE's machine (mic plus system audio). No bot joins the call.
2. Stream audio to speech-to-text and get speaker-tagged transcript lines.
3. Detect a technical question or a buying signal in the latest utterances.
4. Retrieve evidence from the indexed code and docs.
5. Generate a short answer that cites only retrieved evidence, with a confidence level.
6. Show it in a glanceable side console. Optionally suggest one follow-up discovery question.

## 5. Goals and non-goals

Goals (v1):
- Technically correct, cited answers to product questions during a live call.
- Low latency: usable mid-conversation.
- Self-hostable and open source (AGPL-3.0), runs on Mac and Windows.
- A repeatable, seeded way to test accuracy and latency without a live call.

Non-goals (v1): rep coaching, CRM sync, call summaries or recording storage, support-agent use cases, mobile, multi-user admin consoles, bot-based capture, a Zoom/Meet/Teams plugin.

## 6. Functional requirements

- F1. Capture system audio and microphone on macOS and Windows. Label the microphone as "me" and system audio as "them".
- F2. Stream audio to a speech-to-text provider through a swappable interface. Emit partial and final transcript events in one provider-neutral format (see SPEC).
- F3. Detect questions and buying signals from "them" utterances. Ignore the SE's own statements.
- F4. Ingest and index git repositories and documentation sets, refreshable on demand and on a schedule or commit hook. Respect per-source include/exclude rules.
- F5. Answer from retrieved evidence only. Every answer shows at least one citation (file path with line range, or doc page with heading). An answer with no valid citation is not shown as an answer.
- F6. Show a confidence level (high, medium, low). Below a configured threshold, show "Not enough evidence. Verify with engineering" instead of an answer.
- F7. Answers are short: a headline of at most two lines plus up to three supporting bullets.
- F8. Optionally propose one follow-up discovery question per detected question. Secondary to answers and not part of the accuracy gate.
- F9. Replay mode: feed a recorded or synthetic transcript through the identical pipeline for testing and demos, on both OSes, with no audio hardware.
- F10. The LLM and speech-to-text providers are each swappable behind an interface, so local or self-hosted models can replace cloud APIs later.
- F11. Console shows the rolling transcript, the current answer card, and a short history of previous answers. Always-on-top option.

## 7. Non-functional requirements

- Latency: answer complete on screen within 5 seconds (p95) of the end of the question. First visible text within 3 seconds (p50). Budget per stage in SPEC.
- Accuracy: at least 85% of answerable technical questions answered correctly with a valid citation on the seeded test set. Zero fabricated citations. See TEST_PLAN for the full metric set.
- Privacy: no telemetry. Indexes and transcripts stay on infrastructure the customer controls. In v1 the transcribed audio goes to a cloud STT provider and the question plus retrieved snippets go to a cloud LLM. This is documented plainly. "Fully self-hosted" is true only after local providers are added.
- Platforms: macOS first, then Windows. Same codebase.
- License: AGPL-3.0. SPDX headers in source files.

## 8. Success metrics

Primary: percent of technical questions answered correctly with citation (target 85%), and time from end of question to answer on screen (target p95 under 5s). Both measured by the eval harness on the seeded fixtures, then re-measured on live audio. These starting numbers get tuned after the first eval run.

## 9. Risks and open questions

- Retrieval quality is the product. Code and docs go stale and contradict each other. The eval set includes conflicting-source and unanswerable questions on purpose.
- A wrong confident answer is worse than no answer. Abstention behavior is a hard requirement, not polish.
- OS audio capture differs on Mac and Windows and needs OS permissions and code signing. Expect iteration on real machines.
- Speaker separation is only "me" versus "them". Several prospects talking at once are one speaker in v1.
- Recording-consent laws vary by state and country. The app captures other people's audio. Add a visible "capturing" indicator and a README note. Not legal advice.
- AGPL: dependency licenses must be compatible. If you may want a commercial license later, contributor agreements (CLA) must exist from the first outside contribution. Decide before opening the repo to contributors.
- The seed company (Coder) is a placeholder with a public repo and docs. Use only public material and synthetic calls. No internal or customer material from any employer.

## 10. Out of scope for v1, candidates for later

Zoom RTMS and Vexa-bot transcript adapters, local Whisper and local LLM providers, multi-speaker diarization, CRM and call-note export, team knowledge-base management UI.
