import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Field } from "@/components/Field";
import { MoneyInput } from "@/components/MoneyInput";
import { useToast } from "@/components/toast";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Section } from "@/features/catalog/FormBits";
import { formatDate } from "@/lib/format";
import { formatMoney, toCents } from "@/lib/money";

import {
  addPayment,
  bookingKeys,
  deletePayment,
  invalidateBookings,
  PAYMENT_KINDS,
  PAYMENT_METHODS,
  type BookingDetail,
  type Payment,
  type PaymentKind,
  type PaymentMethod,
} from "./api";
import { todayIn } from "./time";
import { useBookings } from "./useBookings";

/** Pagos de la reserva (en cualquier estado). Registrar: SELL; borrar: MANAGE. */
export function PaymentsSection({ booking }: { booking: BookingDetail }) {
  const { t } = useTranslation();
  const { slug, canSell, canManage, currency, locale } = useBookings();
  const qc = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Payment | null>(null);
  const remove = useMutation({
    mutationFn: (p: Payment) => deletePayment(slug, booking.id, p.id),
    onSuccess: async () => {
      setRemoving(null);
      toast(t("bookings.payments.deleted"));
      await invalidateBookings(qc, slug);
    },
  });
  const money = (v: string) => formatMoney(v, currency, locale);
  return (
    <Section
      title={t("bookings.form.payments")}
      actions={
        canSell ? (
          <Button type="button" variant="outline" onClick={() => setAdding(true)}>
            <Plus aria-hidden />
            {t("bookings.payments.add")}
          </Button>
        ) : null
      }
    >
      {booking.payments.length ? (
        <ul className="flex flex-col divide-y divide-border" aria-label={t("bookings.form.payments")}>
          {booking.payments.map((p) => (
            <li key={p.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2" data-testid="payment">
              <span className="text-sm tabular-nums">
                {formatDate(`${p.paid_on}T12:00:00Z`, locale, "UTC")}
              </span>
              <span className="text-sm">
                {t(`bookings.payment_kind.${p.kind}`)} · {t(`bookings.payment_method.${p.method}`)}
              </span>
              {p.note ? <span className="text-sm text-muted-foreground">{p.note}</span> : null}
              <span className="ml-auto flex items-center gap-1">
                <span className="font-medium tabular-nums">
                  {p.kind === "refund" ? `−${money(p.amount)}` : money(p.amount)}
                </span>
                {canManage ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={t("bookings.payments.delete", { amount: money(p.amount) })}
                    onClick={() => setRemoving(p)}
                  >
                    <Trash2 aria-hidden />
                  </Button>
                ) : null}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">{t("bookings.payments.empty")}</p>
      )}
      {adding ? <PaymentDialog booking={booking} onClose={() => setAdding(false)} /> : null}
      <ConfirmDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={t("bookings.payments.delete_title")}
        description={
          removing
            ? t("bookings.payments.delete_description", {
                amount: money(removing.amount),
                kind: t(`bookings.payment_kind.${removing.kind}`),
              })
            : undefined
        }
        confirmLabel={t("bookings.payments.delete_confirm")}
        danger
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </Section>
  );
}

/** Registrar un pago: sugiere la seña si no hay pagos y, si no, el saldo; fecha de hoy en el negocio. */
function PaymentDialog({ booking, onClose }: { booking: BookingDetail; onClose: () => void }) {
  const { t } = useTranslation();
  const { slug, tz, currency, locale } = useBookings();
  const qc = useQueryClient();
  const toast = useToast();
  const first = booking.payments.length === 0;
  const suggested = first ? booking.deposit_amount : booking.balance;
  const [kind, setKind] = useState<PaymentKind>(first ? "deposit" : "balance");
  const [amount, setAmount] = useState<string | null>(toCents(suggested) > 0n ? suggested : null);
  const [valid, setValid] = useState(true);
  const [date, setDate] = useState(todayIn(tz));
  const [method, setMethod] = useState<PaymentMethod>("transfer");
  const [note, setNote] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const add = useMutation({
    mutationFn: () =>
      addPayment(slug, booking.id, {
        kind,
        amount: amount ?? "0",
        paid_on: date,
        method,
        note: note.trim() || null,
      }),
    onSuccess: async (saved) => {
      qc.setQueryData(bookingKeys.detail(slug, booking.id), saved);
      toast(t("bookings.payments.added"));
      onClose();
      await invalidateBookings(qc, slug);
    },
  });
  const amountError = !valid
    ? t("validation.money")
    : !amount || toCents(amount) <= 0n
      ? t("validation.required")
      : undefined;
  return (
    <ConfirmDialog
      open
      onOpenChange={(o) => !o && onClose()}
      title={t("bookings.payments.add_title", { code: booking.code })}
      confirmLabel={t("bookings.payments.save")}
      pending={add.isPending}
      error={add.error}
      onConfirm={() => {
        setSubmitted(true);
        if (!amountError && date) add.mutate();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="payment-kind">{t("bookings.payments.kind")}</Label>
          <Select id="payment-kind" value={kind} onChange={(e) => setKind(e.target.value as PaymentKind)}>
            {PAYMENT_KINDS.map((k) => (
              <option key={k} value={k}>
                {t(`bookings.payment_kind.${k}`)}
              </option>
            ))}
          </Select>
        </div>
        <MoneyInput
          label={t("bookings.payments.amount")}
          value={amount}
          currency={currency}
          locale={locale}
          error={submitted ? amountError : undefined}
          onChange={({ value, valid: ok }) => {
            setAmount(value);
            setValid(ok);
          }}
        />
        <Field
          label={t("bookings.payments.date")}
          type="date"
          value={date}
          onChange={(e) => setDate(e.target.value)}
        />
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="payment-method">{t("bookings.payments.method")}</Label>
          <Select
            id="payment-method"
            value={method}
            onChange={(e) => setMethod(e.target.value as PaymentMethod)}
          >
            {PAYMENT_METHODS.map((m) => (
              <option key={m} value={m}>
                {t(`bookings.payment_method.${m}`)}
              </option>
            ))}
          </Select>
        </div>
      </div>
      <Field
        label={t("bookings.payments.note")}
        value={note}
        maxLength={500}
        onChange={(e) => setNote(e.target.value)}
      />
    </ConfirmDialog>
  );
}
