"""Reservas y clientes de un negocio: /api/tenants/{slug}/{bookings,customers,availability,calendar}
(lógica en service.py).

Leer: cualquier miembro. Clientes, borradores, cotizaciones, confirmar y registrar pagos: SELL.
Forzar sobreventa y cancelar una confirmada (lo chequea el servicio), borrar pagos y cambiar la
configuración: MANAGE.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.i18n import get_locale, t
from app.modules.bookings import service
from app.modules.bookings.schemas import (
    AvailabilityOut,
    BookingDetail,
    BookingIn,
    BookingOut,
    BookingPatchIn,
    BookingSort,
    BookingsPage,
    BookingStatus,
    CalendarOut,
    CustomerDetail,
    CustomerIn,
    CustomerOut,
    CustomerPatchIn,
    CustomersPage,
    LinesIn,
    PaymentIn,
    SettingsOut,
    SettingsPatchIn,
    TransitionIn,
)
from app.modules.platform.deps import (
    ANY_MEMBER,
    MANAGE,
    SELL,
    TenantContext,
    require_tenant_roles,
)

router = APIRouter(prefix="/api/tenants/{slug}", tags=["bookings"])

Member = Annotated[TenantContext, Depends(require_tenant_roles(ANY_MEMBER))]
Sell = Annotated[TenantContext, Depends(require_tenant_roles(SELL))]
Manage = Annotated[TenantContext, Depends(require_tenant_roles(MANAGE))]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
Bound = Annotated[
    str | None,
    Query(max_length=40, description="Fecha (`2026-12-19`, el día entero en la zona del negocio) o ISO 8601"),
]
Ids = Annotated[list[UUID] | None, Query(max_length=200)]


async def _with_messages(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    """Agrega el texto de cada aviso en el idioma del request."""
    if payload.get("warnings"):
        locale = await get_locale(request)
        payload["warnings"] = [{**w, "message": t(w["code"], locale, **w["params"])} for w in payload["warnings"]]
    return payload


def _bounds(ctx: TenantContext, start: str | None, end: str | None):
    tz = service.tenant_tz(ctx)
    return service.parse_bound(start, tz, name="start"), service.parse_bound(end, tz, name="end", end=True)


# ======================================================================= clientes


@router.get("/customers", tags=["customers"])
async def list_customers(
    ctx: Member, q: Annotated[str | None, Query(max_length=200)] = None, limit: Limit = 50, offset: Offset = 0,
) -> CustomersPage:
    """Por nombre, teléfono o email."""
    return await service.list_customers(ctx, q, limit, offset)


@router.post("/customers", status_code=201, tags=["customers"])
async def create_customer(body: CustomerIn, ctx: Sell) -> CustomerOut:
    """409 `bookings.customer_phone_taken` (con `customer_id`) si el teléfono ya es de otro cliente."""
    return await service.create_customer(ctx, body.model_dump())


@router.get("/customers/{customer_id}", tags=["customers"])
async def get_customer(customer_id: UUID, ctx: Member) -> CustomerDetail:
    return await service.get_customer(ctx, customer_id)


@router.patch("/customers/{customer_id}", tags=["customers"])
async def update_customer(customer_id: UUID, body: CustomerPatchIn, ctx: Sell) -> CustomerOut:
    return await service.update_customer(ctx, customer_id, body.changes())


@router.delete("/customers/{customer_id}", status_code=204, tags=["customers"])
async def delete_customer(customer_id: UUID, ctx: Sell) -> Response:
    """409 si tiene reservas."""
    await service.delete_customer(ctx, customer_id)
    return Response(status_code=204)


# ======================================================================= reservas


@router.get("/bookings")
async def list_bookings(
    ctx: Member,
    status: Annotated[list[BookingStatus] | None, Query(max_length=5)] = None,
    start: Bound = None,
    end: Bound = None,
    customer_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=200, description="Número (R-0012), título o cliente")] = None,
    conflict: bool | None = None,
    sort: BookingSort = "-number",
    limit: Limit = 50,
    offset: Offset = 0,
) -> BookingsPage:
    """`start`/`end`: las reservas cuyo montaje-retiro se solapa con la ventana. `conflict`: con (o
    sin) algún elemento que no alcanza."""
    lo, hi = _bounds(ctx, start, end)
    f = service.BookingFilters(
        statuses=tuple(dict.fromkeys(status or ())), start=lo, end=hi, customer_id=customer_id, q=q,
        conflict=conflict, sort=sort,
    )
    return await service.list_bookings(ctx, f, limit, offset)


@router.post("/bookings", status_code=201)
async def create_booking(body: BookingIn, ctx: Sell, request: Request) -> BookingDetail:
    """Nace en borrador. `customer_id` o `customer` (alta al vuelo); puede traer líneas."""
    return await _with_messages(request, await service.create_booking(ctx, body.data()))


# Antes que /bookings/{booking_id}: si no, "upcoming" y "settings" se tomarían como id.
@router.get("/bookings/upcoming")
async def upcoming(ctx: Member, days: Annotated[int, Query(ge=1, le=90)] = 14) -> list[BookingOut]:
    """Cotizadas y confirmadas que ocurren (montaje a retiro) en los próximos `days` días."""
    return await service.upcoming(ctx, days)


@router.get("/bookings/settings")
async def get_settings(ctx: Member) -> SettingsOut:
    return await service.get_settings(ctx)


@router.patch("/bookings/settings")
async def update_settings(body: SettingsPatchIn, ctx: Manage) -> SettingsOut:
    return await service.update_settings(ctx, body.changes())


@router.get("/bookings/{booking_id}")
async def get_booking(booking_id: UUID, ctx: Member, request: Request) -> BookingDetail:
    """Con líneas, disponibilidad por línea, pagos, saldo y avisos (conflictos de stock)."""
    return await _with_messages(request, await service.get_booking(ctx, booking_id))


@router.patch("/bookings/{booking_id}")
async def update_booking(booking_id: UUID, body: BookingPatchIn, ctx: Sell, request: Request) -> BookingDetail:
    """Borrador, cotizada o confirmada. En una confirmada, mover fechas revalida el stock (409
    `bookings.insufficient_stock`, o `force` con MANAGE)."""
    return await _with_messages(request, await service.update_booking(ctx, booking_id, body.changes()))


@router.put("/bookings/{booking_id}/lines")
async def replace_lines(booking_id: UUID, body: LinesIn, ctx: Sell, request: Request) -> BookingDetail:
    """Reemplaza todas las líneas (atómico). Las que vienen con `id` conservan su precio."""
    lines = [line.model_dump() for line in body.lines]
    return await _with_messages(request, await service.replace_lines(ctx, booking_id, lines, body.force))


@router.post("/bookings/{booking_id}/transition")
async def transition(booking_id: UUID, body: TransitionIn, ctx: Sell, request: Request) -> BookingDetail:
    """borrador → cotizada → confirmada → realizada; cancelar desde las tres primeras; de
    confirmada se puede volver a cotizada (libera el stock). Otra: 409 `bookings.invalid_transition`."""
    return await _with_messages(request, await service.transition(
        ctx, booking_id, body.to, force=body.force, cancel_reason=body.cancel_reason,
        deposit_retained=body.deposit_retained,
    ))


@router.post("/bookings/{booking_id}/payments", status_code=201)
async def add_payment(booking_id: UUID, body: PaymentIn, ctx: Sell, request: Request) -> BookingDetail:
    """Devuelve la reserva con el saldo actualizado."""
    return await _with_messages(request, await service.add_payment(ctx, booking_id, body.model_dump()))


@router.delete("/bookings/{booking_id}/payments/{payment_id}", status_code=204)
async def delete_payment(booking_id: UUID, payment_id: UUID, ctx: Manage) -> Response:
    await service.delete_payment(ctx, booking_id, payment_id)
    return Response(status_code=204)


# ======================================================== disponibilidad y calendario


@router.get("/availability")
async def availability(
    ctx: Member,
    start: Annotated[str, Query(max_length=40)],
    end: Annotated[str, Query(max_length=40)],
    item_ids: Ids = None,
    pack_ids: Ids = None,
    exclude_booking_id: UUID | None = None,
) -> AvailabilityOut:
    """Por elemento: stock, pico de uso de las reservas confirmadas en la ventana, disponible y
    qué reservas lo usan. Los packs se expanden a sus componentes actuales."""
    lo, hi = _bounds(ctx, start, end)
    return await service.availability(ctx, item_ids or (), pack_ids or (), lo, hi, exclude_booking_id)


@router.get("/calendar")
async def calendar(
    ctx: Member,
    start: Annotated[str, Query(max_length=40)],
    end: Annotated[str, Query(max_length=40)],
    item_ids: Ids = None,
    category_id: UUID | None = None,
    include_quoted: bool = False,
) -> CalendarOut:
    """Por elemento, los bloques de reservas de la ventana (confirmadas y, si se pide, cotizadas)."""
    lo, hi = _bounds(ctx, start, end)
    return await service.calendar(ctx, lo, hi, item_ids or (), category_id, include_quoted)
