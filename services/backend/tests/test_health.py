# SPDX-License-Identifier: AGPL-3.0-or-later
from fastapi.testclient import TestClient

from wingline.app import HOST, app


def test_health() -> None:
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_binds_localhost_only() -> None:
    assert HOST == "127.0.0.1"
