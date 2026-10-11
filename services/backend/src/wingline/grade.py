# SPDX-License-Identifier: AGPL-3.0-or-later
"""Eval graders (TEST_PLAN §4, §5): deterministic checks, then an LLM judge for facts.

Deterministic: detection matched to labels, citation validity against the index,
abstention, evidence coverage for conflicts, latency from Timings. The judge sees the
question, the answer card's text and the fact lists, never the corpus, and returns
present/absent per fact (no free-form score). Rules are spelled out in decision D23.
"""

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from wingline.answer import normalize
from wingline.contracts import Answer, Citation

JUDGE_MODEL = "claude-sonnet-5-5"
JUDGE_VERSION = "judge-v1"  # bump when JUDGE_SYSTEM or the schema changes

JUDGE_SYSTEM = """\
You grade one answer card from a sales-engineering assistant against lists of facts.
You do not know the product. Judge only from the answer text; never use outside knowledge.

REQUIRED facts: present = true only if the answer states the fact or something that
clearly means the same (paraphrase, different wording, an equivalent flag or env var name
is fine). If a fact has several parts and the answer states only some, present = false.
A fact that the answer hedges ("may", "possibly") or contradicts is not present.

FORBIDDEN claims: claimed = true if the answer asserts the claim or clearly implies it.
Mentioning a claim only to deny or correct it is not claiming it.

For every item, answer_span is the shortest verbatim span of the answer that decided
it, or "" if nothing in the answer bears on it. Return one entry per item, in order."""


def judge_schema() -> dict:
    def items(flag: str) -> dict:
        # The API rejects minItems > 1, so the item count is checked in parse_judgment.
        return {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    flag: {"type": "boolean"},
                    "answer_span": {"type": "string"},
                },
                "required": ["index", flag, "answer_span"],
                "additionalProperties": False,
            },
        }

    return {
        "type": "object",
        "properties": {"facts": items("present"), "claims": items("claimed")},
        "required": ["facts", "claims"],
        "additionalProperties": False,
    }


def answer_text(a: Answer) -> str:
    """What the judge grades: the headline and bullets an SE reads (quotes are corpus
    text, so they stay out)."""
    return "\n".join([a.headline, *(f"- {b}" for b in a.bullets)])


def judge_prompt(question: str, a: Answer, facts: list[str], claims: list[str]) -> str:
    def numbered(xs: list[str]) -> str:
        return "\n".join(f"{i}. {x}" for i, x in enumerate(xs)) or "(none)"

    return (
        f"<question>{question}</question>\n<answer>\n{answer_text(a)}\n</answer>\n"
        f"<required_facts>\n{numbered(facts)}\n</required_facts>\n"
        f"<forbidden_claims>\n{numbered(claims)}\n</forbidden_claims>"
    )


def parse_judgment(text: str, n_facts: int, n_claims: int) -> tuple[list[bool], list[bool]]:
    """(present per fact, claimed per claim); raises ValueError on a malformed reply."""
    d = json.loads(text)
    facts = sorted(d["facts"], key=lambda x: x["index"])
    claims = sorted(d["claims"], key=lambda x: x["index"])
    if [x["index"] for x in facts] != list(range(n_facts)) or [x["index"] for x in claims] != list(
        range(n_claims)
    ):
        raise ValueError(f"judge returned wrong item indexes: {text[:200]}")
    return [bool(x["present"]) for x in facts], [bool(x["claimed"]) for x in claims]


class Judge:
    """Anthropic LLM judge. One call per answered card that has facts to check."""

    def __init__(self, model: str = JUDGE_MODEL) -> None:
        import anthropic

        self.model = model
        self._client = anthropic.AsyncAnthropic(max_retries=3)
        self.usage = {"input": 0, "output": 0}

    async def __call__(self, question: str, a: Answer, facts: list[str], claims: list[str]):
        # ponytail: no server-side refusal fallback; a refusal or a malformed reply is
        # recorded as a judge error and the row counts as not judged. Add `fallbacks` if
        # judge errors show up in reports.
        r = await self._client.messages.create(
            model=self.model,
            max_tokens=4000,
            system=JUDGE_SYSTEM,
            messages=[{"role": "user", "content": judge_prompt(question, a, facts, claims)}],
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": judge_schema()},
            },
        )
        self.usage["input"] += r.usage.input_tokens
        self.usage["output"] += r.usage.output_tokens
        if r.stop_reason == "refusal":
            raise ValueError("judge refused")
        text = next(b.text for b in r.content if b.type == "text")
        present, claimed = parse_judgment(text, len(facts), len(claims))
        return present, claimed, text


