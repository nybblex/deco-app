# Módulo `platform`

Tenants (negocios), usuarios, roles, membresías, sesiones, invitaciones y auditoría. Es la base
de la autorización de todo lo demás.

- **Entrega 1**: modelo de datos, roles, RLS, base de i18n, servicios y CLI.
- **Entrega 2**: autenticación (login, sesiones, invitaciones), contexto de negocio, guardas por
  rol, CSRF y rate limit de login. Endpoints `/api/auth/*`, `GET /api/tenants/{slug}` y
  `GET /api/admin/tenants`.
- **Pendiente**: la console (las pantallas).

Código:
- `backend/app/modules/platform/`: `models.py`, `service.py`, `auth.py` (sesiones, cookie, login,
  invitaciones, rate limit), `deps.py` (guardas), `csrf.py` y `api.py` (endpoints).
- `backend/app/core/`: `db.py`, `security.py`, `i18n.py` y `errors.py`.
- `backend/app/cli.py` y la migración `backend/migrations/versions/0002_platform.py`.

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
| `manager` | Gestión del negocio (grupo `MANAGE`). |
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

Las guardas traducen ese rol a permisos (ver "Guardas"): `superadmin`, `admin` y `broker` valen
como `owner` dentro del tenant, y lo técnico y lo peligroso queda solo para `superadmin`
(`require_platform_role("superadmin")`).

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

## Console (pendiente)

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

| Endpoint | Quién | Qué hace |
|---|---|---|
| `POST /api/auth/login` `{email, password}` | cualquiera | Setea la cookie y devuelve lo mismo que `GET /me`. Actualiza `last_login_at`. Si venía con otra sesión, la revoca. |
| `POST /api/auth/logout` | cualquiera | Revoca la sesión de la cookie (si hay) y borra la cookie. Es idempotente y responde 204. |
| `GET /api/auth/me` | con sesión | `{user: {id, email, name, locale, platform_role}, tenants: [{id, slug, name, access}]}` (`list_user_tenants`). |
| `PATCH /api/auth/me` `{name?, locale?}` | con sesión | Valida, guarda y devuelve lo mismo que `GET /me`. |
| `POST /api/auth/password` `{current_password, new_password}` | con sesión | Mínimo 12 caracteres. Revoca las demás sesiones del usuario (la actual sigue). Responde 204. |
| `GET /api/auth/invitations/{token}` | cualquiera | `{tenant: {name, slug}, role, email, needs_password}`. |
| `POST /api/auth/invitations/{token}/accept` `{name?, password?}` | ver "Invitaciones" | Acepta y deja al usuario logueado. Devuelve lo mismo que `GET /me`. |
| `GET /api/tenants/{slug}` | `ANY_MEMBER` | `{id, slug, name, timezone, default_locale, currency, role, via_platform_role}`. |
| `GET /api/admin/tenants?q=&limit=50&offset=0` | admin, superadmin | Tenants no borrados (activos y suspendidos), ordenados por nombre. `q` busca en nombre o slug (contiene, sin distinguir mayúsculas; `%` y `_` no son comodines). `limit` entre 1 y 200. Devuelve `{items, total, limit, offset}`. |

## Autenticación (`app/modules/platform/auth.py`)

### Cookie de sesión

- Host-only (sin atributo `Domain`), `HttpOnly`, `SameSite=Lax`, `Path=/` y `Max-Age` de 30 días.
- Se deriva de `PUBLIC_BASE_URL`, sin variables propias:
  - Con https: `Secure` y nombre `__Host-deco_session` (el prefijo `__Host-` obliga al navegador a
    exigir Secure, Path=/ y que no haya Domain).
  - Con http (dev): sin `Secure` y nombre `deco_session`.
- La cookie lleva el token plano (`secrets.token_urlsafe(32)`). En `platform.sessions` queda solo
  su sha256, junto con la IP y el user agent.

### Vigencia

- **Absoluta:** `expires_at` = creación + 30 días (`SESSION_TTL`).
- **Por inactividad:** 7 días sin uso (`SESSION_IDLE_TTL`), medidos con `last_seen_at`.
- `last_seen_at` se actualiza como mucho cada 5 minutos (`LAST_SEEN_EVERY`), para no escribir en
  cada request.
