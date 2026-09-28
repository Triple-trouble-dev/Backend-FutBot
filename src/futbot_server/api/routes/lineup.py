from fastapi import APIRouter

router = APIRouter(prefix="/clubs/{id}/lineup", tags=["Lineup"])
