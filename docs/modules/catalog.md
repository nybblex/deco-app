# Módulo `catalog`

El catálogo de alquiler de cada negocio: categorías, items (con stock y, si hace falta, unidades
individuales), etiquetas libres (colores, estilos y temáticas), relaciones entre items y packs. Lo
usan después el cotizador y la disponibilidad.

- **Entrega C1**: modelo de datos (migración 0005), servicio, API, seed de ejemplo y tests.
- **Entrega C2**: fotos de items y packs (migración 0006): subida firmada directa al bucket,
  procesamiento en Hatchet y lectura con URLs firmadas. Ver "Fotos".
- **Entrega C3**: pantallas en la console (`web/src/features/catalog/`). Ver "Console (C3)".

Código:
- `backend/app/modules/catalog/`:
  - `models.py` (mapeo; la migración es la fuente de verdad).
  - `service.py`: API pública del módulo. Todo recibe el `TenantContext` del endpoint.
  - `tags.py`: normalización y resolución de etiquetas por nombre.
  - `schemas.py` (entrada y salida, tipadas para el OpenAPI) y `api.py` (endpoints).
  - `seed_demo.py`: catálogo de ejemplo (CLI `seed-demo-catalog`).
  - `images.py` (fotos: subida, confirmación, orden, lectura), `image_processing.py` (Pillow) e
    `image_jobs.py` (lo que corre el worker).
- `backend/app/core/storage.py`: `MediaStorage` (S3 y en memoria) y la firma de URLs.
- `backend/app/workers/catalog_images.py`: tareas de Hatchet.
- `backend/migrations/versions/0005_catalog.py` y `0006_catalog_images.py`.
- Tests: `backend/tests/catalog/`.

## Decisiones de negocio

- **Precio de alquiler por evento** (fijo, no por día), en la moneda del negocio. Armado y
  logística los suma el cotizador después.
- **Código interno opcional** en items y packs, único por negocio si está (sin distinguir
  mayúsculas: `citext`). Dos negocios pueden usar el mismo código.
- **Colores, estilos y temáticas son etiquetas libres por negocio**: se crean al escribirlas, con
  autocompletado. "Rosa", "rosa" y "rósa" son la misma etiqueta. Se pueden renombrar y unir.
- Un **item** es un tipo de elemento con cantidad en stock (ej. "Esfera metálica rosa 40 cm", 12
  unidades). Opcionalmente, por item, se rastrean **unidades individuales** (piezas caras o
  delicadas).
- **Relaciones** entre items: "va bien con" (`goes_with`, simétrica), "requiere" (`requires`,
  dirigida: A requiere B) y "sustituible por" (`substitutes`, dirigida: A se puede sustituir por B).
- **Pack:** conjunto fijo de items con cantidades y precio propio.

## Modelo de datos (schema `catalog`, migración 0005)

Todas las tablas son por negocio: `tenant_id` con default `platform.current_tenant_id()`, RLS
forzado y la policy `tenant_isolation`. Además:

- **FKs compuestas** `(tenant_id, x_id) → (tenant_id, id)` entre tablas del catálogo, con
  `UNIQUE (tenant_id, id)` en las referenciadas. Una fila no puede apuntar a algo de otro negocio:
  lo rechaza la base aunque el servicio se equivoque (y aunque se escriba como superusuario).
- `updated_at` por trigger (`platform.set_updated_at`) en categories, tags, items, item_units y
  packs.
- Montos en `numeric(12,2)` con CHECK ≥ 0.
- Sin extensiones nuevas: la búsqueda es por `ILIKE`. Trigram queda para cuando el volumen lo pida.

