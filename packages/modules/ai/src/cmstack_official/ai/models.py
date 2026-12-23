from decimal import Decimal

from cmstack.database import Base
from sqlalchemy import JSON, BigInteger, Boolean, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column


class Provider(Base):
    __tablename__ = "automation_ai_providers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    adapter: Mapped[str] = mapped_column(String(32))
    base_url: Mapped[str] = mapped_column(String(512))
    credential_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=30)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=1)
    token_budget: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    money_budget: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    consumed_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    consumed_money: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal(0))
    reserved_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    reserved_money: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal(0))
    active_calls: Mapped[int] = mapped_column(Integer, default=0)
    accounting_unknown: Mapped[bool] = mapped_column(Boolean, default=False)


class Model(Base):
    __tablename__ = "automation_ai_models"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider_id: Mapped[str] = mapped_column(ForeignKey("automation_ai_providers.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    input_price_per_million: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    output_price_per_million: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)


class Call(Base):
    __tablename__ = "automation_ai_calls"
    __table_args__ = (
        Index("ix_ai_calls_owner_created", "owner_id", "created_at", "id"),
        Index("ix_ai_calls_deadline", "status", "deadline"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("auth_users.id"))
    provider_id: Mapped[str] = mapped_column(ForeignKey("automation_ai_providers.id"))
    model_id: Mapped[str] = mapped_column(ForeignKey("automation_ai_models.id"))
    created_at: Mapped[int] = mapped_column(BigInteger)
    deadline: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16))
    input_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    actual_usage: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    reserved_tokens: Mapped[int] = mapped_column(BigInteger)
    reserved_money: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    input_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    output_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
