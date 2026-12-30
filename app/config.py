# SPDX-License-Identifier: Apache-2.0
"""Runtime config read from environment."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    api_token: str
    db_path: str
    host: str
    port: int
    max_content_bytes: int
    default_limit: int

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.environ.get("HUB_API_TOKEN", "").strip()
        if not token or token == "change-me-to-a-long-random-string":
            raise RuntimeError(
                "HUB_API_TOKEN must be set to a real secret. "
                "Generate with: python -c 'import secrets; print(secrets.token_urlsafe(32))'"
            )
        return cls(
            api_token=token,
            db_path=os.environ.get("HUB_DB_PATH", "/data/hub.sqlite"),
            host=os.environ.get("HUB_HOST", "127.0.0.1"),
            port=int(os.environ.get("HUB_PORT", "8080")),
            max_content_bytes=int(os.environ.get("HUB_MAX_CONTENT_BYTES", str(200 * 1024))),
            default_limit=int(os.environ.get("HUB_DEFAULT_LIMIT", "20")),
        )
