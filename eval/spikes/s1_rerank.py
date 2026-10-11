# SPDX-License-Identifier: AGPL-3.0-or-later
"""S1 reranker sweep (issue #11, D22): rerank the fused top N with a local cross-encoder.

Prints the first-hit rank per question (- = not in the reranked pool) and the rerank
time per question. Downloads each model on first use; not part of CI.

    cd services/backend
    WINGLINE_DB=../../data/wingline.db uv run python ../../eval/spikes/s1_rerank.py \
        jinaai/jina-reranker-v1-tiny-en --n 30 --chars 600
"""

import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import s1_retrieval as s1  # noqa: E402
from fastembed.rerank.cross_encoder import TextCrossEncoder  # noqa: E402

from wingline import retrieval  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("models", nargs="+")
    p.add_argument("--n", type=int, default=30, help="fused candidates to rerank")
    p.add_argument("--chars", type=int, default=600, help="truncate each candidate to this")
    args = p.parse_args()
    db, emb = retrieval._open()
    qs = s1.load_questions()
    pools = {q["qid"]: retrieval.hybrid(db, emb, q["question"], k=args.n) for q in qs}
    texts = {}
    for hits in pools.values():
        rows = db.execute(
            f"SELECT id, text FROM chunks WHERE id IN ({','.join('?' * len(hits))})",
            [h["id"] for h in hits],
        )
        texts.update(rows)
    print(" " * 34, " ".join(q["qid"][-2:].rjust(3) for q in qs))
    for m in args.models:
        ce = TextCrossEncoder(m)
        list(ce.rerank("warm up", ["warm up"]))
        ranks, secs = [], []
        for q in qs:
            hits = pools[q["qid"]]
            # Same text the index embeds (store.body): path, symbol or heading, chunk.
            heads = [h["symbol"] or " > ".join(h["heading_path"]) for h in hits]
            docs = [
                "\n".join(filter(None, [h["path"], head, texts[h["id"]]]))[: args.chars]
                for h, head in zip(hits, heads, strict=True)
            ]
            t = time.perf_counter()
            scores = list(ce.rerank(q["question"], docs))
            secs.append(time.perf_counter() - t)
            order = [h for _, h in sorted(zip(scores, hits, strict=True), key=lambda x: -x[0])]
            hit = (i for i, h in enumerate(order, 1) if s1.is_hit(h, q["evidence"]))
            ranks.append(next(hit, 0))
        secs.sort()
        print(
            f"{m.split('/')[-1][:24]:<24} N={args.n:<3} {args.chars:>4}c",
            " ".join(f"{r or '-':>3}" for r in ranks),
            f" hit@8={sum(0 < r <= 8 for r in ranks)}/{len(qs)}",
            f" rerank p50 {statistics.median(secs) * 1000:.0f} ms"
            f" p95 {secs[int(0.95 * len(secs)) - 1] * 1000:.0f} ms",
        )


if __name__ == "__main__":
    main()
