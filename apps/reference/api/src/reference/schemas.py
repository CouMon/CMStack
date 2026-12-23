from datetime import UTC, datetime
from typing import Literal

from cmstack.auth.schemas import LoginIn, SessionOut, UserOut
from cmstack.schemas import Problem, StrictModel
from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = ["LoginIn", "SessionOut", "UserOut", "Problem", "ItemIn", "ItemUpdate", "ItemOut", "ItemPage"]


class ItemIn(StrictModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4096)
    status: Literal["open", "done"] = "open"

    @field_validator("title")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Title cannot be blank")
        return value.strip()


class ItemUpdate(ItemIn):
    version: int = Field(ge=1)


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    owner_id: str
    title: str
    description: str
    status: Literal["open", "done"]
    version: int
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def epoch_to_utc(cls, value):
        return datetime.fromtimestamp(value, UTC) if isinstance(value, int) else value


class ItemPage(BaseModel):
    items: list[ItemOut]
    next_offset: int | None


