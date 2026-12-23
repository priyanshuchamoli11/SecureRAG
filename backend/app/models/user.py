from datetime import datetime
import uuid

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.role import UserRole


class User(Base):
    """Authenticated user belonging to exactly one tenant organization."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_users_id_organization_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Stored normalized lowercase so login lookup is unambiguous across tenants.
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    organization: Mapped["Organization"] = relationship(back_populates="users")
    user_role_links: Mapped[list["UserRole"]] = relationship(
        "UserRole",
        primaryjoin="and_(User.id == UserRole.user_id, User.organization_id == UserRole.organization_id)",
        foreign_keys="[UserRole.user_id, UserRole.organization_id]",
        cascade="all, delete-orphan",
        overlaps="user_role_links,roles,users",
    )
    roles: Mapped[list["Role"]] = relationship(
        secondary="user_roles",
        primaryjoin="and_(User.id == UserRole.user_id, User.organization_id == UserRole.organization_id)",
        secondaryjoin="and_(Role.id == UserRole.role_id, Role.organization_id == UserRole.organization_id)",
        viewonly=True,
        overlaps="user_role_links,users",
    )

    @property
    def permission_codes(self) -> set[str]:
        return {perm.code for role in self.roles for perm in role.permissions}
