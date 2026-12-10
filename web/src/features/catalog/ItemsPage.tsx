import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import {
  ArrowDown,
  ArrowUp,
  CheckSquare,
  LayoutGrid,
  Plus,
  Rows3,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ListSkeleton, QueryError } from "@/components/QueryState";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { formatDate, formatNumber } from "@/lib/format";
import { formatMoney } from "@/lib/money";
import { cn } from "@/lib/utils";

import { catalogKeys, fetchItems, PAGE_SIZE, type Item, type ItemSort } from "./api";
import { BulkBar } from "./BulkBar";
import { ItemFiltersPanel, ActiveFilterChips } from "./ItemFilters";
import { compact, hasFilters, itemFilters, ITEM_SORTS, type ItemSearch } from "./search";
import { Thumb } from "./Thumb";
import { readPref, useCatalog, writePref } from "./useCatalog";

const VIEWS = ["cards", "table"] as const;
type View = (typeof VIEWS)[number];
const VIEW_KEY = "deco.catalog.items.view";

/** /console/{slug}/catalog: listado de elementos (tarjetas o tabla), filtros en la URL y lote. */
export function ItemsPage() {
  const { t } = useTranslation();
  const { slug, canEdit, locale } = useCatalog();
  const search = useSearch({ from: "/app/$slug/catalog/" });
  const navigate = useNavigate({ from: "/$slug/catalog/" });
  const filters = useMemo(() => itemFilters(search), [search]);
  const page = search.page ?? 1;

  const [view, setView] = useState<View>(() => readPref(VIEW_KEY, VIEWS, "cards"));
  const [showFilters, setShowFilters] = useState(false);
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  // Búsqueda: el input es inmediato y la URL se actualiza con 300 ms de debounce.
  const [text, setText] = useState(search.q ?? "");
  const lastPushed = useRef(search.q ?? "");
  useEffect(() => {
    // Atrás/adelante o "Limpiar filtros": el input sigue a la URL.
    if ((search.q ?? "") !== lastPushed.current) {
      lastPushed.current = search.q ?? "";
      setText(search.q ?? "");
    }
  }, [search.q]);
  useEffect(() => {
    const id = setTimeout(() => {
      const q = text.trim();
      if (q === (search.q ?? "")) return;
      lastPushed.current = q;
      void navigate({
        search: (s: ItemSearch) => compact({ ...s, q: q || undefined, page: undefined }),
        replace: true,
      });
    }, 300);
    return () => clearTimeout(id);
  }, [text, search.q, navigate]);

  const setSearch = (patch: Partial<ItemSearch>) =>
    void navigate({ search: (s: ItemSearch) => compact({ ...s, ...patch, page: undefined }) });

  const list = useInfiniteQuery({
    queryKey: catalogKeys.itemList(slug, filters),
    queryFn: ({ pageParam }) => fetchItems(slug, filters, PAGE_SIZE, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) =>
      last.offset + last.items.length < last.total ? last.offset + last.items.length : undefined,
    placeholderData: keepPreviousData,
  });
  const items = useMemo(() => list.data?.pages.flatMap((p) => p.items) ?? [], [list.data]);
  const total = list.data?.pages[0]?.total ?? 0;

  // La página de la URL: al volver a un link con page=3, se cargan las 3.
  const loaded = list.data?.pages.length ?? 0;
  useEffect(() => {
    if (loaded && loaded < page && list.hasNextPage && !list.isFetchingNextPage) void list.fetchNextPage();
  }, [loaded, page, list]);

  const loadMore = () => {
    if (!list.hasNextPage || list.isFetchingNextPage) return;
    void list.fetchNextPage();
    void navigate({ search: (s: ItemSearch) => compact({ ...s, page: loaded + 1 }), replace: true });
  };

  // Celular: se cargan más solos al llegar al final (scroll infinito); en desktop, el botón.
  const sentinel = useRef<HTMLDivElement>(null);
  const loadMoreRef = useRef(loadMore);
  useEffect(() => {
    loadMoreRef.current = loadMore;
  });
  useEffect(() => {
    const el = sentinel.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    if (!window.matchMedia("(max-width: 767px)").matches) return;
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) loadMoreRef.current();
    });
    io.observe(el);
    return () => io.disconnect();
  }, [items.length]);

  const changeView = (v: View) => {
    setView(v);
    writePref(VIEW_KEY, v);
  };
  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const allPageSelected = items.length > 0 && items.every((i) => selected.has(i.id));
  const selectPage = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      for (const i of items) {
        if (allPageSelected) next.delete(i.id);
        else next.add(i.id);
      }
      return next;
    });
  const stopSelecting = () => {
    setSelecting(false);
    setSelected(new Set());
  };

  const filtered = hasFilters(search);
  const sort = (search.sort ?? "name") as ItemSort;

  return (
    <div className={cn("mx-auto flex max-w-7xl flex-col gap-4", selecting && "pb-52 sm:pb-28")}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold">{t("catalog.items.title")}</h1>
          {list.data ? (
            <p className="text-sm text-muted-foreground" aria-live="polite">
              {t("catalog.items.count", { count: total, formatted: formatNumber(total, locale) })}
            </p>
          ) : null}
        </div>
        {canEdit ? (
          <div className="flex flex-wrap gap-2">
            {selecting ? (
              <Button variant="outline" onClick={stopSelecting}>
                <X aria-hidden />
                {t("catalog.bulk.cancel")}
              </Button>
            ) : (
              <Button variant="outline" onClick={() => setSelecting(true)} disabled={!items.length}>
                <CheckSquare aria-hidden />
                {t("catalog.bulk.select")}
              </Button>
            )}
            <Button asChild>
              <Link to="/$slug/catalog/items/new" params={{ slug }}>
                <Plus aria-hidden />
                {t("catalog.items.new")}
              </Link>
            </Button>
          </div>
        ) : null}
      </div>

      <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="relative flex-1">
          <Label htmlFor="catalog-search" className="sr-only">
            {t("catalog.items.search")}
          </Label>
          <Search
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <Input
            id="catalog-search"
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t("catalog.items.search_placeholder")}
            className="pl-9"
          />
        </div>
        <div className="flex gap-2">
          <Button
            variant="outline"
            onClick={() => setShowFilters((v) => !v)}
            aria-expanded={showFilters}
            aria-controls="catalog-filters"
          >
            <SlidersHorizontal aria-hidden />
            {t("catalog.filters.title")}
          </Button>
          <div className="min-w-0 flex-1 sm:w-52 sm:flex-none">
            <Label htmlFor="catalog-sort" className="sr-only">
              {t("catalog.sort.label")}
            </Label>
            <Select
              id="catalog-sort"
              value={sort}
              onChange={(e) =>
                setSearch({ sort: e.target.value === "name" ? undefined : (e.target.value as ItemSort) })
              }
            >
              {ITEM_SORTS.map((s) => (
                <option key={s} value={s}>
                  {t(`catalog.sort.${s.replace("-", "desc_")}`)}
                </option>
              ))}
              {!(ITEM_SORTS as readonly string[]).includes(sort) ? (
                <option value={sort}>{t(`catalog.sort.${sort.replace("-", "desc_")}`)}</option>
              ) : null}
            </Select>
          </div>
          <div
            className="flex rounded-md border border-input"
            role="group"
            aria-label={t("catalog.view.label")}
          >
            <Button
              variant="ghost"
              size="icon"
              aria-pressed={view === "cards"}
              aria-label={t("catalog.view.cards")}
              onClick={() => changeView("cards")}
              className={cn(view === "cards" && "bg-muted")}
            >
              <LayoutGrid aria-hidden />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-pressed={view === "table"}
              aria-label={t("catalog.view.table")}
              onClick={() => changeView("table")}
              className={cn(view === "table" && "bg-muted")}
            >
              <Rows3 aria-hidden />
            </Button>
          </div>
        </div>
      </div>

      {showFilters ? (
        <ItemFiltersPanel id="catalog-filters" slug={slug} search={search} onChange={setSearch} />
      ) : null}
      <ActiveFilterChips slug={slug} search={search} onChange={setSearch} />

      {selecting ? (
        <label className="flex min-h-11 items-center gap-3 text-sm">
          <Checkbox checked={allPageSelected} onChange={selectPage} />
          {t("catalog.bulk.select_page", { count: items.length })}
        </label>
      ) : null}

      {list.isPending ? (
        <ListSkeleton rows={6} />
      ) : list.isError ? (
        <QueryError error={list.error} onRetry={() => void list.refetch()} />
      ) : items.length === 0 ? (
        <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-border p-8 text-center">
          {filtered ? (
            <>
              <p className="text-muted-foreground">{t("catalog.items.no_results")}</p>
              <Button variant="outline" asChild>
                <Link to="/$slug/catalog" params={{ slug }} search={{}}>
                  {t("catalog.filters.clear")}
                </Link>
              </Button>
            </>
          ) : (
            <>
              <p className="text-muted-foreground">{t("catalog.items.empty")}</p>
              {canEdit ? (
                <Button asChild>
                  <Link to="/$slug/catalog/items/new" params={{ slug }}>
                    <Plus aria-hidden />
                    {t("catalog.items.first")}
                  </Link>
                </Button>
              ) : null}
            </>
          )}
        </div>
      ) : view === "cards" ? (
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
          {items.map((item) => (
            <ItemCard
              key={item.id}
              slug={slug}
              item={item}
              selecting={selecting}
              selected={selected.has(item.id)}
              onToggle={() => toggle(item.id)}
            />
          ))}
        </ul>
      ) : (
        <ItemsTable
          slug={slug}
          items={items}
          sort={sort}
          onSort={(s) => setSearch({ sort: s === "name" ? undefined : s })}
          selecting={selecting}
          selected={selected}
          onToggle={toggle}
          allSelected={allPageSelected}
          onToggleAll={selectPage}
        />
      )}

      <div ref={sentinel} aria-hidden />
      {list.hasNextPage ? (
        <div className="flex justify-center">
          <Button variant="outline" onClick={loadMore} disabled={list.isFetchingNextPage}>
            {list.isFetchingNextPage ? t("common.loading") : t("catalog.items.load_more")}
          </Button>
        </div>
      ) : null}

      {selecting ? <BulkBar slug={slug} ids={[...selected]} onClear={stopSelecting} /> : null}
    </div>
  );
}

