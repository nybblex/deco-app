"""Reservas y clientes de un negocio: /api/tenants/{slug}/{bookings,customers,availability,calendar,
booking-zones,booking-surcharges} (lógica en service.py y logistics.py).

Leer: cualquier miembro. Clientes, borradores, cotizaciones, confirmar y registrar pagos: SELL.
Forzar sobreventa y cancelar una confirmada (lo chequea el servicio), borrar pagos y cambiar la
configuración, zonas y recargos por horario: MANAGE. Recalcular la logística: SELL.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.i18n import get_locale, t
from app.modules.bookings import api_public, logistics, quote, service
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
    DepositIn,
    LinesIn,
    PaymentIn,
    QuoteLinkOut,
    QuoteTermsIn,
    QuoteTermsOut,
    SettingsOut,
    SettingsPatchIn,
    SurchargeIn,
    SurchargeOut,
    SurchargePatchIn,
    TransitionIn,
    ZoneIn,
    ZoneOrderIn,
    ZoneOut,
    ZonePatchIn,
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
    awaiting_deposit: Annotated[bool, Query(description="Cotizadas aceptadas por el cliente (falta la seña)")] = False,
    sort: BookingSort = "-number",
    limit: Limit = 50,
    offset: Offset = 0,
) -> BookingsPage:
    """`start`/`end`: las reservas cuyo montaje-retiro se solapa con la ventana. `conflict`: con (o
    sin) algún elemento que no alcanza."""
    lo, hi = _bounds(ctx, start, end)
    f = service.BookingFilters(
        statuses=tuple(dict.fromkeys(status or ())), start=lo, end=hi, customer_id=customer_id, q=q,
        conflict=conflict, awaiting_deposit=awaiting_deposit, sort=sort,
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


@router.get("/bookings/settings/quote-terms/default")
async def default_quote_terms(ctx: Member) -> QuoteTermsOut:
    """Las condiciones por defecto en el idioma del negocio (con valores de ejemplo)."""
    return await quote.terms_preview(ctx, None)


@router.post("/bookings/settings/quote-terms/preview")
async def preview_quote_terms(body: QuoteTermsIn, ctx: Manage) -> QuoteTermsOut:
    """Vista previa con valores de ejemplo. 422 `bookings.quote_terms_unknown_variable`."""
    return await quote.terms_preview(ctx, body.text)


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


@router.post("/bookings/{booking_id}/logistics/recalculate")
async def recalculate_logistics(booking_id: UUID, ctx: Sell, request: Request) -> BookingDetail:
    """Regenera las líneas de logística con las zonas y recargos de hoy (borrador y cotizada; en
    otro estado, 409 `bookings.logistics_frozen`). Pisa las editadas a mano: aviso
    `bookings.warning.logistics_overwritten`."""
    return await _with_messages(request, await service.recalculate_logistics(ctx, booking_id))


@router.get("/bookings/{booking_id}/quote-link")
async def get_quote_link(booking_id: UUID, ctx: Member) -> QuoteLinkOut:
    """El link público activo de la cotización (`active: false` si no hay)."""
    return await quote.get_link(ctx, booking_id)


@router.post("/bookings/{booking_id}/quote-link")
async def create_quote_link(booking_id: UUID, ctx: Sell) -> QuoteLinkOut:
    """Genera el link (cotizada, confirmada o realizada; en borrador 409
    `bookings.quote_link_not_quoted`). Si ya había uno, lo revoca: el viejo deja de andar."""
    return await quote.create_link(ctx, booking_id)


@router.delete("/bookings/{booking_id}/quote-link", status_code=204)
async def revoke_quote_link(booking_id: UUID, ctx: Sell) -> Response:
    await quote.revoke_link(ctx, booking_id)
    return Response(status_code=204)


@router.post("/bookings/{booking_id}/renew")
async def renew_quote(booking_id: UUID, ctx: Sell, request: Request) -> BookingDetail:
    """Cotizada: vence de nuevo (hoy + los días del negocio) y sube la versión."""
    return await _with_messages(request, await quote.renew(ctx, booking_id))


@router.post("/bookings/{booking_id}/confirm-with-deposit")
async def confirm_with_deposit(booking_id: UUID, body: DepositIn, ctx: Sell, request: Request) -> BookingDetail:
    """Registra la seña y confirma en una transacción. Sin stock: 409 `bookings.insufficient_stock`
    y no queda el pago (o `force` con MANAGE)."""
    payment = body.model_dump(exclude={"force"})
    return await _with_messages(request, await quote.confirm_with_deposit(ctx, booking_id, payment, force=body.force))


@router.get(
    "/bookings/{booking_id}/pdf", response_class=Response,
    responses={200: {"content": {"application/pdf": {}}, "description": "La cotización en PDF"}},
)
async def booking_pdf(booking_id: UUID, ctx: Member) -> Response:
    """La cotización en PDF (el mismo template que la página del cliente). Cualquier estado menos
    borrador (409 `bookings.pdf_draft`)."""
    return await api_public.pdf_response(await quote.console_view(ctx, booking_id))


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


# ============================================================ zonas y recargos


@router.get("/booking-zones", tags=["booking-zones"])
async def list_zones(ctx: Member, active: bool | None = None) -> list[ZoneOut]:
    """En el orden del negocio."""
    return await logistics.list_zones(ctx, active)


@router.post("/booking-zones", status_code=201, tags=["booking-zones"])
async def create_zone(body: ZoneIn, ctx: Manage) -> ZoneOut:
    """409 `bookings.zone_name_taken` si el nombre ya existe (sin distinguir mayúsculas)."""
    return await logistics.create_zone(ctx, body.model_dump())


# Antes que /booking-zones/{zone_id}.
@router.put("/booking-zones/order", tags=["booking-zones"])
async def reorder_zones(body: ZoneOrderIn, ctx: Manage) -> list[ZoneOut]:
    """Todas las zonas en el orden nuevo, en una transacción (409 si falta o sobra alguna)."""
    return await logistics.reorder_zones(ctx, body.ids)


@router.patch("/booking-zones/{zone_id}", tags=["booking-zones"])
async def update_zone(zone_id: UUID, body: ZonePatchIn, ctx: Manage) -> ZoneOut:
    """Desactivar (`active: false`): no se puede elegir en reservas nuevas; las que la usan la conservan."""
    return await logistics.update_zone(ctx, zone_id, body.changes())


@router.delete("/booking-zones/{zone_id}", status_code=204, tags=["booking-zones"])
async def delete_zone(zone_id: UUID, ctx: Manage) -> Response:
    """409 `bookings.zone_in_use` si alguna reserva la usa: desactivarla."""
    await logistics.delete_zone(ctx, zone_id)
    return Response(status_code=204)


@router.get("/booking-surcharges", tags=["booking-surcharges"])
async def list_surcharges(ctx: Member) -> list[SurchargeOut]:
    return await logistics.list_surcharges(ctx)


@router.post("/booking-surcharges", status_code=201, tags=["booking-surcharges"])
async def create_surcharge(body: SurchargeIn, ctx: Manage) -> SurchargeOut:
    """422 `bookings.surcharge_empty` si inicio = fin; 409 `bookings.surcharge_overlap` si se superpone
    con otra activa."""
    return await logistics.create_surcharge(ctx, body.data())


@router.patch("/booking-surcharges/{surcharge_id}", tags=["booking-surcharges"])
async def update_surcharge(surcharge_id: UUID, body: SurchargePatchIn, ctx: Manage) -> SurchargeOut:
    return await logistics.update_surcharge(ctx, surcharge_id, body.changes())


@router.delete("/booking-surcharges/{surcharge_id}", status_code=204, tags=["booking-surcharges"])
async def delete_surcharge(surcharge_id: UUID, ctx: Manage) -> Response:
    await logistics.delete_surcharge(ctx, surcharge_id)
    return Response(status_code=204)
