import re
from datetime import date, datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, BeforeValidator, Field, ValidationInfo, field_validator
from pydantic_core import PydanticCustomError

MOSCOW = ZoneInfo("Europe/Moscow")
DEFAULT_PERIOD_DAYS = 30


def _validate_date_format(value: object) -> object:
    if isinstance(value, str) and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise PydanticCustomError("invalid_value", "Укажите дату в формате YYYY-MM-DD")
    return value


def _today_in_moscow() -> date:
    return datetime.now(MOSCOW).date()


CalendarDate = Annotated[date, BeforeValidator(_validate_date_format)]


class ReviewSelection(BaseModel):
    point_ids: list[UUID]
    source_ids: list[UUID]
    date_from: date
    date_to: date


class ReviewSelectionParams(BaseModel):
    point_ids: list[UUID] = Field(default_factory=list)
    source_ids: list[UUID] = Field(default_factory=list)
    date_from: CalendarDate | None = None
    date_to: CalendarDate = Field(default_factory=_today_in_moscow, validate_default=True)

    @field_validator("date_to")
    @classmethod
    def _validate_period(cls, date_to: date, info: ValidationInfo) -> date:
        date_from = info.data.get("date_from")
        if date_from is not None and date_to < date_from:
            raise PydanticCustomError("invalid_value", "Конец периода раньше начала")
        return date_to

    def resolve_selection(self) -> ReviewSelection:
        date_from = self.date_from or date.fromordinal(
            max(1, self.date_to.toordinal() - DEFAULT_PERIOD_DAYS + 1)
        )
        return ReviewSelection(
            point_ids=self.point_ids,
            source_ids=self.source_ids,
            date_from=date_from,
            date_to=self.date_to,
        )
