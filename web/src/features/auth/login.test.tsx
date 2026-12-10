import { waitFor } from "@testing-library/react";

import { addTenant, addUser, signIn } from "@/test/server";
import { renderApp, screen, tr } from "@/test/render";

async function fillLogin(
  user: ReturnType<typeof renderApp>["user"],
  email: string,
  password = "una-clave-de-prueba",
) {
  await user.type(await screen.findByLabelText(tr("login.email")), email);
  await user.type(screen.getByLabelText(tr("login.password")), password);
  await user.click(screen.getByRole("button", { name: tr("login.submit") }));
}

describe("login", () => {
  beforeEach(() => {
    addTenant("alfa", "Alfa Eventos");
    addTenant("beta", "Beta Decoraciones");
  });

  it("ok: con un solo negocio entra directo a ese negocio", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner" } });
    const { user, location } = renderApp("/login");
    await fillLogin(user, "ana@x.test");
    await waitFor(() => expect(location()).toBe("/alfa"));
    expect(await screen.findByRole("heading", { name: "Alfa Eventos" })).toBeInTheDocument();
  });

  it("error: muestra el mensaje localizado del backend", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner" } });
    const { user, location } = renderApp("/login");
    await fillLogin(user, "ana@x.test", "otra-clave-mal");
    expect(await screen.findByRole("alert")).toHaveTextContent("El correo o la contraseña no son correctos.");
    expect(location()).toBe("/login");
  });

  it("con ?tenant= y acceso, entra a ese negocio", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner", beta: "seller" } });
    const { user, location } = renderApp("/login?tenant=beta");
    expect(await screen.findByText(tr("login.description_tenant", { tenant: "beta" }))).toBeInTheDocument();
    await fillLogin(user, "ana@x.test");
    await waitFor(() => expect(location()).toBe("/beta"));
  });

  it("con ?tenant= sin acceso, va al selector", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner", beta: "seller" } });
    addTenant("gamma", "Gamma");
    const { user, location } = renderApp("/login?tenant=gamma");
    await fillLogin(user, "ana@x.test");
    await waitFor(() => expect(location()).toBe("/"));
    expect(await screen.findByRole("heading", { name: tr("selector.title") })).toBeInTheDocument();
  });

  it("con ?redirect= vuelve a esa ruta", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner", beta: "seller" } });
    const { user, location } = renderApp("/login?redirect=%2Fbeta%2Fcatalog");
    await fillLogin(user, "ana@x.test");
    await waitFor(() => expect(location()).toBe("/beta/catalog"));
  });

  it("si ya hay sesión, el login redirige", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner" } });
    signIn("ana@x.test");
    const { location } = renderApp("/login?tenant=alfa");
    await waitFor(() => expect(location()).toBe("/alfa"));
  });

  it("sin sesión, una ruta protegida manda al login con vuelta", async () => {
    addUser("ana@x.test", { tenants: { alfa: "owner", beta: "seller" } });
    const { user, location } = renderApp("/beta");
    await waitFor(() => expect(location()).toBe("/login?redirect=%2Fbeta"));
    await fillLogin(user, "ana@x.test");
    await waitFor(() => expect(location()).toBe("/beta"));
  });
});
