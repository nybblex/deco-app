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
