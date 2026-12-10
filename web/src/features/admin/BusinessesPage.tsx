import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { Plus } from "lucide-react";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { adminTenantListQuery } from "@/api/queries";
import { OneTimeLinkDialog, type OneTimeLink } from "@/components/OneTimeLinkDialog";
import { Pagination } from "@/components/Pagination";
import { RelativeTime } from "@/components/RelativeTime";
import { EmptyState, ListSkeleton, QueryError } from "@/components/QueryState";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useAdminFormat } from "@/features/session/useFormat";
import { formatDate, formatDateTimeWithZone, formatNumber } from "@/lib/format";
import { useDebounced } from "@/lib/useDebounced";

import { NewBusinessDialog } from "./NewBusinessDialog";
import { StatusBadge } from "./StatusBadge";

const PAGE = 25;

/** Admin › Negocios: búsqueda, filtro por estado y paginado. Tabla en escritorio, tarjetas en celular. */
export function BusinessesPage() {
  const { t } = useTranslation();
  const fmt = useAdminFormat();
  const navigate = useNavigate();
  const statusId = useId();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [newOpen, setNewOpen] = useState(false);
  const [link, setLink] = useState<{ value: OneTimeLink; tenantId: string } | null>(null);
  const query = useDebounced(q);
  const list = useQuery(adminTenantListQuery({ q: query, status, limit: PAGE, offset }));

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-semibold">{t("admin.businesses")}</h1>
        <Button onClick={() => setNewOpen(true)}>
          <Plus aria-hidden />
          {t("businesses.new")}
        </Button>
      </div>
      <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
        <Input
          type="search"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setOffset(0);
          }}
          placeholder={t("businesses.search")}
          aria-label={t("businesses.search")}
        />
        <div>
          <Label htmlFor={statusId} className="sr-only">
            {t("businesses.status_filter")}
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
            <option value="suspended">{t("status.suspended")}</option>
          </Select>
        </div>
      </div>

      {list.isPending ? (
        <ListSkeleton />
      ) : list.isError ? (
        <QueryError error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.items.length === 0 ? (
        <EmptyState>{q || status ? t("businesses.no_results") : t("businesses.empty")}</EmptyState>
      ) : (
        <>
          <table className="hidden w-full border-separate border-spacing-0 text-sm md:table">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th className="border-b border-border p-2 font-medium">{t("businesses.col_name")}</th>
                <th className="border-b border-border p-2 font-medium">{t("businesses.col_status")}</th>
                <th className="border-b border-border p-2 text-right font-medium">
                  {t("businesses.col_members")}
                </th>
                <th className="border-b border-border p-2 font-medium">{t("businesses.col_activity")}</th>
                <th className="border-b border-border p-2 font-medium">{t("businesses.col_created")}</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((b) => (
                <tr
                  key={b.id}
                  className="cursor-pointer hover:bg-muted"
                  onClick={() =>
                    void navigate({ to: "/admin/businesses/$tenantId", params: { tenantId: b.id } })
                  }
                >
                  <td className="border-b border-border p-2">
                    <Link
                      to="/admin/businesses/$tenantId"
                      params={{ tenantId: b.id }}
                      className="font-medium hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {b.name}
                    </Link>
                    <div className="text-muted-foreground">{b.slug}</div>
                  </td>
                  <td className="border-b border-border p-2">
                    <StatusBadge status={b.status} />
                  </td>
                  <td className="border-b border-border p-2 text-right tabular-nums">
                    {formatNumber(b.active_members, fmt.locale)}
                  </td>
                  <td className="border-b border-border p-2">
                    {b.last_activity_at ? <RelativeTime value={b.last_activity_at} fmt={fmt} /> : "—"}
                  </td>
                  <td className="border-b border-border p-2">
                    <time
                      dateTime={b.created_at}
                      title={formatDateTimeWithZone(b.created_at, fmt.locale, fmt.timeZone)}
                    >
                      {formatDate(b.created_at, fmt.locale, fmt.timeZone)}
                    </time>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="flex flex-col gap-2 md:hidden">
            {list.data.items.map((b) => (
              <li key={b.id}>
                <Link
                  to="/admin/businesses/$tenantId"
                  params={{ tenantId: b.id }}
                  className="flex flex-col gap-1 rounded-lg border border-border bg-surface p-3 hover:bg-muted"
                >
                  <span className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium">{b.name}</span>
                    <StatusBadge status={b.status} />
                  </span>
                  <span className="text-sm text-muted-foreground">{b.slug}</span>
                  <span className="text-sm text-muted-foreground">
                    {t("businesses.members_count", { count: b.active_members })}
                    {b.last_activity_at ? (
                      <>
                        {" · "}
                        <RelativeTime value={b.last_activity_at} fmt={fmt} />
                      </>
                    ) : null}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          <Pagination total={list.data.total} limit={PAGE} offset={offset} onOffset={setOffset} />
        </>
      )}

      <NewBusinessDialog
        open={newOpen}
        onOpenChange={setNewOpen}
        onCreated={(value, tenantId) => setLink({ value, tenantId })}
      />
      <OneTimeLinkDialog
        value={link?.value ?? null}
        onClose={() => {
          const id = link?.tenantId;
          setLink(null);
          if (id) void navigate({ to: "/admin/businesses/$tenantId", params: { tenantId: id } });
        }}
        formatExpiry={(iso) => formatDateTimeWithZone(iso, fmt.locale, fmt.timeZone)}
      />
    </div>
  );
}
