# Wingline v1: statement of intent

Confirmed by Michael on 2026-10-09 (interview before M0).

- **Outcome:** a working Wingline console on Michael's own Mac and Windows machines that listens to his real sales calls and shows cited answers (or "Not enough evidence") fast enough to use mid-call.
- **User:** Michael, as an SE at his next job. No demos, no other users in v1.
- **Why now:** ready before the next job starts; in use on real calls within weeks.
- **Success:** the TEST_PLAN v1 gate (accuracy >= 85%, 0 fabricated citations, abstention >= 90%, p50 first text <= 3.0s, p95 complete <= 5.0s), then the live M3 (Mac) and M4 (Windows) tests. The target company is unknown, so pointing Wingline at a new company's repos and docs must be easy and documented, not tuned to Coder.
- **Constraints:**
  - PRD, TEST_PLAN, and the CLAUDE.md rules (behavior, gates, license, privacy) are binding.
  - The SPEC.md stack is a Claude-written default, not a requirement. Simplify freely; log every deviation in docs/decisions.md.
  - Cloud STT and the Anthropic API on Michael's own keys. A local LLM must be a config change, not a code change. No security review expected.
  - Private GitHub repo, GitHub Actions CI on macOS and Windows.
- **Out of scope (v1):** demos and polish for others, building local providers, multi-user features, security/compliance review, public release (CLA and trademark checks come first), any employer material.
