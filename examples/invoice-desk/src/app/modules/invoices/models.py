from datetime import date

from cmstack.database import Base
from sqlalchemy import BigInteger, Boolean, Date, Integer, String
from sqlalchemy.orm import Mapped, mapped_column


class Record(Base):
    __tablename__ = "invoices_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[int] = mapped_column(BigInteger)
    number: Mapped[str] = mapped_column(String(32))
    customer: Mapped[str] = mapped_column(String(96))
    amount_cents: Mapped[int] = mapped_column(Integer())
    paid: Mapped[bool] = mapped_column(Boolean())
    due_date: Mapped[date | None] = mapped_column(Date())
    memo: Mapped[str | None] = mapped_column(String(240))
