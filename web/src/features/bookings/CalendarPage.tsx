import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { ListSkeleton, QueryError } from "@/components/QueryState";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { fetchItems } from "@/features/catalog/api";
import { CategorySelect } from "@/features/catalog/CategorySelect";
import { formatDateTime } from "@/lib/format";
import { useDebounced } from "@/lib/useDebounced";
import { cn } from "@/lib/utils";

import { calendarQuery, type CalendarItem } from "./api";
import { EventWhen, StatusBadge, ZoneNote } from "./Bits";
import { buildAgenda, dailyUsage, placeBlocks, type AgendaDay } from "./logic";
import { compact, type CalendarSearch } from "./search";
import { addDays, todayIn, weekStart, zonedToMs } from "./time";
import { useBookings } from "./useBookings";

const LANE = 1.75; // rem por carril de bloques
const DAY_HEADER: Intl.DateTimeFormatOptions = { weekday: "short", day: "numeric" };
const DAY_TITLE: Intl.DateTimeFormatOptions = { weekday: "long", day: "numeric", month: "long" };

/** /calendar: semana por elemento (desktop) y agenda por día (celular). Semana y filtros en la URL. */
export function CalendarPage() {
  const { t } = useTranslation();
  const { slug, tz, locale } = useBookings();
  const search = useSearch({ from: "/app/$slug/calendar" });
  const navigate = useNavigate({ from: "/$slug/calendar" });
  const today = todayIn(tz);
  const week = search.week ?? weekStart(today);
  const setSearch = (patch: Partial<CalendarSearch>) =>
    void navigate({ search: (s: CalendarSearch) => compact({ ...s, ...patch }) });

  // Búsqueda de elementos: nombre o código → ids (debounce, a la URL).
  const [text, setText] = useState(search.q ?? "");
  const q = useDebounced(text.trim(), 300);
  useEffect(() => {
    if (q !== (search.q ?? ""))
      void navigate({ search: (s: CalendarSearch) => compact({ ...s, q: q || undefined }), replace: true });
  }, [q, search.q, navigate]);
  const matches = useQuery({
    queryKey: ["tenant", slug, "catalog", "items", "list", { q: search.q, calendar: true }],
    queryFn: () => fetchItems(slug, { q: search.q, status: "all", sort: "name" }, 100, 0),
    enabled: !!search.q,
  });
  const itemIds = useMemo(
    () => (search.q ? (matches.data?.items.map((i) => i.id) ?? []) : undefined),
    [search.q, matches.data],
  );

  const params = {
    start: week,
    end: addDays(week, 6),
    category_id: search.cat,
    item_ids: itemIds,
    include_quoted: !!search.quoted,
  };
  const cal = useQuery({
    ...calendarQuery(slug, params),
    enabled: !search.q || matches.isSuccess,
  });
  const rows = useMemo(
    () => (search.q && itemIds && itemIds.length === 0 ? [] : (cal.data?.items ?? [])),
    [cal.data, search.q, itemIds],
  );
  const days = Array.from({ length: 7 }, (_, i) => addDays(week, i));
  const dayLabel = (d: string, opts: Intl.DateTimeFormatOptions) =>
    formatDateTime(new Date(zonedToMs(d, "12:00", tz) ?? 0), locale, tz, opts);
  const range = `${dayLabel(week, { day: "numeric", month: "short" })} – ${dayLabel(addDays(week, 6), {
    day: "numeric",
    month: "short",
    year: "numeric",
  })}`;

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold">{t("bookings.calendar.title")}</h1>
          <p className="text-sm text-muted-foreground" aria-live="polite" data-testid="calendar-range">
            {range}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="icon"
            aria-label={t("bookings.calendar.prev")}
            onClick={() => setSearch({ week: addDays(week, -7) })}
          >
            <ChevronLeft aria-hidden />
          </Button>
          <Button variant="outline" onClick={() => setSearch({ week: undefined })}>
            {t("bookings.calendar.today")}
          </Button>
          <Button
            variant="outline"
            size="icon"
            aria-label={t("bookings.calendar.next")}
            onClick={() => setSearch({ week: addDays(week, 7) })}
          >
            <ChevronRight aria-hidden />
          </Button>
          <Label htmlFor="calendar-date" className="sr-only">
            {t("bookings.calendar.go_to")}
          </Label>
          <Input
            id="calendar-date"
            type="date"
            className="w-40"
            value={week}
            onChange={(e) => e.target.value && setSearch({ week: weekStart(e.target.value) })}
          />
        </div>
      </div>

      <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="relative flex-1">
          <Label htmlFor="calendar-search" className="sr-only">
            {t("bookings.calendar.search")}
          </Label>
          <Search
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <Input
            id="calendar-search"
            type="search"
            className="pl-9"
            placeholder={t("bookings.calendar.search_placeholder")}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
        <div className="sm:w-64">
          <CategorySelect
            slug={slug}
            label={t("bookings.calendar.category")}
            hideLabel
            value={search.cat ?? null}
            noneLabel={t("bookings.calendar.all_categories")}
            onChange={(id) => setSearch({ cat: id ?? undefined })}
          />
        </div>
        <label className="flex min-h-11 items-center gap-2 text-sm">
          <Switch
            checked={!!search.quoted}
            onCheckedChange={(v) => setSearch({ quoted: v ? true : undefined })}
            aria-label={t("bookings.calendar.show_quoted")}
          />
          {t("bookings.calendar.show_quoted")}
        </label>
      </div>
      <ZoneNote />

      {cal.isPending && (!search.q || matches.isSuccess) ? (
        <ListSkeleton rows={5} />
      ) : cal.isError ? (
        <QueryError error={cal.error} onRetry={() => void cal.refetch()} />
      ) : rows.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border p-8 text-center text-muted-foreground">
          {t("bookings.calendar.empty")}
        </p>
      ) : (
        <>
          <div className="hidden md:block">
            <WeekGrid rows={rows} week={week} days={days} today={today} dayLabel={dayLabel} />
          </div>
          <div className="md:hidden">
            <Agenda days={buildAgenda(rows, week, tz)} dayLabel={dayLabel} />
          </div>
        </>
      )}
    </div>
  );
}

