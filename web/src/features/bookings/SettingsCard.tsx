import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { useToast } from "@/components/toast";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { decimalToInput, parseDecimal } from "@/lib/money";

import { bookingKeys, settingsQuery, updateSettings, type BookingSettings } from "./api";
import { validateTiming } from "./logisticsForm";

/**
 * Configuración › Reservas (MANAGE): porcentaje de seña, el WhatsApp del negocio (en la
 * cotización que ve el cliente), si se retiene la seña al cancelar, y
 * "Vencimiento y tiempos" (días de validez de una cotización y duración del montaje y del
 * desmontaje, que usa la ficha para proponer los horarios).
 */
export function BookingSettingsCard({ slug, locale }: { slug: string; locale: string }) {
  const { t } = useTranslation();
  const settings = useQuery(settingsQuery(slug));
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("bookings.settings.title")}</CardTitle>
      </CardHeader>
      <CardContent>
        {settings.data ? (
          <SettingsForm
            key={JSON.stringify(settings.data)}
            slug={slug}
            locale={locale}
            settings={settings.data}
          />
        ) : (
          <Skeleton className="h-24 w-full" />
        )}
      </CardContent>
    </Card>
  );
}

function SettingsForm({
  slug,
  locale,
  settings,
}: {
  slug: string;
  locale: string;
  settings: BookingSettings;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const [pct, setPct] = useState(decimalToInput(String(Number(settings.deposit_percent)), locale));
  const [retain, setRetain] = useState(settings.retain_deposit_on_cancel);
  const [phone, setPhone] = useState(settings.contact_phone ?? "");
  const [timing, setTiming] = useState({
    validity: String(settings.quote_validity_days),
    setup: String(settings.setup_duration_minutes),
    teardown: String(settings.teardown_duration_minutes),
  });
  const timingErrors = validateTiming(timing);
  const parsed = parseDecimal(pct, locale, 2, 3);
  const pctValid = parsed !== null && Number(parsed) <= 100;
  const valid = pctValid && !Object.keys(timingErrors).length;
  const save = useMutation({
    mutationFn: () =>
      updateSettings(slug, {
        deposit_percent: Number(parsed).toFixed(2),
        retain_deposit_on_cancel: retain,
        quote_validity_days: Number(timing.validity),
        setup_duration_minutes: Number(timing.setup),
        teardown_duration_minutes: Number(timing.teardown),
        contact_phone: phone.trim() || null,
      }),
    onSuccess: (saved) => {
      qc.setQueryData(bookingKeys.settings(slug), saved);
      toast(t("bookings.settings.saved"));
    },
  });
  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) save.mutate();
      }}
    >
      <div className="w-40">
        <Field
          label={t("bookings.settings.deposit_percent")}
          inputMode="decimal"
          value={pct}
          error={!pctValid ? t("bookings.settings.percent_invalid") : undefined}
          onChange={(e) => setPct(e.target.value)}
        />
      </div>
      <div className="sm:max-w-xs">
        <Field
          label={t("bookings.settings.contact_phone")}
          hint={t("bookings.settings.contact_phone_hint")}
          type="tel"
          inputMode="tel"
          autoComplete="tel"
          maxLength={40}
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
        />
      </div>
      <label className="flex items-center justify-between gap-3 text-sm">
        <span>
          <span className="block font-medium">{t("bookings.settings.retain")}</span>
          <span className="text-muted-foreground">{t("bookings.settings.retain_hint")}</span>
        </span>
        <Switch checked={retain} onCheckedChange={setRetain} aria-label={t("bookings.settings.retain")} />
      </label>
      <fieldset className="flex flex-col gap-3 border-t border-border pt-4" data-testid="timing">
        <legend className="mb-1 font-semibold">{t("bookings.settings.timing")}</legend>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field
            label={t("bookings.settings.quote_validity_days")}
            hint={t("bookings.settings.quote_validity_hint")}
            inputMode="numeric"
            value={timing.validity}
            error={timingErrors.quote_validity_days ? t("bookings.settings.validity_invalid") : undefined}
            onChange={(e) => setTiming((v) => ({ ...v, validity: e.target.value }))}
          />
          <Field
            label={t("bookings.settings.setup_minutes")}
            hint={t("bookings.settings.setup_minutes_hint")}
            inputMode="numeric"
            value={timing.setup}
            error={timingErrors.setup_duration_minutes ? t("bookings.settings.minutes_invalid") : undefined}
            onChange={(e) => setTiming((v) => ({ ...v, setup: e.target.value }))}
          />
          <Field
            label={t("bookings.settings.teardown_minutes")}
            hint={t("bookings.settings.teardown_minutes_hint")}
            inputMode="numeric"
            value={timing.teardown}
            error={
              timingErrors.teardown_duration_minutes ? t("bookings.settings.minutes_invalid") : undefined
            }
            onChange={(e) => setTiming((v) => ({ ...v, teardown: e.target.value }))}
          />
        </div>
      </fieldset>
      <ErrorMessage error={save.error} />
      <Button type="submit" className="self-end" disabled={!valid || save.isPending}>
        {t("common.save")}
      </Button>
    </form>
  );
}
