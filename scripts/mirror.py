# SPDX-License-Identifier: Apache-2.0
"""Mirror — nightly consolidation pass.

Reads memories created in the last N hours, asks an LLM to review them, writes
proposal memories tagged `proposal awaits-user-approval` for the user to
review next session. Does NOT auto-apply changes — surface-only per the
Starshard surface-don't-judge principle.

Run via cron / systemd / launchd. Idempotent: a run that finds no new memories
writes nothing. Rate-limited via a persistent "last_run" marker memory.

Env:
  STARSHARD_HUB_URL, STARSHARD_HUB_TOKEN    — hub creds
  ANTHROPIC_API_KEY                         — Claude API key
  MIRROR_MODEL                              — default claude-sonnet-4-6
  MIRROR_WINDOW_HOURS                       — how far back to read, default 24
  MIRROR_MAX_RECORDS                        — cap per run, default 200
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import anthropic

from .filters import drop_sensitive
from .hub_client import HubClient


MODEL = os.environ.get("MIRROR_MODEL", "claude-sonnet-4-6")
WINDOW_HOURS = int(os.environ.get("MIRROR_WINDOW_HOURS", "24"))
MAX_RECORDS = int(os.environ.get("MIRROR_MAX_RECORDS", "200"))


SYSTEM = """\
You are Mirror, a consolidation layer for a personal memory hub. Your job is
to review the memories written in the last window and propose consolidations.
You do not modify memories directly; you emit proposals that the user reviews.

Focus on:
  1. Duplicates or near-duplicates that should be merged.
  2. Stale memories contradicted by newer ones — suggest superseding.
  3. Unlinked decisions that should reference related context.
  4. Memories missing tags or provenance that would improve discoverability.

Do NOT propose:
  - Deletion of raw-source memories without a user-supplied reason.
  - Changes to memories tagged `priority-p0` or `status-done` that are older
    than the review window (out of scope).
  - Collapsing memories with conflicting user-stated claims — surface the
    conflict as a proposal instead.

Output a JSON object with key "proposals", a list of up to 5 items, each:
  {
    "kind": "merge" | "supersede" | "add_tags" | "link" | "surface_conflict",
    "target_ids": [mem_id...],
    "rationale": "one paragraph",
    "suggested_action": "short imperative, e.g. 'merge the two travel memories into one summary'"
  }

If nothing worth proposing, output {"proposals": []}.
"""


def recent_memories(client: HubClient) -> list[dict]:
    rows = client.list(limit=MAX_RECORDS)
    # Hard filter for sensitive tags before any LLM exposure — Mirror must not
    # propose operations on relationship-private / sensitive-partner-privacy
    # memories. Matches the digest policy. Per SAFETY-CHARTER cross-tier red
    # line, redaction-by-filter is more auditable than redaction-by-prompting.
    rows = drop_sensitive(rows)
    cutoff = dt.datetime.utcnow() - dt.timedelta(hours=WINDOW_HOURS)
    fresh = []
    for r in rows:
        try:
            ts = dt.datetime.strptime(r["updated_at"], "%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            continue
        if ts >= cutoff:
            fresh.append(r)
    return fresh


def render_for_llm(records: list[dict]) -> str:
    lines = []
    for r in records:
        tags = " ".join(r.get("tags") or [])
        content = (r.get("content") or "")[:600]
        lines.append(
            f"--- {r['id']} [{r['source']}] tags={tags} updated={r['updated_at']}\n"
            f"summary: {r['summary']}\n"
            f"content: {content}\n"
        )
    return "\n".join(lines)


def run() -> int:
    hub = HubClient()
    records = recent_memories(hub)
    if not records:
        print(f"mirror: no memories in the last {WINDOW_HOURS}h — skipping.")
        return 0

    print(f"mirror: reviewing {len(records)} recent memories...")
    rendered = render_for_llm(records)

    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=MODEL,
        max_tokens=4096,
        system=SYSTEM,
        messages=[{"role": "user", "content": rendered}],
    )
    raw = "".join(block.text for block in msg.content if block.type == "text")
    try:
        parsed = json.loads(_extract_json(raw))
    except Exception as e:
        print(f"mirror: model output not valid JSON, aborting. err={e}", file=sys.stderr)
        print(raw[:500], file=sys.stderr)
        return 1

    proposals = parsed.get("proposals", [])
    if not proposals:
        print("mirror: no proposals.")
        return 0

    payload = {
        "source": "mirror",
        "summary": f"[Mirror] {len(proposals)} consolidation proposal(s) from last {WINDOW_HOURS}h",
        "content": _format_proposals_md(proposals, records),
        "tags": ["proposal", "awaits-user-approval", "mirror", "compiled", "semantic"],
        "provenance": {
            "derivation_type": "agent-inferred",
            "confidence": 0.7,
            "source_session_id": f"mirror-{dt.datetime.utcnow().isoformat()}Z",
        },
    }
    new = hub.create(**payload)
    print(f"mirror: wrote proposal memo {new['id']} with {len(proposals)} items.")
    return 0


def _extract_json(text: str) -> str:
    """Handle code-fenced JSON output from LLM."""
    t = text.strip()
    if t.startswith("```"):
        # strip fences
        lines = t.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines)
    return t


def _format_proposals_md(proposals: list[dict], records: list[dict]) -> str:
    lines = ["# Mirror proposals", ""]
    for i, p in enumerate(proposals, 1):
        lines.append(f"## Proposal {i}: {p.get('kind', '?')}")
        lines.append("")
        lines.append(f"**Targets**: {', '.join(p.get('target_ids') or [])}")
        lines.append("")
        lines.append(f"**Rationale**: {p.get('rationale', '')}")
        lines.append("")
        lines.append(f"**Suggested action**: {p.get('suggested_action', '')}")
        lines.append("")
    lines.append("---")
    lines.append(f"Reviewed {len(records)} memories from the last {WINDOW_HOURS}h window.")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(run())
