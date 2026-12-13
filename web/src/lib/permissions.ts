/**
 * Permisos de negocio por grupos (los mismos que el backend: app/modules/platform/deps.py y
 * team.py). La UI oculta lo que no se puede hacer; el backend igual valida y, si rechaza, se
 * muestra su mensaje.
 */
export const OWNER_LEVEL: ReadonlySet<string> = new Set(["owner", "broker", "admin", "superadmin"]);
export const MANAGE: ReadonlySet<string> = new Set([...OWNER_LEVEL, "manager"]);
/** Vender: cotizar, confirmar, registrar pagos y gestionar clientes. */
export const SELL: ReadonlySet<string> = new Set([...MANAGE, "seller"]);

/** Roles que se asignan desde el negocio (broker no: lo asigna la plataforma). */
export const TEAM_ROLES = ["owner", "manager", "seller", "logistics"] as const;
const MANAGER_SCOPE = new Set(["seller", "logistics"]);

export const canManage = (role: string | undefined) => !!role && MANAGE.has(role);
export const isOwnerLevel = (role: string | undefined) => !!role && OWNER_LEVEL.has(role);
export const canSell = (role: string | undefined) => !!role && SELL.has(role);

/** Roles que `actorRole` puede invitar: owner solo OWNER_LEVEL; el resto, MANAGE. */
export function invitableRoles(actorRole: string | undefined): string[] {
  if (isOwnerLevel(actorRole)) return [...TEAM_ROLES];
  if (canManage(actorRole)) return TEAM_ROLES.filter((r) => r !== "owner");
  return [];
}

/** ¿Puede reenviar/revocar una invitación de ese rol? */
export const canHandleInvitation = (actorRole: string | undefined, role: string) =>
  isOwnerLevel(actorRole) || (canManage(actorRole) && role !== "owner");

/**
 * Roles a los que `actorRole` puede pasar a un miembro (incluye el actual). Vacío = no lo puede
 * tocar: brokers (los gestiona la plataforma) o, para un manager, cualquiera fuera de
 * seller/logistics.
 */
export function assignableRoles(
  actorRole: string | undefined,
  member: { role: string; status: string },
): string[] {
  if (member.role === "broker" || member.status === "invited") return [];
  if (isOwnerLevel(actorRole)) return [...TEAM_ROLES];
  if (canManage(actorRole) && MANAGER_SCOPE.has(member.role)) return [...MANAGER_SCOPE];
  return [];
}
