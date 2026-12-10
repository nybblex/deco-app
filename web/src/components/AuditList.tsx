import { ChevronDown } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Badge } from "@/components/ui/badge";
import type { FormatContext } from "@/features/session/useFormat";
import { formatDateTime, formatDateTimeWithZone } from "@/lib/format";

export interface AuditRow {
  id: number;
  action: string;
  entity: string;
  entity_id: string | null;
  data: Record<string, unknown>;
  created_at: string;
  actor: { id: string; name: string; email: string } | null;
  via_platform_role?: boolean;
  actor_platform_role?: string | null;
}

/** Auditoría (del negocio o de plataforma): fecha, actor, acción traducida, entidad y detalle. */
export function AuditList({ items, fmt }: { items: AuditRow[]; fmt: FormatContext }) {
  const { t } = useTranslation();
  return (
    <ul className="flex flex-col gap-2">
      {items.map((a) => {
        const when = fmt.showZone
          ? formatDateTimeWithZone(a.created_at, fmt.locale, fmt.timeZone)
          : formatDateTime(a.created_at, fmt.locale, fmt.timeZone);
        const hasData = Object.keys(a.data ?? {}).length > 0;
        return (
          <li key={a.id} className="rounded-lg border border-border bg-surface p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{t(`audit.action.${a.action}`, { defaultValue: a.action })}</span>
              {a.via_platform_role ? (
                <Badge variant="accent">
                  {t("audit.via_platform_role", { role: t(`roles.${a.actor_platform_role ?? "admin"}`) })}
                </Badge>
              ) : null}
            </div>
            <div className="mt-1 text-sm text-muted-foreground">
              <time dateTime={a.created_at}>{when}</time>
              {" · "}
              {a.actor ? t("audit.by", { name: a.actor.name }) : t("audit.system")}
              {" · "}
              {t(`audit.entity.${a.entity}`, { defaultValue: a.entity })}
            </div>
            {hasData ? (
              <details className="group mt-2">
                <summary className="flex cursor-pointer items-center gap-1 text-sm text-primary select-none">
                  <ChevronDown
                    className="size-4 shrink-0 transition-transform group-open:rotate-180"
                    aria-hidden
                  />
                  {t("audit.details")}
                </summary>
                <pre className="mt-2 overflow-x-auto rounded-md bg-muted p-2 text-xs">
                  {JSON.stringify(a.data, null, 2)}
                </pre>
              </details>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
