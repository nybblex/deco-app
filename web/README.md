# Console de Deco (`web/`)

Vite + React + TypeScript (strict), Tailwind 4, componentes estilo shadcn/ui (Radix), TanStack
Router (rutas **code-based**: todo el árbol, tipado, en `src/app/router.tsx`, sin plugin ni
archivo generado) y TanStack Query. Vive en `/console` (Vite `base: '/console/'`). Diseño y
reglas de la console: [docs/modules/platform.md](../docs/modules/platform.md#console-web).

```
src/
  app/            App, router (rutas + guardas) y QueryClient (sesión vencida → login)
  api/            cliente tipado: openapi.json + schema.d.ts (generados) y client.ts/queries.ts
  features/       pantallas: auth (login, invitación, cuenta, contraseña), tenants (selector,
                  shell, inicio), shell (selector de negocio, menú de usuario, navegación),
                  team (equipo), settings (configuración y actividad), admin (negocios, usuarios,
                  auditoría)
  components/     componentes compartidos; ui/ = shadcn/ui (Button, Dialog, Command...)
  i18n/ locales/  react-i18next + catálogos es/en (claves planas con namespace)
  theme/          tokens.json (theme "Rosé") → variables CSS; Tailwind las lee en index.css
  lib/            formato con Intl (locale idioma-país del negocio), países, zonas horarias,
                  permisos (espejo del backend), slugs, validaciones
  test/           msw (backend falso) y helpers de Testing Library
e2e/              Playwright contra el stack local
```

## Requisitos

- Node 24 (≥ 24.12; el CI y la imagen usan 24.22.3) y pnpm por corepack: `corepack enable` (la
  versión sale de `packageManager` en `package.json`).
- Docker (para la api de `compose.dev.yml`) y `uv` (para exportar el OpenAPI del backend).

## Levantar todo en local

```bash
# desde la raíz del repo: postgres + migraciones + api en :8000
docker compose -f compose.dev.yml up -d --build --wait api

# datos para entrar (la CLI pide la contraseña dos veces)
docker compose -f compose.dev.yml run --rm api python -m app.cli create-platform-user \
  --email yo@example.com --name "Yo" --role superadmin
docker compose -f compose.dev.yml run --rm api python -m app.cli create-tenant \
  --slug demo --name "Demo" --owner-email owner@example.com --owner-name "Owner"
#   → imprime http://localhost:8000/console/invite/<token>: abrilo como
#     http://localhost:5173/console/invite/<token> para aceptar como owner

cd web
pnpm install
pnpm dev                      # http://localhost:5173/console/ (proxy de /api a :8000)
```

- Si la api corre en otro puerto: `DECO_API_PORT=18000 pnpm dev`.
- El backend acepta el Origin `http://localhost:5173` porque `compose.dev.yml` define
  `EXTRA_ALLOWED_ORIGINS` (solo desarrollo).

## Scripts

|                                            |                                                                                                       |
| ------------------------------------------ | ----------------------------------------------------------------------------------------------------- |
| `pnpm dev` / `pnpm build` / `pnpm preview` | Vite (preview en :4173, con el mismo proxy)                                                           |
| `pnpm lint`                                | ESLint (incluye `i18next/no-literal-string`: ningún texto visible hardcodeado)                        |
| `pnpm format` / `format:check`             | Prettier (+ orden de clases de Tailwind)                                                              |
| `pnpm typecheck`                           | `tsc -b`                                                                                              |
| `pnpm test`                                | Vitest + Testing Library + msw: pantallas, claves i18n, theme (AA y sin colores en componentes), Intl |
| `pnpm e2e`                                 | Playwright (ver abajo)                                                                                |
| `pnpm api:gen`                             | exporta el OpenAPI del backend (`python -m app.export_openapi`) y genera `src/api/schema.d.ts`        |
| `pnpm api:check`                           | `api:gen` + falla si cambió algo (lo corre el CI)                                                     |

Después de cambiar un endpoint del backend: `pnpm api:gen` y commitear `src/api/`.

## Reglas

- **Textos:** siempre `t("namespace.clave")` con la clave en `src/locales/es.json` **y**
  `en.json` (un test compara las claves y los parámetros).
- **Errores de la API:** mostrar `error.message` (ya viene localizado). Decidir por `code` solo lo
  que cambia la pantalla (`UI_ERROR_CODES` en `src/api/client.ts`).
- **Colores:** solo clases que salen de los tokens (`bg-primary`, `text-muted-foreground`…),
  nunca hex ni la paleta de Tailwind (un test lo controla). Para agregar un color: el token en
  `tokens.json`, el mapeo en `index.css` y, si es un par texto/fondo, agregarlo en `contrast`
  (el test exige AA).
- **Mobile-first:** objetivos táctiles ≥ 44 px (`min-h-11`), la navegación en un menú en el
  celular y nada que dependa de hover.
- **Fechas, números y moneda:** `src/lib/format.ts` con el `FormatContext` de
  `useTenantFormat(tenant)` (dentro de un negocio: `es-SV`, zona del negocio) o `useAdminFormat()`
  (admin: idioma del usuario, zona del navegador).
- **Permisos en la UI:** `src/lib/permissions.ts` replica los grupos y reglas del backend para
  ocultar lo que no se puede hacer. El backend decide igual: si responde 403 o 409, se muestra su
  `message`.
- **Links de un solo uso** (invitación, activación, reset): siempre con `OneTimeLinkDialog`. Al
  cerrarlo, el link se descarta.

## e2e (Playwright)

Contra el stack local: `compose.dev.yml` (la api) + el build de la console servido con
`vite preview`. En cada corrida, el setup crea con la CLI un superadmin y dos negocios, y el owner
del primero acepta su invitación (datos nuevos cada vez: `e2e/.state.json`).

```bash
docker compose -f ../compose.dev.yml up -d --build --wait api
pnpm exec playwright install chromium   # una vez
pnpm e2e                                # proyectos "mobile" (Pixel 7) y "desktop"
```

Con otros puertos o proyecto de compose: `DECO_API_PORT=18000 COMPOSE_PROJECT_NAME=otro pnpm e2e`.
En GitHub corre en `.github/workflows/e2e.yml` (PRs a test/main y a mano); no frena los deploys.

## Imagen

`web/Dockerfile`: build con `node:24.22.3-alpine` → `caddy:2.11.9-alpine` sirviendo `dist/` en
`/console/` (`web/Caddyfile`). Tiene fallback SPA, cache larga para `/console/assets/*` (con hash)
y `no-cache` para el resto. La construye `infra/scripts/build-images.sh`
(`ghcr.io/nybblex/deco-web:<sha>`).
