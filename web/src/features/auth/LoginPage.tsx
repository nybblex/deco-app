import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { login, meKey } from "@/api/queries";
import { AuthLayout } from "@/components/AuthLayout";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { Button } from "@/components/ui/button";
import { destinationAfterLogin } from "@/features/session/navigation";
import { setLocale } from "@/i18n";

export function LoginPage() {
  const { t } = useTranslation();
  const search = useSearch({ from: "/login" });
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [email, setEmail] = useState(search.email ?? "");
  const [password, setPassword] = useState("");

  const mutation = useMutation({
    mutationFn: () => login(email, password),
    onSuccess: async (me) => {
      queryClient.setQueryData(meKey, me);
      setLocale(me.user.locale);
      await navigate({ to: destinationAfterLogin(me, search) });
    },
  });

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    mutation.mutate();
  };

  return (
    <AuthLayout
      title={t("login.title")}
      description={
        search.tenant ? t("login.description_tenant", { tenant: search.tenant }) : t("login.description")
      }
    >
      <form className="flex flex-col gap-4" onSubmit={onSubmit} noValidate>
        <Field
          label={t("login.email")}
          type="email"
          autoComplete="username"
          inputMode="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Field
          label={t("login.password")}
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <ErrorMessage error={mutation.error} />
        <Button type="submit" disabled={mutation.isPending || !email || !password}>
          {mutation.isPending ? t("login.submitting") : t("login.submit")}
        </Button>
      </form>
    </AuthLayout>
  );
}
