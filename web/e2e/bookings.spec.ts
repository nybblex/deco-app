import { expect, test, type Page } from "@playwright/test";

import { login, openNav } from "./helpers";
import { es, state } from "./state";

/**
 * Reservas contra el stack real, con el catálogo y las reservas de ejemplo en alfa
 * (global-setup). El navegador está en Argentina (UTC-3) y el negocio en El Salvador (UTC-6):
 * todo lo que se carga y se ve es hora del negocio.
 */
test.use({ timezoneId: "America/Argentina/Buenos_Aires" });
test.describe.configure({ timeout: 120_000 });

const H = { Origin: "http://localhost:4173" };
const desktopOnly = () => test.skip(test.info().project.name === "mobile", "flujo de escritorio");
const t = (key: string, params: Record<string, string> = {}) =>
  Object.entries(params).reduce((s, [k, v]) => s.replaceAll(`{{${k}}}`, v), es[key] ?? key);

async function as(page: Page, who: "owner" | "seller" | "logistics") {
  const s = state();
  await login(page, s[who].email, s.password);
  return s.tenants[0]!.slug;
}

/** Elemento del catálogo de ejemplo por código (con la sesión del navegador). */
async function itemId(page: Page, slug: string, code: string): Promise<string> {
  const r = await page.request.get(`/api/tenants/${slug}/catalog/items?q=${code}&status=all`);
  const items = ((await r.json()) as { items: { id: string; code: string }[] }).items;
  return items.find((i) => i.code === code)!.id;
}

/** Una reserva por la API (cliente al vuelo), en un día del negocio: 16 a 23 h, montaje 13 h. */
async function apiBooking(page: Page, slug: string, day: string, title: string, lines: object[]) {
  const r = await page.request.post(`/api/tenants/${slug}/bookings`, {
    headers: H,
    data: {
      customer: { name: `Cliente ${title}` },
      title,
      setup_start: `${day}T13:00:00-06:00`,
      event_start: `${day}T16:00:00-06:00`,
      event_end: `${day}T23:00:00-06:00`,
      pickup_end: `${day}T23:59:00-06:00`,
      lines,
    },
  });
  expect(r.ok(), await r.text()).toBeTruthy();
  return (await r.json()) as { id: string; code: string };
}

async function transition(page: Page, slug: string, id: string, to: string) {
  const r = await page.request.post(`/api/tenants/${slug}/bookings/${id}/transition`, {
    headers: H,
    data: { to, cancel_reason: "e2e" },
  });
  expect(r.ok(), await r.text()).toBeTruthy();
}

async function moreActions(page: Page, action: string) {
  await page.getByRole("button", { name: es["bookings.actions.more"] }).click();
  await page.getByRole("menuitem", { name: es[`bookings.actions.${action}`] }).click();
}

