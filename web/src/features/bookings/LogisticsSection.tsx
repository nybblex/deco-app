import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { useTranslation } from "react-i18next";

import { MoneyInput } from "@/components/MoneyInput";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Section } from "@/features/catalog/FormBits";
import { formatMoney } from "@/lib/money";

import { logisticsRecalculates, zonesQuery, type BookingStatus } from "./api";
import type { LineDraft } from "./draft";
import { useBookings } from "./useBookings";

/**
 * Zona y líneas de logística de la reserva. Las líneas las genera el backend (marca "auto") con
 * la zona y los horarios; se recalculan al guardar en borrador y cotizada. Solo MANAGE cambia
 * su precio o descripción (y un recálculo posterior lo pisa).
 */
export function LogisticsSection({
  status,
  zoneId,
  currentZone,
  onZone,
  lines,
  onLine,
  canPickZone,
  zoneFrozen = false,
  canEditLines,
  willRecalc,
}: {
  status: BookingStatus;
  zoneId: string | null;
  /** La zona guardada en la reserva (puede estar desactivada: se sigue mostrando). */
  currentZone: { id: string; name: string; active: boolean } | null;
  onZone: (id: string | null) => void;
  lines: LineDraft[];
  onLine: (key: string, patch: Partial<LineDraft>) => void;
  canPickZone: boolean;
  /** Confirmada: la zona no se cambia (su logística quedó fija); hay que volver a cotizada. */
  zoneFrozen?: boolean;
  canEditLines: boolean;
  /** Hay cambios sin guardar que regeneran la logística. */
  willRecalc: boolean;
}) {
  const { t } = useTranslation();
  const { slug, currency, locale } = useBookings();
  const zones = useQuery(zonesQuery(slug));
  const selectId = useId();
  // Las activas, más la actual aunque esté desactivada (la reserva la conserva).
  const options = (zones.data ?? [])
    .filter((z) => z.active || z.id === currentZone?.id)
    .map((z) => ({ id: z.id, name: z.name, active: z.active }));
  if (currentZone && !options.some((z) => z.id === currentZone.id)) options.push(currentZone);
  const label = (z: { name: string; active: boolean }) =>
    z.active ? z.name : t("bookings.logistics.zone_inactive", { name: z.name });
  const money = (v: string) => formatMoney(v, currency, locale);

  return (
    <Section
      title={t("bookings.logistics.title")}
      description={
        willRecalc
          ? t("bookings.logistics.recalc_on_save")
          : logisticsRecalculates(status)
            ? undefined
            : t("bookings.logistics.frozen")
      }
    >
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={selectId}>{t("bookings.logistics.zone")}</Label>
        <Select
          id={selectId}
          value={zoneId ?? ""}
          disabled={!canPickZone}
          onChange={(e) => onZone(e.target.value || null)}
          data-testid="zone-select"
        >
          <option value="">{t("bookings.logistics.no_zone")}</option>
          {options.map((z) => (
            <option key={z.id} value={z.id}>
              {label(z)}
            </option>
          ))}
        </Select>
        {zoneFrozen ? (
          <p className="text-xs text-muted-foreground" data-testid="zone-frozen">
            {t("bookings.logistics.zone_frozen")}
          </p>
        ) : null}
        {!zones.isPending && !zones.data?.some((z) => z.active) ? (
          <p className="text-xs text-muted-foreground">{t("bookings.logistics.no_zones")}</p>
        ) : null}
      </div>
      {lines.length ? (
        <ul className="flex flex-col gap-2" data-testid="logistics-lines">
          {lines.map((l) => (
            <li
              key={l.key}
              className="flex flex-col gap-2 rounded-md border border-border p-3"
              data-testid="logistics-line"
              data-kind={l.kind}
              data-concept={l.concept ?? undefined}
            >
              <div className="flex flex-wrap items-center gap-2">
                <div className="min-w-0 flex-1">
                  {canEditLines ? (
                    <Input
                      aria-label={t("bookings.lines.description")}
                      value={l.description}
                      maxLength={500}
                      onChange={(e) => onLine(l.key, { description: e.target.value, edited: true })}
                    />
                  ) : (
                    <span className="font-medium">{l.description}</span>
                  )}
                </div>
                <Badge variant="outline" title={t("bookings.logistics.auto_hint")}>
                  {t("bookings.logistics.auto")}
                </Badge>
                {l.edited ? <Badge variant="warning">{t("bookings.logistics.edited")}</Badge> : null}
              </div>
              <div className="flex flex-wrap items-end gap-3">
                {canEditLines ? (
                  <div className="w-40">
                    <MoneyInput
                      label={t("bookings.lines.unit_price")}
                      value={l.price}
                      currency={currency}
                      locale={locale}
                      onChange={({ value, valid }) =>
                        onLine(l.key, { price: value, priceValid: valid, edited: true })
                      }
                    />
                  </div>
                ) : null}
                <span className="ml-auto font-medium tabular-nums" data-testid="logistics-line-total">
                  {money(l.price ?? "0.00")}
                </span>
              </div>
            </li>
          ))}
        </ul>
      ) : zoneId && !willRecalc ? (
        <p className="text-sm text-muted-foreground">{t("bookings.logistics.empty")}</p>
      ) : null}
    </Section>
  );
}
