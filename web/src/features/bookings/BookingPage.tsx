import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { ChevronLeft, ClipboardCopy, EllipsisVertical, RefreshCw, Send } from "lucide-react";
import { useMemo, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "@/api/client";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { MoneyInput } from "@/components/MoneyInput";
import { QueryError } from "@/components/QueryState";
import { useToast } from "@/components/toast";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { FormSkeleton, Section, TextAreaField, UnsavedGuard, Warnings } from "@/features/catalog/FormBits";

import { formatMoney, parseDecimal, toCents } from "@/lib/money";
import { useDebounced } from "@/lib/useDebounced";
import { cn } from "@/lib/utils";

import {
  availabilityQuery,
  bookingKeys,
  bookingQuery,
  confirmWithDeposit,
  createBooking,
  createQuoteLink,
  customerQuery,
  fetchBooking,
  INSUFFICIENT_STOCK,
  invalidateBookings,
  isActive,
  isLogistics,
  logisticsRecalculates,
  quoteLinkQuery,
  recalculateLogistics,
  renewQuote,
  replaceLines,
  revokeQuoteLink,
  settingsQuery,
  transition,
  updateBooking,
  type BookingDetail,
  type BookingSettings,
  type BookingStatus,
  type DepositIn,
  type Shortage,
} from "./api";
import { ExpiryBadge, StatusBadge } from "./Bits";
import { CustomerSection } from "./CustomerSection";
import { CancelDialog, StockDialog } from "./Dialogs";
import {
  clientVisibleChanged,
  createBody,
  draftFromBooking,
  draftFromDuplicate,
  emptyDraft,
  linesChanged,
  lineToApi,
  logisticsLines,
  logisticsWillRecalc,
  manualLines,
  neededByItem,
  patchBody,
  patchChanged,
  qty,
  signedPrice,
  type BookingDraft,
} from "./draft";
import { LinesSection, type AvailabilityView } from "./LinesSection";
import { LogisticsSection } from "./LogisticsSection";
import { buildSummary, computeTotals, quoteExpiry } from "./logic";
import { PaymentsSection } from "./PaymentsSection";
import { AcceptanceBadge, DepositDialog, SendQuoteDialog } from "./QuoteSend";
import type { NewBookingSearch } from "./search";
import { DEFAULT_DURATIONS, msToIso, resolveWindow, type Durations } from "./time";
import { useBookings } from "./useBookings";
import { WhenSection } from "./WhenSection";

/**
 * 409 por stock pendiente de mostrar en otra ficha: al confirmar una reserva nueva, se crea, se
 * navega a su ficha y el diálogo se abre ahí.
 */
const pendingStock = new Map<string, Shortage[]>();

type Action =
  | "save"
  | "quote"
  | "confirm"
  | "deposit"
  | "renew"
  | "requote"
  | "complete"
  | "cancel"
  | "recalc"
  | "relink"
  | "unlink";
interface Run {
  action: Action;
  force?: boolean;
  cancel?: { reason: string; retain: boolean };
  /** "Registrar seña y confirmar": los datos del pago. */
  deposit?: Omit<DepositIn, "force">;
}
/** Confirmaciones antes de correr una acción: anular la aceptación del cliente o pisar logística editada. */
type Guard = "invalidate" | "overwrite";

/** /bookings/new y /bookings/{id}. */
export function BookingPage() {
  const { bookingId } = useParams({ strict: false }) as { bookingId?: string };
  const { slug } = useBookings();
  const booking = useQuery({ ...bookingQuery(slug, bookingId ?? ""), enabled: !!bookingId });
  const settings = useQuery(settingsQuery(slug));
  // Estable mientras no cambie la configuración (el borrador del servidor depende de esto).
  const durations = useMemo(() => durationsOf(settings.data), [settings.data]);
  if (!bookingId) return <NewBooking />;
  if (booking.isPending || settings.isPending) return <FormSkeleton />;
  if (booking.isError) return <QueryError error={booking.error} onRetry={() => void booking.refetch()} />;
  return <BookingForm key={bookingId} booking={booking.data} initial={null} durations={durations} />;
}

/** Tiempos del negocio para proponer montaje y retiro (si no cargó la configuración, los defaults). */
const durationsOf = (st: BookingSettings | undefined): Durations =>
  st
    ? { setupMinutes: st.setup_duration_minutes, teardownMinutes: st.teardown_duration_minutes }
    : DEFAULT_DURATIONS;

/** Nueva: vacía, para un cliente (`?customer=`) o duplicando otra (`?from=`). */
function NewBooking() {
  const { slug } = useBookings();
  const search = useSearch({ strict: false }) as NewBookingSearch;
  const settings = useQuery(settingsQuery(slug));
  const source = useQuery({ ...bookingQuery(slug, search.from ?? ""), enabled: !!search.from });
  const customer = useQuery({ ...customerQuery(slug, search.customer ?? ""), enabled: !!search.customer });
  const durations = useMemo(() => durationsOf(settings.data), [settings.data]);
  const waiting =
    settings.isPending || (!!search.from && source.isPending) || (!!search.customer && customer.isPending);
  if (waiting) return <FormSkeleton />;
  const pct = settings.data?.deposit_percent ?? "50.00";
  let initial = emptyDraft(pct);
  let skipped: string[] = [];
  if (source.data) ({ draft: initial, skipped } = draftFromDuplicate(source.data, pct));
  else if (customer.data)
    initial = {
      ...initial,
      customer: { id: customer.data.id, name: customer.data.name, phone: customer.data.phone },
    };
  return (
    <BookingForm
      key={`new-${search.from ?? ""}-${search.customer ?? ""}`}
      booking={null}
      initial={initial}
      skipped={skipped}
      durations={durations}
    />
  );
}

const same = (a: BookingDraft, b: BookingDraft) => JSON.stringify(a) === JSON.stringify(b);

function BookingForm({
  booking,
  initial,
  skipped = [],
  durations,
}: {
  booking: BookingDetail | null;
  initial: BookingDraft | null;
  skipped?: string[];
  durations: Durations;
}) {
  const { t } = useTranslation();
  const { slug, tz, currency, locale, canSell, canManage } = useBookings();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();

  const serverDraft = useMemo(
    () => (booking ? draftFromBooking(booking, tz, durations) : (initial ?? emptyDraft())),
    [booking, initial, tz, durations],
  );
  const [base, setBase] = useState(serverDraft);
  const [form, setForm] = useState(serverDraft);
  const [prevServer, setPrevServer] = useState(serverDraft);
  if (prevServer !== serverDraft) {
    setPrevServer(serverDraft);
    if (same(form, base)) setForm(serverDraft);
    setBase(serverDraft);
  }
  const dirty = !booking || !same(form, base);
  const status: BookingStatus = booking?.status ?? "draft";
  const editable = canSell && isActive(status);
  const readOnly = !editable;
  const [submitted, setSubmitted] = useState(false);
  const [stock, setStock] = useState<{ shortages: Shortage[]; retry: Run } | null>(() => {
    const pending = booking ? pendingStock.get(booking.id) : undefined;
    if (booking && pending) pendingStock.delete(booking.id);
    return pending && booking ? { shortages: pending, retry: { action: "confirm" } } : null;
  });
  const [cancelling, setCancelling] = useState(false);
  const [requoting, setRequoting] = useState(false);
  /** Acción en espera de una confirmación (y las que ya se aceptaron). */
  const [guarded, setGuarded] = useState<{ run: Run; guard: Guard; ok: Guard[] } | null>(null);
  const [depositing, setDepositing] = useState(false);
  const [sending, setSending] = useState(false);
  const [linkConfirm, setLinkConfirm] = useState<"relink" | "unlink" | null>(null);
  const leaving = useRef(false);

  // --------------------------------------------------------------- ventana y disponibilidad
  const resolved = resolveWindow(form.when, tz);
  const win = "window" in resolved ? resolved.window : null;
  const baseResolved = resolveWindow(base.when, tz);
  const baseWin = "window" in baseResolved ? baseResolved.window : null;
  const willRecalc = !!booking && logisticsWillRecalc(status, base, form, baseWin, win);
  const winStart = win ? msToIso(win.setup_start, tz) : null;
  const winEnd = win ? msToIso(win.pickup_end, tz) : null;
  const windowIso = useMemo(
    () => (winStart && winEnd ? { start: winStart, end: winEnd } : null),
    [winStart, winEnd],
  );
  const itemIds = new Set<string>();
  const packIds = new Set<string>();
  for (const l of form.lines) {
    if (l.kind === "item" && l.ref) itemIds.add(l.ref.id);
    if (l.kind === "pack" && l.ref) {
      packIds.add(l.ref.id);
      for (const c of l.components ?? []) itemIds.add(c.item_id);
    }
  }
  const params = useDebounced(
    JSON.stringify({ item_ids: [...itemIds].sort(), pack_ids: [...packIds].sort(), win: windowIso }),
    400,
  );
  const parsed = JSON.parse(params) as { item_ids: string[]; pack_ids: string[]; win: typeof windowIso };
  const availability = useQuery({
    ...availabilityQuery(slug, {
      item_ids: parsed.item_ids,
      pack_ids: parsed.pack_ids,
      start: parsed.win?.start ?? "",
      end: parsed.win?.end ?? "",
      exclude: booking?.id,
    }),
    enabled: !!parsed.win && isActive(status) && parsed.item_ids.length + parsed.pack_ids.length > 0,
  });
  const view: AvailabilityView | null = useMemo(() => {
    if (!availability.data || !windowIso) return null;
    const packs = new Map(availability.data.packs.map((p) => [p.pack.id, p.items]));
    return {
      byItem: new Map(availability.data.items.map((a) => [a.item.id, a])),
      packs,
      needed: neededByItem(form.lines, packs),
    };
  }, [availability.data, form.lines, windowIso]);

  // ------------------------------------------------------------------------ totales
  const totals = computeTotals({
    lines: form.lines.map((l) => ({ unit_price: signedPrice(l), quantity: qty(l.quantity) ?? 0 })),
    depositPercent: form.depositPercent,
    depositAmount: form.depositMode === "amount" ? form.depositAmount : null,
    paid: booking?.paid_total ?? "0.00",
  });

  // ---------------------------------------------------------------------- validación
  const errors = {
    customer: !form.customer ? t("bookings.form.customer_required") : undefined,
    title: !form.title.trim() ? t("validation.required") : undefined,
    when: "error" in resolved ? t(`bookings.form.when_error.${resolved.error}`) : undefined,
    lines: form.lines.some((l) => qty(l.quantity) === null)
      ? t("validation.whole_number")
      : form.lines.some(
            (l) =>
              (l.kind === "custom" || isLogistics(l.kind)) &&
              (!l.priceValid || !l.price || !l.description.trim()),
          )
        ? t("bookings.lines.custom_incomplete")
        : undefined,
    deposit: !form.depositValid ? t("validation.money") : undefined,
    total: toCents(totals.total) < 0n ? t("bookings.form.total_negative") : undefined,
  };
  const valid = !Object.values(errors).some(Boolean);

  // ------------------------------------------------------------------------ acciones
  const created = useRef<string | null>(null);
  async function save(force: boolean): Promise<BookingDetail> {
    if (!win) throw new Error("window");
    if (!booking) {
      const b = await createBooking(slug, createBody(form, win, tz));
      created.current = b.id;
      return b;
    }
    let current = booking;
    const patch = patchBody(base, form, win, tz);
    if (patchChanged(patch)) current = await updateBooking(slug, booking.id, { ...patch, force });
    // Si el PATCH regeneró la logística, sus líneas viejas ya no existen: se mandan solo las demás
    // (las de logística que no vienen se conservan).
    if (linesChanged(base, form)) {
      const lines = willRecalc ? manualLines(form.lines) : form.lines;
      current = await replaceLines(slug, booking.id, lines.map(lineToApi), force);
    }
    return current;
  }

  const run = useMutation({
    mutationFn: async (vars: Run) => {
      const { action, force = false, cancel } = vars;
      created.current = null;
      let current = booking;
      if (editable && (dirty || !booking)) current = await save(action === "save" && force);
      if (!current) throw new Error("booking");
      const go = (to: BookingStatus, extra: object = {}) =>
        transition(slug, current?.id ?? "", { to, ...extra }).then((b) => (current = b));
      if (action === "quote") await go("quoted");
      if (action === "confirm") {
        if (current.status === "draft") await go("quoted");
        await go("confirmed", force ? { force } : {});
      }
      if (action === "requote") await go("quoted");
      if (action === "complete") await go("completed");
      if (action === "recalc") current = await recalculateLogistics(slug, current.id);
      if (action === "renew") current = await renewQuote(slug, current.id);
      if (action === "deposit" && vars.deposit) {
        current = await confirmWithDeposit(slug, current.id, { ...vars.deposit, force });
      }
      if (action === "relink" || action === "unlink") {
        await (action === "relink" ? createQuoteLink : revokeQuoteLink)(slug, current.id);
        current = await fetchBooking(slug, current.id);
      }
      if (action === "cancel" && cancel) {
        await go("cancelled", { cancel_reason: cancel.reason, deposit_retained: cancel.retain });
      }
      return current;
    },
    onSuccess: async (saved, vars) => {
      qc.setQueryData(bookingKeys.detail(slug, saved.id), saved);
      setStock(null);
      setCancelling(false);
      setRequoting(false);
      setGuarded(null);
      setDepositing(false);
      setLinkConfirm(null);
      toast(t(`bookings.done.${vars.action}`));
      void invalidateBookings(qc, slug);
      if (!booking) {
        leaving.current = true;
        await navigate({
          to: "/$slug/bookings/$bookingId",
          params: { slug, bookingId: saved.id },
          replace: true,
        });
      } else {
        const fresh = draftFromBooking(saved, tz);
        setBase(fresh);
        setForm(fresh);
      }
    },
    onError: async (err, vars) => {
      const shortages =
        err instanceof ApiError && err.code === INSUFFICIENT_STOCK
          ? ((err.params.items ?? []) as Shortage[])
          : null;
      // Lo que sí se guardó antes del error (alta, cotizada) se refresca.
      void invalidateBookings(qc, slug);
      if (!booking && created.current) {
        if (shortages) pendingStock.set(created.current, shortages);
        leaving.current = true;
        await navigate({
          to: "/$slug/bookings/$bookingId",
          params: { slug, bookingId: created.current },
          replace: true,
        });
        return;
      }
      if (shortages) {
        setDepositing(false);
        setStock({ shortages, retry: vars });
      }
    },
  });

  const trigger = (action: Action) => {
    setSubmitted(true);
    if (editable && (dirty || !booking) && !valid) {
      toast(t("bookings.form.fix_errors"), "danger");
      return;
    }
    if (action === "cancel") {
      setCancelling(true);
      return;
    }
    if (action === "requote") {
      setRequoting(true);
      return;
    }
    if (action === "deposit") {
      setDepositing(true);
      return;
    }
    if (action === "relink" || action === "unlink") {
      setLinkConfirm(action);
      return;
    }
    proceed({ action });
  };
  /** Corre la acción, pidiendo antes las confirmaciones que hagan falta (las de `ok` ya se dieron). */
  const proceed = (r: Run, ok: Guard[] = []) => {
    const saving = editable && dirty && !!booking;
    // El cliente aceptó esta versión y lo que se va a guardar (o renovar) la cambia: se anula.
    const invalidates =
      booking?.status === "quoted" &&
      !!booking.accepted_at &&
      ((saving && clientVisibleChanged(base, form)) || r.action === "renew");
    // Se van a pisar líneas de logística que MANAGE editó a mano.
    const overwrites = !!booking?.logistics_edited && (r.action === "recalc" || (saving && willRecalc));
    if (invalidates && !ok.includes("invalidate")) return setGuarded({ run: r, guard: "invalidate", ok });
    if (overwrites && !ok.includes("overwrite")) return setGuarded({ run: r, guard: "overwrite", ok });
    run.mutate(r);
  };
  const onSubmit = (e?: FormEvent) => {
    e?.preventDefault();
    trigger("save");
  };

  const [now] = useState(() => Date.now());
  const ended = booking ? now >= Date.parse(booking.event_end) : false;
  const can = {
    save: editable && dirty,
    quote: canSell && status === "draft",
    confirm: canSell && (status === "draft" || status === "quoted"),
    deposit: canSell && status === "quoted",
    renew:
      canSell &&
      status === "quoted" &&
      !!booking?.quote_expires_at &&
      quoteExpiry(booking.quote_expires_at, tz, now) !== "ok",
    relink: canSell && !!booking?.quote_link_active,
    unlink: canSell && !!booking?.quote_link_active,
    requote: canSell && status === "confirmed",
    complete: canSell && status === "confirmed" && ended,
    cancel: canSell && !!booking && isActive(status) && (status !== "confirmed" || canManage),
    duplicate: canSell && !!booking,
    recalc: canSell && !!booking && logisticsRecalculates(status) && (!!form.zoneId || !!booking.zone),
  };
  // Cotizada y aceptada por el cliente: lo que sigue es registrar la seña.
  const primary: Action | null = can.save
    ? "save"
    : status === "draft" && can.quote
      ? "quote"
      : can.deposit && booking?.accepted_at
        ? "deposit"
        : status === "quoted" && can.confirm
          ? "confirm"
          : can.complete
            ? "complete"
            : null;
  const secondary = (
    [
      "quote",
      "confirm",
      "deposit",
      "renew",
      "requote",
      "complete",
      "recalc",
      "relink",
      "unlink",
      "cancel",
    ] as const
  ).filter((a) => a !== primary && can[a]);
  const link = useQuery({
    ...quoteLinkQuery(slug, booking?.id ?? ""),
    enabled: !!booking?.quote_link_active,
  });
  const openLink = useMutation({
    mutationFn: async () => {
      if (!booking) return;
      if (!booking.quote_link_active) {
        const created = await createQuoteLink(slug, booking.id);
        qc.setQueryData(bookingKeys.quoteLink(slug, booking.id), created);
        void invalidateBookings(qc, slug);
      }
    },
    onSuccess: () => setSending(true),
    onError: (err) => toast(err instanceof ApiError ? err.message : t("errors.title"), "danger"),
  });

  const copySummary = async () => {
    if (!booking) return;
    const text = buildSummary({
      code: booking.code,
      title: booking.title,
      customer: booking.customer.name,
      eventStart: booking.event_start,
      eventEnd: booking.event_end,
      venue: booking.venue_address,
      zone: booking.zone?.name,
      link: booking.quote_link_active ? link.data?.url : null,
      lines: booking.lines,
      totals: {
        total: booking.total,
        deposit: booking.deposit_amount,
        paid: booking.paid_total,
        balance: booking.balance,
      },
      currency,
      locale,
      timeZone: tz,
      t: (k, p) => t(k, p ?? {}),
    });
    try {
      await navigator.clipboard.writeText(text);
      toast(t("bookings.summary.copied"));
    } catch {
      toast(t("bookings.summary.copy_failed"), "danger");
    }
  };

  const money = (v: string) => formatMoney(v, currency, locale);
  const title = booking ? `${booking.code} · ${booking.title}` : t("bookings.form.new_title");

  return (
    <form onSubmit={onSubmit} noValidate className="mx-auto flex max-w-3xl flex-col gap-4">
      <UnsavedGuard
        when={editable && dirty && (!!booking || form.lines.length > 0 || !!form.title)}
        skip={leaving}
      />
      <div className="flex flex-col gap-2">
        <Link
          to="/$slug/bookings"
          params={{ slug }}
          className="inline-flex min-h-9 items-center gap-1 self-start text-sm text-muted-foreground hover:text-foreground"
        >
          <ChevronLeft className="size-4" aria-hidden />
          {t("bookings.list.title")}
        </Link>
        <div className="flex flex-wrap items-start gap-2">
          <h1 className="min-w-0 flex-1 text-3xl font-semibold break-words">{title}</h1>
          {booking ? <StatusBadge status={booking.status} /> : null}
          {booking?.status === "quoted" && booking.quote_expires_at ? (
            <ExpiryBadge expiresAt={booking.quote_expires_at} />
          ) : null}
          {booking ? <AcceptanceBadge booking={booking} /> : null}
        </div>
        {booking ? (
          <div className="flex flex-wrap gap-2">
            {booking.status === "quoted" && (canSell || booking.quote_link_active) ? (
              <Button type="button" size="sm" onClick={() => openLink.mutate()} disabled={openLink.isPending}>
                <Send aria-hidden />
                {t("bookings.send.open")}
              </Button>
            ) : null}
            {can.renew ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => trigger("renew")}
                disabled={run.isPending}
              >
                <RefreshCw aria-hidden />
                {t("bookings.actions.renew")}
              </Button>
            ) : null}
            <Button type="button" variant="outline" size="sm" onClick={() => void copySummary()}>
              <ClipboardCopy aria-hidden />
              {t("bookings.summary.copy")}
            </Button>
            {can.duplicate ? (
              <Button type="button" variant="outline" size="sm" asChild>
                <Link to="/$slug/bookings/new" params={{ slug }} search={{ from: booking.id }}>
                  {t("bookings.actions.duplicate")}
                </Link>
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>

      {booking?.overbooking_forced ? (
        <Alert variant="danger" data-testid="overbooking">
          {t("bookings.form.overbooking_forced")}
        </Alert>
      ) : null}
      {booking && !isActive(booking.status) ? (
        <Alert variant="info">{t(`bookings.form.read_only.${booking.status}`)}</Alert>
      ) : null}
      {booking?.status === "cancelled" && booking.cancel_reason ? (
        <p className="text-sm">
          {t("bookings.form.cancel_reason", { reason: booking.cancel_reason })}{" "}
          {booking.deposit_retained
            ? t("bookings.form.deposit_retained")
            : t("bookings.form.deposit_not_retained")}
        </p>
      ) : null}
      {skipped.length ? (
        <Alert variant="warning">{t("bookings.form.skipped", { names: skipped.join(", ") })}</Alert>
      ) : null}
      {booking && !dirty ? <Warnings warnings={booking.warnings} /> : null}

      <CustomerSection
        value={form.customer}
        onChange={(c) => setForm((f) => ({ ...f, customer: c }))}
        readOnly={readOnly}
        error={submitted ? errors.customer : undefined}
      />
      <WhenSection
        title={form.title}
        onTitle={(v) => setForm((f) => ({ ...f, title: v }))}
        when={form.when}
        onWhen={(w) => setForm((f) => ({ ...f, when: w }))}
        readOnly={readOnly}
        submitted={submitted}
        durations={durations}
      />
      <Section title={t("bookings.form.venue")}>
        <Field
          label={t("bookings.form.venue_address")}
          value={form.venue_address}
          maxLength={500}
          readOnly={readOnly}
          onChange={(e) => setForm((f) => ({ ...f, venue_address: e.target.value }))}
        />
        <TextAreaField
          label={t("bookings.form.venue_notes")}
          value={form.venue_notes}
          readOnly={readOnly}
          rows={2}
          onChange={(v) => setForm((f) => ({ ...f, venue_notes: v }))}
        />
      </Section>
      <LinesSection
        lines={manualLines(form.lines)}
        onChange={(lines) => setForm((f) => ({ ...f, lines: [...lines, ...logisticsLines(f.lines)] }))}
        readOnly={readOnly}
        view={view}
        windowIso={windowIso}
        bookingId={booking?.id}
        error={submitted ? errors.lines : undefined}
      />
      <LogisticsSection
        status={status}
        zoneId={form.zoneId}
        currentZone={booking?.zone ?? null}
        onZone={(zoneId) => setForm((f) => ({ ...f, zoneId }))}
        lines={logisticsLines(form.lines)}
        onLine={(key, patch) =>
          setForm((f) => ({ ...f, lines: f.lines.map((l) => (l.key === key ? { ...l, ...patch } : l)) }))
        }
        canPickZone={editable && logisticsRecalculates(status)}
        zoneFrozen={!!booking && status === "confirmed"}
        canEditLines={editable && canManage}
        willRecalc={willRecalc || (!booking && !!form.zoneId)}
      />
      <TotalsSection form={form} setForm={setForm} totals={totals} readOnly={readOnly} />
      {booking ? <PaymentsSection booking={booking} /> : null}
      <Section title={t("bookings.form.notes")}>
        <TextAreaField
          label={t("bookings.form.notes_label")}
          hint={t("bookings.form.notes_hint")}
          value={form.notes}
          readOnly={readOnly}
          onChange={(v) => setForm((f) => ({ ...f, notes: v }))}
        />
      </Section>

      <ErrorMessage
        error={run.error instanceof ApiError && run.error.code === INSUFFICIENT_STOCK ? null : run.error}
      />

      <div
        className="sticky bottom-0 z-20 -mx-4 flex items-center gap-2 border-t border-border bg-surface/95 px-4 py-3 backdrop-blur sm:-mx-6 sm:px-6"
        data-testid="booking-bar"
      >
        <dl className="mr-auto grid grid-cols-[auto_auto] gap-x-2 text-sm tabular-nums">
          <dt className="text-muted-foreground">{t("bookings.totals.total")}</dt>
          <dd className="font-semibold" data-testid="bar-total">
            {money(totals.total)}
          </dd>
          <dt className="text-muted-foreground">{t("bookings.totals.balance")}</dt>
          <dd data-testid="bar-balance">{money(totals.balance)}</dd>
        </dl>
        {secondary.length ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button type="button" variant="outline" disabled={run.isPending}>
                <EllipsisVertical aria-hidden />
                <span className="max-sm:sr-only">{t("bookings.actions.more")}</span>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {secondary.map((a) => (
                <DropdownMenuItem key={a} onSelect={() => trigger(a)}>
                  {t(`bookings.actions.${a}`)}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        ) : null}
        {primary ? (
          <Button type="button" onClick={() => trigger(primary)} disabled={run.isPending}>
            {run.isPending
              ? t("common.saving")
              : t(`bookings.actions.${primary}${primary === "save" && !booking ? "_new" : ""}`)}
          </Button>
        ) : null}
      </div>

      <StockDialog
        open={!!stock}
        onOpenChange={(o) => !o && setStock(null)}
        shortages={stock?.shortages ?? []}
        window={windowIso}
        bookingId={booking?.id}
        pending={run.isPending}
        error={run.error instanceof ApiError && run.error.code === INSUFFICIENT_STOCK ? null : run.error}
        onForce={() => stock && run.mutate({ ...stock.retry, force: true })}
      />
      <ConfirmDialog
        open={!!guarded}
        onOpenChange={(o) => !o && setGuarded(null)}
        title={
          guarded?.guard === "invalidate"
            ? t("bookings.acceptance.invalidate_title")
            : t("bookings.logistics.overwrite_title")
        }
        description={
          guarded?.guard === "invalidate"
            ? t("bookings.acceptance.invalidate_description", {
                name: booking?.last_acceptance?.customer_name ?? "",
              })
            : t("bookings.logistics.overwrite_description")
        }
        confirmLabel={t(
          guarded?.run.action === "save"
            ? "common.save"
            : `bookings.actions.${guarded?.run.action ?? "save"}`,
        )}
        pending={run.isPending}
        error={run.error}
        onConfirm={() => guarded && proceed(guarded.run, [...guarded.ok, guarded.guard])}
      />
      <ConfirmDialog
        open={!!linkConfirm}
        onOpenChange={(o) => !o && setLinkConfirm(null)}
        title={t(`bookings.link.${linkConfirm ?? "relink"}_title`)}
        description={t(`bookings.link.${linkConfirm ?? "relink"}_description`)}
        confirmLabel={t(`bookings.actions.${linkConfirm ?? "relink"}`)}
        danger={linkConfirm === "unlink"}
        pending={run.isPending}
        error={run.error}
        onConfirm={() => linkConfirm && run.mutate({ action: linkConfirm })}
      />
      {booking && depositing ? (
        <DepositDialog
          open
          onOpenChange={setDepositing}
          booking={booking}
          pending={run.isPending}
          error={run.error instanceof ApiError && run.error.code === INSUFFICIENT_STOCK ? null : run.error}
          onConfirm={(deposit) => proceed({ action: "deposit", deposit })}
        />
      ) : null}
      {booking ? <SendQuoteDialog open={sending} onOpenChange={setSending} booking={booking} /> : null}
      <ConfirmDialog
        open={requoting}
        onOpenChange={setRequoting}
        title={t("bookings.requote.title")}
        description={t("bookings.requote.description")}
        confirmLabel={t("bookings.actions.requote")}
        pending={run.isPending}
        error={run.error}
        onConfirm={() => run.mutate({ action: "requote" })}
      />
      {booking ? (
        <CancelDialog
          open={cancelling}
          onOpenChange={setCancelling}
          code={booking.code}
          pending={run.isPending}
          error={run.error}
          onConfirm={(reason, retain) => run.mutate({ action: "cancel", cancel: { reason, retain } })}
        />
      ) : null}
    </form>
  );
}

/** Totales en vivo (en centavos) y la seña en % o como monto fijo. */
function TotalsSection({
  form,
  setForm,
  totals,
  readOnly,
}: {
  form: BookingDraft;
  setForm: (fn: (f: BookingDraft) => BookingDraft) => void;
  totals: ReturnType<typeof computeTotals>;
  readOnly: boolean;
}) {
  const { t } = useTranslation();
  const { currency, locale } = useBookings();
  const money = (v: string) => formatMoney(v, currency, locale);
  const [pctText, setPctText] = useState(() => String(Number(form.depositPercent)));
  const rows: [string, string, string?][] = [
    ["subtotal", money(totals.subtotal)],
    ...(toCents(totals.discount) > 0n
      ? [["discount", `−${money(totals.discount)}`] as [string, string]]
      : []),
    ["total", money(totals.total), "font-semibold"],
  ];
  return (
    <Section title={t("bookings.form.totals")}>
      <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 tabular-nums" data-testid="totals">
        {rows.map(([k, v, cls]) => (
          <div key={k} className="contents">
            <dt className={cn("text-muted-foreground", cls && "text-foreground")}>
              {t(`bookings.totals.${k}`)}
            </dt>
            <dd className={cn("text-right", cls)} data-testid={`totals-${k}`}>
              {v}
            </dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-col gap-2 rounded-md bg-muted p-3">
        <div className="flex flex-wrap items-end gap-3">
          {form.depositMode === "percent" ? (
            <div className="flex w-32 flex-col gap-1.5">
              <Label htmlFor="deposit-percent">{t("bookings.totals.deposit_percent")}</Label>
              <Input
                id="deposit-percent"
                inputMode="decimal"
                value={pctText}
                readOnly={readOnly}
                onChange={(e) => {
                  setPctText(e.target.value);
                  const v = parseDecimal(e.target.value, locale, 2, 3);
                  const ok = v !== null && Number(v) <= 100;
                  setForm((f) => ({
                    ...f,
                    depositPercent: ok ? Number(v).toFixed(2) : f.depositPercent,
                    depositValid: ok,
                  }));
                }}
              />
            </div>
          ) : (
            <div className="w-40">
              <MoneyInput
                label={t("bookings.totals.deposit_amount")}
                value={form.depositAmount}
                currency={currency}
                locale={locale}
                readOnly={readOnly}
                onChange={({ value, valid }) =>
                  setForm((f) => ({ ...f, depositAmount: value, depositValid: valid && value !== null }))
                }
              />
            </div>
          )}
          <span className="pb-2 font-medium tabular-nums" data-testid="totals-deposit">
            {t("bookings.totals.deposit", { amount: money(totals.deposit) })}
          </span>
        </div>
        {readOnly ? null : form.depositMode === "percent" ? (
          <Button
            type="button"
            variant="link"
            className="self-start px-0"
            onClick={() =>
              setForm((f) => ({
                ...f,
                depositMode: "amount",
                depositAmount: totals.deposit,
                depositValid: true,
              }))
            }
          >
            {t("bookings.totals.fix_amount")}
          </Button>
        ) : (
          <Button
            type="button"
            variant="link"
            className="self-start px-0"
            onClick={() =>
              setForm((f) => ({ ...f, depositMode: "percent", depositAmount: null, depositValid: true }))
            }
          >
            {t("bookings.totals.back_to_percent", { percent: String(Number(form.depositPercent)) })}
          </Button>
        )}
      </div>
      <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 tabular-nums">
        <dt className="text-muted-foreground">{t("bookings.totals.paid")}</dt>
        <dd className="text-right" data-testid="totals-paid">
          {money(totals.paid)}
        </dd>
        <dt className="font-medium">{t("bookings.totals.balance")}</dt>
        <dd className="text-right font-semibold" data-testid="totals-balance">
          {money(totals.balance)}
        </dd>
      </dl>
    </Section>
  );
}