| Tabla | Columnas y reglas |
|---|---|
| `categories` | `parent_id` NULL (FK compuesta a sí misma; RESTRICT), `name`, `position`, `archived_at`. Nombre único entre hermanas sin distinguir mayúsculas: índice único sobre `(tenant_id, coalesce(parent_id, uuid cero), lower(name))`. CHECK `parent_id <> id`. |
| `tags` | `kind` (`color`, `style`, `theme`, `tag`), `name` (como lo escribió el usuario), `normalized_name` (lo calcula el servicio). UNIQUE `(tenant_id, kind, normalized_name)`. |
| `items` | `code` citext NULL (índice único parcial `(tenant_id, code) WHERE code IS NOT NULL`), `name`, `description`, `category_id` (FK compuesta, RESTRICT), `size_label`, `material`, `weight_kg` numeric(8,2), `length_cm`/`width_cm`/`height_cm` numeric(8,1), `stock_quantity` ≥ 0, `track_units`, `rental_price` numeric(12,2), `replacement_cost`, `setup_minutes` ≥ 0, `notes`, `status` (`active`, `archived`), `created_by`. |
| `item_tags` | PK `(tenant_id, item_id, tag_id)`; FKs compuestas con CASCADE. |
| `item_units` | `item_id` (CASCADE), `code` citext (único por item), `status` (`available`, `maintenance`, `retired`), `notes`. |
| `item_relations` | PK `(tenant_id, item_id, related_item_id, kind)`; `kind` (`goes_with`, `requires`, `substitutes`), `note`. CHECK `item_id <> related_item_id`. `goes_with` se guarda en las dos direcciones. |
| `packs` | `code` (como items), `name`, `description`, `price` numeric(12,2), `status`, `created_by`. |
| `pack_items` | PK `(tenant_id, pack_id, item_id)`; `quantity` > 0. Pack CASCADE; item **RESTRICT**: no se puede borrar un item que está en un pack. |
| `pack_tags` | Igual que `item_tags`, para packs. |

Las listas de la migración (tipos de etiqueta, estados y tipos de relación) quedan congeladas en
ella. El servicio tiene las mismas y un test verifica que coincidan.

## Reglas del servicio

### Permisos

- Leer el catálogo: `ANY_MEMBER` (incluye seller y logistics).
- Crear, editar, archivar y borrar: `MANAGE` (manager, owner, broker, y admin o superadmin por rol
  de plataforma).
- Un negocio sin acceso da 404 `platform.tenant_not_found`, como el resto de `/api/tenants/{slug}`.
- Un id de otro negocio da el 404 del recurso (RLS no lo deja ver).

### Montos

- Entran y salen como **string decimal** (`"25.00"`), nunca como float. El schema exige
  `^\d{1,10}(\.\d{1,2})?$`: un JSON number en un monto da 422.
- Salen con dos decimales y con la moneda del negocio (`currency`) en cada item y pack.
- Medidas y peso aceptan número o string y salen como string (`"40.5"`).

### Etiquetas (`tags.py`)

- `normalized_name`: minúsculas (`casefold`), sin acentos (NFKD sin marcas combinantes) y con los
  espacios colapsados. `name` guarda lo que escribió el usuario, con los espacios colapsados. Hasta
  60 caracteres (400 `catalog.tag_name_invalid`).
- Items y packs reciben etiquetas **por nombre, agrupadas por tipo**:
  `{"colors": [...], "styles": [...], "themes": [...], "tags": [...]}`. El servicio normaliza,
  reutiliza las existentes y crea las que faltan (`INSERT ... ON CONFLICT DO NOTHING`, así dos altas
  simultáneas no chocan).
- En un PATCH, un grupo que no se manda no se toca; `[]` lo vacía.
- **Renombrar** revalida contra las otras del mismo tipo: si choca, 409 `catalog.tag_name_taken`.
  Cambiar solo mayúsculas o acentos de la misma etiqueta vale.
- **Unir** (`merge`): mueve todas las asociaciones de items y packs a la etiqueta destino sin
  duplicar y borra la origen. Solo entre etiquetas del mismo tipo.
- **Borrar** una etiqueta en uso: 409 `catalog.tag_in_use` con `count`, salvo `?force=true`, que la
  quita de los items y packs.
- **Autocompletado:** ordena por uso (items + packs), después por nombre. `q` se compara contra el
  nombre normalizado, así que "rósa" encuentra "Rosa".

### Categorías

