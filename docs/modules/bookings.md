# Módulo `bookings`

Reservas de cada negocio: clientes, eventos con elementos y packs del catálogo (más líneas libres),
fechas de montaje, evento y retiro, disponibilidad de stock, seña y pagos.

- **Entrega R1**: modelo de datos (migración 0007), disponibilidad, servicio, API, cron de
  autocompletado, seed de ejemplo y tests.
- **Entrega R2**: pantallas en la console (`web/src/features/bookings/`). Ver "Console (R2)".
- **Entrega R3a**: logística por zona y horario, vencimiento de la cotización y tiempos por
  negocio (migración 0008). Ver "Logística (R3a)".
- **Entrega R3b**: cotización enviable al cliente: link público, PDF, aceptación, versión,
  renovación y "registrar seña y confirmar" (migración 0009). Ver "Cotización enviable (R3b)".

Código:
- `backend/app/modules/bookings/`:
  - `models.py` (mapeo; la migración es la fuente de verdad).
  - `service.py`: API pública del módulo (reservas, líneas, totales, transiciones, pagos,
    configuración, disponibilidad y calendario). Reexporta lo de clientes.
  - `availability.py`: el cálculo de disponibilidad (barrido de eventos).
  - `customers.py`: clientes y normalización de teléfonos.
  - `logistics.py`: zonas, franjas de recargo y el cálculo puro de las líneas de logística.
  - `quote.py`: link público, vista del cliente, aceptación, renovación, seña y confirmación, PDF.
  - `terms.py`: condiciones de la cotización (default, variables, bloques) y formato para el cliente.
  - `api_public.py` y `public/` (template Jinja `quote.html`, `unavailable.html` y las fuentes):
    `/q/{token}`.
  - `schemas.py` (entrada y salida, tipadas para el OpenAPI) y `api.py` (endpoints).
  - `seed_demo.py`: reservas de ejemplo (CLI `seed-demo-bookings`).
- `backend/app/workers/bookings.py`: cron `bookings-autocomplete` y el handler de
  `booking.quote_accepted`.
- `backend/migrations/versions/0007_bookings.py`, `0008_bookings_logistics.py` y
  `0009_bookings_quote_link.py`.
- Tests: `backend/tests/bookings/`.

## Decisiones de negocio

- Una **reserva** es un evento de un cliente: elementos y packs del catálogo, más líneas libres
  (flete, armado, descuento), con fechas de montaje, evento y retiro.
- **Ciclo de vida:** `draft` (borrador) → `quoted` (cotización enviada) → `confirmed` (el cliente
  aceptó) → `completed` (realizada). Desde `draft`, `quoted` o `confirmed` se puede cancelar
  (`cancelled`). De `confirmed` se puede volver a `quoted` (renegociar), y eso libera el stock.
- **Solo las `confirmed` bloquean stock.** Un borrador o una cotización muestran la disponibilidad
  y avisan de conflictos, pero no reservan nada.
- **Un elemento queda ocupado desde el inicio del montaje hasta el fin del retiro.**
- **Seña:** un porcentaje por negocio (50 % por defecto), sobre el total, editable en cada reserva.
  Que la seña se retenga al cancelar también es configurable (por defecto, sí) y queda registrado
  en la cancelación.
- **Pagos con registro manual:** monto, fecha, medio (transferencia, efectivo, tarjeta, otro), tipo
  (seña, saldo, otro, devolución) y nota. No hay pasarela.
- **Precio congelado:** al agregar un elemento o un pack, la línea copia su precio. Si después
  cambia el catálogo, las reservas existentes no cambian.
- Un **pack** en una reserva guarda una copia de sus componentes (elemento y cantidad). La
  disponibilidad usa esa copia, aunque el pack cambie después.

## Modelo de datos (schema `bookings`, migración 0007)

Schema nuevo, con los mismos permisos que los de 0001 (`grant_module_schema`). Todas las tablas
llevan `tenant_id` con RLS forzado (`tenant_isolation`) y las FKs son compuestas
`(tenant_id, x_id) → (tenant_id, id)`, también las que van al catálogo: una reserva nunca apunta a
un cliente, elemento o pack de otro negocio (lo rechaza la base). Instantes en `timestamptz`,
montos en `numeric(12,2)`, `updated_at` por trigger.

| Tabla | Qué guarda | Notas |
|---|---|---|
| `settings` | PK `tenant_id`: `deposit_percent` (50), `retain_deposit_on_cancel` (true), `next_number`; desde 0008 `quote_validity_days` (3), `setup_duration_minutes` (120), `teardown_duration_minutes` (30) | La fila se crea sola al primer uso. |
| `customers` | `name`, `phone`, `email` (citext), `notes`, `created_by` | Único parcial `(tenant_id, phone)`; índices por nombre (`lower`) y email. |
| `bookings` | `number`, `customer_id`, `title`, `status`, las 4 fechas, lugar, montos, seña, estado de confirmación y cancelación, `overbooking_forced`, `notes` | Detalle abajo. |
| `booking_lines` | `booking_id` (cascade), `position`, `kind`, `item_id`/`pack_id`, `description`, `quantity`, `unit_price`, `line_total` | FKs al catálogo con RESTRICT. |
| `booking_line_components` | `line_id` (cascade), `item_id`, `quantity` | La copia de los componentes de una línea `pack` (cantidad por pack). |
| `payments` | `booking_id` (RESTRICT), `kind`, `amount`, `paid_on` (date), `method`, `note`, `created_by` | |
| `booking_zones` (0008) | `name`, `sort_order`, `active`, `transport_out_price`, `transport_back_price`, `setup_price`, `teardown_price` | Nombre único por negocio sin distinguir mayúsculas (`lower(name)`); precios ≥ 0. |
| `booking_quote_links` (0009) | `booking_id`, `token`, `token_hash` (sha256, único), `created_by`, `revoked_at` | Uno activo por reserva (único parcial). Policy extra `link_by_token` (ver R3b). |
| `booking_acceptances` (0009) | `booking_id`, `quote_version`, `accepted_at`, `total`, `deposit_amount`, `terms_text`, `customer_name`, `ip`, `user_agent` | Histórico; única por `(booking_id, quote_version)`. |
| `booking_time_surcharges` (0008) | `name`, `start_time`, `end_time` (`time`, hora local), `active`, `transport_out_extra`, `transport_back_extra`, `setup_extra`, `teardown_extra` | CHECK `start_time <> end_time`; extras ≥ 0. |

