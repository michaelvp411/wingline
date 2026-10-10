# SPDX-License-Identifier: AGPL-3.0-or-later
import re
import tomllib
from datetime import datetime
from pathlib import Path

SEED = Path(__file__).resolve().parents[3] / "seed"


def test_seed_lock_format() -> None:
    lock = tomllib.loads((SEED / "SEED_LOCK").read_text(encoding="utf-8"))
    assert lock["repo"].startswith("https://github.com/")
    assert re.fullmatch(r"[0-9a-f]{40}", lock["sha"])
    assert datetime.fromisoformat(lock["date"]).tzinfo is not None
    assert lock.get("tag", "v").startswith("v")


def test_sources_toml_shape() -> None:
    sources = tomllib.loads((SEED / "sources.toml").read_text(encoding="utf-8"))["sources"]
    assert {s["name"] for s in sources} == {"coder", "coder-docs"}
    for s in sources:
        assert set(s) == {"name", "path", "kind", "include", "exclude"}
        assert s["kind"] in {"repo", "docs"}
        assert s["path"].startswith("corpus/coder")
        assert s["include"] and all(isinstance(g, str) for g in s["include"] + s["exclude"])
