# SPDX-License-Identifier: AGPL-3.0-or-later
"""Load the gitignored repo-root .env (API keys, WINGLINE_* settings) at startup.

Variables already in the environment win, so a shell export or CI secret overrides the
file. Format: KEY=value lines; blank lines and # comments are skipped; one pair of
surrounding quotes is stripped. Values are never logged.
"""

import os
from pathlib import Path

REPO_ENV = Path(__file__).resolve().parents[4] / ".env"
# ponytail: repo-root .env for the dev checkout; the packaged app (M5) needs a per-user
# config dir or the OS keychain instead.


def load_env(path: Path = REPO_ENV) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not key or key.startswith("#"):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)
