/**
 * Fechas, números y moneda con Intl, en el idioma del usuario y, cuando corresponde, la zona
 * horaria del negocio activo. Nada de formateo a mano en los componentes.
 */
export function formatDateTime(
  value: Date | string,
  locale: string,
  timeZone?: string,
  options: Intl.DateTimeFormatOptions = { dateStyle: "medium", timeStyle: "short" },
): string {
  const date = typeof value === "string" ? new Date(value) : value;
  return new Intl.DateTimeFormat(locale, { ...options, timeZone }).format(date);
}

export function formatTime(value: Date, locale: string, timeZone?: string): string {
  return formatDateTime(value, locale, timeZone, { timeStyle: "short" });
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
