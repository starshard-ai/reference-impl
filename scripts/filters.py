# SPDX-License-Identifier: Apache-2.0
"""Shared filters used by mirror + digest.

The sensitive-tag filter is applied at fetch time (not prompt-level) so the
LLM never sees content tagged `sensitive-*` or `relationship:*`, per
SAFETY-CHARTER.md cross-tier red-line policy. A later release may widen the
filter; keep the list in one place.
"""
from __future__ import annotations

SENSITIVE_TAG_PREFIXES = (
    "sensitive-",
    "relationship:",
    "tier-0-private",
)


def is_sensitive(record: dict) -> bool:
    tags = record.get("tags") or []
    for t in tags:
        if not isinstance(t, str):
            continue
        lower = t.lower()
        for prefix in SENSITIVE_TAG_PREFIXES:
            if lower.startswith(prefix):
                return True
    return False


def drop_sensitive(records: list[dict]) -> list[dict]:
    return [r for r in records if not is_sensitive(r)]
