import { fireEvent, waitFor, within } from "@testing-library/react";

import { bk, DEFAULT_TERMS, installBookingsApi, makeBooking } from "@/test/bookings";
import { renderApp, screen, tr } from "@/test/render";
import { addTenant, addUser, callsTo, signIn } from "@/test/server";

import { acceptanceState, whatsappUrl } from "./logic";
import { parseBookingSearch, bookingFilters } from "./search";

const as = (role: string) => {
  addTenant("alfa", "Alfa Eventos");
  addUser("yo@x.test", { tenants: { alfa: role } });
  signIn("yo@x.test");
  installBookingsApi();
};

const DAY = 86_400_000;
const quoted = (extra = {}) =>
  makeBooking({
    status: "quoted",
    quote_version: 2,
    quote_expires_at: new Date(Date.now() + 10 * DAY).toISOString(),
    ...extra,
  });
const accepted = (extra = {}) =>
  quoted({
    accepted_at: "2026-12-13T15:00:00-06:00",
    last_acceptance: {
      customer_name: "Valeria López",
      accepted_at: "2026-12-13T15:00:00-06:00",
      quote_version: 2,
    },
    ...extra,
  });

describe("whatsappUrl y estado de la aceptación", () => {
  it("wa.me con un teléfono E.164 y el mensaje codificado; otro formato, sin link", () => {
    expect(whatsappUrl("+50370123456", "Hola Sofía: http://x/q/a?b=1 & más")).toBe(
      "https://wa.me/50370123456?text=Hola%20Sof%C3%ADa%3A%20http%3A%2F%2Fx%2Fq%2Fa%3Fb%3D1%20%26%20m%C3%A1s",
    );
    expect(whatsappUrl("+1 (415) 555-0100")).toBe("https://wa.me/14155550100");
    expect(whatsappUrl("7012-3456", "x")).toBeNull();
    expect(whatsappUrl("+123", "x")).toBeNull();
    expect(whatsappUrl("+1234567890123456", "x")).toBeNull();
    expect(whatsappUrl(null)).toBeNull();
  });

  it("aceptada, anulada (solo en cotizadas) o nada", () => {
    const last = { quote_version: 1 };
    expect(acceptanceState({ status: "quoted", accepted_at: "x", last_acceptance: last })).toBe("accepted");
    expect(acceptanceState({ status: "confirmed", accepted_at: "x", last_acceptance: last })).toBe(
      "accepted",
    );
    expect(acceptanceState({ status: "quoted", accepted_at: null, last_acceptance: last })).toBe(
      "invalidated",
    );
    expect(acceptanceState({ status: "confirmed", accepted_at: null, last_acceptance: last })).toBeNull();
    expect(acceptanceState({ status: "quoted", accepted_at: null, last_acceptance: null })).toBeNull();
  });

  it('filtro "Aceptadas sin seña" en la URL', () => {
    const s = parseBookingSearch({ awaiting: "1" });
    expect(s.awaiting).toBe(true);
    expect(bookingFilters(s, "2026-12-14").awaiting_deposit).toBe(true);
    expect(bookingFilters(parseBookingSearch({}), "2026-12-14").awaiting_deposit).toBeUndefined();
  });
});