- Árbol sin ciclos. Al mover, se valida que el nuevo padre no sea la categoría ni una de sus
  descendientes (409 `catalog.category_cycle`). Los movimientos y borrados de un negocio se
  serializan con un advisory lock de la transacción, para que dos movimientos simultáneos no
  armen un ciclo.
- Al crear o mover sin posición, va al final entre sus hermanas.
- El filtro de items por categoría incluye todas las subcategorías (CTE recursiva).
- Archivar una categoría no toca sus items.
- No se borra una categoría con subcategorías o items, de cualquier estado: 409
  `catalog.category_not_empty` con `children` e `items`.

### Stock y unidades

- Sin `track_units`, `stock_quantity` se edita a mano.
- Con `track_units = true`, el servicio mantiene `stock_quantity` = unidades no `retired` (las de
  `maintenance` cuentan). No se puede setear a mano: 400 `catalog.stock_managed_by_units`.
- Al pasar de `true` a `false`, se conserva el número actual. En el mismo PATCH se puede fijar un
  stock nuevo.
- Al pasar de `false` a `true`:
  - Si el item ya tenía unidades (de antes), el stock vuelve a ser el de las unidades.
  - Si no tenía, queda en 0 y la respuesta trae el aviso `catalog.warning.stock_reset_no_units`.
- Toda operación sobre unidades bloquea el item (`FOR UPDATE`), así que dos altas simultáneas no
  pierden stock. Hay un test que lo prueba.
- La API de unidades solo existe con `track_units`: si no, 409 `catalog.units_not_tracked`.

### Items

- Los archivados no aparecen en los listados: `status=active` por defecto, con `archived` y `all`
  como opciones.
- El estado se cambia con `archive` y `unarchive`, no con el PATCH.
- Archivar un item que está en un pack activo se permite. La respuesta trae en `warnings` el aviso
  `catalog.warning.item_in_active_packs`, con los packs (`names`, `pack_ids`).
- Los avisos (`warnings`) son `{code, message, params}`, con `message` en el idioma del usuario.
  Solo aparecen en respuestas de escritura; en un GET la lista viene vacía.

### Packs

- No puede tener 0 items (400 `catalog.pack_empty`) ni el mismo item dos veces (400
  `catalog.pack_duplicate_item`: para eso está la cantidad).
- No acepta items archivados al crear o editar: 409 `catalog.pack_archived_items` con sus nombres.
  Tampoco se puede desarchivar un pack que tiene items archivados.
- Mientras se arma el pack, bloquea sus items (`FOR SHARE`), para que nadie los archive en el medio.
- `items_rental_total`: lo que costarían los items sueltos (Σ `rental_price` × cantidad), como
  referencia para fijar el precio del pack.

### Edición en lote

- `PATCH /items/bulk` `{item_ids, set: {category_id?, status?, rental_price?, add_tags?, remove_tags?}}`.
- Es atómica: bloquea los items y, si un id no existe o es de otro negocio, responde 404
  `catalog.items_not_found` (con `count`) sin cambiar nada.
- Acepta entre 1 y 500 ids (si no, 422). Los repetidos cuentan una vez.
- `category_id: null` quita la categoría. `remove_tags` solo quita etiquetas que existen.

### Para otros módulos

Reservas (`docs/modules/bookings.md`) lee y bloquea el catálogo solo por estas funciones de
`service.py`, que corren en la transacción del que llama:
- `item_snapshots(s, tenant_id, ids, lock=None|"update"|"key_share")` y `pack_snapshots(...)`
  (con sus componentes): datos mínimos (nombre, código, estado, stock, precio). Los bloqueos van
  siempre en orden de id.
- `ids_by_code(s, tenant_id, "item"|"pack", códigos)` e `item_ids_in_category(s, tenant_id, id)`
  (con subcategorías).

### Auditoría

En el audit del negocio (`platform.audit_log`, Configuración › Actividad en la console), con
`actor_platform_role` cuando la acción se hizo por rol de plataforma:

