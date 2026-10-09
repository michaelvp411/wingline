# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI entry point. Binds to 127.0.0.1 only; SPEC §10 requires auth before binding elsewhere."""

import os

import uvicorn
from fastapi import FastAPI

HOST = "127.0.0.1"

app = FastAPI(title="Wingline")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def main() -> None:
    uvicorn.run(app, host=HOST, port=int(os.environ.get("WINGLINE_PORT", "8765")))
