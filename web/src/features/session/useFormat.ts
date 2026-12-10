import { useTranslation } from "react-i18next";

import { formatLocale } from "@/lib/format";
import { browserTimezone } from "@/lib/timezones";

export interface FormatContext {
  /** Locale de Intl: es-SV dentro de un negocio; el idioma del usuario fuera. */
  locale: string;
  timeZone: string;
  /** true fuera de un negocio: conviene mostrar la zona cuando puede confundir. */
  showZone: boolean;
}

/** Dentro de un negocio: idioma del usuario + país del negocio, y la zona del negocio. */
export function useTenantFormat(tenant?: { country: string; timezone: string } | null): FormatContext {
  const { i18n } = useTranslation();
  return {
    locale: formatLocale(i18n.language, tenant?.country),
    timeZone: tenant?.timezone ?? browserTimezone(),
    showZone: false,
  };
}

/** Admin (fuera de un negocio): idioma del usuario y zona del navegador. */
export function useAdminFormat(): FormatContext {
  const { i18n } = useTranslation();
  return { locale: formatLocale(i18n.language), timeZone: browserTimezone(), showZone: true };
}
