# Módulo `platform`

Tenants (negocios), usuarios, roles, membresías, sesiones, invitaciones y auditoría. Es la base
de la autorización de todo lo demás.

- **Entrega 1**: modelo de datos, roles, RLS, base de i18n, servicios y CLI.
- **Entrega 2**: autenticación (login, sesiones, invitaciones), contexto de negocio, guardas por
  rol, CSRF y rate limit de login. Endpoints `/api/auth/*`, `GET /api/tenants/{slug}` y
  `GET /api/admin/tenants`.
- **Entrega 3**: equipo del negocio (miembros, invitaciones, roles, datos y auditoría del
  negocio), administración de plataforma (negocios, usuarios, brokers, roles, auditoría de
  plataforma) y account tokens (activar cuenta y resetear contraseña sin mails).
- **Entrega 4a**: la console web (`web/`): base, login, invitaciones, cuentas, selector de
  negocio, shell del negocio, i18n, theme y deploy. Ver "Console".
- **Entrega 4b**: en la console, Admin (Negocios, Usuarios, Auditoría), Equipo y Configuración
  del negocio, y el país del negocio (migración 0004) para el formato por región.

Código:
- `backend/app/modules/platform/`:
  - `models.py`, `service.py`.
  - `auth.py`: sesiones, cookie, login, invitaciones y rate limit.
  - `accounts.py`: account tokens.
  - `team.py`: equipo del negocio.
  - `admin.py`: administración de plataforma.
  - `deps.py` (guardas) y `csrf.py`.
  - Endpoints: `api.py` (auth y `GET /api/tenants/{slug}`), `api_team.py` y `api_admin.py`.
- `backend/app/core/`: `db.py`, `security.py`, `i18n.py` y `errors.py`.
- `backend/app/cli.py` y las migraciones `0002_platform.py` y `0003_platform_tokens_audit.py` en
  `backend/migrations/versions/`.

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
| country | char(2) | (0004) ISO 3166-1 alpha-2, default `SV`; CHECK `^[A-Z]{2}$`; que el código exista lo valida el servicio (`platform.country_invalid`, lista en `app/core/countries.py`) |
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

**`user_tokens`** (0003): id, user_id (FK, `ON DELETE CASCADE`), purpose (`activate` | `reset`),
`token_hash bytea UNIQUE`, created_by (FK users; NULL = sistema, por ejemplo la CLI), expires_at,
used_at, created_at. Índice `(user_id, purpose)`. Ver "Account tokens".

**`platform_audit_log`** (0003): `id bigserial`, actor_user_id (NULL = sistema), action, entity,
entity_id, `data jsonb`, created_at. Índice por `created_at`. Registra lo que no es de un tenant;
solo la lee superadmin (lo controla la API: la tabla no tiene RLS).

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
| `app.quote_token_hash` | `bookings.current_quote_token_hash()` (bytea; hex) | `platform_session(quote_token_hash=...)`: el link público de una cotización (ver bookings.md, R3b) |

Todas devuelven NULL si no están seteadas (o si quedaron en `''`), y con NULL ninguna policy
matchea. `app.core.db.set_context()` las reemplaza juntas dentro de una transacción abierta (lo usa
`create_tenant` para pasar de lo global al tenant recién creado). Antes de cambiar el contexto hace
`flush`: lo pendiente del ORM se escribe con el contexto con el que se creó (con el nuevo, RLS lo
rechazaría).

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

## Console (`web/`)

Una sola app (Vite + React + TypeScript), servida en `/console` del dominio base. Los subdominios
de tenant no la sirven, porque la cookie de sesión es host-only del dominio base. Cómo levantarla y
probarla: `web/README.md`.

- **Pantallas de un negocio:** `/console/{tenant}/...`. Nunca se duplican bajo admin: un admin usa
  las mismas pantallas que el owner.
- **Pantallas de plataforma o de varios negocios:** `/console/admin/...`. Solo las ven y las usan
  los roles de plataforma. El backend ya protege `/api/admin`; el front, además, redirige a `/`.
- **Inicio:** `/console` va directo al negocio si el usuario tiene uno solo y no es rol de
  plataforma. Si tiene varios, o es rol de plataforma, muestra el selector a pantalla completa, con
  búsqueda.
