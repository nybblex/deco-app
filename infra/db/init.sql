-- init.sql — base `app` de Deco Eventos. Idempotente: se puede correr N veces.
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

-- -------------------------------------------------- schemas por módulo
SELECT format('CREATE SCHEMA IF NOT EXISTS %I AUTHORIZATION app_owner', s)
FROM unnest(ARRAY['platform','catalog','availability','quoting','messaging','agent','decisions','ai','ops']) AS s
\gexec

SELECT format($f$
  ALTER SCHEMA %1$I OWNER TO app_owner;
  GRANT USAGE ON SCHEMA %1$I TO app_rw, app_ro;
  GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA %1$I TO app_rw;
  GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA %1$I TO app_rw;
  GRANT SELECT ON ALL TABLES IN SCHEMA %1$I TO app_ro;
  ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA %1$I
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_rw;
  ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA %1$I
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO app_rw;
  ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA %1$I
    GRANT EXECUTE ON FUNCTIONS TO app_rw, app_ro;
  ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA %1$I
    GRANT SELECT ON TABLES TO app_ro;
$f$, s)
FROM unnest(ARRAY['platform','catalog','availability','quoting','messaging','agent','decisions','ai','ops']) AS s
\gexec

-- search_path común: los módulos se referencian con schema explícito (catalog.items),
-- public queda para los tipos de las extensiones (vector, citext).
ALTER ROLE app_owner IN DATABASE app SET search_path = public;
ALTER ROLE app_rw    IN DATABASE app SET search_path = public;
ALTER ROLE app_ro    IN DATABASE app SET search_path = public;

-- ------------------------------------------------------ helper de tenant
-- La app hace, por transacción: SELECT set_config('app.tenant_id', '<uuid>', true)
-- Sin tenant seteado devuelve NULL → las policies no matchean ninguna fila.
CREATE OR REPLACE FUNCTION platform.current_tenant_id() RETURNS uuid
LANGUAGE sql STABLE PARALLEL SAFE
AS $$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$;

ALTER FUNCTION platform.current_tenant_id() OWNER TO app_owner;
GRANT EXECUTE ON FUNCTION platform.current_tenant_id() TO app_rw, app_ro;

-- Convención para cada tabla de negocio (la aplican las migraciones):
--   tenant_id uuid NOT NULL DEFAULT platform.current_tenant_id()
--   ALTER TABLE ... ENABLE ROW LEVEL SECURITY;
--   ALTER TABLE ... FORCE ROW LEVEL SECURITY;
--   CREATE POLICY tenant_isolation ON ... USING (tenant_id = platform.current_tenant_id())
--                                        WITH CHECK (tenant_id = platform.current_tenant_id());
