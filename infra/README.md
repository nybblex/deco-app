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
2. `./infra/scripts/push-deco.sh`
3. `./infra/scripts/db-init.sh`
4. `./infra/checks/deco-db.sh`

Entrar a la base desde tu máquina: `ssh -N -L 5433:127.0.0.1:5432 deploy@<deco_ipv4>` y conectar a `localhost:5433`.

## Base de datos: qué va dónde

| Dónde | Qué | Quién lo corre |
|---|---|---|
| `infra/db/init.sql` | Roles, contraseñas, dueño de la base, extensiones (necesitan superusuario) | `scripts/db-init.sh`, una vez por ambiente (y para rotar contraseñas) |
| `backend/migrations/` (Alembic) | **Todo lo demás**: schemas, permisos, funciones, tablas, índices, RLS | `scripts/db-migrate.sh` (por ahora); en el paso 8, el contenedor `migrate` del deploy |

Ambiente nuevo: `db-init.sh` → `db-migrate.sh` → `checks/deco-db.sh`.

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
backup/pg-restore-test.sh        restaura el último en un Postgres temporal y valida (timer mensual)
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
