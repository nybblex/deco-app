import { expect, test } from "@playwright/test";

import { copyOneTimeLink, fillNewPassword, login, newSession, openNav } from "./helpers";
import { es, state } from "./state";

// Copiar al portapapeles y leerlo (diálogo de link).
test.use({ permissions: ["clipboard-read", "clipboard-write"] });
test.describe.configure({ timeout: 90_000 });

/** Sufijo único por corrida y proyecto (celular / escritorio corren los mismos tests). */
const unique = (name: string) => `${state().run}-${name}-${test.info().project.name}`;

test("superadmin crea un negocio → el owner acepta y entra directo, sin selector", async ({
  page,
  browser,
}, info) => {
  const s = state();
  const id = unique("nuevo");
  const name = `Nuevo ${id}`;
  const ownerEmail = `e2e-owner-${id}@deco.test`;

  await login(page, s.superadmin.email, s.password);
  await page.goto("admin/businesses");
  await page.getByRole("button", { name: es["businesses.new"] }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(es["tenant_form.name"]!, { exact: true }).fill(name);
  // El slug se sugiere desde el nombre
  await expect(dialog.getByLabel(es["tenant_form.slug"]!)).toHaveValue(`nuevo-${id}`.toLowerCase());
  await dialog.getByLabel(es["businesses.owner_email"]!).fill(ownerEmail);
  await dialog.getByLabel(es["businesses.owner_name"]!).fill("Dueña Nueva");
  await dialog.getByRole("button", { name: es["businesses.create"] }).click();
  const invite = await copyOneTimeLink(page, es["link.title.invitation"]!);
  await expect(page).toHaveURL(/\/console\/admin\/businesses\/[0-9a-f-]{36}$/);

  // Otra sesión: el owner acepta y entra a su negocio
  const owner = await newSession(browser, info);
  await owner.goto(invite);
  await owner.getByLabel(es["invite.name"]!).fill("Dueña Nueva");
  await fillNewPassword(owner, s.password);
  await owner.getByRole("button", { name: es["invite.accept"] }).click();
  await expect(owner).toHaveURL(new RegExp(`/console/nuevo-${id}$`.toLowerCase()));
  await expect(owner.getByTestId("tenant-name")).toHaveText(name);
  await expect(owner.getByRole("combobox", { name: es["switcher.label"] })).toHaveCount(0);
});

test("owner invita a un seller → el seller acepta y no ve Equipo ni Configuración", async ({
  page,
  browser,
}, info) => {
  const s = state();
  const [alfa] = s.tenants;
  const sellerEmail = `e2e-seller-${unique("s")}@deco.test`;

  await login(page, s.owner.email, s.password);
  await expect(page).toHaveURL(new RegExp(`/console/${alfa!.slug}$`));
  await openNav(page);
  await page.getByRole("link", { name: es["nav.team"] }).first().click();
  await expect(page.getByRole("heading", { name: es["team.title"] })).toBeVisible();
  await page.getByRole("button", { name: es["team.invite"] }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(es["team.email"]!).fill(sellerEmail);
  await dialog.getByLabel(es["team.role"]!).selectOption("seller");
  await dialog.getByRole("button", { name: es["team.invite_submit"] }).click();
  const invite = await copyOneTimeLink(page, es["link.title.invitation"]!);
  await expect(page.getByText(sellerEmail)).toBeVisible(); // invitación pendiente

  const seller = await newSession(browser, info);
  await seller.goto(invite);
  await fillNewPassword(seller, s.password);
  await seller.getByRole("button", { name: es["invite.accept"] }).click();
  await expect(seller).toHaveURL(new RegExp(`/console/${alfa!.slug}$`));
  await expect(
    seller.getByText(es["tenant_home.role"]!.replace("{{role}}", es["roles.seller"]!)),
  ).toBeVisible();
  await openNav(seller);
  await expect(seller.getByRole("link", { name: es["nav.home"] }).first()).toBeVisible();
  await expect(seller.getByRole("link", { name: es["nav.team"] })).toHaveCount(0);
  await expect(seller.getByRole("link", { name: es["nav.settings"] })).toHaveCount(0);
});

test("admin crea un broker con 2 de 3 negocios → el broker activa y ve solo esos 2", async ({
  page,
  browser,
}, info) => {
  const s = state();
  const [alfa, beta, gamma] = s.tenants;
  const brokerEmail = `e2e-broker-${unique("b")}@deco.test`;

  await login(page, s.admin.email, s.password);
  await page.goto("admin/users");
  await page.getByRole("button", { name: es["users.new_broker"] }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(es["team.email"]!).fill(brokerEmail);
  await dialog.getByLabel(es["users.name"]!).fill("Bruno Broker");
  for (const t of [alfa!, beta!]) {
    await dialog.getByPlaceholder(es["tenant_picker.search"]!).fill(t.slug);
    await dialog.getByRole("option", { name: new RegExp(t.name) }).click();
  }
  await dialog.getByRole("button", { name: es["users.create_broker"] }).click();
  const activation = await copyOneTimeLink(page, es["link.title.activation"]!);

  const broker = await newSession(browser, info);
  await broker.goto(activation);
  await fillNewPassword(broker, s.password);
  await broker.getByRole("button", { name: es["account.submit_activate"] }).click();
  await expect(broker).toHaveURL(/\/console\/$/);
  const list = broker.getByRole("list", { name: es["selector.title"] });
  await expect(list.getByRole("link")).toHaveCount(2);
  await expect(list.getByRole("link", { name: new RegExp(alfa!.name) })).toBeVisible();
  await expect(list.getByRole("link", { name: new RegExp(beta!.name) })).toBeVisible();
  await expect(list.getByRole("link", { name: new RegExp(gamma!.name) })).toHaveCount(0);
});

test("superadmin suspende un negocio → su owner no entra → superadmin lo reactiva", async ({
  page,
  browser,
}, info) => {
  const s = state();
  await login(page, s.superadmin.email, s.password);
  await page.goto("admin/businesses");
  await page.getByRole("searchbox", { name: es["businesses.search"] }).fill(s.delta.slug);
  await page.getByRole("link", { name: new RegExp(s.delta.name) }).click();
  await expect(page.getByRole("heading", { name: s.delta.name })).toBeVisible();
  await page.getByRole("button", { name: es["businesses.suspend"] }).click();
  await page.getByRole("dialog").getByRole("button", { name: es["businesses.suspend"] }).click();
  await expect(page.getByText(es["status.suspended"]!).first()).toBeVisible();

  const owner = await newSession(browser, info);
  await login(owner, s.deltaOwner.email, s.password);
  await expect(owner.getByText(es["selector.no_tenants"]!)).toBeVisible();
  await owner.goto(s.delta.slug);
  await expect(owner.getByRole("heading", { name: es["not_found.title"] })).toBeVisible();

  await page.getByRole("button", { name: es["businesses.reactivate"] }).click();
  await page.getByRole("dialog").getByRole("button", { name: es["businesses.reactivate"] }).click();
  await expect(page.getByText(es["status.active"]!).first()).toBeVisible();
  await owner.goto("");
  await expect(owner).toHaveURL(new RegExp(`/console/${s.delta.slug}$`));
  await expect(owner.getByTestId("tenant-name")).toHaveText(s.delta.name);
});