test("cotización desde cero (cliente nuevo, elemento, pack, flete y descuento) → confirmar → seña → saldo", async ({
  page,
}) => {
  const mobile = test.info().project.name === "mobile";
  if (mobile) await page.setViewportSize({ width: 390, height: 844 });
  const slug = await as(page, "owner");
  const run = state().run;
  const day = mobile ? "2031-03-15" : "2031-03-14";

  await page.goto(`${slug}/bookings`);
  await page.getByRole("link", { name: es["bookings.new_quote"] }).first().click();
  await expect(page.getByRole("heading", { name: es["bookings.form.new_title"] })).toBeVisible();

  // Cliente nuevo
  await page.getByRole("button", { name: es["bookings.customer.new"] }).click();
  const nc = page.getByTestId("new-customer");
  await nc.getByLabel(es["bookings.customer.name"]!).fill(`Valeria ${run}`);
  await nc.getByLabel(es["bookings.customer.phone"]!).fill(`+1 ${String(Date.now()).slice(-10)}`);
  await nc.getByRole("button", { name: es["bookings.customer.create"] }).click();
  await expect(page.getByTestId("customer-card")).toContainText(`Valeria ${run}`);

  // Título y fechas (hora del negocio; el aviso, porque el navegador está en otra zona)
  await page.getByLabel(es["bookings.form.title"]!, { exact: true }).fill(`Quince e2e ${run}`);
  await page.getByLabel(es["bookings.form.event_date"]!).fill(day);
  await page.getByLabel(es["bookings.form.event_start"]!).fill("16:00");
  await page.getByLabel(es["bookings.form.event_end"]!).fill("23:00");
  await expect(page.getByText(t("bookings.time.zone_note", { place: "El Salvador" })).first()).toBeVisible();
  // Montaje y retiro con los tiempos del negocio (por defecto, 2 h antes y 30 min después)
  const setup = es["bookings.form.setup"]!;
  const pickup = es["bookings.form.pickup"]!;
  await expect(page.getByLabel(t("bookings.form.time_of", { what: setup }))).toHaveValue("14:00");
  await expect(page.getByLabel(t("bookings.form.date_of", { what: pickup }))).toHaveValue(day);
  await expect(page.getByLabel(t("bookings.form.time_of", { what: pickup }))).toHaveValue("23:30");
  await expect(page.getByTestId("timeline")).toBeVisible();

  // Un elemento y un pack con el buscador (con disponibilidad para la ventana)
  const add = async (tab: "tab_items" | "tab_packs", query: string, name: string) => {
    await page.getByRole("button", { name: es["bookings.lines.add_catalog"] }).click();
    await page.getByRole("tab", { name: es[`bookings.lines.${tab}`] }).click();
    await page.getByPlaceholder(es["catalog.picker.search"]!).fill(query);
    const option = page.getByRole("option").filter({ hasText: name });
    await expect(option.getByTestId("availability")).toBeVisible();
    await option.click();
  };
  await add("tab_items", "jarrón de vidrio", "Jarrón de vidrio alto 60 cm");
  await add("tab_packs", "baby", "Pack baby shower");
  await expect(page.getByTestId("booking-line")).toHaveCount(2);
  await expect(page.getByTestId("booking-line").first().getByTestId("availability")).toHaveAttribute(
    "data-level",
    /ok|tight/,
  );

  // Flete y descuento (el descuento se carga en positivo)
  await page.getByRole("button", { name: es["bookings.lines.add.freight"] }).click();
  await page.getByLabel(es["bookings.lines.unit_price"]!).last().fill("25");
  await page.getByRole("button", { name: es["bookings.lines.add.discount"] }).click();
  await page.getByLabel(es["bookings.lines.discount_amount"]!).fill("10");
  // 3.50 + 85.00 + 25.00 − 10.00
  await expect(page.getByTestId("totals-total")).toHaveText("$103.50");
  await expect(page.getByTestId("totals-deposit")).toContainText("$51.75");

  await page.getByRole("button", { name: es["bookings.actions.save_new"] }).click();
  await expect(page).toHaveURL(/\/bookings\/[0-9a-f-]{36}$/);
  await expect(
    page.getByRole("heading", { name: new RegExp(`^R-\\d{4} · Quince e2e ${run}$`) }),
  ).toBeVisible();

  // Confirmar desde el borrador: un clic
  await moreActions(page, "confirm");
  await expect(page.getByText(es["bookings.done.confirm"]!)).toBeVisible();
  await expect(page.locator("[data-status=confirmed]").first()).toBeVisible();

  // Registrar la seña (sugerida) y ver el saldo
  await page.getByRole("button", { name: es["bookings.payments.add"] }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel(es["bookings.payments.amount"]!)).toHaveValue("51.75");
  await dialog.getByRole("button", { name: es["bookings.payments.save"] }).click();
  await expect(page.getByTestId("payment")).toHaveCount(1);
  await expect(page.getByTestId("totals-paid")).toHaveText("$51.75");
  await expect(page.getByTestId("totals-balance")).toHaveText("$51.75");
  await expect(page.getByTestId("bar-balance")).toHaveText("$51.75");
});

test('reserva solapada que agota un elemento: 409 con detalle; "Confirmar igual" solo para el owner', async ({
  page,
  browser,
}) => {
  desktopOnly();
  const slug = await as(page, "owner");
  const run = state().run;
  const love = await itemId(page, slug, "LET-001"); // stock 1
  const day = "2031-04-11";
  const first = await apiBooking(page, slug, day, `Primera ${run}`, [
    { kind: "item", item_id: love, quantity: 1 },
  ]);
  await transition(page, slug, first.id, "quoted");
  await transition(page, slug, first.id, "confirmed");
  const second = await apiBooking(page, slug, day, `Segunda ${run}`, [
    { kind: "item", item_id: love, quantity: 1 },
  ]);
  await transition(page, slug, second.id, "quoted");

  // El seller: ve el detalle, pero no puede forzar
  const sellerCtx = await browser.newContext({
    ...test.info().project.use,
    timezoneId: "America/Argentina/Buenos_Aires",
  });
  const seller = await sellerCtx.newPage();
  await as(seller, "seller");
  await seller.goto(`${slug}/bookings/${second.id}`);
  await seller.getByRole("button", { name: es["bookings.actions.confirm"] }).click();
  const sDialog = seller.getByRole("dialog", { name: es["bookings.stock.title"] });
  await expect(sDialog).toContainText("Letras gigantes «LOVE» con luz");
  await expect(sDialog.getByRole("link", { name: first.code })).toBeVisible();
  await expect(sDialog.getByRole("button", { name: es["bookings.stock.force"] })).toHaveCount(0);
  await sellerCtx.close();

  // El owner: "Confirmar igual (sobreventa)"
  await page.goto(`${slug}/bookings/${second.id}`);
  await expect(page.getByTestId("availability").first()).toHaveAttribute("data-level", "none");
  await page.getByRole("button", { name: es["bookings.actions.confirm"] }).click();
  const dialog = page.getByRole("dialog", { name: es["bookings.stock.title"] });
  await expect(dialog.getByRole("link", { name: first.code })).toBeVisible();
  await dialog.getByRole("button", { name: es["bookings.stock.force"] }).click();
  await expect(page.getByTestId("overbooking")).toBeVisible();
  await expect(page.locator("[data-status=confirmed]").first()).toBeVisible();
});

