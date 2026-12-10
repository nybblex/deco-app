import { fileURLToPath } from "node:url";

import { expect, test, type Page } from "@playwright/test";

import { login, openNav } from "./helpers";
import { es, state } from "./state";

/**
 * Catálogo contra el stack completo (api + S3 local + Hatchet + worker). El negocio alfa tiene el
 * catálogo de ejemplo (global-setup). El alta con foto corre en desktop y en el celular
 * (390×844); el resto, solo en desktop.
 */
test.describe.configure({ timeout: 120_000 });

const FOTO = fileURLToPath(new URL("./fixtures/foto.jpg", import.meta.url));
const unique = (name: string) => `${state().run}-${name}-${test.info().project.name}`;
const plural = (key: string, count: number) =>
  es[`${key}_${count === 1 ? "one" : "other"}`]!.replace("{{count}}", String(count));
const desktopOnly = () => test.skip(test.info().project.name === "mobile", "flujo de escritorio");

async function asOwner(page: Page) {
  const s = state();
  await login(page, s.owner.email, s.password);
  return s.tenants[0]!.slug;
}

test("alta de elemento con etiquetas nuevas y existentes → foto → lista en la ficha y portada en el listado", async ({
  page,
}) => {
  if (test.info().project.name === "mobile") await page.setViewportSize({ width: 390, height: 844 });
  const slug = await asOwner(page);
  const name = `Esfera e2e ${unique("alta")}`;
  const newColor = `Coral ${unique("c")}`;

  await page.goto(`${slug}/catalog`);
  await page.getByRole("link", { name: es["catalog.items.new"] }).click();
  await expect(page.getByRole("heading", { name: es["catalog.item.new_title"] })).toBeVisible();
  await page.getByLabel(es["catalog.item.name"]!, { exact: true }).fill(name);
  await page.getByLabel(es["catalog.item.rental_price"]!).fill("7,5");

  // Etiquetas: "rósa" usa la existente "Rosa"; la nueva se crea
  const colors = page.getByRole("combobox", { name: es["catalog.tags.kind.color"] });
  await colors.fill("rósa");
  await expect(page.getByRole("option", { name: /^Rosa/ })).toBeVisible();
  await colors.press("Enter");
  await colors.fill(newColor);
  await expect(
    page.getByRole("option", { name: es["catalog.tags.create"]!.replace("{{name}}", newColor) }),
  ).toBeVisible();
  await colors.press("Enter");
  await expect(
    page.getByRole("button", { name: es["catalog.tags.remove"]!.replace("{{name}}", "Rosa") }),
  ).toBeVisible();

  // La foto se elige antes de guardar y se sube sola después
  await page.locator("input[type=file]").setInputFiles(FOTO);
  await expect(page.getByText(es["catalog.upload.waiting"]!)).toBeVisible();
  await page.getByRole("button", { name: es["catalog.item.create"] }).click();
  await expect(page).toHaveURL(/\/catalog\/items\/[0-9a-f-]{36}$/);

  const tile = page.getByTestId("photo-tile");
  await expect(tile).toHaveAttribute("data-status", "ready", { timeout: 60_000 });
  await expect(tile.getByText(es["catalog.images.cover"]!)).toBeVisible();
  await expect(tile.locator("img")).toHaveJSProperty("complete", true);
  await expect(page.getByLabel(es["catalog.item.rental_price"]!)).toHaveValue("7.50");
  await expect(
    page.getByRole("button", { name: es["catalog.tags.remove"]!.replace("{{name}}", newColor) }),
  ).toBeVisible();

  // En el listado: con su portada
  await page.goto(`${slug}/catalog?q=${encodeURIComponent(name)}`);
  const card = page.getByTestId("item-card").filter({ hasText: name });
  await expect(card).toBeVisible();
  await expect(card.locator("img")).toBeVisible();
  expect(await card.locator("img").evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
});

test("buscar y filtrar por etiqueta (en la URL)", async ({ page }) => {
  desktopOnly();
  const slug = await asOwner(page);
  await page.goto(`${slug}/catalog`);
  await page.getByRole("searchbox", { name: es["catalog.items.search"] }).fill("esfera");
  await expect(page).toHaveURL(/\?q=esfera$/);
  await expect(page.getByTestId("item-card").filter({ hasText: "Esfera metálica rosa 40 cm" })).toBeVisible();
  await expect(page.getByTestId("item-card").filter({ hasText: "Arco" })).toHaveCount(0);

  await page.getByRole("button", { name: es["catalog.filters.title"] }).click();
  const color = page.getByRole("combobox", { name: es["catalog.tags.kind.color"] });
  await color.fill("dorado");
  await page.getByRole("option", { name: /^Dorado/ }).click();
  await expect(page).toHaveURL(/tags=/);
  await expect(page.getByTestId("item-card")).toHaveCount(1);
  await expect(page.getByTestId("item-card")).toContainText("Esfera metálica dorada 40 cm");

  // El link se puede compartir: recargando, mismo resultado
  await page.reload();
  await expect(page.getByTestId("item-card")).toHaveCount(1);
  // Atrás: vuelve a la búsqueda sin la etiqueta
  await page.goBack();
  await expect(page).toHaveURL(/\?q=esfera$/);
  await expect(page.getByTestId("item-card").filter({ hasText: "Esfera metálica rosa 40 cm" })).toBeVisible();
});

test("edición en lote: cambiar la categoría de 2 elementos", async ({ page }) => {
  desktopOnly();
  const slug = await asOwner(page);
  await page.goto(`${slug}/catalog?q=alfombra`);
  await expect(page.getByTestId("item-card")).toHaveCount(2);
  await page.getByRole("button", { name: es["catalog.bulk.select"] }).click();
  await page.getByLabel(plural("catalog.bulk.select_page", 2)).check();
  const bar = page.getByRole("region", { name: es["catalog.bulk.bar"] });
  await expect(bar).toContainText(plural("catalog.bulk.selected", 2));
  await bar.getByRole("button", { name: es["catalog.bulk.action.category"] }).click();

  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: plural("catalog.bulk.title.category", 2) })).toBeVisible();
  await dialog.getByRole("combobox", { name: es["catalog.item.category"] }).click();
  await page.getByRole("option", { name: "Mobiliario" }).click();
  await dialog.getByRole("button", { name: plural("catalog.bulk.apply", 2) }).click();
  await expect(page.getByText(plural("catalog.bulk.done", 2))).toBeVisible();

  await page.getByRole("button", { name: es["catalog.view.table"] }).click();
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(2);
  for (const row of await rows.all()) await expect(row).toContainText("Mobiliario");
});