function ItemCard({
  slug,
  item,
  selecting,
  selected,
  onToggle,
}: {
  slug: string;
  item: Item;
  selecting: boolean;
  selected: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation();
  const { locale } = useCatalog();
  const body = (
    <>
      <Thumb url={item.cover?.url} alt={item.cover?.alt_text ?? ""} className="rounded-t-lg" />
      <div className="flex flex-1 flex-col gap-1 p-3">
        <span className="line-clamp-2 leading-snug font-medium">{item.name}</span>
        {item.code ? <span className="truncate text-xs text-muted-foreground">{item.code}</span> : null}
        <div className="mt-auto flex flex-wrap items-baseline justify-between gap-x-2 pt-1">
          <span className="font-semibold tabular-nums">
            {formatMoney(item.rental_price, item.currency, locale)}
          </span>
          <span className="text-xs text-muted-foreground">
            {t("catalog.items.stock_short", { count: item.stock_quantity })}
          </span>
        </div>
        {item.tags.colors.length ? (
          <ul className="flex flex-wrap gap-1 pt-1" aria-label={t("catalog.tags.kind.color")}>
            {item.tags.colors.slice(0, 3).map((c) => (
              <li key={c.id}>
                <Badge variant="accent">{c.name}</Badge>
              </li>
            ))}
            {item.tags.colors.length > 3 ? (
              <li>
                <Badge>{`+${item.tags.colors.length - 3}`}</Badge>
              </li>
            ) : null}
          </ul>
        ) : null}
        {item.status === "archived" ? (
          <Badge variant="danger" className="self-start">
            {t("catalog.status.archived")}
          </Badge>
        ) : null}
      </div>
    </>
  );
  const cls = cn(
    "flex h-full flex-col overflow-hidden rounded-lg border bg-surface shadow-sm transition-shadow focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
    selected ? "border-primary ring-2 ring-primary" : "border-border hover:shadow-md",
  );
  return (
    <li className="relative">
      {selecting ? (
        <label className={cn(cls, "cursor-pointer")} data-testid="item-card">
          <span className="absolute top-2 left-2 z-10 flex size-9 items-center justify-center rounded-md bg-surface/90 shadow-sm">
            <Checkbox
              checked={selected}
              onChange={onToggle}
              aria-label={t("catalog.bulk.select_item", { name: item.name })}
            />
          </span>
          {body}
        </label>
      ) : (
        <Link
          to="/$slug/catalog/items/$itemId"
          params={{ slug, itemId: item.id }}
          className={cls}
          data-testid="item-card"
        >
          {body}
        </Link>
      )}
    </li>
  );
}

const SORTABLE = {
  name: { asc: "name", desc: "-name" },
  price: { asc: "rental_price", desc: "-rental_price" },
  stock: { asc: "stock_quantity", desc: "-stock_quantity" },
  updated: { asc: "updated_at", desc: "-updated_at" },
} as const satisfies Record<string, { asc: ItemSort; desc: ItemSort }>;

function SortHeader({
  col,
  sort,
  onSort,
  className,
}: {
  col: keyof typeof SORTABLE;
  sort: ItemSort;
  onSort: (s: ItemSort) => void;
  className?: string;
}) {
  const { t } = useTranslation();
  const def = SORTABLE[col];
  const dir = sort === def.asc ? "ascending" : sort === def.desc ? "descending" : "none";
  return (
    <th scope="col" aria-sort={dir} className={cn("px-3 py-2 font-medium", className)}>
      <button
        type="button"
        onClick={() => onSort(dir === "ascending" ? def.desc : def.asc)}
        className="inline-flex min-h-9 items-center gap-1 rounded-sm hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        {t(`catalog.table.${col}`)}
        {dir === "ascending" ? <ArrowUp className="size-3.5" aria-hidden /> : null}
        {dir === "descending" ? <ArrowDown className="size-3.5" aria-hidden /> : null}
      </button>
    </th>
  );
}

function ItemsTable({
  slug,
  items,
  sort,
  onSort,
  selecting,
  selected,
  onToggle,
  allSelected,
  onToggleAll,
}: {
  slug: string;
  items: Item[];
  sort: ItemSort;
  onSort: (s: ItemSort) => void;
  selecting: boolean;
  selected: Set<string>;
  onToggle: (id: string) => void;
  allSelected: boolean;
  onToggleAll: () => void;
}) {
  const { t } = useTranslation();
  const { locale, fmt } = useCatalog();
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-surface">
      <table className="w-full min-w-[40rem] text-left text-sm">
        <thead className="border-b border-border text-muted-foreground">
          <tr>
            {selecting ? (
              <th scope="col" className="w-10 px-3 py-2">
                <Checkbox
                  checked={allSelected}
                  onChange={onToggleAll}
                  aria-label={t("catalog.bulk.select_page_short")}
                />
              </th>
            ) : null}
            <th scope="col" className="w-14 px-3 py-2">
              <span className="sr-only">{t("catalog.table.photo")}</span>
            </th>
            <SortHeader col="name" sort={sort} onSort={onSort} />
            <th scope="col" className="px-3 py-2 font-medium">
              {t("catalog.table.category")}
            </th>
            <SortHeader col="price" sort={sort} onSort={onSort} className="text-right" />
            <SortHeader col="stock" sort={sort} onSort={onSort} className="text-right" />
            <SortHeader col="updated" sort={sort} onSort={onSort} />
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr
              key={item.id}
              className={cn("border-b border-border last:border-0", selected.has(item.id) && "bg-accent")}
            >
              {selecting ? (
                <td className="px-3 py-2">
                  <Checkbox
                    checked={selected.has(item.id)}
                    onChange={() => onToggle(item.id)}
                    aria-label={t("catalog.bulk.select_item", { name: item.name })}
                  />
                </td>
              ) : null}
              <td className="px-3 py-2">
                <Thumb url={item.cover?.url} alt="" className="size-10 rounded-sm" iconClassName="size-4" />
              </td>
              <td className="px-3 py-2">
                <Link
                  to="/$slug/catalog/items/$itemId"
                  params={{ slug, itemId: item.id }}
                  className="font-medium hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  {item.name}
                </Link>
                {item.code ? <span className="block text-xs text-muted-foreground">{item.code}</span> : null}
                {item.status === "archived" ? (
                  <Badge variant="danger" className="mt-1">
                    {t("catalog.status.archived")}
                  </Badge>
                ) : null}
              </td>
              <td className="px-3 py-2 text-muted-foreground">{item.category?.name ?? "—"}</td>
              <td className="px-3 py-2 text-right tabular-nums">
                {formatMoney(item.rental_price, item.currency, locale)}
              </td>
              <td className="px-3 py-2 text-right tabular-nums">
                {formatNumber(item.stock_quantity, locale)}
              </td>
              <td className="px-3 py-2 whitespace-nowrap text-muted-foreground">
                {formatDate(item.updated_at, locale, fmt.timeZone)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