`bookings`:
- `number`: correlativo por negocio (`UNIQUE (tenant_id, number)`), sale de `settings.next_number`
  con la fila bloqueada. Se muestra como `R-0001`.
- Fechas: `setup_start ≤ event_start < event_end ≤ pickup_end` (CHECK).
- Montos: `subtotal`, `discount_total` (positivo), `total`, con el CHECK
  `total = subtotal − discount_total ≥ 0`. `deposit_percent`, `deposit_amount` y `deposit_manual`
  (si la seña se fijó a mano). Los mantiene el servicio, nunca el cliente de la API.
- Estado: `confirmed_at` (obligatorio en `confirmed` y `completed`), `completed_at`,
  `cancelled_at` (presente si y solo si `cancelled`), `cancel_reason`, `deposit_retained`.
- Índices: `(tenant_id, setup_start, pickup_end)` para los solapamientos, `(tenant_id, status,
  setup_start)` y `(tenant_id, customer_id)`. Un GiST sobre `tstzrange` con `tenant_id` pediría
  `btree_gist` (otra extensión); a esta escala alcanza el btree.

`booking_lines`:
- CHECK de coherencia: `item` lleva solo `item_id`, `pack` solo `pack_id`, `custom`,
  `logistics` y `logistics_surcharge` ninguno.
- 0008: `logistics_concept` (presente si y solo si la línea es `logistics*`) y `edited` (una
  línea de logística cambiada a mano por MANAGE).
- `unit_price` negativo (descuento) solo en `custom`; `line_total = unit_price × quantity`.
- Un elemento o pack usado en una reserva no se puede borrar (RESTRICT): se archiva.

Las listas (estados, tipos de línea y de pago, medios) están en la migración y en el servicio; un
test verifica que coincidan.

## Logística (R3a)

Decisiones de Mariano (13 dic): cuatro conceptos (**transporte de ida**, **transporte de
vuelta**, **montaje** y **desmontaje**), cada uno con su precio **por zona**; **recargos por
horario** como montos fijos por franja y por concepto. Cada negocio carga sus zonas (el cliente
elige una de la lista); todavía sin geolocalización.

### Modelo (migración 0008, expand)

- `booking_zones` y `booking_time_surcharges` (arriba). Sin geometría: sumar geolocalización es
  una columna o tabla nueva que apunte a la zona, sin tocar el cálculo.
- `bookings.zone_id` (opcional, FK compuesta RESTRICT) y `bookings.quote_expires_at`.
- Tipos de línea nuevos `logistics` y `logistics_surcharge`, con `logistics_concept` ∈
  `transport_out | transport_back | setup | teardown`. Las líneas libres que ya existían siguen
  siendo `custom`: ese es el tipo "manual" del diseño (no se renombró para no romper la API ni la
  pantalla). La migración no toca ninguna reserva existente (test
  `test_bookings_migration_0008.py`).

### Cálculo (`logistics.compute`, función pura)

Recibe la zona, las franjas activas y dos horas locales:
- **ida y montaje**: la hora de **inicio del montaje** (`setup_start`);
- **vuelta y desmontaje**: la hora de **inicio del retiro**. El modelo no guarda un inicio del
  retiro aparte: el retiro va de `event_end` a `pickup_end`, así que es `event_end`.

Por concepto, una línea `logistics` con el precio de la zona (si es > 0) y una
`logistics_surcharge` por cada franja activa en la que cae su hora con extra > 0. Orden: ida,
montaje, vuelta, desmontaje (cada base seguida de su recargo). Sin zona, nada (p. ej. retiro en
el local). Descripciones en el idioma del negocio (`tenants.default_locale`): "Transporte de ida —
Santa Tecla", "Recargo horario montaje (Nocturno)".

Franjas: `[start, end)` en hora local; si `start > end` cruza la medianoche (19:00–00:00,
22:00–06:00); `start == end` da 422 (`bookings.surcharge_empty`). Las **activas** de un negocio no
se superponen (`bookings.surcharge_overlap`, 409, con nombre y horario de la otra): se valida en el
servicio pasando cada franja a intervalos de minutos en `[0, 1440)`; tocarse en un borde no es
superponerse. Los cambios de franjas se serializan con un advisory lock por negocio.

Ejemplo (seed): Santa Tecla con montaje a las 20:00 y retiro a la 01:00 → ida 35 + 15, montaje
40 + 15, vuelta 35 + 30, desmontaje 15 + 30.

### Reglas

