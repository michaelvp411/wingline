# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ingestion: walk configured sources and turn files into cited chunks (PRD F4, SPEC §5).

A sources.toml lists [[sources]] tables with name, path (relative to the toml), kind
("repo" or "docs"), and include/exclude fnmatch globs matched against each file's path
relative to the source root ("*" also matches "/"). Storage and embeddings are not
here: ingest_source() yields Chunk records and `wingline index` hands them to the
store (wingline.retrieval.store).
"""

import hashlib
import logging
import os
import subprocess
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from wingline.ingest.chunking import Piece, chunk_code, chunk_markdown, language_of
from wingline.ingest.secrets import redact, secret_file

log = logging.getLogger("wingline.ingest")


@dataclass(frozen=True)
class Source:
    name: str
    root: Path
    kind: str  # "repo" (line-range URIs) or "docs" (heading URIs)
    include: list[str]
    exclude: list[str]


@dataclass(frozen=True)
class Chunk:
    id: str  # hash of source, path, line range, and text: stable across runs
    source: str
    path: str  # relative to the source root, "/" separators
    language: str
    symbol: str | None  # code: top-level symbol name(s), comma-separated when packed
    heading_path: list[str]  # docs: enclosing headings, outermost first
    sha: str  # commit of the source checkout ("nogit" outside a git repo)
    start_line: int  # 1-based, inclusive
    end_line: int
    text: str  # exactly lines start_line..end_line of the file, joined with "\n"
    uri: str  # SPEC §3


@dataclass
class Stats:
    files: int = 0
    chunks: int = 0
    skipped_secret: list[str] = field(default_factory=list)
    redacted: list[str] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)  # chunked anyway, see chunk_code
    unreadable: list[str] = field(default_factory=list)  # not UTF-8


def load_sources(config: Path) -> list[Source]:
    data = tomllib.loads(config.read_text(encoding="utf-8"))
    return [
        Source(
            s["name"],
            (config.parent / s["path"]).resolve(),
            s["kind"],
            s["include"],
            s.get("exclude", []),
        )
        for s in data["sources"]
    ]


def commit_sha(root: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "nogit"


def select_files(source: Source, skip_roots: list[Path]) -> list[str]:
    """Relative posix paths under source.root that pass the globs, sorted.

    Directories in skip_roots (other sources nested inside this one) are pruned, so a
    file belongs to the most specific source and is never indexed twice.
    """
    picked = []
    for dirpath, dirnames, filenames in os.walk(source.root):
        here = Path(dirpath)
        dirnames[:] = [d for d in dirnames if d != ".git" and here / d not in skip_roots]
        for f in filenames:
            rel = (here / f).relative_to(source.root).as_posix()
            if any(fnmatchcase(rel, g) for g in source.include) and not any(
                fnmatchcase(rel, g) for g in source.exclude
            ):
                picked.append(rel)
    return sorted(picked)


def _uri(source: Source, sha: str, path: str, p: Piece) -> str:
    if source.kind == "docs":
        return f"doc://{source.name}/{path}" + (f"#{p.anchor}" if p.anchor else "")
    return f"repo://{source.name}@{sha}/{path}#L{p.start}-L{p.end}"


def _chunk_id(source: str, path: str, p: Piece) -> str:
    key = f"{source}\0{path}\0{p.start}\0{p.end}\0{p.text}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def ingest_source(source: Source, skip_roots: list[Path], stats: Stats) -> Iterator[Chunk]:
    sha = commit_sha(source.root)
    for path in select_files(source, skip_roots):
        try:
            text = (source.root / path).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            stats.unreadable.append(path)
            continue
        if secret_file(path):
            log.warning("skipped %s/%s: secret file", source.name, path)
            stats.skipped_secret.append(path)
            continue
        text, reasons = redact(text)
        if reasons:
            log.warning("redacted %s/%s: %s", source.name, path, ", ".join(sorted(set(reasons))))
            stats.redacted.append(path)
        lang = language_of(path)
        if lang == "markdown":
            pieces = chunk_markdown(text)
        else:
            pieces, clean = chunk_code(text, lang)
            if not clean:
                stats.parse_errors.append(path)
        stats.files += 1
        for p in pieces:
            stats.chunks += 1
            yield Chunk(
                id=_chunk_id(source.name, path, p),
                source=source.name,
                path=path,
                language=lang,
                symbol=p.symbol,
                heading_path=p.heading_path,
                sha=sha,
                start_line=p.start,
                end_line=p.end,
                text=p.text,
                uri=_uri(source, sha, path, p),
            )


def nested_roots(source: Source, sources: list[Source]) -> list[Path]:
    return [o.root for o in sources if o.root != source.root and o.root.is_relative_to(source.root)]