- **Login:** `/console/login?tenant=<slug>&redirect=<ruta>`. Después del login va a `redirect` (si
  es una ruta interna), o a `tenant` si el usuario tiene acceso, o al inicio. Si ya hay sesión,
  redirige sin mostrar el formulario.
- **Invitación:** `/console/invite/{token}`.
  - Si `needs_password`, pide nombre (opcional) y contraseña con confirmación.
  - Si no, pide iniciar sesión como ese usuario (con el email ya cargado) y después aceptar. Con
    la sesión de otro usuario, ofrece cerrarla.
  - Al aceptar, entra al negocio.
- **Cuenta:** `/console/account/{token}`: activar la cuenta o resetear la contraseña (account
  tokens). Al terminar queda con sesión y va al inicio.

### Shell del negocio

- **Barra superior:**
  - Selector de negocio: un combobox con búsqueda por nombre o slug. Para roles de plataforma
    busca en `/api/admin/tenants?q=`; para el resto, filtra los negocios de `/me`. Cambiar de
    negocio cambia el slug en la URL y conserva la sección (`/alfa/team` → `/beta/team`).
  - Con **un solo negocio y sin rol de plataforma**, en vez del combobox se muestra el nombre del
    negocio como texto fijo: no hay a dónde cambiar.
  - Menú de usuario: nombre, rol en este negocio (y "vía rol de plataforma" si aplica), idioma,
    cambiar contraseña y cerrar sesión.
- **Navegación lateral** (en el celular, un menú desplegable):
  - Inicio.
  - Catálogo, Cotizaciones y Reservas, deshabilitados con "Próximamente". Si se entra por URL,
    muestran un placeholder.
  - **Equipo**, solo para `MANAGE`; **Configuración**, solo para `OWNER_LEVEL`. Si alguien sin el
    rol entra por URL, ve "Sin acceso" (el backend igual responde 403).
  - **Admin**, solo para roles de plataforma.
  - Todos los ítems con ícono de lucide, alineados (con `shrink-0`; sin eso, con rótulo largo y
    "Próximamente", el ícono se achicaba a 0).
- **Inicio del negocio:** nombre, slug, zona horaria (con la hora local del negocio), moneda (con su
  nombre y un ejemplo con `Intl`), país, idioma del negocio y el rol del usuario.
- **Equipo** (`/{slug}/team`):
  - **Miembros:** nombre, email, rol y estado. El rol se cambia con un select limitado a lo que el
    usuario puede asignar: OWNER_LEVEL, cualquiera de owner/manager/seller/logistics; un manager,
    solo seller ↔ logistics. Habilitar o deshabilitar pide confirmación. Los brokers aparecen
    identificados y sin acciones ("lo gestiona la plataforma").
  - **Invitaciones pendientes:** email, rol y vencimiento; reenviar (abre el diálogo de link) y
    revocar.
  - **Invitar:** email y rol. Solo se ofrecen los roles que el usuario puede invitar: un manager no
    ve `owner`, y nadie ve `broker`.
- **Configuración** (`/{slug}/settings`):
  - Datos del negocio: nombre, zona horaria (con buscador), idioma y país. Guardar muestra la
    confirmación.
  - Actividad: el audit del negocio, paginado, con actor y "vía rol de plataforma".
- **Errores:**
  - Slug inexistente o sin acceso: pantalla 404 localizada con link al selector. El backend
    responde igual en los dos casos.
  - Sesión vencida en cualquier pantalla (cualquier `auth.not_authenticated`): al login, con
    `redirect` a la ruta actual.

### Admin (`/console/admin/...`)

Layout propio con el selector de negocio en la barra (elegir uno lleva a `/console/{slug}`) y, en
la navegación, "Ir a un negocio", que abre ese mismo selector.

