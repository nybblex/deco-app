import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { createBroker } from "@/api/queries";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import type { OneTimeLink } from "@/components/OneTimeLinkDialog";
import { TenantMultiSelect, type PickedTenant } from "@/components/TenantMultiSelect";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { isEmail, isNonEmpty } from "@/lib/validation";

/** Nuevo broker: email, nombre y cartera. Si queda sin contraseña, el link de activación. */
export function NewBrokerDialog({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (link: OneTimeLink | null, userId: string) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [tenants, setTenants] = useState<PickedTenant[]>([]);
  const [submitted, setSubmitted] = useState(false);
  const errors = {
    email: isEmail(email) ? null : t("validation.email"),
    name: isNonEmpty(name) ? null : t("validation.name"),
    tenants: tenants.length ? null : t("users.tenants_required"),
  };
  const mutation = useMutation({
    mutationFn: () =>
      createBroker(
        email.trim(),
        name.trim(),
        tenants.map((x) => x.id),
      ),
    onSuccess: async (data) => {
      await queryClient.invalidateQueries({ queryKey: ["admin"] });
      close(false);
      onCreated(
        data.activation_link && data.activation_expires_at
          ? {
              kind: "activation",
              link: data.activation_link,
              expiresAt: data.activation_expires_at,
              recipient: data.user.email,
            }
          : null,
        data.user.id,
      );
    },
  });
  const close = (v: boolean) => {
    if (!v) {
      setEmail("");
      setName("");
      setTenants([]);
      setSubmitted(false);
      mutation.reset();
    }
    onOpenChange(v);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (Object.values(errors).every((x) => x === null)) mutation.mutate();
  };
  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent closeLabel={t("common.close")} className="max-h-[85dvh] overflow-y-auto">
        <DialogTitle>{t("users.new_broker")}</DialogTitle>
        <DialogDescription className="mt-1">{t("users.new_broker_description")}</DialogDescription>
        <form className="mt-4 flex flex-col gap-4" onSubmit={onSubmit} noValidate>
          <Field
            label={t("team.email")}
            type="email"
            inputMode="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={submitted ? (errors.email ?? undefined) : undefined}
          />
          <Field
            label={t("users.name")}
            value={name}
            onChange={(e) => setName(e.target.value)}
            error={submitted ? (errors.name ?? undefined) : undefined}
          />
          <TenantMultiSelect label={t("users.portfolio")} value={tenants} onChange={setTenants} />
          {submitted && errors.tenants ? <p className="text-sm text-danger">{errors.tenants}</p> : null}
          <ErrorMessage error={mutation.error} />
          <Button type="submit" disabled={mutation.isPending}>
            {t("users.create_broker")}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
