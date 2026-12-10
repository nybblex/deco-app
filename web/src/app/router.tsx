/**
 * Rutas de la console (TanStack Router, **code-based**): el árbol está entero en este archivo,
 * tipado, sin plugin ni archivo generado. Ver web/README.md.
 *
 *   /console/login?tenant=&redirect=&email=   LoginPage           (pública)
 *   /console/invite/$token                    InvitePage          (pública)
 *   /console/account/$token                   AccountPage         (pública)
 *   /console/                                 HomePage            (con sesión: selector o directo)
 *   /console/admin                            AdminPage           (solo roles de plataforma)
 *   /console/$slug                            TenantShell > TenantHomePage
 *   /console/$slug/$section                   TenantShell > SectionPage
 */
import type { QueryClient } from "@tanstack/react-query";
import {
  createRootRouteWithContext,
  createRoute,
  createRouter,
  Outlet,
  redirect,
  type RouterHistory,
} from "@tanstack/react-router";

import { isPlatformRole, meQuery } from "@/api/queries";
import { ErrorPage } from "@/components/ErrorPage";
import { AdminPage } from "@/features/admin/AdminPage";
import { AccountPage } from "@/features/auth/AccountPage";
import { InvitePage } from "@/features/auth/InvitePage";
import { LoginPage } from "@/features/auth/LoginPage";
import { appPath, BASEPATH, destinationAfterLogin } from "@/features/session/navigation";
import { NotFoundPage } from "@/features/tenants/NotFoundPage";
import { HomePage } from "@/features/tenants/HomePage";
import { SectionPage } from "@/features/tenants/SectionPage";
import { TenantHomePage } from "@/features/tenants/TenantHomePage";
import { TenantShell } from "@/features/tenants/TenantShell";

export interface RouterContext {
  queryClient: QueryClient;
}

const rootRoute = createRootRouteWithContext<RouterContext>()({
  component: Outlet,
  notFoundComponent: NotFoundPage,
  errorComponent: ErrorPage,
});

// ------------------------------------------------------------------- públicas

interface LoginSearch {
  tenant?: string;
  redirect?: string;
  email?: string;
}

const str = (v: unknown) => (typeof v === "string" && v ? v : undefined);

export const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "login",
  validateSearch: (search: Record<string, unknown>): LoginSearch => ({
    tenant: str(search.tenant),
    redirect: str(search.redirect),
    email: str(search.email),
  }),
  // Con sesión, el login no se muestra: se va directo a donde corresponda.
  beforeLoad: async ({ context, search }) => {
    const me = await context.queryClient.ensureQueryData(meQuery);
    if (me) throw redirect({ to: destinationAfterLogin(me, search) });
  },
  component: LoginPage,
});

export const inviteRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "invite/$token",
  component: InvitePage,
});

export const accountRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "account/$token",
  component: AccountPage,
});

// ---------------------------------------------------------------- con sesión

const appRoute = createRoute({
  getParentRoute: () => rootRoute,
  id: "app",
  beforeLoad: async ({ context, location }) => {
    const me = await context.queryClient.ensureQueryData(meQuery);
    if (!me) {
      throw redirect({ to: "/login", search: { redirect: appPath(location.pathname, location.searchStr) } });
    }
    return { me };
  },
  component: Outlet,
});

export const homeRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/",
  // Un solo negocio (y sin rol de plataforma): directo a ese negocio.
  beforeLoad: ({ context }) => {
    const { me } = context;
    const [only, ...rest] = me.tenants;
    if (!isPlatformRole(me) && only && rest.length === 0) {
      throw redirect({ to: "/$slug", params: { slug: only.slug } });
    }
  },
  component: HomePage,
});

export const adminRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "admin",
  // El backend protege /api/admin; acá solo se evita mostrar la pantalla.
  beforeLoad: ({ context }) => {
    if (!isPlatformRole(context.me)) throw redirect({ to: "/" });
  },
  component: AdminPage,
});

export const tenantRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "$slug",
  component: TenantShell,
});

export const tenantHomeRoute = createRoute({
  getParentRoute: () => tenantRoute,
  path: "/",
  component: TenantHomePage,
});

export const sectionRoute = createRoute({
  getParentRoute: () => tenantRoute,
  path: "$section",
  component: SectionPage,
});

const routeTree = rootRoute.addChildren([
  loginRoute,
  inviteRoute,
  accountRoute,
  appRoute.addChildren([homeRoute, adminRoute, tenantRoute.addChildren([tenantHomeRoute, sectionRoute])]),
]);

export function createAppRouter(queryClient: QueryClient, history?: RouterHistory) {
  return createRouter({
    routeTree,
    basepath: BASEPATH,
    context: { queryClient },
    history,
    defaultPreload: "intent",
    scrollRestoration: true,
  });
}

export type AppRouter = ReturnType<typeof createAppRouter>;

declare module "@tanstack/react-router" {
  interface Register {
    router: AppRouter;
  }
}
