"""
Modelado de entidades: Club, Behaviours y Players.
"""

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from futbot_server.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from futbot_server.models.enums import LineupRole

if TYPE_CHECKING:
    from .behavior import Behavior, DTBehavior
    from .competition import ClubStatistics
    from .player import Player
    from .user import User


#   Tabla Lineup
class Lineup(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "lineups"

    positions: Mapped[str] = mapped_column(String(20), default="1-1-1", nullable=False)

    club: Mapped["Club | None"] = relationship(
        "Club",
        back_populates="lineup",
        uselist=False,
    )
    lineup_players: Mapped[list["LineupPlayer"]] = relationship(
        "LineupPlayer",
        back_populates="lineup",
        cascade="all, delete-orphan",
    )


class LineupPlayer(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Tabla intermedia entre Lineup y Player con rol (titular/suplente) y orden (1, 2, 3)."""

    __tablename__ = "lineup_players"
    __table_args__ = (
        UniqueConstraint("lineup_id", "player_id", name="uq_lineup_player"),
        UniqueConstraint("lineup_id", "role", "order", name="uq_lineup_role_order"),
        CheckConstraint('"order" BETWEEN 1 AND 3', name="order_range_1_to_3"),
    )

    lineup_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("lineups.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    player_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("players.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    role: Mapped[LineupRole] = mapped_column(String(20), nullable=False)
    order: Mapped[int] = mapped_column(Integer, nullable=False)

    lineup: Mapped["Lineup"] = relationship("Lineup", back_populates="lineup_players")
    player: Mapped["Player"] = relationship("Player", back_populates="lineup_entries")


#   Tabla Club
class Club(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "clubs"

    owner_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    lineup_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("lineups.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )

    name: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    avatar_url: Mapped[str] = mapped_column(String(500), nullable=False)
    primary_color: Mapped[str] = mapped_column(String(10), nullable=False)
    secondary_color: Mapped[str] = mapped_column(String(10), nullable=False)
    points: Mapped[int] = mapped_column(Integer, default=0, index=True, nullable=False)

    owner: Mapped["User"] = relationship("User", back_populates="club")
    lineup: Mapped["Lineup | None"] = relationship("Lineup", back_populates="club")
    players: Mapped[list["Player"]] = relationship(
        "Player", back_populates="club", cascade="all, delete-orphan"
    )
    behaviors: Mapped[list["Behavior"]] = relationship(
        "Behavior", back_populates="club", cascade="all, delete-orphan"
    )

    dt_behaviors: Mapped["DTBehavior"] = relationship(
        "DTBehavior", back_populates="club", cascade="all, delete-orphan"
    )

    statistics: Mapped["ClubStatistics"] = relationship(
        "ClubStatistics",
        back_populates="club",
        uselist=False,
        cascade="all, delete-orphan",
    )
