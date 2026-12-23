from cmstack.database import Base
from sqlalchemy import JSON, BigInteger, String
from sqlalchemy.orm import Mapped, mapped_column


class Event(Base):
    __tablename__ = "sys_audit_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[int] = mapped_column(BigInteger, index=True)
    actor_id: Mapped[str] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    target: Mapped[str] = mapped_column(String(120))
    request_id: Mapped[str] = mapped_column(String(64))
    changes: Mapped[dict] = mapped_column(JSON)