- **Negocios** (`/admin/businesses`):
  - Listado con búsqueda (con debounce), filtro por estado y paginado. Columnas: nombre + slug,
    estado, miembros activos, última actividad (relativa, con la fecha absoluta en el tooltip) y
    alta. En el celular, tarjetas.
  - **Detalle** (`/admin/businesses/{id}`): datos con edición (nombre, zona horaria, idioma y país),
    owners, miembros por rol, brokers (con link a su ficha) y "Abrir en la console".
  - **Solo superadmin:** suspender o reactivar (con confirmación) y borrar (el diálogo exige
    escribir el slug).
  - **Nuevo negocio:** nombre, slug (sugerido desde el nombre, con validación en vivo igual a la
    del backend), zona horaria, idioma, país y el email y nombre del owner. Al crearlo, abre el
    diálogo de link con la invitación del owner.
- **Usuarios** (`/admin/users`):
  - Listado con búsqueda, filtros (rol de plataforma y estado) y paginado.
  - **Ficha** (`/admin/users/{id}`, `GET /api/admin/users/{id}`): datos y accesos (negocios y rol en
    cada uno, con link). Las acciones dependen de los permisos:
    - Brokers: editar la cartera (multiselect con búsqueda).
    - Link de reset.
    - Habilitar o deshabilitar.
    - Solo superadmin: cambiar el rol de plataforma.
    - Las mismas reglas que el backend: nunca sobre uno mismo, y sobre usuarios de plataforma solo
      superadmin.
  - **Nuevo broker** (email, nombre y negocios) y, solo superadmin, **nuevo usuario de
    plataforma**: abren el diálogo de link de activación.
- **Auditoría** (`/admin/audit`, solo superadmin, también en el menú): la auditoría de plataforma
  paginada, con fecha, actor, acción traducida por código (`audit.action.*`, y si no hay
  traducción, el código), entidad y un detalle desplegable del `data`.

### Link de un solo uso

`OneTimeLinkDialog`, el mismo para invitaciones, activaciones y resets:
- Muestra el link, un botón "Copiar" (con confirmación visual) y "Compartir" (`navigator.share`,
  solo si existe, como en el celular).
- Avisa que se muestra una sola vez y cuándo vence. Por eso las respuestas traen `expires_at`:
  `owner_invitation_expires_at`, `activation_expires_at` y `{link, expires_at}` del reset.
- Al cerrarlo, quien lo abrió tira el link: para verlo de nuevo hay que reenviar o regenerar.

### Rutas y estado

- **TanStack Router, code-based:** todo el árbol está en `web/src/app/router.tsx`, tipado y sin
  plugin ni archivo generado. Las guardas van en `beforeLoad`:
  - La ruta `app` (con sesión) carga `/me` o manda al login.
  - `/` redirige al único negocio.
  - `/admin` exige rol de plataforma, y `/admin/audit`, superadmin.
- **TanStack Query** para los datos. `/me` es la sesión: con 401 devuelve `null`, no error.

### Cliente de la API

Tipado con `openapi-typescript` y `openapi-fetch` (`web/src/api/`). Se genera con `pnpm api:gen`, que
corre `python -m app.export_openapi` en el backend (sin servidor ni base) y genera los tipos. El
CI falla si el cliente commiteado no coincide con el backend (`pnpm api:check`).

- Todos los endpoints que usa la console declaran modelos de respuesta
  (`app/modules/platform/schemas.py`, más `MeOut`, `InvitationOut` y `AccountTokenOut` en `api.py`),
  para que los tipos sean útiles.
- `credentials: "include"` siempre.
- Errores: se muestra el `message` localizado del backend. Por `code`, el front solo decide lo que
  cambia la pantalla (`UI_ERROR_CODES`): `auth.not_authenticated` (al login),
  `platform.tenant_not_found` (404), `auth.invitation_invalid` y `auth.account_token_invalid`
  (pantalla de link inválido).

### Idioma

- `react-i18next`, con catálogos planos `web/src/locales/{es,en}.json` (claves con namespace). Un
  test exige que tengan las mismas claves y los mismos parámetros.
- Ningún texto visible escrito en los componentes: lo controla la regla
  `i18next/no-literal-string` de ESLint.
- El idioma es el de `/me` (`user.locale`) si hay sesión; si no, el del navegador (es/en), y si no
  hay ninguno, `es`. Cambiarlo desde el menú de usuario hace `PATCH /api/auth/me` y la UI cambia al
  instante.
