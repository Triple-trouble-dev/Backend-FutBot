"""
Modelado de entidades: Users.
"""

from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from futbot_server.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from futbot_server.models.enums import OnboardingState

if TYPE_CHECKING:
    from futbot_server.models.club import Club


class User(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    onboarding_status: Mapped[OnboardingState] = mapped_column(
        String(20), default=OnboardingState.ACCOUNT, nullable=False
    )

    club: Mapped["Club | None"] = relationship(
        "Club",
        back_populates="owner",
        uselist=False,
        cascade="all, delete-orphan",
    )