describe('ficha: "Enviar cotización"', () => {
  it("genera el link si no hay y ofrece copiar, WhatsApp (E.164, con el link) y PDF", async () => {
    as("seller");
    const b = quoted();
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    await user.click(await screen.findByRole("button", { name: tr("bookings.send.open") }));
    const dialog = await screen.findByTestId("send-quote");
    await waitFor(() =>
      expect(callsTo("POST", `/api/tenants/alfa/bookings/${b.id}/quote-link`)).toHaveLength(1),
    );
    const url = bk.links.get(b.id)?.url ?? "";
    expect(await within(dialog).findByTestId("quote-link")).toHaveValue(url);
    const message = tr("bookings.send.message", { name: "Sofía", code: "R-0012", title: b.title, link: url });
    expect(within(dialog).getByTestId("send-whatsapp")).toHaveAttribute(
      "href",
      `https://wa.me/50370123456?text=${encodeURIComponent(message)}`,
    );
    expect(within(dialog).getByTestId("send-pdf")).toHaveAttribute(
      "href",
      `/api/tenants/alfa/bookings/${b.id}/pdf`,
    );
    expect(within(dialog).queryByTestId("send-no-phone")).not.toBeInTheDocument();
  });

  it("con el link ya activo no genera otro; un teléfono local no abre WhatsApp", async () => {
    as("seller");
    const b = quoted({
      quote_link_active: true,
      customer: { id: "dddddddd-0000-4000-8000-000000000001", name: "Sofía", phone: "7012-3456" },
    });
    bk.links.set(b.id, { active: true, url: "http://localhost/q/abc", created_at: "2026-12-13T10:00:00Z" });
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    await user.click(await screen.findByRole("button", { name: tr("bookings.send.open") }));
    const dialog = await screen.findByTestId("send-quote");
    expect(await within(dialog).findByTestId("quote-link")).toHaveValue("http://localhost/q/abc");
    expect(callsTo("POST", `/api/tenants/alfa/bookings/${b.id}/quote-link`)).toEqual([]);
    expect(within(dialog).queryByTestId("send-whatsapp")).not.toBeInTheDocument();
    expect(within(dialog).getByTestId("send-no-phone")).toHaveTextContent(
      tr("bookings.send.phone_not_international"),
    );
  });

  it('"Más acciones": regenerar y revocar el link (con confirmación)', async () => {
    as("seller");
    const b = quoted({ quote_link_active: true });
    bk.links.set(b.id, { active: true, url: "http://localhost/q/abc", created_at: "2026-12-13T10:00:00Z" });
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    await user.click(await screen.findByRole("button", { name: tr("bookings.actions.more") }));
    await user.click(await screen.findByRole("menuitem", { name: tr("bookings.actions.unlink") }));
    const dialog = await screen.findByRole("dialog", { name: tr("bookings.link.unlink_title") });
    expect(callsTo("DELETE", `/api/tenants/alfa/bookings/${b.id}/quote-link`)).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: tr("bookings.actions.unlink") }));
    await waitFor(() =>
      expect(callsTo("DELETE", `/api/tenants/alfa/bookings/${b.id}/quote-link`)).toHaveLength(1),
    );
    expect(await screen.findByText(tr("bookings.done.unlink"))).toBeInTheDocument();
  });

  it("el resumen copiado incluye el link activo", async () => {
    as("seller");
    const b = quoted({ quote_link_active: true });
    bk.links.set(b.id, { active: true, url: "http://localhost/q/abc", created_at: "2026-12-13T10:00:00Z" });
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const copy = await screen.findByRole("button", { name: tr("bookings.summary.copy") });
    await waitFor(() =>
      expect(callsTo("GET", `/api/tenants/alfa/bookings/${b.id}/quote-link`)).toHaveLength(1),
    );
    await user.click(copy);
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(writeText.mock.calls[0]?.[0]).toContain(
      tr("bookings.summary.link", { link: "http://localhost/q/abc" }),
    );
  });
});

describe("ficha: aceptación del cliente", () => {
  it("badge verde con nombre y fecha; ámbar si se anuló", async () => {
    as("seller");
    const b = accepted();
    const { unmount } = renderApp(`/alfa/bookings/${b.id}`);
    const badge = await screen.findByTestId("acceptance");
    expect(badge).toHaveAttribute("data-state", "accepted");
    expect(badge).toHaveTextContent(
      tr("bookings.acceptance.accepted", { name: "Valeria López", date: "13/12" }),
    );
    unmount();
    const voided = quoted({
      id: "cccccccc-0000-4000-8000-000000000002",
      last_acceptance: {
        customer_name: "Valeria",
        accepted_at: "2026-12-13T15:00:00-06:00",
        quote_version: 1,
      },
    });
    renderApp(`/alfa/bookings/${voided.id}`);
    const amber = await screen.findByTestId("acceptance");
    expect(amber).toHaveAttribute("data-state", "invalidated");
    expect(amber).toHaveTextContent(tr("bookings.acceptance.invalidated"));
  });

  it("antes de guardar un cambio que la anula pide confirmación; las notas no", async () => {
    as("seller");
    const b = accepted();
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    const title = await screen.findByLabelText(tr("bookings.form.title"), { exact: true });
    await user.clear(title);
    await user.type(title, "Quince de Valeria y Sofía");
    await user.click(screen.getByRole("button", { name: tr("bookings.actions.save") }));
    const dialog = await screen.findByRole("dialog", { name: tr("bookings.acceptance.invalidate_title") });
    expect(dialog).toHaveTextContent("Valeria López");
    expect(callsTo("PATCH", `/api/tenants/alfa/bookings/${b.id}`)).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: tr("common.save") }));
    await waitFor(() => expect(callsTo("PATCH", `/api/tenants/alfa/bookings/${b.id}`)).toHaveLength(1));
  });

  it("cambiar solo las notas internas no pide confirmación", async () => {
    as("seller");
    const b = accepted();
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    await user.type(await screen.findByLabelText(tr("bookings.form.notes_label")), "Llamar el viernes");
    await user.click(screen.getByRole("button", { name: tr("bookings.actions.save") }));
    await waitFor(() => expect(callsTo("PATCH", `/api/tenants/alfa/bookings/${b.id}`)).toHaveLength(1));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it('aceptada: la acción principal es "Registrar seña y confirmar", con la seña precargada', async () => {
    as("seller");
    const b = accepted({ deposit_amount: "35.00" });
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    const bar = await screen.findByTestId("booking-bar");
    await user.click(within(bar).getByRole("button", { name: tr("bookings.actions.deposit") }));
    const dialog = await screen.findByRole("dialog", {
      name: tr("bookings.deposit.title", { code: "R-0012" }),
    });
    expect(within(dialog).getByLabelText(tr("bookings.payments.amount"))).toHaveValue("35.00");
    fireEvent.change(within(dialog).getByLabelText(tr("bookings.payments.method")), {
      target: { value: "cash" },
    });
    await user.click(within(dialog).getByRole("button", { name: tr("bookings.actions.deposit") }));
    await waitFor(() =>
      expect(
        callsTo("POST", `/api/tenants/alfa/bookings/${b.id}/confirm-with-deposit`).map((c) => c.body),
      ).toEqual([expect.objectContaining({ amount: "35.00", method: "cash", force: false })]),
    );
    expect(await screen.findByText(tr("bookings.done.deposit"))).toBeInTheDocument();
  });

  it("sin aceptación, la seña está en Más acciones y la principal sigue siendo Confirmar", async () => {
    as("seller");
    const b = quoted();
    const { user } = renderApp(`/alfa/bookings/${b.id}`);
    const bar = await screen.findByTestId("booking-bar");
    expect(within(bar).getByRole("button", { name: tr("bookings.actions.confirm") })).toBeInTheDocument();
    await user.click(within(bar).getByRole("button", { name: tr("bookings.actions.more") }));
    expect(await screen.findByRole("menuitem", { name: tr("bookings.actions.deposit") })).toBeInTheDocument();
  });

  it('"Renovar" cuando vence hoy o mañana (o ya venció), no antes', async () => {
    as("seller");
    const soon = quoted({ quote_expires_at: new Date(Date.now() + 60 * 60_000).toISOString() });
    const { user, unmount } = renderApp(`/alfa/bookings/${soon.id}`);
    await user.click(await screen.findByRole("button", { name: tr("bookings.actions.renew") }));
    await waitFor(() =>
      expect(callsTo("POST", `/api/tenants/alfa/bookings/${soon.id}/renew`)).toHaveLength(1),
    );
    unmount();
    const later = quoted({ id: "cccccccc-0000-4000-8000-000000000003" });
    renderApp(`/alfa/bookings/${later.id}`);
    expect(await screen.findByRole("button", { name: tr("bookings.send.open") })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: tr("bookings.actions.renew") })).not.toBeInTheDocument();
  });

  it("confirmada: el selector de zona queda deshabilitado y explica por qué", async () => {
    as("owner");
    const b = makeBooking({ status: "confirmed", zone: { id: "zz", name: "Santa Tecla", active: true } });
    renderApp(`/alfa/bookings/${b.id}`);
    expect(await screen.findByTestId("zone-select")).toBeDisabled();
    expect(screen.getByTestId("zone-frozen")).toHaveTextContent(tr("bookings.logistics.zone_frozen"));
  });
});

