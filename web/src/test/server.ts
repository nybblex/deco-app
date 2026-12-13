/**
 * Backend falso para los tests (msw): misma forma de respuestas y errores que la API real
 * ({error: {code, message, params}}), con estado en memoria que cada test arma con `db`.
 */
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

import type { AccountToken, Invitation, Me, Member, PendingInvitation, Tenant } from "@/api/client";

interface FakeUser {
  password: string;
  me: Me;
}

export const db = {
  users: new Map<string, FakeUser>(),
  session: null as Me | null,
  tenants: new Map<string, Omit<Tenant, "role" | "via_platform_role">>(),
  invitations: new Map<string, Invitation>(),
  accountTokens: new Map<string, AccountToken>(),
  /** Miembros e invitaciones pendientes por slug (GET /members). */
  members: new Map<string, Member[]>(),
  pendingInvitations: new Map<string, PendingInvitation[]>(),
  calls: [] as { method: string; path: string; body?: unknown }[],
};

export function resetDb() {
  db.users.clear();
  db.session = null;
  db.tenants.clear();
  db.invitations.clear();
  db.accountTokens.clear();
  db.members.clear();
  db.pendingInvitations.clear();
  db.calls.length = 0;
}

const MESSAGES: Record<string, string> = {
  "auth.not_authenticated": "Tu sesión no es válida o venció. Inicia sesión de nuevo.",
  "auth.invalid_credentials": "El correo o la contraseña no son correctos.",
  "platform.tenant_not_found": "No encontramos el negocio.",
  "auth.invitation_invalid": "Esta invitación no es válida.",
  "auth.account_token_invalid": "Este enlace no es válido.",
  "auth.forbidden": "No tienes permiso para hacer esto.",
};

export const apiError = (status: number, code: string) =>
  HttpResponse.json({ error: { code, message: MESSAGES[code] ?? code, params: {} } }, { status });

/** Agrega un negocio y devuelve su entrada para /me. */
export function addTenant(slug: string, name: string, extra: Partial<Tenant> = {}) {
  db.tenants.set(slug, {
    id: `00000000-0000-0000-0000-${String(db.tenants.size + 1).padStart(12, "0")}`,
    slug,
    name,
    timezone: "America/El_Salvador",
    default_locale: "es",
    currency: "USD",
    country: "SV",
    ...extra,
  } as Omit<Tenant, "role" | "via_platform_role">);
}

/** Usuario con acceso a `tenants` (slug → rol). Con platformRole, ve todos los negocios. */
export function addUser(
  email: string,
  opts: {
    name?: string;
    platformRole?: string | null;
    tenants?: Record<string, string>;
    locale?: string;
  } = {},
): Me {
  const platform = opts.platformRole ?? null;
  const access = platform
    ? [...db.tenants.values()].map((t) => ({ id: t.id, slug: t.slug, name: t.name, access: platform }))
    : Object.entries(opts.tenants ?? {}).map(([slug, role]) => {
        const t = db.tenants.get(slug);
        if (!t) throw new Error(`addUser: falta el negocio ${slug}`);
        return { id: t.id, slug, name: t.name, access: role };
      });
  const me: Me = {
    user: {
      id: `11111111-0000-0000-0000-${String(db.users.size + 1).padStart(12, "0")}`,
      email,
      name: opts.name ?? email.split("@")[0]!,
      locale: opts.locale ?? "es",
      platform_role: platform,
    },
    tenants: access.sort((a, b) => a.name.localeCompare(b.name)),
  };
  db.users.set(email, { password: "una-clave-de-prueba", me });
  return me;
}

export function signIn(email: string) {
  const u = db.users.get(email);
  if (!u) throw new Error(`signIn: no existe ${email}`);
  db.session = u.me;
}

const record = async (request: Request) => {
  const path = new URL(request.url).pathname;
  let body: unknown;
  if (request.method !== "GET" && request.headers.get("content-type")?.includes("json")) {
    body = await request.clone().json();
  }
  db.calls.push({ method: request.method, path, body });
};

