from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from futbot_server.models.enums import RequestStatus


# --------------------------------
# GET friends---------------------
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


class FriendRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    sender_id: str
    receiver_id: str
    # RequestStatus.PENDING should not be allowed here,
    # but i dont want to make another enum just for this response class
    status: RequestStatus


# --------------------------------
# PATCH friends/requests/{id}-----
# --------------------------------
class FriendRequestDecision(BaseModel):
    status: Literal[RequestStatus.ACCEPTED, RequestStatus.REJECTED] = Field(
        ...,
        description="decision status for friend request",
        examples=["accepted", "rejected"],
    )


# --------------------------------
# POST friends/request------------
# --------------------------------
class SendInvitationRequest(BaseModel):
    user_id: str


# reciclamos class FriendRequestResponse