- **Recalcular**: en `draft` y `quoted`, cuando cambian la zona, `setup_start` o `event_end`, se
  borran las líneas `logistics*` y se generan de nuevo con los precios de hoy (si da lo mismo, no
  se tocan). Las de elemento, pack y `custom` no se tocan. Al crear una reserva con zona se
  generan.
- En `confirmed`, `completed` y `cancelled` no se recalcula nada (precios congelados). Desde R3b
  la zona de una confirmada no se cambia (409 `bookings.zone_frozen`).
- `POST /bookings/{id}/logistics/recalculate` (SELL): lo mismo a pedido (si cambió la
  configuración). En otro estado, 409 `bookings.logistics_frozen`.
- **Zona de la reserva**: solo se puede elegir una activa (`bookings.zone_inactive`, 409); si una
  zona usada se desactiva, la reserva la conserva (y se puede reenviar la misma). Una zona usada
  no se borra (`bookings.zone_in_use`, 409): se desactiva.
- **Líneas de logística en `PUT /lines`**: el servicio las genera; nunca se crean ni se borran a
  mano. Resolución:
  - con `id`: se respetan; solo MANAGE cambia `unit_price` (≥ 0) y `description` (si no,
    403 `bookings.logistics_line_manage_only`) y la línea queda `edited = true`; la cantidad se
    ignora (siempre 1). Mandarlas sin cambios está permitido a SELL;
  - sin `id` (`kind: logistics*`): se ignoran;
  - las existentes que no vienen en el array **se conservan** (al final, en su orden).
- Un recálculo posterior pisa las editadas: la API lo dice antes (`edited` por línea y
  `logistics_edited` en la reserva, para que la pantalla avise) y después (aviso
  `bookings.warning.logistics_overwritten` en `warnings`).
- **Vencimiento**: al pasar a `quoted` (desde `draft` o volviendo de `confirmed`) se fija
  `quote_expires_at` = fin del día (23:59:59 hora del negocio) de hoy + `quote_validity_days`
  (1–60, default 3). Aceptación y renovación: ver R3b.
- **Tiempos por negocio**: `setup_duration_minutes` (120) y `teardown_duration_minutes` (30),
  0–1440. La ficha propone el montaje esa cantidad de minutos antes del evento y el fin del retiro
  esa cantidad después (reemplazan los 3 h / 2 h fijos de R2). El backend no los impone.

