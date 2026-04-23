# SPDX-License-Identifier: Apache-2.0
"""MCP JSON-RPC bridge tests."""
from __future__ import annotations


def _rpc(client, method: str, params: dict | None = None, req_id: int = 1) -> dict:
    body = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        body["params"] = params
    r = client.post("/mcp", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_tools_list_lists_five(client):
    resp = _rpc(client, "tools/list")
    tools = resp["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == {
        "create_memory",
        "get_memory",
        "update_memory",
        "list_memories",
        "search_memories",
    }


def test_initialize_handshake(client):
    resp = _rpc(client, "initialize", {})
    assert resp["result"]["serverInfo"]["name"] == "starshard-memory-hub"
    assert "capabilities" in resp["result"]


def test_tool_roundtrip(client):
    # create
    r = _rpc(
        client,
        "tools/call",
        {
            "name": "create_memory",
            "arguments": {"source": "s", "summary": "hello", "tags": ["x"]},
        },
    )
    rec = r["result"]["structuredContent"]
    assert rec["summary"] == "hello"
    mid = rec["id"]

    # get
    r = _rpc(client, "tools/call", {"name": "get_memory", "arguments": {"id": mid}})
    assert r["result"]["structuredContent"]["id"] == mid

    # search
    r = _rpc(client, "tools/call", {"name": "search_memories", "arguments": {"query": "hello"}})
    assert len(r["result"]["structuredContent"]["records"]) == 1


def test_unknown_tool_rpc_error(client):
    r = _rpc(client, "tools/call", {"name": "does_not_exist", "arguments": {}})
    assert "error" in r
    assert r["error"]["code"] == -32000


def test_method_not_found(client):
    r = _rpc(client, "prompts/list")
    assert "error" in r
    assert r["error"]["code"] == -32601
