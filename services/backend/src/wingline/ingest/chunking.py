# SPDX-License-Identifier: AGPL-3.0-or-later
"""Split one file's text into line-ranged pieces: code by symbol, docs by heading.

Every piece is a whole-line range [start, end] (1-based, inclusive) and its text is
exactly those lines joined with "\\n", so a citation's line range always matches the
file. Sizes are capped at MAX_CHARS: small neighbors are packed together, oversized
symbols and sections are cut into windows that overlap by OVERLAP_LINES.
"""

import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import PurePosixPath

# ~1,500 chars is ~400-500 tokens of code or prose: it fits the 512-token input of the
# small local embedding models D5 starts with, and 8 retrieved chunks stay ~4k tokens
# of LLM prompt, which keeps the answer latency budget (SPEC §7). A single line longer
# than this stays whole (cutting it would break the line-range contract).
# ponytail: no sub-line split; if giant single-line files (minified, base64) start
# landing in the index, exclude them by glob or cap them at ingest.
MAX_CHARS = 1500
OVERLAP_LINES = 3

LANGUAGES = {
    ".go": "go",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".md": "markdown",
    ".tf": "terraform",
    ".yaml": "yaml",
    ".yml": "yaml",
}


@dataclass(frozen=True)
class Piece:
    start: int  # 1-based, inclusive
    end: int
    text: str
    symbol: str | None = None
    heading_path: list[str] = field(default_factory=list)
    anchor: str | None = None  # markdown: GitHub-style anchor of the innermost heading


def language_of(path: str) -> str:
    ext = PurePosixPath(path).suffix.lower()
    return LANGUAGES.get(ext, ext.lstrip(".") or "text")