test("armar un pack con 2 elementos", async ({ page }) => {
  desktopOnly();
  const slug = await asOwner(page);
  const name = `Pack e2e ${unique("pack")}`;
  await page.goto(`${slug}/catalog/packs`);
  await page.getByRole("link", { name: es["catalog.packs.new"] }).click();
  await page.getByLabel(es["catalog.pack.name"]!, { exact: true }).fill(name);
  await page.getByLabel(es["catalog.pack.price"]!).fill("20");

  for (const [query, item] of [
    ["ESF-R40", "Esfera metálica rosa 40 cm"],
    ["CIL-001", null],
  ] as const) {
    await page.getByRole("button", { name: es["catalog.pack.add_item"] }).click();
    await page.getByPlaceholder(es["catalog.picker.search"]!).fill(query);
    const option = page.getByRole("option").first();
    if (item) await expect(option).toContainText(item);
    await option.click();
  }
  await expect(page.getByTestId("pack-line")).toHaveCount(2);
  await page.getByRole("button", { name: /^Uno más de Esfera metálica rosa 40 cm$/ }).click();
  // 2 × $6.00 + cilindro: la referencia se ve antes de guardar
  await expect(page.getByTestId("pack-sum")).toContainText(es["catalog.pack.sum"]!.split("{{")[0]!);

  await page.getByRole("button", { name: es["catalog.pack.create"] }).click();
  await expect(page).toHaveURL(/\/catalog\/packs\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name })).toBeVisible();
  await expect(page.getByTestId("pack-line")).toHaveCount(2);
  await expect(
    page.getByLabel(es["catalog.pack.quantity_of"]!.replace("{{name}}", "Esfera metálica rosa 40 cm")),
  ).toHaveValue("2");
});

