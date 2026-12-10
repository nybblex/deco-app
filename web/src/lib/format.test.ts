import { currencyName, formatCurrency, formatDateTime, formatTime } from "./format";

describe("formatos con Intl", () => {
  const instant = new Date("2026-12-10T18:30:00Z");

  it("hora en la zona del negocio", () => {
    // El Salvador es UTC-6 todo el año.
    expect(formatTime(instant, "en", "America/El_Salvador")).toBe("12:30 PM");
    expect(formatTime(instant, "es", "America/El_Salvador")).toMatch(/^12:30/);
  });

  it("fecha según el idioma", () => {
    expect(formatDateTime(instant, "en", "UTC", { dateStyle: "long" })).toBe("December 10, 2026");
    expect(formatDateTime(instant, "es", "UTC", { dateStyle: "long" })).toBe("10 de diciembre de 2026");
  });

  it("moneda y su nombre según el idioma", () => {
    expect(formatCurrency(1234.5, "USD", "en")).toBe("$1,234.50");
    expect(formatCurrency(1234.5, "USD", "es")).toMatch(/1\.?234,50/);
    expect(currencyName("USD", "es")).toBe("dólar estadounidense");
    expect(currencyName("USD", "en")).toBe("US Dollar");
  });
});
