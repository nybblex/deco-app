import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { platformAuditQuery } from "@/api/queries";
import { AuditList } from "@/components/AuditList";
import { Pagination } from "@/components/Pagination";
import { EmptyState, ListSkeleton, QueryError } from "@/components/QueryState";
import { useAdminFormat } from "@/features/session/useFormat";

const PAGE = 25;

/** Admin › Auditoría (solo superadmin): auditoría de plataforma. */
export function AuditPage() {
  const { t } = useTranslation();
  const fmt = useAdminFormat();
  const [offset, setOffset] = useState(0);
  const audit = useQuery(platformAuditQuery({ limit: PAGE, offset }));
  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-4">
      <h1 className="text-3xl font-semibold">{t("admin.audit")}</h1>
      {audit.isPending ? (
        <ListSkeleton />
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
    </div>
  );
}
