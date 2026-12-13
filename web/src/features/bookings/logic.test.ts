import type { CalendarItem, Usage } from "./api";
import {
  availabilityLevel,
  buildAgenda,
  buildSummary,
  computeTotals,
  dailyUsage,
  placeBlocks,
  whatsappUrl,
} from "./logic";
import {
  emptyWhen,
  eventRange,
  isoToZoned,
  msToIso,
  resolveWindow,
  todayIn,
  updateWhen,
  weekStart,
  whenFromBooking,
  zonedToMs,
  zoneDiffers,
} from "./time";

const SV = "America/El_Salvador";
const AR = "America/Argentina/Buenos_Aires";

/** Los tests de fechas corren con el "navegador" en Argentina (UTC-3), el negocio en SV (UTC-6). */
const originalTz = process.env.TZ;
beforeAll(() => {
  process.env.TZ = AR;
});
afterAll(() => {
  process.env.TZ = originalTz;
});

describe("fechas en la zona del negocio", () => {
  it("el navegador está en Argentina, pero lo cargado es hora de El Salvador", () => {
    expect(new Date(Date.UTC(2026, 11, 19, 22)).getHours()).toBe(19); // el navegador: UTC-3
    const ms = zonedToMs("2026-12-19", "16:00", SV);
    expect(new Date(ms ?? 0).toISOString()).toBe("2026-12-19T22:00:00.000Z");
    expect(msToIso(ms ?? 0, SV)).toBe("2026-12-19T16:00:00-06:00");
    expect(isoToZoned("2026-12-19T22:00:00Z", SV)).toEqual({ date: "2026-12-19", time: "16:00" });
    expect(zoneDiffers(SV, Date.now(), AR)).toBe(true);
    expect(zoneDiffers(SV, Date.now(), "America/Guatemala")).toBe(false);
  });

  it("un evento que cruza la medianoche termina al día siguiente (en el negocio)", () => {
    const r = eventRange("2026-12-19", "20:00", "02:00", SV);
    expect(r && msToIso(r.start, SV)).toBe("2026-12-19T20:00:00-06:00");
    expect(r && msToIso(r.end, SV)).toBe("2026-12-20T02:00:00-06:00");
    // 23:30 en SV ya es el domingo en UTC y en Argentina, pero sigue siendo el sábado del negocio
    expect(isoToZoned("2026-12-20T05:30:00Z", SV).date).toBe("2026-12-19");
    expect(todayIn(SV, Date.UTC(2026, 11, 20, 5, 30))).toBe("2026-12-19");
  });

  it("montaje 3 h antes y retiro 2 h después; editables, y siguen al evento mientras no se tocan", () => {
    let w = updateWhen(emptyWhen(), { date: "2026-12-19", start: "16:00", end: "23:00" }, SV);
    expect(w.setup).toEqual({ date: "2026-12-19", time: "13:00" });
    expect(w.pickup).toEqual({ date: "2026-12-20", time: "01:00" });
    // Mover el evento mueve montaje y retiro
    w = updateWhen(w, { start: "10:00" }, SV);
    expect(w.setup).toEqual({ date: "2026-12-19", time: "07:00" });
    // Un montaje a mano deja de seguir al evento; el retiro sigue
    w = updateWhen(w, { setup: { date: "2026-12-18", time: "18:00" } }, SV);
    w = updateWhen(w, { date: "2026-12-26", end: "22:00" }, SV);
    expect(w.setup).toEqual({ date: "2026-12-18", time: "18:00" });
    expect(w.pickup).toEqual({ date: "2026-12-27", time: "00:00" });
    const resolved = resolveWindow(w, SV);
    expect("window" in resolved).toBe(true);
    expect(resolveWindow(updateWhen(w, { pickup: { date: "2026-12-26", time: "21:00" } }, SV), SV)).toEqual({
      error: "pickup_before_end",
    });
    expect(resolveWindow(emptyWhen(), SV)).toEqual({ error: "incomplete" });
  });

  it("de la API al formulario: en hora del negocio, y en automático si coinciden con los defaults", () => {
    const w = whenFromBooking(
      {
        setup_start: "2026-12-19T13:00:00-06:00",
        event_start: "2026-12-19T16:00:00-06:00",
        event_end: "2026-12-20T00:30:00-06:00",
        pickup_end: "2026-12-20T09:00:00-06:00",
      },
      SV,
    );
    expect(w).toMatchObject({
      date: "2026-12-19",
      start: "16:00",
      end: "00:30",
      setupAuto: true,
      pickupAuto: false,
    });
    expect(weekStart("2026-12-19")).toBe("2026-12-14");
    expect(weekStart("2026-12-14")).toBe("2026-12-14");
  });
});

