import { Link } from "@tanstack/react-router";
import { Building2, Users } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Brand } from "@/components/Brand";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { UserMenu } from "@/features/shell/UserMenu";
import { cn } from "@/lib/utils";

const ITEMS = [
  { id: "businesses", icon: Building2 },
  { id: "users", icon: Users },
] as const;

/** /console/admin: layout de administración (solo roles de plataforma). Las pantallas llegan en la 4b. */
export function AdminPage() {
  const { t } = useTranslation();
  const [active, setActive] = useState<(typeof ITEMS)[number]["id"]>("businesses");
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex h-16 items-center gap-2 border-b border-border bg-surface px-3 sm:px-4">
        <Link to="/" className="rounded-sm px-1" aria-label={t("nav.selector")}>
          <Brand />
        </Link>
        <span className="text-sm text-muted-foreground">{t("admin.title")}</span>
        <div className="flex-1" />
        <UserMenu />
      </header>
      <div className="flex flex-1 flex-col md:flex-row">
        <nav
          aria-label={t("admin.title")}
          className="flex gap-1 border-b border-border bg-surface p-2 md:w-60 md:flex-col md:border-r md:border-b-0 md:p-3"
        >
          {ITEMS.map(({ id, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setActive(id)}
              aria-current={active === id ? "page" : undefined}
              className={cn(
                "flex min-h-11 flex-1 items-center gap-3 rounded-md px-3 text-sm md:flex-none",
                active === id ? "bg-accent font-medium text-accent-foreground" : "hover:bg-muted",
              )}
            >
              <Icon className="size-4" aria-hidden />
              {t(`admin.${id}`)}
            </button>
          ))}
        </nav>
        <main className="flex-1 p-4 sm:p-6">
          <Card className="mx-auto max-w-3xl">
            <CardHeader>
              <CardTitle>{t(`admin.${active}`)}</CardTitle>
              <CardDescription>{t("admin.soon")}</CardDescription>
            </CardHeader>
          </Card>
        </main>
      </div>
    </div>
  );
}
