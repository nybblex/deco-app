import { waitFor } from "@testing-library/react";

import { addTenant, addUser, signIn } from "@/test/server";
import { renderApp, screen, tr } from "@/test/render";

describe("guard de admin", () => {
  beforeEach(() => {
    addTenant("alfa", "Alfa Eventos");
  });

  it("sin rol de plataforma: /admin redirige y no aparece el ítem Admin", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner" } });
    signIn("ana@x.test");
    const { location } = renderApp("/admin");
    await waitFor(() => expect(location()).toBe("/alfa"));
    expect(await screen.findByRole("heading", { name: "Alfa Eventos" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: tr("nav.admin") })).not.toBeInTheDocument();
  });

  it("con rol de plataforma: ve el layout de admin y el ítem en la navegación", async () => {
    addUser("root@x.test", { platformRole: "superadmin" });
    signIn("root@x.test");
    const { user, location } = renderApp("/alfa");
    const adminLinks = await screen.findAllByRole("link", { name: tr("nav.admin") });
    await user.click(adminLinks[0]!);
    await waitFor(() => expect(location()).toBe("/admin"));
    expect(screen.getByText(tr("admin.title"))).toBeInTheDocument();
    expect(screen.getByRole("button", { name: tr("admin.businesses") })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: tr("admin.users") })).toBeInTheDocument();
  });
});
