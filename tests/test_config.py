# SPDX-License-Identifier: Apache-2.0
"""Loopback defaults in the app settings and compose.yaml."""
from __future__ import annotations

from pathlib import Path

from app.config import Settings


def test_host_defaults_to_loopback(monkeypatch):
    monkeypatch.setenv("HUB_API_TOKEN", "test-token")
    monkeypatch.delenv("HUB_HOST", raising=False)
    assert Settings.from_env().host == "127.0.0.1"


def test_compose_publishes_on_loopback_by_default():
    # Guards the text of the mapping only; it does not prove network isolation.
    compose = Path(__file__).parent.parent / "compose.yaml"
    lines = [line.strip() for line in compose.read_text(encoding="utf-8").splitlines()]
    ports = lines[lines.index("ports:") + 1 : lines.index("environment:")]
    assert [p for p in ports if not p.startswith("#")] == [
        '- "${HUB_PUBLISH_HOST:-127.0.0.1}:8080:8080"'
    ]
