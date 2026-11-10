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
* **Mailpit para Testing:** `http://localhost:8025/`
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

Para testear el entorno viendo coverage y lineas que no se testean usar
```bash
docker compose exec api pytest --cov=src/futbot_server --cov-report=term-missing
```

---

## Estructura del Proyecto

El código fuente esta dentro de `src/futbot_server`, separando las rutas HTTP/WebSockets, los esquemas de validación (Pydantic) y el modelo de datos (SQLAlchemy):

```text
futbot-server/
├── .github/                     # Configuración de GitHub
│   └── workflows/
│       └── ci.yaml              # Pipeline de Integración Continua
├── alembic/                     # Configuración e historial de migraciones de la Base de Datos
│   ├── versions/                # Scripts autogenerados de cada cambio de esquema en PostgreSQL
│   │   ├── e2802772e27a_initial_schema.py
│   │   └── dcd6da1e2e2e_add_onboarding_status.py
│   ├── README                  # Notas de uso de Alembic
│   ├── env.py                   # Configuración asíncrona de Alembic conectada a los modelos
│   └── script.py.mako           # Plantilla para generar migraciones
├── src/
│   └── futbot_server/
│       ├── __init__.py          # Inicializa el paquete de la aplicación
│       ├── api/                 # Capa de presentación y transporte (HTTP REST y WebSockets)
│       │   ├── router.py        # Enrutador central que agrupa todos los módulos
│       │   └── routes/          # Un archivo por cada dominio del Contrato de API
│       │       ├── auth.py          # Registro, login, logout y cambio de contraseña
│       │       ├── users.py         # Datos del usuario logueado (/users)
│       │       ├── clubs.py         #  (/clubs)
│       │       ├── players.py       # Jugadores y asignación de comportamientos (/players)
│       │       ├── behaviors.py     # (/behaviors)
│       │       ├── lineup.py        # (/clubs/{id}/lineup)
│       │       ├── leagues.py       # (/leagues)
│       │       ├── friends.py       # Solicitudes de amistad y lista de amigos (/friends)
│       │       ├── friendlies.py    # Partidos amistosos (/friendlies)
│       │       ├── inbox.py         # Notificaciones (solicitudes e invitaciones)
│       │       ├── matches.py       # (/matches)
│       │       └── ranking.py       # Ranking global
│       ├── core/                # Configuración transversal e infraestructura base
│       │   ├── config.py            # Configuración desde variables de entorno
│       │   ├── database.py          # Motor y sesiones de base de datos
│       │   ├── dependecies.py       # Dependencias de autenticación, permisos y paginación
│       │   ├── exceptions.py        # Errores de aplicación y manejadores HTTP
│       │   ├── security.py          # Hash de contraseñas y tokens JWT
│       │   └── storage.py           # Carga de avatares en almacenamiento S3
│       ├── models/              # Capa de persistencia (Tablas y relaciones SQLAlchemy 2.0)
│       │   ├── __init__.py          # Exporta los modelos del paquete
│       │   ├── base.py              # DeclarativeBase, convenciones de nombres y Mixins (UUID, Timestamps)
│       │   ├── behavior.py          # Modelo de comportamientos programables
│       │   ├── enums.py             # Enumeraciones de estados (Ligas, Partidos, Solicitudes)
│       │   ├── user.py              # Modelo User
│       │   ├── club.py              # Modelos Club, Lineup, LineupPlayer
│       │   ├── competition.py       # Modelos League, LeagueMembership y Match
│       │   ├── player.py            # Modelo de jugadores y atributos
│       │   └── social.py            # Modelos Friendship, FriendRequest y FriendlyInvite
│       ├── schemas/             # Contratos de entrada/salida JSON (Modelos Pydantic)
│       │   ├── common.py            # Esquemas transversales (ErrorResponse, HealthResponse)
│       │   ├── auth.py              # Esquemas de autenticación
│       │   ├── behaviors.py         # Esquemas de comportamientos
│       │   ├── club.py              # Esquemas de clubes
│       │   ├── friendlies.py        # Esquemas de partidos amistosos
│       │   ├── friends.py           # Esquemas de amistades
│       │   ├── inbox.py             # Esquemas de notificaciones
│       │   ├── league.py            # Esquemas de ligas
│       │   ├── lineup.py            # Esquemas de alineaciones
│       │   ├── match.py             # Esquemas de partidos
│       │   ├── players.py           # Esquemas de jugadores
│       │   └── users.py             # Esquemas de usuarios
│       ├── services/            # Capa de lógica de negocio y casos de uso (un módulo por dominio)
│       │   ├── auth.py              # Servicios de autenticación
│       │   ├── users.py             # Servicios de usuarios
│       │   ├── club.py              # Servicios de clubes
│       │   ├── players.py           # Servicios de jugadores
│       │   ├── behaviors.py         # Servicios de comportamientos
│       │   ├── lineup.py            # Servicios de alineaciones
│       │   ├── league.py            # Servicios de ligas
│       │   ├── friends.py           # Servicios de amistades
│       │   ├── friendlies.py        # Servicios de partidos amistosos
│       │   ├── inbox.py             # Servicios de notificaciones
│       │   ├── match.py             # Servicios de partidos
│       │   └── sandbox/         # Motor de simulación y ejecución de comportamientos
│       │       ├── context.py       # Contexto que ven los scripts (base de las primitivas)
│       │       ├── evaluator.py     # Ejecución de los scripts de los jugadores en cada tick
│       │       ├── engine.py        # Motor de físicas de la simulación
│       │       ├── orchestrator.py  # Orquesta el partido en memoria (loop de ticks, pausas, cambios)
│       │       ├── livematch.py     # Estado del partido en vivo
│       │       └── README.md        # Formato de match_state
│       └── main.py              # Punto de entrada de la aplicación FastAPI
├── tests/                       # Pruebas unitarias y de integración (Pytest)
│   ├── __init__.py              # Inicializa el paquete de pruebas
│   ├── conftest.py              # Fixtures compartidas
│   ├── auth_test.py             # Pruebas de autenticación
│   ├── behaviors_test.py        # Pruebas de comportamientos
│   ├── clubs_tests.py           # Pruebas de clubes
│   ├── crear_club_test.py       # Pruebas de creación de clubes
│   ├── engine_test.py           # Pruebas del motor de simulación
│   ├── evaluator_test.py        # Pruebas del evaluador de scripts
│   ├── friend_requests_test.py  # Pruebas de solicitudes de amistad
│   ├── friendlies_test.py       # Pruebas de partidos amistosos
│   ├── get_behaviors_test.py    # Pruebas de consulta de comportamientos
│   ├── get_lineup_test.py       # Pruebas de consulta de alineaciones
│   ├── inbox_test.py            # Pruebas de bandeja de entrada
│   ├── leagues_test.py          # Pruebas de ligas
│   ├── list_friends_test.py     # Pruebas de listado de amistades
│   ├── list_leagues_test.py     # Pruebas de listado de ligas
│   ├── list_users_test.py       # Pruebas de listado de usuarios
│   ├── match_get_test.py        # Pruebas de consulta de partidos
│   ├── matches_ws_test.py       # Pruebas del WebSocket de partidos
│   ├── orchestrator_test.py     # Pruebas del orquestador de partidos
│   ├── players_test.py          # Pruebas de jugadores
│   ├── quit_league_test.py      # Pruebas de salida de ligas
│   ├── request_friend_test.py   # Pruebas de solicitudes de amistad
│   ├── test_lineup.py           # Pruebas de alineaciones
│   └── users_test.py            # Pruebas de usuarios
├── .dockerignore                # Archivos excluidos del contexto Docker
├── .env                         # Configuración local, ignorada por Git
├── .env.example                 # Plantilla de variables de entorno
├── .gitignore                   # Archivos excluidos de Git
├── .pre-commit-config.yaml      # Configuración de hooks de pre-commit
├── .python-version              # Versión de Python del proyecto
├── alembic.ini                  # Archivo de configuración raíz de Alembic
├── docker-compose.yml           # Orquestación local (API + PostgreSQL + Redis)
├── Dockerfile                   # Definición de la imagen del servidor Backend
├── pyproject.toml               # Dependencias del proyecto y configuración de Ruff y Mypy
├── README.md                    # Documentación principal del proyecto
└── uv.lock                      # Versiones fijadas de las dependencias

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

---

## Testing con soporte de Email (Mailpit)

Para probar el registro utilizando E-Mail se debe de utilizar un mail del estilo `ejemplo@futbot.com`.
Esto se debe a que, para desarrollo local, estamos utilizando Mailpit como servidor SMTP corriendo en el docker.
Para ver los Mail recibidos a estas direcciones solamente hace falta ingresar a: `http://localhost:8025/`
