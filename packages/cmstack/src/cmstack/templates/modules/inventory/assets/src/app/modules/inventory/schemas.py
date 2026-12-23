from cmstack.schemas import StrictModel
from pydantic import BaseModel, ConfigDict, Field, field_validator


class StockIn(StrictModel):
    sku: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=120)
    quantity: int = Field(ge=0, le=2147483647, strict=True)

    @field_validator("name")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Name cannot be blank")
        return value.strip()


class StockUpdate(StockIn):
    version: int = Field(ge=1)


class StockOut(StockIn):
    model_config = ConfigDict(from_attributes=True)
    id: str
    owner_id: str
    version: int
    created_at: int
    updated_at: int


class StockPage(BaseModel):
    items: list[StockOut]
    next_offset: int | None
