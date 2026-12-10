import { Link } from "@tanstack/react-router";
import {
  BookOpen,
  CalendarDays,
  FileText,
  House,
  Settings,
  ShieldCheck,
  Users,
  type LucideIcon,
} from "lucide-react";
import { useTranslation } from "react-i18next";

import { SECTIONS, type SectionId } from "@/features/tenants/sections";
import { cn } from "@/lib/utils";

const ICONS: Record<SectionId, LucideIcon> = {
  home: House,
  catalog: BookOpen,
  quotes: FileText,
  bookings: CalendarDays,
  team: Users,
  settings: Settings,
};

const itemClass = "flex min-h-11 items-center gap-3 rounded-md px-3 text-sm";

/** Navegación del negocio. Lo que todavía no existe aparece deshabilitado, con "Próximamente". */
export function SideNav({
  slug,
  showAdmin,
  onNavigate,
}: {
  slug: string;
  showAdmin: boolean;
  onNavigate?: () => void;
}) {
  const { t } = useTranslation();
  return (
    <nav aria-label={t("nav.label")} className="flex flex-col gap-1">
      {SECTIONS.map((s) => {
        const Icon = ICONS[s.id];
        if (!s.enabled) {
          return (
            <span
              key={s.id}
              aria-disabled="true"
              className={cn(itemClass, "cursor-not-allowed text-muted-foreground")}
            >
              <Icon className="size-4" aria-hidden />
              <span className="flex-1">{t(`nav.${s.id}`)}</span>
              <span className="rounded-sm bg-muted px-1.5 py-0.5 text-xs">{t("nav.soon")}</span>
            </span>
          );
        }
        return (
          <Link
            key={s.id}
            to="/$slug"
            params={{ slug }}
            onClick={onNavigate}
            activeOptions={{ exact: true }}
            className={cn(itemClass, "text-foreground hover:bg-muted")}
            activeProps={{ className: "bg-accent font-medium text-accent-foreground" }}
          >
            <Icon className="size-4" aria-hidden />
            {t(`nav.${s.id}`)}
          </Link>
        );
      })}
      {showAdmin ? (
        <Link
          to="/admin"
          onClick={onNavigate}
          className={cn(itemClass, "mt-4 border-t border-border pt-4 text-foreground hover:bg-muted")}
        >
          <ShieldCheck className="size-4" aria-hidden />
          {t("nav.admin")}
        </Link>
      ) : null}
    </nav>
  );
}
