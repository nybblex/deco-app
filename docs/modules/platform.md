# Módulo `platform`

Tenants (negocios), usuarios, roles, membresías, sesiones, invitaciones y auditoría. Es la base
de la autorización de todo lo demás.

- **Entrega 1** (esta): modelo de datos, roles, RLS, base de i18n, servicios y CLI. Sin endpoints
  nuevos.
- **Entrega 2**: auth (login, sesiones, invitaciones), guardas por rol y console.

Código: `backend/app/modules/platform/` (`models.py`, `service.py`), `backend/app/core/`
(`db.py`, `security.py`, `i18n.py`, `errors.py`), `backend/app/cli.py` y la migración
`backend/migrations/versions/0002_platform.py`.

## Niveles de acceso

### Plataforma: `users.platform_role`

| Rol | Alcance |
|---|---|
| `superadmin` | Todos los tenants sin membresía; dentro de cada uno, permisos de owner. Lo técnico y las acciones peligrosas son solo suyas. |
| `admin` | Todos los tenants sin membresía; dentro de cada uno, permisos de owner. Sin acceso a lo técnico ni a acciones peligrosas. |

`NULL` = usuario de negocio (sin rol de plataforma).

### Negocio: `memberships.role`

| Rol | Alcance |
|---|---|
| `broker` | Permisos de owner en cada tenant asignado. Tiene una membresía por tenant. |
| `owner` | Dueño del negocio. |
| `manager` | Gestión del negocio (se define con las guardas, en la entrega 2). |
| `seller` | Ventas. |
| `logistics` | Logística. |

- Un usuario puede tener membresías en varios tenants (una por tenant: `UNIQUE (tenant_id, user_id)`).
- Solo cuentan las membresías `active`. Las `invited` (todavía no aceptó) y las `disabled` no dan
  acceso.
- Un usuario `disabled` no accede a nada, tenga el rol que tenga.

### Rol efectivo en un tenant

`service.can_access_tenant(user, tenant_id)` devuelve el rol con el que el usuario entra, o `None`:

1. Usuario inexistente o `disabled` → `None`.
2. Tenant inexistente o borrado (`deleted_at`) → `None`, también para plataforma.
3. Con `platform_role` → el `platform_role` (`superadmin` / `admin`), aunque el tenant esté
   `suspended`, para poder arreglarlo.
4. Tenant `suspended` → `None` para roles de negocio.
5. Si no → el rol de la membresía `active`, o `None`.

Las guardas de la entrega 2 traducen ese rol a permisos: `superadmin`, `admin` y `broker` valen
como `owner` dentro del tenant, y lo técnico y lo peligroso queda solo para `superadmin`.

## Modelo de datos (schema `platform`)

### Globales, sin RLS

**`tenants`**

| Columna | Tipo | Notas |
|---|---|---|
| id | uuid | `gen_random_uuid()` |
| slug | citext UNIQUE | CHECK de formato `^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$` (sobre `slug::text`, para que no acepte mayúsculas) y CHECK de no reservado |
| name | text | |
| status | text | `active` \| `suspended` |
| timezone | text | default `America/El_Salvador`; se valida en el servicio con `zoneinfo` |
| default_locale | text | default `es`; CHECK `es` \| `en` |
| currency | char(3) | default `USD`; CHECK `^[A-Z]{3}$` |
| created_at, updated_at, deleted_at | timestamptz | `deleted_at` = baja lógica |

Slugs reservados (no pueden ser tenants porque chocan con subdominios o rutas): `test`, `www`, `api`,
`admin`, `app`, `console`, `panel`, `login`, `auth`, `status`, `hatchet`, `mail`, `static`,
`assets`, `docs`.

**`users`**

| Columna | Tipo | Notas |
|---|---|---|
| id | uuid | |
| email | citext UNIQUE | se guarda en minúsculas |
| name | text | |
| password_hash | text NULL | argon2id. NULL hasta aceptar la invitación, o si el usuario solo entra con Google |
| platform_role | text NULL | CHECK `admin` \| `superadmin` |
| locale | text | default `es`; CHECK `es` \| `en` |
| status | text | `active` \| `disabled` |
| last_login_at, created_at, updated_at | timestamptz | |

**`sessions`**: id, `token_hash bytea UNIQUE`, user_id (FK, `ON DELETE CASCADE`), created_at,
last_seen_at, expires_at, revoked_at, `ip inet`, user_agent. Índice por `user_id`. La cookie lleva
el token plano y la base, solo su sha256.

### Por tenant, con RLS forzado

**`memberships`**: id, `tenant_id` (`tenant_id_column()`, FK a tenants), user_id (FK), role
(CHECK de los 5 roles), status (`active` | `invited` | `disabled`), invited_by (FK users, NULL),
created_at, updated_at. `UNIQUE (tenant_id, user_id)` e índice por `user_id`.

