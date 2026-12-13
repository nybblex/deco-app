import { waitFor, within } from "@testing-library/react";

import { bk, installBookingsApi, makeBooking } from "@/test/bookings";
import { renderApp, screen, tr } from "@/test/render";
import { addTenant, addUser, callsTo, signIn } from "@/test/server";

const as = (role: string) => {
  addTenant("alfa", "Alfa Eventos");
  addUser("yo@x.test", { tenants: { alfa: role } });
  signIn("yo@x.test");
  installBookingsApi();
};

const ARCO = { item_id: "aaaaaaaa-0000-4000-8000-000000000099", code: "ARC-001", name: "Arco dorado" };
const shortage = { ...ARCO, needed: 2, stock: 3, reserved: 2, available: 1 };
const transitions = (id: string) =>
  callsTo("POST", `/api/tenants/alfa/bookings/${id}/transition`).map((c) => c.body);

async function openActions(user: ReturnType<typeof renderApp>["user"]) {
  await user.click(await screen.findByRole("button", { name: tr("bookings.actions.more") }));
}

describe("ficha: confirmar", () => {
  it("desde un borrador hace las dos transiciones en un solo clic", async () => {
    as("seller");
    const b = makeBooking();
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    expect(await screen.findByRole("heading", { name: "R-0012 · Quince de Valeria" })).toBeInTheDocument();
    await openActions(user);
    await user.click(await screen.findByRole("menuitem", { name: tr("bookings.actions.confirm") }));
    await waitFor(() =>
      expect(transitions(b.id)).toEqual([
        { to: "quoted", force: false },
        { to: "confirmed", force: false },
      ]),
    );
    expect(await screen.findByText(tr("bookings.done.confirm"))).toBeInTheDocument();
    expect(bk.bookings.get(b.id)?.status).toBe("confirmed");
  });

  it("409 por stock: el detalle por elemento y quién lo ocupa; MANAGE puede confirmar igual", async () => {
    as("owner");
    bk.shortages = [shortage];
    const b = makeBooking({ status: "quoted" });
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    await user.click(await screen.findByRole("button", { name: tr("bookings.actions.confirm") }));
    const dialog = await screen.findByRole("dialog", { name: tr("bookings.stock.title") });
    expect(within(dialog).getByText("Arco dorado")).toBeInTheDocument();
    expect(
      within(dialog).getByText(tr("bookings.stock.line", { needed: "2", available: "1", stock: "3" })),
    ).toBeInTheDocument();
    // La reserva que lo ocupa, con link
    expect(await within(dialog).findByRole("link", { name: "R-0008" })).toBeInTheDocument();
    expect(within(dialog).getByText(tr("bookings.stock.force_explain"))).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: tr("bookings.stock.force") }));
    await waitFor(() => expect(transitions(b.id).at(-1)).toEqual({ to: "confirmed", force: true }));
    expect(await screen.findByTestId("overbooking")).toBeInTheDocument();
  });

  it('409 sin MANAGE: el mismo detalle, pero sin "Confirmar igual"', async () => {
    as("seller");
    bk.shortages = [shortage];
    const b = makeBooking({ status: "quoted" });
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    await user.click(await screen.findByRole("button", { name: tr("bookings.actions.confirm") }));
    const dialog = await screen.findByRole("dialog", { name: tr("bookings.stock.title") });
    expect(within(dialog).getByText(tr("bookings.stock.ask_manager"))).toBeInTheDocument();
    expect(
      within(dialog).queryByRole("button", { name: tr("bookings.stock.force") }),
    ).not.toBeInTheDocument();
    expect(transitions(b.id)).toEqual([{ to: "confirmed", force: false }]);
  });

  it("logistics ve la ficha en solo lectura, sin acciones", async () => {
    as("logistics");
    const b = makeBooking({ status: "confirmed" });
    renderApp(`/alfa/bookings/${b.id}`);
    expect(await screen.findByRole("heading", { name: "R-0012 · Quince de Valeria" })).toBeInTheDocument();
    expect(screen.getByLabelText(tr("bookings.form.title"))).toHaveAttribute("readonly");
    expect(screen.queryByRole("button", { name: tr("bookings.actions.more") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: tr("bookings.payments.add") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: tr("bookings.lines.add_catalog") })).not.toBeInTheDocument();
  });
});

describe("badge de disponibilidad en las líneas", () => {
  it("1 de 3 libres y la reserva pide 2: sin stock, con la reserva que lo usa", async () => {
    as("owner");
    const b = makeBooking({ status: "quoted" });
    renderApp(`/alfa/bookings/${b.id}`);
    const badge = await screen.findByTestId("availability");
    expect(badge).toHaveAttribute("data-level", "none");
    expect(within(badge).getByText(tr("bookings.availability.none"))).toBeInTheDocument();
    expect(
      within(badge).getByRole("link", {
        name: tr("bookings.availability.used_by", { code: "R-0008", count: "2" }),
      }),
    ).toBeInTheDocument();
  });
});
