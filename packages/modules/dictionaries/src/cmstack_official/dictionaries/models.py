from cmstack.database import Base
from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class Category(Base):
    __tablename__ = "sys_dictionary_categories"
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    label: Mapped[str] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Entry(Base):
    __tablename__ = "sys_dictionary_entries"
    __table_args__ = (
        UniqueConstraint("category", "value"),
        Index("ix_sys_dictionary_entries_order_id", "order", "id"),
        Index("ix_sys_dictionary_entries_category_order_id", "category", "order", "id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    category: Mapped[str] = mapped_column(ForeignKey("sys_dictionary_categories.code"), index=True)
    value: Mapped[str] = mapped_column(String(100))
    label: Mapped[str] = mapped_column(String(100))
    order: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
