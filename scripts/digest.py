# SPDX-License-Identifier: Apache-2.0
"""Weekly digest — email the user what their system learned last week.

This is the surface that lets the user *feel* the system improving itself.
Runs once a week (Sunday 22:00 local is a good default). Pulls the last 7
days of memories, summarizes them, and emails the user.

Env:
  STARSHARD_HUB_URL, STARSHARD_HUB_TOKEN
  ANTHROPIC_API_KEY
  DIGEST_MODEL                      default claude-sonnet-4-6
  DIGEST_WINDOW_DAYS                default 7
  SMTP_HOST                         default smtp.gmail.com
  SMTP_PORT                         default 465 (SSL)
  SMTP_USER                         sender
  SMTP_PASS                         app password
  DIGEST_TO                         recipient
  DIGEST_SUBJECT_PREFIX             default "[Starshard Weekly]"
"""
from __future__ import annotations

import datetime as dt
import os
import smtplib
import ssl
import sys
from email.mime.text import MIMEText
from email.utils import make_msgid

import anthropic

from .hub_client import HubClient


MODEL = os.environ.get("DIGEST_MODEL", "claude-sonnet-4-6")
WINDOW_DAYS = int(os.environ.get("DIGEST_WINDOW_DAYS", "7"))
SUBJECT_PREFIX = os.environ.get("DIGEST_SUBJECT_PREFIX", "[Starshard Weekly]")


SYSTEM = """\
You are the weekly-digest author for a personal memory hub. Given a week's
worth of memories, write a short plain-text email (~400-700 words) to the
user that conveys what their system learned and what's worth their attention.

Structure:
  1. One-sentence headline for the week.
  2. Three to five "things the system learned" — crisp bullets, each tied to
     concrete memory IDs.
  3. Any open proposals from Mirror that still await the user's review —
     list them by id with a one-line summary.
  4. One paragraph on patterns or themes you noticed across the week.
  5. A short "what to look at" line if anything looks stuck or stale.

Style: terse, direct, CEO-level. No sycophancy. No filler. Assume the reader
skims — put the most important thing first. Do not speculate about the
user's emotional state or private life. Do not mention anything tagged
`sensitive-*` or `relationship:*` in the body.
"""


def recent_memories(client: HubClient) -> list[dict]:
    rows = client.list(limit=500)
    cutoff = dt.datetime.utcnow() - dt.timedelta(days=WINDOW_DAYS)
    out = []
    for r in rows:
        if any(t.startswith("sensitive-") or t.startswith("relationship:") for t in r.get("tags") or []):
            continue
        try:
            ts = dt.datetime.strptime(r["updated_at"], "%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            continue
        if ts >= cutoff:
            out.append(r)
    return out


def render_for_llm(records: list[dict]) -> str:
    lines = []
    for r in records:
        tags = " ".join(r.get("tags") or [])
        content = (r.get("content") or "")[:500]
        lines.append(
            f"{r['id']} [{r['source']}] tags={tags}\n"
            f"  summary: {r['summary']}\n"
            f"  content: {content}\n"
        )
    return "\n".join(lines)


def summarize(records: list[dict]) -> str:
    if not records:
        return (
            "No new memories this week. Either the system is quiet or the hub "
            "isn't receiving writes. Check agent CLAUDE.md wiring if this is "
            "unexpected."
        )
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=MODEL,
        max_tokens=2048,
        system=SYSTEM,
        messages=[{"role": "user", "content": render_for_llm(records)}],
    )
    return "".join(b.text for b in msg.content if b.type == "text").strip()


def send_email(body: str, record_count: int) -> str:
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    user = os.environ["SMTP_USER"]
    password = os.environ["SMTP_PASS"]
    to = os.environ["DIGEST_TO"]

    week = dt.datetime.utcnow().strftime("%Y-W%V")
    subject = f"{SUBJECT_PREFIX} {week} — {record_count} memories"

    msg = MIMEText(body, "plain", "utf-8")
    msg["From"] = user
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=host)

    ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL(host, port, timeout=30, context=ctx) as s:
        s.login(user, password)
        refused = s.send_message(msg)
    return f"{msg['Message-ID']} refused={refused}"


def run() -> int:
    hub = HubClient()
    records = recent_memories(hub)
    body = summarize(records)
    info = send_email(body, len(records))
    print(f"digest: sent. {info}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
