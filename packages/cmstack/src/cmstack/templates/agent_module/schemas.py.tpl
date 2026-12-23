from pydantic import BaseModel, ConfigDict, Field


class RecordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
{{SCHEMA_FIELDS}}


class RecordUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Defaults allow omission. Explicit null is valid only for nullable annotations.
{{UPDATE_FIELDS}}
    version: int = Field(strict=True, ge=1, le=2147483647)


class RecordOut(RecordIn):
    model_config = ConfigDict(from_attributes=True)
    id: str
    owner_id: str
    version: int
    created_at: int
    updated_at: int


class RecordPage(BaseModel):
    items: list[RecordOut]
    next_offset: int | None
