"""API pública del módulo bookings: clientes, reservas, líneas, disponibilidad, pagos y configuración.

Todo corre en `ctx.session()` (RLS del negocio): un id de otro negocio da 404, y las FKs
compuestas impiden apuntar a él aunque el servicio se equivoque. El catálogo se lee y se bloquea
por su API pública (`catalog.service`), nunca con consultas a sus tablas.

Permisos: los pone la guarda del endpoint (leer: ANY_MEMBER; escribir: SELL), salvo lo que
depende del dato y se chequea acá: forzar sobreventa y cancelar una confirmada exigen MANAGE.

Montos: Decimal adentro, strings con dos decimales en la API. Instantes: `timestamptz`; salen en
la zona horaria del negocio, con su offset.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import platform_session, tenant_session
from app.core.errors import DomainError
from app.modules.bookings import availability as av
from app.modules.bookings import customers as cust
from app.modules.bookings import logistics as lg
from app.modules.bookings import terms as qt
from app.modules.bookings.models import (
    Acceptance,
    Booking,
    BookingLine,
    Customer,
    LineComponent,
    Payment,
    QuoteLink,
    Settings,
    Zone,
)
from app.modules.catalog import service as catalog
from app.modules.platform.deps import MANAGE, TenantContext
from app.modules.platform.models import Tenant
from app.modules.platform.service import TenantInfo, audit_entry, like_pattern

BOOKING_STATUSES = ("draft", "quoted", "confirmed", "completed", "cancelled")  # = migración 0007
LINE_KINDS = ("item", "pack", "custom", "logistics", "logistics_surcharge")  # = migración 0008
LOGISTICS_KINDS = frozenset({"logistics", "logistics_surcharge"})
FREE_KINDS = frozenset({"custom"}) | LOGISTICS_KINDS  # sin elemento ni pack
RECALC_STATUSES = ("draft", "quoted")  # la logística se regenera; en las demás queda congelada
# Lo que ve el cliente en la cotización: si cambia mientras está cotizada, sube la versión.
CLIENT_VISIBLE = frozenset({
    "setup_start", "event_start", "event_end", "pickup_end", "zone_id", "customer_id", "title", "venue_address",
    "deposit_percent", "deposit_amount", "lines",
})
PAYMENT_KINDS = ("deposit", "balance", "other", "refund")
PAYMENT_METHODS = ("transfer", "cash", "card", "other")

ACTIVE = ("draft", "quoted", "confirmed")  # editables, con disponibilidad y avisos
TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"quoted", "cancelled"}),
    "quoted": frozenset({"confirmed", "cancelled"}),
    "confirmed": frozenset({"quoted", "completed", "cancelled"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
}
AUTOCOMPLETE_AFTER = timedelta(hours=24)  # el cron completa las confirmadas con pickup_end más viejo
WINDOW_MAX = timedelta(days=400)  # disponibilidad y calendario
ITEMS_MAX = 200
BOOKING_SORTS = {
    "number": (Booking.number, False), "-number": (Booking.number, True),
    "setup_start": (Booking.setup_start, False), "-setup_start": (Booking.setup_start, True),
    "event_start": (Booking.event_start, False), "-event_start": (Booking.event_start, True),
    "updated_at": (Booking.updated_at, False), "-updated_at": (Booking.updated_at, True),
}
CENT = Decimal("0.01")


async def after_lock(rule: str) -> None:
    """Punto de enganche para tests de concurrencia: se llama con los elementos ya bloqueados
    ("stock"). En producción no hace nada."""
    return


# ------------------------------------------------------------------------- helpers


def money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def parse_money(value: str) -> Decimal:
    """El formato ya lo validó el schema."""
    return Decimal(value).quantize(CENT)


def booking_code(number: int) -> str:
    return f"R-{number:04d}"


def tenant_tz(ctx: TenantContext) -> ZoneInfo:
    return ZoneInfo(ctx.tenant.timezone)


def _iso(dt: datetime | None, tz: ZoneInfo) -> str | None:
    return None if dt is None else dt.astimezone(tz).isoformat()


def _opt_text(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _title(value: str | None) -> str:
    value = " ".join((value or "").split())
    if not value:
        raise DomainError("bookings.title_required")
    return value


def parse_bound(value: str | None, tz: ZoneInfo, *, name: str, end: bool = False) -> datetime | None:
    """Borde de una ventana en un query param: fecha (`2026-12-19`, el día en la zona del negocio;
    como fin, incluye ese día entero) o instante ISO 8601 (sin offset = hora del negocio)."""
    if value is None or not value.strip():
        return None
    value = value.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            d = date.fromisoformat(value) + (timedelta(days=1) if end else timedelta())
            return datetime.combine(d, time(), tz)
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise DomainError("common.invalid_request", {"fields": [name]}, status_code=422) from None
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)


def check_window(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    if start is None or end is None or start >= end:
        raise DomainError("bookings.window_invalid")
    if end - start > WINDOW_MAX:
        raise DomainError("bookings.window_too_long", {"max_days": WINDOW_MAX.days})
    return start, end


def _check_dates(setup_start: datetime, event_start: datetime, event_end: datetime, pickup_end: datetime) -> None:
    if not (setup_start <= event_start < event_end <= pickup_end):
        raise DomainError("bookings.dates_out_of_order")


def _require_manage(ctx: TenantContext) -> None:
    if ctx.role not in MANAGE:
        raise DomainError("auth.forbidden", status_code=403)


@dataclass
class Warnings:
    items: list[dict[str, Any]] = field(default_factory=list)

    def add(self, code: str, **params: Any) -> None:
        self.items.append({"code": code, "params": params})


# ======================================================================= settings


async def _settings(s: AsyncSession, tenant_id: UUID, *, lock: bool = False) -> Settings:
    """La fila del negocio; se crea con los defaults la primera vez."""
    await s.execute(insert(Settings).values(tenant_id=tenant_id).on_conflict_do_nothing())
    q = select(Settings).where(Settings.tenant_id == tenant_id)
    return await s.scalar(q.with_for_update() if lock else q)


def _settings_payload(st: Settings) -> dict[str, Any]:
    return {
        "deposit_percent": money(st.deposit_percent), "retain_deposit_on_cancel": st.retain_deposit_on_cancel,
        "next_number": st.next_number, "next_code": booking_code(st.next_number),
        "quote_validity_days": st.quote_validity_days, "setup_duration_minutes": st.setup_duration_minutes,
        "teardown_duration_minutes": st.teardown_duration_minutes,
        "quote_terms": st.quote_terms, "contact_phone": st.contact_phone,
    }


_SETTINGS_INTS = ("quote_validity_days", "setup_duration_minutes", "teardown_duration_minutes")


async def get_settings(ctx: TenantContext) -> dict[str, Any]:
    async with ctx.session() as s:
        return _settings_payload(await _settings(s, ctx.tenant.id))


async def update_settings(ctx: TenantContext, changes: dict[str, Any]) -> dict[str, Any]:
    async with ctx.session() as s:
        st = await _settings(s, ctx.tenant.id, lock=True)
        changed = {}
        if changes.get("deposit_percent") is not None:
            pct = _percent(changes["deposit_percent"])
            if pct != st.deposit_percent:
                changed["deposit_percent"] = {"from": money(st.deposit_percent), "to": money(pct)}
                st.deposit_percent = pct
        if changes.get("retain_deposit_on_cancel") is not None and (
            changes["retain_deposit_on_cancel"] != st.retain_deposit_on_cancel
        ):
            changed["retain_deposit_on_cancel"] = {"from": st.retain_deposit_on_cancel,
                                                   "to": changes["retain_deposit_on_cancel"]}
            st.retain_deposit_on_cancel = changes["retain_deposit_on_cancel"]
        for key in _SETTINGS_INTS:  # los rangos los valida el schema (y un CHECK)
            if changes.get(key) is not None and changes[key] != getattr(st, key):
                changed[key] = {"from": getattr(st, key), "to": changes[key]}
                setattr(st, key, changes[key])
        if "contact_phone" in changes:
            phone = cust.normalize_phone(changes["contact_phone"], ctx.tenant.country)
            if phone != st.contact_phone:
                changed["contact_phone"] = {"from": st.contact_phone, "to": phone}
                st.contact_phone = phone
        if "quote_terms" in changes:
            text = qt.clean(changes["quote_terms"])
            if text != st.quote_terms:
                st.quote_terms = text
                # Las condiciones las ve el cliente: las cotizaciones abiertas pasan a otra versión.
                bumped = (await s.execute(
                    update(Booking).where(Booking.tenant_id == ctx.tenant.id, Booking.status == "quoted")
                    .values(quote_version=Booking.quote_version + 1, quote_issued_at=func.now(), accepted_at=None)
                    .returning(Booking.id)
                )).all()
                changed["quote_terms"] = {"default": text is None, "quotes_updated": len(bumped)}
        await s.flush()
        await s.refresh(st)
        if changed:
            s.add(ctx.audit("bookings.settings_updated", "bookings_settings", None, changed))
        return _settings_payload(st)


def _percent(value: str) -> Decimal:
    pct = Decimal(value).quantize(CENT)
    if pct > 100:
        raise DomainError("bookings.deposit_percent_invalid")
    return pct


# ======================================================================= clientes

create_customer = cust.create_customer
list_customers = cust.list_customers
update_customer = cust.update_customer
delete_customer = cust.delete_customer
normalize_phone = cust.normalize_phone


async def get_customer(ctx: TenantContext, customer_id: UUID) -> dict[str, Any]:
    """Con sus reservas (las más nuevas primero)."""
    tid, tz = ctx.tenant.id, tenant_tz(ctx)
    async with ctx.session() as s:
        c = await cust.get_row(s, tid, customer_id)
        rows = (await s.scalars(
            select(Booking).where(Booking.tenant_id == tid, Booking.customer_id == c.id).order_by(Booking.number.desc())
        )).all()
        summaries = await _summaries(s, ctx, list(rows), tz)
        stats = (await cust.booking_stats(s, tid, [c.id])).get(c.id, cust.Stats())
        return {**cust.payload(c, stats, tz), "bookings": summaries}


# ===================================================================== reservas


async def _booking(s: AsyncSession, tenant_id: UUID, booking_id: UUID, *, lock: bool = False) -> Booking:
    q = select(Booking).where(Booking.id == booking_id, Booking.tenant_id == tenant_id)
    b = await s.scalar(q.with_for_update() if lock else q)
    if b is None:
        raise DomainError("bookings.booking_not_found", status_code=404)
    return b


def _window(b: Booking) -> av.BookingWindow:
    return av.BookingWindow(b.id, b.setup_start, b.pickup_end)


@dataclass(frozen=True)
class Money:
    paid: Decimal  # Σ pagos que no son devolución − Σ devoluciones
    refunded: Decimal
    deposit_paid: Decimal


async def _payments_totals(s: AsyncSession, tenant_id: UUID, ids: list[UUID]) -> dict[UUID, Money]:
    out = {bid: Money(Decimal(0), Decimal(0), Decimal(0)) for bid in ids}
    if not ids:
        return out
    rows = await s.execute(
        select(Payment.booking_id, Payment.kind, func.sum(Payment.amount))
        .where(Payment.tenant_id == tenant_id, Payment.booking_id.in_(ids)).group_by(Payment.booking_id, Payment.kind)
    )
    sums: dict[UUID, dict[str, Decimal]] = {bid: {} for bid in ids}
    for bid, kind, total in rows.all():
        sums[bid][kind] = total
    for bid, k in sums.items():
        refunded = k.get("refund", Decimal(0))
        received = sum((v for kind, v in k.items() if kind != "refund"), Decimal(0))
        out[bid] = Money(received - refunded, refunded, k.get("deposit", Decimal(0)))
    return out


async def _summaries(s: AsyncSession, ctx: TenantContext, rows: list[Booking], tz: ZoneInfo) -> list[dict[str, Any]]:
    tid = ctx.tenant.id
    ids = [b.id for b in rows]
    custs = {c.id: c for c in (await s.scalars(
        select(Customer).where(Customer.tenant_id == tid, Customer.id.in_({b.customer_id for b in rows}))
    )).all()} if rows else {}
    pays = await _payments_totals(s, tid, ids)
    active = [b for b in rows if b.status in ACTIVE]
    short = await av.shortages(s, tid, [_window(b) for b in active])
    return [_summary(b, custs[b.customer_id], pays[b.id], bool(short.get(b.id)), ctx.tenant.currency, tz) for b in rows]


def _summary(b: Booking, c: Customer, m: Money, has_conflict: bool, currency: str, tz: ZoneInfo) -> dict[str, Any]:
    return {
        "id": str(b.id), "number": b.number, "code": booking_code(b.number), "title": b.title, "status": b.status,
        "customer": cust.ref(c),
        "setup_start": _iso(b.setup_start, tz), "event_start": _iso(b.event_start, tz),
        "event_end": _iso(b.event_end, tz), "pickup_end": _iso(b.pickup_end, tz),
        "venue_address": b.venue_address, "currency": currency,
        "total": money(b.total), "deposit_amount": money(b.deposit_amount), "paid_total": money(m.paid),
        "balance": money(b.total - m.paid), "has_conflict": has_conflict, "overbooking_forced": b.overbooking_forced,
        "quote_expires_at": _iso(b.quote_expires_at, tz),
        "quote_version": b.quote_version, "accepted_at": _iso(b.accepted_at, tz),
        "created_at": _iso(b.created_at, tz), "updated_at": _iso(b.updated_at, tz),
    }


async def _detail(s: AsyncSession, ctx: TenantContext, booking_id: UUID, warnings: Warnings | None = None) -> dict:
    """Reserva con cliente, líneas (con su disponibilidad), pagos, saldo y avisos."""
    tid, tz = ctx.tenant.id, tenant_tz(ctx)
    b = await _booking(s, tid, booking_id)
    await s.refresh(b)
    c = await cust.get_row(s, tid, b.customer_id)
    lines = (await s.scalars(
        select(BookingLine).where(BookingLine.tenant_id == tid, BookingLine.booking_id == b.id)
        .order_by(BookingLine.position, BookingLine.created_at)
    )).all()
    comps: dict[UUID, list[LineComponent]] = {line.id: [] for line in lines}
    if lines:
        for comp in (await s.scalars(
            select(LineComponent).where(LineComponent.tenant_id == tid, LineComponent.line_id.in_(list(comps)))
        )).all():
            comps[comp.line_id].append(comp)
    item_ids = {line.item_id for line in lines if line.item_id} | {cp.item_id for cs in comps.values() for cp in cs}
    items = await catalog.item_snapshots(s, tid, item_ids)
    packs = await catalog.pack_snapshots(s, tid, {line.pack_id for line in lines if line.pack_id})
    payments = (await s.scalars(
        select(Payment).where(Payment.tenant_id == tid, Payment.booking_id == b.id)
        .order_by(Payment.paid_on, Payment.created_at)
    )).all()
    m = (await _payments_totals(s, tid, [b.id]))[b.id]
    zone = await s.scalar(select(Zone).where(Zone.tenant_id == tid, Zone.id == b.zone_id)) if b.zone_id else None
    link = await s.scalar(select(QuoteLink.id).where(
        QuoteLink.tenant_id == tid, QuoteLink.booking_id == b.id, QuoteLink.revoked_at.is_(None),
    ))
    acceptance = await s.scalar(
        select(Acceptance).where(Acceptance.tenant_id == tid, Acceptance.booking_id == b.id)
        .order_by(Acceptance.accepted_at.desc()).limit(1)
    )

    # Disponibilidad: lo que necesita la reserva contra lo que dejan las otras confirmadas.
    needs = (await av.booking_needs(s, tid, [b.id]))[b.id]
    avail: dict[UUID, dict[str, Any]] = {}
    warnings = warnings or Warnings()
    if b.status in ACTIVE and needs:
        others = await av.availability(s, tid, needs, b.setup_start, b.pickup_end, exclude_booking_id=b.id)
        for iid, a in sorted(others.items(), key=lambda kv: kv[1].item.name):
            ok = needs[iid] <= a.available
            avail[iid] = {
                "item_id": str(iid), "needed": needs[iid], "stock": a.item.stock_quantity,
                "reserved": a.peak_reserved, "available": a.available, "conflict": not ok,
            }
            if not ok:
                warnings.add(
                    "bookings.warning.insufficient_stock", item_id=str(iid), name=a.item.name, item_code=a.item.code,
                    needed=needs[iid], available=a.available,
                )
    if b.deposit_amount > b.total:
        warnings.add("bookings.warning.deposit_above_total", deposit=money(b.deposit_amount), total=money(b.total))

    def item_ref(iid: UUID) -> dict[str, Any]:
        it = items[iid]
        return {"id": str(it.id), "code": it.code, "name": it.name, "status": it.status}

    def line_out(line: BookingLine) -> dict[str, Any]:
        refs = [line.item_id] if line.item_id else [cp.item_id for cp in comps[line.id]]
        pack = packs.get(line.pack_id) if line.pack_id else None
        return {
            "id": str(line.id), "position": line.position, "kind": line.kind,
            "item": item_ref(line.item_id) if line.item_id else None,
            "pack": {"id": str(pack.id), "code": pack.code, "name": pack.name, "status": pack.status} if pack else None,
            "description": line.description, "quantity": line.quantity,
            "unit_price": money(line.unit_price), "line_total": money(line.line_total),
            "logistics_concept": line.logistics_concept, "edited": line.edited,
            # Precio de hoy en el catálogo (referencia: el de la línea queda congelado).
            "catalog_price": money(items[line.item_id].rental_price) if line.item_id
            else money(pack.price) if pack else None,
            "components": [
                {"item": item_ref(cp.item_id), "quantity": cp.quantity, "total_quantity": cp.quantity * line.quantity}
                for cp in sorted(comps[line.id], key=lambda cp: items[cp.item_id].name)
            ],
            "availability": [avail[iid] for iid in refs if iid in avail],
        }

    return {
        **_summary(b, c, m, any(a["conflict"] for a in avail.values()), ctx.tenant.currency, tz),
        "venue_notes": b.venue_notes, "notes": b.notes,
        "zone": lg.zone_ref(zone) if zone else None,
        # Una línea de logística editada a mano se pisa si se recalcula (la pantalla avisa antes).
        "logistics_edited": any(line.edited for line in lines if line.kind in LOGISTICS_KINDS),
        "subtotal": money(b.subtotal), "discount_total": money(b.discount_total),
        "deposit_percent": money(b.deposit_percent), "deposit_manual": b.deposit_manual,
        "deposit_paid": money(m.deposit_paid), "refunded_total": money(m.refunded),
        "confirmed_at": _iso(b.confirmed_at, tz), "completed_at": _iso(b.completed_at, tz),
        "cancelled_at": _iso(b.cancelled_at, tz), "cancel_reason": b.cancel_reason,
        "deposit_retained": b.deposit_retained,
        "quote_issued_at": _iso(b.quote_issued_at, tz),
        "quote_link_active": link is not None,
        # La última aceptación del cliente (vigente si `accepted_at` no es null; si no, la anuló
        # un cambio posterior).
        "last_acceptance": {
            "customer_name": acceptance.customer_name, "accepted_at": _iso(acceptance.accepted_at, tz),
            "quote_version": acceptance.quote_version,
        } if acceptance else None,
        "lines": [line_out(line) for line in lines],
        "payments": [_payment_payload(p, tz) for p in payments],
        "warnings": warnings.items,
    }


def _payment_payload(p: Payment, tz: ZoneInfo) -> dict[str, Any]:
    return {
        "id": str(p.id), "kind": p.kind, "amount": money(p.amount), "paid_on": p.paid_on.isoformat(),
        "method": p.method, "note": p.note, "created_at": _iso(p.created_at, tz),
    }


async def get_booking(ctx: TenantContext, booking_id: UUID) -> dict[str, Any]:
    async with ctx.session() as s:
        return await _detail(s, ctx, booking_id)


# ------------------------------------------------------------------------- listado


@dataclass(frozen=True)
class BookingFilters:
    statuses: tuple[str, ...] = ()
    start: datetime | None = None  # las que se solapan con [start, end)
    end: datetime | None = None
    customer_id: UUID | None = None
    q: str | None = None
    conflict: bool | None = None
    awaiting_deposit: bool = False  # cotizadas que el cliente aceptó (falta registrar la seña)
    sort: str = "-number"


def _phone_digits(q: str) -> list:
    """El teléfono escrito con espacios o guiones ("7012 3456") contra el guardado ("+50370123456")."""
    digits = re.sub(r"\D", "", q)
    if len(digits) < 4:
        return []
    return [func.regexp_replace(Customer.phone, r"\D", "", "g").like(f"%{digits}%")]


_NUMBER_Q = re.compile(r"^\s*(?:r-?)?0*(\d{1,9})\s*$", re.IGNORECASE)


async def list_bookings(ctx: TenantContext, f: BookingFilters, limit: int, offset: int) -> dict[str, Any]:
    tid, tz = ctx.tenant.id, tenant_tz(ctx)
    conds = [Booking.tenant_id == tid]
    if f.statuses:
        conds.append(Booking.status.in_(f.statuses))
    if f.start is not None:
        conds.append(Booking.pickup_end > f.start)
    if f.end is not None:
        conds.append(Booking.setup_start < f.end)
    if f.customer_id is not None:
        conds.append(Booking.customer_id == f.customer_id)
    if f.awaiting_deposit:
        conds += [Booking.status == "quoted", Booking.accepted_at.is_not(None)]
    if f.q and f.q.strip():
        p = like_pattern(f.q)
        options = [
            Booking.title.ilike(p, escape="\\"),
            Booking.customer_id.in_(select(Customer.id).where(
                Customer.tenant_id == tid,
                or_(Customer.name.ilike(p, escape="\\"), Customer.phone.ilike(p, escape="\\"), *_phone_digits(f.q)),
            )),
        ]
        m = _NUMBER_Q.match(f.q)
        if m:
            options.append(Booking.number == int(m.group(1)))
        conds.append(or_(*options))
    col, desc = BOOKING_SORTS[f.sort]
    order = [col.desc() if desc else col.asc(), Booking.number.desc()]
    async with ctx.session() as s:
        if f.conflict is not None:
            # "Con conflicto" se calcula (no es una columna): sobre las activas que pasan los demás filtros.
            candidates = (await s.scalars(select(Booking).where(*conds, Booking.status.in_(ACTIVE)))).all()
            short = await av.shortages(s, tid, [_window(b) for b in candidates])
            with_conflict = [b.id for b in candidates if short[b.id]]
            if f.conflict:
                conds.append(Booking.id.in_(with_conflict))
            else:
                conds.append(Booking.id.not_in(with_conflict) if with_conflict else Booking.id.is_not(None))
        total = await s.scalar(select(func.count()).select_from(Booking).where(*conds))
        rows = (await s.scalars(select(Booking).where(*conds).order_by(*order).limit(limit).offset(offset))).all()
        return {
            "items": await _summaries(s, ctx, list(rows), tz), "total": int(total or 0), "limit": limit,
            "offset": offset,
        }


async def upcoming(ctx: TenantContext, days: int, now: datetime | None = None) -> list[dict[str, Any]]:
    """Cotizadas y confirmadas que ocurren (montaje a retiro) entre ahora y `days` días."""
    tid, tz = ctx.tenant.id, tenant_tz(ctx)
    now = now or datetime.now(UTC)
    async with ctx.session() as s:
        rows = (await s.scalars(
            select(Booking).where(
                Booking.tenant_id == tid, Booking.status.in_(("quoted", "confirmed")),
                Booking.pickup_end > now, Booking.setup_start < now + timedelta(days=days),
            ).order_by(Booking.event_start, Booking.number).limit(100)
        )).all()
        return await _summaries(s, ctx, list(rows), tz)


# ----------------------------------------------------------------------- líneas


@dataclass
class _LinePlan:
    """Una línea como va a quedar."""

    existing: BookingLine | None
    kind: str
    item_id: UUID | None
    pack_id: UUID | None
    description: str
    quantity: int
    unit_price: Decimal
    components: tuple[tuple[UUID, int], ...] = ()
    concept: str | None = None  # solo logística
    edited: bool = False


async def _plan_lines(
    s: AsyncSession, tid: UUID, b: Booking, lines_in: Sequence[dict[str, Any]], *, item_lock: catalog.LockMode,
    can_manage: bool = False,
) -> tuple[list[_LinePlan], list[BookingLine]]:
    """Valida las líneas pedidas y bloquea lo del catálogo que se va a referenciar.

    - Con `id`: una línea existente; conserva tipo, elemento o pack, precio congelado y la copia
      de componentes. Cambian la cantidad, la descripción y, si es libre, el precio.
    - Sin `id`: nueva. `item`/`pack` toma el precio vigente y (pack) copia sus componentes;
      no se pueden agregar archivados.
    Las existentes que no vienen se borran.

    Logística (`logistics*`): las genera el servicio, nunca este PUT. Con `id` se respetan (solo
    MANAGE cambia precio y descripción, y la línea queda `edited`; la cantidad no cambia); sin
    `id` se ignoran; las existentes que no vienen se conservan, al final.
    """
    lines_in = [d for d in lines_in if d.get("id") is not None or d.get("kind") not in LOGISTICS_KINDS]
    current = {line.id: line for line in (await s.scalars(
        select(BookingLine).where(BookingLine.tenant_id == tid, BookingLine.booking_id == b.id)
    )).all()}
    current_comps: dict[UUID, list[LineComponent]] = {lid: [] for lid in current}
    if current:
        for cp in (await s.scalars(
            select(LineComponent).where(LineComponent.tenant_id == tid, LineComponent.line_id.in_(list(current)))
        )).all():
            current_comps[cp.line_id].append(cp)

    seen: set[UUID] = set()
    for data in lines_in:
        if data.get("id") is not None:
            if data["id"] not in current:
                raise DomainError("bookings.line_not_found", status_code=404)
            if data["id"] in seen:
                raise DomainError("bookings.line_duplicate")
            seen.add(data["id"])

    new_packs = {d["pack_id"] for d in lines_in if d.get("id") is None and d["kind"] == "pack"}
    packs = await catalog.pack_snapshots(s, tid, new_packs, lock="key_share")
    if len(packs) != len(new_packs):
        raise DomainError("bookings.pack_not_found", status_code=404)
    new_items = {d["item_id"] for d in lines_in if d.get("id") is None and d["kind"] == "item"}
    to_lock = new_items | {iid for p in packs.values() for iid, _ in p.components}
    if item_lock == "update":  # reserva confirmada: también lo que ya tiene (se revalida todo)
        to_lock |= {line.item_id for line in current.values() if line.item_id}
        to_lock |= {cp.item_id for cs in current_comps.values() for cp in cs}
    items = await catalog.item_snapshots(s, tid, to_lock, lock=item_lock)
    if not new_items <= set(items):
        raise DomainError("bookings.item_not_found", status_code=404)
    if item_lock == "update":
        await after_lock("stock")

    plans: list[_LinePlan] = []
    for data in lines_in:
        quantity = data["quantity"]
        if data.get("id") is not None and current[data["id"]].kind in LOGISTICS_KINDS:
            plans.append(_logistics_plan(current[data["id"]], data, can_manage))
        elif data.get("id") is not None:
            line = current[data["id"]]
            price = line.unit_price
            if data.get("unit_price") is not None:
                if line.kind != "custom":
                    raise DomainError("bookings.line_price_not_editable")
                price = parse_money(data["unit_price"])
            description = _opt_text(data.get("description")) or line.description
            comps = tuple((cp.item_id, cp.quantity) for cp in current_comps[line.id])
            plans.append(_LinePlan(line, line.kind, line.item_id, line.pack_id, description, quantity, price, comps))
        elif data["kind"] == "item":
            it = items[data["item_id"]]
            if it.status != "active":
                raise DomainError("bookings.item_archived", {"name": it.name}, status_code=409)
            description = _opt_text(data.get("description")) or it.name
            plans.append(_LinePlan(None, "item", it.id, None, description, quantity, it.rental_price))
        elif data["kind"] == "pack":
            p = packs[data["pack_id"]]
            if p.status != "active":
                raise DomainError("bookings.pack_archived", {"name": p.name}, status_code=409)
            description = _opt_text(data.get("description")) or p.name
            plans.append(_LinePlan(None, "pack", None, p.id, description, quantity, p.price, p.components))
        else:
            description = _opt_text(data.get("description"))
            if description is None:
                raise DomainError("bookings.line_description_required")
            plans.append(_LinePlan(None, "custom", None, None, description, quantity, parse_money(data["unit_price"])))
    kept = sorted((line for lid, line in current.items() if lid not in seen and line.kind in LOGISTICS_KINDS),
                  key=lambda line: (line.position, line.created_at))
    plans += [_LinePlan(line, line.kind, None, None, line.description, line.quantity, line.unit_price,
                        concept=line.logistics_concept, edited=line.edited) for line in kept]
    removed = [line for lid, line in current.items() if lid not in seen and line.kind not in LOGISTICS_KINDS]
    return plans, removed


def _logistics_plan(line: BookingLine, data: dict[str, Any], can_manage: bool) -> _LinePlan:
    price = parse_money(data["unit_price"]) if data.get("unit_price") is not None else line.unit_price
    description = _opt_text(data.get("description")) or line.description
    edited = line.edited
    if (price, description) != (line.unit_price, line.description):
        if not can_manage:
            raise DomainError("bookings.logistics_line_manage_only", status_code=403)
        if price < 0:
            raise DomainError("bookings.line_price_negative")
        edited = True
    return _LinePlan(line, line.kind, None, None, description, line.quantity, price,
                     concept=line.logistics_concept, edited=edited)


def _line_signature(
    kind: str, ref: UUID | None, description: str, quantity: int, price: Decimal, edited: bool = False,
) -> tuple:
    return (kind, ref, description, quantity, price, edited)


async def _write_lines(s: AsyncSession, tid: UUID, b: Booking, plans: list[_LinePlan], removed: list[BookingLine]) -> bool:
    """Aplica el plan. Devuelve si algo cambió."""
    before = sorted(
        (line.position, _line_signature(line.kind, line.item_id or line.pack_id, line.description, line.quantity,
                                         line.unit_price, line.edited))
        for line in (await s.scalars(
            select(BookingLine).where(BookingLine.tenant_id == tid, BookingLine.booking_id == b.id)
        )).all()
    )
    if removed:
        await s.execute(delete(BookingLine).where(
            BookingLine.tenant_id == tid, BookingLine.id.in_([line.id for line in removed]),
        ))
    after = []
    for position, plan in enumerate(plans):
        total = (plan.unit_price * plan.quantity).quantize(CENT)
        if plan.existing is not None:
            line = plan.existing
            line.position, line.description, line.quantity = position, plan.description, plan.quantity
            line.unit_price, line.line_total, line.edited = plan.unit_price, total, plan.edited
        else:
            line = BookingLine(
                tenant_id=tid, booking_id=b.id, position=position, kind=plan.kind, item_id=plan.item_id,
                pack_id=plan.pack_id, description=plan.description, quantity=plan.quantity,
                unit_price=plan.unit_price, line_total=total, logistics_concept=plan.concept, edited=plan.edited,
            )
            s.add(line)
            await s.flush()
            if plan.components:
                await s.execute(insert(LineComponent).values([
                    {"tenant_id": tid, "line_id": line.id, "item_id": iid, "quantity": q} for iid, q in plan.components
                ]))
        after.append((position, _line_signature(plan.kind, plan.item_id or plan.pack_id, plan.description,
                                                plan.quantity, plan.unit_price, plan.edited)))
    await s.flush()
    return before != sorted(after) or bool(removed)


async def _recompute_totals(s: AsyncSession, tid: UUID, b: Booking) -> None:
    """subtotal = Σ líneas positivas; descuento = Σ |líneas negativas|; total ≥ 0; seña según el
    porcentaje salvo que sea manual."""
    totals = (await s.scalars(
        select(BookingLine.line_total).where(BookingLine.tenant_id == tid, BookingLine.booking_id == b.id)
    )).all()
    subtotal = sum((t for t in totals if t > 0), Decimal(0))
    discount = -sum((t for t in totals if t < 0), Decimal(0))
    total = subtotal - discount
    if total < 0:
        raise DomainError("bookings.total_negative", {"total": money(total)})
    b.subtotal, b.discount_total, b.total = subtotal, discount, total
    if not b.deposit_manual:
        b.deposit_amount = (total * b.deposit_percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)


async def _revalidate_stock(
    s: AsyncSession, ctx: TenantContext, b: Booking, force: bool, *, transition: bool = False,
) -> list[av.Shortage]:
    """Para confirmar o editar una confirmada, con los elementos ya bloqueados FOR UPDATE: si
    algo no alcanza, 409 (o, con `force`, se marca `overbooking_forced` y se audita)."""
    await s.flush()
    short = (await av.shortages(s, ctx.tenant.id, [_window(b)]))[b.id]
    if short and not force:
        raise DomainError(
            "bookings.insufficient_stock",
            {"names": ", ".join(x.item.name for x in short), "items": [x.as_dict() for x in short]},
            status_code=409,
        )
    b.overbooking_forced = bool(short)
    if short:
        s.add(ctx.audit("bookings.overbooking_forced", "booking", str(b.id), {
            "number": b.number, "on": "confirm" if transition else "update", "items": [x.as_dict() for x in short],
        }))
    return short


async def _lock_booking_items(s: AsyncSession, tid: UUID, b: Booking) -> None:
    """FOR UPDATE de los elementos que usa la reserva (ordenados por id) antes de revalidar."""
    needs = (await av.booking_needs(s, tid, [b.id]))[b.id]
    await catalog.item_snapshots(s, tid, needs, lock="update")
    await after_lock("stock")


def _editable(b: Booking) -> None:
    if b.status not in ACTIVE:
        raise DomainError("bookings.not_editable", {"status": b.status}, status_code=409)


async def replace_lines(
    ctx: TenantContext, booking_id: UUID, lines_in: Sequence[dict[str, Any]], force: bool = False,
) -> dict[str, Any]:
    """Reemplaza todas las líneas de una vez (las que vienen con `id` se conservan)."""
    if force:
        _require_manage(ctx)
    tid = ctx.tenant.id
    warnings = Warnings()
    async with ctx.session() as s:
        b = await _booking(s, tid, booking_id, lock=True)
        _editable(b)
        confirmed = b.status == "confirmed"
        plans, removed = await _plan_lines(s, tid, b, lines_in, item_lock="update" if confirmed else "key_share",
                                           can_manage=ctx.role in MANAGE)
        changed = await _write_lines(s, tid, b, plans, removed)
        await _recompute_totals(s, tid, b)
        if confirmed and changed:
            await _revalidate_stock(s, ctx, b, force)
        if changed:
            quote_changed(b, warnings)
            await s.execute(update(Booking).where(Booking.id == b.id, Booking.tenant_id == tid)
                            .values(updated_at=func.now()))
            s.add(ctx.audit("bookings.updated", "booking", str(b.id), {
                "number": b.number, "fields": ["lines"], "lines": len(plans), "total": money(b.total),
            }))
        await s.flush()
        return await _detail(s, ctx, b.id, warnings)


# ------------------------------------------------------------------- logística


async def _regenerate_logistics(s: AsyncSession, tenant: TenantInfo, b: Booking, warnings: Warnings) -> bool:
    """Borra las líneas `logistics*` y las genera de nuevo con la zona y las franjas de hoy (las
    manuales y las de elemento o pack no se tocan). Solo en borrador y cotizada. Devuelve si
    cambió algo; si pisó líneas editadas a mano, lo avisa."""
    tid, tz = tenant.id, ZoneInfo(tenant.timezone)
    current = (await s.scalars(
        select(BookingLine).where(BookingLine.tenant_id == tid, BookingLine.booking_id == b.id,
                                  BookingLine.kind.in_(LOGISTICS_KINDS))
        .order_by(BookingLine.position, BookingLine.created_at)
    )).all()
    zone = await s.scalar(select(Zone).where(Zone.tenant_id == tid, Zone.id == b.zone_id)) if b.zone_id else None
    generated = lg.compute(
        lg.zone_rates(zone) if zone else None, await lg.active_bands(s, tid) if zone else [],
        b.setup_start.astimezone(tz), b.event_end.astimezone(tz), lg.describer(tenant.default_locale),
    )
    before = [(x.kind, x.logistics_concept, x.description, x.unit_price, x.quantity, x.edited) for x in current]
    if before == [(g.kind, g.concept, g.description, g.unit_price, 1, False) for g in generated]:
        return False
    if any(x.edited for x in current):
        warnings.add("bookings.warning.logistics_overwritten")
    if current:
        await s.execute(delete(BookingLine).where(
            BookingLine.tenant_id == tid, BookingLine.id.in_([x.id for x in current]),
        ))
    last = await s.scalar(select(func.max(BookingLine.position)).where(
        BookingLine.tenant_id == tid, BookingLine.booking_id == b.id,
    ))
    start = 0 if last is None else last + 1
    for i, g in enumerate(generated):
        s.add(BookingLine(
            tenant_id=tid, booking_id=b.id, position=start + i, kind=g.kind, logistics_concept=g.concept,
            description=g.description, quantity=1, unit_price=g.unit_price, line_total=g.unit_price,
        ))
    await s.flush()
    return True


async def recalculate_logistics(ctx: TenantContext, booking_id: UUID) -> dict[str, Any]:
    """Regenera la logística con la configuración de hoy (zonas y recargos). Borrador y cotizada;
    en las demás los precios quedan congelados (409)."""
    tid = ctx.tenant.id
    warnings = Warnings()
    async with ctx.session() as s:
        b = await _booking(s, tid, booking_id, lock=True)
        if b.status not in RECALC_STATUSES:
            raise DomainError("bookings.logistics_frozen", {"status": b.status}, status_code=409)
        if await _regenerate_logistics(s, ctx.tenant, b, warnings):
            await _recompute_totals(s, tid, b)
            quote_changed(b, warnings)
            await s.execute(update(Booking).where(Booking.id == b.id, Booking.tenant_id == tid)
                            .values(updated_at=func.now()))
            s.add(ctx.audit("bookings.logistics_recalculated", "booking", str(b.id), {
                "number": b.number, "total": money(b.total),
            }))
        await s.flush()
        return await _detail(s, ctx, b.id, warnings)


def quote_expiry(now: datetime, tz: ZoneInfo, days: int) -> datetime:
    """Fin del día (23:59:59 en la hora del negocio) de hoy + `days`."""
    return datetime.combine(now.astimezone(tz).date() + timedelta(days=days), time(23, 59, 59), tz)


def quote_changed(b: Booking, warnings: Warnings, now: datetime | None = None) -> None:
    """Cambió algo que ve el cliente: si está cotizada, sube la versión (y la fecha de emisión) y
    la aceptación vigente queda anulada (la fila histórica queda)."""
    if b.status != "quoted":
        return
    b.quote_version += 1
    b.quote_issued_at = now or datetime.now(UTC)
    if b.accepted_at is not None:
        b.accepted_at = None
        warnings.add("bookings.warning.acceptance_invalidated")


# ---------------------------------------------------------------- alta y edición


def _apply_deposit(b: Booking, data: dict[str, Any], *, creating: bool) -> list[str]:
    changed = []
    if data.get("deposit_percent") is not None:
        pct = _percent(data["deposit_percent"])
        if pct != b.deposit_percent:
            b.deposit_percent = pct
            changed.append("deposit_percent")
    if "deposit_amount" in data and (data["deposit_amount"] is not None or not creating):
        if data["deposit_amount"] is None:
            if b.deposit_manual:
                b.deposit_manual = False
                changed.append("deposit_amount")
        else:
            amount = parse_money(data["deposit_amount"])
            if not b.deposit_manual or amount != b.deposit_amount:
                b.deposit_manual, b.deposit_amount = True, amount
                changed.append("deposit_amount")
    return changed


def _check_manual_deposit(b: Booking) -> None:
    if b.deposit_manual and b.deposit_amount > b.total:
        raise DomainError(
            "bookings.deposit_above_total", {"deposit": money(b.deposit_amount), "total": money(b.total)},
        )


async def _customer_for(s: AsyncSession, ctx: TenantContext, data: dict[str, Any]) -> Customer:
    if data.get("customer_id") is not None:
        return await cust.get_row(s, ctx.tenant.id, data["customer_id"], key_share=True)
    if data.get("customer") is not None:
        return await cust.create_in(s, ctx, data["customer"])
    raise DomainError("bookings.customer_required")


async def create_booking(ctx: TenantContext, data: dict[str, Any]) -> dict[str, Any]:
    """Nace como `draft`. `customer_id` o `customer` (alta al vuelo); puede traer líneas."""
    tid = ctx.tenant.id
    _check_dates(data["setup_start"], data["event_start"], data["event_end"], data["pickup_end"])
    async with ctx.session() as s:
        st = await _settings(s, tid, lock=True)  # serializa la numeración
        c = await _customer_for(s, ctx, data)
        number = st.next_number
        st.next_number += 1
        b = Booking(
            tenant_id=tid, number=number, customer_id=c.id, title=_title(data.get("title")), status="draft",
            setup_start=data["setup_start"], event_start=data["event_start"], event_end=data["event_end"],
            pickup_end=data["pickup_end"], venue_address=_opt_text(data.get("venue_address")),
            venue_notes=_opt_text(data.get("venue_notes")), notes=_opt_text(data.get("notes")),
            deposit_percent=st.deposit_percent, created_by=ctx.user.id,
        )
        zone = await lg.zone_for_booking(s, tid, data.get("zone_id"), None)
        b.zone_id = zone.id if zone else None
        _apply_deposit(b, data, creating=True)
        s.add(b)
        await s.flush()
        if data.get("lines"):
            plans, removed = await _plan_lines(s, tid, b, data["lines"], item_lock="key_share")
            await _write_lines(s, tid, b, plans, removed)
        await _regenerate_logistics(s, ctx.tenant, b, Warnings())
        await _recompute_totals(s, tid, b)
        _check_manual_deposit(b)
        await s.flush()
        s.add(ctx.audit("bookings.created", "booking", str(b.id), {
            "number": number, "title": b.title, "customer_id": str(c.id), "lines": len(data.get("lines") or []),
        }))
        return await _detail(s, ctx, b.id)


_DATES = ("setup_start", "event_start", "event_end", "pickup_end")


async def update_booking(ctx: TenantContext, booking_id: UUID, changes: dict[str, Any]) -> dict[str, Any]:
    """Datos, fechas, cliente y seña. En una confirmada, cambiar fechas revalida el stock."""
    force = bool(changes.pop("force", False))
    if force:
        _require_manage(ctx)
    tid = ctx.tenant.id
    warnings = Warnings()
    async with ctx.session() as s:
        b = await _booking(s, tid, booking_id, lock=True)
        _editable(b)
        changed: list[str] = []
        dates = {k: changes.get(k) or getattr(b, k) for k in _DATES}
        _check_dates(*dates.values())
        dates_changed = [k for k in _DATES if dates[k] != getattr(b, k)]
        if dates_changed and b.status == "confirmed":
            await _lock_booking_items(s, tid, b)
        for k in dates_changed:
            setattr(b, k, dates[k])
        changed += dates_changed
        if "zone_id" in changes and changes["zone_id"] != b.zone_id:
            if b.status not in RECALC_STATUSES:  # su logística está congelada
                raise DomainError("bookings.zone_frozen", {"status": b.status}, status_code=409)
            zone = await lg.zone_for_booking(s, tid, changes["zone_id"], b.zone_id)
            b.zone_id = zone.id if zone else None
            changed.append("zone_id")
        if changes.get("customer_id") is not None and changes["customer_id"] != b.customer_id:
            b.customer_id = (await cust.get_row(s, tid, changes["customer_id"], key_share=True)).id
            changed.append("customer_id")
        if "title" in changes and _title(changes["title"]) != b.title:
            b.title = _title(changes["title"])
            changed.append("title")
        for key in ("venue_address", "venue_notes", "notes"):
            if key in changes and _opt_text(changes[key]) != getattr(b, key):
                setattr(b, key, _opt_text(changes[key]))
                changed.append(key)
        changed += _apply_deposit(b, changes, creating=False)
        # La logística depende de la zona, el inicio del montaje y el del retiro (= fin del evento).
        if (b.status in RECALC_STATUSES and {"zone_id", "setup_start", "event_end"} & set(changed)
                and await _regenerate_logistics(s, ctx.tenant, b, warnings)):
            changed.append("lines")
        await _recompute_totals(s, tid, b)
        _check_manual_deposit(b)
        if dates_changed and b.status == "confirmed":
            await _revalidate_stock(s, ctx, b, force)
        if CLIENT_VISIBLE & set(changed):
            quote_changed(b, warnings)
        await s.flush()
        if changed:
            s.add(ctx.audit("bookings.updated", "booking", str(b.id), {"number": b.number, "fields": changed}))
        return await _detail(s, ctx, b.id, warnings)


# ------------------------------------------------------------------ transiciones


async def transition(
    ctx: TenantContext, booking_id: UUID, to: str, *, force: bool = False, cancel_reason: str | None = None,
    deposit_retained: bool | None = None, now: datetime | None = None,
) -> dict[str, Any]:
    if force:
        _require_manage(ctx)
    warnings = Warnings()
    async with ctx.session() as s:
        b = await _booking(s, ctx.tenant.id, booking_id, lock=True)
        await apply_transition(
            s, ctx, b, to, force=force, cancel_reason=cancel_reason, deposit_retained=deposit_retained,
            now=now or datetime.now(UTC), warnings=warnings,
        )
        return await _detail(s, ctx, b.id, warnings)


async def apply_transition(
    s: AsyncSession, ctx: TenantContext, b: Booking, to: str, *, force: bool, now: datetime, warnings: Warnings,
    cancel_reason: str | None = None, deposit_retained: bool | None = None,
) -> None:
    """La transición dentro de una transacción abierta, con la reserva ya bloqueada."""
    tid = ctx.tenant.id
    frm = b.status
    if to not in TRANSITIONS[frm]:
        raise DomainError("bookings.invalid_transition", {"from": frm, "to": to}, status_code=409)
    data: dict[str, Any] = {"number": b.number, "from": frm, "to": to}
    # Antes de tocar la reserva (la consulta haría autoflush de un estado intermedio).
    validity = (await _settings(s, tid)).quote_validity_days if to == "quoted" else 0
    if to == "confirmed" or (to == "quoted" and frm == "draft"):
        has_lines = await s.scalar(select(func.count()).select_from(BookingLine).where(
            BookingLine.tenant_id == tid, BookingLine.booking_id == b.id,
        ))
        if not has_lines:
            raise DomainError("bookings.no_lines", status_code=409)
    if to == "confirmed":
        await _lock_booking_items(s, tid, b)
        short = await _revalidate_stock(s, ctx, b, force, transition=True)
        b.confirmed_at = now
        if short:
            data["overbooking_forced"] = True
    elif frm == "confirmed" and to == "quoted":  # libera el stock
        b.confirmed_at, b.overbooking_forced = None, False
    elif to == "completed":
        if now < b.event_end:
            raise DomainError("bookings.not_finished", status_code=409)
        b.completed_at = now
    elif to == "cancelled":
        if frm == "confirmed":
            _require_manage(ctx)
        reason = _opt_text(cancel_reason)
        if reason is None:
            raise DomainError("bookings.cancel_reason_required")
        if deposit_retained is None:
            deposit_retained = (await _settings(s, tid)).retain_deposit_on_cancel
        b.cancelled_at, b.cancel_reason, b.deposit_retained = now, reason, deposit_retained
        data.update(reason=reason, deposit_retained=deposit_retained)
    b.status = to
    if to == "quoted":  # desde borrador o al volver de confirmada: vence de nuevo y es otra versión
        b.quote_expires_at = quote_expiry(now, tenant_tz(ctx), validity)
        data["quote_expires_at"] = b.quote_expires_at.isoformat()
        quote_changed(b, warnings, now)
        data["quote_version"] = b.quote_version
    await s.flush()
    s.add(ctx.audit("bookings.status_changed", "booking", str(b.id), data))


async def autocomplete(now: datetime | None = None) -> int:
    """Cron diario: las `confirmed` con `pickup_end` de hace más de 24 h pasan a `completed`.
    Recorre los negocios uno por uno (RLS). Devuelve cuántas completó."""
    now = now or datetime.now(UTC)
    async with platform_session() as s:
        tenant_ids = list((await s.scalars(select(Tenant.id).where(Tenant.deleted_at.is_(None)))).all())
    done = 0
    for tid in tenant_ids:
        async with tenant_session(tid) as s:
            rows = (await s.execute(
                update(Booking).where(
                    Booking.tenant_id == tid, Booking.status == "confirmed",
                    Booking.pickup_end < now - AUTOCOMPLETE_AFTER,
                ).values(status="completed", completed_at=now).returning(Booking.id, Booking.number)
            )).all()
            for bid, number in rows:
                s.add(audit_entry(
                    tenant_id=tid, action="bookings.status_changed", entity="booking", entity_id=str(bid),
                    data={"number": number, "from": "confirmed", "to": "completed", "auto": True},
                ))
            done += len(rows)
    return done


# ========================================================================= pagos


async def add_payment(ctx: TenantContext, booking_id: UUID, data: dict[str, Any]) -> dict[str, Any]:
    """En cualquier estado (también completada o cancelada: se sigue cobrando o devolviendo)."""
    async with ctx.session() as s:
        b = await _booking(s, ctx.tenant.id, booking_id, lock=True)
        await insert_payment(s, ctx, b, data)
        return await _detail(s, ctx, b.id)


async def insert_payment(s: AsyncSession, ctx: TenantContext, b: Booking, data: dict[str, Any]) -> Payment:
    """El pago dentro de una transacción abierta, con la reserva ya bloqueada."""
    amount = parse_money(data["amount"])
    if amount <= 0:
        raise DomainError("bookings.payment_amount_invalid")
    p = Payment(
        tenant_id=ctx.tenant.id, booking_id=b.id, kind=data["kind"], amount=amount,
        paid_on=data.get("paid_on") or datetime.now(tenant_tz(ctx)).date(), method=data["method"],
        note=_opt_text(data.get("note")), created_by=ctx.user.id,
    )
    s.add(p)
    await s.flush()
    s.add(ctx.audit("bookings.payment_added", "booking", str(b.id), {
        "number": b.number, "payment_id": str(p.id), "kind": p.kind, "amount": money(amount), "method": p.method,
    }))
    return p


async def delete_payment(ctx: TenantContext, booking_id: UUID, payment_id: UUID) -> None:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        b = await _booking(s, tid, booking_id, lock=True)
        p = await s.scalar(select(Payment).where(
            Payment.id == payment_id, Payment.booking_id == b.id, Payment.tenant_id == tid,
        ))
        if p is None:
            raise DomainError("bookings.payment_not_found", status_code=404)
        s.add(ctx.audit("bookings.payment_deleted", "booking", str(b.id), {
            "number": b.number, "payment_id": str(p.id), "kind": p.kind, "amount": money(p.amount),
            "paid_on": p.paid_on.isoformat(), "method": p.method,
        }))
        await s.delete(p)


# ======================================================== disponibilidad y calendario


def _usage_payload(u: av.Usage, tz: ZoneInfo) -> dict[str, Any]:
    return {
        "booking_id": str(u.booking_id), "number": u.number, "code": booking_code(u.number), "title": u.title,
        "status": u.status, "customer": {"id": str(u.customer_id), "name": u.customer_name},
        "setup_start": _iso(u.setup_start, tz), "event_start": _iso(u.event_start, tz),
        "event_end": _iso(u.event_end, tz), "pickup_end": _iso(u.pickup_end, tz), "quantity": u.quantity,
    }


def _item_ref(it: catalog.ItemSnapshot) -> dict[str, Any]:
    return {"id": str(it.id), "code": it.code, "name": it.name, "status": it.status}


async def availability(
    ctx: TenantContext, item_ids: Iterable[UUID], pack_ids: Iterable[UUID], start: datetime, end: datetime,
    exclude_booking_id: UUID | None = None,
) -> dict[str, Any]:
    """Para el editor antes de guardar: por elemento, stock, pico de uso de las confirmadas en la
    ventana, disponible y las reservas que lo usan. Los packs se expanden a sus componentes
    actuales y dicen cuántos se pueden armar con lo disponible."""
    tid, tz = ctx.tenant.id, tenant_tz(ctx)
    start, end = check_window(start, end)
    item_ids, pack_ids = set(item_ids), set(pack_ids)
    if len(item_ids) + len(pack_ids) > ITEMS_MAX:
        raise DomainError("bookings.too_many_items", {"max": ITEMS_MAX})
    async with ctx.session() as s:
        packs = await catalog.pack_snapshots(s, tid, pack_ids)
        all_items = item_ids | {iid for p in packs.values() for iid, _ in p.components}
        result = await av.availability(s, tid, all_items, start, end, exclude_booking_id)
    items_out = [
        {
            "item": _item_ref(a.item), "stock": a.item.stock_quantity, "peak_reserved": a.peak_reserved,
            "available": a.available, "bookings": [_usage_payload(u, tz) for u in a.usages],
        }
        for a in sorted(result.values(), key=lambda a: a.item.name)
    ]
    packs_out = []
    for p in sorted(packs.values(), key=lambda p: p.name):
        fits = [max(result[iid].available, 0) // q for iid, q in p.components if iid in result]
        packs_out.append({
            "pack": {"id": str(p.id), "code": p.code, "name": p.name, "status": p.status},
            "items": [{"item_id": str(iid), "quantity": q} for iid, q in p.components],
            "available": min(fits) if fits else 0,
        })
    return {"start": _iso(start, tz), "end": _iso(end, tz), "items": items_out, "packs": packs_out}


async def calendar(
    ctx: TenantContext, start: datetime, end: datetime, item_ids: Iterable[UUID] = (),
    category_id: UUID | None = None, include_quoted: bool = False,
) -> dict[str, Any]:
    """Por elemento, los bloques de las reservas en la ventana (confirmadas y, si se pide,
    cotizadas), con su stock y el pico de uso confirmado. Con `item_ids` o `category_id`, esos
    elementos (aunque estén libres); sin filtros, los que tienen alguna reserva en la ventana."""
    tid, tz = ctx.tenant.id, tenant_tz(ctx)
    start, end = check_window(start, end)
    statuses = ("confirmed", "quoted") if include_quoted else ("confirmed",)
    async with ctx.session() as s:
        ids = set(item_ids)
        if category_id is not None:
            ids |= set(await catalog.item_ids_in_category(s, tid, category_id))
        explicit = bool(ids) or category_id is not None
        if not explicit:
            n = av.needs_query(tid)
            ids = set((await s.scalars(
                select(n.c.item_id).join(Booking, Booking.id == n.c.booking_id).where(
                    Booking.tenant_id == tid, Booking.status.in_(statuses),
                    Booking.setup_start < end, Booking.pickup_end > start,
                ).distinct()
            )).all())
        if len(ids) > 1000:
            raise DomainError("bookings.too_many_items", {"max": 1000})
        snaps = await catalog.item_snapshots(s, tid, ids)
        used = await av.usages(s, tid, snaps, start, end, statuses=statuses)
    rows = []
    for it in sorted(snaps.values(), key=lambda it: it.name):
        blocks = used[it.id]
        confirmed = [(u.setup_start, u.pickup_end, u.quantity) for u in blocks if u.status == "confirmed"]
        peak = av.peak(confirmed, start, end)
        rows.append({
            "item": _item_ref(it), "stock": it.stock_quantity, "peak_reserved": peak,
            "available": it.stock_quantity - peak, "blocks": [_usage_payload(u, tz) for u in blocks],
        })
    return {"start": _iso(start, tz), "end": _iso(end, tz), "items": rows}


__all__ = [
    "ACTIVE",
    "BOOKING_SORTS",
    "BOOKING_STATUSES",
    "LINE_KINDS",
    "LOGISTICS_KINDS",
    "PAYMENT_KINDS",
    "PAYMENT_METHODS",
    "TRANSITIONS",
    "BookingFilters",
    "add_payment",
    "after_lock",
    "apply_transition",
    "autocomplete",
    "availability",
    "booking_code",
    "calendar",
    "check_window",
    "create_booking",
    "create_customer",
    "delete_customer",
    "delete_payment",
    "get_booking",
    "get_customer",
    "get_settings",
    "insert_payment",
    "list_bookings",
    "list_customers",
    "normalize_phone",
    "parse_bound",
    "quote_changed",
    "quote_expiry",
    "recalculate_logistics",
    "replace_lines",
    "tenant_tz",
    "transition",
    "upcoming",
    "update_booking",
    "update_customer",
    "update_settings",
]
