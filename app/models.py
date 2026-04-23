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

    @field_validator("tags")
    @classmethod
    def _tags_clean(cls, v: list[str]) -> list[str]:
        return [t.strip() for t in v if t and t.strip()][:32]


class UpdateMemoryReq(BaseModel):
    summary: Optional[str] = Field(default=None, max_length=512)
    content: Optional[str] = None
    tags: Optional[list[str]] = None
    provenance: Optional[dict[str, Any]] = None
    archived: Optional[bool] = None

    @field_validator("tags")
    @classmethod
    def _tags_clean(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return None
        return [t.strip() for t in v if t and t.strip()][:32]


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


class ListQuery(BaseModel):
    tag: Optional[str] = None
    source: Optional[str] = None
    include_archived: bool = False
    limit: int = Field(default=20, ge=1, le=200)


class SearchQuery(BaseModel):
    query: str = Field(..., min_length=1, max_length=512)
    limit: int = Field(default=20, ge=1, le=200)
    include_archived: bool = False
