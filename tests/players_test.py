import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from futbot_server.models.club import Behavior, Club, Player


# test_players crea 7 jugadores (P_1..P_7), el 7 está inactivo
class TestListClubPlayers:
    # AUTENTICACION
    @pytest.mark.asyncio
    async def test_unauthorized_401(self, async_client: AsyncClient, test_club: Club) -> None:
        # sin token
        res_no_auth = await async_client.get(f"/clubs/{test_club.id}/players")
        assert res_no_auth.status_code == 401

        # token falso
        res_bad_token = await async_client.get(
            f"/clubs/{test_club.id}/players",
            headers={"Authorization": "Bearer token_falso"},
        )
        assert res_bad_token.status_code == 401

        # Código de error = "UNAUTHORIZED".
        assert res_bad_token.json().get("error") == "UNAUTHORIZED"

    # CLUB INEXISTENTE
    @pytest.mark.asyncio
    async def test_club_not_found_404(
        self, async_client: AsyncClient, auth_headers: dict[str, str]
    ) -> None:
        # uuid.uuid4() genera un UUID aleatorio.
        res = await async_client.get(f"/clubs/{uuid.uuid4()}/players", headers=auth_headers)
        assert res.status_code == 404

        # código de error de la API.
        assert res.json().get("error") == "NOT_FOUND"

    # LISTADO NORMAL DE JUGADORES
    async def test_returns_only_active_players_ordered_by_number(
        self,
        async_client: AsyncClient,
        test_club: Club,
        auth_headers: dict[str, str],
        test_players: list[Player],
    ) -> None:
        res = await async_client.get(f"/clubs/{test_club.id}/players", headers=auth_headers)
        assert res.status_code == 200

        body = res.json()  # Convierte la respuesta JSON en un objeto Python.

        # Devuelve activos (Se crearon 7, pero uno está inactivo)
        assert len(body) == 6

        # ordenados por numero
        assert [p["number"] for p in body] == [1, 2, 3, 4, 5, 6]

        # Guarda el ID del jugador inactivo (P_7).
        inactive_id = test_players[6].id

        # Comprueba que ese jugador no aparezca en la respuesta.
        assert inactive_id not in [p["id"] for p in body]

        # Guarda el primer jugador de la respuesta.
        first = body[0]

        # Comprueba que sea el jugador esperado.
        assert first["id"] == test_players[0].id
        assert first["name"] == "P_1"

        # Comprueba PACSS
        assert first["pacss"] == {
            "power": 60,
            "agility": 60,
            "control": 60,
            "speed": 60,
            "strength": 60,
        }

    # Testea que el dueño del club pueda ver el behavior_id
    # de los jugadores que tienen un comportamiento asignado.
    @pytest.mark.asyncio
    async def test_owner_sees_behavior_id(
        self,
        async_client: AsyncClient,
        test_club: Club,
        auth_headers: dict[str, str],
        test_players: list[Player],
        db_session: AsyncSession,
    ) -> None:
        # Crea un Behavior perteneciente al club.
        behavior = Behavior(club_id=test_club.id, name="Defensa 1", code="pass")

        # Agrega el Behavior a la sesión de la base de datos.
        db_session.add(behavior)
        await db_session.commit()
        await db_session.refresh(behavior)  # actualizacion

        # Asigna ese Behavior al primer jugador.
        test_players[0].behavior_id = behavior.id

        # Guarda la modificación del jugador.
        await db_session.commit()

        # Hace la petición autenticada como dueño del club.
        res = await async_client.get(f"/clubs/{test_club.id}/players", headers=auth_headers)
        assert res.status_code == 200
        body = res.json()

        # El primer jugador tiene un behavior asignado, el dueño debe poder verlo.
        assert body[0]["behavior_id"] == behavior.id

    # Testea que un usuario que NO es dueño pueda ver los jugadores,
    # pero no pueda ver sus behavior_id.
    @pytest.mark.asyncio
    async def test_non_owner_does_not_see_behavior_id(
        self,
        async_client: AsyncClient,
        test_club: Club,
        other_auth_headers: dict[str, str],
        test_players: list[Player],
        db_session: AsyncSession,
    ) -> None:
        # Crea un Behavior perteneciente al club.
        behavior = Behavior(club_id=test_club.id, name="Ataque 1", code="pass")
        db_session.add(behavior)
        await db_session.commit()
        await db_session.refresh(behavior)

        # Asigna el behavior al primer jugador.
        test_players[0].behavior_id = behavior.id
        await db_session.commit()

        # Hace la petición utilizando las credenciales
        # de un usuario que NO es dueño del club.
        res = await async_client.get(f"/clubs/{test_club.id}/players", headers=other_auth_headers)

        # El usuario igualmente tiene permitido consultar la lista.
        assert res.status_code == 200
        body = res.json()
        assert len(body) == 6

        # Ningún jugador debe mostrar behavior_id.
        assert all("behavior_id" not in p for p in body)

    # Ejecuta el mismo test varias veces con distintos valores de q.
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "q,expected_names",
        [
            ("P_3", ["P_3"]),
            ("p_3", ["P_3"]),  # no distingue mayúsculas
            ("  P_3  ", ["P_3"]),  # ignora espacios alrededor
            ("zzz", []),  # sin coincidencias
            ("P_7", []),  # coincide, pero está inactivo
        ],
    )
    async def test_search_by_name(
        self,
        async_client: AsyncClient,
        test_club: Club,
        auth_headers: dict[str, str],
        test_players: list[Player],
        q: str,
        expected_names: list[str],
    ) -> None:
        # Hace la petición enviando q como query parameter.
        res = await async_client.get(
            f"/clubs/{test_club.id}/players", params={"q": q}, headers=auth_headers
        )
        assert res.status_code == 200

        # Obtiene los nombres de los jugadores devueltos
        # y comprueba que coincidan con los esperados.
        assert [p["name"] for p in res.json()] == expected_names

    # Testea que page y pageSize funcionen correctamente.
    @pytest.mark.asyncio
    async def test_pagination(
        self,
        async_client: AsyncClient,
        test_club: Club,
        auth_headers: dict[str, str],
        test_players: list[Player],
    ) -> None:
        """page y pageSize recortan el listado (página 2 de tamaño 2 -> números 3 y 4)."""

        # Pide la página 2 y que cada página tenga 2 jugadores.
        #
        # Como los jugadores activos están ordenados:
        # página 1 → jugadores 1 y 2
        # página 2 → jugadores 3 y 4
        res = await async_client.get(
            f"/clubs/{test_club.id}/players",
            params={"page": 2, "pageSize": 2},
            headers=auth_headers,
        )

        # La petición debe ser exitosa.
        assert res.status_code == 200

        # Comprueba que efectivamente recibió
        # los jugadores número 3 y 4.
        assert [p["number"] for p in res.json()] == [3, 4]

    # Prueba distintos valores inválidos de paginación.
    # Se ejecuta tres veces, una por cada conjunto de parámetros.
    @pytest.mark.asyncio
    @pytest.mark.parametrize("params", [{"page": 0}, {"pageSize": 0}, {"pageSize": 101}])
    async def test_invalid_pagination_422(
        self,
        async_client: AsyncClient,
        test_club: Club,
        auth_headers: dict[str, str],
        params: dict[str, int],
    ) -> None:
        """Valores de paginación fuera de rango responden 422."""

        # Hace la petición utilizando los parámetros inválidos.
        res = await async_client.get(
            f"/clubs/{test_club.id}/players", params=params, headers=auth_headers
        )

        # FastAPI debe rechazar la request por error de validación.
        assert res.status_code == 422

        # Comprueba el código de error devuelto por la aplicación.
        assert res.json().get("error") == "VALIDATION_ERROR"
