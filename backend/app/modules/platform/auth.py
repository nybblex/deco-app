"""Sesiones (cookie + platform.sessions), login, cambio de contraseña y rate limit de login.

- Cookie host-only (sin Domain), HttpOnly, SameSite=Lax, Path=/. Con `public_base_url`
  https: Secure y nombre `__Host-deco_session`; con http (dev): `deco_session`.
- La cookie lleva el token plano; en la base queda solo su sha256.
- Vence a los SESSION_TTL (absoluto) o tras SESSION_IDLE_TTL sin uso. `last_seen_at` se
  actualiza como mucho cada LAST_SEEN_EVERY.
- La sesión se resuelve con una transacción corta propia, una vez por request
  (`request.state`): nada de dependencias con `yield` que queden abiertas durante un
  StreamingResponse.
"""

import ipaddress
import secrets
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Request, Response
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.db import platform_session, set_context
from app.core.errors import DomainError
from app.core.security import hash_password, new_token, token_hash, verify_password
from app.modules.platform import service
from app.modules.platform.models import Invitation, Membership, Session, Tenant, User

SESSION_TTL = timedelta(days=30)
SESSION_IDLE_TTL = timedelta(days=7)
LAST_SEEN_EVERY = timedelta(minutes=5)


# ------------------------------------------------------------------------ cookie


@dataclass(frozen=True)
class CookieSettings:
    name: str
    secure: bool
    origin: str  # origen de public_base_url (para CSRF)


@lru_cache
def _cookie_settings(public_base_url: str) -> CookieSettings:
    u = urlsplit(public_base_url)
    scheme, host = u.scheme.lower(), (u.hostname or "").lower()
    default_port = {"http": 80, "https": 443}.get(scheme)
    origin = f"{scheme}://{host}" + (f":{u.port}" if u.port and u.port != default_port else "")
    secure = scheme == "https"
    return CookieSettings("__Host-deco_session" if secure else "deco_session", secure, origin)


def cookie_settings() -> CookieSettings:
    """Se deriva de PUBLIC_BASE_URL: no hay variables propias."""
    return _cookie_settings(get_settings().public_base_url)


