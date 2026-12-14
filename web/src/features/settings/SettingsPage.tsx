import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import type { Tenant } from "@/api/client";
import { tenantAuditQuery, tenantQuery, updateTenant } from "@/api/queries";
import { AuditList } from "@/components/AuditList";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { Pagination } from "@/components/Pagination";
import { EmptyState, ListSkeleton, QueryError } from "@/components/QueryState";
import { CountryField, LocaleField, TimezoneField } from "@/components/TenantFields";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useTenantFormat } from "@/features/session/useFormat";
import { SurchargesCard, ZonesCard } from "@/features/bookings/LogisticsSettings";
import { BookingSettingsCard } from "@/features/bookings/SettingsCard";
import { QuoteTermsCard } from "@/features/bookings/TermsSettings";
import { canManage, isOwnerLevel } from "@/lib/permissions";
import { isNonEmpty } from "@/lib/validation";

const PAGE = 20;

/**
 * /console/{slug}/settings: datos del negocio y su actividad (OWNER_LEVEL) y Reservas (MANAGE:
 * seña, vencimiento y tiempos, zonas y recargos por horario).
 */
export function SettingsPage() {
  const { t } = useTranslation();
  const { slug } = useParams({ from: "/app/$slug/settings" });
  const tenant = useQuery(tenantQuery(slug));
  const fmt = useTenantFormat(tenant.data);
  if (!tenant.data) return null;
  const owner = isOwnerLevel(tenant.data.role);
  if (!canManage(tenant.data.role)) {
    return (
      <Card className="mx-auto max-w-3xl">
        <CardHeader>
          <CardTitle>{t("errors.no_access_title")}</CardTitle>
        </CardHeader>
        <CardContent className="text-muted-foreground">{t("errors.no_access")}</CardContent>
      </Card>
    );
  }
  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6">
      <h1 className="text-3xl font-semibold">{t("settings.title")}</h1>
      {owner ? (
        <TenantForm
          key={`${tenant.data.name}|${tenant.data.timezone}|${tenant.data.default_locale}|${tenant.data.country}`}
          tenant={tenant.data}
        />
      ) : null}
      <BookingSettingsCard slug={slug} locale={fmt.locale} />
      <ZonesCard slug={slug} currency={tenant.data.currency} locale={fmt.locale} />
      <SurchargesCard slug={slug} currency={tenant.data.currency} locale={fmt.locale} />
      <QuoteTermsCard slug={slug} />
      {owner ? <Activity slug={slug} tenant={tenant.data} /> : null}
    </div>
  );
}

function TenantForm({ tenant }: { tenant: Tenant }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [name, setName] = useState(tenant.name);
  const [timezone, setTimezone] = useState(tenant.timezone);
  const [locale, setLocale] = useState(tenant.default_locale);
  const [country, setCountry] = useState(tenant.country);
  const [nameError, setNameError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () =>
      updateTenant(tenant.slug, { name: name.trim(), timezone, default_locale: locale, country }),
    onSuccess: async (data) => {
      queryClient.setQueryData(tenantQuery(tenant.slug).queryKey, data);
      await queryClient.invalidateQueries({ queryKey: ["tenant", tenant.slug, "audit"] });
      await queryClient.invalidateQueries({ queryKey: ["me"] });
    },
  });
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const error = isNonEmpty(name) ? null : t("validation.name");
    setNameError(error);
    if (!error) mutation.mutate();
  };
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("settings.business")}</CardTitle>
      </CardHeader>
      <CardContent>
        <form className="flex flex-col gap-4" onSubmit={onSubmit} noValidate>
          <Field
            label={t("tenant_form.name")}
            value={name}
            onChange={(e) => setName(e.target.value)}
            error={nameError ?? undefined}
          />
          <TimezoneField value={timezone} onChange={setTimezone} />
          <LocaleField value={locale} onChange={setLocale} />
          <CountryField value={country} onChange={setCountry} />
          {mutation.isSuccess ? <Alert variant="success">{t("settings.saved")}</Alert> : null}
          <ErrorMessage error={mutation.error} />
          <Button type="submit" disabled={mutation.isPending} className="self-start">
            {mutation.isPending ? t("common.saving") : t("common.save")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function Activity({ slug, tenant }: { slug: string; tenant: Tenant }) {
  const { t } = useTranslation();
  const [offset, setOffset] = useState(0);
  const audit = useQuery(tenantAuditQuery(slug, { limit: PAGE, offset }));
  const fmt = useTenantFormat(tenant);
  return (
    <section aria-labelledby="activity-title" className="flex flex-col gap-2">
      <h2 id="activity-title" className="text-xl font-semibold">
        {t("settings.activity")}
      </h2>
      {audit.isPending ? (
        <ListSkeleton rows={3} />
      ) : audit.isError ? (
        <QueryError error={audit.error} onRetry={() => void audit.refetch()} />
      ) : audit.data.items.length === 0 ? (
        <EmptyState>{t("settings.no_activity")}</EmptyState>
      ) : (
        <>
          <AuditList items={audit.data.items} fmt={fmt} />
          <Pagination total={audit.data.total} limit={PAGE} offset={offset} onOffset={setOffset} />
        </>
      )}
    </section>
  );
}
