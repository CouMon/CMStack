from cmstack.database import Base
from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column


class Message(Base):
    __tablename__ = "automation_messages"
    __table_args__ = (Index("ix_messages_recipient_created", "recipient_id", "created_at", "id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    recipient_id: Mapped[str] = mapped_column(ForeignKey("auth_users.id"))
    sender_id: Mapped[str] = mapped_column(ForeignKey("auth_users.id"))
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(BigInteger)
    read_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class Channel(Base):
    __tablename__ = "automation_notify_channels"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    adapter: Mapped[str] = mapped_column(String(16))
    url_reference: Mapped[str] = mapped_column(String(128))
    token_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)


class Delivery(Base):
    __tablename__ = "automation_deliveries"
    __table_args__ = (Index("ix_deliveries_owner_created", "owner_id", "created_at", "id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("auth_users.id"))
    channel_id: Mapped[str] = mapped_column(ForeignKey("automation_notify_channels.id"))
    job_id: Mapped[str] = mapped_column(ForeignKey("automation_jobs.id"), unique=True)
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[int] = mapped_column(BigInteger)
    sent_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
