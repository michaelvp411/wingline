# SPDX-License-Identifier: AGPL-3.0-or-later
"""Secret scan on ingest (SPEC §10): files that look like they hold a credential are
skipped whole, with a warning, so they never reach the index or an LLM prompt.

ponytail: a short regex list, not a full scanner like gitleaks; if a real repo leaks a
credential shape this misses, add its pattern here (or shell out to gitleaks).
"""

import math
import re
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import PurePosixPath

SECRET_FILES = [".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa", "id_ed25519"]
SAFE_SUFFIXES = (".example", ".sample", ".template")

PATTERNS = {
    # a PEM header followed by key material, not just the header string in parsing code
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----\s*[A-Za-z0-9+/=]{40}"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})"),
    "Slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
}
# key = "value" where the key names a credential; flagged only if the value is high entropy
ASSIGNMENT = re.compile(
    r"(?i)(?:api[_-]?key|secret|token|passw(?:or)?d|access[_-]?key)[\w-]*[\"']?\s*[:=]\s*"
    r"[\"']([A-Za-z0-9+/_\-.=]{20,})[\"']"
)
SNAKE_CASE = re.compile(r"[a-z]+(?:_[a-z0-9]+)+")
MIN_ENTROPY = 3.5  # bits/char; random hex ~3.7-4, random base64 ~4.5+, words and placeholders lower


def _entropy(s: str) -> float:
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def secret_reason(rel_path: str, text: str) -> str | None:
    """Why this file looks like it holds a secret, or None."""
    name = PurePosixPath(rel_path).name
    if not name.endswith(SAFE_SUFFIXES) and any(fnmatchcase(name, g) for g in SECRET_FILES):
        return f"file name {name}"
    for label, rx in PATTERNS.items():
        if rx.search(text):
            return label
    for m in ASSIGNMENT.finditer(text):
        v = m.group(1)
        if SNAKE_CASE.fullmatch(v) or _entropy(v) < MIN_ENTROPY:
            continue  # an identifier like "coder_session_token", or a low-entropy placeholder
        if any(c.isdigit() for c in v) and any(c.isalpha() for c in v):
            return "high-entropy credential assignment"
    return None