describe("totales en centavos", () => {
  it("descuento, seña por porcentaje (redondeo .5 hacia arriba), pagos y saldo", () => {
    const t = computeTotals({
      lines: [
        { unit_price: "35.00", quantity: 2 },
        { unit_price: "0.10", quantity: 3 },
        { unit_price: "-10.05", quantity: 1 },
      ],
      depositPercent: "50.00",
      depositAmount: null,
      paid: "20.00",
    });
    // 70.30 − 10.05 = 60.25; 50 % = 30.125 → 30.13
    expect(t).toEqual({
      subtotal: "70.30",
      discount: "10.05",
      total: "60.25",
      deposit: "30.13",
      paid: "20.00",
      balance: "40.25",
    });
  });

  it("seña manual", () => {
    const t = computeTotals({
      lines: [{ unit_price: "99.99", quantity: 1 }],
      depositPercent: "30.00",
      depositAmount: "40.00",
      paid: "0.00",
    });
    expect([t.deposit, t.balance]).toEqual(["40.00", "99.99"]);
    expect(
      computeTotals({
        lines: [{ unit_price: "99.99", quantity: 1 }],
        depositPercent: "30",
        depositAmount: null,
        paid: "0",
      }).deposit,
    ).toBe("30.00");
  });
});

describe("badge de disponibilidad", () => {
  it("ok, justa y sin stock", () => {
    expect(availabilityLevel(2, 3, 3)).toBe("ok");
    expect(availabilityLevel(1, 1, 3)).toBe("tight");
    expect(availabilityLevel(2, 1, 3)).toBe("none");
    expect(availabilityLevel(1, -1, 3)).toBe("none");
  });
});

describe("WhatsApp", () => {
  it("link solo con número internacional", () => {
    expect(whatsappUrl("+50370123456")).toBe("https://wa.me/50370123456");
    expect(whatsappUrl("7012-3456")).toBeNull();
    expect(whatsappUrl(null)).toBeNull();
  });

  it("resumen para pegar", () => {
    const es: Record<string, string> = {
      "bookings.summary.customer": "Cliente: {{name}}",
      "bookings.summary.when": "Fecha: {{day}}, de {{start}} a {{end}}",
      "bookings.summary.venue": "Lugar: {{venue}}",
      "bookings.summary.total": "Total: {{amount}}",
      "bookings.summary.deposit": "Seña: {{amount}}",
      "bookings.summary.paid": "Pagado: {{amount}}",
      "bookings.summary.balance": "Saldo: {{amount}}",
    };
    const t = (key: string, p: Record<string, string> = {}) =>
      Object.entries(p).reduce((s, [k, v]) => s.replace(`{{${k}}}`, v), es[key] ?? key);
    const text = buildSummary({
      code: "R-0012",
      title: "Quince de Valeria",
      customer: "Sofía Hernández",
      eventStart: "2026-12-19T16:00:00-06:00",
      eventEnd: "2026-12-19T23:00:00-06:00",
      venue: "Club Campestre",
      lines: [
        { quantity: 2, description: "Arco dorado", line_total: "70.00" },
        { quantity: 1, description: "Flete", line_total: "25.00" },
        { quantity: 1, description: "Descuento", line_total: "-5.00" },
      ],
      totals: { total: "90.00", deposit: "45.00", paid: "45.00", balance: "45.00" },
      currency: "USD",
      locale: "es-SV",
      timeZone: SV,
      t,
    });
    expect(text).toBe(
      [
        "*R-0012 · Quince de Valeria*",
        "Cliente: Sofía Hernández",
        "Fecha: sábado, 19 de diciembre de 2026, de 4:00 p. m. a 11:00 p. m.",
        "Lugar: Club Campestre",
        "",
        "• 2 × Arco dorado — $70.00",
        "• 1 × Flete — $25.00",
        "• 1 × Descuento — -$5.00",
        "",
        "Total: $90.00",
        "Seña: $45.00",
        "Pagado: $45.00",
        "Saldo: $45.00",
      ].join("\n"),
    );
  });
});