test("unir dos etiquetas", async ({ page }) => {
  desktopOnly();
  const slug = await asOwner(page);
  const keep = `Fucsia ${unique("u")}`;
  const drop = `Fuxia ${unique("u")}`;
  // Un elemento con las dos (por la API, con la sesión del navegador)
  const r = await page.request.post(`/api/tenants/${slug}/catalog/items`, {
    headers: { Origin: "http://localhost:4173" },
    data: { name: `Con dos fucsias ${unique("u")}`, rental_price: "1.00", tags: { colors: [keep, drop] } },
  });
  expect(r.ok()).toBeTruthy();

  await page.goto(`${slug}/catalog/tags`);
  await page.getByRole("tab", { name: es["catalog.tags.kind.color"] }).click();
  await page.getByRole("searchbox", { name: es["catalog.tags.search"] }).fill(unique("u"));
  await expect(page.getByTestId("tag-row")).toHaveCount(2);
  await page.getByRole("button", { name: es["catalog.tags.merge"]!.replace("{{name}}", drop) }).click();
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByRole("heading", { name: es["catalog.tags.merge_title"]!.replace("{{name}}", drop) }),
  ).toBeVisible();
  await expect(dialog).toContainText(
    es["catalog.tags.merge_moves"]!.replace("{{items}}", "1").replace("{{packs}}", "0"),
  );
  await dialog.getByRole("combobox", { name: es["catalog.tags.merge_into"] }).click();
  await page.getByPlaceholder(es["catalog.tags.search"]!).last().fill("Fucsia");
  await page.getByRole("option", { name: new RegExp(`^${keep}`) }).click();
  await dialog.getByRole("button", { name: es["catalog.tags.merge_confirm"] }).click();

  await expect(page.getByTestId("tag-row")).toHaveCount(1);
  await expect(page.getByTestId("tag-row")).toContainText(keep);
});

test("un seller ve el catálogo sin botones de edición", async ({ page }) => {
  desktopOnly();
  const s = state();
  const slug = s.tenants[0]!.slug;
  await login(page, s.seller.email, s.password);
  await page.goto(`${slug}/catalog`);
  await openNav(page);
  await expect(page.getByTestId("item-card").first()).toBeVisible();
  await expect(page.getByRole("link", { name: es["catalog.items.new"] })).toHaveCount(0);
  await expect(page.getByRole("button", { name: es["catalog.bulk.select"] })).toHaveCount(0);

  await page.getByTestId("item-card").filter({ hasText: "Esfera metálica rosa 40 cm" }).click();
  await expect(page.getByRole("heading", { name: "Esfera metálica rosa 40 cm" })).toBeVisible();
  await expect(page.getByLabel(es["catalog.item.name"]!, { exact: true })).toHaveAttribute("readonly", "");
  await expect(page.getByRole("button", { name: es["common.save"] })).toHaveCount(0);
  await expect(page.getByRole("button", { name: es["catalog.images.add"] })).toHaveCount(0);

  await page.goto(`${slug}/catalog/items/new`);
  await expect(page).toHaveURL(new RegExp(`/console/${slug}/catalog$`));
  await page.goto(`${slug}/catalog/packs`);
  await expect(page.getByRole("link", { name: es["catalog.packs.new"] })).toHaveCount(0);
});
