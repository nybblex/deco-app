# Una sola imagen para api, worker y migrate (cambia solo el comando):
#   api      uvicorn app.main:app ...            (CMD por defecto)
#   worker   python -m app.workers.main
#   migrate  alembic upgrade head                (con ALEMBIC_DATABASE_URL de app_owner)
FROM python:3.12.16-slim-trixie

# Vincula el paquete de GHCR con el repo (permisos y página del paquete).
LABEL org.opencontainers.image.source=https://github.com/nybblex/deco-app

COPY --from=ghcr.io/astral-sh/uv:0.11.33 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# WeasyPrint (PDF de la cotización): pango y harfbuzz del sistema. Las fuentes de la cotización
# van en el repo (app/modules/bookings/public/fonts); DejaVu queda como respaldo de glifos.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
       fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# Dependencias primero: esta capa se reusa mientras no cambie el lock.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY migrations/ ./migrations/
COPY app/ ./app/

ARG APP_VERSION=dev
ENV APP_VERSION=${APP_VERSION}

RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
