import { useQuery } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { tenantQuery } from "@/api/queries";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { UpcomingCard } from "@/features/bookings/UpcomingCard";
import { useTenantFormat } from "@/features/session/useFormat";
import { countryName } from "@/lib/countries";
import { currencyName, formatCurrency, formatTime } from "@/lib/format";

/** Inicio del negocio: datos del negocio y el rol del usuario. */
export function TenantHomePage() {
  const { t, i18n } = useTranslation();
  const { slug } = useParams({ from: "/app/$slug/" });
  const { data: tenant } = useQuery(tenantQuery(slug));
  // Formato del negocio: idioma del usuario + país del negocio (es-SV), zona del negocio.
  const fmt = useTenantFormat(tenant);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(id);
  }, []);
  if (!tenant) return null;

  const lang = i18n.language;
  const role = t(`roles.${tenant.role}`);
  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4">
      <h1 className="text-3xl font-semibold">{tenant.name}</h1>
      <UpcomingCard />
      <Card>
        <CardHeader>
          <CardTitle>{t("tenant_home.card_title")}</CardTitle>
          <CardDescription>
            {tenant.via_platform_role
              ? t("tenant_home.role_via_platform", { role })
              : t("tenant_home.role", { role })}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-4 sm:grid-cols-2">
            <div>
              <dt className="text-sm text-muted-foreground">{t("tenant_home.name")}</dt>
              <dd className="font-medium">{tenant.name}</dd>
            </div>
            <div>
              <dt className="text-sm text-muted-foreground">{t("tenant_home.slug")}</dt>
              <dd className="font-medium">{tenant.slug}</dd>
            </div>
            <div>
              <dt className="text-sm text-muted-foreground">{t("tenant_home.timezone")}</dt>
              <dd className="font-medium">
                {tenant.timezone}
                <span className="block text-sm font-normal text-muted-foreground">
                  {t("tenant_home.local_time", { time: formatTime(now, fmt.locale, fmt.timeZone) })}
                </span>
              </dd>
            </div>
            <div>
              <dt className="text-sm text-muted-foreground">{t("tenant_home.currency")}</dt>
              <dd className="font-medium">
                {tenant.currency} · {currencyName(tenant.currency, lang)}
                <span className="block text-sm font-normal text-muted-foreground">
                  {t("tenant_home.currency_example", {
                    amount: formatCurrency(1234.5, tenant.currency, fmt.locale),
                  })}
                </span>
              </dd>
            </div>
            <div>
              <dt className="text-sm text-muted-foreground">{t("tenant_form.country")}</dt>
              <dd className="font-medium">{countryName(tenant.country, lang)}</dd>
            </div>
            <div>
              <dt className="text-sm text-muted-foreground">{t("tenant_home.language")}</dt>
              <dd className="font-medium">{t(`lang.${tenant.default_locale}`)}</dd>
            </div>
          </dl>
        </CardContent>
      </Card>
    </div>
  );
}
