import { useQuery } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { tenantQuery } from "@/api/queries";
import { useTenantFormat } from "@/features/session/useFormat";
import { countryName } from "@/lib/countries";
import { canManage, canSell } from "@/lib/permissions";

import { zoneDiffers } from "./time";

/**
 * Lo que usan las pantallas de reservas: negocio, zona horaria, formato y permisos.
 * Todas las fechas se muestran y se cargan en la zona del negocio (`tz`), no en la del navegador.
 */
export function useBookings() {
  const { i18n } = useTranslation();
  const { slug } = useParams({ strict: false }) as { slug: string };
  const tenant = useQuery(tenantQuery(slug));
  const fmt = useTenantFormat(tenant.data);
  const tz = tenant.data?.timezone ?? fmt.timeZone;
  return {
    slug,
    tenant: tenant.data,
    tz,
    locale: fmt.locale,
    currency: tenant.data?.currency ?? "USD",
    /** Cotizar, confirmar, pagos y clientes (seller para arriba). Logistics solo lee. */
    canSell: canSell(tenant.data?.role),
    /** Sobreventa, cancelar una confirmada, borrar pagos, configuración. */
    canManage: canManage(tenant.data?.role),
    /** El navegador está en otra hora que el negocio: mostrar "Horario de El Salvador". */
    otherZone: tenant.data ? zoneDiffers(tz) : false,
    place: tenant.data ? countryName(tenant.data.country, i18n.language) : "",
  };
}
