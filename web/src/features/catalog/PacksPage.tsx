import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { Plus, Search, SlidersHorizontal } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ListSkeleton, QueryError } from "@/components/QueryState";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatNumber } from "@/lib/format";
import { formatMoney } from "@/lib/money";

import { catalogKeys, fetchPacks, PAGE_SIZE, type Pack } from "./api";
import { ActiveFilterChips, ItemFiltersPanel } from "./ItemFilters";
import { compact, hasFilters, packFilters, type ItemSearch, type PackSearch } from "./search";
import { Thumb } from "./Thumb";
import { useCatalog } from "./useCatalog";

/** /console/{slug}/catalog/packs: como el de elementos, más simple. */
export function PacksPage() {
  const { t } = useTranslation();
  const { slug, canEdit, locale } = useCatalog();
  const search = useSearch({ from: "/app/$slug/catalog/packs" });
  const navigate = useNavigate({ from: "/$slug/catalog/packs" });
  const filters = useMemo(() => packFilters(search), [search]);
  const page = search.page ?? 1;
  const [showFilters, setShowFilters] = useState(false);

  const [text, setText] = useState(search.q ?? "");
  const lastPushed = useRef(search.q ?? "");
  useEffect(() => {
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
        search: (s: PackSearch) => compact({ ...s, q: q || undefined, page: undefined }),
        replace: true,
      });
    }, 300);
    return () => clearTimeout(id);
  }, [text, search.q, navigate]);
  const setSearch = (patch: Partial<ItemSearch>) =>
    void navigate({ search: (s: PackSearch) => compact({ ...s, ...patch, page: undefined }) as PackSearch });

  const list = useInfiniteQuery({
    queryKey: catalogKeys.packList(slug, filters),
    queryFn: ({ pageParam }) => fetchPacks(slug, filters, PAGE_SIZE, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) =>
      last.offset + last.items.length < last.total ? last.offset + last.items.length : undefined,
    placeholderData: keepPreviousData,
  });
  const packs = list.data?.pages.flatMap((p) => p.items) ?? [];
  const total = list.data?.pages[0]?.total ?? 0;
  const loaded = list.data?.pages.length ?? 0;
  useEffect(() => {
    if (loaded && loaded < page && list.hasNextPage && !list.isFetchingNextPage) void list.fetchNextPage();
  }, [loaded, page, list]);
  const loadMore = () => {
    void list.fetchNextPage();
    void navigate({ search: (s: PackSearch) => compact({ ...s, page: loaded + 1 }), replace: true });
  };

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold">{t("catalog.packs.title")}</h1>
          {list.data ? (
            <p className="text-sm text-muted-foreground" aria-live="polite">
              {t("catalog.packs.count", { count: total, formatted: formatNumber(total, locale) })}
            </p>
          ) : null}
        </div>
        {canEdit ? (
          <Button asChild>
            <Link to="/$slug/catalog/packs/new" params={{ slug }}>
              <Plus aria-hidden />
              {t("catalog.packs.new")}
            </Link>
          </Button>
        ) : null}
      </div>
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Label htmlFor="packs-search" className="sr-only">
            {t("catalog.packs.search")}
          </Label>
          <Search
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <Input
            id="packs-search"
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t("catalog.packs.search_placeholder")}
            className="pl-9"
          />
        </div>
        <Button
          variant="outline"
          onClick={() => setShowFilters((v) => !v)}
          aria-expanded={showFilters}
          aria-controls="packs-filters"
        >
          <SlidersHorizontal aria-hidden />
          <span className="hidden sm:inline">{t("catalog.filters.title")}</span>
        </Button>
      </div>
      {showFilters ? (
        <ItemFiltersPanel id="packs-filters" slug={slug} search={search} onChange={setSearch} packs />
      ) : null}
      <ActiveFilterChips slug={slug} search={search} onChange={setSearch} to="/$slug/catalog/packs" />

      {list.isPending ? (
        <ListSkeleton rows={4} />
      ) : list.isError ? (
        <QueryError error={list.error} onRetry={() => void list.refetch()} />
      ) : packs.length === 0 ? (
        <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-border p-8 text-center">
          {hasFilters(search) ? (
            <>
              <p className="text-muted-foreground">{t("catalog.packs.no_results")}</p>
              <Button variant="outline" asChild>
                <Link to="/$slug/catalog/packs" params={{ slug }} search={{}}>
                  {t("catalog.filters.clear")}
                </Link>
              </Button>
            </>
          ) : (
            <>
              <p className="text-muted-foreground">{t("catalog.packs.empty")}</p>
              {canEdit ? (
                <Button asChild>
                  <Link to="/$slug/catalog/packs/new" params={{ slug }}>
                    <Plus aria-hidden />
                    {t("catalog.packs.first")}
                  </Link>
                </Button>
              ) : null}
            </>
          )}
        </div>
      ) : (
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
          {packs.map((p) => (
            <PackCard key={p.id} slug={slug} pack={p} />
          ))}
        </ul>
      )}
      {list.hasNextPage ? (
        <div className="flex justify-center">
          <Button variant="outline" onClick={loadMore} disabled={list.isFetchingNextPage}>
            {list.isFetchingNextPage ? t("common.loading") : t("catalog.items.load_more")}
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function PackCard({ slug, pack }: { slug: string; pack: Pack }) {
  const { t } = useTranslation();
  const { locale } = useCatalog();
  return (
    <li>
      <Link
        to="/$slug/catalog/packs/$packId"
        params={{ slug, packId: pack.id }}
        className="flex h-full flex-col overflow-hidden rounded-lg border border-border bg-surface shadow-sm transition-shadow hover:shadow-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        data-testid="pack-card"
      >
        <Thumb url={pack.cover?.url} alt={pack.cover?.alt_text ?? ""} />
        <div className="flex flex-1 flex-col gap-1 p-3">
          <span className="line-clamp-2 leading-snug font-medium">{pack.name}</span>
          {pack.code ? <span className="truncate text-xs text-muted-foreground">{pack.code}</span> : null}
          <div className="mt-auto flex flex-wrap items-baseline justify-between gap-x-2 pt-1">
            <span className="font-semibold tabular-nums">
              {formatMoney(pack.price, pack.currency, locale)}
            </span>
            <span className="text-xs text-muted-foreground">
              {t("catalog.packs.item_count", { count: pack.item_count })}
            </span>
          </div>
          {pack.status === "archived" ? (
            <Badge variant="danger" className="self-start">
              {t("catalog.status.archived")}
            </Badge>
          ) : null}
        </div>
      </Link>
    </li>
  );
}
