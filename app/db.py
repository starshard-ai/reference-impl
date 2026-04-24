# SPDX-License-Identifier: Apache-2.0
"""SQLite storage layer for the memory hub.

Schema mirrors ARCHITECTURE.md §2 memory record fields. Tags are stored as a
JSON array in a TEXT column; a secondary index on a normalized tag string
enables substring search for list_memories(tag=...). Full-text search over
summary + content uses SQLite FTS5.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Iterator, Optional

# Memory record id format: "mem_" + 12 hex chars.
ID_PREFIX = "mem_"


def new_memory_id() -> str:
    return ID_PREFIX + secrets.token_hex(6)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory (
    id                TEXT PRIMARY KEY,
    source            TEXT NOT NULL,
    summary           TEXT NOT NULL,
    content           TEXT NOT NULL DEFAULT '',
    tags_json         TEXT NOT NULL DEFAULT '[]',
    tags_flat         TEXT NOT NULL DEFAULT '',  -- space-separated, lowered, for LIKE lookups
    provenance_json   TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    version           INTEGER NOT NULL DEFAULT 1,
    archived          INTEGER NOT NULL DEFAULT 0,
    -- v0.3 assumption layer (Brian Williams ATMS-style, optional fields):
    assumptions_json  TEXT NOT NULL DEFAULT '[]',
    supersedes_id     TEXT,
    superseded_by_id  TEXT
);

CREATE INDEX IF NOT EXISTS idx_memory_source ON memory(source);
CREATE INDEX IF NOT EXISTS idx_memory_updated ON memory(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_memory_archived ON memory(archived);

CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
    summary, content, tags_flat,
    content='memory', content_rowid='rowid', tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS memory_ai AFTER INSERT ON memory BEGIN
    INSERT INTO memory_fts(rowid, summary, content, tags_flat)
    VALUES (new.rowid, new.summary, new.content, new.tags_flat);
END;
CREATE TRIGGER IF NOT EXISTS memory_ad AFTER DELETE ON memory BEGIN
    INSERT INTO memory_fts(memory_fts, rowid, summary, content, tags_flat)
    VALUES ('delete', old.rowid, old.summary, old.content, old.tags_flat);
END;
CREATE TRIGGER IF NOT EXISTS memory_au AFTER UPDATE ON memory BEGIN
    INSERT INTO memory_fts(memory_fts, rowid, summary, content, tags_flat)
    VALUES ('delete', old.rowid, old.summary, old.content, old.tags_flat);
    INSERT INTO memory_fts(rowid, summary, content, tags_flat)
    VALUES (new.rowid, new.summary, new.content, new.tags_flat);
END;
"""


