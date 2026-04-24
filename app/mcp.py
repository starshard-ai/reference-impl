# SPDX-License-Identifier: Apache-2.0
"""Minimal MCP JSON-RPC bridge.

The MCP spec supports multiple transports (stdio, SSE, streamable HTTP). Phase 0
exposes a single POST /mcp endpoint that accepts standard JSON-RPC 2.0 requests
for the tools/call and tools/list methods. This is sufficient for any client
that speaks HTTP JSON-RPC; a dedicated streamable-HTTP transport (per
modelcontextprotocol.io) is deferred to v0.2 — see SPEC-GAPS.md entry #2.

Five tools exposed (matching ARCHITECTURE.md §3):
  - create_memory
  - get_memory
  - update_memory
  - list_memories
  - search_memories
"""
from __future__ import annotations

from typing import Any

from .db import Store


def _tools_schema() -> list[dict[str, Any]]:
    return [
        {
            "name": "create_memory",
            "description": "Write a new memory record. Returns the stored record with assigned id.",
            "inputSchema": {
                "type": "object",
                "required": ["source", "summary"],
                "properties": {
                    "source": {"type": "string", "description": "Agent or origin identifier, e.g. 'claude-code'."},
                    "summary": {"type": "string", "description": "One-line summary."},
                    "content": {"type": "string", "description": "Full body; markdown accepted."},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "provenance": {"type": "object", "description": "Optional provenance metadata."},
                    "assumptions": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Implicit preconditions this memory rests on. Used by the assumption-layer conflict checker."
                    },
                    "supersedes": {
                        "type": "string",
                        "description": "Optional id of a predecessor memory this one replaces. The server updates the predecessor's superseded_by pointer."
                    },
                },
            },
        },
        {
            "name": "get_memory",
            "description": "Fetch a single memory record by id.",
            "inputSchema": {
                "type": "object",
                "required": ["id"],
                "properties": {"id": {"type": "string"}},
            },
        },
        {
            "name": "update_memory",
            "description": "Update an existing record. All fields except id are optional.",
            "inputSchema": {
                "type": "object",
                "required": ["id"],
                "properties": {
                    "id": {"type": "string"},
                    "summary": {"type": "string"},
                    "content": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "provenance": {"type": "object"},
                    "archived": {"type": "boolean"},
                    "assumptions": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        {
            "name": "list_memories",
            "description": "List recent memory records, optionally filtered by tag or source.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "tag": {"type": "string"},
                    "source": {"type": "string"},
                    "include_archived": {"type": "boolean", "default": False},
                    "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 200},
                },
            },
        },
        {
            "name": "search_memories",
            "description": "Full-text search over summary and content. Returns ranked matches.",
            "inputSchema": {
                "type": "object",
                "required": ["query"],
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 200},
                    "include_archived": {"type": "boolean", "default": False},
                },
            },
        },
    ]


def _rpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_mcp_request(req: dict[str, Any], store: Store) -> dict[str, Any]:
    """Dispatch a JSON-RPC request. Returns the JSON-RPC response dict."""
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}

    if method == "tools/list":
        return _rpc_result(req_id, {"tools": _tools_schema()})

    if method == "initialize":
        # Minimal initialize handshake per MCP spec.
        return _rpc_result(
            req_id,
            {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "starshard-memory-hub", "version": "0.1.0"},
                "capabilities": {"tools": {}},
            },
        )

    if method != "tools/call":
        return _rpc_error(req_id, -32601, f"method not found: {method}")

    name = params.get("name", "")
    args = params.get("arguments") or {}
    try:
        return _rpc_result(req_id, _call_tool(name, args, store))
    except ToolError as e:
        return _rpc_error(req_id, -32000, str(e))
    except Exception as e:  # defensive: surface as JSON-RPC error
        return _rpc_error(req_id, -32603, f"internal error: {e}")


class ToolError(Exception):
    """Raised by tool implementations to signal a user-visible error."""


def _wrap_record(rec: dict[str, Any] | None) -> dict[str, Any]:
    if rec is None:
        raise ToolError("not found")
    return {"content": [{"type": "text", "text": _format_record(rec)}], "structuredContent": rec}


def _format_record(rec: dict[str, Any]) -> str:
    tags = " ".join(rec.get("tags") or [])
    return f"{rec['id']} [{rec['source']}] tags={tags}\nsummary: {rec['summary']}"


def _call_tool(name: str, args: dict[str, Any], store: Store) -> dict[str, Any]:
    if name == "create_memory":
        supersedes = args.get("supersedes")
        if supersedes and store.get(supersedes) is None:
            raise ToolError(f"supersedes target not found: {supersedes}")
        rec = store.create(
            source=args.get("source", ""),
            summary=args.get("summary", ""),
            content=args.get("content", ""),
            tags=list(args.get("tags") or []),
            provenance=args.get("provenance"),
            assumptions=list(args.get("assumptions") or []),
            supersedes=supersedes,
        )
        return _wrap_record(rec)

    if name == "get_memory":
        mid = args.get("id") or ""
        return _wrap_record(store.get(mid))

    if name == "update_memory":
        mid = args.get("id") or ""
        rec = store.update(
            mid,
            summary=args.get("summary"),
            content=args.get("content"),
            tags=args.get("tags"),
            provenance=args.get("provenance"),
            archived=args.get("archived"),
            assumptions=args.get("assumptions"),
        )
        return _wrap_record(rec)

    if name == "list_memories":
        rows = store.list(
            tag=args.get("tag"),
            source=args.get("source"),
            include_archived=bool(args.get("include_archived", False)),
            limit=int(args.get("limit") or 20),
        )
        return {
            "content": [{"type": "text", "text": f"{len(rows)} records"}],
            "structuredContent": {"records": rows},
        }

    if name == "search_memories":
        q = args.get("query") or ""
        if not q:
            raise ToolError("query is required")
        rows = store.search(
            q,
            limit=int(args.get("limit") or 20),
            include_archived=bool(args.get("include_archived", False)),
        )
        return {
            "content": [{"type": "text", "text": f"{len(rows)} matches"}],
            "structuredContent": {"records": rows},
        }

    raise ToolError(f"unknown tool: {name}")
