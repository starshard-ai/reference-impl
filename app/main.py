# SPDX-License-Identifier: Apache-2.0
"""FastAPI entrypoint — Starshard memory hub Phase 0.

REST endpoints mirror the 5 MCP tools defined in ARCHITECTURE.md §3. A minimal
MCP JSON-RPC endpoint (POST /mcp) wraps the same functions so any MCP-over-HTTP
client can also connect — see app/mcp.py for the bridge.

The REST surface is intentionally thin:
  POST   /memory         create_memory
  GET    /memory/{id}    get_memory
  PATCH  /memory/{id}    update_memory
  GET    /memory         list_memories
  POST   /memory/search  search_memories
  GET    /healthz        liveness (no auth)
  POST   /mcp            JSON-RPC MCP bridge (see mcp.py)
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from . import __version__
from .auth import require_bearer
from .config import Settings
from .db import Store
from .mcp import handle_mcp_request
from .models import (
    CreateMemoryReq,
    ListQuery,
    MemoryRecord,
    SearchQuery,
    UpdateMemoryReq,
)


def create_app(settings: Settings | None = None, store: Store | None = None) -> FastAPI:
    """App factory — accepts injected settings/store for tests."""
    settings = settings or Settings.from_env()
    store = store or Store(settings.db_path)

    app = FastAPI(title="Starshard memory hub", version=__version__)

    def auth(request: Request) -> None:
        require_bearer(request, settings.api_token)

    # ---- healthz (unauthenticated) ----

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {"ok": True, "version": __version__}

    # ---- REST: memory CRUD ----

    @app.post("/memory", response_model=MemoryRecord, dependencies=[Depends(auth)])
    def create(req: CreateMemoryReq) -> MemoryRecord:
        if len(req.content.encode("utf-8")) > settings.max_content_bytes:
            raise HTTPException(status_code=413, detail="content too large")
        if req.supersedes and store.get(req.supersedes) is None:
            raise HTTPException(status_code=400, detail=f"supersedes target not found: {req.supersedes}")
        rec = store.create(
            source=req.source,
            summary=req.summary,
            content=req.content,
            tags=req.tags,
            provenance=req.provenance,
            assumptions=req.assumptions,
            supersedes=req.supersedes,
        )
        return MemoryRecord(**rec)

    @app.get("/memory/{mem_id}", response_model=MemoryRecord, dependencies=[Depends(auth)])
    def get(mem_id: str) -> MemoryRecord:
        rec = store.get(mem_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="not found")
        return MemoryRecord(**rec)

    @app.patch("/memory/{mem_id}", response_model=MemoryRecord, dependencies=[Depends(auth)])
    def update(mem_id: str, req: UpdateMemoryReq) -> MemoryRecord:
        if req.content is not None and len(req.content.encode("utf-8")) > settings.max_content_bytes:
            raise HTTPException(status_code=413, detail="content too large")
        rec = store.update(
            mem_id,
            summary=req.summary,
            content=req.content,
            tags=req.tags,
            provenance=req.provenance,
            archived=req.archived,
            assumptions=req.assumptions,
        )
        if rec is None:
            raise HTTPException(status_code=404, detail="not found")
        return MemoryRecord(**rec)

    @app.get("/memory", response_model=list[MemoryRecord], dependencies=[Depends(auth)])
    def list_(
        tag: str | None = None,
        source: str | None = None,
        include_archived: bool = False,
        limit: int | None = None,
    ) -> list[MemoryRecord]:
        q = ListQuery(
            tag=tag,
            source=source,
            include_archived=include_archived,
            limit=limit if limit is not None else settings.default_limit,
        )
        rows = store.list(
            tag=q.tag,
            source=q.source,
            include_archived=q.include_archived,
            limit=q.limit,
        )
        return [MemoryRecord(**r) for r in rows]

    @app.post("/memory/search", response_model=list[MemoryRecord], dependencies=[Depends(auth)])
    def search(req: SearchQuery) -> list[MemoryRecord]:
        rows = store.search(req.query, limit=req.limit, include_archived=req.include_archived)
        return [MemoryRecord(**r) for r in rows]

    # ---- MCP JSON-RPC bridge ----

    @app.post("/mcp", dependencies=[Depends(auth)])
    async def mcp(request: Request) -> JSONResponse:
        body = await request.json()
        resp = handle_mcp_request(body, store)
        return JSONResponse(resp)

    return app


# Run with: `uvicorn --factory app.main:create_app`
# The factory pattern keeps module import side-effect-free (no DB connection
# opened just because tests import from here).
