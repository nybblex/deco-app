/**
 * Rutas de la console (TanStack Router, **code-based**): el árbol está entero en este archivo,
 * tipado, sin plugin ni archivo generado. Ver web/README.md.
 *
 *   /console/login?tenant=&redirect=&email=   LoginPage           (pública)
 *   /console/invite/$token                    InvitePage          (pública)
 *   /console/account/$token                   AccountPage         (pública)
 *   /console/                                 HomePage            (con sesión: selector o directo)
 *   /console/admin                            AdminLayout         (solo roles de plataforma) → businesses
 *   /console/admin/businesses[/$tenantId]     BusinessesPage, BusinessDetailPage
 *   /console/admin/users[/$userId]            UsersPage, UserDetailPage
 *   /console/admin/audit                      AuditPage           (solo superadmin)
 *   /console/$slug                            TenantShell > TenantHomePage
 *   /console/$slug/team                       TenantShell > TeamPage      (MANAGE)
 *   /console/$slug/settings                   TenantShell > SettingsPage  (OWNER_LEVEL)
 *   /console/$slug/catalog                    CatalogLayout > ItemsPage   (filtros en la URL)
 *   /console/$slug/catalog/items/new          ItemPage    (MANAGE; si no, vuelve al listado)
 *   /console/$slug/catalog/items/$itemId      ItemPage    (lectura sin MANAGE)
 *   /console/$slug/catalog/packs[/new|/$packId] PacksPage, PackPage
 *   /console/$slug/catalog/categories         CategoriesPage
 *   /console/$slug/catalog/tags               TagsPage
 *   /console/$slug/bookings                   BookingsPage (pestañas y filtros en la URL)
 *   /console/$slug/bookings/new?from=&customer= BookingPage (SELL; si no, vuelve al listado)
 *   /console/$slug/bookings/$bookingId        BookingPage (lectura sin SELL)
 *   /console/$slug/calendar?week=&cat=&q=&quoted= CalendarPage
 *   /console/$slug/customers[/$customerId]    CustomersPage, CustomerPage
 *   /console/$slug/$section                   TenantShell > SectionPage   (las que llegan después)
 */
import type { QueryClient } from "@tanstack/react-query";
import {
  createRootRouteWithContext,
  createRoute,
  createRouter,
  lazyRouteComponent,
  Outlet,
  redirect,
  type RouterHistory,
} from "@tanstack/react-router";

import { isPlatformRole, meQuery, tenantQuery } from "@/api/queries";
import { ErrorPage } from "@/components/ErrorPage";
import { AdminLayout } from "@/features/admin/AdminLayout";
import { AuditPage } from "@/features/admin/AuditPage";
import { BusinessDetailPage } from "@/features/admin/BusinessDetailPage";
import { BusinessesPage } from "@/features/admin/BusinessesPage";
import { UserDetailPage } from "@/features/admin/UserDetailPage";
import { UsersPage } from "@/features/admin/UsersPage";
import { AccountPage } from "@/features/auth/AccountPage";
import {
  parseBookingSearch,
  parseCalendarSearch,
  parseCustomerSearch,
  parseNewBookingSearch,
} from "@/features/bookings/search";
import { parseItemSearch, parsePackSearch } from "@/features/catalog/search";
import { InvitePage } from "@/features/auth/InvitePage";
import { LoginPage } from "@/features/auth/LoginPage";
import { appPath, BASEPATH, destinationAfterLogin } from "@/features/session/navigation";
import { NotFoundPage } from "@/features/tenants/NotFoundPage";
import { HomePage } from "@/features/tenants/HomePage";
import { SectionPage } from "@/features/tenants/SectionPage";
import { TenantHomePage } from "@/features/tenants/TenantHomePage";
import { TenantShell } from "@/features/tenants/TenantShell";
import { SettingsPage } from "@/features/settings/SettingsPage";
import { TeamPage } from "@/features/team/TeamPage";
import { canManage, canSell } from "@/lib/permissions";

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
  component: AdminLayout,
});

const adminIndexRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "/",
  beforeLoad: () => {
    throw redirect({ to: "/admin/businesses" });
  },
});

export const businessesRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "businesses",
  component: BusinessesPage,
});

export const businessDetailRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "businesses/$tenantId",
  component: BusinessDetailPage,
});

export const usersRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "users",
  component: UsersPage,
});

export const userDetailRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "users/$userId",
  component: UserDetailPage,
});

export const auditRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "audit",
  beforeLoad: ({ context }) => {
    if (context.me.user.platform_role !== "superadmin") throw redirect({ to: "/admin/businesses" });
  },
  component: AuditPage,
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

export const teamRoute = createRoute({
  getParentRoute: () => tenantRoute,
  path: "team",
  component: TeamPage,
});

export const settingsRoute = createRoute({
  getParentRoute: () => tenantRoute,
  path: "settings",
  component: SettingsPage,
});

// ---------------------------------------------------------------------- catálogo
// Pantallas en un chunk aparte (dnd-kit, formularios): se bajan al entrar al catálogo.
const catalogPage = (name: keyof typeof import("@/features/catalog/pages")) =>
  lazyRouteComponent(() => import("@/features/catalog/pages"), name);

