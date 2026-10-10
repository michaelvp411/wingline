# SPDX-License-Identifier: AGPL-3.0-or-later
import re
import subprocess
from pathlib import Path

from wingline.cli import main as cli
from wingline.ingest import Stats, ingest_source, load_sources, nested_roots
from wingline.ingest.chunking import MAX_CHARS, chunk_code, chunk_markdown
from wingline.ingest.secrets import REDACTED, redact, secret_file
from wingline.retrieval import _open, store

GO = """\
// Copyright header.

package demo

import "fmt"

// Greet says hello.
// It has a two-line doc comment.
func Greet(name string) string {
	return fmt.Sprintf("hi %s", name)
}

type Server struct {
	Addr string
}

func (s *Server) Start() error {
	return nil
}

const (
	DefaultPort = 8080
)
"""

TSX = """\
import { useState } from "react";

export interface Props {
	label: string;
}

/** A button that counts. */
export const Counter = ({ label }: Props) => {
	const [n, setN] = useState(0);
	return <button onClick={() => setN(n + 1)}>{label} {n}</button>;
};

function helper(): number {
	return 1;
}
"""

MD = """\
---
title: Front matter
# not a heading
---

Intro paragraph.

# Setup

## Install

Run the installer.

```sh
# not a heading either
make install
```

## Configure

### Environment

Set CODER_URL.

## Install

Second install section, same title.
"""


def lines_of(text: str, a: int, b: int) -> str:
    return "\n".join(text.split("\n")[a - 1 : b])


def assert_exact(text: str, pieces) -> None:
    for p in pieces:
        assert lines_of(text, p.start, p.end) == p.text


def test_go_symbols_and_doc_comments() -> None:
    pieces, clean = chunk_code(GO, "go")
    assert clean
    assert_exact(GO, pieces)
    # small declarations are packed into one chunk; every symbol is named
    assert len(pieces) == 1
    assert pieces[0].symbol == "Greet, Server, Server.Start, DefaultPort"
    assert (pieces[0].start, pieces[0].end) == (1, 23)


def test_large_symbols_split_with_overlap() -> None:
    body = "\n".join(f'\t\tOption{i}: "value {i} with some padding text",' for i in range(200))
    src = (
        "package big\n\n// Options lists every option.\nfunc Options() map[string]string {\n"
        f"\treturn map[string]string{{\n{body}\n\t}}\n}}\n\nfunc Small() {{}}\n"
    )
    pieces, _ = chunk_code(src, "go")
    assert_exact(src, pieces)
    opts = [p for p in pieces if p.symbol == "Options"]
    assert len(opts) > 5
    assert all(len(p.text) <= MAX_CHARS for p in pieces)
    assert opts[0].text.startswith("// Options lists")  # doc comment stays with its func
    for prev, nxt in zip(opts, opts[1:], strict=False):
        assert nxt.start <= prev.end  # windows overlap
    assert pieces[-1].symbol == "Small"


def test_tsx_symbols() -> None:
    big = (
        TSX
        + "\n"
        + "\n".join(f"export const C{i} = () => <div>{'x' * 60}</div>;" for i in range(40))
    )
    pieces, clean = chunk_code(big, "tsx")
    assert clean
    assert_exact(big, pieces)
    assert pieces[0].symbol.startswith("Props, Counter, helper, C0, ")
    assert pieces[-1].symbol.endswith(", C39")
    assert all(len(p.text) <= MAX_CHARS for p in pieces)


def test_no_grammar_falls_back_to_windows() -> None:
    src = "\n".join(f'variable "v{i}" {{ default = "{i}" }}' for i in range(300))
    pieces, clean = chunk_code(src, "terraform")
    assert clean and len(pieces) > 1
    assert_exact(src, pieces)
    assert all(p.symbol is None and len(p.text) <= MAX_CHARS for p in pieces)


def test_markdown_heading_sections() -> None:
    pieces = chunk_markdown(MD)
    assert_exact(MD, pieces)
    got = [(p.heading_path, p.anchor) for p in pieces]
    assert got == [
        ([], None),  # front matter + intro; "# not a heading" lines are ignored
        (["Setup", "Install"], "install"),
        (["Setup", "Configure", "Environment"], "environment"),
        (["Setup", "Install"], "install-1"),
    ]  # "# Setup" and "## Configure" have no body of their own and are dropped
    assert "# not a heading either" in pieces[1].text


def test_oversized_section_is_split() -> None:
    paras = "\n\n".join(f"Paragraph {i}. " + "words " * 50 for i in range(20))
    md = f"# Big\n\n{paras}\n\n# Next\n\nshort\n"
    pieces = chunk_markdown(md)
    assert_exact(md, pieces)
    big = [p for p in pieces if p.heading_path == ["Big"]]
    assert len(big) > 3 and all(len(p.text) <= MAX_CHARS for p in big)
    assert pieces[-1].heading_path == ["Next"]
    # paragraphs are not cut mid-way
    assert all(p.text.rstrip().endswith("words") or p.text.startswith("# Big") for p in big)


