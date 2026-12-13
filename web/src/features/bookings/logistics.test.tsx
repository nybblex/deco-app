import { fireEvent, waitFor, within } from "@testing-library/react";

import { bk, installBookingsApi, logisticsLine, makeBooking, makeSurcharge, makeZone } from "@/test/bookings";
import { renderApp, screen, tr } from "@/test/render";
import { addTenant, addUser, callsTo, signIn } from "@/test/server";

const as = (role: string) => {
  addTenant("alfa", "Alfa Eventos");
  addUser("yo@x.test", { tenants: { alfa: role } });
  signIn("yo@x.test");
  installBookingsApi();
};

const DAY = 86_400_000;

describe("configuración: formulario de zona", () => {
  it("nombre obligatorio y único (sin distinguir mayúsculas); manda los cuatro precios", async () => {
    as("owner");
    makeZone({ name: "Santa Tecla" });
    const { user } = renderApp("/alfa/settings");
    const card = await screen.findByTestId("zones-card");
    expect(await within(card).findByText("Santa Tecla")).toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: tr("bookings.zones.new") }));
    const dialog = await screen.findByRole("dialog", { name: tr("bookings.zones.new") });
    const save = within(dialog).getByRole("button", { name: tr("common.save") });

    await user.click(save);
    expect(await within(dialog).findByText(tr("bookings.zones.name_required"))).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText(tr("bookings.zones.name")), "  santa   TECLA ");
    expect(await within(dialog).findByText(tr("bookings.zones.name_taken"))).toBeInTheDocument();
    await user.click(save);
    expect(callsTo("POST", "/api/tenants/alfa/booking-zones")).toEqual([]);

    await user.clear(within(dialog).getByLabelText(tr("bookings.zones.name")));
    await user.type(within(dialog).getByLabelText(tr("bookings.zones.name")), "Centro");
    await user.type(within(dialog).getByLabelText(tr("bookings.concept.transport_out")), "25");
    await user.type(within(dialog).getByLabelText(tr("bookings.concept.setup")), "abc");
    await user.click(save);
    expect(await within(dialog).findByText(tr("validation.money"))).toBeInTheDocument();
    await user.clear(within(dialog).getByLabelText(tr("bookings.concept.setup")));
    await user.type(within(dialog).getByLabelText(tr("bookings.concept.setup")), "40,5");
    await user.click(save);
    await waitFor(() =>
      expect(callsTo("POST", "/api/tenants/alfa/booking-zones").map((c) => c.body)).toEqual([
        {
          name: "Centro",
          active: true,
          transport_out_price: "25.00",
          transport_back_price: "0.00",
          setup_price: "40.50",
          teardown_price: "0.00",
        },
      ]),
    );
  });
});

describe("configuración: formulario de franja", () => {
  it("inicio = fin, superposición local (cruzando la medianoche) y el 409 de la API en el formulario", async () => {
    as("owner");
    makeSurcharge({ name: "Madrugada", start_time: "00:00", end_time: "06:00" });
    const { user } = renderApp("/alfa/settings");
    const card = await screen.findByTestId("surcharges-card");
    expect(await within(card).findByText("00:00 → 06:00")).toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: tr("bookings.surcharges.new") }));
    const dialog = await screen.findByRole("dialog", { name: tr("bookings.surcharges.new") });
    const start = within(dialog).getByLabelText(tr("bookings.surcharges.start"));
    const end = within(dialog).getByLabelText(tr("bookings.surcharges.end"));
    await user.type(within(dialog).getByLabelText(tr("bookings.surcharges.name")), "Nocturno");

    fireEvent.change(start, { target: { value: "10:00" } });
    fireEvent.change(end, { target: { value: "10:00" } });
    expect(within(dialog).getByTestId("surcharge-range-error")).toHaveTextContent(
      tr("bookings.surcharges.range_empty"),
    );
    // 22:00 → 01:00 cruza la medianoche y pisa la Madrugada
    fireEvent.change(start, { target: { value: "22:00" } });
    fireEvent.change(end, { target: { value: "01:00" } });
    expect(within(dialog).getByTestId("surcharge-range-error")).toHaveTextContent(
      tr("bookings.surcharges.overlap", { name: "Madrugada" }),
    );
    await user.click(within(dialog).getByRole("button", { name: tr("common.save") }));
    expect(callsTo("POST", "/api/tenants/alfa/booking-surcharges")).toEqual([]);
    // Tocarse en 00:00 no es superponerse
    fireEvent.change(end, { target: { value: "00:00" } });
    expect(within(dialog).queryByTestId("surcharge-range-error")).not.toBeInTheDocument();
    expect(within(dialog).getByText(tr("bookings.surcharges.crosses_midnight"))).toBeInTheDocument();

    // La API decide (otra persona pudo cargar una franja): su 409 se muestra en el formulario
    await user.clear(within(dialog).getByLabelText(tr("bookings.surcharges.name")));
    await user.type(within(dialog).getByLabelText(tr("bookings.surcharges.name")), "Choca");
    await user.click(within(dialog).getByRole("button", { name: tr("common.save") }));
    expect(await within(dialog).findByTestId("surcharge-range-error")).toHaveTextContent(
      "La franja se superpone con «Madrugada» (00:00 → 06:00).",
    );
  });
});

