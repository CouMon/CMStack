import re
from datetime import date
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def check_date_format(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected a date in YYYY-MM-DD format")
    return value


DueDate = Annotated[date, BeforeValidator(check_date_format)]


class RecordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str = Field(strict=True, min_length=1, max_length=32)
    customer: str = Field(strict=True, min_length=1, max_length=96)
    amount_cents: int = Field(strict=True, ge=-2147483648, le=2147483647)
    paid: bool = Field(strict=True)
    due_date: DueDate | None = None
    memo: str | None = Field(default=None, strict=True, max_length=240)


class RecordUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Defaults allow omission. Explicit null is valid only for nullable annotations.
    number: str = Field(default_factory=lambda: None, strict=True, min_length=1, max_length=32)
    customer: str = Field(default_factory=lambda: None, strict=True, min_length=1, max_length=96)
    amount_cents: int = Field(default_factory=lambda: None, strict=True, ge=-2147483648, le=2147483647)
    paid: bool = Field(default_factory=lambda: None, strict=True)
    due_date: DueDate | None = None
    memo: str | None = Field(default=None, strict=True, max_length=240)
    version: int = Field(strict=True, ge=1, le=2147483647)


class RecordOut(RecordIn):
    model_config = ConfigDict(from_attributes=True)
    due_date: date | None
    id: str
    owner_id: str
    version: int
    created_at: int
    updated_at: int


class RecordPage(BaseModel):
    items: list[RecordOut]
    next_offset: int | None
