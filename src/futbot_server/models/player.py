"""
Modelado de entidades: Players.
"""

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from futbot_server.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from .behavior import Behavior
    from .club import Club, LineupPlayer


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
    name: Mapped[str] = mapped_column(String(30), nullable=False)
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
    lineup_entries: Mapped[list["LineupPlayer"]] = relationship(
        "LineupPlayer", back_populates="player"
    )