export const catalogRoute = createRoute({
  getParentRoute: () => tenantRoute,
  path: "catalog",
  component: catalogPage("CatalogLayout"),
});

export const itemsRoute = createRoute({
  getParentRoute: () => catalogRoute,
  path: "/",
  validateSearch: parseItemSearch,
  component: catalogPage("ItemsPage"),
});

/** Sin MANAGE (seller, logistics), las pantallas de alta vuelven al listado. */
const requireManage =
  (to: "/$slug/catalog" | "/$slug/catalog/packs") =>
  async ({ context, params }: { context: RouterContext; params: { slug: string } }) => {
    let role: string | undefined;
    try {
      role = (await context.queryClient.ensureQueryData(tenantQuery(params.slug))).role;
    } catch {
      return; // negocio inexistente o sin acceso: lo resuelve el shell
    }
    if (!canManage(role)) throw redirect({ to, params: { slug: params.slug } });
  };

export const itemNewRoute = createRoute({
  getParentRoute: () => catalogRoute,
  path: "items/new",
  beforeLoad: requireManage("/$slug/catalog"),
  component: catalogPage("ItemPage"),
});

export const itemRoute = createRoute({
  getParentRoute: () => catalogRoute,
  path: "items/$itemId",
  component: catalogPage("ItemPage"),
});

export const packsRoute = createRoute({
  getParentRoute: () => catalogRoute,
  path: "packs",
  validateSearch: parsePackSearch,
  component: catalogPage("PacksPage"),
});

export const packNewRoute = createRoute({
  getParentRoute: () => catalogRoute,
  path: "packs/new",
  beforeLoad: requireManage("/$slug/catalog/packs"),
  component: catalogPage("PackPage"),
});

export const packRoute = createRoute({
  getParentRoute: () => catalogRoute,
  path: "packs/$packId",
  component: catalogPage("PackPage"),
});

export const categoriesRoute = createRoute({
  getParentRoute: () => catalogRoute,
  path: "categories",
  component: catalogPage("CategoriesPage"),
});

export const tagsRoute = createRoute({
  getParentRoute: () => catalogRoute,
  path: "tags",
  component: catalogPage("TagsPage"),
});

// ---------------------------------------------------------------------- reservas
// Otro chunk aparte (formularios, calendario): se baja al entrar a reservas.
const bookingsPage = (name: keyof typeof import("@/features/bookings/pages")) =>
  lazyRouteComponent(() => import("@/features/bookings/pages"), name);

export const bookingsRoute = createRoute({
  getParentRoute: () => tenantRoute,
  path: "bookings",
  component: Outlet,
});

export const bookingsListRoute = createRoute({
  getParentRoute: () => bookingsRoute,
  path: "/",
  validateSearch: parseBookingSearch,
  component: bookingsPage("BookingsPage"),
});

export const bookingNewRoute = createRoute({
  getParentRoute: () => bookingsRoute,
  path: "new",
  validateSearch: parseNewBookingSearch,
  // Logistics solo lee: la pantalla de alta vuelve al listado.
  beforeLoad: async ({ context, params }) => {
    let role: string | undefined;
    try {
      role = (await context.queryClient.ensureQueryData(tenantQuery(params.slug))).role;
    } catch {
      return;
    }
    if (!canSell(role)) throw redirect({ to: "/$slug/bookings", params: { slug: params.slug } });
  },
  component: bookingsPage("BookingPage"),
});

export const bookingRoute = createRoute({
  getParentRoute: () => bookingsRoute,
  path: "$bookingId",
  component: bookingsPage("BookingPage"),
});

export const calendarRoute = createRoute({
  getParentRoute: () => tenantRoute,
  path: "calendar",
  validateSearch: parseCalendarSearch,
  component: bookingsPage("CalendarPage"),
});

export const customersRoute = createRoute({
  getParentRoute: () => tenantRoute,
  path: "customers",
  validateSearch: parseCustomerSearch,
  component: bookingsPage("CustomersPage"),
});

export const customerRoute = createRoute({
  getParentRoute: () => tenantRoute,
  path: "customers/$customerId",
  component: bookingsPage("CustomerPage"),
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
  appRoute.addChildren([
    homeRoute,
    adminRoute.addChildren([
      adminIndexRoute,
      businessesRoute,
      businessDetailRoute,
      usersRoute,
      userDetailRoute,
      auditRoute,
    ]),
    tenantRoute.addChildren([
      tenantHomeRoute,
      teamRoute,
      settingsRoute,
      catalogRoute.addChildren([
        itemsRoute,
        itemNewRoute,
        itemRoute,
        packsRoute,
        packNewRoute,
        packRoute,
        categoriesRoute,
        tagsRoute,
      ]),
      bookingsRoute.addChildren([bookingsListRoute, bookingNewRoute, bookingRoute]),
      calendarRoute,
      customersRoute,
      customerRoute,
      sectionRoute,
    ]),
  ]),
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
