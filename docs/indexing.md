# Indexing your own repos and docs

Wingline answers from an index of your code and docs. `wingline index` builds it from a
`sources.toml` that lists what to read. Nothing is uploaded: indexing reads local
checkouts only (SPEC §10).

## 1. Check out what you want indexed

Clone each repo (or docs repo) somewhere on the machine and keep it on the branch you
want answers from, usually the default branch. Each chunk records the checkout's commit
(`git rev-parse HEAD`), so citations point at an exact version. Uncommitted edits are
indexed too but carry the HEAD sha, so index a clean checkout.

## 2. Write a sources.toml

One `[[sources]]` table per source. `path` is relative to the sources.toml file (or
absolute). `kind = "repo"` gives line-range citations
(`repo://<name>@<sha>/<path>#L<a>-L<b>`); `kind = "docs"` gives heading citations
(`doc://<name>/<path>#<heading-anchor>`).

```toml
[[sources]]
name = "api"                    # appears in citations; keep it short and stable
path = "../src/acme-api"
kind = "repo"
include = ["*.go", "*.ts", "*.tsx", "README.md", "deploy/*.yaml"]
exclude = ["*_test.go", "*.test.ts", "*/vendor/*", "*/node_modules/*", "*.pb.go"]

[[sources]]
name = "docs"
path = "../src/acme-docs/content"
kind = "docs"
include = ["*.md"]
```

Globs are Python `fnmatch` patterns, matched case-sensitively against each file's path
relative to `path`, with `/` separators. `*` also matches `/`, so `*.go` means every Go
file at any depth and `*/vendor/*` drops every vendor directory. A file is indexed when
it matches an include and no exclude. List text file types in `include` (an allowlist),
so binaries and lockfiles never get in. When one source sits inside another (docs inside
a repo), each file is indexed once, by the innermost source.

[seed/sources.toml](../seed/sources.toml) is a full example for the seed corpus.

What gets chunked how:

- Go, TypeScript, and TSX: split at top-level declarations (functions, methods, types,
  consts, exported components) using tree-sitter, with doc comments kept on their
  declaration. Small neighbors are packed together; a declaration longer than the
  chunk cap is cut into overlapping windows.
- Markdown: one chunk per heading section, with the heading path. Long sections are
  split at paragraph breaks.
- Anything else (Terraform, YAML, ...): overlapping line windows.

Chunks are capped at about 1,500 characters (a single longer line stays whole).

Secrets never reach the index. Files named like secrets (`.env`, `*.pem`, key files) are
skipped whole. In any other file, credential-looking values (private key blocks, cloud,
GitHub, or Slack tokens, `api_key = "<random string>"` assignments) are replaced with
`[REDACTED]` and the rest of the file is indexed; each such file is named in a warning and
counted in the `redacted` column.

## 3. Run it

From the Wingline checkout:

```sh
uv run --directory services/backend wingline index /path/to/sources.toml
```

It prints, per source, the files indexed, chunks found, files skipped as secrets,
files with syntax the grammar didn't fully parse (still chunked), and seconds taken, then
how many chunks were embedded, kept, and removed. For the seed corpus, `npm run seed`
then `npm run index`.

The index is one SQLite file, `data/wingline.db` in the Wingline checkout by default
(`--db` or `WINGLINE_DB` to put it elsewhere). Chunks are embedded locally with a small
ONNX model (decision D17); the model (~90 MB) downloads from Hugging Face on the first
run and is cached. The first index of the seed corpus (about 27,700 chunks) takes the
longest; re-runs embed only chunks whose content changed, so they take seconds to minutes.
An interrupted run resumes where it stopped.

To check what retrieval finds:

```sh
uv run --directory services/backend wingline search "does it support OIDC SSO?"
```

It prints the top 8 chunks as `score  source:path:start-end  symbol-or-heading`.

## 4. Keep it fresh (decision D9)

There is no built-in scheduler. Re-run the command after the code changes, or let git
or the OS do it. Replace the paths below with yours.

Git `post-merge` hook, re-indexing after every `git pull` in an indexed repo. Save as
`.git/hooks/post-merge` in that repo and make it executable (`chmod +x`; Git for Windows
runs it too):

```sh
#!/bin/sh
uv run --directory "$HOME/wingline/services/backend" wingline index "$HOME/wingline/sources.toml" >/dev/null 2>&1 &
```

macOS or Linux cron, pulling and re-indexing hourly (`crontab -e`; use the full path to
`uv` if cron's PATH lacks it):

```sh
0 * * * * git -C "$HOME/src/acme-api" pull -q && uv run --directory "$HOME/wingline/services/backend" wingline index "$HOME/wingline/sources.toml"
```

Windows Task Scheduler, hourly (one line in PowerShell or cmd):

```powershell
schtasks /Create /SC HOURLY /TN "Wingline index" /TR "cmd /c git -C C:\src\acme-api pull -q && uv run --directory C:\wingline\services\backend wingline index C:\wingline\sources.toml"
```

## What's in the index

`data/wingline.db` holds every chunk (`id`, `source`, `path`, `language`, `symbol`,
`heading_path`, `sha`, `start_line`, `end_line`, `text`, `uri`; `text` is exactly lines
`start_line` to `end_line` of the file), an FTS5 keyword index, a sqlite-vec vector
table, and each source's commit and indexing time ("index as of"). Changing the
embedding model re-embeds everything on the next run. `data/` is gitignored; the index
is never committed.