- `catalog.item_created`, `item_updated` (con `fields`), `item_archived` e `item_unarchived`.
- `catalog.pack_created`, `pack_updated`, `pack_archived` y `pack_unarchived`.
- `catalog.category_created`, `category_updated`, `category_archived`, `category_unarchived` y
  `category_deleted`.
- `catalog.tag_renamed`, `tag_merged` y `tag_deleted`.
- `catalog.unit_created`, `unit_updated` y `unit_deleted`.
- `catalog.relation_added` y `relation_removed`.
- `catalog.bulk_updated` (con `count`, `item_ids` y `fields`).
- `catalog.image_added` (al confirmar la subida), `image_updated` (texto alternativo),
  `image_deleted` e `images_reordered` (con el orden nuevo).
- `catalog.demo_seeded` (el seed, sin actor).

La console tiene la traducción de cada acción (`audit.action.catalog.*`).

## API (`/api/tenants/{slug}/catalog/...`)

| Endpoint | Rol | Qué hace |
|---|---|---|
| `GET /categories` | miembro | Árbol completo (archivadas incluidas) con `item_count` (items activos) y `total_item_count` (con subcategorías). |
| `POST /categories` `{name, parent_id?, position?}` | MANAGE | Crea. |
| `PATCH /categories/{id}` `{name?, parent_id?, position?, archived?}` | MANAGE | Renombra, mueve (`parent_id: null` = raíz), reordena o archiva. |
| `DELETE /categories/{id}` | MANAGE | Solo vacía. |
| `GET /tags?kind=&q=&limit=` | miembro | Autocompletado, ordenado por uso. |
| `PATCH /tags/{id}` `{name}` | MANAGE | Renombra. |
| `POST /tags/{id}/merge` `{into_tag_id}` | MANAGE | Une en la de destino y la devuelve. |
| `DELETE /tags/{id}?force=` | MANAGE | Borra. |
| `GET /items` | miembro | Ver los filtros abajo. Devuelve `{items, total, limit, offset}`. |
| `POST /items` | MANAGE | Crea con etiquetas por nombre. |
| `GET /items/{id}` | miembro | Detalle: etiquetas por tipo, unidades (con `track_units`), relaciones y packs donde aparece. |
| `PATCH /items/{id}` | MANAGE | Solo los campos enviados. |
| `POST /items/{id}/archive`, `/unarchive` | MANAGE | Cambia el estado, con `warnings`. |
| `PATCH /items/bulk` | MANAGE | Edición en lote. |
| `GET/POST /items/{id}/units`, `PATCH/DELETE /items/{id}/units/{unit_id}` | miembro / MANAGE | Unidades (solo con `track_units`). |
| `POST /items/{id}/relations` `{related_item_id, kind, note?}` | MANAGE | Crea la relación (409 si ya existe; 400 consigo mismo). |
| `DELETE /items/{id}/relations/{related_item_id}/{kind}` | MANAGE | La quita (`goes_with`: las dos filas). |
| `GET /packs` | miembro | Búsqueda (`q`), estado, etiquetas y paginado. Cada pack con sus items e `items_rental_total`. |
| `POST /packs`, `GET/PATCH /packs/{id}` | MANAGE / miembro | `items` en el PATCH reemplaza la lista completa. |
| `POST /packs/{id}/archive`, `/unarchive` | MANAGE | Cambia el estado. |
| `.../images` (items y packs) | miembro / MANAGE | Fotos: ver "Fotos". |

Filtros de `GET /items`:
- `q`: busca en nombre, código y descripción.
- `category_id`: incluye las subcategorías.
- `tags`: ids, repetible, con `tags_mode=any|all`.
- `status`: `active` (default), `archived` o `all`.
- `track_units`.
- `sort`: `name` (default), `updated_at`, `rental_price` o `stock_quantity`, con `-` para
  descendente.
- `limit` (1 a 200, default 50) y `offset`.

En el detalle de un item:
- `relations.outgoing`: este item → otro. `goes_with` aparece acá, porque se guarda en las dos
  direcciones.
- `relations.incoming`: otro → este item, solo `requires` y `substitutes`.