describe("ficha: logística", () => {
  const booking = (extra = {}) =>
    makeBooking({
      status: "quoted",
      zone: { id: "zz", name: "Santa Tecla", active: true },
      total: "160.00",
      lines: [
        ...makeBooking().lines,
        logisticsLine("transport_out", "35.00", { description: "Transporte de ida — Santa Tecla" }),
        logisticsLine("transport_out", "15.00", {
          kind: "logistics_surcharge",
          description: "Recargo horario transporte de ida (Nocturno)",
        }),
      ],
      ...extra,
    });

  it('las líneas generadas van agrupadas bajo "Logística", con la marca "auto"; SELL no las edita', async () => {
    as("seller");
    makeZone({ id: "zz", name: "Santa Tecla" });
    makeZone({ name: "Vieja", active: false });
    const b = booking();
    renderApp(`/alfa/bookings/${b.id}`);
    const logistics = await screen.findByRole("region", { name: tr("bookings.logistics.title") });
    const rows = within(logistics).getAllByTestId("logistics-line");
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining("Transporte de ida — Santa Tecla"),
      expect.stringContaining("Recargo horario transporte de ida (Nocturno)"),
    ]);
    expect(within(logistics).getAllByText(tr("bookings.logistics.auto"))).toHaveLength(2);
    expect(within(logistics).queryByRole("textbox")).not.toBeInTheDocument();
    // No están en "Elementos"
    const lines = screen.getByRole("region", { name: tr("bookings.form.lines") });
    expect(within(lines).getAllByTestId("booking-line")).toHaveLength(1);
    // Selector: solo activas (la desactivada no aparece) y "sin zona"
    const select = within(logistics).getByTestId("zone-select");
    expect(
      within(select)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual([tr("bookings.logistics.no_zone"), "Santa Tecla"]);
    expect(select).toHaveValue("zz");
    expect(screen.getByTestId("bar-total")).toHaveTextContent("$120.00");
  });

  it("la zona actual se sigue mostrando aunque esté desactivada", async () => {
    as("seller");
    makeZone({ id: "zz", name: "Santa Tecla", active: false });
    const b = booking({ zone: { id: "zz", name: "Santa Tecla", active: false } });
    renderApp(`/alfa/bookings/${b.id}`);
    const select = await screen.findByTestId("zone-select");
    await waitFor(() =>
      expect(
        within(select)
          .getAllByRole("option")
          .map((o) => o.textContent),
      ).toContain(tr("bookings.logistics.zone_inactive", { name: "Santa Tecla" })),
    );
  });

  it("si MANAGE las editó, avisa antes de recalcular", async () => {
    as("owner");
    makeZone({ id: "zz", name: "Santa Tecla" });
    const b = booking({ logistics_edited: true });
    b.lines[1] = { ...b.lines[1]!, edited: true, unit_price: "20.00", line_total: "20.00" };
    bk.bookings.set(b.id, b);
    bk.recalculated = { ...b, logistics_edited: false };
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    const logistics = await screen.findByRole("region", { name: tr("bookings.logistics.title") });
    expect(within(logistics).getByText(tr("bookings.logistics.edited"))).toBeInTheDocument();
    expect(within(logistics).getAllByRole("textbox").length).toBeGreaterThan(0); // MANAGE edita
    await user.click(screen.getByRole("button", { name: tr("bookings.actions.more") }));
    await user.click(await screen.findByRole("menuitem", { name: tr("bookings.actions.recalc") }));
    const dialog = await screen.findByRole("dialog", { name: tr("bookings.logistics.overwrite_title") });
    expect(callsTo("POST", `/api/tenants/alfa/bookings/${b.id}/logistics/recalculate`)).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: tr("bookings.actions.recalc") }));
    await waitFor(() =>
      expect(callsTo("POST", `/api/tenants/alfa/bookings/${b.id}/logistics/recalculate`)).toHaveLength(1),
    );
    expect(await screen.findByText(tr("bookings.done.recalc"))).toBeInTheDocument();
  });

  it("sin ediciones a mano, recalcula directo", async () => {
    as("seller");
    const b = booking();
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    await user.click(await screen.findByRole("button", { name: tr("bookings.actions.more") }));
    await user.click(await screen.findByRole("menuitem", { name: tr("bookings.actions.recalc") }));
    await waitFor(() =>
      expect(callsTo("POST", `/api/tenants/alfa/bookings/${b.id}/logistics/recalculate`)).toHaveLength(1),
    );
  });
});

describe("ficha: vencimiento de la cotización", () => {
  it.each([
    [10 * DAY, "ok", "bookings.expiry.expires"],
    [60 * 60_000, "soon", "bookings.expiry.expires"],
    [-DAY, "expired", "bookings.expiry.expired"],
  ] as const)("a %d ms: %s", async (offset, level, key) => {
    as("seller");
    const expires = new Date(Date.now() + offset).toISOString();
    const b = makeBooking({ status: "quoted", quote_expires_at: expires });
    renderApp(`/alfa/bookings/${b.id}`);
    const badge = await screen.findByTestId("quote-expiry");
    expect(badge).toHaveAttribute("data-level", level);
    const date = new Intl.DateTimeFormat("es-SV", {
      day: "2-digit",
      month: "2-digit",
      timeZone: "America/El_Salvador",
    }).format(new Date(expires));
    expect(badge).toHaveTextContent(tr(key, { date }));
  });

  it("solo en cotizadas", async () => {
    as("seller");
    const b = makeBooking({
      status: "confirmed",
      quote_expires_at: new Date(Date.now() + DAY).toISOString(),
    });
    renderApp(`/alfa/bookings/${b.id}`);
    expect(await screen.findByRole("heading", { name: "R-0012 · Quince de Valeria" })).toBeInTheDocument();
    expect(screen.queryByTestId("quote-expiry")).not.toBeInTheDocument();
  });
});
