# SPDX-License-Identifier: Apache-2.0
"""Assumption-layer conflict checker (Brian Williams ATMS-inspired).

Background
----------
Each memory record in v0.3+ carries an optional `assumptions` list — the
implicit preconditions a fact rests on. Per de Kleer/Williams assumption-
based truth maintenance, the interesting question for conflict detection is
not embedding similarity between memories, but entailment relationships
between assumption sets. Two memories can look textually unrelated yet
silently conflict if their assumption layers disagree (classic example:
"use account A" vs "use account B" — embedding distance large, assumption
conflict clear).

This script reads recent memories, asks an LLM to find assumption-layer
conflicts, and surfaces proposals for user review — never auto-applied.
Unlike embedding-similarity dedup (handled in Mirror), this looks at
logical compatibility.

Env:
  STARSHARD_HUB_URL, STARSHARD_HUB_TOKEN    — hub creds
  ANTHROPIC_API_KEY                         — Claude API key
  ASSUMPTION_CHECKER_MODEL                  — default claude-sonnet-4-6
  ASSUMPTION_CHECKER_WINDOW_HOURS           — default 48
  ASSUMPTION_CHECKER_MAX_RECORDS            — default 100
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import anthropic

from .filters import drop_sensitive
from .hub_client import HubClient


MODEL = os.environ.get("ASSUMPTION_CHECKER_MODEL", "claude-sonnet-4-6")
WINDOW_HOURS = int(os.environ.get("ASSUMPTION_CHECKER_WINDOW_HOURS", "48"))
MAX_RECORDS = int(os.environ.get("ASSUMPTION_CHECKER_MAX_RECORDS", "100"))
DRY_RUN = os.environ.get("ASSUMPTION_CHECKER_DRY_RUN", "").lower() in ("1", "true", "yes")


SYSTEM = """\
You are the assumption-layer conflict checker for a personal memory hub.
Each memory record optionally carries an "assumptions" list — the implicit
preconditions the memory rests on. You look for logical conflicts between
assumptions across memories, NOT surface-level textual similarity.

A classic conflict pattern: memory A claims "use X", memory B claims "use
Y", and both have assumptions that depend on the other being false. The
surface text may not overlap at all, but the assumption layers do.

Do NOT flag:
  - Memories with empty assumption lists (you have no signal)
  - Memories from the same session sequence where B is clearly a refinement of A
  - Memories explicitly linked via supersedes / superseded_by (already resolved)
  - Conflicts across sensitive-tagged memories (they've been filtered out)

Output JSON:
{
  "conflicts": [
    {
      "memory_ids": [mem_id_a, mem_id_b, ...],
      "conflicting_assumptions": ["assumption text from A", "assumption text from B"],
      "rationale": "one-paragraph plain-English explanation of the conflict at the assumption level",
      "suggested_resolution": "short imperative — e.g., 'supersede A with B and explicitly invalidate the assumption X'"
    }
  ]
}

Max 5 conflicts per run. If you find none, output {"conflicts": []}.
"""


def recent_with_assumptions(client: HubClient) -> list[dict]:
    rows = client.list(limit=MAX_RECORDS)
    rows = drop_sensitive(rows)
    cutoff = dt.datetime.utcnow() - dt.timedelta(hours=WINDOW_HOURS)
    out = []
    for r in rows:
        if not (r.get("assumptions") or []):
            continue  # no signal without assumption annotations
        if r.get("superseded_by"):
            continue  # already resolved
        try:
            ts = dt.datetime.strptime(r["updated_at"], "%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            continue
        if ts >= cutoff:
            out.append(r)
    return out


def render(records: list[dict]) -> str:
    lines = []
    for r in records:
        asm = "\n    - ".join(r.get("assumptions") or [])
        lines.append(
            f"--- {r['id']} [{r['source']}]\n"
            f"summary: {r['summary']}\n"
            f"assumptions:\n    - {asm}\n"
            f"supersedes: {r.get('supersedes')}\n"
        )
    return "\n".join(lines)


def _extract_json(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        lines = t.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines)
    return t


def _format_md(conflicts: list[dict], n_scanned: int) -> str:
    lines = ["# Assumption-layer conflict proposals", ""]
    for i, c in enumerate(conflicts, 1):
        lines.append(f"## Conflict {i}")
        lines.append("")
        lines.append(f"**Memories**: {', '.join(c.get('memory_ids') or [])}")
        lines.append("")
        conflicting = c.get("conflicting_assumptions") or []
        if conflicting:
            lines.append("**Conflicting assumptions**:")
            for ca in conflicting:
                lines.append(f"- {ca}")
            lines.append("")
        lines.append(f"**Rationale**: {c.get('rationale', '')}")
        lines.append("")
        lines.append(f"**Suggested resolution**: {c.get('suggested_resolution', '')}")
        lines.append("")
    lines.append("---")
    lines.append(f"Scanned {n_scanned} memories with non-empty assumptions in the last {WINDOW_HOURS}h.")
    return "\n".join(lines)


def run() -> int:
    hub = HubClient()
    records = recent_with_assumptions(hub)
    if len(records) < 2:
        print(f"assumption_checker: only {len(records)} records have assumptions — skipping.")
        return 0

    print(f"assumption_checker: reviewing {len(records)} records (dry_run={DRY_RUN})...")
    rendered = render(records)
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=MODEL,
        max_tokens=4096,
        system=SYSTEM,
        messages=[{"role": "user", "content": rendered}],
    )
    raw = "".join(b.text for b in msg.content if b.type == "text")
    try:
        parsed = json.loads(_extract_json(raw))
    except Exception as e:
        print(f"assumption_checker: model output not valid JSON. err={e}", file=sys.stderr)
        print(raw[:500], file=sys.stderr)
        return 1
    conflicts = parsed.get("conflicts", [])
    if not conflicts:
        print("assumption_checker: no conflicts found.")
        return 0

    body = _format_md(conflicts, len(records))
    if DRY_RUN:
        print("=== DRY RUN ===")
        print(body)
        return 0

    payload = {
        "source": "assumption-checker",
        "summary": f"[Assumption checker] {len(conflicts)} assumption-layer conflict(s) found",
        "content": body,
        "tags": [
            "proposal", "awaits-user-approval", "assumption-conflict",
            "compiled", "semantic", "owner:macheng",
        ],
        "assumptions": ["a human reviews before any memory is modified"],
        "provenance": {
            "derivation_type": "agent-inferred",
            "confidence": 0.65,
            "source_session_id": f"assumption-checker-{dt.datetime.utcnow().isoformat()}Z",
        },
    }
    new = hub.create(**payload)
    print(f"assumption_checker: wrote {new.get('id','?')} with {len(conflicts)} conflicts.")
    return 0


if __name__ == "__main__":
    sys.exit(run())