- Fechas, números y moneda con `Intl` (`web/src/lib/format.ts`):
  - **Dentro de un negocio**, el locale de formato es `{idioma del usuario}-{país del negocio}`
    (`es-SV`, `en-SV`) y la zona horaria es la del negocio. Con `es-SV` y USD, 1234.5 se ve
    `$1,234.50`: es lo que da Intl/CLDR (ICU 78), y hay un test. No hizo falta tocar
    `currencyDisplay`. Ojo: con otros países la misma moneda puede verse distinta (`es-GT` →
    `USD 1,234.50`), que es lo correcto para esa región.
  - **En admin** (fuera de un negocio), el idioma del usuario y la zona del navegador, mostrando el
    nombre de la zona (`GMT-6`) cuando puede confundir.

### Theme

Theme "Rosé" como tokens en un solo archivo, `web/src/theme/tokens.json`.
- `applyTheme()` los vuelca a variables CSS `--deco-*`, y Tailwind las lee (`web/src/index.css`,
  `@theme inline`). Un theme por tenant, a futuro, es aplicar otro JSON.
- Paleta: fondo marfil `#FBF7F2`, blush `#F6E7E2` / `#EFD8D1`, acento terracota-rosé `#9C4A3A`,
  salvia `#47664F` para éxito, texto marrón cálido `#3A2A26`.
- Fuentes self-hosted: Fraunces (serif) para títulos e Inter para el texto.
- Tests:
  - Cada par texto/fondo que usa la UI cumple AA (4,5:1).
  - Ningún componente escribe colores: ni hex/rgb/hsl, ni la paleta de Tailwind.
- Solo modo claro por ahora.

### Desarrollo y deploy

- **Desarrollo:** `pnpm dev` (Vite en `:5173`) con proxy de `/api` a la api de `compose.dev.yml`.
  El chequeo de Origin acepta ese origen por `EXTRA_ALLOWED_ORIGINS` (ver "Configuración").
- **Imagen:** `ghcr.io/nybblex/deco-web:<sha>`. Se construye con Node 24 y la sirve un Caddy
  2.11.9-alpine liviano.
  - Fallback SPA: cualquier ruta bajo `/console/` que no sea un archivo sirve `index.html`.
  - Los assets con hash tienen cache de un año, inmutable; `index.html`, `no-cache`.
- **Deploy:** `release.env` guarda `BACKEND_IMAGE` y `WEB_IMAGE` (mismo sha), y `deploy.sh`
  verifica `/console/`. Ver `infra/README.md`.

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
| `GET /api/auth/account-tokens/{token}` | cualquiera | `{email, name, purpose}`. Ver "Account tokens". |
| `POST /api/auth/account-tokens/{token}/use` `{password}` | cualquiera | Guarda la contraseña y deja al usuario logueado. Devuelve lo mismo que `GET /me`. |

Equipo y administración: ver "Equipo del negocio" y "Administración de plataforma".

**Listados:** `{items, total, limit, offset}`, con `limit` entre 1 y 200 (default 50) y `offset` ≥ 0.

**Nunca se devuelven hashes ni tokens**, salvo el link recién creado (invitación, `activate` o
`reset`), que se muestra una sola vez.

## Account tokens (`accounts.py`)

Links de un solo uso, `{PUBLIC_BASE_URL}/console/account/{token}`, para lo que no tiene mail:

| purpose | Vence | Para qué |
|---|---|---|
| `activate` | 7 días | Cuentas creadas por un admin: brokers y usuarios de plataforma. |
| `reset` | 24 h | Reset de contraseña: lo genera un admin (`POST /api/admin/users/{id}/reset-link`) o la CLI `reset-link` (recuperación de último recurso). |

- Generar uno nuevo invalida los pendientes del mismo usuario y propósito (les pone
  `expires_at = now()`).
- `GET .../{token}`: si está vencido, usado, es de un usuario `disabled` o no existe, responde
  404 `auth.account_token_invalid` (el mismo error para todo).
- `POST .../{token}/use` `{password}` (mínimo 12):
  - Guarda la contraseña, marca el token como usado y revoca **todas** las sesiones del usuario.
  - Crea una sesión nueva y setea la cookie.
  - El token se marca con un `UPDATE ... WHERE used_at IS NULL ... RETURNING`, así que de dos
    usos simultáneos pasa uno solo; el otro recibe 404.

