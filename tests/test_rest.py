# SPDX-License-Identifier: Apache-2.0
"""REST endpoint smoke tests."""
from __future__ import annotations


def test_healthz_no_auth(unauth_client):
    r = unauth_client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_missing_bearer_401(unauth_client):
    r = unauth_client.post("/memory", json={"source": "x", "summary": "y"})
    assert r.status_code == 401


def test_wrong_bearer_401(unauth_client):
    r = unauth_client.post(
        "/memory",
        json={"source": "x", "summary": "y"},
        headers={"Authorization": "Bearer wrong"},
    )
    assert r.status_code == 401


def test_create_get_update(client):
    # create
    r = client.post(
        "/memory",
        json={
            "source": "claude-code",
            "summary": "test summary",
            "content": "body",
            "tags": ["t1", "t2"],
            "provenance": {"derivation_type": "user-stated", "confidence": 1.0},
        },
    )
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["id"].startswith("mem_")
    assert rec["version"] == 1
    assert set(rec["tags"]) == {"t1", "t2"}

    mid = rec["id"]

    # get
    r = client.get(f"/memory/{mid}")
    assert r.status_code == 200
    assert r.json()["summary"] == "test summary"

    # update
    r = client.patch(f"/memory/{mid}", json={"summary": "updated", "tags": ["t3"]})
    assert r.status_code == 200
    up = r.json()
    assert up["summary"] == "updated"
    assert up["version"] == 2
    assert up["tags"] == ["t3"]

    # get missing -> 404
    r = client.get("/memory/mem_nonexistent")
    assert r.status_code == 404


def test_list_filter_by_tag_and_source(client):
    for i, (src, tags) in enumerate(
        [("a", ["alpha"]), ("a", ["beta"]), ("b", ["alpha"])]
    ):
        r = client.post(
            "/memory",
            json={"source": src, "summary": f"m{i}", "tags": tags},
        )
        assert r.status_code == 200

    r = client.get("/memory?tag=alpha")
    assert r.status_code == 200
    assert len(r.json()) == 2

    r = client.get("/memory?source=a")
    assert r.status_code == 200
    assert len(r.json()) == 2

    r = client.get("/memory?tag=alpha&source=b")
    assert r.status_code == 200
    assert len(r.json()) == 1


def test_search_fts(client):
    client.post("/memory", json={"source": "s", "summary": "Starshard memory substrate", "content": "holographic"})
    client.post("/memory", json={"source": "s", "summary": "unrelated", "content": "boat"})

    r = client.post("/memory/search", json={"query": "holographic"})
    assert r.status_code == 200
    hits = r.json()
    assert len(hits) == 1
    assert "Starshard" in hits[0]["summary"]


def test_archived_hidden_by_default(client):
    r = client.post("/memory", json={"source": "s", "summary": "keep"})
    keep_id = r.json()["id"]
    r = client.post("/memory", json={"source": "s", "summary": "archive me"})
    arch_id = r.json()["id"]

    r = client.patch(f"/memory/{arch_id}", json={"archived": True})
    assert r.status_code == 200
    assert r.json()["archived"] is True

    r = client.get("/memory")
    ids = {rec["id"] for rec in r.json()}
    assert keep_id in ids
    assert arch_id not in ids

    r = client.get("/memory?include_archived=true")
    ids = {rec["id"] for rec in r.json()}
    assert arch_id in ids


def test_content_too_large(client):
    big = "x" * 20_000  # settings.max_content_bytes = 10_000
    r = client.post("/memory", json={"source": "s", "summary": "big", "content": big})
    assert r.status_code == 413
