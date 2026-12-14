import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { Plus, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ListSkeleton, QueryError } from "@/components/QueryState";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Tabs } from "@/components/ui/tabs";
import { formatNumber } from "@/lib/format";
import { formatMoney, toCents } from "@/lib/money";
import { cn } from "@/lib/utils";

import { bookingKeys, fetchBookings, PAGE_SIZE, type Booking } from "./api";
import { ConflictIcon, EventWhen, StatusBadge, ZoneNote } from "./Bits";
import {
  bookingFilters,
  compact,
  hasBookingFilters,
  RANGES,
  TABS,
  type BookingSearch,
  type Range,
  type Tab,
} from "./search";
import { todayIn } from "./time";
import { useBookings } from "./useBookings";

/** /console/{slug}/bookings: pestañas por estado, fechas, búsqueda y "solo con conflicto" en la URL. */
export function BookingsPage() {
  const { t } = useTranslation();
  const { slug, tz, locale, canSell } = useBookings();
  const search = useSearch({ from: "/app/$slug/bookings/" });
  const navigate = useNavigate({ from: "/$slug/bookings/" });
  const today = todayIn(tz);
  const filters = useMemo(() => bookingFilters(search, today), [search, today]);
  const tab: Tab = search.tab ?? "active";

  const setSearch = (patch: Partial<BookingSearch>) =>
    void navigate({ search: (s: BookingSearch) => compact({ ...s, ...patch }) });

  // Búsqueda: el input es inmediato; la URL, con 300 ms de debounce.
  const [text, setText] = useState(search.q ?? "");
  const pushed = useRef(search.q ?? "");
  useEffect(() => {
    if ((search.q ?? "") !== pushed.current) {
      pushed.current = search.q ?? "";
      setText(search.q ?? "");
    }
  }, [search.q]);
  useEffect(() => {
    const id = setTimeout(() => {
      const q = text.trim();
      if (q === (search.q ?? "")) return;
      pushed.current = q;
      void navigate({ search: (s: BookingSearch) => compact({ ...s, q: q || undefined }), replace: true });
    }, 300);
    return () => clearTimeout(id);
  }, [text, search.q, navigate]);

  const list = useInfiniteQuery({
    queryKey: bookingKeys.list(slug, filters),
    queryFn: ({ pageParam }) => fetchBookings(slug, filters, PAGE_SIZE, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) =>
      last.offset + last.items.length < last.total ? last.offset + last.items.length : undefined,
    placeholderData: keepPreviousData,
  });
  const rows = useMemo(() => list.data?.pages.flatMap((p) => p.items) ?? [], [list.data]);
  const total = list.data?.pages[0]?.total ?? 0;
  const range = search.range;

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold">{t("bookings.list.title")}</h1>
          {list.data ? (
            <p className="text-sm text-muted-foreground" aria-live="polite">
              {t("bookings.list.count", { count: total, formatted: formatNumber(total, locale) })}
            </p>
          ) : null}
        </div>
        {canSell ? (
          <Button asChild>
            <Link to="/$slug/bookings/new" params={{ slug }}>
              <Plus aria-hidden />
              {t("bookings.new_quote")}
            </Link>
          </Button>
        ) : null}
      </div>

      <Tabs
        label={t("bookings.list.tabs")}
        value={tab}
        onChange={(v) => setSearch({ tab: v === "active" ? undefined : v })}
        options={TABS.map((v) => ({ value: v, label: t(`bookings.tab.${v}`) }))}
      />

      <div className="flex flex-col gap-2 lg:flex-row lg:items-end">
        <div className="relative flex-1">
          <Label htmlFor="bookings-search" className="sr-only">
            {t("bookings.list.search")}
          </Label>
          <Search
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <Input
            id="bookings-search"
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t("bookings.list.search_placeholder")}
            className="pl-9"
          />
        </div>
        <div className="grid grid-cols-2 gap-2 sm:flex">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="bookings-range">{t("bookings.list.range")}</Label>
            <Select
              id="bookings-range"
              value={range ?? ""}
              onChange={(e) => {
                const v = (e.target.value || undefined) as Range | undefined;
                setSearch({
                  range: v,
                  from: v === "custom" ? (search.from ?? today) : undefined,
                  to: v === "custom" ? (search.to ?? today) : undefined,
                });
              }}
            >
              <option value="">{t("bookings.range.any")}</option>
              {RANGES.map((r) => (
                <option key={r} value={r}>
                  {t(`bookings.range.${r}`)}
                </option>
              ))}
            </Select>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="bookings-sort">{t("bookings.list.sort")}</Label>
            <Select
              id="bookings-sort"
              value={search.sort ?? "event_start"}
              onChange={(e) => setSearch({ sort: e.target.value === "-number" ? "-number" : undefined })}
            >
              <option value="event_start">{t("bookings.sort.event_start")}</option>
              <option value="-number">{t("bookings.sort.number")}</option>
            </Select>
          </div>
        </div>
        <label className="flex min-h-11 items-center gap-2 text-sm lg:pb-0">
          <Checkbox
            checked={!!search.conflict}
            onChange={(e) => setSearch({ conflict: e.target.checked ? true : undefined })}
          />
          {t("bookings.list.only_conflict")}
        </label>
        <label className="flex min-h-11 items-center gap-2 text-sm lg:pb-0">
          <Checkbox
            checked={!!search.awaiting}
            onChange={(e) => setSearch({ awaiting: e.target.checked ? true : undefined })}
          />
          {t("bookings.list.only_awaiting")}
        </label>
      </div>
      {range === "custom" ? (
        <div className="grid grid-cols-2 gap-2 sm:max-w-md">
          <DateInput
            label={t("bookings.range.from")}
            value={search.from ?? today}
            onChange={(v) => setSearch({ from: v })}
          />
          <DateInput
            label={t("bookings.range.to")}
            value={search.to ?? today}
            onChange={(v) => setSearch({ to: v })}
          />
        </div>
      ) : null}

      {list.isPending ? (
        <ListSkeleton rows={6} />
      ) : list.isError ? (
        <QueryError error={list.error} onRetry={() => void list.refetch()} />
      ) : rows.length === 0 ? (
        <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-border p-8 text-center">
          <p className="text-muted-foreground">
            {hasBookingFilters(search) ? t("bookings.list.no_results") : t("bookings.list.empty")}
          </p>
          {hasBookingFilters(search) ? (
            <Button variant="outline" asChild>
              <Link to="/$slug/bookings" params={{ slug }} search={search.tab ? { tab: search.tab } : {}}>
                {t("bookings.list.clear")}
              </Link>
            </Button>
          ) : canSell ? (
            <Button asChild>
              <Link to="/$slug/bookings/new" params={{ slug }}>
                <Plus aria-hidden />
                {t("bookings.new_quote")}
              </Link>
            </Button>
          ) : null}
        </div>
      ) : (
        <>
          <ZoneNote className="self-end" />
          <ul className="flex flex-col gap-2" aria-label={t("bookings.list.title")}>
            {rows.map((b) => (
              <BookingRow key={b.id} slug={slug} booking={b} locale={locale} />
            ))}
          </ul>
        </>
      )}
      {list.hasNextPage ? (
        <div className="flex justify-center">
          <Button
            variant="outline"
            onClick={() => void list.fetchNextPage()}
            disabled={list.isFetchingNextPage}
          >
            {list.isFetchingNextPage ? t("common.loading") : t("bookings.list.more")}
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function DateInput({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const id = `date-${label}`;
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} type="date" value={value} onChange={(e) => e.target.value && onChange(e.target.value)} />
    </div>
  );
}

/** Tarjeta en el celular; fila de tabla en desktop (una sola marca, grilla responsive). */
function BookingRow({ slug, booking: b, locale }: { slug: string; booking: Booking; locale: string }) {
  const { t } = useTranslation();
  const owes = toCents(b.balance) > 0n && b.status !== "cancelled";
  return (
    <li data-testid="booking-row">
      <Link
        to="/$slug/bookings/$bookingId"
        params={{ slug, bookingId: b.id }}
        className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 rounded-lg border border-border bg-surface p-3 shadow-sm hover:bg-muted md:grid-cols-[6rem_minmax(0,2fr)_minmax(0,1.4fr)_7rem_minmax(0,1fr)] md:items-center"
      >
        <span className="flex items-center gap-2 font-medium tabular-nums">
          {b.code}
          {b.has_conflict ? <ConflictIcon /> : null}
        </span>
        <span className="flex flex-wrap items-center justify-end gap-1 justify-self-end md:order-4 md:justify-start md:justify-self-start">
          <StatusBadge status={b.status} />
          {b.status === "quoted" && b.accepted_at ? (
            <Badge variant="success" data-testid="awaiting-deposit">
              {t("bookings.list.awaiting_deposit")}
            </Badge>
          ) : null}
        </span>
        <span className="col-span-2 min-w-0 md:order-2 md:col-span-1">
          <span className="block truncate font-medium">{b.customer.name}</span>
          <span className="block truncate text-sm text-muted-foreground">{b.title}</span>
        </span>
        <EventWhen
          start={b.event_start}
          end={b.event_end}
          className="col-span-2 text-sm md:order-3 md:col-span-1"
        />
        <span className="col-span-2 flex flex-wrap gap-x-3 text-sm tabular-nums md:order-5 md:col-span-1 md:flex-col md:items-end">
          <span>{t("bookings.list.total", { amount: formatMoney(b.total, b.currency, locale) })}</span>
          <span className={cn(owes ? "font-medium" : "text-muted-foreground")}>
            {t("bookings.list.balance", { amount: formatMoney(b.balance, b.currency, locale) })}
          </span>
        </span>
      </Link>
    </li>
  );
}
