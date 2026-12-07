-- init.sql — bootstrap de la base `app` de Deco Eventos, UNA vez por ambiente.
-- Solo lo que necesita superusuario: roles, contraseñas, dueño de la base y extensiones.
-- El resto del schema lo maneja Alembic. Idempotente: se puede correr N veces.
-- Lo corre infra/scripts/db-init.sh como superusuario (postgres). Las contraseñas
-- llegan por variables de entorno (no por línea de comandos):
--   APP_OWNER_PASSWORD, APP_RW_PASSWORD, APP_RO_PASSWORD
--
-- Roles:
--   app_owner  dueño de schemas y tablas. Solo lo usan las migraciones (Alembic).
--   app_rw     api y workers. NOBYPASSRLS y no es dueño de nada: RLS aplica siempre.
--   app_ro     lectura (reportes, debugging).

\set ON_ERROR_STOP on

\getenv app_owner_pw APP_OWNER_PASSWORD
\getenv app_rw_pw APP_RW_PASSWORD
\getenv app_ro_pw APP_RO_PASSWORD
\if :{?app_owner_pw}
\else
  DO $$ BEGIN RAISE EXCEPTION 'falta APP_OWNER_PASSWORD'; END $$;
\endif
\if :{?app_rw_pw}
\else
  DO $$ BEGIN RAISE EXCEPTION 'falta APP_RW_PASSWORD'; END $$;
\endif
\if :{?app_ro_pw}
\else
  DO $$ BEGIN RAISE EXCEPTION 'falta APP_RO_PASSWORD'; END $$;
\endif

-- ---------------------------------------------------------------- roles
SELECT format('CREATE ROLE %I LOGIN', r)
FROM unnest(ARRAY['app_owner', 'app_rw', 'app_ro']) AS r
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r)
\gexec

SELECT format('ALTER ROLE app_owner WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L', :'app_owner_pw') \gexec
SELECT format('ALTER ROLE app_rw    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L', :'app_rw_pw') \gexec
SELECT format('ALTER ROLE app_ro    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L', :'app_ro_pw') \gexec

-- Límites por rol (lección de neural: nada de sesiones colgadas "idle in transaction")
ALTER ROLE app_rw SET statement_timeout = '30s';
ALTER ROLE app_rw SET idle_in_transaction_session_timeout = '60s';
ALTER ROLE app_rw SET lock_timeout = '10s';
ALTER ROLE app_ro SET statement_timeout = '60s';
ALTER ROLE app_ro SET default_transaction_read_only = on;
ALTER ROLE app_owner SET lock_timeout = '15s';

-- ------------------------------------------------------------- database
ALTER DATABASE app OWNER TO app_owner;
REVOKE ALL ON DATABASE app FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE app TO app_owner, app_rw, app_ro;
ALTER DATABASE app SET timezone = 'UTC';

\connect app

-- ----------------------------------------------------------- extensions
-- Las crea el superusuario; quedan en public y las usan todos.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;

-- Nadie crea objetos en public.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO app_owner, app_rw, app_ro;

-- search_path común: los módulos se referencian con schema explícito (catalog.items),
-- public queda para los tipos de las extensiones (vector, citext).
ALTER ROLE app_owner IN DATABASE app SET search_path = public;
ALTER ROLE app_rw    IN DATABASE app SET search_path = public;
ALTER ROLE app_ro    IN DATABASE app SET search_path = public;

-- ----------------------------------------------------------------------
-- Todo lo demás (schemas por módulo, permisos, helper de tenant, tablas, RLS)
-- vive en las migraciones de Alembic (backend/migrations), que corren como app_owner.
