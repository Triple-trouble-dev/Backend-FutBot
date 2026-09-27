from fastapi import FastAPI

app = FastAPI(
    title="FutBot API",
    description="API REST y WebSockets para la plataforma multijugador FutBot",
    version="0.1.0",
)


@app.get("/health", tags=["Health"])
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