### API

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/booking-zones?active=` | Cualquier miembro. En el orden del negocio, con `in_use`. |
| POST / PATCH / DELETE | `/booking-zones[/{id}]` | MANAGE. 409 `zone_name_taken`, `zone_in_use`. |
| PUT | `/booking-zones/order` | MANAGE. `{ids}`: todas las zonas en el orden nuevo, en una transacción (409 `zone_order_mismatch` si falta o sobra alguna). |
| GET | `/booking-surcharges` | Cualquier miembro. Horas como `HH:MM`. |
| POST / PATCH / DELETE | `/booking-surcharges[/{id}]` | MANAGE. 422 `surcharge_empty`, 409 `surcharge_overlap`. Las líneas ya generadas guardan su texto y monto: borrar una franja no las toca. |
| POST | `/bookings/{id}/logistics/recalculate` | SELL. |

La reserva acepta `zone_id` (alta y PATCH; `null` = sin zona) y devuelve `zone` (`id`, `name`,
`active`), `logistics_edited`, `quote_expires_at` (también en los listados) y, por línea,
`logistics_concept` y `edited`. `/bookings/settings` suma los tres campos nuevos.

Auditoría nueva: `bookings.zone_created`, `bookings.zone_updated`, `bookings.zone_deleted`,
`bookings.zones_reordered`, `bookings.surcharge_created`, `bookings.surcharge_updated`,
`bookings.surcharge_deleted` y `bookings.logistics_recalculated`; `bookings.updated` incluye
`"lines"` en `fields` cuando un cambio de zona u horario regeneró la logística.

### Console

- **Configuración › Reservas** (MANAGE): "Vencimiento y tiempos" dentro de la tarjeta de
  Reservas; "Zonas" (lista con subir/bajar, los cuatro precios, activar/desactivar con un switch,
  alta y edición en un diálogo, borrar solo si no está en uso) y "Recargos por horario" (franjas
  "19:00 → 00:00", los cuatro extras; la superposición se valida en el formulario y el 409 de la
  API también se muestra ahí).
- **Ficha**: sección "Logística" con el selector de zona (activas, más la actual aunque esté
  desactivada, y "Sin zona (retiro en el local)") y las líneas generadas con la marca "auto" (y
  "editada a mano"). MANAGE edita precio y descripción en borrador, cotizada y confirmada. Las
  líneas se calculan en el backend: con cambios sin guardar que las regeneran se avisa "La
  logística se calcula al guardar" (no hay vista previa local). Antes de guardar un cambio que
  regenera, o de "Recalcular logística" (en "Más acciones"), si alguna está editada a mano, un
  diálogo avisa que se van a pisar.
- Al guardar, el `PATCH` va antes que `PUT /lines`; si el PATCH regeneró la logística, el PUT
  manda solo las demás líneas (las de logística que no vienen se conservan).
- **Vencimiento** en cotizadas, al lado del estado: "Vence el 16/12" (ámbar si vence hoy o mañana
  en el día del negocio, rojo "Venció el …" si ya pasó).
- **Copiar resumen** suma "Zona: …" y un bloque "Logística:". **Duplicar** copia la zona (si
  sigue activa) pero no las líneas de logística: se generan con las fechas nuevas.

## Cotización enviable (R3b)

Decisiones de Mariano (13 dic): la seña se paga cuando el cliente decide; **aceptar no bloquea
stock** (la reserva se confirma al registrar la seña, como siempre). Condiciones de seña y
cancelación configurables por negocio, con un texto por defecto. Una cotización vencida no se
acepta: la vendedora la renueva. El link y el PDF salen del mismo template HTML (WeasyPrint). Y
un ajuste a R3a: **en confirmadas no se cambia la zona** (409 `bookings.zone_frozen`; para
cambiarla, volver a cotizada).

### Modelo (migración 0009, expand)

- `booking_quote_links` y `booking_acceptances` (arriba).
- `bookings.quote_version` (0 = nunca se cotizó), `quote_issued_at` (cuándo salió esa versión;
  es la "fecha de emisión") y `accepted_at` (la aceptación vigente).
- `settings.quote_terms` (null = el texto por defecto en el idioma del negocio; hasta 10.000
  caracteres) y `settings.contact_phone` (el WhatsApp del negocio en la página del cliente;
  normalizado como el de los clientes).

### Token → negocio sin saltear RLS

La ruta pública no tiene el negocio en la URL. Se eligió **una policy de lectura por token, como
la de las invitaciones** (ni tabla global ni `SECURITY DEFINER`): el request fija
`app.quote_token_hash` (el sha256 del token, en `platform_session(quote_token_hash=...)`) y la
policy `link_by_token` de `booking_quote_links` deja **leer** solo el link activo con ese hash.
Con su `tenant_id`, el resto del request va en `tenant_session(tenant_id)` como cualquier otro:
un token de un negocio nunca lee datos de otro, y sin `app.tenant_id` no se ve ninguna reserva
(test `test_link_por_token_solo_lee_el_link_activo`). El token (32 bytes, url-safe) se guarda
para volver a mostrar el link en la console; se busca por el hash.

- Se genera cuando la reserva está cotizada (también confirmada o realizada; en borrador 409
  `bookings.quote_link_not_quoted`). `POST` regenera: revoca el anterior (`revoked_at`) y el
  link viejo deja de andar. `DELETE` revoca.
- Revocado, inexistente, reserva cancelada o negocio no activo: la misma página neutra "Este link
  ya no está disponible" (404).

### Versión y aceptación

- `quote_version` sube cuando cambia algo que ve el cliente **mientras está cotizada**: líneas
  (también un recálculo de logística), fechas, zona, cliente, título, lugar, seña (porcentaje o
  monto), renovar, o las condiciones del negocio (todas sus cotizadas). Pasar a cotizada (desde
  borrador o volviendo de confirmada) también es una versión nueva. Las notas internas y las del
  lugar no.
- Si había una aceptación vigente, `accepted_at` vuelve a null, la fila queda como historia y la
  respuesta trae el aviso `bookings.warning.acceptance_invalidated`. La console avisa antes.
- **Aceptar** (`POST /q/{token}/accept`, formulario): nombre, "Leí y acepto las condiciones" y la
  `quote_version` que vio. Otra versión: 409 (la página pide ver la nueva); vencida o no
  cotizada: 409; la misma versión dos veces: idempotente. Se guarda el texto de las condiciones
  ya reemplazado (en la zona horaria del negocio y con el redondeo de siempre), total, seña,
  nombre, IP y user agent. Después del commit se emite `booking.quote_accepted` en Hatchet; por
  ahora el handler (`bookings-quote-accepted`) solo lo registra en la actividad (sin actor,
  idempotente). Si Hatchet falla, la aceptación queda igual.
- **Rate limit** del POST: 10 por token y 30 por IP cada 10 minutos, **en memoria del proceso**
  (no se comparte entre procesos ni réplicas; con más de una, cada una cuenta por su lado).
- **Renovar** (`POST /bookings/{id}/renew`, SELL, solo cotizadas): vence de nuevo (hoy + los días
  del negocio) y sube la versión.
- **Registrar seña y confirmar** (`POST /bookings/{id}/confirm-with-deposit`, SELL): el pago de
  tipo seña y la transición a confirmada en la misma transacción, con el chequeo de stock de
  siempre (`force` con MANAGE). Sin stock: 409 y no queda el pago. Con o sin aceptación.

### Condiciones

Texto con formato mínimo: párrafos (línea en blanco), títulos `## ` y viñetas `- `; nada de HTML
(el template escapa todo). Variables: `{business_name}`, `{expires_on}`, `{deposit_amount}`,
`{deposit_percent}`, `{total}`; una desconocida da 422 `bookings.quote_terms_unknown_variable`.
Vacío = el texto por defecto en el idioma del negocio (`terms.DEFAULT_TERMS`, es y en). Sin
vencimiento (reservas de antes de R3a), las líneas que usan `{expires_on}` no se muestran.
Montos como Intl con es-SV (`$1,234.50`; otra moneda, `1,234.50 EUR`).

### Página y PDF

- `/q/{token}` (HTML sin JavaScript), `/q/{token}/pdf` y `GET /bookings/{id}/pdf` (cualquier
  miembro, cualquier estado menos borrador: 409 `bookings.pdf_draft`). Mismo template
  (`public/quote.html`), mobile-first, con los colores del theme base (el backend no tiene el
  theme por negocio todavía) y las fuentes Inter y Fraunces servidas en `/q/assets/fonts`.
- `noindex, nofollow` (meta y `X-Robots-Tag`), `Cache-Control: no-store` y
  `Referrer-Policy: no-referrer` (el token va en la URL).
