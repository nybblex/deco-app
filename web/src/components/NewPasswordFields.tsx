import { useTranslation } from "react-i18next";

import { Field } from "@/components/Field";
import { MIN_PASSWORD } from "@/lib/password";

export function NewPasswordFields({
  password,
  confirm,
  onPassword,
  onConfirm,
  error,
}: {
  password: string;
  confirm: string;
  onPassword: (v: string) => void;
  onConfirm: (v: string) => void;
  error?: string | null;
}) {
  const { t } = useTranslation();
  return (
    <>
      <Field
        label={t("password.new")}
        type="password"
        autoComplete="new-password"
        required
        value={password}
        onChange={(e) => onPassword(e.target.value)}
        hint={t("password.hint", { min: MIN_PASSWORD })}
        error={error === "password.too_short" ? t(error, { min: MIN_PASSWORD }) : undefined}
      />
      <Field
        label={t("password.confirm")}
        type="password"
        autoComplete="new-password"
        required
        value={confirm}
        onChange={(e) => onConfirm(e.target.value)}
        error={error === "password.mismatch" ? t(error) : undefined}
      />
    </>
  );
}
