from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from cmstack.schemas import StrictModel


class LoginIn(StrictModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    username: str
    role: Literal["user", "admin"]


class SessionOut(BaseModel):
    user: UserOut
    csrf_token: str
