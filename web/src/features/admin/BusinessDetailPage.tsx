import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { ExternalLink, Pause, Play, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { isApiError, UI_ERROR_CODES, type AdminTenantDetail } from "@/api/client";
import {
  adminTenantQuery,
  adminUpdateTenant,
  deleteTenant,
  reactivateTenant,
  suspendTenant,
} from "@/api/queries";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { ListSkeleton, QueryError } from "@/components/QueryState";
import { CountryField, LocaleField, TimezoneField } from "@/components/TenantFields";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAdminFormat } from "@/features/session/useFormat";
import { useMe } from "@/features/session/useMe";
import { countryName } from "@/lib/countries";
import { currencyName, formatDateTimeWithZone } from "@/lib/format";
import { isNonEmpty } from "@/lib/validation";

import { StatusBadge } from "./StatusBadge";

/** Admin › Negocios › detalle: datos con edición, personas y (superadmin) suspender o borrar. */
export function BusinessDetailPage() {
  const { t } = useTranslation();
  const { tenantId } = useParams({ from: "/app/admin/businesses/$tenantId" });
  const detail = useQuery(adminTenantQuery(tenantId));
  const me = useMe();

  if (detail.isPending) return <ListSkeleton rows={4} />;
  if (detail.isError) {
    if (isApiError(detail.error, UI_ERROR_CODES.tenantNotFound)) {
      return (
        <Card className="mx-auto max-w-3xl">
          <CardHeader>
            <CardTitle>{t("not_found.title")}</CardTitle>
          </CardHeader>
          <CardContent>
            <Button asChild variant="link">
              <Link to="/admin/businesses">{t("businesses.back")}</Link>
            </Button>
          </CardContent>
        </Card>
      );
    }
    return <QueryError error={detail.error} onRetry={() => void detail.refetch()} />;
  }
  const b = detail.data;
  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-4">
      <Link to="/admin/businesses" className="text-sm text-primary hover:underline">
        {t("businesses.back")}
      </Link>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-3xl font-semibold">{b.name}</h1>
        <StatusBadge status={b.status} />
        <div className="flex-1" />
        <Button asChild variant="outline">
          <Link to="/$slug" params={{ slug: b.slug }}>
            <ExternalLink aria-hidden />
            {t("businesses.open_console")}
          </Link>
        </Button>
      </div>
      <EditCard key={`${b.name}|${b.timezone}|${b.default_locale}|${b.country}`} business={b} />
      <PeopleCard business={b} />
      {me.user.platform_role === "superadmin" ? <DangerCard business={b} /> : null}
    </div>
  );
}

