"""Cotización enviable al cliente: link público, página y PDF, aceptación, renovación y "registrar
seña y confirmar".

**Token → negocio sin saltear RLS.** La ruta pública (`/q/{token}`) no tiene el negocio en la URL.
Se busca el link con `platform_session(quote_token_hash=sha256(token))`: la policy
`link_by_token` de `booking_quote_links` deja leer solo el link activo con ese hash (como
`invite_by_token` en las invitaciones). Con su `tenant_id`, todo lo demás va en
`tenant_session(tenant_id)` como cualquier request: un token de un negocio nunca lee datos de otro.

**Qué ve el cliente** (`public_view`): datos del negocio, número, emisión, cliente, horarios, zona,
lugar, líneas agrupadas, totales, seña, saldo, vencimiento y condiciones. Nunca ids internos,
notas, precio de catálogo, si una línea se editó a mano, ni otros clientes.
"""

import asyncio
import base64
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import platform_session, tenant_session
from app.core.errors import DomainError
from app.core.security import new_token, token_hash
from app.core.storage import media_storage
from app.modules.bookings import service as svc
from app.modules.bookings import terms as qt
from app.modules.bookings.models import (
    Acceptance,
    Booking,
    BookingLine,
    Customer,
    QuoteLink,
    Zone,
)
from app.modules.catalog import service as catalog
from app.modules.platform.deps import TenantContext
from app.modules.platform.models import Tenant
from app.modules.platform.service import TenantInfo, audit_entry

log = logging.getLogger(__name__)

QUOTE_ACCEPTED_EVENT = "booking.quote_accepted"
LINK_STATUSES = ("quoted", "confirmed", "completed")  # donde se puede generar (en draft no existe)
PUBLIC_STATUSES = ("quoted", "confirmed", "completed")  # cancelada: "ya no está disponible"
NAME_MAX = 120
THUMBS_MAX = 40
THUMBS_TIMEOUT_S = 3.0


def link_url(token: str) -> str:
    return f"{get_settings().public_base_url}/q/{token}"


# ===================================================================== console


async def _active_link(s: AsyncSession, tid: UUID, booking_id: UUID, *, lock: bool = False) -> QuoteLink | None:
    q = select(QuoteLink).where(
        QuoteLink.tenant_id == tid, QuoteLink.booking_id == booking_id, QuoteLink.revoked_at.is_(None),
    )
    return await s.scalar(q.with_for_update() if lock else q)


def _link_payload(link: QuoteLink | None, tz: ZoneInfo) -> dict[str, Any]:
    if link is None:
        return {"active": False, "url": None, "created_at": None}
    return {"active": True, "url": link_url(link.token), "created_at": link.created_at.astimezone(tz).isoformat()}


async def get_link(ctx: TenantContext, booking_id: UUID) -> dict[str, Any]:
    async with ctx.session() as s:
        await svc._booking(s, ctx.tenant.id, booking_id)
        return _link_payload(await _active_link(s, ctx.tenant.id, booking_id), svc.tenant_tz(ctx))


