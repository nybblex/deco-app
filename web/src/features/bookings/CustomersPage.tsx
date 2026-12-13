import { keepPreviousData, useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { Search, UserPlus } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Field } from "@/components/Field";
import { ListSkeleton, QueryError } from "@/components/QueryState";
import { useToast } from "@/components/toast";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatDate, formatNumber } from "@/lib/format";
import { useDebounced } from "@/lib/useDebounced";

import { bookingKeys, createCustomer, fetchCustomers } from "./api";
import { compact, type CustomerSearch } from "./search";
import { useBookings } from "./useBookings";

/** /customers: búsqueda por nombre, teléfono o email; cantidad de reservas y la última. */
export function CustomersPage() {
  const { t } = useTranslation();
  const { slug, locale, tz, canSell } = useBookings();
  const search = useSearch({ from: "/app/$slug/customers" });
  const navigate = useNavigate({ from: "/$slug/customers" });
  const [text, setText] = useState(search.q ?? "");
  const q = useDebounced(text.trim(), 300);
  useEffect(() => {
    if (q !== (search.q ?? ""))
      void navigate({ search: (s: CustomerSearch) => compact({ ...s, q: q || undefined }), replace: true });
  }, [q, search.q, navigate]);
  const [creating, setCreating] = useState(false);

  const list = useInfiniteQuery({
    queryKey: bookingKeys.customerList(slug, search.q ?? ""),
    queryFn: ({ pageParam }) => fetchCustomers(slug, search.q ?? "", 50, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) =>
      last.offset + last.items.length < last.total ? last.offset + last.items.length : undefined,
    placeholderData: keepPreviousData,
  });
  const rows = useMemo(() => list.data?.pages.flatMap((p) => p.items) ?? [], [list.data]);
  const total = list.data?.pages[0]?.total ?? 0;

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold">{t("bookings.customers.title")}</h1>
          {list.data ? (
            <p className="text-sm text-muted-foreground">
              {t("bookings.customers.count", { count: total, formatted: formatNumber(total, locale) })}
            </p>
          ) : null}
        </div>
        {canSell ? (
          <Button onClick={() => setCreating(true)}>
            <UserPlus aria-hidden />
            {t("bookings.customer.new")}
          </Button>
        ) : null}
      </div>
      <div className="relative">
        <Label htmlFor="customers-search" className="sr-only">
          {t("bookings.customers.search")}
        </Label>
        <Search
          className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
          aria-hidden
        />
        <Input
          id="customers-search"
          type="search"
          className="pl-9"
          placeholder={t("bookings.customers.search_placeholder")}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </div>
      {list.isPending ? (
        <ListSkeleton rows={6} />
      ) : list.isError ? (
        <QueryError error={list.error} onRetry={() => void list.refetch()} />
      ) : rows.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border p-8 text-center text-muted-foreground">
          {search.q ? t("bookings.customers.no_results") : t("bookings.customers.empty")}
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {rows.map((c) => (
            <li key={c.id} data-testid="customer-row">
              <Link
                to="/$slug/customers/$customerId"
                params={{ slug, customerId: c.id }}
                className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 rounded-lg border border-border bg-surface p-3 shadow-sm hover:bg-muted sm:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)] sm:items-center"
              >
                <span className="min-w-0">
                  <span className="block truncate font-medium">{c.name}</span>
                  <span className="block truncate text-sm text-muted-foreground">
                    {c.phone ?? c.email ?? ""}
                  </span>
                </span>
                <span className="text-right text-sm sm:text-left">
                  {t("bookings.customers.bookings", { count: c.booking_count })}
                </span>
                <span className="col-span-2 text-sm text-muted-foreground sm:col-span-1">
                  {c.last_booking_at
                    ? t("bookings.customers.last", { date: formatDate(c.last_booking_at, locale, tz) })
                    : t("bookings.customers.never")}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {list.hasNextPage ? (
        <Button variant="outline" className="self-center" onClick={() => void list.fetchNextPage()}>
          {t("bookings.list.more")}
        </Button>
      ) : null}
      {creating ? <NewCustomerDialog onClose={() => setCreating(false)} /> : null}
    </div>
  );
}

function NewCustomerDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const { slug } = useBookings();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const create = useMutation({
    mutationFn: () =>
      createCustomer(slug, { name: name.trim(), phone: phone.trim() || null, email: email.trim() || null }),
    onSuccess: async (c) => {
      toast(t("bookings.customers.created"));
      void qc.invalidateQueries({ queryKey: bookingKeys.customers(slug) });
      onClose();
      await navigate({ to: "/$slug/customers/$customerId", params: { slug, customerId: c.id } });
    },
  });
  return (
    <ConfirmDialog
      open
      onOpenChange={(o) => !o && onClose()}
      title={t("bookings.customer.new")}
      confirmLabel={t("bookings.customer.create")}
      pending={create.isPending}
      error={create.error}
      onConfirm={() => {
        setSubmitted(true);
        if (name.trim()) create.mutate();
      }}
    >
      <Field
        label={t("bookings.customer.name")}
        value={name}
        maxLength={200}
        error={submitted && !name.trim() ? t("validation.required") : undefined}
        onChange={(e) => setName(e.target.value)}
      />
      <Field
        label={t("bookings.customer.phone")}
        type="tel"
        value={phone}
        maxLength={40}
        hint={t("bookings.customer.phone_hint")}
        onChange={(e) => setPhone(e.target.value)}
      />
      <Field
        label={t("bookings.customer.email")}
        type="email"
        value={email}
        maxLength={254}
        onChange={(e) => setEmail(e.target.value)}
      />
    </ConfirmDialog>
  );
}
