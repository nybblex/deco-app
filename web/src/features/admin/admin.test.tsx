import { waitFor, within } from "@testing-library/react";

import { addTenant, addUser, signIn } from "@/test/server";
import { renderApp, screen, tr } from "@/test/render";

describe("admin", () => {
  beforeEach(() => {
    addTenant("alfa", "Alfa Eventos");
    addTenant("beta", "Beta Decoraciones");
  });

  it("sin rol de plataforma: /admin redirige y no aparece el ítem Admin", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner" } });
    signIn("ana@x.test");
    const { location } = renderApp("/admin/users");
    await waitFor(() => expect(location()).toBe("/alfa"));
    expect(await screen.findByRole("heading", { name: "Alfa Eventos" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: tr("nav.admin") })).not.toBeInTheDocument();
  });

  it("/admin va a Negocios; admin no ve Auditoría ni las acciones de superadmin", async () => {
    addUser("adm@x.test", { platformRole: "admin" });
    signIn("adm@x.test");
    const { user, location } = renderApp("/admin");
    await waitFor(() => expect(location()).toBe("/admin/businesses"));
    const nav = await screen.findByRole("navigation", { name: tr("admin.title") });
    expect(within(nav).getByRole("link", { name: tr("admin.businesses") })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: tr("admin.users") })).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: tr("admin.audit") })).not.toBeInTheDocument();

    // Detalle de un negocio: editar sí; suspender/borrar no
    const table = await screen.findByRole("table");
    await user.click(within(table).getByRole("link", { name: "Alfa Eventos" }));
    await waitFor(() => expect(location()).toMatch(/^\/admin\/businesses\/.+/));
    expect(await screen.findByRole("button", { name: tr("common.save") })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: tr("businesses.suspend") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: tr("businesses.delete") })).not.toBeInTheDocument();

    // Usuarios: "Nuevo broker" sí, "Nuevo usuario de plataforma" no
    await user.click(within(nav).getByRole("link", { name: tr("admin.users") }));
    expect(await screen.findByRole("button", { name: tr("users.new_broker") })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: tr("users.new_platform_user") })).not.toBeInTheDocument();

    // Auditoría por URL: vuelve a Negocios
    const again = renderApp("/admin/audit");
    await waitFor(() => expect(again.location()).toBe("/admin/businesses"));
  });

  it("superadmin ve Auditoría y las acciones de superadmin", async () => {
    addUser("root@x.test", { platformRole: "superadmin" });
    signIn("root@x.test");
    const { user } = renderApp("/admin/businesses");
    const nav = await screen.findByRole("navigation", { name: tr("admin.title") });
    expect(within(nav).getByRole("link", { name: tr("admin.audit") })).toBeInTheDocument();
    await user.click(within(await screen.findByRole("table")).getByRole("link", { name: "Alfa Eventos" }));
    expect(await screen.findByRole("button", { name: tr("businesses.suspend") })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: tr("businesses.delete") })).toBeInTheDocument();
    await user.click(within(nav).getByRole("link", { name: tr("admin.users") }));
    expect(await screen.findByRole("button", { name: tr("users.new_platform_user") })).toBeInTheDocument();
  });

  it("selector de negocio en admin: elegir uno lleva a /console/{slug}", async () => {
    addUser("adm@x.test", { platformRole: "admin" });
    signIn("adm@x.test");
    const { user, location } = renderApp("/admin/businesses");
    await user.click(await screen.findByRole("button", { name: tr("admin.go_to_business") }));
    await user.type(await screen.findByPlaceholderText(tr("switcher.search")), "beta");
    const listbox = await screen.findByRole("listbox");
    await waitFor(() => expect(within(listbox).getAllByRole("option")).toHaveLength(1));
    await user.click(within(listbox).getByRole("option"));
    await waitFor(() => expect(location()).toBe("/beta"));
  });
});