**`invitations`**: id, tenant_id (FK), `email citext`, role (mismo CHECK), `token_hash bytea UNIQUE`,
invited_by (FK users; NULL si la creó el sistema, por ejemplo la CLI), expires_at, accepted_at,
revoked_at, created_at. Índice `(tenant_id, email)`. Vence a los 7 días (`service.INVITE_TTL`).

**`audit_log`**: `id bigserial`, tenant_id (FK), actor_user_id (NULL = sistema), actor_platform_role
(NULL, o el rol de plataforma con el que se hizo la acción: "via platform role"), action
(`tenant.created`, ...), entity, entity_id (text), `data jsonb`, created_at. Índice
`(tenant_id, created_at)`.

### Contexto de RLS

Por transacción, con `set_config(..., true)` (se pierde al cerrar la transacción; nunca queda
pegado a una conexión del pool):

| Variable | Función | Lo fija |
|---|---|---|
| `app.tenant_id` | `platform.current_tenant_id()` (uuid) | `tenant_session(tenant_id, user_id=None)` |
| `app.user_id` | `platform.current_app_user_id()` (uuid) | `tenant_session(..., user_id)` y `platform_session(user_id)` |
| `app.invite_token_hash` | `platform.current_invite_token_hash()` (bytea; se setea en hex) | `platform_session(invite_token_hash=...)` |

Las tres devuelven NULL si no están seteadas (o si quedaron en `''`), y con NULL ninguna policy
matchea. `app.core.db.set_context()` las reemplaza juntas dentro de una transacción abierta (lo usa
`create_tenant` para pasar de lo global al tenant recién creado).

### Policies

| Tabla | Policy | Comando | Condición |
|---|---|---|---|
| memberships | `tenant_isolation` | ALL | USING y WITH CHECK `tenant_id = current_tenant_id()` |
| memberships | `own_memberships` | SELECT | USING `user_id = current_app_user_id()` |
| invitations | `tenant_isolation` | ALL | USING y WITH CHECK `tenant_id = current_tenant_id()` |
| invitations | `invite_by_token` | SELECT | USING `token_hash = current_invite_token_hash()` |
| audit_log | `tenant_isolation` | ALL | USING y WITH CHECK `tenant_id = current_tenant_id()` |

Las policies permisivas se combinan con OR, así que para leer vale `tenant_id = current_tenant_id()
OR user_id = current_app_user_id()` (memberships) y `tenant_id = current_tenant_id() OR token_hash
= current_invite_token_hash()` (invitations), y para escribir solo `tenant_id =
current_tenant_id()`.

**Por qué dos policies y no una con OR en USING:** con una sola policy `FOR ALL`, el USING también
filtra UPDATE y DELETE. Entonces, con solo `app.user_id`, un `DELETE FROM platform.memberships`
borraría las membresías del usuario en todos sus tenants, y lo mismo con una invitación y solo el
token. Separadas, el acceso por usuario o por token es solo de lectura, y cualquier modificación
necesita el tenant en el contexto. Lo que se lee es lo mismo.

Toda tabla con `tenant_id` tiene RLS activado y forzado. Lo verifican tres lugares:
`tests/test_db_migrations.py`, `infra/db/tests/rls_smoke.sql` (en `checks/deco-db.sh`) y la prueba
de restore de los backups (`infra/backup/pg-restore-test.sh`).

### `updated_at`: trigger

`platform.set_updated_at()` (`BEFORE UPDATE`, helper `add_updated_at_trigger`) en tenants, users y
memberships. **Se eligió trigger y no `onupdate` del ORM** porque el trigger vale también para SQL a
mano, scripts y migraciones de datos, y no depende de que todo pase por SQLAlchemy. En los modelos,
`server_onupdate=FetchedValue()` hace que el ORM relea el valor.

### Helpers de migración

- `enable_tenant_rls(schema, table)`: la policy estándar por tenant (de 0001).
- `enable_rls_with_policies(schema, table, {nombre: cuerpo})`: ENABLE + FORCE RLS con policies
  propias, como en memberships e invitations.
- `add_updated_at_trigger(schema, table)`.

## Console (entrega 2)

Una sola app:

- **Pantallas de un negocio:** `/console/{tenant}/...`. Nunca se duplican bajo admin: un admin usa
  las mismas pantallas que el owner.
- **Pantallas de plataforma o de varios negocios:** `/console/admin/...`. Solo las ven y las usan
  los roles de plataforma.
- **Inicio:** `/console` va directo al negocio si el usuario tiene uno solo. Si tiene varios, o es
  rol de plataforma, muestra el selector (`service.list_user_tenants`).
- **Login:** `/console/login?tenant=<slug>`.
- **Invitación:** `/console/invite/{token}`.

## API

