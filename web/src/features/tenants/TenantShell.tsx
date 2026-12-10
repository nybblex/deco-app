import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useParams } from "@tanstack/react-router";
import { Menu } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { isApiError, UI_ERROR_CODES } from "@/api/client";
import { isPlatformRole, tenantQuery } from "@/api/queries";
import { Brand } from "@/components/Brand";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Loading } from "@/components/Loading";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { useMe } from "@/features/session/useMe";
import { SideNav } from "@/features/shell/SideNav";
import { TenantSwitcher } from "@/features/shell/TenantSwitcher";
import { UserMenu } from "@/features/shell/UserMenu";

import { NotFoundPage } from "./NotFoundPage";

/** Layout del negocio: barra superior (selector + usuario), navegación lateral (menú en el celular). */
export function TenantShell() {
  const { t } = useTranslation();
  const { slug } = useParams({ from: "/app/$slug" });
  const me = useMe();
  const tenant = useQuery(tenantQuery(slug));
  const [menuOpen, setMenuOpen] = useState(false);

  if (tenant.isError && isApiError(tenant.error, UI_ERROR_CODES.tenantNotFound)) return <NotFoundPage />;
  const showAdmin = isPlatformRole(me);

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-30 flex h-16 items-center gap-2 border-b border-border bg-surface px-2 sm:px-4">
        <Button
          variant="ghost"
          size="icon"
          className="md:hidden"
          aria-label={t("nav.open_menu")}
          onClick={() => setMenuOpen(true)}
        >
          <Menu aria-hidden />
        </Button>
        <Link to="/" className="hidden rounded-sm px-1 sm:block" aria-label={t("nav.selector")}>
          <Brand />
        </Link>
        {tenant.data ? <TenantSwitcher current={tenant.data} /> : null}
        <div className="flex-1" />
        <UserMenu role={tenant.data?.role} viaPlatformRole={tenant.data?.via_platform_role} />
      </header>
      <div className="flex flex-1">
        <aside className="hidden w-60 shrink-0 border-r border-border bg-surface p-3 md:block">
          <SideNav slug={slug} showAdmin={showAdmin} />
        </aside>
        <main className="min-w-0 flex-1 p-4 sm:p-6">
          {tenant.isPending ? (
            <Loading />
          ) : tenant.isError ? (
            <ErrorMessage error={tenant.error} />
          ) : (
            <Outlet />
          )}
        </main>
      </div>
      <Dialog open={menuOpen} onOpenChange={setMenuOpen}>
        <DialogContent side="left" closeLabel={t("common.close")}>
          <DialogTitle className="mb-4">{tenant.data?.name ?? t("nav.label")}</DialogTitle>
          <SideNav slug={slug} showAdmin={showAdmin} onNavigate={() => setMenuOpen(false)} />
        </DialogContent>
      </Dialog>
    </div>
  );
}
