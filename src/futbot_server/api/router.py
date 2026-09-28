from fastapi import APIRouter

from futbot_server.api.routes import (
    auth,
    behaviors,
    clubs,
    friendlies,
    friends,
    inbox,
    leagues,
    lineup,
    matches,
    players,
    ranking,
    users,
)

api_router = APIRouter()

api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(clubs.router)
api_router.include_router(players.router)
api_router.include_router(behaviors.router)
api_router.include_router(lineup.router)
api_router.include_router(leagues.router)
api_router.include_router(friends.router)
api_router.include_router(friendlies.router)
api_router.include_router(matches.router)
api_router.include_router(ranking.router)
api_router.include_router(inbox.router)
