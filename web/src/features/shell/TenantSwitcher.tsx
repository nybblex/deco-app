import { useNavigate, useParams } from "@tanstack/react-router";
import { Check, ChevronsUpDown } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { tenantPath } from "@/features/tenants/sections";

import { useTenantOptions } from "./useTenantOptions";

/** Combobox de la barra superior. Cambiar de negocio cambia el slug y conserva la sección. */
export function TenantSwitcher({ current }: { current: { slug: string; name: string } }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const { options, loading } = useTenantOptions(query);
  const navigate = useNavigate();
  const { section } = useParams({ strict: false }) as { section?: string };

  const select = (slug: string) => {
    setOpen(false);
    setQuery("");
    if (slug !== current.slug) void navigate({ to: tenantPath(slug, section) });
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          role="combobox"
          aria-expanded={open}
          aria-label={t("switcher.label")}
          className="max-w-[55vw] justify-between sm:max-w-72"
        >
          <span className="truncate">{current.name}</span>
          <ChevronsUpDown className="opacity-60" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent>
        {/* Filtramos nosotros (o el servidor): cmdk no filtra. */}
        <Command shouldFilter={false} label={t("switcher.label")}>
          <CommandInput value={query} onValueChange={setQuery} placeholder={t("switcher.search")} />
          <CommandList>
            {loading ? null : <CommandEmpty>{t("switcher.empty")}</CommandEmpty>}
            {options.map((o) => (
              <CommandItem key={o.slug} value={o.slug} onSelect={() => select(o.slug)}>
                <Check className={o.slug === current.slug ? "opacity-100" : "opacity-0"} aria-hidden />
                <span className="flex min-w-0 flex-col">
                  <span className="truncate">{o.name}</span>
                  <span className="truncate text-xs text-muted-foreground">{o.slug}</span>
                </span>
              </CommandItem>
            ))}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