async def create_link(ctx: TenantContext, booking_id: UUID) -> dict[str, Any]:
    """Genera el link; si ya había uno, lo revoca (el viejo deja de andar) y genera otro."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        b = await svc._booking(s, tid, booking_id, lock=True)
        if b.status not in LINK_STATUSES:
            raise DomainError("bookings.quote_link_not_quoted", {"status": b.status}, status_code=409)
        old = await _active_link(s, tid, b.id, lock=True)
        if old is not None:
            old.revoked_at = func.now()
            await s.flush()
        token = new_token()
        link = QuoteLink(tenant_id=tid, booking_id=b.id, token=token, token_hash=token_hash(token),
                         created_by=ctx.user.id)
        s.add(link)
        await s.flush()
        await s.refresh(link)
        s.add(ctx.audit("bookings.quote_link_created", "booking", str(b.id), {
            "number": b.number, "regenerated": old is not None,
        }))
        return _link_payload(link, svc.tenant_tz(ctx))


async def revoke_link(ctx: TenantContext, booking_id: UUID) -> None:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        b = await svc._booking(s, tid, booking_id, lock=True)
        link = await _active_link(s, tid, b.id, lock=True)
        if link is not None:
            link.revoked_at = func.now()
            s.add(ctx.audit("bookings.quote_link_revoked", "booking", str(b.id), {"number": b.number}))


async def renew(ctx: TenantContext, booking_id: UUID, now: datetime | None = None) -> dict[str, Any]:
    """Nuevo vencimiento (hoy + los días del negocio) y nueva versión. Solo cotizadas."""
    tid, now = ctx.tenant.id, now or datetime.now(UTC)
    warnings = svc.Warnings()
    async with ctx.session() as s:
        validity = (await svc._settings(s, tid)).quote_validity_days
        b = await svc._booking(s, tid, booking_id, lock=True)
        if b.status != "quoted":
            raise DomainError("bookings.renew_not_quoted", {"status": b.status}, status_code=409)
        b.quote_expires_at = svc.quote_expiry(now, svc.tenant_tz(ctx), validity)
        svc.quote_changed(b, warnings, now)
        await s.flush()
        s.add(ctx.audit("bookings.quote_renewed", "booking", str(b.id), {
            "number": b.number, "quote_expires_at": b.quote_expires_at.isoformat(), "quote_version": b.quote_version,
        }))
        return await svc._detail(s, ctx, b.id, warnings)


async def confirm_with_deposit(
    ctx: TenantContext, booking_id: UUID, payment: dict[str, Any], *, force: bool = False,
) -> dict[str, Any]:
    """Registra el pago de seña y confirma, en la misma transacción y con el chequeo de stock de
    siempre: si no alcanza, 409 y no queda nada (ni el pago). Con o sin aceptación del cliente."""
    if force:
        svc._require_manage(ctx)
    warnings = svc.Warnings()
    async with ctx.session() as s:
        b = await svc._booking(s, ctx.tenant.id, booking_id, lock=True)
        if b.status != "quoted":
            raise DomainError("bookings.invalid_transition", {"from": b.status, "to": "confirmed"}, status_code=409)
        await svc.insert_payment(s, ctx, b, {**payment, "kind": "deposit"})
        await svc.apply_transition(s, ctx, b, "confirmed", force=force, now=datetime.now(UTC), warnings=warnings)
        return await svc._detail(s, ctx, b.id, warnings)


async def terms_preview(ctx: TenantContext, text: str | None) -> dict[str, Any]:
    """El texto (o el default si viene vacío) con valores de ejemplo: total 1.000, la seña con el
    porcentaje del negocio y el vencimiento de una cotización hecha hoy. 422 si tiene una
    variable desconocida."""
    loc = ctx.tenant.default_locale
    raw = qt.effective(qt.clean(text), loc)
    async with ctx.session() as s:
        st = await svc._settings(s, ctx.tenant.id)
    total = Decimal("1000.00")
    deposit = (total * st.deposit_percent / 100).quantize(svc.CENT, rounding=ROUND_HALF_UP)
    expires = svc.quote_expiry(datetime.now(UTC), svc.tenant_tz(ctx), st.quote_validity_days)
    rendered = qt.render(raw, qt.values(
        business_name=ctx.tenant.name, expires_on=expires.date(), deposit_amount=deposit,
        deposit_percent=st.deposit_percent, total=total, currency=ctx.tenant.currency, locale=loc,
    ))
    return {"text": raw, "rendered": rendered, "blocks": qt.blocks(rendered), "variables": list(qt.VARIABLES)}


# ============================================================ página pública


@dataclass(frozen=True)
class Resolved:
    tenant: TenantInfo
    booking_id: UUID
    token: str


async def resolve(token: str) -> Resolved | None:
    """Link activo → negocio y reserva. None si no existe, está revocado o el negocio no está
    activo (la página dice lo mismo en todos los casos)."""
    if not token or len(token) > 100 or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        return None
    async with platform_session(quote_token_hash=token_hash(token)) as s:
        link = await s.scalar(select(QuoteLink).where(
            QuoteLink.token_hash == token_hash(token), QuoteLink.revoked_at.is_(None),
        ))
        if link is None:
            return None
        tenant = await s.scalar(select(Tenant).where(
            Tenant.id == link.tenant_id, Tenant.deleted_at.is_(None), Tenant.status == "active",
        ))
        if tenant is None:
            return None
        return Resolved(TenantInfo.of(tenant), link.booking_id, token)


def _group(kind: str) -> str:
    if kind in ("item", "pack"):
        return "items"
    return "logistics" if kind in svc.LOGISTICS_KINDS else "other"


GROUPS = ("items", "logistics", "other")


def whatsapp_url(phone: str | None, text: str | None = None) -> str | None:
    """`wa.me` con un teléfono E.164 (`+50370123456`); otro formato, sin link."""
    if not phone or not re.fullmatch(r"\+\d{8,15}", phone):
        return None
    from urllib.parse import quote

    return f"https://wa.me/{phone[1:]}" + (f"?text={quote(text)}" if text else "")


async def _thumbs(s: AsyncSession, tid: UUID, lines: list[BookingLine]) -> dict[UUID, str]:
    """Miniatura (`thumb`, webp de 320 px) de la primera foto de cada elemento o pack, embebida
    como data URI: la página y el PDF no exponen URLs firmadas. Si el bucket no está o algo falla,
    sin foto."""
    storage = media_storage()
    if storage is None:
        return {}
    out: dict[UUID, str] = {}
    keys: dict[UUID, str] = {}
    for kind in ("item", "pack"):
        ids = list({getattr(x, f"{kind}_id") for x in lines if x.kind == kind})[:THUMBS_MAX]
        keys.update(await catalog.cover_keys(s, tid, kind, ids))

    async def fetch(owner: UUID, key: str) -> None:
        try:
            out[owner] = "data:image/webp;base64," + base64.b64encode(await storage.get(key)).decode()
        except Exception:  # noqa: BLE001  (sin foto, no sin página)
            log.warning("quote thumb failed: %s", key)

    try:
        await asyncio.wait_for(asyncio.gather(*(fetch(o, k) for o, k in keys.items())), THUMBS_TIMEOUT_S)
    except TimeoutError:
        log.warning("quote thumbs timed out")
    return out


async def _view(s: AsyncSession, tenant: TenantInfo, booking_id: UUID, *, now: datetime,
                photos: bool = True, statuses: tuple[str, ...] = PUBLIC_STATUSES) -> dict[str, Any] | None:
    """El modelo de la página y el PDF (solo lo que ve el cliente)."""
    tid, tz, loc, cur = tenant.id, ZoneInfo(tenant.timezone), tenant.default_locale, tenant.currency
    b = await s.scalar(select(Booking).where(Booking.tenant_id == tid, Booking.id == booking_id))
    if b is None or b.status not in statuses:
        return None
    st = await svc._settings(s, tid)
    c = await s.scalar(select(Customer).where(Customer.tenant_id == tid, Customer.id == b.customer_id))
    zone = await s.scalar(select(Zone).where(Zone.tenant_id == tid, Zone.id == b.zone_id)) if b.zone_id else None
    lines = list((await s.scalars(
        select(BookingLine).where(BookingLine.tenant_id == tid, BookingLine.booking_id == b.id)
        .order_by(BookingLine.position, BookingLine.created_at)
    )).all())
    paid = (await svc._payments_totals(s, tid, [b.id]))[b.id].paid
    acceptance = await s.scalar(select(Acceptance).where(
        Acceptance.tenant_id == tid, Acceptance.booking_id == b.id, Acceptance.quote_version == b.quote_version,
    )) if b.accepted_at else None
    thumbs = await _thumbs(s, tid, lines) if photos else {}

    money = lambda v: qt.fmt_money(v, cur)
    groups = {g: [] for g in GROUPS}
    for x in lines:
        groups[_group(x.kind)].append({
            "description": x.description, "quantity": x.quantity, "unit_price": money(x.unit_price),
            "total": money(x.line_total), "thumb": thumbs.get(x.item_id or x.pack_id) if x.kind in ("item", "pack")
            else None, "negative": x.line_total < 0,
        })
    expires = b.quote_expires_at.astimezone(tz) if b.quote_expires_at else None
    values = qt.values(
        business_name=tenant.name, expires_on=expires.date() if expires else None, deposit_amount=b.deposit_amount,
        deposit_percent=b.deposit_percent, total=b.total, currency=cur, locale=loc,
    )
    terms_text = qt.render(qt.effective(st.quote_terms, loc), values)
    if b.status == "quoted":
        state = "expired" if expires is not None and now > expires else "open"
    else:
        state = "cancelled" if b.status == "cancelled" else "confirmed"
    issued = (b.quote_issued_at or b.created_at).astimezone(tz)
    code = svc.booking_code(b.number)
    return {
        "locale": loc, "state": state, "status": b.status, "quote_version": b.quote_version,
        "business": {"name": tenant.name, "phone": st.contact_phone, "whatsapp": whatsapp_url(st.contact_phone)},
        "renew_whatsapp": whatsapp_url(st.contact_phone, qt_text(loc, "renew_message", code=code)),
        "code": code, "title": b.title, "issued_on": qt.fmt_date(issued.date(), loc),
        "customer": c.name if c else "",
        "setup": qt.fmt_when(b.setup_start.astimezone(tz), loc),
        "event": qt.fmt_when(b.event_start.astimezone(tz), loc),
        # El fin del evento: solo la hora si es el mismo día; si no, con la fecha.
        "event_end_time": qt.fmt_time(b.event_end.astimezone(tz), loc)
        if b.event_end.astimezone(tz).date() == b.event_start.astimezone(tz).date()
        else qt.fmt_when(b.event_end.astimezone(tz), loc),
        "pickup_end": qt.fmt_when(b.pickup_end.astimezone(tz), loc),
        "zone": zone.name if zone else None, "venue": b.venue_address,
        "groups": [(g, groups[g]) for g in GROUPS if groups[g]],
        "subtotal": money(b.subtotal), "discount": money(b.discount_total) if b.discount_total else None,
        "total": money(b.total), "deposit": money(b.deposit_amount), "deposit_percent": values["deposit_percent"],
        "deposit_manual": b.deposit_manual,
        "paid": money(paid) if paid else None, "balance": money(b.total - paid), "balance_due": b.total - paid > 0,
        "expires_on": qt.fmt_date(expires.date(), loc) if expires else None,
        "terms": qt.blocks(terms_text), "terms_text": terms_text,
        "accepted": {"name": acceptance.customer_name,
                     "on": qt.fmt_date(acceptance.accepted_at.astimezone(tz).date(), loc)} if acceptance else None,
    }


def qt_text(locale: str, key: str, **params: Any) -> str:
    from app.core.i18n import t

    return t(f"quote.{key}", locale, **params)


async def public_view(r: Resolved, now: datetime | None = None, *, photos: bool = True) -> dict[str, Any] | None:
    async with tenant_session(r.tenant.id) as s:
        return await _view(s, r.tenant, r.booking_id, now=now or datetime.now(UTC), photos=photos)


async def console_view(ctx: TenantContext, booking_id: UUID) -> dict[str, Any]:
    """Para el PDF de la console: cualquier estado menos borrador (409)."""
    async with ctx.session() as s:
        b = await svc._booking(s, ctx.tenant.id, booking_id)
        if b.status == "draft":
            raise DomainError("bookings.pdf_draft", status_code=409)
        view = await _view(s, ctx.tenant, b.id, now=datetime.now(UTC), statuses=(*PUBLIC_STATUSES, "cancelled"))
        assert view is not None
        return view


# ================================================================== aceptación


@dataclass(frozen=True)
class AcceptResult:
    acceptance_id: UUID
    created: bool


async def accept(
    r: Resolved, *, quote_version: int, name: str, ip: str | None, user_agent: str | None,
    now: datetime | None = None,
) -> AcceptResult:
    """El cliente acepta la versión que vio. 409 si la cotización ya no está abierta, venció o
    cambió de versión. Aceptar dos veces la misma versión es idempotente."""
    name = " ".join((name or "").split())[:NAME_MAX]
    if not name:
        raise DomainError("quote.name_required", status_code=422)
    now = now or datetime.now(UTC)
    tenant = r.tenant
    async with tenant_session(tenant.id) as s:
        b = await s.scalar(select(Booking).where(Booking.tenant_id == tenant.id, Booking.id == r.booking_id)
                           .with_for_update())
        if b is None or b.status != "quoted":
            raise DomainError("quote.not_open", status_code=409)
        if b.quote_expires_at is not None and now > b.quote_expires_at:
            raise DomainError("quote.expired", status_code=409)
        if quote_version != b.quote_version:
            raise DomainError("quote.version_changed", status_code=409)
        existing = await s.scalar(select(Acceptance).where(
            Acceptance.tenant_id == tenant.id, Acceptance.booking_id == b.id, Acceptance.quote_version == b.quote_version,
        ))
        if existing is not None:
            return AcceptResult(existing.id, False)
        view = await _view(s, tenant, b.id, now=now, photos=False)
        assert view is not None
        a = Acceptance(
            tenant_id=tenant.id, booking_id=b.id, quote_version=b.quote_version, accepted_at=now, total=b.total,
            deposit_amount=b.deposit_amount, terms_text=view["terms_text"], customer_name=name, ip=_ip(ip),
            user_agent=(user_agent or "")[:500] or None,
        )
        s.add(a)
        b.accepted_at = now
        await s.flush()
        result = AcceptResult(a.id, True)
    await notify_accepted(tenant.id, r.booking_id, result.acceptance_id)
    return result


def _ip(value: str | None) -> str | None:
    import ipaddress

    try:
        return str(ipaddress.ip_address(value)) if value else None
    except ValueError:
        return None


async def notify_accepted(tenant_id: UUID, booking_id: UUID, acceptance_id: UUID) -> None:
    """Emite `booking.quote_accepted` en Hatchet (después del commit). Si falla, la aceptación
    queda igual (solo se pierde el aviso). Los tests lo reemplazan."""
    if not get_settings().hatchet_client_token:
        log.warning("HATCHET_CLIENT_TOKEN missing: %s not emitted", QUOTE_ACCEPTED_EVENT)
        return
    from app.workers.hatchet import get_hatchet

    try:
        await get_hatchet().event.aio_push(QUOTE_ACCEPTED_EVENT, {
            "tenant_id": str(tenant_id), "booking_id": str(booking_id), "acceptance_id": str(acceptance_id),
        })
    except Exception:
        log.exception("could not push %s", QUOTE_ACCEPTED_EVENT)


async def record_accepted(tenant_id: UUID, acceptance_id: UUID) -> bool:
    """Handler de `booking.quote_accepted`: por ahora solo lo registra en la actividad del negocio
    (sin actor: lo hizo el cliente). Idempotente. Más adelante: WhatsApp, Telegram o mail."""
    async with tenant_session(tenant_id) as s:
        a = await s.scalar(select(Acceptance).where(Acceptance.tenant_id == tenant_id, Acceptance.id == acceptance_id))
        if a is None:
            return False
        from app.modules.platform.models import AuditLog

        done = await s.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.tenant_id == tenant_id, AuditLog.action == "bookings.quote_accepted",
            AuditLog.data["acceptance_id"].astext == str(a.id),
        ))
        if done:
            return False
        number = await s.scalar(select(Booking.number).where(Booking.tenant_id == tenant_id, Booking.id == a.booking_id))
        s.add(audit_entry(
            tenant_id=tenant_id, action="bookings.quote_accepted", entity="booking", entity_id=str(a.booking_id),
            data={"number": number, "acceptance_id": str(a.id), "customer_name": a.customer_name,
                  "quote_version": a.quote_version, "total": svc.money(a.total)},
        ))
        return True


# ===================================================================== PDF


def render_pdf(html: str) -> bytes:
    """WeasyPrint (import diferido: necesita pango del sistema)."""
    from weasyprint import HTML

    return HTML(string=html, base_url=None).write_pdf()


def pdf_filename(view: dict[str, Any]) -> str:
    return f"{view['code']}.pdf"


# ------------------------------------------------------------- rate limit


class AcceptRateLimiter:
    """POST de aceptación por token y por IP, en ventana deslizante. En memoria del proceso: no
    se comparte entre procesos o réplicas (con más de una, cada una cuenta por su lado)."""

    def __init__(self, per_token: int = 10, per_ip: int = 30, window_s: float = 10 * 60, clock=None):
        import time

        self.per_token, self.per_ip, self.window_s = per_token, per_ip, window_s
        self.clock = clock or time.monotonic
        self._hits: dict[tuple, list[float]] = {}

    def reset(self) -> None:
        self._hits.clear()

    def hit(self, token: str, ip: str) -> None:
        """Cuenta el intento; 429 si alguno de los dos pasó el límite."""
        now = self.clock()
        cutoff = now - self.window_s
        retry = 0.0
        keys = ((("token", token), self.per_token), (("ip", ip), self.per_ip))
        for key, limit in keys:
            q = [t for t in self._hits.get(key, []) if t > cutoff]
            self._hits[key] = q
            if len(q) >= limit:
                retry = max(retry, q[-limit] + self.window_s - now)
        if retry > 0:
            raise DomainError("quote.too_many_attempts", status_code=429,
                              headers={"Retry-After": str(max(1, int(retry + 0.999)))})
        for key, _ in keys:
            self._hits[key].append(now)


accept_limiter = AcceptRateLimiter()


__all__ = [
    "QUOTE_ACCEPTED_EVENT", "AcceptRateLimiter", "Resolved", "accept", "accept_limiter", "confirm_with_deposit",
    "console_view", "create_link", "get_link", "link_url", "notify_accepted", "public_view", "record_accepted",
    "render_pdf", "renew", "resolve", "revoke_link", "terms_preview", "whatsapp_url",
]
