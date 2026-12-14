# Backend de Deco

FastAPI + Postgres (RLS por tenant) + workers de Hatchet. Una sola imagen Docker para
`api`, `worker` y `migrate`.

## Estructura

```
backend/
  app/
    main.py               create_app(); `uvicorn app.main:app`
    core/config.py        Settings (solo variables de entorno)
    core/db.py            engine async, tenant_session(), platform_session(), expected_migration_head()
    core/security.py      contraseñas (argon2id) y tokens (sha256 en la base)
    core/i18n.py          t(key, locale), get_locale() (Accept-Language)
    core/errors.py        DomainError y su respuesta {"error": {code, message, params}}
    core/storage.py       MediaStorage (S3 / memoria) y firma de URLs (SigV4)
    i18n/{es,en}.json     catálogos de textos para usuarios
    modules/platform/     tenants, usuarios, roles, membresías, invitaciones (docs/modules/platform.md)
      auth.py             sesiones (cookie), login, invitaciones, rate limit de login
      deps.py             guardas: current_user, require_platform_role, tenant_context, require_tenant_roles
      csrf.py             chequeo de Origin en /api/* con cookie
      accounts.py         account tokens (activar cuenta, reset de contraseña)
      team.py             equipo del negocio (miembros, invitaciones, roles, audit)
      admin.py            administración de plataforma (negocios, usuarios, brokers, roles)
      api.py              /api/auth/*, GET /api/tenants/{slug}
      api_team.py         /api/tenants/{slug}/... (equipo, datos del negocio, audit)
      api_admin.py        /api/admin/*
    modules/catalog/      categorías, etiquetas, items, unidades, relaciones, packs, fotos (docs/modules/catalog.md)
      service.py          API pública del módulo
      tags.py             normalización y resolución de etiquetas por nombre
      schemas.py, api.py  /api/tenants/{slug}/catalog/...
      images.py           fotos (subida firmada, orden, portada); image_processing.py e image_jobs.py (worker)
      seed_demo.py        catálogo de ejemplo (CLI seed-demo-catalog)
    modules/bookings/     clientes, reservas, disponibilidad, pagos (docs/modules/bookings.md)
      service.py          API pública del módulo; availability.py (barrido), customers.py
      schemas.py, api.py  /api/tenants/{slug}/{customers,bookings,availability,calendar}
      seed_demo.py        reservas de ejemplo (CLI seed-demo-bookings)
    cli.py                `python -m app.cli` (create-platform-user, create-tenant, reset-link, seed-demo-catalog,
                          seed-demo-bookings)
    export_openapi.py     `python -m app.export_openapi`: OpenAPI sin servidor (cliente de web/)
    api/health.py         GET /health y GET /health/deep
    workers/hatchet.py    cliente de Hatchet y tarea deco-ping (perezosos)
    workers/catalog_images.py  tareas de fotos del catálogo (process, delete, cleanup)
    workers/bookings.py   cron bookings-autocomplete (confirmadas → realizadas)
    workers/main.py       worker deco-worker: `python -m app.workers.main`
    db/migration_helpers.py  helpers para migraciones (RLS, permisos)
  migrations/             Alembic (versiones en platform.alembic_version)
  tests/                  pytest contra Postgres real (testcontainers)
  Dockerfile
```

## Variables de entorno

| Variable | Quién la usa | Descripción |
|---|---|---|
| `DATABASE_URL` | api, worker | **Obligatoria.** Rol `app_rw`. Ej.: `postgresql+psycopg://app_rw:...@host:5432/app` |
| `ALEMBIC_DATABASE_URL` | migrate | Rol `app_owner`. Solo para `alembic upgrade head`. |
| `HATCHET_CLIENT_TOKEN` | api, worker | Token del tenant de Hatchet. Sin token la API arranca, pero `/health/deep` da 503 y el worker no inicia. |
| `APP_ENV` | api | `dev` (default), `prod`… En `prod` no se publican `/docs` ni `/openapi.json`. |
| `APP_VERSION` | api | Versión que reporta `/health`. En la imagen sale del build arg `APP_VERSION`. |
| `PUBLIC_BASE_URL` | api, CLI | URL pública sin barra final (links de invitación). Default `http://localhost:8000`. En los droplets la arma `infra/deco/compose.yml` a partir de `APP_DOMAIN` (`https://${APP_DOMAIN}`): no va en el `.env`. |
| `MEDIA_S3_ENDPOINT`, `MEDIA_S3_REGION`, `MEDIA_S3_BUCKET`, `MEDIA_S3_ACCESS_KEY_ID`, `MEDIA_S3_SECRET_ACCESS_KEY` | api, worker | Bucket de fotos del catálogo (Spaces). Sin ellas, subir fotos da 503 y el resto anda. En los droplets las escribe `infra/scripts/write-media-env.sh`. |
| `MEDIA_S3_PUBLIC_ENDPOINT` | api | **Solo desarrollo.** Host de las URLs firmadas que usa el navegador, si no es el mismo con el que la api llega al bucket (en `compose.dev.yml`, `http://localhost:9000`). |
| `EXTRA_ALLOWED_ORIGINS` | api | **Solo desarrollo.** Orígenes extra para el chequeo de Origin (CSRF), separados por coma (la console de Vite: `http://localhost:5173`). En los droplets no se define. |

Opcionales: `DB_POOL_SIZE` (5), `DB_MAX_OVERFLOW` (5) y `WORKER_SLOTS` (10, solo el worker).

## Reglas

