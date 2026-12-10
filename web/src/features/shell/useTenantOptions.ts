import { useQuery } from "@tanstack/react-query";
import { useDeferredValue } from "react";

import { adminTenantsQuery, isPlatformRole } from "@/api/queries";
import { useMe } from "@/features/session/useMe";

interface Option {
  slug: string;
  name: string;
}

/** Negocios para elegir: roles de plataforma buscan en /api/admin/tenants?q=; el resto, los de /me. */
export function useTenantOptions(query: string): {
  options: Option[];
  loading: boolean;
  serverSide: boolean;
} {
  const me = useMe();
  const platform = isPlatformRole(me);
  const q = useDeferredValue(query.trim());
  const admin = useQuery({ ...adminTenantsQuery(q), enabled: platform });
  if (platform) {
    return { options: admin.data?.items ?? [], loading: admin.isPending, serverSide: true };
  }
  const needle = q.toLowerCase();
  const options = me.tenants.filter(
    (t) => !needle || t.name.toLowerCase().includes(needle) || t.slug.includes(needle),
  );
  return { options, loading: false, serverSide: false };
}
