import uuid

import pytest
from httpx import AsyncClient
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.core.exceptions import (
    ConflictError,
    ForbiddenError,
    ValidationError,
)
from futbot_server.models import User
from futbot_server.models.club import Club, Lineup, LineupPlayer
from futbot_server.models.player import Player
from futbot_server.schemas.lineup import LineupResponse, LineupUpdate, StarterPlayerSchema
from futbot_server.services.lineup import update_club_lineup_service


def _make_payload(players: list[Player], formation: str = "1-1-1") -> dict[str, object]:
    """Genera un payload válido con los 6 primeros jugadores recibidos."""
    return {
        "formation": formation,
        "starters": [{"id": players[i].id, "order": i + 1} for i in range(3)],
        "substitutes": [players[i].id for i in range(3, 6)],
    }


# validacion de pydantic (limites de orden y campos requeridos)
class TestSchemasLineup:
    @pytest.mark.parametrize(
        "order,is_valid", [(1, True), (2, True), (3, True), (0, False), (4, False)]
    )
    def test_starter_order_boundaries(self, order: int, is_valid: bool) -> None:
        if is_valid:
            assert StarterPlayerSchema(id="p1", order=order).order == order
        else:
            with pytest.raises(PydanticValidationError):
                StarterPlayerSchema(id="p1", order=order)

    @pytest.mark.parametrize("missing_field", ["formation", "starters", "substitutes"])
    def test_lineup_update_required_fields(self, missing_field: str) -> None:
        payload = {
            "formation": "1-1-1",
            "starters": [{"id": "p1", "order": 1}],
            "substitutes": ["p2"],
        }
        del payload[missing_field]
        with pytest.raises(PydanticValidationError):
            LineupUpdate.model_validate(payload)

    def test_lineup_response_serialization(self) -> None:
        resp = LineupResponse(
            formation="1-1-1",
            starters=[StarterPlayerSchema(id="p1", order=1)],
            substitutes=["p2"],
        )
        assert resp.model_dump()["formation"] == "1-1-1"


# reglas de negocio y excepciones del servicio
class TestServicesLineup:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "starters_count,subs_count",
        [(2, 3), (4, 3), (3, 2), (3, 4)],
    )
    async def test_invalid_players_count_raises_validation_error(
        self, db_session: AsyncSession, test_user: User, starters_count: int, subs_count: int
    ) -> None:
        """Debe haber exactamente 3 titulares y 3 suplentes (422 ValidationError)."""
        data = LineupUpdate(
            formation="1-1-1",
            starters=[
                StarterPlayerSchema(id=f"p{i}", order=(i % 3) + 1) for i in range(starters_count)
            ],
            substitutes=[f"s{i}" for i in range(subs_count)],
        )
        with pytest.raises(ValidationError):
            await update_club_lineup_service(
                club_id="club-1", data=data, db=db_session, user=test_user
            )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("orders", [[1, 1, 2], [1, 2, 2], [2, 3, 3]])
    async def test_duplicate_orders_raises_validation_error(
        self, db_session: AsyncSession, test_user: User, orders: list[int]
    ) -> None:
        """Los órdenes de los titulares no pueden repetirse y deben ser {1, 2, 3}."""
        data = LineupUpdate(
            formation="1-1-1",
            starters=[
                StarterPlayerSchema(id=f"p{i}", order=ord_val) for i, ord_val in enumerate(orders)
            ],
            substitutes=["s1", "s2", "s3"],
        )
        with pytest.raises(ValidationError):
            await update_club_lineup_service(
                club_id="club-1", data=data, db=db_session, user=test_user
            )

    @pytest.mark.asyncio
    async def test_duplicate_player_across_roles_raises_conflict(
        self, db_session: AsyncSession, test_club: Club, test_user: User, test_players: list[Player]
    ) -> None:
        """Un jugador no puede repetirse entre titulares y suplentes (409 Conflict)."""
        data = LineupUpdate(
            formation="1-1-1",
            starters=[StarterPlayerSchema(id=test_players[0].id, order=1)]
            + [StarterPlayerSchema(id=test_players[i].id, order=i + 1) for i in (1, 2)],
            substitutes=[test_players[0].id, test_players[4].id, test_players[5].id],  # Repite p0
        )
        with pytest.raises(ConflictError):
            await update_club_lineup_service(
                club_id=test_club.id, data=data, db=db_session, user=test_user
            )

    @pytest.mark.asyncio
    async def test_non_owner_raises_forbidden(
        self,
        db_session: AsyncSession,
        test_club: Club,
        other_user: User,
        test_players: list[Player],
    ) -> None:
        """Modificar la alineación de un club ajeno lanza ForbiddenError (403)."""
        data = LineupUpdate.model_validate(_make_payload(test_players))
        with pytest.raises(ForbiddenError):
            await update_club_lineup_service(
                club_id=test_club.id, data=data, db=db_session, user=other_user
            )