def test_secret_scan() -> None:
    aws = "AKIA" + "Q" * 16  # built at runtime so the repo holds no key-shaped string
    pem = (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        + "M" * 64
        + "\n"
        + "M" * 64
        + "\n-----END RSA PRIVATE KEY-----\n"
    )
    assert redact(f'const k = "{aws}"\nx := 1\n') == (
        f'const k = "{REDACTED}"\nx := 1\n',
        ["AWS access key"],
    )
    text, why = redact("a\n" + pem + "b\n")
    assert why == ["private key"] and "M" * 40 not in text
    assert text.count("\n") == ("a\n" + pem + "b\n").count("\n")  # line ranges stay valid
    assert redact('API_KEY = "x9Kd2LmQ7vZ4pR8tW1nB6yH3"\n')[0] == f'API_KEY = "{REDACTED}"\n'
    assert secret_file("deploy/.env") and secret_file("certs/server.pem")
    # harmless look-alikes stay as they are
    assert not secret_file(".env.example")
    for ok in [
        '// parses "-----BEGIN RSA PRIVATE KEY-----" blocks',
        'TokenCookie = "coder_session_token_23db1dde"',
        'password: "changeme-changeme-changeme"',
    ]:
        assert redact(ok) == (ok, [])


def git(repo: Path, *args: str) -> str:
    cmd = ["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "-C", str(repo), *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "corp"
    (repo / "docs" / "guide").mkdir(parents=True)
    (repo / "main.go").write_text(GO, encoding="utf-8")
    (repo / "ui.tsx").write_text(TSX, encoding="utf-8")
    (repo / "README.md").write_text("# Corp\n\nHello.\n", encoding="utf-8")
    (repo / "docs" / "guide" / "setup.md").write_text(MD, encoding="utf-8")
    (repo / "creds.go").write_text(
        f'package x\nconst k = "{"AKIA" + "Z" * 16}"\n', encoding="utf-8"
    )
    (repo / "skip_test.go").write_text("package x\n", encoding="utf-8")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    (tmp_path / "sources.toml").write_text(
        """
[[sources]]
name = "corp"
path = "corp"
kind = "repo"
include = ["*.go", "*.tsx", "*.md"]
exclude = ["*_test.go"]

[[sources]]
name = "corp-docs"
path = "corp/docs"
kind = "docs"
include = ["*.md"]
""",
        encoding="utf-8",
    )
    return repo


def run(config: Path) -> dict[str, tuple[list, Stats]]:
    sources = load_sources(config)
    out = {}
    for s in sources:
        st = Stats()
        out[s.name] = (list(ingest_source(s, nested_roots(s, sources), st)), st)
    return out


def test_ingest_sources(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    sha = git(repo, "rev-parse", "HEAD")
    res = run(tmp_path / "sources.toml")
    code, st = res["corp"]
    docs, dst = res["corp-docs"]

    assert st.skipped_secret == [] and st.redacted == ["creds.go"]
    assert {c.path for c in code} == {
        "README.md",
        "creds.go",
        "main.go",
        "ui.tsx",
    }  # docs/ belongs to corp-docs
    assert st.files == 4 and dst.files == 1
    creds = "".join(c.text for c in code if c.path == "creds.go")
    assert REDACTED in creds and "AKIA" not in creds
    for c in code:
        assert c.sha == sha
        assert c.uri == f"repo://corp@{sha}/{c.path}#L{c.start_line}-L{c.end_line}"
        assert re.fullmatch(r"repo://[\w-]+@[0-9a-f]{40}/\S+#L\d+-L\d+", c.uri)
    for c in docs:
        assert c.path == "guide/setup.md" and c.language == "markdown"
        assert re.fullmatch(r"doc://corp-docs/guide/setup\.md(#[\w-]+)?", c.uri)
    assert {c.uri for c in docs} >= {"doc://corp-docs/guide/setup.md#install-1"}
    for c in code + docs:
        if c.path == "creds.go":
            continue  # redacted, checked above
        text = (repo / ("docs/" if c.source == "corp-docs" else "") / c.path).read_text("utf-8")
        assert lines_of(text, c.start_line, c.end_line) == c.text

    # ids are deterministic across runs and unique
    again = run(tmp_path / "sources.toml")
    assert [c.id for c in code + docs] == [c.id for c in again["corp"][0] + again["corp-docs"][0]]
    assert len({c.id for c in code + docs}) == len(code + docs)


def test_cli_index_and_search(tmp_path: Path, capsys, monkeypatch) -> None:
    make_repo(tmp_path)
    db_path = tmp_path / "data" / "wingline.db"
    monkeypatch.setenv("WINGLINE_EMBEDDING", "stub")
    monkeypatch.setenv("WINGLINE_DB", str(db_path))
    _open.cache_clear()
    cli(["index", str(tmp_path / "sources.toml")])
    printed = capsys.readouterr().out
    assert re.search(
        r"corp\s+4\s+\d+\s+0\s+1\s+0", printed
    )  # files chunks skipped redacted parse-err
    db = store.connect(db_path)
    assert {s for s, _, _ in store.index_as_of(db)} == {"corp", "corp-docs"}
    n = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
    assert n > 0 and f"{n} chunks embedded" in printed

    cli(["index", str(tmp_path / "sources.toml")])  # unchanged corpus: nothing re-embedded
    assert f"0 chunks embedded, {n} unchanged, 0 removed" in capsys.readouterr().out

    cli(["search", "how do I install it?"])
    hits = capsys.readouterr().out.splitlines()
    assert 0 < len(hits) <= 8 and re.match(r"\d\.\d{4}  corp(-docs)?:\S+:\d+-\d+", hits[0])
    _open.cache_clear()