test("un seller cotiza y confirma (con stock)", async ({ page }) => {
  desktopOnly();
  const slug = await as(page, "seller");
  const run = state().run;
  const jar = await itemId(page, slug, "JAR-001");
  const b = await apiBooking(page, slug, "2031-05-02", `Seller ${run}`, [
    { kind: "item", item_id: jar, quantity: 2 },
  ]);
  await page.goto(`${slug}/bookings/${b.id}`);
  await page.getByRole("button", { name: es["bookings.actions.quote"] }).click();
  await expect(page.getByText(es["bookings.done.quote"]!)).toBeVisible();
  await page.getByRole("button", { name: es["bookings.actions.confirm"] }).click();
  await expect(page.getByText(es["bookings.done.confirm"]!)).toBeVisible();
  // Cancelar una confirmada es de MANAGE: no lo ofrece
  await page.getByRole("button", { name: es["bookings.actions.more"] }).click();
  await expect(page.getByRole("menuitem", { name: es["bookings.actions.cancel"] })).toHaveCount(0);
});

test("cancelar con motivo", async ({ page }) => {
  desktopOnly();
  const slug = await as(page, "owner");
  const run = state().run;
  const jar = await itemId(page, slug, "JAR-001");
  const b = await apiBooking(page, slug, "2031-05-09", `Cancelar ${run}`, [
    { kind: "item", item_id: jar, quantity: 1 },
  ]);
  await page.goto(`${slug}/bookings/${b.id}`);
  await moreActions(page, "cancel");
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: es["bookings.cancel.confirm"] }).click();
  await expect(dialog.getByText(es["bookings.cancel.reason_required"]!)).toBeVisible();
  await expect(dialog.getByRole("switch", { name: es["bookings.cancel.retain"] })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  await dialog.getByLabel(es["bookings.cancel.reason"]!).fill("Cambió la fecha");
  await dialog.getByRole("button", { name: es["bookings.cancel.confirm"] }).click();
  await expect(page.locator("[data-status=cancelled]").first()).toBeVisible();
  await expect(page.getByText(t("bookings.form.cancel_reason", { reason: "Cambió la fecha" }))).toBeVisible();
  await expect(page.getByLabel(es["bookings.form.title"]!, { exact: true })).toHaveAttribute("readonly", "");
});

test("el calendario muestra el bloque en la semana correcta", async ({ page }) => {
  desktopOnly(); // la agenda del celular se prueba en Vitest
  const slug = await as(page, "owner");
  const run = state().run;
  const neon = await itemId(page, slug, "NEO-002");
  // Sábado 2031-06-14, 23:30 en El Salvador: en UTC (y en Argentina) ya es domingo
  const r = await page.request.post(`/api/tenants/${slug}/bookings`, {
    headers: H,
    data: {
      customer: { name: `Calendario ${run} d` },
      title: `Calendario ${run}`,
      setup_start: "2031-06-14T20:00:00-06:00",
      event_start: "2031-06-14T21:00:00-06:00",
      event_end: "2031-06-14T23:00:00-06:00",
      pickup_end: "2031-06-14T23:30:00-06:00",
      lines: [{ kind: "item", item_id: neon, quantity: 1 }],
    },
  });
  const b = (await r.json()) as { id: string; code: string };
  await transition(page, slug, b.id, "quoted");
  await transition(page, slug, b.id, "confirmed");
  await page.goto(`${slug}/calendar?week=2031-06-09`);
  const row = page.getByTestId("calendar-row").filter({ hasText: "Neón «Mr & Mrs» blanco cálido" });
  await expect(row.getByTestId("calendar-block")).toContainText(`Calendario ${run} d`);
  // Uso del sábado (6.º día), no del domingo
  await expect(row.getByTestId("calendar-usage").nth(5)).toHaveText("1/1");
  await expect(row.getByTestId("calendar-usage").nth(6)).toHaveText("");
  await page.goto(`${slug}/calendar?week=2031-06-16`);
  await expect(page.getByTestId("calendar-block").filter({ hasText: `Calendario ${run} d` })).toHaveCount(0);
});

test("logistics solo lee", async ({ page }) => {
  desktopOnly();
  const slug = await as(page, "logistics");
  await page.goto(`${slug}/bookings`);
  await openNav(page);
  await expect(page.getByTestId("booking-row").first()).toBeVisible();
  await expect(page.getByRole("link", { name: es["bookings.new_quote"] })).toHaveCount(0);
  await page.getByTestId("booking-row").first().click();
  await expect(page.getByLabel(es["bookings.form.title"]!, { exact: true })).toHaveAttribute("readonly", "");
  await expect(page.getByRole("button", { name: es["bookings.actions.more"] })).toHaveCount(0);
  await expect(page.getByRole("button", { name: es["bookings.payments.add"] })).toHaveCount(0);
  await page.goto(`${slug}/bookings/new`);
  await expect(page).toHaveURL(new RegExp(`/console/${slug}/bookings$`));
});
