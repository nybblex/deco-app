import en from "./en.json";
import es from "./es.json";

const placeholders = (s: string) => [...s.matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]).sort();

describe("catálogos de la console", () => {
  it("es y en tienen exactamente las mismas claves", () => {
    expect(Object.keys(en).sort()).toEqual(Object.keys(es).sort());
  });

  it("cada texto tiene los mismos parámetros en los dos idiomas", () => {
    for (const [key, value] of Object.entries(es)) {
      expect(placeholders(en[key as keyof typeof en]), key).toEqual(placeholders(value));
    }
  });

  it("las claves tienen namespace y ningún texto está vacío", () => {
    for (const [key, value] of [...Object.entries(es), ...Object.entries(en)]) {
      expect(key).toMatch(/^[a-z_]+\.[a-z_.]+$/);
      expect(value.trim(), key).not.toBe("");
    }
  });
});
