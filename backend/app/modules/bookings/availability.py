"""Disponibilidad de elementos en una ventana de tiempo.

Un elemento está ocupado por una reserva `confirmed` desde `setup_start` hasta `pickup_end`
(intervalo semiabierto: una reserva que termina justo cuando empieza otra no se pisa con ella).
Las cantidades salen de las líneas `item` y de los componentes copiados de las líneas `pack`
(cantidad de la línea × cantidad del componente).

`peak_reserved` es el pico de uso simultáneo dentro de la ventana, con un barrido de eventos:
dos reservas que no se pisan entre sí no suman aunque las dos caigan en la ventana.

El stock lo da el catálogo (por su API pública); acá solo se leen tablas de este módulo.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.bookings.models import Booking, BookingLine, Customer, LineComponent
from app.modules.catalog import service as catalog

BLOCKING = ("confirmed",)


@dataclass(frozen=True)
class Usage:
    """Lo que una reserva usa de un elemento."""

    booking_id: UUID
    number: int
    title: str
    status: str
    customer_id: UUID
    customer_name: str
    setup_start: datetime
    event_start: datetime
    event_end: datetime
    pickup_end: datetime
    item_id: UUID
    quantity: int


def peak(intervals: Iterable[tuple[datetime, datetime, int]], start: datetime, end: datetime) -> int:
    """Máximo de la suma de cantidades simultáneas dentro de [start, end).

    Barrido: +q al empezar, −q al terminar; en el mismo instante, los finales van antes que los
    comienzos (intervalos semiabiertos).
    """
    events: list[tuple[datetime, int, int]] = []
    for a, b, q in intervals:
        a, b = max(a, start), min(b, end)
        if a < b and q:
            events.append((a, 1, q))
            events.append((b, 0, -q))
    events.sort(key=lambda e: (e[0], e[1]))
    running = best = 0
    for _, _, delta in events:
        running += delta
        best = max(best, running)
    return best


def needs_query(tenant_id: UUID):
    """(booking_id, item_id, quantity) de cada línea: directas y componentes de packs."""
    direct = select(
        BookingLine.booking_id, BookingLine.item_id.label("item_id"), BookingLine.quantity.label("quantity"),
    ).where(BookingLine.tenant_id == tenant_id, BookingLine.kind == "item")
    from_packs = select(
        BookingLine.booking_id, LineComponent.item_id, (BookingLine.quantity * LineComponent.quantity).label("quantity"),
    ).join(
        LineComponent, and_(LineComponent.line_id == BookingLine.id, LineComponent.tenant_id == tenant_id),
    ).where(BookingLine.tenant_id == tenant_id)
    return union_all(direct, from_packs).subquery("needs")


async def booking_needs(s: AsyncSession, tenant_id: UUID, booking_ids: Sequence[UUID]) -> dict[UUID, dict[UUID, int]]:
    """Cuánto necesita cada reserva de cada elemento (todas sus líneas sumadas)."""
    out: dict[UUID, dict[UUID, int]] = {bid: {} for bid in booking_ids}
    if not booking_ids:
        return out
    n = needs_query(tenant_id)
    rows = await s.execute(
        select(n.c.booking_id, n.c.item_id, func.sum(n.c.quantity))
        .where(n.c.booking_id.in_(list(booking_ids))).group_by(n.c.booking_id, n.c.item_id)
    )
    for bid, iid, q in rows.all():
        out[bid][iid] = int(q)
    return out


async def usages(
    s: AsyncSession, tenant_id: UUID, item_ids: Iterable[UUID], start: datetime, end: datetime, *,
    statuses: Sequence[str] = BLOCKING, exclude_booking_id: UUID | None = None,
) -> dict[UUID, list[Usage]]:
    """Por elemento, las reservas (en `statuses`) que lo usan y se solapan con [start, end)."""
    ids = sorted(set(item_ids))
    out: dict[UUID, list[Usage]] = {iid: [] for iid in ids}
    if not ids:
        return out
    n = needs_query(tenant_id)
    conds = [
        Booking.tenant_id == tenant_id, Booking.status.in_(list(statuses)),
        Booking.setup_start < end, Booking.pickup_end > start, n.c.item_id.in_(ids),
    ]
    if exclude_booking_id is not None:
        conds.append(Booking.id != exclude_booking_id)
    rows = await s.execute(
        select(
            Booking.id, Booking.number, Booking.title, Booking.status, Booking.customer_id, Customer.name,
            Booking.setup_start, Booking.event_start, Booking.event_end, Booking.pickup_end,
            n.c.item_id, func.sum(n.c.quantity),
        )
        .join(n, n.c.booking_id == Booking.id)
        .join(Customer, and_(Customer.id == Booking.customer_id, Customer.tenant_id == tenant_id))
        .where(*conds)
        .group_by(Booking.id, Customer.id, n.c.item_id)
        .order_by(Booking.setup_start, Booking.number)
    )
    for r in rows.all():
        out[r[10]].append(Usage(*r[:10], item_id=r[10], quantity=int(r[11])))
    return out


@dataclass(frozen=True)
class ItemAvailability:
    item: catalog.ItemSnapshot
    peak_reserved: int
    usages: list[Usage]

    @property
    def available(self) -> int:
        return self.item.stock_quantity - self.peak_reserved


async def availability(
    s: AsyncSession, tenant_id: UUID, item_ids: Iterable[UUID], start: datetime, end: datetime,
    exclude_booking_id: UUID | None = None,
) -> dict[UUID, ItemAvailability]:
    """Stock, pico de uso de las reservas confirmadas en [start, end) y las reservas que lo
    generan. Los elementos archivados cuentan igual; los que no existen no aparecen."""
    snaps = await catalog.item_snapshots(s, tenant_id, item_ids)
    used = await usages(s, tenant_id, snaps, start, end, exclude_booking_id=exclude_booking_id)
    return {
        iid: ItemAvailability(
            snap, peak(((u.setup_start, u.pickup_end, u.quantity) for u in used[iid]), start, end), used[iid],
        )
        for iid, snap in snaps.items()
    }


@dataclass(frozen=True)
class Shortage:
    """Un elemento que la reserva necesita y no alcanza."""

    item: catalog.ItemSnapshot
    needed: int
    reserved: int  # pico de las otras reservas confirmadas en su ventana

    @property
    def available(self) -> int:
        return self.item.stock_quantity - self.reserved

    def as_dict(self) -> dict:
        return {
            "item_id": str(self.item.id), "code": self.item.code, "name": self.item.name, "needed": self.needed,
            "stock": self.item.stock_quantity, "reserved": self.reserved, "available": self.available,
        }


@dataclass(frozen=True)
class BookingWindow:
    id: UUID
    start: datetime
    end: datetime


async def shortages(
    s: AsyncSession, tenant_id: UUID, bookings: Sequence[BookingWindow],
    needs: dict[UUID, dict[UUID, int]] | None = None,
) -> dict[UUID, list[Shortage]]:
    """Para cada reserva, los elementos en los que lo que necesita supera lo que dejan libre
    las OTRAS reservas confirmadas en su ventana. Una sola consulta para todas."""
    out: dict[UUID, list[Shortage]] = {b.id: [] for b in bookings}
    if not bookings:
        return out
    needs = needs if needs is not None else await booking_needs(s, tenant_id, [b.id for b in bookings])
    all_items = {iid for b in bookings for iid in needs.get(b.id, {})}
    if not all_items:
        return out
    snaps = await catalog.item_snapshots(s, tenant_id, all_items)
    start, end = min(b.start for b in bookings), max(b.end for b in bookings)
    used = await usages(s, tenant_id, all_items, start, end)
    by_item: dict[UUID, list[Usage]] = defaultdict(list, used)
    for b in bookings:
        for iid, need in sorted(needs.get(b.id, {}).items(), key=lambda kv: snaps[kv[0]].name if kv[0] in snaps else ""):
            snap = snaps.get(iid)
            if snap is None:
                continue
            others = ((u.setup_start, u.pickup_end, u.quantity) for u in by_item[iid] if u.booking_id != b.id)
            reserved = peak(others, b.start, b.end)
            if need + reserved > snap.stock_quantity:
                out[b.id].append(Shortage(snap, need, reserved))
    return out
