/** Queries y mutaciones de TanStack Query sobre el cliente tipado. */
import { queryOptions } from "@tanstack/react-query";

import { api, ApiError, unwrap, type Me } from "./client";

export const meKey = ["me"] as const;

/** Sesión actual: `null` si no hay (401), nunca error por eso. */
export const meQuery = queryOptions({
  queryKey: meKey,
  queryFn: async (): Promise<Me | null> => {
    try {
      return await unwrap(api.GET("/api/auth/me"));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return null;
      throw e;
    }
  },
  staleTime: 60_000,
});

export const tenantQuery = (slug: string) =>
  queryOptions({
    queryKey: ["tenant", slug],
    queryFn: () => unwrap(api.GET("/api/tenants/{slug}", { params: { path: { slug } } })),
    staleTime: 60_000,
  });

export const adminTenantsQuery = (q: string) =>
  queryOptions({
    queryKey: ["admin", "tenants", q],
    queryFn: () =>
      unwrap(
        api.GET("/api/admin/tenants", {
          params: { query: { q: q || undefined, status: "active", limit: 50 } },
        }),
      ),
    staleTime: 30_000,
  });

export const invitationQuery = (token: string) =>
  queryOptions({
    queryKey: ["invitation", token],
    queryFn: () => unwrap(api.GET("/api/auth/invitations/{token}", { params: { path: { token } } })),
    retry: false,
  });

export const accountTokenQuery = (token: string) =>
  queryOptions({
    queryKey: ["account-token", token],
    queryFn: () => unwrap(api.GET("/api/auth/account-tokens/{token}", { params: { path: { token } } })),
    retry: false,
  });

export const login = (email: string, password: string) =>
  unwrap(api.POST("/api/auth/login", { body: { email, password } }));
export const logout = () => unwrap(api.POST("/api/auth/logout"));
export const updateMe = (body: { name?: string; locale?: string }) =>
  unwrap(api.PATCH("/api/auth/me", { body }));
export const changePassword = (current_password: string, new_password: string) =>
  unwrap(api.POST("/api/auth/password", { body: { current_password, new_password } }));
export const acceptInvitation = (token: string, body: { name?: string; password?: string }) =>
  unwrap(api.POST("/api/auth/invitations/{token}/accept", { params: { path: { token } }, body }));
export const consumeAccountToken = (token: string, password: string) =>
  unwrap(
    api.POST("/api/auth/account-tokens/{token}/use", { params: { path: { token } }, body: { password } }),
  );

export const isPlatformRole = (me: Me | null | undefined) => Boolean(me?.user.platform_role);

// --------------------------------------------------------------- equipo del negocio

export interface PageParams {
  limit?: number;
  offset?: number;
}

export const membersQuery = (slug: string, page: PageParams = {}) =>
  queryOptions({
    queryKey: ["tenant", slug, "members", page],
    queryFn: () =>
      unwrap(api.GET("/api/tenants/{slug}/members", { params: { path: { slug }, query: page } })),
  });

export const tenantAuditQuery = (slug: string, page: PageParams = {}) =>
  queryOptions({
    queryKey: ["tenant", slug, "audit", page],
    queryFn: () => unwrap(api.GET("/api/tenants/{slug}/audit", { params: { path: { slug }, query: page } })),
  });

export const inviteMember = (slug: string, email: string, role: string) =>
  unwrap(api.POST("/api/tenants/{slug}/invitations", { params: { path: { slug } }, body: { email, role } }));
export const resendInvitation = (slug: string, id: string) =>
  unwrap(
    api.POST("/api/tenants/{slug}/invitations/{invitation_id}/resend", {
      params: { path: { slug, invitation_id: id } },
    }),
  );
export const revokeInvitation = (slug: string, id: string) =>
  unwrap(
    api.DELETE("/api/tenants/{slug}/invitations/{invitation_id}", {
      params: { path: { slug, invitation_id: id } },
    }),
  );
export const updateMember = (slug: string, membershipId: string, body: { role?: string; status?: string }) =>
  unwrap(
    api.PATCH("/api/tenants/{slug}/members/{membership_id}", {
      params: { path: { slug, membership_id: membershipId } },
      body,
    }),
  );

export interface TenantChanges {
  name?: string;
  timezone?: string;
  default_locale?: string;
  country?: string;
}

