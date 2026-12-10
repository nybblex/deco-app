import { Link, Outlet } from "@tanstack/react-router";
import { Building2, ScrollText, Store, Users, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Brand } from "@/components/Brand";
import { useMe } from "@/features/session/useMe";
import { TenantSwitcher } from "@/features/shell/TenantSwitcher";
import { UserMenu } from "@/features/shell/UserMenu";
import { cn } from "@/lib/utils";

const itemClass = "flex min-h-11 items-center gap-3 rounded-md px-3 text-sm whitespace-nowrap";

/** /console/admin: barra con selector de negocio (salida a la console) y navegación de admin. */
export function AdminLayout() {
  const { t } = useTranslation();
  const me = useMe();
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const items: { to: "/admin/businesses" | "/admin/users" | "/admin/audit"; id: string; icon: LucideIcon }[] =
    [
      { to: "/admin/businesses", id: "businesses", icon: Building2 },
      { to: "/admin/users", id: "users", icon: Users },
      ...(me.user.platform_role === "superadmin"
        ? [{ to: "/admin/audit" as const, id: "audit", icon: ScrollText }]
        : []),
    ];

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-30 flex h-16 items-center gap-2 border-b border-border bg-surface px-2 sm:px-4">
        <Link to="/" className="hidden rounded-sm px-1 sm:block" aria-label={t("nav.selector")}>
          <Brand />
        </Link>
        <span className="hidden text-sm text-muted-foreground md:inline">{t("admin.title")}</span>
        <TenantSwitcher open={switcherOpen} onOpenChange={setSwitcherOpen} />
        <div className="flex-1" />
        <UserMenu />
      </header>
      <div className="flex flex-1 flex-col md:flex-row">
        <nav
          aria-label={t("admin.title")}
          className="flex gap-1 overflow-x-auto border-b border-border bg-surface p-2 md:w-60 md:flex-col md:border-r md:border-b-0 md:p-3"
        >
          {items.map(({ to, id, icon: Icon }) => (
            <Link
              key={id}
              to={to}
              className={cn(itemClass, "text-foreground hover:bg-muted")}
              activeProps={{
                className: "bg-accent font-medium text-accent-foreground",
                "aria-current": "page",
              }}
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              {t(`admin.${id}`)}
            </Link>
          ))}
          <button
            type="button"
            onClick={() => setSwitcherOpen(true)}
            className={cn(
              itemClass,
              "text-foreground hover:bg-muted md:mt-4 md:border-t md:border-border md:pt-4",
            )}
          >
            <Store className="size-4 shrink-0" aria-hidden />
            {t("admin.go_to_business")}
          </button>
        </nav>
        <main className="min-w-0 flex-1 p-4 sm:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