const usage = (over: Partial<Usage>): Usage => ({
  booking_id: "b1",
  number: 1,
  code: "R-0001",
  title: "Boda",
  status: "confirmed",
  customer: { id: "c1", name: "Sofía" },
  setup_start: "2026-12-19T13:00:00-06:00",
  event_start: "2026-12-19T16:00:00-06:00",
  event_end: "2026-12-19T23:00:00-06:00",
  pickup_end: "2026-12-20T01:00:00-06:00",
  quantity: 2,
  ...over,
});

const row = (id: string, name: string, blocks: Usage[]): CalendarItem => ({
  item: { id, code: null, name, status: "active" },
  stock: 3,
  peak_reserved: 0,
  available: 3,
  blocks,
});

describe("agenda del celular", () => {
  it("agrupa por el día del negocio en que empieza el montaje, con lo que sale", () => {
    const late = usage({
      booking_id: "b2",
      number: 2,
      code: "R-0002",
      customer: { id: "c2", name: "Carlos" },
      // 21:00 del lunes en SV = martes 03:00 UTC: tiene que caer el lunes
      setup_start: "2026-12-15T03:00:00Z",
      event_start: "2026-12-15T04:00:00Z",
      pickup_end: "2026-12-15T09:00:00Z",
      quantity: 1,
    });
    const days = buildAgenda(
      [row("i1", "Esfera", [usage({}), late]), row("i2", "Arco", [usage({ quantity: 1 })])],
      "2026-12-14",
      SV,
    );
    expect(days.map((d) => d.date)).toEqual(["2026-12-14", "2026-12-19"]);
    expect(days[0]?.events.map((e) => [e.code, e.customer, e.items])).toEqual([
      ["R-0002", "Carlos", [{ id: "i1", name: "Esfera", quantity: 1 }]],
    ]);
    expect(days[1]?.events[0]?.items).toEqual([
      { id: "i2", name: "Arco", quantity: 1 },
      { id: "i1", name: "Esfera", quantity: 2 },
    ]);
  });
});

describe("calendario semanal", () => {
  it("bloques del montaje al retiro, en carriles, y uso por día", () => {
    const a = usage({});
    const b = usage({ booking_id: "b2", setup_start: "2026-12-19T20:00:00-06:00", quantity: 1 });
    const c = usage({
      booking_id: "b3",
      status: "quoted",
      setup_start: "2026-12-16T09:00:00-06:00",
      pickup_end: "2026-12-16T20:00:00-06:00",
    });
    const placed = placeBlocks([a, b, c], "2026-12-14", SV);
    expect(placed.map((p) => [p.usage.booking_id, p.lane])).toEqual([
      ["b3", 0],
      ["b1", 0],
      ["b2", 1],
    ]);
    // b1: sábado 13:00 → domingo 01:00
    const b1 = placed.find((p) => p.usage.booking_id === "b1");
    expect(b1?.left).toBeCloseTo((5 * 24 + 13) / (7 * 24));
    expect(b1?.width).toBeCloseTo(12 / (7 * 24));
    // Uso confirmado (la cotizada no cuenta): sábado 3 (2 + 1 a la vez), domingo 3 hasta la 1
    expect(dailyUsage([a, b, c], "2026-12-14", SV)).toEqual([0, 0, 0, 0, 0, 3, 3]);
  });
});
