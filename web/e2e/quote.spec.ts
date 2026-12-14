import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { login, newSession } from "./helpers";
import { es, state } from "./state";

/**
 * Cotización enviable (R3b) contra el stack real: la vendedora genera el link desde la ficha, el
 * cliente abre /q/{token} sin sesión y acepta, la ficha muestra "Aceptada", la vendedora registra
 * la seña y confirma, y el link pasa a "Reserva confirmada". En el celular y en el escritorio
 * (cada proyecto con su reserva).
 */
test.use({ timezoneId: "America/El_Salvador" });
test.describe.configure({ timeout: 120_000 });

// La página del cliente la arma el backend, en el idioma del negocio.
const pub = JSON.parse(
  readFileSync(new URL("../../backend/app/i18n/es.json", import.meta.url), "utf8"),
) as Record<string, string>;
const fill = (s: string, params: Record<string, string>) =>
  Object.entries(params).reduce((out, [k, v]) => out.replaceAll(`{{${k}}}`, v).replaceAll(`{${k}}`, v), s);

test("link → el cliente acepta → registrar seña y confirmar → el link dice confirmada", async ({
  page,
  browser,
}, testInfo) => {
  const mobile = testInfo.project.name === "mobile";
  const s = state();
  const slug = s.tenants[0]!.slug;
  await login(page, s.seller.email, s.password);

  // Una cotizada propia (por la API, con la sesión de la vendedora)
  const headers = { Origin: "http://localhost:4173" };
  const day = mobile ? "2031-08-09" : "2031-08-08";
  const created = await page.request.post(`/api/tenants/${slug}/bookings`, {
    headers,
    data: {
      customer: {
        name: `Cliente ${mobile ? "cel" : "pc"} ${s.run}`,
        phone: `+503 7${String(Date.now()).slice(-7)}`,
      },
      title: `Cumple enviable ${s.run}`,
      setup_start: `${day}T10:00:00-06:00`,
      event_start: `${day}T16:00:00-06:00`,
      event_end: `${day}T20:00:00-06:00`,
      pickup_end: `${day}T22:00:00-06:00`,
      lines: [{ kind: "custom", description: "Decoración completa", unit_price: "120.00", quantity: 1 }],
    },
  });
  expect(created.status()).toBe(201);
  const booking = (await created.json()) as { id: string; code: string };
  const quoted = await page.request.post(`/api/tenants/${slug}/bookings/${booking.id}/transition`, {
    headers,
    data: { to: "quoted" },
  });
  expect(quoted.ok()).toBeTruthy();

  // ------------------------------------------------------------- enviar desde la ficha
  await page.goto(`${slug}/bookings/${booking.id}`);
  await page.getByRole("button", { name: es["bookings.send.open"] }).click();
  const panel = page.getByTestId("send-quote");
  const linkInput = panel.getByTestId("quote-link");
  await expect(linkInput).toHaveValue(/\/q\/[A-Za-z0-9_-]{43,}$/);
  const url = await linkInput.inputValue();
  await expect(panel.getByTestId("send-whatsapp")).toHaveAttribute(
    "href",
    /^https:\/\/wa\.me\/503\d{8}\?text=/,
  );
  await expect(panel.getByTestId("send-pdf")).toHaveAttribute(
    "href",
    `/api/tenants/${slug}/bookings/${booking.id}/pdf`,
  );
  await page.keyboard.press("Escape");

  // ------------------------------------------------------------- el cliente, sin sesión
  const client = await newSession(browser, testInfo);
  await client.goto(url);
  await expect(client.getByRole("heading", { name: `Cumple enviable ${s.run}` })).toBeVisible();
  await expect(client.getByText("$120.00").first()).toBeVisible();
  await client.getByLabel(pub["quote.accept.name"]!).fill("Valeria López");
  await client.getByLabel(pub["quote.accept.agree"]!).check();
  await client.getByRole("button", { name: pub["quote.accept.submit"] }).click();
  await expect(client.getByText(pub["quote.banner.accepted_now"]!)).toBeVisible();
  await expect(client.getByRole("button", { name: pub["quote.accept.submit"] })).toHaveCount(0);

  // ------------------------------------------------------------- de vuelta en la ficha
  await page.reload();
  await expect(page.getByTestId("acceptance")).toHaveAttribute("data-state", "accepted");
  await expect(page.getByTestId("acceptance")).toContainText("Valeria López");
  const bar = page.getByTestId("booking-bar");
  await bar.getByRole("button", { name: es["bookings.actions.deposit"] }).click();
  const dialog = page.getByRole("dialog", {
    name: fill(es["bookings.deposit.title"]!, { code: booking.code }),
  });
  await expect(dialog.getByLabel(es["bookings.payments.amount"]!)).toHaveValue("60.00");
  await dialog.getByRole("button", { name: es["bookings.actions.deposit"] }).click();
  await expect(page.getByText(es["bookings.done.deposit"]!)).toBeVisible();
  await expect(page.locator('[data-status="confirmed"]').first()).toBeVisible();
  // Confirmada: la zona ya no se cambia
  await expect(page.getByTestId("zone-select")).toBeDisabled();

  // ------------------------------------------------------------- el link, confirmada
  await client.reload();
  await expect(client.getByText(pub["quote.banner.confirmed"]!)).toBeVisible();
  await expect(client.getByText(fill(pub["quote.banner.balance"]!, { balance: "$60.00" }))).toBeVisible();
  await client.context().close();
});
