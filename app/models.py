# SPDX-License-Identifier: Apache-2.0
"""Pydantic request/response models."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


class CreateMemoryReq(BaseModel):
    source: str = Field(..., min_length=1, max_length=128)
    summary: str = Field(..., min_length=1, max_length=512)
    content: str = ""
    tags: list[str] = Field(default_factory=list)
    provenance: Optional[dict[str, Any]] = None
    # v0.3 assumption layer: optional. Each string describes an implicit
    # precondition. Conflict detection (scripts/assumption_checker.py) works
    # at the assumption-entailment level, not embedding similarity.
    assumptions: list[str] = Field(default_factory=list)
    # If this memory supersedes an older one, set the predecessor's id here.
    # The server updates the predecessor's superseded_by pointer in the same
    # transaction (no manual two-step required).
    supersedes: Optional[str] = None

    @field_validator("tags")
    @classmethod
    def _tags_clean(cls, v: list[str]) -> list[str]:
        return [t.strip() for t in v if t and t.strip()][:32]

    @field_validator("assumptions")
    @classmethod
    def _assumptions_clean(cls, v: list[str]) -> list[str]:
        return [a.strip() for a in v if a and a.strip()][:16]


class UpdateMemoryReq(BaseModel):
    summary: Optional[str] = Field(default=None, max_length=512)
    content: Optional[str] = None
    tags: Optional[list[str]] = None
    provenance: Optional[dict[str, Any]] = None
    archived: Optional[bool] = None
    assumptions: Optional[list[str]] = None

    @field_validator("tags")
    @classmethod
    def _tags_clean(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return None
        return [t.strip() for t in v if t and t.strip()][:32]

    @field_validator("assumptions")
    @classmethod
    def _assumptions_clean(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return None
        return [a.strip() for a in v if a and a.strip()][:16]


class MemoryRecord(BaseModel):
    id: str
    source: str
    summary: str
    content: str
    tags: list[str]
    provenance: Optional[dict[str, Any]] = None
    created_at: str
    updated_at: str
    version: int
    archived: bool
    # v0.3 assumption layer
    assumptions: list[str] = Field(default_factory=list)
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None


class ListQuery(BaseModel):
    tag: Optional[str] = None
    source: Optional[str] = None
    include_archived: bool = False
    limit: int = Field(default=20, ge=1, le=200)


class SearchQuery(BaseModel):
    query: str = Field(..., min_length=1, max_length=512)
    limit: int = Field(default=20, ge=1, le=200)
    include_archived: bool = False
