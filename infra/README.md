# infra/

Infraestructura de Deco Eventos y de la plataforma compartida en DigitalOcean.
Plan completo y decisiones: `INFRA-fase1.md` (proyecto en Claude).

```
terraform/bootstrap/   bucket del state (una vez, state local)
terraform/main/        VPC, droplets, firewalls, DNS, Spaces, alertas, proyectos
cloud-init/            bootstrap común de droplets (plantilla de Terraform)
checks/                chequeos que tienen que pasar antes de seguir
```

## Regla de oro

Nada se crea ni se cambia a mano en la consola de DO. Todo pasa por `terraform plan` → `terraform apply`.

## Requisitos

- Terraform >= 1.6 (u OpenTofu).
- En DO: un token de API (lectura y escritura) y un par de keys de Spaces.
- Las claves SSH que vas a usar, cargadas en DO > Settings > Security.

```bash
export DIGITALOCEAN_TOKEN=...
export SPACES_ACCESS_KEY_ID=...
export SPACES_SECRET_ACCESS_KEY=...
# el backend S3 del state usa las mismas keys de Spaces:
export AWS_ACCESS_KEY_ID=$SPACES_ACCESS_KEY_ID
export AWS_SECRET_ACCESS_KEY=$SPACES_SECRET_ACCESS_KEY
```

## Paso 1 — Bootstrap (una vez)

```bash
cd infra/terraform/bootstrap
terraform init
terraform apply -var name_prefix=<prefijo>
```

**Chequeo:** el bucket `<prefijo>-tfstate` existe en Spaces con versionado activo.

## Paso 2 — Main

```bash
cd infra/terraform/main
cp backend.hcl.example backend.hcl          # completar bucket
cp terraform.tfvars.example terraform.tfvars # completar valores
terraform init -backend-config=backend.hcl
terraform validate
terraform plan -out tfplan
terraform apply tfplan
```

Después, una sola vez: delegar las zonas `app_domain` y `platform_domain` a
`ns1/ns2/ns3.digitalocean.com` (en Namecheap, o con registros NS en la zona padre).

**Chequeos:**
1. `terraform plan` vuelve a dar "No changes".
2. Esperar 2–3 minutos (cloud-init) y correr:
   ```bash
   ./infra/checks/bootstrap.sh $(terraform -chdir=infra/terraform/main output -raw platform_ipv4) platform
   ./infra/checks/bootstrap.sh $(terraform -chdir=infra/terraform/main output -raw deco_ipv4) deco
   ```
3. `dig +short hatchet.<platform_domain>` devuelve la IP de plataforma.

## Notas

- `lifecycle.ignore_changes` en los droplets: cambiar cloud-init, claves o imagen
  no recrea droplets en producción. Para aplicar un cambio de cloud-init a un
  droplet existente, se hace por SSH (o se recrea a propósito con `-replace`).
- Los buckets tienen `prevent_destroy`: `terraform destroy` falla a propósito
  mientras existan. Para bajar todo de verdad hay que sacar esa línea primero.
- Resize del droplet de Deco para el MVP: cambiar `deco_size` y aplicar
  (apaga el droplet unos minutos).

## Paso 5 — Plataforma (Hatchet Lite + Postgres + Uptime Kuma)

```
platform/   compose.yml, Caddyfile, .env.example
caddy/      Dockerfile de Caddy con plugin DNS de DigitalOcean
scripts/push-platform.sh   sube y levanta el stack
checks/platform.sh         contenedores, HTTPS, gRPC por la VPC
checks/hatchet-ping/       worker de prueba desde el droplet de Deco
```

1. `cp infra/platform/.env.example ~/.config/deco/platform.env` y completarlo (chmod 600).
2. `./infra/scripts/push-platform.sh`
3. `./infra/checks/platform.sh`
4. Dashboard: crear el tenant `deco-eventos` y un API token.
5. `./infra/checks/hatchet-ping/run.sh`

Monitoreo (Uptime Kuma en `status.<platform_domain>`): ver [`monitoring/README.md`](monitoring/README.md).

