/** Zonas horarias IANA del navegador (Intl). El backend valida contra zoneinfo. */
export const DEFAULT_TIMEZONE = "America/El_Salvador";

export function timezoneOptions(current?: string): string[] {
  let zones: string[];
  try {
    zones = Intl.supportedValuesOf("timeZone");
  } catch {
    zones = [DEFAULT_TIMEZONE, "UTC"];
  }
  const all = new Set([...zones, "UTC", DEFAULT_TIMEZONE, ...(current ? [current] : [])]);
  return [...all].sort();
}

export function browserTimezone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}
