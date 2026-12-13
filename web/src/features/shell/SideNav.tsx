import { Link } from "@tanstack/react-router";
import { BookOpen, CalendarDays, House, Settings, ShieldCheck, Users, type LucideIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { SECTIONS, type SectionId } from "@/features/tenants/sections";
import { cn } from "@/lib/utils";

const ICONS: Record<SectionId, LucideIcon> = {
  home: House,
  catalog: BookOpen,
  bookings: CalendarDays,
  team: Users,
  settings: Settings,
};

// shrink-0 en el ícono: con rótulos largos ("Configuración" + "Próximamente") el flex lo achicaba a 0.
// Rutas de las secciones habilitadas (las demás no tienen link).
const LINKS = {
  "": "/$slug",
  bookings: "/$slug/bookings",
  catalog: "/$slug/catalog",
  team: "/$slug/team",
  settings: "/$slug/settings",
} as const;

/** Subsecciones de "Reservas" y de "Catálogo". */
const SUBLINKS = {
  bookings: [
    { id: "bookings_list", to: "/$slug/bookings", exact: false },
    { id: "bookings_calendar", to: "/$slug/calendar", exact: false },
    { id: "bookings_customers", to: "/$slug/customers", exact: false },
  ],
  catalog: [
    { id: "catalog_items", to: "/$slug/catalog", exact: true },
    { id: "catalog_packs", to: "/$slug/catalog/packs", exact: false },
    { id: "catalog_categories", to: "/$slug/catalog/categories", exact: false },
    { id: "catalog_tags", to: "/$slug/catalog/tags", exact: false },
  ],
} as const;

const itemClass = "flex min-h-11 items-center gap-3 rounded-md px-3 text-sm";
const iconClass = "size-4 shrink-0";

/** Navegación del negocio según el rol. Lo que todavía no existe aparece deshabilitado. */
export function SideNav({
  slug,
  role,
  showAdmin,
  onNavigate,
}: {
  slug: string;
  role?: string;
  showAdmin: boolean;
  onNavigate?: () => void;
}) {
  const { t } = useTranslation();
  return (
    <nav aria-label={t("nav.label")} className="flex flex-col gap-1">
      {SECTIONS.filter((s) => s.visible(role)).map((s) => {
        const Icon = ICONS[s.id];
        const to = s.path in LINKS ? LINKS[s.path as keyof typeof LINKS] : undefined;
        if (!s.enabled || !to) {
          return (
            <span
              key={s.id}
              aria-disabled="true"
              className={cn(itemClass, "cursor-not-allowed text-muted-foreground")}
            >
              <Icon className={iconClass} aria-hidden />
              <span className="min-w-0 flex-1 truncate">{t(`nav.${s.id}`)}</span>
              <span className="shrink-0 rounded-sm bg-muted px-1.5 py-0.5 text-xs">{t("nav.soon")}</span>
            </span>
          );
        }
        const link = (
          <Link
            key={s.id}
            to={to}
            params={{ slug }}
            onClick={onNavigate}
            activeOptions={{ exact: true }}
            className={cn(itemClass, "text-foreground hover:bg-muted")}
            activeProps={{ className: "bg-accent font-medium text-accent-foreground" }}
          >
            <Icon className={iconClass} aria-hidden />
            <span className="min-w-0 flex-1 truncate">{t(`nav.${s.id}`)}</span>
          </Link>
        );
        if (s.id !== "catalog" && s.id !== "bookings") return link;
        return (
          <div key={s.id} className="flex flex-col gap-1">
            <span className={cn(itemClass, "font-medium text-foreground")}>
              <Icon className={iconClass} aria-hidden />
              <span className="min-w-0 flex-1 truncate">{t(`nav.${s.id}`)}</span>
            </span>
            <ul
              className="ml-5 flex flex-col gap-1 border-l border-border pl-2"
              aria-label={t(`nav.${s.id}`)}
            >
              {SUBLINKS[s.id].map((c) => (
                <li key={c.id}>
                  <Link
                    to={c.to}
                    params={{ slug }}
                    onClick={onNavigate}
                    activeOptions={{ exact: c.exact, includeSearch: false }}
                    className={cn(itemClass, "min-h-10 text-foreground hover:bg-muted")}
                    activeProps={{
                      className: "bg-accent font-medium text-accent-foreground",
                      "aria-current": "page",
                    }}
                  >
                    {t(`nav.${c.id}`)}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      {showAdmin ? (
        <Link
          to="/admin"
          onClick={onNavigate}
          className={cn(itemClass, "mt-4 border-t border-border pt-4 text-foreground hover:bg-muted")}
        >
          <ShieldCheck className={iconClass} aria-hidden />
          <span className="min-w-0 flex-1 truncate">{t("nav.admin")}</span>
        </Link>
      ) : null}
    </nav>
  );
}
