# Starshard memory hub — Phase 0 reference implementation

<!-- SPDX-License-Identifier: Apache-2.0 -->

A minimal, readable reference server for the memory substrate described in
[`starshard-ai/architecture-v1`](https://github.com/starshard-ai/architecture-v1).

Phase 0 scope:

- SQLite-backed memory records (id, source, tags, summary, content,
  provenance, timestamps, version, archived)
- Five core tools exposed over REST and a JSON-RPC MCP bridge:
  `create_memory`, `get_memory`, `update_memory`, `list_memories`,
  `search_memories`
- Bearer-token auth on every request (single shared secret)
- Full-text search via SQLite FTS5
- One-command bringup via `docker compose`

Out of scope for Phase 0: dispatch layer, Mirror consolidation, ambient
capture. See the architecture repo for the full picture.

## Quick start

```sh
# 1. Generate a strong bearer token
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
# Save it somewhere safe; agents will need it.

# 2. Set env + start
cp .env.example .env
# edit .env and set HUB_API_TOKEN to the value from step 1
export $(grep -v '^#' .env | xargs)   # or use a dotenv loader
docker compose up --build -d

# 3. Health check
curl -s http://localhost:8080/healthz
# -> {"ok":true,"version":"0.1.0"}

# 4. Round-trip
TOKEN="$HUB_API_TOKEN"
curl -sH "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"source":"demo","summary":"hello","content":"first memory","tags":["demo"]}' \
     http://localhost:8080/memory
# -> {"id":"mem_...", "summary":"hello", ...}

curl -sH "Authorization: Bearer $TOKEN" \
     "http://localhost:8080/memory?tag=demo"
# -> [ {...} ]
```

## Running without Docker

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export HUB_API_TOKEN=<your token>
export HUB_DB_PATH=./data/hub.sqlite
mkdir -p data
uvicorn --factory app.main:create_app --host 127.0.0.1 --port 8080
```

## REST surface

| Method | Path               | Purpose            |
|--------|--------------------|--------------------|
| POST   | `/memory`          | create_memory      |
| GET    | `/memory/{id}`     | get_memory         |
| PATCH  | `/memory/{id}`     | update_memory      |
| GET    | `/memory`          | list_memories      |
| POST   | `/memory/search`   | search_memories    |
| POST   | `/mcp`             | MCP JSON-RPC       |
| GET    | `/healthz`         | liveness (no auth) |

All endpoints except `/healthz` require `Authorization: Bearer <HUB_API_TOKEN>`.

## MCP wiring

The `/mcp` endpoint accepts standard JSON-RPC 2.0 payloads for `initialize`,
`tools/list`, and `tools/call`. Any MCP client that speaks HTTP can connect.
Example client-side config snippet:

```json
{
  "mcpServers": {
    "starshard-hub": {
      "type": "http",
      "url": "http://localhost:8080/mcp",
      "headers": {
        "Authorization": "Bearer <your HUB_API_TOKEN>"
      }
    }
  }
}
```

The full MCP streamable-HTTP transport (SSE, resumable streams) is deferred to
v0.2. See [`SPEC-GAPS.md`](./SPEC-GAPS.md) §2 for the decision.

## Tests

```sh
pip install -r requirements-dev.txt
export HUB_API_TOKEN=test-token
pytest -q
```

13 tests covering REST + MCP bridge + auth + archive semantics + content-size
limits + FTS search.

## Going public (Cloudflare Tunnel + Access)

See [`INSTALL.md`](./INSTALL.md) for a step-by-step walkthrough that takes you
from a local-only hub to `https://hub.your-domain.com` with email-OTP human
access and service-token agent access.

## Project layout

```
app/
  __init__.py       package marker
  config.py         env-driven Settings dataclass
  db.py             SQLite store (schema, CRUD, FTS5)
  models.py         pydantic request/response shapes
  auth.py           bearer-token middleware
  mcp.py            JSON-RPC bridge (5 tools)
  main.py           FastAPI app factory
tests/              pytest suite
Dockerfile          python 3.12-slim + uvicorn
compose.yaml        one-command bringup + volume
INSTALL.md          Cloudflare Tunnel + Access walkthrough
SPEC-GAPS.md        architecture doc gaps + interpretations made here
```

## What this is *not*

- A production-ready memory hub. The hub you see running on a real Starshard
  deployment has additional layers — Mirror consolidation, multi-agent
  dispatch, cross-tier Ambassador proxies — that are out of scope here.
- A port of a closed-source service. This repo was written from the public
  architecture-v1 docs only; interpretation choices are logged in
  SPEC-GAPS.md.

## Companion repos

- [`starshard-ai/architecture-v1`](https://github.com/starshard-ai/architecture-v1)
  — architecture / safety charter / quickstart / philosophy. Read this first
  for the conceptual model.

## License

Apache-2.0. See [`LICENSE`](./LICENSE).
