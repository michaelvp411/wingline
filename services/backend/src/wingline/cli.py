# SPDX-License-Identifier: AGPL-3.0-or-later
"""`wingline` command line.

`wingline index <sources.toml>` ingests every source into the SQLite index, embedding
only chunks it hasn't seen. `wingline search "<question>"` prints the top hits.
`wingline ask "<question>"` streams a verified answer (or an abstention) to the terminal.
"""

import argparse
import asyncio
import logging
import os
import sys
import time
from pathlib import Path

from wingline.env import load_env
from wingline.ingest import Chunk, Stats, commit_sha, ingest_source, load_sources, nested_roots
from wingline.providers import provider
from wingline.retrieval import DEFAULT_DB, search, store


def index(config: Path, db_path: Path) -> None:
    sources = load_sources(config)
    chunks: list[Chunk] = []
    print(
        f"{'source':<16}{'files':>8}{'chunks':>9}{'skipped':>9}{'redacted':>10}{'parse-err':>10}{'seconds':>9}"
    )
    for s in sources:
        t0 = time.perf_counter()
        st = Stats()
        chunks.extend(ingest_source(s, nested_roots(s, sources), st))
        print(
            f"{s.name:<16}{st.files:>8}{st.chunks:>9}{len(st.skipped_secret):>9}{len(st.redacted):>10}"
            f"{len(st.parse_errors):>10}{time.perf_counter() - t0:>9.1f}"
        )
        for p in st.unreadable:
            print(f"  not UTF-8, skipped: {p}")
    t0 = time.perf_counter()
    db = store.connect(db_path)
    shas = {s.name: commit_sha(s.root) for s in sources}
    n = store.sync(db, chunks, provider("embedding"), shas)
    print(
        f"{db_path}: {n['added']} chunks embedded, {n['kept']} unchanged, "
        f"{n['removed']} removed in {time.perf_counter() - t0:.1f}s"
    )


def print_search(question: str) -> None:
    for r in search(question):
        where = r["symbol"] or " > ".join(r["heading_path"])
        line = f"{r['score']:.4f}  {r['source']}:{r['path']}:{r['start_line']}-{r['end_line']}"
        print(f"{line}  {where}" if where else line)


async def ask(question: str) -> None:
    from wingline.answer import AnswerService
    from wingline.contracts import Detection

    det = Detection(
        id="cli", trigger_event_ids=[], kind="technical_question", question_text=question,
        detected_at=0.0,
    )  # fmt: skip
    headline, n_bullets = None, 0
    async for a, final in AnswerService().answer(det):
        if a.headline != headline:
            print(("final: " if headline else "") + a.headline, flush=True)
            headline = a.headline
        for b in a.bullets[n_bullets:]:
            print(f"  - {b}", flush=True)
        n_bullets = len(a.bullets)
        if not final:
            continue
        print(f"status: {a.status}   confidence: {a.confidence}")
        for c in a.citations:
            print(f"  [{c.uri}]" + (f' "{c.quote}"' if c.quote else ""))
        if a.follow_up_question:
            print(f"follow-up: {a.follow_up_question}")
        t = a.timings
        print(
            f"ms: retrieve {t.retrieve_ms:.0f}, llm first token {t.llm_first_token_ms:.0f}, "
            f"llm total {t.llm_total_ms:.0f}, total {t.total_ms:.0f}"
        )


def main(argv: list[str] | None = None) -> None:
    load_env()
    ap = argparse.ArgumentParser(prog="wingline")
    ap.add_argument("--db", type=Path, help=f"index file (default: $WINGLINE_DB or {DEFAULT_DB})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ix = sub.add_parser("index", help="ingest the sources in a sources.toml into the index")
    ix.add_argument("config", type=Path, help="path to sources.toml")
    se = sub.add_parser("search", help="print the top 8 chunks for a question")
    se.add_argument("question")
    sk = sub.add_parser("ask", help="answer a question from the index, with citations")
    sk.add_argument("question")
    args = ap.parse_args(argv)
    if args.db:
        os.environ["WINGLINE_DB"] = str(args.db)
    logging.basicConfig(
        level=logging.WARNING, format="%(levelname)s %(message)s", stream=sys.stderr
    )
    if args.cmd == "search":
        print_search(args.question)
        return
    if args.cmd == "ask":
        asyncio.run(ask(args.question))
        return
    t0 = time.perf_counter()
    index(args.config, Path(os.environ.get("WINGLINE_DB", DEFAULT_DB)))
    print(f"done in {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