function WeekGrid({
  rows,
  week,
  days,
  today,
  dayLabel,
}: {
  rows: CalendarItem[];
  week: string;
  days: string[];
  today: string;
  dayLabel: (d: string, o: Intl.DateTimeFormatOptions) => string;
}) {
  const { t } = useTranslation();
  const { slug, tz } = useBookings();
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-surface" data-testid="week-grid">
      <div className="min-w-[56rem]">
        <div className="grid grid-cols-[14rem_repeat(7,minmax(0,1fr))] border-b border-border text-sm">
          <div className="p-2 font-medium">{t("bookings.calendar.item")}</div>
          {days.map((d) => (
            <div
              key={d}
              className={cn(
                "border-l border-border p-2 text-center",
                d === today && "bg-accent font-semibold",
              )}
            >
              {dayLabel(d, DAY_HEADER)}
            </div>
          ))}
        </div>
        {rows.map((row) => {
          const usage = dailyUsage(row.blocks, week, tz);
          const placed = placeBlocks(row.blocks, week, tz);
          const lanes = Math.max(1, ...placed.map((p) => p.lane + 1));
          return (
            <div
              key={row.item.id}
              className="grid grid-cols-[14rem_repeat(7,minmax(0,1fr))] border-b border-border last:border-b-0"
              data-testid="calendar-row"
            >
              <div className="flex flex-col justify-center p-2">
                <Link
                  to="/$slug/catalog/items/$itemId"
                  params={{ slug, itemId: row.item.id }}
                  className="truncate text-sm font-medium hover:underline"
                >
                  {row.item.name}
                </Link>
                <span className="text-xs text-muted-foreground">
                  {t("bookings.calendar.stock", { count: row.stock })}
                </span>
              </div>
              <div className="relative col-span-7 grid grid-cols-7">
                {usage.map((n, i) => (
                  <div
                    key={days[i]}
                    className={cn(
                      "border-l border-border px-1 pt-1 text-right text-xs tabular-nums",
                      n > row.stock ? "font-semibold text-danger" : "text-muted-foreground",
                    )}
                    style={{ minHeight: `${lanes * LANE + 1.5}rem` }}
                    data-testid="calendar-usage"
                  >
                    {n ? `${n}/${row.stock}` : ""}
                  </div>
                ))}
                {placed.map(({ usage: u, left, width, lane }) => (
                  <Link
                    key={u.booking_id}
                    to="/$slug/bookings/$bookingId"
                    params={{ slug, bookingId: u.booking_id }}
                    title={t("bookings.calendar.block_title", {
                      code: u.code,
                      name: u.customer.name,
                      count: u.quantity,
                    })}
                    className={cn(
                      "absolute flex items-center truncate rounded-sm px-1.5 text-xs font-medium",
                      u.status === "confirmed"
                        ? "bg-primary text-primary-foreground hover:bg-primary-hover"
                        : "border border-dashed border-primary bg-accent text-accent-foreground opacity-80",
                    )}
                    style={{
                      left: `${left * 100}%`,
                      width: `${width * 100}%`,
                      top: `${1.25 + lane * LANE}rem`,
                      height: `${LANE - 0.25}rem`,
                    }}
                    data-testid="calendar-block"
                    data-status={u.status}
                  >
                    {t("bookings.calendar.block", { name: u.customer.name, count: u.quantity })}
                  </Link>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** Celular: cada día con sus eventos (horario de montaje, cliente y estado) y lo que sale. */
function Agenda({
  days,
  dayLabel,
}: {
  days: AgendaDay[];
  dayLabel: (d: string, o: Intl.DateTimeFormatOptions) => string;
}) {
  const { t } = useTranslation();
  const { slug } = useBookings();
  if (!days.length) return <p className="text-muted-foreground">{t("bookings.calendar.empty")}</p>;
  return (
    <ol className="flex flex-col gap-4" data-testid="agenda">
      {days.map((d) => (
        <li key={d.date} className="flex flex-col gap-2">
          <h2 className="text-lg font-semibold first-letter:uppercase">{dayLabel(d.date, DAY_TITLE)}</h2>
          <ul className="flex flex-col gap-2">
            {d.events.map((e) => (
              <li
                key={e.booking_id}
                className="rounded-lg border border-border bg-surface p-3"
                data-testid="agenda-event"
              >
                <div className="flex items-start justify-between gap-2">
                  <Link
                    to="/$slug/bookings/$bookingId"
                    params={{ slug, bookingId: e.booking_id }}
                    className="min-w-0 font-medium hover:underline"
                  >
                    {e.code} · {e.customer}
                  </Link>
                  <StatusBadge status={e.status} />
                </div>
                <p className="text-sm text-muted-foreground">{e.title}</p>
                <p className="text-sm">
                  {t("bookings.calendar.setup_at")} <EventWhen start={e.setup_start} />
                </p>
                <details className="mt-1 text-sm">
                  <summary className="cursor-pointer">
                    {t("bookings.calendar.items_out", { count: e.items.length })}
                  </summary>
                  <ul className="mt-1 flex flex-col gap-0.5 pl-4">
                    {e.items.map((it) => (
                      <li key={it.id}>
                        {it.quantity} × {it.name}
                      </li>
                    ))}
                  </ul>
                </details>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ol>
  );
}