def slug(heading: str) -> str:
    """GitHub-style anchor for a heading."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


# ---- line-range helpers (0-based inclusive indices) ----


def _size(lines: list[str], a: int, b: int) -> int:
    return sum(len(x) + 1 for x in lines[a : b + 1])


def _windows(lines: list[str], a: int, b: int) -> list[tuple[int, int]]:
    """Cut [a, b] into windows of at most MAX_CHARS, preferring to end a window on a
    blank line or a closing bracket line in its second half, overlapping by OVERLAP_LINES."""
    out = []
    i = a
    while True:
        j, size = i, 0
        while j <= b and (j == i or size + len(lines[j]) + 1 <= MAX_CHARS):
            size += len(lines[j]) + 1
            j += 1
        end = j - 1
        if end < b:
            for k in range(end, i + (end - i) // 2, -1):
                s = lines[k].strip()
                if not s or s[0] in "})]":
                    end = k
                    break
        out.append((i, end))
        if end >= b:
            return out
        i = max(end + 1 - OVERLAP_LINES, i + 1)


def _pack(lines: list[str], units: list[tuple[int, int, str | None]]):
    """Greedily join consecutive units up to MAX_CHARS; window any unit that is too big.
    Yields (a, b, labels)."""
    cur: list[tuple[int, int, str | None]] = []
    cur_size = 0
    for a, b, label in units:
        size = _size(lines, a, b)
        if cur and cur_size + size > MAX_CHARS:
            yield cur[0][0], cur[-1][1], [u[2] for u in cur]
            cur, cur_size = [], 0
        if size > MAX_CHARS:
            for wa, wb in _windows(lines, a, b):
                yield wa, wb, [label]
        else:
            cur.append((a, b, label))
            cur_size += size
    if cur:
        yield cur[0][0], cur[-1][1], [u[2] for u in cur]


def _piece(lines: list[str], a: int, b: int, **meta) -> Piece | None:
    """Trim blank edge lines; None if nothing is left."""
    while a <= b and not lines[a].strip():
        a += 1
    while b >= a and not lines[b].strip():
        b -= 1
    if a > b:
        return None
    return Piece(a + 1, b + 1, "\n".join(lines[a : b + 1]), **meta)


def _join(labels: list[str | None]) -> str | None:
    names = list(dict.fromkeys(x for x in labels if x))
    return ", ".join(names) or None


# ---- code ----


@cache
def _parser(lang: str):
    import tree_sitter as ts

    if lang == "go":
        import tree_sitter_go as g

        return ts.Parser(ts.Language(g.language()))
    if lang in ("typescript", "tsx"):
        import tree_sitter_typescript as t

        fn = t.language_tsx if lang == "tsx" else t.language_typescript
        return ts.Parser(ts.Language(fn()))
    return None


_SPECS = {"type_spec", "type_alias", "const_spec", "var_spec", "variable_declarator"}


def _name(node, src: bytes) -> str | None:
    def text(n) -> str:
        return src[n.start_byte : n.end_byte].decode("utf-8", "replace")

    if node.type == "export_statement":
        d = node.child_by_field_name("declaration")
        return _name(d, src) if d else None
    n = node.child_by_field_name("name")
    if node.type == "method_declaration" and n:
        recv = node.child_by_field_name("receiver")
        types = [] if recv is None else _find(recv, "type_identifier")
        return f"{text(types[0])}.{text(n)}" if types else text(n)
    if n:
        return text(n)
    for spec in _find(node, *_SPECS, depth=2):
        if (n := spec.child_by_field_name("name")) is not None:
            return text(n)
    return None


def _find(node, *types: str, depth: int = 3) -> list:
    """Descendants of the given types, breadth-first, at most `depth` levels down."""
    found, level = [], list(node.named_children)
    for _ in range(depth):
        found += [c for c in level if c.type in types]
        if found:
            return found
        level = [g for c in level for g in c.named_children]
    return found


def chunk_code(text: str, lang: str) -> tuple[list[Piece], bool]:
    """Pieces split at top-level declarations; plain windows for files without a grammar.
    Returns (pieces, clean). clean is False when the parse had syntax errors (the grammar
    lags the language, e.g. Go 1.26 new(expr)): errors stay local to their subtree, so
    the top-level split still holds, and an unparsed top-level region is just windowed."""
    lines = text.split("\n")
    parser = _parser(lang)
    if parser is None:
        pieces = [_piece(lines, a, b) for a, b, _ in _pack(lines, [(0, len(lines) - 1, None)])]
        return [p for p in pieces if p], True

    src = text.encode("utf-8")
    tree = parser.parse(src)
    starts: list[tuple[int, str | None]] = []  # (first line, symbol) per declaration
    comment_start = None
    for node in tree.root_node.named_children:
        if node.type == "comment":  # doc comments stick to the declaration below
            comment_start = node.start_point.row if comment_start is None else comment_start
            continue
        row = comment_start if comment_start is not None else node.start_point.row
        comment_start = None
        if not starts or row > starts[-1][0]:
            starts.append((row, _name(node, src)))
    if not starts:
        starts = [(0, None)]
    units = [
        (
            0 if i == 0 else row,
            (starts[i + 1][0] - 1) if i + 1 < len(starts) else len(lines) - 1,
            name,
        )
        for i, (row, name) in enumerate(starts)
    ]
    pieces = [_piece(lines, a, b, symbol=_join(labels)) for a, b, labels in _pack(lines, units)]
    return [p for p in pieces if p], not tree.root_node.has_error


# ---- markdown ----

_HEADING = re.compile(r" {0,3}(#{1,6})[ \t]+(.+?)[ \t#]*$")
_FENCE = re.compile(r" {0,3}(```|~~~)")


def chunk_markdown(text: str) -> list[Piece]:
    """One piece per heading section (ATX headings, outside code fences and front
    matter). Heading-only sections are dropped: their title is in the children's
    heading_path. Oversized sections are split at blank lines, then by windows."""
    lines = text.split("\n")
    sections: list[tuple[int, list[str], str | None]] = [(0, [], None)]  # line, path, anchor
    seen: dict[str, int] = {}  # GitHub suffixes repeated anchors: x, x-1, x-2
    stack: list[tuple[int, str]] = []
    fence = None
    i = 0
    if lines and lines[0].strip() == "---":  # front matter
        i = next((k for k in range(1, len(lines)) if lines[k].strip() == "---"), 0) + 1
    for k in range(i, len(lines)):
        if m := _FENCE.match(lines[k]):
            fence = None if fence == m.group(1) else (fence or m.group(1))
            continue
        if fence is None and (m := _HEADING.match(lines[k])):
            level = len(m.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, m.group(2)))
            base = slug(m.group(2))
            n = seen.get(base, 0)
            seen[base] = n + 1
            sections.append((k, [t for _, t in stack], f"{base}-{n}" if n else base))

    pieces = []
    for n, (start, path, anchor) in enumerate(sections):
        end = sections[n + 1][0] - 1 if n + 1 < len(sections) else len(lines) - 1
        body = start + 1 if path else start
        if end < start or not any(x.strip() for x in lines[body : end + 1]):
            continue
        # paragraphs: break after each blank line
        units, a = [], start
        for k in range(start, end + 1):
            if not lines[k].strip() or k == end:
                units.append((a, k, None))
                a = k + 1
        for a, b, _ in _pack(lines, units):
            if p := _piece(lines, a, b, heading_path=path, anchor=anchor):
                pieces.append(p)
    return pieces
