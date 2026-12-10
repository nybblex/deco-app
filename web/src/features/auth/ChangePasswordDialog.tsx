import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { changePassword } from "@/api/queries";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { NewPasswordFields } from "@/components/NewPasswordFields";
import { newPasswordError } from "@/lib/password";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

/** Cambiar contraseña (POST /api/auth/password). Las demás sesiones del usuario se cierran. */
export function ChangePasswordDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
}) {
  const { t } = useTranslation();
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const mutation = useMutation({ mutationFn: () => changePassword(current, password) });

  const reset = (v: boolean) => {
    if (!v) {
      setCurrent("");
      setPassword("");
      setConfirm("");
      setFormError(null);
      mutation.reset();
    }
    onOpenChange(v);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const error = newPasswordError(password, confirm);
    setFormError(error);
    if (!error) mutation.mutate();
  };

  return (
    <Dialog open={open} onOpenChange={reset}>
      <DialogContent closeLabel={t("common.close")}>
        <DialogTitle>{t("password.change_title")}</DialogTitle>
        <DialogDescription className="mb-4">{t("password.change_description")}</DialogDescription>
        {mutation.isSuccess ? (
          <div className="flex flex-col gap-4">
            <Alert variant="success">{t("password.changed")}</Alert>
            <Button onClick={() => reset(false)}>{t("common.close")}</Button>
          </div>
        ) : (
          <form className="flex flex-col gap-4" onSubmit={onSubmit} noValidate>
            <Field
              label={t("password.current")}
              type="password"
              autoComplete="current-password"
              required
              value={current}
              onChange={(e) => setCurrent(e.target.value)}
            />
            <NewPasswordFields
              password={password}
              confirm={confirm}
              onPassword={setPassword}
              onConfirm={setConfirm}
              error={formError}
            />
            <ErrorMessage error={mutation.error} />
            <Button type="submit" disabled={mutation.isPending || !current}>
              {t("password.change_submit")}
            </Button>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