## Equipo del negocio (`team.py`, `/api/tenants/{slug}/...`)

Todo corre en `tenant_session(tenant.id, user.id)`. RLS deja ver y tocar solo las filas de ese
tenant, así que un id de otro negocio da 404 (`platform.member_not_found` o
`platform.invitation_not_found`).

| Endpoint | Guarda | Qué hace |
|---|---|---|
| `GET /members?limit&offset` | MANAGE | Miembros paginados y ordenados por nombre: `membership_id`, `user_id`, `name`, `email`, `role`, `status`, `created_at`. Además, `invitations`: todas las pendientes (`id`, `email`, `role`, `expires_at`). |
| `POST /invitations` `{email, role}` | MANAGE | Devuelve `{invitation, link}`. El link se muestra una sola vez. |
| `POST /invitations/{id}/resend` | MANAGE | Revoca la invitación y crea otra igual, con link nuevo. Sirve también con invitaciones vencidas. |
| `DELETE /invitations/{id}` | MANAGE | Revoca la invitación. Responde 204. |
| `PATCH /members/{membership_id}` `{role?, status?}` | MANAGE | `status`: `active` \| `disabled`. |
| `PATCH /api/tenants/{slug}` `{name?, timezone?, default_locale?}` | OWNER_LEVEL | Con las validaciones de siempre. |
| `GET /audit?limit&offset` | OWNER_LEVEL | `audit_log` del negocio, lo más reciente primero, con `actor {id, name, email}`, `actor_platform_role` y `via_platform_role`. |

### Reglas

- **Roles que se asignan desde el negocio:** `owner`, `manager`, `seller` y `logistics`. `broker`
  nunca: responde 400 `platform.role_not_assignable`. Lo asigna solo un admin de plataforma.
- **Invitar:**
  - Un `owner` lo invita solo OWNER_LEVEL; un manager recibe 403.
  - `manager`, `seller` y `logistics` los invita cualquiera de MANAGE.
  - Reenviar o revocar una invitación de owner sigue la misma regla. Un manager tampoco puede
    pisar una invitación de owner pendiente reinvitando ese mismo email.
- **Email que ya es miembro activo:** 409 `platform.already_member`. Si hay una invitación
  pendiente para ese email, se revoca (se audita `member.invitation_revoked`) y se crea una nueva.
- **Cambiar rol o estado:**
  - OWNER_LEVEL puede todo. Un manager solo actúa sobre `seller` y `logistics`, y solo hacia esos
    roles; si no, 403.
  - Las membresías `broker` no se tocan desde el negocio (403): van por
    `PUT /api/admin/users/{id}/broker-tenants`.
  - Una membresía `invited` (por ejemplo, el owner que crea `create_tenant`, todavía sin aceptar)
    no se modifica: responde 409 `platform.member_pending`.
  - Deshabilitar una membresía no borra al usuario ni sus otras membresías.
- **Último owner:** el negocio nunca queda sin un owner **activo**. Bajar de rol o deshabilitar al
  último owner activo responde 409 `platform.last_owner`.
  - Se valida con `SELECT ... FOR UPDATE` sobre las membresías owner activas, así que dos requests
    simultáneos que bajan owners distintos se serializan y el segundo ve el resultado del primero.
  - Un test fuerza esa carrera: el gancho `service.after_lock` hace esperar al request con el
    bloqueo tomado. Sin el `FOR UPDATE`, el test falla.
- **Auditoría** (en el `audit_log` del negocio, con `actor_platform_role` si quien actúa entró por
  rol de plataforma):
  - `member.invited`
  - `member.invitation_revoked` (con `reason`: `reinvited`, `resent` o `revoked`)
  - `member.role_changed` (con `from` y `to`)
  - `member.disabled` y `member.enabled`
  - `tenant.updated` (con `changes`, cada campo con `from` y `to`)

## Administración de plataforma (`admin.py`, `/api/admin/...`)

Guarda: admin y superadmin, salvo donde dice **solo superadmin**.

### Negocios