# endpoints http (auth, 403, 404, 409, 422 y 200 ok)
class TestRoutesLineup:
    @pytest.mark.asyncio
    async def test_put_lineup_unauthorized_401(
        self, async_client: AsyncClient, test_club: Club, test_players: list[Player]
    ) -> None:
        """Petición sin token o con token inválido responde 401 Unauthorized."""
        payload = _make_payload(test_players)
        res_no_auth = await async_client.put(f"/clubs/{test_club.id}/lineup", json=payload)
        assert res_no_auth.status_code == 401

        res_bad_token = await async_client.put(
            f"/clubs/{test_club.id}/lineup",
            json=payload,
            headers={"Authorization": "Bearer token_falso"},
        )
        assert res_bad_token.status_code == 401
        assert res_bad_token.json().get("error") == "UNAUTHORIZED"

    @pytest.mark.asyncio
    async def test_put_lineup_forbidden_403(
        self,
        async_client: AsyncClient,
        test_club: Club,
        other_auth_headers: dict[str, str],
        test_players: list[Player],
    ) -> None:
        """Usuario autenticado que no es dueño del club recibe 403 Forbidden."""
        res = await async_client.put(
            f"/clubs/{test_club.id}/lineup",
            json=_make_payload(test_players),
            headers=other_auth_headers,
        )
        assert res.status_code == 403
        assert res.json().get("error") == "FORBIDDEN"

    @pytest.mark.asyncio
    async def test_put_lineup_not_found_404(
        self, async_client: AsyncClient, auth_headers: dict[str, str], test_players: list[Player]
    ) -> None:
        """ID de club inexistente responde 404 Not Found."""
        res = await async_client.put(
            f"/clubs/{uuid.uuid4()}/lineup",
            json=_make_payload(test_players),
            headers=auth_headers,
        )
        assert res.status_code == 404
        assert res.json().get("error") == "NOT_FOUND"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "payload_modifier",
        [
            lambda p: p.pop("formation"),  # Falta campo
            lambda p: p["starters"].pop(),  # 2 titulares en vez de 3
            lambda p: p["starters"].__setitem__(0, {"id": "x", "order": 5}),  # Orden > 3
        ],
    )
    async def test_put_lineup_validation_errors_422(
        self,
        async_client: AsyncClient,
        test_club: Club,
        auth_headers: dict[str, str],
        test_players: list[Player],
        payload_modifier: object,
    ) -> None:
        """Datos inválidos o incompletos responden 422 Unprocessable Entity."""
        payload = _make_payload(test_players)
        if callable(payload_modifier):
            payload_modifier(payload)

        res = await async_client.put(
            f"/clubs/{test_club.id}/lineup",
            json=payload,
            headers=auth_headers,
        )
        assert res.status_code == 422
        assert res.json().get("error") == "VALIDATION_ERROR"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("scenario", ["other_club_player", "inactive_player"])
    async def test_put_lineup_conflict_errors_409(
        self,
        async_client: AsyncClient,
        test_club: Club,
        auth_headers: dict[str, str],
        test_players: list[Player],
        other_club_player: Player,
        scenario: str,
    ) -> None:
        """Jugador ajeno o inactivo (is_active=False) responde 409 Conflict."""
        payload = _make_payload(test_players)
        if scenario == "other_club_player":
            payload["substitutes"] = [other_club_player.id, test_players[4].id, test_players[5].id]
        else:
            inactive = test_players[6]  # is_active=False
            payload["starters"] = [
                {"id": test_players[0].id, "order": 1},
                {"id": test_players[1].id, "order": 2},
                {"id": inactive.id, "order": 3},
            ]

        res = await async_client.put(
            f"/clubs/{test_club.id}/lineup",
            json=payload,
            headers=auth_headers,
        )
        assert res.status_code == 409
        assert res.json().get("error") == "CONFLICT"

    @pytest.mark.asyncio
    async def test_put_lineup_success_and_persistence_200(
        self,
        async_client: AsyncClient,
        test_club: Club,
        auth_headers: dict[str, str],
        test_players: list[Player],
        db_session: AsyncSession,
    ) -> None:
        """PUT exitoso responde 200 OK y persiste en base de datos.
        Una actualización subsecuente reemplaza la táctica.
        """
        res1 = await async_client.put(
            f"/clubs/{test_club.id}/lineup",
            json=_make_payload(test_players, formation="1-1-1"),
            headers=auth_headers,
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["formation"] == "1-1-1"
        assert len(data1["starters"]) == 3
        assert len(data1["substitutes"]) == 3

        payload2 = {
            "formation": "2-0-1",
            "starters": [
                {"id": test_players[3].id, "order": 3},
                {"id": test_players[4].id, "order": 1},
                {"id": test_players[5].id, "order": 2},
            ],
            "substitutes": [test_players[0].id, test_players[1].id, test_players[2].id],
        }
        res2 = await async_client.put(
            f"/clubs/{test_club.id}/lineup",
            json=payload2,
            headers=auth_headers,
        )
        assert res2.status_code == 200
        assert res2.json()["formation"] == "2-0-1"

        # comprobacion en la db
        club_lineup_id: str = (
            await db_session.execute(select(Club.lineup_id).where(Club.id == test_club.id))
        ).scalar_one()
        lineup: Lineup = (
            await db_session.execute(select(Lineup).where(Lineup.id == club_lineup_id))
        ).scalar_one()
        assert lineup.positions == "2-0-1"

        players_res = await db_session.execute(
            select(LineupPlayer).where(LineupPlayer.lineup_id == club_lineup_id)
        )
        players_in_db: list[LineupPlayer] = list(players_res.scalars().all())
        assert len(players_in_db) == 6
