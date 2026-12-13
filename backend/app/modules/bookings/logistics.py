"""Logística de las reservas: zonas, franjas de recargo por horario y el cálculo de las líneas.

- Cuatro conceptos: transporte de ida, transporte de vuelta, montaje y desmontaje. Cada zona
  tiene un precio por concepto; cada franja horaria, un extra fijo por concepto.
- Ida y montaje se evalúan con la hora de inicio del montaje (`setup_start`); vuelta y
  desmontaje, con la del inicio del retiro (`event_end`: el retiro va del fin del evento a
  `pickup_end`). Siempre en la hora local del negocio.
- Franja: `[start, end)` en hora local; si `start > end` cruza la medianoche (19:00–00:00,
  22:00–06:00). Las activas de un negocio no se superponen (lo valida este módulo).

`compute()` es una función pura (sin base): recibe la zona, las franjas activas y las dos horas
locales y devuelve las líneas a generar. El resto son los ABM, que corren en `ctx.session()`
(RLS del negocio). Recalcular las líneas de una reserva está en `service.py`.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.core.i18n import t
from app.modules.bookings.models import Booking, TimeSurcharge, Zone
from app.modules.platform.deps import TenantContext

CONCEPTS = ("transport_out", "transport_back", "setup", "teardown")  # = migración 0008
# Orden de las líneas generadas: lo que se evalúa con el montaje y después lo del retiro.
LINE_ORDER = ("transport_out", "setup", "transport_back", "teardown")
AT_SETUP = frozenset({"transport_out", "setup"})  # el resto, al inicio del retiro
ZONE_PRICE = {c: f"{c}_price" for c in CONCEPTS}
BAND_EXTRA = {c: f"{c}_extra" for c in CONCEPTS}
DAY = 24 * 60
CENT = Decimal("0.01")


# ================================================================== cálculo puro


@dataclass(frozen=True)
class ZoneRates:
    name: str
    prices: Mapping[str, Decimal]  # por concepto


@dataclass(frozen=True)
class Band:
    name: str
    start: time
    end: time
    extras: Mapping[str, Decimal]  # por concepto


@dataclass(frozen=True)
class Generated:
    kind: str  # "logistics" | "logistics_surcharge"
    concept: str
    description: str
    unit_price: Decimal


Describe = Callable[[str, str, str], str]  # (kind, concepto, nombre de la zona o franja) -> texto


def in_band(at: time, start: time, end: time) -> bool:
    """`at` cae en `[start, end)`; si `start > end`, la franja cruza la medianoche."""
    at = at.replace(tzinfo=None)
    if start < end:
        return start <= at < end
    return at >= start or at < end


def _minutes(t_: time) -> int:
    return t_.hour * 60 + t_.minute


def _segments(start: time, end: time) -> list[tuple[int, int]]:
    """La franja como intervalos semiabiertos de minutos dentro de [0, 1440)."""
    s, e = _minutes(start), _minutes(end)
    if s < e:
        return [(s, e)]
    return [seg for seg in ((s, DAY), (0, e)) if seg[0] < seg[1]]


def bands_overlap(a: tuple[time, time], b: tuple[time, time]) -> bool:
    return any(a0 < b1 and b0 < a1 for a0, a1 in _segments(*a) for b0, b1 in _segments(*b))


def compute(
    zone: ZoneRates | None, bands: Sequence[Band], setup_start: datetime | time, pickup_start: datetime | time,
    describe: Describe,
) -> list[Generated]:
    """Líneas de logística de una reserva. Horas en la zona del negocio.

    Por concepto: una línea `logistics` con el precio de la zona (si es > 0) y una
    `logistics_surcharge` por cada franja en la que cae su hora con extra > 0 para ese concepto.
    Sin zona, nada (retiro en el local).
    """
    if zone is None:
        return []
    at_setup = setup_start.timetz() if isinstance(setup_start, datetime) else setup_start
    at_pickup = pickup_start.timetz() if isinstance(pickup_start, datetime) else pickup_start
    out: list[Generated] = []
    for concept in LINE_ORDER:
        price = zone.prices.get(concept, Decimal(0))
        if price > 0:
            out.append(Generated("logistics", concept, describe("logistics", concept, zone.name), price))
        at = at_setup if concept in AT_SETUP else at_pickup
        for band in bands:
            extra = band.extras.get(concept, Decimal(0))
            if extra > 0 and in_band(at, band.start, band.end):
                out.append(Generated("logistics_surcharge", concept,
                                     describe("logistics_surcharge", concept, band.name), extra))
    return out


def describer(locale: str) -> Describe:
    """Descripciones en el idioma del negocio: "Transporte de ida — Santa Tecla",
    "Recargo horario montaje (Nocturno)"."""
    def describe(kind: str, concept: str, name: str) -> str:
        return t(f"bookings.logistics.{kind}.{concept}", locale, name=name)
    return describe


def zone_rates(z: Zone) -> ZoneRates:
    return ZoneRates(z.name, {c: getattr(z, ZONE_PRICE[c]) for c in CONCEPTS})


def band(row: TimeSurcharge) -> Band:
    return Band(row.name, row.start_time, row.end_time, {c: getattr(row, BAND_EXTRA[c]) for c in CONCEPTS})


async def active_bands(s: AsyncSession, tid: UUID) -> list[Band]:
    rows = (await s.scalars(
        select(TimeSurcharge).where(TimeSurcharge.tenant_id == tid, TimeSurcharge.active.is_(True))
        .order_by(TimeSurcharge.start_time)
    )).all()
    return [band(r) for r in rows]


# ======================================================================== helpers


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def _amount(value: str) -> Decimal:
    """El formato (≥ 0, dos decimales) ya lo validó el schema."""
    return Decimal(value).quantize(CENT)


def _name(value: str | None, code: str) -> str:
    value = " ".join((value or "").split())
    if not value:
        raise DomainError(code)
    return value


def _hhmm(value: time) -> str:
    return value.strftime("%H:%M")


# ========================================================================== zonas


def zone_ref(z: Zone) -> dict[str, Any]:
    return {"id": str(z.id), "name": z.name, "active": z.active}


def _zone_payload(z: Zone, in_use: bool) -> dict[str, Any]:
    return {
        **zone_ref(z), "sort_order": z.sort_order,
        **{ZONE_PRICE[c]: _money(getattr(z, ZONE_PRICE[c])) for c in CONCEPTS},
        "in_use": in_use,
    }


async def _zone(s: AsyncSession, tid: UUID, zone_id: UUID, *, lock: bool = False) -> Zone:
    q = select(Zone).where(Zone.tenant_id == tid, Zone.id == zone_id)
    z = await s.scalar(q.with_for_update() if lock else q)
    if z is None:
        raise DomainError("bookings.zone_not_found", status_code=404)
    return z


async def zone_for_booking(s: AsyncSession, tid: UUID, zone_id: UUID | None, current: UUID | None) -> Zone | None:
    """La zona elegida para una reserva: tiene que estar activa, salvo que sea la que ya tenía."""
    if zone_id is None:
        return None
    z = await _zone(s, tid, zone_id)
    if not z.active and zone_id != current:
        raise DomainError("bookings.zone_inactive", {"name": z.name}, status_code=409)
    return z


async def _used(s: AsyncSession, tid: UUID, zone_ids: Sequence[UUID]) -> set[UUID]:
    if not zone_ids:
        return set()
    return set((await s.scalars(
        select(Booking.zone_id).where(Booking.tenant_id == tid, Booking.zone_id.in_(zone_ids)).distinct()
    )).all())


async def _check_zone_name(s: AsyncSession, tid: UUID, name: str, exclude: UUID | None = None) -> None:
    q = select(Zone.id).where(Zone.tenant_id == tid, func.lower(Zone.name) == name.lower())
    if exclude is not None:
        q = q.where(Zone.id != exclude)
    if await s.scalar(q) is not None:
        raise DomainError("bookings.zone_name_taken", {"name": name}, status_code=409)


async def list_zones(ctx: TenantContext, active: bool | None = None) -> list[dict[str, Any]]:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        q = select(Zone).where(Zone.tenant_id == tid)
        if active is not None:
            q = q.where(Zone.active.is_(active))
        rows = (await s.scalars(q.order_by(Zone.sort_order, func.lower(Zone.name)))).all()
        used = await _used(s, tid, [z.id for z in rows])
        return [_zone_payload(z, z.id in used) for z in rows]


async def _lock_zones(s: AsyncSession, tid: UUID) -> None:
    """Serializa los cambios de zonas de un negocio (nombre único, orden)."""
    await s.execute(text("SELECT pg_advisory_xact_lock(hashtext('bookings.zones:' || :tid))"), {"tid": str(tid)})


async def create_zone(ctx: TenantContext, data: dict[str, Any]) -> dict[str, Any]:
    tid = ctx.tenant.id
    name = _name(data.get("name"), "bookings.zone_name_required")
    async with ctx.session() as s:
        await _lock_zones(s, tid)
        await _check_zone_name(s, tid, name)
        last = await s.scalar(select(func.max(Zone.sort_order)).where(Zone.tenant_id == tid))
        z = Zone(
            tenant_id=tid, name=name, sort_order=(last + 1) if last is not None else 0,
            active=data.get("active", True) if data.get("active") is not None else True,
            **{ZONE_PRICE[c]: _amount(data[ZONE_PRICE[c]]) for c in CONCEPTS},
        )
        s.add(z)
        await s.flush()
        await s.refresh(z)
        s.add(ctx.audit("bookings.zone_created", "booking_zone", str(z.id), {"name": z.name}))
        return _zone_payload(z, False)


async def update_zone(ctx: TenantContext, zone_id: UUID, changes: dict[str, Any]) -> dict[str, Any]:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        await _lock_zones(s, tid)
        z = await _zone(s, tid, zone_id, lock=True)
        changed: dict[str, Any] = {}
        if "name" in changes:
            name = _name(changes["name"], "bookings.zone_name_required")
            if name != z.name:
                await _check_zone_name(s, tid, name, exclude=z.id)
                changed["name"] = {"from": z.name, "to": name}
                z.name = name
        for c in CONCEPTS:
            col = ZONE_PRICE[c]
            if changes.get(col) is not None and _amount(changes[col]) != getattr(z, col):
                changed[col] = {"from": _money(getattr(z, col)), "to": _money(_amount(changes[col]))}
                setattr(z, col, _amount(changes[col]))
        if changes.get("active") is not None and changes["active"] != z.active:
            changed["active"] = {"from": z.active, "to": changes["active"]}
            z.active = changes["active"]
        await s.flush()
        await s.refresh(z)
        if changed:
            s.add(ctx.audit("bookings.zone_updated", "booking_zone", str(z.id), {"name": z.name, **changed}))
        return _zone_payload(z, z.id in await _used(s, tid, [z.id]))


async def delete_zone(ctx: TenantContext, zone_id: UUID) -> None:
    """Una zona usada por alguna reserva no se borra (409): se desactiva."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        z = await _zone(s, tid, zone_id, lock=True)
        count = await s.scalar(select(func.count()).select_from(Booking).where(
            Booking.tenant_id == tid, Booking.zone_id == z.id,
        ))
        if count:
            raise DomainError("bookings.zone_in_use", {"name": z.name, "count": count}, status_code=409)
        s.add(ctx.audit("bookings.zone_deleted", "booking_zone", str(z.id), {"name": z.name}))
        await s.delete(z)


