import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { X } from "lucide-react";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useDebounced } from "@/lib/useDebounced";
import { cn } from "@/lib/utils";

import { categoriesQuery, flattenCategories, TAG_KINDS, tagsQuery, type Tag, type TagKind } from "./api";
import { useTagLookup } from "./useTagLookup";
import { CategorySelect } from "./CategorySelect";
import { hasFilters, type ItemSearch, type PackSearch } from "./search";
import { normalizeTag } from "./tags";

/** Filtros del listado: categoría (incluye subcategorías), etiquetas por tipo, estado y unidades. */
export function ItemFiltersPanel({
  id,
  slug,
  search,
  onChange,
  packs,
}: {
  id: string;
  slug: string;
  search: ItemSearch;
  onChange: (patch: Partial<ItemSearch>) => void;
  /** Packs: sin categoría ni unidades. */
  packs?: boolean;
}) {
  const { t } = useTranslation();
  const tags = search.tags ?? [];
  return (
    <section
      id={id}
      aria-label={t("catalog.filters.title")}
      className="grid gap-4 rounded-lg border border-border bg-surface p-4 sm:grid-cols-2 lg:grid-cols-4"
    >
      {!packs ? (
        <CategorySelect
          slug={slug}
          label={t("catalog.filters.category")}
          value={search.cat ?? null}
          onChange={(cat) => onChange({ cat: cat ?? undefined })}
          noneLabel={t("catalog.filters.all_categories")}
        />
      ) : null}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-status`}>{t("catalog.filters.status")}</Label>
        <Select
          id={`${id}-status`}
          value={search.status ?? "active"}
          onChange={(e) =>
            onChange({
              status: e.target.value === "active" ? undefined : (e.target.value as "archived" | "all"),
            })
          }
        >
          <option value="active">{t("catalog.filters.status_active")}</option>
          <option value="archived">{t("catalog.filters.status_archived")}</option>
          <option value="all">{t("catalog.filters.status_all")}</option>
        </Select>
      </div>
      {!packs ? (
        <label className="flex min-h-11 items-center gap-3 self-end text-sm">
          <Checkbox
            checked={!!search.units}
            onChange={(e) => onChange({ units: e.target.checked ? true : undefined })}
          />
          {t("catalog.filters.units")}
        </label>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-mode`}>{t("catalog.filters.tags_mode")}</Label>
        <Select
          id={`${id}-mode`}
          value={search.mode ?? "any"}
          onChange={(e) => onChange({ mode: e.target.value === "all" ? "all" : undefined })}
        >
          <option value="any">{t("catalog.filters.mode_any")}</option>
          <option value="all">{t("catalog.filters.mode_all")}</option>
        </Select>
      </div>
      {TAG_KINDS.map((kind) => (
        <TagIdFilter
          key={kind}
          slug={slug}
          kind={kind}
          selected={tags}
          onAdd={(tagId) => onChange({ tags: [...tags, tagId] })}
        />
      ))}
    </section>
  );
}