def _flatten_tags(tags: Iterable[str]) -> str:
    return " ".join(t.strip().lower() for t in tags if t and t.strip())


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Store:
    """Thin wrapper around sqlite3. One connection per Store instance; safe
    under FastAPI's threadpool because sqlite3 connections default to
    check_same_thread=True — we disable that and rely on SQLite's own
    serialization. Concurrent writes are bounded by SQLite's WAL."""

    def __init__(self, db_path: str):
        parent = Path(db_path).parent
        if parent and not parent.exists():
            parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON;")
        self._conn.executescript(_SCHEMA)
        self._migrate_v03()

    def _migrate_v03(self) -> None:
        """Idempotent add of v0.3 assumption-layer columns for pre-existing DBs."""
        existing = {row[1] for row in self._conn.execute("PRAGMA table_info(memory)").fetchall()}
        for name, ddl in [
            ("assumptions_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("supersedes_id", "TEXT"),
            ("superseded_by_id", "TEXT"),
        ]:
            if name not in existing:
                self._conn.execute(f"ALTER TABLE memory ADD COLUMN {name} {ddl}")

    def close(self) -> None:
        self._conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise

    # ---- CRUD ----

    def create(
        self,
        *,
        source: str,
        summary: str,
        content: str,
        tags: list[str],
        provenance: Optional[dict],
        assumptions: Optional[list[str]] = None,
        supersedes: Optional[str] = None,
    ) -> dict:
        mem_id = new_memory_id()
        now = now_iso()
        assumptions = assumptions or []
        with self._tx() as c:
            c.execute(
                "INSERT INTO memory(id,source,summary,content,tags_json,tags_flat,provenance_json,"
                "created_at,updated_at,version,archived,assumptions_json,supersedes_id)"
                " VALUES(?,?,?,?,?,?,?,?,?,1,0,?,?)",
                (
                    mem_id,
                    source,
                    summary,
                    content,
                    json.dumps(tags, ensure_ascii=False),
                    _flatten_tags(tags),
                    json.dumps(provenance, ensure_ascii=False) if provenance else None,
                    now,
                    now,
                    json.dumps(assumptions, ensure_ascii=False),
                    supersedes,
                ),
            )
            # If this memory supersedes another, set the reverse pointer on the predecessor.
            if supersedes:
                c.execute(
                    "UPDATE memory SET superseded_by_id=?, updated_at=?, version=version+1 WHERE id=?",
                    (mem_id, now, supersedes),
                )
        return self.get(mem_id)  # type: ignore[return-value]

    def get(self, mem_id: str) -> Optional[dict]:
        row = self._conn.execute("SELECT * FROM memory WHERE id=?", (mem_id,)).fetchone()
        return _row_to_record(row) if row else None

    def update(
        self,
        mem_id: str,
        *,
        summary: Optional[str] = None,
        content: Optional[str] = None,
        tags: Optional[list[str]] = None,
        provenance: Optional[dict] = None,
        archived: Optional[bool] = None,
        assumptions: Optional[list[str]] = None,
    ) -> Optional[dict]:
        existing = self.get(mem_id)
        if not existing:
            return None
        new_summary = summary if summary is not None else existing["summary"]
        new_content = content if content is not None else existing["content"]
        new_tags = tags if tags is not None else existing["tags"]
        new_prov = provenance if provenance is not None else existing.get("provenance")
        new_arch = 1 if (archived if archived is not None else existing["archived"]) else 0
        new_assumptions = assumptions if assumptions is not None else existing["assumptions"]
        now = now_iso()
        with self._tx() as c:
            c.execute(
                "UPDATE memory SET summary=?, content=?, tags_json=?, tags_flat=?, provenance_json=?,"
                "updated_at=?, version=version+1, archived=?, assumptions_json=? WHERE id=?",
                (
                    new_summary,
                    new_content,
                    json.dumps(new_tags, ensure_ascii=False),
                    _flatten_tags(new_tags),
                    json.dumps(new_prov, ensure_ascii=False) if new_prov is not None else None,
                    now,
                    new_arch,
                    json.dumps(new_assumptions, ensure_ascii=False),
                    mem_id,
                ),
            )
        return self.get(mem_id)

    def list(
        self,
        *,
        tag: Optional[str] = None,
        source: Optional[str] = None,
        include_archived: bool = False,
        limit: int = 20,
    ) -> list[dict]:
        where: list[str] = []
        args: list = []
        if not include_archived:
            where.append("archived = 0")
        if tag:
            where.append("tags_flat LIKE ?")
            args.append(f"%{tag.strip().lower()}%")
        if source:
            where.append("source = ?")
            args.append(source)
        sql = "SELECT * FROM memory"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        args.append(int(limit))
        rows = self._conn.execute(sql, args).fetchall()
        return [_row_to_record(r) for r in rows]

    def search(self, query: str, limit: int = 20, include_archived: bool = False) -> list[dict]:
        q = query.strip()
        if not q:
            return []
        # Use FTS5 MATCH against the virtual table joined back to memory.
        sql = (
            "SELECT m.* FROM memory_fts f "
            "JOIN memory m ON m.rowid = f.rowid "
            "WHERE memory_fts MATCH ? "
        )
        if not include_archived:
            sql += "AND m.archived = 0 "
        sql += "ORDER BY rank LIMIT ?"
        try:
            rows = self._conn.execute(sql, (q, int(limit))).fetchall()
        except sqlite3.OperationalError:
            # FTS5 parses special chars; fall back to phrase quoting.
            rows = self._conn.execute(sql, (f'"{q}"', int(limit))).fetchall()
        return [_row_to_record(r) for r in rows]


def _row_to_record(row: sqlite3.Row) -> dict:
    # Backward compat: older rows may not have v0.3 columns yet in-memory even
    # after ALTER TABLE on the file, since sqlite3.Row lookup raises on missing.
    def _col(name: str, default=None):
        try:
            return row[name]
        except (IndexError, KeyError):
            return default
    return {
        "id": row["id"],
        "source": row["source"],
        "summary": row["summary"],
        "content": row["content"],
        "tags": json.loads(row["tags_json"]),
        "provenance": json.loads(row["provenance_json"]) if row["provenance_json"] else None,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "version": row["version"],
        "archived": bool(row["archived"]),
        "assumptions": json.loads(_col("assumptions_json", "[]") or "[]"),
        "supersedes": _col("supersedes_id"),
        "superseded_by": _col("superseded_by_id"),
    }
