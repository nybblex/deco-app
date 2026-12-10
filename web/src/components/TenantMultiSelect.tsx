import { useQuery } from "@tanstack/react-query";
import { Check, X } from "lucide-react";
import { useDeferredValue, useState } from "react";
import { useTranslation } from "react-i18next";

import { adminTenantsQuery } from "@/api/queries";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { cn } from "@/lib/utils";

export interface PickedTenant {
  id: string;
  slug: string;
  name: string;
}

/** Varios negocios, con búsqueda en /api/admin/tenants?q= (cartera de un broker). */
export function TenantMultiSelect({
  label,
  value,
  onChange,
}: {
  label: string;
  value: PickedTenant[];
  onChange: (value: PickedTenant[]) => void;
}) {
  const { t } = useTranslation();
  const [query, setQuery] = useState("");
  const q = useDeferredValue(query.trim());
  const { data, isPending } = useQuery(adminTenantsQuery(q));
  const selected = new Set(value.map((v) => v.id));

  const toggle = (tenant: PickedTenant) =>
    onChange(selected.has(tenant.id) ? value.filter((v) => v.id !== tenant.id) : [...value, tenant]);

  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1.5 text-sm font-medium">{label}</legend>
      {value.length ? (
        <ul className="flex flex-wrap gap-1.5" aria-label={t("tenant_picker.selected")}>
          {value.map((v) => (
            <li
              key={v.id}
              className="flex items-center gap-1 rounded-sm bg-accent py-0.5 pr-0.5 pl-2 text-sm text-accent-foreground"
            >
              {v.name}
              <button
                type="button"
                onClick={() => toggle(v)}
                className="rounded-sm p-1 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                aria-label={t("tenant_picker.remove", { name: v.name })}
              >
                <X className="size-3.5" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">{t("tenant_picker.none")}</p>
      )}
      <Command shouldFilter={false} label={label} className="rounded-md border border-input">
        <CommandInput value={query} onValueChange={setQuery} placeholder={t("tenant_picker.search")} />
        <CommandList className="max-h-48">
          {isPending ? null : <CommandEmpty>{t("switcher.empty")}</CommandEmpty>}
          {(data?.items ?? []).map((tenant) => (
            <CommandItem
              key={tenant.id}
              value={tenant.id}
              onSelect={() => toggle({ id: tenant.id, slug: tenant.slug, name: tenant.name })}
              aria-selected={selected.has(tenant.id)}
            >
              <Check
                className={cn("shrink-0", selected.has(tenant.id) ? "opacity-100" : "opacity-0")}
                aria-hidden
              />
              <span className="flex min-w-0 flex-col">
                <span className="truncate">{tenant.name}</span>
                <span className="truncate text-xs text-muted-foreground">{tenant.slug}</span>
              </span>
            </CommandItem>
          ))}
        </CommandList>
      </Command>
    </fieldset>
  );
}