describe("configuración: condiciones de la cotización", () => {
  it("texto por defecto, variables, vista previa, error de variable y restaurar", async () => {
    as("owner");
    const { user } = renderApp("/alfa/settings");
    const card = await screen.findByTestId("terms-card");
    const text = await within(card).findByLabelText(tr("bookings.terms.text"));
    expect(text).toHaveValue(DEFAULT_TERMS);
    expect(within(card).getByText(tr("bookings.terms.using_default"))).toBeInTheDocument();
    const preview = within(card).getByTestId("terms-preview");
    expect(
      await within(preview).findByRole("heading", { name: "Condiciones de la reserva" }),
    ).toBeInTheDocument();
    expect(within(preview).getByText("La seña es de $500.00.")).toBeInTheDocument();
    const vars = within(card).getByTestId("terms-variables");
    expect(within(vars).getAllByRole("button")).toHaveLength(5);

    // Texto propio con una variable insertada
    await user.clear(text);
    await user.type(text, "Gracias por elegirnos, ");
    await user.click(within(vars).getByRole("button", { name: /\{business_name\}/ }));
    expect(text).toHaveValue("Gracias por elegirnos, {business_name}");
    expect(await within(preview).findByText("Gracias por elegirnos, Alfa Eventos")).toBeInTheDocument();

    // Una variable que no existe: lo dice la vista previa y no se puede guardar
    fireEvent.change(text, { target: { value: "Hasta el {vence}" } });
    expect(await within(preview).findByText(/\{vence\}/)).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: tr("common.save") })).toBeDisabled();

    fireEvent.change(text, { target: { value: "Pague {total} antes del montaje." } });
    await waitFor(() => expect(within(card).getByRole("button", { name: tr("common.save") })).toBeEnabled());
    await user.click(within(card).getByRole("button", { name: tr("common.save") }));
    await waitFor(() =>
      expect(callsTo("PATCH", "/api/tenants/alfa/bookings/settings").map((c) => c.body)).toEqual([
        { quote_terms: "Pague {total} antes del montaje." },
      ]),
    );

    // Restaurar el texto por defecto: se guarda como null (el default del idioma del negocio)
    const restored = await within(card).findByLabelText(tr("bookings.terms.text"));
    await user.click(within(card).getByRole("button", { name: tr("bookings.terms.restore") }));
    expect(restored).toHaveValue(DEFAULT_TERMS);
    await user.click(within(card).getByRole("button", { name: tr("common.save") }));
    await waitFor(() => expect(callsTo("PATCH", "/api/tenants/alfa/bookings/settings")).toHaveLength(2));
    expect(callsTo("PATCH", "/api/tenants/alfa/bookings/settings")[1]?.body).toEqual({ quote_terms: null });
  });
});