| Endpoint | Qué hace |
|---|---|
| `GET /tenants?q&status&limit&offset` | Tenants no borrados, ordenados por nombre. Por cada uno, `active_members` y `last_activity_at` (la última entrada de su `audit_log`). `status`: `active` \| `suspended`. |
| `POST /tenants` `{slug, name, timezone?, default_locale?, owner_email, owner_name}` | Igual que la CLI `create-tenant`. Devuelve `{tenant (detalle), owner_invitation_link, invitation_id}`; el link se muestra una sola vez. |
| `GET /tenants/{id}` | Detalle: datos del negocio, `owners` (activos e invitados), `brokers` (activos), `members_by_role` (activos), `active_members` y `last_activity_at`. |
| `PATCH /tenants/{id}` `{name?, timezone?, default_locale?}` | Audita `tenant.updated` en el negocio con `actor_platform_role`. |
| `POST /tenants/{id}/suspend` y `/reactivate` | **Solo superadmin.** Suspendido: sus usuarios de negocio pierden el acceso (`can_access_tenant`); los roles de plataforma siguen entrando. |
| `DELETE /tenants/{id}` `{confirm_slug}` | **Solo superadmin.** Borrado lógico (`deleted_at`). Si `confirm_slug` no coincide con el slug (sin distinguir mayúsculas), responde 400 `platform.confirm_mismatch`. El slug queda tomado: no se reusa. |

### Usuarios

| Endpoint | Qué hace |
|---|---|
| `GET /users?q&platform_role&status&limit&offset` | Busca por nombre o email. `platform_role`: `admin` \| `superadmin` \| `none`. Cada usuario trae su `platform_role`, `has_password` y `access: {tenants, roles: {rol: cantidad}}` (membresías activas en negocios no borrados). |
| `POST /users/brokers` `{email, name, tenant_ids}` | Crea el usuario si no existe (sin contraseña) y le asigna membresías `broker` **activas** en cada tenant: las asigna un admin, no hace falta aceptar. Si no tiene contraseña, devuelve `activation_link` (`activate`). Si el usuario tiene platform_role: 409 `platform.user_is_platform`. Si ya está en uno de esos negocios con otro rol (no deshabilitado): 409 `platform.already_member`, para no pisar, por ejemplo, a un owner. |
| `PUT /users/{id}/broker-tenants` `{tenant_ids}` | Reemplaza la cartera: agrega o reactiva los negocios que faltan y deshabilita los que sobran. Audita `broker.assigned` o `broker.unassigned` en cada negocio afectado. |
| `POST /users/{id}/reset-link` | Link `reset`. Un admin, solo para usuarios sin platform_role. Un superadmin, para cualquiera salvo para sí mismo (400 `platform.cannot_target_self`: que use `/api/auth/password`). Si el usuario está `disabled`, responde 409 `platform.user_disabled`. |
| `PATCH /users/{id}` `{status}` | Deshabilita (revoca todas sus sesiones) o habilita. Mismas restricciones que `reset-link`. |
| `PATCH /users/{id}/platform-role` `{platform_role: admin\|superadmin\|null}` | **Solo superadmin**, nunca sobre sí mismo. |
| `POST /users/platform` `{email, name, platform_role}` | **Solo superadmin.** Crea el usuario sin contraseña y devuelve `activation_link`. Si el email ya existe, responde 409 `platform.email_taken`. |
| `GET /audit?limit&offset` | **Solo superadmin.** Lee `platform_audit_log`, lo más reciente primero, con el actor. |

### Último superadmin

Siempre tiene que quedar al menos un superadmin **activo**. Bajarle el rol o deshabilitar a uno
cuando es el último responde 409 `platform.last_superadmin`.

Se valida con `SELECT ... FOR UPDATE` sobre los superadmins activos. Por ejemplo, si dos
superadmins se bajan el rol el uno al otro al mismo tiempo, pasa uno solo. Esto también está
cubierto por tests con el gancho `after_lock`.

### Auditoría de plataforma

Va en `platform_audit_log`:
- `tenant.created` (también desde la CLI, con actor NULL)
- `tenant.suspended`, `tenant.reactivated` y `tenant.deleted`
- `platform_user.created`
- `platform_role.changed` (con `from` y `to`)
- `user.disabled` y `user.enabled`
- `user.reset_link_created` (desde la CLI, con `data.via = "cli"`)

