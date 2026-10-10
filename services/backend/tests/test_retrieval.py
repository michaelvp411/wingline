# SPDX-License-Identifier: AGPL-3.0-or-later
import hashlib
import os
import sqlite3
from dataclasses import replace

import pytest
import sqlite_vec

from wingline.ingest import Chunk
from wingline.providers.stub import StubEmbedding
from wingline.retrieval import hybrid, identifiers, rrf, store, words_query


def chunk(path: str, text: str, symbol: str | None = None, line: int = 1) -> Chunk:
    cid = hashlib.sha256(f"{path}{line}{text}".encode()).hexdigest()[:16]
    end = line + text.count("\n")
    return Chunk(
        id=cid, source="corp", path=path, language="go", symbol=symbol, heading_path=[],
        sha="abc", start_line=line, end_line=end, text=text,
        uri=f"repo://corp@abc/{path}#L{line}-L{end}",
    )  # fmt: skip


CHUNKS = [
    chunk("cli/server.go", 'Flag: "access-url", Env: "CODER_ACCESS_URL",', "serverCmd"),
    chunk("coderd/oidc.go", "func ConfigureOIDC(cfg OIDCConfig) error { return nil }", "OIDC"),
    chunk("docs/airgap.md", "Coder can run in an air-gapped network with no internet."),
    chunk("coderd/audit.go", "func ExportAuditLogs(w io.Writer) error { return nil }"),
    chunk("site/src/api.ts", "export const getWorkspaceAgent = () => fetch(url);"),
]


class CountingStub(StubEmbedding):
    def __init__(self) -> None:
        self.embedded: list[str] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.embedded += texts
        return super().embed(texts)


@pytest.fixture
def db() -> sqlite3.Connection:
    d = store.connect(":memory:")
    store.sync(d, CHUNKS, StubEmbedding(), {"corp": "abc"})
    return d


def test_sqlite_vec_loads_and_knn_works() -> None:
    # Proves the extension loads under this Python on every CI OS; no model needed.
    db = sqlite3.connect(":memory:")
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.execute("CREATE VIRTUAL TABLE v USING vec0(e float[2] distance_metric=cosine)")
    vecs = {1: [1.0, 0.0], 2: [0.0, 1.0], 3: [0.7, 0.7]}
    for r, e in vecs.items():
        db.execute("INSERT INTO v (rowid, e) VALUES (?, ?)", (r, sqlite_vec.serialize_float32(e)))
    q = sqlite_vec.serialize_float32([1.0, 0.1])
    rows = db.execute("SELECT rowid FROM v WHERE e MATCH ? AND k = 2 ORDER BY distance", (q,))
    assert [r for (r,) in rows] == [1, 3]


def test_rrf_merge_order() -> None:
    # 2 is ranked well by both lists, so it beats 1 and 3, each first in only one list.
    fused = rrf([1, 2, 4], [3, 2, 5], k=60)
    assert [i for i, _ in fused][:3] == [2, 1, 3]
    assert fused[0][1] == pytest.approx(2 / 62)
    assert rrf([], [7]) == [(7, 1 / 61)]


def test_identifier_extraction() -> None:
    q = "What does --access-url do, and is CODER_ACCESS_URL the same as access_url in values.yaml?"
    assert identifiers(q) == ["--access-url", "CODER_ACCESS_URL", "access_url", "values.yaml"]
    assert identifiers("Does WorkspaceAgent call getWorkspaceAgent with OIDC SSO?") == [
        "WorkspaceAgent", "getWorkspaceAgent", "OIDC", "SSO",
    ]  # fmt: skip
    assert identifiers("what is `coder ssh` for?") == ["coder ssh"]
    assert identifiers("can it run air-gapped?") == []


def test_words_query_drops_stopwords_and_quotes() -> None:
    assert words_query('does it support "OIDC" SSO?') == '"support" OR "OIDC" OR "SSO"'
    assert words_query("is it?") == ""


def test_hybrid_ranks_identifier_match_first(db) -> None:
    hits = hybrid(db, StubEmbedding(), "what is the CODER_ACCESS_URL setting?")
    assert hits[0]["path"] == "cli/server.go"
    assert set(hits[0]) >= {"id", "path", "start_line", "end_line", "uri", "source", "score"}
    assert len(hits) <= 8 and hits == sorted(hits, key=lambda h: -h["score"])
    assert hybrid(db, StubEmbedding(), "can it run air-gapped?")[0]["path"] == "docs/airgap.md"
    assert hybrid(db, StubEmbedding(), "how are audit logs exported?", k=2)[0]["path"] == (
        "coderd/audit.go"
    )


def test_upsert_delete_and_skip_reembed(db) -> None:
    emb = CountingStub()
    moved = [replace(c, sha="def") for c in CHUNKS[1:]]
    added = replace(chunk("docs/sso.md", "Single sign-on with Okta."), sha="def")
    n = store.sync(db, [*moved, added], emb, {"corp": "def"})
    assert n == {"added": 1, "removed": 1, "kept": 4}
    assert emb.embedded == [store.body(added)]  # only the new chunk was embedded
    paths = {p for (p,) in db.execute("SELECT path FROM chunks")}
    assert "cli/server.go" not in paths and "docs/sso.md" in paths
    assert {s for (s,) in db.execute("SELECT DISTINCT sha FROM chunks")} == {"def"}
    for t in ("chunks_fts", "chunks_vec"):  # removed from every table, not just chunks
        assert db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 5
    assert hybrid(db, emb, "CODER_ACCESS_URL")[0]["path"] != "cli/server.go"
    assert store.index_as_of(db)[0][:2] == ("corp", "def")


def test_model_change_reembeds_everything(db) -> None:
    class Other(CountingStub):
        name = "other"

    emb = Other()
    assert store.sync(db, CHUNKS, emb, {"corp": "abc"})["added"] == len(CHUNKS)
    assert len(emb.embedded) == len(CHUNKS)


@pytest.mark.skipif(not os.environ.get("WINGLINE_MODEL_TESTS"), reason="downloads a model")
def test_local_embedding_model() -> None:
    from wingline.providers.local import LocalEmbedding

    emb = LocalEmbedding()
    [v] = emb.embed(["hello"])
    assert len(v) == emb.dim == len(emb.embed_query("hello"))