- No vale una sesión revocada (`revoked_at`), ni una cuyo usuario esté `disabled`.

### Cómo se resuelve la sesión

`resolve_auth(request)` lee la cookie y resuelve la sesión con una transacción corta propia
(`platform_session()`), que se cierra antes de devolver. El resultado queda en `request.state`:
se resuelve una vez por request aunque lo pidan varias dependencias y el manejador de errores.

**No hay dependencias con `yield` que tengan la base abierta.** Una dependencia con `yield`
sostiene su conexión hasta que termina la respuesta, incluso durante todo un `StreamingResponse`
(una lección que ya pagamos). Cada servicio abre y cierra su propia transacción. Un test verifica
que, durante un stream de un endpoint con `current_user`, no quede ninguna conexión tomada del pool.

### Login

- El error es siempre el mismo (401 `auth.invalid_credentials`): usuario inexistente, contraseña
  incorrecta, usuario `disabled` o sin contraseña.
- Si no hay usuario o no tiene contraseña, igual se verifica un hash argon2 ficticio, para que el
  tiempo de respuesta no delate si el email existe.
- Con éxito: crea la sesión, actualiza `last_login_at` y resetea el contador del par (IP, email).

### Rate limit de login

En memoria y en ventana deslizante de 15 minutos, contando solo intentos **fallidos**:
- 5 por (IP, email).
- 30 por IP.

Superado cualquiera de los dos, responde 429 `auth.too_many_attempts` (con `{minutes}`) y el header
`Retry-After` (segundos), aunque la contraseña sea correcta.

**Es por proceso:** alcanza mientras haya una sola réplica de la api (hoy un solo proceso
uvicorn). Con más réplicas o workers, cada uno cuenta por su lado: habría que moverlo a Postgres o
Redis. Un reinicio de la api lo vacía.

**IP del cliente:** `request.client.host`. Detrás de Caddy, uvicorn (`--proxy-headers
--forwarded-allow-ips "*"`) la toma de `X-Forwarded-For`. Es confiable porque Caddy, sin
`trusted_proxies`, reemplaza ese header con la IP real de la conexión, y la api no publica
puertos: solo se llega a ella a través de Caddy.

### CSRF (`csrf.py`)

Middleware ASGI puro (no `BaseHTTPMiddleware`): no lee el body ni envuelve la respuesta, así que
no interfiere con el streaming.

Revisa los requests a `/api/*` con método POST, PUT, PATCH o DELETE **que traen la cookie de
sesión**. Esos requests tienen que traer `Origin` igual al origen de `PUBLIC_BASE_URL` (esquema,
host y puerto si no es el default; se comparan sin distinguir mayúsculas y sin barra final). Si no
coincide, o si falta, responde 403 `auth.bad_origin`.

- Sin cookie no hay sesión que usar, así que no se revisa (por ejemplo, el primer login).
- `SameSite=Lax` ya frena la mayoría de los casos. El chequeo de Origin cubre lo que Lax no cubre:
  por ejemplo, los subdominios de tenants (`*.deco.autoflex.app`), que son el mismo "site".
- Como no hay sesión en ese punto, el mensaje sale en el idioma de `Accept-Language`.

### Invitaciones

Todo lo de invitaciones lee con `platform_session(invite_token_hash=sha256(token))`, que por RLS
(`invite_by_token`) ve solo esa invitación.

- **Ver** (`GET`): si está vencida, revocada o aceptada, si su tenant fue borrado, si el usuario
  del email está `disabled` o si el token no existe, responde 404 `auth.invitation_invalid` (el
  mismo error para todo). `needs_password` es true si el usuario no existe o no tiene contraseña.
- **Aceptar** (`POST .../accept`):
  - **Usuario sin contraseña** (el caso del owner que crea `create_tenant`): exige `password`
    (400 `auth.password_required`; mínimo 12) y la guarda. `name` es opcional, salvo que el
    usuario no exista todavía, en cuyo caso se crea.
  - **Usuario con contraseña:** exige estar logueado como ese mismo usuario; si no, 401
    `auth.login_required_to_accept`. Así nadie con el link puede pisar la contraseña de una cuenta
    que ya existe.
  - En una sola transacción, con `app.tenant_id` del tenant:
    - Marca la invitación como aceptada. Usa `UPDATE ... WHERE accepted_at IS NULL ...`, así que
      dos aceptaciones simultáneas no pasan las dos.
    - Activa la membresía (o la crea) con el rol de la invitación.
    - Audita `membership.accepted`.
    - Crea la sesión si el usuario no estaba logueado. Si había una sesión de otro usuario, se
      revoca.