export const updateTenant = (slug: string, body: TenantChanges) =>
  unwrap(api.PATCH("/api/tenants/{slug}", { params: { path: { slug } }, body }));

// ------------------------------------------------------------------------ admin

export interface AdminTenantFilters extends PageParams {
  q?: string;
  status?: string;
}

export const adminTenantListQuery = (f: AdminTenantFilters) =>
  queryOptions({
    queryKey: ["admin", "tenant-list", f],
    queryFn: () =>
      unwrap(
        api.GET("/api/admin/tenants", {
          params: {
            query: { q: f.q || undefined, status: f.status || undefined, limit: f.limit, offset: f.offset },
          },
        }),
      ),
    placeholderData: (prev) => prev,
  });

export const adminTenantQuery = (id: string) =>
  queryOptions({
    queryKey: ["admin", "tenant", id],
    queryFn: () => unwrap(api.GET("/api/admin/tenants/{tenant_id}", { params: { path: { tenant_id: id } } })),
  });

export const createTenant = (body: {
  slug: string;
  name: string;
  timezone: string;
  default_locale: string;
  country: string;
  owner_email: string;
  owner_name: string;
}) => unwrap(api.POST("/api/admin/tenants", { body }));
export const adminUpdateTenant = (id: string, body: TenantChanges) =>
  unwrap(api.PATCH("/api/admin/tenants/{tenant_id}", { params: { path: { tenant_id: id } }, body }));
export const suspendTenant = (id: string) =>
  unwrap(api.POST("/api/admin/tenants/{tenant_id}/suspend", { params: { path: { tenant_id: id } } }));
export const reactivateTenant = (id: string) =>
  unwrap(api.POST("/api/admin/tenants/{tenant_id}/reactivate", { params: { path: { tenant_id: id } } }));
export const deleteTenant = (id: string, confirm_slug: string) =>
  unwrap(
    api.DELETE("/api/admin/tenants/{tenant_id}", {
      params: { path: { tenant_id: id } },
      body: { confirm_slug },
    }),
  );

export interface AdminUserFilters extends PageParams {
  q?: string;
  platform_role?: string;
  status?: string;
}

export const adminUserListQuery = (f: AdminUserFilters) =>
  queryOptions({
    queryKey: ["admin", "user-list", f],
    queryFn: () =>
      unwrap(
        api.GET("/api/admin/users", {
          params: {
            query: {
              q: f.q || undefined,
              platform_role: f.platform_role || undefined,
              status: f.status || undefined,
              limit: f.limit,
              offset: f.offset,
            },
          },
        }),
      ),
    placeholderData: (prev) => prev,
  });

export const adminUserQuery = (id: string) =>
  queryOptions({
    queryKey: ["admin", "user", id],
    queryFn: () => unwrap(api.GET("/api/admin/users/{user_id}", { params: { path: { user_id: id } } })),
  });

export const createBroker = (email: string, name: string, tenant_ids: string[]) =>
  unwrap(api.POST("/api/admin/users/brokers", { body: { email, name, tenant_ids } }));
export const setBrokerTenants = (id: string, tenant_ids: string[]) =>
  unwrap(
    api.PUT("/api/admin/users/{user_id}/broker-tenants", {
      params: { path: { user_id: id } },
      body: { tenant_ids },
    }),
  );
export const createResetLink = (id: string) =>
  unwrap(api.POST("/api/admin/users/{user_id}/reset-link", { params: { path: { user_id: id } } }));
export const setUserStatus = (id: string, status: string) =>
  unwrap(api.PATCH("/api/admin/users/{user_id}", { params: { path: { user_id: id } }, body: { status } }));
export const setPlatformRole = (id: string, platform_role: string | null) =>
  unwrap(
    api.PATCH("/api/admin/users/{user_id}/platform-role", {
      params: { path: { user_id: id } },
      body: { platform_role },
    }),
  );
export const createPlatformUser = (email: string, name: string, platform_role: string) =>
  unwrap(api.POST("/api/admin/users/platform", { body: { email, name, platform_role } }));

export const platformAuditQuery = (page: PageParams) =>
  queryOptions({
    queryKey: ["admin", "audit", page],
    queryFn: () => unwrap(api.GET("/api/admin/audit", { params: { query: page } })),
    placeholderData: (prev) => prev,
  });
