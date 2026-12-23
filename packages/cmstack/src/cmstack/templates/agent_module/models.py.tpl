from cmstack.database import Base
from sqlalchemy import {{SQL_IMPORTS}}
from sqlalchemy.orm import Mapped, mapped_column


class Record(Base):
    __tablename__ = "{{TABLE}}"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[int] = mapped_column(BigInteger)
{{MODEL_FIELDS}}
