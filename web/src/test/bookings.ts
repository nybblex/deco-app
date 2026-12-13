/**
 * Reservas falsas para los tests (msw): lo justo para la ficha (detalle, transiciones,
 * disponibilidad, cliente, configuración) con la misma forma de respuestas que la API.
 * Se instala con `installBookingsApi()` dentro del test.
 */
import { http, HttpResponse } from "msw";

import type { BookingDetail, BookingStatus, Shortage, Surcharge, Zone } from "@/features/bookings/api";

import { db, server } from "./server";

export const bk = {
  bookings: new Map<string, BookingDetail>(),
  /** Si está, la transición a `confirmed` sin `force` responde 409 con esto. */
  shortages: null as Shortage[] | null,
  zones: [] as Zone[],
  surcharges: [] as Surcharge[],
  /** Lo que devuelve el recálculo de logística (si no, la reserva tal cual). */
  recalculated: null as BookingDetail | null,
};

let seq = 0;
const newId = () => `ffffffff-0000-4000-8000-${String(++seq).padStart(12, "0")}`;

export function makeZone(extra: Partial<Zone> = {}): Zone {
  const z: Zone = {
    id: newId(),
    name: "Santa Tecla",
    active: true,
    sort_order: bk.zones.length,
    transport_out_price: "35.00",
    transport_back_price: "35.00",
    setup_price: "40.00",
    teardown_price: "15.00",
    in_use: false,
    ...extra,
  };
  bk.zones.push(z);
  return z;
}

export function makeSurcharge(extra: Partial<Surcharge> = {}): Surcharge {
  const s: Surcharge = {
    id: newId(),
    name: "Nocturno",
    start_time: "19:00",
    end_time: "00:00",
    active: true,
    transport_out_extra: "15.00",
    transport_back_extra: "15.00",
    setup_extra: "15.00",
    teardown_extra: "15.00",
    ...extra,
  };
  bk.surcharges.push(s);
  return s;
}

/** Línea de logística generada (para armar reservas de prueba). */
export function logisticsLine(
  concept: "transport_out" | "transport_back" | "setup" | "teardown",
  price: string,
  extra: Partial<BookingDetail["lines"][number]> = {},
): BookingDetail["lines"][number] {
  return {
    id: newId(),
    position: 10,
    kind: "logistics",
    item: null,
    pack: null,
    description: `${concept} — Santa Tecla`,
    quantity: 1,
    unit_price: price,
    line_total: price,
    catalog_price: null,
    components: [],
    availability: [],
    logistics_concept: concept,
    edited: false,
    ...extra,
  };
}

const iso = "2026-12-01T10:00:00Z";

export function makeBooking(extra: Partial<BookingDetail> = {}): BookingDetail {
  const b: BookingDetail = {
    id: "cccccccc-0000-4000-8000-000000000001",
    number: 12,
    code: "R-0012",
    title: "Quince de Valeria",
    status: "draft",
    customer: { id: "dddddddd-0000-4000-8000-000000000001", name: "Sofía Hernández", phone: "+50370123456" },
    setup_start: "2030-05-04T13:00:00-06:00",
    event_start: "2030-05-04T16:00:00-06:00",
    event_end: "2030-05-04T23:00:00-06:00",
    pickup_end: "2030-05-05T01:00:00-06:00",
    venue_address: "Club Campestre",
    currency: "USD",
    total: "70.00",
    deposit_amount: "35.00",
    paid_total: "0.00",
    balance: "70.00",
    has_conflict: false,
    overbooking_forced: false,
    created_at: iso,
    updated_at: iso,
    venue_notes: null,
    notes: null,
    subtotal: "70.00",
    discount_total: "0.00",
    deposit_percent: "50.00",
    deposit_manual: false,
    deposit_paid: "0.00",
    refunded_total: "0.00",
    confirmed_at: null,
    completed_at: null,
    cancelled_at: null,
    cancel_reason: null,
    deposit_retained: null,
    lines: [
      {
        id: "eeeeeeee-0000-4000-8000-000000000001",
        position: 0,
        kind: "item",
        item: {
          id: "aaaaaaaa-0000-4000-8000-000000000099",
          code: "ARC-001",
          name: "Arco dorado",
          status: "active",
        },
        pack: null,
        description: "Arco dorado",
        quantity: 2,
        unit_price: "35.00",
        line_total: "70.00",
        catalog_price: "35.00",
        components: [],
        availability: [],
        logistics_concept: null,
        edited: false,
      },
    ],
    zone: null,
    logistics_edited: false,
    quote_expires_at: null,
    payments: [],
    warnings: [],
    ...extra,
  };
  bk.bookings.set(b.id, b);
  return b;
}

export function resetBookings() {
  bk.bookings.clear();
  bk.shortages = null;
  bk.zones = [];
  bk.surcharges = [];
  bk.recalculated = null;
}

const error = (status: number, code: string, message: string, params: Record<string, unknown> = {}) =>
  HttpResponse.json({ error: { code, message, params } }, { status });

