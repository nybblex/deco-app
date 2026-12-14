"""Reservas de ejemplo para el negocio `demo`: `python -m app.cli seed-demo-bookings --tenant demo`.

Necesita el catálogo de ejemplo (`seed-demo-catalog`): usa sus elementos y packs por código.
Idempotente: clientes por teléfono y reservas por (cliente, título); crea solo lo que falta y
nunca pisa lo que ya está. Las fechas son relativas al día en que se corre, en la zona del
negocio: de la semana pasada a las próximas 6 semanas, en todos los estados. Incluye dos
confirmadas que se solapan y agotan el stock de un elemento (ARC-001) y una cotización que, por
eso, hoy da conflicto.

Logística (R3a): tres zonas y dos franjas de recargo (por nombre; no pisa las que ya están).
Varias reservas tienen zona (y sus líneas de logística), una con montaje nocturno; las
cotizadas tienen vencimiento (una vence mañana y otra ya venció).

Cotización enviable (R3b): las cotizadas del seed tienen link activo (si nunca tuvieron uno: un
link que alguien revocó no vuelve), una está aceptada por el cliente y otra se aceptó y después
cambió (la aceptación quedó anulada). Solo sobre reservas cotizadas del seed que no tienen
ninguna aceptación: no pisa lo que ya pasó en el negocio.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import tenant_session
from app.core.errors import DomainError
from app.core.security import new_token, token_hash
from app.modules.bookings import customers as cust
from app.modules.bookings import logistics as lg
from app.modules.bookings import service
from app.modules.bookings import terms as qt
from app.modules.bookings.models import (
    Acceptance,
    Booking,
    Customer,
    Payment,
    QuoteLink,
    TimeSurcharge,
    Zone,
)
from app.modules.catalog import service as catalog
from app.modules.catalog.seed_demo import DEMO_SLUG, SeedRefused
from app.modules.platform import service as platform_service


class CatalogMissing(Exception):
    """Faltan elementos o packs del catálogo de ejemplo."""


# (nombre, teléfono, email, notas)
CUSTOMERS: Sequence[tuple[str, str, str | None, str | None]] = (
    ("Sofía Hernández", "7012-3456", "sofia.hernandez@example.com", None),
    ("Carlos Martínez", "7123-4567", None, None),
    ("Ana Lucía Rivas", "7234-5678", "analucia@example.com", "Prefiere que la contacten por WhatsApp."),
    ("Eventos Primavera", "2222-3333", "reservas@primavera.example.com", "Agencia: factura a nombre de la empresa."),
    ("Gabriela Flores", "7345-6789", None, None),
    ("José Alberto Mejía", "7456-7890", None, None),
    ("María José Castillo", "7567-8901", "mjcastillo@example.com", None),
    ("Fundación Luz", "2555-1234", "eventos@fundacionluz.example.com", "Evento anual de recaudación."),
)


# (nombre, ida, vuelta, montaje, desmontaje), en la moneda del negocio
ZONES: Sequence[tuple[str, str, str, str, str]] = (
    ("San Salvador centro", "25", "25", "40", "15"),
    ("Santa Tecla", "35", "35", "40", "15"),
    ("Fuera del área metropolitana", "60", "60", "50", "20"),
)
# (nombre, inicio, fin, extra en cada concepto)
SURCHARGES: Sequence[tuple[str, time, time, str]] = (
    ("Nocturno", time(19), time(0), "15"),
    ("Madrugada", time(0), time(6), "30"),
)
SSC, STE, FAM = (z[0] for z in ZONES)


@dataclass(frozen=True)
class DemoBooking:
    customer: str  # teléfono
    title: str
    day: int  # días desde hoy (el del evento)
    status: str
    lines: tuple[tuple[str, str, int], ...]  # ("item"|"pack", código, cantidad) o ("custom", descripción, precio)
    venue: str
    customs: tuple[tuple[str, str], ...] = ()  # (descripción, precio)
    payments: tuple[tuple[str, str, int, str], ...] = ()  # (tipo, "deposit"|"rest"|monto, día, medio)
    hours: tuple[int, int, int, int] = (9, 16, 23, 10)  # montaje, inicio, fin, retiro (día siguiente)
    cancel_reason: str | None = None
    zone: str | None = None
    quoted_ago: int = 0  # cotizadas: hace cuántos días se cotizó (para el vencimiento)
    # Cotizadas (R3b): "accepted" = aceptada por el cliente; "invalidated" = aceptada y después cambió.
    acceptance: str | None = None


BOOKINGS: Sequence[DemoBooking] = (
    DemoBooking("7012-3456", "Boda Hernández–López", -6, "completed",
                (("pack", "PK-BODA", 1), ("item", "LET-001", 1), ("item", "FLO-010", 1)), "Hotel Real, San Salvador",
                customs=(("Flete y armado", "40.00"),), zone=SSC,
                payments=(("deposit", "deposit", -30, "transfer"), ("balance", "rest", -6, "cash"))),
    DemoBooking("7345-6789", "Cumpleaños infantil de Mateo", -3, "completed",
                (("item", "ARC-003", 1), ("item", "ESF-A30", 6), ("item", "PED-001", 3)), "Casa de la familia, Antiguo Cuscatlán",
                payments=(("deposit", "deposit", -15, "transfer"), ("balance", "rest", -3, "transfer"))),
    DemoBooking("7234-5678", "Baby shower de Ana Lucía", 10, "cancelled",
                (("pack", "PK-BABY", 1),), "Salón Las Palmas",
                payments=(("deposit", "deposit", -10, "transfer"),), cancel_reason="Cambió la fecha del evento"),
    DemoBooking("7012-3456", "Quince años de Valeria", 5, "confirmed",
                (("item", "ARC-001", 2), ("item", "ESF-R40", 10), ("item", "ESF-R25", 10), ("item", "MES-002", 1),
                 ("item", "SIL-002", 2)), "Club Campestre, Santa Tecla",
                payments=(("deposit", "deposit", -8, "transfer"),), zone=STE),
    DemoBooking("2222-3333", "Lanzamiento de temporada Primavera", 5, "confirmed",
                (("item", "ARC-001", 1), ("item", "MES-003", 6), ("item", "ILU-001", 4)), "Centro de convenciones",
                payments=(("deposit", "deposit", -5, "card"),), hours=(7, 10, 14, 20)),
    DemoBooking("7234-5678", "Boda Rivas–Guzmán", 5, "quoted",
                (("item", "ARC-001", 1), ("item", "TEL-001", 4), ("item", "JAR-001", 10)), "Finca El Encanto",
                zone=FAM, quoted_ago=2, acceptance="invalidated"),
    DemoBooking("7345-6789", "Cumpleaños 30 de Gabriela", 12, "confirmed",
                (("pack", "PK-CUMPLE", 1),), "Terraza del edificio",
                customs=(("Descuento cliente frecuente", "-10.00"),), payments=(("deposit", "deposit", 1, "cash"),)),
    DemoBooking("7456-7890", "Baby shower de la familia Mejía", 19, "quoted",
                (("pack", "PK-BABY", 1), ("item", "TEL-001", 2)), "Restaurante La Pampa", acceptance="accepted"),
    DemoBooking("2555-1234", "Cena de gala Fundación Luz", 26, "confirmed",
                (("item", "MES-001", 4), ("item", "SIL-001", 40), ("item", "ILU-002", 6), ("item", "TEL-003", 4)),
                "Museo de Arte, San Salvador", zone=SSC, hours=(19, 21, 23, 2),  # montaje y retiro nocturnos
                payments=(("deposit", "deposit", -2, "transfer"), ("balance", "rest", 0, "transfer"))),
    DemoBooking("7567-8901", "Primera comunión de Isabella", 33, "draft",
                (("item", "PAN-001", 1), ("item", "JAR-003", 6)), "Parroquia y salón comunal"),
    DemoBooking("7123-4567", "Aniversario Martínez", 40, "confirmed",
                (("item", "LET-001", 1), ("item", "FLO-010", 1), ("item", "NEO-002", 1)), "Casa de playa, La Libertad",
                payments=(("deposit", "deposit", 0, "transfer"),), zone=FAM),
    DemoBooking("2222-3333", "Fiesta de fin de año corporativa", 16, "quoted",
                (("item", "MES-003", 10), ("item", "ILU-001", 6), ("item", "NEO-001", 1)), "Oficinas Primavera",
                hours=(14, 18, 23, 9), zone=SSC, quoted_ago=5),
)


def _when(today: date, tz: ZoneInfo, d: DemoBooking) -> tuple[datetime, datetime, datetime, datetime]:
    day = today + timedelta(days=d.day)
    setup, start, end, pickup = d.hours
    at = lambda day, h: datetime.combine(day, time(h), tz)
    return at(day, setup), at(day, start), at(day, end), at(day + timedelta(days=1), pickup)


async def _seed(s: AsyncSession, tenant: platform_service.TenantInfo) -> dict[str, int]:
    tid, tz = tenant.id, ZoneInfo(tenant.timezone)
    today = datetime.now(tz).date()
    created = {"zones": 0, "surcharges": 0, "customers": 0, "bookings": 0, "payments": 0, "quote links": 0,
               "acceptances": 0}
    zones = await _seed_logistics(s, tid, created)

    codes = {code for d in BOOKINGS for kind, code, _ in d.lines if kind == "item"}
    pack_codes = {code for d in BOOKINGS for kind, code, _ in d.lines if kind == "pack"}
    item_ids = await catalog.ids_by_code(s, tid, "item", codes)
    pack_ids = await catalog.ids_by_code(s, tid, "pack", pack_codes)
    items = {it.code: it for it in (await catalog.item_snapshots(s, tid, item_ids.values())).values()}
    packs = {p.code: p for p in (await catalog.pack_snapshots(s, tid, pack_ids.values())).values()}
    missing = sorted((codes - set(items)) | (pack_codes - set(packs)))
    if missing:
        raise CatalogMissing(", ".join(missing))

    customers: dict[str, UUID] = {}
    for name, phone, email, notes in CUSTOMERS:
        normalized = cust.normalize_phone(phone, tenant.country)
        cid = await s.scalar(select(Customer.id).where(Customer.tenant_id == tid, Customer.phone == normalized))
        if cid is None:
            c = Customer(tenant_id=tid, name=name, phone=normalized, email=email, notes=notes)
            s.add(c)
            await s.flush()
            cid = c.id
            created["customers"] += 1
        customers[phone] = cid

    st = await service._settings(s, tid, lock=True)
    for d in BOOKINGS:
        cid = customers[d.customer]
        if await s.scalar(select(Booking.id).where(
            Booking.tenant_id == tid, Booking.customer_id == cid, Booking.title == d.title,
        )):
            continue
        setup, start, end, pickup = _when(today, tz, d)
        b = Booking(
            tenant_id=tid, number=st.next_number, customer_id=cid, title=d.title, status="draft",
            setup_start=setup, event_start=start, event_end=end, pickup_end=pickup, venue_address=d.venue,
            deposit_percent=st.deposit_percent, zone_id=zones[d.zone] if d.zone else None,
        )
        st.next_number += 1
        s.add(b)
        await s.flush()
        # Lo archivado no se agrega (regla del servicio): si alguien lo archivó, queda afuera.
        lines: list[dict[str, Any]] = []
        for kind, code, qty in d.lines:
            snap = items[code] if kind == "item" else packs[code]
            if snap.status == "active":
                lines.append({"kind": kind, f"{kind}_id": snap.id, "quantity": qty})
        lines += [{"kind": "custom", "description": desc, "unit_price": price, "quantity": 1} for desc, price in d.customs]
        plans, removed = await service._plan_lines(s, tid, b, lines, item_lock="key_share")
        await service._write_lines(s, tid, b, plans, removed)
        await service._regenerate_logistics(s, tenant, b, service.Warnings())
        await service._recompute_totals(s, tid, b)

        b.status = d.status
        if d.status == "quoted":
            quoted_on = datetime.combine(today - timedelta(days=d.quoted_ago), time(12), tz)
            b.quote_expires_at = service.quote_expiry(quoted_on, tz, st.quote_validity_days)
        if d.status != "draft":
            b.quote_version = 1
            b.quote_issued_at = datetime.combine(today - timedelta(days=d.quoted_ago), time(12), tz)
        if d.status in ("confirmed", "completed"):
            b.confirmed_at = setup - timedelta(days=20)
        if d.status == "completed":
            b.completed_at = pickup + timedelta(days=1)
        if d.status == "cancelled":
            b.cancelled_at = datetime.combine(today - timedelta(days=2), time(11), tz)
            b.cancel_reason, b.deposit_retained = d.cancel_reason, st.retain_deposit_on_cancel
        paid = Decimal(0)
        for kind, amount, day, method in d.payments:
            value = b.deposit_amount if amount == "deposit" else (b.total - paid if amount == "rest" else Decimal(amount))
            if value <= 0:
                continue
            s.add(Payment(
                tenant_id=tid, booking_id=b.id, kind=kind, amount=value,
                paid_on=min(today + timedelta(days=day), today), method=method,
            ))
            paid += value
            created["payments"] += 1
        await s.flush()
        created["bookings"] += 1
    await _seed_quotes(s, tenant, customers, st, created)
    return created


async def _seed_quotes(
    s: AsyncSession, tenant: platform_service.TenantInfo, customers: dict[str, UUID], st: Any, created: dict[str, int],
) -> None:
    """Links y aceptaciones de las cotizadas del seed (R3b)."""
    tid, tz = tenant.id, ZoneInfo(tenant.timezone)
    for d in BOOKINGS:
        if d.status != "quoted":
            continue
        b = await s.scalar(select(Booking).where(
            Booking.tenant_id == tid, Booking.customer_id == customers[d.customer], Booking.title == d.title,
            Booking.status == "quoted",
        ))
        if b is None:
            continue
        if await s.scalar(select(QuoteLink.id).where(QuoteLink.tenant_id == tid, QuoteLink.booking_id == b.id)) is None:
            token = new_token()
            s.add(QuoteLink(tenant_id=tid, booking_id=b.id, token=token, token_hash=token_hash(token)))
            created["quote links"] += 1
        if d.acceptance is None or await s.scalar(select(Acceptance.id).where(
            Acceptance.tenant_id == tid, Acceptance.booking_id == b.id,
        )) is not None:
            continue
        name = (await s.scalar(select(Customer.name).where(Customer.tenant_id == tid, Customer.id == b.customer_id)))
        accepted_at = datetime.now(tz) - timedelta(hours=20)
        expires = b.quote_expires_at.astimezone(tz).date() if b.quote_expires_at else None
        text = qt.render(qt.effective(st.quote_terms, tenant.default_locale), qt.values(
            business_name=tenant.name, expires_on=expires, deposit_amount=b.deposit_amount,
            deposit_percent=b.deposit_percent, total=b.total, currency=tenant.currency, locale=tenant.default_locale,
        ))
        s.add(Acceptance(
            tenant_id=tid, booking_id=b.id, quote_version=b.quote_version, accepted_at=accepted_at, total=b.total,
            deposit_amount=b.deposit_amount, terms_text=text, customer_name=name or "Cliente",
            user_agent="seed-demo-bookings",
        ))
        if d.acceptance == "accepted":
            b.accepted_at = accepted_at
        else:  # después de aceptarla, cambió (p. ej., otra fecha de montaje): versión nueva, sin aceptación
            b.quote_version += 1
            b.quote_issued_at = accepted_at + timedelta(hours=4)
            b.accepted_at = None
        created["acceptances"] += 1
    await s.flush()


async def _seed_logistics(s: AsyncSession, tid: UUID, created: dict[str, int]) -> dict[str, UUID]:
    """Zonas y franjas por nombre (sin distinguir mayúsculas); devuelve el id de cada zona."""
    out: dict[str, UUID] = {}
    last = await s.scalar(select(func.max(Zone.sort_order)).where(Zone.tenant_id == tid))
    order = -1 if last is None else last
    for name, out_, back, setup, teardown in ZONES:
        zid = await s.scalar(select(Zone.id).where(Zone.tenant_id == tid, func.lower(Zone.name) == name.lower()))
        if zid is None:
            order += 1
            z = Zone(tenant_id=tid, name=name, sort_order=order, transport_out_price=Decimal(out_),
                     transport_back_price=Decimal(back), setup_price=Decimal(setup), teardown_price=Decimal(teardown))
            s.add(z)
            await s.flush()
            zid = z.id
            created["zones"] += 1
        out[name] = zid
    for name, start, end, extra in SURCHARGES:
        if await s.scalar(select(TimeSurcharge.id).where(
            TimeSurcharge.tenant_id == tid, func.lower(TimeSurcharge.name) == name.lower(),
        )) is None:
            # Si choca con una franja activa que cargó el negocio, entra desactivada (no se superponen).
            active = [(r.start_time, r.end_time) for r in (await s.scalars(select(TimeSurcharge).where(
                TimeSurcharge.tenant_id == tid, TimeSurcharge.active.is_(True),
            ))).all()]
            value = Decimal(extra)
            s.add(TimeSurcharge(
                tenant_id=tid, name=name, start_time=start, end_time=end,
                active=not any(lg.bands_overlap((start, end), other) for other in active),
                transport_out_extra=value, transport_back_extra=value, setup_extra=value, teardown_extra=value,
            ))
            await s.flush()
            created["surcharges"] += 1
    await s.flush()
    return out


async def seed_demo_bookings(slug: str, force: bool = False) -> dict[str, Any]:
    """Siembra las reservas de ejemplo. Se niega (SeedRefused) si el negocio no es `demo`, salvo
    `force`; CatalogMissing si falta el catálogo de ejemplo. Devuelve lo que creó."""
    tenant = await platform_service.get_tenant_by_slug(slug)
    if tenant is None:
        raise DomainError("platform.tenant_not_found", {"slug": slug}, status_code=404)
    if tenant.slug != DEMO_SLUG and not force:
        raise SeedRefused(tenant.slug)
    async with tenant_session(tenant.id) as s:
        created = await _seed(s, tenant)
        if any(created.values()):
            s.add(platform_service.audit_entry(
                tenant_id=tenant.id, action="bookings.demo_seeded", entity="bookings", data=created,
            ))
    return {"tenant": tenant.slug, **created}
