# SPDX-License-Identifier: AGPL-3.0-or-later
"""The index: one SQLite file with chunks, an FTS5 table, and a sqlite-vec table (D1).

All SQL lives in this module. The three tables share a rowid: `chunks` holds the
citation metadata, `chunks_fts` the BM25 keyword index, `chunks_vec` the embeddings.
"""

import json
import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import sqlite_vec

from wingline.ingest import Chunk
from wingline.providers import Embedding

BATCH = 256  # chunks embedded and committed together; an interrupted index resumes here

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources (
    name TEXT PRIMARY KEY, sha TEXT NOT NULL, indexed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    rowid INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    path TEXT NOT NULL,
    language TEXT NOT NULL,
    symbol TEXT,
    heading_path TEXT NOT NULL,  -- JSON list
    sha TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    text TEXT NOT NULL,
    uri TEXT NOT NULL
);
-- unicode61 splits identifiers at _ - . so CODER_ACCESS_URL indexes as three tokens and
-- a quoted query "CODER_ACCESS_URL" matches them as a phrase; porter folds plurals.
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    body, tokenize = 'porter unicode61 remove_diacritics 2'
);
"""

COLUMNS = (
    "id", "source", "path", "start_line", "end_line", "uri", "symbol", "heading_path", "text"
)  # fmt: skip


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    # Read through mmap: KNN scans every vector, and without it each query re-reads them
    # from disk (1.4 s vs 13 ms per query on a WSL /mnt/c path, see D17).
    db.execute("PRAGMA mmap_size = 1073741824")
    db.executescript(_SCHEMA)
    return db


def body(c: Chunk) -> str:
    """Text that gets embedded and keyword-indexed.

    Later windows of a long symbol or section lack its name, so lead with path and
    symbol or heading path.
    """
    head = c.symbol or " > ".join(c.heading_path)
    return f"{c.path}\n{head}\n{c.text}" if head else f"{c.path}\n{c.text}"


def _prepare(db: sqlite3.Connection, emb: Embedding) -> None:
    """Drop all chunks if the embedding model changed: old vectors are not comparable."""
    want = f"{emb.name}:{emb.dim}"
    row = db.execute("SELECT value FROM meta WHERE key = 'embedding'").fetchone()
    if row and row[0] == want:
        return
    db.execute("DELETE FROM chunks")
    db.execute("DELETE FROM chunks_fts")
    db.execute("DROP TABLE IF EXISTS chunks_vec")
    db.execute(
        f"CREATE VIRTUAL TABLE chunks_vec USING vec0("
        f"embedding float[{emb.dim}] distance_metric=cosine)"
    )
    db.execute("INSERT OR REPLACE INTO meta VALUES ('embedding', ?)", (want,))
    db.commit()


def sync(
    db: sqlite3.Connection, chunks: Iterable[Chunk], emb: Embedding, shas: dict[str, str]
) -> dict[str, int]:
    """Make the index hold exactly `chunks`. Only ids not already indexed get embedded.

    `shas` maps each source name to its commit, recorded for "index as of".
    """
    _prepare(db, emb)
    chunks = {c.id: c for c in chunks}
    have = {i for (i,) in db.execute("SELECT id FROM chunks")}
    gone = have - chunks.keys()
    for i in gone:
        (rowid,) = db.execute("SELECT rowid FROM chunks WHERE id = ?", (i,)).fetchone()
        db.execute("DELETE FROM chunks WHERE rowid = ?", (rowid,))
        db.execute("DELETE FROM chunks_fts WHERE rowid = ?", (rowid,))
        db.execute("DELETE FROM chunks_vec WHERE rowid = ?", (rowid,))
    # Same id means same source, path, lines, and text, but the commit (sha, uri) can move.
    db.executemany(
        "UPDATE chunks SET sha = ?, uri = ? WHERE id = ?",
        [(c.sha, c.uri, c.id) for i, c in chunks.items() if i in have],
    )
    db.commit()
    # Similar lengths batch together, so the model pads less (1.5x faster on a sample).
    new = sorted((c for i, c in chunks.items() if i not in have), key=lambda c: len(c.text))
    for n in range(0, len(new), BATCH):
        batch = new[n : n + BATCH]
        bodies = [body(c) for c in batch]
        for c, b, v in zip(batch, bodies, emb.embed(bodies), strict=True):
            rowid = db.execute(
                "INSERT INTO chunks (id, source, path, language, symbol, heading_path, sha,"
                " start_line, end_line, text, uri) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    c.id, c.source, c.path, c.language, c.symbol, json.dumps(c.heading_path),
                    c.sha, c.start_line, c.end_line, c.text, c.uri,
                ),
            ).lastrowid  # fmt: skip
            db.execute("INSERT INTO chunks_fts (rowid, body) VALUES (?, ?)", (rowid, b))
            db.execute(
                "INSERT INTO chunks_vec (rowid, embedding) VALUES (?, ?)",
                (rowid, sqlite_vec.serialize_float32(v)),
            )
        db.commit()
    now = datetime.now(UTC).isoformat(timespec="seconds")
    db.execute("DELETE FROM sources")
    db.executemany("INSERT INTO sources VALUES (?, ?, ?)", [(s, h, now) for s, h in shas.items()])
    db.commit()
    return {"added": len(new), "removed": len(gone), "kept": len(chunks) - len(new)}


def index_as_of(db: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """(source, sha, indexed_at) per source: the console's "index as of"."""
    return db.execute("SELECT name, sha, indexed_at FROM sources ORDER BY name").fetchall()


def embedding_name(db: sqlite3.Connection) -> str | None:
    row = db.execute("SELECT value FROM meta WHERE key = 'embedding'").fetchone()
    return row[0] if row else None


def vector_search(db: sqlite3.Connection, query_vec: list[float], k: int) -> list[int]:
    """Rowids of the k nearest chunks by cosine distance, nearest first."""
    rows = db.execute(
        "SELECT rowid FROM chunks_vec WHERE embedding MATCH ? AND k = ? ORDER BY distance",
        (sqlite_vec.serialize_float32(query_vec), k),
    )
    return [r for (r,) in rows]


def keyword_search(db: sqlite3.Connection, match: str, k: int) -> list[int]:
    """Rowids of the top k BM25 matches for an FTS5 MATCH expression, best first."""
    rows = db.execute(
        "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY rank LIMIT ?",
        (match, k),
    )
    return [r for (r,) in rows]


def fetch(db: sqlite3.Connection, rowids: list[int]) -> dict[int, dict]:
    marks = ",".join("?" * len(rowids))
    rows = db.execute(
        f"SELECT rowid, {', '.join(COLUMNS)} FROM chunks WHERE rowid IN ({marks})", rowids
    )
    out = {}
    for rowid, *vals in rows:
        d = dict(zip(COLUMNS, vals, strict=True))
        d["heading_path"] = json.loads(d["heading_path"])
        out[rowid] = d
    return out