Las respuestas son modelos Pydantic (`schemas.py`): el cliente de la console (`pnpm api:gen`) los
tipa.

## Fotos

Fotos de **items y packs**, hasta **20** por cada uno. Decisiones (entrega C2):

- **Un bucket por ambiente**, privados: `autoflex-deco-media` (prod) y `autoflex-deco-media-test`
  (test), cada uno con su key de Spaces (las grants son por bucket: test no puede tocar las fotos
  de prod). Infra: `infra/terraform/main/media.tf` y "Paso 9" de `infra/README.md`.
- **La subida va directo del navegador al bucket** con un PUT firmado; la API nunca recibe el
  archivo. Después el cliente confirma y un worker de Hatchet procesa la foto.
- **Variantes WebP** `thumb` (lado mayor 320 px), `medium` (1024) y `large` (2048), sin agrandar
  nunca. Se guarda el original (no se expone).
- **Lectura con URLs firmadas.** La vidriera pública decidirá más adelante si usa CDN.

### Modelo (`catalog.images`, migración 0006)

| Columna | |
|---|---|
| `item_id` / `pack_id` | Exactamente uno (CHECK `images_one_owner`). FKs compuestas `(tenant_id, x_id)` con CASCADE. |
| `storage_key` | Prefijo de los objetos: `t/{tenant_id}/{items\|packs}/{owner_id}/{id}/`. Un CHECK exige ese formato (una fila no puede apuntar a objetos de otro negocio). Adentro: `original`, `thumb.webp`, `medium.webp`, `large.webp`. |
| `status` | `pending` → `processing` → `ready` o `failed` (con `error_code`, una clave i18n). |
| `content_type`, `size_bytes` | Lo que declaró el cliente (se verifica con un HEAD al confirmar). |
| `original_filename` | El nombre del archivo, para mostrarlo en la subida. |
| `width`, `height` | Del original, ya orientado (obligatorias en `ready`). |
| `variants` | jsonb: por variante `{key, width, height, bytes}`. |
| `position`, `alt_text`, `created_by`, timestamps | La **portada** es la `ready` de menor `position` (no hay columna aparte). |

RLS forzado, como el resto del catálogo.

### Flujo

1. `POST /items/{id}/images` (o `/packs/{id}/images`) con `{filename, content_type, size_bytes}`.
   Valida el tipo (`image/jpeg`, `png`, `webp`, `heic`, `heif`; si no, 400
   `catalog.image_type_not_allowed`), el tamaño (hasta 15 MB; si no, 413 `catalog.image_too_big`) y
   el tope (409 `catalog.images_limit`; las `failed` no cuentan). Crea la fila `pending` y devuelve
   `{image_id, upload_url, headers, expires_at}`: un PUT firmado de 15 minutos con `Content-Type`
   fijo (los `headers` se mandan tal cual).
2. El navegador sube el archivo con ese PUT, directo al bucket (CORS).
3. `POST .../images/{image_id}/complete` hace HEAD del objeto. Si no está, 409
   `catalog.image_upload_missing`; si el tamaño o el tipo no coinciden, 409
   `catalog.image_upload_mismatch` y borra el objeto. En los dos casos sigue `pending` y se puede
   volver a subir. Si está bien, pasa a `processing` y encola `catalog-image-process`. Es
   idempotente: con la foto ya en `processing`, `ready` o `failed`, devuelve el estado sin encolar
   de nuevo. Si Hatchet no está disponible, 503 `catalog.images_unavailable` y queda `pending`.
4. El worker la procesa (abajo) y la deja `ready` o `failed`. El cliente sigue el estado con
   `GET .../images`.

Sin `MEDIA_S3_*` configuradas, subir da 503 `catalog.images_unavailable`; el resto del catálogo
anda igual.

### Lectura

- `GET /items/{id}` y `GET /packs/{id}`: `images`, las `ready` en orden (la primera es la portada),
  con `variants.{thumb,medium,large}.{url, width, height, bytes}`.