export const handlers = [
  http.all("*/api/*", async ({ request }) => {
    await record(request);
  }),
  http.get("*/api/auth/me", () =>
    db.session ? HttpResponse.json(db.session) : apiError(401, "auth.not_authenticated"),
  ),
  http.post("*/api/auth/login", async ({ request }) => {
    const { email, password } = (await request.json()) as { email: string; password: string };
    const u = db.users.get(email.trim().toLowerCase());
    if (!u || u.password !== password) return apiError(401, "auth.invalid_credentials");
    db.session = u.me;
    return HttpResponse.json(u.me);
  }),
  http.post("*/api/auth/logout", () => {
    db.session = null;
    return new HttpResponse(null, { status: 204 });
  }),
  http.patch("*/api/auth/me", async ({ request }) => {
    if (!db.session) return apiError(401, "auth.not_authenticated");
    const body = (await request.json()) as { name?: string; locale?: string };
    db.session = { ...db.session, user: { ...db.session.user, ...body } };
    return HttpResponse.json(db.session);
  }),
  http.post("*/api/auth/password", () =>
    db.session ? new HttpResponse(null, { status: 204 }) : apiError(401, "auth.not_authenticated"),
  ),
  http.get("*/api/tenants/:slug", ({ params }) => {
    if (!db.session) return apiError(401, "auth.not_authenticated");
    const t = db.tenants.get(String(params.slug));
    const access = db.session.tenants.find((x) => x.slug === params.slug);
    if (!t || !access) return apiError(404, "platform.tenant_not_found");
    const via = Boolean(db.session.user.platform_role);
    return HttpResponse.json({ ...t, role: access.access, via_platform_role: via });
  }),
  http.get("*/api/admin/tenants", ({ request }) => {
    if (!db.session) return apiError(401, "auth.not_authenticated");
    if (!db.session.user.platform_role) return apiError(403, "auth.forbidden");
    const q = (new URL(request.url).searchParams.get("q") ?? "").toLowerCase();
    const items = [...db.tenants.values()]
      .filter((t) => !q || t.name.toLowerCase().includes(q) || t.slug.includes(q))
      .map((t) => ({
        ...t,
        status: "active",
        created_at: "2026-12-01T10:00:00Z",
        active_members: 1,
        last_activity_at: null,
      }));
    return HttpResponse.json({ items, total: items.length, limit: 50, offset: 0 });
  }),
  http.get("*/api/auth/invitations/:token", ({ params }) => {
    const inv = db.invitations.get(String(params.token));
    return inv ? HttpResponse.json(inv) : apiError(404, "auth.invitation_invalid");
  }),
  http.post("*/api/auth/invitations/:token/accept", async ({ params, request }) => {
    const inv = db.invitations.get(String(params.token));
    if (!inv) return apiError(404, "auth.invitation_invalid");
    const body = (await request.json()) as { name?: string; password?: string };
    let u = db.users.get(inv.email);
    if (!inv.needs_password && db.session?.user.email !== inv.email) {
      return HttpResponse.json(
        { error: { code: "auth.login_required_to_accept", message: "Inicia sesión.", params: {} } },
        { status: 401 },
      );
    }
    if (!u) {
      addUser(inv.email, { name: body.name ?? inv.email, tenants: { [inv.tenant.slug]: inv.role } });
      u = db.users.get(inv.email)!;
    } else {
      const t = db.tenants.get(inv.tenant.slug)!;
      u.me.tenants.push({ id: t.id, slug: t.slug, name: t.name, access: inv.role });
    }
    db.invitations.delete(String(params.token));
    db.session = u.me;
    return HttpResponse.json(u.me);
  }),
  http.get("*/api/auth/account-tokens/:token", ({ params }) => {
    const info = db.accountTokens.get(String(params.token));
    return info ? HttpResponse.json(info) : apiError(404, "auth.account_token_invalid");
  }),
  http.post("*/api/auth/account-tokens/:token/use", ({ params }) => {
    const info = db.accountTokens.get(String(params.token));
    if (!info) return apiError(404, "auth.account_token_invalid");
    db.accountTokens.delete(String(params.token));
    db.session = db.users.get(info.email)!.me;
    return HttpResponse.json(db.session);
  }),
];

const iso = "2026-12-01T10:00:00Z";
const adminTenant = (t: Omit<Tenant, "role" | "via_platform_role">) => ({
  ...t,
  status: "active",
  created_at: iso,
  active_members: 1,
  last_activity_at: null,
});

handlers.push(
  http.get("*/api/tenants/:slug/members", ({ params }) => {
    const slug = String(params.slug);
    const items = db.members.get(slug) ?? [];
    return HttpResponse.json({
      items,
      total: items.length,
      limit: 50,
      offset: 0,
      invitations: db.pendingInvitations.get(slug) ?? [],
    });
  }),
  http.post("*/api/tenants/:slug/invitations", async ({ request }) => {
    const { email, role } = (await request.json()) as { email: string; role: string };
    return HttpResponse.json(
      {
        invitation: { id: "inv-1", email, role, expires_at: "2026-12-17T10:00:00Z", created_at: iso },
        link: "http://localhost/console/invite/tok-nuevo",
      },
      { status: 201 },
    );
  }),
  // Reservas: lo que pide el inicio y el shell (los tests de reservas instalan su propio fake).
  http.get("*/api/tenants/:slug/bookings/upcoming", () => HttpResponse.json([])),
  http.get("*/api/tenants/:slug/booking-zones", () => HttpResponse.json([])),
  http.get("*/api/tenants/:slug/booking-surcharges", () => HttpResponse.json([])),
  http.get("*/api/tenants/:slug/calendar", ({ request }) => {
    const u = new URL(request.url);
    return HttpResponse.json({
      start: u.searchParams.get("start"),
      end: u.searchParams.get("end"),
      items: [],
    });
  }),
  http.get("*/api/tenants/:slug/audit", () =>
    HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0 }),
  ),
  http.get("*/api/admin/tenants/:id", ({ params }) => {
    const t = [...db.tenants.values()].find((x) => x.id === params.id);
    if (!t) return apiError(404, "platform.tenant_not_found");
    return HttpResponse.json({ ...adminTenant(t), owners: [], brokers: [], members_by_role: { owner: 1 } });
  }),
  http.get("*/api/admin/users", () => {
    const items = [...db.users.values()].map((u) => ({
      id: u.me.user.id,
      email: u.me.user.email,
      name: u.me.user.name,
      platform_role: u.me.user.platform_role,
      status: "active",
      locale: u.me.user.locale,
      has_password: true,
      last_login_at: null,
      created_at: iso,
      access: { tenants: u.me.tenants.length, roles: {} },
    }));
    return HttpResponse.json({ items, total: items.length, limit: 25, offset: 0 });
  }),
  http.get("*/api/admin/audit", () => HttpResponse.json({ items: [], total: 0, limit: 25, offset: 0 })),
);

export const server = setupServer(...handlers);

export const callsTo = (method: string, path: string) =>
  db.calls.filter((c) => c.method === method && c.path === path);
