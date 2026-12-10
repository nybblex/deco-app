import { expect, type Browser, type Page, type TestInfo } from "@playwright/test";

import { es } from "./state";

/**
 * El idioma es del usuario y queda guardado: un test que lo cambia afecta a los siguientes.
 * Antes de cada login se vuelve a español por la API (y se descarta esa sesión).
 */
export async function resetLocale(page: Page, email: string, password: string) {
  // Mismo origen que la console de `vite preview` (pasa el chequeo de Origin del backend).
  const headers = { Origin: "http://localhost:4173" };
  const r = await page.request.post("/api/auth/login", { data: { email, password }, headers });
  expect(r.ok()).toBeTruthy();
  expect((await page.request.patch("/api/auth/me", { data: { locale: "es" }, headers })).ok()).toBeTruthy();
  await page.request.post("/api/auth/logout", { headers });
  await page.context().clearCookies();
}

export async function login(page: Page, email: string, password: string) {
  await resetLocale(page, email, password);
  await page.goto("login");
  await page.getByLabel(es["login.email"]!).fill(email);
  await page.getByLabel(es["login.password"]!).fill(password);
  await page.getByRole("button", { name: es["login.submit"] }).click();
  // Esperar a que entre (si no, un goto inmediato cancela el login).
  await page.waitForURL((url) => !url.pathname.endsWith("/login"));
}

/** En el celular la navegación está en el menú desplegable. */
export async function openNav(page: Page) {
  const menu = page.getByRole("button", { name: es["nav.open_menu"] });
  if (await menu.isVisible()) await menu.click();
}

/** Otra sesión (otro usuario), con el mismo dispositivo del proyecto (celular o escritorio). */
export async function newSession(browser: Browser, testInfo: TestInfo): Promise<Page> {
  const context = await browser.newContext(testInfo.project.use);
  return context.newPage();
}

/**
 * Diálogo de link de un solo uso: copia el link (lo lee del portapapeles) y lo cierra.
 * Devuelve la ruta dentro de la console (sin /console/), para abrirla en el preview.
 */
export async function copyOneTimeLink(page: Page, title: string): Promise<string> {
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: title })).toBeVisible();
  await dialog.getByRole("button", { name: es["link.copy"] }).click();
  await expect(dialog.getByRole("button", { name: es["link.copied"] })).toBeVisible();
  const link = await page.evaluate(() => navigator.clipboard.readText());
  await dialog.getByRole("button", { name: es["link.done"] }).click();
  await expect(dialog).toBeHidden();
  // El link apunta a PUBLIC_BASE_URL (la api de dev); se abre en la console del preview.
  return new URL(link).pathname.replace(/^\/console\//, "");
}

export async function fillNewPassword(page: Page, password: string) {
  await page.getByLabel(es["password.new"]!).fill(password);
  await page.getByLabel(es["password.confirm"]!).fill(password);
}
