import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { createTenant } from "@/api/queries";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import type { OneTimeLink } from "@/components/OneTimeLinkDialog";
import { CountryField, LocaleField, TimezoneField } from "@/components/TenantFields";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { DEFAULT_COUNTRY } from "@/lib/countries";
import { slugError, suggestSlug } from "@/lib/slug";
import { DEFAULT_TIMEZONE } from "@/lib/timezones";
import { isEmail, isNonEmpty } from "@/lib/validation";

/** Nuevo negocio: al crearlo, el link de invitación del owner va al diálogo de link. */
export function NewBusinessDialog({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (link: OneTimeLink, tenantId: string) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [timezone, setTimezone] = useState(DEFAULT_TIMEZONE);
  const [locale, setLocale] = useState("es");
  const [country, setCountry] = useState(DEFAULT_COUNTRY);
  const [ownerEmail, setOwnerEmail] = useState("");
  const [ownerName, setOwnerName] = useState("");
  const [submitted, setSubmitted] = useState(false);

  const effectiveSlug = slugTouched ? slug : suggestSlug(name);
  const slugProblem = slugError(effectiveSlug);
  const errors = {
    name: isNonEmpty(name) ? null : t("validation.name"),
    slug: slugProblem ? t(slugProblem, { slug: effectiveSlug }) : null,
    ownerEmail: isEmail(ownerEmail) ? null : t("validation.email"),
    ownerName: isNonEmpty(ownerName) ? null : t("validation.name"),
  };
  const valid = Object.values(errors).every((e) => e === null);

  const reset = () => {
    setName("");
    setSlug("");
    setSlugTouched(false);
    setTimezone(DEFAULT_TIMEZONE);
    setLocale("es");
    setCountry(DEFAULT_COUNTRY);
    setOwnerEmail("");
    setOwnerName("");
    setSubmitted(false);
  };
  const mutation = useMutation({
    mutationFn: () =>
      createTenant({
        name: name.trim(),
        slug: effectiveSlug,
        timezone,
        default_locale: locale,
        country,
        owner_email: ownerEmail.trim(),
        owner_name: ownerName.trim(),
      }),
    onSuccess: async (data) => {
      await queryClient.invalidateQueries({ queryKey: ["admin"] });
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      close(false);
      onCreated(
        {
          kind: "invitation",
          link: data.owner_invitation_link,
          expiresAt: data.owner_invitation_expires_at,
          recipient: data.tenant.owners[0]?.email,
        },
        data.tenant.id,
      );
    },
  });
  const close = (v: boolean) => {
    if (!v) {
      reset();
      mutation.reset();
    }
    onOpenChange(v);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (valid) mutation.mutate();
  };
  const show = (error: string | null, value: string) =>
    submitted || value ? (error ?? undefined) : undefined;

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent closeLabel={t("common.close")} className="max-h-[85dvh] overflow-y-auto">
        <DialogTitle>{t("businesses.new_title")}</DialogTitle>
        <DialogDescription className="mt-1">{t("businesses.new_description")}</DialogDescription>
        <form className="mt-4 flex flex-col gap-4" onSubmit={onSubmit} noValidate>
          <Field
            label={t("tenant_form.name")}
            value={name}
            onChange={(e) => setName(e.target.value)}
            error={submitted ? (errors.name ?? undefined) : undefined}
          />
          <Field
            label={t("tenant_form.slug")}
            value={effectiveSlug}
            onChange={(e) => {
              setSlugTouched(true);
              setSlug(e.target.value.toLowerCase());
            }}
            hint={t("tenant_form.slug_hint")}
            error={show(errors.slug, effectiveSlug)}
            autoCapitalize="none"
            spellCheck={false}
          />
          <TimezoneField value={timezone} onChange={setTimezone} />
          <LocaleField value={locale} onChange={setLocale} />
          <CountryField value={country} onChange={setCountry} />
          <Field
            label={t("businesses.owner_email")}
            type="email"
            inputMode="email"
            value={ownerEmail}
            onChange={(e) => setOwnerEmail(e.target.value)}
            error={submitted ? (errors.ownerEmail ?? undefined) : undefined}
          />
          <Field
            label={t("businesses.owner_name")}
            value={ownerName}
            onChange={(e) => setOwnerName(e.target.value)}
            error={submitted ? (errors.ownerName ?? undefined) : undefined}
          />
          <ErrorMessage error={mutation.error} />
          <Button type="submit" disabled={mutation.isPending}>
            {t("businesses.create")}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