## Guardas (`app/modules/platform/deps.py`)

Dependencias de FastAPI, sin `yield`:

| Dependencia | Devuelve | Error |
|---|---|---|
| `current_auth` / `CurrentAuth` | `Auth(session_id, user)` | 401 `auth.not_authenticated`: sin cookie, sesión vencida o revocada, o usuario `disabled`. |
| `current_user` / `CurrentUser` | `AuthUser(id, email, name, locale, platform_role, status)` | ídem |
| `require_platform_role("admin", "superadmin")`, `require_platform_role("superadmin")` | `AuthUser` | 403 `auth.forbidden` |
| `tenant_context` (toma `slug` del path) | `TenantContext(tenant, user, role, via_platform_role)` | 404 `platform.tenant_not_found` si el tenant no existe **o** el usuario no tiene acceso: así no se filtra que existe. |
| `require_tenant_roles(GRUPO)` | `TenantContext` | 403 `auth.forbidden` |

Permisos de negocio **por grupos, no por jerarquía** (un rol puede estar en un grupo y no en otro
"menor"):

| Grupo | Roles |
|---|---|
| `OWNER_LEVEL` | owner, broker, admin, superadmin |
| `MANAGE` | `OWNER_LEVEL` + manager |
| `SELL` | `MANAGE` + seller |
| `OPERATE` | `MANAGE` + logistics |
| `ANY_MEMBER` | todos |

`TenantContext` tiene:
- `ctx.session()`: abre `tenant_session(tenant.id, user.id)`.
- `ctx.audit(action, entity, entity_id, data)`: arma la fila de `audit_log` con el actor. Si el
  usuario entró por su rol de plataforma (`via_platform_role`), guarda ese rol en
  `actor_platform_role`.

```python
@router.post("/api/tenants/{slug}/items")
async def create_item(ctx: Annotated[TenantContext, Depends(require_tenant_roles(MANAGE))]):
    async with ctx.session() as s:
        ...
        s.add(ctx.audit("item.created", "item", str(item.id)))
```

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

  Por default responde 400; un conflicto (por ejemplo, el slug ya existe) responde 409. Un
  `DomainError` puede llevar headers (por ejemplo, `Retry-After` en el 429).
- **Validación de FastAPI (422):** sale con el mismo formato, con el código
  `common.invalid_request` y `params.fields` (solo los nombres de los campos, nunca los valores,
  que pueden ser contraseñas).
- **Locale del request:** `get_locale()` usa `users.locale` si hay sesión válida y, si no,
  `Accept-Language` (respeta `q`; default `es`).
- **Códigos de error** (todos en `es.json` y `en.json`):

  | Código | HTTP |
  |---|---|
  | `auth.invalid_credentials` | 401 |
  | `auth.not_authenticated` | 401 |
  | `auth.login_required_to_accept` | 401 |
  | `auth.forbidden` | 403 |
  | `auth.bad_origin` | 403 |
  | `auth.invitation_invalid` | 404 |
  | `platform.tenant_not_found` | 404 |
  | `platform.slug_taken`, `platform.email_taken` | 409 |
  | `common.invalid_request` | 422 |
  | `auth.too_many_attempts` (con `Retry-After`) | 429 |
  | `auth.password_required`, `auth.invalid_current_password` y las validaciones `platform.*` | 400 |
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
| `can_access_tenant(user, tenant_id)` | Rol efectivo (ver arriba). Del `user` solo usa el `id` (sirve un `User` o un `AuthUser`); el resto se relee de la base. |
| `get_tenant_by_slug(slug)` | `TenantInfo` de un tenant no borrado, o None. |
| `list_tenants(q, limit, offset)` | Para `/api/admin/tenants`: `(página, total)`. |
| `audit_entry(...)` | Fila de `audit_log` (la usan `TenantContext.audit` y la aceptación de invitaciones). |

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