async def reorder_zones(ctx: TenantContext, ids: Sequence[UUID]) -> list[dict[str, Any]]:
    """Recibe TODAS las zonas del negocio en el orden nuevo (si falta o sobra alguna, 409)."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        await _lock_zones(s, tid)
        rows = {z.id: z for z in (await s.scalars(select(Zone).where(Zone.tenant_id == tid).with_for_update())).all()}
        if len(ids) != len(set(ids)) or set(ids) != set(rows):
            raise DomainError("bookings.zone_order_mismatch", status_code=409)
        if [z.id for z in sorted(rows.values(), key=lambda z: (z.sort_order, z.name.lower()))] != list(ids):
            for position, zid in enumerate(ids):
                rows[zid].sort_order = position
            s.add(ctx.audit("bookings.zones_reordered", "booking_zone", None, {"ids": [str(i) for i in ids]}))
        await s.flush()
    return await list_zones(ctx)


# ======================================================================= franjas


def _band_payload(row: TimeSurcharge) -> dict[str, Any]:
    return {
        "id": str(row.id), "name": row.name, "start_time": _hhmm(row.start_time), "end_time": _hhmm(row.end_time),
        "active": row.active, **{BAND_EXTRA[c]: _money(getattr(row, BAND_EXTRA[c])) for c in CONCEPTS},
    }


async def _band(s: AsyncSession, tid: UUID, band_id: UUID) -> TimeSurcharge:
    row = await s.scalar(select(TimeSurcharge).where(
        TimeSurcharge.tenant_id == tid, TimeSurcharge.id == band_id,
    ).with_for_update())
    if row is None:
        raise DomainError("bookings.surcharge_not_found", status_code=404)
    return row


async def _check_band(s: AsyncSession, tid: UUID, row: TimeSurcharge) -> None:
    """Franja no vacía y, si está activa, sin superponerse con otra activa del negocio."""
    if row.start_time == row.end_time:
        raise DomainError("bookings.surcharge_empty", status_code=422)
    if not row.active:
        return
    others = (await s.scalars(select(TimeSurcharge).where(
        TimeSurcharge.tenant_id == tid, TimeSurcharge.active.is_(True),
        TimeSurcharge.id != row.id if row.id is not None else TimeSurcharge.id.is_not(None),
    ).order_by(TimeSurcharge.start_time))).all()
    for other in others:
        if bands_overlap((row.start_time, row.end_time), (other.start_time, other.end_time)):
            raise DomainError("bookings.surcharge_overlap", {
                "name": other.name, "start": _hhmm(other.start_time), "end": _hhmm(other.end_time),
            }, status_code=409)


async def _lock_bands(s: AsyncSession, tid: UUID) -> None:
    """Serializa los cambios de franjas de un negocio: la validación de superposición lee todas."""
    await s.execute(text("SELECT pg_advisory_xact_lock(hashtext('bookings.surcharges:' || :tid))"),
                    {"tid": str(tid)})


async def list_surcharges(ctx: TenantContext) -> list[dict[str, Any]]:
    async with ctx.session() as s:
        rows = (await s.scalars(select(TimeSurcharge).where(TimeSurcharge.tenant_id == ctx.tenant.id)
                                .order_by(TimeSurcharge.start_time, TimeSurcharge.name))).all()
        return [_band_payload(r) for r in rows]


async def create_surcharge(ctx: TenantContext, data: dict[str, Any]) -> dict[str, Any]:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        await _lock_bands(s, tid)
        row = TimeSurcharge(
            tenant_id=tid, name=_name(data.get("name"), "bookings.surcharge_name_required"),
            start_time=data["start_time"], end_time=data["end_time"],
            active=data["active"] if data.get("active") is not None else True,
            **{BAND_EXTRA[c]: _amount(data[BAND_EXTRA[c]]) for c in CONCEPTS},
        )
        await _check_band(s, tid, row)
        s.add(row)
        await s.flush()
        await s.refresh(row)
        s.add(ctx.audit("bookings.surcharge_created", "booking_surcharge", str(row.id), _band_payload(row)))
        return _band_payload(row)


async def update_surcharge(ctx: TenantContext, band_id: UUID, changes: dict[str, Any]) -> dict[str, Any]:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        await _lock_bands(s, tid)
        row = await _band(s, tid, band_id)
        before = _band_payload(row)
        if "name" in changes:
            row.name = _name(changes["name"], "bookings.surcharge_name_required")
        for key in ("start_time", "end_time", "active"):
            if changes.get(key) is not None:
                setattr(row, key, changes[key])
        for c in CONCEPTS:
            if changes.get(BAND_EXTRA[c]) is not None:
                setattr(row, BAND_EXTRA[c], _amount(changes[BAND_EXTRA[c]]))
        await _check_band(s, tid, row)
        await s.flush()
        await s.refresh(row)
        after = _band_payload(row)
        diff = {k: {"from": before[k], "to": v} for k, v in after.items() if before[k] != v}
        if diff:
            s.add(ctx.audit("bookings.surcharge_updated", "booking_surcharge", str(row.id), {"name": row.name, **diff}))
        return after


async def delete_surcharge(ctx: TenantContext, band_id: UUID) -> None:
    """Las franjas no se referencian desde las reservas (la línea guarda su texto y monto): se borran."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        row = await _band(s, tid, band_id)
        s.add(ctx.audit("bookings.surcharge_deleted", "booking_surcharge", str(row.id), _band_payload(row)))
        await s.delete(row)
