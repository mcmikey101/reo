from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_serializer, with_config
from typing_extensions import TypedDict

from app.schemas.strings import optional_text, required_text, trim

PointSort = Literal["name", "-name", "created_at", "-created_at"]
DataStatus = Literal["no_sources", "collecting", "ok", "error", "paused"]


PointName = Annotated[str, Field(min_length=1, max_length=120), BeforeValidator(required_text)]
PointAddress = Annotated[str, Field(min_length=1, max_length=250), BeforeValidator(required_text)]
PointCategory = Annotated[
    Annotated[str, Field(min_length=1, max_length=60)] | None, BeforeValidator(optional_text)
]


class PointCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: PointName
    address: PointAddress
    category: PointCategory = None


@with_config(ConfigDict(extra="forbid"))
class PointUpdate(TypedDict, total=False):
    name: PointName
    address: PointAddress
    category: PointCategory


class PointListParams(BaseModel):
    q: Annotated[str, Field(max_length=100), BeforeValidator(trim)] | None = None
    sort: PointSort = "name"
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class PointOut(BaseModel):
    id: UUID
    name: str = Field(min_length=1, max_length=120)
    address: str = Field(min_length=1, max_length=250)
    category: str | None = Field(min_length=1, max_length=60)
    sources_count: int = Field(ge=0)
    data_status: DataStatus
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at", when_used="json")
    def _as_utc(self, value: datetime) -> datetime:
        return value.astimezone(UTC)


class PointList(BaseModel):
    items: list[PointOut]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=200)
    offset: int = Field(ge=0)
