"""Account tokens: links de un solo uso para activar una cuenta o resetear la contraseña.

- `activate` (7 días): cuentas creadas por un admin (brokers, usuarios de plataforma).
- `reset` (24 h): reset de contraseña sin mails (lo genera un admin o la CLI `reset-link`).
- Generar uno nuevo invalida los pendientes del mismo usuario y propósito.
- Link: {PUBLIC_BASE_URL}/console/account/{token}. En la base, solo el sha256.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import platform_session
from app.core.errors import DomainError
from app.core.security import hash_password, new_token, token_hash
from app.modules.platform import service
from app.modules.platform.auth import AuthUser, create_session
from app.modules.platform.models import Session, User, UserToken

TOKEN_TTL = {"activate": timedelta(days=7), "reset": timedelta(hours=24)}


@dataclass(frozen=True)
class IssuedToken:
    token: str  # en texto plano: se muestra UNA vez
    expires_at: datetime


@dataclass(frozen=True)
class AccountTokenInfo:
    email: str
    name: str
    purpose: str


async def issue_account_token(
    s: AsyncSession, user_id: UUID, purpose: str, created_by: UUID | None
) -> IssuedToken:
    """Crea un token (dentro de la transacción `s`) e invalida los pendientes del mismo usuario y
    propósito. Devuelve el token plano (se muestra UNA vez) y cuándo vence."""
    if purpose not in TOKEN_TTL:
        raise ValueError(f"invalid purpose: {purpose}")
    now = datetime.now(UTC)
    await s.execute(
        update(UserToken)
        .where(
            UserToken.user_id == user_id, UserToken.purpose == purpose,
            UserToken.used_at.is_(None), UserToken.expires_at > now,
        )
        .values(expires_at=now)
    )
    token = new_token()
    expires_at = now + TOKEN_TTL[purpose]
    s.add(UserToken(
        user_id=user_id, purpose=purpose, token_hash=token_hash(token), created_by=created_by,
        expires_at=expires_at,
    ))
    await s.flush()
    return IssuedToken(token, expires_at)


def _valid(token: str):
    now = datetime.now(UTC)
    return (
        UserToken.token_hash == token_hash(token),
        UserToken.used_at.is_(None),
        UserToken.expires_at > now,
        User.status == "active",
    )


async def get_account_token(token: str) -> AccountTokenInfo:
    """Vencido, usado, de un usuario deshabilitado o inexistente: 404 `auth.account_token_invalid`."""
    async with platform_session() as s:
        row = (await s.execute(
            select(User.email, User.name, UserToken.purpose)
            .join(User, User.id == UserToken.user_id)
            .where(*_valid(token))
        )).one_or_none()
    if row is None:
        raise DomainError("auth.account_token_invalid", status_code=404)
    return AccountTokenInfo(row.email, row.name, row.purpose)


async def use_account_token(request: Request, token: str, password: str) -> tuple[AuthUser, str]:
    """Guarda la contraseña, marca el token usado, revoca TODAS las sesiones del usuario y crea
    una nueva. Devuelve (usuario, token de sesión).

    El token se marca con un UPDATE condicional (`used_at IS NULL`): si llegan dos usos a la vez,
    el segundo no encuentra fila y responde 404.
    """
    service.validate_password(password)
    password_hash = hash_password(password)
    now = datetime.now(UTC)
    async with platform_session() as s:
        user_id = await s.scalar(
            update(UserToken)
            .where(
                UserToken.token_hash == token_hash(token),
                UserToken.used_at.is_(None),
                UserToken.expires_at > now,
                UserToken.user_id.in_(select(User.id).where(User.status == "active")),
            )
            .values(used_at=now)
            .returning(UserToken.user_id)
        )
        if user_id is None:
            raise DomainError("auth.account_token_invalid", status_code=404)
        user = await s.get(User, user_id)
        user.password_hash = password_hash
        user.last_login_at = now
        await s.execute(
            update(Session)
            .where(Session.user_id == user_id, Session.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        session_token = await create_session(s, user_id, request)
        await s.flush()
        return AuthUser.of(user), session_token


async def reset_link_for_email(email: str) -> str:
    """CLI `reset-link`: link `reset` para el usuario del email (recuperación de último recurso)."""
    email = service.validate_email(email)
    async with platform_session() as s:
        user = await s.scalar(select(User).where(User.email == email))
        if user is None:
            raise DomainError("platform.user_not_found", status_code=404)
        if user.status != "active":
            raise DomainError("platform.user_disabled", status_code=409)
        issued = await issue_account_token(s, user.id, "reset", created_by=None)
        s.add(service.platform_audit_entry(
            action="user.reset_link_created", entity="user", entity_id=str(user.id),
            data={"email": user.email, "via": "cli"},
        ))
    return service.account_link(issued.token)