## Paso 6 — Postgres de Deco + roles + RLS

```
deco/compose.yml        Postgres 16 + pgvector (solo localhost del droplet)
db/init.sql             roles, extensiones, schemas por módulo, helper de tenant (idempotente)
db/tests/rls_smoke.sql  test de roles y RLS (todo en ROLLBACK)
scripts/push-deco.sh    sube y levanta el stack de Deco
scripts/db-init.sh      aplica init.sql (también rota contraseñas)
checks/deco-db.sh       exposición, login de roles y test de RLS
```

1. `cp infra/deco/.env.example ~/.config/deco/deco.env`, completar (chmod 600).
2. `./infra/scripts/push-deco.sh prod`
3. `./infra/scripts/db-init.sh prod`
4. `./infra/checks/deco-db.sh prod`

(Desde el paso 8 todos los scripts de Deco reciben el ambiente: ver "Ambientes y deploy".)

Entrar a la base desde tu máquina: `ssh -N -L 5433:127.0.0.1:5432 deploy@<deco_ipv4>` y conectar a `localhost:5433`.

## Base de datos: qué va dónde

| Dónde | Qué | Quién lo corre |
|---|---|---|
| `infra/db/init.sql` | Roles, contraseñas, dueño de la base, extensiones (necesitan superusuario) | `scripts/db-init.sh`, una vez por ambiente (y para rotar contraseñas) |
| `backend/migrations/` (Alembic) | **Todo lo demás**: schemas, permisos, funciones, tablas, índices, RLS | el contenedor `migrate` dentro de `scripts/deploy.sh` |

Ambiente nuevo: `push-deco.sh <env>` → `db-init.sh <env>` → `deploy.sh <env> <sha>` → `checks/deco-db.sh <env>`.
`scripts/db-migrate.sh <env> [comando]` queda para inspeccionar por túnel SSH (`current`, `history`).

Migración nueva:
```bash
cd backend
uv run alembic revision -m "catalog: items"      # editar el archivo generado
TEST_PG_ADMIN_URL=... uv run pytest              # o sin la variable, con Docker (testcontainers)
```
Tablas de negocio: `tenant_id_column()` + `enable_tenant_rls()` de `app/db/migration_helpers.py`.
Migraciones siempre compatibles hacia atrás (expand → contract).

## Paso 7 — Backups y prueba de restore

```
terraform/main/backups.tf        keys de Spaces por droplet, solo para el bucket de backups
backup/pg-backup.sh              pg_dump -Fc → verifica → sube con sha256 (timer diario 06:00 UTC)
backup/pg-restore-test.sh        restaura el último en un Postgres temporal y valida (días 1 y 15)
backup/{deco,platform}.conf      qué base y a qué prefijo
backup/systemd/                  units pg-backup@ y pg-restore-test@
scripts/install-backups.sh       instala en el droplet y corre el primer backup
checks/backups.sh                timers, edad del último backup, presencia en Spaces, último restore
```

En Spaces: `autoflex-infra-backups/<stack>/<db>/<db>-<fecha>.dump` (+ `.sha256`), 14 días.

Restaurar de verdad (desastre), en el droplet:
```bash
. /srv/backup/lib.sh deco && s3 cp s3://$BACKUP_S3_BUCKET/deco/app/<archivo>.dump /data/restore.dump
docker compose -f /srv/deco/compose.yml exec -T postgres pg_restore -U postgres -d app --clean --if-exists < /var/lib/pg-backup/deco/restore.dump
```

## Paso 8 — Ambientes y deploy

```
deco/compose.yml           postgres + proxy (Caddy) + api + worker + web (console) + migrate (profile)
deco/Caddyfile             dominio del ambiente + wildcard de tenants, por DNS-01 (ver "Ruteo")
scripts/lib/env.sh         selección de ambiente (prod | test): HOST, ENV_FILE, APP_DOMAIN
scripts/build-images.sh    imágenes linux/amd64 → ghcr.io/nybblex/deco-backend:<sha> y deco-web:<sha>
scripts/deploy.sh          deploy de un sha (las dos imágenes) a un ambiente
checks/deco-app.sh         contenedores, HTTPS, wildcard, health checks, versión, console
```

