# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI entry point. Binds to 127.0.0.1 only; SPEC §10 requires auth before binding elsewhere."""

import os

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from wingline.env import load_env

HOST = "127.0.0.1"

app = FastAPI(title="Wingline")
# The desktop webview is a different origin: Vite dev server, then Tauri on macOS and Windows.
DESKTOP_ORIGINS = ["http://localhost:5173", "tauri://localhost", "http://tauri.localhost"]
app.add_middleware(CORSMiddleware, allow_origins=DESKTOP_ORIGINS)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def main() -> None:
    load_env()
    uvicorn.run(app, host=HOST, port=int(os.environ.get("WINGLINE_PORT", "8765")))
