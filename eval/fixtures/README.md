# Eval fixtures

Synthetic sales calls that drive `npm run eval` (TEST_PLAN §2, §3). Each file is one
call between a fictional prospect (`them`) and the SE (`me`), with labeled questions and
draft ground truth. Everything is written against the pinned seed corpus in
`seed/SEED_LOCK`. Use public material only, and fictional companies and people.

## Add a call

1. Create `eval/fixtures/<call-id>.json`, where `id` equals the file stem (`call-06-billing`).
   Format (TEST_PLAN §3):
   - `seed_lock`: the sha from `seed/SEED_LOCK`.
   - `events`: `{t, speaker: "me"|"them", text, is_final}`. Timestamps only go forward,
     about 3 to 15 s per utterance. A few `is_final: false` partials before their final are fine.
   - `labels.question_events`: `[{event_index, qid}]`, pointing at the final `them`
     utterance that carries the question. `labels.non_question_events` lists every other
     final `them` utterance (small talk, statements, rhetorical questions).
   - Both label lists hold only final (`is_final: true`) `them` lines. `me` lines and
     partials go in neither list, because the detector ignores them. Detection precision is
     measured over final `them` lines.
   - `questions`: `{qid, category, standalone_question, must_include, must_not_claim,
     evidence, notes, reviewed: false}`.
2. Write it like a real call: interruptions, vague wording ("does it do that?"), pronouns
   that point back, questions buried in statements, and one or two social or rhetorical
   questions ("Can you hear me okay?").
3. Use 8 to 14 questions per call. Across the set, aim for about 65% `answerable`, 15%
   `unanswerable`, 10% `false_premise` and 10% `conflict`. Don't make up a conflict. If
   the corpus has no real disagreement, use another category and say so.
4. `must_include` holds 1 to 3 short atomic facts, because the LLM judge checks facts, not
   wording, and never sees the corpus. If a feature is Premium-only, say so. `must_not_claim`
   lists plausible wrong answers.

## Evidence rules

- Never write ground truth from memory. Open the pinned files and cite the exact lines.
- `answerable`, `false_premise` and `conflict` need evidence. A `conflict` cites both sides.
- `unanswerable` has empty `must_include` and `evidence`. Search the corpus for the key
  terms and their synonyms, and record what you searched and what you found in `notes`.
- URI formats (SPEC §3):
  - Code or any repo file: `repo://coder@<sha>/<repo path>#L<a>-L<b>`
  - Docs: `doc://coder-docs/<path relative to docs/>#<heading-anchor>`. Also put the exact
    line range in `notes`, because doc URIs carry no lines.
- Doc anchors come from the indexer, so copy them from the index instead of guessing.
  Text before the first heading has no anchor:

  ```sh
  python -c "import sqlite3,sys; c=sqlite3.connect('data/wingline.db'); \
  [print(r) for r in c.execute('select start_line,end_line,uri from chunks where path=? order by start_line', (sys.argv[1],))]" \
  admin/networking/index.md
  ```

  Use the `uri` of the chunk whose line range contains your evidence.

## Review (human checkpoint)

Every question starts as `"reviewed": false`. Michael reviews the ground truth for each
question (the CLAUDE.md checkpoint after M1) and flips the flag to `true` when he signs
off, correcting facts as needed. Unreviewed questions are left out of the v1 gate
(TEST_PLAN §3).

## Validate

```sh
npm test    # or: uv run --directory services/backend pytest -q tests/test_fixtures.py
```

`services/backend/tests/test_fixtures.py` checks that each fixture parses, timestamps go
forward, event indexes are in range, labeled questions are final `them` utterances, qids
are unique and match the labels, both label lists hold only final `them` lines, categories
are valid, evidence follows the rules above, and URIs are well formed. When
`seed/corpus/coder` exists (`npm run seed`), it also checks that every `repo://` range is
inside its file and not blank, every `doc://` path exists, and every anchor matches a
heading. CI skips that part.
