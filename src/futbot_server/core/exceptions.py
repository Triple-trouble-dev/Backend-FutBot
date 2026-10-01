from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

DEFAULT_ERROR_CODES: dict[int, str] = {
    status.HTTP_400_BAD_REQUEST: "BAD_REQUEST",
    status.HTTP_401_UNAUTHORIZED: "UNAUTHORIZED",
    status.HTTP_403_FORBIDDEN: "FORBIDDEN",
    status.HTTP_404_NOT_FOUND: "NOT_FOUND",
    status.HTTP_409_CONFLICT: "CONFLICT",
    status.HTTP_422_UNPROCESSABLE_CONTENT: "VALIDATION_ERROR",
    status.HTTP_500_INTERNAL_SERVER_ERROR: "INTERNAL_SERVER_ERROR",
}


class AppError(Exception):
    """Excepción base de FutBot que respeta el contrato {error, message}."""

    def __init__(self, status_code: int, error: str, message: str) -> None:
        self.status_code = status_code
        self.error = error
        self.message = message
        super().__init__(message)


class BadRequestError(AppError):
    def __init__(self, message: str = "Solicitud inválida", error: str = "BAD_REQUEST") -> None:
        super().__init__(status.HTTP_400_BAD_REQUEST, error, message)


class UnauthorizedError(AppError):
    def __init__(self, message: str = "No autorizado", error: str = "UNAUTHORIZED") -> None:
        super().__init__(status.HTTP_401_UNAUTHORIZED, error, message)


class ForbiddenError(AppError):
    def __init__(
        self, message: str = "No tiene permisos para realizar esta acción", error: str = "FORBIDDEN"
    ) -> None:
        super().__init__(status.HTTP_403_FORBIDDEN, error, message)


class NotFoundError(AppError):
    def __init__(self, message: str = "Recurso no encontrado", error: str = "NOT_FOUND") -> None:
        super().__init__(status.HTTP_404_NOT_FOUND, error, message)


class ConflictError(AppError):
    def __init__(
        self, message: str = "Conflicto con el estado actual del recurso", error: str = "CONFLICT"
    ) -> None:
        super().__init__(status.HTTP_409_CONFLICT, error, message)


class ValidationError(AppError):
    def __init__(self, message: str = "Datos inválidos", error: str = "VALIDATION_ERROR") -> None:
        super().__init__(status.HTTP_422_UNPROCESSABLE_CONTENT, error, message)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.error, "message": exc.message},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        error_code = DEFAULT_ERROR_CODES.get(exc.status_code, "HTTP_ERROR")
        message = exc.detail if isinstance(exc.detail, str) else "Error en la solicitud HTTP"
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": error_code, "message": message},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        if errors:
            first_error = errors[0]
            loc = ".".join(str(part) for part in first_error.get("loc", []) if part != "body")
            msg = first_error.get("msg", "Datos inválidos")
            readable_message = f"Datos inválidos en '{loc}': {msg}" if loc else msg
        else:
            readable_message = "Datos inválidos"

        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"error": "VALIDATION_ERROR", "message": readable_message},
        )
