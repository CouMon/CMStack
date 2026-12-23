from cmstack.database import Base
from sqlalchemy import JSON, Boolean, String
from sqlalchemy.orm import Mapped, mapped_column


class Setting(Base):
    __tablename__ = "sys_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    category: Mapped[str] = mapped_column(String(80), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    default_value: Mapped[object] = mapped_column(JSON)
    value: Mapped[object] = mapped_column(JSON, nullable=True)
    overridden: Mapped[bool] = mapped_column(Boolean, default=False)
