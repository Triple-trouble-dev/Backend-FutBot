# futbot-server
Servidor Backend de **FutBot**, una plataforma web multijugador de fútbol en la que los usuarios administran un club y programan mediante código Python el comportamiento de sus jugadores en lugar de controlarlos directamente.

---
## Stack Tecnológico

* **Lenguaje:** Python 3.14
* **Framework Web & WS:** FastAPI + Uvicorn (ASGI)
* **Base de Datos & ORM:** PostgreSQL 16 + SQLAlchemy 2.0 (Async) + Alembic
* **Caché & Coordinación en Tiempo Real:** Redis
* **Gestor de Paquetes:** `uv`
* **Calidad de Código y Testing:** Ruff (Linter + Formatter), Mypy (Tipado estático estricto), Pre-commit y Pytest

---

## Inicio Rápido con Docker (Recomendado)

Para levantar todo el entorno de desarrollo (API con *hot-reload*, PostgreSQL y Redis) sin instalar motores de base de datos en tu máquina:

### 1. Configurar variables de entorno
Copiá el archivo de ejemplo `.env.example` a `.env`:
```bash
cp .env.example .env
```

### 2. Levantar los contenedores
```bash
docker compose up --build
```

Una vez iniciado, los servicios estarán disponibles en:
* **API & Healthcheck:** `http://localhost:8000/health`
* **Documentación Interactiva (Swagger UI):** `http://localhost:8000/docs`
* **Documentación ReDoc:** `http://localhost:8000/redoc`
* **PostgreSQL:** `localhost:5432`
* **Redis:** `localhost:6379`

Para detener los contenedores:
```bash
docker compose down
```
*(Agregá el flag `-v` si deseás borrar los volúmenes de datos locales de PostgreSQL y Redis).*

---

## Configuración del Entorno Local (Para Desarrolladores)

Aunque corras la base de datos y la API en Docker, configurá el entorno virtual local para tener autocompletado en tu IDE y activar los hooks de `pre-commit` antes de subir cambios.

### 1. Crear el entorno virtual e instalar dependencias
Usando `uv`:
```bash
uv venv --python 3.14
source .venv/bin/activate
uv pip install -e ".[dev]"
```

### 2. Activar los hooks de Pre-commit
Obligatorio para que el código se formatee y valide automáticamente antes de cada `git commit`:
```bash
pre-commit install
```

---

## Comandos de Calidad de Código y Testing

El pipeline de Integración Continua (GitHub Actions) verifica automáticamente estos tres pasos en cada Pull Request:

```bash
# 1. Ejecutar el linter (Ruff)
ruff check src tests

# 2. Formatear el código automáticamente
ruff format src tests

# 3. Verificar el tipado estático (Mypy)
mypy src

# 4. Ejecutar todos los chequeos de pre-commit manualmente
pre-commit run --all-files

# 5. Ejecutar la suite de tests automatizados
pytest
```

---
