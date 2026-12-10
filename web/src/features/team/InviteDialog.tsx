import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { inviteMember } from "@/api/queries";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import type { OneTimeLink } from "@/components/OneTimeLinkDialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { isEmail } from "@/lib/validation";

/** Invitar: email + rol (solo los que `roles` permite). Al crear, pasa el link al diálogo de link. */
export function InviteDialog({
  slug,
  roles,
  open,
  onOpenChange,
  onCreated,
}: {
  slug: string;
  roles: string[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (link: OneTimeLink) => void;
}) {
  const { t } = useTranslation();
  const roleId = useId();
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState(roles.includes("seller") ? "seller" : (roles[0] ?? ""));
  const [emailError, setEmailError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () => inviteMember(slug, email.trim(), role),
    onSuccess: async (data) => {
      await queryClient.invalidateQueries({ queryKey: ["tenant", slug, "members"] });
      close(false);
      onCreated({
        kind: "invitation",
        link: data.link,
        expiresAt: data.invitation.expires_at,
        recipient: data.invitation.email,
      });
    },
  });
  const close = (v: boolean) => {
    if (!v) {
      setEmail("");
      setEmailError(null);
      mutation.reset();
    }
    onOpenChange(v);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const error = isEmail(email) ? null : t("validation.email");
    setEmailError(error);
    if (!error) mutation.mutate();
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent closeLabel={t("common.close")}>
        <DialogTitle>{t("team.invite_title")}</DialogTitle>
        <DialogDescription className="mt-1">{t("team.invite_description")}</DialogDescription>
        <form className="mt-4 flex flex-col gap-4" onSubmit={onSubmit} noValidate>
          <Field
            label={t("team.email")}
            type="email"
            inputMode="email"
            autoComplete="off"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={emailError ?? undefined}
          />
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={roleId}>{t("team.role")}</Label>
            <Select id={roleId} value={role} onChange={(e) => setRole(e.target.value)}>
              {roles.map((r) => (
                <option key={r} value={r}>
                  {t(`roles.${r}`)}
                </option>
              ))}
            </Select>
          </div>
          <ErrorMessage error={mutation.error} />
          <Button type="submit" disabled={mutation.isPending}>
            {t("team.invite_submit")}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
