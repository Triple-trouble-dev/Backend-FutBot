from pydantic import BaseModel, ConfigDict, Field

from futbot_server.models.enums import OnboardingState


class ClubSummaryResponse(BaseModel):
    id: str
    name: str
    avatar_url: str
    primary_color: str
    secondary_color: str
    points: int

    model_config = ConfigDict(from_attributes=True)


class UserResponse(BaseModel):
    id: str
    username: str
    onboarding_status: OnboardingState
    club: ClubSummaryResponse | None = None  # Se mapea automáticamente con user.club

    # Le dice a Pydantic que lea los datos directamente del modelo ORM de SQLAlchemy
    model_config = ConfigDict(from_attributes=True)


# --------------------------------
# GET usuarios
# --------------------------------
class UserSearchItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str


class UserSearchResponse(BaseModel):
    items: list[UserSearchItem]
    total_pages: int = Field(serialization_alias="totalPages")


class OnboardingUpdateRequest(BaseModel):
    status: OnboardingState


# ----------------
# PATCH /users/me
# --------------


class EditProfileResponse(BaseModel):
    username: str
    avatar_url: str
