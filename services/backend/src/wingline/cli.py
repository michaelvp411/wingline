# SPDX-License-Identifier: AGPL-3.0-or-later
"""`wingline` command line. `wingline index <sources.toml>` ingests every source.

Hand-off to the store (#10): chunks are written as JSON lines, one Chunk per line
(fields in wingline.ingest.Chunk), replacing the file on each run.

ponytail: rewrites the whole index every run (~25 s for the seed corpus); once #10's
store exists, skip re-embedding chunks whose id is unchanged.
"""

import argparse
import json
import logging
import sys
import time
from dataclasses import asdict
from pathlib import Path

from wingline.ingest import Stats, ingest_source, load_sources, nested_roots


def index(config: Path, out: Path) -> None:
    sources = load_sources(config)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    stats: dict[str, Stats] = {}
    print(f"{'source':<16}{'files':>8}{'chunks':>9}{'secrets':>9}{'parse-err':>10}{'seconds':>9}")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for s in sources:
            t0 = time.perf_counter()
            st = stats[s.name] = Stats()
            for chunk in ingest_source(s, nested_roots(s, sources), st):
                f.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")
            print(
                f"{s.name:<16}{st.files:>8}{st.chunks:>9}{len(st.skipped_secret):>9}"
                f"{len(st.parse_errors):>10}{time.perf_counter() - t0:>9.1f}"
            )
            for p in st.unreadable:
                print(f"  not UTF-8, skipped: {p}")
    tmp.replace(out)
    print(f"wrote {sum(s.chunks for s in stats.values())} chunks to {out}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="wingline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ix = sub.add_parser("index", help="ingest the sources in a sources.toml into chunks")
    ix.add_argument("config", type=Path, help="path to sources.toml")
    ix.add_argument("--out", type=Path, default=Path("data/chunks.jsonl"), help="JSONL output")
    args = ap.parse_args(argv)
    logging.basicConfig(
        level=logging.WARNING, format="%(levelname)s %(message)s", stream=sys.stderr
    )
    t0 = time.perf_counter()
    index(args.config, args.out)
    print(f"done in {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
