/**
 * Montos sin floats. La API los manda y recibe como string decimal ("25.00", hasta 10 enteros y
 * 2 decimales: MONEY_PATTERN del backend). Acá:
 *
 * - `parseMoney(texto, locale)`: lo que escribió el usuario → "1234.50" (o null si no es válido).
 *   El separador decimal es el del idioma-país ("," en es-AR, "." en es-SV); el de miles se
 *   ignora. En el celular el teclado numérico a veces solo trae el otro símbolo: si aparece una
 *   sola vez y le siguen 1 o 2 dígitos al final, también vale como decimal ("12,5" en es-SV).
 * - `moneyToInput(valor, locale)`: "1234.5" → "1234,50" para editar (sin miles).
 * - `toCents` / `fromCents`: aritmética exacta con BigInt (sumas de packs).
 * - `formatMoney(valor, moneda, locale)`: "1234.50" → "$1,234.50" (Intl recibe el string tal cual).
 */

const MONEY_RE = /^\d{1,10}(\.\d{1,2})?$/;

export function decimalSeparator(locale: string): string {
  try {
    return new Intl.NumberFormat(locale).formatToParts(1.5).find((p) => p.type === "decimal")?.value ?? ".";
  } catch {
    return ".";
  }
}

/**
 * Texto del usuario → decimal canónico con punto ("40.5"), o null si no es válido. Mismas reglas
 * de separadores que `parseMoney`. Sin relleno de decimales.
 */
export function parseDecimal(raw: string, locale: string, maxDecimals = 2, maxInt = 10): string | null {
  const dec = decimalSeparator(locale);
  const other = dec === "," ? "." : ",";
  let s = raw.trim().replace(/[\s\u00a0\u202f'’]/g, "");
  if (!s) return null;
  if (!s.includes(dec)) {
    const parts = s.split(other);
    // "12,5" o "12,50" con el otro símbolo una sola vez y 1-2 dígitos: decimal (teclados de celular).
    if (parts.length === 2 && /^\d{1,2}$/.test(parts[1] ?? "")) s = `${parts[0]}${dec}${parts[1]}`;
  }
  const [intPart = "", decPart, ...extra] = s.split(dec);
  if (extra.length) return null;
  const digits = intPart.split(other).join("");
  if (!/^\d*$/.test(digits) || (decPart !== undefined && !/^\d*$/.test(decPart))) return null;
  if (!digits && !decPart) return null;
  if ((decPart ?? "").length > maxDecimals) return null;
  const int = digits.replace(/^0+(?=\d)/, "") || "0";
  if (int.length > maxInt) return null;
  return decPart ? `${int}.${decPart}` : int;
}

/** Texto del usuario → monto canónico con 2 decimales ("1234.50"), o null si no es válido. */
export function parseMoney(raw: string, locale: string): string | null {
  const v = parseDecimal(raw, locale, 2, 10);
  if (v === null) return null;
  const [int = "0", dec = ""] = v.split(".");
  const value = `${int}.${dec.padEnd(2, "0")}`;
  return MONEY_RE.test(value) ? value : null;
}

/** Decimal canónico ("40.5") → texto para el input con el separador del idioma. */
export function decimalToInput(value: string | null | undefined, locale: string): string {
  if (value === null || value === undefined || value === "") return "";
  return value.replace(".", decimalSeparator(locale));
}

/** Monto canónico → texto para el input, con el separador decimal del idioma y 2 decimales. */
export function moneyToInput(value: string | null | undefined, locale: string): string {
  if (value === null || value === undefined || value === "") return "";
  const [int = "0", dec = ""] = value.split(".");
  return `${int}${decimalSeparator(locale)}${dec.padEnd(2, "0").slice(0, 2)}`;
}

/** "12.50" → 1250n; también negativos ("-10.50" → -1050n, descuentos). */
export function toCents(value: string): bigint {
  const neg = value.startsWith("-");
  const [int = "0", dec = ""] = (neg ? value.slice(1) : value).split(".");
  const cents = BigInt(int || "0") * 100n + BigInt(dec.padEnd(2, "0").slice(0, 2) || "0");
  return neg ? -cents : cents;
}

export function fromCents(cents: bigint): string {
  const neg = cents < 0n;
  const abs = neg ? -cents : cents;
  const int = abs / 100n;
  const dec = (abs % 100n).toString().padStart(2, "0");
  return `${neg ? "-" : ""}${int}.${dec}`;
}

/** Σ precio × cantidad, exacto. */
export function sumLines(lines: { price: string; quantity: number }[]): string {
  return fromCents(lines.reduce((acc, l) => acc + toCents(l.price) * BigInt(l.quantity), 0n));
}

export function formatMoney(value: string, currency: string, locale: string): string {
  try {
    // Intl.NumberFormat acepta el string decimal sin pasarlo a float (precisión exacta).
    return new Intl.NumberFormat(locale, { style: "currency", currency }).format(value as unknown as number);
  } catch {
    return `${value} ${currency}`;
  }
}

/** Símbolo de la moneda en ese locale ("$", "US$", "€"). */
export function currencySymbol(currency: string, locale: string): string {
  try {
    return (
      new Intl.NumberFormat(locale, { style: "currency", currency })
        .formatToParts(0)
        .find((p) => p.type === "currency")?.value ?? currency
    );
  } catch {
    return currency;
  }
}
