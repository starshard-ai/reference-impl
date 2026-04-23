# SPDX-License-Identifier: Apache-2.0
"""Pytest fixtures — in-memory SQLite store + FastAPI client per test."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Store
from app.main import create_app

TOKEN = "test-token-please-do-not-use-in-prod"


@pytest.fixture()
def store(tmp_path) -> Store:
    db = tmp_path / "hub.sqlite"
    s = Store(str(db))
    yield s
    s.close()


@pytest.fixture()
def settings() -> Settings:
    return Settings(
        api_token=TOKEN,
        db_path=":memory:",
        host="127.0.0.1",
        port=0,
        max_content_bytes=10_000,
        default_limit=20,
    )


@pytest.fixture()
def client(settings, store) -> TestClient:
    app = create_app(settings=settings, store=store)
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    return c


@pytest.fixture()
def unauth_client(settings, store) -> TestClient:
    app = create_app(settings=settings, store=store)
    return TestClient(app)
