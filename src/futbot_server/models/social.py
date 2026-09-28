"""
Modelado de entidades: Friendships, FriendRequests, FriendlyInvites.
"""

from typing import Any

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from futbot_server.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from futbot_server.models.enums import FriendlyStatus, RequestStatus


class Friendship(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Relación de amistad confirmada (consultada en GET /friends)."""

    __tablename__ = "friendships"
    __table_args__ = (UniqueConstraint("user_id", "friend_id", name="uq_friendship_pair"),)

    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    friend_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )


class FriendRequest(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Solicitudes enviadas vía POST /friend/request y consultadas en GET /inbox."""

    __tablename__ = "friend_requests"

    sender_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    receiver_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    status: Mapped[RequestStatus] = mapped_column(
        String(20),
        default=RequestStatus.PENDING,
        index=True,
        nullable=False,
    )


class FriendlyInvite(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Invitaciones a partidos amistosos (POST /friendlies, PATCH /friendlies/{id} y GET /inbox)."""

    __tablename__ = "friendly_invites"

    sender_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    opponent_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    status: Mapped[FriendlyStatus] = mapped_column(
        String(20),
        default=FriendlyStatus.PENDING,
        index=True,
        nullable=False,
    )
    sender_lineup: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    opponent_lineup: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    match_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("matches.id", ondelete="SET NULL"),
        nullable=True,
    )
