import { useNavigate, useRouterState } from "@tanstack/react-router";
import { Check, ChevronsUpDown, Store } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { tenantPath } from "@/features/tenants/sections";
import { cn } from "@/lib/utils";

import { useTenantOptions } from "./useTenantOptions";

/**
 * Combobox de negocios de la barra superior. Dentro de un negocio cambia el slug y conserva la
 * sección; en admin (sin `current`) lleva a /console/{slug}. `open`/`onOpenChange` opcionales
 * para abrirlo desde otro lado ("Ir a un negocio").
 */
export function TenantSwitcher({
  current,
  open: openProp,
  onOpenChange,
}: {
  current?: { slug: string; name: string };
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const { t } = useTranslation();
  const [openState, setOpenState] = useState(false);
  const open = openProp ?? openState;
  const setOpen = (v: boolean) => (onOpenChange ? onOpenChange(v) : setOpenState(v));
  const [query, setQuery] = useState("");
  const { options, loading } = useTenantOptions(query);
  const navigate = useNavigate();
  // La sección actual: el segmento después del negocio (/{slug}/calendar → "calendar").
  const pathname = useRouterState({ select: (st) => st.location.pathname });
  const parts = pathname.split("/").filter(Boolean);
  const at = current ? parts.indexOf(current.slug) : -1;
  const section = at >= 0 ? parts[at + 1] : undefined;

  const select = (slug: string) => {
    setOpen(false);
    setQuery("");
    if (slug !== current?.slug) void navigate({ to: current ? tenantPath(slug, section) : `/${slug}` });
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
          {current ? null : <Store aria-hidden />}
          <span className="truncate">{current ? current.name : t("switcher.go_to_business")}</span>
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
                <Check
                  className={cn("shrink-0", o.slug === current?.slug ? "opacity-100" : "opacity-0")}
                  aria-hidden
                />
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

/** Nombre fijo del negocio (usuario de negocio con un solo negocio: no hay a dónde cambiar). */
export function TenantName({ name }: { name: string }) {
  return (
    <span className="max-w-[55vw] truncate px-1 font-medium sm:max-w-72" data-testid="tenant-name">
      {name}
    </span>
  );
}
