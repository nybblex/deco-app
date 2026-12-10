import { formatMoney, fromCents, moneyToInput, parseDecimal, parseMoney, sumLines, toCents } from "./money";

describe("input de dinero (sin floats)", () => {
  it("punto decimal en es-SV y en; coma en es-AR", () => {
    expect(parseMoney("1234.5", "es-SV")).toBe("1234.50");
    expect(parseMoney("1,234.56", "en")).toBe("1234.56");
    expect(parseMoney("1.234,56", "es-AR")).toBe("1234.56");
    expect(parseMoney("12,5", "es-AR")).toBe("12.50");
  });

  it("el otro símbolo con 1 o 2 decimales al final vale como decimal (teclado del celular)", () => {
    expect(parseMoney("12,5", "es-SV")).toBe("12.50");
    expect(parseMoney("12,50", "es-SV")).toBe("12.50");
    // tres dígitos: es separador de miles
    expect(parseMoney("1,234", "es-SV")).toBe("1234.00");
  });

  it("2 decimales como máximo y nada que no sea un monto", () => {
    expect(parseMoney("1.005", "es-SV")).toBeNull();
    expect(parseMoney("abc", "es-SV")).toBeNull();
    expect(parseMoney("-5", "es-SV")).toBeNull();
    expect(parseMoney("1.2.3", "es-SV")).toBeNull();
    expect(parseMoney("", "es-SV")).toBeNull();
    expect(parseMoney("12345678901", "es-SV")).toBeNull(); // más de 10 enteros
    expect(parseMoney("007", "es-SV")).toBe("7.00");
    expect(parseMoney(".5", "es-SV")).toBe("0.50");
  });

  it("sin pasar por float: 0.1 + 0.2 da 0.30 exacto", () => {
    expect(
      sumLines([
        { price: "0.10", quantity: 1 },
        { price: "0.20", quantity: 1 },
      ]),
    ).toBe("0.30");
    expect(sumLines([{ price: "19.99", quantity: 3 }])).toBe("59.97");
    expect(toCents("9999999999.99")).toBe(999999999999n);
    expect(fromCents(toCents("85.00") - toCents("105.00"))).toBe("-20.00");
  });

  it("para editar: separador del idioma y 2 decimales", () => {
    expect(moneyToInput("1234.5", "es-AR")).toBe("1234,50");
    expect(moneyToInput("1234.50", "es-SV")).toBe("1234.50");
    expect(moneyToInput(null, "es-SV")).toBe("");
  });

  it("formato con la moneda, desde el string", () => {
    expect(formatMoney("1234.50", "USD", "en")).toBe("$1,234.50");
    expect(formatMoney("9007199254740993.10", "USD", "en")).toBe("$9,007,199,254,740,993.10");
  });

  it("medidas: con la cantidad de decimales de cada campo", () => {
    expect(parseDecimal("40,5", "es-AR", 1)).toBe("40.5");
    expect(parseDecimal("40.55", "es-SV", 1)).toBeNull();
    expect(parseDecimal("3", "es-SV", 2)).toBe("3");
  });
});
