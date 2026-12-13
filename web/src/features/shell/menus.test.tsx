import { waitFor, within } from "@testing-library/react";

import { addTenant, addUser, signIn } from "@/test/server";
import { renderApp, screen, tr } from "@/test/render";

async function navFor(role: string, opts: { platform?: boolean } = {}) {
  addTenant("alfa", "Alfa Eventos");
  addTenant("beta", "Beta");
  if (opts.platform) addUser("u@x.test", { platformRole: role });
  else addUser("u@x.test", { tenants: { alfa: role } });
  signIn("u@x.test");
  renderApp("/alfa");
  await screen.findByRole("heading", { name: "Alfa Eventos" });
  return within(screen.getAllByRole("navigation", { name: tr("nav.label") })[0]!);
}

describe("menú del negocio según el rol", () => {
  it.each([
    ["owner", true, true],
    ["broker", true, true],
    ["manager", true, true],
    ["seller", false, false],
    ["logistics", false, false],
  ])("%s: Equipo=%s, Configuración=%s, sin Admin", async (role, team, settings) => {
    const nav = await navFor(role);
    expect(nav.queryByRole("link", { name: tr("nav.team") }) !== null).toBe(team);
    expect(nav.queryByRole("link", { name: tr("nav.settings") }) !== null).toBe(settings);
    expect(nav.queryByRole("link", { name: tr("nav.admin") })).not.toBeInTheDocument();
    // Reservas para todos, arriba del catálogo
    const links = nav.getAllByRole("link").map((l) => l.textContent);
    expect(links.indexOf(tr("nav.bookings_list"))).toBeLessThan(links.indexOf(tr("nav.catalog_items")));
    expect(nav.getByRole("link", { name: tr("nav.bookings_calendar") })).toBeInTheDocument();
    // Todos los ítems llevan ícono (también los "Próximamente")
    for (const item of nav.queryAllByText((_, el) => el?.getAttribute("aria-disabled") === "true")) {
      expect(item.querySelector("svg")).not.toBeNull();
    }
  });

  it("rol de plataforma: Equipo, Configuración y Admin", async () => {
    const nav = await navFor("admin", { platform: true });
    expect(nav.getByRole("link", { name: tr("nav.team") })).toBeInTheDocument();
    expect(nav.getByRole("link", { name: tr("nav.settings") })).toBeInTheDocument();
    expect(nav.getByRole("link", { name: tr("nav.admin") })).toBeInTheDocument();
  });
});

describe("selector de negocio de la barra", () => {
  it("un solo negocio y sin rol de plataforma: nombre fijo, sin desplegable", async () => {
    addTenant("alfa", "Alfa Eventos");
    addUser("u@x.test", { tenants: { alfa: "owner" } });
    signIn("u@x.test");
    renderApp("/alfa");
    expect(await screen.findByTestId("tenant-name")).toHaveTextContent("Alfa Eventos");
    expect(screen.queryByRole("combobox", { name: tr("switcher.label") })).not.toBeInTheDocument();
  });

  it("dos o más negocios: combobox", async () => {
    addTenant("alfa", "Alfa Eventos");
    addTenant("beta", "Beta");
    addUser("u@x.test", { tenants: { alfa: "owner", beta: "seller" } });
    signIn("u@x.test");
    renderApp("/alfa");
    expect(await screen.findByRole("combobox", { name: tr("switcher.label") })).toHaveTextContent(
      "Alfa Eventos",
    );
    expect(screen.queryByTestId("tenant-name")).not.toBeInTheDocument();
  });

  it("rol de plataforma con un solo negocio: combobox igual", async () => {
    addTenant("alfa", "Alfa Eventos");
    addUser("root@x.test", { platformRole: "superadmin" });
    signIn("root@x.test");
    const { location } = renderApp("/alfa");
    await waitFor(() => expect(location()).toBe("/alfa"));
    expect(await screen.findByRole("combobox", { name: tr("switcher.label") })).toBeInTheDocument();
  });
});
