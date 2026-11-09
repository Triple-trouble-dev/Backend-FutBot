"""
Tipos Enums que van a ser usados dentro de la DB
"""

from enum import StrEnum


class OnboardingState(StrEnum):
    ACCOUNT = "account"
    PENDING_VERIFICATION = "pending_verification"
    CLUB = "club"
    PLAYERS = "players"
    LINEUP = "lineup"
    COMPLETED = "completed"


class LineupRole(StrEnum):
    STARTER = "starter"
    SUBSTITUTE = "substitute"


class LeagueStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    FINISHED = "finished"


class MatchType(StrEnum):
    LEAGUE = "league"
    FRIENDLY = "friendly"


class MatchStatus(StrEnum):
    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    FINISHED = "finished"


class RequestStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class FriendlyStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    FINISHED = "finished"


class WatcherStatus(StrEnum):
    HOME = "home"
    VISITOR = "visitor"
    EXTERNAL = "external"