/** Autocompletado de etiquetas de un tipo que agrega su id al filtro. */
function TagIdFilter({
  slug,
  kind,
  selected,
  onAdd,
}: {
  slug: string;
  kind: TagKind;
  selected: string[];
  onAdd: (id: string) => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const q = useDebounced(text.trim(), 200);
  const found = useQuery({ ...tagsQuery(slug, kind, q, 8), enabled: open });
  const options = (found.data ?? []).filter(
    (tag) =>
      !selected.includes(tag.id) && (!text.trim() || normalizeTag(tag.name).includes(normalizeTag(text))),
  );
  const listId = `${id}-list`;
  const pick = (tag: Tag) => {
    onAdd(tag.id);
    setText("");
    setActive(0);
  };
  return (
    <div className="relative flex flex-col gap-1.5">
      <Label htmlFor={id}>{t(`catalog.tags.kind.${kind}`)}</Label>
      <input
        id={id}
        role="combobox"
        aria-expanded={open && options.length > 0}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && options.length ? `${listId}-${active}` : undefined}
        autoComplete="off"
        value={text}
        placeholder={t("catalog.filters.tag_placeholder")}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
          setActive(0);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((i) => Math.min(i + 1, options.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((i) => Math.max(i - 1, 0));
          } else if (e.key === "Enter" && options[active]) {
            e.preventDefault();
            pick(options[active]);
          } else if (e.key === "Escape") setOpen(false);
        }}
        className="flex min-h-11 w-full rounded-md border border-input bg-surface px-3 py-2 text-base placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:text-sm"
      />
      {open && options.length ? (
        <ul
          id={listId}
          role="listbox"
          aria-label={t(`catalog.tags.kind.${kind}`)}
          className="absolute inset-x-0 top-full z-20 mt-1 max-h-64 overflow-y-auto rounded-md border border-border bg-surface p-1 shadow-md"
        >
          {options.map((tag, i) => (
            <li
              key={tag.id}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => {
                e.preventDefault();
                pick(tag);
              }}
              className={cn(
                "flex min-h-11 cursor-pointer items-center gap-2 rounded-sm px-2 text-sm",
                i === active && "bg-muted",
              )}
            >
              <span className="flex-1 truncate">{tag.name}</span>
              <span className="text-xs text-muted-foreground">
                {t("catalog.tags.usage", { count: tag.usage_count })}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Filtros aplicados como chips que se quitan de a uno, más "Limpiar filtros". */
export function ActiveFilterChips({
  slug,
  search,
  onChange,
  to = "/$slug/catalog",
}: {
  slug: string;
  search: ItemSearch | PackSearch;
  onChange: (patch: Partial<ItemSearch>) => void;
  to?: "/$slug/catalog" | "/$slug/catalog/packs";
}) {
  const { t } = useTranslation();
  const s = search as ItemSearch;
  const lookup = useTagLookup(slug);
  const categories = useQuery(categoriesQuery(slug));
  if (!hasFilters(search)) return null;
  const cat = s.cat ? flattenCategories(categories.data ?? []).find((c) => c.id === s.cat) : undefined;
  const chips: { key: string; label: string; remove: Partial<ItemSearch> }[] = [];
  if (s.q)
    chips.push({ key: "q", label: t("catalog.filters.chip_search", { q: s.q }), remove: { q: undefined } });
  if (s.cat)
    chips.push({ key: "cat", label: cat?.path ?? t("catalog.filters.category"), remove: { cat: undefined } });
  for (const tagId of s.tags ?? []) {
    const tag = lookup.get(tagId);
    chips.push({
      key: tagId,
      label: tag ? `${t(`catalog.tags.kind.${tag.kind}`)}: ${tag.name}` : t("catalog.filters.unknown_tag"),
      remove: { tags: (s.tags ?? []).filter((x) => x !== tagId) },
    });
  }
  if ((s.tags?.length ?? 0) > 1 && s.mode === "all") {
    chips.push({ key: "mode", label: t("catalog.filters.mode_all"), remove: { mode: undefined } });
  }
  if (s.status)
    chips.push({
      key: "status",
      label: t(`catalog.filters.status_${s.status}`),
      remove: { status: undefined },
    });
  if (s.units) chips.push({ key: "units", label: t("catalog.filters.units"), remove: { units: undefined } });
  return (
    <div className="flex flex-wrap items-center gap-2">
      <ul className="contents" aria-label={t("catalog.filters.applied")}>
        {chips.map((c) => (
          <li key={c.key}>
            <button
              type="button"
              onClick={() => {
                const patch = { ...c.remove };
                if (patch.tags && !patch.tags.length) patch.tags = undefined;
                onChange(patch);
              }}
              aria-label={t("catalog.filters.remove", { name: c.label })}
              className="inline-flex min-h-9 items-center gap-1 rounded-full bg-accent px-3 text-sm text-accent-foreground hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              {c.label}
              <X className="size-3.5" aria-hidden />
            </button>
          </li>
        ))}
      </ul>
      <Link
        to={to}
        params={{ slug }}
        search={s.sort ? { sort: s.sort } : {}}
        className="min-h-9 px-2 text-sm text-primary underline-offset-4 hover:underline"
      >
        {t("catalog.filters.clear")}
      </Link>
    </div>
  );
}
