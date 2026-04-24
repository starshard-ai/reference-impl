# SPDX-License-Identifier: Apache-2.0
"""v0.3 assumption-layer tests."""
from __future__ import annotations


def test_create_with_assumptions(client):
    r = client.post(
        "/memory",
        json={
            "source": "s",
            "summary": "use account A as primary",
            "assumptions": [
                "account A exists and is reachable",
                "no other account has been promoted since last decision",
            ],
            "tags": ["decision"],
        },
    )
    assert r.status_code == 200, r.text
    rec = r.json()
    assert len(rec["assumptions"]) == 2
    assert rec["supersedes"] is None
    assert rec["superseded_by"] is None


def test_supersedes_sets_reverse_pointer(client):
    # create predecessor
    pred = client.post(
        "/memory",
        json={"source": "s", "summary": "use account A"},
    ).json()
    pred_id = pred["id"]
    assert pred["superseded_by"] is None

    # create successor that supersedes
    succ = client.post(
        "/memory",
        json={
            "source": "s",
            "summary": "use account B now",
            "supersedes": pred_id,
            "assumptions": ["account B has migrated all balances"],
        },
    ).json()
    assert succ["supersedes"] == pred_id

    # predecessor now points to successor
    pred_after = client.get(f"/memory/{pred_id}").json()
    assert pred_after["superseded_by"] == succ["id"]
    assert pred_after["version"] == 2  # bumped by reverse-pointer set


def test_supersedes_unknown_id_rejected(client):
    r = client.post(
        "/memory",
        json={
            "source": "s",
            "summary": "orphan",
            "supersedes": "mem_doesnotexist",
        },
    )
    assert r.status_code == 400


def test_update_assumptions(client):
    rec = client.post(
        "/memory",
        json={"source": "s", "summary": "x", "assumptions": ["a1"]},
    ).json()
    mid = rec["id"]

    r2 = client.patch(
        f"/memory/{mid}",
        json={"assumptions": ["a1 updated", "a2"]},
    )
    assert r2.status_code == 200
    assert r2.json()["assumptions"] == ["a1 updated", "a2"]
    assert r2.json()["version"] == 2


def test_mcp_create_with_assumptions_and_supersedes(client):
    # create predecessor via MCP
    pred = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {
                "name": "create_memory",
                "arguments": {"source": "s", "summary": "v1", "assumptions": ["old assumption"]},
            },
        },
    ).json()
    pred_id = pred["result"]["structuredContent"]["id"]

    # successor
    succ = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {
                "name": "create_memory",
                "arguments": {
                    "source": "s", "summary": "v2",
                    "supersedes": pred_id,
                    "assumptions": ["new assumption"],
                },
            },
        },
    ).json()
    srec = succ["result"]["structuredContent"]
    assert srec["supersedes"] == pred_id
    assert srec["assumptions"] == ["new assumption"]


def test_mcp_supersedes_unknown_rejected(client):
    r = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {
                "name": "create_memory",
                "arguments": {"source": "s", "summary": "x", "supersedes": "mem_nope"},
            },
        },
    ).json()
    assert "error" in r
