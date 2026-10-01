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

### 3. Inicializar las tablas de la Base de Datos (Alembic)
La primera vez que levantes el proyecto (o cada vez que bajes cambios de `main`/`dev` que incluyan nuevas migraciones), ejecutá:
```bash
docker compose exec api alembic upgrade head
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

En caso de querer testear en el entorno local lo vas a tener que hacer a traves de Docker:
```bash
docker compose exec api pytest
```

---

## Estructura del Proyecto

El código fuente esta dentro de `src/futbot_server`, separando las rutas HTTP/WebSockets, los esquemas de validación (Pydantic) y el modelo de datos (SQLAlchemy):

```text
futbot-server/
├── .github/workflows/       # Pipelines de Integración Continua (GitHub Actions)
├── alembic/                 # Configuración e historial de migraciones de la Base de Datos
│   ├── versions/            # Scripts autogenerados de cada cambio de esquema en PostgreSQL
│   └── env.py               # Configuración asíncrona de Alembic conectada a los modelos
├── src/
│   └── futbot_server/
│       ├── api/             # Capa de presentación y transporte (HTTP REST y WebSockets)
│       │   ├── router.py    # Enrutador central que agrupa todos los módulos
│       │   └── routes/      # Un archivo por cada dominio del Contrato de API (auth, clubs, etc.)
│       ├── core/            # Configuración transversal e infraestructura base
│       │   ├── config.py        # Variables de entorno tipadas (Pydantic Settings)
│       │   ├── database.py      # Motor asíncrono SQLAlchemy y dependencia DbSessionDep
│       │   ├── dependencies.py  # Dependencias reutilizables (paginación, búsqueda, auth)
│       │   ├── exceptions.py    # Excepciones de negocio y handler global de errores JSON
|       |   ├── dependencies.py  # Obtiene el usuario validando tokens
|       |   └── security.py      # Utils para manejo de tokens
│       ├── models/          # Capa de persistencia (Tablas y relaciones SQLAlchemy 2.0)
│       │   ├── base.py          # DeclarativeBase, convenciones de nombres y Mixins (UUID, Timestamps)
│       │   ├── enums.py         # Enumeraciones de estados (Ligas, Partidos, Solicitudes)
│       │   ├── user.py          # Modelo User
│       │   ├── club.py          # Modelos Club, Player (con restricciones de las PACSS) y Behavior
│       │   ├── competition.py   # Modelos League, LeagueMembership y Match
│       │   └── social.py        # Modelos Friendship, FriendRequest y FriendlyInvite
│       ├── schemas/         # Contratos de entrada/salida JSON (Modelos Pydantic)
│       │   └── common.py        # Esquemas transversales (ErrorResponse, HealthResponse)
│       ├── services/        # Capa de lógica de negocio, casos de uso y motor de simulación
│       └── main.py          # Punto de entrada de la aplicación FastAPI
├── tests/                   # Suite de pruebas unitarias y de integración (Pytest)
├── .env.example             # Plantilla de variables de entorno
├── alembic.ini              # Archivo de configuración raíz de Alembic
├── docker-compose.yml       # Orquestación local (API + PostgreSQL + Redis)
├── Dockerfile               # Definición de la imagen del servidor Backend
└── pyproject.toml           # Dependencias del proyecto y configuración de Ruff y Mypy
```
---

## Gestión de Base de Datos y Migraciones (Alembic)

Con los contenedores corriendo (`docker compose up -d`), todas las operaciones de base de datos se ejecutan dentro del contenedor `api`:

```bash
# Aplicar todas las migraciones pendientes a tu base de datos local
docker compose exec api alembic upgrade head

# Revertir la última migración aplicada
docker compose exec api alembic downgrade -1

# Generar una nueva migración tras modificar o agregar un modelo en src/futbot_server/models/
docker compose exec api alembic revision --autogenerate -m "descripcion_del_cambio"
```
