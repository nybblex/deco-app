"""Modelos de respuesta de la API de platform.

Exponen el contrato en el OpenAPI: la console genera sus tipos de acá (web/src/api,
`pnpm api:gen`). Los servicios devuelven dicts; FastAPI los valida contra estos modelos.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel

# ------------------------------------------------------------------- negocio


class TenantOut(BaseModel):
    """Negocio visto desde adentro (`/api/tenants/{slug}`), con el rol de quien pregunta."""

    id: UUID
    slug: str
    name: str
    timezone: str
    default_locale: str
    currency: str
    country: str
    role: str
    via_platform_role: bool


class MemberOut(BaseModel):
    membership_id: UUID
    user_id: UUID
    name: str
    email: str
    role: str
    status: str
    created_at: datetime


class PendingInvitationOut(BaseModel):
    id: UUID
    email: str
    role: str
    expires_at: datetime
    created_at: datetime


class MembersPage(BaseModel):
    items: list[MemberOut]
    total: int
    limit: int
    offset: int
    invitations: list[PendingInvitationOut]


class InvitationLinkOut(BaseModel):
    invitation: PendingInvitationOut
    link: str  # se muestra UNA vez


class AuditActorOut(BaseModel):
    id: UUID
    name: str
    email: str


class AuditItemOut(BaseModel):
    id: int
    action: str
    entity: str
    entity_id: str | None
    data: dict[str, Any]
    created_at: datetime
    actor: AuditActorOut | None
    actor_platform_role: str | None
    via_platform_role: bool


class AuditPage(BaseModel):
    items: list[AuditItemOut]
    total: int
    limit: int
    offset: int


# --------------------------------------------------------------------- admin


class AdminTenantBase(BaseModel):
    id: UUID
    slug: str
    name: str
    status: str
    timezone: str
    default_locale: str
    currency: str
    country: str
    created_at: datetime


class AdminTenantOut(AdminTenantBase):
    active_members: int
    last_activity_at: datetime | None


class AdminTenantPage(BaseModel):
    items: list[AdminTenantOut]
    total: int
    limit: int
    offset: int


class TenantPersonOut(BaseModel):
    membership_id: UUID
    user_id: UUID
    name: str
    email: str
    status: str


class AdminTenantDetail(AdminTenantOut):
    owners: list[TenantPersonOut]
    brokers: list[TenantPersonOut]
    members_by_role: dict[str, int]


class TenantCreatedOut(BaseModel):
    tenant: AdminTenantDetail
    owner_invitation_link: str  # se muestra UNA vez
    owner_invitation_expires_at: datetime
    invitation_id: UUID


class AdminUserOut(BaseModel):
    id: UUID
    email: str
    name: str
    platform_role: str | None
    status: str
    locale: str
    has_password: bool
    last_login_at: datetime | None
    created_at: datetime


class UserAccessOut(BaseModel):
    tenants: int
    roles: dict[str, int]


class AdminUserListItem(AdminUserOut):
    access: UserAccessOut


class AdminUserPage(BaseModel):
    items: list[AdminUserListItem]
    total: int
    limit: int
    offset: int


class UserMembershipOut(BaseModel):
    membership_id: UUID
    tenant_id: UUID
    slug: str
    name: str
    tenant_status: str
    role: str
    status: str


class AdminUserDetail(BaseModel):
    user: AdminUserOut
    memberships: list[UserMembershipOut]


class BrokerTenantOut(BaseModel):
    id: UUID
    slug: str
    name: str


class BrokerOut(BaseModel):
    user: AdminUserOut
    tenants: list[BrokerTenantOut]
    activation_link: str | None  # solo si el usuario no tiene contraseña; UNA vez
    activation_expires_at: datetime | None


class OneTimeLinkOut(BaseModel):
    link: str  # se muestra UNA vez
    expires_at: datetime


class PlatformUserCreatedOut(BaseModel):
    user: AdminUserOut
    activation_link: str
    activation_expires_at: datetime


class PlatformAuditItemOut(BaseModel):
    id: int
    action: str
    entity: str
    entity_id: str | None
    data: dict[str, Any]
    created_at: datetime
    actor: AuditActorOut | None


class PlatformAuditPage(BaseModel):
    items: list[PlatformAuditItemOut]
    total: int
    limit: int
    offset: int
