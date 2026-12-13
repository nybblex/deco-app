import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { ChevronLeft, MessageCircle, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { QueryError } from "@/components/QueryState";
import { useToast } from "@/components/toast";
import { Button } from "@/components/ui/button";
import { FormSkeleton, Section, TextAreaField } from "@/features/catalog/FormBits";

import { formatMoney } from "@/lib/money";

import { bookingKeys, customerQuery, deleteCustomer, updateCustomer, type CustomerDetail } from "./api";
import { EventWhen, StatusBadge } from "./Bits";
import { whatsappUrl } from "./logic";
import { useBookings } from "./useBookings";

/** /customers/{id}: datos editables, WhatsApp, historial de reservas y nueva cotización. */
export function CustomerPage() {
  const { customerId } = useParams({ from: "/app/$slug/customers/$customerId" });
  const { slug } = useBookings();
  const customer = useQuery(customerQuery(slug, customerId));
  if (customer.isPending) return <FormSkeleton />;
  if (customer.isError) return <QueryError error={customer.error} onRetry={() => void customer.refetch()} />;
  return <CustomerForm key={customer.data.updated_at} customer={customer.data} />;
}

function CustomerForm({ customer: c }: { customer: CustomerDetail }) {
  const { t } = useTranslation();
  const { slug, canSell, currency, locale } = useBookings();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [name, setName] = useState(c.name);
  const [phone, setPhone] = useState(c.phone ?? "");
  const [email, setEmail] = useState(c.email ?? "");
  const [notes, setNotes] = useState(c.notes ?? "");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const dirty =
    name !== c.name || phone !== (c.phone ?? "") || email !== (c.email ?? "") || notes !== (c.notes ?? "");
  const save = useMutation({
    mutationFn: () =>
      updateCustomer(slug, c.id, {
        name: name.trim(),
        phone: phone.trim() || null,
        email: email.trim() || null,
        notes: notes.trim() || null,
      }),
    onSuccess: async () => {
      toast(t("bookings.customers.saved"));
      await qc.invalidateQueries({ queryKey: bookingKeys.all(slug) });
    },
  });
  const remove = useMutation({
    mutationFn: () => deleteCustomer(slug, c.id),
    onSuccess: async () => {
      toast(t("bookings.customers.deleted"));
      void qc.invalidateQueries({ queryKey: bookingKeys.customers(slug) });
      await navigate({ to: "/$slug/customers", params: { slug } });
    },
  });
  const wa = whatsappUrl(c.phone);
  const readOnly = !canSell;

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4">
      <Link
        to="/$slug/customers"
        params={{ slug }}
        className="inline-flex min-h-9 items-center gap-1 self-start text-sm text-muted-foreground hover:text-foreground"
      >
        <ChevronLeft className="size-4" aria-hidden />
        {t("bookings.customers.title")}
      </Link>
      <div className="flex flex-wrap items-start gap-2">
        <h1 className="min-w-0 flex-1 text-3xl font-semibold break-words">{c.name}</h1>
        {wa ? (
          <Button variant="outline" asChild>
            <a href={wa} target="_blank" rel="noreferrer">
              <MessageCircle aria-hidden />
              {t("bookings.customer.whatsapp")}
            </a>
          </Button>
        ) : null}
        {canSell ? (
          <Button asChild>
            <Link to="/$slug/bookings/new" params={{ slug }} search={{ customer: c.id }}>
              <Plus aria-hidden />
              {t("bookings.customers.new_quote")}
            </Link>
          </Button>
        ) : null}
      </div>

      <Section title={t("bookings.customers.data")}>
        <Field
          label={t("bookings.customer.name")}
          value={name}
          readOnly={readOnly}
          maxLength={200}
          error={!name.trim() ? t("validation.required") : undefined}
          onChange={(e) => setName(e.target.value)}
        />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label={t("bookings.customer.phone")}
            type="tel"
            value={phone}
            readOnly={readOnly}
            maxLength={40}
            hint={t("bookings.customer.phone_hint")}
            onChange={(e) => setPhone(e.target.value)}
          />
          <Field
            label={t("bookings.customer.email")}
            type="email"
            value={email}
            readOnly={readOnly}
            maxLength={254}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <TextAreaField
          label={t("bookings.customer.notes")}
          value={notes}
          readOnly={readOnly}
          onChange={setNotes}
        />
        <ErrorMessage error={save.error} />
        {canSell ? (
          <div className="flex flex-wrap justify-between gap-2">
            <Button
              variant="ghost"
              onClick={() => setConfirmDelete(true)}
              disabled={c.booking_count > 0}
              aria-describedby={c.booking_count > 0 ? "delete-hint" : undefined}
            >
              <Trash2 aria-hidden />
              {t("bookings.customers.delete")}
            </Button>
            <Button onClick={() => save.mutate()} disabled={!dirty || !name.trim() || save.isPending}>
              {t("common.save")}
            </Button>
            {c.booking_count > 0 ? (
              <p id="delete-hint" className="basis-full text-sm text-muted-foreground">
                {t("bookings.customers.cannot_delete", { count: c.booking_count })}
              </p>
            ) : null}
          </div>
        ) : null}
      </Section>

      <Section title={t("bookings.customers.history")}>
        {c.bookings.length ? (
          <ul className="flex flex-col divide-y divide-border">
            {c.bookings.map((b) => (
              <li key={b.id}>
                <Link
                  to="/$slug/bookings/$bookingId"
                  params={{ slug, bookingId: b.id }}
                  className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 hover:bg-muted"
                >
                  <span className="font-medium tabular-nums">{b.code}</span>
                  <span className="min-w-0 flex-1 truncate">{b.title}</span>
                  <StatusBadge status={b.status} />
                  <EventWhen start={b.event_start} className="text-sm text-muted-foreground" />
                  <span className="text-sm tabular-nums">
                    {t("bookings.list.balance", { amount: formatMoney(b.balance, currency, locale) })}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">{t("bookings.customers.no_bookings")}</p>
        )}
      </Section>

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={t("bookings.customers.delete_title", { name: c.name })}
        description={t("bookings.customers.delete_description")}
        confirmLabel={t("bookings.customers.delete")}
        danger
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => remove.mutate()}
      />
    </div>
  );
}