- Por estado: cotizada vigente (completa, con el formulario); vencida ("Esta cotización venció
  el …", WhatsApp para pedir una nueva, sin aceptar); confirmada o realizada (solo lectura,
  "Reserva confirmada" y el saldo); cancelada, la página neutra.
- Contenido: negocio y WhatsApp, número, emisión, cliente, montaje/evento/retiro, zona, lugar,
  líneas agrupadas (elementos y packs, logística, otros), total, seña, pagado, saldo,
  vencimiento y condiciones. Nunca ids internos, notas, precio de catálogo, si una línea se
  editó a mano ni datos de otros clientes (hay un test).
- Miniaturas: la variante `thumb` de la portada de cada elemento o pack, leída del bucket por el
  backend y embebida como data URI (sin URLs firmadas). Sin bucket o si falla, sin foto.
- WeasyPrint necesita pango: la imagen del backend instala `libpango-1.0-0`,
  `libpangoft2-1.0-0`, `libharfbuzz-subset0` y `fonts-dejavu-core`; el CI también. En macOS,
  ver `backend/README.md`. **Caddy no cambió**: `/q/*` del dominio base ya va a la api.

### API (console)

| Método | Ruta | Qué hace |
|---|---|---|
| GET / POST / DELETE | `/bookings/{id}/quote-link` | Cualquier miembro / SELL / SELL. `{active, url, created_at}`. |
| POST | `/bookings/{id}/renew` | SELL. |
| POST | `/bookings/{id}/confirm-with-deposit` | SELL. `{amount, paid_on?, method, note?, force?}`. |
| GET | `/bookings/{id}/pdf` | Cualquier miembro. |
| GET | `/bookings/settings/quote-terms/default` | Cualquier miembro. `{text, rendered, blocks, variables}` con valores de ejemplo. |
| POST | `/bookings/settings/quote-terms/preview` | MANAGE. `{text}` → lo mismo (422 si hay una variable desconocida). |

La reserva devuelve `quote_version`, `accepted_at` (también en los listados), `quote_issued_at`,
`quote_link_active` y `last_acceptance` (`customer_name`, `accepted_at`, `quote_version`).
`/bookings?awaiting_deposit=true`: cotizadas aceptadas (falta la seña). Settings suma
`quote_terms` y `contact_phone` (MANAGE). Auditoría nueva: `bookings.quote_link_created`,
`bookings.quote_link_revoked`, `bookings.quote_renewed` y `bookings.quote_accepted`.

### Console

- **Ficha** (cotizada): "Enviar cotización" (genera el link si no hay) con copiar, WhatsApp
  (`wa.me` al teléfono E.164 del cliente con un mensaje corto y el link; si no es E.164, lo
  explica) y descargar el PDF. Badge "Aceptada por {nombre} el …" (verde) o "Aceptación anulada:
  la cotización cambió" (ámbar). Guardar un cambio que anula la aceptación (todo menos las
  notas) o renovar pide confirmación. "Renovar" al lado del vencimiento si vence hoy o mañana o
  ya venció. Aceptada: la acción principal es "Registrar seña y confirmar" (monto precargado: lo
  que falta de la seña); sin aceptar, está en "Más acciones". "Más acciones" suma "Regenerar
  link" y "Revocar link" (con confirmación). Confirmada: el selector de zona deshabilitado, con
  la explicación.
