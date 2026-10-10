# SPDX-License-Identifier: AGPL-3.0-or-later
"""S4 LLM latency spike (SPEC §7, §12.4; issue #12; result in docs/decisions.md D18).

Times a realistic answer call (SPEC §6 rules, 8 real chunks from the index, the
tagged-line format) and a detection-style call against the Anthropic API:
time to first text token, time until the HEADLINE line is complete, and total time.

    # ANTHROPIC_API_KEY comes from the repo-root .env (never printed)
    WINGLINE_DB=/path/to/wingline.db \\
      uv run --directory services/backend python ../../eval/spikes/s4_llm_latency.py --runs 20

Configs run interleaved (one call of each per round) so network drift hits all alike.
"""

import argparse
import asyncio
import json
import os
import sqlite3
import statistics
import time
from pathlib import Path

import anthropic

from wingline.env import load_env
from wingline.providers.llm_format import FORMAT_INSTRUCTIONS, parse_line
from wingline.retrieval import DEFAULT_DB, search

HERE = Path(__file__).resolve().parent
QIDS = ["s1-01", "s1-05", "s1-10", "s1-17"]  # rotated so no single prompt dominates

ANSWER_SYSTEM = f"""\
You help a sales engineer answer a customer's technical question live on a call.
Answer only from the numbered chunks provided. Do not use outside knowledge.
If the chunks do not clearly answer the question, say so in the HEADLINE \
and use EVIDENCE: weak or none.
If chunks conflict, say so and cite both. Keep it short: the engineer reads it mid-call.

{FORMAT_INSTRUCTIONS}"""

DETECT_SYSTEM = """\
You watch a live sales call transcript. Decide whether the last utterances from "them" \
contain a technical question about the product, and rewrite it as one standalone question \
(resolve "it", "that" from context). Reply with exactly two lines:
KIND: technical_question, buying_signal, or other
QUESTION: the standalone question, or empty if KIND is other"""

DETECT_PROMPT = """\
me: Thanks for joining. I'll share my screen in a second.
them: Sure. So we're evaluating a few of these platforms right now.
me: Makes sense. What's driving the evaluation?
them: Mostly security. Our infra team is pretty strict.
them: We run everything in a private network with no outbound internet access.
them: Would that actually work for you, like could it run in that setup?"""

# Thinking off where the model allows it; "low" = adaptive thinking at effort low.
THINKING_OFF = {
    "claude-haiku-5-5": {"type": "disabled"},
    "claude-sonnet-5-5": {"type": "between_tools"},
}


def answer_prompt(question: str, db_path: Path) -> str:
    hits = search(question)
    db = sqlite3.connect(db_path)
    parts = []
    for h in hits:
        (text,) = db.execute("SELECT text FROM chunks WHERE id = ?", (h["id"],)).fetchone()
        parts.append(f'<chunk id="{h["id"]}" uri="{h["uri"]}">\n{text}\n</chunk>')
    return "\n\n".join(parts) + f"\n\nQuestion: {question}"


async def one(client, model: str, mode: str, system: str, prompt: str, max_tokens: int):
    kw = {}
    if mode == "off":
        kw["thinking"] = THINKING_OFF[model]
    else:
        kw["output_config"] = {"effort": mode}
    t0 = time.perf_counter()
    first = headline = None
    buf = ""
    async with client.messages.stream(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        **kw,
    ) as stream:
        async for text in stream.text_stream:
            now = time.perf_counter() - t0
            first = first if first is not None else now
            buf += text
            if headline is None and "\n" in buf and parse_line(buf.split("\n")[0]):
                headline = now
        msg = await stream.get_final_message()
    total = time.perf_counter() - t0
    return {
        "ttft": first,
        "headline": headline if headline is not None else total,
        "total": total,
        "in_tok": msg.usage.input_tokens,
        "out_tok": msg.usage.output_tokens,
        "text": buf,
    }


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(p * (len(xs) - 1)))]


async def main() -> None:
    load_env()
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--opus-runs", type=int, default=8)
    ap.add_argument("--out", type=Path, help="write raw per-call results as JSON")
    args = ap.parse_args()

    db_path = Path(os.environ.get("WINGLINE_DB", DEFAULT_DB))
    questions = {q["qid"]: q["question"] for q in json.loads(
        (HERE / "s1_questions.json").read_text(encoding="utf-8"))["questions"]}  # fmt: skip
    prompts = [answer_prompt(questions[q], db_path) for q in QIDS]

    configs = [  # (label, model, mode, kind, runs)
        ("haiku off", "claude-haiku-5-5", "off", "answer", args.runs),
        ("haiku low", "claude-haiku-5-5", "low", "answer", args.runs),
        ("sonnet off", "claude-sonnet-5-5", "off", "answer", args.runs),
        ("sonnet low", "claude-sonnet-5-5", "low", "answer", args.runs),
        ("opus low", "claude-opus-5-5", "low", "answer", args.opus_runs),
        ("detect haiku off", "claude-haiku-5-5", "off", "detect", args.runs),
        ("detect haiku low", "claude-haiku-5-5", "low", "detect", args.runs),
    ]
    client = anthropic.AsyncAnthropic(max_retries=0)
    results: dict[str, list[dict]] = {c[0]: [] for c in configs}
    for i in range(max(c[4] for c in configs)):
        for label, model, mode, kind, runs in configs:
            if i >= runs:
                continue
            if kind == "answer":
                r = await one(client, model, mode, ANSWER_SYSTEM, prompts[i % len(prompts)], 600)
            else:
                r = await one(client, model, mode, DETECT_SYSTEM, DETECT_PROMPT, 150)
            results[label].append(r)
        print(f"round {i + 1} done", flush=True)

    print(
        f"\n{'config':<18}{'n':>3}{'ttft p50':>10}{'p95':>7}{'headline p50':>14}{'p95':>7}"
        f"{'total p50':>11}{'p95':>7}{'gen p50':>9}{'in tok':>8}{'out tok p50':>12}{'max':>5}"
    )
    for label, rs in results.items():
        t = [r["ttft"] for r in rs if r["ttft"] is not None]
        h = [r["headline"] for r in rs]
        tot = [r["total"] for r in rs]
        gen = [r["total"] - r["ttft"] for r in rs if r["ttft"] is not None]
        out = [r["out_tok"] for r in rs]
        print(
            f"{label:<18}{len(rs):>3}{pct(t, .5):>10.2f}{pct(t, .95):>7.2f}"
            f"{pct(h, .5):>14.2f}{pct(h, .95):>7.2f}{pct(tot, .5):>11.2f}{pct(tot, .95):>7.2f}"
            f"{pct(gen, .5):>9.2f}{statistics.median(r['in_tok'] for r in rs):>8.0f}"
            f"{statistics.median(out):>12.0f}{max(out):>5}"
        )
    for label, rs in results.items():
        print(f"\n--- sample output, {label} ---\n{rs[0]['text']}")
    if args.out:
        args.out.write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
