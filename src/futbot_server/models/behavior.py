"""
Modelado de entidades: Behaviors.
"""

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from futbot_server.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from .club import Club
    from .player import Player


#   Tabla Behaviour
class Behavior(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "behaviors"
    __table_args__ = (UniqueConstraint("club_id", "name", name="uq_behaviors_club_name"),)

    club_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clubs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    default: Mapped[bool] = mapped_column(Boolean, nullable=False)

    club: Mapped["Club"] = relationship("Club", back_populates="behaviors")
    players: Mapped[list["Player"]] = relationship("Player", back_populates="behavior")


#   Tabla Behaviour
class DTBehavior(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "dt_behaviors"

    club_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clubs.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    code: Mapped[str] = mapped_column(Text, nullable=False)

    club: Mapped["Club"] = relationship("Club", back_populates="dt_behaviors")
