from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.clients.yandex_maps import normalize_source_url

SourceStatus = Literal["checking", "collecting", "ok", "error", "paused"]
SourceAnalysisStatus = Literal["pending", "running", "done", "error"]


class SourceLink(BaseModel):
    url: str = Field(max_length=2048)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return normalize_source_url(value)


class SourceCreate(SourceLink):
    point_id: UUID
    platform: Literal["yandex_maps"]


class SourceAnalysis(BaseModel):
    status: SourceAnalysisStatus
    error: str | None = None


class SourceOut(BaseModel):
    id: UUID
    point_id: UUID
    kind: Literal["csv", "parser"]
    name: str
    platform: str | None
    url: str | None
    status: SourceStatus
    reviews_count: int
    last_collected_at: datetime | None
    last_error: str | None
    analysis: SourceAnalysis | None


class SourceListParams(BaseModel):
    point_id: UUID | None = None
    status: SourceStatus | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class SourceList(BaseModel):
    items: list[SourceOut]
    total: int
    limit: int
    offset: int
