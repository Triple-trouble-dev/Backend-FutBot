import uuid
from collections.abc import Callable

import pytest
from httpx import AsyncClient
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import ConflictError
from futbot_server.models.club import Club
from futbot_server.models.user import User
from futbot_server.schemas.club import ClubCreate
from futbot_server.services.club import create_club_service

# TESTEO:
#   1. schema --> los datos son validos?
#   2. service --> se crea el club?
#   3. route --> funciona la coneccion de todo-http?

# payload esperado: {name, avatar_url, pprimary_colr, secondary_color}

## payloads invalidos
PayloadModifier = Callable[[dict[str, object]], object]
INVALID_PAYLOAD_MODIFIERS: list[PayloadModifier] = [
    lambda p: p.pop("name"),  # Falta el campo name (lo deberia rechazar pedantic)
    lambda p: p.pop("avatar_url"),  # Falta campo avatar (lo deberia rechazar pedantic) ... etc
    lambda p: p.pop("primary_color"),
    lambda p: p.pop("secondary_color"),
    lambda p: p.update(name=""),  # Nombre vacío (lo deberia rechazar schema min_length = 2)
    lambda p: p.update(
        name="   "
    ),  # Nombre solo espacios (schema elimina espacios, termina siendo vacio)
    lambda p: p.update(
        name="a" * 31
    ),  # Nombre demasiado largo (schema exige longitud maxima de 18)
    lambda p: p.update(
        avatar_url="a" * 501
    ),  # URL demasiado larga (schema exige longitud maxima de 500)
    lambda p: p.update(primary_color="rojo"),  # Color no hexadecimal (no cumple formato de schema)
    lambda p: p.update(
        secondary_color="#12345"
    ),  # Color con largo incorrecto (no cumple formato de schema)
    lambda p: p.update(name=123),  # Tipo incorrecto de name (no cumple formato de schema)
]


# Funcion para crear plyload valido, override permite reemplazar camps luego
def _make_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": f"Club_{uuid.uuid4().hex[:8]}",  # Nombre aleatorio
        "avatar_url": "https://example.com/avatar.png",
        "primary_color": "#FF0000",
        "secondary_color": "#0000FF",
    }

    payload.update(overrides)

    return payload


# Funcion para contar cuantos clubs pertenecen a un usuario
async def _count_clubs_of(db: AsyncSession, owner_id: str) -> int:
    result = await db.execute(select(func.count(Club.id)).where(Club.owner_id == owner_id))
    return result.scalar_one()  # obtiene el único valor producido por COUNT().


# TEST:
#   - límites de largo
#   - formato de color
#   - campos requeridos


class TestSchemasClub:
    # Comprueba que un payload que cumple las validaciones
    # puede convertirse correctamente en un ClubCreate.
    def test_valid_payload(self) -> None:
        # model_validate toma el diccionario y lo valida contra ClubCreate.
        club = ClubCreate.model_validate(_make_payload(name="404"))

        # Comprueba que el nombre fue aceptado correctamente.
        assert club.name == "404"

        # Comprueba que el color fue aceptado correctamente.
        assert club.primary_color == "#FF0000"

    # Comprueba que los espacios al principio y al final del string
    # son eliminados por la configuración del schema.
    def test_name_is_stripped(self) -> None:
        club = ClubCreate.model_validate(_make_payload(name="  404  "))

        # Se espera que Pydantic lo deje como "Los Halcones".
        assert club.name == "404"

    # Tamaño de name
    @pytest.mark.parametrize(  # parametrize hace que este mismo test se ejecute varias veces.
        "name,is_valid",
        # Casos que se van a probar.
        [("ab", True), ("a" * 30, False), ("", False), ("a", False), ("a" * 31, False)],
    )
    def test_name_length_boundaries(self, name: str, is_valid: bool) -> None:
        if is_valid:  # Si es valido lo uso
            assert ClubCreate.model_validate(_make_payload(name=name)).name == name
        else:  # si no es valido deberia lanzar excepcion
            with pytest.raises(PydanticValidationError):
                ClubCreate.model_validate(_make_payload(name=name))

    # Colores invalidos
    @pytest.mark.parametrize("color", ["red", "FF0000", "#FFF", "#GG0000", "#FF00000", ""])
    def test_invalid_colors_rejected(self, color: str) -> None:
        with pytest.raises(PydanticValidationError):
            ClubCreate.model_validate(_make_payload(primary_color=color))
        with pytest.raises(PydanticValidationError):
            ClubCreate.model_validate(_make_payload(secondary_color=color))

    # URL demasiado larga
    def test_avatar_url_too_long_rejected(self) -> None:
        with pytest.raises(PydanticValidationError):
            ClubCreate.model_validate(_make_payload(avatar_url="a" * 501))

    # Campos obligatorios
    @pytest.mark.parametrize(
        "missing_field",
        ["name", "avatar_url", "primary_color", "secondary_color"],  # campos que voy a eliminar
    )
    def test_required_fields(self, missing_field: str) -> None:
        payload = _make_payload()  # payload valido
        del payload[missing_field]  # elimino campo
        with pytest.raises(PydanticValidationError):
            ClubCreate.model_validate(payload)


