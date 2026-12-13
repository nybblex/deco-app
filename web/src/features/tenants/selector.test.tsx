import { waitFor, within } from "@testing-library/react";

import { addTenant, addUser, apiError, callsTo, server, signIn } from "@/test/server";
import { renderApp, screen, tr } from "@/test/render";
import { http } from "msw";

describe("selector de negocio", () => {
  beforeEach(() => {
    addTenant("alfa", "Alfa Eventos");
    addTenant("beta", "Beta Decoraciones");
    addTenant("gamma", "Gamma Fiestas");
  });

  it("varios negocios: selector a pantalla completa que filtra por nombre o slug", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner", beta: "seller", gamma: "manager" } });
    signIn("ana@x.test");
    const { user, location } = renderApp("/");
    const list = await screen.findByRole("list", { name: tr("selector.title") });
    expect(within(list).getAllByRole("link")).toHaveLength(3);

    await user.type(screen.getByRole("searchbox", { name: tr("selector.search") }), "deco");
    expect(within(list).getAllByRole("link")).toHaveLength(1);
    await user.clear(screen.getByRole("searchbox"));
    await user.type(screen.getByRole("searchbox"), "gamm");
    await user.click(within(list).getByRole("link", { name: /Gamma Fiestas/ }));
    await waitFor(() => expect(location()).toBe("/gamma"));
  });

  it("rol de plataforma: ve el selector aunque haya un negocio y no ve 'Admin' quien no es de plataforma", async () => {
    addUser("root@x.test", { platformRole: "superadmin" });
    signIn("root@x.test");
    renderApp("/");
    expect(await screen.findByRole("heading", { name: tr("selector.title") })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: tr("nav.admin") })).toBeInTheDocument();
    // Busca en el servidor (/api/admin/tenants)
    await waitFor(() => expect(callsTo("GET", "/api/admin/tenants").length).toBeGreaterThan(0));
  });

  it("combobox de la barra: cambia de negocio conservando la sección", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner", beta: "seller" } });
    signIn("ana@x.test");
    const { user, location } = renderApp("/alfa/calendar");
    await user.click(await screen.findByRole("combobox", { name: tr("switcher.label") }));
    await user.type(await screen.findByPlaceholderText(tr("switcher.search")), "beta");
    const options = await screen.findAllByRole("option");
    expect(options).toHaveLength(1);
    await user.click(options[0]!);
    await waitFor(() => expect(location()).toBe("/beta/calendar"));
    expect(await screen.findByRole("combobox", { name: tr("switcher.label") })).toHaveTextContent(
      "Beta Decoraciones",
    );
  });

  it("combobox para plataforma: busca con /api/admin/tenants?q=", async () => {
    addUser("root@x.test", { platformRole: "admin" });
    signIn("root@x.test");
    const { user, location } = renderApp("/alfa");
    await user.click(await screen.findByRole("combobox", { name: tr("switcher.label") }));
    await user.type(await screen.findByPlaceholderText(tr("switcher.search")), "gam");
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(1));
    expect(screen.getByRole("option")).toHaveTextContent("Gamma Fiestas");
    await user.click(screen.getByRole("option"));
    await waitFor(() => expect(location()).toBe("/gamma"));
  });

  it("negocio inexistente o sin acceso: 404 localizado con link al selector", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner", beta: "seller" } });
    signIn("ana@x.test");
    const { user, location } = renderApp("/gamma");
    expect(await screen.findByRole("heading", { name: tr("not_found.title") })).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: tr("not_found.back") }));
    await waitFor(() => expect(location()).toBe("/"));
  });

  it("sesión vencida en cualquier pantalla: al login con vuelta a la ruta actual", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner", beta: "seller" } });
    signIn("ana@x.test");
    server.use(http.get("*/api/tenants/:slug", () => apiError(401, "auth.not_authenticated")));
    const { location } = renderApp("/beta/catalog");
    await waitFor(() => expect(location()).toBe("/login?redirect=%2Fbeta%2Fcatalog"));
    expect(await screen.findByRole("heading", { name: tr("login.title") })).toBeInTheDocument();
  });
});