- `GET /items` y `GET /packs`: `cover`, solo la portada en `thumb` (o `null`).
- `GET .../images`: todas, en cualquier estado (para la pantalla de subida).
- **URLs estables dentro de la hora.** Se firman con la hora redondeada y 2 horas de validez: todas
  las firmas de la misma hora dan la misma URL (el navegador cachea) y vencen entre 1 y 2 horas
  después (`urls_expire_at`). La firma (SigV4) se calcula en `core/storage.py` sin red; un test la
  compara con la de botocore.

### Orden, texto y borrado

- `PATCH .../images/{image_id}` `{alt_text?, position?}`: `position` es el lugar en la lista
  (desde 0; más allá del final = última) y las demás se corren.
- `PUT .../images/order` `{image_ids}`: todas las fotos (cualquier estado), en el orden nuevo. Si
  falta, sobra o se repite alguna: 409 `catalog.images_order_mismatch`.
- `DELETE .../images/{image_id}`: borra la fila (las posiciones se corren) y encola
  `catalog-image-delete` para los objetos. Si no se puede encolar, los borra el cleanup.

Cambios de fotos de un mismo item o pack se serializan con un bloqueo de su fila (el tope de 20
aguanta subidas simultáneas; hay test).

### Worker (Hatchet)

En el mismo worker que `deco-ping` (`python -m app.workers.main`), con el contexto del negocio (RLS):

- **`catalog-image-process`** `{tenant_id, image_id}`:
  1. Baja el original.
  2. Lo abre con Pillow (más `pillow-heif` para HEIC) y verifica el formato real. Si no es una imagen
     soportada (`catalog.image_invalid`) o no es del tipo declarado
     (`catalog.image_format_mismatch`), la deja `failed`.
  3. Antes de decodificar, chequea el límite de 50 MP (bombas de descompresión:
     `catalog.image_too_large`). Los JPEG se decodifican directo a escala reducida si alcanza para
     la variante más grande.
  4. Aplica la orientación EXIF y descarta los metadatos (EXIF con GPS, XMP). Si trae un perfil ICC
     RGB, convierte a sRGB antes de descartarlo.
  5. Genera las variantes WebP, las sube y guarda dimensiones y variantes en `ready`.

  Una imagen inválida termina en `failed` **sin reintento**. Errores transitorios (bucket, red,
  base): 3 reintentos con backoff. Si falla el último, queda `failed`
  (`catalog.image_processing_failed`). Otros límites:
  - `execution_timeout` de 2 minutos;
  - `concurrency=2` en todo el sistema (el droplet tiene 1 vCPU), y el decode corre en un thread;
  - idempotente (una `ready` no se reprocesa; las claves son siempre las mismas);
  - si borran la foto mientras se procesa, borra lo que subió.
- **`catalog-image-delete`** `{tenant_id, prefix}`: borra los objetos de una foto. Solo acepta
  prefijos del negocio (`t/{tenant_id}/...`).
- **`catalog-images-cleanup`** (cron diario, 07:00 UTC):
  - borra las `pending` de más de 24 h y sus objetos;
  - pasa a `failed` las `processing` sin novedades hace más de 1 h;
  - borra los objetos bajo `t/` que no tienen fila (o cuyo negocio ya no está) y tienen más de
    24 h. Lo reciente no se toca.

### Local

`compose.dev.yml` trae S3 local (moto) con el bucket `deco-media-dev` y Hatchet Lite (profile
`hatchet`). Ver "Stack local" en `backend/README.md`.

## Console (C3)

