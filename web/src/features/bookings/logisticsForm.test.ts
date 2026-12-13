import type { Surcharge } from "./api";
import {
  bandsOverlap,
  crossesMidnight,
  surchargeBody,
  surchargeForm,
  surchargeHasErrors,
  validateSurcharge,
  validateTiming,
  validateZone,
  zoneBody,
  zoneForm,
  zoneHasErrors,
} from "./logisticsForm";

const band = (name: string, start: string, end: string, active = true): Surcharge => ({
  id: name,
  name,
  start_time: start,
  end_time: end,
  active,
  transport_out_extra: "15.00",
  transport_back_extra: "15.00",
  setup_extra: "15.00",
  teardown_extra: "15.00",
});

describe("zonas", () => {
  const zones = [{ id: "a", name: "Santa Tecla" }];

  it("nombre obligatorio y único sin distinguir mayúsculas (menos la propia)", () => {
    expect(validateZone(zoneForm(), zones).name).toBe("required");
    expect(validateZone({ ...zoneForm(), name: "  SANTA  tecla " }, zones).name).toBe("taken");
    expect(validateZone({ ...zoneForm(), name: "Santa Tecla" }, zones, "a").name).toBeUndefined();
    expect(zoneHasErrors(validateZone({ ...zoneForm(), name: "Centro" }, zones))).toBe(false);
  });

  it("un precio inválido marca su concepto; vacío vale 0", () => {
    const f = { ...zoneForm(), name: "Centro" };
    const bad = { ...f, valid: { ...f.valid, setup: false } };
    expect(validateZone(bad, zones).prices).toEqual({ setup: true });
    expect(zoneBody({ ...f, prices: { ...f.prices, transport_out: "25.00" } })).toEqual({
      name: "Centro",
      active: true,
      transport_out_price: "25.00",
      transport_back_price: "0.00",
      setup_price: "0.00",
      teardown_price: "0.00",
    });
  });
});

describe("franjas", () => {
  it.each([
    [["19:00", "00:00"], ["00:00", "06:00"], false], // se tocan en 00:00
    [["08:00", "12:00"], ["11:59", "14:00"], true],
    [["08:00", "12:00"], ["09:00", "10:00"], true],
    [["22:00", "06:00"], ["05:00", "07:00"], true], // cruza la medianoche y se pisa a la mañana
    [["22:00", "06:00"], ["23:00", "01:00"], true],
    [["22:00", "06:00"], ["06:00", "22:00"], false],
    [["19:00", "00:00"], ["23:00", "02:00"], true],
  ] as const)("%j y %j: %s", (a, b, overlap) => {
    expect(bandsOverlap([...a], [...b])).toBe(overlap);
    expect(bandsOverlap([...b], [...a])).toBe(overlap);
  });

  it("cruza la medianoche si el inicio es mayor que el fin", () => {
    expect(crossesMidnight("19:00", "00:00")).toBe(true);
    expect(crossesMidnight("00:00", "06:00")).toBe(false);
  });

  it("obligatorios, inicio distinto de fin y sin superponerse con otra activa", () => {
    const others = [band("Madrugada", "00:00", "06:00"), band("Tarde", "12:00", "18:00", false)];
    const f = { ...surchargeForm(), name: "Nocturno", start: "19:00", end: "00:00" };
    expect(surchargeHasErrors(validateSurcharge(f, others))).toBe(false);
    expect(validateSurcharge(surchargeForm(), others)).toMatchObject({
      name: "required",
      start: "required",
      end: "required",
    });
    expect(validateSurcharge({ ...f, end: "19:00" }, others).range).toBe("empty");
    expect(validateSurcharge({ ...f, end: "01:00" }, others).overlap).toBe("Madrugada");
    // Una inactiva no cuenta (ni la que se edita, ni las otras)
    expect(validateSurcharge({ ...f, start: "13:00", end: "14:00" }, others).overlap).toBeUndefined();
    expect(validateSurcharge({ ...f, end: "01:00", active: false }, others).overlap).toBeUndefined();
    // Al editar, no choca consigo misma
    expect(
      validateSurcharge({ ...f, start: "01:00", end: "05:00" }, others, "Madrugada").overlap,
    ).toBeUndefined();
    expect(surchargeBody({ ...f, extras: { ...f.extras, setup: "15.00" } })).toMatchObject({
      start_time: "19:00",
      end_time: "00:00",
      setup_extra: "15.00",
      teardown_extra: "0.00",
    });
  });
});

describe("vencimiento y tiempos", () => {
  it("días 1–60 y minutos 0–1440, enteros", () => {
    expect(validateTiming({ validity: "3", setup: "120", teardown: "30" })).toEqual({});
    expect(validateTiming({ validity: "0", setup: "-1", teardown: "1441" })).toEqual({
      quote_validity_days: true,
      setup_duration_minutes: true,
      teardown_duration_minutes: true,
    });
    expect(validateTiming({ validity: "61", setup: "1.5", teardown: "" })).toEqual({
      quote_validity_days: true,
      setup_duration_minutes: true,
      teardown_duration_minutes: true,
    });
    expect(validateTiming({ validity: "60", setup: "0", teardown: "1440" })).toEqual({});
  });
});
