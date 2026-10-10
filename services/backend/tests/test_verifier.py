# SPDX-License-Identifier: AGPL-3.0-or-later
from wingline.answer import Thresholds, confidence, normalize, verify

CHUNKS = [
    {"id": "a1", "uri": "doc://d/a.md#x", "score": 0.03,
     "text": "Coder supports OIDC\n  for single   sign-on."},
    {"id": "b2", "uri": "doc://d/b.md#y", "score": 0.016, "text": "Rollbacks are not supported."},
]  # fmt: skip
T = Thresholds()


def test_fabricated_chunk_id_removed() -> None:
    assert verify([("zz9", "Coder supports OIDC")], CHUNKS) == []


def test_altered_quote_removed() -> None:
    assert verify([("a1", "Coder fully supports OIDC")], CHUNKS) == []
    assert verify([("a1", "coder supports oidc")], CHUNKS) == []  # case is exact


def test_whitespace_and_wrapping_quotes_only_are_normalized() -> None:
    got = verify([("a1", '"Coder supports OIDC for single sign-on."')], CHUNKS)
    assert [(c.chunk_id, c.quote, c.uri) for c in got] == [
        ("a1", "Coder supports OIDC for single sign-on.", "doc://d/a.md#x")
    ]
    assert normalize("  a\n\tb  ") == "a b"
    assert normalize("“x  y”") == "x y"


def test_quote_across_markdown_or_comment_line_break() -> None:
    chunks = [{"id": "q", "uri": "u", "score": 0, "text": "> take a snapshot since\n> Coder does "
               "not support rollbacks.\n\t// Limit is per user\n\t// or per IP."}]  # fmt: skip
    got = verify([("q", "take a snapshot since Coder does not support rollbacks.")], chunks)
    assert len(got) == 1
    assert len(verify([("q", "Limit is per user or per IP.")], chunks)) == 1
    assert verify([("q", "Coder does support rollbacks.")], chunks) == []


def test_missing_quote_fails_and_duplicate_ids_count_once() -> None:
    assert verify([("a1", None)], CHUNKS) == []
    got = verify([("a1", "not in the chunk"), ("a1", "OIDC")], CHUNKS)
    assert [c.quote for c in got] == ["OIDC"]  # first quote that verifies


def test_zero_valid_citations_abstains() -> None:
    assert confidence("strong", [], 2, CHUNKS, T) == ("low", True)


def test_confidence_points() -> None:
    hi = verify([("a1", "Coder supports OIDC")], CHUNKS)
    lo = verify([("b2", "Rollbacks are not supported.")], CHUNKS)
    assert confidence("strong", hi, 1, CHUNKS, T) == ("high", False)  # 2 + score + verified
    assert confidence("strong", hi, 2, CHUNKS, T) == ("medium", False)  # one cite dropped
    assert confidence("partial", lo, 1, CHUNKS, T) == ("low", False)  # 1 + verified
    assert confidence("partial", lo, 2, CHUNKS, T) == ("low", True)  # 1 point < 2
    assert confidence("weak", hi, 1, CHUNKS, T) == ("low", True)
    assert confidence("none", hi, 1, CHUNKS, T) == ("low", True)
    assert confidence(None, hi, 1, CHUNKS, T) == ("low", True)


def test_thresholds_from_env(monkeypatch) -> None:
    monkeypatch.setenv("WINGLINE_CONF_ABSTAIN_BELOW", "4")
    hi = verify([("a1", "Coder supports OIDC")], CHUNKS)
    assert confidence("strong", hi, 2, CHUNKS, Thresholds.from_env()) == ("low", True)