- `/api/tenants/{slug}/...`: un negocio.
- `/api/admin/...`: plataforma.
- `/api/auth/...`: login, sesión, invitaciones.

En la entrega 1 no hay endpoints nuevos.

## Localización

Todo texto que ve un usuario se localiza en `es` (default) y `en`. Logs, CLI y textos técnicos
internos van en inglés, sin catálogo.

- **Catálogos:** `backend/app/i18n/{es,en}.json`, planos, con claves con namespace
  (`platform.slug_reserved`) y parámetros `{nombre}`. Un test exige que los dos catálogos tengan
  las mismas claves y los mismos parámetros.
- **`t(key, locale, **params)`** (`app/core/i18n.py`): si la clave falta en el idioma, usa `es`;
  si tampoco está ahí, devuelve la clave. Un parámetro que no se pasa queda como `{nombre}`.
- **Errores:** `DomainError(code, params)` (`app/core/errors.py`). El código es estable y es la
  clave del catálogo. La API responde:

  ```json
  {"error": {"code": "platform.slug_reserved", "message": "El identificador «admin» está reservado. Elige otro.", "params": {"slug": "admin"}}}
  ```

  Por default responde 400; un conflicto (por ejemplo, el slug ya existe) responde 409.
- **Locale del request:** la dependencia `get_locale()` hoy solo lee `Accept-Language` (respeta
  `q`; default `es`). Cuando haya sesión, va primero `users.locale`.
- **Locales de un negocio:** `tenants.default_locale` (por ejemplo, para mails a clientes) y
  `tenants.timezone`. Moneda: `tenants.currency`.

## Servicio (`app.modules.platform.service`)

Es la API pública del módulo; los errores salen como `DomainError`.

| Función | Qué hace |
|---|---|
| `validate_slug`, `validate_timezone`, `validate_locale` (y `validate_email`, `validate_name`, `validate_password`) | Normalizan (minúsculas o `strip`) y validan. |
| `create_platform_user(email, name, role, password)` | Crea un `admin` o `superadmin` con contraseña (mínimo 12 caracteres). |
| `create_tenant(slug, name, timezone, owner_email, owner_name, created_by, locale="es")` | Crea el tenant; el usuario owner si no existe (sin contraseña); su membresía `owner` en estado `invited`; y la invitación. Audita `tenant.created`. Todo en una transacción. Devuelve el token plano una sola vez: en la base queda solo el sha256. |
| `list_user_tenants(user_id)` | Con `platform_role`: todos los tenants activos, con `access` = ese rol. Si no: los tenants activos donde tiene una membresía activa, con el rol de cada una. Ordenado por nombre. |
| `can_access_tenant(user, tenant_id)` | Rol efectivo (ver arriba). |

`create_tenant` con `created_by=None` (la CLI) audita con `actor_user_id` en NULL. Con un usuario de
plataforma, guarda su `platform_role` en `actor_platform_role`.

## Seguridad (`app/core/security.py`)

- **Contraseñas:** argon2id (`argon2-cffi` 25.1.0, versión fija, con los parámetros por default de
  RFC 9106). Cada hash tiene su sal, así que dos hashes de la misma contraseña nunca son iguales.
- **Tokens:** `secrets.token_urlsafe(32)` (256 bits). En la base se guarda solo `sha256(token)`
  (`bytea`). Se usan para sesiones e invitaciones.

## CLI

`python -m app.cli`, con argparse y en inglés:

```bash
python -m app.cli create-platform-user --email ana@example.com --name "Ana" --role superadmin
#   pide la contraseña dos veces (getpass), mínimo 12 caracteres

python -m app.cli create-tenant --slug fiestas-sv --name "Fiestas SV" \
  --owner-email duenia@example.com --owner-name "Dueña" [--timezone America/El_Salvador] [--locale es]
#   imprime {PUBLIC_BASE_URL}/console/invite/{token}  (una sola vez; vence en 7 días)
```

En un droplet (desde `/srv/deco`, con la imagen del release actual):

```bash
docker compose --env-file .env --env-file release.env run --rm api python -m app.cli create-tenant ...
```

Para `create-platform-user` hace falta una terminal (`ssh -t`), porque pide la contraseña.

## Configuración

`PUBLIC_BASE_URL`: URL pública sin barra final (`https://deco.autoflex.app`,
`https://test.deco.autoflex.app`).

- En `infra/deco/compose.yml` se deriva de `APP_DOMAIN`, que ya está en el `.env`:
  `PUBLIC_BASE_URL: https://${APP_DOMAIN}`. No es otra variable del `.env`, así que no hay nada que
  agregar en `deco.env` ni en `deco-test.env`, y una variable faltante no puede romper un deploy
  ni un backup.
- En `compose.dev.yml` es `http://localhost:8000`.
- Sin la variable, la app usa `http://localhost:8000` (default de `Settings`).