### Ambientes

| Ambiente | Droplet (`terraform output`) | `.env` local | Dominio | Backups |
|---|---|---|---|---|
| `prod` | `deco_ipv4` | `~/.config/deco/deco.env` | `deco.autoflex.app` + `*.deco.autoflex.app` | sí (`pg-backup@deco`) |
| `test` | `deco_test_ipv4` | `~/.config/deco/deco-test.env` | `test.deco.autoflex.app` + `*.test.deco.autoflex.app` | no |

Todos los scripts de Deco (`push-deco`, `db-init`, `db-migrate`, `deploy`, `checks/deco-db`,
`checks/deco-app`) reciben el ambiente como **primer argumento obligatorio, sin default**:
no hay forma de tocar prod sin escribir `prod`. Si no hay credenciales de Terraform en el entorno,
`lib/env.sh` las toma de `~/.config/deco/infra.env` solo para leer la IP.

En el droplet (`/srv/deco`):
- `.env`: secretos del ambiente (lo sube `push-deco.sh`).
- `release.env`: `BACKEND_IMAGE=ghcr.io/nybblex/deco-backend:<sha>` y
  `WEB_IMAGE=ghcr.io/nybblex/deco-web:<sha>` (mismo sha), la versión corriendo (lo escribe `deploy.sh`).
- `release.prev.env`: la versión anterior.
- Comandos a mano: `docker compose --env-file .env --env-file release.env ...`. Sin `release.env`,
  compose usa las imágenes placeholder `:sin-release` (no existen): postgres y los backups funcionan,
  api, worker y web no levantan. `deploy.sh` y `deco-app.sh` cortan si `release.env` no tiene
  imágenes reales.

### Ruteo (Caddyfile)

| Host | Ruta | Va a |
|---|---|---|
| dominio base (`deco.autoflex.app`, `test.deco.autoflex.app`) | `/` | redirige a `/console/` (por ahora no hay sitio público) |
| | `/console*` | `web:8080` (la console; fallback SPA a `index.html`) |
| | `/health/deep*` | 404 (ver más abajo) |
| | el resto (`/api/*`, `/health`, `/docs` en test) | `api:8000` |
| subdominios de tenant (`*.deco.autoflex.app`) | `/console*` | 404: la console vive solo en el dominio base |
| | `/health/deep*` | 404 |
| | el resto | `api:8000` |

La cookie de sesión es host-only del dominio base (`__Host-deco_session`): por eso la console no
se sirve en los subdominios. `/health/deep` se bloquea con un `handle` (no con un `respond` suelto),
porque en Caddy `handle` se evalúa antes que `respond`.

### Prerrequisitos

- `.env` de cada ambiente con: `POSTGRES_SUPERUSER_PASSWORD`, `APP_OWNER_PASSWORD`, `APP_RW_PASSWORD`,
  `APP_RO_PASSWORD`, `APP_ENV` (`prod`/`test`), `APP_DOMAIN`, `ACME_EMAIL`, `DO_DNS_TOKEN`,
  `HATCHET_CLIENT_TOKEN`, `GHCR_USER`, `GHCR_PULL_TOKEN`, `MEDIA_S3_*` (paso 9) (+ `BACKUP_*` solo
  en prod).
- `DO_DNS_TOKEN`: token de DO con escritura en DNS (Caddy pide los certificados por DNS-01).
- `GHCR_PULL_TOKEN`: PAT con `read:packages` (los droplets solo bajan). El deploy hace
  `docker login ghcr.io` en el droplet con el token por stdin.
- En tu máquina: `docker login ghcr.io` con un PAT con `write:packages` (para `build-images.sh`)
  y Docker con buildx (la Mac es ARM, los droplets amd64: el build es cruzado).

### Primera vez de un ambiente

