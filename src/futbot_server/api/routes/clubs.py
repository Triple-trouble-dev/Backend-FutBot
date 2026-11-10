from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status

from futbot_server.core.database import DbSessionDep
from futbot_server.core.dependecies import get_current_user
from futbot_server.core.exceptions import ValidationError  # o la que uses para 422/400
from futbot_server.core.storage import ALLOWED_CONTENT_TYPES, MAX_AVATAR_SIZE_BYTES
from futbot_server.models.enums import MatchStatus
from futbot_server.models.user import User
from futbot_server.schemas.club import (
    ClubCreate,
    ClubCreateResponse,
    GetClubResponse,
    PaginatedMatchHistoryResponse,
    PlayerCreateRequest,
    PlayerCreateResponse,
)
from futbot_server.schemas.lineup import LineupSchema
from futbot_server.schemas.players import PlayerSearchResponse
from futbot_server.services.club import (
    create_club_service,
    create_player,
    get_club_service,
    get_lineup,
    get_match_history_from_club_endpoint,
)
from futbot_server.services.players import list_players_club

router = APIRouter(prefix="/clubs", tags=["Clubes"])


# Deuda tecnica: hay logica en routes
# Deuda tecnica: se usan codigo http en vez de los nuestros


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ClubCreateResponse)
# cuando el endpoint recibe multipart/form-data,
# todos los campos que no sean el archivo tienen que declararse explícitamente como Form(...)
async def create_club(
    db: DbSessionDep,
    name: str = Form(...),
    primary_color: str = Form(...),
    secondary_color: str = Form(...),
    avatar: UploadFile = File(...),
    user_from_token: User = Depends(get_current_user),
) -> ClubCreateResponse:
    if avatar.content_type not in ALLOWED_CONTENT_TYPES:
        raise ValidationError("El avatar debe ser una imagen PNG, JPEG o WEBP")

    contents = await avatar.read()
    if len(contents) > MAX_AVATAR_SIZE_BYTES:
        raise ValidationError("El avatar no puede superar los 2 MB")
    await avatar.seek(0)

    club_data = ClubCreate(
        name=name,
        primary_color=primary_color,
        secondary_color=secondary_color,
    )

    club = await create_club_service(
        db=db,
        user=user_from_token,
        club_data=club_data,
        avatar_file=avatar.file,
        avatar_content_type=avatar.content_type or "application/octet-stream",
        avatar_filename=avatar.filename or "avatar.png",
    )

    return ClubCreateResponse.model_validate(club)


@router.post("/{id}/players", response_model=PlayerCreateResponse, status_code=201)
async def create_player_endpoint(
    data: PlayerCreateRequest,
    db: DbSessionDep,
    id: str,
    current_user: User = Depends(get_current_user),
) -> PlayerCreateResponse:
    new_player = await create_player(db, data, id, current_user)

    return PlayerCreateResponse.model_validate(new_player)


@router.get("/{id}/players", response_model=PlayerSearchResponse, status_code=200)
async def get_club_players_list(
    db: DbSessionDep,
    id: str,
    q: str | None = None,
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=10, ge=1, le=100),
    page_size: int | None = Query(default=None, ge=1, le=100),
    current_user: User = Depends(get_current_user),
) -> PlayerSearchResponse:
    effective_page_size = page_size if page_size is not None else pageSize
    return await list_players_club(
        db=db,
        club_id=id,
        page=page,
        page_size=effective_page_size,
        q=q,
        user=current_user,
    )


# Deuda tecnica: aca usamos HTTP error en vez de los errores definidos por nosotros
@router.get("/{id}/lineup", response_model=LineupSchema, status_code=status.HTTP_200_OK)
async def get_club_lineup(
    db: DbSessionDep, id: str, current_user: User = Depends(get_current_user)
) -> LineupSchema:
    lineup = await get_lineup(db, id, current_user)
    return lineup


# Obtener historial de partidos de un club
@router.get("/{id}/matches", response_model=PaginatedMatchHistoryResponse, status_code=200)
async def get_match_history_from_club(
    db: DbSessionDep,
    id: str,
    status: MatchStatus | None = None,
    page: int | None = None,
    pageSize: int | None = 10,
    current_user: User = Depends(get_current_user),
) -> PaginatedMatchHistoryResponse:
    response = await get_match_history_from_club_endpoint(
        db, id, status, page, pageSize, current_user
    )
    return response


# -----------------------------------------------------------
@router.get("/{id}", response_model=GetClubResponse, status_code=status.HTTP_200_OK)
async def get_data_club(
    db: DbSessionDep, id: str, current_user: User = Depends(get_current_user)
) -> GetClubResponse:
    return await get_club_service(db, id, current_user)
