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

/** Configuración › Reservas (MANAGE): porcentaje de seña y si se retiene al cancelar. */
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
  const parsed = parseDecimal(pct, locale, 2, 3);
  const valid = parsed !== null && Number(parsed) <= 100;
  const save = useMutation({
    mutationFn: () =>
      updateSettings(slug, { deposit_percent: Number(parsed).toFixed(2), retain_deposit_on_cancel: retain }),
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
          error={!valid ? t("bookings.settings.percent_invalid") : undefined}
          onChange={(e) => setPct(e.target.value)}
        />
      </div>
      <label className="flex items-center justify-between gap-3 text-sm">
        <span>
          <span className="block font-medium">{t("bookings.settings.retain")}</span>
          <span className="text-muted-foreground">{t("bookings.settings.retain_hint")}</span>
        </span>
        <Switch checked={retain} onCheckedChange={setRetain} aria-label={t("bookings.settings.retain")} />
      </label>
      <ErrorMessage error={save.error} />
      <Button type="submit" className="self-end" disabled={!valid || save.isPending}>
        {t("common.save")}
      </Button>
    </form>
  );
}
