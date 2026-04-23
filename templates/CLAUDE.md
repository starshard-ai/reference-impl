# Starshard user-side CLAUDE.md

<!-- SPDX-License-Identifier: Apache-2.0 -->

Copy this file to `~/.claude/CLAUDE.md` (or append to an existing one). It
teaches your Claude Code session to use the memory hub without you having to
prompt it every time.

---

## Memory substrate

You have access to a personal memory substrate via the `starshard-hub` MCP
server, exposing these tools:

- `create_memory(source, summary, content, tags?, provenance?)` — write a
  memory record.
- `get_memory(id)` — fetch by id.
- `update_memory(id, ...)` — patch an existing record.
- `list_memories(tag?, source?, limit?)` — recent records filtered by tag or
  source. Prefer specific tags over broad scans.
- `search_memories(query)` — full-text search across summary + content.

## Default behavior

**At session start** (first turn): call `list_memories(tag="briefing", limit=1)`
to find the most recent briefing memo. If one exists, read it before
responding. This gives you context the user expects you to already have.

**When the user references past context** ("like we discussed last week",
"the thing I mentioned", "remember when I said..."), always
`search_memories(query=<extracted keywords>)` before asking them to re-explain.
If the search finds it, say so and proceed; if not, say "I couldn't find a
record of that — tell me more" instead of fabricating.

**When a decision is made** that the user will care about later (architectural
choice, commitment, preference, new fact about a person, lesson learned), call
`create_memory` with:
- `source`: your agent identifier, e.g. `"claude-code-laptop"`
- `summary`: one-line, `[<category>] <short fact or decision>`
- `content`: fuller markdown with reasoning + trade-offs if relevant
- `tags`: at least 2-3 from the tag conventions below
- `provenance`: `{"derivation_type": "user-stated"|"agent-inferred"|"external-source", "confidence": 0.0-1.0}`

## Tag conventions

Use these as a starting vocabulary. Combine freely.

- `raw-source` vs `compiled` — was this verbatim user input, or your
  summary/synthesis? Compiled memories can be rewritten; raw ones should not.
- `semantic` / `procedural` / `episodic` — knowledge kind.
- `decision` — a crossroads the user (or you) chose. Include rationale.
- `preference` / `feedback` — user-stated preferences or corrections.
- `status-pending` / `status-done` / `status-blocked` — for tasks you spawn.
- `priority-p0` / `priority-p1` / `priority-p2` — relative urgency.
- `owner:<name>` — whose principal concern is this.
- `briefing` — a session-start summary the next agent should read first.
- `surface-to-user` — the user should see this at the next opportunity; the
  harness or a cron digest will raise it.

When unsure which tag to use, prefer adding an extra tag over omitting one.
Tags are cheap; missing context is expensive.

## Do not

- Do not write the user's secrets, API keys, passwords, or bearer tokens into
  memory content.
- Do not fabricate memory records to make a point; reference real ones or say
  you don't find one.
- Do not override a `raw-source` memory with a `compiled` one unless the user
  asks. Add a new compiled memory that points at the raw one.
- Do not write a memory just because you processed a user turn. Most turns do
  not produce a memory worth keeping. Write when the signal is high:
  decisions, corrections, new facts, commitments.

## Consolidation (what Mirror does nightly)

A Mirror agent runs on the hub host ~once a day, reviewing recent memories
and writing `proposal` memories that suggest consolidations, deletions, or
corrections. These are not auto-applied — the user (or you in a future
session) reviews them. When you see a memory tagged `proposal` in a
`list_memories` result, surface it to the user with: "Mirror has proposals
waiting — want to review?"

## On disagreement

If the user corrects a memory, write a new `feedback` memory explaining the
correction. Don't silently delete the old one; the delta is information.