# Test service: logica


class TestServicesClub:
    # usuario que ya tiene club
    @pytest.mark.asyncio
    async def test_user_with_club_raises_conflict(
        self, db_session: AsyncSession, test_club: Club, test_user: User
    ) -> None:
        data = ClubCreate.model_validate(_make_payload())
        with pytest.raises(ConflictError):
            await create_club_service(db=db_session, user=test_user, club_data=data)

    # nombre de club ya usado
    @pytest.mark.asyncio
    async def test_duplicate_name_raises_conflict(
        self, db_session: AsyncSession, test_user: User, other_club: Club
    ) -> None:
        data = ClubCreate.model_validate(_make_payload(name=other_club.name))
        with pytest.raises(ConflictError):
            await create_club_service(db=db_session, user=test_user, club_data=data)


# Test de routes
#   201 → creación exitosa
#   401 → no autorizado
#   409 → conflicto
#   422 → datos inválidos


class TestRoutesClub:
    # creacion exitosa + persistencia
    @pytest.mark.asyncio
    async def test_post_club_success_and_persistence_201(
        # Cliente HTTP utilizado para llamar al endpoint.
        self,
        async_client: AsyncClient,
        # Headers que contienen un token válido del test_user.
        auth_headers: dict[str, str],
        # Usuario autenticado que corresponde al token.
        test_user: User,
        # Sesión de DB que permite comprobar qué quedó persistido.
        db_session: AsyncSession,
    ) -> None:
        payload = _make_payload()
        response = await async_client.post("/clubs", json=payload, headers=auth_headers)
        assert response.status_code == 201  # fue exitosa?
        result = await db_session.execute(
            select(Club).where(Club.name == payload["name"])
        )  # esta en la bd?
        club = result.scalar_one()

        assert club.name == payload["name"]
        assert club.avatar_url == payload["avatar_url"]
        assert club.primary_color == payload["primary_color"]
        assert club.secondary_color == payload["secondary_color"]
        assert club.owner_id == test_user.id
        assert club.lineup_id is None

    # no autorizado 401
    @pytest.mark.asyncio
    async def test_post_club_unauthorized_401(self, async_client: AsyncClient) -> None:
        payload = _make_payload()

        # caso 1: no hay token
        res_no_auth = await async_client.post("/clubs", json=payload)
        assert res_no_auth.status_code == 401

        # caso 2: token invalido
        res_bad_token = await async_client.post(
            "/clubs", json=payload, headers={"Authorization": "Bearer token_falso"}
        )
        assert res_bad_token.status_code == 401

    # ya tiene club 409
    @pytest.mark.asyncio
    async def test_post_club_user_already_has_club_409(
        self,
        async_client: AsyncClient,  # cliente http
        auth_headers: dict[str, str],  # token valido
        test_club: Club,
        test_user: User,
        db_session: AsyncSession,
    ) -> None:
        res = await async_client.post("/clubs", json=_make_payload(), headers=auth_headers)
        assert res.status_code == 409

        assert (
            await _count_clubs_of(db_session, test_user.id) == 1
        )  # no se persistio en la base de datos

    # nombre de club ya usado 409
    @pytest.mark.asyncio
    async def test_post_club_name_in_use_409(
        self,
        async_client: AsyncClient,
        auth_headers: dict[str, str],
        other_club: Club,
        test_user: User,
        db_session: AsyncSession,
    ) -> None:
        res = await async_client.post(
            "/clubs",
            json=_make_payload(name=other_club.name),
            headers=auth_headers,  # mismo nombre
        )
        assert res.status_code == 409

        assert (
            await _count_clubs_of(db_session, test_user.id) == 0
        )  # no se persiste en la base de datos

    # datos invalidos 422
    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload_modifier", INVALID_PAYLOAD_MODIFIERS)
    async def test_post_club_validation_errors_422(
        self,
        async_client: AsyncClient,
        auth_headers: dict[str, str],
        test_user: User,
        db_session: AsyncSession,
        # En cada ejecución uno de los modificadores de INVALID_PAYLOAD_MODIFIERS.
        payload_modifier: PayloadModifier,
    ) -> None:
        payload = _make_payload()  # valido
        payload_modifier(payload)  # modificado

        res = await async_client.post("/clubs", json=payload, headers=auth_headers)
        assert res.status_code == 422
        assert (
            await _count_clubs_of(db_session, test_user.id) == 0
        )  # no se persiste en la base de datos
