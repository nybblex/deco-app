import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowDown, ArrowUp, Minus, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { MoneyInput } from "@/components/MoneyInput";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Tabs } from "@/components/ui/tabs";
import { catalogKeys, fetchItems, fetchPacks } from "@/features/catalog/api";
import { Section } from "@/features/catalog/FormBits";
import { Thumb } from "@/features/catalog/Thumb";
import { formatMoney, fromCents, toCents } from "@/lib/money";
import { useDebounced } from "@/lib/useDebounced";

import { availabilityQuery, type Availability, type ItemAvailability } from "./api";
import { AvailabilityBadge } from "./Bits";
import { newKey, qty, signedPrice, type CustomKind, type LineDraft } from "./draft";
import { availabilityLevel, type AvailabilityLevel } from "./logic";
import { useBookings } from "./useBookings";

const CUSTOM_KINDS: CustomKind[] = ["freight", "setup", "discount", "other"];
const ORDER: Record<AvailabilityLevel, number> = { none: 0, tight: 1, ok: 2 };

export interface AvailabilityView {
  byItem: Map<string, ItemAvailability>;
  needed: Map<string, number>;
  /** Componentes actuales de los packs (para las líneas nuevas). */
  packs: Map<string, { item_id: string; quantity: number }[]>;
}

