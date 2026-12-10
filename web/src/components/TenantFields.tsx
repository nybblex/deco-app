import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import { SearchCombobox } from "@/components/SearchCombobox";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { countryOptions } from "@/lib/countries";
import { timezoneOptions } from "@/lib/timezones";
import { SUPPORTED_LOCALES } from "@/i18n";
import { useId } from "react";

/** Zona horaria con buscador. */
export function TimezoneField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { t } = useTranslation();
  const options = useMemo(
    () => timezoneOptions(value).map((z) => ({ value: z, label: z.replaceAll("_", " ") })),
    [value],
  );
  return (
    <SearchCombobox
      label={t("tenant_form.timezone")}
      value={value}
      options={options}
      onChange={onChange}
      placeholder={t("tenant_form.timezone_search")}
    />
  );
}

/** País con buscador (nombres en el idioma del usuario). */
export function CountryField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { t, i18n } = useTranslation();
  const options = useMemo(
    () => countryOptions(i18n.language).map((c) => ({ value: c.code, label: c.name, hint: c.code })),
    [i18n.language],
  );
  return (
    <SearchCombobox
      label={t("tenant_form.country")}
      value={value}
      options={options}
      onChange={onChange}
      placeholder={t("tenant_form.country_search")}
    />
  );
}

/** Idioma del negocio. */
export function LocaleField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { t } = useTranslation();
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{t("tenant_form.language")}</Label>
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        {SUPPORTED_LOCALES.map((l) => (
          <option key={l} value={l}>
            {t(`lang.${l}`)}
          </option>
        ))}
      </Select>
    </div>
  );
}
