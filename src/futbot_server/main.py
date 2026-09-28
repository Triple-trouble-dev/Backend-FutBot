from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from futbot_server.api.router import api_router
from futbot_server.core.config import settings
from futbot_server.core.exceptions import register_exception_handlers
from futbot_server.schemas.common import ErrorResponse, HealthResponse


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.project_name,
        description="API REST y WebSockets para la plataforma multijugador FutBot",
        version="0.1.0",
        responses={
            400: {"model": ErrorResponse, "description": "Bad Request"},
            401: {"model": ErrorResponse, "description": "No autorizado"},
            403: {"model": ErrorResponse, "description": "Prohibido / No es el dueño"},
            404: {"model": ErrorResponse, "description": "Recurso no encontrado"},
            409: {"model": ErrorResponse, "description": "Conflicto de estado o duplicado"},
            422: {"model": ErrorResponse, "description": "Datos de entrada inválidos"},
        },
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(api_router)

    @app.get("/health", response_model=HealthResponse, tags=["Health"])
    async def health_check() -> HealthResponse:
        return HealthResponse(status="ok")

    return app


app = create_app()
