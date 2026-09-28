"""
Modelado de entidades: Club, Behaviours y Players.
"""

from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from futbot_server.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from futbot_server.models.user import User


#   Tabla Club
class Club(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "clubs"

    owner_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    #   A definir tipos
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    avatar_url: Mapped[str] = mapped_column(String(500), nullable=False)
    primary_color: Mapped[str] = mapped_column(String(20), nullable=False)
    secondary_color: Mapped[str] = mapped_column(String(20), nullable=False)
    points: Mapped[int] = mapped_column(Integer, default=0, index=True, nullable=False)

    # Alineación predeterminada del club (formación 1-1-1 por defecto, 3 titulares y 3 suplentes)
    formation: Mapped[str] = mapped_column(String(20), default="1-1-1", nullable=False)
    starters: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    substitutes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    owner: Mapped["User"] = relationship("User", back_populates="club")
    players: Mapped[list["Player"]] = relationship(
        "Player", back_populates="club", cascade="all, delete-orphan"
    )
    behaviors: Mapped[list["Behavior"]] = relationship(
        "Behavior", back_populates="club", cascade="all, delete-orphan"
    )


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
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)

    club: Mapped["Club"] = relationship("Club", back_populates="behaviors")
    players: Mapped[list["Player"]] = relationship("Player", back_populates="behavior")


#   Tabla Player
class Player(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "players"
    __table_args__ = (
        UniqueConstraint("club_id", "number", name="uq_players_club_number"),
        CheckConstraint("power BETWEEN 20 AND 100", name="power_range"),
        CheckConstraint("agility BETWEEN 20 AND 100", name="agility_range"),
        CheckConstraint("control BETWEEN 20 AND 100", name="control_range"),
        CheckConstraint("speed BETWEEN 20 AND 100", name="speed_range"),
        CheckConstraint("strength BETWEEN 20 AND 100", name="strength_range"),
        CheckConstraint(
            "power + agility + control + speed + strength = 300",
            name="pacss_sum_300",
        ),
    )

    club_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clubs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    behavior_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("behaviors.id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)

    power: Mapped[int] = mapped_column(Integer, nullable=False)
    agility: Mapped[int] = mapped_column(Integer, nullable=False)
    control: Mapped[int] = mapped_column(Integer, nullable=False)
    speed: Mapped[int] = mapped_column(Integer, nullable=False)
    strength: Mapped[int] = mapped_column(Integer, nullable=False)

    #   Baja lógica para DELETE /players/{id}
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    club: Mapped["Club"] = relationship("Club", back_populates="players")
    behavior: Mapped["Behavior | None"] = relationship("Behavior", back_populates="players")
