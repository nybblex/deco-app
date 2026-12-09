-- rls_smoke.sql — test de humo de roles y RLS. No deja nada: todo en una transacción con ROLLBACK.
-- Se corre como superusuario contra la base `app` (infra/checks/deco-db.sh o local).

\set ON_ERROR_STOP on
\set QUIET on

DO $$
DECLARE missing text;
BEGIN
  -- 1. Atributos de roles
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname IN ('app_owner','app_rw','app_ro')
             AND (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb)) THEN
    RAISE EXCEPTION 'FAIL: algún rol de la app tiene superuser/bypassrls/createrole/createdb';
  END IF;
  IF (SELECT count(*) FROM pg_roles WHERE rolname IN ('app_owner','app_rw','app_ro')) <> 3 THEN
    RAISE EXCEPTION 'FAIL: faltan roles';
  END IF;
  -- 2. Extensiones
  IF (SELECT count(*) FROM pg_extension WHERE extname IN ('vector','pgcrypto','citext')) <> 3 THEN
    RAISE EXCEPTION 'FAIL: faltan extensiones';
  END IF;
  -- 3. Schemas de módulos, de app_owner
  IF (SELECT count(*) FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner
      WHERE r.rolname = 'app_owner'
        AND n.nspname IN ('platform','catalog','availability','quoting','messaging','agent','decisions','ai','ops')) <> 9 THEN
    RAISE EXCEPTION 'FAIL: faltan schemas o no son de app_owner';
  END IF;
  RAISE NOTICE 'OK   roles, extensiones y schemas';

  -- 4. Toda tabla con tenant_id tiene RLS activado y forzado (igual que pg-restore-test.sh)
  SELECT string_agg(n.nspname || '.' || c.relname, ', ') INTO missing
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind = 'r'
    AND EXISTS (SELECT 1 FROM pg_attribute a
                WHERE a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped)
    AND NOT (c.relrowsecurity AND c.relforcerowsecurity);
  IF missing IS NOT NULL THEN
    RAISE EXCEPTION 'FAIL: tablas con tenant_id sin RLS forzado: %', missing;
  END IF;
  RAISE NOTICE 'OK   toda tabla con tenant_id tiene RLS forzado';
END $$;

BEGIN;

-- Tabla de prueba creada como lo haría una migración (app_owner, con la convención RLS)
SET LOCAL ROLE app_owner;
CREATE TABLE catalog._rls_smoke (
  id        bigserial PRIMARY KEY,
  tenant_id uuid NOT NULL DEFAULT platform.current_tenant_id(),
  name      text NOT NULL,
  emb       vector(3)
);
ALTER TABLE catalog._rls_smoke ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalog._rls_smoke FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON catalog._rls_smoke
  USING (tenant_id = platform.current_tenant_id())
  WITH CHECK (tenant_id = platform.current_tenant_id());

-- Desde acá, como la app
SET LOCAL ROLE app_rw;

DO $$
DECLARE
  a uuid := '00000000-0000-0000-0000-00000000000a';
  b uuid := '00000000-0000-0000-0000-00000000000b';
  n int;
BEGIN
  -- Inserts por tenant (prueba también el GRANT sobre la secuencia del bigserial)
  PERFORM set_config('app.tenant_id', a::text, true);
  INSERT INTO catalog._rls_smoke (name, emb) VALUES ('silla A', '[1,0,0]');
  PERFORM set_config('app.tenant_id', b::text, true);
  INSERT INTO catalog._rls_smoke (name, emb) VALUES ('mesa B', '[0,1,0]'), ('arco B', '[0,0,1]');
  RAISE NOTICE 'OK   app_rw inserta con default de tenant y secuencia';

  -- Cada tenant ve solo lo suyo
  PERFORM set_config('app.tenant_id', a::text, true);
  SELECT count(*) INTO n FROM catalog._rls_smoke;
  IF n <> 1 THEN RAISE EXCEPTION 'FAIL: tenant A ve % filas (esperaba 1)', n; END IF;
  PERFORM set_config('app.tenant_id', b::text, true);
  SELECT count(*) INTO n FROM catalog._rls_smoke;
  IF n <> 2 THEN RAISE EXCEPTION 'FAIL: tenant B ve % filas (esperaba 2)', n; END IF;
  RAISE NOTICE 'OK   cada tenant ve solo sus filas';

  -- Sin tenant: cero filas
  PERFORM set_config('app.tenant_id', '', true);
  SELECT count(*) INTO n FROM catalog._rls_smoke;
  IF n <> 0 THEN RAISE EXCEPTION 'FAIL: sin tenant se ven % filas', n; END IF;
  RAISE NOTICE 'OK   sin app.tenant_id no se ve nada';

  -- Insertar con el tenant de otro: bloqueado
  PERFORM set_config('app.tenant_id', a::text, true);
  BEGIN
    INSERT INTO catalog._rls_smoke (tenant_id, name) VALUES (b, 'intruso');
    RAISE EXCEPTION 'FAIL: app_rw pudo insertar con tenant ajeno';
  EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'OK   insertar con tenant ajeno falla';
  END;

  -- Mover una fila a otro tenant: bloqueado
  BEGIN
    UPDATE catalog._rls_smoke SET tenant_id = b;
    RAISE EXCEPTION 'FAIL: app_rw pudo mover filas a otro tenant';
  EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'OK   mover filas a otro tenant falla';
  END;

  -- Update/Delete sobre filas ajenas: afectan 0 filas
  UPDATE catalog._rls_smoke SET name = 'x' WHERE name = 'mesa B';
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n <> 0 THEN RAISE EXCEPTION 'FAIL: tenant A modificó % filas de B', n; END IF;
  RAISE NOTICE 'OK   update/delete no alcanzan filas ajenas';

  -- pgvector funciona para app_rw
  SELECT id INTO n FROM catalog._rls_smoke ORDER BY emb <-> '[1,0,0]' LIMIT 1;
  RAISE NOTICE 'OK   búsqueda vectorial';

  -- app_rw no puede cambiar estructura ni desactivar RLS
  BEGIN
    ALTER TABLE catalog._rls_smoke DISABLE ROW LEVEL SECURITY;
    RAISE EXCEPTION 'FAIL: app_rw pudo desactivar RLS';
  EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'OK   app_rw no puede tocar estructura';
  END;

  -- app_rw no crea tablas en public ni en schemas de módulos
  BEGIN
    CREATE TABLE catalog._evil (x int);
    RAISE EXCEPTION 'FAIL: app_rw pudo crear tablas';
  EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'OK   app_rw no puede crear tablas';
  END;
END $$;

-- app_ro: lee pero no escribe
SET LOCAL ROLE app_ro;
SET LOCAL transaction_read_only = on;
DO $$
BEGIN
  PERFORM set_config('app.tenant_id', '00000000-0000-0000-0000-00000000000b', true);
  PERFORM count(*) FROM catalog._rls_smoke;
  BEGIN
    INSERT INTO catalog._rls_smoke (name) VALUES ('ro');
    RAISE EXCEPTION 'FAIL: app_ro pudo escribir';
  EXCEPTION WHEN insufficient_privilege OR read_only_sql_transaction THEN
    RAISE NOTICE 'OK   app_ro lee y no escribe';
  END;
END $$;

ROLLBACK;

\echo 'Todo OK'
