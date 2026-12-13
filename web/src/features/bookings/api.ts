/**
 * Reservas, clientes, disponibilidad y calendario: tipos, queries y mutaciones sobre el cliente
 * tipado (`/api/tenants/{slug}/...`, ver docs/modules/bookings.md).
 *
 * Query keys, todas bajo ["tenant", slug, "bookings", ...]:
 *   bookings → list(filtros) | detail(id) | upcoming(días) | settings
 *            → availability(ids, ventana, excluida) → calendar(ventana, filtros)
 *            → customers → list(q) | detail(id)
 * Al estar todo bajo la misma raíz, `invalidateBookings` refresca de una vez la ficha, los
 * listados, el calendario, los próximos eventos y la disponibilidad que muestran otras reservas
 * abiertas: cualquier cambio de una reserva confirmada mueve el stock de las demás.
 */
import { queryOptions, type QueryClient } from "@tanstack/react-query";

import { api, unwrap, type Schemas } from "@/api/client";

export type Booking = Schemas["BookingOut"];
export type BookingDetail = Schemas["BookingDetail"];
export type BookingIn = Schemas["BookingIn"];
export type BookingPatch = Schemas["BookingPatchIn"];
export type BookingStatus = Booking["status"];
export type Line = Schemas["LineOut"];
export type LineIn = Schemas["LineIn"];
export type Payment = Schemas["PaymentOut"];
export type PaymentIn = Schemas["PaymentIn"];
export type PaymentKind = Payment["kind"];
export type PaymentMethod = Payment["method"];
export type Customer = Schemas["CustomerOut"];
export type CustomerDetail = Schemas["CustomerDetail"];
export type CustomerIn = Schemas["CustomerIn"];
export type Availability = Schemas["AvailabilityOut"];
export type ItemAvailability = Schemas["ItemAvailabilityOut"];
export type Usage = Schemas["UsageOut"];
export type CalendarData = Schemas["CalendarOut"];
export type CalendarItem = Schemas["CalendarItem"];
export type BookingSettings = Schemas["SettingsOut"];
export type BookingSort = "number" | "-number" | "event_start" | "-event_start";

export const STATUSES = [
  "draft",
  "quoted",
  "confirmed",
  "completed",
  "cancelled",
] as const satisfies readonly BookingStatus[];
export const PAYMENT_KINDS = [
  "deposit",
  "balance",
  "other",
  "refund",
] as const satisfies readonly PaymentKind[];
export const PAYMENT_METHODS = [
  "transfer",
  "cash",
  "card",
  "other",
] as const satisfies readonly PaymentMethod[];

/** Estados activos: editables, con disponibilidad. */
export const isActive = (s: BookingStatus) => s === "draft" || s === "quoted" || s === "confirmed";

export interface BookingFilters {
  status?: BookingStatus[];
  start?: string;
  end?: string;
  q?: string;
  conflict?: boolean;
  customer_id?: string;
  sort?: BookingSort;
}

export interface AvailabilityParams {
  item_ids: string[];
  pack_ids: string[];
  start: string;
  end: string;
  exclude?: string;
}

export interface CalendarParams {
  start: string;
  end: string;
  item_ids?: string[];
  category_id?: string;
  include_quoted?: boolean;
}

// ---------------------------------------------------------------------------- keys

export const bookingKeys = {
  all: (slug: string) => ["tenant", slug, "bookings"] as const,
  list: (slug: string, f: BookingFilters) => [...bookingKeys.all(slug), "list", f] as const,
  detail: (slug: string, id: string) => [...bookingKeys.all(slug), "detail", id] as const,
  upcoming: (slug: string, days: number) => [...bookingKeys.all(slug), "upcoming", days] as const,
  settings: (slug: string) => [...bookingKeys.all(slug), "settings"] as const,
  availability: (slug: string, p: AvailabilityParams) =>
    [...bookingKeys.all(slug), "availability", p] as const,
  calendar: (slug: string, p: CalendarParams) => [...bookingKeys.all(slug), "calendar", p] as const,
  customers: (slug: string) => [...bookingKeys.all(slug), "customers"] as const,
  customerList: (slug: string, q: string) => [...bookingKeys.customers(slug), "list", q] as const,
  customer: (slug: string, id: string) => [...bookingKeys.customers(slug), "detail", id] as const,
};

/** Refresca todo lo de reservas del negocio (ver el comentario de arriba). */
export const invalidateBookings = (qc: QueryClient, slug: string) =>
  qc.invalidateQueries({ queryKey: bookingKeys.all(slug) });

// ------------------------------------------------------------------------- queries

export const PAGE_SIZE = 30;

export async function fetchBookings(slug: string, f: BookingFilters, limit: number, offset: number) {
  return unwrap(
    api.GET("/api/tenants/{slug}/bookings", {
      params: {
        path: { slug },
        query: {
          status: f.status?.length ? f.status : undefined,
          start: f.start,
          end: f.end,
          q: f.q || undefined,
          conflict: f.conflict,
          customer_id: f.customer_id,
          sort: f.sort,
          limit,
          offset,
        },
      },
    }),
  );
}

export const bookingQuery = (slug: string, id: string) =>
  queryOptions({
    queryKey: bookingKeys.detail(slug, id),
    queryFn: () =>
      unwrap(
        api.GET("/api/tenants/{slug}/bookings/{booking_id}", { params: { path: { slug, booking_id: id } } }),
      ),
  });