```bash
./infra/scripts/push-deco.sh test       # archivos + .env + postgres
./infra/scripts/db-init.sh test         # roles, contraseñas, extensiones
./infra/scripts/build-images.sh         # imprime el <sha>
./infra/scripts/deploy.sh test <sha>    # migra, levanta proxy/api/worker/web, verifica
./infra/checks/deco-db.sh test
./infra/checks/deco-app.sh test
```

El primer `deploy.sh` construye la imagen de Caddy en el droplet y pide el certificado wildcard:
si `/health` tarda más de 90 s, esperar 2 minutos y correr `checks/deco-app.sh` antes de tocar nada.

### Flujo normal

```bash
./infra/scripts/build-images.sh           # árbol limpio; tag = sha corto de HEAD (backend y web)
./infra/scripts/deploy.sh test <sha>
./infra/checks/deco-app.sh test
./infra/scripts/deploy.sh prod <sha>      # la MISMA imagen que se probó en test
./infra/checks/deco-app.sh prod
```

`deploy.sh` corta en el primer error. Antes de migrar compara `alembic current` (base) con
`alembic heads` (imagen nueva); si difieren y es prod, corre `pg-backup@deco` y, si el backup falla,
no migra. Si la migración falla, la versión anterior sigue corriendo (todavía no se cambió `release.env`).
Al final verifica `/health` (versión nueva), el healthcheck de Docker del api, `/health/deep` desde
adentro y `https://<dominio>/console/` → 200 con el HTML de la console.

### Rollback

Si el deploy falla después de cambiar la versión, `deploy.sh` muestra los logs y el comando exacto:

```bash
./infra/scripts/deploy.sh prod <sha anterior>     # está en /srv/deco/release.prev.env
```

No hay rollback automático. Volver atrás de imagen no revierte migraciones: por eso las migraciones
son siempre compatibles hacia atrás (expand → contract) y la imagen anterior funciona con la base nueva.

### Troubleshooting

- **Si un certificado no aparece (SERVFAIL o 404 de la CA), restart proxy y esperar 2 minutos.**
  Caddy puede quedar esperando su backoff (o pasarse a ZeroSSL, que es lento con DNS-01); el
  restart lo hace reintentar enseguida con Let's Encrypt. En el droplet del ambiente:
  ```bash
  cd /srv/deco && docker compose --env-file .env --env-file release.env restart proxy
  ```
  Después, `./infra/checks/deco-app.sh <env>`. Síntoma típico: `curl: (35) ... tlsv1 alert internal error`
  en un nombre mientras el resto (por ejemplo el wildcard) responde bien.

### Por qué `/health/deep` no es público

`/health/deep` dispara una tarea `deco-ping` en Hatchet en cada llamada. Expuesto, cualquiera podría
llenar la cola y consumir slots del worker. Caddy responde 404 a `/health/deep` desde afuera; lo llaman
`deploy.sh` y `checks/deco-app.sh` desde adentro del contenedor api (`localhost:8000`). `/health`
(base y migración) sí es público: lo usan el chequeo de deploy y el monitoreo.

## Paso 9 — Fotos del catálogo (Spaces)

```
terraform/main/media.tf          bucket de test, CORS de los dos buckets, una key por ambiente
scripts/write-media-env.sh       outputs de Terraform → MEDIA_S3_* en el .env local (sin mostrarlas)
checks/media.sh                  bucket, CORS, preflight, la key escribe en su bucket y NO en el otro
```

| Ambiente | Bucket | Key de Spaces | CORS (PUT, GET, HEAD; `Content-Type`; expone `ETag`; 3600 s) |
|---|---|---|---|
| `prod` | `autoflex-deco-media` | `media-deco` | `https://deco.autoflex.app`, `https://*.deco.autoflex.app` |
| `test` | `autoflex-deco-media-test` | `media-deco-test` | `https://test.deco.autoflex.app`, `https://*.test.deco.autoflex.app`, `http://localhost:5173` |

Buckets privados (la API firma las URLs) y sin versionado. Cada key tiene grant `readwrite` solo
sobre su bucket. Las grants de Spaces son por bucket, no por prefijo: por eso hay dos buckets.

