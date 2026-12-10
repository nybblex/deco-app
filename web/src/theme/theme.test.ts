import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { applyTheme, contrastRatio, defaultTheme } from "./theme";
import tokens from "./tokens.json";

// Vitest corre desde web/.
const SRC = join(process.cwd(), "src");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? files(p) : [p];
  });
}

describe("theme Rosé", () => {
  it("los pares texto/fondo que usa la UI cumplen AA (4,5:1)", () => {
    for (const [fg, bg] of tokens.contrast) {
      const ratio = contrastRatio(
        tokens.colors[fg as keyof typeof tokens.colors],
        tokens.colors[bg as keyof typeof tokens.colors],
      );
      expect(ratio, `${fg} sobre ${bg}: ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("index.css solo mapea a variables de tokens que existen", () => {
    const css = readFileSync(join(SRC, "index.css"), "utf8");
    const used = [...css.matchAll(/var\(--deco-color-([a-z-]+)\)/g)].map((m) => m[1]);
    expect(used.length).toBeGreaterThan(10);
    for (const name of used) expect(Object.keys(tokens.colors)).toContain(name);
    for (const name of Object.keys(tokens.colors))
      expect(used, `${name} sin mapear en index.css`).toContain(name);
  });

  it("applyTheme vuelca los tokens a variables CSS", () => {
    const el = document.createElement("div");
    applyTheme(defaultTheme, el);
    expect(el.style.getPropertyValue("--deco-color-primary")).toBe(tokens.colors.primary);
    expect(el.style.getPropertyValue("--deco-font-serif")).toContain("Fraunces");
    expect(el.dataset.theme).toBe("rose");
  });

  it("ningún componente escribe colores: todo sale de los tokens", () => {
    const palette =
      /\b(?:bg|text|border|ring|fill|stroke|from|to|via|outline|decoration|shadow)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|black|white)(?:-\d{2,3})?\b/;
    const literal = /#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|\boklch\(/;
    const offenders = files(SRC)
      .filter(
        (f) =>
          /\.(tsx?|css)$/.test(f) &&
          !f.includes(`${join("src", "theme")}`) &&
          !f.endsWith(".test.ts") &&
          !f.endsWith(".test.tsx"),
      )
      .filter((f) => {
        const text = readFileSync(f, "utf8");
        return palette.test(text) || literal.test(text);
      });
    expect(offenders).toEqual([]);
  });
});
