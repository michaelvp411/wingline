# SPDX-License-Identifier: AGPL-3.0-or-later
"""Streamed structured answers as tagged lines (SPEC §6, decision D18).

The model writes one field per line, headline first, so the console can show the
headline the moment its line ends. Plain tagged lines work the same on Claude and on
small local models behind the OpenAI-compatible adapter, need no partial-JSON parser,
and keep quotes verbatim (no JSON escaping) for the verifier. A malformed line is
dropped, which at worst costs a citation, and zero valid citations already means abstain.
"""

from collections.abc import AsyncIterator

FIELDS = ("HEADLINE", "BULLET", "CITE", "EVIDENCE", "CONFLICT", "FOLLOWUP")

# Paste into the answer system prompt. The answer service owns the rest of the prompt.
FORMAT_INSTRUCTIONS = """\
Reply with lines only, no other text and no markdown. Each line starts with a tag, in this order:
HEADLINE: the direct answer in one or two short sentences
EVIDENCE: strong, partial, weak, or none (how well the chunks support the headline)
BULLET: one short supporting sentence (0 to 3 BULLET lines)
CITE: <chunk_id> | <exact quote of at most 15 words, copied character for character from that chunk>
CONFLICT: only if chunks disagree on the answer: what they disagree on, in one sentence
FOLLOWUP: optional: one short discovery question the sales engineer could ask next
Give 1 to 3 CITE lines, one per chunk you relied on; on a CONFLICT, cite both sides.
Write nothing after the last line."""


def parse_line(line: str) -> tuple[str, str] | None:
    """('headline', 'text') for a tagged line, None for anything else.

    Tolerates the decorations small models add: leading '-', '*', '#', bold tags.
    """
    s = line.strip().lstrip("-*# ").replace("**", "")
    tag, sep, value = s.partition(":")
    if not sep or tag.strip().upper() not in FIELDS:
        return None
    return tag.strip().lower(), value.strip()


async def fields(stream: AsyncIterator[str]) -> AsyncIterator[tuple[str, str]]:
    """Turn an LLM text stream into (field, value) pairs, each as soon as its line ends."""
    buf = ""
    async for piece in stream:
        buf += piece
        *lines, buf = buf.split("\n")
        for line in lines:
            if f := parse_line(line):
                yield f
    if f := parse_line(buf):
        yield f


def split_cite(value: str) -> tuple[str, str | None]:
    """'abc123 | some quote' -> ('abc123', 'some quote'); quote is None if absent."""
    chunk_id, sep, quote = value.partition("|")
    return chunk_id.strip().strip("[]`"), (quote.strip() or None) if sep else None
