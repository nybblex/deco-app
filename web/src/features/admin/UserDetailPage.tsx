import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { KeyRound } from "lucide-react";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import type { AdminUserDetail } from "@/api/client";
import {
  adminUserQuery,
  createResetLink,
  setBrokerTenants,
  setPlatformRole,
  setUserStatus,
} from "@/api/queries";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { OneTimeLinkDialog, type OneTimeLink } from "@/components/OneTimeLinkDialog";
import { ListSkeleton, QueryError } from "@/components/QueryState";
import { TenantMultiSelect, type PickedTenant } from "@/components/TenantMultiSelect";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useAdminFormat } from "@/features/session/useFormat";
import { useMe } from "@/features/session/useMe";
import { formatDateTimeWithZone } from "@/lib/format";

import { StatusBadge } from "./StatusBadge";

/** Admin › Usuarios › ficha: datos, accesos y acciones según permisos (el backend valida igual). */
export function UserDetailPage() {
  const { t } = useTranslation();
  const { userId } = useParams({ from: "/app/admin/users/$userId" });
  const detail = useQuery(adminUserQuery(userId));
  const me = useMe();
  const fmt = useAdminFormat();
  const [link, setLink] = useState<OneTimeLink | null>(null);

  if (detail.isPending) return <ListSkeleton rows={4} />;
  if (detail.isError) return <QueryError error={detail.error} onRetry={() => void detail.refetch()} />;
  const { user, memberships } = detail.data;
  const self = user.id === me.user.id;
  const superadmin = me.user.platform_role === "superadmin";
  // Mismas reglas que el backend: nunca sobre uno mismo; sobre usuarios de plataforma, solo superadmin.
  const canAct = !self && (superadmin || !user.platform_role);
  const isBroker = !user.platform_role && memberships.some((m) => m.role === "broker");

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-4">
      <Link to="/admin/users" className="text-sm text-primary hover:underline">
        {t("users.back")}
      </Link>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-3xl font-semibold">{user.name}</h1>
        <StatusBadge status={user.status} />
        {user.platform_role ? <Badge variant="accent">{t(`roles.${user.platform_role}`)}</Badge> : null}
      </div>
      <Card>
        <CardHeader>
          <CardTitle>{t("users.data")}</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-3 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-muted-foreground">{t("team.email")}</dt>
              <dd className="font-medium break-all">{user.email}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">{t("users.language")}</dt>
              <dd className="font-medium">{t(`lang.${user.locale}`, { defaultValue: user.locale })}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">{t("users.password")}</dt>
              <dd className="font-medium">
                {user.has_password ? t("users.has_password") : t("users.no_password")}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">{t("users.last_login")}</dt>
              <dd className="font-medium">
                {user.last_login_at
                  ? formatDateTimeWithZone(user.last_login_at, fmt.locale, fmt.timeZone)
                  : t("users.never")}
              </dd>
            </div>
          </dl>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{t("users.access")}</CardTitle>
        </CardHeader>
        <CardContent>
          {user.platform_role ? (
            <p className="mb-3 text-sm text-muted-foreground">{t("users.platform_access")}</p>
          ) : null}
          {memberships.length ? (
            <ul className="flex flex-col gap-2 text-sm">
              {memberships.map((m) => (
                <li key={m.membership_id} className="flex flex-wrap items-center gap-2">
                  <Link
                    to="/admin/businesses/$tenantId"
                    params={{ tenantId: m.tenant_id }}
                    className="font-medium text-primary hover:underline"
                  >
                    {m.name}
                  </Link>
                  <Badge>{t(`roles.${m.role}`)}</Badge>
                  {m.status !== "active" ? <StatusBadge status={m.status} /> : null}
                  {m.tenant_status !== "active" ? <StatusBadge status={m.tenant_status} /> : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">{t("users.no_access")}</p>
          )}
        </CardContent>
      </Card>
      {isBroker ? <PortfolioCard detail={detail.data} /> : null}
      {canAct ? <ActionsCard detail={detail.data} onLink={setLink} /> : null}
      {superadmin && !self ? <PlatformRoleCard detail={detail.data} /> : null}
      <OneTimeLinkDialog
        value={link}
        onClose={() => setLink(null)}
        formatExpiry={(iso) => formatDateTimeWithZone(iso, fmt.locale, fmt.timeZone)}
      />
    </div>
  );
}

function PortfolioCard({ detail }: { detail: AdminUserDetail }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const initial: PickedTenant[] = detail.memberships
    .filter((m) => m.role === "broker" && m.status === "active")
    .map((m) => ({ id: m.tenant_id, slug: m.slug, name: m.name }));
  const [value, setValue] = useState(initial);
  const mutation = useMutation({
    mutationFn: () =>
      setBrokerTenants(
        detail.user.id,
        value.map((v) => v.id),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin"] }),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("users.portfolio")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <TenantMultiSelect label={t("users.portfolio_label")} value={value} onChange={setValue} />
        {mutation.isSuccess ? <Alert variant="success">{t("users.portfolio_saved")}</Alert> : null}
        <ErrorMessage error={mutation.error} />
        <Button onClick={() => mutation.mutate()} disabled={mutation.isPending} className="self-start">
          {t("common.save")}
        </Button>
      </CardContent>
    </Card>
  );
}

function ActionsCard({ detail, onLink }: { detail: AdminUserDetail; onLink: (link: OneTimeLink) => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const user = detail.user;
  const [confirm, setConfirm] = useState(false);
  const disable = user.status === "active";
  const reset = useMutation({
    mutationFn: () => createResetLink(user.id),
    onSuccess: (data) =>
      onLink({ kind: "reset", link: data.link, expiresAt: data.expires_at, recipient: user.email }),
  });
  const status = useMutation({
    mutationFn: () => setUserStatus(user.id, disable ? "disabled" : "active"),
    onSuccess: async () => {
      setConfirm(false);
      await queryClient.invalidateQueries({ queryKey: ["admin"] });
    },
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("users.actions")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-col gap-2 sm:flex-row">
          <Button variant="outline" onClick={() => reset.mutate()} disabled={reset.isPending || !disable}>
            <KeyRound aria-hidden />
            {t("users.reset_link")}
          </Button>
          <Button variant={disable ? "danger" : "outline"} onClick={() => setConfirm(true)}>
            {disable ? t("users.disable") : t("users.enable")}
          </Button>
        </div>
        <ErrorMessage error={reset.error} />
      </CardContent>
      <ConfirmDialog
        open={confirm}
        onOpenChange={(v) => {
          setConfirm(v);
          if (!v) status.reset();
        }}
        title={
          disable
            ? t("users.disable_title", { name: user.name })
            : t("users.enable_title", { name: user.name })
        }
        description={disable ? t("users.disable_description") : t("users.enable_description")}
        confirmLabel={disable ? t("users.disable") : t("users.enable")}
        danger={disable}
        pending={status.isPending}
        error={status.error}
        onConfirm={() => status.mutate()}
      />
    </Card>
  );
}

function PlatformRoleCard({ detail }: { detail: AdminUserDetail }) {
  const { t } = useTranslation();
  const id = useId();
  const queryClient = useQueryClient();
  const [role, setRole] = useState(detail.user.platform_role ?? "");
  const mutation = useMutation({
    mutationFn: () => setPlatformRole(detail.user.id, role || null),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin"] }),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("users.platform_role")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={id}>{t("users.platform_role")}</Label>
          <Select id={id} value={role} onChange={(e) => setRole(e.target.value)} className="sm:w-64">
            <option value="">{t("users.no_platform_role")}</option>
            <option value="admin">{t("roles.admin")}</option>
            <option value="superadmin">{t("roles.superadmin")}</option>
          </Select>
        </div>
        {mutation.isSuccess ? <Alert variant="success">{t("users.role_saved")}</Alert> : null}
        <ErrorMessage error={mutation.error} />
        <Button
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending || role === (detail.user.platform_role ?? "")}
          className="self-start"
        >
          {t("common.save")}
        </Button>
      </CardContent>
    </Card>
  );
}