- **Listado**: "Aceptadas sin seña" (`?awaiting=1`) y el badge "Aceptada · sin seña".
- **Configuración › Reservas**: "WhatsApp del negocio" y "Condiciones de la cotización" (editor,
  variables que se insertan con un toque, vista previa del backend y "Restaurar texto por
  defecto"; guardar el default manda null).
- **Copiar resumen** suma "Cotización: {link}" si hay uno activo.

## Zona horaria

- Los instantes se guardan en UTC. La API los recibe en ISO 8601 **con offset** (sin offset: 422)
  y los devuelve en la zona del negocio (`platform.tenants.timezone`, IANA, default
  `America/El_Salvador`), con su offset: `2030-05-04T16:00:00-06:00`.
- En los filtros (`start`, `end` de listados, disponibilidad y calendario) se puede mandar una
  fecha: `2026-12-19` es ese día en la zona del negocio, y como `end` incluye el día entero. Un
  instante sin offset se toma en la hora del negocio.
- `paid_on` es una fecha; si no viene, es hoy en la zona del negocio.

## Disponibilidad (`availability.py`)

- Un elemento lo usa una reserva `confirmed` en `[setup_start, pickup_end)`: intervalo
  semiabierto, así una reserva que termina justo cuando empieza otra no se pisa con ella.
- Las cantidades salen de las líneas `item` y de los componentes copiados de las `pack`
  (cantidad de la línea × cantidad del componente). Los elementos archivados cuentan igual.
- `availability(item_ids, window_start, window_end, exclude_booking_id)` devuelve, por elemento:
  - `stock`: el del catálogo (`stock_quantity`; con unidades individuales, las no `retired`);
  - `peak_reserved`: el **pico de uso simultáneo** dentro de la ventana. Barrido de eventos (+q al
    empezar, −q al terminar; en el mismo instante, los finales primero): dos reservas que no se
    pisan entre sí no suman aunque las dos caigan en la ventana;
  - `available = stock − peak_reserved` (negativo si se forzó);
  - las reservas que lo usan (id, número, cliente, ventana y cantidad).
- **Conflicto** de una reserva: algún elemento en el que lo que necesita (todas sus líneas
  sumadas) supera `stock − pico de las OTRAS confirmadas en su ventana`. Se calcula al leer, en
  borradores, cotizadas y confirmadas: aparece en cada línea (`availability`), en `warnings`
  (`bookings.warning.insufficient_stock`) y en `has_conflict` del listado. No se guarda.
- Si baja el stock del catálogo y una confirmada queda corta, lo muestra al leerla. Nada se
  cancela solo.
- El catálogo se lee y se bloquea por su API pública (`catalog.service.item_snapshots`,
  `pack_snapshots`, `ids_by_code`, `item_ids_in_category`); este módulo no consulta sus tablas.

### Confirmar y editar una confirmada

En una transacción:
1. se bloquea la reserva (`FOR UPDATE`);
2. se bloquean `FOR UPDATE` los elementos que usa, **ordenados por id** (evita deadlocks);
3. se recalcula la disponibilidad excluyendo la propia reserva;
4. si algo no alcanza: 409 `bookings.insufficient_stock`, con `params.items` (por elemento:
   `needed`, `stock`, `reserved`, `available`).

Con `force=true` (solo `MANAGE`; si no, 403 aunque no haga falta) se guarda igual, se marca
`overbooking_forced` y se audita `bookings.overbooking_forced` con el detalle. Si una edición
posterior deja todo en orden, `overbooking_forced` vuelve a `false`.

Lo mismo al cambiar las líneas (`PUT /lines`) o las fechas de una confirmada. Los elementos que
una línea nueva va a referenciar se bloquean antes `FOR KEY SHARE` (también ordenados): es lo que
tomaría la FK al insertar, y así un borrador nunca toma esos bloqueos en otro orden que una
confirmación simultánea.

El test de concurrencia confirma dos reservas a la vez que juntas superan el stock y espera
exactamente una confirmada; un segundo test le saca el `FOR UPDATE` y comprueba que entonces se
confirman las dos (o sea, que el primero de verdad depende del bloqueo).

## Reglas del servicio

### Permisos

| Acción | Grupo |
|---|---|
| Leer reservas, clientes, disponibilidad, calendario, próximos y configuración | `ANY_MEMBER` |
| Clientes (crear, editar, borrar), crear y editar reservas, líneas, cotizar, confirmar, realizar, cancelar una no confirmada, registrar pagos | `SELL` |
| Forzar sobreventa, cancelar una confirmada, borrar pagos, cambiar la configuración | `MANAGE` |

`logistics` solo lee. Los roles de plataforma entran como owner y quedan auditados
(`actor_platform_role`).

### Transiciones

| Desde | Hacia |
|---|---|
| `draft` | `quoted`, `cancelled` |
| `quoted` | `confirmed`, `cancelled` |
| `confirmed` | `quoted` (libera), `completed`, `cancelled` |
| `completed`, `cancelled` | — |

Cualquier otra: 409 `bookings.invalid_transition` (`params.from`, `params.to`).
- Cotizar y confirmar exigen al menos una línea (`bookings.no_lines`).
- `completed` a mano: después de `event_end` (si no, 409 `bookings.not_finished`). El cron diario
  `bookings-autocomplete` (06:00 UTC) completa las `confirmed` con `pickup_end` de hace más de 24 h,
  negocio por negocio, y lo audita sin actor (`data.auto = true`).
- Cancelar: motivo obligatorio (`bookings.cancel_reason_required`); `deposit_retained` por defecto
  sale de la configuración y se puede elegir. No toca los pagos.

### Edición

- Editables: `draft`, `quoted` y `confirmed` (revalidando stock). `completed` y `cancelled` son de
  solo lectura (409 `bookings.not_editable`), salvo los pagos.
- `PUT /lines` reemplaza todas las líneas de forma atómica:
  - una línea con `id` es una existente: conserva tipo, elemento o pack, precio congelado y la
    copia de componentes; cambian la cantidad, la descripción y la posición (el orden del
    array), y en una `custom` también el precio. El precio de una `item`/`pack` no se edita
    (`bookings.line_price_not_editable`): un descuento es una línea `custom` negativa;
  - una línea sin `id` es nueva: `item`/`pack` toma el precio vigente y (pack) copia los
    componentes actuales; un archivado da 409 (`bookings.item_archived`, `bookings.pack_archived`).
    La descripción por defecto es el nombre;
  - las existentes que no vienen se borran.

### Totales y seña

- `subtotal` = Σ líneas positivas; `discount_total` = Σ |líneas negativas|; `total` =
  `subtotal − discount_total`, que no puede quedar negativo (`bookings.total_negative`).
- `deposit_amount` = `total × deposit_percent / 100`, redondeado al centavo (mitad hacia arriba),
  salvo que se fije a mano (`deposit_amount` en el PATCH; `null` vuelve al cálculo). Una seña
  manual mayor que el total da 400 al fijarla y, si después baja el total, un aviso
  (`bookings.warning.deposit_above_total`).
- Pagos: `paid_total` = Σ pagos que no son devolución − Σ devoluciones; `balance` = `total −
  paid_total`. También `deposit_paid` (Σ de tipo seña) y `refunded_total`. Todo en `Decimal`;
  montos como string en la API (un JSON number da 422).

### Clientes (`customers.py`)

- Alta al vuelo desde la reserva (`customer` en vez de `customer_id`: con nombre alcanza), búsqueda
  (nombre, email o teléfono, también escrito de otra forma) y edición.
- Teléfono normalizado: con `+` o `00` → E.164; en Centroamérica (según el país del negocio), el
  número local con o sin código de país → E.164 (`7012-3456` → `+50370123456`); otra cosa queda
  como texto. Único por negocio: un teléfono repetido da 409 `bookings.customer_phone_taken` con el
  `customer_id` existente, para que la UI ofrezca usarlo.
- No se borra un cliente con reservas (409 `bookings.customer_has_bookings`).

### Auditoría

`bookings.created`, `bookings.updated` (`fields`; las líneas como `"lines"`),
`bookings.status_changed` (`from`, `to` y, al cancelar, motivo y seña retenida),
`bookings.overbooking_forced` (detalle por elemento), `bookings.payment_added`,
`bookings.payment_deleted`, `bookings.customer_created`, `bookings.customer_updated`,
`bookings.customer_deleted`, `bookings.settings_updated` y `bookings.demo_seeded` (y los de
logística, en "Logística (R3a)").

## API

Prefijo `/api/tenants/{slug}`. Errores con el formato de siempre (`{"error": {code, message,
params}}`); las respuestas de escritura traen `warnings` con el texto en el idioma del request.

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/customers?q=&limit=&offset=` | Clientes paginados, con `booking_count` y `last_booking_at` (fecha de evento de la más reciente). |
| POST | `/customers` | Alta. |
| GET | `/customers/{id}` | Con sus reservas. |
| PATCH | `/customers/{id}` | Edición. |
| DELETE | `/customers/{id}` | 409 si tiene reservas. |
| GET | `/bookings?status=&start=&end=&customer_id=&q=&conflict=&sort=&limit=&offset=` | `status` repetible; `start`/`end`: las que se solapan con la ventana; `q`: número (`R-0012`, `R12`), título, nombre o teléfono del cliente (también escrito con espacios o guiones); `conflict`: con o sin conflicto; `sort`: `-number` (default), `number`, `setup_start`, `event_start`, `updated_at` (con o sin `-`). |
| POST | `/bookings` | Alta en borrador (puede traer líneas y cliente al vuelo). |
| GET | `/bookings/upcoming?days=14` | Cotizadas y confirmadas entre ahora y `days` días (montaje a retiro), liviano. |
| GET / PATCH | `/bookings/settings` | Configuración (`deposit_percent`, `retain_deposit_on_cancel`, `quote_validity_days`, `setup_duration_minutes`, `teardown_duration_minutes`; `next_code` informativo). |
| GET | `/bookings/{id}` | Con líneas (disponibilidad por línea y `catalog_price`, el precio de hoy en el catálogo como referencia), pagos, saldo y `warnings`. |
| PATCH | `/bookings/{id}` | Datos, fechas, cliente y seña; `force` para mover una confirmada sin stock. |
| PUT | `/bookings/{id}/lines` | `{lines, force}`: reemplaza las líneas. |
| POST | `/bookings/{id}/transition` | `{to, force?, cancel_reason?, deposit_retained?}`. |
| POST | `/bookings/{id}/payments` | Registra un pago; devuelve la reserva con el saldo. |
| DELETE | `/bookings/{id}/payments/{payment_id}` | `MANAGE`. |
| GET | `/availability?item_ids=&pack_ids=&start=&end=&exclude_booking_id=` | Para el editor antes de guardar: por elemento, stock, pico, disponible y reservas; los packs se expanden a sus componentes actuales y dicen cuántos se pueden armar. Ventana de hasta 400 días y 200 ids. |
| GET | `/calendar?start=&end=&item_ids=&category_id=&include_quoted=` | Por elemento: stock, pico confirmado, disponible y los bloques de reservas (confirmadas y, si se pide, cotizadas). Con `item_ids` o `category_id`, esos elementos aunque estén libres; sin filtros, los que tienen reservas en la ventana. |

Disponibilidad y calendario van en `/api/tenants/{slug}/availability` y `/calendar` (sin
`/bookings`), como en el diseño.

## Console (R2)

Pensada para Lari armando una cotización desde el celular mientras habla con el cliente por
WhatsApp, con lenguaje del rubro (Reserva, Cotización, Montaje, Retiro, Seña, Saldo, Flete).

| Ruta (`/console/{slug}/...`) | Pantalla |
|---|---|
| `/` | Inicio: "Próximos eventos" (14 días: fecha, cliente, estado, montaje y saldo) y "Nueva cotización". |
| `/bookings` | Listado: pestañas (Activas, Cotizaciones, Confirmadas, Borradores, Realizadas, Canceladas), fechas (esta semana, este mes, próximos 30 días o rango), búsqueda, "Solo con conflicto" y orden, todo en la URL. |
| `/bookings/new`, `/bookings/{id}` | Ficha (la misma para crear y editar). `?customer=` arranca con ese cliente; `?from=` duplica otra. |
| `/calendar` | Semana por elemento (desktop) y agenda por día (celular). `?week=&cat=&q=&quoted=1`. |
| `/customers`, `/customers/{id}` | Clientes: listado y ficha con historial. |
| `/settings` | "Reservas": porcentaje de seña y "Retener la seña si se cancela" (MANAGE; los datos del negocio y la actividad siguen siendo de OWNER_LEVEL). |

- **Horarios:** todo se muestra y se carga en la zona del negocio, no en la del navegador
  (`time.ts`, con Intl y `timeZone`). Si el navegador está en otra hora, aparece "Horario de El
  Salvador" al lado de las horas.
- **Fechas del evento:** fecha + hora de inicio y fin (si el fin es anterior al inicio, termina
  al día siguiente). Montaje y retiro por defecto con los tiempos del negocio (R3a; en R2 eran
  3 h antes y 2 h después, fijos); siguen al evento mientras no se tocan. Línea de tiempo montaje
  → evento → retiro.
- **Cliente:** buscador por nombre o teléfono, o "Nuevo cliente" en el momento (nombre y
  teléfono). Si el teléfono ya es de otro: "Usar a {nombre}". La tarjeta muestra el link de
  WhatsApp (`wa.me`) cuando el número está en formato internacional.
- **Elementos:** buscador de elementos y packs (miniatura, precio y disponibilidad para la
  ventana). Con fechas, cada línea consulta `/availability` (debounce de 400 ms, excluyendo la
  propia reserva): "3 disponibles", "1 de 3 disponible" (ámbar: otras reservas usan parte) o "Sin
  stock: R-0008 usa 2" (rojo, con link). En un pack, el componente más justo, con el detalle
  desplegable. Cantidad, quitar y subir/bajar. El precio de una línea de elemento o pack es de
  solo lectura; si el catálogo cambió, se ve "Hoy en el catálogo: $X".
- **Líneas libres:** "Agregar flete", "Agregar armado", "Agregar descuento" (se carga en
  positivo y se manda negativo) y "Otra".
- **Totales** en vivo, en centavos (mismo redondeo que el backend); al guardar se muestra lo que
  devuelve la API. Seña en % o monto fijo, con "Volver al 50 %".
- **Acciones** según estado y rol, en la barra fija de abajo (total, saldo, acción principal y
  "Más acciones"): Guardar borrador, Marcar como cotizada, Confirmar (desde un borrador hace las
  dos transiciones en un clic), Volver a cotización (avisa que libera el stock), Marcar realizada
  (después del evento) y Cancelar (motivo obligatorio y "Retener la seña"). Con cambios sin
  guardar, cada acción guarda primero. Un 409 por stock abre un diálogo con el detalle por
  elemento y las reservas que lo ocupan; MANAGE ve además "Confirmar igual (sobreventa)".
- **Pagos** en cualquier estado: registrar (monto sugerido: la seña si no hay pagos, si no el
  saldo; fecha de hoy en el negocio) y borrar (MANAGE, con confirmación).
- **Solo lectura:** realizadas y canceladas (salvo pagos) y todo para logistics. Una sobreventa
  forzada muestra un aviso arriba.
- **Copiar resumen:** texto plano para WhatsApp con fecha, elementos, total, seña y saldo.
  **Duplicar:** abre una cotización nueva con el mismo cliente, título, lugar y elementos (a
  precios de hoy; lo archivado no se copia), sin fechas ni pagos.
- **Calendario:** filas por elemento (los que tienen reservas esa semana, o los de una categoría
  o búsqueda), bloques del montaje al retiro con cliente y cantidad (confirmadas sólidas;
  cotizadas punteadas, con un switch) y el uso de cada día contra el stock ("2/3", en rojo si se
  pasa). En el celular, la agenda agrupa por el día del negocio en que empieza el montaje (cuando
  salen los elementos), con lo que sale desplegable.
- **Query keys:** todo bajo `["tenant", slug, "bookings", ...]`; cualquier cambio de una reserva
  invalida esa raíz (ficha, listados, calendario, próximos y disponibilidad de otras abiertas).

## Datos de ejemplo

`python -m app.cli seed-demo-bookings --tenant demo [--force]` (necesita antes
`seed-demo-catalog`; si falta, lo dice y sale con 1). Idempotente: clientes por teléfono y
reservas por (cliente, título); nunca pisa lo que ya está. Se niega fuera de `demo` sin `--force`.
Crea, en la zona del negocio y con fechas relativas al día en que se corre:
- 8 clientes (personas y dos empresas);
- 12 reservas entre la semana pasada y las próximas 6 semanas: 2 realizadas, 1 cancelada (con la
  seña retenida), 5 confirmadas, 3 cotizadas y 1 borrador, con pagos de seña y saldo;
- dos confirmadas que se solapan y agotan el arco ARC-001 (2 + 1 de 3) y una cotización en esas
  mismas fechas que, por eso, hoy da conflicto;
- (R3a) zonas "San Salvador centro" (ida 25, vuelta 25, montaje 40, desmontaje 15), "Santa
  Tecla" (35, 35, 40, 15) y "Fuera del área metropolitana" (60, 60, 50, 20) y franjas "Nocturno"
  19:00–00:00 (+15 en cada concepto) y "Madrugada" 00:00–06:00 (+30), por nombre (si una franja
  chocara con una activa que ya cargó el negocio, entra desactivada). Seis reservas con zona (y
  su logística); la "Cena de gala Fundación Luz" con montaje y retiro nocturnos; las cotizadas
  con vencimiento (una vence mañana y otra ya venció).
- (R3b) las cotizadas con link activo (si nunca tuvieron uno); "Baby shower de la familia Mejía"
  aceptada por el cliente y "Boda Rivas–Guzmán" aceptada y después cambiada (aceptación anulada,
  versión 2). Solo sobre cotizadas del seed sin aceptaciones.

En un droplet (desde `/srv/deco`):

```bash
docker compose --env-file .env --env-file release.env run --rm api python -m app.cli seed-demo-catalog --tenant demo
docker compose --env-file .env --env-file release.env run --rm api python -m app.cli seed-demo-bookings --tenant demo
```
