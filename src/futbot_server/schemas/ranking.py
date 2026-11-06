from pydantic import BaseModel, Field


class ItemRankingResponse(BaseModel):
    position: int
    club_id: str
    name: str
    avatar_url: str
    points: int
    wins: int
    losses: int
    goals_for: int
    goals_against: int
    is_user_club: bool


class RankingPaginatedResponse(BaseModel):
    items: list[ItemRankingResponse]
    total_pages: int = Field(serialization_alias="totalPages")
