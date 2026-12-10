import { Link } from "@tanstack/react-router";
import { ChevronRight, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { isPlatformRole } from "@/api/queries";
import { Brand } from "@/components/Brand";
import { Loading } from "@/components/Loading";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useMe } from "@/features/session/useMe";
import { useTenantOptions } from "@/features/shell/useTenantOptions";
import { UserMenu } from "@/features/shell/UserMenu";

/** /console con varios negocios o rol de plataforma: selector a pantalla completa con búsqueda. */
export function HomePage() {
  const { t } = useTranslation();
  const me = useMe();
  const [query, setQuery] = useState("");
  const { options, loading } = useTenantOptions(query);
  const platform = isPlatformRole(me);

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex h-16 items-center gap-2 border-b border-border bg-surface px-3 sm:px-4">
        <Brand />
        <div className="flex-1" />
        {platform ? (
          <Button asChild variant="ghost" size="sm">
            <Link to="/admin">
              <ShieldCheck aria-hidden />
              {t("nav.admin")}
            </Link>
          </Button>
        ) : null}
        <UserMenu />
      </header>
      <main className="mx-auto flex w-full max-w-xl flex-1 flex-col gap-4 px-3 py-6">
        <h1 className="text-3xl font-semibold">{t("selector.title")}</h1>
        <p className="text-muted-foreground">{t("selector.description")}</p>
        <Input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("selector.search")}
          aria-label={t("selector.search")}
          autoFocus
        />
        {loading ? (
          <Loading />
        ) : options.length === 0 ? (
          <p className="py-6 text-center text-muted-foreground">
            {query ? t("selector.no_results") : t("selector.no_tenants")}
          </p>
        ) : (
          <ul className="flex flex-col gap-2" aria-label={t("selector.title")}>
            {options.map((o) => (
              <li key={o.slug}>
                <Link
                  to="/$slug"
                  params={{ slug: o.slug }}
                  className="flex min-h-14 items-center gap-3 rounded-lg border border-border bg-surface px-4 py-2 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate font-medium">{o.name}</span>
                    <span className="truncate text-sm text-muted-foreground">{o.slug}</span>
                  </span>
                  <ChevronRight className="size-4 text-muted-foreground" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  );
}
