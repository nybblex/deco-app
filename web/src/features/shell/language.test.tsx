import { waitFor } from "@testing-library/react";

import en from "@/locales/en.json";
import { addTenant, addUser, callsTo, signIn } from "@/test/server";
import { renderApp, screen, tr } from "@/test/render";

describe("idioma", () => {
  beforeEach(() => addTenant("alfa", "Alfa Eventos"));

  it("cambiar a inglés desde el menú de usuario: PATCH /me y la UI cambia al instante", async () => {
    addUser("ana@x.test", { name: "Ana", tenants: { alfa: "owner" } });
    signIn("ana@x.test");
    const { user } = renderApp("/alfa");
    expect(await screen.findByText(tr("tenant_home.card_title"))).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: tr("user_menu.open") }));
    expect(await screen.findByTestId("user-role")).toHaveTextContent(
      tr("user_menu.role", { role: tr("roles.owner") }),
    );
    await user.click(screen.getByRole("menuitemradio", { name: "English" }));

    expect(await screen.findByText(en["tenant_home.card_title"])).toBeInTheDocument();
    await waitFor(() => expect(callsTo("PATCH", "/api/auth/me")).toHaveLength(1));
    expect(callsTo("PATCH", "/api/auth/me")[0]!.body).toEqual({ locale: "en" });
    expect(document.documentElement.lang).toBe("en");
  });

  it("con sesión, usa el idioma del usuario", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner" }, locale: "en" });
    signIn("ana@x.test");
    renderApp("/alfa");
    expect(await screen.findByText(en["tenant_home.card_title"])).toBeInTheDocument();
  });

  it("el menú muestra 'vía rol de plataforma' cuando corresponde", async () => {
    addUser("root@x.test", { platformRole: "admin" });
    signIn("root@x.test");
    const { user } = renderApp("/alfa");
    await user.click(await screen.findByRole("button", { name: tr("user_menu.open") }));
    expect(await screen.findByTestId("user-role")).toHaveTextContent(
      tr("user_menu.role_via_platform", { role: tr("roles.admin") }),
    );
  });
});
