import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { currencySymbol, moneyToInput, parseMoney } from "@/lib/money";
import { cn } from "@/lib/utils";

export interface MoneyChange {
  /** Monto canónico ("1234.50") o null si está vacío o no es válido. */
  value: string | null;
  /** false si lo escrito no es un monto (el formulario no deja guardar). */
  valid: boolean;
}

/**
 * Input de dinero: trabaja con strings (nunca float), 2 decimales, el separador decimal del
 * idioma-país del negocio y el símbolo de su moneda. Al salir del campo se muestra con 2 decimales.
 */
export function MoneyInput({
  label,
  value,
  onChange,
  currency,
  locale,
  error,
  hint,
  required,
  readOnly,
  name,
}: {
  label: string;
  value: string | null;
  onChange: (change: MoneyChange) => void;
  currency: string;
  locale: string;
  error?: string;
  hint?: string;
  required?: boolean;
  readOnly?: boolean;
  name?: string;
}) {
  const { t } = useTranslation();
  const id = useId();
  const [text, setText] = useState(() => moneyToInput(value, locale));
  const [touched, setTouched] = useState(false);

  // Cambio desde afuera (guardado, reset): se muestra el valor nuevo si no coincide con lo escrito.
  const [prev, setPrev] = useState({ value, locale });
  if (prev.value !== value || prev.locale !== locale) {
    setPrev({ value, locale });
    if (parseMoney(text, locale) !== value) setText(moneyToInput(value, locale));
  }

  const parsed = parseMoney(text, locale);
  const invalid = text.trim() !== "" && parsed === null;
  const shownError = error ?? (touched && invalid ? t("validation.money") : undefined);
  const describedBy = shownError ? `${id}-error` : hint ? `${id}-hint` : undefined;

  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <div className="relative">
        <span
          aria-hidden
          className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-sm text-muted-foreground"
        >
          {currencySymbol(currency, locale)}
        </span>
        <Input
          id={id}
          name={name}
          inputMode="decimal"
          autoComplete="off"
          value={text}
          readOnly={readOnly}
          required={required}
          aria-invalid={shownError ? true : undefined}
          aria-describedby={describedBy}
          className={cn("pl-10 tabular-nums")}
          onChange={(e) => {
            const raw = e.target.value;
            setText(raw);
            const v = parseMoney(raw, locale);
            onChange({ value: v, valid: raw.trim() === "" || v !== null });
          }}
          onBlur={() => {
            setTouched(true);
            if (parsed !== null) setText(moneyToInput(parsed, locale));
          }}
        />
      </div>
      {shownError ? (
        <p id={`${id}-error`} className="text-sm text-danger">
          {shownError}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="text-sm text-muted-foreground">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
