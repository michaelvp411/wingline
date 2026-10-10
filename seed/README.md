# Seed corpus

The stand-in "company" for tests and evals (TEST_PLAN §1): the public Coder
repository, https://github.com/coder/coder, including its public docs in `docs/`.
It's a placeholder. Nothing internal to any company goes here.

| File | Purpose |
|---|---|
| `SEED_LOCK` | Repo URL, full commit sha, commit date, and tag of the pinned corpus (TOML) |
| `fetch_seed.py` | Materializes `corpus/coder/` at exactly the pinned sha (stdlib Python, Mac and Windows) |
| `sources.toml` | Ingest config: per-source path, kind, and include/exclude globs |

## Fetch

```
npm run seed
```

or `python seed/fetch_seed.py` with any Python 3.12+ and `git` on PATH. It does a
shallow fetch of the pinned sha (about 200 MB checked out) and prints the
resulting sha. Running it again at the same sha does nothing; after a change to
`SEED_LOCK` it fetches the new sha.

`corpus/` is in `.gitignore`. The corpus is never committed to this repo.

To re-pin, take the values from git, never from memory:

```
git ls-remote https://github.com/coder/coder 'refs/tags/<tag>^{}'   # sha
git log -1 --format=%cI <sha>                                       # date, after fetching
```

Fixtures record the sha they were written against (`seed_lock`), so re-pinning
means re-checking their evidence.

## License of the ingested material

Read from the pinned tree (v2.38.0, `c3c6a672`):

- `LICENSE`: "GNU AFFERO GENERAL PUBLIC LICENSE, Version 3, 19 November 2007".
  It covers the repo, including `docs/`, which has no separate license (the docs
  README says Coder "is free and open source under the GNU Affero General Public
  License v3.0").
- `LICENSE.enterprise`: a separate source-available license for everything under
  the `enterprise/` directory. It grants use, copying, and modification, forbids
  circumventing license-key functionality or removing notices, and allows
  production use only under Coder's Terms of Service.
- Two small vendored MIT-licensed directories (`site/src/vendor/`,
  `coderd/cachecompress/`). `sources.toml` excludes `site/src/vendor/`.
  `coderd/cachecompress/compress.go` (one file) stays in.

Compatibility with how Wingline uses it:

- Wingline indexes the corpus locally, for testing and evaluation only. It does
  not modify, run, or redistribute Coder, so AGPL-3.0's obligations (which
  attach to conveying or network-serving a modified program) aren't triggered.
- Fixtures paraphrase and quote short excerpts with a pinned path and line
  citation, as TEST_PLAN §1 requires. Wingline is itself AGPL-3.0-or-later, so
  even the quoted excerpts sit under a compatible license.
- `enterprise/` is indexed because its features (audit logs, high availability,
  custom roles) are part of what a sales engineer gets asked about. Local,
  non-production indexing without modification fits `LICENSE.enterprise`. If
  that's not acceptable, add `"enterprise/*"` to the `coder` excludes in
  `sources.toml`.

This is an engineering reading of the license files, not legal advice.
