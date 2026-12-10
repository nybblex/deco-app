/**
 * Theme como tokens: tokens.json → variables CSS en :root (--deco-color-*, --deco-font-*,
 * --deco-radius). Tailwind las lee desde src/index.css (@theme inline), así que ningún
 * componente escribe colores: cambiar de theme (a futuro, por tenant) es aplicar otro JSON.
 */
import rose from "./tokens.json";

export interface ThemeTokens {
  name: string;
  colors: Record<string, string>;
  fonts: Record<string, string>;
  radius: string;
}

export const defaultTheme: ThemeTokens = rose;

export function themeCssVars(theme: ThemeTokens): Record<string, string> {
  const vars: Record<string, string> = { "--deco-radius": theme.radius };
  for (const [k, v] of Object.entries(theme.colors)) vars[`--deco-color-${k}`] = v;
  for (const [k, v] of Object.entries(theme.fonts)) vars[`--deco-font-${k}`] = v;
  return vars;
}

export function applyTheme(theme: ThemeTokens = defaultTheme, root: HTMLElement = document.documentElement) {
  for (const [k, v] of Object.entries(themeCssVars(theme))) root.style.setProperty(k, v);
  root.dataset.theme = theme.name;
}

/** Contraste WCAG 2.x entre dos colores hex (#rrggbb). */
export function contrastRatio(a: string, b: string): number {
  const channel = (hex: string, i: number) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const lum = (hex: string) => 0.2126 * channel(hex, 1) + 0.7152 * channel(hex, 3) + 0.0722 * channel(hex, 5);
  const [la, lb] = [lum(a), lum(b)];
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}