La app los lee de `MEDIA_S3_ENDPOINT`, `MEDIA_S3_REGION`, `MEDIA_S3_BUCKET`,
`MEDIA_S3_ACCESS_KEY_ID` y `MEDIA_S3_SECRET_ACCESS_KEY` (api y worker; `deco/compose.yml`). Sin
ellas, la api responde 503 al subir fotos y todo lo demás funciona.

Orden (una vez; los pasos con secretos no imprimen nada):

```bash
source ~/.config/deco/infra.env
cd infra/terraform/main && terraform plan -out tfplan   # 5 a crear: bucket test, 2 CORS, 2 keys
terraform apply tfplan && cd -
./infra/scripts/write-media-env.sh test        # MEDIA_S3_* → ~/.config/deco/deco-test.env
./infra/scripts/push-deco.sh test              # sube el .env
./infra/scripts/deploy.sh test <sha actual>    # api y worker leen MEDIA_S3_* al arrancar
./infra/checks/media.sh test
./infra/checks/deco-app.sh test
# prod, igual, cuando el código llegue a main:
./infra/scripts/write-media-env.sh prod && ./infra/scripts/push-deco.sh prod
./infra/scripts/deploy.sh prod <sha actual> && ./infra/checks/media.sh prod
```

`<sha actual>` está en `/srv/deco/release.env`. Si el deploy de la rama ya corrió con el `.env`
nuevo en el droplet, alcanza con `push-deco.sh` + `deploy.sh`. La console no define una CSP
(ni Caddy ni la imagen `deco-web`): no hay que agregar el origen del bucket a `img-src` ni a
`connect-src`. Si algún día se agrega, va `https://nyc3.digitaloceanspaces.com` en las dos.

Las fotos de un negocio viven bajo `t/{tenant_id}/` en el bucket de su ambiente. El cron
`catalog-images-cleanup` del worker borra a diario las subidas abandonadas y los objetos sin fila
(ver `docs/modules/catalog.md`, "Fotos").

## Versiones de imágenes

Todas fijadas a una versión exacta: ningún `push-*.sh`, `deploy.sh` ni build mete una
actualización sin querer (`docker compose pull`/`up` baja exactamente lo que dice el repo).

| Imagen | Dónde |
|---|---|
| `postgres:16.16-alpine` | `platform/compose.yml` (Postgres de Hatchet) |
| `pgvector/pgvector:0.8.7-pg16-bookworm` | `deco/compose.yml` (prod y test), `compose.dev.yml`, `backup/pg-restore-test.sh`, tests (`backend/tests/conftest.py`) |
| `ghcr.io/hatchet-dev/hatchet/hatchet-lite` | `HATCHET_VERSION` en `platform.env` |
| `louislam/uptime-kuma:2.5.11` | `UPTIME_KUMA_VERSION` en `platform.env` (default en `platform/compose.yml`) |
| `caddy:2.11.9` + plugin `caddy-dns/digitalocean` (pseudo-versión de Go) | `caddy/Dockerfile` |
| `amazon/aws-cli:2.22.35` | `backup/lib.sh`, `checks/media.sh`, `compose.dev.yml` (`s3-init`) |
| `motoserver/moto:5.2.7` | `compose.dev.yml` (S3 local) y tests (`tests/catalog/test_catalog_images_s3.py`). MinIO archivó el repo y dejó de publicar la imagen. |
| `ghcr.io/hatchet-dev/hatchet/hatchet-lite:v0.105.16` + `postgres:16.16-alpine` | `compose.dev.yml` (profile `hatchet`); la misma versión que `HATCHET_VERSION` en `platform.env` |
| `python:3.12.16-slim-trixie`, `ghcr.io/astral-sh/uv:0.11.33` | `backend/Dockerfile`, `checks/hatchet-ping/run.sh` |
| `node:24.22.3-alpine` (build) + `caddy:2.11.9-alpine` (servidor estático) | `web/Dockerfile`; Node también en `ci.yml` y `e2e.yml` |

