# SPDX-License-Identifier: AGPL-3.0-or-later
from fastapi.testclient import TestClient

from wingline.app import DESKTOP_ORIGINS, HOST, app


def test_health() -> None:
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_binds_localhost_only() -> None:
    assert HOST == "127.0.0.1"


def test_desktop_origins_allowed() -> None:
    client = TestClient(app)
    for origin in DESKTOP_ORIGINS:
        r = client.get("/health", headers={"Origin": origin})
        assert r.headers["access-control-allow-origin"] == origin
    r = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers
