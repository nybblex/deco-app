import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { isApiError, UI_ERROR_CODES } from "@/api/client";
import { accountTokenQuery, consumeAccountToken, meKey } from "@/api/queries";
import { AuthLayout } from "@/components/AuthLayout";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Loading } from "@/components/Loading";
import { NewPasswordFields } from "@/components/NewPasswordFields";
import { newPasswordError } from "@/lib/password";
import { Button } from "@/components/ui/button";
import { setLocale } from "@/i18n";

/** /console/account/$token: activar la cuenta o resetear la contraseña (links de un solo uso). */
export function AccountPage() {
  const { t } = useTranslation();
  const { token } = useParams({ from: "/account/$token" });
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const info = useQuery(accountTokenQuery(token));
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const use = useMutation({
    mutationFn: () => consumeAccountToken(token, password),
    onSuccess: async (me) => {
      queryClient.setQueryData(meKey, me);
      setLocale(me.user.locale);
      await navigate({ to: "/" });
    },
  });

  if (info.isPending) {
    return (
      <AuthLayout title={t("account.title")}>
        <Loading />
      </AuthLayout>
    );
  }
  if (info.isError) {
    return (
      <AuthLayout title={t("account.invalid_title")}>
        {isApiError(info.error, UI_ERROR_CODES.accountTokenInvalid) ? (
          <p className="text-muted-foreground">{t("account.invalid")}</p>
        ) : (
          <ErrorMessage error={info.error} />
        )}
        <Button asChild variant="link" className="mt-4">
          <Link to="/login">{t("invite.go_login")}</Link>
        </Button>
      </AuthLayout>
    );
  }

  const activate = info.data.purpose === "activate";
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const error = newPasswordError(password, confirm);
    setFormError(error);
    if (!error) use.mutate();
  };
  return (
    <AuthLayout
      title={activate ? t("account.title_activate") : t("account.title_reset")}
      description={
        activate
          ? t("account.description_activate", { name: info.data.name })
          : t("account.description_reset", { name: info.data.name })
      }
    >
      <p className="mb-4 rounded-md bg-muted p-3 text-sm font-medium break-all">{info.data.email}</p>
      <form className="flex flex-col gap-4" onSubmit={onSubmit} noValidate>
        <NewPasswordFields
          password={password}
          confirm={confirm}
          onPassword={setPassword}
          onConfirm={setConfirm}
          error={formError}
        />
        <ErrorMessage error={use.error} />
        <Button type="submit" disabled={use.isPending}>
          {activate ? t("account.submit_activate") : t("account.submit_reset")}
        </Button>
      </form>
    </AuthLayout>
  );
}
