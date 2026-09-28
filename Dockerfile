FROM python:3.14

# Instalar uv copiando el binario oficial directamente
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Variables de entorno para optimizar Python y uv dentro del contenedor
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=1 \
    PYTHONPATH=/workspace/src \
    UV_COMPILE_BYTECODE=1

WORKDIR /workspace

# 1. Copiar archivos de definición de dependencias primero
COPY pyproject.toml README.md alembic.ini ./
COPY alembic ./alembic

# 2. Copiar el código fuente e instalar dependencias
COPY src ./src
RUN uv pip install --no-cache -e ".[dev]"

EXPOSE 8000

# Comando por defecto con hot-reload para desarrollo
CMD ["uvicorn", "futbot_server.main:app", "--app-dir", "/workspace/src", "--host", "0.0.0.0", "--port", "8000", "--reload"]