Las dependencias de la console (pnpm en `packageManager`, paquetes en versión exacta) están en
`web/package.json` + `web/pnpm-lock.yaml`.

**Actualizar:** cambiar el tag en un PR contra `test` → deploy a test y checks → PR `test` → `main`
(prod). Si una imagen aparece en varios lugares (pgvector), cambiarla en todos en el mismo PR:
prod, test, dev, restore y tests usan la misma.

- **Postgres (pgvector o el de plataforma): siempre con backup previo.** Antes de subir el tag,
  `ssh deploy@<ip> 'sudo systemctl start pg-backup@<deco|platform>.service'` y
  `./infra/checks/backups.sh`. Cambiar el tag recrea el contenedor (unos segundos sin base: el
  api da 503 / Hatchet reintenta). Solo versiones menores (16.x); un cambio de mayor (16 → 17) es
  dump + restore, no un cambio de tag.
- **Cualquier cambio del string de la imagen recrea el contenedor**, aunque el digest sea el mismo
  (compose compara la configuración, no el digest).
- **Caddy**: la imagen se construye en el droplet. Después de cambiar `caddy/Dockerfile`, en Deco
  `docker image rm deco-caddy:local` antes de `deploy.sh` (no reconstruye si existe); en plataforma
  `push-platform.sh` la reconstruye.
- `backup/` se copia al droplet con `install-backups.sh`: correrlo de nuevo si cambia la imagen de
  `pg-restore-test.sh` o de aws-cli.

## CI/CD (GitHub Actions)

```
.github/workflows/ci.yml       backend-tests (pytest contra Postgres real) + web (lint, tipos,
                               vitest, build y cliente OpenAPI al día)
.github/workflows/deploy.yml   ci → build de las dos imágenes → deploy + check al ambiente de la rama
.github/workflows/e2e.yml      e2e de la console (Playwright contra compose.dev.yml), en PRs y a mano
scripts/install-ci-key.sh      autoriza la clave pública del CI en el droplet de un ambiente
```

### Ramas

```
feature/x ──PR──▶ test ──PR──▶ main
                   │             │
               deploy a test  deploy a prod
```

1. Trabajo en una rama (`feature/...`, `fix/...`). Cada push corre `ci`.
2. PR a `test`: corre `ci`. Al mergear, `deploy` construye la imagen y la deploya en **test**.
3. PR de `test` a `main`: corre `ci`. Al mergear, `deploy` deploya en **prod**.
   El tag de la imagen es el sha del commit: con *merge commit*, `main` tiene un sha nuevo y se
   construye otra imagen desde el mismo código. Si `main` queda en el mismo sha que `test`
   (fast-forward), `build-images.sh` ve que las imágenes ya existen y prod recibe exactamente las
   imágenes probadas en test.

### Qué corre en cada evento

| Evento | Workflow | Jobs |
|---|---|---|
| push a cualquier rama salvo `test`/`main` | `ci` | `backend-tests`, `web` |
| PR a `test` o `main` | `ci`, `e2e` | `backend-tests`, `web`; `e2e` (no frena el deploy) |
| push a `test` | `deploy` | `tests` → `build` → `deploy` (environment `test`) |
| push a `main` | `deploy` | `tests` → `build` → `deploy` (environment `prod`) |

`deploy` tiene `concurrency: deploy-<rama>` sin cancelar: dos pushes seguidos a la misma rama se
deployan en orden, nunca en paralelo. El job `deploy` corre `SKIP_ENV_SYNC=1 deploy.sh <env> <sha>`
y después `checks/deco-app.sh <env>`; el resumen del run muestra ambiente, imagen y resultado del check.
Si el deploy falla no hay rollback automático: se hace desde la Mac (ver "Rollback").

### Environments y secrets (Settings → Environments)

Dos environments: `test` y `prod` (a `prod` conviene ponerle *required reviewers*).
En cada uno:

