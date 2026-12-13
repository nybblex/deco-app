import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Plus } from "lucide-react";
import { useTranslation } from "react-i18next";

import { QueryError } from "@/components/QueryState";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime } from "@/lib/format";
import { formatMoney, toCents } from "@/lib/money";

import { upcomingQuery } from "./api";
import { ConflictIcon, StatusBadge, ZoneNote } from "./Bits";
import { useBookings } from "./useBookings";

const WEEKDAY: Intl.DateTimeFormatOptions = { weekday: "short" };
const DAY: Intl.DateTimeFormatOptions = { day: "numeric" };
const MONTH: Intl.DateTimeFormatOptions = { month: "short" };
const SETUP: Intl.DateTimeFormatOptions = { weekday: "short", hour: "numeric", minute: "2-digit" };

/** Inicio de la console: los próximos 14 días (cotizadas y confirmadas) y "Nueva cotización". */
export function UpcomingCard() {
  const { t } = useTranslation();
  const { slug, tz, locale, currency, canSell } = useBookings();
  const upcoming = useQuery(upcomingQuery(slug, 14));
  const at = (iso: string, o: Intl.DateTimeFormatOptions) => formatDateTime(iso, locale, tz, o);
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>{t("bookings.upcoming.title")}</CardTitle>
        {canSell ? (
          <Button size="sm" asChild>
            <Link to="/$slug/bookings/new" params={{ slug }}>
              <Plus aria-hidden />
              {t("bookings.new_quote")}
            </Link>
          </Button>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {upcoming.isPending ? (
          <Skeleton className="h-24 w-full" />
        ) : upcoming.isError ? (
          <QueryError error={upcoming.error} onRetry={() => void upcoming.refetch()} />
        ) : upcoming.data.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("bookings.upcoming.empty")}</p>
        ) : (
          <>
            <ul className="flex flex-col divide-y divide-border" aria-label={t("bookings.upcoming.title")}>
              {upcoming.data.map((b) => (
                <li key={b.id} data-testid="upcoming">
                  <Link
                    to="/$slug/bookings/$bookingId"
                    params={{ slug, bookingId: b.id }}
                    className="grid grid-cols-[4.5rem_1fr_auto] items-center gap-x-3 gap-y-0.5 py-2 hover:bg-muted"
                  >
                    <span className="row-span-2 flex flex-col items-center rounded-md bg-muted py-1 text-center leading-tight">
                      <span className="text-xs text-muted-foreground uppercase">
                        {at(b.event_start, WEEKDAY)}
                      </span>
                      <span className="text-xl font-semibold tabular-nums">{at(b.event_start, DAY)}</span>
                      <span className="text-xs text-muted-foreground">{at(b.event_start, MONTH)}</span>
                    </span>
                    <span className="min-w-0 truncate font-medium">
                      {b.customer.name} <span className="text-muted-foreground">· {b.title}</span>
                    </span>
                    <span className="flex items-center gap-1 justify-self-end">
                      {b.has_conflict ? <ConflictIcon /> : null}
                      <StatusBadge status={b.status} />
                    </span>
                    <span className="text-sm text-muted-foreground">
                      {t("bookings.upcoming.setup", { time: at(b.setup_start, SETUP) })}
                    </span>
                    <span className="justify-self-end text-sm tabular-nums">
                      {toCents(b.balance) > 0n
                        ? t("bookings.upcoming.balance", { amount: formatMoney(b.balance, currency, locale) })
                        : t("bookings.upcoming.paid")}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
            <ZoneNote className="self-end" />
          </>
        )}
      </CardContent>
    </Card>
  );
}
