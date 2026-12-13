import { expect, test, type Page } from "@playwright/test";

import { login } from "./helpers";
import { es, state } from "./state";

/**
 * Logística (R3a) contra el stack real. El negocio alfa tiene las zonas y franjas del seed
 * ("Santa Tecla", "Nocturno" 19:00–00:00 y "Madrugada" 00:00–06:00, +15 y +30 en cada concepto).
 * Corre en el celular y en el escritorio: cada proyecto crea su zona y su franja (otro horario).
 */
test.use({ timezoneId: "America/Argentina/Buenos_Aires" });
test.describe.configure({ timeout: 120_000 });

const t = (key: string, params: Record<string, string> = {}) =>
  Object.entries(params).reduce((s, [k, v]) => s.replaceAll(`{{${k}}}`, v), es[key] ?? key);

async function money(dialog: ReturnType<Page["getByRole"]>, concept: string, value: string) {
  await dialog.getByLabel(es[`bookings.concept.${concept}`]!, { exact: true }).fill(value);
}

test("zona y franja nuevas; cotización con montaje nocturno; cambiar la zona recalcula", async ({ page }) => {
  const mobile = test.info().project.name === "mobile";
  const s = state();
  const slug = s.tenants[0]!.slug;
  const zone = `Zona ${mobile ? "cel" : "pc"} ${s.run}`;
  await login(page, s.owner.email, s.password);

  // ---------------------------------------------------------------- configuración
  await page.goto(`${slug}/settings`);
  const zones = page.getByTestId("zones-card");
  await zones.getByRole("button", { name: es["bookings.zones.new"] }).click();
  let dialog = page.getByRole("dialog", { name: es["bookings.zones.new"] });
  await dialog.getByLabel(es["bookings.zones.name"]!).fill(zone);
  await money(dialog, "transport_out", "30");
  await money(dialog, "transport_back", "30");
  await money(dialog, "setup", "45");
  await money(dialog, "teardown", "10");
  await dialog.getByRole("button", { name: es["common.save"] }).click();
  await expect(dialog).toBeHidden();
  await expect(zones.getByTestId("zone-row").filter({ hasText: zone })).toContainText("$45.00");

  const bands = page.getByTestId("surcharges-card");
  await bands.getByRole("button", { name: es["bookings.surcharges.new"] }).click();
  dialog = page.getByRole("dialog", { name: es["bookings.surcharges.new"] });
  await dialog.getByLabel(es["bookings.surcharges.name"]!).fill(`Choca ${s.run}`);
  await dialog.getByLabel(es["bookings.surcharges.start"]!).fill("20:00");
  await dialog.getByLabel(es["bookings.surcharges.end"]!).fill("21:00");
  // Se superpone con "Nocturno": el error queda en el formulario y no se guarda
  await expect(dialog.getByTestId("surcharge-range-error")).toHaveText(
    t("bookings.surcharges.overlap", { name: "Nocturno" }),
  );
  const [start, end] = mobile ? ["07:00", "08:00"] : ["06:00", "07:00"];
  await dialog.getByLabel(es["bookings.surcharges.name"]!).fill(`Amanecer ${mobile ? "cel" : "pc"}`);
  await dialog.getByLabel(es["bookings.surcharges.start"]!).fill(start);
  await dialog.getByLabel(es["bookings.surcharges.end"]!).fill(end);
  await money(dialog, "setup", "5");
  await dialog.getByRole("button", { name: es["common.save"] }).click();
  await expect(dialog).toBeHidden();
  await expect(bands.getByText(t("bookings.surcharges.range", { start, end }))).toBeVisible();

  // ----------------------------------------------------- cotización con montaje nocturno
  const day = mobile ? "2031-07-19" : "2031-07-18";
  await page.goto(`${slug}/bookings/new`);
  await page.getByRole("button", { name: es["bookings.customer.new"] }).click();
  const nc = page.getByTestId("new-customer");
  await nc.getByLabel(es["bookings.customer.name"]!).fill(`Logística ${s.run}`);
  await nc.getByLabel(es["bookings.customer.phone"]!).fill(`+1 ${String(Date.now()).slice(-10)}`);
  await nc.getByRole("button", { name: es["bookings.customer.create"] }).click();
  await page.getByLabel(es["bookings.form.title"]!, { exact: true }).fill(`Fiesta nocturna ${s.run}`);
  await page.getByLabel(es["bookings.form.event_date"]!).fill(day);
  await page.getByLabel(es["bookings.form.event_start"]!).fill("22:00");
  await page.getByLabel(es["bookings.form.event_end"]!).fill("00:30");
  // Montaje 2 h antes (20:00, Nocturno) y retiro desde el fin del evento (00:30, Madrugada)
  const setup = es["bookings.form.setup"]!;
  await expect(page.getByLabel(t("bookings.form.time_of", { what: setup }))).toHaveValue("20:00");
  await page.getByTestId("zone-select").selectOption({ label: zone });
  await expect(page.getByText(es["bookings.logistics.recalc_on_save"]!)).toBeVisible();
  await page.getByRole("button", { name: es["bookings.lines.add.freight"] }).click();
  await page.getByLabel(es["bookings.lines.unit_price"]!).last().fill("5");
  await page.getByRole("button", { name: es["bookings.actions.save_new"] }).click();
  await expect(page).toHaveURL(/\/bookings\/[0-9a-f-]{36}$/);

  // El owner (MANAGE) las ve editables: la descripción está en un input
  const lines = page.getByTestId("logistics-line");
  const text = (i: number) => lines.nth(i).getByRole("textbox", { name: es["bookings.lines.description"] });
  await expect(lines).toHaveCount(8);
  await expect(text(0)).toHaveValue(`Transporte de ida — ${zone}`);
  await expect(lines.nth(0).getByTestId("logistics-line-total")).toHaveText("$30.00");
  await expect(text(1)).toHaveValue("Recargo horario transporte de ida (Nocturno)");
  await expect(text(3)).toHaveValue("Recargo horario montaje (Nocturno)");
  await expect(text(5)).toHaveValue("Recargo horario transporte de vuelta (Madrugada)");
  await expect(lines.nth(5).getByTestId("logistics-line-total")).toHaveText("$30.00");
  await expect(lines.first().getByText(es["bookings.logistics.auto"]!)).toBeVisible();
  // 5 + (30 + 15) + (45 + 15) + (30 + 30) + (10 + 30)
  await expect(page.getByTestId("totals-total")).toHaveText("$210.00");

  // Cotizada: se ve el vencimiento
  await page.getByRole("button", { name: es["bookings.actions.quote"] }).click();
  await expect(page.getByText(es["bookings.done.quote"]!)).toBeVisible();
  await expect(page.getByTestId("quote-expiry")).toHaveAttribute("data-level", "ok");

  // Copiar resumen incluye la zona y la logística
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByRole("button", { name: es["bookings.summary.copy"] }).click();
  const summary = await page.evaluate(() => navigator.clipboard.readText());
  expect(summary).toContain(t("bookings.summary.zone", { zone }));
  expect(summary).toContain(es["bookings.summary.logistics"]);

  // --------------------------------------------------------- cambiar la zona recalcula
  await page.getByTestId("zone-select").selectOption({ label: "Santa Tecla" });
  await page.getByRole("button", { name: es["bookings.actions.save"] }).click();
  await expect(page.getByText(es["bookings.done.save"]!)).toBeVisible();
  await expect(lines).toHaveCount(8);
  await expect(text(0)).toHaveValue("Transporte de ida — Santa Tecla");
  await expect(lines.nth(0).getByTestId("logistics-line-total")).toHaveText("$35.00");
  // 5 + (35 + 15) + (40 + 15) + (35 + 30) + (15 + 30)
  await expect(page.getByTestId("totals-total")).toHaveText("$220.00");
});
