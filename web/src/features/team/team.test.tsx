import { waitFor, within } from "@testing-library/react";

import type { Member } from "@/api/client";
import { addTenant, addUser, callsTo, db, signIn } from "@/test/server";
import { renderApp, screen, tr } from "@/test/render";

const member = (id: string, name: string, role: string, status = "active"): Member => ({
  membership_id: id,
  user_id: `u-${id}`,
  name,
  email: `${id}@x.test`,
  role,
  status,
  created_at: "2026-12-01T10:00:00Z",
});

async function openInvite(role: string) {
  addTenant("alfa", "Alfa Eventos");
  addUser("yo@x.test", { tenants: { alfa: role } });
  signIn("yo@x.test");
  db.members.set("alfa", [member("b1", "Bruno Broker", "broker"), member("s1", "Sela Seller", "seller")]);
  const app = renderApp("/alfa/team");
  await app.user.click(await screen.findByRole("button", { name: tr("team.invite") }));
  const dialog = await screen.findByRole("dialog");
  const options = within(within(dialog).getByLabelText(tr("team.role"))).getAllByRole("option");
  return { ...app, dialog, roles: options.map((o) => (o as HTMLOptionElement).value) };
}

describe("equipo", () => {
  it("owner puede invitar owner, manager, seller y logistics (nunca broker)", async () => {
    const { roles } = await openInvite("owner");
    expect(roles).toEqual(["owner", "manager", "seller", "logistics"]);
  });

  it("manager no puede invitar owner", async () => {
    const { roles } = await openInvite("manager");
    expect(roles).toEqual(["manager", "seller", "logistics"]);
  });

  it("invitar abre el diálogo de link", async () => {
    const { user, dialog } = await openInvite("owner");
    await user.type(within(dialog).getByLabelText(tr("team.email")), "nueva@x.test");
    await user.click(within(dialog).getByRole("button", { name: tr("team.invite_submit") }));
    expect(await screen.findByRole("heading", { name: tr("link.title.invitation") })).toBeInTheDocument();
    expect(screen.getByDisplayValue("http://localhost/console/invite/tok-nuevo")).toBeInTheDocument();
    expect(callsTo("POST", "/api/tenants/alfa/invitations")[0]!.body).toEqual({
      email: "nueva@x.test",
      role: "seller",
    });
  });

  it("el broker aparece identificado y sin acciones; un manager solo pasa seller ↔ logistics", async () => {
    addTenant("alfa", "Alfa Eventos");
    addUser("yo@x.test", { tenants: { alfa: "manager" } });
    signIn("yo@x.test");
    db.members.set("alfa", [
      member("b1", "Bruno Broker", "broker"),
      member("o1", "Olga Owner", "owner"),
      member("s1", "Sela Seller", "seller"),
    ]);
    renderApp("/alfa/team");
    const broker = (await screen.findByText("Bruno Broker")).closest("li")!;
    expect(within(broker).getByText(tr("team.broker_managed"))).toBeInTheDocument();
    expect(within(broker).queryByRole("combobox")).not.toBeInTheDocument();
    const owner = screen.getByText("Olga Owner").closest("li")!;
    expect(within(owner).queryByRole("combobox")).not.toBeInTheDocument();
    const seller = screen.getByText("Sela Seller").closest("li")!;
    const select = within(seller).getByRole("combobox", {
      name: tr("team.role_of", { name: "Sela Seller" }),
    });
    expect(
      within(select)
        .getAllByRole("option")
        .map((o) => (o as HTMLOptionElement).value),
    ).toEqual(["seller", "logistics"]);
  });

  it("seller que entra por URL: sin acceso y sin pedir miembros", async () => {
    addTenant("alfa", "Alfa Eventos");
    addUser("yo@x.test", { tenants: { alfa: "seller" } });
    signIn("yo@x.test");
    renderApp("/alfa/team");
    expect(await screen.findByText(tr("errors.no_access"))).toBeInTheDocument();
    await waitFor(() => expect(callsTo("GET", "/api/tenants/alfa/members")).toHaveLength(0));
  });
});
