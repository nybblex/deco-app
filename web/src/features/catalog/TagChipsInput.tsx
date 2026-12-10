import { useQuery } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { Label } from "@/components/ui/label";
import { useDebounced } from "@/lib/useDebounced";
import { cn } from "@/lib/utils";

import { tagsQuery, type TagKind } from "./api";
import { cleanTagName, normalizeTag, resolveTagInput } from "./tags";

interface Option {
  key: string;
  name: string;
  create: boolean;
  usage?: number;
}

/**
 * Chips de etiquetas de un tipo, con autocompletado ordenado por uso. Lo escrito que ya existe
 * (normalizado: "rósa" = "Rosa") usa la existente; si no, se ofrece "Crear «…»".
 * Teclado: flechas para elegir, Enter o coma para agregar, Backspace (vacío) quita la última.
 */
export function TagChipsInput({
  slug,
  kind,
  label,
  value,
  onChange,
  readOnly,
}: {
  slug: string;
  kind: TagKind;
  label: string;
  value: string[];
  onChange: (names: string[]) => void;
  readOnly?: boolean;
}) {
  const { t } = useTranslation();
  const id = useId();
  const listId = `${id}-list`;
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1); // -1: nada elegido con las flechas
  const q = useDebounced(cleanTagName(text), 200);
  const tags = useQuery({ ...tagsQuery(slug, kind, q, 8), enabled: !readOnly && open });
  const typed = cleanTagName(text);

  const selectedNorm = new Set(value.map(normalizeTag));
  const choice = typed ? resolveTagInput(typed, tags.data ?? [], value) : null;
  const options: Option[] = (tags.data ?? [])
    .filter((tag) => !selectedNorm.has(normalizeTag(tag.name)))
    .map((tag) => ({ key: tag.id, name: tag.name, create: false, usage: tag.usage_count }));
  // La sugerencia de la API puede ser vieja (debounce): la que coincide va primero.
  if (choice?.kind === "existing" && !options.some((o) => o.key === choice.tag.id)) {
    options.unshift({ key: choice.tag.id, name: choice.name, create: false, usage: choice.tag.usage_count });
  }
  if (choice?.kind === "create") options.push({ key: "__create__", name: choice.name, create: true });
  const activeIndex = Math.min(active, options.length - 1);

  const add = (name: string) => {
    if (!selectedNorm.has(normalizeTag(name))) onChange([...value, name]);
    setText("");
    setActive(-1);
  };

  const commitTyped = () => {
    if (!choice) return;
    if (choice.kind === "existing" || choice.kind === "create") add(choice.name);
    else if (choice.kind === "selected") setText("");
  };

  if (readOnly) {
    return (
      <div className="flex flex-col gap-1.5">
        <span className="text-sm font-medium">{label}</span>
        {value.length ? (
          <ul className="flex flex-wrap gap-1.5">
            {value.map((name) => (
              <li key={name} className="rounded-full bg-accent px-3 py-1 text-sm text-accent-foreground">
                {name}
              </li>
            ))}
          </ul>
        ) : (
          <span className="text-sm text-muted-foreground">{t("catalog.tags.none")}</span>
        )}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <div className="relative">
        <div className="flex min-h-11 flex-wrap items-center gap-1.5 rounded-md border border-input bg-surface px-2 py-1.5 focus-within:ring-2 focus-within:ring-ring">
          {value.map((name) => (
            <span
              key={name}
              className="inline-flex items-center gap-1 rounded-full bg-accent py-1 pr-1 pl-3 text-sm text-accent-foreground"
            >
              {name}
              <button
                type="button"
                onClick={() => onChange(value.filter((v) => v !== name))}
                aria-label={t("catalog.tags.remove", { name })}
                className="inline-flex size-7 items-center justify-center rounded-full hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              >
                <X className="size-3.5" aria-hidden />
              </button>
            </span>
          ))}
          <input
            id={id}
            role="combobox"
            aria-expanded={open && options.length > 0}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={open && activeIndex >= 0 ? `${listId}-${activeIndex}` : undefined}
            autoComplete="off"
            value={text}
            placeholder={value.length ? "" : t("catalog.tags.placeholder")}
            className="min-h-8 min-w-32 flex-1 bg-transparent px-1 text-base outline-none placeholder:text-muted-foreground sm:text-sm"
            onChange={(e) => {
              setText(e.target.value);
              setOpen(true);
              setActive(-1);
            }}
            onFocus={() => setOpen(true)}
            onBlur={() => setTimeout(() => setOpen(false), 150)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setOpen(true);
                setActive((i) => Math.min(i + 1, options.length - 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActive((i) => Math.max(i - 1, -1));
              } else if (e.key === "Enter" || e.key === ",") {
                const opt = open && activeIndex >= 0 ? options[activeIndex] : undefined;
                if (!opt && !typed) return;
                e.preventDefault();
                // Elegida con las flechas: esa. Si no, lo escrito (existente normalizada o nueva).
                if (opt) add(opt.name);
                else commitTyped();
              } else if (e.key === "Escape") {
                setOpen(false);
              } else if (e.key === "Backspace" && !text && value.length) {
                onChange(value.slice(0, -1));
              }
            }}
          />
        </div>
        {open && options.length ? (
          <ul
            id={listId}
            role="listbox"
            aria-label={label}
            className="absolute inset-x-0 top-full z-20 mt-1 max-h-64 overflow-y-auto rounded-md border border-border bg-surface p-1 shadow-md"
          >
            {options.map((o, i) => (
              <li
                key={o.key}
                id={`${listId}-${i}`}
                role="option"
                aria-selected={i === activeIndex}
                onMouseDown={(e) => {
                  e.preventDefault();
                  add(o.name);
                }}
                className={cn(
                  "flex min-h-11 cursor-pointer items-center gap-2 rounded-sm px-2 text-sm",
                  i === activeIndex && "bg-muted",
                )}
              >
                {o.create ? (
                  <>
                    <Plus className="size-4 shrink-0" aria-hidden />
                    <span className="truncate">{t("catalog.tags.create", { name: o.name })}</span>
                  </>
                ) : (
                  <>
                    <span className="flex-1 truncate">{o.name}</span>
                    <span className="text-xs text-muted-foreground">
                      {t("catalog.tags.usage", { count: o.usage ?? 0 })}
                    </span>
                  </>
                )}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </div>
  );
}
