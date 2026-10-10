# SPDX-License-Identifier: AGPL-3.0-or-later
"""Materialize the seed corpus at the sha pinned in SEED_LOCK. Stdlib only.

Usage: python seed/fetch_seed.py   (or: npm run seed)
"""

import subprocess
import tomllib
from pathlib import Path

SEED = Path(__file__).resolve().parent
DEST = SEED / "corpus" / "coder"


def git(*args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(DEST), *args], check=True, capture_output=True, text=True
    )
    return out.stdout.strip()


def head() -> str | None:
    try:
        return git("rev-parse", "HEAD")
    except subprocess.CalledProcessError:
        return None


def main() -> None:
    lock = tomllib.loads((SEED / "SEED_LOCK").read_text(encoding="utf-8"))
    sha = lock["sha"]
    # ponytail: trusts HEAD and ignores local edits under corpus/; if a hand-edited
    # corpus ever skews an eval, checkout -f here too.
    if (DEST / ".git").is_dir() and head() == sha:
        print(f"seed corpus already at {sha}")
        return
    DEST.mkdir(parents=True, exist_ok=True)
    git("init", "-q")
    # Same bytes on every OS (no CRLF rewrite) and deep paths work on Windows.
    git("config", "core.autocrlf", "false")
    git("config", "core.longpaths", "true")
    print(f"fetching {lock['repo']} @ {sha} ({lock.get('tag', 'no tag')})")
    git("fetch", "-q", "--depth", "1", lock["repo"], sha)
    git("checkout", "-q", "-f", "FETCH_HEAD")
    print(f"seed corpus at {head()}")


if __name__ == "__main__":
    main()