- **La app usa siempre `app_rw`**: no es dueño de nada y no tiene `BYPASSRLS`, así que RLS aplica siempre.
- **Las migraciones usan `app_owner`** (`ALEMBIC_DATABASE_URL`), nunca la app.
- **Las consultas de negocio van en `tenant_session(tenant_id)`**: abre una transacción y fija
  `app.tenant_id` (local a la transacción). Fuera de ella las tablas con RLS no devuelven filas.

  ```python
  from app.core.db import tenant_session

  async with tenant_session(tenant_id) as s:
      rows = (await s.execute(text("SELECT ... FROM catalog.items"))).all()
  ```
- **Lo que no es de un tenant** (tenants, users, sessions, el selector de negocios, aceptar una
  invitación) va en `platform_session(user_id=..., invite_token_hash=...)`. Ver
  [docs/modules/platform.md](../docs/modules/platform.md).
- **Endpoints autenticados, con las guardas de `app.modules.platform.deps`** (`CurrentUser`,
  `require_platform_role`, `require_tenant_roles(GRUPO)`), y nunca con dependencias con `yield`
  que tengan la base abierta (ver "Autenticación" en docs/modules/platform.md).
- **Textos para usuarios, siempre localizados** (`es` y `en`): errores con
  `DomainError("modulo.codigo", params)` y la clave en `app/i18n/es.json` y `en.json`. Logs y CLI,
  en inglés.
- **`/health` da 503 si la base no está en la migración del código** (head de Alembic). Un deploy
  cuyo `migrate` no corrió no pasa el health check.

## Health checks

- `GET /health`: conexión como `app_rw` y migración. Respuesta:
  `{status, version, env, db: {ok, user, migration, expected_migration, ms}}`; 503 si algo falla
  (`db.error` trae solo el tipo de la excepción).
- `GET /health/deep`: lo mismo + `hatchet`, que dispara la tarea `deco-ping` y espera `pong` (15 s).
  Necesita un worker corriendo. 503 si algo falla.

## Tests

Necesitan Docker (levantan `pgvector/pgvector:0.8.7-pg16-bookworm` con testcontainers):

```bash
cd backend
uv sync
uv run pytest
```

Sin Docker: `TEST_PG_ADMIN_URL=postgresql://postgres@host:port/postgres` contra un servidor
descartable (ver `tests/conftest.py`).

El PDF de la cotización usa WeasyPrint, que necesita pango del sistema (la imagen y el CI lo
instalan). En macOS: `brew install pango` y, para que Python encuentre las librerías de Homebrew,
`export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` antes de `uv run pytest`.

## Stack local

Desde la raíz del repo; mismo camino que producción (`init.sql` → `alembic upgrade head` → api):

```bash
docker compose -f compose.dev.yml up --build -d
curl -s localhost:8000/health
docker compose -f compose.dev.yml down        # -v para borrar la base
```

- Si 5432 u 8000 están ocupados: `DECO_PG_PORT=55432 DECO_API_PORT=18000 docker compose ...`
  (también `DECO_S3_PORT`, `DECO_HATCHET_PORT` y `DECO_HATCHET_GRPC_PORT`).
- **S3 local** (fotos): `up` levanta `s3` (moto, en `localhost:9000`) y `s3-init` crea el bucket
  `deco-media-dev` con CORS. Guarda en memoria: reiniciar `s3` borra las fotos. La api y el worker
  ya tienen `MEDIA_S3_*` apuntando ahí.
- **Hatchet local + worker** (procesa las fotos; `/health/deep`):

  ```bash
  docker compose -f compose.dev.yml --profile hatchet up -d    # Hatchet Lite + su Postgres
  ./scripts/dev-hatchet-token.sh                               # token → .env (gitignoreado), sin mostrarlo
  docker compose -f compose.dev.yml --profile hatchet --profile worker up -d --build
  curl -s localhost:8000/health/deep                           # hatchet.ok: true
  ```

  Dashboard en `http://localhost:8888` (`admin@example.com` / `Admin123!!`): ahí se ven las runs de
  `catalog-image-process`, `catalog-image-delete` y el cron `catalog-images-cleanup`. Bajar todo:
  `docker compose -f compose.dev.yml --profile hatchet --profile worker down` (`-v` borra las bases).
- Sin Hatchet, `/health/deep` da 503 y las fotos quedan en `processing`: es lo esperado.
- Las contraseñas de `compose.dev.yml` son solo de desarrollo.

## Migraciones

```bash
export ALEMBIC_DATABASE_URL=postgresql+psycopg://app_owner:...@host:5432/app
uv run alembic upgrade head
uv run alembic revision -m "descripción"   # nueva migración en migrations/versions/
```

## CLI de administración

```bash
uv run python -m app.cli create-platform-user --email ... --name ... --role superadmin
uv run python -m app.cli create-tenant --slug ... --name ... --owner-email ... --owner-name ...
uv run python -m app.cli reset-link --email ...     # link de reset (24 h), último recurso
uv run python -m app.cli seed-demo-catalog --tenant demo   # catálogo de ejemplo (idempotente)
uv run python -m app.cli seed-demo-bookings --tenant demo  # clientes y reservas de ejemplo (después del catálogo)
# en un droplet, desde /srv/deco:
docker compose --env-file .env --env-file release.env run --rm api python -m app.cli ...
```

Detalle en [docs/modules/platform.md](../docs/modules/platform.md#cli) y, para los seeds, en
[docs/modules/catalog.md](../docs/modules/catalog.md#datos-de-ejemplo) y
[docs/modules/bookings.md](../docs/modules/bookings.md#datos-de-ejemplo).
