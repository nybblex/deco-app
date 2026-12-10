"""Dependencias de FastAPI para autorizar endpoints.

    @router.get("/api/tenants/{slug}/items")
    async def items(ctx: TenantContext = Depends(require_tenant_roles(SELL))):
        async with ctx.session() as s:          # tenant_session(tenant.id, user.id)
            ...
            s.add(ctx.audit("item.created", "item", str(item.id)))

Ninguna usa `yield`: cada una abre y cierra su propia transacción corta.
"""

from collections.abc import Callable, Coroutine
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import tenant_session
from app.core.errors import DomainError
from app.modules.platform import service
from app.modules.platform.auth import Auth, AuthUser, resolve_auth
from app.modules.platform.models import AuditLog

# Permisos de negocio por grupos (no por jerarquía). admin y superadmin entran por platform_role.
OWNER_LEVEL = frozenset({"owner", "broker", "admin", "superadmin"})
MANAGE = OWNER_LEVEL | {"manager"}
SELL = MANAGE | {"seller"}
OPERATE = MANAGE | {"logistics"}
ANY_MEMBER = frozenset(service.MEMBERSHIP_ROLES) | frozenset(service.PLATFORM_ROLES)


async def current_auth(request: Request) -> Auth:
    """Sesión válida o 401 `auth.not_authenticated` (sin cookie, vencida, revocada o usuario
    deshabilitado)."""
    auth = await resolve_auth(request)
    if auth is None:
        raise DomainError("auth.not_authenticated", status_code=401)
    return auth


CurrentAuth = Annotated[Auth, Depends(current_auth)]


async def current_user(auth: CurrentAuth) -> AuthUser:
    return auth.user


CurrentUser = Annotated[AuthUser, Depends(current_user)]


def require_platform_role(*roles: str) -> Callable[..., Coroutine[Any, Any, AuthUser]]:
    """`Depends(require_platform_role("admin", "superadmin"))` → 403 `auth.forbidden`."""
    allowed = frozenset(roles)
    unknown = allowed - set(service.PLATFORM_ROLES)
    if unknown or not allowed:
        raise ValueError(f"invalid platform roles: {sorted(unknown) or roles}")

    async def dep(user: CurrentUser) -> AuthUser:
        if user.platform_role not in allowed:
            raise DomainError("auth.forbidden", status_code=403)
        return user

    return dep


@dataclass(frozen=True)
class TenantContext:
    tenant: service.TenantInfo
    user: AuthUser
    role: str  # rol efectivo: platform_role o rol de la membresía
    via_platform_role: bool

    def session(self) -> AbstractAsyncContextManager[AsyncSession]:
        """Transacción con app.tenant_id y app.user_id (RLS del tenant)."""
        return tenant_session(self.tenant.id, self.user.id)

    def audit(self, action: str, entity: str, entity_id: str | None = None, data: dict | None = None) -> AuditLog:
        """Fila de audit_log del tenant con el actor; si entró por rol de plataforma, lo registra."""
        return service.audit_entry(
            tenant_id=self.tenant.id, action=action, entity=entity, entity_id=entity_id, data=data,
            actor_user_id=self.user.id,
            actor_platform_role=self.role if self.via_platform_role else None,
        )


async def tenant_context(slug: str, user: CurrentUser) -> TenantContext:
    """Tenant del path y rol efectivo. Si no existe o el usuario no tiene acceso: 404
    `platform.tenant_not_found` (el mismo error, para no filtrar que existe)."""
    tenant = await service.get_tenant_by_slug(slug)
    role = await service.can_access_tenant(user, tenant.id) if tenant else None
    if tenant is None or role is None:
        raise DomainError("platform.tenant_not_found", {"slug": slug}, status_code=404)
    return TenantContext(tenant, user, role, via_platform_role=role in service.PLATFORM_ROLES)


def require_tenant_roles(group: frozenset[str]) -> Callable[..., Coroutine[Any, Any, TenantContext]]:
    """`Depends(require_tenant_roles(SELL))` → TenantContext, o 403 `auth.forbidden`."""

    async def dep(ctx: Annotated[TenantContext, Depends(tenant_context)]) -> TenantContext:
        if ctx.role not in group:
            raise DomainError("auth.forbidden", status_code=403)
        return ctx

    return dep
