import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronsUpDown, Plus } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { ErrorMessage } from "@/components/ErrorMessage";
import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Label } from "@/components/ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

import { categoriesQuery, createCategory, flattenCategories, invalidateCatalog } from "./api";

/**
 * Selector de categoría en árbol (con sangría por nivel y buscador). `noneLabel`: la opción sin
 * categoría ("Todas" en un filtro, "Sin categoría" en la ficha). `canCreate`: ofrece crear la
 * categoría escrita (en la raíz) sin salir de la pantalla.
 */
export function CategorySelect({
  slug,
  label,
  value,
  onChange,
  noneLabel,
  canCreate,
  disabled,
  hideLabel,
}: {
  slug: string;
  label: string;
  value: string | null;
  onChange: (id: string | null) => void;
  noneLabel: string;
  canCreate?: boolean;
  disabled?: boolean;
  hideLabel?: boolean;
}) {
  const { t } = useTranslation();
  const id = useId();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const categories = useQuery(categoriesQuery(slug));
  const flat = useMemo(() => flattenCategories(categories.data ?? []), [categories.data]);
  const current = flat.find((c) => c.id === value);
  const q = query.trim().toLowerCase();
  const shown = flat.filter(
    (c) => (!c.archived || c.id === value) && (!q || c.path.toLowerCase().includes(q)),
  );
  const exact = flat.some((c) => c.parentId === null && c.name.toLowerCase() === q);
  const create = useMutation({
    mutationFn: (name: string) => createCategory(slug, name, null),
    onSuccess: async (cat) => {
      await invalidateCatalog(qc, slug, ["categories"]);
      onChange(cat.id);
      setOpen(false);
      setQuery("");
    },
  });

  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id} className={hideLabel ? "sr-only" : undefined}>
        {label}
      </Label>
      <Popover
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          if (!o) {
            setQuery("");
            create.reset();
          }
        }}
      >
        <PopoverTrigger asChild>
          <Button
            id={id}
            type="button"
            variant="outline"
            role="combobox"
            aria-expanded={open}
            disabled={disabled}
            className="w-full justify-between font-normal"
          >
            <span className={cn("truncate", !current && "text-muted-foreground")}>
              {current ? current.path : noneLabel}
            </span>
            <ChevronsUpDown className="opacity-60" aria-hidden />
          </Button>
        </PopoverTrigger>
        <PopoverContent>
          <Command shouldFilter={false} label={label}>
            <CommandInput value={query} onValueChange={setQuery} placeholder={t("catalog.category.search")} />
            <CommandList>
              <CommandEmpty>{t("catalog.category.none_found")}</CommandEmpty>
              {!q ? (
                <CommandItem
                  value="__none__"
                  onSelect={() => {
                    onChange(null);
                    setOpen(false);
                  }}
                >
                  <Check
                    className={cn("shrink-0", value === null ? "opacity-100" : "opacity-0")}
                    aria-hidden
                  />
                  <span className="text-muted-foreground">{noneLabel}</span>
                </CommandItem>
              ) : null}
              {shown.map((c) => (
                <CommandItem
                  key={c.id}
                  value={c.id}
                  onSelect={() => {
                    onChange(c.id);
                    setOpen(false);
                    setQuery("");
                  }}
                >
                  <Check
                    className={cn("shrink-0", c.id === value ? "opacity-100" : "opacity-0")}
                    aria-hidden
                  />
                  <span className="truncate" style={{ paddingLeft: `${q ? 0 : c.depth * 1.25}rem` }}>
                    {q ? c.path : c.name}
                  </span>
                </CommandItem>
              ))}
              {canCreate && q && !exact ? (
                <CommandItem value="__create__" onSelect={() => create.mutate(query.trim())}>
                  <Plus className="shrink-0" aria-hidden />
                  <span className="truncate">
                    {t("catalog.category.create_named", { name: query.trim() })}
                  </span>
                </CommandItem>
              ) : null}
            </CommandList>
          </Command>
          {create.isError ? (
            <div className="p-2">
              <ErrorMessage error={create.error} />
            </div>
          ) : null}
        </PopoverContent>
      </Popover>
    </div>
  );
}