export function installBookingsApi() {
  server.events.on("request:start", async ({ request }) => {
    const path = new URL(request.url).pathname;
    if (!/\/(bookings|customers|availability|booking-zones|booking-surcharges)/.test(path)) return;
    let body: unknown;
    if (request.method !== "GET" && request.headers.get("content-type")?.includes("json")) {
      body = await request.clone().json();
    }
    db.calls.push({ method: request.method, path, body });
  });
  server.use(
    http.get("*/api/tenants/:slug/bookings/upcoming", () => HttpResponse.json([])),
    http.get("*/api/tenants/:slug/bookings/settings", () =>
      HttpResponse.json({
        deposit_percent: "50.00",
        retain_deposit_on_cancel: true,
        next_number: 13,
        next_code: "R-0013",
        quote_validity_days: 3,
        setup_duration_minutes: 120,
        teardown_duration_minutes: 30,
      }),
    ),
    http.get("*/api/tenants/:slug/booking-zones", () => HttpResponse.json(bk.zones)),
    http.post("*/api/tenants/:slug/booking-zones", async ({ request }) => {
      const body = (await request.json()) as Partial<Zone>;
      if (bk.zones.some((z) => z.name.toLowerCase() === body.name?.toLowerCase())) {
        return error(409, "bookings.zone_name_taken", `Ya hay una zona llamada «${body.name}».`);
      }
      return HttpResponse.json(makeZone(body), { status: 201 });
    }),
    http.get("*/api/tenants/:slug/booking-surcharges", () => HttpResponse.json(bk.surcharges)),
    http.post("*/api/tenants/:slug/booking-surcharges", async ({ request }) => {
      const body = (await request.json()) as Partial<Surcharge>;
      // El backend decide la superposición: el fake simula que otra persona cargó una franja.
      if (body.name === "Choca") {
        return error(
          409,
          "bookings.surcharge_overlap",
          "La franja se superpone con «Madrugada» (00:00 → 06:00).",
        );
      }
      return HttpResponse.json(makeSurcharge(body), { status: 201 });
    }),
    http.post("*/api/tenants/:slug/bookings/:id/logistics/recalculate", ({ params }) => {
      const b = bk.recalculated ?? bk.bookings.get(String(params.id));
      if (!b) return error(404, "bookings.booking_not_found", "No encontramos la reserva.");
      bk.bookings.set(b.id, b);
      return HttpResponse.json(b);
    }),
    http.get("*/api/tenants/:slug/bookings/:id", ({ params }) => {
      const b = bk.bookings.get(String(params.id));
      return b
        ? HttpResponse.json(b)
        : error(404, "bookings.booking_not_found", "No encontramos la reserva.");
    }),
    http.post("*/api/tenants/:slug/bookings/:id/transition", async ({ params, request }) => {
      const b = bk.bookings.get(String(params.id));
      if (!b) return error(404, "bookings.booking_not_found", "No encontramos la reserva.");
      const { to, force } = (await request.json()) as { to: BookingStatus; force?: boolean };
      if (to === "confirmed" && bk.shortages && !force) {
        return error(
          409,
          "bookings.insufficient_stock",
          "No hay stock suficiente para esas fechas: Arco dorado.",
          {
            names: "Arco dorado",
            items: bk.shortages,
          },
        );
      }
      const next = { ...b, status: to, overbooking_forced: to === "confirmed" && !!force && !!bk.shortages };
      bk.bookings.set(b.id, next);
      return HttpResponse.json(next);
    }),
    http.get("*/api/tenants/:slug/availability", ({ request }) => {
      const u = new URL(request.url);
      const ids = u.searchParams.getAll("item_ids");
      return HttpResponse.json({
        start: u.searchParams.get("start"),
        end: u.searchParams.get("end"),
        items: ids.map((id) => ({
          item: { id, code: "ARC-001", name: "Arco dorado", status: "active" },
          stock: 3,
          peak_reserved: 2,
          available: 1,
          bookings: [
            {
              booking_id: "cccccccc-0000-4000-8000-000000000008",
              number: 8,
              code: "R-0008",
              title: "Boda",
              status: "confirmed",
              customer: { id: "dddddddd-0000-4000-8000-000000000002", name: "Carlos Martínez" },
              setup_start: "2030-05-04T09:00:00-06:00",
              event_start: "2030-05-04T16:00:00-06:00",
              event_end: "2030-05-04T23:00:00-06:00",
              pickup_end: "2030-05-05T10:00:00-06:00",
              quantity: 2,
            },
          ],
        })),
        packs: [],
      });
    }),
    http.get("*/api/tenants/:slug/customers/:id", ({ params }) =>
      HttpResponse.json({
        id: params.id,
        name: "Sofía Hernández",
        phone: "+50370123456",
        email: "sofia@example.com",
        notes: null,
        booking_count: 1,
        last_booking_at: null,
        created_at: iso,
        updated_at: iso,
        bookings: [],
      }),
    ),
  );
}