/** Elementos y líneas libres de la reserva, con la disponibilidad para su ventana. */
export function LinesSection({
  lines,
  onChange,
  readOnly,
  view,
  windowIso,
  bookingId,
  error,
}: {
  lines: LineDraft[];
  onChange: (lines: LineDraft[]) => void;
  readOnly: boolean;
  view: AvailabilityView | null;
  windowIso: { start: string; end: string } | null;
  bookingId?: string;
  error?: string;
}) {
  const { t } = useTranslation();
  const set = (key: string, patch: Partial<LineDraft>) =>
    onChange(lines.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  const move = (i: number, d: -1 | 1) => {
    const next = [...lines];
    const [x] = next.splice(i, 1);
    if (x) next.splice(i + d, 0, x);
    onChange(next);
  };
  const addCustom = (kind: CustomKind) =>
    onChange([
      ...lines,
      {
        key: newKey(),
        kind: "custom",
        description: kind === "other" ? "" : t(`bookings.lines.custom.${kind}`),
        quantity: "1",
        price: null,
        priceValid: true,
        discount: kind === "discount",
      },
    ]);
  const catalogLines = lines.filter((l) => l.kind !== "custom");

  return (
    <Section
      title={t("bookings.form.lines")}
      description={!windowIso && catalogLines.length ? t("bookings.lines.dates_for_availability") : undefined}
    >
      {lines.length ? (
        <ul className="flex flex-col gap-2">
          {lines.map((l, i) => (
            <LineRow
              key={l.key}
              line={l}
              index={i}
              count={lines.length}
              readOnly={readOnly}
              view={view}
              onPatch={(patch) => set(l.key, patch)}
              onMove={(d) => move(i, d)}
              onRemove={() => onChange(lines.filter((x) => x.key !== l.key))}
            />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">{t("bookings.lines.empty")}</p>
      )}
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
      {readOnly ? null : (
        <div className="flex flex-col gap-2">
          <CatalogPicker
            windowIso={windowIso}
            bookingId={bookingId}
            onPick={(ref, kind, price) =>
              onChange([
                ...lines,
                {
                  key: newKey(),
                  kind,
                  ref,
                  description: ref.name,
                  quantity: "1",
                  price,
                  priceValid: true,
                  discount: false,
                  catalogPrice: price,
                  components: null,
                },
              ])
            }
          />
          <div className="flex flex-wrap gap-2">
            {CUSTOM_KINDS.map((k) => (
              <Button key={k} type="button" variant="outline" size="sm" onClick={() => addCustom(k)}>
                <Plus aria-hidden />
                {t(`bookings.lines.add.${k}`)}
              </Button>
            ))}
          </div>
        </div>
      )}
    </Section>
  );
}

function LineRow({
  line: l,
  index,
  count,
  readOnly,
  view,
  onPatch,
  onMove,
  onRemove,
}: {
  line: LineDraft;
  index: number;
  count: number;
  readOnly: boolean;
  view: AvailabilityView | null;
  onPatch: (p: Partial<LineDraft>) => void;
  onMove: (d: -1 | 1) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  const { slug, currency, locale } = useBookings();
  const q = qty(l.quantity);
  const total = fromCents(toCents(signedPrice(l)) * BigInt(q ?? 0));
  const name =
    l.kind === "custom" ? l.description || t("bookings.lines.custom_line") : (l.ref?.name ?? l.description);
  const priceDiffers = l.kind !== "custom" && l.catalogPrice && l.price && l.catalogPrice !== l.price;

  return (
    <li
      className="flex flex-col gap-2 rounded-md border border-border p-3"
      data-testid="booking-line"
      data-kind={l.kind}
    >
      <div className="flex flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          {l.kind === "custom" ? (
            readOnly ? (
              <span className="font-medium">{name}</span>
            ) : (
              <Input
                aria-label={t("bookings.lines.description")}
                value={l.description}
                maxLength={500}
                placeholder={t("bookings.lines.description")}
                onChange={(e) => onPatch({ description: e.target.value })}
              />
            )
          ) : l.ref ? (
            <Link
              to={l.kind === "item" ? "/$slug/catalog/items/$itemId" : "/$slug/catalog/packs/$packId"}
              params={l.kind === "item" ? { slug, itemId: l.ref.id } : { slug, packId: l.ref.id }}
              className="font-medium hover:underline"
            >
              {name}
            </Link>
          ) : (
            <span className="font-medium">{name}</span>
          )}
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            {l.kind === "pack" ? <Badge>{t("bookings.lines.pack")}</Badge> : null}
            {l.discount ? <Badge variant="accent">{t("bookings.lines.discount")}</Badge> : null}
            {l.ref?.code ? <span>{l.ref.code}</span> : null}
            {l.ref?.status === "archived" ? (
              <Badge variant="danger">{t("catalog.status.archived")}</Badge>
            ) : null}
          </div>
        </div>
        {readOnly ? null : (
          <div className="flex items-center">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("bookings.lines.up", { name })}
              disabled={index === 0}
              onClick={() => onMove(-1)}
            >
              <ArrowUp aria-hidden />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("bookings.lines.down", { name })}
              disabled={index === count - 1}
              onClick={() => onMove(1)}
            >
              <ArrowDown aria-hidden />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("bookings.lines.remove", { name })}
              onClick={onRemove}
            >
              <Trash2 aria-hidden />
            </Button>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-end gap-3">
        {readOnly ? (
          <span className="text-sm tabular-nums">
            {t("bookings.lines.quantity_value", { count: q ?? 0 })}
          </span>
        ) : (
          <div className="flex items-center gap-1">
            <Button
              type="button"
              variant="outline"
              size="icon"
              aria-label={t("bookings.lines.less", { name })}
              disabled={(q ?? 1) <= 1}
              onClick={() => onPatch({ quantity: String(Math.max(1, (q ?? 1) - 1)) })}
            >
              <Minus aria-hidden />
            </Button>
            <Input
              aria-label={t("bookings.lines.quantity_of", { name })}
              inputMode="numeric"
              value={l.quantity}
              onChange={(e) => onPatch({ quantity: e.target.value.replace(/\D/g, "") })}
              className="w-16 text-center tabular-nums"
              aria-invalid={q === null ? true : undefined}
            />
            <Button
              type="button"
              variant="outline"
              size="icon"
              aria-label={t("bookings.lines.more", { name })}
              onClick={() => onPatch({ quantity: String((q ?? 0) + 1) })}
            >
              <Plus aria-hidden />
            </Button>
          </div>
        )}
        {l.kind === "custom" && !readOnly ? (
          <div className="w-40">
            <MoneyInput
              label={l.discount ? t("bookings.lines.discount_amount") : t("bookings.lines.unit_price")}
              value={l.price}
              currency={currency}
              locale={locale}
              onChange={({ value, valid }) => onPatch({ price: value, priceValid: valid })}
            />
          </div>
        ) : (
          <div className="flex flex-col text-sm">
            <span className="tabular-nums">
              {t("bookings.lines.each", { price: formatMoney(signedPrice(l), currency, locale) })}
            </span>
            {priceDiffers ? (
              <span className="text-xs text-muted-foreground">
                {t("bookings.lines.today_price", {
                  price: formatMoney(l.catalogPrice ?? "0", currency, locale),
                })}
              </span>
            ) : null}
          </div>
        )}
        <span className="ml-auto font-medium tabular-nums" data-testid="line-total">
          {formatMoney(total, currency, locale)}
        </span>
      </div>
      {view && l.kind !== "custom" && l.ref ? <LineAvailability line={l} view={view} /> : null}
    </li>
  );
}

/** Elemento: su badge. Pack: el del componente más justo, con el detalle desplegable. */
function LineAvailability({ line, view }: { line: LineDraft; view: AvailabilityView }) {
  const { t } = useTranslation();
  if (!line.ref) return null;
  if (line.kind === "item") {
    const a = view.byItem.get(line.ref.id);
    if (!a) return null;
    return (
      <AvailabilityBadge
        needed={view.needed.get(line.ref.id) ?? 0}
        available={a.available}
        stock={a.stock}
        usages={a.bookings}
      />
    );
  }
  const comps = (line.components ?? view.packs.get(line.ref.id)?.map((c) => ({ ...c, name: "" })) ?? [])
    .map((c) => {
      const a = view.byItem.get(c.item_id);
      return a ? { a, needed: view.needed.get(c.item_id) ?? 0 } : null;
    })
    .filter((x): x is { a: ItemAvailability; needed: number } => !!x)
    .sort(
      (x, y) =>
        ORDER[availabilityLevel(x.needed, x.a.available, x.a.stock)] -
        ORDER[availabilityLevel(y.needed, y.a.available, y.a.stock)],
    );
  const worst = comps[0];
  if (!worst) return null;
  return (
    <details className="text-sm">
      <summary className="cursor-pointer">
        <AvailabilityBadge
          needed={worst.needed}
          available={worst.a.available}
          stock={worst.a.stock}
          usages={worst.a.bookings}
          name={worst.a.item.name}
        />
        <span className="ml-2 text-xs text-muted-foreground">{t("bookings.lines.pack_detail")}</span>
      </summary>
      <ul className="mt-2 flex flex-col gap-1 pl-4">
        {comps.map(({ a, needed }) => (
          <li key={a.item.id}>
            <AvailabilityBadge
              needed={needed}
              available={a.available}
              stock={a.stock}
              usages={a.bookings}
              name={a.item.name}
            />
          </li>
        ))}
      </ul>
    </details>
  );
}

type Picked = {
  id: string;
  name: string;
  code: string | null;
  status: "active" | "archived";
  cover?: string | null;
};

/** Buscador de elementos y packs activos, con miniatura, precio y disponibilidad para la ventana. */
function CatalogPicker({
  windowIso,
  bookingId,
  onPick,
}: {
  windowIso: { start: string; end: string } | null;
  bookingId?: string;
  onPick: (ref: Picked, kind: "item" | "pack", price: string) => void;
}) {
  const { t } = useTranslation();
  const { slug, currency, locale } = useBookings();
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<"item" | "pack">("item");
  const [query, setQuery] = useState("");
  const q = useDebounced(query.trim(), 300);
  const items = useQuery({
    queryKey: [...catalogKeys.itemList(slug, { q, status: "active", sort: "name" }), "booking-picker"],
    queryFn: () => fetchItems(slug, { q, status: "active", sort: "name" }, 20, 0),
    enabled: open && tab === "item",
    placeholderData: (prev) => prev,
  });
  const packs = useQuery({
    queryKey: [...catalogKeys.packList(slug, { q, status: "active" }), "booking-picker"],
    queryFn: () => fetchPacks(slug, { q, status: "active" }, 20, 0),
    enabled: open && tab === "pack",
    placeholderData: (prev) => prev,
  });
  const results =
    tab === "item"
      ? (items.data?.items ?? []).map((i) => ({ ref: i, price: i.rental_price, cover: i.cover?.url }))
      : (packs.data?.items ?? []).map((p) => ({ ref: p, price: p.price, cover: p.cover?.url }));
  const ids = results.map((r) => r.ref.id);
  const avail = useQuery({
    ...availabilityQuery(slug, {
      item_ids: tab === "item" ? ids : [],
      pack_ids: tab === "pack" ? ids : [],
      start: windowIso?.start ?? "",
      end: windowIso?.end ?? "",
      exclude: bookingId,
    }),
    enabled: open && !!windowIso && ids.length > 0,
  });

  return (
    <Popover
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) setQuery("");
      }}
    >
      <PopoverTrigger asChild>
        <Button type="button" variant="outline" className="self-start">
          <Plus aria-hidden />
          {t("bookings.lines.add_catalog")}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[min(26rem,calc(100vw-1.5rem))]">
        <Tabs
          label={t("bookings.lines.add_catalog")}
          value={tab}
          onChange={setTab}
          options={[
            { value: "item", label: t("bookings.lines.tab_items") },
            { value: "pack", label: t("bookings.lines.tab_packs") },
          ]}
          className="mb-2"
        />
        <Command shouldFilter={false} label={t("bookings.lines.add_catalog")}>
          <CommandInput value={query} onValueChange={setQuery} placeholder={t("catalog.picker.search")} />
          <CommandList>
            <CommandEmpty>
              {items.isFetching || packs.isFetching ? t("common.loading") : t("catalog.picker.empty")}
            </CommandEmpty>
            {results.map(({ ref, price, cover }) => (
              <CommandItem
                key={ref.id}
                value={ref.id}
                onSelect={() => {
                  onPick(
                    { id: ref.id, name: ref.name, code: ref.code, status: ref.status, cover },
                    tab,
                    price,
                  );
                  setOpen(false);
                  setQuery("");
                }}
              >
                <Thumb url={cover} alt="" className="size-10 shrink-0 rounded-sm" iconClassName="size-4" />
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="truncate">{ref.name}</span>
                  <span className="text-xs text-muted-foreground tabular-nums">
                    {ref.code ? `${ref.code} · ` : ""}
                    {formatMoney(price, currency, locale)}
                  </span>
                  {avail.data ? <PickerAvailability id={ref.id} kind={tab} data={avail.data} /> : null}
                </span>
              </CommandItem>
            ))}
          </CommandList>
        </Command>
        {!windowIso ? (
          <p className="mt-2 text-xs text-muted-foreground">{t("bookings.lines.dates_for_availability")}</p>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}

function PickerAvailability({ id, kind, data }: { id: string; kind: "item" | "pack"; data: Availability }) {
  if (kind === "item") {
    const a = data.items.find((x) => x.item.id === id);
    return a ? (
      <AvailabilityBadge needed={1} available={a.available} stock={a.stock} usages={a.bookings} />
    ) : null;
  }
  const p = data.packs.find((x) => x.pack.id === id);
  if (!p) return null;
  const worst = p.items
    .map((c) => ({ c, a: data.items.find((x) => x.item.id === c.item_id) }))
    .filter((x): x is { c: (typeof p.items)[number]; a: ItemAvailability } => !!x.a)
    .sort((x, y) => x.a.available / x.c.quantity - y.a.available / y.c.quantity)[0];
  if (!worst) return null;
  return (
    <AvailabilityBadge
      needed={worst.c.quantity}
      available={worst.a.available}
      stock={worst.a.stock}
      usages={worst.a.bookings}
      name={worst.a.item.name}
    />
  );
}
