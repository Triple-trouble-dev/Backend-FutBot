"""
Modelado de entidades: Leagues, Participation y Matches.
"""

from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from futbot_server.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from futbot_server.models.enums import LeagueStatus, MatchStatus, MatchType

if TYPE_CHECKING:
    from futbot_server.models.club import Club, Lineup


#   Tabla Ligas
class League(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "leagues"
    __table_args__ = (CheckConstraint("max_teams >= min_teams", name="max_gte_min_teams"),)

    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    host_club_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clubs.id", ondelete="CASCADE"),
        nullable=False,
    )
    min_teams: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    max_teams: Mapped[int] = mapped_column(Integer, default=8, nullable=False)
    match_duration: Mapped[int] = mapped_column(Integer, default=180, nullable=False)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[LeagueStatus] = mapped_column(
        String(20),
        default=LeagueStatus.PENDING,
        index=True,
        nullable=False,
    )
    decided_by_penalties: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    memberships: Mapped[list["LeagueMembership"]] = relationship(
        "LeagueMembership",
        back_populates="league",
        cascade="all, delete-orphan",
    )
    matches: Mapped[list["Match"]] = relationship(
        "Match",
        back_populates="league",
        cascade="all, delete-orphan",
    )


class LeagueMembership(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Representa la participación de un club en una liga, su lineup_id y sus puntos."""

    __tablename__ = "league_memberships"
    __table_args__ = (UniqueConstraint("league_id", "club_id", name="uq_league_club"),)

    league_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("leagues.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    club_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clubs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    lineup_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("lineups.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )

    points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    matches_played: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    wins: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    draws: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    losses: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    goals_for: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    goals_against: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    penalty_goals_for: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    penalty_goals_against: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    league: Mapped["League"] = relationship("League", back_populates="memberships")
    lineup: Mapped["Lineup"] = relationship("Lineup")


# Tabla estadisticas de club
class ClubStatistics(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "clubs_statistics"

    club_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clubs.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )

    # Solo de ligas publicas
    points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    matches_played: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    wins: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    draws: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    losses: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    goals_for: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    goals_against: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    penalty_goals_for: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    penalty_goals_against: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    club: Mapped["Club"] = relationship("Club", back_populates="statistics")


#   Tabla Partidos
class Match(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "matches"

    league_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("leagues.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    type: Mapped[MatchType] = mapped_column(String(20), nullable=False)
    status: Mapped[MatchStatus] = mapped_column(
        String(20),
        default=MatchStatus.SCHEDULED,
        index=True,
        nullable=False,
    )
    round: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration: Mapped[int] = mapped_column(Integer, default=180, nullable=False)
    match_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    home_club_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clubs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    away_club_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clubs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    home_lineup_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("lineups.id", ondelete="RESTRICT"),
        nullable=False,
    )
    away_lineup_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("lineups.id", ondelete="RESTRICT"),
        nullable=False,
    )
    home_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_score: Mapped[int | None] = mapped_column(Integer, nullable=True)

    home_penalty_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_penalty_score: Mapped[int | None] = mapped_column(Integer, nullable=True)

    league: Mapped["League | None"] = relationship("League", back_populates="matches")
    home_lineup: Mapped["Lineup"] = relationship("Lineup", foreign_keys=[home_lineup_id])
    away_lineup: Mapped["Lineup"] = relationship("Lineup", foreign_keys=[away_lineup_id])
    home_club: Mapped["Club"] = relationship("Club", foreign_keys=[home_club_id])
    away_club: Mapped["Club"] = relationship("Club", foreign_keys=[away_club_id])