### Lecturas entre negocios

`memberships` y `audit_log` tienen RLS forzado, y ningún rol de la base lo saltea. Para los
resúmenes que cruzan negocios (miembros y última actividad por tenant, accesos por usuario), se
recorre la página fijando el contexto de cada tenant (o usuario) en la misma transacción con
`set_context`. Es una consulta por fila, con `limit` ≤ 200. Se eligió así a propósito, para no abrir
una policy "ver todo" para plataforma.

Las escrituras en varios negocios (la cartera de un broker) van en **una** transacción, cambiando
`app.tenant_id` por negocio: es atómico y cada fila pasa por la policy de su tenant.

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
  | `auth.invitation_invalid`, `auth.account_token_invalid` | 404 |
  | `platform.tenant_not_found`, `platform.member_not_found`, `platform.invitation_not_found`, `platform.user_not_found` | 404 |
  | `platform.slug_taken`, `platform.email_taken`, `platform.already_member`, `platform.member_pending`, `platform.last_owner`, `platform.last_superadmin`, `platform.user_is_platform`, `platform.user_disabled` | 409 |
  | `common.invalid_request` | 422 |
  | `auth.too_many_attempts` (con `Retry-After`) | 429 |
  | `auth.password_required`, `auth.invalid_current_password`, `platform.role_not_assignable`, `platform.status_invalid`, `platform.confirm_mismatch`, `platform.cannot_target_self` y las validaciones `platform.*` | 400 |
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
| `update_tenant(s, tenant_id, ...)` | Edita nombre, zona horaria e idioma, y audita `tenant.updated` (la usan el negocio y el admin). |
| `audit_entry(...)` | Fila de `audit_log` (la usan `TenantContext.audit` y la aceptación de invitaciones). |
| `platform_audit_entry(...)` | Fila de `platform_audit_log`. |
| `invite_link(token)`, `account_link(token)` | Links con `PUBLIC_BASE_URL`. |
| `after_lock(rule)` | Gancho para tests de concurrencia; en producción no hace nada. |

`create_tenant` con `created_by=None` (la CLI) audita con `actor_user_id` en NULL. Con un usuario de
plataforma, guarda su `platform_role` en `actor_platform_role`.

## Seguridad (`app/core/security.py`)

- **Contraseñas:** argon2id (`argon2-cffi` 25.1.0, versión fija, con los parámetros por default de
  RFC 9106). Cada hash tiene su sal, así que dos hashes de la misma contraseña nunca son iguales.
- **Tokens:** `secrets.token_urlsafe(32)` (256 bits). En la base se guarda solo `sha256(token)`
  (`bytea`). Se usan para sesiones, invitaciones y account tokens.

## CLI

`python -m app.cli`, con argparse y en inglés:

```bash
python -m app.cli create-platform-user --email ana@example.com --name "Ana" --role superadmin
#   pide la contraseña dos veces (getpass), mínimo 12 caracteres

python -m app.cli create-tenant --slug fiestas-sv --name "Fiestas SV" \
  --owner-email duenia@example.com --owner-name "Dueña" [--timezone America/El_Salvador] [--locale es]
#   imprime {PUBLIC_BASE_URL}/console/invite/{token}  (una sola vez; vence en 7 días)

python -m app.cli reset-link --email ana@example.com
#   imprime {PUBLIC_BASE_URL}/console/account/{token}  (reset, 24 h, un solo uso)
#   recuperación de último recurso: por ejemplo, si se pierde el acceso del único superadmin

python -m app.cli seed-demo-catalog --tenant demo [--force]
#   catálogo de ejemplo, idempotente (ver docs/modules/catalog.md)

python -m app.cli seed-demo-bookings --tenant demo [--force]
#   clientes y reservas de ejemplo, idempotente; necesita el catálogo (ver docs/modules/bookings.md)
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

`EXTRA_ALLOWED_ORIGINS` (**solo desarrollo**): orígenes extra que pasan el chequeo de Origin
(CSRF), separados por coma. En `compose.dev.yml` son `http://localhost:5173` (`pnpm dev`) y
`http://localhost:4173` (`pnpm preview`, que usa el e2e). En los droplets no se define, así que
queda vacía.
