# SPDX-License-Identifier: Apache-2.0
"""Thin HTTP client for the memory hub, shared by mirror + digest.

Reads credentials from env:
  STARSHARD_HUB_URL    e.g. http://localhost:8080
  STARSHARD_HUB_TOKEN  the bearer
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterable


class HubClient:
    def __init__(self, url: str | None = None, token: str | None = None, timeout: int = 15):
        self.url = (url or os.environ["STARSHARD_HUB_URL"]).rstrip("/")
        self.token = token or os.environ["STARSHARD_HUB_TOKEN"]
        self.timeout = timeout

    def _req(self, method: str, path: str, body: dict | None = None, query: dict | None = None) -> Any:
        full = self.url + path
        if query:
            full += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            full,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"hub {method} {path} HTTP {e.code}: {detail}") from None

    def create(self, **fields) -> dict:
        return self._req("POST", "/memory", body=fields)

    def get(self, mem_id: str) -> dict:
        return self._req("GET", f"/memory/{mem_id}")

    def list(self, *, tag: str | None = None, source: str | None = None, limit: int = 100) -> list[dict]:
        return self._req("GET", "/memory", query={"tag": tag, "source": source, "limit": limit}) or []

    def search(self, query: str, limit: int = 50) -> list[dict]:
        return self._req("POST", "/memory/search", body={"query": query, "limit": limit}) or []