def set_session_cookie(response: Response, token: str) -> None:
    c = cookie_settings()
    response.set_cookie(
        c.name, token, max_age=int(SESSION_TTL.total_seconds()), path="/",
        secure=c.secure, httponly=True, samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    c = cookie_settings()
    response.delete_cookie(c.name, path="/", secure=c.secure, httponly=True, samesite="lax")


def client_ip(request: Request) -> str:
    """IP del cliente. Detrás de Caddy, uvicorn (--proxy-headers) ya la tomó de X-Forwarded-For;
    Caddy reemplaza ese header con la IP real, así que el cliente no lo puede falsificar."""
    return request.client.host if request.client else "unknown"


def _inet(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


# ---------------------------------------------------------------------- sesiones


@dataclass(frozen=True)
class AuthUser:
    """Usuario de la sesión, desacoplado de la sesión de SQLAlchemy."""

    id: UUID
    email: str
    name: str
    locale: str
    platform_role: str | None
    status: str

    @classmethod
    def of(cls, u: User) -> "AuthUser":
        return cls(u.id, u.email, u.name, u.locale, u.platform_role, u.status)


@dataclass(frozen=True)
class Auth:
    session_id: UUID
    user: AuthUser


_UNSET = object()


async def resolve_auth(request: Request) -> Auth | None:
    """Sesión válida del request (o None). Se calcula una sola vez por request."""
    cached = getattr(request.state, "auth", _UNSET)
    if cached is not _UNSET:
        return cached
    request.state.auth = None
    token = request.cookies.get(cookie_settings().name)
    if token:
        request.state.auth = await _load_session(token)
    return request.state.auth


async def _load_session(token: str) -> Auth | None:
    now = datetime.now(UTC)
    async with platform_session() as s:
        row = (await s.execute(
            select(Session.id, Session.last_seen_at, User)
            .join(User, User.id == Session.user_id)
            .where(
                Session.token_hash == token_hash(token),
                Session.revoked_at.is_(None),
                Session.expires_at > now,
                Session.last_seen_at > now - SESSION_IDLE_TTL,
            )
        )).one_or_none()
        if row is None or row.User.status != "active":
            return None
        if row.last_seen_at <= now - LAST_SEEN_EVERY:
            await s.execute(
                update(Session).where(Session.id == row.id).values(last_seen_at=now)
            )
        return Auth(row.id, AuthUser.of(row.User))


async def create_session(s, user_id: UUID, request: Request) -> str:
    """Crea la sesión dentro de la transacción `s`. Devuelve el token plano (para la cookie)."""
    token = new_token()
    now = datetime.now(UTC)
    s.add(Session(
        token_hash=token_hash(token), user_id=user_id, created_at=now, last_seen_at=now,
        expires_at=now + SESSION_TTL, ip=_inet(client_ip(request)),
        user_agent=(request.headers.get("user-agent") or "")[:512] or None,
    ))
    return token


async def revoke_request_session(request: Request) -> None:
    """Revoca la sesión de la cookie del request, si hay (idempotente)."""
    token = request.cookies.get(cookie_settings().name)
    if not token:
        return
    async with platform_session() as s:
        await s.execute(
            update(Session)
            .where(Session.token_hash == token_hash(token), Session.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
    request.state.auth = None


# ------------------------------------------------------------------------- login


@lru_cache
def _dummy_hash() -> str:
    return hash_password(secrets.token_urlsafe(16))


async def login(request: Request, email: str, password: str) -> tuple[AuthUser, str]:
    """Verifica credenciales y crea la sesión. Devuelve (usuario, token).

    Siempre el mismo error (`auth.invalid_credentials`): usuario inexistente, contraseña mal,
    usuario deshabilitado o sin contraseña. Si no existe, igual se verifica un hash ficticio
    para que el tiempo de respuesta no lo delate.
    """
    ip = client_ip(request)
    email = (email or "").strip().lower()
    login_limiter.check(ip, email)
    async with platform_session() as s:
        user = await s.scalar(select(User).where(User.email == email))
        # Sin usuario o sin contraseña, igual se paga un verify de argon2.
        real_hash = user.password_hash if user is not None else None
        ok = verify_password(real_hash or _dummy_hash(), password)
        ok = ok and real_hash is not None and user.status == "active"
        if ok:
            user.last_login_at = datetime.now(UTC)
            token = await create_session(s, user.id, request)
            await s.flush()
            auth_user = AuthUser.of(user)
    if not ok:
        login_limiter.fail(ip, email)
        raise DomainError("auth.invalid_credentials", status_code=401)
    login_limiter.success(ip, email)
    return auth_user, token


async def change_password(auth: Auth, current_password: str, new_password: str) -> None:
    """Cambia la contraseña y revoca las demás sesiones del usuario (la actual sigue)."""
    service.validate_password(new_password)
    async with platform_session() as s:
        user = await s.get(User, auth.user.id)
        if user is None or not verify_password(user.password_hash, current_password):
            raise DomainError("auth.invalid_current_password", status_code=400)
        user.password_hash = hash_password(new_password)
        await s.execute(
            update(Session)
            .where(Session.user_id == user.id, Session.id != auth.session_id, Session.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )


async def update_me(auth: Auth, name: str | None, locale: str | None) -> AuthUser:
    values: dict[str, str] = {}
    if name is not None:
        values["name"] = service.validate_name(name)
    if locale is not None:
        values["locale"] = service.validate_locale(locale)
    async with platform_session() as s:
        user = await s.get(User, auth.user.id)
        for k, v in values.items():
            setattr(user, k, v)
        await s.flush()
        return AuthUser.of(user)


# -------------------------------------------------------------------- rate limit


class LoginRateLimiter:
    """Intentos FALLIDOS de login en memoria, en ventana deslizante.

    Por proceso: alcanza mientras haya una sola réplica de la api (un solo proceso uvicorn).
    Con más réplicas, cada una cuenta por su lado y habría que moverlo a Postgres o Redis.
    """

    def __init__(self, per_pair: int = 5, per_ip: int = 30, window_s: float = 15 * 60, clock=time.monotonic):
        self.per_pair, self.per_ip, self.window_s, self.clock = per_pair, per_ip, window_s, clock
        self._hits: dict[tuple, deque[float]] = {}

    def reset(self) -> None:
        self._hits.clear()

    def _recent(self, key: tuple) -> deque[float]:
        q = self._hits.get(key)
        if q is None:
            return deque()
        cutoff = self.clock() - self.window_s
        while q and q[0] <= cutoff:
            q.popleft()
        if not q:
            del self._hits[key]
        return q

    def check(self, ip: str, email: str) -> None:
        retry = 0.0
        for key, limit in ((("pair", ip, email), self.per_pair), (("ip", ip), self.per_ip)):
            q = self._recent(key)
            if len(q) >= limit:
                # Se libera un intento cuando vence el más viejo de los `limit` últimos.
                retry = max(retry, q[-limit] + self.window_s - self.clock())
        if retry > 0:
            seconds = max(1, int(retry + 0.999))
            raise DomainError(
                "auth.too_many_attempts", {"minutes": max(1, (seconds + 59) // 60)},
                status_code=429, headers={"Retry-After": str(seconds)},
            )

    def fail(self, ip: str, email: str) -> None:
        now = self.clock()
        for key in (("pair", ip, email), ("ip", ip)):
            self._hits.setdefault(key, deque()).append(now)

    def success(self, ip: str, email: str) -> None:
        self._hits.pop(("pair", ip, email), None)


login_limiter = LoginRateLimiter()


# ------------------------------------------------------------------ invitaciones


@dataclass(frozen=True)
class InvitationInfo:
    invitation_id: UUID
    tenant_id: UUID
    tenant_name: str
    tenant_slug: str
    role: str
    email: str
    invited_by: UUID | None
    user_id: UUID | None  # usuario con ese email, si existe
    needs_password: bool


async def _valid_invitation(s, token: str) -> InvitationInfo:
    """Invitación vigente del token, leída con app.invite_token_hash (RLS `invite_by_token`).

    Vencida, revocada, aceptada, de un tenant borrado o inexistente: 404
    `auth.invitation_invalid` (mismo error para todo: no se filtra cuál fue).
    """
    now = datetime.now(UTC)
    row = (await s.execute(
        select(Invitation, Tenant.name, Tenant.slug)
        .join(Tenant, Tenant.id == Invitation.tenant_id)
        .where(
            Invitation.token_hash == token_hash(token),
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
            Invitation.expires_at > now,
            Tenant.deleted_at.is_(None),
        )
    )).one_or_none()
    if row is None:
        raise DomainError("auth.invitation_invalid", status_code=404)
    inv = row.Invitation
    user = await s.scalar(select(User).where(User.email == inv.email))
    if user is not None and user.status != "active":
        raise DomainError("auth.invitation_invalid", status_code=404)
    return InvitationInfo(
        inv.id, inv.tenant_id, row.name, row.slug, inv.role, inv.email, inv.invited_by,
        user.id if user else None, user is None or user.password_hash is None,
    )


async def get_invitation(token: str) -> InvitationInfo:
    async with platform_session(invite_token_hash=token_hash(token)) as s:
        return await _valid_invitation(s, token)


async def accept_invitation(
    request: Request, token: str, name: str | None, password: str | None
) -> tuple[AuthUser, str | None]:
    """Acepta la invitación. Devuelve (usuario, token de sesión nueva o None si ya estaba logueado).

    - Usuario sin contraseña (o que no existe): la exige (mínimo 12) y la guarda.
    - Usuario con contraseña: exige estar logueado como ESE usuario
      (401 `auth.login_required_to_accept`).
    Activa la membresía (o la crea), marca la invitación como aceptada y audita
    `membership.accepted` en el tenant. Todo en una transacción.
    """
    auth = await resolve_auth(request)
    async with platform_session(invite_token_hash=token_hash(token)) as s:
        info = await _valid_invitation(s, token)
        user = await s.get(User, info.user_id) if info.user_id else None

        if info.needs_password:
            if password is None:
                raise DomainError("auth.password_required", status_code=400)
            password_hash = hash_password(service.validate_password(password))
            if user is None:
                # El nombre es opcional (la pantalla lo dice): sin nombre, la parte local del email.
                display = service.validate_name(name) if name and name.strip() else info.email.split("@")[0]
                user = User(email=info.email, name=display, password_hash=password_hash)
                s.add(user)
            else:
                user.password_hash = password_hash
                if name is not None:
                    user.name = service.validate_name(name)
            await s.flush()
        else:
            if auth is None or auth.user.id != user.id:
                raise DomainError("auth.login_required_to_accept", status_code=401)
            if name is not None:
                user.name = service.validate_name(name)

        # Filas del tenant: RLS pide app.tenant_id en la misma transacción.
        await set_context(s, tenant_id=info.tenant_id, user_id=user.id)
        accepted = await s.scalar(
            update(Invitation)
            .where(
                Invitation.id == info.invitation_id,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
                Invitation.expires_at > datetime.now(UTC),
            )
            .values(accepted_at=datetime.now(UTC))
            .returning(Invitation.id)
        )
        if accepted is None:  # otra request la aceptó o revocó entre medio
            raise DomainError("auth.invitation_invalid", status_code=404)

        membership = await s.scalar(
            select(Membership).where(Membership.tenant_id == info.tenant_id, Membership.user_id == user.id)
        )
        if membership is None:
            membership = Membership(
                tenant_id=info.tenant_id, user_id=user.id, role=info.role, invited_by=info.invited_by,
            )
            s.add(membership)
        membership.role, membership.status = info.role, "active"
        await s.flush()
        s.add(service.audit_entry(
            tenant_id=info.tenant_id, actor_user_id=user.id, action="membership.accepted",
            entity="membership", entity_id=str(membership.id),
            data={"role": info.role, "email": info.email, "invitation_id": str(info.invitation_id)},
        ))

        session_token = None
        if auth is None or auth.user.id != user.id:
            user.last_login_at = datetime.now(UTC)
            session_token = await create_session(s, user.id, request)
        await s.flush()
        return AuthUser.of(user), session_token
