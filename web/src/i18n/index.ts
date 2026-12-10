/**
 * i18n de la console: react-i18next con catálogos planos en src/locales/{es,en}.json (claves con
 * namespace: "login.title"). Idioma: el del usuario (`/me`) si hay sesión; si no, el del
 * navegador (es/en); default es.
 */
import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import en from "@/locales/en.json";
import es from "@/locales/es.json";

export const SUPPORTED_LOCALES = ["es", "en"] as const;
export type Locale = (typeof SUPPORTED_LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "es";

export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (SUPPORTED_LOCALES as readonly string[]).includes(value);
}

/** Primer idioma soportado de las preferencias del navegador (es-SV → es), o es. */
export function browserLocale(
  languages: readonly string[] = navigator.languages ?? [navigator.language],
): Locale {
  for (const lang of languages) {
    const base = lang?.toLowerCase().split("-")[0];
    if (isLocale(base)) return base;
  }
  return DEFAULT_LOCALE;
}

export function setLocale(locale: string) {
  const next = isLocale(locale) ? locale : DEFAULT_LOCALE;
  if (i18n.language !== next) void i18n.changeLanguage(next);
  document.documentElement.lang = next;
}

export function initI18n(locale: Locale = browserLocale()) {
  if (!i18n.isInitialized) {
    void i18n.use(initReactI18next).init({
      resources: { es: { translation: es }, en: { translation: en } },
      lng: locale,
      fallbackLng: DEFAULT_LOCALE,
      // Claves planas con puntos ("login.title"): sin separadores de anidado.
      keySeparator: false,
      nsSeparator: false,
      interpolation: { escapeValue: false },
      returnNull: false,
    });
  }
  document.documentElement.lang = locale;
  return i18n;
}

export default i18n;
