import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { createPlatformUser } from "@/api/queries";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import type { OneTimeLink } from "@/components/OneTimeLinkDialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { isEmail, isNonEmpty } from "@/lib/validation";

/** Solo superadmin: usuario de plataforma nuevo → link de activación. */
export function NewPlatformUserDialog({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (link: OneTimeLink | null, userId: string) => void;
}) {
  const { t } = useTranslation();
  const roleId = useId();
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("admin");
  const [submitted, setSubmitted] = useState(false);
  const errors = {
    email: isEmail(email) ? null : t("validation.email"),
    name: isNonEmpty(name) ? null : t("validation.name"),
  };
  const mutation = useMutation({
    mutationFn: () => createPlatformUser(email.trim(), name.trim(), role),
    onSuccess: async (data) => {
      await queryClient.invalidateQueries({ queryKey: ["admin"] });
      close(false);
      onCreated(
        {
          kind: "activation",
          link: data.activation_link,
          expiresAt: data.activation_expires_at,
          recipient: data.user.email,
        },
        data.user.id,
      );
    },
  });
  const close = (v: boolean) => {
    if (!v) {
      setEmail("");
      setName("");
      setRole("admin");
      setSubmitted(false);
      mutation.reset();
    }
    onOpenChange(v);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (!errors.email && !errors.name) mutation.mutate();
  };
  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent closeLabel={t("common.close")}>
        <DialogTitle>{t("users.new_platform_user")}</DialogTitle>
        <DialogDescription className="mt-1">{t("users.new_platform_user_description")}</DialogDescription>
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
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={roleId}>{t("users.platform_role")}</Label>
            <Select id={roleId} value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="admin">{t("roles.admin")}</option>
              <option value="superadmin">{t("roles.superadmin")}</option>
            </Select>
          </div>
          <ErrorMessage error={mutation.error} />
          <Button type="submit" disabled={mutation.isPending}>
            {t("users.create_platform_user")}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