Pensada para quien carga el catálogo desde el celular: todo anda desde 360 px, con lenguaje del
rubro ("Elemento", "Precio por evento", "Costo de reposición", "Va bien con", "Requiere", "Se puede
reemplazar por"). Los mensajes de error del backend en español también dicen "elemento".

| Ruta (`/console/{slug}/catalog...`) | Pantalla |
|---|---|
| `/` | Elementos: tarjetas (2 columnas en el celular, 4-5 en desktop) o tabla con columnas ordenables (la vista se recuerda en el navegador). |
| `/items/new`, `/items/{id}` | Ficha del elemento (la misma para crear y editar). |
| `/packs`, `/packs/new`, `/packs/{id}` | Packs. |
| `/categories`, `/tags` | Árbol de categorías y etiquetas por tipo. |

- **Permisos:** seller y logistics ven todo en modo lectura (sin crear, editar, archivar ni
  seleccionar). Si entran a `/new`, vuelven al listado.
- **Filtros en la URL:** búsqueda (debounce de 300 ms), categoría (incluye subcategorías),
  etiquetas por tipo con "cualquiera/todas", estado, "con unidades individuales", orden y página
  (`?q=&cat=&tags=&mode=all&status=&units=1&sort=&page=`). Solo van los valores distintos del
  default. Atrás y adelante funcionan, y un link se puede compartir.
- **Paginado:** "Cargar más" de a 40 (en el celular también carga solo al llegar al final). Con
  `page=3` en la URL se cargan las 3 páginas.
- **Edición en lote:** "Seleccionar" + checkboxes (tarjetas o tabla) y "todos los de esta página";
  barra fija abajo con cambiar categoría, cambiar precio, agregar o quitar etiquetas y archivar.
  Cada acción confirma con la cantidad.
- **Ficha:** un formulario por secciones con barra de guardar fija abajo, aviso al salir con
  cambios sin guardar y los `warnings` de la API como avisos. Archivar avisa antes si está en packs
  activos. "Duplicar" crea una copia sin código, fotos, unidades ni relaciones, y la abre.
- **Montos:** strings de punta a punta (sin floats), con el separador decimal del idioma-país del
  negocio; la suma de un pack se calcula en centavos.
- **Fotos:** arrastrar o "Agregar fotos" (`accept="image/*"`: en el celular ofrece cámara y
  galería). Tipo y 15 MB se validan antes de pedir la URL. Hasta 3 subidas en paralelo, cada una
  con su tarjeta: subiendo con % → procesando → lista, o error con "Reintentar" (reusa la URL si
  sigue vigente; si no, borra la foto pendiente y pide otra). Mientras haya fotos procesando, se
  consulta `GET .../images` cada 2 s durante hasta 3 minutos. Reordenar arrastrando (dnd-kit:
  mouse, touch con pulsación corta y teclado), "Usar como portada", texto alternativo y borrar.
  En un elemento o pack nuevo, las fotos elegidas esperan y se suben solas después del primer
  guardado. Las subidas siguen si se cambia de pantalla dentro del catálogo.
- **Etiquetas:** chips con autocompletado ordenado por uso. Lo escrito se normaliza igual que en
  el backend: si ya existe ("rósa" → "Rosa") se usa la existente; si no, "Crear «…»".
- **Query keys:** todo bajo `["tenant", slug, "catalog", ...]`. Editar un elemento refresca su
  ficha, los listados y los packs; categorías y etiquetas cuando cambian sus conteos.

## Datos de ejemplo

`python -m app.cli seed-demo-catalog --tenant demo [--force]` crea:
- 10 categorías: 6 raíces y 4 subcategorías.
- 33 items del rubro con etiquetas de color, estilo y temática: arcos, esferas metálicas de varios
  colores y tamaños, neones, números, pedestales, jarrones, alfombras, cilindros, mesas y telas.
- 2 items con unidades individuales (pedestal de mármol y neón).
- 8 relaciones y 3 packs.

Precios en USD, verosímiles para El Salvador.

- **Idempotente:** crea solo lo que falta (categorías por nombre y nivel; items y packs por código;
  relaciones y unidades si no existen) y nunca pisa lo que se editó.
- Todo en una transacción. Deja una fila `catalog.demo_seeded` en el audit si creó algo.
- **Se niega** si el negocio no es `demo`, salvo con `--force`.

En test (desde `/srv/deco` en el droplet de test, con la imagen del release actual):

```bash
docker compose --env-file .env --env-file release.env run --rm api \
  python -m app.cli seed-demo-catalog --tenant demo
```

Se puede correr de nuevo sin problema: la segunda vez dice
`Demo catalog for tenant demo is already complete: nothing to do`.
