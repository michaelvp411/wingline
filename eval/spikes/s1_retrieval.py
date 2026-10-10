# SPDX-License-Identifier: AGPL-3.0-or-later
"""S1 retrieval spike scorer (SPEC 12.1, issue #11).

Top-8 evidence hit rate over the 20 questions in s1_questions.json. A retrieved
chunk is a hit when its repo-relative path equals an evidence path and its line
range overlaps the evidence range.

    uv run --directory services/backend python ../../eval/spikes/s1_retrieval.py
    python eval/spikes/s1_retrieval.py --baseline-grep [--chunks data/chunks.jsonl]
"""

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUESTIONS = HERE / "s1_questions.json"
K = 8
# Chunk paths are relative to their source root (seed/sources.toml); the docs source
# is rooted at docs/, evidence paths are relative to the repo root.
# ponytail: hardcoded for the seed corpus; derive from sources.toml roots when a
# second nested docs source is added.
SOURCE_PREFIX = {"coder-docs": "docs/"}
STOPWORDS = set(
    "a an and are as at be by can do does for from how if in is it its of on or our so "
    "that the their them there this to we what when where which who will with you your "
    "any all out off get has have just like some than then into over".split()
)


def load_questions() -> list[dict]:
    return json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]


def repo_path(chunk: dict) -> str:
    return SOURCE_PREFIX.get(chunk["source"], "") + chunk["path"]


def loc(path: str, d: dict) -> str:
    return f"{path}:{d['start_line']}-{d['end_line']}"


def is_hit(chunk: dict, evidence: list[dict]) -> bool:
    path = repo_path(chunk)
    return any(
        e["path"] == path
        and chunk["start_line"] <= e["end_line"]
        and e["start_line"] <= chunk["end_line"]
        for e in evidence
    )


def run(search_fn, k: int = K) -> None:
    """Score search_fn(question, k) -> list of chunk dicts; print the report."""
    by_scenario = defaultdict(list)
    lines = []
    for q in load_questions():
        results = search_fn(q["question"], k)[:k]
        rank = next((i for i, c in enumerate(results, 1) if is_hit(c, q["evidence"])), None)
        by_scenario[q["scenario"]].append(rank is not None)
        if rank:
            lines.append(f"  {q['qid']}  hit @ {rank}")
        else:
            want = ", ".join(loc(e["path"], e) for e in q["evidence"])
            got = "".join(f"\n        {loc(repo_path(c), c)}" for c in results)
            lines.append(f"  {q['qid']}  MISS  want {want}\n      got:{got}")

    hits = [h for v in by_scenario.values() for h in v]
    rate = sum(hits) / len(hits)
    print(f"top-{k} evidence hit rate: {sum(hits)}/{len(hits)} = {rate:.0%}")
    for scenario, v in by_scenario.items():
        print(f"  {scenario:<13} {sum(v)}/{len(v)}")
    print("per question:")
    print("\n".join(lines))


def words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9_]+", text.lower()) if w not in STOPWORDS]


def grep_search(chunks_file: Path):
    """Naive keyword baseline: score = occurrences of the question's words in the chunk."""
    with chunks_file.open(encoding="utf-8") as f:
        chunks = [json.loads(line) for line in f]
    counts = [Counter(words(c["text"])) for c in chunks]

    def search(question: str, k: int = K) -> list[dict]:
        qwords = set(words(question))
        scored = sorted(
            ((sum(cnt[w] for w in qwords), i) for i, cnt in enumerate(counts)), reverse=True
        )
        return [chunks[i] for _, i in scored[:k]]

    return search


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--baseline-grep", action="store_true", help="naive keyword baseline")
    p.add_argument("--chunks", type=Path, default=HERE.parents[1] / "data" / "chunks.jsonl")
    args = p.parse_args()
    if args.baseline_grep:
        run(grep_search(args.chunks))
    else:
        from wingline.retrieval import search  # issue #10; adjust when it lands

        run(search)


if __name__ == "__main__":
    main()
