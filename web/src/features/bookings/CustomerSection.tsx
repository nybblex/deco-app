import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { MessageCircle, Search, UserPlus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Section } from "@/features/catalog/FormBits";
import { useDebounced } from "@/lib/useDebounced";

import { bookingKeys, createCustomer, customerQuery, fetchCustomers, PHONE_TAKEN } from "./api";
import type { CustomerPick } from "./draft";
import { whatsappUrl } from "./logic";
import { useBookings } from "./useBookings";

/** Cliente de la reserva: buscar por nombre o teléfono, o cargarlo en el momento. */
export function CustomerSection({
  value,
  onChange,
  readOnly,
  error,
}: {
  value: CustomerPick | null;
  onChange: (c: CustomerPick | null) => void;
  readOnly: boolean;
  error?: string;
}) {
  const { t } = useTranslation();
  const { slug } = useBookings();
  const [creating, setCreating] = useState(false);
  return (
    <Section title={t("bookings.form.customer")}>
      {value ? (
        <CustomerCard slug={slug} customer={value} onChange={readOnly ? undefined : () => onChange(null)} />
      ) : creating ? (
        <NewCustomer
          onCreated={(c) => {
            setCreating(false);
            onChange(c);
          }}
          onCancel={() => setCreating(false)}
        />
      ) : readOnly ? null : (
        <div className="flex flex-wrap gap-2">
          <CustomerSearch onPick={onChange} />
          <Button type="button" variant="outline" onClick={() => setCreating(true)}>
            <UserPlus aria-hidden />
            {t("bookings.customer.new")}
          </Button>
        </div>
      )}
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
    </Section>
  );
}

function CustomerCard({
  slug,
  customer,
  onChange,
}: {
  slug: string;
  customer: CustomerPick;
  onChange?: () => void;
}) {
  const { t } = useTranslation();
  const detail = useQuery(customerQuery(slug, customer.id));
  const phone = detail.data?.phone ?? customer.phone;
  const wa = whatsappUrl(phone);
  return (
    <div
      className="flex flex-wrap items-start justify-between gap-2 rounded-md bg-muted p-3"
      data-testid="customer-card"
    >
      <div className="min-w-0">
        <Link
          to="/$slug/customers/$customerId"
          params={{ slug, customerId: customer.id }}
          className="font-medium hover:underline"
        >
          {detail.data?.name ?? customer.name}
        </Link>
        {phone ? (
          <p className="text-sm">
            {wa ? (
              <a
                href={wa}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 underline"
              >
                <MessageCircle className="size-4" aria-hidden />
                {phone}
                <span className="sr-only">{t("bookings.customer.whatsapp")}</span>
              </a>
            ) : (
              phone
            )}
          </p>
        ) : null}
        {detail.data?.email ? <p className="text-sm text-muted-foreground">{detail.data.email}</p> : null}
      </div>
      {onChange ? (
        <Button type="button" variant="ghost" size="sm" onClick={onChange}>
          {t("bookings.customer.change")}
        </Button>
      ) : null}
    </div>
  );
}

function CustomerSearch({ onPick }: { onPick: (c: CustomerPick) => void }) {
  const { t } = useTranslation();
  const { slug } = useBookings();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const q = useDebounced(query.trim(), 300);
  const list = useQuery({
    queryKey: [...bookingKeys.customerList(slug, q), "picker"],
    queryFn: () => fetchCustomers(slug, q, 20, 0),
    enabled: open,
    placeholderData: (prev) => prev,
  });
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button type="button" variant="outline">
          <Search aria-hidden />
          {t("bookings.customer.search")}
        </Button>
      </PopoverTrigger>
      <PopoverContent>
        <Command shouldFilter={false} label={t("bookings.customer.search")}>
          <CommandInput
            value={query}
            onValueChange={setQuery}
            placeholder={t("bookings.customer.search_placeholder")}
          />
          <CommandList>
            <CommandEmpty>{list.isFetching ? t("common.loading") : t("bookings.customer.none")}</CommandEmpty>
            {(list.data?.items ?? []).map((c) => (
              <CommandItem
                key={c.id}
                value={c.id}
                onSelect={() => {
                  onPick({ id: c.id, name: c.name, phone: c.phone });
                  setOpen(false);
                  setQuery("");
                }}
              >
                <span className="flex min-w-0 flex-col">
                  <span className="truncate">{c.name}</span>
                  {c.phone ? <span className="truncate text-xs text-muted-foreground">{c.phone}</span> : null}
                </span>
              </CommandItem>
            ))}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}

/** Alta en el momento: nombre y teléfono alcanzan. Si el teléfono ya es de otro: "Usar a {nombre}". */
function NewCustomer({
  onCreated,
  onCancel,
}: {
  onCreated: (c: CustomerPick) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const { slug } = useBookings();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const create = useMutation({
    mutationFn: () => createCustomer(slug, { name: name.trim(), phone: phone.trim() || null }),
    onSuccess: (c) => {
      void qc.invalidateQueries({ queryKey: bookingKeys.customers(slug) });
      onCreated({ id: c.id, name: c.name, phone: c.phone });
    },
  });
  const taken =
    create.error instanceof ApiError && create.error.code === PHONE_TAKEN ? create.error.params : null;
  return (
    <div className="flex flex-col gap-3" data-testid="new-customer">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label={t("bookings.customer.name")}
          value={name}
          maxLength={200}
          autoComplete="off"
          error={submitted && !name.trim() ? t("validation.required") : undefined}
          onChange={(e) => setName(e.target.value)}
        />
        <Field
          label={t("bookings.customer.phone")}
          value={phone}
          type="tel"
          inputMode="tel"
          maxLength={40}
          autoComplete="off"
          hint={t("bookings.customer.phone_hint")}
          onChange={(e) => setPhone(e.target.value)}
        />
      </div>
      {taken ? (
        <Alert variant="warning" className="flex flex-wrap items-center justify-between gap-2">
          <span>{t("bookings.customer.phone_taken", { name: String(taken.name ?? "") })}</span>
          <Button
            type="button"
            size="sm"
            onClick={() =>
              onCreated({
                id: String(taken.customer_id),
                name: String(taken.name ?? ""),
                phone: String(taken.phone ?? "") || null,
              })
            }
          >
            {t("bookings.customer.use", { name: String(taken.name ?? "") })}
          </Button>
        </Alert>
      ) : (
        <ErrorMessage error={create.error} />
      )}
      <div className="flex gap-2">
        <Button
          type="button"
          disabled={create.isPending}
          onClick={() => {
            setSubmitted(true);
            if (name.trim()) create.mutate();
          }}
        >
          {t("bookings.customer.create")}
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
      </div>
    </div>
  );
}
