from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel

from futbot_server.models.enums import FriendlyStatus


class InboxItemType(StrEnum):
    FRIEND_REQUEST = "friend_request"
    FRIENDLY_INVITE = "friendly_invite"


class SimpleUser(BaseModel):
    id: str
    username: str


class InboxItem(BaseModel):
    id: str
    type: InboxItemType
    sender: SimpleUser
    recipient: SimpleUser
    status: FriendlyStatus
    created_at: datetime
    match_id: str | None = None


class PaginatedInboxResponse(BaseModel):
    items: list[InboxItem]
    total_pages: int
