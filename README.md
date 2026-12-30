# Starshard memory hub — Phase 0 reference implementation

<!-- SPDX-License-Identifier: Apache-2.0 -->

A minimal, readable reference server for the memory substrate described in
[`starshard-ai/architecture-v1`](https://github.com/starshard-ai/architecture-v1).

Phase 0 ships four layers:

1. **Memory hub** — FastAPI + SQLite + JSON-RPC MCP bridge. Persistent,
   searchable memory for your agent(s). v0.3+ records carry an optional
   `assumptions` list and `supersedes`/`superseded_by` pointers.
2. **Mirror consolidation** — nightly `scripts/mirror.py` that reviews recent
   memories and writes `proposal` memories for your next session to review.
3. **Assumption-layer conflict checker** — `scripts/assumption_checker.py`
   runs every 12h, looks for logical conflicts between memory assumption
   sets (not just embedding similarity), surfaces proposals. Brian Williams
   ATMS-inspired; see SPEC-GAPS.md §12.
4. **Weekly digest** — `scripts/digest.py` SMTPs you a summary of what the
   system learned last week, so improvement is visible rather than invisible.

All three are Apache-2.0, written from the public architecture-v1 docs
only (see [`SPEC-GAPS.md`](./SPEC-GAPS.md) for interpretation decisions).

## What you get when it's running

- Every Claude Code / Codex / MCP-capable agent session has persistent memory
  across machines and sessions.
- The `templates/CLAUDE.md` file tells your agent to use memory *without*
  you having to prompt it each turn — `search_memories` at session start,
  `create_memory` on every non-trivial decision.
- Mirror runs at 03:00 local, writes a single `[Mirror] N proposals...` memory
  you can review when you want.
- Sunday 22:00, you get an email titled `[Starshard Weekly] ... — N memories`
  with five crisp bullets of what the system learned.

## Five-minute setup (local)

```sh
# 1. Generate a bearer token
python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > .hub_token
cp .env.example .env
sed -i.bak "s/change-me.*/$(cat .hub_token)/" .env

# 2. Start the hub
docker compose --env-file .env up --build -d

# 3. Health check
curl -s http://localhost:8080/healthz
# -> {"ok":true,"version":"0.3.0"}

# 4. Wire your Claude Code (user scope = available in all your projects)
claude mcp add --transport http --scope user starshard-hub \
  http://localhost:8080/mcp --header "Authorization: Bearer $(cat .hub_token)"
claude mcp get starshard-hub

# 5. Append templates/CLAUDE.md to ~/.claude/CLAUDE.md so the agent uses it.
```

Claude Code stores the server, including the token, in `~/.claude.json`; see the
[Claude Code MCP docs](https://code.claude.com/docs/en/mcp).

### Run from source

```sh
pip install -r requirements.txt
mkdir -p data
export HUB_API_TOKEN=$(cat .hub_token) HUB_DB_PATH=./data/hub.sqlite
uvicorn --factory app.main:create_app --host 127.0.0.1 --port 8080
```

### Opening the hub to your LAN

By default, both setups listen on this machine's loopback address only. With
Docker releases older than 28.0.0, machines on the same L2 network segment
[can still reach](https://docs.docker.com/engine/network/port-publishing/) ports
published on loopback. To let other machines connect, change one thing:

- Docker Compose: set `HUB_PUBLISH_HOST=0.0.0.0` in `.env`, then rerun step 2.
- From source: pass `--host 0.0.0.0` to `uvicorn`. Setting `HUB_HOST` alone does
  not change where `uvicorn` listens.

A running container keeps its old port binding until step 2 recreates it. A
`HUB_PUBLISH_HOST` exported in your shell overrides the one in `.env`.

Risks: traffic is plain HTTP, so anyone who can observe it can read your
memories and the bearer token, and that token gives full read and write access.
`/healthz`, `/docs`, `/redoc` and `/openapi.json` need no token. Docker-published
ports can also bypass host firewalls such as `ufw`. Only do this on a network
you trust; for access over the internet use [`INSTALL.md`](./INSTALL.md).

## Five-minute setup (AWS, your own box)

If you want the hub on a server that you reach over SSH:

```sh
export HUB_API_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
echo "Save this token: $HUB_API_TOKEN"
bash scripts/deploy-aws.sh
```

Provisions a t4g.small in ap-northeast-1, installs Docker, and runs the hub on
the instance's localhost. Needs `aws` CLI configured. The script opens only port
22 (SSH) in a new security group, then prints an MCP config
snippet and a tunnel command like this one. Keep it running while you use the hub:

```sh
ssh -i ~/.ssh/starshard-deploy.pem -o ExitOnForwardFailure=yes -N \
  -L 8080:127.0.0.1:8080 ubuntu@<public-ip>
curl -s http://localhost:8080/healthz   # in a second terminal
```

By default, SSH accepts connections from any address, and logging in needs the
key. To allow only your own network, set `SSH_CIDR` to an IPv4 range before the
first run, for example `export SSH_CIDR=203.0.113.7/32`. If your address changes
later, update the security group or you will not be able to connect. A security
group that already exists keeps its rules; the script warns you instead, and
repeats the warning at the end. It also prints a note if the range is wider than
`/8`, for example `/3` typed instead of `/32`.

Each device needs the SSH key and its own tunnel. To serve the hub over the
internet instead, use the Cloudflare Tunnel setup in [`INSTALL.md`](./INSTALL.md).

If the script reuses a security group that still allows port 8080, it warns you
and prints the command to remove the rule; it does not change the group.

**Already deployed with an older version of this script?** That instance does not
change by itself: port 8080 stays open to the internet over plain HTTP. Close it
and replace the token by following
[Closing an older AWS deployment](./INSTALL.md#closing-an-older-aws-deployment).

This version of the script has been run only against a stand-in for the `aws`
command, not against a real AWS account.

## Self-improvement surfaces

Memory persistence alone is just storage. The value shows up when:

### Mirror proposes consolidations overnight

```sh
# one-off test run
python -m scripts.mirror

# production: systemd timer (see deploy/README.md)
sudo cp deploy/mirror.systemd /etc/systemd/system/starshard-mirror.service
sudo cp deploy/mirror.timer   /etc/systemd/system/starshard-mirror.timer
sudo systemctl enable --now starshard-mirror.timer
```

Mirror reads the last 24h of memories, asks Claude to spot
merge/supersede/add-tag opportunities, writes ONE `proposal` memory with up
to five items. Your next Claude Code session (seeing `awaits-user-approval`
tag) will surface them for your review.

### Weekly digest keeps improvement visible

```sh
# one-off test run
python -m scripts.digest

# production: systemd timer, Sunday 22:00 local
sudo cp deploy/digest.systemd /etc/systemd/system/starshard-digest.service
sudo cp deploy/digest.timer   /etc/systemd/system/starshard-digest.timer
sudo systemctl enable --now starshard-digest.timer
```

Requires `ANTHROPIC_API_KEY` + `SMTP_*` + `DIGEST_TO` in `.env`.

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

## Tests

```sh
pip install -r requirements-dev.txt
export HUB_API_TOKEN=test-token
pytest -q
```

## Project layout

```
app/                 hub server (see main.py for the route map)
scripts/             mirror + digest + deploy helpers
templates/           user-side CLAUDE.md to teach your agent
deploy/              systemd unit files + launchd notes
tests/               pytest suite
Dockerfile           python 3.12-slim + uvicorn
compose.yaml         one-command bringup + volume
INSTALL.md           Cloudflare Tunnel + Access walkthrough (production)
SPEC-GAPS.md         architecture doc gaps + interpretations made here
```

## Companion repos

- [`starshard-ai/architecture-v1`](https://github.com/starshard-ai/architecture-v1)
  — architecture / safety charter / quickstart / philosophy.

## License

Apache-2.0. See [`LICENSE`](./LICENSE).
