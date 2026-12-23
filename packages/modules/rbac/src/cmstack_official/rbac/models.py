from cmstack.database import Base
from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column


class Role(Base):
    __tablename__ = "sys_roles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Grant(Base):
    __tablename__ = "sys_role_permissions"
    role_id: Mapped[str] = mapped_column(
        ForeignKey("sys_roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission: Mapped[str] = mapped_column(String(100), primary_key=True)


class Assignment(Base):
    __tablename__ = "sys_user_roles"
    user_id: Mapped[str] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[str] = mapped_column(
        ForeignKey("sys_roles.id", ondelete="CASCADE"), primary_key=True
    )
