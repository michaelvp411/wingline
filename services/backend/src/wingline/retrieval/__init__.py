# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hybrid retrieval (SPEC §5, D1, D10, D17).

search() runs up to three ranked lists over the index and merges them by reciprocal
rank fusion: vector nearest neighbors of the question, BM25 over the question's words,
and BM25 over identifiers pulled from the question (flags, env vars, config keys, API
names) as exact phrases. No reranker: none fit the budget at S1 (D10, D22).
"""

import asyncio
import os
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path

from wingline.providers import Embedding, provider
from wingline.retrieval import store

DEFAULT_DB = Path(__file__).resolve().parents[5] / "data" / "wingline.db"
# ponytail: repo-relative default for the dev checkout; the packaged app (M5) needs a
# per-user data dir instead.
LIST_K = 30  # depth of each ranked list before fusion
RRF_K = 60  # the constant from Cormack et al. 2009

# _open()'s sqlite connection is bound to the thread that opened it, so callers on an
# event loop run search() through in_search_thread(); that also keeps it off the loop.
# ponytail: one thread serializes overlapping questions (~0.2 s each, warm); open a
# connection per thread if the eval shows queueing inside retrieve_ms.
search_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="search")


async def in_search_thread(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(search_thread, fn, *args)


_IDENT = re.compile(
    r"`([^`]+)`"  # anything in backticks
    r"|(--[A-Za-z0-9][\w-]*)"  # CLI flags: --access-url
    r"|\b([A-Za-z][A-Za-z0-9]*(?:[_.][A-Za-z0-9]+)+)\b"  # CODER_ACCESS_URL, snake_case, a.b.c
    r"|\b([a-z]+[A-Z][A-Za-z0-9]*|[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*)\b"  # camelCase, CamelCase
    r"|\b([A-Z][A-Z0-9]{1,})\b"  # acronyms: OIDC, SSO
)
_WORD = re.compile(r"[A-Za-z0-9]+")
_STOP = frozenset(
    "a an and are as at be by can could do does for from has have how i if in is it its "
    "me my of on or our so that the their them then there these they this to us was we "
    "what when where which who why will with would you your".split()
)


def identifiers(question: str) -> list[str]:
    """Code-like tokens in a question, in order, deduplicated."""
    out: list[str] = []
    for m in _IDENT.finditer(question):
        tok = next(g for g in m.groups() if g).strip()
        if tok and tok not in out:
            out.append(tok)
    return out


def _phrase(tok: str) -> str:
    return '"' + tok.replace('"', '""') + '"'


def words_query(question: str) -> str:
    """FTS5 OR-query over the question's non-stopwords ('' if none)."""
    words = [w for w in _WORD.findall(question) if w.lower() not in _STOP]
    return " OR ".join(_phrase(w) for w in dict.fromkeys(words))


def rrf(*ranked: list[int], k: int = RRF_K) -> list[tuple[int, float]]:
    """Reciprocal rank fusion: each list adds 1 / (k + rank) for every item it holds."""
    scores: dict[int, float] = {}
    for lst in ranked:
        for rank, item in enumerate(lst, 1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: -kv[1])


def hybrid(db: sqlite3.Connection, emb: Embedding, question: str, k: int = 8) -> list[dict]:
    lists = [store.vector_search(db, emb.embed_query(question), LIST_K)]
    if q := words_query(question):
        lists.append(store.keyword_search(db, q, LIST_K))
    if ids := identifiers(question):
        lists.append(store.keyword_search(db, " OR ".join(map(_phrase, ids)), LIST_K))
    top = rrf(*lists)[:k]
    rows = store.fetch(db, [r for r, _ in top])
    return [rows[r] | {"score": round(s, 5)} for r, s in top]


@cache
def _open() -> tuple[sqlite3.Connection, Embedding]:
    path = Path(os.environ.get("WINGLINE_DB", DEFAULT_DB))
    if not path.exists():
        raise FileNotFoundError(f"no index at {path}; run `wingline index` first")
    db = store.connect(path)
    emb = provider("embedding")
    if store.embedding_name(db) != f"{emb.name}:{emb.dim}":
        raise RuntimeError(
            f"{path} was built with {store.embedding_name(db)}, but WINGLINE_EMBEDDING "
            f"gives {emb.name}:{emb.dim}; re-run `wingline index`"
        )
    return db, emb


def search(question: str, k: int = 8) -> list[dict]:
    """Top k chunks for a question from the index at WINGLINE_DB (default data/wingline.db).

    Each dict: id, source, path, start_line, end_line, uri, symbol, heading_path, text,
    score (RRF, higher is better).
    """
    db, emb = _open()
    return hybrid(db, emb, question, k)
