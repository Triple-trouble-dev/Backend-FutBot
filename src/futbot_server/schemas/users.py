from pydantic import BaseModel, ConfigDict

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
