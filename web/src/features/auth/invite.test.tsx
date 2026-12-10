import { waitFor } from "@testing-library/react";

import { addTenant, addUser, callsTo, db, signIn } from "@/test/server";
import { renderApp, screen, tr } from "@/test/render";

describe("aceptar invitación", () => {
  beforeEach(() => addTenant("alfa", "Alfa Eventos"));

  it("sin contraseña previa: pide nombre y contraseña (con confirmación) y entra al negocio", async () => {
    db.invitations.set("tok-nuevo", {
      tenant: { name: "Alfa Eventos", slug: "alfa" },
      role: "seller",
      email: "sela@x.test",
      needs_password: true,
    });
    const { user, location } = renderApp("/invite/tok-nuevo");
    expect(
      await screen.findByText(tr("invite.description", { tenant: "Alfa Eventos", role: tr("roles.seller") })),
    ).toBeInTheDocument();
    expect(screen.getByText("sela@x.test")).toBeInTheDocument();

    await user.type(screen.getByLabelText(tr("invite.name")), "Sela");
    await user.type(screen.getByLabelText(tr("password.new")), "corta");
    await user.click(screen.getByRole("button", { name: tr("invite.accept") }));
    expect(screen.getByText(tr("password.too_short", { min: "12" }))).toBeInTheDocument();

    await user.clear(screen.getByLabelText(tr("password.new")));
    await user.type(screen.getByLabelText(tr("password.new")), "una-clave-larga-1");
    await user.type(screen.getByLabelText(tr("password.confirm")), "otra-clave-larga-2");
    await user.click(screen.getByRole("button", { name: tr("invite.accept") }));
    expect(screen.getByText(tr("password.mismatch"))).toBeInTheDocument();
    expect(callsTo("POST", "/api/auth/invitations/tok-nuevo/accept")).toHaveLength(0);

    await user.clear(screen.getByLabelText(tr("password.confirm")));
    await user.type(screen.getByLabelText(tr("password.confirm")), "una-clave-larga-1");
    await user.click(screen.getByRole("button", { name: tr("invite.accept") }));
    await waitFor(() => expect(location()).toBe("/alfa"));
    expect(callsTo("POST", "/api/auth/invitations/tok-nuevo/accept")[0]!.body).toEqual({
      name: "Sela",
      password: "una-clave-larga-1",
    });
  });

  it("con contraseña previa: pide iniciar sesión como ese usuario y después aceptar", async () => {
    addTenant("beta", "Beta");
    addUser("owner@x.test", { tenants: { beta: "owner" } });
    db.invitations.set("tok-existente", {
      tenant: { name: "Alfa Eventos", slug: "alfa" },
      role: "manager",
      email: "owner@x.test",
      needs_password: false,
    });
    const { user, location } = renderApp("/invite/tok-existente");
    await user.click(await screen.findByRole("link", { name: tr("invite.login") }));
    await waitFor(() => expect(location()).toMatch(/^\/login\?/));
    expect(screen.getByLabelText(tr("login.email"))).toHaveValue("owner@x.test");

    await user.type(screen.getByLabelText(tr("login.password")), "una-clave-de-prueba");
    await user.click(screen.getByRole("button", { name: tr("login.submit") }));
    await waitFor(() => expect(location()).toBe("/invite/tok-existente"));

    await user.click(await screen.findByRole("button", { name: tr("invite.accept") }));
    await waitFor(() => expect(location()).toBe("/alfa"));
    expect(callsTo("POST", "/api/auth/invitations/tok-existente/accept")[0]!.body).toEqual({});
  });

  it("con sesión de otro usuario: ofrece cambiar de cuenta", async () => {
    addUser("otro@x.test", { tenants: { alfa: "seller" } });
    signIn("otro@x.test");
    db.invitations.set("tok", {
      tenant: { name: "Alfa Eventos", slug: "alfa" },
      role: "manager",
      email: "owner@x.test",
      needs_password: false,
    });
    const { user } = renderApp("/invite/tok");
    await user.click(await screen.findByRole("button", { name: tr("invite.switch_account") }));
    expect(await screen.findByRole("link", { name: tr("invite.login") })).toBeInTheDocument();
  });

  it("invitación inválida: mensaje localizado", async () => {
    renderApp("/invite/no-existe");
    expect(await screen.findByText(tr("invite.invalid"))).toBeInTheDocument();
  });
});

describe("activar cuenta / resetear contraseña", () => {
  it("activa la cuenta y entra", async () => {
    addTenant("alfa", "Alfa Eventos");
    addTenant("beta", "Beta");
    addUser("bro@x.test", { name: "Bro", tenants: { alfa: "broker", beta: "broker" } });
    db.accountTokens.set("act", { email: "bro@x.test", name: "Bro", purpose: "activate" });
    const { user, location } = renderApp("/account/act");
    expect(await screen.findByText("bro@x.test")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: tr("account.title_activate") })).toBeInTheDocument();
    await user.type(screen.getByLabelText(tr("password.new")), "clave-del-broker");
    await user.type(screen.getByLabelText(tr("password.confirm")), "clave-del-broker");
    await user.click(screen.getByRole("button", { name: tr("account.submit_activate") }));
    await waitFor(() => expect(location()).toBe("/"));
    expect(await screen.findByRole("heading", { name: tr("selector.title") })).toBeInTheDocument();
  });

  it("link inválido", async () => {
    renderApp("/account/no-existe");
    expect(await screen.findByText(tr("account.invalid"))).toBeInTheDocument();
  });
});
