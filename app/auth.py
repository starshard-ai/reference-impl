# SPDX-License-Identifier: Apache-2.0
"""Bearer-token middleware.

Per SAFETY-CHARTER.md §Agent-permission-matrix, the memory hub authenticates
at the agent level (single shared bearer token) rather than per-user. A later
release (Phase 1+) may introduce per-agent or per-user tokens; in Phase 0 the
simpler model is sufficient since the hub is typically fronted by Cloudflare
Access which provides a separate identity layer.
"""
from __future__ import annotations

import hmac

from fastapi import HTTPException, Request


def require_bearer(request: Request, expected_token: str) -> None:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    presented = header[len("Bearer ") :].strip()
    # Constant-time compare to avoid timing side channel.
    if not hmac.compare_digest(presented, expected_token):
        raise HTTPException(status_code=401, detail="invalid token")
