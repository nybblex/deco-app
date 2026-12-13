"""Clientes de un negocio: alta (también al vuelo desde una reserva), búsqueda, edición y baja.

Teléfono: se guarda normalizado para que el mismo número escrito de dos formas choque con el
índice único `(tenant_id, phone)`:
- con `+` o `00` adelante → E.164 (`+50377778888`);
- en Centroamérica, el número local (8 dígitos; 7 en Belice), con o sin el código de país,
  según el país del negocio → E.164;
- cualquier otra cosa → el texto tal cual, con los espacios colapsados.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.modules.bookings.models import Booking, Customer
from app.modules.platform.deps import TenantContext
from app.modules.platform.service import like_pattern, validate_email

# País → (código, largo del número local).
LOCAL_NUMBERS = {
    "SV": ("503", 8), "GT": ("502", 8), "HN": ("504", 8), "NI": ("505", 8), "CR": ("506", 8), "PA": ("507", 8),
    "BZ": ("501", 7),
}
_SEPARATORS = re.compile(r"[\s\-./()]")
PHONE_MAX = 40


def normalize_phone(raw: str | None, country: str) -> str | None:
    text = " ".join((raw or "").split())
    if not text:
        return None
    if len(text) > PHONE_MAX:
        raise DomainError("bookings.customer_phone_invalid", {"max": PHONE_MAX})
    compact = _SEPARATORS.sub("", text)
    if compact.startswith("00"):
        compact = "+" + compact[2:]
    if re.fullmatch(r"\+[1-9]\d{6,14}", compact):
        return compact
    if compact.isdigit() and country in LOCAL_NUMBERS:
        code, length = LOCAL_NUMBERS[country]
        if len(compact) == length:
            return f"+{code}{compact}"
        if len(compact) == len(code) + length and compact.startswith(code):
            return f"+{compact}"
    return text


def _name(value: str | None) -> str:
    value = " ".join((value or "").split())
    if not value:
        raise DomainError("bookings.name_required")
    return value


def _opt_text(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _email(value: str | None) -> str | None:
    value = (value or "").strip()
    return validate_email(value) if value else None


@dataclass(frozen=True)
class Stats:
    booking_count: int = 0
    last_booking_at: datetime | None = None  # event_start de la reserva más reciente


def payload(c: Customer, stats: Stats | None, tz: ZoneInfo) -> dict[str, Any]:
    """Instantes en la zona del negocio."""
    out = {
        "id": str(c.id), "name": c.name, "phone": c.phone, "email": c.email, "notes": c.notes,
        "created_at": c.created_at.astimezone(tz).isoformat(), "updated_at": c.updated_at.astimezone(tz).isoformat(),
    }
    if stats is not None:
        last = stats.last_booking_at
        out["booking_count"] = stats.booking_count
        out["last_booking_at"] = last.astimezone(tz).isoformat() if last else None
    return out


def ref(c: Customer) -> dict[str, Any]:
    return {"id": str(c.id), "name": c.name, "phone": c.phone}


async def get_row(
    s: AsyncSession, tenant_id: UUID, customer_id: UUID, *, lock: bool = False, key_share: bool = False,
) -> Customer:
    """`key_share`: lo que toma la FK de una reserva nueva, antes de tiempo (así un borrado
    simultáneo espera y ve la reserva, en vez de chocar con la FK)."""
    q = select(Customer).where(Customer.id == customer_id, Customer.tenant_id == tenant_id)
    if lock:
        q = q.with_for_update()
    elif key_share:
        q = q.with_for_update(read=True, key_share=True)
    c = await s.scalar(q)
    if c is None:
        raise DomainError("bookings.customer_not_found", status_code=404)
    return c


async def _flush(s: AsyncSession, phone: str | None) -> None:
    try:
        await s.flush()
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "customers_phone_key":
            raise DomainError("bookings.customer_phone_taken", {"phone": phone}, status_code=409) from None
        raise


async def _check_phone_free(s: AsyncSession, tenant_id: UUID, phone: str | None, exclude: UUID | None = None) -> None:
    """409 con el cliente que ya tiene ese teléfono (la UI puede ofrecer usarlo)."""
    if phone is None:
        return
    q = select(Customer).where(Customer.tenant_id == tenant_id, Customer.phone == phone)
    if exclude is not None:
        q = q.where(Customer.id != exclude)
    other = await s.scalar(q)
    if other is not None:
        raise DomainError(
            "bookings.customer_phone_taken", {"phone": phone, "customer_id": str(other.id), "name": other.name},
            status_code=409,
        )


async def create_in(s: AsyncSession, ctx: TenantContext, data: dict[str, Any]) -> Customer:
    """Alta dentro de una transacción abierta (la usa también el alta de reservas)."""
    tid = ctx.tenant.id
    phone = normalize_phone(data.get("phone"), ctx.tenant.country)
    await _check_phone_free(s, tid, phone)
    c = Customer(
        tenant_id=tid, name=_name(data.get("name")), phone=phone, email=_email(data.get("email")),
        notes=_opt_text(data.get("notes")), created_by=ctx.user.id,
    )
    s.add(c)
    await _flush(s, phone)
    await s.refresh(c)
    s.add(ctx.audit("bookings.customer_created", "customer", str(c.id), {"name": c.name}))
    return c


async def create_customer(ctx: TenantContext, data: dict[str, Any]) -> dict[str, Any]:
    async with ctx.session() as s:
        return payload(await create_in(s, ctx, data), Stats(), ZoneInfo(ctx.tenant.timezone))


async def booking_stats(s: AsyncSession, tenant_id: UUID, ids: list[UUID]) -> dict[UUID, Stats]:
    """Cantidad de reservas (de cualquier estado) y la fecha de evento de la más reciente."""
    if not ids:
        return {}
    rows = await s.execute(
        select(Booking.customer_id, func.count(), func.max(Booking.event_start))
        .where(Booking.tenant_id == tenant_id, Booking.customer_id.in_(ids)).group_by(Booking.customer_id)
    )
    return {cid: Stats(int(n), last) for cid, n, last in rows.all()}


async def list_customers(ctx: TenantContext, q: str | None, limit: int, offset: int) -> dict[str, Any]:
    """Por nombre, teléfono (también escrito de otra forma) o email."""
    tid = ctx.tenant.id
    conds = [Customer.tenant_id == tid]
    if q and q.strip():
        p = like_pattern(q)
        options = [Customer.name.ilike(p, escape="\\"), Customer.email.ilike(p, escape="\\"),
                   Customer.phone.ilike(p, escape="\\")]
        digits = re.sub(r"\D", "", q)
        if len(digits) >= 4:
            options.append(func.regexp_replace(Customer.phone, r"\D", "", "g").like(f"%{digits}%"))
        conds.append(or_(*options))
    async with ctx.session() as s:
        total = await s.scalar(select(func.count()).select_from(Customer).where(*conds))
        rows = (await s.scalars(
            select(Customer).where(*conds).order_by(func.lower(Customer.name), Customer.id).limit(limit).offset(offset)
        )).all()
        stats = await booking_stats(s, tid, [c.id for c in rows])
        return {
            "items": [payload(c, stats.get(c.id, Stats()), ZoneInfo(ctx.tenant.timezone)) for c in rows],
            "total": int(total or 0), "limit": limit, "offset": offset,
        }


async def update_customer(ctx: TenantContext, customer_id: UUID, changes: dict[str, Any]) -> dict[str, Any]:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        c = await get_row(s, tid, customer_id, lock=True)
        changed = []
        if "name" in changes and _name(changes["name"]) != c.name:
            c.name = _name(changes["name"])
            changed.append("name")
        if "phone" in changes:
            phone = normalize_phone(changes["phone"], ctx.tenant.country)
            if phone != c.phone:
                await _check_phone_free(s, tid, phone, exclude=c.id)
                c.phone = phone
                changed.append("phone")
        if "email" in changes and _email(changes["email"]) != (c.email or None):
            c.email = _email(changes["email"])
            changed.append("email")
        if "notes" in changes and _opt_text(changes["notes"]) != c.notes:
            c.notes = _opt_text(changes["notes"])
            changed.append("notes")
        await _flush(s, c.phone)
        await s.refresh(c)
        if changed:
            s.add(ctx.audit("bookings.customer_updated", "customer", str(c.id), {"name": c.name, "fields": changed}))
        return payload(c, (await booking_stats(s, tid, [c.id])).get(c.id, Stats()), ZoneInfo(ctx.tenant.timezone))


async def delete_customer(ctx: TenantContext, customer_id: UUID) -> None:
    """409 si tiene reservas (de cualquier estado)."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        c = await get_row(s, tid, customer_id, lock=True)
        n = (await booking_stats(s, tid, [c.id])).get(c.id, Stats()).booking_count
        if n:
            raise DomainError("bookings.customer_has_bookings", {"count": n}, status_code=409)
        s.add(ctx.audit("bookings.customer_deleted", "customer", str(c.id), {"name": c.name}))
        await s.delete(c)
