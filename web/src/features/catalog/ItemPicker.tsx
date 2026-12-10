import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useDebounced } from "@/lib/useDebounced";

import { catalogKeys, fetchItems, type Item } from "./api";
import { Thumb } from "./Thumb";

/**
 * Buscador de elementos activos (con miniatura) para relaciones y packs. Los archivados no
 * aparecen: no se pueden agregar a un pack.
 */
export function ItemPicker({
  slug,
  label,
  exclude = [],
  onPick,
  disabled,
}: {
  slug: string;
  label: string;
  exclude?: string[];
  onPick: (item: Item) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const q = useDebounced(query.trim(), 300);
  const filters = { q, status: "active" as const, sort: "name" as const };
  const items = useQuery({
    queryKey: [...catalogKeys.itemList(slug, filters), "picker"],
    queryFn: () => fetchItems(slug, filters, 20, 0),
    enabled: open,
    placeholderData: (prev) => prev,
  });
  const skip = new Set(exclude);
  const shown = (items.data?.items ?? []).filter((i) => !skip.has(i.id));

  return (
    <Popover
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) setQuery("");
      }}
    >
      <PopoverTrigger asChild>
        <Button type="button" variant="outline" disabled={disabled}>
          <Plus aria-hidden />
          {label}
        </Button>
      </PopoverTrigger>
      <PopoverContent>
        <Command shouldFilter={false} label={label}>
          <CommandInput value={query} onValueChange={setQuery} placeholder={t("catalog.picker.search")} />
          <CommandList>
            <CommandEmpty>{items.isFetching ? t("common.loading") : t("catalog.picker.empty")}</CommandEmpty>
            {shown.map((item) => (
              <CommandItem
                key={item.id}
                value={item.id}
                onSelect={() => {
                  onPick(item);
                  setOpen(false);
                  setQuery("");
                }}
              >
                <Thumb
                  url={item.cover?.url}
                  alt=""
                  className="size-10 shrink-0 rounded-sm"
                  iconClassName="size-4"
                />
                <span className="flex min-w-0 flex-col">
                  <span className="truncate">{item.name}</span>
                  {item.code ? (
                    <span className="truncate text-xs text-muted-foreground">{item.code}</span>
                  ) : null}
                </span>
              </CommandItem>
            ))}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