| Secret | Valor |
|---|---|
| `DECO_HOST` | IP del droplet (`terraform output -raw deco_test_ipv4` / `deco_ipv4`) |
| `DEPLOY_SSH_KEY` | clave **privada** `~/.ssh/deco_ci` (completa, con las líneas BEGIN/END) |
| `SSH_KNOWN_HOSTS` | salida de `ssh-keyscan -t ed25519 <ip_test> <ip_prod>` |

El build usa `GITHUB_TOKEN` (permiso `packages: write`). Como el paquete `deco-backend` se creó
desde la Mac, hay que darle acceso al repo una vez: GHCR → paquete `deco-backend` → *Package settings*
→ *Manage Actions access* → agregar `nybblex/deco-app` con rol **Write**. El `LABEL
org.opencontainers.image.source` del Dockerfile vincula el paquete con el repo.

`deco-web` (la console): si el paquete lo crea el workflow `deploy` (primer merge a `test`), queda
vinculado al repo con acceso de escritura y no hay que hacer nada. Si se sube antes desde la Mac
(`build-images.sh`), hay que darle el mismo acceso (*Manage Actions access* → `nybblex/deco-app`,
**Write**) antes del primer deploy por CI. En los dos casos, los droplets lo bajan con el mismo
`GHCR_PULL_TOKEN` que `deco-backend`.

En CI no hay Terraform ni `.env`: el HOST sale de `DECO_HOST` y el `.env` es el que ya está en el
droplet (si falta, `push-deco.sh` corta con un mensaje).

### Actualizar un `.env`

Siempre desde la Mac (los `.env` no están en GitHub):

```bash
# editar ~/.config/deco/deco-test.env o deco.env
./infra/scripts/push-deco.sh test     # sube compose, Caddyfile, init.sql, caddy y el .env
./infra/scripts/deploy.sh test <sha actual>   # recrea api/worker/proxy con las variables nuevas
./infra/checks/deco-app.sh test
```

`<sha actual>` está en `/srv/deco/release.env` del droplet (y en `checks/deco-app.sh`).
Si cambian contraseñas de la base, además `db-init.sh <env>` (ver "Base de datos").

### Actualizar solo un `.env`

Para variables que los scripts del droplet leen en cada corrida y que ningún contenedor usa:
`BACKUP_*`, `RESTORE_*` (backups y restore) y `DEEP_PUSH_URL` (deep check). No hace falta
reiniciar nada:

```bash
# editar ~/.config/deco/deco.env, deco-test.env o platform.env
./infra/scripts/push-env.sh prod        # o test | platform: scp del .env + chmod 600, sin compose
```

`push-env.sh` no corre `docker compose`: no recrea ningún contenedor (por ejemplo, no aplica un
cambio de tag de imagen pendiente; eso queda para el próximo `push-deco`/deploy o `push-platform`).
Si la variable la usa un contenedor (`DATABASE_URL`, `HATCHET_CLIENT_TOKEN`, `GHCR_*`, …), ir por
"Actualizar un `.env`" de arriba.

### Rotar la clave del CI

```bash
ssh-keygen -t ed25519 -C deco-ci -f ~/.ssh/deco_ci_new -N ''
CI_PUBKEY=~/.ssh/deco_ci_new.pub ./infra/scripts/install-ci-key.sh test
CI_PUBKEY=~/.ssh/deco_ci_new.pub ./infra/scripts/install-ci-key.sh prod
# GitHub: actualizar DEPLOY_SSH_KEY en los environments test y prod con ~/.ssh/deco_ci_new
# Probar un deploy (re-run del último workflow de deploy en test)
# Sacar la clave vieja de los dos droplets:
ssh deploy@<ip> "sed -i '\|<datos de la clave vieja>|d' ~/.ssh/authorized_keys"
mv ~/.ssh/deco_ci_new ~/.ssh/deco_ci && mv ~/.ssh/deco_ci_new.pub ~/.ssh/deco_ci.pub
```

Si un droplet se recrea, cambia su clave de host: regenerar `SSH_KNOWN_HOSTS` con `ssh-keyscan`
y actualizarlo en los dos environments (y `DECO_HOST` si cambió la IP).
