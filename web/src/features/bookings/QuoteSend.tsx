import { useQuery } from "@tanstack/react-query";
import { ClipboardCopy, FileDown, MessageCircle } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Field } from "@/components/Field";
import { MoneyInput } from "@/components/MoneyInput";
import { useToast } from "@/components/toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime } from "@/lib/format";
import { fromCents, toCents } from "@/lib/money";

import {
  PAYMENT_METHODS,
  quoteLinkQuery,
  quotePdfUrl,
  type BookingDetail,
  type DepositIn,
  type PaymentMethod,
} from "./api";
import { acceptanceState, whatsappUrl } from "./logic";
import { todayIn } from "./time";
import { useBookings } from "./useBookings";

/**
 * "Enviar cotización": el link público con tres acciones (copiar, WhatsApp al cliente con un
 * mensaje corto y el link, y el PDF). El link ya existe cuando se abre (lo genera la ficha).
 */
export function SendQuoteDialog({
  open,
  onOpenChange,
  booking,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  booking: BookingDetail;
}) {
  const { t } = useTranslation();
  const { slug } = useBookings();
  const toast = useToast();
  const link = useQuery({ ...quoteLinkQuery(slug, booking.id), enabled: open });
  const url = link.data?.url ?? null;
  const name = booking.customer.name.split(/\s+/)[0] ?? booking.customer.name;
  const wa = url
    ? whatsappUrl(
        booking.customer.phone,
        t("bookings.send.message", { name, code: booking.code, title: booking.title, link: url }),
      )
    : null;
  const copy = async () => {
    if (!url) return;
    try {
      await navigator.clipboard.writeText(url);
      toast(t("bookings.send.copied"));
    } catch {
      toast(t("bookings.send.copy_failed"), "danger");
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={t("common.close")} className="sm:max-w-lg" data-testid="send-quote">
        <DialogTitle>{t("bookings.send.title", { code: booking.code })}</DialogTitle>
        <DialogDescription className="mt-1">{t("bookings.send.description")}</DialogDescription>
        <div className="mt-4 flex flex-col gap-3">
          {url ? (
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="quote-link">{t("bookings.send.link")}</Label>
              <Input
                id="quote-link"
                readOnly
                value={url}
                onFocus={(e) => e.target.select()}
                data-testid="quote-link"
              />
            </div>
          ) : (
            <Skeleton className="h-10 w-full" />
          )}
          <div className="grid gap-2 sm:grid-cols-3">
            <Button type="button" variant="outline" disabled={!url} onClick={() => void copy()}>
              <ClipboardCopy aria-hidden />
              {t("bookings.send.copy")}
            </Button>
            {wa ? (
              <Button type="button" variant="outline" asChild>
                <a href={wa} target="_blank" rel="noreferrer" data-testid="send-whatsapp">
                  <MessageCircle aria-hidden />
                  {t("bookings.send.whatsapp")}
                </a>
              </Button>
            ) : (
              <Button type="button" variant="outline" disabled>
                <MessageCircle aria-hidden />
                {t("bookings.send.whatsapp")}
              </Button>
            )}
            <Button type="button" variant="outline" asChild>
              <a href={quotePdfUrl(slug, booking.id)} download={`${booking.code}.pdf`} data-testid="send-pdf">
                <FileDown aria-hidden />
                {t("bookings.send.pdf")}
              </a>
            </Button>
          </div>
          {url && !wa ? (
            <p className="text-sm text-muted-foreground" data-testid="send-no-phone">
              {booking.customer.phone
                ? t("bookings.send.phone_not_international")
                : t("bookings.send.no_phone")}
            </p>
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/**
 * "Registrar seña y confirmar": el pago de seña (monto precargado: lo que falta de la seña) y la
 * confirmación en una sola operación. El 409 por stock lo maneja la ficha (diálogo de stock).
 */
export function DepositDialog({
  open,
  onOpenChange,
  booking,
  pending,
  error,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  booking: BookingDetail;
  pending?: boolean;
  error?: unknown;
  onConfirm: (payment: Omit<DepositIn, "force">) => void;
}) {
  const { t } = useTranslation();
  const { tz, currency, locale } = useBookings();
  const missing = toCents(booking.deposit_amount) - toCents(booking.deposit_paid);
  const suggested = missing > 0n ? fromCents(missing) : booking.deposit_amount;
  const [amount, setAmount] = useState<string | null>(toCents(suggested) > 0n ? suggested : null);
  const [valid, setValid] = useState(true);
  const [date, setDate] = useState(() => todayIn(tz));
  const [method, setMethod] = useState<PaymentMethod>("transfer");
  const [note, setNote] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const amountError = !valid
    ? t("validation.money")
    : !amount || toCents(amount) <= 0n
      ? t("validation.required")
      : undefined;
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("bookings.deposit.title", { code: booking.code })}
      description={t("bookings.deposit.description")}
      confirmLabel={t("bookings.actions.deposit")}
      pending={pending}
      error={error}
      onConfirm={() => {
        setSubmitted(true);
        if (!amountError && date)
          onConfirm({ amount: amount ?? "0", paid_on: date, method, note: note.trim() || null });
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2" data-testid="deposit-form">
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
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <Label htmlFor="deposit-method">{t("bookings.payments.method")}</Label>
          <Select
            id="deposit-method"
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

/** "Aceptada por Valeria el 14/12" (verde) o "Aceptación anulada: la cotización cambió" (ámbar). */
export function AcceptanceBadge({ booking }: { booking: BookingDetail }) {
  const { t } = useTranslation();
  const { tz, locale } = useBookings();
  const state = acceptanceState(booking);
  if (!state) return null;
  if (state === "invalidated")
    return (
      <Badge variant="warning" data-testid="acceptance" data-state={state}>
        {t("bookings.acceptance.invalidated")}
      </Badge>
    );
  const a = booking.last_acceptance;
  const date = formatDateTime(booking.accepted_at ?? "", locale, tz, { day: "2-digit", month: "2-digit" });
  return (
    <Badge variant="success" data-testid="acceptance" data-state={state}>
      {t("bookings.acceptance.accepted", { name: a?.customer_name ?? "", date })}
    </Badge>
  );
}
