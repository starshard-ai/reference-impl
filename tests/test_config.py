# SPDX-License-Identifier: Apache-2.0
"""Settings defaults read from the environment."""
from __future__ import annotations

from app.config import Settings


def test_host_defaults_to_loopback(monkeypatch):
    monkeypatch.setenv("HUB_API_TOKEN", "test-token")
    monkeypatch.delenv("HUB_HOST", raising=False)
    assert Settings.from_env().host == "127.0.0.1"
