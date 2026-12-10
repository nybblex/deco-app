import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ShieldPlus, UserPlus } from "lucide-react";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { adminUserListQuery } from "@/api/queries";
import { OneTimeLinkDialog, type OneTimeLink } from "@/components/OneTimeLinkDialog";
import { Pagination } from "@/components/Pagination";
import { EmptyState, ListSkeleton, QueryError } from "@/components/QueryState";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useAdminFormat } from "@/features/session/useFormat";
import { useMe } from "@/features/session/useMe";
import { formatDateTimeWithZone } from "@/lib/format";
import { useDebounced } from "@/lib/useDebounced";

import { NewBrokerDialog } from "./NewBrokerDialog";
import { NewPlatformUserDialog } from "./NewPlatformUserDialog";
import { StatusBadge } from "./StatusBadge";

const PAGE = 25;

/** Admin › Usuarios: búsqueda, filtros (rol de plataforma, estado) y paginado. */
export function UsersPage() {
  const { t } = useTranslation();
  const me = useMe();
  const fmt = useAdminFormat();
  const navigate = useNavigate();
  const roleId = useId();
  const statusId = useId();
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [brokerOpen, setBrokerOpen] = useState(false);
  const [platformOpen, setPlatformOpen] = useState(false);
  const [link, setLink] = useState<{ value: OneTimeLink; userId: string } | null>(null);
  const query = useDebounced(q);
  const list = useQuery(adminUserListQuery({ q: query, platform_role: role, status, limit: PAGE, offset }));
  const superadmin = me.user.platform_role === "superadmin";
  const onCreated = (value: OneTimeLink | null, userId: string) =>
    value ? setLink({ value, userId }) : void navigate({ to: "/admin/users/$userId", params: { userId } });

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-semibold">{t("admin.users")}</h1>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setBrokerOpen(true)}>
            <UserPlus aria-hidden />
            {t("users.new_broker")}
          </Button>
          {superadmin ? (
            <Button variant="outline" onClick={() => setPlatformOpen(true)}>
              <ShieldPlus aria-hidden />
              {t("users.new_platform_user")}
            </Button>
          ) : null}
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-[1fr_11rem_11rem]">
        <Input
          type="search"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setOffset(0);
          }}
          placeholder={t("users.search")}
          aria-label={t("users.search")}
        />
        <div>
          <Label htmlFor={roleId} className="sr-only">
            {t("users.role_filter")}
          </Label>
          <Select
            id={roleId}
            value={role}
            onChange={(e) => {
              setRole(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">{t("users.all_roles")}</option>
            <option value="none">{t("users.no_platform_role")}</option>
            <option value="admin">{t("roles.admin")}</option>
            <option value="superadmin">{t("roles.superadmin")}</option>
          </Select>
        </div>
        <div>
          <Label htmlFor={statusId} className="sr-only">
            {t("users.status_filter")}
          </Label>
          <Select
            id={statusId}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">{t("businesses.all_statuses")}</option>
            <option value="active">{t("status.active")}</option>
            <option value="disabled">{t("status.disabled")}</option>
          </Select>
        </div>
      </div>

      {list.isPending ? (
        <ListSkeleton />
      ) : list.isError ? (
        <QueryError error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.items.length === 0 ? (
        <EmptyState>{t("users.no_results")}</EmptyState>
      ) : (
        <>
          <table className="hidden w-full border-separate border-spacing-0 text-sm md:table">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th className="border-b border-border p-2 font-medium">{t("users.col_name")}</th>
                <th className="border-b border-border p-2 font-medium">{t("users.col_email")}</th>
                <th className="border-b border-border p-2 font-medium">{t("users.col_platform_role")}</th>
                <th className="border-b border-border p-2 text-right font-medium">
                  {t("users.col_businesses")}
                </th>
                <th className="border-b border-border p-2 font-medium">{t("users.col_status")}</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((u) => (
                <tr
                  key={u.id}
                  className="cursor-pointer hover:bg-muted"
                  onClick={() => void navigate({ to: "/admin/users/$userId", params: { userId: u.id } })}
                >
                  <td className="border-b border-border p-2">
                    <Link
                      to="/admin/users/$userId"
                      params={{ userId: u.id }}
                      className="font-medium hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {u.name}
                    </Link>
                  </td>
                  <td className="border-b border-border p-2 break-all">{u.email}</td>
                  <td className="border-b border-border p-2">
                    {u.platform_role ? <Badge variant="accent">{t(`roles.${u.platform_role}`)}</Badge> : "—"}
                  </td>
                  <td className="border-b border-border p-2 text-right tabular-nums">{u.access.tenants}</td>
                  <td className="border-b border-border p-2">
                    <StatusBadge status={u.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="flex flex-col gap-2 md:hidden">
            {list.data.items.map((u) => (
              <li key={u.id}>
                <Link
                  to="/admin/users/$userId"
                  params={{ userId: u.id }}
                  className="flex flex-col gap-1 rounded-lg border border-border bg-surface p-3 hover:bg-muted"
                >
                  <span className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium">{u.name}</span>
                    <StatusBadge status={u.status} />
                  </span>
                  <span className="truncate text-sm text-muted-foreground">{u.email}</span>
                  <span className="flex items-center gap-2 text-sm text-muted-foreground">
                    {u.platform_role ? <Badge variant="accent">{t(`roles.${u.platform_role}`)}</Badge> : null}
                    {t("users.businesses_count", { count: u.access.tenants })}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          <Pagination total={list.data.total} limit={PAGE} offset={offset} onOffset={setOffset} />
        </>
      )}

      <NewBrokerDialog open={brokerOpen} onOpenChange={setBrokerOpen} onCreated={onCreated} />
      {superadmin ? (
        <NewPlatformUserDialog open={platformOpen} onOpenChange={setPlatformOpen} onCreated={onCreated} />
      ) : null}
      <OneTimeLinkDialog
        value={link?.value ?? null}
        onClose={() => {
          const id = link?.userId;
          setLink(null);
          if (id) void navigate({ to: "/admin/users/$userId", params: { userId: id } });
        }}
        formatExpiry={(iso) => formatDateTimeWithZone(iso, fmt.locale, fmt.timeZone)}
      />
    </div>
  );
}