function EditCard({ business: b }: { business: AdminTenantDetail }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [name, setName] = useState(b.name);
  const [timezone, setTimezone] = useState(b.timezone);
  const [locale, setLocale] = useState(b.default_locale);
  const [country, setCountry] = useState(b.country);
  const [nameError, setNameError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () =>
      adminUpdateTenant(b.id, { name: name.trim(), timezone, default_locale: locale, country }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin"] }),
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
        <CardTitle>{t("businesses.data")}</CardTitle>
      </CardHeader>
      <CardContent>
        <dl className="mb-4 grid gap-3 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-muted-foreground">{t("tenant_form.slug")}</dt>
            <dd className="font-medium">{b.slug}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("tenant_home.currency")}</dt>
            <dd className="font-medium">
              {b.currency} · {currencyName(b.currency, i18n.language)}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t("tenant_form.country")}</dt>
            <dd className="font-medium">{countryName(b.country, i18n.language)}</dd>
          </div>
        </dl>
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

function PeopleCard({ business: b }: { business: AdminTenantDetail }) {
  const { t } = useTranslation();
  const roles = Object.entries(b.members_by_role);
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("businesses.people")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4 text-sm">
        <div>
          <h3 className="mb-1 font-sans font-medium">{t("businesses.owners")}</h3>
          {b.owners.length ? (
            <ul className="flex flex-col gap-1">
              {b.owners.map((o) => (
                <li key={o.membership_id}>
                  <Link
                    to="/admin/users/$userId"
                    params={{ userId: o.user_id }}
                    className="text-primary hover:underline"
                  >
                    {o.name}
                  </Link>{" "}
                  <span className="text-muted-foreground">
                    {o.email} · {t(`status.${o.status}`)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted-foreground">{t("businesses.no_owners")}</p>
          )}
        </div>
        <div>
          <h3 className="mb-1 font-sans font-medium">{t("businesses.members_by_role")}</h3>
          {roles.length ? (
            <ul className="flex flex-wrap gap-2">
              {roles.map(([role, n]) => (
                <li key={role} className="rounded-sm bg-muted px-2 py-1">
                  {t(`roles.${role}`)}: {n}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted-foreground">{t("businesses.no_members")}</p>
          )}
        </div>
        <div>
          <h3 className="mb-1 font-sans font-medium">{t("businesses.brokers")}</h3>
          {b.brokers.length ? (
            <ul className="flex flex-col gap-1">
              {b.brokers.map((br) => (
                <li key={br.membership_id}>
                  <Link
                    to="/admin/users/$userId"
                    params={{ userId: br.user_id }}
                    className="text-primary hover:underline"
                  >
                    {br.name}
                  </Link>{" "}
                  <span className="text-muted-foreground">{br.email}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted-foreground">{t("businesses.no_brokers")}</p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

function DangerCard({ business: b }: { business: AdminTenantDetail }) {
  const { t } = useTranslation();
  const fmt = useAdminFormat();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [confirmStatus, setConfirmStatus] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [typed, setTyped] = useState("");
  const suspended = b.status === "suspended";
  const status = useMutation({
    mutationFn: () => (suspended ? reactivateTenant(b.id) : suspendTenant(b.id)),
    onSuccess: async () => {
      setConfirmStatus(false);
      await queryClient.invalidateQueries({ queryKey: ["admin"] });
      await queryClient.invalidateQueries({ queryKey: ["me"] });
    },
  });
  const remove = useMutation({
    mutationFn: () => deleteTenant(b.id, typed),
    onSuccess: async () => {
      setConfirmDelete(false);
      await queryClient.invalidateQueries({ queryKey: ["admin"] });
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      await navigate({ to: "/admin/businesses" });
    },
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("businesses.danger")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 sm:flex-row">
        <Button variant="outline" onClick={() => setConfirmStatus(true)}>
          {suspended ? <Play aria-hidden /> : <Pause aria-hidden />}
          {suspended ? t("businesses.reactivate") : t("businesses.suspend")}
        </Button>
        <Button variant="danger" onClick={() => setConfirmDelete(true)}>
          <Trash2 aria-hidden />
          {t("businesses.delete")}
        </Button>
        <p className="text-xs text-muted-foreground sm:self-center">
          {t("businesses.created_at", {
            date: formatDateTimeWithZone(b.created_at, fmt.locale, fmt.timeZone),
          })}
        </p>
      </CardContent>
      <ConfirmDialog
        open={confirmStatus}
        onOpenChange={(v) => {
          setConfirmStatus(v);
          if (!v) status.reset();
        }}
        title={
          suspended
            ? t("businesses.reactivate_title", { name: b.name })
            : t("businesses.suspend_title", { name: b.name })
        }
        description={suspended ? t("businesses.reactivate_description") : t("businesses.suspend_description")}
        confirmLabel={suspended ? t("businesses.reactivate") : t("businesses.suspend")}
        danger={!suspended}
        pending={status.isPending}
        error={status.error}
        onConfirm={() => status.mutate()}
      />
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={(v) => {
          setConfirmDelete(v);
          if (!v) {
            setTyped("");
            remove.reset();
          }
        }}
        title={t("businesses.delete_title", { name: b.name })}
        description={t("businesses.delete_description", { slug: b.slug })}
        confirmLabel={t("businesses.delete")}
        danger
        pending={remove.isPending}
        error={remove.error}
        confirmDisabled={typed.trim().toLowerCase() !== b.slug}
        onConfirm={() => remove.mutate()}
      >
        <Input
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          aria-label={t("businesses.delete_confirm_label", { slug: b.slug })}
          placeholder={b.slug}
          autoCapitalize="none"
          spellCheck={false}
        />
      </ConfirmDialog>
    </Card>
  );
}