export const upcomingQuery = (slug: string, days = 14) =>
  queryOptions({
    queryKey: bookingKeys.upcoming(slug, days),
    queryFn: () =>
      unwrap(
        api.GET("/api/tenants/{slug}/bookings/upcoming", { params: { path: { slug }, query: { days } } }),
      ),
  });

export const settingsQuery = (slug: string) =>
  queryOptions({
    queryKey: bookingKeys.settings(slug),
    queryFn: () => unwrap(api.GET("/api/tenants/{slug}/bookings/settings", { params: { path: { slug } } })),
    staleTime: 60_000,
  });

export const availabilityQuery = (slug: string, p: AvailabilityParams) =>
  queryOptions({
    queryKey: bookingKeys.availability(slug, p),
    queryFn: () =>
      unwrap(
        api.GET("/api/tenants/{slug}/availability", {
          params: {
            path: { slug },
            query: {
              item_ids: p.item_ids.length ? p.item_ids : undefined,
              pack_ids: p.pack_ids.length ? p.pack_ids : undefined,
              start: p.start,
              end: p.end,
              exclude_booking_id: p.exclude,
            },
          },
        }),
      ),
    placeholderData: (prev) => prev,
  });

export const calendarQuery = (slug: string, p: CalendarParams) =>
  queryOptions({
    queryKey: bookingKeys.calendar(slug, p),
    queryFn: () =>
      unwrap(
        api.GET("/api/tenants/{slug}/calendar", {
          params: {
            path: { slug },
            query: {
              start: p.start,
              end: p.end,
              item_ids: p.item_ids?.length ? p.item_ids : undefined,
              category_id: p.category_id,
              include_quoted: p.include_quoted || undefined,
            },
          },
        }),
      ),
    placeholderData: (prev) => prev,
  });

export async function fetchCustomers(slug: string, q: string, limit: number, offset: number) {
  return unwrap(
    api.GET("/api/tenants/{slug}/customers", {
      params: { path: { slug }, query: { q: q || undefined, limit, offset } },
    }),
  );
}

export const customerQuery = (slug: string, id: string) =>
  queryOptions({
    queryKey: bookingKeys.customer(slug, id),
    queryFn: () =>
      unwrap(
        api.GET("/api/tenants/{slug}/customers/{customer_id}", {
          params: { path: { slug, customer_id: id } },
        }),
      ),
  });

// ----------------------------------------------------------------------- mutaciones

export const createBooking = (slug: string, body: BookingIn) =>
  unwrap(api.POST("/api/tenants/{slug}/bookings", { params: { path: { slug } }, body }));

export const updateBooking = (slug: string, id: string, body: BookingPatch) =>
  unwrap(
    api.PATCH("/api/tenants/{slug}/bookings/{booking_id}", {
      params: { path: { slug, booking_id: id } },
      body,
    }),
  );

export const replaceLines = (slug: string, id: string, lines: LineIn[], force = false) =>
  unwrap(
    api.PUT("/api/tenants/{slug}/bookings/{booking_id}/lines", {
      params: { path: { slug, booking_id: id } },
      body: { lines, force },
    }),
  );

export const transition = (
  slug: string,
  id: string,
  body: { to: BookingStatus; force?: boolean; cancel_reason?: string; deposit_retained?: boolean },
) =>
  unwrap(
    api.POST("/api/tenants/{slug}/bookings/{booking_id}/transition", {
      params: { path: { slug, booking_id: id } },
      body: { ...body, force: body.force ?? false },
    }),
  );

export const addPayment = (slug: string, id: string, body: PaymentIn) =>
  unwrap(
    api.POST("/api/tenants/{slug}/bookings/{booking_id}/payments", {
      params: { path: { slug, booking_id: id } },
      body,
    }),
  );

export const deletePayment = (slug: string, id: string, paymentId: string) =>
  unwrap(
    api.DELETE("/api/tenants/{slug}/bookings/{booking_id}/payments/{payment_id}", {
      params: { path: { slug, booking_id: id, payment_id: paymentId } },
    }),
  );

export const createCustomer = (slug: string, body: CustomerIn) =>
  unwrap(api.POST("/api/tenants/{slug}/customers", { params: { path: { slug } }, body }));

export const updateCustomer = (slug: string, id: string, body: Partial<CustomerIn>) =>
  unwrap(
    api.PATCH("/api/tenants/{slug}/customers/{customer_id}", {
      params: { path: { slug, customer_id: id } },
      body,
    }),
  );

export const deleteCustomer = (slug: string, id: string) =>
  unwrap(
    api.DELETE("/api/tenants/{slug}/customers/{customer_id}", {
      params: { path: { slug, customer_id: id } },
    }),
  );

export const updateSettings = (
  slug: string,
  body: { deposit_percent?: string; retain_deposit_on_cancel?: boolean },
) => unwrap(api.PATCH("/api/tenants/{slug}/bookings/settings", { params: { path: { slug } }, body }));

// ------------------------------------------------------------------------ errores

/** Detalle de un 409 `bookings.insufficient_stock` (por elemento). */
export interface Shortage {
  item_id: string;
  code: string | null;
  name: string;
  needed: number;
  stock: number;
  reserved: number;
  available: number;
}

export const INSUFFICIENT_STOCK = "bookings.insufficient_stock";
export const PHONE_TAKEN = "bookings.customer_phone_taken";
