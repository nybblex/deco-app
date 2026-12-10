/**
 * Fechas, números y moneda con Intl. Nada de formateo a mano en los componentes.
 *
 * Locale de formato:
 * - Dentro de un negocio: `{idioma del usuario}-{país del negocio}` (es-SV, en-SV), y la zona
 *   horaria del negocio. Con es-SV y USD, 1234.5 → "$1,234.50" (CLDR; verificado en un test).
 * - Fuera de un negocio (admin): el idioma del usuario y la zona del navegador.
 */
export function formatLocale(language: string, country?: string | null): string {
  const lang = language.split("-")[0] ?? language;
  if (!country) return lang;
  try {
    return new Intl.Locale(lang, { region: country.toUpperCase() }).toString();
  } catch {
    return lang;
  }
}

export function formatDateTime(
  value: Date | string,
  locale: string,
  timeZone?: string,
  options: Intl.DateTimeFormatOptions = { dateStyle: "medium", timeStyle: "short" },
): string {
  const date = typeof value === "string" ? new Date(value) : value;
  return new Intl.DateTimeFormat(locale, { ...options, timeZone }).format(date);
}

export function formatDate(value: Date | string, locale: string, timeZone?: string): string {
  return formatDateTime(value, locale, timeZone, { dateStyle: "medium" });
}

export function formatTime(value: Date, locale: string, timeZone?: string): string {
  return formatDateTime(value, locale, timeZone, { timeStyle: "short" });
}

/** Fecha y hora con el nombre corto de la zona (para cuando puede confundir: "GMT-6"). */
export function formatDateTimeWithZone(value: Date | string, locale: string, timeZone?: string): string {
  // dateStyle/timeStyle no se combinan con timeZoneName: campos explícitos.
  return formatDateTime(value, locale, timeZone, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 365 * 24 * 3600],
  ["month", 30 * 24 * 3600],
  ["week", 7 * 24 * 3600],
  ["day", 24 * 3600],
  ["hour", 3600],
  ["minute", 60],
];

/** "hace 3 días", "in 2 hours"… */
export function formatRelative(value: Date | string, locale: string, now: Date = new Date()): string {
  const date = typeof value === "string" ? new Date(value) : value;
  const seconds = Math.round((date.getTime() - now.getTime()) / 1000);
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return rtf.format(Math.round(seconds / size), unit);
  }
  return rtf.format(0, "minute");
}

export function formatNumber(value: number, locale: string, options?: Intl.NumberFormatOptions): string {
  return new Intl.NumberFormat(locale, options).format(value);
}

export function formatCurrency(value: number, currency: string, locale: string): string {
  return new Intl.NumberFormat(locale, { style: "currency", currency }).format(value);
}

/** Nombre de la moneda en el idioma del usuario ("dólar estadounidense", "US Dollar"). */
export function currencyName(currency: string, locale: string): string {
  try {
    return new Intl.DisplayNames(locale, { type: "currency" }).of(currency) ?? currency;
  } catch {
    return currency;
  }
}
