# Módulo `bookings`

Reservas de cada negocio: clientes, eventos con elementos y packs del catálogo (más líneas libres),
fechas de montaje, evento y retiro, disponibilidad de stock, seña y pagos.

- **Entrega R1**: modelo de datos (migración 0007), disponibilidad, servicio, API, cron de
  autocompletado, seed de ejemplo y tests.
- **Entrega R2**: pantallas en la console (`web/src/features/bookings/`). Ver "Console (R2)".

Código:
- `backend/app/modules/bookings/`:
  - `models.py` (mapeo; la migración es la fuente de verdad).
  - `service.py`: API pública del módulo (reservas, líneas, totales, transiciones, pagos,
    configuración, disponibilidad y calendario). Reexporta lo de clientes.
  - `availability.py`: el cálculo de disponibilidad (barrido de eventos).
  - `customers.py`: clientes y normalización de teléfonos.
  - `schemas.py` (entrada y salida, tipadas para el OpenAPI) y `api.py` (endpoints).
  - `seed_demo.py`: reservas de ejemplo (CLI `seed-demo-bookings`).
- `backend/app/workers/bookings.py`: cron `bookings-autocomplete`.
- `backend/migrations/versions/0007_bookings.py`.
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
| `settings` | PK `tenant_id`: `deposit_percent` (50), `retain_deposit_on_cancel` (true), `next_number` | La fila se crea sola al primer uso. |
| `customers` | `name`, `phone`, `email` (citext), `notes`, `created_by` | Único parcial `(tenant_id, phone)`; índices por nombre (`lower`) y email. |
| `bookings` | `number`, `customer_id`, `title`, `status`, las 4 fechas, lugar, montos, seña, estado de confirmación y cancelación, `overbooking_forced`, `notes` | Detalle abajo. |
| `booking_lines` | `booking_id` (cascade), `position`, `kind`, `item_id`/`pack_id`, `description`, `quantity`, `unit_price`, `line_total` | FKs al catálogo con RESTRICT. |
| `booking_line_components` | `line_id` (cascade), `item_id`, `quantity` | La copia de los componentes de una línea `pack` (cantidad por pack). |
| `payments` | `booking_id` (RESTRICT), `kind`, `amount`, `paid_on` (date), `method`, `note`, `created_by` | |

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
- CHECK de coherencia: `item` lleva solo `item_id`, `pack` solo `pack_id`, `custom` ninguno.
- `unit_price` negativo (descuento) solo en `custom`; `line_total = unit_price × quantity`.
- Un elemento o pack usado en una reserva no se puede borrar (RESTRICT): se archiva.

Las listas (estados, tipos de línea y de pago, medios) están en la migración y en el servicio; un
test verifica que coincidan.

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
`bookings.customer_deleted`, `bookings.settings_updated` y `bookings.demo_seeded`.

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
| GET / PATCH | `/bookings/settings` | Configuración (`deposit_percent`, `retain_deposit_on_cancel`; `next_code` informativo). |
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
  al día siguiente). Montaje 3 h antes y retiro 2 h después por defecto (constantes en
  `time.ts`); siguen al evento mientras no se tocan. Línea de tiempo montaje → evento → retiro.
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
  mismas fechas que, por eso, hoy da conflicto.

En un droplet (desde `/srv/deco`):

```bash
docker compose --env-file .env --env-file release.env run --rm api python -m app.cli seed-demo-catalog --tenant demo
docker compose --env-file .env --env-file release.env run --rm api python -m app.cli seed-demo-bookings --tenant demo
```
