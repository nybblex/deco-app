import { expect, test } from "@playwright/test";

import { login, openNav } from "./helpers";

import { en, es, state } from "./state";

test("superadmin: selector → negocio → idioma inglés → logout", async ({ page }) => {
  const s = state();
  const [alfa] = s.tenants;
  await login(page, s.superadmin.email, s.password);

  // Rol de plataforma: selector a pantalla completa (aunque haya negocios de otras corridas).
  await expect(page.getByRole("heading", { name: es["selector.title"] })).toBeVisible();
  await page.getByRole("searchbox", { name: es["selector.search"] }).fill(alfa!.slug);
  await page.getByRole("link", { name: new RegExp(alfa!.name) }).click();
  await expect(page).toHaveURL(new RegExp(`/console/${alfa!.slug}$`));
  await expect(page.getByRole("heading", { name: alfa!.name })).toBeVisible();
  await expect(page.getByText(es["tenant_home.card_title"])).toBeVisible();

  // Admin visible para plataforma
  await openNav(page);
  await expect(page.getByRole("link", { name: es["nav.admin"] }).first()).toBeVisible();
  await page.keyboard.press("Escape");

  // Idioma → inglés: la UI cambia al instante
  await page.getByRole("button", { name: es["user_menu.open"] }).click();
  await page.getByRole("menuitemradio", { name: "English" }).click();
  await expect(page.getByText(en["tenant_home.card_title"])).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");

  // Recargando, sigue en inglés (quedó guardado en el usuario)
  await page.reload();
  await expect(page.getByText(en["tenant_home.card_title"])).toBeVisible();

  // Logout
  await page.getByRole("button", { name: en["user_menu.open"] }).click();
  await page.getByRole("menuitem", { name: en["user_menu.logout"] }).click();
  await expect(page).toHaveURL(/\/console\/login$/);
  await page.goto(alfa!.slug);
  await expect(page).toHaveURL(new RegExp(`/console/login\\?redirect=%2F${alfa!.slug}$`));
});

test("owner con un solo negocio: entra directo, ve su nombre sin selector y no ve Admin", async ({
  page,
}) => {
  const s = state();
  const [alfa] = s.tenants;
  await login(page, s.owner.email, s.password);
  await expect(page).toHaveURL(new RegExp(`/console/${alfa!.slug}$`));
  await expect(page.getByRole("heading", { name: alfa!.name })).toBeVisible();
  await expect(page.getByTestId("tenant-name")).toHaveText(alfa!.name);
  await expect(page.getByRole("combobox", { name: es["switcher.label"] })).toHaveCount(0);
  await expect(page.getByText(es["tenant_home.role"]!.replace("{{role}}", es["roles.owner"]!))).toBeVisible();
  await openNav(page);
  await expect(page.getByRole("link", { name: es["nav.home"] }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: es["nav.admin"] })).toHaveCount(0);

  // /admin no le corresponde: vuelve a su negocio
  await page.goto("admin");
  await expect(page).toHaveURL(new RegExp(`/console/${alfa!.slug}$`));
  // Un negocio ajeno: 404 localizado
  await page.goto(s.tenants[1]!.slug);
  await expect(page.getByRole("heading", { name: es["not_found.title"] })).toBeVisible();
});
