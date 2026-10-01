from pydantic import BaseModel, ConfigDict, Field


# --------------------------------
# GET friends
# --------------------------------
class ClubItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    avatar_url: str


class FriendSearchItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    club: (
        ClubItem  # NO OLIVDAR MANEJO DE ERROR: si no tiene club mi amigo no deberia poder amistarme
    )


class FriendSearchResponse(BaseModel):
    items: list[FriendSearchItem]
    total_pages: int = Field(serialization_alias="totalPages")
