/**
 * Cliente tipado de la API (openapi-fetch + tipos de openapi-typescript, `pnpm api:gen`).
 *
 * - Siempre `credentials: "include"` (cookie de sesión host-only).
 * - Errores: el backend responde `{error: {code, message, params}}` con `message` ya localizado.
 *   `unwrap` lo convierte en `ApiError`; la UI muestra `message` y decide por `code` solo en los
 *   casos que cambian la pantalla (ver UI_ERROR_CODES).
 */
import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Me = Schemas["MeOut"];
export type MeTenant = Schemas["MeTenantOut"];
export type Tenant = Schemas["TenantOut"];
export type Invitation = Schemas["InvitationOut"];
export type AccountToken = Schemas["AccountTokenOut"];
export type AdminTenantPage = Schemas["AdminTenantPage"];
export type AdminTenant = Schemas["AdminTenantOut"];
export type AdminTenantDetail = Schemas["AdminTenantDetail"];
export type AdminUser = Schemas["AdminUserOut"];
export type AdminUserListItem = Schemas["AdminUserListItem"];
export type AdminUserDetail = Schemas["AdminUserDetail"];
export type Member = Schemas["MemberOut"];
export type PendingInvitation = Schemas["PendingInvitationOut"];
export type AuditItem = Schemas["AuditItemOut"];
export type PlatformAuditItem = Schemas["PlatformAuditItemOut"];

export const api = createClient<paths>({
  // Absoluta para que también funcione fuera del navegador (tests en jsdom/node).
  baseUrl: typeof window !== "undefined" ? window.location.origin : "",
  credentials: "include",
  // Se resuelve en cada llamada (no al crear el cliente): así lo pueden interceptar los tests.
  fetch: (request) => globalThis.fetch(request),
});

/** Códigos del backend que cambian la UI (además de mostrar el mensaje). */
export const UI_ERROR_CODES = {
  notAuthenticated: "auth.not_authenticated", // → login, con vuelta a la ruta actual
  tenantNotFound: "platform.tenant_not_found", // → pantalla 404 con link al selector
  forbidden: "auth.forbidden", // → fuera de la sección (por ejemplo, admin)
  invitationInvalid: "auth.invitation_invalid",
  accountTokenInvalid: "auth.account_token_invalid",
} as const;

/** Código propio del front: no hubo respuesta del backend o no tuvo el formato esperado. */
export const NETWORK_ERROR = "web.network_error";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly params: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

interface ErrorBody {
  error?: { code?: string; message?: string; params?: Record<string, unknown> };
}

/** Resultado de openapi-fetch → data, o ApiError. `message` vacío = usar t("errors.network"). */
export async function unwrap<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result;
  try {
    result = await promise;
  } catch {
    throw new ApiError(0, NETWORK_ERROR, "");
  }
  const { data, error, response } = result;
  if (response.ok) return data as T;
  const body = (error ?? {}) as ErrorBody;
  if (body.error?.code) {
    throw new ApiError(response.status, body.error.code, body.error.message ?? "", body.error.params ?? {});
  }
  throw new ApiError(response.status, NETWORK_ERROR, "");
}

export function isApiError(e: unknown, code?: string): e is ApiError {
  return e instanceof ApiError && (code === undefined || e.code === code);
}
