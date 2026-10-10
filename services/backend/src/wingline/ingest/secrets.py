# SPDX-License-Identifier: AGPL-3.0-or-later
"""Secret scan on ingest (SPEC §10), so credentials never reach the index or an LLM prompt.

Files named like secrets (.env, *.pem, ...) are skipped whole. Anywhere else, only the
credential-looking value is replaced with [REDACTED] and the rest of the file is indexed.
Newlines are kept, so chunk line ranges still match the file.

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

REDACTED = "[REDACTED]"
PATTERNS = {
    # a PEM block with key material, not just the header string in parsing code
    "private key": re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----\s*[A-Za-z0-9+/=]{40}[\s\S]*?"
        r"(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    ),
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


def secret_file(rel_path: str) -> bool:
    """True for files whose whole content is a secret (skip them)."""
    name = PurePosixPath(rel_path).name
    return not name.endswith(SAFE_SUFFIXES) and any(fnmatchcase(name, g) for g in SECRET_FILES)


def _is_credential(v: str) -> bool:
    if SNAKE_CASE.fullmatch(v) or _entropy(v) < MIN_ENTROPY:
        return False  # an identifier like "coder_session_token", or a low-entropy placeholder
    return any(c.isdigit() for c in v) and any(c.isalpha() for c in v)


def redact(text: str) -> tuple[str, list[str]]:
    """Replace credential-looking values with [REDACTED]; return (text, reasons found)."""
    reasons: list[str] = []

    def blank(label: str):
        def sub(m: re.Match) -> str:
            reasons.append(label)
            return REDACTED + "\n" * m.group(0).count("\n")

        return sub

    for label, rx in PATTERNS.items():
        text = rx.sub(blank(label), text)

    def assignment(m: re.Match) -> str:
        if not _is_credential(m.group(1)):
            return m.group(0)
        reasons.append("high-entropy credential assignment")
        a, b = m.span(1)
        start = m.start()
        return m.group(0)[: a - start] + REDACTED + m.group(0)[b - start :]

    return ASSIGNMENT.sub(assignment, text), reasons
