import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ErrorMessage } from "@/components/ErrorMessage";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";

import { availabilityQuery, settingsQuery, type Shortage } from "./api";
import { EventWhen } from "./Bits";
import { useBookings } from "./useBookings";

/**
 * 409 por stock: qué no alcanza, por elemento, y qué reservas lo ocupan. Con MANAGE ofrece
 * "Confirmar igual (sobreventa)", explicando qué significa.
 */
export function StockDialog({
  open,
  onOpenChange,
  shortages,
  window,
  bookingId,
  onForce,
  pending,
  error,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  shortages: Shortage[];
  window: { start: string; end: string } | null;
  bookingId?: string;
  onForce: () => void;
  pending?: boolean;
  error?: unknown;
}) {
  const { t } = useTranslation();
  const { slug, canManage } = useBookings();
  const ids = shortages.map((s) => s.item_id);
  const usage = useQuery({
    ...availabilityQuery(slug, {
      item_ids: ids,
      pack_ids: [],
      start: window?.start ?? "",
      end: window?.end ?? "",
      exclude: bookingId,
    }),
    enabled: open && !!window && ids.length > 0,
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={t("common.close")} className="max-h-[85dvh] overflow-y-auto sm:max-w-lg">
        <DialogTitle>{t("bookings.stock.title")}</DialogTitle>
        <DialogDescription className="mt-1">{t("bookings.stock.description")}</DialogDescription>
        <ul className="mt-4 flex flex-col gap-3" data-testid="shortages">
          {shortages.map((s) => {
            const occupied = usage.data?.items.find((a) => a.item.id === s.item_id)?.bookings ?? [];
            return (
              <li key={s.item_id} className="rounded-md border border-border p-3">
                <p className="font-medium">{s.name}</p>
                <p className="text-sm">
                  {t("bookings.stock.line", {
                    needed: String(s.needed),
                    available: String(Math.max(s.available, 0)),
                    stock: String(s.stock),
                  })}
                </p>
                {occupied.length ? (
                  <ul className="mt-2 flex flex-col gap-1 text-sm">
                    {occupied.map((u) => (
                      <li key={u.booking_id} className="flex flex-wrap gap-x-2">
                        <Link
                          to="/$slug/bookings/$bookingId"
                          params={{ slug, bookingId: u.booking_id }}
                          className="font-medium underline underline-offset-2"
                        >
                          {u.code}
                        </Link>
                        <span>{u.customer.name}</span>
                        <span className="text-muted-foreground">
                          {t("bookings.stock.uses", { count: u.quantity })} ·{" "}
                          <EventWhen start={u.setup_start} end={u.pickup_end} />
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </li>
            );
          })}
        </ul>
        {canManage ? (
          <Alert variant="warning" className="mt-4">
            {t("bookings.stock.force_explain")}
          </Alert>
        ) : (
          <p className="mt-4 text-sm text-muted-foreground">{t("bookings.stock.ask_manager")}</p>
        )}
        <div className="mt-4 flex flex-col gap-3">
          <ErrorMessage error={error} />
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              {t("bookings.stock.back")}
            </Button>
            {canManage ? (
              <Button variant="danger" onClick={onForce} disabled={pending}>
                {t("bookings.stock.force")}
              </Button>
            ) : null}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Cancelar: motivo obligatorio y "Retener la seña" (default: la configuración del negocio). */
export function CancelDialog({
  open,
  onOpenChange,
  code,
  onConfirm,
  pending,
  error,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  code: string;
  onConfirm: (reason: string, retain: boolean) => void;
  pending?: boolean;
  error?: unknown;
}) {
  const { t } = useTranslation();
  const { slug } = useBookings();
  const settings = useQuery({ ...settingsQuery(slug), enabled: open });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={t("common.close")}>
        <DialogTitle>{t("bookings.cancel.title", { code })}</DialogTitle>
        {open && settings.data ? (
          <CancelForm
            defaultRetain={settings.data.retain_deposit_on_cancel}
            onCancel={() => onOpenChange(false)}
            onConfirm={onConfirm}
            pending={pending}
            error={error}
          />
        ) : (
          <p className="mt-4 text-sm text-muted-foreground">{t("common.loading")}</p>
        )}
      </DialogContent>
    </Dialog>
  );
}

function CancelForm({
  defaultRetain,
  onCancel,
  onConfirm,
  pending,
  error,
}: {
  defaultRetain: boolean;
  onCancel: () => void;
  onConfirm: (reason: string, retain: boolean) => void;
  pending?: boolean;
  error?: unknown;
}) {
  const { t } = useTranslation();
  const [reason, setReason] = useState("");
  const [retain, setRetain] = useState(defaultRetain);
  const [submitted, setSubmitted] = useState(false);
  const missing = !reason.trim();
  return (
    <div className="mt-4 flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="cancel-reason">{t("bookings.cancel.reason")}</Label>
        <Textarea
          id="cancel-reason"
          rows={3}
          value={reason}
          maxLength={500}
          aria-invalid={submitted && missing ? true : undefined}
          onChange={(e) => setReason(e.target.value)}
        />
        {submitted && missing ? (
          <p className="text-sm text-danger">{t("bookings.cancel.reason_required")}</p>
        ) : null}
      </div>
      <label className="flex items-center justify-between gap-3 text-sm">
        <span>
          <span className="block font-medium">{t("bookings.cancel.retain")}</span>
          <span className="text-muted-foreground">{t("bookings.cancel.retain_hint")}</span>
        </span>
        <Switch checked={retain} onCheckedChange={setRetain} aria-label={t("bookings.cancel.retain")} />
      </label>
      <ErrorMessage error={error} />
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="outline" onClick={onCancel}>
          {t("bookings.cancel.back")}
        </Button>
        <Button
          variant="danger"
          disabled={pending}
          onClick={() => {
            setSubmitted(true);
            if (!missing) onConfirm(reason.trim(), retain);
          }}
        >
          {t("bookings.cancel.confirm")}
        </Button>
      </div>
    </div>
  );
}