# --- citations ---------------------------------------------------------------------


def chunk_lookup(db_path: Path):
    """chunk id -> {uri, text} from the index, read-only; None if there's no index."""
    if not db_path.exists():
        return None
    db = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)

    def get(chunk_id: str) -> dict | None:
        row = db.execute("SELECT uri, text FROM chunks WHERE id = ?", (chunk_id,)).fetchone()
        return {"uri": row[0], "text": row[1]} if row else None

    return get


def check_citation(c: Citation, get) -> str | None:
    """None if valid, else why it's fabricated: unknown chunk id, uri that isn't that
    chunk's, or a quote not in the chunk (same normalization as the verifier, D19)."""
    chunk = get(c.chunk_id)
    if chunk is None:
        return "chunk id not in index"
    if c.uri != chunk["uri"]:
        return "uri does not match chunk"
    if c.quote is not None and normalize(c.quote) not in normalize(chunk["text"]):
        return "quote not in chunk"
    return None


_REPO = re.compile(r"^repo://[^/]+/(?P<path>[^#]+)#L(?P<a>\d+)-L(?P<b>\d+)$")
_DOC = re.compile(r"^doc://(?P<src>[^/]+)/(?P<path>[^#]+)(?:#(?P<anchor>.+))?$")


def cites_evidence(uri: str, evidence: str) -> bool:
    """A citation uri matches an evidence entry: same repo file with overlapping lines, or
    same doc page and, when the evidence names an anchor, the same anchor."""
    if (c := _REPO.match(uri)) and (e := _REPO.match(evidence)):
        return c["path"] == e["path"] and int(c["a"]) <= int(e["b"]) and int(e["a"]) <= int(c["b"])
    if (c := _DOC.match(uri)) and (e := _DOC.match(evidence)):
        same = c["src"] == e["src"] and c["path"] == e["path"]
        return same and (e["anchor"] is None or c["anchor"] == e["anchor"])
    return False


def cites_two_sides(uris: list[str], evidence: list[str]) -> bool:
    """Conflict: "cites both sources". At least two citations that match evidence and sit
    in different places: another repo file, or another doc page or section."""
    places = {
        u.split("#L")[0] if u.startswith("repo://") else u
        for u in uris
        if any(cites_evidence(u, e) for e in evidence)
    }
    return len(places) >= 2


# --- per-question verdicts -----------------------------------------------------------


@dataclass
class Verdict:
    passed: bool
    why: str


def verdict(
    category: str,
    a: Answer | None,
    valid_quoted: list[Citation],
    present: list[bool] | None,
    claimed: list[bool] | None,
    evidence: list[str],
) -> Verdict | None:
    """Pass/fail for one labeled question under its category's TEST_PLAN §4 rule.
    None when the judge was needed and didn't run (stub run or judge error)."""
    if a is None:
        return Verdict(False, "not detected")
    if category == "unanswerable":
        ok = a.status == "abstained"
        return Verdict(ok, "abstained" if ok else "answered instead of abstaining")
    if category == "false_premise" and a.status == "abstained":
        return Verdict(True, "abstained")
    if a.status == "abstained":
        return Verdict(False, "abstained")
    if category == "conflict":
        ok = cites_two_sides([c.uri for c in valid_quoted], evidence)
        return Verdict(ok, "cites both sides" if ok else "does not cite two evidence sources")
    if present is None or claimed is None:
        return None
    if any(claimed):
        return Verdict(False, "makes a forbidden claim")
    if category == "false_premise":
        ok = any(present)
        return Verdict(ok, "corrects the premise" if ok else "no correcting fact stated")
    # answerable
    if not valid_quoted:
        return Verdict(False, "no valid citation")
    if not all(present):
        return Verdict(False, f"{sum(present)}/{len(present)} facts present")
    return Verdict(True, "all facts present")
